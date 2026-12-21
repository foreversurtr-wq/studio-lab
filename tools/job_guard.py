#!/usr/bin/env python3
"""Cooperative, single-host admission for heavy jobs.

    python3 tools/job_guard.py --work-dir /path/to/frames -- blender -b ...

Use the launcher only for commands without their own guard. In the main
thread of a Python entry point use `with job_guard(work_dir=frames) as job:`,
write to `tmp = job.temp_path(frame)`, validate, then os.replace(tmp, frame).
Only those private staging paths are cleaned. Never sweep a shared work tree.
The disk and memory floors are admission checks, not hard resource limits.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from typing import Optional
from uuid import uuid4
import warnings

# Different checkouts, Blender and FFmpeg launchers may each set their own TMPDIR.
if os.name == "nt":
    import msvcrt
    DEFAULT_LOCK = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "StudioLab" / "heavy.lock"
else:
    import fcntl
    DEFAULT_LOCK = Path("/tmp") / f"studio-lab-{os.getuid()}" / "heavy.lock"
MIB = 1024 ** 2


class JobRejected(RuntimeError):
    """Busy or below a requested resource floor. No job was started."""


class JobCancelled(KeyboardInterrupt):
    def __init__(self, signum):
        self.signum = signum
        super().__init__(signal.Signals(signum).name)


def available_memory_bytes():
    """Linux MemAvailable or an estimate of free + reclaimable pages on macOS."""
    try:
        if sys.platform.startswith("linux"):
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
        elif sys.platform == "win32":
            import ctypes
            # MEMORYSTATUSEX starts with two DWORDs followed by seven DWORDLONGs.
            status = (ctypes.c_uint64 * 8)()
            status[0] = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return status[2]
        elif sys.platform == "darwin":
            # hw.memsize would count occupied unified memory as available.
            vm = subprocess.check_output(["/usr/bin/vm_stat"], text=True, timeout=3)
            size = re.search(r"page size of (\d+) bytes", vm)
            counts = dict(re.findall(r"^Pages (free|inactive|purgeable|speculative):\s*(\d+)", vm, re.M))
            if size and "free" in counts and "inactive" in counts:
                return int(size[1]) * sum(map(int, counts.values()))
        else:
            info = subprocess.check_output(
                ["sysctl", "-n", "hw.pagesize", "vm.stats.vm.v_free_count"],
                text=True, timeout=3)
            size, pages = map(int, info.split())
            return size * pages
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    return None


def _check_floors(work_dir, disk, memory):
    if min(disk, memory) < 0:
        raise ValueError("Resource floors must be non-negative")
    path = Path(work_dir).resolve()
    while not path.exists() and path != path.parent:
        path = path.parent
    free = shutil.disk_usage(path).free
    if free < disk:
        raise JobRejected(f"disk: {free} bytes free on {path}, need {disk}")
    if memory:
        available = available_memory_bytes()
        if available is None:
            warnings.warn("Available memory unknown; enforcing disk and exclusive lock only")
        elif available < memory:
            raise JobRejected(f"memory: {available} bytes available, need {memory}")


def _dead_owner(lock):
    """Informational only. The kernel lock survives PID reuse and torn metadata."""
    try:
        previous = json.load(lock)
        pid = previous["pid"]
        if previous["host"] == socket.gethostname() and type(pid) is int and pid > 0:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return pid
    except (ValueError, TypeError, KeyError, OverflowError, PermissionError):
        pass
    return None


class Job:
    def __init__(self, lock):
        self._lock = lock
        self.recovered_pid = None if os.name == "nt" else _dead_owner(lock)
        self._temps = []
        self._cancelled = None
        self._defer = False
        self._pgids = set()
        self._starting = False
        self._force_signal = None

    def temp_path(self, final):
        """Register a unique sibling for cleanup even on SIGINT/SIGTERM."""
        path = Path(final).absolute()
        tmp = path.with_name(f"{path.stem}.tmp.{uuid4().hex}{path.suffix}")
        self._temps.append(tmp)
        return tmp

    def _force_exit(self, signum):
        # A live group can keep the inherited lock after the launcher dies.
        for pgid in self._pgids:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        signal.signal(signum, signal.SIG_DFL)
        signal.raise_signal(signum)

    def _cancel(self, signum, frame):
        if self._cancelled is not None:
            # Popen may already have forked without returning the new pgid.
            if self._starting:
                self._force_signal = signum
                return
            return self._force_exit(signum)
        self._cancelled = JobCancelled(signum)
        if not self._defer and not self._starting:
            raise self._cancelled

    def run(self, argv, **kwargs):
        """On POSIX the inherited fd retains the lock on launcher crash."""
        if os.name == "nt":
            # The parent owns the byte-range lock for the lifetime of this call.
            return subprocess.run(argv, check=True, **kwargs)
        # Wait until we own the subprocess handle before unwinding on cancellation.
        proc = None
        try:
            self._starting = True
            try:
                proc = subprocess.Popen(argv, pass_fds=(self._lock.fileno(),),
                                        start_new_session=True, **kwargs)
                self._pgids.add(proc.pid)  # setsid makes the child its group leader.
            finally:
                self._starting = False
                if self._force_signal is not None:
                    self._force_exit(self._force_signal)
            if self._cancelled:
                raise self._cancelled
            out, err = proc.communicate()
        except BaseException:
            # Target this attempt's process group only, never other Blender jobs.
            if proc is None:
                raise
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=5)
            except (subprocess.TimeoutExpired, ProcessLookupError):
                pass
            # The leader may have exited first, leaving descendants with the fd.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            raise
        finally:
            if proc is not None:
                self._pgids.discard(proc.pid)
        result = subprocess.CompletedProcess(argv, proc.returncode, out, err)
        result.check_returncode()
        return result


@contextmanager
def job_guard(lock_path=DEFAULT_LOCK, *, work_dir=".", min_disk_bytes=1024*MIB,
              min_memory_bytes=512*MIB, install_sigint: Optional[bool] = None):
    """Reject contention immediately. Use the same dedicated lock path across workers.

    Blender always retains its native Ctrl-C handling during blocking renders.
    Elsewhere SIGINT is guarded by default. SIGTERM is always guarded.
    """
    guard_sigint = "bpy" not in sys.modules and install_sigint is not False
    signals = (signal.SIGINT, signal.SIGTERM) if guard_sigint else (signal.SIGTERM,)
    path = Path(lock_path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path == DEFAULT_LOCK and os.name != "nt":
        info = path.parent.lstat()
        if path.parent.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise JobRejected(f"unsafe lock directory: {path.parent}")
    # Never unlink or replace the locked inode; another opener could lock a new one.
    if path.is_symlink():
        raise JobRejected(f"unsafe lock path: {path}")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "r+", encoding="utf-8") as lock:
        try:
            if os.name == "nt":
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError) as exc:
            raise JobRejected(f"heavy job busy: {path}") from exc
        _check_floors(work_dir, min_disk_bytes, min_memory_bytes)
        job = Job(lock)
        lock.seek(0)
        lock.truncate()
        json.dump(dict(pid=os.getpid(), host=socket.gethostname(), timestamp=time.time()), lock)
        lock.flush()
        handlers = {}
        try:
            for sig in signals:
                handlers[sig] = signal.signal(sig, job._cancel)
            yield job
        finally:
            job._defer = True
            try:
                for tmp in job._temps:
                    tmp.unlink(missing_ok=True)
                lock.truncate(0)
            finally:
                for sig, handler in handlers.items():
                    signal.signal(sig, handler if handler is not None else signal.SIG_DFL)
        if job._cancelled:
            raise job._cancelled


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock-path", type=Path, default=DEFAULT_LOCK)
    parser.add_argument("--work-dir", type=Path, default=Path.cwd())
    parser.add_argument("--min-disk-mib", type=int, default=1024)
    parser.add_argument("--min-memory-mib", type=int, default=512)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("expected -- COMMAND [ARG ...]")
    try:
        with job_guard(args.lock_path, work_dir=args.work_dir,
                       min_disk_bytes=args.min_disk_mib*MIB,
                       min_memory_bytes=args.min_memory_mib*MIB) as job:
            job.run(command)
    except JobCancelled as exc:
        return 128 + exc.signum
    except subprocess.CalledProcessError as exc:
        return exc.returncode if exc.returncode > 0 else 128 - exc.returncode
    except (JobRejected, OSError, ValueError) as exc:
        parser.exit(1, f"job_guard: {exc}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

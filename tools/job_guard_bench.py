#!/usr/bin/env python3
"""K02 admission and real process/signal regressions. No renders or shared locks."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
from job_guard import JobRejected, JobCancelled, available_memory_bytes, job_guard

HERE = Path(__file__).resolve().parent
PYTHON = [sys.executable, "-B", "-S"]
WORKER = """
from pathlib import Path
import signal, sys
sys.path.insert(0, sys.argv[1])
from job_guard import job_guard, JobCancelled
name = sys.argv[2]
try:
    with job_guard(name + ".lock", min_disk_bytes=0, min_memory_bytes=0) as job:
        frame = Path(name + ".png")
        frame.write_bytes(b"complete")
        job.temp_path(frame).write_bytes(b"partial")
        Path(name + ".ready").touch()
        signal.pause()
except JobCancelled as exc:
    sys.exit(128 + exc.signum)
"""


class GuardTests(unittest.TestCase):
    def test_exclusive_subprocess(self):
        code = """
from job_guard import job_guard, JobRejected
import sys
try:
    with job_guard(sys.argv[1], min_memory_bytes=0, min_disk_bytes=0):
        sys.exit("duplicate writer admitted")
except JobRejected:
    pass
"""
        with self.guard() as job:
            job.run([*PYTHON, "-c", code, self.lock], cwd=HERE)
        with self.guard():
            pass

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="studio-guard-")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.lock = self.work / "A.lock"

    def guard(self, disk=0, memory=0, *, install_sigint=None):
        return job_guard(self.lock, work_dir=self.work / "future" / "frames",
                         min_disk_bytes=disk, min_memory_bytes=memory, install_sigint=install_sigint)

    def launch(self, argv, ready):
        worker = subprocess.Popen(argv, cwd=self.work)

        def stop():
            if worker.poll() is None:
                worker.kill()
            worker.wait(timeout=5)

        self.addCleanup(stop)
        deadline = time.monotonic() + 8
        while not (self.work / ready).exists():
            self.assertIsNone(worker.poll(), "worker exited before ready")
            self.assertLess(time.monotonic(), deadline, "worker startup timed out")
            time.sleep(.01)
        return worker

    def worker(self, name):
        return self.launch([*PYTHON, "-c", WORKER, HERE, name], name + ".ready")

    def launcher(self, child):
        return self.launch([*PYTHON, HERE / "job_guard.py", "--lock-path", self.lock,
                            "--min-disk-mib", "0", "--min-memory-mib", "0",
                            "--", *PYTHON, "-c", child], "ready")

    def test_shared_lock_despite_private_scratch(self):
        defaults = set()
        for name in ("workerA", "workerB"):
            scratch = self.work / name
            scratch.mkdir()
            defaults.add(subprocess.check_output(
                [*PYTHON, "-c", "from job_guard import DEFAULT_LOCK; print(DEFAULT_LOCK)"],
                cwd=HERE, env=dict(os.environ, TMPDIR=str(scratch),
                                   TEMP=str(scratch), TMP=str(scratch))))
        self.assertEqual(len(defaults), 1)

    @unittest.skipIf(os.name == "nt", "POSIX signals and inherited lock")
    def test_contention(self):
        worker = self.worker("A")
        owner = json.loads(self.lock.read_text(encoding="utf-8"))
        self.assertEqual((owner["pid"], owner["host"]), (worker.pid, socket.gethostname()))
        self.assertGreater(owner["timestamp"], 0)
        with self.assertRaisesRegex(JobRejected, "busy"), self.guard():
            self.fail("duplicate writer admitted")
        self.assertEqual(json.loads(self.lock.read_text(encoding="utf-8")), owner)

    @unittest.skipIf(os.name == "nt", "POSIX signals and inherited lock")
    def test_crash_recovery(self):
        worker = self.worker("A")
        worker.kill()
        self.assertEqual(worker.wait(timeout=5), -signal.SIGKILL)
        with self.guard() as job:
            self.assertEqual(job.recovered_pid, worker.pid)
            self.assertEqual(json.loads(self.lock.read_text(encoding="utf-8"))["pid"], os.getpid())
        self.assertEqual(self.lock.read_bytes(), b"")

    def test_disk_and_memory_floors(self):
        with self.assertRaisesRegex(JobRejected, "disk"), self.guard(disk=1 << 80):
            self.fail("disk floor ignored")
        with patch("job_guard.available_memory_bytes", return_value=1024):
            with self.assertRaisesRegex(JobRejected, "memory"), self.guard(memory=1025):
                self.fail("memory floor ignored")
            with self.guard(memory=1024):
                pass
        with patch("job_guard.available_memory_bytes", return_value=None):
            with self.assertWarnsRegex(UserWarning, "memory unknown"), self.guard(memory=1):
                pass

    def test_macos_reclaimable_pages(self):
        base = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
                "Pages free: 10.\nPages inactive: 20.\nPages active: 900.\n")
        with patch.object(sys, "platform", "darwin"), patch("job_guard.subprocess.check_output") as vm:
            vm.return_value = base + "Pages purgeable: 4.\nPages speculative: 3.\n"
            self.assertEqual(available_memory_bytes(), 37 * 16384)
            vm.return_value = base
            self.assertEqual(available_memory_bytes(), 30 * 16384)

    def test_preserve_sigint(self):
        def native(signum, frame):
            pass

        previous = signal.signal(signal.SIGINT, native)
        self.addCleanup(signal.signal, signal.SIGINT, previous)
        with self.guard(install_sigint=False):
            self.assertIs(signal.getsignal(signal.SIGINT), native)
        self.assertIs(signal.getsignal(signal.SIGINT), native)
        with patch.dict(sys.modules, bpy=object()):
            for option in (None, True):
                with self.guard(install_sigint=option):
                    self.assertIs(signal.getsignal(signal.SIGINT), native)
        self.assertIs(signal.getsignal(signal.SIGINT), native)

    @unittest.skipIf(os.name == "nt", "POSIX signals and inherited lock")
    def test_second_signal_terminates(self):
        # Acknowledge the first cancellation inside the guard before sending
        # the second signal, so two identical signals cannot coalesce.
        script = """
from pathlib import Path
import signal, sys
sys.path.insert(0, sys.argv[1])
from job_guard import job_guard, JobCancelled
with job_guard("A.lock", min_disk_bytes=0, min_memory_bytes=0, install_sigint=True):
    try:
        signal.raise_signal(int(sys.argv[2]))
    except JobCancelled:
        Path("ready").touch()
        signal.pause()
"""
        for first, second in ((signal.SIGINT, signal.SIGINT), (signal.SIGTERM, signal.SIGTERM),
                              (signal.SIGINT, signal.SIGTERM)):
            with self.subTest(first=first, second=second):
                worker = self.launch([*PYTHON, "-c", script, HERE, str(int(first))], "ready")
                worker.send_signal(second)
                self.assertEqual(worker.wait(timeout=2), -second)
                (self.work / "ready").unlink()

    @unittest.skipIf(os.name == "nt", "POSIX signals and inherited lock")
    def test_checkpoint_and_signal_restoration(self):
        signals = signal.SIGINT, signal.SIGTERM
        previous = list(map(signal.getsignal, signals))
        frame = self.work / "last.png"
        with self.assertRaises(JobCancelled) as caught, self.guard() as job:
            done = job.temp_path(frame)
            done.write_bytes(b"complete")
            os.replace(done, frame)
            job.temp_path(frame).write_bytes(b"partial")
            os.kill(os.getpid(), signal.SIGINT)
        self.assertEqual(caught.exception.signum, signal.SIGINT)
        self.assertEqual(list(map(signal.getsignal, signals)), previous)
        self.assertEqual(frame.read_bytes(), b"complete")
        self.assertFalse(list(self.work.glob("*.tmp.*")))
        with self.guard():
            pass

    @unittest.skipIf(os.name == "nt", "POSIX signals and inherited lock")
    def test_concurrent_isolation(self):
        # Independent admission groups deliberately share one scratch directory.
        a, b = self.worker("A"), self.worker("B")
        foreign = self.work / "foreign.tmp.png"
        foreign.write_bytes(b"other")
        a.send_signal(signal.SIGINT)
        self.assertEqual(a.wait(timeout=5), 130)
        self.assertIsNone(b.poll())
        self.assertFalse(list(self.work.glob("A.tmp.*")))
        self.assertEqual(len(list(self.work.glob("B.tmp.*"))), 1)
        b.terminate()
        self.assertEqual(b.wait(timeout=5), 143)
        self.assertEqual(list(self.work.glob("*.tmp.*")), [foreign])
        for name in ("A.png", "B.png"):
            self.assertEqual((self.work / name).read_bytes(), b"complete")

    @unittest.skipIf(os.name == "nt", "POSIX signals and inherited lock")
    def test_launcher_cancels_child(self):
        launcher = self.launcher("""
from pathlib import Path
import signal
def stopped(*args):
    Path('stopped').touch()
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stopped)
signal.alarm(10)
Path('ready').touch()
signal.pause()
""")
        launcher.terminate()
        self.assertEqual(launcher.wait(timeout=8), 143)
        self.assertTrue((self.work / "stopped").is_file())
        with self.guard():
            pass

    @unittest.skipIf(os.name == "nt", "POSIX signals and inherited lock")
    def test_second_signal_kills_stubborn_group(self):
        # Both processes inherit the lock. The leader ignores TERM and its
        # child acknowledges it without exiting, so the two signals cannot merge.
        launcher = self.launcher("""
from pathlib import Path
import os, signal
signal.signal(signal.SIGTERM, signal.SIG_IGN)
Path('group').write_text(str(os.getpgrp()), encoding='utf-8')
if not os.fork():
    signal.signal(signal.SIGTERM, lambda *_: Path('term').touch())
    Path('ready').touch()
signal.alarm(12)
while True:
    signal.pause()
""")
        pgid = int((self.work / "group").read_text(encoding="utf-8"))
        self.assertNotEqual(pgid, os.getpgrp())
        try:
            launcher.terminate()
            deadline = time.monotonic() + 3
            while not (self.work / "term").exists():
                self.assertLess(time.monotonic(), deadline, "group missed first TERM")
                time.sleep(.01)
            with self.assertRaisesRegex(JobRejected, "busy"), self.guard():
                self.fail("lock released during TERM grace period")
            launcher.send_signal(signal.SIGINT)
            self.assertEqual(launcher.wait(timeout=2), -signal.SIGINT)
            deadline = time.monotonic() + 2
            while True:
                try:
                    os.killpg(pgid, 0)
                except ProcessLookupError:
                    break
                self.assertLess(time.monotonic(), deadline, "stubborn group survived")
                time.sleep(.01)
            with self.guard():
                pass
            self.assertEqual(self.lock.read_bytes(), b"")
        finally:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    @unittest.skipIf(os.name == "nt", "POSIX signals and inherited lock")
    def test_dead_launcher_with_live_child(self):
        launcher = self.launcher("""
from pathlib import Path
import time
deadline = time.monotonic() + 10
Path('ready').touch()
while not Path('finish').exists() and time.monotonic() < deadline:
    time.sleep(.01)
""")
        launcher.kill()
        self.assertEqual(launcher.wait(timeout=5), -signal.SIGKILL)
        try:
            with self.assertRaisesRegex(JobRejected, "busy"), self.guard():
                self.fail("admitted a second worker while the first was alive")
        finally:
            (self.work / "finish").touch()
        deadline = time.monotonic() + 5
        while True:
            try:
                with self.guard() as job:
                    self.assertEqual(job.recovered_pid, launcher.pid)
                break
            except JobRejected:
                self.assertLess(time.monotonic(), deadline, "child held lock after exit")
                time.sleep(.01)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    unittest.main(argv=[sys.argv[0]])

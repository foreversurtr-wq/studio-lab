"""Pavilion Unfold. Print both picture-locked PCM24 mixes and their discrete stems."""
import argparse
from hashlib import sha256
import json
from math import cos, sqrt
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import wave

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scene
from scene import FPS, FRAMES, MODES, ROOT, WORK, require

sys.path.insert(0, str(ROOT / 'collections/audio'))
import foley_lib as lib
from foley import RATE, TAU, band_noise, event_sample, place_take, smooth_ramp
import mixer
import spatial_ir

OUT = WORK / 'audio'
SAMPLES = event_sample(FRAMES, FPS)
D2 = 73.4162


def inputs():
    modules = ('audio/foley', 'audio/foley_lib', 'audio/mixer', 'audio/spatial_ir',
               'edit/cuts', 'animation/choreography', 'animation/expressive')
    files = [HERE/'scene.py', HERE/'sound.py', *(ROOT/'collections'/(m+'.py') for m in modules)]
    return {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest() for p in files}


def drone():
    """An open fifth in D, with a slowly beating upper octave as the light emerges."""
    t = np.arange(SAMPLES) / RATE
    p = TAU * D2 * t
    arc = smooth_ramp(t / 4.8)
    low = .060 * np.sin(p) + .030 * np.sin(1.5*p+.3) + .018 * np.sin(2*p+.1)
    return np.column_stack([
        low + arc * (.013 * np.sin(4*p+drift*t) + .008 * np.sin(6*p+drift*t))
        for drift in (-.91, 1.1)])


def chime(hz, weight):
    """A split, slightly inharmonic bell, with the thump of its timber mounting."""
    t = np.arange(round(1.8 * RATE)) / RATE
    p = TAU * hz * t
    voice = np.sin(p) + .23 * np.sin(1.003*p) + .19 * np.sin(2.007*p) * np.exp(-t/.24)
    body = np.sin(TAU * ((107 - 34*weight)*t + .54*(1 - np.exp(-37*t))))
    return smooth_ramp(t/.003) * smooth_ramp((t[-1]-t)/.12) * (
        .096 * voice * np.exp(-t/.31) + (.06 + .1*weight) * body * np.exp(-t/.10))


def strike(material, force, seed, speed, seconds):
    # Stretch the small test contacts into the darker register of the dome.
    raw = lib.materialize_contact(material, force, seed=seed, duration_s=seconds*speed)
    x = np.arange(round(seconds*RATE)) * speed
    return np.interp(x, np.arange(len(raw)), raw)


def hinge(angles, weight, seed):
    """Index gear chatter by travel, including the short movement on recoil."""
    distance = np.r_[0., np.cumsum(np.abs(np.diff(angles)))]
    distance /= abs(angles[-1] - angles[0])
    ticks = np.arange(SAMPLES) / (RATE/FPS)
    phase = TAU * 39 * np.interp(ticks, np.arange(FRAMES), distance)
    speed = np.interp(ticks, np.arange(FRAMES-1)+.5, np.diff(distance)*FPS, left=0., right=0.)
    rng = np.random.default_rng(seed)
    grating = .008 * band_noise(SAMPLES, 145, 890-350*weight, RATE, rng)
    grating += .004 * band_noise(SAMPLES, 900, 4100, RATE, rng)
    return grating * (.4+.6*np.maximum(np.cos(phase), 0.)) * np.sqrt(speed)


def performance(mode):
    stems = {k: np.zeros((SAMPLES, 2)) for k in ('Timber', 'Pins', 'Glass', 'Bells')}
    stems['Drone'] = drone()
    marks = scene.events(mode)
    require(len(marks) == 12, 'Expected 12 mechanisms')
    angles = np.array([scene.angles(mode, frame) for frame in range(FRAMES)])
    rows = []
    # Flat tick on D in the control. Answer the descending pentatonic call
    # an octave lower as the heavier tier takes over.
    notes = (38, 36, 31, 33, 36, 33, 31, 28, 24, 28, 19, 24)
    for mark in marks:
        i = mark['index']
        start, lock = (event_sample(mark[k], FPS) for k in ('start_frame', 'lock_frame'))
        mass, speed = mark['mass_kg'], mark['impact_mps']
        require(.6 <= mass <= 6 and speed > 0 and 0 <= start < lock < SAMPLES, mark)
        # Compressed kinetic energy preserves softer transients in the light tier.
        energy = .5 * mass * speed**2
        force = .45 + .42 * sqrt(energy / (energy + 2.))
        weight = (sqrt(mass) - sqrt(.6)) / (sqrt(6) - sqrt(.6))
        pan = .58 * cos(mark['azimuth'])
        seed = 8420 + 4*i
        hz = D2 * 2**((notes[i] if mode == scene.CINEMA else 24)/12)
        wood = strike('wood', force, seed, .93-.32*weight, .29)
        brass = strike('brass_metal', force, seed+1, .72-.22*weight, .16)
        glass = strike('glass', force, seed+2, .65-.18*weight, .72)
        for bus, at, take, gain in (
                ('Timber', start, wood, .78),
                ('Timber', 0, hinge(angles[:, i], weight, seed+3), force),
                ('Pins', lock, brass, .69),
                ('Glass', lock, glass, .24),
                ('Bells', lock, chime(hz, weight), .66+.55*force)):
            place_take(stems[bus], at, take, gain=gain, pan=pan, source_kind='temp_sketch')
        rows.append(dict(mark, start_sample=start, lock_sample=lock, force=force, pan=pan,
                         seed=seed, bell_hz=hz))
    return stems, rows


def onsets(pins):
    """Recover the isolated attacks from printed samples without consulting the cue sheet."""
    # Each dry strike decays within 160 ms. Merge threshold crossings separated
    # by under 20 ms, leaving the long modal and room tails on their own stems.
    active = np.flatnonzero(np.max(np.abs(pins), axis=1) > .001)
    return active[np.diff(active, prepend=-RATE) > .02*RATE]


def print_mix(stage, mode, room):
    stems, events = performance(mode)
    mix = mixer.mix_session(stems, events=events, ir=room['ir'], fade_in_s=.12, fade_out_s=.36,
                            send_gains=dict(Timber=1., Pins=1.35, Glass=1.75, Bells=1.5, Drone=.7))
    # Use one linear trim, including on the shared return, to preserve nullability.
    path = stage / (mode + '.wav')
    lib.write_pcm24(path, mix['master'])
    reference = mixer.measure_loudness(path)
    trim = min(-18 - reference['integrated_lufs'],
               -2.7 - max(mix['master_true_peak_dbtp'], reference['true_peak_dbtp']))
    gain = 10**(trim/20)
    lib.write_pcm24(path, gain * mix['master'])
    with wave.open(str(path), 'rb') as w:
        require(w.getparams()[:4] == (2, 3, 48000, 288000), w.getparams())
    data = path.read_bytes()
    pcm = lib.decode_wav(data)
    levels = mixer.measure_loudness(path)
    peak = mixer.true_peak_dbtp(pcm)
    clipped = int(np.count_nonzero(np.abs(pcm) >= 1 - 2**-23))
    require(pcm.shape == (SAMPLES, 2) and SAMPLES == FRAMES*2000 and not clipped and
            -19.5 <= levels['integrated_lufs'] <= -16.5 and
            max(peak, levels['true_peak_dbtp']) <= -2, (mode, levels, peak, clipped))

    stem_files = {}
    residual = -pcm
    for bus, signal in mix['stems'].items():
        file = stage / f'{mode}_{bus}.wav'
        lib.write_pcm24(file, gain * signal)
        raw = file.read_bytes()
        stem_files[file.name] = sha256(raw).hexdigest()
        stem = lib.decode_wav(raw)
        residual += stem
        if bus == 'Pins':
            attacks = onsets(stem)
        if bus == 'Space':
            require(np.mean(stem**2) > .002*np.mean(pcm**2), 'Missing room return')
    error = float(np.max(np.abs(residual)))
    require(error < 5e-7, (mode, 'Stem sum', error))
    frames = [m['lock_frame'] for m in scene.events(mode)]
    require(len(attacks) == 12 and np.all(np.abs(attacks - np.array(frames)*2000) < 24),
            (mode, 'Lock mismatch', frames, attacks))
    # Each attack must also cut through the complete mix. Compare first-difference
    # energy in the 8 ms on either side of the strike to suppress the drone.
    contrast = []
    for f in frames:
        at, width = event_sample(f, FPS), round(.008*RATE)
        before = np.diff(pcm[at-width:at], axis=0)
        after = np.diff(pcm[at:at+width], axis=0)
        contrast.append(float(10*np.log10(np.mean(after**2) / np.mean(before**2))))
    require(min(contrast) > 9, (mode, 'Masked strike', contrast))
    return dict(**levels, rate=RATE, samples=SAMPLES, sha256=sha256(data).hexdigest(),
                clipped_samples=clipped, disk_stem_sum_max_error=error, trim_db=trim,
                master_true_peak_dbtp=peak, lock_frames=frames, pin_onset_samples=attacks.tolist(),
                min_attack_contrast_db=min(contrast),
                events=events, stems=stem_files, send_gains=mix['send_gains'])


def build(stage):
    pins = inputs()
    room = spatial_ir.render_spatial_ir('stone_pavilion_hall', (15, 10, 4), (15, 4, 1.6),
                                        include_direct=False, rate=RATE)
    full = spatial_ir.render_spatial_ir('stone_pavilion_hall', (15, 10, 4), (15, 4, 1.6),
                                        include_direct=True, rate=RATE)
    d_idx = round(full['direct_delay_s'] * RATE)
    require(room['meta']['include_direct'] is False and room['meta']['time_origin'] == 'direct_arrival',
            'Expected direct-arrival send IR')
    require(not room['ir'][:RATE//200].any(), 'Direct sound in parallel room send')
    require(np.max(np.abs(full['ir'][d_idx-2:d_idx+3])) > .1, 'Expected direct spike in full IR control')
    require(np.max(np.abs(room['ir'][d_idx-2:d_idx+3])) < .25 * np.max(np.abs(full['ir'][d_idx-2:d_idx+3])),
            'Unshifted direct spike leaked into parallel room send')
    report = {mode: print_mix(stage, mode, room) for mode in MODES}
    cad, cinema = (np.diff(report[m]['pin_onset_samples']) / 2000 for m in MODES)
    require(cad.std() < .01 and cinema.std() > 1., 'Expected straight vs golden lock intervals')
    require(pins == inputs(), 'Source changed during mix')
    report.update(inputs=pins, room=room['meta'], eyring_rt60=room['eyring_rt60'],
                  source_kind='Procedural foley sketches and original modal score')
    (stage/'mix.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', help='Check both mixes in a temporary folder')
    args = parser.parse_args()
    if not args.test:
        OUT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=None if args.test else OUT) as temp:
        stage = Path(temp)
        report = build(stage)
        if not args.test:
            for path in stage.glob('*.wav'):
                path.replace(OUT/path.name)
            (stage/'mix.json').replace(OUT/'mix.json')
    for mode in MODES:
        print('PASS', mode, json.dumps({k: v for k, v in report[mode].items()
                                        if k not in ('events', 'stems', 'send_gains')}))


if __name__ == '__main__':
    main()

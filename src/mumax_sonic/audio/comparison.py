"""Repeatable synthetic A/B controls. No device is opened during preparation."""
from dataclasses import replace
from time import monotonic

from ..attention import Attention
from ..mapping import map_sample
from ..sources.synthetic import make_sample

SECONDS = 4
FPS = 30
GAIN = 0.04
BUDGET = 2
REFERENCE = 1.0


def prepare(case):
    """One immutable control track for both passes, independent of timbre."""
    if case not in ('single', 'pair', 'focus'):
        raise ValueError('unknown comparison scene')
    frames = []
    for i in range(FPS * SECONDS):
        fraction = i / (FPS * SECONDS - 1)
        sample = make_sample('moving' if case == 'single' else 'signed_pair', i / FPS * 1e-9, i)
        if case == 'focus':
            attention = Attention(center=(-0.45 + 0.90 * fraction, 0), radius=0.40)
        else:
            attention = Attention(radius=1.5)
        frames.append(map_sample(sample, attention, budget=BUDGET, master_gain=GAIN,
                                 strength_reference=REFERENCE))
    return tuple(frames)


def compare(case, candidate, engine, config, cancel, notify):
    """Run outside Tk. Stop interrupts playback and the gap, including a pending open."""
    if candidate not in ('reduced', 'contrast'):
        raise ValueError('unknown candidate')
    frames = prepare(case)
    for label, timbre in [('A', 'baseline'), ('B', candidate)]:
        if cancel.is_set():
            return
        try:
            if engine is not None:
                notify(f'{label} · 正在开启设备…')
                engine.open(replace(config, timbre=timbre))
            start = monotonic()
            for i, frame in enumerate(frames):
                if cancel.is_set():
                    return
                if i % FPS == 0:
                    notify(f'{label} · 剩余 {SECONDS - i // FPS} 秒')
                if engine is not None:
                    engine.update(frame)
                if cancel.wait(max(0, start + (i + 1) / FPS - monotonic())):
                    return
        finally:
            if engine is not None:
                try:
                    engine.stop()
                finally:
                    engine.close()
        if label == 'A':
            notify('间隔静音 · 即将播放 B')
            if cancel.wait(0.7):
                return

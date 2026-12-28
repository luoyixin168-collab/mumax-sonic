"""Numerical and control checks only. Listening results belong to people."""
import math
from threading import Event

import numpy as np
import pytest

from mumax_sonic.audio import AudioConfig, AudioEngine, comparison, openal
from test_audio import _FakeOpenAL


@pytest.mark.parametrize('sign,base', [(1, 220), (-1, 330)])
def test_carriers_and_harmonic_ratios(sign, base):
    assert AudioConfig().timbre == 'baseline'
    for name, harmonic, ratio in [('baseline', 2, 0.38), ('reduced', 2, 0.08),
                                  ('contrast', 2 if sign > 0 else 3, 0.30)]:
        pcm, rate = openal._tone_pcm(sign, name)
        if name == 'baseline':
            assert bytes(pcm) == bytes(openal._tone_pcm(sign)[0])
        signal = np.asarray(pcm) / 32767
        assert len(signal) == rate // 10
        assert np.max(np.abs(signal)) <= 0.8
        assert np.sqrt(np.mean(signal ** 2)) == pytest.approx(0.25, abs=1e-5)
        spectrum = np.abs(np.fft.rfft(signal))
        fundamental = base // 10
        assert spectrum.argmax() == fundamental
        spectrum /= spectrum[fundamental]
        assert spectrum[harmonic * fundamental] == pytest.approx(ratio, abs=1e-5)
        spectrum[[fundamental, harmonic * fundamental]] = 0
        assert max(spectrum) < 1e-5


def test_candidate_reaches_openal_buffers(tmp_path, monkeypatch):
    fake = _FakeOpenAL()
    dll = tmp_path / 'mock.dll'
    dll.touch()
    monkeypatch.setattr(openal, '_load_openal', lambda path: fake)
    buffers = []
    fake.alBufferData.callback = lambda *args: buffers.append(openal.ctypes.string_at(args[2], args[3]))
    engine = AudioEngine()
    try:
        engine.open(AudioConfig(dll_path=str(dll), timbre='contrast'))
        assert buffers == [bytes(openal._tone_pcm(sign, 'contrast')[0]) for sign in (-1, 1)]
    finally:
        engine.close()


def test_attention_changes_gain_without_moving_or_renormalizing_pair():
    single = comparison.prepare('single')
    assert all(len(frame.sources) == 1 for frame in single)
    assert single[0].sources[0].position != single[-1].sources[0].position
    pair = comparison.prepare('pair')
    focus = comparison.prepare('focus')
    expected = 0.04 / 2 * math.sqrt(0.70)
    for sign in (-1, 1):
        def source(frame):
            return next(s for s in frame.sources if s.sign == sign)
        assert all(source(f).gain == pytest.approx(expected) for f in pair)
        assert source(pair[0]).position[0] * sign < 0
        assert all(source(f).position == source(pair[0]).position for f in focus)
        loud, quiet = (0, -1) if sign > 0 else (-1, 0)
        assert source(focus[loud]).gain == pytest.approx(expected)
        assert source(focus[quiet]).gain == pytest.approx(expected * 0.15)


@pytest.mark.parametrize('case', ['single', 'pair', 'focus'])
@pytest.mark.parametrize('candidate', ['reduced', 'contrast'])
def test_identical_tracks_and_duration(case, candidate, monkeypatch):
    now = 0.0
    tracks = {}
    durations = []

    class Clock(Event):
        def wait(self, delay):
            nonlocal now
            now += delay
            return self.is_set()

    class Device:
        def open(self, config):
            self.started = now
            self.frames = tracks[config.timbre] = []

        def update(self, frame):
            self.frames.append(frame)

        def stop(self):
            durations.append(now - self.started)

        def close(self):
            pass

    monkeypatch.setattr(comparison, 'monotonic', lambda: now)
    comparison.compare(case, candidate, Device(), AudioConfig(), Clock(), lambda message: None)
    assert list(tracks) == ['baseline', candidate]
    assert tracks['baseline'] == tracks[candidate]
    assert len(tracks[candidate]) == 120
    assert durations == pytest.approx([4, 4])


@pytest.mark.parametrize('interrupt', ['open', 'update', 'gap'])
def test_stop_prevents_candidate_and_releases_device(interrupt):
    cancel = Event()
    calls = []

    class Device:
        def open(self, config):
            calls.append(config.timbre)
            if interrupt == 'open':
                cancel.set()

        def update(self, frame):
            calls.append('frame')
            if interrupt == 'update':
                cancel.set()

        def stop(self):
            calls.append('stop')

        def close(self):
            calls.append('close')

    def notify(message):
        if interrupt == 'gap' and '间隔' in message:
            cancel.set()

    comparison.compare('pair', 'contrast', Device(), AudioConfig(), cancel, notify)
    assert calls[0] == 'baseline' and 'contrast' not in calls
    assert calls[-2:] == ['stop', 'close']
    assert calls.count('frame') == {'open': 0, 'update': 1, 'gap': 120}[interrupt]

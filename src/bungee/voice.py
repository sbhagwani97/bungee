from __future__ import annotations

import threading
import time
from typing import Callable

import numpy as np
import sounddevice as sd
from pynput import keyboard


class LocalTranscriber:
    """Lazy-loaded offline faster-whisper speech-to-text engine."""

    def __init__(self, model_size: str = "base.en", language: str | None = "en") -> None:
        self.model_size = model_size
        self.language = language
        self._model = None
        self._lock = threading.Lock()

    def load(self) -> None:
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel

                self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")

    def transcribe(self, audio_f32: np.ndarray, sample_rate: int = 16000) -> str:
        if audio_f32.size < int(sample_rate * 0.2):
            return ""
        self.load()
        assert self._model is not None
        segments, _info = self._model.transcribe(
            audio_f32,
            language=self.language,
            beam_size=1,
            vad_filter=True,
        )
        return " ".join(seg.text.strip() for seg in segments).strip()


class PushToTalkRecorder:
    """Records 16kHz mono float32 audio while push-to-talk is held."""

    def __init__(
        self,
        sample_rate: int = 16000,
        on_level: Callable[[list[float], float], None] | None = None,
        bands: int = 14,
    ) -> None:
        self.sample_rate = sample_rate
        self._on_level = on_level
        self._bands = max(4, bands)
        self._last_level_emit = 0.0
        self._frames: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
        self._recording = False
        self._lock = threading.Lock()

    @property
    def is_recording(self) -> bool:
        return self._recording

    def start(self) -> bool:
        with self._lock:
            if self._recording:
                return False
            self._frames = []
            self._last_level_emit = 0.0
            self._stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="float32",
                blocksize=512,
                callback=self._callback,
            )
            self._stream.start()
            self._recording = True
            return True

    def _callback(self, indata: np.ndarray, _frames: int, _time_info, _status) -> None:
        if not self._recording:
            return
        chunk = indata.copy()
        self._frames.append(chunk)
        if self._on_level is not None:
            now = time.monotonic()
            if now - self._last_level_emit >= 0.032:
                self._last_level_emit = now
                samples = chunk.reshape(-1)
                rms = float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0
                # Compute simple vocal-band FFT energy buckets (120Hz..3800Hz)
                if samples.size >= 64:
                    windowed = samples * np.hanning(samples.size)
                    spec = np.abs(np.fft.rfft(windowed))
                    freqs = np.fft.rfftfreq(samples.size, d=1.0 / self.sample_rate)
                    lo = int(np.searchsorted(freqs, 120.0))
                    hi = max(lo + self._bands, int(np.searchsorted(freqs, 3800.0)))
                    band_slice = spec[lo:min(hi, spec.size)]
                    if band_slice.size >= self._bands:
                        edges = np.linspace(0, band_slice.size, self._bands + 1, dtype=int)
                        levels = []
                        for i in range(self._bands):
                            seg = band_slice[edges[i]:max(edges[i] + 1, edges[i + 1])]
                            val = float(np.mean(seg)) / 6.0
                            levels.append(round(min(1.0, max(0.04, val)), 3))
                    else:
                        norm = min(1.0, max(0.04, rms * 10.0))
                        levels = [round(norm, 3)] * self._bands
                else:
                    norm = min(1.0, max(0.04, rms * 10.0))
                    levels = [round(norm, 3)] * self._bands
                try:
                    self._on_level(levels, round(min(1.0, rms * 12.0), 3))
                except Exception:
                    pass

    def stop(self) -> np.ndarray:
        with self._lock:
            if not self._recording:
                return np.zeros(0, dtype=np.float32)
            self._recording = False
            if self._stream is not None:
                try:
                    self._stream.stop()
                    self._stream.close()
                finally:
                    self._stream = None
            if not self._frames:
                return np.zeros(0, dtype=np.float32)
            return np.concatenate(self._frames, axis=0).reshape(-1)


class HotkeyController:
    """Global Windows hotkey listener for push-to-talk and double-Esc emergency stop."""

    def __init__(
        self,
        hotkey: str,
        *,
        on_ptt_start: Callable[[], None],
        on_ptt_stop: Callable[[], None],
        on_emergency_stop: Callable[[], None],
    ) -> None:
        self.hotkey = hotkey.lower()
        self.on_ptt_start = on_ptt_start
        self.on_ptt_stop = on_ptt_stop
        self.on_emergency_stop = on_emergency_stop

        self._ctrl_down = False
        self._ptt_active = False
        self._last_esc_time = 0.0
        self._listener: keyboard.Listener | None = None

    def start(self) -> None:
        self._listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
        self._listener.daemon = True
        self._listener.start()

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    def _is_ctrl(self, key) -> bool:
        return key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r)

    def _on_press(self, key) -> None:
        if key == keyboard.Key.esc:
            now = time.monotonic()
            if now - self._last_esc_time <= 0.8:
                self._last_esc_time = 0.0
                self.on_emergency_stop()
            else:
                self._last_esc_time = now
            return

        if self.hotkey == "right_alt":
            if key == keyboard.Key.alt_r and not self._ptt_active:
                self._ptt_active = True
                self.on_ptt_start()
            return

        # Default: ctrl+space
        if self._is_ctrl(key):
            self._ctrl_down = True
        elif key == keyboard.Key.space and self._ctrl_down and not self._ptt_active:
            self._ptt_active = True
            self.on_ptt_start()

    def _on_release(self, key) -> None:
        if self.hotkey == "right_alt":
            if key == keyboard.Key.alt_r and self._ptt_active:
                self._ptt_active = False
                self.on_ptt_stop()
            return

        if self._is_ctrl(key):
            self._ctrl_down = False
            if self._ptt_active:
                self._ptt_active = False
                self.on_ptt_stop()
        elif key == keyboard.Key.space and self._ptt_active:
            self._ptt_active = False
            self.on_ptt_stop()


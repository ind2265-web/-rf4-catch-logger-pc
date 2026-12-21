# -*- coding: utf-8 -*-
"""알림음 기록 · (예비) ‘띠링~’ 0ms 합성.

- v1.4.2 부터 다섯 가지 알림음(🐶 순대 멍! 기본 · 🐾 아기 강아지 · 🧸 삑삑이 인형 ·
  🔔 띠링 · 🎮 레트로 코인)은 대시보드(브라우저 Web Audio)가 미리 불러 둔 버퍼 /
  합성음으로 즉시 재생한다. 이 모듈은 재생 요청 기록(events)과 음량별 WAV 캐시를
  유지해 테스트·통계가 어느 환경에서도 같게 동작하게 한다.
- 외부 파일 없이 파이썬으로 C6 → E6 두 음(WAV 16-bit PCM)을 합성한다.
- 음량(0~100%)은 WAV 파형의 진폭에 미리 반영해 음량별 WAV 를 캐시한다.
- Windows: play_audio=True 인 예비 경로에서만 `winsound.PlaySound(wav파일, SND_FILENAME | SND_ASYNC)` 로 재생.
  (Win32 PlaySound 는 SND_MEMORY 와 SND_ASYNC 를 함께 쓸 수 없어, 캐시 폴더에 WAV 파일을
  한 번 써 두고 비동기로 재생한다. 새 소리가 이전 소리를 바로 덮는다.)
- 리눅스(테스트)에서는 소리를 내지 않고 호출 기록만 남긴다.
"""
from __future__ import annotations

import io
import math
import os
import queue
import struct
import tempfile
import threading
import time
import wave

try:
    import winsound  # type: ignore
except Exception:  # pragma: no cover - non-Windows
    winsound = None

# v1.4.2 알림음 종류 — 대시보드 #soundDlg · web/assets 의 mp3 8종 + Web Audio 합성 2종
#   🐶 강아지 소리: woof(기본) · puppy · squeak
#   🗣️ 사람 소리  : voice-yeongcha · voice-joasseo · voice-fish-on · voice-nice-catch · voice-big-one
#   🔔 기본 알림음 : ding(띠링) · coin(레트로 코인)
SOUND_TYPES = (
    "woof", "puppy", "squeak",
    "voice-yeongcha", "voice-joasseo", "voice-fish-on", "voice-nice-catch", "voice-big-one",
    "ding", "coin",
)
DEFAULT_SOUND_TYPE = "woof"
_SOUND_TYPE_ALIASES = {
    "chime": "ding", "bell": "ding", "retro": "coin", "dog": "woof",
    "puppy_woof": "puppy", "plush": "squeak",
    "yeongcha": "voice-yeongcha", "joasseo": "voice-joasseo",
    "fish-on": "voice-fish-on", "fishon": "voice-fish-on",
    "nice-catch": "voice-nice-catch", "nicecatch": "voice-nice-catch",
    "big-one": "voice-big-one", "bigone": "voice-big-one",
}


def clean_sound_type(v):
    """저장·전송된 알림음 종류 → 정식 id (모르는 값이면 None — 현재 값 유지용)."""
    s = str(v or "").strip().lower()
    s = _SOUND_TYPE_ALIASES.get(s, s)
    return s if s in SOUND_TYPES else None


def normalize_sound_type(v) -> str:
    """저장·전송된 알림음 종류 → 정식 id (모르면 기본 'woof')."""
    return clean_sound_type(v) or DEFAULT_SOUND_TYPE


SAMPLE_RATE = 44100
DURATION = 0.50
NOTES = [
    # (주파수 Hz, 시작 초, 길이 초, 음량)
    (1046.5, 0.0, 0.16, 0.50),   # C6
    (1318.5, 0.11, 0.28, 0.52),  # E6
]


def _envelope_rel(t: float, dur: float) -> float:
    """4ms 램프인 → 지수 감쇠 (웹앱 playCatchChime 과 같은 모양)."""
    if t < 0 or t > dur:
        return 0.0
    if t < 0.004:
        return math.exp(math.log(0.0001) + (math.log(1.0) - math.log(0.0001)) * (t / 0.004))
    x = (t - 0.004) / max(1e-6, dur - 0.004)
    return math.exp(math.log(1.0) + (math.log(0.0001) - math.log(1.0)) * x)


_FLOAT_CACHE = None
_FLOAT_LOCK = threading.Lock()


def _base_samples():
    """음량 1.0 기준 float 샘플(list) — 한 번만 계산해서 캐시."""
    global _FLOAT_CACHE
    with _FLOAT_LOCK:
        if _FLOAT_CACHE is not None:
            return _FLOAT_CACHE
        n = int(SAMPLE_RATE * DURATION)
        buf = [0.0] * n
        for freq, at, dur, vol in NOTES:
            start = int(at * SAMPLE_RATE)
            length = int(dur * SAMPLE_RATE)
            for i in range(length):
                t = i / SAMPLE_RATE
                env = _envelope_rel(t, dur) * vol
                if env == 0.0:
                    continue
                ph = 2.0 * math.pi * freq * t
                # sine + triangle(0.22) + 2배음 sine(0.16)
                tri = (2.0 / math.pi) * math.asin(math.sin(ph))
                w = math.sin(ph) + 0.22 * tri + 0.16 * math.sin(2.0 * ph)
                idx = start + i
                if idx < n:
                    buf[idx] += w * env
        # 전체 진폭 정규화 (최대 음량 100% × 1.15 배율에서도 클리핑 없이 0.92)
        peak = max(1e-9, max(abs(v) for v in buf))
        gain = 0.80 / peak
        _FLOAT_CACHE = [v * gain for v in buf]
        return _FLOAT_CACHE


def build_wav_bytes(volume: int = 100) -> bytes:
    """음량(0~100)을 진폭에 반영한 WAV 바이트."""
    vol = max(0, min(100, int(volume)))
    scale = (vol / 100.0) * 1.15  # 게임 소리 위로도 또렷하게
    samples = _base_samples()
    frames = bytearray()
    for v in samples:
        s = v * scale
        if s > 1.0:
            s = 1.0
        elif s < -1.0:
            s = -1.0
        frames += struct.pack("<h", int(round(s * 32767.0)))
    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(bytes(frames))
    return bio.getvalue()


class ChimePlayer:
    """백그라운드 스레드에서 알림음 재생 요청을 처리(기록 + 음량별 WAV 캐시).

    play_audio=True 이면 Windows 에서 직접 winsound 로 ‘띠링~’ 을 재생한다(예비 경로).
    기본값 False — v1.4.2 부터 대시보드(브라우저 Web Audio)가 다섯 가지 소리를 재생한다.
    """

    def __init__(self, on_log=None, cache_dir: str | None = None, play_audio: bool = False):
        self._queue: "queue.Queue" = queue.Queue(maxsize=8)
        self._cache = {}       # volume → WAV bytes
        self._paths = {}       # volume → WAV 파일 경로
        self._lock = threading.RLock()
        self._stop = False
        self.play_audio = bool(play_audio)
        self.played = 0
        self.last_played_at = 0.0
        self.events = []       # 테스트용 재생 기록 [{at, volume, type}]
        self.on_log = on_log
        self.cache_dir = cache_dir or os.path.join(tempfile.gettempdir(), "rf4-catch-logger-pc-chime")
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
        except Exception:
            self.cache_dir = tempfile.gettempdir()
        # 기본 음량(100%)은 미리 만들어 둔다
        self._wav(100)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _wav(self, volume: int) -> bytes:
        vol = max(0, min(100, int(volume)))
        with self._lock:
            data = self._cache.get(vol)
            if data is None:
                data = build_wav_bytes(vol)
                self._cache[vol] = data
            return data

    def _wav_path(self, volume: int) -> str:
        vol = max(0, min(100, int(volume)))
        with self._lock:
            p = self._paths.get(vol)
            if p and os.path.exists(p):
                return p
            data = self._wav(vol)
            path = os.path.join(self.cache_dir, f"chime_{vol}.wav")
            try:
                if not os.path.exists(path) or os.path.getsize(path) != len(data):
                    tmp = path + ".tmp"
                    with open(tmp, "wb") as f:
                        f.write(data)
                    os.replace(tmp, path)
            except Exception:
                return ""
            self._paths[vol] = path
            return path

    def play(self, volume: int = 100, sound_type: str = "ding"):
        """즉시 재생 요청 (논블로킹). v1.4.2: sound_type = woof · puppy · squeak · ding · coin."""
        vol = max(0, min(100, int(volume)))
        if vol <= 0:
            return
        stype = normalize_sound_type(sound_type)
        try:
            self._queue.put_nowait((vol, stype))
        except queue.Full:
            pass

    def preview(self, volume: int = 100, sound_type: str = "ding"):
        self.play(volume, sound_type)

    def _loop(self):
        while not self._stop:
            try:
                item = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                break
            vol, stype = item if isinstance(item, tuple) else (int(item), "ding")
            self._play_now(vol, stype)

    def _play_now(self, vol: int, sound_type: str = "ding"):
        self.played += 1
        self.last_played_at = time.time()
        self.events.append({"at": self.last_played_at, "volume": vol, "type": sound_type})
        self.events = self.events[-50:]
        path = self._wav_path(vol)
        if winsound is not None and self.play_audio:
            try:
                if path:
                    # SND_FILENAME + SND_ASYNC: 즉시 반환하고 재생은 Windows 가 비동기로 함
                    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            except Exception as e:
                if self.on_log:
                    try:
                        self.on_log(f"알림음 재생 실패: {e}", "warn")
                    except Exception:
                        pass

    def warm(self, volumes):
        for v in volumes:
            try:
                self._wav(v)
            except Exception:
                pass

    def close(self):
        self._stop = True
        try:
            self._queue.put_nowait(None)
        except Exception:
            pass

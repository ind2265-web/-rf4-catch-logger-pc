# -*- coding: utf-8 -*-
"""알림음 재생 · WAV 합성/캐시 · Windows(.exe) winsound 직접 재생.

- v1.4.2 부터 다섯 가지 알림음(🐶 순대 멍! 기본 · 🐾 아기 강아지 · 🧸 삑삑이 인형 ·
  🔔 띠링 · 🎮 레트로 코인)은 대시보드(브라우저 Web Audio)가 미리 불러 둔 버퍼 /
  합성음으로 즉시 재생한다. 이 모듈은 재생 요청 기록(events)과 음량별 WAV 캐시를
  유지해 테스트·통계가 어느 환경에서도 같게 동작하게 한다.
- v1.5.3 🔊 Windows(.exe)에서는 브라우저가 최소화·백그라운드여도 소리가 즉시 나도록
  이 프로세스(.exe)가 `winsound.PlaySound(wav파일, SND_FILENAME | SND_ASYNC)` 로 직접
  재생한다(play_audio 기본값 = winsound 있음). 그러면 대시보드는 stats.chimes 를 보고
  Web Audio 로 다시 울리지 않는다(이중 재생 방지 · server.public_state() 로 알려 준다).
- 외부 파일 없이 파이썬으로 띠링(C6 → E6) · 레트로 코인(B5 → E6 square) WAV 를 합성하고,
  나머지 8종(강아지 3 · 사람 목소리 5)은 web/assets 의 16-bit PCM WAV 를 음량에 맞춰
  진폭만 줄여 재생한다(mp3 는 같은 소리의 Web Audio 미리듣기용으로 그대로 유지).
- 음량(0~100%)은 WAV 파형의 진폭에 미리 반영해 음량별 WAV 를 캐시한다.
- Win32 PlaySound 는 SND_MEMORY 와 SND_ASYNC 를 함께 쓸 수 없어, 캐시 폴더에 WAV 파일을
  한 번 써 두고 비동기로 재생한다. 새 소리가 이전 소리를 바로 덮는다.
- 리눅스(테스트)에서는 소리를 내지 않고 호출 기록만 남긴다.
"""
from __future__ import annotations

import array
import io
import math
import os
import queue
import struct
import sys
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

# v1.5.3 🎮 레트로 코인 — web/app.js _playCoin (B5 → E6 8-bit coin chime) 과 같은 모양
COIN_NOTES = [
    (987.77, 0.0, 0.072, 0.42),     # B5
    (1318.51, 0.072, 0.26, 0.48),   # E6
]
COIN_DURATION = 0.36

# v1.5.3 🔊 .exe(winsound) 직접 재생용 WAV 에셋 — web/assets 의 mp3 와 같은 소리(16-bit PCM WAV)
SOUND_ASSET_WAV = {
    "woof": "short-woof.wav",
    "puppy": "real-puppy-woof.wav",
    "squeak": "plush-squeak.wav",
    "voice-yeongcha": "voice-yeongcha.wav",
    "voice-joasseo": "voice-joasseo.wav",
    "voice-fish-on": "voice-fish-on.wav",
    "voice-nice-catch": "voice-nice-catch.wav",
    "voice-big-one": "voice-big-one.wav",
}
SYNTH_SOUND_TYPES = ("ding", "coin")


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

    v1.5.3 🔊 play_audio 기본값은 winsound 가 있는 환경(Windows .exe)에서 True — 브라우저가
    최소화·백그라운드여도 조과 알림음이 즉시 나도록 이 프로세스가 직접 winsound 로 재생한다.
    리눅스(테스트)처럼 winsound 가 없으면 False 로 두고 대시보드(Web Audio)가 재생한다.
    """

    def __init__(self, on_log=None, cache_dir: str | None = None, play_audio: bool | None = None,
                 asset_dir: str | None = None):
        self._queue: "queue.Queue" = queue.Queue(maxsize=8)
        self._cache = {}       # (type, volume) → WAV bytes
        self._paths = {}       # (type, volume) → WAV 파일 경로
        self._lock = threading.RLock()
        self._stop = False
        # v1.5.3 🔊 명시하지 않으면 Windows(winsound 있음)에서만 직접 재생
        self.play_audio = (winsound is not None) if play_audio is None else bool(play_audio)
        self.asset_dir = asset_dir or default_asset_dir()
        self.played = 0
        self.last_played_at = 0.0
        self.events = []       # 테스트용 재생 기록 [{at, volume, type}]
        self.on_log = on_log
        self.cache_dir = cache_dir or os.path.join(tempfile.gettempdir(), "rf4-catch-logger-pc-chime")
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
        except Exception:
            self.cache_dir = tempfile.gettempdir()
        # 기본 음량(100%) 띠링은 미리 만들어 둔다 (캐시 파일 이름 chime_100.wav 유지)
        self._wav(100)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    @property
    def server_audio(self) -> bool:
        """이 프로세스(.exe)가 직접 소리를 낼 수 있는 상태인지 — 대시보드 이중 재생 방지 플래그."""
        return bool(self.play_audio and winsound is not None)

    def public_state(self) -> dict:
        last = self.events[-1] if self.events else None
        return {
            "serverPlayed": self.server_audio,
            "player": "winsound" if self.server_audio else "browser",
            "played": int(self.played),
            "lastType": (last or {}).get("type") or "",
            "lastVolume": (last or {}).get("volume"),
            "lastPlayedAt": self.last_played_at or None,
        }

    def _wav(self, volume: int, sound_type: str = "ding") -> bytes:
        vol = max(0, min(100, int(volume)))
        stype = normalize_sound_type(sound_type)
        with self._lock:
            data = self._cache.get((stype, vol))
            if data is None:
                data = build_wav_for(stype, vol, self.asset_dir)
                self._cache[(stype, vol)] = data
            return data

    def _wav_path(self, volume: int, sound_type: str = "ding") -> str:
        vol = max(0, min(100, int(volume)))
        stype = normalize_sound_type(sound_type)
        with self._lock:
            p = self._paths.get((stype, vol))
            if p and os.path.exists(p):
                return p
            data = self._wav(vol, stype)
            # 띠링은 기존 캐시 이름(chime_100.wav) 유지, 나머지는 종류별 파일
            fname = f"chime_{vol}.wav" if stype == "ding" else f"chime_{stype}_{vol}.wav"
            path = os.path.join(self.cache_dir, fname)
            try:
                if not os.path.exists(path) or os.path.getsize(path) != len(data):
                    tmp = path + ".tmp"
                    with open(tmp, "wb") as f:
                        f.write(data)
                    os.replace(tmp, path)
            except Exception:
                return ""
            self._paths[(stype, vol)] = path
            return path

    def play(self, volume: int = 100, sound_type: str = "ding"):
        """즉시 재생 요청 (논블로킹). sound_type = woof · puppy · squeak · voice-* · ding · coin."""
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
        path = self._wav_path(vol, sound_type)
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

    def warm(self, volumes, sound_type: str = "ding"):
        for v in volumes:
            try:
                self._wav(v, sound_type)
            except Exception:
                pass

    def prewarm(self, volume: int, sound_type: str = "ding"):
        """다음 재생이 바로 시작되도록 WAV 캐시 파일까지 미리 만들어 둔다 (설정 변경 · 시작 시)."""
        try:
            self._wav_path(volume, sound_type)
        except Exception:
            pass

    def close(self):
        self._stop = True
        try:
            self._queue.put_nowait(None)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# v1.5.3 🔊 .exe(winsound) 직접 재생용 WAV — 합성 2종 + web/assets WAV 8종
# ---------------------------------------------------------------------------

_ASSET_RAW_CACHE = {}
_ASSET_LOCK = threading.Lock()


def default_asset_dir() -> str:
    """web/assets 폴더 — 소스 실행(python server.py)과 .exe(sys._MEIPASS) 모두에서 같은 상대 위치."""
    return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web", "assets"))


def build_coin_wav_bytes(volume: int = 100) -> bytes:
    """🎮 레트로 코인 — B5 → E6 8-bit square coin chime (web/app.js _playCoin 과 같은 모양) WAV 바이트."""
    vol = max(0, min(100, int(volume)))
    scale = (vol / 100.0) * 0.9  # web: g0 = gainFor(vol) * 0.9
    n = int(SAMPLE_RATE * COIN_DURATION)
    buf = [0.0] * n
    for freq, at, dur, v in COIN_NOTES:
        peak = v * scale
        if peak <= 0.0:
            continue
        start = int(at * SAMPLE_RATE)
        length = int(dur * SAMPLE_RATE)
        hold_until = dur * 0.72
        for i in range(length):
            t = i / SAMPLE_RATE
            if t < 0.003:
                amp = 0.0001 * (peak / 0.0001) ** (t / 0.003)
            elif t <= hold_until:
                amp = peak
            else:
                x = (t - hold_until) / max(1e-6, dur - hold_until)
                amp = peak * (0.0001 / peak) ** x
            ph = 2.0 * math.pi * freq * t
            w = 1.0 if math.sin(ph) >= 0.0 else -1.0   # square
            idx = start + i
            if idx < n:
                buf[idx] += w * amp
    frames = bytearray()
    for s in buf:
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


def load_asset_wav_bytes(sound_type: str, asset_dir: str | None = None) -> bytes | None:
    """web/assets 의 16-bit PCM WAV 원본 바이트 (없으면 None)."""
    fname = SOUND_ASSET_WAV.get(normalize_sound_type(sound_type))
    if not fname:
        return None
    path = os.path.abspath(os.path.join(asset_dir or default_asset_dir(), fname))
    with _ASSET_LOCK:
        raw = _ASSET_RAW_CACHE.get(path)
    if raw is not None:
        return raw
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except Exception:
        return None
    with _ASSET_LOCK:
        _ASSET_RAW_CACHE[path] = raw
    return raw


def scale_wav_bytes(raw: bytes, volume: int = 100) -> bytes:
    """16-bit PCM WAV 의 진폭만 음량(0~100%)에 맞춰 줄인 WAV 바이트 (0%=무음 · 100%=원본 진폭)."""
    vol = max(0, min(100, int(volume)))
    try:
        with wave.open(io.BytesIO(raw), "rb") as w:
            nch = w.getnchannels()
            sw = w.getsampwidth()
            sr = w.getframerate()
            frames = w.readframes(w.getnframes())
    except Exception:
        return b""
    if sw != 2:
        return raw
    if vol <= 0:
        frames = b"\x00" * len(frames)
    elif vol < 100:
        factor = vol / 100.0
        arr = array.array("h")
        arr.frombytes(frames)
        if sys.byteorder != "little":
            arr.byteswap()
        out = array.array("h", (max(-32768, min(32767, int(round(s * factor)))) for s in arr))
        if sys.byteorder != "little":
            out.byteswap()
        frames = out.tobytes()
    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(nch)
        w.setsampwidth(sw)
        w.setframerate(sr)
        w.writeframes(frames)
    return bio.getvalue()


def build_wav_for(sound_type: str, volume: int = 100, asset_dir: str | None = None) -> bytes:
    """알림음 종류별 WAV 바이트 — 띠링/코인은 합성, 나머지 8종은 web/assets WAV 를 음량에 맞춰 진폭 조절."""
    stype = normalize_sound_type(sound_type)
    vol = max(0, min(100, int(volume)))
    if stype == "ding":
        return build_wav_bytes(vol)
    if stype == "coin":
        return build_coin_wav_bytes(vol)
    raw = load_asset_wav_bytes(stype, asset_dir)
    if raw:
        scaled = scale_wav_bytes(raw, vol)
        if scaled:
            return scaled
    # 에셋이 없는 개발 환경 등에서는 기존 띠링 합성으로 폴백
    return build_wav_bytes(vol)

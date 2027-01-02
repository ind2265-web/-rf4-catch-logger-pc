# -*- coding: utf-8 -*-
"""감시 엔진 — 자동(mss 평상시 100ms · 랜딩 중 16ms 부스트 적응형 감지) · F12 스샷 폴더 감시 · F9 즉시 스냅 · 백그라운드 OCR.

흐름(자동 모드):
  1) 평상시 100ms 마다 `catchButtonRegion` (화면 아래쪽 ‘보관하기·풀어주기’ 버튼 영역)만 mss 로 떠서
     흰 테두리 버튼 두 개(어두운 속)를 픽셀 검사 → 조과 창 감지 (1~8ms).
     100ms 마다 게이지 바 왼쪽 끝 물고기 아이콘(랜딩 중 표시)도 확인해 보이면 10초간 16ms 부스트.
  2) 감지 즉시 0ms ‘띠링~’ 알림음(winsound) → 위쪽 띠(name + 배지)를 한 번만 mss 로 떠서
     타이트 클립(name + 무게·길이 배지 + 색깔 배지)으로 잘라 WebP 로 저장 → 메모장에 추가.
  3) 클립은 백그라운드 OCR 워커(Windows.Media.Ocr 한국어) 대기열로 넘겨 어종·무게·길이를
     나중에 채운다 — 낚시(감지 루프)는 절대 막히지 않는다.
"""
from __future__ import annotations

import base64
import io
import os
import queue
import threading
import time
from collections import deque

from PIL import Image

from . import __version__, parsing, silver, vision
from .hotkey import HotkeyManager
from .ocr import make_ocr_backend
from .regions import (
    DEFAULT_PRESET,
    PRESET_KEYS,
    REGION_PRESETS,
    WATERBODIES,
    WATERBODY_BY_ID,
    aspect_family,
    aspect_for_size,
    catch_button_region,
    catch_top_band,
    effective_preset_for_size,
    hud_region,
    match_waterbody_text,
    normalize_preset_key,
    pixel_rect,
    preset_region,
    preset_short_label,
    resolution_preset_key,
)
from .storage import new_id

POPUP_CHECK_S = 0.100       # v1.5.4 🐟 평상시 100ms 마다 버튼 영역만 확인 (초당 10회 · CPU 부담 절감)
BOOST_CHECK_S = 0.016       # v1.5.4 ⚡ 랜딩 중(물고기 아이콘 감지) 16ms 부스트 — 초당 ~60회
BOOST_HOLD_S = 10.0         # v1.5.4 ⚡ 아이콘이 보이면 10초 연장 유지 (랜딩 중 ~ 직후 10초)
ICON_CHECK_S = 0.100        # v1.5.4 🐟 물고기 아이콘 영역 확인 간격 — 16ms 부스트 중에도 100ms 에 한 번만
POPUP_SETTLE_S = 0.32       # 페이드인 후 더 선명한 스냅으로 갱신 / 새 창 판정 안정화
DEDUP_WINDOW_MS = 8000      # v1.4.5 🔁 같은 수역·어종·무게·길이 자동 조과가 8초 안에 또 들어오면 중복으로 제외
FLICKER_S = 0.40            # 0.4초 안 깜빡임은 같은 창으로 봄
F12_POLL_S = 0.50           # F12 스샷 폴더 확인 주기
SHOT_SETTLE_S = 0.10        # 새 스샷 파일 쓰기 완료 대기
SHOT_EXTS = (".png", ".jpg", ".jpeg", ".webp")
HUD_POLL_S = 1.2            # HUD(좌표 X:Y) 영역 확인 주기 (자동 감시 중)
HUD_MAX_AGE_S = 90.0        # 마지막으로 읽은 HUD 좌표를 조과에 붙이는 최대 나이
HUD_OCR_TIMEOUT_S = 6.0
HUD_HISTORY_MAX = 5         # HUD 좌표 최근 유효 읽기 링 버퍼 크기 (5회 다수결)
HUD_TRUNCATION_MAJORITY = 3 # 최근 5회 중 3회 이상 동의해야 잘린 좌표(114:11)로 교체
LOADING_POLL_S = 0.35       # v1.4.0 🗺️ 로딩 화면 확인 주기 — 60ms 조과 감지 루프에는 영향 없음 (v1.4.8: 0.50 → 0.35, 사전 검사 실측 <1ms)
LOADING_OCR_TIMEOUT_S = 6.0
LOADING_RETRY_COOLDOWN_S = 1.5  # v1.4.8: 제목 OCR 실패 · 수역 미매칭 시 같은 로딩 화면 재시도 간격
LOADING_MAX_RETRIES = 3         # v1.4.8: 같은 제목 서명 OCR 최대 시도 횟수 (첫 시도 포함)


# ---------------------------------------------------------------------------
# 화면 캡처기
# ---------------------------------------------------------------------------

class ImageGrabber:
    """한 장의 이미지를 화면으로 취급하는 캡처기 (테스트·데모용)."""

    def __init__(self, img: Image.Image):
        self.img = img.convert("RGB")
        self.W, self.H = self.img.size

    def size(self):
        return self.W, self.H

    def grab_px(self, sx, sy, sw, sh):
        sx = max(0, min(self.W, int(sx))); sy = max(0, min(self.H, int(sy)))
        ex = max(sx, min(self.W, int(sx + sw))); ey = max(sy, min(self.H, int(sy + sh)))
        if ex <= sx or ey <= sy:
            return Image.new("RGB", (max(1, int(sw)), max(1, int(sh))))
        return self.img.crop((sx, sy, ex, ey))

    def close(self):
        pass


class MssGrabber:
    """mss 로 화면의 작은 영역만 GDI/DXGI 로 빠르게 캡처 (Windows 1~3ms)."""

    def __init__(self, monitor_index=1):
        import mss  # 지연 import — 리눅스 테스트에서는 ImageGrabber 사용
        self._mss = mss.mss()
        try:
            idx = int(monitor_index)
        except (TypeError, ValueError):
            idx = 1
        count = len(self._mss.monitors) - 1  # monitors[0] 은 모든 모니터를 합친 가상 화면
        if count <= 0:
            mon = self._mss.monitors[0]
            self.monitor_index = 1
        else:
            idx = max(1, min(count, idx))
            mon = self._mss.monitors[idx]
            self.monitor_index = idx
        self._left = int(mon.get("left", 0))
        self._top = int(mon.get("top", 0))
        self.W = int(mon["width"])
        self.H = int(mon["height"])

    def size(self):
        return self.W, self.H

    def grab_px(self, sx, sy, sw, sh):
        sw = max(1, int(sw)); sh = max(1, int(sh))
        shot = self._mss.grab({
            "left": self._left + int(sx), "top": self._top + int(sy),
            "width": sw, "height": sh,
        })
        return Image.frombytes("RGB", (shot.width, shot.height), shot.bgra, "raw", "BGRX")

    def close(self):
        try:
            self._mss.close()
        except Exception:
            pass


def list_monitors():
    """연결된 모니터 목록 (1번부터). mss 를 못 쓰는 헤드리스 환경에서는 안전한 기본값 1개."""
    mons = []
    try:
        import mss  # 지연 import
        sct = mss.mss()
        try:
            mons = list(sct.monitors[1:])
        finally:
            try:
                sct.close()
            except Exception:
                pass
    except Exception:
        mons = []
    out = []
    for i, mon in enumerate(mons, start=1):
        try:
            w = int(mon.get("width") or 0)
            h = int(mon.get("height") or 0)
            left = int(mon.get("left", 0) or 0)
            top = int(mon.get("top", 0) or 0)
        except Exception:
            continue
        if w <= 0 or h <= 0:
            continue
        out.append({
            "index": i,
            "label": f"모니터 {i} ({w}×{h})",
            "width": w, "height": h, "left": left, "top": top,
        })
    if not out:
        out.append({"index": 1, "label": "모니터 1 (1920×1080)", "width": 1920, "height": 1080, "left": 0, "top": 0})
    return out


PREVIEW_MAX_W = 360
PREVIEW_JPEG_QUALITY = 78


def _monitor_preview_uri(img: Image.Image, max_w: int = PREVIEW_MAX_W, quality: int = PREVIEW_JPEG_QUALITY) -> str:
    """모니터 한 장을 max_w 이하로 줄여(비율 유지) JPEG base64 data URI 로 만든다."""
    img = img.convert("RGB")
    w, h = img.size
    if max_w > 0 and w > max_w:
        nh = max(1, int(round(h * max_w / float(w))))
        img = img.resize((int(max_w), nh), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=int(quality), optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def get_monitor_previews(max_w: int = PREVIEW_MAX_W, sct_factory=None) -> dict:
    """연결된 모니터마다 지금 화면을 한 장 찍어 작은 JPEG 미리보기(data URI) 로 돌려준다.

    · 새 mss.mss() 인스턴스를 열어 sct.monitors[1:] (0번은 모든 모니터 합본) 을 하나씩 grab 하고
      반드시 close() 한다. 모니터 1번이 주 모니터(is_primary).
    · 반환: {"ok": True, "error": "", "monitors": [{"index", "width", "height", "left", "top",
              "is_primary", "image": "data:image/jpeg;base64,..."}]}
    · 헤드리스/무화면(mss 없음 · ScreenShotError 등)에서는 예외를 밖으로 내지 않고
      {"ok": False, "error": "...", "monitors": []} 를 돌려준다.
    · sct_factory 는 테스트용 주입 훅 (mss.mss 와 같은 객체를 돌려주는 callable).
    """
    try:
        max_w = int(max_w)
    except (TypeError, ValueError):
        max_w = PREVIEW_MAX_W
    max_w = max(64, min(1280, max_w))
    sct = None
    try:
        if sct_factory is not None:
            sct = sct_factory()
        else:
            import mss  # 지연 import — 리눅스 테스트에서는 주입 훅을 사용
            sct = mss.mss()
        raw_mons = list(sct.monitors[1:])
        out = []
        for i, mon in enumerate(raw_mons, start=1):
            try:
                w = int(mon.get("width") or 0)
                h = int(mon.get("height") or 0)
                left = int(mon.get("left", 0) or 0)
                top = int(mon.get("top", 0) or 0)
            except Exception:
                continue
            if w <= 0 or h <= 0:
                continue
            shot = sct.grab({"left": left, "top": top, "width": w, "height": h})
            img = Image.frombytes("RGB", (int(shot.width), int(shot.height)), bytes(shot.bgra), "raw", "BGRX")
            out.append({
                "index": i,
                "width": w,
                "height": h,
                "left": left,
                "top": top,
                "is_primary": (i == 1),
                "image": _monitor_preview_uri(img, max_w),
            })
        if not out:
            return {"ok": False, "error": "연결된 모니터 화면을 찍지 못했습니다.", "monitors": []}
        return {"ok": True, "error": "", "monitors": out}
    except ImportError:
        return {"ok": False, "error": "화면 캡처 모듈(mss)을 불러올 수 없습니다 — Windows PC에서 실행하세요.", "monitors": []}
    except Exception as e:
        return {"ok": False, "error": f"화면 미리보기를 가져오지 못했습니다: {e}", "monitors": []}
    finally:
        if sct is not None:
            try:
                sct.close()
            except Exception:
                pass


def collapse(s: str) -> str:
    return " ".join(str(s or "").split())


# ---------------------------------------------------------------------------
# 감시 엔진
# ---------------------------------------------------------------------------

class CaptureEngine:
    def __init__(self, store, chime, ocr=None, grabber_factory=None, room=None, monitor_previewer=None):
        self.store = store
        self.chime = chime
        self.ocr = ocr if ocr is not None else make_ocr_backend()
        self.grabber_factory = grabber_factory
        self.room = room
        # v1.3.2 🖼 모니터 화면 미리보기 주입 훅 (테스트용 — callable(max_w) -> dict | list)
        self.monitor_previewer = monitor_previewer
        self.lock = threading.RLock()
        self._control_lock = threading.Lock()

        self.running = False
        self.mode = store.settings.get("mode", "auto")
        self.session_id = 0
        self.session_start = None
        self.screen_size = None
        self._thread = None
        self._stop_evt = threading.Event()

        # 조과 창 상태 (자동 감지)
        self._popup_open = False
        self._last_snap_at = 0.0
        self._last_snap_fp = None
        self._last_fp = None
        self._pending_fp = None
        self._fp_settle_until = 0.0
        self._refresh_job = None

        # HUD(좌표 X:Y) 상태 — 자동 감시 중에 보일 때만 읽는다
        #   _hud          : 2회 연속 일치로 확정된 마지막 유효 좌표 (bounds 안)
        #   _hud_candidate: 첫 번째 읽는 값 — 다음 읽기가 ±1 안으로 일치하면 확정
        #   _hud_history  : 최근 5회 유효(bounds 안) 읽기 — 5회 다수결 잘림 가드용
        self._hud = {"x": None, "y": None, "at": 0.0, "text": "", "sid": 0}
        self._hud_candidate = None
        self._hud_history = deque(maxlen=HUD_HISTORY_MAX)
        self._hud_sig = None
        self._hud_busy = False
        self._hud_last_try = 0.0

        # v1.4.0 🗺️ 로딩 화면 수역 자동 전환 상태
        #   _loading_sig      : OCR 워커로 보낸(또는 보내는 중인) 제목 서명
        #   _loading_done_sig : 이 로딩 화면은 이미 처리 — 같은 화면을 반복 OCR 하지 않는다
        #   v1.4.8 재시도 상태 — OCR 실패 · 수역 미매칭이면 sig 를 영구 잠금하지 않고
        #     LOADING_RETRY_COOLDOWN_S 뒤에 LOADING_MAX_RETRIES 회까지 다시 OCR 한다
        self._loading_busy = False
        self._loading_last_poll = 0.0
        self._loading_sig = None
        self._loading_done_sig = None
        self._loading_last_title = ""
        self._loading_active = False
        self._loading_retry_sig = None
        self._loading_retry_count = 0
        self._loading_retry_at = 0.0
        self._loading_warn_sig = None

        self.stats = self._blank_stats()
        # v1.4.3 🛠 OCR 확인 뒤로 미룬 알림음 대기 기록 id — 조과로 확인되면 울리고, 장비창 오인식이면 조용히 버린다
        self._pending_chime_rids = set()
        self.logs = deque(maxlen=80)
        self.events = deque(maxlen=40)
        self._seq = 0
        self._monitors_cache = None
        self._monitors_at = 0.0

        self._ocr_q: "queue.Queue" = queue.Queue()
        self._ocr_stop = threading.Event()
        self._ocr_thread = threading.Thread(target=self._ocr_loop, daemon=True)
        self._ocr_thread.start()

        self.hotkey = HotkeyManager(log=self.log)
        self.arm_hotkey()

    # ------------------------------------------------------------------ log/events
    def _blank_stats(self):
        return {
            "checks": 0, "popups": 0, "saves": 0, "chimes": 0, "ocrDone": 0, "ocrFailed": 0,
            "f12Found": 0, "f12Baseline": 0, "errors": 0, "autoSkipped": 0,
            "iconChecks": 0, "iconHits": 0, "boostChecks": 0,
            "lastDetectMs": None, "lastSnapMs": None,
            "loadingDetected": 0, "loadingSwitches": 0, "lastLoadingMs": None,
        }

    def log(self, msg: str, kind: str = ""):
        now_ms = int(time.time() * 1000)
        with self.lock:
            self._seq += 1
            ev = {"seq": self._seq, "at": now_ms, "msg": msg, "kind": kind or ""}
            self.logs.append(ev)
            self.events.append(ev)
            return ev

    # ------------------------------------------------------------------ hotkey
    def arm_hotkey(self):
        combo = self.store.settings.get("hotkey", "F9")
        ok = self.hotkey.start(combo, callback=lambda: self.snap_now("hotkey"))
        if ok:
            self.log(f"전역 단축키 {combo} 준비 완료 — 게임 중에 눌러도 바로 조과 스냅을 찍습니다.", "ok")
        return ok

    # ------------------------------------------------------------------ monitors/grabber
    def get_monitors(self, force=False):
        now = time.time()
        if not force and self._monitors_cache is not None and (now - self._monitors_at) < 10.0:
            return [dict(m) for m in self._monitors_cache]
        try:
            mons = list_monitors()
        except Exception:
            mons = [{"index": 1, "label": "모니터 1 (1920×1080)", "width": 1920, "height": 1080, "left": 0, "top": 0}]
        self._monitors_cache = mons
        self._monitors_at = now
        return [dict(m) for m in mons]

    def get_monitor_previews(self, max_w=PREVIEW_MAX_W):
        """모니터별 실시간 화면 미리보기 — 테스트 주입 훅(monitor_previewer)이 있으면 그것을 쓴다."""
        hook = self.monitor_previewer
        if callable(hook):
            try:
                res = hook(max_w)
            except Exception as e:
                return {"ok": False, "error": f"화면 미리보기를 가져오지 못했습니다: {e}", "monitors": []}
            if isinstance(res, dict):
                out = dict(res)
                out.setdefault("monitors", [])
                out.setdefault("error", "")
                return out
            if isinstance(res, list):
                return {"ok": True, "error": "", "monitors": res}
            return {"ok": False, "error": "화면 미리보기 응답이 올바르지 않습니다.", "monitors": []}
        return get_monitor_previews(max_w=max_w)

    def _monitor_index(self):
        try:
            return max(1, int(self.store.settings.get("monitorIndex", 1) or 1))
        except (TypeError, ValueError):
            return 1

    def _make_grabber(self):
        if self.grabber_factory is not None:
            return self.grabber_factory()
        mock = os.environ.get("RF4_PC_MOCK_SCREEN")
        if mock:
            return ImageGrabber(Image.open(mock))
        return MssGrabber(self._monitor_index())

    # ------------------------------------------------------------------ start/stop
    def start(self, mode=None, folder=None):
        with self._control_lock:
            if self.running:
                self._stop_inner(silent=True)
            if mode is not None:
                mode = "f12" if mode == "f12" else "auto"
                self.store.update_settings({"mode": mode})
            else:
                mode = self.store.settings.get("mode", "auto")
            if folder is not None and str(folder).strip():
                self.store.update_settings({"f12Folder": str(folder).strip()})
            if mode == "f12":
                fdir = os.path.expanduser(self.store.settings.get("f12Folder", ""))
                if not fdir or not os.path.isdir(fdir):
                    msg = f"F12 스샷 폴더를 찾을 수 없습니다: {fdir or '(비어 있음)'} — ⚙ 설정에서 폴더 경로를 확인하세요."
                    self.log(msg, "err")
                    return {"ok": False, "error": msg}
            with self.lock:
                self.mode = mode
                self.session_id += 1
                sid = self.session_id
                self.session_start = time.time()
                self.screen_size = None
                self.stats = self._blank_stats()
                self._popup_open = False
                self._last_snap_at = 0.0
                self._last_snap_fp = None
                self._last_fp = None
                self._pending_fp = None
                self._fp_settle_until = 0.0
                self._refresh_job = None
                self._hud = {"x": None, "y": None, "at": 0.0, "text": "", "sid": sid}
                self._hud_candidate = None
                self._hud_history = deque(maxlen=HUD_HISTORY_MAX)
                self._hud_sig = None
                self._hud_busy = False
                self._hud_last_try = 0.0
                self._loading_busy = False
                self._loading_last_poll = 0.0
                self._loading_sig = None
                self._loading_done_sig = None
                self._loading_last_title = ""
                self._loading_active = False
                self._loading_retry_sig = None
                self._loading_retry_count = 0
                self._loading_retry_at = 0.0
                self._loading_warn_sig = None
                self._pending_chime_rids.clear()
                self._stop_evt = threading.Event()
                stop_evt = self._stop_evt
                self.running = True
                if mode == "auto":
                    self._thread = threading.Thread(target=self._auto_loop, args=(sid, stop_evt), daemon=True)
                    self.log("▶ 자동 감시를 시작했습니다 — 평상시 100ms 마다, 랜딩 중(물고기 아이콘)엔 16ms 마다 조과 창 버튼 영역만 확인합니다.", "ok")
                else:
                    folder_path = os.path.expanduser(self.store.settings.get("f12Folder", ""))
                    # 기준 목록(baseline)은 스레드를 띄우기 전에 바로 잡는다 — 감시 시작 직후 생긴 새 스샷을
                    # 기준으로 착각해 건너뛰는 경합을 막는다.
                    try:
                        initial_seen = sorted(n for n in os.listdir(folder_path) if n.lower().endswith(SHOT_EXTS))
                    except Exception:
                        initial_seen = None
                    self._thread = threading.Thread(target=self._f12_loop, args=(sid, stop_evt, folder_path, initial_seen), daemon=True)
                    self.log(f"▶ F12 스샷 폴더 감시를 시작했습니다 — ‘{folder_path}’", "ok")
                self._thread.start()
            return {"ok": True, "mode": mode}

    def stop(self, silent=False):
        with self._control_lock:
            self._stop_inner(silent=silent)
        return {"ok": True}

    def _stop_inner(self, silent=False):
        with self.lock:
            was_running = self.running
            self.running = False
            self.session_id += 1
            try:
                self._stop_evt.set()
            except Exception:
                pass
            th = self._thread
            self._thread = None
            self._popup_open = False
            self._refresh_job = None
        if th is not None and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=2.0)
        if was_running and not silent:
            self.log("■ 감시를 중지했습니다.", "warn")

    # ------------------------------------------------------------------ auto loop
    def _auto_loop(self, sid, stop_evt):
        grabber = None
        try:
            grabber = self._make_grabber()
            W, H = grabber.size()
            self.screen_size = {"w": W, "h": H}
            cur_preset = normalize_preset_key(self.store.settings.get("preset") or DEFAULT_PRESET)
            if cur_preset == "auto":
                # v1.4.2 ✨ 자동 — 화면 크기(W×H)의 비율로 16:9 · 16:10 · 4:3 · 21:9 레이아웃을 그때그때 고른다
                aspect = effective_preset_for_size(W, H)
                self.log(f"화면 크기 {W}×{H} — 자동 해상도({aspect} 레이아웃)로 조과 영역을 맞춥니다.", "ok")
            else:
                key = resolution_preset_key(W, H)
                if key and self.store.apply_preset_auto(key):
                    self.log(f"화면 크기 {W}×{H} 에 맞춰 해상도 프리셋({preset_short_label(key)})을 자동 적용했습니다.", "ok")
            btn = catch_button_region(W, H)
            bsx, bsy, bsw, bsh = pixel_rect(btn, W, H)
            # v1.5.4 🐟 랜딩 중 물고기 아이콘 ROI — 보이면 16ms 부스트, 안 보이면 평상시 100ms
            isx, isy, isw, ish = pixel_rect(vision.landing_icon_region(), W, H)
            boost_until = 0.0
            next_icon_check = 0.0
            next_tick = time.perf_counter()
            error_streak = 0
            while not stop_evt.is_set() and self.session_id == sid:
                t0 = time.perf_counter()
                try:
                    probe_img = grabber.grab_px(bsx, bsy, bsw, bsh)
                    error_streak = 0
                except Exception as e:
                    error_streak += 1
                    self.stats["errors"] += 1
                    if error_streak == 1:
                        self.log(f"화면 캡처 실패: {e}", "err")
                    # v1.4.3 🛠 모니터 절전·디스플레이 초기화 등으로 캡처기가 죽으면 error_streak 10 으로 포기하기 전에
                    # grabber 를 다시 열어 본다 (1·4·7회째 시도 — 재연결에 성공해도 다음 grab 이 성공해야 streak 이 풀린다)
                    if error_streak < 10 and (error_streak == 1 or (error_streak - 1) % 3 == 0):
                        new_grabber = None
                        try:
                            new_grabber = self._make_grabber()
                            new_W, new_H = new_grabber.size()
                        except Exception as e2:
                            new_grabber = None
                            if error_streak == 1:
                                self.log(f"화면 캡처기 다시 열기 실패: {e2}", "warn")
                        if new_grabber is not None:
                            old_grabber = grabber
                            grabber = new_grabber
                            try:
                                if old_grabber is not None:
                                    old_grabber.close()
                            except Exception:
                                pass
                            if (new_W, new_H) != (W, H):
                                W, H = new_W, new_H
                                self.screen_size = {"w": W, "h": H}
                                btn = catch_button_region(W, H)
                                bsx, bsy, bsw, bsh = pixel_rect(btn, W, H)
                                isx, isy, isw, ish = pixel_rect(vision.landing_icon_region(), W, H)
                            self.log(f"화면 캡처기를 다시 연결했습니다 ({W}×{H}) — 화면 감지를 계속합니다.", "warn")
                    if error_streak >= 10:
                        self.log("화면 캡처가 계속 실패해 감시를 중지했습니다.", "err")
                        break
                    time.sleep(0.25)
                    continue
                try:
                    popup = vision._detect_probe(probe_img, W, H)
                except Exception as e:
                    popup = False
                    self.stats["errors"] += 1
                    if self.stats["errors"] <= 3:
                        self.log(f"조과 창 감지 오류: {e}", "warn")
                if not popup:
                    # v1.5.7 🃏 새 카드(New Card) 팝업 — 아래 보관하기·풀어주기 두 버튼이 없을 때만
                    # 가운데 ‘확인’ 버튼 ROI(+통과하면 보라 카드 배지 ROI)를 아주 작게 떠서 추가 확인한다.
                    try:
                        popup = self._new_card_popup_open(grabber, W, H)
                    except Exception:
                        popup = False
                now = time.perf_counter()
                self.stats["checks"] += 1
                self.stats["lastDetectMs"] = round((now - t0) * 1000.0, 1)
                # v1.5.4 🐟 랜딩 중 물고기 아이콘 확인 — 100ms 간격으로만(16ms 부스트 중에도 100ms)
                # 작은 ROI 하나만 떠서 흰 원+물고기 마스크를 검사한다. 실패해도 평상시 100ms 조과 감지는 그대로.
                if now >= next_icon_check:
                    next_icon_check = now + ICON_CHECK_S
                    try:
                        self.stats["iconChecks"] += 1
                        icon_img = grabber.grab_px(isx, isy, isw, ish)
                        if vision.detect_landing_icon(icon_img):
                            self.stats["iconHits"] += 1
                            boost_until = now + BOOST_HOLD_S
                    except Exception:
                        pass
                try:
                    self._check_catch(now, popup, probe_img, grabber, W, H, sid)
                except Exception as e:
                    self.stats["errors"] += 1
                    self.log(f"조과 스냅 처리 오류: {e}", "err")
                try:
                    self._poll_loading(now, grabber, W, H, sid)
                except Exception:
                    pass
                try:
                    self._poll_hud(now, grabber, W, H, sid)
                except Exception:
                    pass
                # v1.5.4 ⚡ 적응형 주기 — 랜딩 중(boost_until 전)엔 16ms, 평상시엔 100ms
                tick = time.perf_counter()
                if tick < boost_until:
                    self.stats["boostChecks"] += 1
                    if (next_tick - tick) > BOOST_CHECK_S * 1.5:
                        next_tick = tick     # 100ms 예약을 16ms 기준으로 즉시 앞당김
                    next_tick += BOOST_CHECK_S
                else:
                    next_tick += POPUP_CHECK_S
                sleep_s = next_tick - time.perf_counter()
                if sleep_s > 0:
                    stop_evt.wait(sleep_s)
                else:
                    next_tick = time.perf_counter()
        except Exception as e:
            self.log(f"자동 감시를 시작하지 못했습니다: {e}", "err")
        finally:
            try:
                if grabber is not None:
                    grabber.close()
            except Exception:
                pass
            with self.lock:
                if self.session_id == sid and self.running:
                    # 루프가 스스로 끝난 경우(오류 등) 상태 정리
                    self.running = False
                    self.session_id += 1
                    self._stop_evt.set()
                    self.log("■ 자동 감시가 종료되었습니다.", "warn")

    def _grab_band_frame(self, grabber, W, H):
        band = catch_top_band(W, H)
        sx, sy, sw, sh = pixel_rect(band, W, H)
        img = grabber.grab_px(sx, sy, sw, sh)
        if img is None or img.width < 8 or img.height < 8:
            return None
        return vision.Frame(img, W, H, sx, sy)

    def _signature(self, grabber, W, H):
        try:
            frame = self._grab_band_frame(grabber, W, H)
            if frame is None:
                return None
            return vision.catch_signature(frame)
        except Exception:
            return None

    def _new_card_popup_open(self, grabber, W, H):
        """v1.5.7 🃏 새 카드(New Card) 조과 팝업 확인 — 확인 버튼 ROI → 통과하면 보라 카드 배지 ROI.

        평상시(팝업 없음)에는 확인 버튼 ROI(4K 604×151) 한 조각만 떠서 ≈0.7ms 픽셀 검사로 끝난다.
        확인 버튼이 통과했을 때만 보라 배지 ROI(4K 260×259)를 떠서 ≈0.4ms 더 검사한다.
        """
        csx, csy, csw, csh = vision.newcard_confirm_region(W, H)
        conf = grabber.grab_px(csx, csy, csw, csh)
        if not vision.detect_newcard_confirm(conf):
            return False
        bsx, bsy, bsw, bsh = vision.newcard_badge_region(W, H)
        badge = grabber.grab_px(bsx, bsy, bsw, bsh)
        return vision.detect_newcard_badge(badge)

    def _popup_still_open(self, probe_img, grabber, W, H):
        """조과 창이 아직 떠 있는지 — 아래 두 버튼(기존) 또는 새 카드 팝업(확인 버튼+보라 배지)으로 확인."""
        try:
            if vision._detect_probe(probe_img, W, H):
                return True
        except Exception:
            pass
        try:
            return self._new_card_popup_open(grabber, W, H)
        except Exception:
            return False

    def _check_catch(self, now, popup, probe_img, grabber, W, H, sid):
        # 예약된 ‘더 선명한 스냅 갱신’ (같은 창이 아직 떠 있을 때만)
        job = self._refresh_job
        if job is not None and now >= job["at"]:
            self._refresh_job = None
            self._do_refresh(job, popup, probe_img, grabber, W, H, sid)

        if popup:
            if not self._popup_open:
                flicker_same = False
                if self._last_snap_at and (now - self._last_snap_at) < FLICKER_S and self._last_snap_fp:
                    fp_now = self._signature(grabber, W, H)
                    if fp_now and vision.sig_diff(fp_now, self._last_snap_fp) <= 8:
                        flicker_same = True
                self._popup_open = True
                self._pending_fp = None
                if flicker_same:
                    self._fp_settle_until = now + POPUP_SETTLE_S
                    return
                self._snap_auto("popup", probe_img, grabber, W, H, sid)
                return
            # 창을 닫지 않고 다음 물고기가 이어 뜨는 경우 → 이름·숫자 부분이 바뀌면 새 조과
            if now < self._fp_settle_until:
                fp = self._signature(grabber, W, H)
                if fp:
                    self._last_fp = fp
                self._pending_fp = None
                return
            fp = self._signature(grabber, W, H)
            if fp and self._last_fp and vision.sig_diff(fp, self._last_fp) > 8:
                if self._pending_fp and vision.sig_diff(fp, self._pending_fp) <= 8:
                    self._pending_fp = None
                    if self._popup_still_open(probe_img, grabber, W, H):
                        self._last_fp = fp
                        self._snap_auto("popup-next", probe_img, grabber, W, H, sid)
                else:
                    self._pending_fp = fp
            else:
                self._pending_fp = None
            return
        if self._popup_open:
            self._popup_open = False
            self._last_fp = None
            self._pending_fp = None
            self._fp_settle_until = 0.0

    def _play_chime(self):
        s = self.store.settings
        if s.get("sound", True) is False:
            return
        vol = int(s.get("volume", 100) or 0)
        if vol <= 0:
            return
        # v1.4.2: 다섯 가지 알림음(🐶 순대 멍! 기본 · 🐾 아기 강아지 · 🧸 삑삑이 · 🔔 띠링 · 🎮 코인)은
        # 대시보드(브라우저 Web Audio)가 미리 불러 둔 버퍼로 즉시 재생한다.
        # v1.5.3 🔊 Windows(.exe)에서는 브라우저가 최소화·백그라운드여도 소리가 바로 나도록
        # 이 서버 프로세스가 winsound(ChimePlayer.play_audio)로 직접 재생한다
        # (그때 대시보드는 s.audio.serverPlayed 를 보고 Web Audio 로 다시 울리지 않는다 — 이중 재생 방지).
        # 서버는 재생 요청을 기록해 통계(stats.chimes)와 테스트가 같게 동작하게 한다.
        from .chime import normalize_sound_type
        self.chime.play(vol, normalize_sound_type(s.get("soundType")))
        self.stats["chimes"] += 1

    # ------------------------------------------------------------------ HUD 좌표
    def _hud_region_of(self, W=None, H=None):
        return hud_region(self.store.settings.get("preset") or DEFAULT_PRESET, W, H)

    def _current_hud_xy(self):
        with self.lock:
            h = dict(self._hud)
        if h.get("x") is None or h.get("y") is None:
            return None, None
        at = h.get("at") or 0.0
        if at <= 0 or (time.perf_counter() - at) > HUD_MAX_AGE_S:
            return None, None
        return h["x"], h["y"]

    def _capture_meta(self, include_hud=True):
        """새 기록에 붙는 수역(id) · 플레이어 닉네임 · 최신 HUD 좌표."""
        s = self.store.settings
        x, y = self._current_hud_xy() if include_hud else (None, None)
        return {
            "waterbody": s.get("mapId") or WATERBODIES[0]["id"],
            "playerName": s.get("playerName", "") or "",
            "x": x,
            "y": y,
        }

    def _notify_room(self, rid):
        room = getattr(self, "room", None)
        if room is not None and rid:
            try:
                room.notify_record(rid)
            except Exception:
                pass

    # ------------------------------------------------------------------ v1.4.3 🛠 자동 스냅 알림음 유예/확정
    def _resolve_pending_chime(self, rid, play):
        """OCR 확인을 기다리던 알림음 대기 id 를 정리한다 — play=True 면 지금 소리를 낸다."""
        with self.lock:
            was_pending = rid in self._pending_chime_rids
            self._pending_chime_rids.discard(rid)
        if was_pending and play:
            self._play_chime()

    def _crop_hud_from_image(self, img):
        """스크린샷/프레임 전체 이미지에서 하단 HUD 좌표 칸을 잘라낸다 (글자가 보일 때만)."""
        try:
            W, H = img.size
            reg = self._hud_region_of(W, H)
            sx = int(round(reg["x0"] * W)); sy = int(round(reg["y0"] * H))
            ex = int(round(reg["x1"] * W)); ey = int(round(reg["y1"] * H))
            if ex - sx < 8 or ey - sy < 8:
                return None
            crop = img.crop((sx, sy, ex, ey)).convert("RGB")
            if not vision.region_has_visual_text(crop):
                return None
            return crop
        except Exception:
            return None

    def _grab_hud_crop(self, grabber, W, H):
        try:
            reg = self._hud_region_of(W, H)
            sx, sy, sw, sh = pixel_rect(reg, W, H)
            crop = grabber.grab_px(sx, sy, sw, sh)
            if crop is None or crop.width < 8 or crop.height < 8:
                return None
            return crop
        except Exception:
            return None

    def _hud_coord_in_bounds(self, x, y, wb_id=None):
        """현재 수역의 bounds [xmin, ymin, xmax, ymax] ±15 안의 좌표인가."""
        wb = WATERBODY_BY_ID.get(wb_id or self.store.settings.get("mapId") or WATERBODIES[0]["id"]) or WATERBODIES[0]
        b = wb.get("bounds") or []
        if len(b) != 4:
            return True
        tol = 15
        return (b[0] - tol) <= x <= (b[2] + tol) and (b[1] - tol) <= y <= (b[3] + tol)

    def _poll_hud(self, now, grabber, W, H, sid):
        """자동 감시 중 1.2초마다 하단 HUD(좌표)가 보이면 OCR 대기열로 보낸다.

        조과 창이 뜨면 HUD 가 가려져 단색이 되므로 vision.region_has_visual_text() 가
        바로 걸러 OCR 을 돌리지 않는다. HUD 가 바뀌었을 때만 다시 읽는다.
        확정 좌표가 최근 값(8초 이내)이고 확인 중인 후보가 없으면 다시 읽지 않는다.
        v1.4.0: 로딩 화면(위·아래 어두운 띠) 동안에는 HUD 대신 로딩 화면 검사만 한다.
        """
        if self._loading_active:
            return
        with self.lock:
            if self._hud_busy:
                return
        if (now - self._hud_last_try) < HUD_POLL_S:
            return
        self._hud_last_try = now
        crop = self._grab_hud_crop(grabber, W, H)
        if crop is None:
            return
        if not vision.region_has_visual_text(crop):
            self._hud_sig = None
            return
        sig = vision.region_signature(crop)
        with self.lock:
            prev_sig = self._hud_sig
            at = self._hud.get("at") or 0.0
            has_hud = self._hud.get("x") is not None
            cand = self._hud_candidate
        if sig is not None and prev_sig is not None and vision.sig_diff(sig, prev_sig) <= 2:
            # 같은 HUD 화면: 확정 좌표가 있고 후보 확인 중이 아니면 8초 동안 건너뛴다
            if cand is None and has_hud and (now - at) < 8.0:
                return
        if self.ocr is None or not self.ocr.info().get("available"):
            return
        self._hud_sig = sig
        with self.lock:
            self._hud_busy = True
        try:
            self._ocr_q.put_nowait(("hud", sid, crop, None))
        except Exception:
            with self.lock:
                self._hud_busy = False

    @staticmethod
    def _hud_is_truncated_prefix(new_xy, old_xy) -> bool:
        """new_xy 가 old_xy 의 앞자리만 남긴 잘림인가 (예: 114:114 → 114:11 · 114:1)."""
        nx, ny = int(new_xy[0]), int(new_xy[1])
        ox, oy = int(old_xy[0]), int(old_xy[1])
        if nx == ox and ny == oy:
            return False

        def part(a, b):
            sa, sb = str(a), str(b)
            return sa == sb or (len(sa) < len(sb) and sb.startswith(sa))

        return part(nx, ox) and part(ny, oy)

    def _hud_is_truncation_of_recent(self, x, y, history, current=None) -> bool:
        """(x, y) 가 현재 확정 좌표나 최근 5회 기록의 앞자리만 남긴 잘림인가."""
        pts = []
        if current and current.get("x") is not None and current.get("y") is not None:
            pts.append((current["x"], current["y"]))
        pts.extend(history)
        for ox, oy in pts:
            if self._hud_is_truncated_prefix((x, y), (ox, oy)):
                return True
        return False

    def _hud_ocr_pass(self, img, tag):
        """HUD OCR 이미지 한 장을 OCR 워커로 보내 텍스트·좌표를 읽는다."""
        if img is None:
            return None
        tmp = os.path.join(self.store.tmp_dir, f"hud_{tag}_{int(time.time() * 1000)}.png")
        try:
            img.save(tmp, optimize=True)
            res = self.ocr.recognize(tmp, timeout=HUD_OCR_TIMEOUT_S)
        except Exception:
            res = None
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass
        if not res or not res.get("ok"):
            return None
        text = collapse(res.get("text") or "")
        return {"text": text, "coord": parsing.parse_coord(text)}

    def _read_hud_coord(self, crop, tag, reference=None):
        """HUD 좌표 OCR — 1차 순수 흰 글씨 이진화(white) → 필요할 때만 2차 밝기 스트레치(stretch).

        1차: vision.hud_ocr_image() — 밝고 채도 낮은 흰 글씨만 검은 글씨로 뽑은 이진화.
             밝은 양피지·물결 배경 위에서도 끝자리가 잘리지 않는다.
        2차(폴백): 1차에서 좌표가 없거나 / 한 자리 수라 잘림이 의심되거나 / 수역 bounds 밖
             이거나 / 최근 확정 좌표의 앞자리만 남긴 잘림(114:114→114:11)이면
             vision.hud_stretch_ocr_image() 를 한 번 더 돌려 더 온전한(자리 수가 많은) 좌표를
             고른다. 1차가 온전한 좌표면 OCR 1회로 끝난다.
        반환: (coord dict | None, text)
        """
        if crop is None or self.ocr is None or not self.ocr.info().get("available"):
            return None, ""
        prim = self._hud_ocr_pass(vision.hud_ocr_image(crop), tag + "w")
        coord = prim["coord"] if prim else None
        text = prim["text"] if prim else ""
        need_fallback = coord is None
        if coord is not None:
            x, y = coord["x"], coord["y"]
            if len(str(abs(x))) < 2 or len(str(abs(y))) < 2:
                need_fallback = True
            if not need_fallback and not self._hud_coord_in_bounds(x, y):
                need_fallback = True
            if not need_fallback and reference:
                for rx, ry in reference:
                    if rx is None or ry is None:
                        continue
                    if self._hud_is_truncated_prefix((x, y), (rx, ry)):
                        need_fallback = True
                        break
        if not need_fallback:
            return coord, text
        alt = self._hud_ocr_pass(vision.hud_stretch_ocr_image(crop), tag + "s")
        acoord = alt["coord"] if alt else None
        atext = alt["text"] if alt else ""
        if acoord is None:
            return coord, text
        if coord is None:
            return acoord, atext

        def quality(c):
            inb = 1 if self._hud_coord_in_bounds(c["x"], c["y"]) else 0
            digits = len(str(abs(c["x"]))) + len(str(abs(c["y"])))
            return (inb, digits)

        if quality(acoord) > quality(coord):
            return acoord, atext
        return coord, text

    def _run_hud_job(self, sid, crop):
        try:
            if sid != self.session_id or crop is None or self.ocr is None or not self.ocr.info().get("available"):
                return
            with self.lock:
                cur0 = self._hud
                reference = []
                if cur0.get("x") is not None and cur0.get("y") is not None:
                    reference.append((cur0["x"], cur0["y"]))
                reference.extend(list(self._hud_history))
            coord, text = self._read_hud_coord(crop, f"job{int(time.time() * 1000)}", reference=reference)
            if not coord:
                return
            x, y = coord["x"], coord["y"]
            # ① 현재 수역의 bounds(±15) 밖의 OCR 오독(예: 114:114 → 4114:114 · -114:2 · 114:414)은 버린다
            if not self._hud_coord_in_bounds(x, y):
                return
            now = time.perf_counter()
            with self.lock:
                if sid != self.session_id:
                    return
                cur = self._hud
                history = self._hud_history
                history.append((x, y))
                if cur.get("x") is not None and abs(x - cur["x"]) <= 1 and abs(y - cur["y"]) <= 1:
                    # 이미 확정한 좌표와 같은 값 — 시간만 갱신 (재확인)
                    self._hud = {"x": x, "y": y, "at": now, "text": text[:80], "sid": sid}
                    self._hud_candidate = None
                    return
                # ② 5회 다수결 잘림 가드: 확정 좌표(114:114)가 최근 기록에 있는데 새 읽기가 앞자리만
                #    남긴 잘림(114:11)이면, 최근 5회 중 3회 이상이 같은 새 좌표에 동의할 때만 바꾼다.
                if cur.get("x") is not None and self._hud_is_truncation_of_recent(x, y, history, cur):
                    agree = sum(1 for hx, hy in history if abs(hx - x) <= 1 and abs(hy - y) <= 1)
                    if agree < HUD_TRUNCATION_MAJORITY:
                        return
                    self._hud = {"x": x, "y": y, "at": now, "text": text[:80], "sid": sid}
                    self._hud_candidate = None
                    return
                # ③ 2회 연속 일치(±1)해야 확정 — 한 번의 OCR 글리치(114:11 등)가 안정 좌표를 덮지 않는다
                cand = self._hud_candidate
                if cand is not None and abs(x - cand[0]) <= 1 and abs(y - cand[1]) <= 1:
                    self._hud = {"x": x, "y": y, "at": now, "text": text[:80], "sid": sid}
                    self._hud_candidate = None
                else:
                    self._hud_candidate = (x, y)
        except Exception:
            pass
        finally:
            with self.lock:
                self._hud_busy = False

    def _hud_from_image(self, rid, hud_crop):
        """스냅/스샷 이미지 안에 HUD 좌표가 보이면(조과 창에 안 가렸으면) OCR 로 읽어 기록에 붙인다."""
        if hud_crop is None or self.ocr is None or not self.ocr.info().get("available"):
            return None
        try:
            with self.lock:
                reference = []
                if self._hud.get("x") is not None and self._hud.get("y") is not None:
                    reference.append((self._hud["x"], self._hud["y"]))
                reference.extend(list(self._hud_history))
            coord, text = self._read_hud_coord(hud_crop, f"img{rid}", reference=reference)
            if not coord:
                return None
            # 현재 수역 bounds(±15) 밖의 오독 좌표는 버리고 마지막 유효 좌표를 유지한다
            if not self._hud_coord_in_bounds(coord["x"], coord["y"]):
                return None
            with self.lock:
                self._hud = {"x": coord["x"], "y": coord["y"], "at": time.perf_counter(), "text": text[:80], "sid": self.session_id}
                self._hud_candidate = None
                self._hud_history.append((coord["x"], coord["y"]))
            self.store.update_record(rid, {"x": coord["x"], "y": coord["y"]})
            return coord
        except Exception:
            return None

    def _snap_auto(self, trigger, probe_img, grabber, W, H, sid):
        t0 = time.perf_counter()
        if not vision._detect_probe(probe_img, W, H):
            # v1.5.7 🃏 새 카드 팝업 — 아래 두 버튼이 사라진 대신 확인 버튼 + 보라 카드 배지로 확인
            if not self._new_card_popup_open(grabber, W, H):
                self._popup_open = False
                return None
        frame = self._grab_band_frame(grabber, W, H)
        if frame is None:
            return None
        chips = vision.find_catch_chips(frame)
        # v1.5.3 ⚡ 빠른 Space 닫기 대응 — 1차 _detect_probe(probe_img) 가 이미 통과했으므로
        # chips == 0 (창이 빨리 닫혀 배지 줄이 아직 없음)이어도 p2 재검사로 버리지 않고
        # 그대로 스냅·OCR 로 넘긴다 (가짜 창은 기존처럼 OCR 단계에서 걸러진다).
        # ③ 통과하자마자 ‘띠링~’ — 저장·인코딩보다 소리부터!
        #    v1.4.3 🛠 OCR 을 쓸 수 있으면 알림음은 OCR 확인 뒤로 미룬다 — 장비창 등 조과가 아닌 화면에는 소리가 나지 않는다
        ocr_available = bool(self.ocr and self.ocr.info().get("available"))
        if not ocr_available:
            self._play_chime()
        region = self.store.region(W, H)
        box = vision.compute_clip_box(frame, region, chips)
        full_img, small_img = vision.crop_clip_full(frame, box)
        if small_img is None:
            return None
        rid = new_id()
        data, ext = vision.encode_clip(small_img)
        clip_file = self.store.write_clip(rid, data, ext)
        now_ms = int(time.time() * 1000)
        play_sec = max(0, int(time.time() - self.session_start)) if self.session_start else None
        rec = self.store.add_record({
            "id": rid,
            "capturedAt": now_ms,
            "playTimeSec": play_sec,
            "source": "auto",
            "fileName": "",
            "clipFile": clip_file,
            "clipW": small_img.width,
            "clipH": small_img.height,
            "clipTight": bool(box.get("tight")),
            "clipRev": 1,
            "fish": "",
            "fishRaw": "",
            "fishSnapped": False,
            "weightG": None,
            "lengthCm": None,
            "grade": "",
            "silverEst": None,
            "ocrStatus": "pending",
            "ocrMs": None,
            "ocrEngine": "",
            "ocrText": "",
            "ocrAt": None,
            **self._capture_meta(),
        })
        if ocr_available:
            with self.lock:
                self._pending_chime_rids.add(rid)
        # v1.4.3 🛠 공유 방에는 OCR 로 조과가 확인된 뒤에만 보낸다 (장비창 오인식·미인식 도배 방지)
        done_ms = (time.perf_counter() - t0) * 1000.0
        self._last_snap_at = time.perf_counter()
        self._last_snap_fp = vision.catch_signature(frame)
        self._last_fp = self._last_snap_fp
        self._fp_settle_until = time.perf_counter() + POPUP_SETTLE_S
        self._refresh_job = {"at": time.perf_counter() + POPUP_SETTLE_S, "rec_id": rid, "fp": self._last_snap_fp,
                             "sid": sid, "tight": bool(box.get("tight"))}
        self.stats["saves"] += 1
        self.stats["popups"] += 1
        self.stats["lastSnapMs"] = round(done_ms, 1)
        n = len(self.store.records)
        self.log(f"🔔 조과 스냅 저장 #{n} · {trigger} · {small_img.width}×{small_img.height} · {done_ms:.1f}ms", "ok")
        self._enqueue_ocr(rid, full_img)
        return rec

    def _do_refresh(self, job, popup, probe_img, grabber, W, H, sid):
        """감지 0.32초 뒤, 같은 창이 아직 떠 있고 서명이 같으면 더 선명한 스냅으로 갱신."""
        if sid != self.session_id or not self.running:
            return
        if not popup or not self._popup_still_open(probe_img, grabber, W, H):
            return
        try:
            frame = self._grab_band_frame(grabber, W, H)
            if frame is None:
                return
            fp = vision.catch_signature(frame)
            if not fp or not job.get("fp") or vision.sig_diff(fp, job["fp"]) > 10:
                return
            rec = self.store.get_record(job["rec_id"])
            if not rec:
                return
            chips = vision.find_catch_chips(frame)
            if not chips and rec.get("clipTight"):
                return
            box = vision.compute_clip_box(frame, self.store.region(frame.W, frame.H), chips)
            full_img, small_img = vision.crop_clip_full(frame, box)
            if small_img is None:
                return
            data, ext = vision.encode_clip(small_img)
            clip_file = self.store.write_clip(rec["id"], data, ext)
            self.store.update_record(rec["id"], {
                "clipFile": clip_file, "clipW": small_img.width, "clipH": small_img.height,
                "clipTight": bool(box.get("tight")), "clipRev": int(rec.get("clipRev") or 0) + 1,
            })
            ids = [r["id"] for r in self.store.records]
            num = len(ids) - ids.index(rec["id"]) if rec["id"] in ids else len(ids)
            self.log(f"조과 스냅 #{num} 선명하게 갱신", "ok")
        except Exception:
            pass

    # ------------------------------------------------------------------ F12 folder watch
    def _f12_loop(self, sid, stop_evt, folder, initial_seen=None):
        if initial_seen is not None:
            seen = set(initial_seen)
            self.stats["f12Baseline"] = len(seen)
            self.log(f"F12 스샷 폴더 감시 시작 — 기존 스샷 {len(seen)}장은 건너뛰고 새 스샷만 기록합니다.", "ok")
        else:
            try:
                names = os.listdir(folder)
            except Exception as e:
                self.log(f"F12 스샷 폴더를 읽지 못했습니다: {e}", "err")
                with self.lock:
                    if self.session_id == sid:
                        self.running = False
                        self.session_id += 1
                return
            seen = {n for n in names if n.lower().endswith(SHOT_EXTS)}
            self.stats["f12Baseline"] = len(seen)
            self.log(f"F12 스샷 폴더 감시 시작 — 기존 스샷 {len(seen)}장은 건너뛰고 새 스샷만 기록합니다.", "ok")
        errors = 0
        while not stop_evt.is_set() and self.session_id == sid:
            if stop_evt.wait(F12_POLL_S):
                break
            try:
                names = sorted(os.listdir(folder))
                errors = 0
            except Exception as e:
                errors += 1
                self.stats["errors"] += 1
                if errors == 1:
                    self.log(f"F12 스샷 폴더를 읽지 못했습니다(다시 시도): {e}", "warn")
                if errors >= 3:
                    self.log("F12 스샷 폴더에 접근할 수 없어 감시를 멈췄습니다.", "err")
                    break
                continue
            for name in names:
                if stop_evt.is_set() or self.session_id != sid:
                    break
                if name in seen or not name.lower().endswith(SHOT_EXTS):
                    continue
                seen.add(name)
                self.stats["f12Found"] += 1
                try:
                    self._process_image_file(os.path.join(folder, name), name, "f12", sid)
                except Exception as e:
                    self.stats["errors"] += 1
                    self.log(f"스샷 ‘{name}’ 처리 오류: {e}", "err")
        with self.lock:
            if self.session_id == sid and self.running:
                self.running = False
                self.session_id += 1
                self.log("■ F12 스샷 폴더 감시가 종료되었습니다.", "warn")

    def _process_image_file(self, path, name, source, sid):
        # 파일 쓰기가 끝날 때까지 잠깐 기다렸다가 읽는다
        img = None
        for i in range(8):
            if i > 0:
                time.sleep(0.2)
            if self.session_id != sid and source == "f12":
                return None
            try:
                if os.path.getsize(path) <= 0:
                    continue
                with Image.open(path) as im:
                    im.load()
                    img = im.convert("RGB")
                break
            except Exception:
                img = None
        if img is None:
            self.log(f"스샷 파일 ‘{name}’을(를) 읽지 못했습니다.", "warn")
            return None
        return self._process_loaded_image(img, name, source, sid)

    def _process_loaded_image(self, img, name, source, sid=None, play_sec=None):
        W, H = img.size
        frame = vision.Frame(img, W, H)
        # 스샷 해상도의 비율 계열(16:9 / 16:10 / 4:3 / 21:9)이 지금 프리셋과 다르면 그 비율 레이아웃으로 잘라 준다
        # (✨ 자동 프리셋은 저장된 프리셋과 상관없이 스샷 크기 그대로의 비율을 쓴다)
        cur_preset = normalize_preset_key(self.store.settings.get("preset") or DEFAULT_PRESET)
        if cur_preset in ("auto", "custom"):
            region = self.store.region(W, H)
        else:
            region = self.store.region()
            if aspect_family(cur_preset) != aspect_for_size(W, H):
                region = preset_region("auto", W, H)
        chips = vision.find_catch_chips(frame)
        box = vision.compute_clip_box(frame, region, chips)
        full_img, small_img = vision.crop_clip_full(frame, box)
        if small_img is None:
            return None
        # 저장·인코딩보다 소리부터
        self._play_chime()
        rid = new_id()
        data, ext = vision.encode_clip(small_img)
        clip_file = self.store.write_clip(rid, data, ext)
        now_ms = int(time.time() * 1000)
        if play_sec is None:
            play_sec = max(0, int(time.time() - self.session_start)) if self.session_start else None
        rec = self.store.add_record({
            "id": rid, "capturedAt": now_ms, "playTimeSec": play_sec, "source": source,
            "fileName": name[:160], "clipFile": clip_file, "clipW": small_img.width, "clipH": small_img.height,
            "clipTight": bool(box.get("tight")), "clipRev": 1,
            "fish": "", "fishRaw": "", "fishSnapped": False, "weightG": None, "lengthCm": None,
            "grade": "", "silverEst": None,
            "ocrStatus": "pending", "ocrMs": None, "ocrEngine": "", "ocrText": "", "ocrAt": None,
            **self._capture_meta(include_hud=(source != "file")),
        })
        self._notify_room(rid)
        self.stats["saves"] += 1
        n = len(self.store.records)
        self.log(f"🔔 조과 스냅 저장 #{n} · {source} · {small_img.width}×{small_img.height}" + (f" · {name}" if name else ""), "ok")
        self._enqueue_ocr(rid, full_img, self._crop_hud_from_image(img))
        return rec

    # ------------------------------------------------------------------ manual snap (F9 / 버튼)
    def snap_now(self, trigger="hotkey"):
        """F9(전역 단축키) 또는 대시보드 버튼 — 지금 화면에서 조과 스냅을 찍는다."""
        try:
            grabber = self._make_grabber()
        except Exception as e:
            self.log(f"화면을 캡처하지 못했습니다: {e}", "err")
            return {"ok": False, "error": str(e)}
        try:
            W, H = grabber.size()
            frame_img = grabber.grab_px(0, 0, W, H)
            frame = vision.Frame(frame_img, W, H)
            popup = vision.detect_catch_popup(frame)
            chips = vision.find_catch_chips(frame)
            region = self.store.region(W, H)
            box = vision.compute_clip_box(frame, region, chips)
            full_img, small_img = vision.crop_clip_full(frame, box)
            if small_img is None:
                return {"ok": False, "error": "클립을 만들지 못했습니다."}
            self._play_chime()
            rid = new_id()
            data, ext = vision.encode_clip(small_img)
            clip_file = self.store.write_clip(rid, data, ext)
            now_ms = int(time.time() * 1000)
            play_sec = max(0, int(time.time() - self.session_start)) if (self.running and self.session_start) else None
            rec = self.store.add_record({
                "id": rid, "capturedAt": now_ms, "playTimeSec": play_sec, "source": trigger if trigger in ("hotkey", "manual") else "hotkey",
                "fileName": "", "clipFile": clip_file, "clipW": small_img.width, "clipH": small_img.height,
                "clipTight": bool(box.get("tight")), "clipRev": 1,
                "fish": "", "fishRaw": "", "fishSnapped": False, "weightG": None, "lengthCm": None,
                "grade": "", "silverEst": None,
                "ocrStatus": "pending", "ocrMs": None, "ocrEngine": "", "ocrText": "", "ocrAt": None,
                **self._capture_meta(),
            })
            self._notify_room(rid)
            self.stats["saves"] += 1
            n = len(self.store.records)
            note = "" if (popup or chips) else " (조과 창 미감지 — 기본 영역)"
            self.log(f"🔔 조과 스냅 저장 #{n} · {trigger}{note} · {small_img.width}×{small_img.height}", "ok")
            self._enqueue_ocr(rid, full_img, self._crop_hud_from_image(frame_img))
            return {"ok": True, "record": self.store.record_public(rec)}
        except Exception as e:
            self.log(f"수동 스냅 실패: {e}", "err")
            return {"ok": False, "error": str(e)}
        finally:
            try:
                grabber.close()
            except Exception:
                pass

    # ------------------------------------------------------------------ upload (스샷 파일 직접 열기)
    def process_upload(self, data: bytes, filename: str):
        try:
            with Image.open(io.BytesIO(data)) as im:
                im.load()
                img = im.convert("RGB")
        except Exception as e:
            return {"ok": False, "error": f"이미지 파일을 열 수 없습니다: {e}"}
        play_sec = max(0, int(time.time() - self.session_start)) if (self.running and self.session_start) else None
        rec = self._process_loaded_image(img, filename or "screenshot", "file", None, play_sec)
        if rec is None:
            return {"ok": False, "error": "스냅을 만들지 못했습니다."}
        return {"ok": True, "record": self.store.record_public(rec)}

    # ------------------------------------------------------------------ v1.4.0 🗺️ 로딩 화면 → 수역 자동 전환
    def _poll_loading(self, now, grabber, W, H, sid):
        """350ms 마다 위·아래 어두운 띠 두 조각만 떠서 로딩 화면인지 싼 픽셀 검사로 확인한다.

        조과 버튼 프로브(60ms)와 따로 놀기 때문에 12ms 감지 루프에는 부하가 없다.
        로딩 화면이면 오른쪽 위 흰 제목을 잘라 OCR 대기열로 넘기고,
        같은 로딩 화면(같은 제목 서명)은 한 번만 OCR 한다(디바운스).
        v1.4.8: OCR 실패 · 수역 미매칭은 그 서명을 영구 잠금하지 않고
        LOADING_RETRY_COOLDOWN_S 뒤에 LOADING_MAX_RETRIES 회까지 다시 시도한다.
        """
        if (now - self._loading_last_poll) < LOADING_POLL_S:
            return
        self._loading_last_poll = now
        with self.lock:
            if self._loading_busy:
                return
        try:
            (tx, ty, tw, th), (bx, by, bw, bh) = vision.loading_band_rects(W, H)
            top_img = grabber.grab_px(tx, ty, tw, th)
            bot_img = grabber.grab_px(bx, by, bw, bh)
        except Exception:
            return
        if top_img is None or bot_img is None:
            return
        t0 = time.perf_counter()
        loading = vision.loading_precheck(top_img, bot_img, W, H, tx, ty, bx, by)
        self.stats["lastLoadingMs"] = round((time.perf_counter() - t0) * 1000.0, 2)
        self._loading_active = bool(loading)
        if not loading:
            if (self._loading_done_sig is not None or self._loading_sig is not None
                    or self._loading_retry_sig is not None or self._loading_warn_sig is not None):
                # 로딩 화면이 사라졌다 — 다음에 같은 수역 로딩 화면이 다시 떠도 처리한다
                with self.lock:
                    self._loading_done_sig = None
                    self._loading_sig = None
                    self._loading_retry_sig = None
                    self._loading_retry_count = 0
                    self._loading_retry_at = 0.0
                    self._loading_warn_sig = None
            return
        self.stats["loadingDetected"] += 1
        top_frame = vision.Frame(top_img, W, H, tx, ty)
        sig = vision.loading_title_signature(top_frame)
        if sig is None:
            return
        with self.lock:
            if sig == self._loading_done_sig or sig == self._loading_sig:
                return
            if sig == self._loading_retry_sig:
                if self._loading_retry_count >= LOADING_MAX_RETRIES:
                    return  # 재시도 한도 소진 — 이 로딩 화면은 건너뛴다
                if (now - self._loading_retry_at) < LOADING_RETRY_COOLDOWN_S:
                    return  # 쿨다운 대기
            if self.ocr is None or not self.ocr.info().get("available"):
                self._loading_done_sig = sig
                return
        title_img = vision.crop_loading_title(top_frame)
        if title_img is None:
            return
        with self.lock:
            if sid != self.session_id or self._loading_busy:
                return
            self._loading_sig = sig
            self._loading_busy = True
        try:
            self._ocr_q.put_nowait(("loading", sid, title_img, sig))
        except Exception:
            with self.lock:
                self._loading_busy = False
                self._loading_sig = None

    def _log_loading_retry_once(self, sig, msg):
        """v1.4.8: 같은 제목 서명의 재시도 경고는 한 번만 남긴다 (로그 도배 방지)."""
        with self.lock:
            if sig is not None and self._loading_warn_sig == sig:
                return
            self._loading_warn_sig = sig
        self.log(msg, "warn")

    def _run_loading_job(self, sid, title_img, sig=None):
        """로딩 화면 제목 OCR → 수역 매칭 → 다르면 settings.mapId 를 바꾸고 로그를 남긴다.

        v1.4.8: 수역 매칭에 성공했을 때만(또는 OCR 이 없을 때만) sig 를 완료 처리한다.
        OCR 실패 · 미매칭은 _loading_retry_* 에 기록해 _poll_loading 이 잠시 뒤 다시 보낸다.
        """
        matched = False
        try:
            if sid != self.session_id:
                return
            if self.ocr is None or not self.ocr.info().get("available"):
                matched = True   # OCR 없음 — 다시 시도해도 같으므로 이 화면은 완료 처리
                return
            tmp = os.path.join(self.store.tmp_dir, f"loading_{int(time.time() * 1000)}.png")
            try:
                title_img.save(tmp, optimize=True)
                res = self.ocr.recognize(tmp, timeout=LOADING_OCR_TIMEOUT_S)
            except Exception:
                res = None
            finally:
                try:
                    os.remove(tmp)
                except Exception:
                    pass
            if not res or not res.get("ok"):
                self._log_loading_retry_once(sig, "🗺️ 로딩 화면 제목을 읽지 못했습니다 — 잠시 뒤 다시 시도합니다")
                return
            text = collapse(res.get("text") or "")
            self._loading_last_title = text[:80]
            wb = match_waterbody_text(text)
            if not wb:
                self._log_loading_retry_once(sig, f"🗺️ 로딩 화면 제목을 수역으로 알아보지 못했습니다: “{text[:40]}”")
                return
            if sid != self.session_id:
                return
            matched = True
            cur = self.store.settings.get("mapId") or WATERBODIES[0]["id"]
            if wb["id"] == cur:
                return
            self.store.update_settings({"mapId": wb["id"]})
            with self.lock:
                # 수역이 바뀌면 예전 수역의 HUD 좌표는 버린다
                self._hud = {"x": None, "y": None, "at": 0.0, "text": "", "sid": sid}
                self._hud_candidate = None
                self._hud_history = deque(maxlen=HUD_HISTORY_MAX)
                self._hud_sig = None
            self.stats["loadingSwitches"] += 1
            self.log(f"🗺️ 로딩 화면 감지 — 수역을 ‘{wb['ko']}’(으)로 자동 전환했습니다", "ok")
        except Exception:
            pass
        finally:
            with self.lock:
                self._loading_busy = False
                self._loading_sig = None
                if sig is not None and sid == self.session_id:
                    if matched:
                        self._loading_done_sig = sig
                        self._loading_retry_sig = None
                        self._loading_retry_count = 0
                        self._loading_retry_at = 0.0
                    else:
                        # 실패/미매칭 — 같은 서명을 쿨다운 뒤 다시 시도할 수 있게 기록
                        if self._loading_retry_sig == sig:
                            self._loading_retry_count += 1
                        else:
                            self._loading_retry_sig = sig
                            self._loading_retry_count = 1
                        self._loading_retry_at = time.perf_counter()

    # ------------------------------------------------------------------ OCR queue
    def _enqueue_ocr(self, rid, full_img, hud_crop=None):
        info = self.ocr.info() if self.ocr else {"available": False}
        if not info.get("available"):
            self.store.update_record(rid, {"ocrStatus": "unavailable", "ocrEngine": info.get("engine") or "none"})
            # OCR 이 갑자기 사라졌으면 미뤄 둔 알림음을 지금 울려 준다 (예전 동작 유지)
            self._resolve_pending_chime(rid, True)
            self._notify_room(rid)
            return
        try:
            self._ocr_q.put_nowait(("clip", rid, full_img, hud_crop))
        except Exception:
            self.store.update_record(rid, {"ocrStatus": "failed"})
            self._resolve_pending_chime(rid, True)

    def _ocr_loop(self):
        while not self._ocr_stop.is_set():
            try:
                job = self._ocr_q.get(timeout=0.2)
            except queue.Empty:
                continue
            if job is None:
                break
            try:
                if isinstance(job, tuple) and len(job) >= 3 and job[0] == "hud":
                    self._run_hud_job(job[1], job[2])
                    continue
                if isinstance(job, tuple) and len(job) >= 3 and job[0] == "loading":
                    self._run_loading_job(job[1], job[2], job[3] if len(job) > 3 else None)
                    continue
                if isinstance(job, tuple) and len(job) == 2:
                    rid, full_img, hud_crop = job[0], job[1], None
                else:
                    rid, full_img = job[1], job[2]
                    hud_crop = job[3] if len(job) > 3 else None
                self._run_ocr_job(rid, full_img, hud_crop)
            except Exception as e:
                self.stats["ocrFailed"] += 1
                rid = job[1] if isinstance(job, tuple) and len(job) > 1 else None
                try:
                    if rid:
                        self.store.update_record(rid, {"ocrStatus": "failed"})
                except Exception:
                    pass
                if isinstance(rid, str):
                    self._resolve_pending_chime(rid, False)
                self.log(f"OCR 처리 오류: {e}", "warn")

    def _run_ocr_job(self, rid, full_img, hud_crop=None):
        rec = self.store.get_record(rid)
        if not rec:
            self._resolve_pending_chime(rid, False)
            return
        info = self.ocr.info()
        if not info.get("available"):
            self.store.update_record(rid, {"ocrStatus": "unavailable", "ocrEngine": info.get("engine") or "none"})
            self._resolve_pending_chime(rid, True)
            self._notify_room(rid)
            return
        t0 = time.perf_counter()
        images = vision.prepare_ocr_images(full_img)
        # 1차는 전체 클립(color·white). 'name' 패스(위쪽 55% 어종 이름 줄만 따로
        # 잘라 사방 32px 여백을 준 이미지)는 1차에서 어종이 확실히 잡혔을 때는 생략하고,
        # 못 읽었을 때만 한 번 더 돌린다 — Windows.Media.Ocr 이 큰 이름 아래 작은
        # 배지 글씨와 섞인 줄을 통째로 놓치는 경우가 실제로 있었다.
        base_passes = [it for it in images if it[0] != "name"]
        name_passes = [it for it in images if it[0] == "name"]
        parses = []
        raw_texts = []
        total_ms = 0
        last_err = ""
        ok_passes = 0

        def run_pass(label, im):
            nonlocal total_ms, last_err, ok_passes
            tmp_path = os.path.join(self.store.tmp_dir, f"ocr_{rid}_{label}.png")
            try:
                im.save(tmp_path, optimize=True)
                res = self.ocr.recognize(tmp_path, timeout=8.0)
            except Exception as e:
                res = {"ok": False, "error": str(e)}
            finally:
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
            if res.get("ok"):
                ok_passes += 1
                total_ms += int(res.get("ms") or 0)
                text = (res.get("text") or "").strip()
                if text:
                    parses.append((label, text))
                    raw_texts.append(text)
            else:
                last_err = res.get("error") or last_err

        for label, im in base_passes:
            run_pass(label, im)
        best, best_text, score = parsing.pick_best_parse(parses)
        if name_passes and not parsing.species_confident(best):
            for label, im in name_passes:
                run_pass(label, im)
        # 여러 패스 결과를 합친다 — 이름은 가장 확실한 패스에서, 무게·길이는 값이 잡힌 패스에서
        best, best_text, score = parsing.merge_parses(parses)
        # 스샷/프레임 안에 HUD 좌표가 보였으면(clip 패스 뒤에) 좌표도 읽어 붙인다
        if hud_crop is not None:
            self._hud_from_image(rid, hud_crop)
        elapsed_ms = int((time.perf_counter() - t0) * 1000) if total_ms == 0 else total_ms
        now_ms = int(time.time() * 1000)
        is_auto = rec.get("source") == "auto"
        ocr_ran = ok_passes > 0
        ocr_text = collapse(" / ".join(raw_texts))[:240]

        def discard_auto():
            # v1.4.3 🛠 자동 감지 오인식(장비창 등) — 어종·무게·길이가 모두 없으면 기록·클립·공유·알림음을 남기지 않는다
            self._resolve_pending_chime(rid, False)
            deleted = self.store.delete_record(rid)
            with self.lock:
                if deleted:
                    self.stats["saves"] = max(0, int(self.stats.get("saves") or 0) - 1)
                self.stats["autoSkipped"] = int(self.stats.get("autoSkipped") or 0) + 1
            self.log("⏭️ 조과 창 아님(어종·무게·길이 없음) — 자동 제외", "warn")
            return deleted

        if not parses:
            if is_auto and ocr_ran:
                discard_auto()
                return
            self.store.update_record(rid, {"ocrStatus": "failed", "ocrMs": elapsed_ms, "ocrEngine": info.get("engine") or "", "ocrAt": now_ms})
            self._resolve_pending_chime(rid, True)
            self._notify_room(rid)
            self.stats["ocrFailed"] += 1
            self.log(f"OCR에서 글자를 찾지 못했습니다{(' — ' + last_err) if last_err else ''}", "warn")
            return
        if best is None:
            if is_auto and ocr_ran:
                discard_auto()
                return
            self.store.update_record(rid, {"ocrStatus": "failed", "ocrMs": elapsed_ms, "ocrText": ocr_text,
                                           "ocrEngine": info.get("engine") or "", "ocrAt": now_ms})
            self._resolve_pending_chime(rid, True)
            self._notify_room(rid)
            self.stats["ocrFailed"] += 1
            return
        saveable = parsing.catch_saveable(best, popup=True, chips=1)
        fish = best.get("name") if saveable else ""
        weight = best.get("weightG")
        length = best.get("lengthCm")
        # v1.4.3 🛠 장비창 오인식 차단 — 자동 감지인데 OCR 을 돌렸는데도 어종·무게·길이가 모두 비면 조과 창이 아니다
        # (‘미상’ 처럼 어종을 못 읽었어도 무게·길이가 있으면 실제 조과이므로 유지한다)
        if is_auto and ocr_ran and not fish and weight is None and length is None:
            discard_auto()
            return
        # 등급 배지: OCR 로 읽은 문구(우선, 특히 트로피·슈퍼 트로피) + 색깔 배지 색(보조)을 합친다.
        # 색 보조의 트로피는 vision.detect_grade_colors 가 확실한 금색 배지 알약을 확인했을 때만 돌려준다.
        grade_toks = set(x for x in (best.get("grade") or "").split(",") if x)
        try:
            grade_toks.update(vision.detect_grade_colors(full_img))
        except Exception:
            pass
        grade = ",".join(g for g in parsing.GRADE_ORDER if g in grade_toks)
        # 🪙 예상 은화 (근사치) — 무게가 있을 때만
        try:
            silver_est = silver.estimate_silver(weight, fish, grade) if weight is not None else None
        except Exception:
            silver_est = None
        patch = {
            "ocrStatus": "done",
            "ocrMs": elapsed_ms,
            "ocrEngine": info.get("engine") or "",
            "ocrText": ocr_text,
            "ocrAt": now_ms,
            "fish": fish or "",
            "fishRaw": best.get("rawName") or "",
            "fishSnapped": bool(best.get("snapped")) if fish else False,
            "weightG": weight,
            "lengthCm": length,
            "grade": grade,
            "silverEst": silver_est,
        }
        # v1.4.5 🔁 동일 조과 8초 이내 중복 기록 방지 — 페이드인 중 첫 스냅(popup)과
        # 자리 잡은 뒤 두 번째 스냅(popup-next)이 같은 조과를 두 번 기록하는 경우를 막는다.
        # 다른 기록(rid 제외)이 같은 수역·어종·무게·길이로 8초 안에 이미 있으면 이 기록을 버린다.
        has_catch = (bool(fish) and (weight is not None or length is not None)) or (weight is not None and length is not None)
        if is_auto and has_catch:
            dup = None
            rec_map = rec.get("waterbody") or rec.get("mapId")
            try:
                rec_at = int(rec.get("capturedAt") or 0)
            except (TypeError, ValueError):
                rec_at = 0
            with self.store.lock:
                for other in self.store.records:
                    if other.get("id") == rid:
                        continue
                    if other.get("source") != "auto":
                        continue
                    if (other.get("waterbody") or other.get("mapId")) != rec_map:
                        continue
                    try:
                        other_at = int(other.get("capturedAt") or 0)
                    except (TypeError, ValueError):
                        continue
                    if abs(other_at - rec_at) > DEDUP_WINDOW_MS:
                        continue
                    if (other.get("fish") or "") != (fish or ""):
                        continue
                    ow = other.get("weightG")
                    ol = other.get("lengthCm")
                    same_w = (ow is None and weight is None) or (
                        ow is not None and weight is not None and float(ow) == float(weight))
                    same_l = (ol is None and length is None) or (
                        ol is not None and length is not None and float(ol) == float(length))
                    if not (same_w and same_l):
                        continue
                    dup = dict(other)
                    break
            if dup is not None:
                self._resolve_pending_chime(rid, False)
                upgraded = False
                # 첫 스냅이 ‘보정’(fishSnapped=True)이었고 이번 스냅이 정확 일치면 첫 기록을 조용히 승격
                if dup.get("fishSnapped") and not patch.get("fishSnapped"):
                    self.store.update_record(dup["id"], {
                        "fish": patch["fish"],
                        "fishRaw": patch["fishRaw"],
                        "fishSnapped": False,
                        "ocrText": patch["ocrText"],
                    })
                    upgraded = True
                deleted = self.store.delete_record(rid)
                with self.lock:
                    if deleted:
                        self.stats["saves"] = max(0, int(self.stats.get("saves") or 0) - 1)
                    self.stats["autoSkipped"] = int(self.stats.get("autoSkipped") or 0) + 1
                parts = [fish or "미상"]
                if weight is not None:
                    parts.append(f"{int(weight):,} g")
                if length is not None:
                    parts.append(f"{length:g} cm")
                msg = f"⏭️ 중복 조과 제외 ({' '.join(parts)})"
                if upgraded:
                    msg += " — 어종 보정을 첫 기록에 반영"
                self.log(msg, "warn")
                return
        if is_auto:
            # v1.4.3 🛠 OCR 로 조과가 확인된 순간에만 알림음을 낸다
            self._resolve_pending_chime(rid, bool(fish or weight is not None or length is not None))
        updated = self.store.update_record(rid, patch)
        self._notify_room(rid)
        self.stats["ocrDone"] += 1
        if fish:
            parts = [fish]
            if weight is not None:
                parts.append(f"{int(weight):,} g")
            if length is not None:
                parts.append(f"{length:g} cm")
            if grade:
                parts.append("등급 " + parsing.grade_label(grade))
            if silver_est is not None:
                parts.append(f"~{silver_est} 은화")
            snap_note = ""
            if best.get("snapped"):
                snap_note = f" (어종 보정: “{best.get('rawName')}” → “{fish}”)"
            self.log(f"🍥 {rec.get('fileName') or '스냅'} → " + " · ".join(parts) + f" · OCR {elapsed_ms}ms{snap_note}", "ok")
        else:
            self.log(f"OCR 결과를 어종으로 확정하지 못했습니다: “{ocr_text[:60]}” ({elapsed_ms}ms)", "warn")

    # ------------------------------------------------------------------ state
    def public_state(self):
        with self.store.lock:
            all_records = list(self.store.records)
            s = dict(self.store.settings)
        cur_map = s.get("mapId") or WATERBODIES[0]["id"]
        # 수역별 분리: 현재 선택된 수역의 기록만 대시보드(메모장·리포트·차트·지도)로 보낸다.
        # 다른 수역 기록은 records.json 에 그대로 남아 있고, 수역을 바꾸면 바로 다시 보인다.
        records = [self.store.record_public(r) for r in all_records if r.get("waterbody") == cur_map]
        counts = {}
        for r in all_records:
            wb = r.get("waterbody") or ""
            counts[wb] = counts.get(wb, 0) + 1
        wb = WATERBODY_BY_ID.get(cur_map, WATERBODIES[0])
        reg = s.get("regions", {}).get("catch", {})
        hk = self.hotkey.info()
        ocr_info = self.ocr.info() if self.ocr else {"available": False, "engine": "none", "lang": "", "reason": ""}
        play = int(time.time() - self.session_start) if (self.running and self.session_start) else None
        with self.lock:
            hud_now = dict(self._hud)
        hud_age = None
        if hud_now.get("x") is not None and hud_now.get("at"):
            hud_age = round(max(0.0, time.perf_counter() - float(hud_now["at"])), 1)
        return {
            "version": __version__,
            "running": bool(self.running),
            "mode": self.mode if self.running else s.get("mode", "auto"),
            "sessionStart": int(self.session_start * 1000) if self.session_start else None,
            "playTimeSec": play,
            "screen": dict(self.screen_size) if self.screen_size else None,
            "settings": {
                "sound": bool(s.get("sound", True)),
                "volume": int(s.get("volume", 100)),
                "soundType": s.get("soundType") or "woof",
                "preset": s.get("preset"),
                "presetLabel": REGION_PRESETS.get(s.get("preset"), {}).get("label", "직접 맞춤"),
                "presetShort": preset_short_label(s.get("preset")),
                "presetChosen": bool(s.get("presetChosen")),
                "mapId": cur_map,
                "waterbody": wb["ko"],
                "playerName": s.get("playerName", "") or "",
                "roomCode": s.get("roomCode", "") or "",
                "syncUrl": s.get("syncUrl", "") or "",
                "roomCustomized": bool(s.get("roomCustomized")),
                "regions": reg,
                "monitorIndex": self._monitor_index(),
                "hotkey": s.get("hotkey", "F9"),
                "hotkeyActive": bool(hk.get("active")),
                "hotkeySupported": bool(hk.get("supported")),
                "hotkeyError": hk.get("error") or "",
                "hotkeyOptions": hk.get("options") or [],
                "f12Folder": s.get("f12Folder", ""),
                "dataDir": self.store.data_dir,
            },
            "presets": [{"key": k, "label": REGION_PRESETS[k]["label"], "short": REGION_PRESETS[k]["short"], "group": REGION_PRESETS[k].get("group")} for k in PRESET_KEYS],
            "waterbodies": [{"id": w["id"], "ko": w["ko"], "en": w["en"], "level": w.get("level"), "bounds": list(w.get("bounds") or []), "img": w.get("img") or ""} for w in WATERBODIES],
            "waterbodyCounts": counts,
            "recordsTotal": len(all_records),
            "hud": {"x": hud_now.get("x"), "y": hud_now.get("y"), "ageSec": hud_age, "text": hud_now.get("text") or ""},
            "loading": {"busy": bool(self._loading_busy), "lastTitle": self._loading_last_title,
                        "detected": int(self.stats.get("loadingDetected") or 0),
                        "switches": int(self.stats.get("loadingSwitches") or 0)},
            "monitors": self.get_monitors(),
            "ocr": ocr_info,
            "stats": dict(self.stats),
            "events": list(self.events)[-25:],
            "logs": list(self.logs)[-60:],
            "records": records,
        }

    def close(self):
        self.stop(silent=True)
        self._ocr_stop.set()
        try:
            self._ocr_q.put_nowait(None)
        except Exception:
            pass
        try:
            self.ocr.close()
        except Exception:
            pass
        try:
            self.hotkey.stop()
        except Exception:
            pass


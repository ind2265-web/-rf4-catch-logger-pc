#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RF4 조과 기록기 — Windows PC 네이티브 판 로컬 서버 (http://127.0.0.1:47821).

· 대시보드(web/) 정적 파일과 JSON API 를 127.0.0.1 에만 열어 서비스합니다.
· 서버를 켜면 기본 브라우저로 http://127.0.0.1:47821 이 자동으로 열립니다.
"""
from __future__ import annotations

import argparse
import errno
import json
import mimetypes
import os
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------------------------------------------------------------------
# v1.0.0 🪟 정식판 .exe (PyInstaller --onefile --noconsole) 지원
# ---------------------------------------------------------------------------
def is_frozen() -> bool:
    """PyInstaller 로 묶인 .exe 로 실행 중이면 True."""
    return bool(getattr(sys, "frozen", False))


def resource_root() -> str:
    """읽기 전용 리소스(web/) 의 기준 폴더 — .exe 면 sys._MEIPASS, 아니면 server.py 위치."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return meipass
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def app_root() -> str:
    """.exe / server.py 가 있는 폴더 — 데이터(data/) 를 두는 기본 위치."""
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


class _NullStream:
    """PyInstaller --noconsole(Windows) 에서 sys.stdout / sys.stderr 가 None 이 될 때 대신 쓰는 빈 스트림."""
    encoding = "utf-8"
    errors = "replace"

    def write(self, s):
        return len(s) if s is not None else 0

    def writelines(self, lines):
        for _ in lines:
            pass

    def flush(self):
        pass

    def isatty(self):
        return False

    def readable(self):
        return False

    def writable(self):
        return True

    def close(self):
        pass

    def fileno(self):
        raise OSError("noconsole stream has no file descriptor")


def ensure_std_streams():
    """--noconsole 에서 None 이 된 sys.stdout / sys.stderr 를 안전한 빈 스트림으로 바꾼다.

    이렇게 해 두면 print() · sys.stdout.flush() · print(..., file=sys.stderr) 가
    AttributeError: 'NoneType' object has no attribute ... 로 죽지 않는다.
    """
    if sys.stdout is None:
        sys.stdout = _NullStream()
    if sys.stderr is None:
        sys.stderr = _NullStream()
    return sys.stdout, sys.stderr


ensure_std_streams()

ROOT = resource_root()
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rf4logger import __version__  # noqa: E402
from rf4logger import market as market_mod  # noqa: E402
from rf4logger import ocr as ocr_mod  # noqa: E402
from rf4logger import species as species_mod  # noqa: E402
from rf4logger.capture import CaptureEngine  # noqa: E402
from rf4logger.chime import ChimePlayer  # noqa: E402
from rf4logger.room import RoomSync  # noqa: E402
from rf4logger.spots import ActiveSpots, DEFAULT_SPOTS_URL, DEFAULT_TTL as SPOTS_TTL  # noqa: E402
from rf4logger.storage import Store  # noqa: E402
from rf4logger.regions import PRESET_KEYS, REGION_PRESETS, WATERBODY_BY_ID  # noqa: E402

WEB_DIR = os.path.join(ROOT, "web")
MAPS_DIR = os.path.join(WEB_DIR, "maps")
ASSETS_DIR = os.path.join(WEB_DIR, "assets")
DEFAULT_PORT = 47821
DEFAULT_HOST = "127.0.0.1"
MAX_BODY = 40 * 1024 * 1024

# ---------------------------------------------------------------------------
# v1.0.0 🪟 브라우저 탭을 닫으면 .exe 스스로 종료 (5초 유예)
# ---------------------------------------------------------------------------
AUTO_EXIT_BYE_GRACE = 5.0      # ui-bye 수신 후 이 시간 안에 ui-ping 이 없으면 종료 (F5 새로고침은 ~1초 안에 다시 붙으므로 살아남는다)
# v1.4.3 🛠 ui-ping 끊김 타임아웃으로는 종료하지 않는다 — 브라우저 탭이 최소화되거나 게임 뒤로 가면
# Chromium 이 백그라운드 탭의 setInterval 을 쓰로틀해 생명신호가 15초 넘게 끊길 수 있어, 장시간 대기 중
# .exe 가 스스로 꺼지던 문제(127.0.0.1:47821 ERR_CONNECTION_REFUSED)를 고쳤다. 이제 .exe 는 탭을 실제로
# 닫았을 때(ui-bye → 5초 유예)만 종료된다. 단위 테스트는 ping_timeout 을 직접 넘겨 타임아웃을 검사한다.
AUTO_EXIT_PING_TIMEOUT = None


def auto_exit_enabled() -> bool:
    """.exe(frozen) 면 기본 켜짐 — RF4_AUTO_EXIT=1/0 으로 강제로 켜거나 끌 수 있다."""
    env = os.environ.get("RF4_AUTO_EXIT", "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        return True
    if env in ("0", "false", "no", "off"):
        return False
    return is_frozen()


class UiPresence:
    """브라우저 탭 생존 신호(ui-ping / ui-bye) 추적 — 탭을 닫으면 .exe 가 스스로 종료되게 한다."""

    def __init__(self, bye_grace: float = AUTO_EXIT_BYE_GRACE, ping_timeout: float | None = AUTO_EXIT_PING_TIMEOUT,
                 clock=time.monotonic):
        self.bye_grace = float(bye_grace)
        # ping_timeout 이 None 이거나 0 이하이면 ping 끊김으로는 종료하지 않는다 (기본 비활성)
        try:
            pt = float(ping_timeout) if ping_timeout is not None else 0.0
        except (TypeError, ValueError):
            pt = 0.0
        self.ping_timeout = pt if pt > 0 else None
        self._clock = clock
        self._lock = threading.Lock()
        self.seen = False
        self.last_ping = None
        self.bye_at = None

    def ping(self):
        with self._lock:
            self.seen = True
            self.last_ping = self._clock()
            self.bye_at = None

    def bye(self):
        with self._lock:
            if not self.seen:
                return
            self.bye_at = self._clock()

    def should_exit(self, now=None):
        """종료해야 하면 'bye' 또는 'timeout', 아니면 None."""
        with self._lock:
            if not self.seen:
                return None
            now = self._clock() if now is None else now
            if self.bye_at is not None and (now - self.bye_at) >= self.bye_grace:
                return "bye"
            if self.ping_timeout is not None and self.last_ping is not None and (now - self.last_ping) >= self.ping_timeout:
                return "timeout"
            return None


class AutoExitWatcher(threading.Thread):
    """UiPresence 를 tick 마다 확인해 종료 조건이 되면 on_exit(reason) 을 한 번 부른다."""

    def __init__(self, presence: UiPresence, on_exit, tick: float = 0.25):
        super().__init__(daemon=True, name="rf4-auto-exit")
        self.presence = presence
        self.on_exit = on_exit
        self.tick = float(tick)
        self._stop = threading.Event()
        self.reason = None

    def stop(self):
        self._stop.set()

    def run(self):
        while not self._stop.wait(self.tick):
            reason = self.presence.should_exit()
            if reason:
                self.reason = reason
                try:
                    self.on_exit(reason)
                except Exception:
                    pass
                break
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}


class App:
    """저장소 · 알림음 · 감시 엔진 · 공유 방을 묶은 애플리케이션 상태."""

    def __init__(self, data_dir=None, ocr_backend=None, grabber_factory=None, monitor_previewer=None,
                 spots_url=None, spots_ttl=None, market_grabber_factory=None):
        self.store = Store(data_dir)
        # v1.5.3 🔊 Windows(.exe)에서는 winsound 로 서버가 직접 재생 (브라우저 최소화·백그라운드에서도 즉시 들림)
        self.chime = ChimePlayer(on_log=self._chime_log, cache_dir=os.path.join(self.store.tmp_dir, "chime"),
                                 asset_dir=ASSETS_DIR)
        try:
            if self.store.settings.get("sound", True) is not False:
                self.chime.prewarm(int(self.store.settings.get("volume", 100) or 0),
                                   self.store.settings.get("soundType") or "woof")
        except Exception:
            pass
        self.ocr_backend = ocr_backend if ocr_backend is not None else ocr_mod.make_ocr_backend()
        self.room = RoomSync(self.store, on_log=self._room_log)
        # v1.3.4 🔥 활성 포인트 — Worker /api/spots 를 30분 캐시. 오프라인이어도 시작을 막지 않는다
        self.spots = ActiveSpots(url=spots_url or os.environ.get("RF4_PC_SPOTS_URL") or DEFAULT_SPOTS_URL,
                                 ttl=SPOTS_TTL if spots_ttl is None else spots_ttl)
        # v1.3.2 🖼 모니터 화면 미리보기 주입 훅 (테스트·헤드리스 대체용)
        self.engine = CaptureEngine(self.store, self.chime, self.ocr_backend, grabber_factory=grabber_factory,
                                    room=self.room, monitor_previewer=monitor_previewer)
        # v1.4.7 💰 어시장 일일 은화 자동 인식 — 감시 중(자동 모드)일 때만 0.4초마다 어시장 화면인지 확인하는 별도 데몬 스레드
        # (capture.py 의 조과 감지 루프는 건드리지 않는다 — 게이트는 작은 조각 4개의 픽셀 통계만, 어시장일 때만 OCR)
        self.market = market_mod.MarketWatcher(
            self.store, self.ocr_backend,
            grabber_factory=market_grabber_factory,
            is_active=lambda: bool(self.engine.running and self.engine.mode == "auto"),
            log=self.engine.log,
            monitor_index_getter=self.engine._monitor_index,
            # v1.5.2 💰 어시장 자동 인식으로 은화가 추가되면 그 날짜 합계를 공유 방으로 보낸다 (스레드에서 비동기)
            on_record=self._on_silver_recorded,
        )
        self.market.start()
        # v1.3.5 🌐 공유 방 기본 자동 연결 — 기본 방(rf4-korea)이 켜져 있으면 시작 로그를 엔진에 남기고 백그라운드 스레드를 확인한다
        if self.room.enabled:
            self.room.configure()
        self.started_at = time.time()
        # v1.0.0 🪟 브라우저 탭 생존 신호 + 자동 종료 여부 (exe 기본 켜짐 · RF4_AUTO_EXIT=1)
        self.ui = UiPresence()
        self.auto_exit = auto_exit_enabled()
        # 시작 직후 백그라운드로 활성 포인트를 미리 받아 둔다 (실패·오프라인도 조용히 넘어감)
        threading.Thread(target=self._prefetch_spots, daemon=True, name="rf4-spots-prefetch").start()

    def _prefetch_spots(self):
        try:
            self.spots.get()
        except Exception:
            pass

    def _chime_log(self, msg, kind=""):
        try:
            self.engine.log(msg, kind)
        except Exception:
            pass

    def _on_silver_recorded(self, entry, sale=None):
        """v1.5.2 💰 은화 기록이 바뀌면(자동 인식 · 수동 추가/수정/삭제) 그 날짜를 공유 방 전송 대기열에 넣는다.

        notify_silver 는 대기열에 날짜만 넣고 바로 돌아오므로 어시장 감시 스레드를 막지 않는다.
        """
        try:
            date = entry.get("date") if isinstance(entry, dict) else None
            self.room.notify_silver(date)
        except Exception:
            pass

    def _room_log(self, msg, kind=""):
        # 엔진이 만들어진 뒤에만 로그를 받는다 — 시작 시 configure() 를 한 번 더 불러 첫 안내를 남긴다
        engine = getattr(self, "engine", None)
        if engine is None:
            raise RuntimeError("engine not ready")
        engine.log(msg, kind)

    def state(self):
        st = self.engine.public_state()
        st["now"] = int(time.time() * 1000)
        st["port"] = None
        st["room"] = self.room.public_state()
        # v1.4.7 💰 어시장 자동 인식 상태 — 대시보드가 은화 기록 변화를 감지하는 데 쓴다
        try:
            st["market"] = dict(self.market.stats)
        except Exception:
            st["market"] = {}
        try:
            ents = self.store.get_silver()
            st["silverRev"] = f"{len(ents)}:{ents[-1]['ts'] if ents else 0}"
        except Exception:
            st["silverRev"] = ""
        # v1.5.3 🔊 알림음 재생 주체 — Windows(.exe)는 serverPlayed=True (대시보드는 Web Audio 이중 재생 금지)
        try:
            st["audio"] = self.chime.public_state()
        except Exception:
            st["audio"] = {"serverPlayed": False, "player": "browser", "played": 0,
                           "lastType": "", "lastVolume": None, "lastPlayedAt": None}
        return st

    def apply_settings(self, patch: dict):
        if not isinstance(patch, dict):
            return {"ok": False, "error": "잘못된 요청"}
        patch = dict(patch)
        # v1.3.2 🖼 모니터 미리보기 고르기 — {"monitor": m.index} 도 monitorIndex 로 받아 준다
        if "monitorIndex" not in patch and "monitor" in patch:
            patch["monitorIndex"] = patch["monitor"]
        old = dict(self.store.settings)
        restart_needed = False
        new_mode = None
        if "mode" in patch:
            new_mode = "f12" if patch.get("mode") == "f12" else "auto"
            restart_needed = self.engine.running and new_mode != self.engine.mode
            # stop 전에 mode 는 저장만; 재시작은 아래에서
            patch = dict(patch)
            patch.pop("mode", None)
        updated = self.store.update_settings(patch)
        if any(k in patch for k in ("roomCode", "syncUrl")):
            self.room.configure()
        # v1.3.7 👥 닉네임을 바꾸면 공유 방 접속자 목록에 즉시 새 닉으로 반영한다
        if "playerName" in patch and updated.get("playerName") != old.get("playerName"):
            self.room.nickname_changed()
        if "mapId" in patch and updated.get("mapId") != old.get("mapId"):
            wb = WATERBODY_BY_ID.get(updated.get("mapId"), {})
            n = len(self.store.records_for_waterbody(updated.get("mapId")))
            self.engine.log(f"🗺 수역을 ‘{wb.get('ko', '')}’(으)로 바꿨습니다 — 이 수역의 기록 {n}건만 표시합니다 (다른 수역 기록은 그대로 보관).", "ok")
        if "hotkey" in patch and updated.get("hotkey") != old.get("hotkey"):
            self.engine.arm_hotkey()
        if "monitorIndex" in patch and updated.get("monitorIndex") != old.get("monitorIndex"):
            mon_idx = updated.get("monitorIndex", 1)
            mons = self.engine.get_monitors(force=True)
            label = next((m.get("label") for m in mons if m.get("index") == mon_idx), f"모니터 {mon_idx}")
            self.engine.log(f"🖥 캡처 모니터를 '{label}'(으)로 바꿨습니다.", "ok")
            if self.engine.running and new_mode is None and self.engine.mode == "auto":
                restart_needed = True
                new_mode = "auto"
        if "preset" in patch and updated.get("preset") != old.get("preset"):
            self.engine.log(f"해상도 프리셋을 '{REGION_PRESETS[updated['preset']]['label']}'(으)로 바꿨습니다.", "ok")
        if "sound" in patch and bool(updated.get("sound")) and not bool(old.get("sound")):
            self.chime.preview(int(updated.get("volume", 100)), updated.get("soundType", "woof"))
        if "soundType" in patch and updated.get("soundType") != old.get("soundType"):
            self.chime.preview(int(updated.get("volume", 100)), updated.get("soundType", "woof"))
        if any(k in patch for k in ("sound", "volume", "soundType")):
            # v1.5.3 🔊 바뀐 소리·음량의 WAV 를 미리 만들어 두어 다음 알림음이 지연 없이 바로 나게
            try:
                self.chime.prewarm(int(updated.get("volume", 100) or 0), updated.get("soundType") or "woof")
            except Exception:
                pass
        if new_mode is not None:
            self.store.update_settings({"mode": new_mode})
            if restart_needed:
                self.engine.stop(silent=True)
                res = self.engine.start(new_mode)
                if not res.get("ok"):
                    return {"ok": False, "error": res.get("error", "모드를 바꾸지 못했습니다.")}
            elif not self.engine.running:
                pass
        return {"ok": True}

    def close(self):
        try:
            self.market.stop()
        except Exception:
            pass
        try:
            self.room.stop()
        except Exception:
            pass
        try:
            self.engine.close()
        except Exception:
            pass
        try:
            self.chime.close()
        except Exception:
            pass

    # ------------------------------------------------------------------ v1.3.9 ✏️ 조과 직접 수정
    def edit_record(self, rid: str, patch: dict):
        """조과 기록의 어종·무게·길이·수역을 직접 수정한다.

        · fish 를 고치고 OCR 원문(fishRaw)이 ‘미상’이 아니면 오인식 별칭으로 자동 학습한다.
        · 예상 은화를 다시 계산하고 manualEdited=True 로 표시한다.
        · 수정한 조과를 공유 방에 다시 보내 친구 지도·👑 1등 배지도 갱신되게 한다.
        반환: (응답 dict, HTTP 상태 코드)
        """
        if not isinstance(patch, dict):
            return {"ok": False, "error": "잘못된 요청"}, 400
        before = self.store.get_record(rid)
        if not before:
            return {"ok": False, "error": "기록을 찾을 수 없습니다."}, 404
        fields = {}
        if "fish" in patch:
            if patch.get("fish") is not None and not isinstance(patch.get("fish"), str):
                return {"ok": False, "error": "어종은 글자로 입력하세요."}, 400
            fields["fish"] = patch.get("fish") or ""
        if "weightG" in patch:
            v = patch.get("weightG")
            if v is None or (isinstance(v, str) and not v.strip()):
                fields["weightG"] = None
            else:
                try:
                    w = float(v)
                except (TypeError, ValueError):
                    return {"ok": False, "error": "무게는 숫자(g)로 입력하세요."}, 400
                if not (w == w) or w < 0 or w > 1000000:
                    return {"ok": False, "error": "무게는 0 ~ 1,000,000 g 사이로 입력하세요."}, 400
                fields["weightG"] = w
        if "lengthCm" in patch:
            v = patch.get("lengthCm")
            if v is None or (isinstance(v, str) and not v.strip()):
                fields["lengthCm"] = None
            else:
                try:
                    ln = float(v)
                except (TypeError, ValueError):
                    return {"ok": False, "error": "길이는 숫자(cm)로 입력하세요."}, 400
                if not (ln == ln) or ln < 0 or ln > 1000:
                    return {"ok": False, "error": "길이는 0 ~ 1,000 cm 사이로 입력하세요."}, 400
                fields["lengthCm"] = ln
        if "waterbody" in patch:
            wb = patch.get("waterbody")
            if wb not in WATERBODY_BY_ID:
                return {"ok": False, "error": "알 수 없는 수역입니다."}, 400
            fields["waterbody"] = wb
        if not fields:
            return {"ok": False, "error": "수정할 내용이 없습니다."}, 400
        updated = self.store.edit_record(rid, fields)
        if not updated:
            return {"ok": False, "error": "기록을 찾을 수 없습니다."}, 404
        learned = None
        if "fish" in fields:
            raw = str(before.get("fishRaw") or before.get("ocrRawFish") or before.get("rawFish") or "").strip()
            corrected = updated.get("fish") or ""
            if self.store.learn_alias(raw, corrected):
                learned = {"from": raw, "to": corrected}
        # 수정된 조과를 공유 방에 다시 보낸다 (Worker 가 같은 id 를 덮어씀)
        try:
            self.room.requeue_record(rid)
        except Exception:
            pass
        # 로그 한 줄 — 어종·무게·길이·수역 중 바뀐 것만
        parts = []
        if (before.get("fish") or "") != (updated.get("fish") or ""):
            parts.append(f"어종 ‘{before.get('fish') or '미상'}’ → ‘{updated.get('fish') or '미상'}’")
        if before.get("weightG") != updated.get("weightG"):
            ow = f"{before.get('weightG'):,} g" if before.get("weightG") is not None else "—"
            nw = f"{updated.get('weightG'):,} g" if updated.get("weightG") is not None else "—"
            parts.append(f"무게 {ow} → {nw}")
        if before.get("lengthCm") != updated.get("lengthCm"):
            ol = f"{before.get('lengthCm'):g} cm" if before.get("lengthCm") is not None else "—"
            nl = f"{updated.get('lengthCm'):g} cm" if updated.get("lengthCm") is not None else "—"
            parts.append(f"길이 {ol} → {nl}")
        if before.get("waterbody") != updated.get("waterbody"):
            parts.append(f"수역 → {WATERBODY_BY_ID.get(updated.get('waterbody'), {}).get('ko', updated.get('waterbody'))}")
        tail = f" · 💡 ‘{learned['from']}’ 오인식도 자동 학습" if learned else ""
        try:
            self.engine.log("✏️ 조과 직접 수정 — " + (", ".join(parts) or "값 갱신") + tail, "ok")
        except Exception:
            pass
        return {
            "ok": True,
            "record": self.store.record_public(updated),
            "learnedAlias": learned,
            "aliases": self.store.get_aliases(),
            "aliasCount": len(self.store.aliases),
        }, 200


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "RF4CatchLoggerPC/" + __version__
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # 조용히
            pass

        # ------------------------------------------------------------- helpers
        def _send_bytes(self, data: bytes, ctype: str, status: int = 200, cache: str = "no-store"):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            try:
                self.wfile.write(data)
            except Exception:
                pass

        def _json(self, obj, status: int = 200):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send_bytes(data, "application/json; charset=utf-8", status)

        def _read_body(self) -> bytes:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0:
                return b""
            if length > MAX_BODY:
                return b""
            return self.rfile.read(length)

        def _read_json(self):
            raw = self._read_body()
            if not raw:
                return {}
            try:
                obj = json.loads(raw.decode("utf-8"))
                return obj if isinstance(obj, dict) else {}
            except Exception:
                return {}

        # ------------------------------------------------------------- GET
        def do_GET(self):
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            q = urllib.parse.parse_qs(parsed.query)
            if path in STATIC_FILES:
                fname, ctype = STATIC_FILES[path]
                fpath = os.path.join(WEB_DIR, fname)
                try:
                    with open(fpath, "rb") as f:
                        data = f.read()
                except OSError:
                    return self._json({"ok": False, "error": "파일을 찾을 수 없습니다."}, 404)
                return self._send_bytes(data, ctype)
            if path.startswith("/assets/"):
                # v1.3.1 테마 에셋 (web/assets/*.png — 순대 배지 · 파비콘 · 마스코트) — 파일 이름만 허용
                # v1.4.2 🐶 순대 멍! 알림음 (assets/short-woof.mp3 = audio/mpeg)
                name = urllib.parse.unquote(path[len("/assets/"):])
                # v1.5.3 🔊 .exe(winsound) 알림음용 WAV 에셋 (web/assets/*.wav = audio/wav)
                if not name or "/" in name or "\\" in name or name.startswith(".") or not name.lower().endswith((".png", ".ico", ".svg", ".mp3", ".wav")):
                    return self._json({"ok": False, "error": "에셋을 찾을 수 없습니다."}, 404)
                p = os.path.abspath(os.path.join(ASSETS_DIR, os.path.basename(name)))
                if not p.startswith(os.path.abspath(ASSETS_DIR) + os.sep) or not os.path.exists(p):
                    return self._json({"ok": False, "error": "에셋을 찾을 수 없습니다."}, 404)
                if p.lower().endswith(".png"):
                    ctype = "image/png"
                elif p.lower().endswith(".ico"):
                    ctype = "image/x-icon"
                elif p.lower().endswith(".mp3"):
                    ctype = "audio/mpeg"
                elif p.lower().endswith(".wav"):
                    ctype = "audio/wav"
                else:
                    ctype = "image/svg+xml"
                try:
                    with open(p, "rb") as f:
                        data = f.read()
                except OSError:
                    return self._json({"ok": False, "error": "에셋을 읽지 못했습니다."}, 404)
                return self._send_bytes(data, ctype, cache="public, max-age=3600")
            if path.startswith("/maps/"):
                # 수역 지도 이미지 (web/maps/*.webp) — 파일 이름만 허용
                name = urllib.parse.unquote(path[len("/maps/"):])
                if not name or "/" in name or "\\" in name or name.startswith(".") or not name.lower().endswith(".webp"):
                    return self._json({"ok": False, "error": "지도를 찾을 수 없습니다."}, 404)
                p = os.path.abspath(os.path.join(MAPS_DIR, os.path.basename(name)))
                if not p.startswith(os.path.abspath(MAPS_DIR) + os.sep) or not os.path.exists(p):
                    return self._json({"ok": False, "error": "지도를 찾을 수 없습니다."}, 404)
                try:
                    with open(p, "rb") as f:
                        data = f.read()
                except OSError:
                    return self._json({"ok": False, "error": "지도를 읽지 못했습니다."}, 404)
                return self._send_bytes(data, "image/webp", cache="public, max-age=3600")
            if path.startswith("/clips/"):
                name = urllib.parse.unquote(path[len("/clips/"):])
                p = app.store.clip_path(name)
                if not p:
                    return self._json({"ok": False, "error": "클립을 찾을 수 없습니다."}, 404)
                ctype = "image/webp" if p.lower().endswith(".webp") else mimetypes.guess_type(p)[0] or "image/png"
                try:
                    with open(p, "rb") as f:
                        data = f.read()
                except OSError:
                    return self._json({"ok": False, "error": "클립을 읽지 못했습니다."}, 404)
                return self._send_bytes(data, ctype)
            if path == "/api/state":
                return self._json(app.state())
            if path == "/api/monitors":
                return self._json({"ok": True, "monitors": app.engine.get_monitors(force=True),
                                   "monitorIndex": app.store.settings.get("monitorIndex", 1)})
            if path == "/api/monitor-previews":
                # v1.3.2 🖼 모니터 1·2 화면을 실제로 찍어 작은 JPEG 미리보기로 돌려준다 (헤드리스는 ok:False)
                try:
                    mw = int((q.get("max_w") or ["360"])[0])
                except (TypeError, ValueError):
                    mw = 360
                mw = max(120, min(640, mw))
                res = app.engine.get_monitor_previews(mw)
                if isinstance(res, dict):
                    res = dict(res)
                    res["monitorIndex"] = app.store.settings.get("monitorIndex", 1)
                return self._json(res if isinstance(res, dict) else {"ok": False, "error": "잘못된 응답", "monitors": []})
            if path == "/api/health":
                return self._json({"ok": True, "app": "rf4-catch-logger-pc", "version": __version__})
            if path == "/api/active-spots":
                # v1.3.4 🔥 오늘의 활성 포인트 (Cloudflare Worker /api/spots · 30분 메모리 캐시)
                # ?refresh=1 이면 새로 받아 올 때까지 잠깐 기다렸다가 돌려준다 (긴 새로고침)
                force = (q.get("refresh") or q.get("force") or [""])[0] in ("1", "true", "yes")
                return self._json(app.spots.get(force=force))
            if path == "/api/records":
                wb_id = (q.get("waterbody") or [""])[0]
                show_all = (q.get("all") or [""])[0] in ("1", "true", "yes") or wb_id in ("all", "*")
                with app.store.lock:
                    if show_all:
                        recs = list(app.store.records)
                    elif wb_id:
                        recs = [r for r in app.store.records if r.get("waterbody") == wb_id]
                    else:
                        cur = app.store.settings.get("mapId")
                        recs = [r for r in app.store.records if r.get("waterbody") == cur]
                    return self._json({"ok": True, "records": [app.store.record_public(r) for r in recs]})
            if path == "/favicon.ico":
                return self._send_bytes(b"", "image/x-icon", 204)
            if path == "/api/species":
                # v1.3.9 ✏️ 조과 직접 수정 — 252종 한국어 어종 자동완성 목록
                return self._json({"ok": True, "count": species_mod.COUNT, "species": list(species_mod.SPECIES_LIST)})
            if path == "/api/aliases":
                # v1.3.9 ✏️ 오인식 자동 학습 별칭 (data/aliases.json)
                al = app.store.get_aliases()
                return self._json({"ok": True, "count": len(al), "aliases": al})
            if path == "/api/silver":
                # v1.4.6 💰 은화 기록 (data/silver.json) — {ok, entries, todayTotal, today, total, byDate}
                summ = app.store.silver_summary()
                return self._json({"ok": True, **summ})
            return self._json({"ok": False, "error": "not found"}, 404)

        # ------------------------------------------------------------- POST
        def do_POST(self):
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            q = urllib.parse.parse_qs(parsed.query)
            if path == "/api/ui-ping":
                # v1.0.0 🪟 브라우저 탭이 살아 있다는 신호 (약 2초마다)
                self._read_body()
                app.ui.ping()
                return self._json({"ok": True, "autoExit": bool(app.auto_exit)})
            if path == "/api/ui-bye":
                # v1.0.0 🪟 탭을 닫았다는 신호 (pagehide · sendBeacon) — 5초 안에 ping 이 없으면 종료
                self._read_body()
                app.ui.bye()
                return self._json({"ok": True})
            if path == "/api/start":
                body = self._read_json()
                res = app.engine.start(body.get("mode"), body.get("folder"))
                return self._json(res, 200 if res.get("ok") else 400)
            if path == "/api/stop":
                self._read_body()
                return self._json(app.engine.stop())
            if path == "/api/settings":
                res = app.apply_settings(self._read_json())
                return self._json(res, 200 if res.get("ok") else 400)
            if path == "/api/snap":
                self._read_body()
                res = app.engine.snap_now("hotkey")
                return self._json(res, 200 if res.get("ok") else 400)
            if path == "/api/shot":
                raw = self._read_body()
                name = ""
                if q.get("name"):
                    name = urllib.parse.unquote(q["name"][0])
                elif self.headers.get("X-File-Name"):
                    name = urllib.parse.unquote(self.headers.get("X-File-Name"))
                if not raw:
                    return self._json({"ok": False, "error": "빈 파일"}, 400)
                res = app.engine.process_upload(raw, name or "screenshot")
                return self._json(res, 200 if res.get("ok") else 400)
            if path == "/api/record/delete":
                body = self._read_json()
                rid = str(body.get("id") or "")
                ok = app.store.delete_record(rid)
                if ok:
                    app.engine.log("스냅을 삭제했습니다.", "")
                return self._json({"ok": ok}, 200 if ok else 404)
            if path == "/api/records/clear":
                body = self._read_json()
                cur = app.store.settings.get("mapId")
                wb = WATERBODY_BY_ID.get(cur) or {}
                if body.get("all") is True or str(body.get("scope") or "").lower() == "all":
                    n = app.store.clear_records(None)
                    if n:
                        app.engine.log(f"모든 수역의 메모장을 비웠습니다 ({n}건).", "warn")
                    return self._json({"ok": True, "cleared": n, "scope": "all"})
                target = body.get("waterbody") or body.get("mapId") or cur
                if target not in WATERBODY_BY_ID:
                    target = cur
                n = app.store.clear_records(target)
                wb_t = WATERBODY_BY_ID.get(target) or {}
                if n:
                    app.engine.log(f"‘{wb_t.get('ko', '')}’ 수역의 메모장을 비웠습니다 ({n}건) — 다른 수역 기록은 그대로입니다.", "warn")
                return self._json({"ok": True, "cleared": n, "scope": "waterbody", "waterbody": target})
            if path == "/api/room/sync":
                self._read_body()
                return self._json({"ok": True, "room": app.room.sync_now()})
            if path == "/api/room/clear":
                self._read_body()
                return self._json({"ok": True, "room": app.room.clear_remote()})
            if path == "/api/chime":
                body = self._read_json()
                vol = body.get("volume")
                if vol is None:
                    vol = app.store.settings.get("volume", 100)
                try:
                    vol = max(0, min(100, int(vol)))
                except (TypeError, ValueError):
                    vol = 100
                from rf4logger.chime import normalize_sound_type
                stype = normalize_sound_type(body.get("type") or body.get("soundType") or app.store.settings.get("soundType"))
                app.chime.preview(vol, stype)
                return self._json({"ok": True, "volume": vol, "type": stype})
            if path == "/api/log":
                return self._json({"ok": True, "logs": app.state().get("logs", [])})
            if path == "/api/aliases/clear":
                self._read_body()
                n = app.store.clear_aliases()
                return self._json({"ok": True, "cleared": n, "count": 0, "aliases": {}})
            if path.startswith("/api/records/") and path.endswith("/edit") and path.count("/") == 4:
                # v1.3.9 ✏️ 조과 직접 수정 — POST /api/records/{id}/edit
                rid = urllib.parse.unquote(path[len("/api/records/"):-len("/edit")])
                res, status = app.edit_record(rid, self._read_json())
                return self._json(res, status)
            if path == "/api/silver":
                # v1.4.6 💰 은화 기록 추가 — 어시장 판매 화면 자동 인식(예정) · 직접 기록 훅
                # body: {amount(필수, 0 이상 숫자), ts?, date?, waterbody?, source?('auto'|'manual'), note?}
                ent = app.store.add_silver(self._read_json())
                if not ent:
                    return self._json({"ok": False, "error": "은화 금액(0 이상 숫자)을 보내 주세요."}, 400)
                app.room.notify_silver(ent.get("date"))  # v1.5.2 💰 그 날짜 판매 은화 합계를 공유 방으로
                summ = app.store.silver_summary()
                return self._json({"ok": True, "entry": ent, **summ})
            return self._json({"ok": False, "error": "not found"}, 404)

        # ------------------------------------------------------------- PATCH
        def do_PATCH(self):
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            q = urllib.parse.parse_qs(parsed.query)
            if path.startswith("/api/records/") and path.count("/") == 3:
                # v1.3.9 ✏️ 조과 직접 수정 — PATCH /api/records/{id}
                rid = urllib.parse.unquote(path[len("/api/records/"):])
                res, status = app.edit_record(rid, self._read_json())
                return self._json(res, status)
            if path == "/api/silver":
                # v1.5.2 💰 은화 기록 1건 수정 — PATCH /api/silver?id=... (body 에 바꿀 값)
                body = self._read_json()
                sid = (q.get("id") or [""])[0] or str(body.get("id") or "")
                before = next((e for e in app.store.get_silver() if e.get("id") == sid), None)
                if before is None:
                    return self._json({"ok": False, "error": "은화 기록을 찾을 수 없습니다."}, 404)
                ent = app.store.update_silver(sid, body)
                if not ent:
                    return self._json({"ok": False, "error": "은화 금액(0 이상 숫자)을 보내 주세요."}, 400)
                for d in {before.get("date"), ent.get("date")}:
                    app.room.notify_silver(d)
                return self._json({"ok": True, "entry": ent, **app.store.silver_summary()})
            self._read_body()
            return self._json({"ok": False, "error": "not found"}, 404)

        # ------------------------------------------------------------- DELETE
        def do_DELETE(self):
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            q = urllib.parse.parse_qs(parsed.query)
            if path == "/api/aliases":
                # v1.3.9 ✏️ 학습된 별칭 비우기 — ?raw=... 를 주면 그 원문 별칭만 지운다
                self._read_body()
                raw = (q.get("raw") or [""])[0]
                if raw:
                    removed = app.store.remove_alias(raw)
                    al = app.store.get_aliases()
                    return self._json({"ok": True, "removed": removed, "count": len(al), "aliases": al})
                n = app.store.clear_aliases()
                return self._json({"ok": True, "cleared": n, "count": 0, "aliases": {}})
            if path == "/api/silver":
                # v1.4.6 💰 은화 기록 1건 삭제 — DELETE /api/silver?id=...
                self._read_body()
                sid = (q.get("id") or [""])[0]
                before = next((e for e in app.store.get_silver() if e.get("id") == sid), None)
                removed = app.store.delete_silver(sid)
                if not removed:
                    return self._json({"ok": False, "error": "은화 기록을 찾을 수 없습니다."}, 404)
                app.room.notify_silver(before.get("date") if before else None)  # v1.5.2 💰 삭제 뒤 그 날짜 합계를 다시 보낸다
                return self._json({"ok": True, "removed": True, **app.store.silver_summary()})
            self._read_body()
            return self._json({"ok": False, "error": "not found"}, 404)

    return Handler


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def create_app(data_dir=None, ocr_backend=None, grabber_factory=None, monitor_previewer=None,
               spots_url=None, spots_ttl=None, market_grabber_factory=None) -> App:
    return App(data_dir=data_dir, ocr_backend=ocr_backend, grabber_factory=grabber_factory,
               monitor_previewer=monitor_previewer, spots_url=spots_url, spots_ttl=spots_ttl,
               market_grabber_factory=market_grabber_factory)


def make_server(app: App, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
    handler = make_handler(app)
    httpd = LocalServer((host, port), handler)
    return httpd


def _is_existing_instance(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.8) as r:
            obj = json.loads(r.read().decode("utf-8"))
        return bool(obj.get("ok")) and obj.get("app") == "rf4-catch-logger-pc"
    except Exception:
        return False


def open_browser_later(url: str, delay: float = 0.6):
    def _go():
        time.sleep(delay)
        try:
            webbrowser.open(url)
        except Exception:
            pass
    threading.Thread(target=_go, daemon=True).start()


def main(argv=None):
    ensure_std_streams()
    ap = argparse.ArgumentParser(description="RF4 조과 기록기 PC판 로컬 서버")
    ap.add_argument("--host", default=os.environ.get("RF4_PC_HOST", DEFAULT_HOST))
    ap.add_argument("--port", type=int, default=int(os.environ.get("RF4_PC_PORT", DEFAULT_PORT)))
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)

    port = args.port
    if _is_existing_instance(port):
        url = f"http://127.0.0.1:{port}/"
        print(f"이미 RF4 조과 기록기 PC판이 실행 중입니다 — 브라우저를 엽니다: {url}")
        if not args.no_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        return 0

    app = create_app(data_dir=args.data_dir)
    httpd = None
    last_err = None
    for try_port in range(port, port + 10):
        try:
            httpd = make_server(app, args.host, try_port)
            port = try_port
            break
        except OSError as e:
            last_err = e
            if e.errno not in (errno.EADDRINUSE, errno.EACCES):
                raise
    if httpd is None:
        print(f"서버를 열지 못했습니다 ({last_err}).")
        return 1

    url = f"http://{args.host}:{port}/"
    print("=" * 62)
    print(f"  🎣 RF4 조과 기록기 PC판 v{__version__}")
    print(f"  대시보드: {url}")
    print(f"  데이터 폴더: {app.store.data_dir}")
    ocr_info = app.ocr_backend.info()
    if ocr_info.get("available"):
        print(f"  OCR: Windows 내장 OCR ({ocr_info.get('lang') or 'ko-KR'}) 준비됨")
    else:
        print(f"  OCR: 사용 불가 — {ocr_info.get('reason')}")
    print("  이 창을 닫으면 서버가 종료됩니다. (Ctrl+C)")
    if app.auto_exit:
        print(f"  브라우저 탭을 닫으면 {AUTO_EXIT_BYE_GRACE:.0f}초 뒤 프로그램도 자동으로 종료됩니다.")
    print("=" * 62)
    sys.stdout.flush()
    if not args.no_browser:
        open_browser_later(url)

    # v1.4.3 🪟 탭을 닫은 뒤(ui-bye) 5초 뒤 httpd 를 내려 .exe 가 깔끔하게 종료된다 — ping 끊김 타임아웃은 비활성(장시간 대기 먹통 방지)
    watcher = None
    if app.auto_exit:
        def _shutdown_from_watcher(reason):
            try:
                print(f"  브라우저 탭이 닫혀({reason}) 서버를 종료합니다.")
                sys.stdout.flush()
            except Exception:
                pass
            try:
                httpd.shutdown()
            except Exception:
                pass
        watcher = AutoExitWatcher(app.ui, _shutdown_from_watcher)
        watcher.start()
    try:
        httpd.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        print("\n서버를 종료합니다...")
    finally:
        if watcher is not None:
            watcher.stop()
        try:
            httpd.server_close()
        except Exception:
            pass
        app.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

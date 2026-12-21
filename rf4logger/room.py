# -*- coding: utf-8 -*-
"""🌐 공유 방(room-sync) 클라이언트 — Cloudflare Worker 릴레이와 조과를 주고받는다.

설정 `settings.json` 의 `syncUrl` (릴레이 주소) 과 `roomCode` (방 코드) 가 **둘 다**
채워졌을 때만 동작한다. 비어 있으면 완전히 꺼진 상태(네트워크 요청 없음)다.

릴레이 프로토콜 (같은 규칙을 Cloudflare Worker 에 구현하면 됩니다):
  · POST {syncUrl}/api/rooms/{roomCode}/catches   body = 조과 JSON (아래 payload)
        → 2xx 이면 전송 성공 (응답 예: {"ok": true})
  · GET  {syncUrl}/api/rooms/{roomCode}/catches
        → 2xx, 응답 JSON 예: {"ok": true, "catches": [ 조과 JSON, ... ]}
             ({"records": [...]} 또는 배열 그대로도 허용)
  조과 JSON 필드: id, playerName, waterbody, waterbodyName, x, y, fish,
                  weightG, lengthCm, grade, silverEst, capturedAt, playTimeSec, source, appVersion

· 내 조과는 OCR 이 끝난(어종·무게·길이가 채워진) 뒤 한 번 전송한다.
· 다른 사람의 조과는 `id` 로 중복 제거해 `data/room_cache.json` 에 보관하고,
  대시보드 상태(state["room"]["remote"])로 보여 준다.
· v1.3.7 👥 현재 접속자 — 매 GET 폴링 응답의 onlineCount · onlineUsers 를 읽어 대시보드에 보여 준다.
  PC 마다 다른 익명 clientId(settings.json)를 쓰고, 25초마다(그리고 방 시작 · 닉네임 변경 즉시)
  GET 주소에 ?clientId=...&nick=... 를 붙여 마지막으로 본 시각을 갱신한다 (Worker 가 120초 안에 본
  clientId 를 접속 중으로 세고, 150초 TTL 키로 정리한다).
· 모든 HTTP 요청은 백그라운드 스레드에서 4초 타임아웃으로 돌기 때문에
  감시·캡처·대시보드를 절대 막지 않는다.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
import urllib.request

from . import __version__
from .regions import WATERBODY_BY_ID


def _num(v):
    if v is None or v == "":
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n == n and abs(n) != float("inf") else None


def _coord(v):
    n = _num(v)
    if n is None or abs(n) > 5000:
        return None
    if n == int(n):
        return int(n)
    return round(n, 2)


def _text(v, limit):
    s = str(v if v is not None else "")
    s = "".join(ch for ch in s if ch >= " " or ch == "\t")
    return " ".join(s.split())[:limit]


class RoomSync:
    """공유 방 클라이언트 (백그라운드 전송·수신 스레드)."""

    def __init__(self, store, on_log=None, poll_interval: float = 2.0, timeout: float = 4.0,
                 presence_interval: float = 25.0):
        self.store = store
        self.on_log = on_log
        self.poll_interval = max(0.05, float(poll_interval or 2.0))
        self.timeout = float(timeout or 4.0)
        # v1.3.7 👥 현재 접속자 — 25초마다(그리고 방 시작·닉네임 변경 즉시) 내 접속을 알린다
        self.presence_interval = max(1.0, float(presence_interval or 25.0))
        self.client_id = store.get_client_id()
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None

        self.enabled = False
        self.sync_url = ""
        self.room_code = ""
        self._logged_cfg = None

        self._pending = set()       # 보낼 기록 id
        self._sent = set()          # 이미 보낸 기록 id
        self._remote = []           # 다른 플레이어의 조과 (최신순)
        self._seen_remote = set()   # 받은 원격 조과 id (중복 제거)
        self._connected = False
        self._last_sync_at = None
        self._last_error = ""
        self._posted = 0
        self._received = 0
        # v1.3.7 👥 현재 접속자 (Worker 가 돌려준 최신 접속 목록)
        self._online_users = []     # [{nick, clientId}]
        self._online_count = 0
        self._presence_dirty = True
        self._last_presence_at = 0.0
        self._cache_path = os.path.join(store.data_dir, "room_cache.json")
        self._dirty = False
        self._load_cache()
        self.configure()

    # ------------------------------------------------------------------ settings
    def configure(self):
        """settings 의 syncUrl·roomCode 를 다시 읽어 켜고 끈다 (settings 변경 시 호출)."""
        s = self.store.settings
        url = _text(s.get("syncUrl"), 300).rstrip("/")
        if not (url.lower().startswith("http://") or url.lower().startswith("https://")):
            url = ""
        code = _text(s.get("roomCode"), 32)
        enabled = bool(url and code)
        with self.lock:
            was = self.enabled
            was_cfg = (self.sync_url, self.room_code)
            self.sync_url = url
            self.room_code = code
            self.enabled = enabled
            if not enabled:
                self._connected = False
                self._last_error = ""
                self._online_users = []
                self._online_count = 0
                self._presence_dirty = True
            elif (url, code) != was_cfg:
                # 방이 바뀌면 새 방에 즉시 내 접속을 알리고 이전 방의 접속 목록은 버린다
                self._presence_dirty = True
                self._last_presence_at = 0.0
                self._online_users = []
                self._online_count = 0
        if enabled:
            cfg = (url, code)
            if cfg != self._logged_cfg:
                if self._log(f"🌐 공유 방 연결 준비 — 방 ‘{code}’ · {url} (백그라운드로 조과를 주고받습니다)", "ok"):
                    self._logged_cfg = cfg
            # 아직 안 보낸 최근 기록(최대 50건)을 전송 대기열에 넣는다 — 방을 켜면 기존 조과도 곧 공유된다
            with self.lock:
                for rec in list(self.store.records)[:50]:
                    rid = rec.get("id")
                    if rid and rid not in self._sent:
                        self._pending.add(str(rid))
            self._ensure_thread()
            self._wake.set()
        elif was:
            self._logged_cfg = None
            self._wake.set()  # 대기 중인 스레드를 깨워 바로 종료시킨다
            self._log("🌐 공유 방 연결을 껐습니다.", "")

    def _ensure_thread(self):
        with self.lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="rf4-room-sync")
            self._thread.start()

    def nickname_changed(self):
        """v1.3.7 👥 닉네임이 바뀌면 다음 폴링에서 즉시 새 닉으로 접속을 알린다."""
        with self.lock:
            self._presence_dirty = True
            self._last_presence_at = 0.0
            enabled = self.enabled
        if enabled:
            self._wake.set()

    def stop(self):
        self._stop.set()
        self._wake.set()
        th = self._thread
        self._thread = None
        if th is not None and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=1.5)
        self._save_cache(force=True)

    # ------------------------------------------------------------------ log
    def _log(self, msg, kind=""):
        if self.on_log:
            try:
                self.on_log(msg, kind)
                return True
            except Exception:
                pass
        return False

    # ------------------------------------------------------------------ cache
    def _load_cache(self):
        try:
            with open(self._cache_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            raw = None
        if not isinstance(raw, dict):
            return
        try:
            self._sent = {str(x) for x in (raw.get("sent") or []) if str(x).strip()}
            self._seen_remote = {str(x) for x in (raw.get("seen") or []) if str(x).strip()}
            rem = raw.get("remote")
            if isinstance(rem, list):
                self._remote = [self._normalize_remote(c) for c in rem if isinstance(c, dict) and c.get("id")]
                for r in self._remote:
                    self._seen_remote.add(r["id"])
        except Exception:
            pass

    def _save_cache(self, force=False):
        with self.lock:
            if not self._dirty and not force:
                return
            obj = {
                "sent": sorted(self._sent)[-500:],
                "seen": sorted(self._seen_remote)[-1000:],
                "remote": [dict(r) for r in self._remote[:200]],
            }
            self._dirty = False
        try:
            tmp = self._cache_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self._cache_path)
        except Exception:
            pass

    # ------------------------------------------------------------------ payload
    def build_payload(self, rec: dict) -> dict:
        wb_id = rec.get("waterbody") or ""
        wb = WATERBODY_BY_ID.get(wb_id)
        return {
            "id": rec.get("id"),
            "playerName": _text(rec.get("playerName"), 24),
            "waterbody": wb_id,
            "waterbodyName": wb["ko"] if wb else "",
            "x": rec.get("x"),
            "y": rec.get("y"),
            "fish": _text(rec.get("fish"), 60),
            "weightG": rec.get("weightG"),
            "lengthCm": rec.get("lengthCm"),
            "grade": _text(rec.get("grade"), 40),
            "silverEst": rec.get("silverEst"),
            "capturedAt": rec.get("capturedAt"),
            "playTimeSec": rec.get("playTimeSec"),
            "source": rec.get("source") or "",
            "appVersion": __version__,
        }

    def _normalize_remote(self, c: dict) -> dict:
        wb_id = _text(c.get("waterbody"), 64)
        wb_name = _text(c.get("waterbodyName"), 40)
        if wb_id in WATERBODY_BY_ID:
            wb_name = wb_name or WATERBODY_BY_ID[wb_id]["ko"]
        elif not wb_id and wb_name:
            # 이름만 온 경우 id 도 찾아 둔다
            for w in WATERBODY_BY_ID.values():
                if w["ko"] == wb_name or w["en"] == wb_name:
                    wb_id = w["id"]
                    break
        return {
            "id": _text(c.get("id"), 64),
            "playerName": _text(c.get("playerName"), 24),
            "waterbody": wb_id,
            "waterbodyName": wb_name,
            "x": _coord(c.get("x")),
            "y": _coord(c.get("y")),
            "fish": _text(c.get("fish"), 60),
            "weightG": None if c.get("weightG") is None else int(round(_num(c.get("weightG")) or 0)),
            "lengthCm": None if c.get("lengthCm") is None else round(_num(c.get("lengthCm")) or 0, 2),
            "grade": _text(c.get("grade"), 40),
            "silverEst": None if _num(c.get("silverEst")) is None else round(_num(c.get("silverEst")), 1),
            "capturedAt": None if c.get("capturedAt") is None else int(_num(c.get("capturedAt")) or 0),
            "playTimeSec": None if c.get("playTimeSec") is None else max(0, int(_num(c.get("playTimeSec")) or 0)),
            "source": _text(c.get("source"), 16),
        }

    def _urls(self):
        base = self.sync_url.rstrip("/")
        code = urllib.parse.quote(self.room_code, safe="")
        return f"{base}/api/rooms/{code}/catches"

    def _poll_url(self, include_presence: bool = False):
        """v1.3.7 👥 폴링 URL — include_presence 면 내 clientId·닉네임을 쿼리로 붙여 접속을 갱신한다."""
        url = self._urls()
        if include_presence:
            nick = _text(self.store.settings.get("playerName"), 24)
            qs = urllib.parse.urlencode({"clientId": self.client_id, "nick": nick})
            url = f"{url}?{qs}"
        return url

    # ------------------------------------------------------------------ notify
    def notify_record(self, rid: str):
        """새 기록/OCR 갱신 알림 → 다음 주기에 전송 대기열에 넣는다 (꺼져 있으면 아무 것도 안 함)."""
        if not rid:
            return
        with self.lock:
            if not self.enabled:
                return
            rid = str(rid)
            if rid in self._sent:
                return
            self._pending.add(rid)
        self._wake.set()

    def pending_count(self):
        with self.lock:
            return len(self._pending)

    def requeue_record(self, rid: str):
        """v1.3.9 ✏️ 직접 수정된 조과를 한 번 더 보낸다.

        이미 보낸 기록(_sent)이라도 전송 대기열에 다시 넣어 Worker 에 같은 id 로 다시 올린다.
        Worker 는 같은 id 를 새 내용으로 덮어쓰므로 친구 지도·👑 1등 배지에도 수정 내용이 반영된다.
        """
        if not rid:
            return
        rid = str(rid)
        with self.lock:
            if not self.enabled:
                return
            self._sent.discard(rid)
            self._pending.add(rid)
        self._wake.set()

    # ------------------------------------------------------------------ http
    def _http_json(self, method: str, url: str, body=None):
        data = None
        headers = {"Accept": "application/json", "User-Agent": f"RF4CatchLoggerPC/{__version__}"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                if not raw:
                    return True, {}
                try:
                    return True, json.loads(raw.decode("utf-8"))
                except Exception:
                    return True, {}
        except Exception as e:
            return False, str(e)

    # ------------------------------------------------------------------ sync cycle
    def sync_once(self):
        """전송 대기열 비우기 + 새 원격 조과·접속자 받기 (한 번의 동기화 사이클)."""
        with self.lock:
            if not self.enabled:
                return
            base_url = self._urls()
            pending = list(self._pending)
            now = time.time()
            include_presence = bool(self._presence_dirty or (now - self._last_presence_at) >= self.presence_interval)
            poll_url = self._poll_url(include_presence) if include_presence else base_url
        self._flush_pending(base_url, pending)
        self._poll_remote(poll_url, sent_presence=include_presence)
        self._save_cache()

    def _flush_pending(self, url: str, pending):
        if not pending:
            return
        now_ms = time.time() * 1000
        for rid in pending:
            rec = self.store.get_record(rid)
            if not rec:
                with self.lock:
                    self._pending.discard(rid)
                continue
            # OCR 이 아직 안 끝난 새 기록은 어종·무게·길이가 채워질 때까지 잠깐 기다린다
            if rec.get("ocrStatus") == "pending" and (now_ms - (rec.get("capturedAt") or 0)) < 8000:
                continue
            payload = self.build_payload(rec)
            ok, res = self._http_json("POST", url, payload)
            if not ok:
                with self.lock:
                    self._connected = False
                    self._last_error = f"전송 실패: {res}"[:200]
                return
            with self.lock:
                self._pending.discard(rid)
                self._sent.add(rid)
                self._posted += 1
                self._connected = True
                self._last_error = ""
                self._last_sync_at = int(time.time() * 1000)
                self._dirty = True
            who = payload.get("playerName") or "나"
            fish = payload.get("fish") or "조과"
            w = payload.get("weightG")
            wtxt = f" {int(w):,} g" if isinstance(w, (int, float)) and w else ""
            self._log(f"🌐 공유 방에 보냈습니다 — {who} · {fish}{wtxt}", "ok")

    def _poll_remote(self, url: str, sent_presence: bool = False):
        ok, res = self._http_json("GET", url)
        if not ok:
            with self.lock:
                self._connected = False
                self._last_error = f"수신 실패: {res}"[:200]
            return
        catches = []
        online_users = None
        online_count = None
        if isinstance(res, list):
            catches = res
        elif isinstance(res, dict):
            for k in ("catches", "records", "items", "data"):
                v = res.get(k)
                if isinstance(v, list):
                    catches = v
                    break
            if not catches and isinstance(res.get("room"), dict):
                v = res["room"].get("catches")
                if isinstance(v, list):
                    catches = v
            if isinstance(res.get("onlineUsers"), list):
                online_users = res.get("onlineUsers")
            if res.get("onlineCount") is not None:
                online_count = res.get("onlineCount")
        own_ids = {r["id"] for r in self.store.records}
        new_ones = []
        with self.lock:
            self._connected = True
            self._last_error = ""
            self._last_sync_at = int(time.time() * 1000)
            if sent_presence:
                self._last_presence_at = time.time()
                self._presence_dirty = False
            if online_users is not None:
                clean = []
                for u in online_users[:50]:
                    if not isinstance(u, dict):
                        continue
                    clean.append({
                        "nick": _text(u.get("nick") or u.get("nickname") or "", 24) or "익명",
                        "clientId": _text(u.get("clientId") or u.get("cid") or "", 64),
                    })
                self._online_users = clean
            if online_count is not None:
                try:
                    self._online_count = max(0, int(online_count))
                except (TypeError, ValueError):
                    pass
            elif online_users is not None:
                self._online_count = len(self._online_users)
            # 내가 목록에 없다(동시 첫 접속 경합 · TTL 만료 등) → 다음 폴링에서 즉시 내 접속을 다시 알린다
            if online_users is not None and self.enabled and self.client_id:
                if self.client_id not in {u.get("clientId") for u in self._online_users}:
                    self._presence_dirty = True
                    self._last_presence_at = 0.0
            for c in catches:
                if not isinstance(c, dict):
                    continue
                cid = _text(c.get("id"), 64)
                if not cid:
                    continue
                # 내가 보낸 조과가 되돌아온 것은 표시하지 않는다
                if cid in own_ids or cid in self._sent:
                    continue
                norm = self._normalize_remote(c)
                if cid in self._seen_remote:
                    # 같은 id → 중복 추가하지 않고, 늦게 채워진 필드만 갱신
                    for i, r in enumerate(self._remote):
                        if r.get("id") == cid:
                            merged = dict(r)
                            for k, v in norm.items():
                                if v not in (None, "", 0) or k == "weightG":
                                    if v is not None:
                                        merged[k] = v
                            self._remote[i] = merged
                            break
                    continue
                self._seen_remote.add(cid)
                self._remote.insert(0, norm)
                self._received += 1
                new_ones.append(norm)
            if len(self._remote) > 200:
                self._remote = self._remote[:200]
            if new_ones:
                self._dirty = True
        for n in new_ones:
            fish = n.get("fish") or "어종 미인식"
            w = n.get("weightG")
            wtxt = f" {int(w):,} g" if isinstance(w, (int, float)) and w else ""
            coord = f" · 📍 {n['x']}:{n['y']}" if n.get("x") is not None and n.get("y") is not None else ""
            wb = f" · {n['waterbodyName']}" if n.get("waterbodyName") else ""
            self._log(f"🌐 공유 방 새 조과 — {n.get('playerName') or '플레이어'} · {fish}{wtxt}{wb}{coord}", "ok")

    # ------------------------------------------------------------------ api helpers
    def sync_now(self):
        """대시보드 ‘지금 동기화’ 버튼 — 한 사이클을 즉시 돌린다."""
        with self.lock:
            enabled = self.enabled
        if enabled:
            self.sync_once()
        return self.public_state()

    def clear_remote(self):
        with self.lock:
            self._remote = []
            self._seen_remote = set()
            self._received = 0
            self._dirty = True
        self._save_cache(force=True)
        return self.public_state()

    def public_state(self):
        s = self.store.settings
        with self.lock:
            return {
                "enabled": bool(self.enabled),
                "running": bool(self._thread is not None and self._thread.is_alive()),
                "connected": bool(self._connected),
                "syncUrl": s.get("syncUrl", "") or "",
                "roomCode": s.get("roomCode", "") or "",
                "customized": bool(s.get("roomCustomized")),
                "lastSyncAt": self._last_sync_at,
                "lastError": self._last_error or "",
                "sent": self._posted,
                "received": self._received,
                "pending": len(self._pending),
                "remote": [dict(r) for r in self._remote],
                # v1.3.7 👥 현재 접속자 수 · 닉네임 목록
                "onlineCount": int(self._online_count),
                "onlineUsers": [dict(u) for u in self._online_users],
            }

    # ------------------------------------------------------------------ thread
    def _loop(self):
        while not self._stop.is_set():
            if not self.enabled:
                break  # 꺼지면 스레드를 정리한다 (다시 켜면 configure() 가 새 스레드를 띄운다)
            try:
                self.sync_once()
            except Exception as e:  # noqa: BLE001 — 스레드는 절대 죽지 않는다
                with self.lock:
                    self._last_error = f"동기화 오류: {e}"[:200]
            self._wake.wait(self.poll_interval)
            self._wake.clear()

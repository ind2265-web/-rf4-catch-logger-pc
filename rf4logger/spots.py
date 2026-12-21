# -*- coding: utf-8 -*-
"""🔥 활성 포인트(오늘의 핫스팟) — Cloudflare Worker /api/spots 클라이언트 (v1.3.4).

매일 아침 갱신되는 rf4db.com 'Recent spots' 데이터를
`https://rf4-room-sync.rf4logger.workers.dev/api/spots` 에서 내려받아
메모리에 30분 동안 캐시한다. 오프라인·서버 오류일 때는 마지막 성공 캐시를
그대로 쓰거나 빈 목록으로 조용히 넘어가 앱 시작·대시보드가 절대 멈추지 않는다.

응답(Worker → 앱):
  {"ok": true, "updatedAt": "2026-12-21T03:03:29Z",
   "spots": {"level_001_lake": [{"coord": "53:87", "x": 53, "y": 87,
                                 "catches": 327, "fishes": ["Crucian Carp", ...]}, ...], ...}}
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request

from . import __version__
from .regions import WATERBODY_BY_ID

DEFAULT_SPOTS_URL = "https://rf4-room-sync.rf4logger.workers.dev/api/spots"
DEFAULT_TTL = 30 * 60      # 30분 캐시
DEFAULT_TIMEOUT = 4.0      # 오프라인일 때 최대 4초만 기다린다
RETRY_SECONDS = 20.0       # 실패 후 같은 요청을 곧바로 반복하지 않는다


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    if n != n or abs(n) == float("inf"):
        return None
    return int(n) if n == int(n) else round(n, 2)


def _int(v):
    n = _num(v)
    return int(n) if n is not None else None


def _text(v, limit):
    s = str(v if v is not None else "")
    s = "".join(ch for ch in s if ch >= " " or ch == "\t")
    return " ".join(s.split())[:limit]


def sanitize_spots(raw) -> dict:
    """{regionId: [spot, ...]} 를 안전한 형식으로 다듬는다 (모르는 수역·잘못된 값 버림)."""
    out = {}
    if not isinstance(raw, dict):
        return out
    for region, arr in raw.items():
        if not isinstance(region, str) or region not in WATERBODY_BY_ID:
            continue
        if not isinstance(arr, list):
            continue
        clean = []
        for s in arr[:30]:
            if not isinstance(s, dict):
                continue
            x = _num(s.get("x"))
            y = _num(s.get("y"))
            if x is None or y is None:
                continue
            coord = _text(s.get("coord"), 24) or f"{x}:{y}"
            fishes_raw = s.get("fishes") if isinstance(s.get("fishes"), list) else []
            fishes = []
            for f in fishes_raw[:10]:
                t = _text(f, 60)
                if t:
                    fishes.append(t)
            catches = _int(s.get("catches"))
            clean.append({
                "coord": coord,
                "x": x,
                "y": y,
                "catches": max(0, catches) if catches is not None else 0,
                "fishes": fishes,
            })
        if clean:
            out[region] = clean
    return out


class ActiveSpots:
    """활성 포인트 백그라운드 로더 + 30분 TTL 메모리 캐시."""

    def __init__(self, url=None, ttl=DEFAULT_TTL, timeout=DEFAULT_TIMEOUT):
        env_url = os.environ.get("RF4_PC_SPOTS_URL") or ""
        self.url = (url or env_url or DEFAULT_SPOTS_URL).strip()
        self.ttl = float(ttl if ttl is not None else DEFAULT_TTL)
        self.timeout = float(timeout if timeout is not None else DEFAULT_TIMEOUT)
        self.lock = threading.RLock()
        self.updated_at = None
        self.spots = {}
        self._fetched_at = 0.0
        self._attempted_at = 0.0
        self.last_error = ""
        self.online = True
        self._thread = None

    # ------------------------------------------------------------------ state
    def _age(self):
        return max(0.0, time.time() - self._fetched_at) if self._fetched_at else None

    def is_fresh(self):
        with self.lock:
            return bool(self._fetched_at) and (time.time() - self._fetched_at) < self.ttl

    def _loading(self):
        return bool(self._thread is not None and self._thread.is_alive())

    def load_payload(self, payload, error=""):
        """테스트·오프라인 번들용 — 페이로드를 직접 캐시에 넣는다."""
        with self.lock:
            if isinstance(payload, dict) and isinstance(payload.get("spots"), dict):
                self.spots = sanitize_spots(payload["spots"])
                self.updated_at = payload.get("updatedAt")
                self._fetched_at = time.time()
                self.last_error = str(error or "")
                self.online = not bool(error)

    def public_state(self):
        with self.lock:
            age = self._age()
            return {
                "ok": True,
                "updatedAt": self.updated_at,
                "spots": {k: [dict(s) for s in v] for k, v in self.spots.items()},
                "regions": len(self.spots),
                "cached": bool(age is not None and age < self.ttl),
                "ageSec": None if age is None else int(age),
                "offline": not self.online,
                "error": self.last_error or "",
                "loading": self._loading(),
                "url": self.url,
            }

    # ------------------------------------------------------------------ fetch
    def _fetch_worker(self):
        req = urllib.request.Request(self.url, headers={
            "Accept": "application/json",
            "User-Agent": f"RF4CatchLoggerPC/{__version__}",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
            obj = json.loads(raw.decode("utf-8"))
            if not isinstance(obj, dict) or not isinstance(obj.get("spots"), dict):
                raise ValueError("invalid /api/spots payload")
            spots = sanitize_spots(obj.get("spots"))
            with self.lock:
                self.spots = spots
                self.updated_at = obj.get("updatedAt") if isinstance(obj.get("updatedAt"), str) else None
                self._fetched_at = time.time()
                self.last_error = ""
                self.online = True
        except Exception as e:  # noqa: BLE001 — 오프라인이어도 앱은 계속 돈다
            with self.lock:
                # 실패해도 마지막 성공 캐시(stale)는 그대로 둔다
                self.last_error = str(e)[:200]
                self.online = False

    def _start_fetch(self):
        with self.lock:
            if self._thread is not None and self._thread.is_alive():
                return self._thread
            self._attempted_at = time.time()
            self._thread = threading.Thread(target=self._fetch_worker, daemon=True, name="rf4-active-spots")
            self._thread.start()
            return self._thread

    def get(self, force=False, wait=False):
        """캐시가 신선하면 즉시 반환. 아니면 백그라운드로 갱신하고 바로 반환한다.

        force=True 이면 갱신을 기다렸다가(wait 기본 True) 결과를 돌려준다.
        """
        now = time.time()
        with self.lock:
            fresh = bool(self._fetched_at) and (now - self._fetched_at) < self.ttl
            attempted = self._attempted_at
        if fresh and not force:
            return self.public_state()
        if not force and attempted and (now - attempted) < min(RETRY_SECONDS, self.ttl):
            return self.public_state()
        t = self._start_fetch()
        if force or wait:
            t.join(timeout=self.timeout + 1.5)
        return self.public_state()

    def refresh(self, timeout=None):
        """동기 새로고침 (테스트·수동 갱신용)."""
        old = self.timeout
        if timeout is not None:
            self.timeout = float(timeout)
        try:
            self._attempted_at = time.time()
            self._fetch_worker()
        finally:
            self.timeout = old
        return self.public_state()

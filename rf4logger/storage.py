# -*- coding: utf-8 -*-
"""세션 저장소 — settings.json · records.json · clips/ 폴더.

모든 데이터는 앱 폴더의 `data/` 안에만 저장됩니다 (외부 업로드 없음).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid

from . import parsing as _parsing
from . import silver as _silver
from . import species as _species
from .chime import DEFAULT_SOUND_TYPE, clean_sound_type, normalize_sound_type
from .regions import (
    DEFAULT_PRESET,
    PRESET_KEYS,
    WATERBODIES,
    WATERBODY_BY_ID,
    normalize_preset_key,
    preset_region,
    sanitize_region,
)

VALID_SOURCES = ("auto", "f12", "hotkey", "file")
# v1.4.6 💰 은화 입출금 기록 — source: auto(어시장 판매 화면 자동 인식 예정) · manual(직접 입력)
VALID_SILVER_SOURCES = ("auto", "manual")

# v1.3.5 🌐 공유 방 기본 자동 연결 — 첫 실행(또는 예전 설정에 방 값이 비어 있을 때) 쓰는 기본 방
DEFAULT_SYNC_URL = "https://rf4-room-sync.rf4logger.workers.dev"
DEFAULT_ROOM_CODE = "rf4-korea"


def default_room_settings():
    """기본 공유 방 값. 테스트 격리용 환경변수 RF4_PC_DISABLE_DEFAULT_ROOM=1 이면 꺼진 기본값."""
    if os.environ.get("RF4_PC_DISABLE_DEFAULT_ROOM", "").strip() in ("1", "true", "yes", "on"):
        return "", ""
    return DEFAULT_SYNC_URL, DEFAULT_ROOM_CODE


def _can_write_dir(path: str) -> bool:
    """폴더를 만들 수 있고 실제로 파일을 하나 썼다 지울 수 있는지 확인."""
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, f".write_test_{os.getpid()}")
        with open(probe, "wb") as f:
            f.write(b"ok")
        os.remove(probe)
        return True
    except OSError:
        return False


def frozen_data_dir(exe_dir: str | None = None, local_appdata: str | None = None) -> str:
    """v1.0.0 🪟 PyInstaller .exe 옆의 data/ — .exe 폴더에 쓸 수 없으면 %LOCALAPPDATA%/RF4CatchLogger/data."""
    if exe_dir is None:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    candidate = os.path.join(exe_dir, "data")
    if _can_write_dir(candidate):
        return candidate
    if local_appdata is None:
        local_appdata = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(local_appdata, "RF4CatchLogger", "data")


def default_data_dir() -> str:
    env = os.environ.get("RF4_PC_DATA_DIR")
    if env:
        return os.path.abspath(env)
    if getattr(sys, "frozen", False):
        # v1.0.0 🪟 .exe 옆 data/ (쓰기 불가면 %LOCALAPPDATA%/RF4CatchLogger/data)
        return frozen_data_dir()
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


def default_f12_folder() -> str:
    if os.name == "nt":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            # CSIDL_PERSONAL = 5 (내 문서)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return os.path.join(buf.value, "Russian Fishing 4", "Screenshots")
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents", "Russian Fishing 4", "Screenshots")


def new_id() -> str:
    return "s" + format(int(time.time() * 1000), "x") + uuid.uuid4().hex[:5]


def _atomic_write_json(path: str, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _num(v):
    if v is None or v == "":
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n == n and abs(n) != float("inf") else None


def _valid_date_str(s) -> bool:
    """'YYYY-MM-DD' 형식의 실제 달력 날짜인지 확인 (v1.4.6 💰 silver.json)."""
    if not isinstance(s, str) or len(s) != 10 or s[4] != "-" or s[7] != "-":
        return False
    try:
        time.strptime(s, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _local_date(ts_ms=None) -> str:
    """epoch ms → 로컬 시간대(KST) 'YYYY-MM-DD'."""
    t = time.time() if ts_ms is None else (float(ts_ms) / 1000.0)
    return time.strftime("%Y-%m-%d", time.localtime(t))


def _silver_num(v):
    """은화 합계 표시용 숫자 — 정수면 int, 아니면 소수 둘째 자리까지 (v1.4.7 어시장 자동 인식: 142.85 같은 실제 판매 은화 정밀도 유지)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0
    if f != f or abs(f) == float("inf"):
        return 0
    r = round(f)
    return int(r) if abs(f - r) < 0.005 else round(f, 2)


def _clean_text(v, limit, collapse_ws=True):
    s = str(v if v is not None else "")
    s = "".join(ch for ch in s if ch >= " " or ch == "\t")
    if collapse_ws:
        s = " ".join(s.split())
    else:
        s = s.strip()
    return s[:limit]


def _clean_url(v):
    s = _clean_text(v, 300)
    if not s:
        return ""
    if not (s.lower().startswith("http://") or s.lower().startswith("https://")):
        return ""
    return s


def _coord(v):
    n = _num(v)
    if n is None or abs(n) > 5000:
        return None
    if n == int(n):
        return int(n)
    return round(n, 2)


class Store:
    def __init__(self, data_dir: str | None = None):
        self.data_dir = os.path.abspath(data_dir or default_data_dir())
        self.clips_dir = os.path.join(self.data_dir, "clips")
        self.tmp_dir = os.path.join(self.data_dir, "tmp")
        os.makedirs(self.clips_dir, exist_ok=True)
        os.makedirs(self.tmp_dir, exist_ok=True)
        self.settings_path = os.path.join(self.data_dir, "settings.json")
        self.records_path = os.path.join(self.data_dir, "records.json")
        # v1.3.9 ✏️ 오인식 자동 학습 별칭 — OCR 원문 → 사용자가 고친 어종
        self.aliases_path = os.path.join(self.data_dir, "aliases.json")
        # v1.4.6 💰 은화 기록 — 어시장 판매 화면 인식(예정) · 직접 기록한 은화 입출금
        self.silver_path = os.path.join(self.data_dir, "silver.json")
        self.lock = threading.RLock()
        self.settings = self._load_settings()
        self.records = self._load_records()
        self.aliases = self._load_aliases()
        self.silver = self._load_silver()
        _species.set_aliases(self.aliases)

    # ------------------------------------------------------------------ settings
    def default_settings(self):
        def_url, def_code = default_room_settings()
        return {
            "sound": True,
            "volume": 100,
            # v1.4.2 🐶 순대 멍! 알림음(woof 기본) · puppy · squeak · ding · coin
            "soundType": DEFAULT_SOUND_TYPE,
            "preset": DEFAULT_PRESET,
            "presetChosen": False,
            "mapId": WATERBODIES[0]["id"],
            "playerName": "",
            "roomCode": def_code,
            "syncUrl": def_url,
            "roomCustomized": False,
            "hotkey": "F9",
            "f12Folder": default_f12_folder(),
            "monitorIndex": 1,
            "mode": "auto",
            "regions": {"catch": preset_region(DEFAULT_PRESET)},
            "regionRev": 1,
        }

    def _load_settings(self):
        defs = self.default_settings()
        try:
            with open(self.settings_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            raw = None
        if not isinstance(raw, dict):
            return defs
        out = dict(defs)
        out["sound"] = raw.get("sound") is not False
        v = _num(raw.get("volume"))
        out["volume"] = max(0, min(100, int(round(v if v is not None else 100))))
        # v1.4.2 알림음 종류 — 저장값이 없거나 모르는 값이면 기본 'woof'(🐶 순대 멍!)
        out["soundType"] = normalize_sound_type(raw.get("soundType"))
        preset = normalize_preset_key(raw.get("preset"))
        # v1.4.2: 설정 파일에 저장된 예전 선택(4k · qhd · fhd · 16:10 · 21:9 · ultrawide)은
        # 정식 화면 크기 키로 살려 두고, 한 번도 고르지 않았거나 모르는 값이면 ✨ 자동(auto)이 된다.
        out["preset"] = preset or DEFAULT_PRESET
        out["presetChosen"] = bool(raw.get("presetChosen"))
        map_id = raw.get("mapId")
        out["mapId"] = map_id if map_id in WATERBODY_BY_ID else WATERBODIES[0]["id"]
        out["playerName"] = _clean_text(raw.get("playerName"), 24)
        # v1.3.7 👥 현재 접속자 — 익명이어도 PC마다 다른 안정적인 클라이언트 id (없으면 get_client_id() 가 만들어 저장)
        out["clientId"] = _clean_text(raw.get("clientId"), 64)
        raw_code = _clean_text(raw.get("roomCode"), 32)
        raw_url = _clean_url(raw.get("syncUrl"))
        if raw.get("roomCustomized"):
            # 사용자가 🌐 공유 방에서 직접 바꾸거나 끈 값 — 빈 값도 그대로 존중한다
            out["roomCode"] = raw_code
            out["syncUrl"] = raw_url
            out["roomCustomized"] = True
        else:
            # 첫 실행 · v1.3.4 이하 설정(빈 값 = 예전 기본 꺼짐) → 비어 있는 값만 기본 방으로 채운다
            out["roomCode"] = raw_code or defs["roomCode"]
            out["syncUrl"] = raw_url or defs["syncUrl"]
            out["roomCustomized"] = False
        hk = str(raw.get("hotkey") or "F9")[:24]
        out["hotkey"] = hk or "F9"
        folder = raw.get("f12Folder")
        out["f12Folder"] = str(folder)[:500] if isinstance(folder, str) and folder.strip() else defs["f12Folder"]
        out["mode"] = "f12" if raw.get("mode") == "f12" else "auto"
        mi = _num(raw.get("monitorIndex"))
        out["monitorIndex"] = max(1, min(32, int(round(mi)))) if (mi is not None and mi >= 1) else 1
        regs = raw.get("regions")
        reg = sanitize_region(regs.get("catch")) if isinstance(regs, dict) else None
        if out["preset"] == "custom":
            # 직접 맞춤 — 저장해 둔 사용자 영역을 그대로 보존한다
            out["regions"] = {"catch": reg or preset_region("auto")}
        elif out["preset"] == "auto":
            # 자동 — 실제 크롭·HUD 영역은 캐처가 화면 크기(W, H)로 그때마다 고른다
            out["regions"] = {"catch": preset_region("auto")}
        elif reg and not out["presetChosen"]:
            out["regions"] = {"catch": reg}
        else:
            out["regions"] = {"catch": preset_region(out["preset"])}
        return out

    def save_settings(self):
        with self.lock:
            _atomic_write_json(self.settings_path, self.settings)

    def get_client_id(self) -> str:
        """v1.3.7 👥 현재 접속자 집계용 안정적인 익명 클라이언트 id (settings.json 에 저장).

        같은 PC 에서 새로고침·재실행을 해도 같은 id 라서 한 PC 가 두 명으로 세어지지 않고,
        다른 PC(또는 다른 데이터 폴더)는 서로 다른 id 라 닉네임이 비어 있어도 각각 1명으로 잡힌다.
        """
        with self.lock:
            cid = str(self.settings.get("clientId") or "").strip()
            if not cid:
                cid = uuid.uuid4().hex
                self.settings["clientId"] = cid
                try:
                    self.save_settings()
                except Exception:
                    pass
            return cid

    def update_settings(self, patch: dict):
        patch = dict(patch or {})
        # v1.3.2 🖼 모니터 미리보기 고르기 — {"monitor": 2} 도 monitorIndex 의 별칭으로 받는다
        if "monitorIndex" not in patch and "monitor" in patch:
            patch["monitorIndex"] = patch["monitor"]
        with self.lock:
            s = self.settings
            if "sound" in patch:
                s["sound"] = bool(patch["sound"])
            if "volume" in patch:
                v = _num(patch["volume"])
                if v is not None:
                    s["volume"] = max(0, min(100, int(round(v))))
            if "soundType" in patch:
                st = clean_sound_type(patch.get("soundType"))
                if st:
                    s["soundType"] = st
            if "preset" in patch:
                key = normalize_preset_key(patch["preset"])
                if key:
                    s["preset"] = key
                    s["presetChosen"] = True
                    if key == "custom":
                        # 직접 맞춤 — 지금 저장된 사용자 영역을 그대로 둔다
                        cur = s.get("regions") if isinstance(s.get("regions"), dict) else None
                        reg = sanitize_region((cur or {}).get("catch"))
                        s["regions"] = {"catch": reg or preset_region("auto")}
                    else:
                        s["regions"] = {"catch": preset_region(key)}
            if "mapId" in patch:
                if patch["mapId"] in WATERBODY_BY_ID:
                    s["mapId"] = patch["mapId"]
            if "playerName" in patch:
                s["playerName"] = _clean_text(patch.get("playerName"), 24)
            if "roomCode" in patch or "syncUrl" in patch:
                # 🌐 공유 방 값을 직접 저장한 순간부터는 사용자의 선택(빈 값 = 끄기 포함)을 기본값으로 덮지 않는다
                s["roomCustomized"] = True
            if "roomCode" in patch:
                s["roomCode"] = _clean_text(patch.get("roomCode"), 32)
            if "syncUrl" in patch:
                s["syncUrl"] = _clean_url(patch.get("syncUrl"))
            if "hotkey" in patch:
                hk = str(patch["hotkey"] or "").strip()[:24]
                if hk:
                    s["hotkey"] = hk
            if "f12Folder" in patch:
                folder = str(patch["f12Folder"] or "").strip()[:500]
                if folder:
                    s["f12Folder"] = folder
            if "monitorIndex" in patch:
                mi = _num(patch.get("monitorIndex"))
                if mi is not None and mi >= 1:
                    s["monitorIndex"] = max(1, min(32, int(round(mi))))
            if "mode" in patch:
                s["mode"] = "f12" if patch["mode"] == "f12" else "auto"
            self.save_settings()
            return dict(s)

    def apply_preset_auto(self, key: str):
        """(레거시) 화면 비율에 맞춰 프리셋을 자동 적용 — ‘자동’ 프리셋(v1.4.2)이 생긴 뒤로는 쓰지 않는다."""
        key = normalize_preset_key(key)
        with self.lock:
            s = self.settings
            if not key or s.get("presetChosen") or s.get("preset") == DEFAULT_PRESET:
                return False
            if s["preset"] == key:
                return False
            s["preset"] = key
            s["regions"] = {"catch": preset_region(key)}
            self.save_settings()
            return True

    def region(self, W=None, H=None):
        """지금 프리셋의 조과 팝업 기본 영역.

        ✨ 자동(auto)은 실제 캡처 화면 크기 (W, H) 가 주어지면 그 비율의 레이아웃
        (16:9 · 16:10 · 4:3 · 21:9)을 고른다. 크기 없이 부르면 16:9 기본 영역.
        """
        with self.lock:
            key = normalize_preset_key(self.settings.get("preset") or DEFAULT_PRESET)
            reg = dict(self.settings["regions"]["catch"])
        if key == "auto" and W and H:
            return preset_region("auto", W, H)
        return reg

    # ------------------------------------------------------------------ records
    def _sanitize_record(self, r):
        if not isinstance(r, dict):
            return None
        rid = str(r.get("id") or "").strip()
        if not rid:
            return None
        wb_id = r.get("waterbody")
        if not isinstance(wb_id, str) or wb_id not in WATERBODY_BY_ID:
            # 예전(v1.0.x) 기록 또는 깨진 값 — 현재 선택된 수역으로 분류
            cur = self.settings.get("mapId") if isinstance(self.settings, dict) else None
            wb_id = cur if cur in WATERBODY_BY_ID else WATERBODIES[0]["id"]
        rec = {
            "id": rid,
            "capturedAt": int(_num(r.get("capturedAt")) or int(time.time() * 1000)),
            "playTimeSec": None if r.get("playTimeSec") is None else max(0, int(_num(r.get("playTimeSec")) or 0)),
            "source": r.get("source") if r.get("source") in VALID_SOURCES else "hotkey",
            "fileName": str(r.get("fileName") or "")[:160],
            "clipFile": str(r.get("clipFile") or ""),
            "clipW": None if r.get("clipW") is None else int(_num(r.get("clipW")) or 0),
            "clipH": None if r.get("clipH") is None else int(_num(r.get("clipH")) or 0),
            "clipTight": bool(r.get("clipTight")),
            "clipRev": int(_num(r.get("clipRev")) or 0),
            "fish": str(r.get("fish") or "")[:60],
            # v1.3.9 ✏️ 어종을 직접 수정해도 지우지 않고 보존하는 OCR 원문 (ocrRawFish / rawFish 도 받는다)
            "fishRaw": str(r.get("fishRaw") or r.get("ocrRawFish") or r.get("rawFish") or "")[:80],
            "fishSnapped": bool(r.get("fishSnapped")),
            "manualEdited": bool(r.get("manualEdited")),
            "weightG": None if r.get("weightG") is None else int(round(_num(r.get("weightG")) or 0)),
            "lengthCm": None if r.get("lengthCm") is None else round(_num(r.get("lengthCm")) or 0, 2),
            "grade": _parsing.normalize_grade(r.get("grade")),
            "silverEst": None,
            "waterbody": wb_id,
            "playerName": _clean_text(r.get("playerName"), 24),
            "x": _coord(r.get("x")),
            "y": _coord(r.get("y")),
            "ocrStatus": r.get("ocrStatus") if r.get("ocrStatus") in ("pending", "done", "unavailable", "failed") else "pending",
            "ocrMs": None if r.get("ocrMs") is None else int(_num(r.get("ocrMs")) or 0),
            "ocrEngine": str(r.get("ocrEngine") or ""),
            "ocrText": str(r.get("ocrText") or "")[:240],
            "ocrAt": None if r.get("ocrAt") is None else int(_num(r.get("ocrAt")) or 0),
        }
        # 🪙 예상 은화 — 저장된 값이 있으면 쓰고, 없으면 무게·어종·등급으로 근사 계산
        se = _num(r.get("silverEst"))
        if se is None and rec["weightG"]:
            se = _silver.estimate_silver(rec["weightG"], rec["fish"] or rec["fishRaw"], rec["grade"])
        if se is not None and se >= 0:
            rec["silverEst"] = round(se, 1) if se < 10 else int(round(se))
        return rec

    def _load_records(self):
        try:
            with open(self.records_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            raw = []
        out = []
        if isinstance(raw, list):
            for item in raw:
                rec = self._sanitize_record(item)
                if not rec:
                    continue
                if not rec["clipFile"]:
                    # 클립 파일 경로가 비어 있으면 관례대로 찾는다
                    for ext in (".webp", ".png"):
                        p = os.path.join(self.clips_dir, rec["id"] + ext)
                        if os.path.exists(p):
                            rec["clipFile"] = "clips/" + rec["id"] + ext
                            break
                if not rec["clipFile"]:
                    continue
                out.append(rec)
        return out

    def save_records(self):
        with self.lock:
            _atomic_write_json(self.records_path, self.records)

    def add_record(self, rec):
        with self.lock:
            rec = dict(rec or {})
            if not str(rec.get("playerName") or "").strip():
                rec["playerName"] = self.settings.get("playerName", "") or ""
            if rec.get("waterbody") not in WATERBODY_BY_ID:
                rec["waterbody"] = self.settings.get("mapId", WATERBODIES[0]["id"])
            full = self._sanitize_record(rec)
            self.records.insert(0, full)
            self.save_records()
            return full

    def update_record(self, rid: str, patch: dict):
        with self.lock:
            for rec in self.records:
                if rec["id"] == rid:
                    for k, v in patch.items():
                        if k in rec and k != "id":
                            rec[k] = v
                    clean = self._sanitize_record(rec)
                    rec.clear()
                    rec.update(clean)
                    self.save_records()
                    return dict(rec)
            return None

    def edit_record(self, rid: str, patch: dict):
        """v1.3.9 ✏️ 조과 직접 수정 — fish · weightG · lengthCm · waterbody 를 바꾸고

        예상 은화(silverEst)를 새 값으로 다시 계산해 records.json 에 저장한다.
        OCR 원문(fishRaw)은 자동 학습에 계속 쓰도록 그대로 보존한다.
        """
        patch = dict(patch or {})
        with self.lock:
            for rec in self.records:
                if rec["id"] != rid:
                    continue
                if "fish" in patch:
                    fish = _clean_text(patch.get("fish"), 60)
                    if fish:
                        sn = _species.snap_species(fish)
                        if sn.get("matched") and sn.get("name"):
                            fish = str(sn["name"])[:60]
                    rec["fish"] = fish
                    rec["fishSnapped"] = False
                if "weightG" in patch:
                    w = _num(patch.get("weightG"))
                    rec["weightG"] = None if w is None else max(0, int(round(w)))
                if "lengthCm" in patch:
                    ln = _num(patch.get("lengthCm"))
                    rec["lengthCm"] = None if ln is None else max(0.0, round(ln, 2))
                if "waterbody" in patch and patch.get("waterbody") in WATERBODY_BY_ID:
                    rec["waterbody"] = patch["waterbody"]
                rec["manualEdited"] = True
                # 🪙 예상 은화 — 바뀐 어종·무게·등급으로 다시 계산
                w = rec.get("weightG")
                rec["silverEst"] = (
                    _silver.estimate_silver(w, rec.get("fish") or rec.get("fishRaw") or "", rec.get("grade") or "")
                    if w else None
                )
                clean = self._sanitize_record(rec)
                rec.clear()
                rec.update(clean)
                self.save_records()
                return dict(rec)
            return None

    # ------------------------------------------------------------------ aliases (v1.3.9)
    def _load_aliases(self):
        try:
            with open(self.aliases_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            raw = None
        out = {}
        if isinstance(raw, dict):
            for k, v in raw.items():
                if not isinstance(k, str) or not isinstance(v, str):
                    continue
                ks = _clean_text(k, 80)
                vs = _clean_text(v, 60)
                if _species.is_learnable_alias(ks, vs):
                    out[ks] = vs
        return out

    def save_aliases(self):
        with self.lock:
            _atomic_write_json(self.aliases_path, self.aliases)

    def get_aliases(self):
        with self.lock:
            return dict(self.aliases)

    def learn_alias(self, raw, corrected):
        """OCR 원문(raw) → 고친 어종(corrected) 별칭을 배워 data/aliases.json 에 저장한다.

        ‘미상’ 같은 자리표시자·빈 이름·이미 같은 이름은 배우지 않는다.
        새로 저장했으면 True.
        """
        raw_s = _clean_text(raw, 80)
        cor_s = _clean_text(corrected, 60)
        if not _species.is_learnable_alias(raw_s, cor_s):
            return False
        rq = _species.norm(raw_s)
        with self.lock:
            for k in [k for k in self.aliases if _species.norm(k) == rq and k != raw_s]:
                self.aliases.pop(k, None)
            if self.aliases.get(raw_s) == cor_s:
                _species.set_aliases(self.aliases)
                return False
            self.aliases[raw_s] = cor_s
            self.save_aliases()
            _species.set_aliases(self.aliases)
            return True

    def remove_alias(self, raw) -> bool:
        rq = _species.norm(_clean_text(raw, 80))
        with self.lock:
            keys = [k for k in self.aliases if _species.norm(k) == rq]
            for k in keys:
                self.aliases.pop(k, None)
            if keys:
                self.save_aliases()
                _species.set_aliases(self.aliases)
            return bool(keys)

    def clear_aliases(self) -> int:
        with self.lock:
            n = len(self.aliases)
            self.aliases = {}
            self.save_aliases()
            _species.set_aliases(self.aliases)
            return n

    def get_record(self, rid: str):
        with self.lock:
            for rec in self.records:
                if rec["id"] == rid:
                    return dict(rec)
            return None

    def delete_record(self, rid: str):
        with self.lock:
            rec = None
            for i, r in enumerate(self.records):
                if r["id"] == rid:
                    rec = self.records.pop(i)
                    break
            if rec is None:
                return False
            self._remove_clip_files(rid)
            self.save_records()
            return True

    def records_for_waterbody(self, wb_id: str):
        with self.lock:
            return [r for r in self.records if r.get("waterbody") == wb_id]

    def clear_records(self, waterbody=None):
        """waterbody 가 주어지면 그 수역의 기록만 지운다(다른 수역은 그대로 보존). None 이면 전부."""
        with self.lock:
            if waterbody is None:
                ids = [r["id"] for r in self.records]
                self.records = []
            else:
                ids = [r["id"] for r in self.records if r.get("waterbody") == waterbody]
                self.records = [r for r in self.records if r.get("waterbody") != waterbody]
            for rid in ids:
                self._remove_clip_files(rid)
            self.save_records()
            return len(ids)

    def _remove_clip_files(self, rid: str):
        for ext in (".webp", ".png"):
            p = os.path.join(self.clips_dir, rid + ext)
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass

    # ------------------------------------------------------------------ silver (v1.4.6 💰)
    def _sanitize_silver(self, e):
        """은화 기록 1건 정리 — {id, ts(epoch ms), date('YYYY-MM-DD'), amount, waterbody, source, note}."""
        if not isinstance(e, dict):
            return None
        amount = _num(e.get("amount"))
        if amount is None or amount < 0 or amount != amount or abs(amount) == float("inf"):
            return None
        ts = _num(e.get("ts"))
        if ts is None or ts <= 0:
            ts = int(time.time() * 1000)
        ts = int(ts)
        date = _clean_text(e.get("date"), 10)
        if not _valid_date_str(date):
            date = _local_date(ts)
        wb = e.get("waterbody")
        if not isinstance(wb, str) or wb not in WATERBODY_BY_ID:
            wb = ""
        sid = _clean_text(e.get("id"), 40)
        if not sid:
            sid = "v" + format(ts, "x") + uuid.uuid4().hex[:5]
        src = e.get("source") if e.get("source") in VALID_SILVER_SOURCES else "manual"
        amt = _silver_num(amount)
        return {
            "id": sid,
            "ts": ts,
            "date": date,
            "amount": amt,
            "waterbody": wb,
            "source": src,
            "note": _clean_text(e.get("note"), 120),
        }

    def _load_silver(self):
        try:
            with open(self.silver_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            raw = []
        out = []
        if isinstance(raw, list):
            for item in raw:
                ent = self._sanitize_silver(item)
                if ent:
                    out.append(ent)
        out.sort(key=lambda x: (x["ts"], x["id"]))
        return out

    def save_silver(self):
        with self.lock:
            _atomic_write_json(self.silver_path, self.silver)

    def add_silver(self, entry):
        """은화 기록 1건 추가 — data/silver.json 에 저장하고 저장된 항목을 돌려준다."""
        clean = self._sanitize_silver(entry)
        if not clean:
            return None
        with self.lock:
            self.silver.append(clean)
            self.silver.sort(key=lambda x: (x["ts"], x["id"]))
            self.save_silver()
            return dict(clean)

    def delete_silver(self, sid) -> bool:
        sid = _clean_text(sid, 40)
        with self.lock:
            for i, ent in enumerate(self.silver):
                if ent.get("id") == sid:
                    self.silver.pop(i)
                    self.save_silver()
                    return True
            return False

    def update_silver(self, sid, patch) -> dict | None:
        """은화 기록 1건 수정 — 바뀐 값만 patch 로 넘긴다 (v1.5.2 💰 실제 판매 은화 서버 동기화).

        id 는 그대로 두고 amount · ts · date · waterbody · source · note 중 넘어온 값만 바꿔 다시 정리·저장한다.
        없는 id · 잘못된 값이면 None.
        """
        sid = _clean_text(sid, 40)
        if not sid or not isinstance(patch, dict):
            return None
        with self.lock:
            for i, ent in enumerate(self.silver):
                if ent.get("id") == sid:
                    merged = dict(ent)
                    for k in ("amount", "ts", "date", "waterbody", "source", "note"):
                        if k in patch:
                            merged[k] = patch[k]
                    clean = self._sanitize_silver(merged)
                    if not clean:
                        return None
                    clean["id"] = ent["id"]
                    self.silver[i] = clean
                    self.silver.sort(key=lambda x: (x["ts"], x["id"]))
                    self.save_silver()
                    return dict(clean)
            return None

    def get_silver(self):
        with self.lock:
            return [dict(e) for e in self.silver]

    def silver_summary(self, today=None, ts_ms=None):
        """은화 기록 요약 — {entries, today, todayTotal, total, byDate}."""
        with self.lock:
            entries = [dict(e) for e in self.silver]
        if today is None:
            today = _local_date(ts_ms)
        by_date = {}
        for e in entries:
            by_date[e["date"]] = by_date.get(e["date"], 0.0) + float(e["amount"])
        out_by_date = {d: _silver_num(v) for d, v in sorted(by_date.items())}
        return {
            "entries": entries,
            "today": today,
            "todayTotal": _silver_num(by_date.get(today, 0.0)),
            "total": _silver_num(sum(by_date.values())),
            "byDate": out_by_date,
        }

    # ------------------------------------------------------------------ clips
    def write_clip(self, rid: str, data: bytes, ext: str) -> str:
        """data/clips/<id>.webp 저장 → 상대 경로('clips/<id>.webp')."""
        ext = ".png" if ext == ".png" else ".webp"
        filename = rid + ext
        path = os.path.join(self.clips_dir, filename)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        other = rid + (".png" if ext == ".webp" else ".webp")
        op = os.path.join(self.clips_dir, other)
        if os.path.exists(op):
            try:
                os.remove(op)
            except Exception:
                pass
        return "clips/" + filename

    def clip_path(self, filename: str):
        """요청된 클립 파일 이름을 data/clips 안으로 안전하게 해석."""
        name = os.path.basename(str(filename or ""))
        if not name or name.startswith(".") or "/" in name or "\\" in name:
            return None
        p = os.path.abspath(os.path.join(self.clips_dir, name))
        if not p.startswith(os.path.abspath(self.clips_dir) + os.sep):
            return None
        return p if os.path.exists(p) else None

    def clip_url(self, rec) -> str:
        if not rec.get("clipFile"):
            return ""
        name = os.path.basename(rec["clipFile"])
        return f"/clips/{name}?v={rec.get('clipRev', 0)}"

    def record_public(self, rec):
        out = dict(rec)
        out["clipUrl"] = self.clip_url(rec)
        out.pop("clipFile", None)
        wb = WATERBODY_BY_ID.get(rec.get("waterbody"))
        out["waterbodyName"] = wb["ko"] if wb else ""
        # v1.3.9 ✏️ OCR 원문 별칭(ocrRawFish) — 대시보드가 ‘오인식 자동 학습’ 안내에 쓴다
        out["ocrRawFish"] = rec.get("fishRaw") or ""
        return out

# -*- coding: utf-8 -*-
"""RF4 조과 팝업 영역 · 해상도 프리셋 · 수역(맵) 목록.

좌표는 모두 화면(프레임) 크기에 대한 0~1 정규화 값입니다.
웹앱(v2.0.4)의 REGION_PRESETS / catchButtonRegion / RF4_MAPS 와 같은 값입니다.
"""
from __future__ import annotations

import re

REGION_KEYS = ["catch"]

# ---------------------------------------------------------------------------
# v1.4.2 ✨ 자동 해상도 + RF4 21종 해상도 전체
# ---------------------------------------------------------------------------
# RF4 ‘화면 크기’ 목록(4.0.25034 스크린샷 21개)을 빠짐없이 담고, 각 화면 크기는
# 비율에 따라 4개의 크롭 레이아웃(16:9 · 16:10 · 4:3 · 21:9) 중 하나로 매핑된다.
# RF4 UI 는 화면 ‘높이’ 기준으로 배치된다(16:9 조과 팝업 폭 0.52 W = 0.9244 H,
# HUD 오른쪽 여백 0.165 H) — 그래서 16:10·21:9 프리셋도 가로 비율만 바꾸면 맞는다.
ASPECT_LAYOUTS = {
    "16:9": {
        "regions": {"catch": (0.240, 0.040, 0.760, 0.182)},
        "hudTop": (0.892, 0.003, 0.999, 0.130),
        "hudBottom": (0.908, 0.905, 1.0, 0.966),
    },
    "16:10": {
        "regions": {"catch": (0.211, 0.040, 0.789, 0.182)},
        "hudTop": (0.880, 0.003, 0.999, 0.130),
        "hudBottom": (0.897, 0.905, 1.0, 0.966),
    },
    # 4:3(1.333)~5:4(1.25) — 4:3 팝업 0.153~0.847 · 5:4 팝업 0.130~0.870 을 모두 담도록
    # 좁은 5:4 기준으로 조금 넓게 잡는다. HUD 도 5:4 오른쪽 여백(0.164 H)에 맞춘 x0.
    "4:3": {
        "regions": {"catch": (0.125, 0.040, 0.875, 0.182)},
        "hudTop": (0.845, 0.003, 0.999, 0.130),
        "hudBottom": (0.868, 0.905, 1.0, 0.966),
    },
    "21:9": {
        "regions": {"catch": (0.304, 0.040, 0.696, 0.182)},
        "hudTop": (0.918, 0.003, 0.999, 0.130),
        "hudBottom": (0.930, 0.905, 1.0, 0.966),
    },
}


def aspect_for_size(w, h):
    """화면 크기 (w, h) → 비율 레이아웃 "21:9" · "4:3" · "16:10" · "16:9" (v1.4.2).

    캡처 루프(12ms)에서 쓰는 아주 싼 나눗셈 한 번이다.
    """
    if not w or not h:
        return "16:9"
    r = float(w) / float(h)
    if r >= 2.05:
        return "21:9"
    if r <= 1.48:
        return "4:3"
    if r <= 1.66:
        return "16:10"
    return "16:9"


# (키, 표시 이름, 짧은 이름, 묶음) — RF4 화면 크기 21종(스크린샷) + 21:9 2종 + auto + custom
PRESET_SPECS = [
    ("auto", "✨ 자동 (모니터 해상도 맞춤)", "자동", "auto"),
    # 16:9
    ("1360x768", "1360×768", "1360×768", "16:9"),
    ("1366x768", "1366×768", "1366×768", "16:9"),
    ("1600x900", "1600×900", "1600×900", "16:9"),
    ("1920x1080", "1920×1080 (FHD)", "FHD", "16:9"),
    ("2560x1440", "2560×1440 (QHD)", "QHD", "16:9"),
    ("3840x2088", "3840×2088", "3840×2088", "16:9"),
    ("3840x2160", "3840×2160 (4K UHD)", "4K", "16:9"),
    # 16:10
    ("1280x800", "1280×800", "1280×800", "16:10"),
    ("1440x900", "1440×900", "1440×900", "16:10"),
    ("1600x1024", "1600×1024", "1600×1024", "16:10"),
    ("1680x1050", "1680×1050", "1680×1050", "16:10"),
    ("1920x1200", "1920×1200", "1920×1200", "16:10"),
    ("2560x1600", "2560×1600 (16:10)", "16:10", "16:10"),
    # 4:3 · 5:4 · 5:3
    ("1280x768", "1280×768", "1280×768", "4:3"),
    ("1300x768", "1300×768", "1300×768", "4:3"),
    ("1280x960", "1280×960", "1280×960", "4:3"),
    ("1280x1024", "1280×1024", "1280×1024", "4:3"),
    ("1440x1080", "1440×1080", "1440×1080", "4:3"),
    ("1600x1200", "1600×1200", "1600×1200", "4:3"),
    ("1920x1440", "1920×1440", "1920×1440", "4:3"),
    ("2048x1536", "2048×1536", "2048×1536", "4:3"),
    # 21:9
    ("2560x1080", "2560×1080 (21:9)", "21:9", "21:9"),
    ("3440x1440", "3440×1440 (21:9)", "21:9", "21:9"),
    # 직접 맞춤
    ("custom", "직접 맞춤", "직접 맞춤", "custom"),
]
PRESET_GROUP_LABELS = {
    "auto": "자동",
    "16:9": "16:9",
    "16:10": "16:10",
    "4:3": "4:3 · 5:4 · 5:3",
    "21:9": "21:9",
    "custom": "직접 맞춤",
}


def _build_region_presets():
    out = {}
    for key, label, short, group in PRESET_SPECS:
        if key in ("auto", "custom"):
            aspect = None
            regions = ASPECT_LAYOUTS["16:9"]["regions"]
        else:
            w, h = (int(x) for x in key.split("x"))
            aspect = aspect_for_size(w, h)
            regions = ASPECT_LAYOUTS[aspect]["regions"]
        out[key] = {
            "label": label,
            "short": short,
            "group": group,
            "aspect": aspect,
            "regions": regions,
        }
    return out


# 해상도 프리셋: 조과 팝업(어종 이름 · 무게 · 길이 배지) 기본 크롭 영역
REGION_PRESETS = _build_region_presets()
PRESETS = REGION_PRESETS
PRESET_KEYS = list(REGION_PRESETS.keys())
DEFAULT_PRESET = "auto"

# 예전 프리셋 키(저장된 settings.json · 예전 테스트 · 예전 화면) → 정식 키
LEGACY_PRESET_ALIASES = {
    "4k": "3840x2160",
    "qhd": "2560x1440",
    "fhd": "1920x1080",
    "16:10": "2560x1600",
    "21:9": "3440x1440",
    "ultrawide": "3440x1440",
    "16:9": "1920x1080",
    "4:3": "1600x1200",
}


# HUD 영역 (원본 웹앱 v1.4.0 과 같은 값) — hudBottom(오른쪽 아래)에 RF4 좌표 ‘X:Y’ 가 표시된다.
HUD_TOP = {
    "3840x2160": (0.892, 0.003, 0.999, 0.130),
    "2560x1440": (0.892, 0.003, 0.999, 0.130),
    "1920x1080": (0.892, 0.003, 0.999, 0.130),
    "16:10": (0.880, 0.003, 0.999, 0.130),
    "ultrawide": (0.918, 0.003, 0.999, 0.130),
}
HUD_BOTTOM = {
    "3840x2160": (0.908, 0.905, 1.0, 0.966),
    "2560x1440": (0.908, 0.905, 1.0, 0.966),
    "1920x1080": (0.908, 0.905, 1.0, 0.966),
    "16:10": (0.897, 0.905, 1.0, 0.966),
    "ultrawide": (0.930, 0.905, 1.0, 0.966),
}

# RF4 수역(맵) 18곳 — 이름 · 지도 이미지 · 좌표 범위(bounds, RF4DB 공개 메타데이터)
WATERBODIES = [
    {"id": "level_001_lake", "ko": "모기 호수", "en": "Mosquito Lake", "level": 1,
     "bounds": [30, 34, 112, 115], "img": "maps/map_level_001_lake.webp",
     "aliases": ["Mosquito Lake", "모스키토 호수"]},
    {"id": "level_002_kirzah_river", "ko": "굽이치는 개울", "en": "Winding Rivulet", "level": 1,
     "bounds": [45, 54, 142, 151], "img": "maps/map_level_002_kirzah.webp",
     "aliases": ["굽이치는 시내", "Winding Rivulet", "Kirzah River"]},
    {"id": "level_004_torfyanoe_ozero", "ko": "올드 버그 호수", "en": "Old Burg Lake", "level": 12,
     "bounds": [-2, -2, 83, 83], "img": "maps/map_level_004_torfyanoe.webp",
     "aliases": ["Old Burg Lake", "Old Burg"]},
    {"id": "level_010_belaya", "ko": "벨라야 강", "en": "Belaya River", "level": 12,
     "bounds": [0, -6, 114, 107], "img": "maps/map_level_010_belaya.webp",
     "aliases": ["Belaya River", "Belaya"]},
    {"id": "level_003_viiveri_lake", "ko": "쿠오리 호수", "en": "Kuori Lake", "level": 16,
     "bounds": [53, 53, 149, 149], "img": "maps/map_level_003_viiveri_lake.webp",
     "aliases": ["Kuori Lake"]},
    {"id": "level_007_grass_lake", "ko": "곰 호수", "en": "Bear Lake", "level": 18,
     "bounds": [4, 3, 95, 93], "img": "maps/map_level_007_grass_lake.webp",
     "aliases": ["Bear Lake"]},
    {"id": "level_005_volhov", "ko": "볼호프 강", "en": "Volkhov River", "level": 20,
     "bounds": [-9, -8, 210, 208], "img": "maps/map_level_005_volhov.webp",
     "aliases": ["Volkhov River", "Volkhov"]},
    {"id": "level_013_sev_don", "ko": "세베르스키 도네츠 강", "en": "Seversky Donets River", "level": 22,
     "bounds": [5, 4, 196, 195], "img": "maps/map_level_013_sev_don.webp",
     "aliases": ["Seversky Donets River", "Seversky Donets"]},
    {"id": "level_008_sura_river", "ko": "수라 강", "en": "Sura River", "level": 24,
     "bounds": [-5, -4, 162, 165], "img": "maps/map_level_008_sura_river.webp",
     "aliases": ["Sura River", "Sura"]},
    {"id": "level_006_ladoga", "ko": "라도가 호수", "en": "Ladoga Lake", "level": 26,
     "bounds": [5, 0, 102, 97], "img": "maps/map_level_006_ladoga.webp",
     "aliases": ["Ladoga Lake"]},
    {"id": "level_014_carp_lake", "ko": "엠버 호수", "en": "The Amber Lake", "level": 26,
     "bounds": [0, 18, 194, 213], "img": "maps/map_level_014_carp_lake.webp",
     "aliases": ["Amber Lake", "The Amber Lake"]},
    {"id": "level_011_ladoga_02", "ko": "라도가 군도", "en": "Ladoga Archipelago", "level": 27,
     "bounds": [-25, -25, 625, 625], "img": "maps/map_level_011_ladoga_02.webp",
     "aliases": ["Ladoga archipelago", "Ladoga Archipelago"]},
    {"id": "level_009_ahtuba", "ko": "악투바 강", "en": "Akhtuba River", "level": 28,
     "bounds": [-8, -7, 208, 207], "img": "maps/map_level_009_ahtuba.webp",
     "aliases": ["아흐투바 강", "Akhtuba River", "Akhtuba"]},
    {"id": "level_018_moskitnoe", "ko": "카퍼 호수", "en": "Copper Lake", "level": 29,
     "bounds": [23, 23, 78, 78], "img": "maps/map_level_018_moskitnoe.webp",
     "aliases": ["코퍼 호수", "Copper Lake", "Copper lake"]},
    {"id": "level_015_tunguska", "ko": "니즈냐야 퉁구스카 강", "en": "Lower Tunguska River", "level": 30,
     "bounds": [-10, -10, 251, 251], "img": "maps/map_level_015_tunguska.webp",
     "aliases": ["로어 퉁구스카 강", "Nizhnyaya Tunguska", "Lower Tunguska River"]},
    {"id": "level_016_yama", "ko": "야마 강", "en": "Yama River", "level": 32,
     "bounds": [-12, -12, 310, 311], "img": "maps/map_level_016_yama.webp",
     "aliases": ["Yama River", "Yama"]},
    {"id": "level_012_north_sea", "ko": "노르웨이 해", "en": "Norwegian Sea", "level": 34,
     "bounds": [-40, -40, 1036, 1036], "img": "maps/map_level_012_north_sea.webp",
     "aliases": ["Norwegian Sea"]},
    {"id": "level_019_american_pond", "ko": "엘크 호수", "en": "Elk Lake", "level": 1,
     "bounds": [38, 38, 162, 162], "img": "maps/map_level_019_american_pond.webp",
     "aliases": ["Elk Lake"]},
]
WATERBODY_BY_ID = {w["id"]: w for w in WATERBODIES}


def clamp(v, a, b):
    return a if v < a else b if v > b else v


# ---------------------------------------------------------------------------
# v1.4.0 🗺️ 로딩 화면 제목 → 수역 매칭 (OCR 글자 → WATERBODIES 18곳)
# ---------------------------------------------------------------------------

def fold_waterbody_text(text) -> str:
    """비교용 글자 — 띄어쓰기 · 문장부호 · 기호를 모두 지우고 소문자로."""
    return re.sub(r"[^0-9a-z가-힣]", "", str(text or "").lower())


def _waterbody_terms():
    """(접힌 이름, 수역 dict) 목록 — ko · en · aliases 모두 포함, 중복 접힌 이름은 한 번만."""
    out = []
    seen = set()
    for wb in WATERBODIES:
        names = [wb.get("ko"), wb.get("en")] + list(wb.get("aliases") or [])
        for n in names:
            key = fold_waterbody_text(n)
            if not key or key in seen:
                continue
            seen.add(key)
            out.append((key, wb))
    return out


def _levenshtein(a: str, b: str, limit: int = 3) -> int:
    """두 문자열의 편집 거리(치환 · 삽입 · 삭제). limit 을 넘으면 limit+1 을 돌려준다."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > limit:
        return limit + 1
    if la > lb:
        a, b = b, a
        la, lb = lb, la
    prev = list(range(la + 1))
    for j in range(1, lb + 1):
        cur = [j] + [0] * la
        bj = b[j - 1]
        best = cur[0]
        for i in range(1, la + 1):
            cost = 0 if a[i - 1] == bj else 1
            v = min(prev[i] + 1, cur[i - 1] + 1, prev[i - 1] + cost)
            cur[i] = v
            if v < best:
                best = v
        if best > limit:
            return limit + 1
        prev = cur
    return prev[la]


def match_waterbody_text(text):
    """OCR 로 읽은 로딩 화면 제목 글자를 WATERBODIES(18곳) 중 하나로 맞춘다 (v1.4.0).

    ① 띄어쓰기·기호를 지우고 정확히 같은 이름 (예: “엘크호수” → “엘크 호수”)
       — ko · en · aliases 전부
    ② OCR 이 시계·안내문 같은 군더더기를 덧붙였거나 끝을 조금 흘린 경우 (포함 관계)
    ③ 한두 글자 오독 — 편집 거리 (짧은 이름은 1글자, 긴 이름은 2글자까지, 길이의 25% 이내)
    맞는 수역이 없으면 None.
    """
    q = fold_waterbody_text(text)
    if not q:
        return None
    terms = _waterbody_terms()
    # ① 정확 일치
    for key, wb in terms:
        if q == key:
            return wb
    # ② 포함 관계 — 더 긴 이름을 우선한다
    best = None
    for key, wb in terms:
        if len(key) < 3:
            continue
        hit = False
        if key in q:
            hit = True
        elif q in key and len(q) >= max(4, int(len(key) * 0.6)):
            hit = True
        if hit and (best is None or len(key) > len(best[0])):
            best = (key, wb)
    if best:
        return best[1]
    # ③ 편집 거리 — 한두 글자 오독
    best = None
    for key, wb in terms:
        klen = len(key)
        if klen < 3:
            continue
        lim = 1 if klen < 6 else 2
        if abs(klen - len(q)) > lim:
            continue
        d = _levenshtein(q, key, lim)
        if d > lim:
            continue
        if d and d / float(max(klen, len(q))) > 0.25:
            continue
        if best is None or d < best[0] or (d == best[0] and klen > best[1]):
            best = (d, klen, wb)
    return best[2] if best else None


def normalized_region(region):
    """region 튜플/리스트 (x0,y0,x1,y1) → dict."""
    if isinstance(region, dict):
        return {k: float(region[k]) for k in ("x0", "y0", "x1", "y1")}
    x0, y0, x1, y1 = region
    return {"x0": float(x0), "y0": float(y0), "x1": float(x1), "y1": float(y1)}


def normalize_preset_key(key):
    """저장·전송된 해상도 프리셋 키 → 정식 키 (모르면 None).

    v1.4.2: 정식 키는 auto · 화면 크기(WxH 23종) · custom 이다.
    예전 키(4k · qhd · fhd · 16:10 · 21:9 · ultrawide)와 ‘3840×2160’ 표기도 받아 준다.
    """
    if not isinstance(key, str):
        return None
    k = key.strip()
    if k in REGION_PRESETS:
        return k
    low = k.lower()
    if low in LEGACY_PRESET_ALIASES:
        return LEGACY_PRESET_ALIASES[low]
    m = re.fullmatch(r"(\d{3,5})\s*[x×X]\s*(\d{3,5})", k)
    if m:
        cand = "%dx%d" % (int(m.group(1)), int(m.group(2)))
        if cand in REGION_PRESETS:
            return cand
    return None


def effective_preset_for_size(w, h) -> str:
    """‘자동(auto)’ 프리셋이 실제 캡처 화면 크기 (w, h) 에서 고르는 비율 레이아웃 (v1.4.2).

    w/h >= 2.05 → 21:9 · w/h <= 1.48 → 4:3 · w/h <= 1.66 → 16:10 · 그 외 → 16:9.
    12ms 캡처 루프에서도 부담 없는 나눗셈 한 번이고, 이 값이 크롭 영역 · HUD 영역의
    레이아웃을 고른다.
    """
    return aspect_for_size(w, h)


def layout_of(preset_key, w=None, h=None) -> str:
    """프리셋 키(+화면 크기) → 이 프리셋이 쓰는 4개 레이아웃 중 하나 (16:9 · 16:10 · 4:3 · 21:9)."""
    key = normalize_preset_key(preset_key)
    if key == "auto":
        return aspect_for_size(w, h) if (w and h) else "16:9"
    if key and key not in ("custom",):
        return REGION_PRESETS[key].get("aspect") or "16:9"
    return "16:9"


def preset_region(preset_key: str, w=None, h=None) -> dict:
    """해상도 프리셋 키 → 조과 팝업 기본 크롭 영역.

    ‘auto’ 는 화면 크기 (w, h) 가 주어지면 그 비율의 레이아웃을 고른다.
    ‘custom’ · 모르는 키는 16:9 기본 레이아웃을 돌려준다(직접 맞춤의 실제 영역은 Store.region()).
    """
    aspect = layout_of(preset_key, w, h)
    return normalized_region(ASPECT_LAYOUTS[aspect]["regions"]["catch"])


def hud_region(preset_key: str = DEFAULT_PRESET, w=None, h=None) -> dict:
    """하단 HUD(좌표 X:Y 표시) 정규화 영역 (v1.4.0 hudBottom · v1.4.2 자동 비율)."""
    aspect = layout_of(preset_key, w, h)
    return normalized_region(ASPECT_LAYOUTS[aspect]["hudBottom"])


def hud_top_region(preset_key: str = DEFAULT_PRESET, w=None, h=None) -> dict:
    """상단 HUD(시간·기온·바람·날씨) 정규화 영역 (v1.4.0 hudTop)."""
    aspect = layout_of(preset_key, w, h)
    return normalized_region(ASPECT_LAYOUTS[aspect]["hudTop"])


def sanitize_region(reg):
    if not isinstance(reg, dict):
        return None
    try:
        x0, y0, x1, y1 = (float(reg[k]) for k in ("x0", "y0", "x1", "y1"))
    except (KeyError, TypeError, ValueError):
        return None
    if x0 < 0 or y0 < 0 or x1 > 1 or y1 > 1:
        return None
    if x1 - x0 < 0.005 or y1 - y0 < 0.005:
        return None
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1}


def pixel_rect(region, W: int, H: int):
    """정규화 영역 → 화면 픽셀 사각형 (sx, sy, sw, sh)."""
    r = normalized_region(region)
    x0 = clamp(round(r["x0"] * W), 0, max(0, W - 2))
    y0 = clamp(round(r["y0"] * H), 0, max(0, H - 2))
    x1 = clamp(round(r["x1"] * W), x0 + 2, W)
    y1 = clamp(round(r["y1"] * H), y0 + 2, H)
    return x0, y0, x1 - x0, y1 - y0


def catch_button_region(W: int, H: int) -> dict:
    """아래쪽 가운데의 흰 테두리 버튼 두 개(보관하기 · 풀어주기)가 있는 영역."""
    half_w = min(0.48, 0.45 * H / W)
    return {"x0": 0.5 - half_w, "y0": 0.83, "x1": 0.5 + half_w, "y1": 0.96}


def catch_top_band(W: int, H: int, catch_region=None):
    """조과 내용(이름 글씨 + 무게·길이 배지 + 색깔 배지)이 있는 위쪽 띠.

    색깔 배지(✔ 가치 있음)가 배지 오른쪽으로 꽤 멀리 붙을 수 있어 좌우는 화면 전체 폭을
    쓰고, 세로는 0.5%~32%만 떠서 4K에서도 전체 화면의 약 30%만 읽는다.
    """
    return {"x0": 0.0, "y0": 0.004, "x1": 1.0, "y1": 0.32}


def resolution_preset_key(w: int, h: int):
    if not w or not h:
        return None
    r = w / h
    if r > 2.0:
        return "ultrawide"
    if abs(r - 1.6) < 0.04:
        return "16:10"
    if abs(r - 16 / 9) < 0.03:
        if w >= 3400:
            return "3840x2160"
        if w >= 2200:
            return "2560x1440"
        return "1920x1080"
    return None


def aspect_family(key: str) -> str:
    """프리셋 키(예전 키 포함) → 16:9 · 16:10 · 4:3 · 21:9 레이아웃 계열."""
    return layout_of(key)


def preset_short_label(key: str) -> str:
    k = normalize_preset_key(key) or key
    p = REGION_PRESETS.get(k)
    return p["short"] if p else "직접 맞춤"

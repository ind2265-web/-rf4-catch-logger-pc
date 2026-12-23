# -*- coding: utf-8 -*-
"""💰 v1.4.7 어시장(Fish Market) 일일 은화 자동 인식.

러시안 피싱 4(RF4)의 **어시장** 화면을 아주 싼 픽셀 게이트로만 확인하다가, 실제로 어시장일 때만
작은 글씨 영역 몇 조각을 잘라 OCR 해서 **판매로 늘어난 은화**를 `data/silver.json` 에 기록합니다.

## 설계 원칙
- **12ms 조과 감지 루프(capture.py)는 한 줄도 건드리지 않는다.** 이 모듈은 별도 데몬 스레드
  (`MarketWatcher`)에서 **0.4초마다** 어시장 화면인지만 확인합니다. 게이트는 작은 영역 4조각의
  색·밝기 통계만 보므로 화면 캡처(GDI) 포함 ~수 ms 이고, 게이트가 맞을 때만 OCR 을 부릅니다.
- **모든 좌표는 정규화(0.0~1.0)** — 1080p · 1440p · 4K 어디서나 같은 비율로 잘립니다.
- **판매 판정은 ‘은화 잔액이 실제로 늘었을 때’만** 한다.
  물고기를 체크했다가 **체크만 해제**하면(잔액 그대로) 절대 기록하지 않는다.
  잔액은 소수점 두 자리까지 있는 숫자만 받고(예: `58,223.58`) 천 단위 쉼표가 어긋나거나
  소수점이 사라진 OCR 값(`5822358`)은 버린다. 증가폭은 0 < delta < 500,000 만 받는다.
  직전에 체크된 가격(`pending_price`)이 있으면 그 가격과 증가폭이 맞을 때(삼자 일치) 바로 기록하고,
  가격이 없거나 안 맞으면 같은 잔액이 두 번 연속 읽혀 확인될 때만 기록한다(단발 OCR 깜빡임 차단).

## 화면 좌표 (2048×1152 실제 4K 스크린샷 실측 → 비율)
- 상단 회색 헤더(밝기 143, 무채) + 가운데 검은 제목 `어시장`
- 왼쪽 어두운 패널(밝기 ~50): `선택된 개수 50 개` · `가격 142.85` · `판매하기` 버튼
  - 버튼 사용 가능(연두색 RGB ≈ 180,196,64) / 사용 불가(회색 ≈ 122,121,119)
- 오른쪽 위 어두운 상자(밝기 ~115) 안 흰 글씨 잔액 `58,223.58`
"""
from __future__ import annotations

import os
import re
import tempfile
import threading
import time
from collections import deque

import base64

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

# ---------------------------------------------------------------------------
# 정규화 ROI (x0, y0, x1, y1) — 0.0~1.0
# ---------------------------------------------------------------------------
ROI_HEADER = (0.300, 0.012, 0.800, 0.100)   # 상단 회색 헤더 띠 (가운데 제목 포함)
ROI_TITLE = (0.466, 0.014, 0.536, 0.060)    # ‘어시장’ 검은 제목
ROI_PANEL = (0.055, 0.250, 0.200, 0.335)    # 왼쪽 판매 패널 (어두운 바탕 + 흰 글씨 rows)
ROI_BUTTON = (0.070, 0.341, 0.166, 0.368)   # ‘판매하기’ 버튼 속 (연두 / 회색 판별)
ROI_BAL_BOX = (0.822, 0.014, 0.892, 0.058)  # 오른쪽 위 은화 상자 (회색 헤더 위 어두운 상자)
ROI_BALANCE = (0.845, 0.025, 0.887, 0.049)  # 잔액 숫자만 (동전 아이콘 제외)
ROI_COUNT = (0.148, 0.264, 0.190, 0.302)    # ‘50 개’ / ‘0 개’
ROI_PRICE = (0.147, 0.297, 0.190, 0.332)    # ‘142.85’ / ‘0.00’

# 게이트 판정 임계값 (실제 4K 스크린샷 + 다른 RF4 화면들로 실측)
HEADER_LUMA_MIN, HEADER_LUMA_MAX = 100.0, 190.0
HEADER_GRAY_FRAC_MIN = 0.80        # 무채 회색(110~190) 비율 — 어시장 헤더 0.991, 다른 화면 ≤ 0.19
HEADER_GRAY_SAT_MAX = 22.0          # 헤더 평균 채도(RGB 최대-최소)
TITLE_DARK_FRAC_MIN, TITLE_DARK_FRAC_MAX = 0.030, 0.450   # 제목 검은 글씨 비율 (실측 0.123)
TITLE_MASK_SIZE = (64, 20)          # ‘어시장’ 글자 모양 템플릿 크기
TITLE_MASK_IOU_MIN = 0.55           # 실측: 어시장 0.67~1.0 (해상도별) · 다른 화면 ≤ 0.26
# 실제 4K 스크린샷(2026-12-23 14:54:10) 어시장 제목 글자 마스크를 64×20 비트로 뽑아 base64 로 둔 것
_TITLE_REF_B64 = (
    "AAEAAAYH/hgeAQAYBgf/GD+BABgGAGAYYcEAGAYAYBjAwQAYBgBgGMDjABgGAPAfwGEAOAYA2B/AfwA4BgGYEMB/gDwGAw4YwGEAbAYOBxjAYQBmBgwAGMDBAMMGAAAQYcEBg4YAP8A/gQOAxgDw8B8BBgBGAcA4AAEAAAYBgBgAAQAABgGAGAADAAAGAcAwAAMAAAYA//AAAQAABgA/wA=="
)
PANEL_MEDIAN_MAX = 90.0             # 왼쪽 패널 바탕 중앙 밝기 (실측 50)
PANEL_WHITE_FRAC_MIN = 0.020        # 흰 글씨 비율 (실측 0.052~0.055)
BUTTON_OLIVE_GB_MIN = 60.0          # 연두 버튼: G - B (실측 136)
BUTTON_OLIVE_G_MIN = 150.0
BUTTON_GRAY_SAT_MAX = 25.0          # 회색 버튼: 채도 (실측 2.6)
BUTTON_GRAY_LUMA_MIN, BUTTON_GRAY_LUMA_MAX = 95.0, 170.0   # 실측 118
BAL_BOX_FRAC_MIN = 0.30             # 상자(밝기 95~135·저채도) 비율 (실측 0.461)

# OCR 글 숫자 파싱 · 판매 판정 한계
MAX_BALANCE = 100_000_000.0
MAX_PRICE = 10_000_000.0
MIN_DELTA = 0.005
MAX_DELTA = 500_000.0
PAIR_COOLDOWN_S = 30.0              # 같은 (직전 잔액 → 잔액) 전이 중복 기록 차단 시간
STALE_GRACE_S = 2.0                 # 판매 직후 잠깐 옛 잔액이 다시 읽힐 때 기준 잔액을 되돌리지 않음
CONFIRM_SAME_S = 3.0                # 가격 삼자 일치가 없을 때 같은 잔액 2회 확인 제한 시간
TITLE_RETRY_S = 4.0                 # 제목 OCR 실패 시 재시도 간격

MARKET_DEFAULT_POLL_S = 0.40        # 어시장 게이트 확인 주기 (초)


# ---------------------------------------------------------------------------
# 1) 픽셀 게이트 (OCR 없이 — 작은 조각 4개의 색 · 밝기 통계만)
# ---------------------------------------------------------------------------
def _sat(img: Image.Image) -> Image.Image:
    r, g, b = img.convert("RGB").split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    return ImageChops.subtract(mx, mn)


def _hist_frac(lum: Image.Image, lo: int, hi: int) -> float:
    h = lum.histogram()
    total = sum(h) or 1
    return sum(h[max(0, lo):min(255, hi) + 1]) / float(total)


def _median_luma(lum: Image.Image) -> int:
    h = lum.histogram()
    total = sum(h) or 1
    acc = 0
    for i, n in enumerate(h):
        acc += n
        if acc >= total / 2.0:
            return i
    return 255


def _title_ref_mask() -> "Image.Image":
    global _TITLE_REF_CACHE
    try:
        return _TITLE_REF_CACHE
    except NameError:
        pass
    raw = base64.b64decode(_TITLE_REF_B64)
    bits = "".join(format(b, "08b") for b in raw)[:TITLE_MASK_SIZE[0] * TITLE_MASK_SIZE[1]]
    img = Image.new("1", TITLE_MASK_SIZE, 0)
    img.putdata([1 if ch == "1" else 0 for ch in bits])
    _TITLE_REF_CACHE = img
    return img


def title_mask(crop: Image.Image):
    """제목 글씨(검은 글자)만 뽑아 글자 영역을 64×20 마스크로 정규화한다. 글씨가 없으면 None."""
    if crop is None or crop.width < 6 or crop.height < 6:
        return None
    g = crop.convert("L")
    # 바탕(회색 헤더 ≈143)보다 충분히 어두운 픽셀만 글씨로 본다
    lum = ImageStat.Stat(g).median[0]
    thr = max(60, min(120, int(lum) - 30))
    m = g.point(lambda v: 255 if v < thr else 0)
    bbox = m.getbbox()
    if not bbox:
        return None
    x0, y0, x1, y1 = bbox
    bw, bh = x1 - x0, y1 - y0
    if bw < crop.width * 0.25 or bh < crop.height * 0.25:
        return None
    sub = m.crop(bbox).resize(TITLE_MASK_SIZE, Image.LANCZOS)
    return sub.point(lambda v: 255 if v >= 128 else 0)


def title_mask_similarity(crop: Image.Image) -> float:
    """제목 글씨 마스크와 ‘어시장’ 템플릿의 최고 IoU (±2px 흔들림 허용)."""
    ref = _title_ref_mask().convert("L")
    cur = title_mask(crop)
    if cur is None:
        return 0.0
    w, h = TITLE_MASK_SIZE
    ref_n = ref.histogram()[255]
    cur_n = cur.histogram()[255]
    if not ref_n or not cur_n:
        return 0.0
    best = 0.0
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            rx0, ry0 = max(0, dx), max(0, dy)
            rx1, ry1 = min(w, w + dx), min(h, h + dy)
            if rx1 <= rx0 or ry1 <= ry0:
                continue
            a = ref.crop((rx0, ry0, rx1, ry1))
            b = cur.crop((rx0 - dx, ry0 - dy, rx1 - dx, ry1 - dy))
            inter = ImageChops.multiply(a, b).histogram()[255]
            union = ref_n + cur_n - inter
            if union > 0:
                iou = inter / float(union)
                if iou > best:
                    best = iou
    return best


def _crop_rel(img: Image.Image, box_norm, outer_norm) -> Image.Image:
    """outer_norm 영역을 잘라낸 이미지 안에서 box_norm(전체 화면 기준 정규화) 부분만 다시 자른다."""
    ox0, oy0, ox1, oy1 = outer_norm
    w, h = img.size
    rx0 = (box_norm[0] - ox0) / max(1e-6, (ox1 - ox0))
    ry0 = (box_norm[1] - oy0) / max(1e-6, (oy1 - oy0))
    rx1 = (box_norm[2] - ox0) / max(1e-6, (ox1 - ox0))
    ry1 = (box_norm[3] - oy0) / max(1e-6, (oy1 - oy0))
    sx = max(0, min(w - 1, int(round(rx0 * w))))
    sy = max(0, min(h - 1, int(round(ry0 * h))))
    ex = max(sx + 1, min(w, int(round(rx1 * w))))
    ey = max(sy + 1, min(h, int(round(ry1 * h))))
    return img.crop((sx, sy, ex, ey))


def gate_from_crops(header: Image.Image, panel: Image.Image, button: Image.Image, balbox: Image.Image) -> dict:
    """어시장 화면 픽셀 게이트 — OCR 없이 4조각만 보고 판정한다.

    반환: {"is_market": bool, "btn_enabled": bool|None, "reason": str, "metrics": {...}}
    """
    out = {"is_market": False, "btn_enabled": None, "reason": "", "metrics": {}}
    if not header or not panel or not button or not balbox:
        out["reason"] = "no_crop"
        return out
    if min(header.width, header.height, panel.width, panel.height,
           button.width, button.height, balbox.width, balbox.height) < 3:
        out["reason"] = "tiny_crop"
        return out

    # 1) 상단 회색 헤더 + 가운데 검은 제목 글씨
    hl = header.convert("L")
    hmean = ImageStat.Stat(hl).mean[0]
    hsat = ImageStat.Stat(_sat(header)).mean[0]
    hgray = _hist_frac(hl, 110, 190)
    title_rgb = _crop_rel(header, ROI_TITLE, ROI_HEADER)
    title_crop = title_rgb.convert("L")
    tdark = 1.0 - _hist_frac(title_crop, 110, 255)
    tiou = title_mask_similarity(title_rgb)

    # 2) 왼쪽 어두운 패널 + 흰 글씨
    pl = panel.convert("L")
    pmed = _median_luma(pl)
    pwhite = 1.0 - _hist_frac(pl, 0, 170)

    # 3) 판매하기 버튼: 연두(사용 가능) / 회색(사용 불가)
    bl = button.convert("L")
    br, bg, bb = button.convert("RGB").split()
    bmean = [ImageStat.Stat(br).mean[0], ImageStat.Stat(bg).mean[0], ImageStat.Stat(bb).mean[0]]
    bsat = ImageStat.Stat(_sat(button)).mean[0]
    oliveness = bmean[1] - bmean[2]
    btn_enabled = None
    if oliveness >= BUTTON_OLIVE_GB_MIN and bmean[1] >= BUTTON_OLIVE_G_MIN and bmean[0] >= 130.0 and bsat >= 45.0:
        btn_enabled = True
    elif bsat <= BUTTON_GRAY_SAT_MAX and BUTTON_GRAY_LUMA_MIN <= ImageStat.Stat(bl).mean[0] <= BUTTON_GRAY_LUMA_MAX:
        btn_enabled = False

    # 4) 오른쪽 위 어두운 은화 상자 (헤더보다 어두운 회색 95~135 · 저채도)
    bal_l = balbox.convert("L")
    bal_s = _sat(balbox)
    box_mask = ImageChops.multiply(
        bal_l.point(lambda v: 255 if 95 <= v <= 135 else 0),
        bal_s.point(lambda v: 255 if v <= 25 else 0),
    )
    box_frac = box_mask.histogram()[255] / float(balbox.width * balbox.height)

    metrics = {
        "headerMean": round(hmean, 1), "headerSat": round(hsat, 1), "headerGrayFrac": round(hgray, 3),
        "titleDarkFrac": round(tdark, 3), "titleIoU": round(tiou, 3), "panelMedian": pmed, "panelWhiteFrac": round(pwhite, 3),
        "buttonMean": [round(v, 1) for v in bmean], "buttonSat": round(bsat, 1),
        "balBoxFrac": round(box_frac, 3),
    }
    out["metrics"] = metrics
    out["btn_enabled"] = btn_enabled

    if not (HEADER_LUMA_MIN <= hmean <= HEADER_LUMA_MAX):
        out["reason"] = "header_luma"
    elif hsat > HEADER_GRAY_SAT_MAX or hgray < HEADER_GRAY_FRAC_MIN:
        out["reason"] = "header_not_gray"
    elif not (TITLE_DARK_FRAC_MIN <= tdark <= TITLE_DARK_FRAC_MAX) or tiou < TITLE_MASK_IOU_MIN:
        out["reason"] = "title_glyph"
    elif pmed > PANEL_MEDIAN_MAX or pwhite < PANEL_WHITE_FRAC_MIN:
        out["reason"] = "panel"
    elif btn_enabled is None:
        out["reason"] = "button"
    elif box_frac < BAL_BOX_FRAC_MIN:
        out["reason"] = "balance_box"
    else:
        out["is_market"] = True
    return out


# ---------------------------------------------------------------------------
# 2) OCR 글자 정리 · 숫자 파싱
# ---------------------------------------------------------------------------
def fold_title(text: str) -> str:
    """제목 OCR 원문 → 한글/영문 글자만 남긴다."""
    return re.sub(r"[^가-힣A-Za-z]", "", text or "")


def _levenshtein(a: str, b: str, limit: int = 2) -> int:
    if a == b:
        return 0
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1))
        prev = cur
    return prev[-1]


def is_market_title(text: str) -> bool:
    """제목 OCR 결과가 ‘어시장’인가 (띄어쓰기 무시 · 한 글자 오독까지 허용)."""
    t = fold_title(text)
    if not t:
        return False
    if "어시장" in t:
        return True
    n = len("어시장")
    for i in range(0, max(1, len(t) - n + 1)):
        if _levenshtein(t[i:i + n], "어시장", 1) <= 1:
            return True
    return False


def title_ocr_disagrees(text: str) -> bool:
    """제목 OCR 이 ‘어시장’이 아닌 다른 한국어 글씨를 읽었는가.

    - 한글이 없으면(엔진이 한글을 못 읽어 생긴 잡음) 픽셀 글자 모양 검사를 믿는다 → False
    - 한글인데 ‘어시장’이 아니면 → True (다른 화면)
    """
    t = fold_title(text)
    if not t or is_market_title(t):
        return False
    return bool(re.search(r"[가-힣]", t))


_DECIMAL_RE = re.compile(r"\d[\d,\s]*\.\d{1,2}")
_COMMA_INT_RE = re.compile(r"^\d{1,3}(,\d{3})+$")
_PLAIN_INT_RE = re.compile(r"^\d{1,8}$")


def parse_decimal(text: str):
    """OCR 원문 → 소수점 있는 양수/0 (천 단위 쉼표 검증). 소수점이 없거나 쉼표가 어긋나면 None."""
    if not text:
        return None
    s = str(text)
    for a, b in (("，", ","), ("．", "."), ("。", "."), ("·", "."), ("：", ":"), (" ", " ")):
        s = s.replace(a, b)
    m = _DECIMAL_RE.search(s)
    if not m:
        return None
    # 숫자 한가운데서 잘린 부분 일치를 막는다 (예: '58,223.588' 의 '58,223.58')
    if m.end() < len(s) and (s[m.end()].isdigit() or s[m.end()] == "."):
        return None
    if m.start() > 0 and (s[m.start() - 1].isdigit() or s[m.start() - 1] == "."):
        return None
    tok = m.group(0).replace(" ", "")
    int_part, frac = tok.split(".", 1)
    if "," in int_part:
        if not _COMMA_INT_RE.match(int_part):
            return None
        int_part = int_part.replace(",", "")
    else:
        if not _PLAIN_INT_RE.match(int_part):
            return None
    if not (1 <= len(frac) <= 2):
        return None
    try:
        val = float(int_part + "." + frac)
    except ValueError:
        return None
    return round(val, 2)


def parse_balance(text: str):
    """잔액 OCR 원문 → float(소수 둘째 자리) 또는 None. 예: '58,223.58' → 58223.58"""
    v = parse_decimal(text)
    if v is None or v < 0 or v > MAX_BALANCE:
        return None
    return v


def parse_price(text: str):
    """선택 가격 OCR 원문 → float 또는 None. 예: '142.85' → 142.85, '0.00' → 0.0"""
    v = parse_decimal(text)
    if v is None or v < 0 or v > MAX_PRICE:
        return None
    return v


def parse_count(text: str):
    """선택 개수 OCR 원문 → int 또는 None. 예: '50 개' / '50 7H' → 50, '7H 0' → 0

    뒤의 ‘개’가 ‘7H’ 처럼 라틴 글자로 잘못 읽혀 앞/뒤에 붙어도, 숫자만 깨끗한 토큰을 고른다.
    """
    if not text:
        return None
    toks = [t for t in re.split(r"\s+", str(text).strip()) if t]
    pure, korean = [], []
    for t in toks:
        m = re.fullmatch(r"(\d{1,4})", t)
        if m:
            pure.append(int(m.group(1)))
            continue
        m = re.match(r"^(\d{1,4})[가-힣]+$", t)
        if m:
            korean.append(int(m.group(1)))
    cand = pure if pure else korean
    if not cand:
        m = re.search(r"\d{1,4}", str(text))
        if not m:
            return None
        cand = [int(m.group(0))]
    n = cand[0]
    if n < 0 or n > 5000:
        return None
    return n


# ---------------------------------------------------------------------------
# 3) OCR 준비 이미지 · 리더
# ---------------------------------------------------------------------------
OCR_TARGET_H = 150
OCR_PAD = 40


def _edge_bg(img: Image.Image):
    try:
        w, h = img.size
        row = img.crop((0, 0, w, 1)).getdata()
        row2 = img.crop((0, h - 1, w, h)).getdata()
        px = sorted(list(row) + list(row2), key=lambda c: c[0] + c[1] + c[2])
        return px[len(px) // 2]
    except Exception:
        return (20, 20, 20)


def prepare_ocr_image(img: Image.Image, dark_text: bool = False, target_h: int = OCR_TARGET_H) -> Image.Image:
    """작은 글씨 크롭 → OCR 하기 좋게 키우고 사방에 여백을 둔 이미지.

    - 숫자(흰 글씨): 색 그대로 LANCZOS 확대 + 가장자리 배경색 여백 (Windows/대체 OCR 모두 잘 읽음)
    - 제목(검은 글씨): 밝기 이진화(검은 글씨=검정, 회색 바탕=흰색) + 흰 여백
    """
    if dark_text:
        g = img.convert("L")
        hist = g.histogram()
        total = sum(hist) or 1
        # 간단 Otsu (바탕=밝음, 글씨=어두움)
        sum_all = sum(i * h for i, h in enumerate(hist))
        w_b = s_b = 0
        best, thr = -1.0, 128
        for t in range(256):
            w_b += hist[t]
            if w_b == 0:
                continue
            w_f = total - w_b
            if w_f == 0:
                break
            s_b += t * hist[t]
            m_b = s_b / w_b
            m_f = (sum_all - s_b) / w_f
            bt = w_b * w_f * (m_b - m_f) ** 2
            if bt > best:
                best, thr = bt, t
        thr = max(70, min(200, thr))
        bw = g.point(lambda v: 0 if v < thr else 255)
        w, h = bw.size
        scale = max(2.0, min(8.0, target_h / float(max(1, h))))
        nw, nh = max(16, int(round(w * scale))), max(12, int(round(h * scale)))
        if nw > 1800:
            f = 1800.0 / nw
            nw, nh = 1800, max(12, int(round(nh * f)))
        big = bw.resize((nw, nh), Image.LANCZOS)
        pad = OCR_PAD
        canvas = Image.new("L", (nw + pad * 2, nh + pad * 2), 255)
        canvas.paste(big, (pad, pad))
        return canvas.convert("RGB")

    rgb = img.convert("RGB")
    w, h = rgb.size
    scale = max(2.0, min(10.0, target_h / float(max(1, h))))
    nw, nh = max(16, int(round(w * scale))), max(12, int(round(h * scale)))
    if nw > 1800:
        f = 1800.0 / nw
        nw, nh = 1800, max(12, int(round(nh * f)))
    big = rgb.resize((nw, nh), Image.LANCZOS)
    pad = OCR_PAD
    canvas = Image.new("RGB", (nw + pad * 2, nh + pad * 2), _edge_bg(big))
    canvas.paste(big, (pad, pad))
    return canvas


def _binarize_white_text(img: Image.Image, target_h: int = OCR_TARGET_H) -> Image.Image:
    """대체 2차 시도 — 흰 글씨만 검은 글씨로 이진화(흰 바탕). 실패하면 원본 준비 이미지를 돌려준다."""
    try:
        from . import vision  # 같은 패키지의 기존 이진화 도우미 재사용
        return vision.white_text_image(img, target_h=target_h)
    except Exception:
        return prepare_ocr_image(img, dark_text=False, target_h=target_h)


class MarketOCR:
    """어시장 글씨 영역 1개를 OCR 백엔드(Windows.Media.Ocr · 테스트 백엔드)로 읽는 얇은 래퍼."""

    def __init__(self, ocr, tmp_dir: str | None = None, timeout: float = 6.0):
        self.ocr = ocr
        self.tmp_dir = tmp_dir or tempfile.gettempdir()
        self.timeout = timeout
        self.calls = 0
        self.last_ms = None
        self._file_seq = 0

    def available(self) -> bool:
        if self.ocr is None:
            return False
        try:
            return bool(self.ocr.info().get("available"))
        except Exception:
            return False

    def _recognize(self, img: Image.Image, tag: str) -> str:
        if not self.available():
            return ""
        self._file_seq += 1
        path = os.path.join(self.tmp_dir, f"market_{tag}_{int(time.time() * 1000)}_{self._file_seq}.png")
        t0 = time.perf_counter()
        try:
            img.save(path, optimize=True)
            res = self.ocr.recognize(path, timeout=self.timeout)
        except Exception:
            res = None
        finally:
            try:
                os.remove(path)
            except Exception:
                pass
        self.calls += 1
        self.last_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        if not res or not res.get("ok"):
            return ""
        text = res.get("text") or ""
        if not text and res.get("lines"):
            text = "\n".join(res.get("lines") or [])
        return text

    def _recognize_valid(self, crop: Image.Image, tag: str, parse_fn):
        """색 그대로 준비 → 파싱 실패 시 흰 글씨 이진화로 한 번 더."""
        for i, prep in enumerate((prepare_ocr_image(crop, dark_text=False), _binarize_white_text(crop))):
            text = self._recognize(prep, f"{tag}{i}")
            val = parse_fn(text)
            if val is not None:
                return val, text
        return None, text if "text" in locals() else ""

    def read_title(self, crop: Image.Image) -> str:
        return self._recognize(prepare_ocr_image(crop, dark_text=True), "title")

    def read_balance(self, crop: Image.Image):
        return self._recognize_valid(crop, "bal", parse_balance)

    def read_price(self, crop: Image.Image):
        return self._recognize_valid(crop, "price", parse_price)

    def read_count(self, crop: Image.Image):
        return self._recognize_valid(crop, "count", parse_count)


# ---------------------------------------------------------------------------
# 4) 캡처 소스 어댑터 (테스트용 PIL 이미지 / 실제 grabber)
# ---------------------------------------------------------------------------
def _box_px(box, W: int, H: int):
    x0, y0, x1, y1 = box
    sx = max(0, min(W - 1, int(round(x0 * W))))
    sy = max(0, min(H - 1, int(round(y0 * H))))
    ex = max(sx + 1, min(W, int(round(x1 * W))))
    ey = max(sy + 1, min(H, int(round(y1 * H))))
    return sx, sy, ex - sx, ey - sy


class ImageScreen:
    """PIL 이미지 한 장을 화면처럼 쓰는 정규화 캡처 소스 (테스트 · 스크린샷 검증용)."""

    def __init__(self, img: Image.Image):
        self.img = img.convert("RGB")
        self.W, self.H = self.img.size

    def size(self):
        return self.W, self.H

    def grab_norm(self, box) -> Image.Image:
        sx, sy, sw, sh = _box_px(box, self.W, self.H)
        return self.img.crop((sx, sy, sx + sw, sy + sh))


class GrabberScreen:
    """CaptureEngine 의 grabber(ImageGrabber · MssGrabber)를 정규화 캡처 소스로 감싼다."""

    def __init__(self, grabber):
        self.grabber = grabber
        self.W, self.H = grabber.size()

    def size(self):
        return self.W, self.H

    def grab_norm(self, box) -> Image.Image:
        sx, sy, sw, sh = _box_px(box, self.W, self.H)
        return self.grabber.grab_px(sx, sy, sw, sh)


GATE_BOXES = (
    ("header", ROI_HEADER),
    ("panel", ROI_PANEL),
    ("button", ROI_BUTTON),
    ("balbox", ROI_BAL_BOX),
)


def screen_gate(screen) -> dict:
    """화면에서 게이트 4조각만 떠서 픽셀 게이트를 판정한다 (OCR 없음)."""
    crops = {}
    for name, box in GATE_BOXES:
        crops[name] = screen.grab_norm(box)
    return gate_from_crops(crops["header"], crops["panel"], crops["button"], crops["balbox"])


# ---------------------------------------------------------------------------
# 5) 판매 상태 기계 (순수 로직 — 클럭 주입 · 테스트 가능)
# ---------------------------------------------------------------------------
class MarketTracker:
    """어시장 관찰값(sample)을 받아 ‘실제 판매’만 1건으로 판정하는 상태 기계.

    sample = {
      "is_market": bool, "btn_enabled": bool|None, "balance": float|None,
      "count": int|None, "price": float|None, "at": float(epoch 초)
    }
    feed() 는 판매가 확정되면 {"amount", "before", "after", "count", ...} 를, 아니면 None 을 돌려준다.
    """

    def __init__(self, clock=time.time):
        self.clock = clock
        self.last_balance = None      # 마지막으로 확인한 잔액 (기준)
        self.pending = None           # 판매하기 활성 상태의 스냅샷 {price, count, balance_before, at}
        self.candidate = None         # 가격 일치 없이 잔액이 늘었을 때 2회 확인 대기
        self.last_sale = None         # {before, after, at} — 직후 중복 · 옛 잔액 되돌림 차단
        self.sales = 0
        self.ignored = deque(maxlen=12)   # 무시한 이유 기록 (디버그 · 테스트)

    # -- helpers ------------------------------------------------------------
    def reset_screen(self):
        """어시장 화면을 벗어남 — 대기 중 스냅샷만 버린다 (기준 잔액은 유지)."""
        self.pending = None
        self.candidate = None

    def _ignore(self, reason: str, **kv):
        rec = {"reason": reason}
        rec.update(kv)
        self.ignored.append(rec)
        return None

    def _price_tolerance(self, price: float) -> float:
        return min(5.0, max(0.05, float(price) * 0.01))

    def _price_matches(self, delta: float) -> bool:
        p = self.pending
        if not p or p.get("price") is None:
            return False
        return abs(delta - float(p["price"])) <= self._price_tolerance(p["price"])

    def _commit(self, B: float, delta: float, t: float, sample: dict, matched_price: bool):
        before = round(float(self.last_balance), 2)
        after = round(float(B), 2)
        p = self.pending or {}
        cnt = p.get("count")
        if cnt is None:
            cnt = sample.get("count")
        sale = {
            "amount": round(delta, 2),
            "before": before,
            "after": after,
            "count": cnt if (isinstance(cnt, int) and cnt > 0) else None,
            "price": p.get("price"),
            "matched_price": bool(matched_price),
            "at": t,
        }
        self.last_balance = after
        self.last_sale = {"before": before, "after": after, "at": t}
        self.candidate = None
        self.pending = None
        self.sales += 1
        return sale

    # -- main ---------------------------------------------------------------
    def feed(self, sample: dict):
        if not sample or not sample.get("is_market"):
            self.reset_screen()
            return None
        at = sample.get("at")
        if at is None:
            at = self.clock()
        at = float(at)
        B = sample.get("balance")
        btn = sample.get("btn_enabled")
        price = sample.get("price")
        count = sample.get("count")
        sale = None

        if B is not None and B == B and abs(B) != float("inf") and 0 <= B <= MAX_BALANCE:
            if self.last_balance is None:
                self.last_balance = round(B, 2)
                self.candidate = None
            else:
                # 판매 직후 잠깐 옛 잔액이 다시 읽히는 경우 — 기준 잔액을 되돌리지 않는다
                stale = (
                    self.last_sale is not None
                    and (at - self.last_sale["at"]) <= STALE_GRACE_S
                    and abs(B - self.last_sale["before"]) < MIN_DELTA
                    and B < self.last_balance - MIN_DELTA
                )
                if stale:
                    self._ignore("stale_after_sale", balance=B)
                else:
                    delta = round(B - self.last_balance, 2)
                    if delta > MIN_DELTA:
                        sale = self._on_gain(B, delta, at, sample)
                    elif delta < -MIN_DELTA:
                        if delta < -MAX_DELTA:
                            # 숫자 하나가 빠진 큰 하락은 OCR 깜빡임으로 보고 버린다
                            self._ignore("drop_too_large", delta=delta)
                        else:
                            self.last_balance = round(B, 2)
                            self.pending = None
                            self.candidate = None
                    else:
                        # 잔액 그대로 — 판매 아님 (체크만 해제한 경우도 여기)
                        self.last_balance = round(B, 2)
                        self.candidate = None
        elif B is not None:
            self._ignore("balance_out_of_range", balance=B)

        # 현재 화면 기준 pending 스냅샷 갱신
        if btn is True and price is not None and price > MIN_DELTA and self.last_balance is not None \
                and (count is None or count >= 1):
            self.pending = {
                "price": round(float(price), 2),
                "count": count,
                "balance_before": self.last_balance,
                "at": at,
            }
            if self.candidate is not None and abs(self.candidate.get("balance", -1) - self.last_balance) > MIN_DELTA:
                self.candidate = None
        elif btn is False:
            # 체크 해제 · 판매 완료로 선택이 비어 있음 — 대기 스냅샷 폐기 (기록 없음)
            self.pending = None
        return sale

    def _on_gain(self, B: float, delta: float, at: float, sample: dict):
        pair = (round(float(self.last_balance), 2), round(float(B), 2))
        # 1) 같은 (직전 → 새 잔액) 전이는 한 번만
        ls = self.last_sale
        if ls is not None and ls["before"] == pair[0] and ls["after"] == pair[1] and (at - ls["at"]) <= PAIR_COOLDOWN_S:
            self._ignore("duplicate_pair", before=pair[0], after=pair[1])
            self.last_balance = pair[1]
            self.pending = None
            self.candidate = None
            return None
        # 2) 너무 큰 증가폭 — OCR 깜빡임으로 버림 (기준 잔액 유지)
        if delta > MAX_DELTA:
            self._ignore("delta_too_large", delta=delta)
            return None
        # 3) 직전 체크 가격과 삼자 일치 → 바로 기록
        if self._price_matches(delta):
            return self._commit(B, delta, at, sample, matched_price=True)
        # 4) 가격 일치 없음 → 같은 잔액이 두 번 연속 읽혀야 기록
        cand = self.candidate
        if cand is not None and abs(cand.get("balance", -1) - round(B, 2)) < MIN_DELTA and (at - cand["at"]) <= CONFIRM_SAME_S:
            sale = self._commit(B, delta, at, sample, matched_price=False)
            return sale
        self.candidate = {"balance": round(B, 2), "at": at, "before": pair[0], "delta": delta}
        return None


# ---------------------------------------------------------------------------
# 6) 백그라운드 감시 스레드 — 0.4초마다 게이트, 어시장일 때만 OCR
# ---------------------------------------------------------------------------
def _fingerprint(img: Image.Image) -> bytes:
    """작은 글씨 영역 서명 — 값이 바뀌었을 때만 다시 OCR 하려고."""
    try:
        return img.convert("L").resize((32, 10), Image.BILINEAR).tobytes()
    except Exception:
        return b""


class MarketWatcher(threading.Thread):
    """어시장 일일 은화 자동 기록 — 별도 데몬 스레드 (capture.py 12ms 루프 무영향).

    is_active() 가 False 면(감시 중지 · F12 모드 등) 아무 것도 하지 않는다.
    """

    def __init__(self, store, ocr, grabber_factory=None, is_active=None, log=None,
                 on_record=None, poll_s: float = MARKET_DEFAULT_POLL_S, clock=time.time,
                 monitor_index_getter=None, tracker: MarketTracker | None = None,
                 market_ocr: MarketOCR | None = None):
        super().__init__(daemon=True, name="rf4-market-silver")
        self.store = store
        self.ocr = ocr
        self.grabber_factory = grabber_factory
        self.is_active = is_active or (lambda: True)
        self.log = log
        self.on_record = on_record
        self.poll_s = float(poll_s)
        self.clock = clock
        self._monitor_index_getter = monitor_index_getter
        self.tracker = tracker or MarketTracker(clock=clock)
        self.reader = market_ocr or MarketOCR(ocr, tmp_dir=getattr(store, "tmp_dir", None))
        self._stop = threading.Event()
        self._grabber = None
        self._grabber_key = None
        self._screen = None
        self._cache = {}            # field -> [sig, value]
        self._title_sig = None
        self._title_ok = None
        self._title_fail_until = 0.0
        self._on_market = False
        self._warned_unavailable = False
        self._last_logged_reason = ""
        self.stats = {
            "gateChecks": 0, "gateHits": 0, "ocrCalls": 0, "sales": 0, "titleOcr": 0,
            "lastGateMs": None, "lastCycleMs": None, "lastMarketMs": None,
            "lastAmount": None, "lastSaleAt": None, "error": "",
        }

    # -- lifecycle ----------------------------------------------------------
    def stop(self):
        self._stop.set()

    def run(self):
        while not self._stop.wait(self.poll_s):
            try:
                self.tick()
            except Exception as e:  # 절대 조용히 죽지 않는다
                self.stats["error"] = f"{type(e).__name__}: {e}"
        self._close_grabber()

    def _close_grabber(self):
        try:
            if self._grabber is not None:
                self._grabber.close()
        except Exception:
            pass
        self._grabber = None
        self._grabber_key = None
        self._screen = None

    def _ensure_screen(self):
        key = None
        if self._monitor_index_getter is not None:
            try:
                key = int(self._monitor_index_getter() or 1)
            except Exception:
                key = 1
        if self.grabber_factory is not None:
            key = ("factory", key)
        if self._screen is not None and key == self._grabber_key:
            return self._screen
        self._close_grabber()
        if self.grabber_factory is not None:
            g = self.grabber_factory()
        else:
            from .capture import MssGrabber  # 지연 import — 리눅스 테스트에서는 쓰지 않음
            g = MssGrabber(key or 1)
        self._grabber = g
        self._grabber_key = key
        self._screen = GrabberScreen(g)
        return self._screen

    # -- state transitions ---------------------------------------------------
    def _leave_market(self):
        if self._on_market:
            self._on_market = False
        self.tracker.reset_screen()
        self._cache.clear()
        self._title_sig = None
        self._title_ok = None

    def _title_is_market(self, screen, now_mono: float):
        """제목 OCR (같은 화면이면 캐시) → True/False/None(아직 모름 · 재시도 대기)."""
        crop = screen.grab_norm(ROI_TITLE)
        sig = _fingerprint(crop)
        if self._title_ok is not None and self._title_sig == sig:
            return self._title_ok
        if now_mono < self._title_fail_until:
            return None
        text = self.reader.read_title(crop)
        self.stats["titleOcr"] += 1
        # 픽셀 글자 모양(어시장 템플릿)은 게이트에서 이미 통과 — OCR 이 다른 한국어를 읽으면 화면 아님으로 본다
        ok = not title_ocr_disagrees(text)
        self._title_sig = sig
        self._title_ok = ok
        if not ok:
            self._title_fail_until = now_mono + TITLE_RETRY_S
        return ok

    def _read_field(self, screen, kind: str, box, reader_fn, now_mono: float):
        crop = screen.grab_norm(box)
        sig = _fingerprint(crop)
        cached = self._cache.get(kind)
        if cached is not None and cached[0] == sig:
            return cached[1]
        val, _text = reader_fn(crop)
        if val is not None:
            self._cache[kind] = [sig, val]
        return val

    def tick(self):
        """한 사이클 — 0.4초마다. 어시장이 아니면 게이트 픽셀 검사만 하고 끝난다."""
        if not self.is_active():
            self._leave_market()
            return None
        screen = self._ensure_screen()
        t0 = time.perf_counter()
        try:
            g = screen_gate(screen)
        except Exception as e:
            self.stats["error"] = f"grab: {type(e).__name__}: {e}"
            self._close_grabber()   # 다음 사이클에 캡처기 다시 열기
            self._leave_market()
            return None
        gate_ms = (time.perf_counter() - t0) * 1000.0
        self.stats["gateChecks"] += 1
        self.stats["lastGateMs"] = round(gate_ms, 2)

        if not g.get("is_market"):
            if self._on_market:
                self._leave_market()
            if g.get("reason") and g.get("reason") != self._last_logged_reason:
                self._last_logged_reason = g.get("reason") or ""
            return None
        self.stats["gateHits"] += 1
        self.stats["lastMarketMs"] = round((time.perf_counter() - t0) * 1000.0, 2)

        if not self.reader.available():
            if not self._warned_unavailable:
                self._warned_unavailable = True
                if callable(self.log):
                    self.log("💰 어시장 자동 인식 대기 — Windows 한국어 OCR 이 필요합니다.", "warn")
            self._leave_market()
            return None

        now_mono = time.perf_counter()
        title_ok = self._title_is_market(screen, now_mono)
        if title_ok is not True:
            if title_ok is False:
                self._leave_market()
            return None
        self._on_market = True

        ocr_before = self.reader.calls
        balance = self._read_field(screen, "balance", ROI_BALANCE, self.reader.read_balance, now_mono)
        count = self._read_field(screen, "count", ROI_COUNT, self.reader.read_count, now_mono)
        price = self._read_field(screen, "price", ROI_PRICE, self.reader.read_price, now_mono)
        self.stats["ocrCalls"] = self.reader.calls
        self.stats["lastCycleMs"] = round((time.perf_counter() - t0) * 1000.0, 2)

        sample = {
            "is_market": True,
            "btn_enabled": g.get("btn_enabled"),
            "balance": balance,
            "count": count,
            "price": price,
            "at": self.clock(),
        }
        self._last_sample = sample
        sale = self.tracker.feed(sample)
        if sale:
            self._handle_sale(sale)
        return sale

    # -- sale recording ------------------------------------------------------
    def _handle_sale(self, sale: dict):
        amount = round(float(sale.get("amount") or 0.0), 2)
        if not (MIN_DELTA < amount <= MAX_DELTA):
            return None
        cnt = sale.get("count")
        note = f"어시장 자동 ({cnt}마리)" if cnt else "어시장 자동"
        wb = ""
        try:
            wb = self.store.settings.get("mapId") or ""
        except Exception:
            wb = ""
        entry = {
            "amount": amount,
            "ts": int(float(sale.get("at") or self.clock()) * 1000),
            "waterbody": wb,
            "source": "auto",
            "note": note,
        }
        added = None
        try:
            added = self.store.add_silver(entry)
        except Exception as e:
            self.stats["error"] = f"add_silver: {type(e).__name__}: {e}"
        if not added:
            return None
        self.stats["sales"] += 1
        self.stats["lastAmount"] = amount
        self.stats["lastSaleAt"] = int(time.time() * 1000)
        if callable(self.on_record):
            try:
                self.on_record(added, sale)
            except Exception:
                pass
        if callable(self.log):
            extra = f" ({cnt}마리)" if cnt else ""
            how = "잔액 증가" if sale.get("matched_price") else "잔액 증가 확인"
            try:
                self.log(f"💰 어시장 판매 자동 기록 — +{amount:g} 은화{extra} · {how}", "ok")
            except Exception:
                pass
        return added


def read_market_screen(screen, ocr=None, tmp_dir: str | None = None, reader: MarketOCR | None = None) -> dict:
    """화면 1장에서 어시장 여부 + 잔액/개수/가격을 한 번에 읽는다 (테스트 · 진단용).

    OCR 백엔드가 없으면 게이트 결과만 돌려준다(fields None).
    """
    g = screen_gate(screen)
    out = {
        "is_market": False, "pixel_gate": bool(g.get("is_market")), "gate_reason": g.get("reason", ""),
        "btn_enabled": g.get("btn_enabled"), "title": "", "title_ok": None,
        "balance": None, "count": None, "price": None, "metrics": g.get("metrics", {}),
    }
    if not g.get("is_market"):
        return out
    reader = reader or MarketOCR(ocr, tmp_dir=tmp_dir)
    if not reader.available():
        out["is_market"] = True
        return out
    title = reader.read_title(screen.grab_norm(ROI_TITLE))
    out["title"] = title
    out["title_ok"] = not title_ocr_disagrees(title)
    if not out["title_ok"]:
        return out
    out["balance"] = reader.read_balance(screen.grab_norm(ROI_BALANCE))[0]
    out["count"] = reader.read_count(screen.grab_norm(ROI_COUNT))[0]
    out["price"] = reader.read_price(screen.grab_norm(ROI_PRICE))[0]
    out["is_market"] = True
    return out

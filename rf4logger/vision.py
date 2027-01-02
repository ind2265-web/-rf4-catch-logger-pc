# -*- coding: utf-8 -*-
"""조과 창 감지 · 배지 찾기 · 타이트 크롭 엔진 (순수 픽셀 · Pillow).

원본 웹앱(v2.0.4 app.js)의 detectCatchPopup / findCatchChips / computeClipBox /
captureFromSource 를 파이썬 + Pillow 로 옮겨 C 속도(마스크·투영)로 돌게 했습니다.
4K 화면의 버튼 영역(≈1944×281) 감지에 수 ms~수십 ms면 충분합니다.
"""
from __future__ import annotations

import base64
import io
import math
import re

from PIL import Image, ImageChops, ImageFilter

from .regions import (
    catch_button_region,
    catch_top_band,
    clamp,
    pixel_rect,
    preset_region,
)

_RUN_RE = re.compile(rb"[\x01]+(?:[\x00]{1,2}[\x01]+)*")
_TBL = bytes([0] + [1] * 255)

SNAP_MAX_WIDTH = 520
SNAP_WEBP_QUALITY = 92


class Frame:
    """화면(프레임)의 일부 또는 전체 픽셀 버퍼.

    `img` 는 화면의 (ox, oy) 픽셀 위치에서 시작하는 RGB 이미지이고,
    W, H 는 전체 화면의 픽셀 크기다. 모든 좌표는 전체 화면 기준 픽셀.
    """

    __slots__ = ("img", "W", "H", "ox", "oy")

    def __init__(self, img: Image.Image, W: int, H: int, ox: int = 0, oy: int = 0):
        if img.mode != "RGB":
            img = img.convert("RGB")
        self.img = img
        self.W = int(W)
        self.H = int(H)
        self.ox = int(ox)
        self.oy = int(oy)

    def covers(self, sx, sy, ex, ey) -> bool:
        return (
            sx >= self.ox and sy >= self.oy
            and ex <= self.ox + self.img.width and ey <= self.oy + self.img.height
        )

    def crop(self, sx, sy, ex, ey):
        """화면 픽셀 사각형 [sx,ex)×[sy,ey) → RGB 이미지 (버퍼 밖이면 None)."""
        sx = max(self.ox, int(sx)); sy = max(self.oy, int(sy))
        ex = min(self.ox + self.img.width, int(ex)); ey = min(self.oy + self.img.height, int(ey))
        if ex - sx < 1 or ey - sy < 1:
            return None
        return self.img.crop((sx - self.ox, sy - self.oy, ex - self.ox, ey - self.oy))

    def crop_norm(self, region):
        sx, sy, sw, sh = pixel_rect(region, self.W, self.H)
        return self.crop(sx, sy, sx + sw, sy + sh)


# ---------------------------------------------------------------------------
# 1) 조과 창 감지 (아래쪽 흰 테두리 버튼 두 개: 보관하기 · 풀어주기)
# ---------------------------------------------------------------------------

def _white_mask(img: Image.Image) -> Image.Image:
    """밝은 흰 픽셀(min > 185, max-min < 50) 마스크 (L, 0/255)."""
    r, g, b = img.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    diff = ImageChops.subtract(mx, mn)
    m1 = mn.point(lambda v: 255 if v > 185 else 0)
    m2 = diff.point(lambda v: 255 if v < 50 else 0)
    return ImageChops.darker(m1, m2)


def _row_counts(mask: Image.Image):
    """각 행의 마스크 픽셀 수(근사) — BOX 축소 평균에서 환산."""
    w, h = mask.size
    if w < 1 or h < 1:
        return []
    avg = mask.resize((1, h), Image.BOX).tobytes()
    return [round(v * w / 255.0, 1) for v in avg]


def _col_counts(mask: Image.Image):
    w, h = mask.size
    if w < 1 or h < 1:
        return []
    avg = mask.resize((w, 1), Image.BOX).tobytes()
    return [round(v * h / 255.0, 1) for v in avg]


def _runs_in_row(mask: Image.Image, y: int):
    w = mask.width
    row = mask.crop((0, y, w, y + 1)).tobytes().translate(_TBL)
    return [(m.start(), m.end()) for m in _RUN_RE.finditer(row)]


def _detect_probe(probe_img: Image.Image, W: int, H: int) -> bool:
    """probe(화면 가운데 대칭 버튼 영역)에서 조과 창 여부를 판정."""
    cw, ch = probe_img.size
    if cw < 60 or ch < 30:
        return False
    mask = _white_mask(probe_img)
    min_l = 0.09 * H
    tol = max(3.0, 0.008 * H)
    t = max(1, round(H / 700.0))

    rowc = _row_counts(mask)
    cand_rows = [y for y, c in enumerate(rowc) if c >= min_l * 0.85]
    if len(cand_rows) < 2:
        return False
    runs = []
    for y in cand_rows:
        for a, b in _runs_in_row(mask, y):
            if b - a >= min_l:
                runs.append({"y": y, "a": a, "b": b})
    if len(runs) < 4:
        return False

    def col_w(x: float, ya: float, yb: float) -> float:
        y0 = max(0, int(math.ceil(ya)))
        y1 = min(ch - 1, int(yb))
        if y1 < y0:
            return 0.0
        x0 = max(0, int(round(x)) - t)
        x1 = min(cw, int(round(x)) + t + 1)
        if x1 <= x0:
            return 0.0
        strip = mask.crop((x0, y0, x1, y1 + 1))
        avgs = strip.resize((1, y1 - y0 + 1), Image.BOX).tobytes()
        hits = sum(1 for v in avgs if v > 0)
        return hits / (y1 - y0 + 1)

    def interior_dark(L: float, R: float, T: float, B: float) -> bool:
        w = R - L
        h = B - T
        if w < 4 or h < 4:
            return False
        x0 = int(L + w * 0.08); x1 = int(math.ceil(R - w * 0.08))
        y0 = int(T + h * 0.20); y1 = int(math.ceil(T + h * 0.85))
        x0 = clamp(x0, 0, cw - 1); x1 = clamp(x1, x0 + 1, cw)
        y0 = clamp(y0, 0, ch - 1); y1 = clamp(y1, y0 + 1, ch)
        if x1 - x0 < 2 or y1 - y0 < 2:
            return False
        sm = probe_img.crop((x0, y0, x1, y1)).resize((24, 12), Image.BOX)
        px = list(sm.getdata())
        total = 0.0
        bright = 0
        for r, g, b in px:
            lum = (r + g + b) / 3.0
            total += lum
            if lum >= 160:
                bright += 1
        n = len(px)
        # v1.5.3 ☀️ 밝은 낮 바다·하늘 반사 대응 — 평균 밝기 115→135 · 밝은 픽셀 비율 0.35→0.45 로 완화
        return n > 0 and (total / n) < 135 and (bright / n) < 0.45

    rects = []
    for i in range(len(runs)):
        A = runs[i]
        for k in range(i + 1, len(runs)):
            B = runs[k]
            dy = B["y"] - A["y"]
            if dy < 0.03 * H:
                continue
            if dy > 0.095 * H:
                break
            if abs(A["a"] - B["a"]) > tol or abs(A["b"] - B["b"]) > tol:
                continue
            L = (A["a"] + B["a"]) / 2.0
            R = (A["b"] + B["b"]) / 2.0
            ratio = (R - L) / dy
            if ratio < 2.0 or ratio > 6.5:
                continue
            ya = A["y"] + dy * 0.15
            yb = A["y"] + dy * 0.85
            if col_w(L, ya, yb) < 0.65 or col_w(R, ya, yb) < 0.65:
                continue
            yi = int(round(A["y"] + dy * 0.2))
            ins = 0
            n = 0
            x = L + (R - L) * 0.08
            while x < R - (R - L) * 0.08:
                n += 1
                xi = int(round(x))
                if 0 <= yi < ch and 0 <= xi < cw and mask.getpixel((xi, yi)) > 0:
                    ins += 1
                x += (R - L) / 30.0
            if n and ins / n >= 0.5:
                continue
            if not interior_dark(L, R, A["y"], B["y"]):
                continue
            rects.append({"L": L, "R": R, "T": A["y"], "B": B["y"]})

    # probe 영역은 화면 가운데를 중심으로 좌우 대칭(catch_button_region)이므로 로컬 중심 = cw/2
    mid = cw / 2.0
    for l in rects:
        if l["R"] > mid + tol:
            continue
        for r in rects:
            if r["L"] < mid - tol:
                continue
            hl = l["B"] - l["T"]
            hr = r["B"] - r["T"]
            wl = l["R"] - l["L"]
            wr = r["R"] - r["L"]
            if (
                abs(l["T"] - r["T"]) < tol * 1.5
                and abs(hl - hr) < hl * 0.15
                and abs(wl - wr) < wl * 0.15
                and abs((mid - l["R"]) - (r["L"] - mid)) < 0.03 * H + tol
            ):
                return True
    return False


def detect_catch_popup(frame: Frame) -> bool:
    """전체 화면(또는 버튼 영역을 포함하는 프레임)에서 조과 창이 떠 있는지."""
    reg = catch_button_region(frame.W, frame.H)
    sx, sy, sw, sh = pixel_rect(reg, frame.W, frame.H)
    if sw >= 60 and sh >= 30:
        probe = frame.crop(sx, sy, sx + sw, sy + sh)
        if probe is not None and _detect_probe(probe, frame.W, frame.H):
            return True
    # v1.5.7 🃏 아래 보관하기·풀어주기 버튼 대신 가운데 ‘확인’ 버튼 + 보라 카드 배지가 뜨는 새 카드 팝업
    return detect_newcard_popup(frame)


# ---------------------------------------------------------------------------
# 1-a) v1.5.7 🃏 새 카드 (New Card) 팝업 감지
#      조과 창 아래 보관하기·풀어주기 두 버튼이 사라지고 화면 가운데 ‘확인’ 흰 테두리
#      버튼 + 그 위 보라색 카드 배지가 뜨는 조과 팝업 (예: 레어 트로피 신규 카드).
# ---------------------------------------------------------------------------
# 3840×2160 실제 스크린샷(2027-01-03 대서양 꽁치 · 레어 트로피 · 새 카드) 실측:
#   · 모달 패널  x 1380~2459 (폭 1080px = 0.500H) · y 1068~1687 (높이 620px = 0.287H) · 바탕 RGB(64,64,64)
#   · 확인 버튼 흰 테두리 x 1742~2097 (356px = 0.1648H) · y 1586~1653 (68px = 0.0315H)
#     중심 (0.500W, 0.7498H) · 테두리 두께 ≈4px (0.0019H) · 안쪽 ‘확인’ 흰 글씨
#   · 보라 카드 배지 원 중심 (0.500W, 0.4738H) · 지름 180px = 0.0833H · RGB(138,108,224) · 안에 흰 카드 아이콘
# 감지 비용: 확인 ROI(4K 604×151)를 304×76 으로 줄인 픽셀 검사 ≈0.7ms · 보라 배지 ROI(4K 260×259) ≈0.4ms.
# 보라 배지 검사는 확인 버튼 검사를 통과했을 때만 하므로, 팝업이 없을 때 추가 부담은 확인 검사뿐이다.
NEWCARD_CONFIRM_HALF_W = 0.14      # 확인 버튼 ROI 반폭 / H
NEWCARD_CONFIRM_TOP = 0.705        # 확인 버튼 ROI 위 / H
NEWCARD_CONFIRM_BOT = 0.775        # 확인 버튼 ROI 아래 / H
NEWCARD_BADGE_HALF = 0.06          # 보라 카드 배지 ROI 반폭·반높이 / H
NEWCARD_BADGE_CY = 0.4738          # 보라 카드 배지 중심 y / H


def _centered_rect(W, H, half_w, y0, y1):
    """화면 가로 가운데(W/2) 기준 픽셀 사각형 (sx, sy, sw, sh)."""
    cx = W / 2.0
    sx = clamp(int(round(cx - half_w)), 0, max(0, W - 2))
    ex = clamp(int(round(cx + half_w)), sx + 2, W)
    sy = clamp(int(round(y0)), 0, max(0, H - 2))
    ey = clamp(int(round(y1)), sy + 2, H)
    return sx, sy, ex - sx, ey - sy


def newcard_confirm_region(W: int, H: int):
    """v1.5.7 🃏 가운데 ‘확인’ 흰 테두리 버튼 ROI (화면 픽셀 sx, sy, sw, sh)."""
    return _centered_rect(W, H, NEWCARD_CONFIRM_HALF_W * H, NEWCARD_CONFIRM_TOP * H, NEWCARD_CONFIRM_BOT * H)


def newcard_badge_region(W: int, H: int):
    """v1.5.7 🃏 가운데 보라색 카드 배지 ROI (화면 픽셀 sx, sy, sw, sh)."""
    cy = NEWCARD_BADGE_CY * H
    half = NEWCARD_BADGE_HALF * H
    return _centered_rect(W, H, half, cy - half, cy + half)


def _bright_white_mask(img: Image.Image, min_v: int = 190, sat_max: int = 45):
    """밝은 흰 픽셀(min > min_v, max-min < sat_max) 마스크 (L, 0/255)."""
    r, g, b = img.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    sat = ImageChops.subtract(mx, mn)
    return ImageChops.darker(
        mn.point(lambda v: 255 if v > min_v else 0),
        sat.point(lambda v: 255 if v < sat_max else 0),
    )


def _neutral_gray_mask(img: Image.Image, lo: int = 35, hi: int = 120, sat_max: int = 35):
    """모달 바탕 같은 무채색 회색(lo ≤ min ≤ hi, max-min < sat_max) 마스크 (L, 0/255)."""
    r, g, b = img.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    sat = ImageChops.subtract(mx, mn)
    return ImageChops.darker(
        mn.point(lambda v: 255 if lo <= v <= hi else 0),
        sat.point(lambda v: 255 if v < sat_max else 0),
    )


def detect_newcard_confirm(crop_img: Image.Image) -> bool:
    """v1.5.7 🃏 새 카드 팝업의 ‘확인’ 버튼(흰 테두리 둥근 사각형 + 어두운 모달 바탕 + 흰 글씨)인지.

    `crop_img` 는 `newcard_confirm_region(W, H)` 만큼 잘라 온 ROI(4K 604×151)다.
    어떤 해상도에서도 같은 비율이 되도록 304×76 으로 줄인 뒤 C 픽셀 연산만 쓴다(≈0.7ms).
    ① 위·아래 가로 흰 테두리 줄(폭 ≥ ROI 34%)이 ② 세로 간격 0.24~0.60×높이로 떨어져 있고
    ③ 좌우 세로 흰 테두리로 이어지며 ④ 가운데가 회색 모달 바탕 + 흰 글씨이고
    ⑤ 버튼 바깥 ROI 대부분이 회색 모달 바탕일 때만 True.
    """
    try:
        if crop_img is None or crop_img.width < 40 or crop_img.height < 10:
            return False
        im = crop_img.convert("RGB").resize((304, 76), Image.BOX)
        rw, rh = im.size
        mask = _bright_white_mask(im)
        rowc = [v * rw / 255.0 for v in mask.resize((1, rh), Image.BOX).tobytes()]
        thr = rw * 0.34
        groups = []
        for y, c in enumerate(rowc):
            if c >= thr:
                if groups and y - groups[-1][-1] <= 1:
                    groups[-1].append(y)
                else:
                    groups.append([y])
        if len(groups) < 2:
            return False
        top = max(groups[0], key=lambda y: rowc[y])
        bot = max(groups[-1], key=lambda y: rowc[y])
        gap = bot - top
        if not (rh * 0.24 <= gap <= rh * 0.60):
            return False

        def x_range_at(y):
            row = mask.crop((0, y, rw, y + 1)).tobytes()
            xs = [x for x, v in enumerate(row) if v]
            if not xs:
                return None
            return xs[0], xs[-1] + 1

        tx = x_range_at(top)
        bx = x_range_at(bot)
        if not tx or not bx:
            return False
        (a0, b0), (a1, b1) = tx, bx
        bw = b0 - a0
        bw2 = b1 - a1
        if bw < rw * 0.38 or bw > rw * 0.92 or bw2 < rw * 0.38 or bw2 > rw * 0.92:
            return False
        if abs(a0 - a1) > rw * 0.04 or abs(b0 - b1) > rw * 0.04:
            return False
        if abs((a0 + b0) / 2.0 - rw / 2.0) > rw * 0.05 or abs((a1 + b1) / 2.0 - rw / 2.0) > rw * 0.05:
            return False
        # 좌우 세로 테두리
        colc = [v * rh / 255.0 for v in mask.resize((rw, 1), Image.BOX).tobytes()]
        left = max(colc[a0:min(rw, a0 + 4)])
        right = max(colc[max(0, b0 - 4):b0])
        if left < gap * 0.6 or right < gap * 0.6:
            return False
        # 버튼 안쪽 — 회색 모달 바탕 + 흰 글씨(‘확인’)
        ix0 = a0 + 3
        ix1 = b0 - 3
        iy0 = top + 3
        iy1 = bot - 3
        if ix1 - ix0 < 10 or iy1 - iy0 < 4:
            return False
        inner = im.crop((ix0, iy0, ix1, iy1))
        na = inner.width * inner.height
        gfrac = _neutral_gray_mask(inner, 35, 120, 35).histogram()[255] / float(na)
        wfrac = _bright_white_mask(inner, 180, 50).histogram()[255] / float(na)
        if gfrac < 0.55 or wfrac < 0.02 or wfrac > 0.45:
            return False
        # 버튼 바깥 ROI — 회색 모달 바탕 비율
        mfrac = _neutral_gray_mask(im, 35, 115, 30).histogram()[255] / float(rw * rh)
        if mfrac < 0.45:
            return False
        return True
    except Exception:
        return False


def _purple_mask(img: Image.Image):
    """보라색(레어 트로피·새 카드 배지) 픽셀 마스크 — b가 가장 크고 b-g≥55 · r≥g-14."""
    r, g, b = img.split()
    m1 = ImageChops.subtract(b, g).point(lambda v: 255 if v >= 55 else 0)
    m2 = b.point(lambda v: 255 if v >= 120 else 0)
    m3 = ImageChops.subtract(b, r).point(lambda v: 255 if v >= 1 else 0)
    m4 = ImageChops.subtract(g, r).point(lambda v: 255 if v <= 14 else 0)
    return ImageChops.multiply(ImageChops.multiply(m1, m2), ImageChops.multiply(m3, m4))


def detect_newcard_badge(crop_img: Image.Image) -> bool:
    """v1.5.7 🃏 새 카드 팝업 위쪽의 보라색 카드 배지 원(안에 흰 카드 아이콘)인지.

    `crop_img` 는 `newcard_badge_region(W, H)` 만큼 잘라 온 ROI(4K 260×259)다.
    96×96 으로 줄여 보라 픽셀 비율 → 정사각형에 가까운 원형 bbox → 가운데 흰 카드 아이콘을 확인한다(≈0.4ms).
    """
    try:
        if crop_img is None or crop_img.width < 20 or crop_img.height < 10:
            return False
        im = crop_img.convert("RGB").resize((96, 96), Image.BOX)
        mask = _purple_mask(im)
        purple = mask.histogram()[255]
        frac = purple / float(96 * 96)
        if frac < 0.12 or frac > 0.75:
            return False
        bb = mask.getbbox()
        if not bb:
            return False
        x0, y0, x1, y1 = bb
        bw = x1 - x0
        bh = y1 - y0
        if bw < 14 or bh < 14:
            return False
        if not (0.72 <= bw / float(bh) <= 1.38):
            return False
        if bw < 96 * 0.45 or bw > 96 * 0.95:
            return False
        cx = (x0 + x1) / 2.0
        cy = (y0 + y1) / 2.0
        if abs(cx - 48) > 96 * 0.10 or abs(cy - 48) > 96 * 0.10:
            return False
        fill = purple / float(bw * bh)
        if fill < 0.35 or fill > 0.85:
            return False
        # 원형 검사 — bbox 네 모서리는 보라 원 밖(배경)이어야 한다 (꽉 찬 보라 사각형 거부)
        cs = max(3, int(bw * 0.12))
        corner = 0
        for ccx, ccy in ((x0, y0), (x1 - cs, y0), (x0, y1 - cs), (x1 - cs, y1 - cs)):
            corner += mask.crop((ccx, ccy, ccx + cs, ccy + cs)).histogram()[255]
        if corner / float(4 * cs * cs) > 0.12:
            return False
        # 배지 가운데 흰 카드 아이콘
        ix0 = int(x0 + bw * 0.18)
        ix1 = int(x1 - bw * 0.18)
        iy0 = int(y0 + bh * 0.18)
        iy1 = int(y1 - bh * 0.18)
        if ix1 - ix0 < 4 or iy1 - iy0 < 4:
            return False
        inner = im.crop((ix0, iy0, ix1, iy1))
        wfrac = _bright_white_mask(inner, 170, 60).histogram()[255] / float(inner.width * inner.height)
        if wfrac < 0.10:
            return False
        return True
    except Exception:
        return False


def detect_newcard_popup(frame) -> bool:
    """v1.5.7 🃏 새 카드(New Card) 조과 팝업 — Frame 또는 PIL 이미지/경로에서 확인 버튼 → 보라 배지 순으로 검사."""
    try:
        if isinstance(frame, Frame):
            W, H = frame.W, frame.H
            sx, sy, sw, sh = newcard_confirm_region(W, H)
            conf = frame.crop(sx, sy, sx + sw, sy + sh)
            if conf is None or conf.width < sw * 0.9 or conf.height < sh * 0.9:
                return False
            if not detect_newcard_confirm(conf):
                return False
            bx, by, bw, bh = newcard_badge_region(W, H)
            badge = frame.crop(bx, by, bx + bw, by + bh)
            if badge is None or badge.width < bw * 0.9 or badge.height < bh * 0.9:
                return False
            return detect_newcard_badge(badge)
        img = frame if isinstance(frame, Image.Image) else Image.open(frame)
        img = img.convert("RGB")
        W, H = img.size
        sx, sy, sw, sh = newcard_confirm_region(W, H)
        if not detect_newcard_confirm(img.crop((sx, sy, sx + sw, sy + sh))):
            return False
        bx, by, bw, bh = newcard_badge_region(W, H)
        return detect_newcard_badge(img.crop((bx, by, bx + bw, by + bh)))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 1-b) v1.5.4 🐟 랜딩 중 표시(게이지 바 왼쪽 끝 흰 물고기 아이콘) 감지 — 16ms 부스트 트리거 전용
#      아이콘이 안 보이거나 오탐이어도 평상시 100ms 조과 버튼 감지는 항상 그대로 동작한다.
# ---------------------------------------------------------------------------
# 실제 2048×1152 스크린샷(2026-12-27 16:55 · 랜딩 중)에서 흰 원형 테두리 + 물고기 실루엣 bbox
#   x 571~602 (0.2788~0.2939 W) · y 1076~1107 (0.9340~0.9609 H) · 중심 (0.2864, 0.9475)
# 를 측정해 사방 여유를 더한 정규화 ROI (4K 에서 92×84 px).
LANDING_ICON_ROI = (0.275, 0.929, 0.298, 0.965)
LANDING_ICON_SIZE = (24, 24)
LANDING_ICON_WHITE_MIN = 130          # 흰 픽셀: min(r,g,b) > 130 (야간 스크린샷 실측 156~185)
LANDING_ICON_SAT_MAX = 50             # 채도(max-min) < 50 — 무채 흰색만
LANDING_ICON_FILL_MIN = 0.08          # ROI 안 흰 픽셀 비율 — 실측 0.20~0.23 (빈 화면 0 · 흰 블록 1.0)
LANDING_ICON_FILL_MAX = 0.45
LANDING_ICON_ASPECT_MIN = 0.75        # bbox 가로/세로 — 16:9 1.0 · 21:9 1.38
LANDING_ICON_ASPECT_MAX = 1.55
LANDING_ICON_BOX_MIN = 0.35           # bbox 가 ROI 의 35% 이상 (점·글자 조각 제외)
LANDING_ICON_IOU_MIN = 0.58           # 기준 마스크 IoU — 실측 0.68~1.0(해상도·압축) · 흰 블록 오탐 0.465
# 랜딩 중 스크린샷에서 뽑은 24×24 물고기 아이콘(원 테두리 + 물고기) 마스크 비트
_LANDING_ICON_REF_B64 = (
    "AHwAB//AD8PwHwDwPAB8eAAccAAe4AAO7H0GzPuHx/vnx/Pzx/fzx/vjzfvHzPuG5DgOcAAecAAePAA8HgBwDwHwB//gAf8A"
)
_LANDING_ICON_REF_CACHE = None


def landing_icon_region() -> dict:
    """랜딩 중 물고기 아이콘 ROI (정규화 x0, y0, x1, y1)."""
    return {"x0": LANDING_ICON_ROI[0], "y0": LANDING_ICON_ROI[1], "x1": LANDING_ICON_ROI[2], "y1": LANDING_ICON_ROI[3]}


def _landing_icon_ref() -> Image.Image:
    global _LANDING_ICON_REF_CACHE
    if _LANDING_ICON_REF_CACHE is None:
        raw = base64.b64decode(_LANDING_ICON_REF_B64)
        bits = "".join(format(b, "08b") for b in raw)[:LANDING_ICON_SIZE[0] * LANDING_ICON_SIZE[1]]
        img = Image.new("L", LANDING_ICON_SIZE, 0)
        img.putdata([255 if ch == "1" else 0 for ch in bits])
        _LANDING_ICON_REF_CACHE = img
    return _LANDING_ICON_REF_CACHE


def landing_icon_mask(crop: Image.Image) -> Image.Image:
    """ROI 크롭에서 무채 흰 픽셀만 뽑은 마스크 (L, 0/255)."""
    r, g, b = crop.convert("RGB").split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    sat = ImageChops.subtract(mx, mn)
    m1 = mn.point(lambda v: 255 if v > LANDING_ICON_WHITE_MIN else 0)
    m2 = sat.point(lambda v: 255 if v < LANDING_ICON_SAT_MAX else 0)
    return ImageChops.darker(m1, m2)


def detect_landing_icon(crop_img: Image.Image) -> bool:
    """게이지 왼쪽 흰 물고기 아이콘(랜딩 중 표시)이 있는지 — ROI 크롭 이미지 하나만으로 싼 픽셀 판정.

    `crop_img` 는 `LANDING_ICON_ROI` 만큼 잘라 온 작은 이미지(4K 에서 92×84 px)다.
    흰 픽셀 비율 → bbox 모양 → 24×24 마스크 IoU 순으로 거르며, 예외가 나면 False 로 조용히 넘어간다.
    """
    try:
        if crop_img is None or crop_img.width < 8 or crop_img.height < 8:
            return False
        mask = landing_icon_mask(crop_img)
        area = crop_img.width * crop_img.height
        frac = mask.histogram()[255] / float(area)
        if frac < LANDING_ICON_FILL_MIN or frac > LANDING_ICON_FILL_MAX:
            return False
        bbox = mask.getbbox()
        if not bbox:
            return False
        x0, y0, x1, y1 = bbox
        bw, bh = x1 - x0, y1 - y0
        if bw < 6 or bh < 6:
            return False
        if bw < crop_img.width * LANDING_ICON_BOX_MIN or bh < crop_img.height * LANDING_ICON_BOX_MIN:
            return False
        aspect = bw / float(bh)
        if aspect < LANDING_ICON_ASPECT_MIN or aspect > LANDING_ICON_ASPECT_MAX:
            return False
        sub = mask.crop(bbox).resize(LANDING_ICON_SIZE, Image.BOX).point(lambda v: 255 if v >= 128 else 0)
        ref = _landing_icon_ref()
        inter = ImageChops.darker(sub, ref).histogram()[255]
        union = ImageChops.lighter(sub, ref).histogram()[255]
        if union <= 0:
            return False
        return (inter / float(union)) >= LANDING_ICON_IOU_MIN
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 2) 조과 내용 지문(서명) — 같은 창/새 물고기 구분
# ---------------------------------------------------------------------------

def catch_signature(frame: Frame, sig_w: int = 48):
    W, H = frame.W, frame.H
    half_w = min(0.48, 0.45 * H / W)
    reg = {"x0": 0.5 - half_w, "y0": 0.01, "x1": 0.5 + half_w, "y1": 0.31}
    sx, sy, sw, sh = pixel_rect(reg, W, H)
    crop = frame.crop(sx, sy, sx + sw, sy + sh)
    if crop is None or sw < 2 or sh < 2:
        return None
    dh = max(4, round(sh / sw * sig_w))
    g = crop.convert("L").resize((sig_w, dh), Image.BILINEAR)
    return g.tobytes()


def sig_diff(a, b) -> float:
    if not a or not b or len(a) != len(b):
        return 255.0
    total = sum(abs(x - y) for x, y in zip(a, b))
    return total / len(a)


def region_signature(img: Image.Image, sig_w: int = 56):
    """HUD 영역 작은 그림의 밝기 서명(bytes) — HUD가 바뀌었는지 빠르게 비교용."""
    if img is None or img.width < 2 or img.height < 2:
        return None
    g = img.convert("L")
    w, h = g.size
    dh = max(4, round(h / w * sig_w))
    return g.resize((sig_w, dh), Image.BOX).tobytes()


def region_has_visual_text(img: Image.Image, sig_w: int = 56) -> bool:
    """HUD 영역에 글자가 보이는지(밝기 대비가 있는지) 빠르게 판별한다 (v1.4.0 regionHasVisualText).

    실제 RF4 조과 창(F12 스샷)에서는 조과 창 배경이 HUD 를 완전히 덮어 HUD 영역이
    거의 단색이 된다. 그런 영역은 OCR 을 돌려도 글자가 없으므로 OCR 전에 건너뛴다.
    """
    if img is None or img.width < 4 or img.height < 4:
        return False
    sig = region_signature(img, sig_w)
    if not sig:
        return False
    mn, mx = min(sig), max(sig)
    if mx - mn < 20:
        return False
    mean = sum(sig) / len(sig)
    dev = sum(1 for v in sig if abs(v - mean) > 15)
    return dev >= max(3, len(sig) * 0.005)


HUD_WHITE_LUMA = 210   # HUD 좌표 흰 글씨 최소 밝기 (0~255)
HUD_WHITE_SAT = 45     # HUD 좌표 흰 글씨 최대 채도 (max-min)
# v1.4.4 🌙 밤 · 빗금 나침반 HUD 적응형 이진화
# 밤(노르웨이해 00:39)에는 좌표 글씨 최고 밝기가 194 로 HUD_WHITE_LUMA(210) 에 못 미쳐
# 1차 마스크가 통째로 빈 이미지가 되고, 스트레치 폴백에서는 나침반의 파란 빗금 물결
# 줄무늬가 글씨(3·1)에 붙어 Windows OCR 이 앞자리를 흘린다(313:174 → 313:74 / 13:74).
# 그래서 1차 마스크에 검은 픽셀이 거의 없으면(< 15) 크롭의 ‘무채색 픽셀 최고 밝기’를
# 기준으로 임계값을 낮춰(peak × 0.78, 최소 130) 같은 방식으로 다시 이진화한다.
HUD_ADAPT_MIN_INK = 15         # 1차 마스크 검은 픽셀이 이보다 적으면 적응형 시도
HUD_ADAPT_RATIO = 0.78         # 적응형 임계값 = max(130, 무채색 최고 밝기 × 0.78)
HUD_ADAPT_MIN_LUMA = 130
HUD_ADAPT_SAT = 42             # 파란 빗금 물결(채도 ~40-55)은 제외하고 글씨만 남긴다
HUD_ADAPT_MAX_INK_FRAC = 0.08  # 적응형 마스크가 영역의 8% 를 넘으면 글씨가 아닌 배경(양피지)으로 보고 버림


def hud_ocr_image(img: Image.Image, target_h: int = 200) -> Image.Image:
    """HUD 좌표 영역 → ‘순수 밝은 무채색 흰 글씨’ 이진화 OCR 이미지 (v1.2.1 1차 패스 · v1.4.4 밤 HUD 적응형).

    RF4 HUD 좌표는 반투명 상자 없이 물결·나무·나침반 양피지(밝은 ~170-190) 위에
    흰 글씨로 떠 있다. 밝은 배경이 뒤에 깔리면 밝기 스트레치만으로는 글씨가 배경에
    묻혀 끝자리(114:114 → 114:11)가 잘린다. 그래서 밝고 채도가 낮은 픽셀
    (luma >= 210, sat <= 45)만 검은 글씨로 남기고 나머지(양피지·집·깃발·그림자)는
    모두 순백으로 지운다. 사방에 32px 여백을 둬 Windows.Media.Ocr 이 오른쪽 끝
    자리 수(예: 114:114 의 마지막 4)를 흘리지 않게 한다.

    v1.4.4: 위 1차 마스크에 검은 픽셀이 15개 미만이면(밤 · 빗금 나침반처럼 글씨가
    흰색이 아니라 회백색으로 어둡게 보이는 HUD) 크롭 원본의 무채색 최고 밝기를 재서
    임계값을 `max(130, peak × 0.78)`, 채도 `<= 42` 로 낮춰 다시 이진화한다. 이러면
    노르웨이해 밤 `313:174` 가 나침반 빗금 물결 없이 순수 검은 숫자만으로 뽑힌다.
    적응형 마스크가 영역의 8% 를 넘게 덮으면(글씨가 아니라 양피지만 밝은 경우) 쓰지
    않는다. 밝은 글씨가 아니거나 아무것도 못 읽으면 hud_stretch_ocr_image() 폴백.
    """
    w, h = img.size
    if w < 2 or h < 2:
        return img
    rgb0 = img.convert("RGB")
    # 적응형 임계값 기준 — 확대 전 원본 크롭에서 ‘무채색(sat <= 45) 픽셀의 최고 밝기’.
    # (LANCZOS 확대는 밝은 가장자리에 overshoot 을 만들어 실제(194)보다 밝게(211) 보인다)
    g0 = rgb0.convert("L")
    r0, g0c, b0 = rgb0.split()
    mx0 = ImageChops.lighter(ImageChops.lighter(r0, g0c), b0)
    mn0 = ImageChops.darker(ImageChops.darker(r0, g0c), b0)
    sat0 = ImageChops.subtract(mx0, mn0)
    neu0 = sat0.point(lambda v: 255 if v <= HUD_WHITE_SAT else 0)
    peak_neutral = ImageChops.multiply(g0, neu0).getextrema()[1]
    scale = target_h / float(h)
    scale = min(5.0, max(2.0, scale))
    nw, nh = max(16, round(w * scale)), max(12, round(h * scale))
    if nw > 1500:
        f = 1500.0 / nw
        nw, nh = 1500, max(12, round(nh * f))
    rgb = rgb0.resize((nw, nh), Image.LANCZOS)
    gray = rgb.convert("L")
    r, g, b = rgb.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    sat = ImageChops.subtract(mx, mn)
    m_bright = gray.point(lambda v: 255 if v >= HUD_WHITE_LUMA else 0)
    m_neutral = sat.point(lambda v: 255 if v <= HUD_WHITE_SAT else 0)
    text_m = ImageChops.darker(m_bright, m_neutral)
    if text_m.histogram()[255] < HUD_ADAPT_MIN_INK:
        # 1차 마스크가 비었다 → 밤/어두운 HUD 로 보고 무채색 최고 밝기 기준으로 낮춰 재시도
        thr = max(HUD_ADAPT_MIN_LUMA, int(peak_neutral * HUD_ADAPT_RATIO))
        m_b2 = gray.point(lambda v: 255 if v >= thr else 0)
        m_n2 = sat.point(lambda v: 255 if v <= HUD_ADAPT_SAT else 0)
        alt_m = ImageChops.darker(m_b2, m_n2)
        alt_ink = alt_m.histogram()[255]
        if alt_ink >= HUD_ADAPT_MIN_INK and alt_ink <= nw * nh * HUD_ADAPT_MAX_INK_FRAC:
            text_m = alt_m
    bw = text_m.point(lambda v: 0 if v > 0 else 255)   # 글씨=검정, 바탕=흰색
    # 1픽셀짜리 밝은 반짝임(양피지·물결) 잡티를 지워 글씨만 깔끔하게 남긴다.
    bw = bw.filter(ImageFilter.MedianFilter(3))
    pad = OCR_PAD
    canvas = Image.new("L", (nw + pad * 2, nh + pad * 2), 255)
    canvas.paste(bw, (pad, pad))
    return canvas.convert("RGB")


def hud_stretch_ocr_image(img: Image.Image) -> Image.Image:
    """HUD 좌표 영역을 밝기 2%~98% 스트레치 + 조건부 반전으로 키운 OCR 이미지 (2차 폴백).

    v1.1.1 의 hud_ocr_image 본문 그대로다. hud_ocr_image() 의 순수 흰 글씨 이진화에서
    좌표를 못 읽거나 잘림이 의심될 때만 한 번 더 돌린다.
    """
    w, h = img.size
    if w < 2 or h < 2:
        return img
    scale = max(2.0, min(5.0, 96.0 / float(h)))
    nw, nh = max(16, round(w * scale)), max(12, round(h * scale))
    if nw > 1500:
        f = 1500.0 / nw
        nw, nh = 1500, max(12, round(nh * f))
    rgb = img.convert("RGB").resize((nw, nh), Image.LANCZOS)
    gray = rgb.convert("L")
    hist = gray.histogram()
    total = sum(hist) or 1
    lo, hi = 0, 255
    acc = 0
    for i, c in enumerate(hist):
        acc += c
        if acc >= total * 0.02:
            lo = i
            break
    acc = 0
    for i, c in enumerate(hist):
        acc += c
        if acc >= total * 0.98:
            hi = i
            break
    if hi - lo < 35:
        lo, hi = 0, 255
    mean = sum(i * c for i, c in enumerate(hist)) / total
    invert = mean < 132
    rng = max(1, hi - lo)
    lut = []
    for v in range(256):
        x = (v - lo) / rng
        x = 0.0 if x < 0 else 1.0 if x > 1 else x
        out = int(x * 255 + 0.5)
        if invert:
            out = 255 - out
        lut.append(out)
    bw = gray.point(lut)
    pad = 32
    canvas = Image.new("L", (nw + pad * 2, nh + pad * 2), 255)
    canvas.paste(bw, (pad, pad))
    return canvas.convert("RGB")


# ---------------------------------------------------------------------------
# 3) 무게·길이 배지 찾기 (어둡고 채도 낮은 회색 상자)
# ---------------------------------------------------------------------------

def find_catch_chips(frame: Frame):
    W, H = frame.W, frame.H
    x0 = max(0, int(math.floor(W / 2 - 0.42 * H)))
    x1 = min(W, int(math.ceil(W / 2 + 0.42 * H)))
    y0 = int(math.floor(0.07 * H))
    y1 = min(H, int(math.ceil(0.30 * H)))
    w, h = x1 - x0, y1 - y0
    if w < 40 or h < 20:
        return []
    crop = frame.crop(x0, y0, x1, y1)
    if crop is None or crop.width < w * 0.5:
        return []
    w, h = crop.width, crop.height

    # chip 마스크: max-min < 18  and  36 < avg < 140
    r, g, b = crop.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    diff = ImageChops.subtract(mx, mn)
    m_diff = diff.point(lambda v: 255 if v < 18 else 0)
    r3 = r.point(lambda v: v // 3)
    g3 = g.point(lambda v: v // 3)
    b3 = b.point(lambda v: v // 3)
    avg3 = ImageChops.add(ImageChops.add(r3, g3), b3)  # ≈ (r+g+b)/3, 0..255
    m_avg = avg3.point(lambda v: 255 if 36 < v < 140 else 0)
    m = ImageChops.darker(m_diff, m_avg)

    th = max(2, round(0.006 * H))
    if h <= 2 * th + 2:
        return []

    # 3-row intersection (y-th, y, y+th)
    a = ImageChops.multiply(m.crop((0, 0, w, h - th)), m.crop((0, th, w, h)))
    bmat = ImageChops.multiply(a.crop((0, 0, w, h - 2 * th)), m.crop((0, 2 * th, w, h)))
    hh = bmat.height
    avg_rows = bmat.resize((1, hh), Image.BOX).tobytes()
    counts = [v * w / 255.0 for v in avg_rows]  # index i ↔ y = i + th

    # 후보 행 구간: 배지 행 위에 타임라인·수평선·물결 같은 회색 띠가 겹치면
    # 행 카운트 최대값이 그쪽(예: y≈0.21H 타임라인)으로 쏠려 진짜 배지 행을
    # 놓친다. 카운트가 충분한(>=0.04H) 모든 연속 구간을 후보로 두고, 회색
    # 배지 2개 이상이 나란히 잡히는 구간을 쓴다.
    min_cnt = 0.04 * H
    groups = []
    for i, c in enumerate(counts):
        if c >= min_cnt:
            if groups and i - groups[-1][-1] <= 2:
                groups[-1].append(i)
            else:
                groups.append([i])
    if not groups:
        return []
    groups.sort(key=lambda g: -max(counts[i] for i in g))

    # 근처 ±0.022H 에서 단일 행 카운트 최대로 미세 보정할 때 쓰는 행별 카운트
    full_rows = [v * w / 255.0 for v in m.resize((1, h), Image.BOX).tobytes()]

    def chips_at(by):
        r0 = max(0, by - round(0.022 * H))
        r1 = min(h - 1, by + round(0.022 * H))
        bb = max(range(r0, r1 + 1), key=lambda y: full_rows[y])
        runs = []
        for st, en in _runs_in_row(m, bb):
            length = en - st
            if 0.03 * H < length < 0.3 * H:
                runs.append((st, en))
        out = []
        for a_, b_ in runs:
            mid = min(b_ - 2, a_ + 3)
            if mid < 0 or mid >= w:
                continue
            t = bb
            while t > 0 and m.getpixel((mid, t - 1)) > 0:
                t -= 1
            bt = bb
            while bt < h - 1 and m.getpixel((mid, bt + 1)) > 0:
                bt += 1
            ch = bt - t + 1
            if 0.015 * H < ch < 0.06 * H:
                out.append({
                    "x0": (x0 + a_) / W,
                    "x1": (x0 + b_) / W,
                    "y0": (y0 + t) / H,
                    "y1": (y0 + bt + 1) / H,
                    "chH": ch,
                })
        return out

    for g in groups:
        bi = max(g, key=lambda i: counts[i])
        chips = chips_at(bi + th)
        if len(chips) < 2:
            continue
        # 같은 줄에 나란히 놓인 배지 2개 이상만 인정 (나무·물결 속 우연한 회색 조각 차단)
        row_best = []
        for c0 in chips:
            same = [c1 for c1 in chips if abs(c1["y0"] - c0["y0"]) <= 0.010]
            if len(same) > len(row_best):
                row_best = same
        if len(row_best) >= 2:
            row_best.sort(key=lambda c: c["x0"])
            return row_best
    return []


def catch_name_box_from_chips(W: int, H: int, chips, span=None):
    """배지 줄 위쪽의 어종 이름 글씨를 찾을 검색 상자(정규화 좌표).

    span=(px0, px1) 로 색깔 배지까지 포함한 배지 줄 전체 범위를 넘기면 그 중앙을
    기준으로 좌우를 더 넓게 잡는다 — 제목은 배지 줄보다 넓을 수 있고(밤 송어:
    제목 420px vs 회색 배지 391px) 회색 배지만 기준으로 하면 오른쪽 글자가 잘린다.
    """
    if not chips:
        return None
    top = min(c["y0"] for c in chips)
    row = [c for c in chips if abs(c["y0"] - top) < 0.02][:4]
    use = row if row else chips[:2]
    k = use[0]
    ch_h_norm = k["chH"] / H
    bx0 = min(c["x0"] for c in use) * W
    bx1 = max(c["x1"] for c in use) * W
    if span is not None:
        bx0 = min(bx0, float(span[0]))
        bx1 = max(bx1, float(span[1]))
    cx = (bx0 + bx1) / 2.0
    half = max(9 * ch_h_norm * H, 0.2 * H, (bx1 - bx0) * 0.85)
    return {
        "x0": max(0.0, (cx - half) / W),
        "y0": max(0.0, top - 3.0 * ch_h_norm),
        "x1": min(1.0, (cx + half) / W),
        "y1": max(0.01, top - 0.12 * ch_h_norm),
    }


# ---------------------------------------------------------------------------
# 4) 이름 칸의 밝은 흰 글씨 범위
# ---------------------------------------------------------------------------

def find_bright_text_box(frame: Frame, rx0, ry0, rx1, ry1):
    W, H = frame.W, frame.H
    x0 = clamp(int(math.floor(rx0)), 0, W - 1)
    y0 = clamp(int(math.floor(ry0)), 0, H - 1)
    x1 = clamp(int(math.ceil(rx1)), x0 + 2, W)
    y1 = clamp(int(math.ceil(ry1)), y0 + 2, H)
    w, h = x1 - x0, y1 - y0
    if w < 4 or h < 4:
        return None
    step = max(1, round(max(w, h) / 420.0))
    sw = max(2, round(w / step))
    sh = max(2, round(h / step))
    crop = frame.crop(x0, y0, x1, y1)
    if crop is None:
        return None
    sm = crop.resize((sw, sh), Image.BILINEAR)
    r, g, b = sm.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    diff = ImageChops.subtract(mx, mn)
    m1 = mn.point(lambda v: 255 if v >= 135 else 0)
    m2 = diff.point(lambda v: 255 if v <= 70 else 0)
    mask = ImageChops.darker(m1, m2)
    total = sum(mask.resize((1, sh), Image.BOX).tobytes()) / 255.0 * sw
    if total < 10:
        return None
    col_avg = mask.resize((sw, 1), Image.BOX).tobytes()
    row_avg = mask.resize((1, sh), Image.BOX).tobytes()
    col_cnt = [v * sh / 255.0 for v in col_avg]
    row_cnt = [v * sw / 255.0 for v in row_avg]
    need = max(2, round(min(sw, sh) * 0.025))
    thresh_c = min(need, 2) - 0.6
    a = b = -1
    for x in range(sw):
        if col_cnt[x] >= thresh_c:
            if a < 0:
                a = x
            b = x
    t = bt = -1
    for y in range(sh):
        if row_cnt[y] >= thresh_c:
            if t < 0:
                t = y
            bt = y
    if a < 0 or t < 0:
        return None
    if (b - a + 1) < sw * 0.04 or (bt - t + 1) < sh * 0.10:
        return None
    return {
        "x0": x0 + a * step,
        "x1": x0 + (b + 1) * step,
        "y0": y0 + t * step,
        "y1": y0 + (bt + 1) * step,
    }


# ---------------------------------------------------------------------------
# 5) 배지 옆 색깔 배지 (예: 초록색 ‘✔ 가치 있음’)
# ---------------------------------------------------------------------------

def find_colored_badge_box(frame: Frame, W: int, H: int, ux0, ux1, uy0, uy1, chH):
    band_top = int(clamp(math.floor(uy0 - chH * 0.35), 0, H - 1))
    band_bot = int(clamp(math.ceil(uy1 + chH * 0.35), band_top + 2, H))
    sx0 = int(clamp(math.floor(max(0, ux0 - chH * 5)), 0, W - 2))
    sx1 = int(clamp(math.ceil(min(W, ux1 + chH * 24)), sx0 + 2, W))
    w, h = sx1 - sx0, band_bot - band_top
    if w < 10 or h < 4:
        return None
    crop = frame.crop(sx0, band_top, sx1, band_bot)
    if crop is None:
        return None
    w, h = crop.width, crop.height
    r, g, b = crop.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    diff = ImageChops.subtract(mx, mn)
    m_diff = diff.point(lambda v: 255 if v > 40 else 0)
    lum = crop.convert("L")
    m_lum = lum.point(lambda v: 255 if v > 70 else 0)
    colored = ImageChops.darker(m_diff, m_lum)

    col_cnt = [v * h / 255.0 for v in colored.resize((w, 1), Image.BOX).tobytes()]
    min_cols = max(2, round(h * 0.12)) - 0.6
    runs = []
    run_start = -1
    for x in range(w + 1):
        on = x < w and col_cnt[x] >= min_cols
        if on:
            if run_start < 0:
                run_start = x
        elif run_start >= 0:
            if x - run_start >= chH * 0.6:
                runs.append((run_start, x))
            run_start = -1
    if not runs:
        return None
    # 회색 배지 옆에 붙은 색깔 배지를 씨앗으로 잡고, 바로 옆에 이어 붙은 색깔
    # 배지들(예: ✔ 가치 있음 + ◆ 희귀 어종 — 4배지 배열)까지 모두 합친다.
    attach_gap = chH * 1.2
    chain_gap = chH * 0.8
    seed = None
    best_gap = float("inf")
    for idx, (a_, b_) in enumerate(runs):
        gx0, gx1 = sx0 + a_, sx0 + b_
        gap = gx0 - ux1 if gx0 > ux1 else (ux0 - gx1 if gx1 < ux0 else 0)
        if gap < attach_gap and gap < best_gap:
            best_gap = gap
            seed = idx
    if seed is None:
        return None
    lo = hi = seed
    while lo > 0 and (runs[lo][0] - runs[lo - 1][1]) <= chain_gap:
        lo -= 1
    while hi < len(runs) - 1 and (runs[hi + 1][0] - runs[hi][1]) <= chain_gap:
        hi += 1
    a_ = runs[lo][0]
    b_ = runs[hi][1]
    sub = colored.crop((a_, 0, b_, h))
    row_avg = sub.resize((1, h), Image.BOX).tobytes()
    row_cnt = [v * (b_ - a_) / 255.0 for v in row_avg]
    need_rows = max(2, (b_ - a_) * 0.08) - 0.6
    t = bt = -1
    for y in range(h):
        if row_cnt[y] >= need_rows:
            if t < 0:
                t = y
            bt = y
    if t < 0 or (bt - t + 1) < chH * 0.5:
        return None
    return {
        "x0": sx0 + a_,
        "x1": sx0 + b_,
        "y0": band_top + t,
        "y1": band_top + bt + 1,
        "count": hi - lo + 1,
    }


# ---------------------------------------------------------------------------
# 6) 클립 크롭 영역 계산 + 자르기
# ---------------------------------------------------------------------------

def compute_clip_box(frame: Frame, region_override=None, pre_chips=None):
    """조과 스냅으로 잘라낼 영역(화면 픽셀) 계산.

    1) 무게·길이 배지를 찾으면 → 이름 글씨 + 배지(가치 있음 등 포함) 꼭 맞게 + 여백
    2) 못 찾으면 → 조과 팝업 영역(프리셋/직접 맞춤) 그대로
    """
    W, H = frame.W, frame.H
    region = region_override or preset_region("1920x1080")
    rr = pixel_rect(region, W, H)
    if pre_chips is not None:
        chips = list(pre_chips)
    else:
        try:
            chips = find_catch_chips(frame)
        except Exception:
            chips = []
    if not chips:
        return {"sx": rr[0], "sy": rr[1], "sw": rr[2], "sh": rr[3], "chips": 0, "tight": False}
    top = min(c["y0"] for c in chips)
    row = [c for c in chips if abs(c["y0"] - top) < 0.02][:6]
    use = row if row else chips[:3]
    cx0 = min(c["x0"] for c in use) * W
    cx1 = max(c["x1"] for c in use) * W
    cy0 = min(c["y0"] for c in use) * H
    cy1 = max(c["y1"] for c in use) * H
    ch_h = use[0].get("chH") or (cy1 - cy0)
    badge_count = len(use)
    col = None
    try:
        # findColoredBadgeBox 는 화면 픽셀 좌표를 받는다 (ux0..uy1 픽셀)
        col = find_colored_badge_box(frame, W, H, cx0, cx1, cy0, cy1, ch_h)
    except Exception:
        col = None
    if col:
        cx0 = min(cx0, col["x0"]); cx1 = max(cx1, col["x1"])
        cy0 = min(cy0, col["y0"]); cy1 = max(cy1, col["y1"])
        badge_count += int(col.get("count") or 1)
    nb = catch_name_box_from_chips(W, H, chips, (cx0, cx1))
    nx0 = nb["x0"] * W; nx1 = nb["x1"] * W
    ny0 = nb["y0"] * H; ny1 = nb["y1"] * H
    tb = None
    try:
        tb = find_bright_text_box(frame, nx0, ny0, nx1, ny1)
    except Exception:
        tb = None
    if tb:
        nx0, nx1, ny0, ny1 = tb["x0"], tb["x1"], tb["y0"], tb["y1"]
    else:
        cxm = (cx0 + cx1) / 2.0
        hw = max((cx1 - cx0) * 0.6, ch_h * 2.5)
        nx0 = cxm - hw; nx1 = cxm + hw
        ny0 = cy0 - 2.8 * ch_h; ny1 = cy0 - 0.15 * ch_h
    pad = clamp(round(0.010 * H), 10, 20)
    x0 = math.floor(min(nx0, cx0) - pad)
    y0 = math.floor(min(ny0, cy0) - pad)
    x1 = math.ceil(max(nx1, cx1) + pad)
    y1 = math.ceil(max(ny1, cy1) + pad)
    x0 = clamp(x0, 0, W - 4); y0 = clamp(y0, 0, H - 4)
    x1 = clamp(x1, x0 + 4, W); y1 = clamp(y1, y0 + 4, H)
    return {"sx": x0, "sy": y0, "sw": x1 - x0, "sh": y1 - y0, "chips": badge_count, "tight": True}


def crop_clip_image(frame: Frame, box, max_width: int = SNAP_MAX_WIDTH):
    """box 영역을 잘라 최대 520px 폭으로 줄인 RGB 이미지."""
    img = frame.crop(box["sx"], box["sy"], box["sx"] + box["sw"], box["sy"] + box["sh"])
    if img is None:
        return None
    sw, sh = img.size
    scale = min(1.0, max_width / float(sw))
    if scale < 1.0:
        dw = max(1, round(sw * scale))
        dh = max(1, round(sh * scale))
        img = img.resize((dw, dh), Image.LANCZOS)
    return img


def encode_clip(img: Image.Image, quality: int = SNAP_WEBP_QUALITY):
    """저장용 클립 이미지 → (bytes, 확장자). WebP 우선, 실패하면 PNG."""
    buf = io.BytesIO()
    try:
        img.save(buf, format="WEBP", quality=quality, method=4)
        return buf.getvalue(), ".webp"
    except Exception:
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), ".png"


def crop_clip_full(frame: Frame, box, max_width: int = SNAP_MAX_WIDTH):
    """원본 해상도 크롭 이미지(OCR 용)와 520px 저장용 크롭을 함께 반환."""
    full = frame.crop(box["sx"], box["sy"], box["sx"] + box["sw"], box["sy"] + box["sh"])
    if full is None:
        return None, None
    sw, sh = full.size
    scale = min(1.0, max_width / float(sw))
    if scale < 1.0:
        small = full.resize((max(1, round(sw * scale)), max(1, round(sh * scale))), Image.LANCZOS)
    else:
        small = full.copy()
    return full, small


# ---------------------------------------------------------------------------
# 7) OCR용 이미지 전처리 (흰 글씨 강조 · 이진화)
# ---------------------------------------------------------------------------

def _otsu_threshold(gray: Image.Image, min_thr: int = 110) -> int:
    hist = gray.histogram()
    total = sum(hist)
    if total == 0:
        return 128
    sum_all = sum(i * h for i, h in enumerate(hist))
    w_b = 0
    s_b = 0
    best = 0
    thr = 128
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
        bt = w_b * w_f * (m_b - m_f) * (m_b - m_f)
        if bt > best:
            best = bt
            thr = t
    return max(thr, min_thr)


OCR_PAD = 32  # OCR 이미지 사방 여백 최소값(px) — Windows.Media.Ocr 이 가장자리 글씨를 흘리지 않게


def white_text_image(img: Image.Image, target_h: int = 200) -> Image.Image:
    """어두운 배경 위 밝은 글씨 → 흰 바탕 + 검은 글씨 (OCR 용) 이진화 이미지."""
    w, h = img.size
    if w < 4 or h < 4:
        return img
    scale = target_h / float(h)
    scale = min(4.0, max(0.5, scale))
    cw, ch = max(16, round(w * scale)), max(12, round(h * scale))
    # 너무 넓어지면(WinRT OCR 최대 변 2600 안전 — 여백 포함) 폭 제한
    if cw > 2200:
        f = 2200 / cw
        cw, ch = 2200, max(12, round(ch * f))
    pad = max(OCR_PAD, round(ch * 0.35))
    rgb = img.resize((cw, ch), Image.LANCZOS)
    gray = rgb.convert("L")
    thr = _otsu_threshold(gray, 110)
    # 밝고 무채색인 글씨(흰 제목·회색 배지의 흰 글씨·색깔 배지 안의 흰 글씨)만 검정
    # 글씨로 남긴다. 초록·보라 색깔 배지의 바탕은 채도가 높아 흰 바탕(배경)이 된다
    # — 예전에는 색깔 배지가 통째로 검은 덩어리로 남아 OCR을 방해했다.
    r, g, b = rgb.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    sat = ImageChops.subtract(mx, mn)
    m_bright = gray.point(lambda v: 255 if v > thr else 0)
    m_neutral = sat.point(lambda v: 255 if v <= 60 else 0)
    text_m = ImageChops.darker(m_bright, m_neutral)
    bw = text_m.point(lambda v: 0 if v > 0 else 255)
    canvas = Image.new("L", (cw + pad * 2, ch + pad * 2), 255)
    canvas.paste(bw, (pad, pad))
    return canvas.convert("RGB")


def _edge_bg_color(img: Image.Image):
    """클립 가장자리(배경) 색 — OCR 여백을 클립 배경과 이어지게 채운다."""
    w, h = img.size
    if w < 2 or h < 2:
        return (10, 18, 24)
    try:
        row = img.crop((0, 0, w, 1)).getdata()
        px = sorted(row, key=lambda c: c[0] + c[1] + c[2])
        return px[len(px) // 2]
    except Exception:
        return (10, 18, 24)


def color_ocr_image(img: Image.Image, target_h: int = 220) -> Image.Image:
    """원본 색상 클립을 OCR 읽기 좋게 키우고 사방에 깨끗한 여백을 두른 이미지."""
    w, h = img.size
    scale = target_h / float(h) if h else 1.0
    scale = min(3.5, max(1.0, scale))
    nw, nh = max(16, round(w * scale)), max(12, round(h * scale))
    # 너무 넓어지면(WinRT OCR 최대 변 2600 안전 — 여백 포함) 제한
    if nw > 2200:
        f = 2200 / nw
        nw, nh = 2200, max(12, round(nh * f))
    out = img.resize((nw, nh), Image.LANCZOS)
    # Windows.Media.Ocr 은 글자가 이미지 가장자리에 붙으면 첫/끝 글자를 흘린다.
    # 이름·배지 둘레에 넉넉한 여백(높이의 ~22%, 최소 32px)을 둔다.
    pad = max(OCR_PAD, round(nh * 0.22))
    bg = Image.new("RGB", (nw + pad * 2, nh + pad * 2), _edge_bg_color(out))
    bg.paste(out, (pad, pad))
    return bg


def name_ocr_image(clip_full: Image.Image, target_h: int = 200) -> Image.Image:
    """어종 이름 줄만 따로 잘라 사방 32px 여백을 둔 전용 OCR 이미지.

    Windows.Media.Ocr 은 큰 어종 이름 아래에 작은 배지·숫자 글씨가 섞여 있으면
    (게다가 이름이 위쪽 가장자리에 붙어 있으면) 배지 숫자만 읽고 이름 줄을
    통째로 건너뛰는 경우가 있다. 그래서 클립 위쪽 ~55%(이름이 있는 줄)만 잘라
    이름만 크게 보이게 하고, 흑백 이진화 + 넉넉한 여백으로 한 번 더 읽힌다.
    """
    w, h = clip_full.size
    cut = max(8, min(h, int(round(h * 0.55))))
    top = clip_full.crop((0, 0, w, cut))
    # white_text_image 가 사방에 max(OCR_PAD=32px, 높이의 ~35%) 여백을 둔다.
    return white_text_image(top, target_h=target_h)


def detect_grade_colors(img: Image.Image):
    """색깔 배지의 색으로 등급을 보조 판별한다 (초록·연두=가치 있음, 보라·하늘파랑=희귀/레어 트로피, 금색=트로피).

    OCR 이 배지 글씨를 놓쳤을 때만 보조로 쓴다. 채도 높고 밝은 픽셀만 색상(hue) 구간으로
    나눈 뒤(v1.2.1):
      - 트로피(금색·호박색)는 `R > G + 15 and R >= 180 and B <= 95` 인 픽셀만. 결코 `G >= R` 불가.
        RF4 의 ‘가치 있음’ 배지는 연두색(≈156, 200, 65)이라 예전 hue 30~65 구간이 연두색
        가장자리·주변 따뜻한 배경 픽셀을 트로피로 잘못 잡았다.
      - v1.5.7: 하늘·파랑 알약(`레어 트로피`, 실측 RGB 89,175,251 · hue ≈ 208°)도 `rare` 로 인정한다.
      - 색깔 배지는 하나의 ‘배지 알약’ 덩어리(서로 이어진 픽셀)가 **알약 모양**일 때만 인정한다 (v1.5.0).
        예전에는 같은 색 픽셀 전체를 한 개의 외접 사각형으로 묶어 검사해서, ① 클립 배지 줄의 금색
        `★ 트로피` 알약과 아래쪽 주황빛 지느러미·타임라인 노란 줄이 한 상자로 합쳐져 트로피가
        통째로 버려지고(트로피 표시 누락), ② 클립 맨 아래 초록 타임라인 줄이 ‘가치 있음’으로
        잘못 잡혔다. 이제 색깔 덩어리마다 따로 알약 모양(가로로 넓고 촘촘하며 화면 가장자리·바닥에
        붙지 않음)을 확인하므로 배지 알약만 통과한다.
      - 전체 화면(스크린샷)을 그대로 넘겨도 배지가 위쪽(≈13%)에 있는지와 무관하게 찾는다.
    반환: 등급 토큰 리스트(GRADE_ORDER 순서).
    """
    if img is None or img.width < 8 or img.height < 4:
        return []
    w, h = img.size
    scale = min(1.0, 320.0 / float(w))
    nw, nh = max(8, round(w * scale)), max(4, round(h * scale))
    sm = img.convert("RGB").resize((nw, nh), Image.BOX)
    data = sm.tobytes()
    total = nw * nh
    # 1) 픽셀 분류 — 0 없음 · 1 가치 있음(초록·연두) · 2 희귀(보라 · v1.5.7 하늘파랑 레어 트로피) · 3 트로피(금색)
    kinds = bytearray(total)
    for p in range(total):
        i = p * 3
        r, g, b = data[i], data[i + 1], data[i + 2]
        mx = r if r >= g else g
        if b > mx:
            mx = b
        mn = r if r <= g else g
        if b < mn:
            mn = b
        d = mx - mn
        if d < 55 or mx < 120:
            continue
        # ① 트로피 — 확실히 붉은 기가 도는 금색/호박색만 (G >= R 절대 불가)
        if mx == r and r > g + 15 and r >= 180 and b <= 95:
            kinds[p] = 3
            continue
        if mx == r:
            hue = (60.0 * ((g - b) / d)) % 360.0
        elif mx == g:
            hue = 60.0 * ((b - r) / d) + 120.0
        else:
            hue = 60.0 * ((r - g) / d) + 240.0
        # ② 가치 있음 — 초록·연두 (초록이 붉은색보다 진하거나 같은 픽셀만)
        if g >= r and g >= b and 55.0 <= hue <= 170.0:
            kinds[p] = 1
        # ③ 희귀 어종 — 보라
        elif 235.0 <= hue <= 305.0 and b >= r and b >= g:
            kinds[p] = 2
        # ④ v1.5.7 🃏 레어 트로피 — 하늘·파랑 알약 (실측 RGB 89,175,251 · hue ≈ 208°)
        #    보라(235~305°)와 파랑(185~232°)을 모두 rare 로 본다. 어두운 바다는 채도·밝기 문턱에서 먼저 걸러지고,
        #    배지 알약 모양(가로로 넓고 촘촘함 · 가장자리 미접촉) 검사를 통과한 덩어리만 인정한다.
        elif 185.0 <= hue <= 232.0 and b >= g and b >= r:
            kinds[p] = 2

    # 2) 같은 색이 이어진 덩어리(연결 요소)마다 따로 알약 모양 검사
    need = max(45, int(total * 0.0010))
    max_bw = int(nw * 0.60)
    max_bh = int(nh * 0.50)
    found = {1: False, 2: False, 3: False}
    seen = bytearray(total)
    for start in range(total):
        k = kinds[start]
        if k == 0 or seen[start] or found[k]:
            continue
        seen[start] = 1
        stack = [start]
        n = 0
        x0 = nw; x1 = -1; y0 = nh; y1 = -1
        while stack:
            c = stack.pop()
            n += 1
            cy = c // nw
            cx = c - cy * nw
            if cx < x0: x0 = cx
            if cx > x1: x1 = cx
            if cy < y0: y0 = cy
            if cy > y1: y1 = cy
            for ny in (cy - 1, cy, cy + 1):
                if ny < 0 or ny >= nh:
                    continue
                row = ny * nw
                for nx in (cx - 1, cx, cx + 1):
                    if nx < 0 or nx >= nw:
                        continue
                    np_ = row + nx
                    if kinds[np_] == k and not seen[np_]:
                        seen[np_] = 1
                        stack.append(np_)
        if n < need:
            continue
        bw = x1 - x0 + 1
        bh = y1 - y0 + 1
        if bw < 7 or bh < 3:
            continue
        # 화면 가장자리·바닥까지 깔린 따뜻한 배경·노을·타임라인 줄은 배지가 아니다.
        if x0 <= 0 or x1 >= nw - 1 or y1 >= nh - 1:
            continue
        if bw > max_bw or bh > max_bh:
            continue
        # ‘배지 알약’ 모양 — 가로로 넓고(1.2~14배) 속이 촘촘히 찬 덩어리
        if bw < bh * 1.2 or bw > bh * 14:
            continue
        if n < bw * bh * 0.50:
            continue
        found[k] = True
        if found[1] and found[2] and found[3]:
            break
    out = []
    if found[1]:
        out.append("valuable")
    if found[3]:
        out.append("trophy")
    if found[2]:
        out.append("rare")
    return out


def prepare_ocr_images(clip_full: Image.Image):
    """OCR 워커에 보낼 이미지 목록 [(label, PIL.Image), ...].

    - color: 원본 색상 클립 (사방 여백)
    - white: 흰 바탕 + 검은 글씨 이진화 클립 (사방 여백)
    - name : 클립 위쪽 ~55%(어종 이름 줄)만 남긴 전용 이미지 (사방 32px+ 여백)
      → color/white 에서 어종을 확실히 못 읽었을 때만 호출한다(capture._run_ocr_job).
    """
    out = []
    try:
        out.append(("color", color_ocr_image(clip_full)))
    except Exception:
        pass
    try:
        out.append(("white", white_text_image(clip_full)))
    except Exception:
        pass
    try:
        out.append(("name", name_ocr_image(clip_full)))
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------
# 8) v1.4.0 🗺️ 로딩 화면 감지 (로딩 화면 수역 이름 → 수역 자동 전환)
# ---------------------------------------------------------------------------
# 2048×1152 RF4 로딩 화면 4장(모기 호수 · 엘크 호수 · 굽이치는 개울 · 세베르스키 도네츠 강) 실측:
#   · 위 어두운 띠   y 0.000~0.160  — 거의 순수 #191919 (RGB 25,25,25)
#   · 로딩 그림      y 0.161~0.838
#   · 아래 어두운 띠 y 0.839~1.000  — #191919, 가운데 진행 막대·안내문·오른쪽 RF4 로고
#   · 수역 이름(흰 글씨) 오른쪽 끝 x≈0.979, y 0.023~0.075 (글자 높이 ≈0.053H)
#   · 시계(10:35)     y 0.100~0.118 — 제목 상자(y<0.094) 밖이라 OCR 에 섞이지 않는다
# 아주 싼 픽셀 검사(어두운 띠 5칸 + 제목 영역 흰 글씨)만으로 로딩 화면을 가려낸 뒤,
# 로딩 화면일 때만 오른쪽 위 제목을 잘라 OCR 로 넘긴다.
LOADING_DARK_BLOCKS = (
    ("top-left",    (0.010, 0.015, 0.050, 0.130)),
    ("top-mid",     (0.200, 0.015, 0.300, 0.130)),
    # v1.4.8: 0.500~0.630 → 0.420~0.540 — LOADING_TITLE_REGION(x ≥ 0.55)과 겹치지 않게 옮겨
    # 긴 수역 이름(니즈냐야 퉁구스카 강 등)이 흰 글씨로 들어와도 어두운 띠 검사가 통과한다.
    ("top-right",   (0.420, 0.015, 0.540, 0.130)),
    ("bottom-left", (0.008, 0.900, 0.036, 0.985)),
    ("bottom-mid",  (0.050, 0.963, 0.580, 0.995)),
)
LOADING_TITLE_REGION = (0.55, 0.008, 0.985, 0.094)
# 캡처 루프가 350ms 마다 뜨는 두 띠 (위: 어두운 띠 + 제목 / 아래: 왼쪽·가운데 어두운 띠)
LOADING_TOP_BAND = (0.0, 0.0, 1.0, 0.14)
LOADING_BOTTOM_BAND = (0.004, 0.86, 0.60, 1.0)
# v1.4.8: 밤 조명 · 모니터 색 필터 · 약한 감마/밝기 보정(어두운 띠 #191919=25 가 대략 9~50 으로
# 옮겨져도 통과)을 허용. 실제 로딩 화면 4장 변환(감마 0.8~1.3 · 밝기 ±25% · 대비 0.7~1.2 · 색조)에서
# 통과, 게임·야간·대시보드·클립 등 비로딩 이미지 261장 + 합성 어두운 화면은 전부 거부로 확인.
LOADING_DARK_TOL = 12       # abs(R-G), abs(G-B) 허용 오차 (8 → 12)
LOADING_DARK_MIN = 8        # 어두운 회색 최소 밝기 (15 → 8)
LOADING_DARK_MAX = 55       # 어두운 회색 최대 밝기 (42 → 55, #191919=25)
LOADING_DARK_FRAC = 0.82    # 각 칸에서 어두운 회색 픽셀 비율 (0.90 → 0.82)
LOADING_TITLE_LUMA = 150    # 제목 흰 글씨 최소 밝기


def _region_px(region, W: int, H: int):
    x0 = clamp(int(math.floor(region[0] * W)), 0, max(0, W - 1))
    y0 = clamp(int(math.floor(region[1] * H)), 0, max(0, H - 1))
    x1 = clamp(int(math.ceil(region[2] * W)), x0 + 1, W)
    y1 = clamp(int(math.ceil(region[3] * H)), y0 + 1, H)
    return x0, y0, x1, y1


def loading_band_rects(W: int, H: int):
    """v1.4.0 캡처 루프가 350ms 마다 뜰 두 띠의 픽셀 사각형 ((sx,sy,sw,sh), (sx,sy,sw,sh))."""
    _, _, _, ty1 = _region_px(LOADING_TOP_BAND, W, H)
    top = (0, 0, max(1, W), max(1, ty1))
    bx0, by0, bx1, by1 = _region_px(LOADING_BOTTOM_BAND, W, H)
    bottom = (bx0, by0, max(1, bx1 - bx0), max(1, by1 - by0))
    return top, bottom


def _band_crop(bands, region, W: int, H: int):
    """띠 목록 [(img, ox, oy), ...] 중 region(정규화)을 온전히 담고 있는 이미지에서 잘라낸다."""
    x0, y0, x1, y1 = _region_px(region, W, H)
    for img, ox, oy in bands:
        if img is None:
            continue
        if x0 >= ox and y0 >= oy and x1 <= ox + img.width and y1 <= oy + img.height:
            return img.crop((x0 - ox, y0 - oy, x1 - ox, y1 - oy))
    return None


def _dark_block_ok(crop: Image.Image) -> bool:
    """작은 칸(8×8 평균)이 모두 #1a1a1a 근처의 어두운 무채색 회색인가."""
    if crop is None or crop.width < 2 or crop.height < 2:
        return False
    sm = crop.resize((8, 8), Image.BOX)
    data = sm.tobytes()
    on = 0
    for i in range(0, len(data), 3):
        r, g, b = data[i], data[i + 1], data[i + 2]
        if (
            abs(r - g) <= LOADING_DARK_TOL
            and abs(g - b) <= LOADING_DARK_TOL
            and LOADING_DARK_MIN <= (r + g + b) / 3.0 <= LOADING_DARK_MAX
        ):
            on += 1
    return on / 64.0 >= LOADING_DARK_FRAC


def _title_white_ok(crop: Image.Image, W: int, H: int, ox: int = 0, oy: int = 0) -> bool:
    """제목 영역에 밝은 흰 글씨가 수역 이름 크기로 들어 있는가 (시계·빈 띠 제외)."""
    if crop is None or crop.width < 8 or crop.height < 4:
        return False
    gray = crop.convert("L")
    mask = gray.point(lambda v: 255 if v >= LOADING_TITLE_LUMA else 0)
    bright = mask.histogram()[255]
    total = crop.width * crop.height
    frac = bright / float(total)
    if frac < 0.004 or frac > 0.30:
        return False
    bb = mask.getbbox()
    if not bb:
        return False
    bx0, by0, bx1, by1 = bb
    bw = bx1 - bx0
    bh = by1 - by0
    ax0 = ox + bx0
    ay0 = oy + by0
    ax1 = ox + bx1
    ay1 = oy + by1
    if bw < 0.05 * W or bw > 0.45 * W:
        return False
    if bh < 0.022 * H or bh > 0.090 * H:
        return False
    # 제목은 오른쪽 정렬 — 오른쪽 끝이 화면 오른쪽(≈0.98) 가까이에 있고 위쪽 띠 안에 있어야 한다
    if ax1 < 0.80 * W or ax1 > W:
        return False
    if ay0 < 0.006 * H or ay1 > 0.097 * H:
        return False
    return True


def loading_precheck(top_img, bottom_img, W: int, H: int,
                     top_ox: int = 0, top_oy: int = 0, bot_ox: int = 0, bot_oy: int = 0) -> bool:
    """v1.4.0 로딩 화면 초저비용 사전 검사 (<0.5ms 처리 · 캡처 루프에서 500ms 마다).

    top_img / bottom_img 는 각각 화면의 (top_ox,top_oy) · (bot_ox,bot_oy) 에서 뜬 띠 이미지다.
    전체 화면 한 장을 넣고 싶으면 top_img=bottom_img=화면, 좌표 0,0 으로 부르면 된다.
    """
    if not W or not H or W < 320 or H < 180 or (W / float(H)) < 1.3:
        return False  # RF4 는 가로 화면 — 세로 휴대폰 사진·카드 이미지 제외
    bands = ((top_img, int(top_ox), int(top_oy)), (bottom_img, int(bot_ox), int(bot_oy)))
    for _, box in LOADING_DARK_BLOCKS:
        if not _dark_block_ok(_band_crop(bands, box, W, H)):
            return False
    tx0, ty0, _, _ = _region_px(LOADING_TITLE_REGION, W, H)
    title = _band_crop(bands, LOADING_TITLE_REGION, W, H)
    return _title_white_ok(title, W, H, tx0, ty0)


def detect_loading_screen(frame) -> bool:
    """전체 화면(프레임 또는 PIL 이미지)이 RF4 로딩 화면인지 아주 싼 픽셀 검사로 판정 (v1.4.0)."""
    if isinstance(frame, Frame):
        return loading_precheck(frame.img, frame.img, frame.W, frame.H, frame.ox, frame.oy, frame.ox, frame.oy)
    img = frame if isinstance(frame, Image.Image) else Image.open(frame)
    if img.mode != "RGB":
        img = img.convert("RGB")
    return loading_precheck(img, img, img.width, img.height, 0, 0, 0, 0)


def _loading_title_crop(frame):
    if isinstance(frame, Frame):
        x0, y0, x1, y1 = _region_px(LOADING_TITLE_REGION, frame.W, frame.H)
        return frame.crop(x0, y0, x1, y1)
    img = frame if isinstance(frame, Image.Image) else Image.open(frame)
    if img.mode != "RGB":
        img = img.convert("RGB")
    x0, y0, x1, y1 = _region_px(LOADING_TITLE_REGION, img.width, img.height)
    return img.crop((x0, y0, x1, y1))


def loading_title_signature(frame):
    """로딩 화면 제목 글자 모양 서명(bytes) — 같은 로딩 화면을 반복 OCR 하지 않게 하는 디바운스용."""
    try:
        crop = _loading_title_crop(frame)
    except Exception:
        return None
    if crop is None or crop.width < 8 or crop.height < 4:
        return None
    mask = crop.convert("L").point(lambda v: 255 if v >= LOADING_TITLE_LUMA else 0)
    bb = mask.getbbox()
    if not bb:
        return None
    m = mask.crop(bb)
    sig = m.resize((96, 20), Image.BOX).tobytes()
    ratio = int(round(96.0 * m.height / float(max(1, m.width))))
    return sig + bytes([clamp(ratio, 0, 255)])


def crop_loading_title(frame, target_h: int = 180):
    """로딩 화면 오른쪽 위 흰 제목(수역 이름)만 꼭 맞게 잘라 OCR용 흑백 이미지로 (v1.4.0).

    흰 글씨(밝고 무채색)만 검은 글씨로 남기고 #191919 띠는 흰 바탕으로 지운 뒤,
    글씨 둘레에 여백(높이의 ~35%, 최소 32px)을 둔 흰 바탕 + 검은 글씨 이미지를 돌려준다.
    긴 이름(세베르스키 도네츠 강)도 잘리지 않도록 글씨 영역 전체의 좌우 경계를 쓴다.
    제목 글씨가 없으면 None.
    """
    try:
        crop = _loading_title_crop(frame)
    except Exception:
        return None
    if crop is None or crop.width < 8 or crop.height < 4:
        return None
    rgb = crop.convert("RGB")
    r, g, b = rgb.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    sat = ImageChops.subtract(mx, mn)
    gray = rgb.convert("L")
    m_bright = gray.point(lambda v: 255 if v >= LOADING_TITLE_LUMA else 0)
    m_neutral = sat.point(lambda v: 255 if v <= 60 else 0)
    mask = ImageChops.darker(m_bright, m_neutral)
    bb = mask.getbbox()
    if not bb:
        return None
    bx0, by0, bx1, by1 = bb
    pad = max(4, round((by1 - by0) * 0.35))
    cx0 = max(0, bx0 - pad)
    cy0 = max(0, by0 - pad)
    cx1 = min(crop.width, bx1 + pad)
    cy1 = min(crop.height, by1 + pad)
    sub = mask.crop((cx0, cy0, cx1, cy1))
    bw = sub.point(lambda v: 0 if v > 0 else 255)   # 검은 글씨 · 흰 바탕
    bw = bw.filter(ImageFilter.MedianFilter(3))
    scale = target_h / float(max(1, bw.height))
    scale = min(4.0, max(1.0, scale))
    nw = max(16, int(round(bw.width * scale)))
    nh = max(12, int(round(bw.height * scale)))
    if nw > 2200:
        f = 2200.0 / nw
        nw, nh = 2200, max(12, int(round(nh * f)))
    big = bw.resize((nw, nh), Image.LANCZOS)
    pad2 = OCR_PAD
    canvas = Image.new("L", (nw + pad2 * 2, nh + pad2 * 2), 255)
    canvas.paste(big, (pad2, pad2))
    return canvas.convert("RGB")

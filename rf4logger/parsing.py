# -*- coding: utf-8 -*-
"""OCR 텍스트 → 어종 이름 · 무게(g) · 길이(cm) 파서.

원본 웹앱(v1.4.0)의 parseCatchText / parseWeightG / parseLengthCm / extractFishName /
recoverWeight / snapSpecies 를 파이썬으로 그대로 옮긴 것입니다.
"""
from __future__ import annotations

import re

from . import species as _species

NAME_STOP = re.compile(
    r"^(?:weight|length|keep|release|take|back|trophy|record|new|personalbest|kg|cm|g|"
    r"무게|길이|보관|풀어|풀어주기|놓아|놓아주기|살림망|확인|취소|신기록|트로피|슈퍼트로피|슈퍼|최고기록|기록|"
    r"레어|레어트로피|희귀|희귀어종)$",
    re.I,
)

# 조과 등급 배지 — 정규 토큰 이름과 우선순위(표시 순서)
GRADE_ORDER = ["valuable", "trophy", "super_trophy", "rare"]
GRADE_LABELS = {"valuable": "가치있음", "trophy": "트로피", "super_trophy": "슈퍼트로피", "rare": "희귀"}


def grade_label(grade):
    """정규 등급 문자열 → 사람이 읽는 한국어 라벨 (예: 'valuable,rare' → '가치있음·희귀')."""
    toks = normalize_grade(grade).split(",") if grade else []
    return "·".join(GRADE_LABELS.get(t, t) for t in toks if t)
_GRADE_RARE_TROPHY = re.compile(r"(?:레어|희귀|rare)\s*[-_]?\s*(?:트로피|trophy)", re.I)
_GRADE_SUPER = re.compile(r"슈퍼\s*트로피|super\s*-?\s*trophy", re.I)
_GRADE_TROPHY = re.compile(r"트로피|trophy", re.I)
_GRADE_RARE = re.compile(r"희귀\s*어종|희귀어종|희귀|레어\s*트로피|레어트로피|레어|\brare\b", re.I)
_GRADE_VALUABLE = re.compile(r"가치\s*[있잇]음|가치있음|\bvaluable\b", re.I)


def extract_grade(text):
    """OCR 텍스트에서 등급 배지 문구를 읽어 정규 토큰(',' 로 이은 문자열)으로 돌려준다.

    예: '가치 있음' → 'valuable' · '슈퍼 트로피' → 'super_trophy' ·
        '가치 있음 + 희귀 어종' → 'valuable,rare'
        '레어 트로피' · '레어트로피' · 'rare trophy' → 'rare' (v1.5.7 파란 알약 — '트로피'로 이중 인식하지 않는다)
    '슈퍼 트로피' · '레어 트로피'는 먼저 지워서 '트로피'로 이중 인식하지 않게 한다.
    """
    t = str(text or "")
    found = set()
    if _GRADE_RARE_TROPHY.search(t):
        found.add("rare")
        t = _GRADE_RARE_TROPHY.sub(" ", t)
    if _GRADE_SUPER.search(t):
        found.add("super_trophy")
        t = _GRADE_SUPER.sub(" ", t)
    if _GRADE_TROPHY.search(t):
        found.add("trophy")
    if _GRADE_RARE.search(t):
        found.add("rare")
    if _GRADE_VALUABLE.search(t):
        found.add("valuable")
    return ",".join(g for g in GRADE_ORDER if g in found)


def normalize_grade(grade):
    """'valuable,rare' · ['rare','valuable'] → GRADE_ORDER 순서의 정규 문자열."""
    if not grade:
        return ""
    if isinstance(grade, (list, tuple, set)):
        raw = [str(t) for t in grade]
    else:
        raw = re.split(r"[,\s|/]+", str(grade))
    toks = {t.strip().lower().replace("-", "_") for t in raw if t and t.strip()}
    return ",".join(g for g in GRADE_ORDER if g in toks)


def _num(v):
    if v is None or v == "":
        return None
    try:
        n = float(str(v).strip().replace(",", "."))
    except ValueError:
        return None
    return n if n == n and n not in (float("inf"), float("-inf")) else None


def parse_weight_g(text):
    t = re.sub(r"\bk9\b", "kg", str(text or ""), flags=re.I).replace("，", " ")
    # 공백으로 자리 구분된 그램: "1 234 g", "1 234,5 g"
    m = re.search(r"(?<!\d)(\d{1,3}(?:[ \u00a0]\d{3})+)(?:[.,](\d+))?\s*(?:g|г|q)(?![a-zа-я])", t, re.I)
    if m:
        v = _num(re.sub(r"[ \u00a0]", "", m.group(1)) + ("." + m.group(2) if m.group(2) else ""))
        if v is not None and 0 < v < 500000:
            return round(v)
    m = re.search(r"(\d{1,4}(?:[.,]\d{1,3})?)\s*(?:kg|кг)\b", t, re.I)
    if m:
        v = _num(m.group(1))
        if v is not None and 0 < v < 1000:
            return round(v * 1000)
    m = re.search(r"(?<![kкa-zа-я])(\d{1,6}(?:[.,]\d+)?)\s*(?:g|г|q)(?![a-zа-я])", t, re.I)
    if m:
        raw = m.group(1)
        # "1,234 g" 처럼 쉼표 뒤가 세 자리면 천 단위 구분으로 본다
        if re.fullmatch(r"\d{1,3},\d{3}", raw):
            raw = raw.replace(",", "")
        v = _num(raw)
        if v is not None and 0 < v < 500000:
            return round(v)
    return None


def parse_length_cm(text):
    s = str(text or "")
    m = re.search(r"(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:cm|см)\b", s, re.I)
    if m:
        v = _num(m.group(1))
        if v is not None and 0 < v < 500:
            return v
    # 1 m 가 넘는 큰 물고기는 길이가 미터 단위로 표시된다 (예: "1.13 m" → 113 cm).
    # 단위가 m/s(속도) 이거나 물고기 길이로 말이 안 되는 값(0.3 m 미만, 6 m 초과)은 거른다.
    for mm in re.finditer(r"(?<![\d.,])(\d{1,2}(?:[.,]\d{1,3})?)\s*(?:m|м)\b(?!\s*/)", s, re.I):
        v = _num(mm.group(1))
        if v is not None and 0.3 <= v <= 6.0:
            return round(v * 100.0, 1)
    return None


_STRIP_EDGE = re.compile(r"^[\s•·*\-•_~`'\"“”‘’\[\](){}<>]+|[\s•·*\-•_~`'\"“”‘’\[\](){}<>]+$")
_MEASURE_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:kg|кг|g|г|cm|см|m|м)\b(?!\s*/)", re.I)
# 조과 창의 색깔 배지·라벨 문구 — 어종 이름이 아니다
_BADGE_RE = re.compile(
    r"(가치\s*[있잇]음|가치있음|매우\s*희귀\s*어종|희귀\s*어종|희귀어종|희귀|레어\s*트로피|레어트로피|레어|"
    r"신기록|새\s*기록|슈퍼\s*트로피|슈퍼트로피|트로피|최고\s*기록|"
    r"super\s*trophy|rare\s*trophy|personal\s*best|new\s*record|trophy|record|보관하기|풀어주기|보관|풀어)",
    re.I,
)


def fish_name_candidates(text):
    """OCR 텍스트의 줄들에서 어종 이름 후보를 뽑는다 (측정값·배지 문구 제거)."""
    lines = [re.sub(r"[|│]", " ", l).strip() for l in re.split(r"\n+", str(text or ""))]
    lines = [l for l in lines if l]
    cands = []
    for idx, raw in enumerate(lines):
        line = _STRIP_EDGE.sub("", raw).strip()
        if not line:
            continue
        line = _MEASURE_RE.sub(" ", line)
        line = _BADGE_RE.sub(" ", line)
        line = _STRIP_EDGE.sub("", line)
        line = re.sub(r"\s{2,}", " ", line).strip()
        if not line:
            continue
        letters = len(re.findall(r"[가-힣a-zA-Zа-яА-Я]", line))
        digits = len(re.findall(r"\d", line))
        if letters < 2 or digits > letters:
            continue
        norm = re.sub(r"[^0-9a-z가-힣а-я]+", "", line.lower())
        if not norm or NAME_STOP.match(norm):
            continue
        if re.match(r"^(?:weight|length|무게|길이)", norm, re.I):
            continue
        words = [w for w in re.split(r"[^0-9a-z가-힣а-я]+", line.lower()) if w]
        if words and all(NAME_STOP.match(w) for w in words):
            continue
        cands.append({"line": re.sub(r"\s+", " ", line)[:60], "letters": letters, "idx": idx})
    return cands


def extract_fish_name(text):
    """어종 이름 후보 중 사전(252종)에 맞는 것을 우선, 없으면 글자가 가장 많은 줄."""
    cands = fish_name_candidates(text)
    if not cands:
        return None
    best = None
    best_key = None
    for c in cands:
        sn = _species.snap_species(c["line"])
        key = (1 if sn["matched"] else 0, sn["score"] if sn["matched"] else 0.0, c["letters"], -c["idx"])
        if best_key is None or key > best_key:
            best_key = key
            best = c
    return best["line"] if best else None


def recover_weight(text, length_cm):
    s = re.sub(r"\bk9\b", "kg", str(text or ""), flags=re.I).replace(",", ".")

    def ok(w):
        return length_cm is not None and length_cm > 0 and 0.0008 <= w / (length_cm ** 3) <= 0.09

    km = re.search(r"(?<![\d.,])(\d{3,6})\s*(?:kg|кг)\b", s, re.I)
    if km:
        g = float(km.group(1))
        if ok(g):
            return int(g)
    if length_cm is None:
        return None
    m_cm = re.search(r"(?:cm|см)\b", s, re.I)
    if m_cm:
        head = s[: m_cm.start()]
    else:
        m_m = re.search(r"(?<![\d.,])\d{1,2}(?:[.,]\d{1,3})?\s*(?:m|м)\b(?!\s*/)", s, re.I)
        head = s[: m_m.start()] if m_m else s
    toks = re.findall(r"(?<![\d.,])\d{2,7}(?![\d.,])", head)
    for tok in toks:
        # 끝의 ‘9’가 ‘g’를 잘못 읽은 것일 수 있으니 먼저 의심한다 (1599 → 159).
        # 단, 3자리 토큰(예: 159)은 그 자체로 온전한 그램 값일 수 있으므로 원래 값 먼저 시도한다.
        if tok.endswith("9") and len(tok) >= 4:
            cands = [int(tok[:-1]), int(tok)]
        elif tok.endswith("9"):
            cands = [int(tok), int(tok[:-1])]
        else:
            cands = [int(tok)]
        for cw in cands:
            if cw > 0 and cw != int(length_cm) and ok(cw):
                return cw
    return None


def parse_coord(text):
    """HUD OCR 텍스트에서 RF4 【X:Y】 좌표를 읽는다 (v1.4.0 parseCoord 와 같은 규칙).

    예: '116:163', '75 : 86', '116；163', 'X 75 Y 86' → {'x': 116, 'y': 163}
    숫자 범위가 상식 밖(±5000 초과)이면 None.
    """
    t = str(text or "")
    m = re.search(r"(-?\d{1,4})\s*[:;；：|｜]\s*(-?\d{1,4})\b", t)
    if not m:
        m = re.search(r"\bX\s*[:=]?\s*(-?\d{1,4})[^\d-]+Y\s*[:=]?\s*(-?\d{1,4})\b", t, re.I)
    if not m:
        return None
    try:
        x = int(m.group(1))
        y = int(m.group(2))
    except (TypeError, ValueError):
        return None
    if abs(x) > 5000 or abs(y) > 5000:
        return None
    return {"x": x, "y": y}


def fmt_coord_num(n):
    if n is None:
        return ""
    try:
        v = float(n)
    except (TypeError, ValueError):
        return ""
    if v == int(v):
        return str(int(v))
    return str(round(v, 2))


def coord_text(x, y):
    if x is None or y is None:
        return ""
    return f"{fmt_coord_num(x)}:{fmt_coord_num(y)}"


def parse_catch_text(text):
    t = re.sub(r"\bk9\b", "kg", str(text or ""), flags=re.I)
    length_cm = parse_length_cm(t)
    weight_g = parse_weight_g(t)
    # 단위(kg/g)를 놓쳐 읽었을 때: 소수 둘~셋째 자리 수는 무게(kg)일 확률이 높다
    if weight_g is None:
        t2 = re.sub(r"\b\d{1,2}\s*[:.]\s*\d{2}\b", " ", t)
        # 길이 값("89 cm" · "1.13 m")을 무게(kg)로 잘못 읽지 않게 먼저 지운다
        t2 = _MEASURE_RE.sub(" ", t2)
        m = re.search(r"(?<![\d.,])(\d{1,2}[.,]\d{2,3})(?![\d.,])", t2)
        if m and "°" not in t2:
            kg = _num(m.group(1))
            if kg is not None and 0.05 <= kg < 200:
                g = round(kg * 1000)
                L = length_cm ** 3 if length_cm is not None else None
                ok_l = L is None or (0.0008 <= g / L <= 0.09)
                if ok_l:
                    weight_g = g
    if weight_g is None:
        weight_g = recover_weight(t, length_cm)
    raw_name = extract_fish_name(t)
    sn = _species.snap_species(raw_name) if raw_name else {
        "name": raw_name, "raw": raw_name, "matched": False, "exact": False, "score": 0.0, "changed": False}
    return {
        "name": sn["name"] or "",
        "rawName": raw_name or "",
        "snapped": bool(sn["matched"] and sn["changed"]),
        "matched": bool(sn["matched"]),
        "exact": bool(sn["exact"]),
        "matchScore": sn["score"] or None,
        "weightG": weight_g,
        "lengthCm": length_cm,
        "grade": extract_grade(t),
    }


def catch_parsed_score(p):
    if not p:
        return -1
    s = 0
    if p.get("name") and is_plausible_fish_name(p.get("name")):
        s += 2
    if p.get("matched"):
        s += 2
    if p.get("exact"):
        s += 1
    if p.get("weightG") is not None:
        s += 3
    if p.get("lengthCm") is not None:
        s += 1
    return s


def species_confident(p):
    if not p or not p.get("name"):
        return False
    return bool(p.get("exact") or p.get("matched") or (p.get("matchScore") is not None and p.get("matchScore") >= 0.9))


_BAD_NAME_CHARS = re.compile(r"[\[\]{}<>|\\/&=$@#%^*_~`\"“”‘’]")
_BAD_HANGUL_NAME = re.compile(r"[^0-9a-zA-Z가-힣ㄱ-ㅎㅏ-ㅣ\s().'\-·]")


def is_plausible_fish_name(name):
    s = str(name or "").strip()
    if not s or len(s) > 40:
        return False
    if _BAD_NAME_CHARS.search(s):
        return False
    hangul = len(re.findall(r"[가-힣]", s))
    if hangul >= 1:
        bad = len(_BAD_HANGUL_NAME.findall(s))
        return bad <= 1
    latin = len(re.findall(r"[A-Za-z]", s))
    return latin >= 3 and re.fullmatch(r"[A-Za-z][A-Za-z .'\-]*", s) is not None


def catch_saveable(parsed, popup=False, chips=0):
    """자동 저장(어종·무게·길이 기록) 조건 — 웹앱 v1.4.0 과 동일."""
    if not parsed or not parsed.get("name"):
        return False
    if not is_plausible_fish_name(parsed.get("name")):
        return False
    if species_confident(parsed):
        if parsed.get("weightG") is not None and parsed["weightG"] > 0:
            return True
        return bool(popup or chips > 0 or parsed.get("exact"))
    if re.search(r"[가-힣]", parsed.get("name", "")):
        return False
    return parsed.get("weightG") is not None and parsed["weightG"] > 0


def pick_best_parse(parses):
    """여러 OCR 패스 결과 중 가장 그럴듯한 파싱을 고른다. parses: [(label, text), ...]"""
    best = None
    best_score = -1
    best_text = ""
    for label, text in parses:
        if not text or not str(text).strip():
            continue
        p = parse_catch_text(text)
        s = catch_parsed_score(p)
        if s > best_score:
            best, best_score, best_text = p, s, str(text).strip()
    if best is None:
        return None, "", -1
    return best, best_text, best_score


def merge_parses(parses):
    """여러 OCR 패스의 파싱을 합쳐 최적의 기록을 만든다.

    어종 이름은 어종 확신도가 가장 높은 패스(사전 정확일치 > 사전 보정 > 그럴듯한
    이름)에서, 무게·길이는 그 값이 잡힌 패스에서 가져온다. 예: 전체 클립 패스가
    무게·길이 숫자만 읽고 이름 줄을 건너뛰었을 때, 이름 전용 패스가 읽은 어종 이름을
    합쳐 하나의 완성된 기록으로 만든다.
    반환: (merged, best_text, score)
    """
    if not parses:
        return None, "", -1
    parsed = []
    for label, text in parses:
        if not text or not str(text).strip():
            continue
        p = parse_catch_text(text)
        parsed.append((p, catch_parsed_score(p), str(text).strip()))
    if not parsed:
        return None, "", -1

    def name_key(p):
        nm = p.get("name") or ""
        return (
            1 if p.get("exact") else 0,
            1 if p.get("matched") else 0,
            1 if (nm and is_plausible_fish_name(nm)) else 0,
            float(p.get("matchScore") or 0.0),
        )

    best_p, best_s, best_t = max(parsed, key=lambda t: t[1])
    # 이름은 확신도가 가장 높은 패스를 쓴다. 동점이면 뒤에 온 패스(전용 name 패스)를 우선
    name_p = parsed[0][0]
    name_k = name_key(name_p)
    for idx, (p, s, t) in enumerate(parsed[1:], start=1):
        k = name_key(p)
        if k >= name_k:
            name_p, name_k = p, k
    merged = dict(best_p)
    if name_p.get("name") and name_k > name_key(best_p):
        for k in ("name", "rawName", "snapped", "matched", "exact", "matchScore"):
            merged[k] = name_p.get(k)
    by_score = sorted(parsed, key=lambda t: -t[1])
    for k in ("weightG", "lengthCm"):
        if merged.get(k) is None:
            for p, s, t in by_score:
                if p.get(k) is not None:
                    merged[k] = p[k]
                    break
    # 등급 배지는 여러 패스에 나뉘어 읽힐 수 있으니 모두 합친다 (예: color 패스 '가치 있음' + name 패스 '희귀 어종')
    grade_toks = set()
    for p, s, t in parsed:
        g = p.get("grade") or ""
        if g:
            grade_toks.update(x for x in g.split(",") if x)
    merged["grade"] = ",".join(g for g in GRADE_ORDER if g in grade_toks)
    return merged, best_t, catch_parsed_score(merged)

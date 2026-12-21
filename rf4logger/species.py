# -*- coding: utf-8 -*-
"""
RF4 조과 기록기 PC판 — 한국어 어종 사전 (252종) + 한글 음절 가중 유사도 매칭.

· 목록 출처: kr.rf4-stat.com 의 ‘Directories trophy weight’(한국어판) 어종 목록
  (2026-12-20 조회, 252종). 게임의 한국어 어종 표기와 맞추고, OCR 오탈자를
  정확한 어종 이름으로 '보정(snap)'하는 데 씁니다. (kr.rf4-stat.com 과 제휴 관계는 없습니다.)
· 원본 웹앱(species-ko.js)의 norm / syllSim / match / suggest 알고리즘을 그대로 옮겼습니다.
· 게임 업데이트로 새 어종이 생기면 SPECIES_LIST 끝에 이름을 추가하세요.
"""
from __future__ import annotations

SPECIES_LIST = [
    "C2 슈퍼프릭", "가시 스케이트", "갈색 송어", "강 홍합", "개구리", "거울 잉어",
    "거울 잉어 - 레드 스타바스", "거울 잉어 - 알비노", "거울 잉어 - 유령", "검은 갈치", "검은 잉어", "곤들매기",
    "골든 텐치", "곱사 연어", "곱상어", "굴", "그린랜드 상어", "금눈돔",
    "기자드 샤드", "긴귀 미두갈치", "긴코 서커", "나비 공작 배스", "나즈", "남방 대구",
    "넓적머리 메기", "넙치", "네이바", "넬마", "녹리 (Midorigoi)", "다묵장어",
    "대두어", "대서양 고등어", "대서양 꽁치", "대서양 넙치", "대서양 대구", "대서양 볼락",
    "대서양 연어", "대서양 울프피쉬", "대서양 청어", "대서양 초롱아귀", "도네츠 러프", "돌리 바던 송어",
    "돌묵상어", "동부 시베리아 사루기", "동부 시베리아 철갑상어", "드라이아긴 곤들매기", "딩스 거울 잉어", "딩스 선형 잉어",
    "딩스 향어", "띠볼락", "라도가 연어", "라도가 철갑상어", "라도가 화이트피쉬", "러드",
    "러시안 철갑상어", "러프", "러프헤드 비늘치", "럼프피쉬", "레드 킹 크랩", "레바니도프 곤들매기",
    "로치", "루도가 화이트피쉬", "리푸스", "메기", "모샘치", "모캐",
    "몽골리안 레드핀", "무지개 송어", "묵순", "뭉툭코 열목어", "미거르", "미꾸리",
    "미두갈치", "민대구", "민물 가재", "민물돔", "바벨", "바스타드 철갑상어",
    "바이칼 오물", "발람 화이트피쉬", "발렉", "발트 철갑상어", "백련어", "버팔로",
    "벨로리빗사", "별 철갑상어", "볼가 잰더", "볼호프 화이트피쉬", "부오크사 화이트피쉬", "북극 곤들매기",
    "북극 사루기", "북극 스케이트", "북극 오물", "북대서양 대구", "북방 울프피쉬", "붉은 곤들매기",
    "붉은개복치", "붉은귀 선피쉬", "붕어", "붕장어", "브라운 크랩", "브라즈니코프 청어",
    "브림", "블랙 루프", "블랙 버팔로", "블랙 스파인드 청어", "블랙 크래피", "블랙 화이트피쉬",
    "블루 링", "블루 브림", "블루길", "비늘 잉어", "비늘 잉어 - 레드 스타바스", "비늘 잉어 - 알비노",
    "비늘 잉어 - 유령", "비악상어", "빔바", "빙어", "뾰족코 열목어", "사루기",
    "사백 (Yotsushiro)", "산천어", "선형 잉어", "선형 잉어 - 알비노", "선형 잉어 - 유령", "세반 송어",
    "셰마야", "스몰 서던 큰가시고기", "스비르 화이트피쉬", "스텔렛 철갑상어", "스톤 배스", "시마연어",
    "시베리아 돌 미꾸리", "시베리아 둑중개", "시베리아 로치", "시베리아 모샘치", "시베리아 스텔렛 철갑상어", "시베리아 칠성장어",
    "시베리아 황어", "시베리아 흰송어", "시셀", "아귀", "아메리칸 가자미", "아무르 메기",
    "아스프", "아시안 빙어", "아이슬란드 가리비", "알비노 메기", "알비노 바벨", "알비노 초어",
    "앨리게이터 가아", "야생 잉어", "얼룩 메기", "얼룩홍합", "에스마르크 미두갈치", "오색 (Goshiki)",
    "오스트로그 화이트피쉬", "왕연어", "왜몰개", "우구이", "우크라이나 칠성장어", "워모스",
    "월아이", "유러피안 가자미", "유러피안 대구", "유러피안 오징어", "유러피안 키메라", "유러피안 헤이크",
    "은연어", "이데", "이스턴 브림", "작은입 배스", "장어", "잰더",
    "적사 (Hi Utsuri)", "점박이 가아", "점박이 배스", "점박이 울프피쉬", "정어리", "주둥가자미",
    "주름상어", "줄무늬 배스", "지벨 잉어", "짧은 머리 바벨", "짧은뿔 둑중개", "차이니즈 슬리퍼",
    "참다랑어", "처브", "천황 (Asagi)", "청가시고기", "초어", "치르",
    "카라세 잉어", "카스피해 갈색 송어", "카스피해 로치", "카스피해 벨루가", "카스피해 칠성장어", "카스피해 쿠툼",
    "칼루가", "캄차카 무지개 송어", "커스크", "케슬러의 청어", "쿠오리 곤들매기", "쿠오리 화이트피쉬",
    "크볼스도르프스키 텐치", "큰가시고기", "큰붉은 볼락", "큰입 배스", "클루포넬라", "타란",
    "타이멘", "태평양 칠성장어", "터봇", "텐치", "투군", "파이크",
    "퍼치", "펌프킨시드 선피쉬", "페르시안 철갑상어", "펠레드", "폰틱 샤드", "프레임 사이드 잉어",
    "프레임 사이드 잉어 - 알비노", "프레임 사이드 잉어 - 유령", "피라미", "하이브리드 줄무늬 배스", "해덕", "향어",
    "향어 - 알비노", "향어 - 유령", "험프백 화이트피쉬", "호수 송어", "호수 피라미", "홍백 (Kohaku)",
    "홍송어", "홍연어", "홍합", "화이트 링", "화이트 배스", "화이트 브림",
    "화이트 아이 브림", "화이트 크래피", "황금 (Ogon)", "황새치", "황어", "회색 곤들매기",
    "흑해 벨루가", "흑해 셰마야", "흑해 송어", "흑해 쿠툼", "흰송어", "흰연어",
]

# ---------- 문자열 정규화 ----------
import re

_NORM_RE = re.compile(r"[^0-9a-z가-힣]+")
_PAREN_RE = re.compile(r"\s*\([^)]*\)\s*")


def norm(s) -> str:
    return _NORM_RE.sub("", str(s if s is not None else "").lower())


def base_name(n) -> str:
    s = _PAREN_RE.sub(" ", str(n))
    return re.sub(r"\s+", " ", s).strip()


def _split_syllable(ch):
    code = ord(ch)
    if code < 0xAC00 or code > 0xD7A3:
        return None
    c = code - 0xAC00
    return (c // 588, (c % 588) // 28, c % 28)  # 초성·중성·종성


_JUNG_H = "ㅗㅛㅜㅠ"
_JUNG_V = "ㅏㅑㅓㅕㅐㅔㅒㅖㅣ"
_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JONG = ["", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ", "ㄻ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅀ", "ㅁ", "ㅂ", "ㅄ", "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"]
_JONG_GROUPS = ["ㄱㄲㅋ", "ㄷㄸㅌ", "ㅂㅃㅍ", "ㅅㅆㅈㅉㅊ", "ㅇㅎ"]


def _jamo_cost(a: int, b: int, kind: str) -> float:
    if a == b:
        return 0.0
    if kind == "jung":
        ca = chr(0x314F + a)
        cb = chr(0x314F + b)
        if ca in _JUNG_H and cb in _JUNG_H:
            return 0.3
        if ca in _JUNG_V and cb in _JUNG_V:
            return 0.38
        return 0.9
    if kind == "cho":
        sa, sb = _CHO[a] if 0 <= a < len(_CHO) else "", _CHO[b] if 0 <= b < len(_CHO) else ""
    else:
        sa = _JONG[a] if 0 <= a < len(_JONG) else ""
        sb = _JONG[b] if 0 <= b < len(_JONG) else ""
    if sa == sb:
        return 0.0
    if not sa or not sb:
        return 0.75
    for g in _JONG_GROUPS:
        if sa in g and sb in g:
            return 0.4
    return 1.0


def _syll_cost(a: str, b: str) -> float:
    if a == b:
        return 0.0
    A = _split_syllable(a)
    B = _split_syllable(b)
    if not A or not B:
        return 1.0
    return (_jamo_cost(A[0], B[0], "cho") + _jamo_cost(A[1], B[1], "jung") + _jamo_cost(A[2], B[2], "jong")) / 3.0


def syll_sim(a: str, b: str) -> float:
    """한글 음절 단위 가중 레벤슈타인 유사도 (0~1)."""
    A, B = list(a), list(b)
    m, n = len(A), len(B)
    if not m or not n:
        return 0.0
    prev = list(range(n + 1))
    cur = [0] * (n + 1)
    for i in range(1, m + 1):
        cur[0] = i
        for j in range(1, n + 1):
            dele = prev[j] + 1
            ins = cur[j - 1] + 1
            sub = prev[j - 1] + _syll_cost(A[i - 1], B[j - 1])
            cur[j] = min(dele, ins, sub)
        prev, cur = cur, prev
    return max(0.0, 1.0 - prev[n] / max(m, n))


# ---------- 색인 ----------
INDEX = []
for _name in SPECIES_LIST:
    _keys = [norm(_name)]
    _base = norm(base_name(_name))
    if _base and _base not in _keys:
        _keys.append(_base)
    INDEX.append({"name": _name, "keys": _keys, "len": len(_keys[0])})

EXACT = {}
for _e in INDEX:
    for _k in _e["keys"]:
        EXACT.setdefault(_k, _e["name"])

_HANGUL_RE = re.compile(r"[가-힣]")

# ---------- v1.3.9 ✏️ 오인식 자동 학습 별칭 (data/aliases.json → Store 가 불러와 등록) ----------
# 사용자가 조과의 어종을 직접 고치면 OCR 원문(예: “가스피해 갈색 송어”) → 고친 어종
# (“카스피해 갈색 송어”)을 별칭으로 배운다. 다음부터 OCR 이 같은 원문을 읽으면
# 사전 유사도보다 먼저 이 별칭을 확인해 바로 고친 어종으로 보정한다.
import threading as _threading

_ALIAS_LOCK = _threading.RLock()
ALIASES = {}       # {norm(원문): 고친 어종 이름}
ALIASES_RAW = {}   # {norm(원문): 화면·파일에 쓰는 원문 그대로}

# 이 이름들은 ‘어종을 못 읽었다’는 뜻이라 절대 별칭으로 배우지 않는다
PLACEHOLDER_NAMES = ("미상", "어종미인식", "인식실패", "인식중", "알수없음", "unknown", "none", "-")
_PLACEHOLDER_NORMS = {norm(x) for x in PLACEHOLDER_NAMES}


def is_placeholder_name(name) -> bool:
    """‘미상’처럼 어종을 읽지 못했음을 뜻하는 자리표시자 이름인지."""
    q = norm(name)
    return (not q) or q in _PLACEHOLDER_NORMS


def is_learnable_alias(raw, corrected) -> bool:
    """OCR 원문 raw → 사용자가 고친 어종 corrected 를 자동 학습 별칭으로 배울 수 있는지.

    · 둘 다 비어 있지 않고, ‘미상’ 같은 자리표시자가 아니며, 서로 다른 이름이어야 한다.
    · OCR 원문이 이미 사전의 정확한 어종명이면(정확히 읽은 이름) 학습하지 않는다 —
      다른 어종까지 잘못 덮어쓰지 않기 위해서다.
    """
    r = str(raw if raw is not None else "").strip()
    c = str(corrected if corrected is not None else "").strip()
    if not r or not c:
        return False
    rq, cq = norm(r), norm(c)
    if not rq or not cq or rq == cq:
        return False
    if is_placeholder_name(r) or is_placeholder_name(c):
        return False
    if rq in EXACT:
        return False
    return True


def set_aliases(mapping):
    """학습된 별칭 사전을 등록한다. mapping = {OCR 원문: 고친 어종}."""
    norm_map, raw_map = {}, {}
    if isinstance(mapping, dict):
        for k, v in mapping.items():
            if not isinstance(k, str) or not isinstance(v, str):
                continue
            if not is_learnable_alias(k, v):
                continue
            rq = norm(k)
            norm_map[rq] = str(v).strip()
            raw_map[rq] = str(k).strip()
    with _ALIAS_LOCK:
        ALIASES.clear()
        ALIASES.update(norm_map)
        ALIASES_RAW.clear()
        ALIASES_RAW.update(raw_map)
    return len(norm_map)


def get_aliases():
    """{OCR 원문: 고친 어종} 사본."""
    with _ALIAS_LOCK:
        return {ALIASES_RAW.get(k, k): v for k, v in ALIASES.items()}


def learn_alias(raw, corrected) -> bool:
    """학습된 별칭 하나를 메모리 사전에 추가한다 (파일 저장은 Store 가 한다)."""
    if not is_learnable_alias(raw, corrected):
        return False
    r = str(raw).strip()
    c = str(corrected).strip()
    rq = norm(r)
    with _ALIAS_LOCK:
        changed = ALIASES.get(rq) != c
        ALIASES[rq] = c
        ALIASES_RAW[rq] = r
    return changed


def lookup_alias(raw):
    """OCR 원문에 대해 학습된 별칭이 있으면 고친 어종 이름을 돌려준다."""
    q = norm(raw)
    if not q:
        return None
    with _ALIAS_LOCK:
        return ALIASES.get(q)


def _score_all(raw: str):
    q = norm(raw)
    if not q:
        return []
    out = []
    qlen = len(q)
    for e in INDEX:
        best = None
        for key in e["keys"]:
            if abs(len(key) - qlen) > 1:
                continue
            s = syll_sim(q, key)
            if best is None or s > best["score"]:
                best = {"name": e["name"], "key": key, "score": s}
        if best is not None:
            out.append(best)
    out.sort(key=lambda x: -x["score"])
    return out


def snap_species(raw):
    """OCR/입력 이름을 사전 어종에 맞춘다.

    반환: {name, raw, matched, exact, score, changed}
    """
    orig = str(raw if raw is not None else "").strip()
    q = norm(orig)
    if not q:
        return {"name": orig, "raw": orig, "matched": False, "exact": False, "score": 0.0, "changed": False}
    # v1.3.9 ✏️ 사용자가 직접 고쳐서 학습된 별칭을 사전보다 먼저 확인한다
    alias = lookup_alias(orig)
    if alias:
        return {"name": alias, "raw": orig, "matched": True, "exact": True, "score": 1.0,
                "changed": alias != orig, "alias": True}
    if q in EXACT:
        final = EXACT[q]
        return {"name": final, "raw": orig, "matched": True, "exact": True, "score": 1.0, "changed": final != orig}
    if not _HANGUL_RE.search(q):
        return {"name": orig, "raw": orig, "matched": False, "exact": False, "score": 0.0, "changed": False}
    scored = _score_all(orig)
    if not scored:
        return {"name": orig, "raw": orig, "matched": False, "exact": False, "score": 0.0, "changed": False}
    top = scored[0]
    second = None
    for s in scored[1:]:
        if s["name"] != top["name"]:
            second = s
            break
    qlen = len(q)
    threshold = 0.88 if qlen <= 2 else 0.84
    ambiguous = bool(second and (top["score"] - second["score"]) < 0.035)
    if top["score"] >= threshold and not ambiguous:
        return {"name": top["name"], "raw": orig, "matched": True, "exact": False, "score": top["score"], "changed": top["name"] != orig}
    return {"name": orig, "raw": orig, "matched": False, "exact": False, "score": top["score"], "changed": False}


match = snap_species


def suggest(raw, limit: int = 5):
    orig = str(raw if raw is not None else "").strip()
    q = norm(orig)
    if not q or q in EXACT:
        return []
    scored = _score_all(orig)
    out, seen = [], set()
    for e in INDEX:
        if len(out) >= limit:
            break
        for k in e["keys"]:
            if q in k and e["name"] not in seen:
                seen.add(e["name"])
                out.append({"name": e["name"], "score": 0.99, "reason": "contains"})
                break
    for c in scored:
        if len(out) >= limit:
            break
        if c["score"] < 0.55 or c["name"] in seen:
            continue
        seen.add(c["name"])
        out.append({"name": c["name"], "score": c["score"], "reason": "fuzzy"})
    return out[:limit]


COUNT = len(SPECIES_LIST)

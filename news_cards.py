#!/usr/bin/env python3
"""뉴스 계정용 정리 카드(懶人包) 캐러셀 렌더러 — TW(zh-TW)·JP(ja).

    python3 news_cards.py render <spec.json> <out_dir>   → <out_dir>/<stem>_<n>.png (n은 1부터), 경로를 찍는다
    python3 news_cards.py selfcheck                      → ok

spec(JSON):
    country  "TW" | "JP"                  필수
    stem     파일 이름 앞부분([A-Za-z0-9._-])  필수
    handle   바닥 왼쪽 작은 글씨(@아이디)       선택
    year     요일 대조에 쓸 해(정수)           선택. 없으면 날짜마다 오늘 이후 가장 가까운 그 날짜로 본다
    cards    3~7장. 첫 장은 cover, end는 있으면 마지막에만
      cover  title(필수) sub badge
      item   date(필수, 그림의 주인공) title(필수) lines(0~5줄)
      list   title(필수) rows(1~6행, [날짜, 내용])
      end    text(필수) sub

지키는 것:
  - 1080x1350(4:5). 글자는 캔버스 가장자리에서 64px 이상 안쪽. 페이지 표시(2/5)는 오른쪽 아래.
  - 글자는 칸마다 최대→최소 크기로 줄여 맞춘다. 최소 크기로도 안 들어가면 그 칸 이름을 단 ValueError.
    그린 뒤 모든 글자 상자가 칸 안에 있고 서로 겹치지 않는지 다시 본다. 넘치거나 잘린 채로 저장하지 않는다.
  - CJK는 글자 단위로 줄을 바꾸되 ASCII 단어·숫자(12/10, 12:00, App)는 붙여 둔다. 줄머리 금지 문자(、。）」 등)와
    숫자+단위(9 張)는 떼지 않는다. 줄 길이는 고르게(외톨이 한 글자 줄을 피한다).
  - 「M/D（요일）」「M月D日（요일）」은 모든 칸에서 요일을 달력과 대조한다. 틀리면 ValueError.
    반각 괄호 (二) 는 전각 （二） 으로 바꾼다.
  - 링크·광고 표기(PR/広告/廣告/광고/業配) 글자는 받지 않는다. 이모지는 지우고 stderr에 알린다.
  - 글꼴에 없는 글자(두부 □)는 ValueError.
"""
import datetime as dt
import json
import pathlib
import re
import sys
import tempfile
import unicodedata

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = pathlib.Path(__file__).resolve().parent
FONTS = HERE / "calendar" / "fonts"

W, H = 1080, 1350
SAFE = 64                                  # 글자는 캔버스 가장자리에서 이만큼 안쪽
PANEL = (40, 40, W - 40, 1220)             # 흰 카드 판
PANEL_R = 40
CX0, CX1 = 108, W - 108                    # 글자 칸 좌우(판 안쪽 여백 68)
CY0, CY1 = 120, 1140                       # 글자 칸 위아래
FOOT_BASE = 1276                           # 바닥 글씨(핸들·페이지) 기준선
FOOT_SIZE = 30
SS = 3                                     # 도형은 3배로 그려 줄인다(둥근 모서리 계단 방지)

# calendar/render.py와 같은 잉크·보조색
INK = (59, 53, 80)
SUB = (124, 117, 143)
RED = (220, 66, 88)
BLUE = (52, 112, 212)

NOTO_TC = FONTS / "notosanstc" / "NotoSansTC[wght].ttf"
NOTO_JP = FONTS / "notosansjp" / "NotoSansJP[wght].ttf"
ZEN_B = FONTS / "zenmarugothic" / "ZenMaruGothic-Bold.ttf"
ZEN_M = FONTS / "zenmarugothic" / "ZenMaruGothic-Medium.ttf"

WEEKDAYS = {"TW": "一二三四五六日", "JP": "月火水木金土日"}   # date.weekday() 순서

THEMES = {
    "TW": dict(
        bg=(250, 237, 226), shadow=(150, 90, 60, 34), accent=(208, 58, 80), rule=(232, 214, 203),
        fonts={"title": (NOTO_TC, 900), "date": (NOTO_TC, 800), "body": (NOTO_TC, 500),
               "meta": (NOTO_TC, 500)},
        fallback={"title": (NOTO_JP, 900), "date": (NOTO_JP, 800), "body": (NOTO_JP, 500),
                  "meta": (NOTO_JP, 500)},
    ),
    "JP": dict(
        bg=(228, 236, 248), shadow=(50, 80, 140, 34), accent=(40, 96, 196), rule=(210, 221, 237),
        fonts={"title": (NOTO_JP, 900), "date": (NOTO_JP, 800), "body": (NOTO_JP, 500),
               "meta": (NOTO_JP, 500)},
        fallback={"title": (NOTO_TC, 900), "date": (NOTO_TC, 800), "body": (NOTO_TC, 500),
                  "meta": (NOTO_TC, 500)},
    ),
}

# 칸별 글자 크기(px): (최대, 최소, 최대 줄 수)
SIZES = {
    "cover.badge": (44, 36, 1),
    "cover.title": (168, 76, 3),
    "cover.sub": (48, 34, 2),
    "item.date": (176, 96, 2),
    "item.title": (84, 56, 3),
    "item.line": (48, 36, 3),
    "list.title": (84, 56, 2),
    "list.date": (64, 42, 2),
    "list.text": (46, 36, 3),
    "end.text": (96, 54, 4),
    "end.sub": (40, 32, 2),
}
LH = {"title": 1.22, "body": 1.45}        # 줄 높이(글자 크기 배수)
EM_TOP = 0.88                             # CJK 글자 상자 위끝이 기준선 위로 몇 em
MAX_LINES_ITEM = 5
OPTICAL_CY = round((PANEL[1] + PANEL[3]) / 2 - 0.04 * (PANEL[3] - PANEL[1]))  # 판 가운데보다 4% 위(광학 중심)
END_BIAS = 0.46                           # 끝 장: 남는 높이를 위아래 46:54로
MAX_ROWS = 6
INF = float("inf")
CLEAN_SHRINK = 0.8                        # 깨끗한 줄 바꿈을 위해서는 글자를 이만큼까지 줄여 본다


# ====================================================================== 글꼴
class FontBook:
    """글자마다 주 글꼴 cmap에 있는지 보고, 없으면 대체 글꼴, 그래도 없으면 ValueError(두부 방지)."""

    def __init__(self, theme):
        self.roles, self.fallback = theme["fonts"], theme["fallback"]
        self._cmaps, self._cache = {}, {}

    def _cmap(self, path):
        if path not in self._cmaps:
            from fontTools.ttLib import TTFont
            tt = TTFont(str(path), lazy=True)
            self._cmaps[path] = set(tt.getBestCmap())
            tt.close()
        return self._cmaps[path]

    def covers(self, ch):
        cp = ord(ch)
        return any(cp in self._cmap(p) for p, _ in list(self.roles.values()) + list(self.fallback.values()))

    def _load(self, spec, size):
        key = (spec, size)
        if key not in self._cache:
            path, weight = spec
            f = ImageFont.truetype(str(path), size)
            if weight is not None:
                f.set_variation_by_axes([weight])
            self._cache[key] = f
        return self._cache[key]

    def get(self, text, role, size):
        chars = {ord(c) for c in text if not c.isspace()}
        for spec in (self.roles[role], self.fallback[role]):
            if chars <= self._cmap(spec[0]):
                return self._load(spec, int(size))
        missing = "".join(sorted(chr(c) for c in chars - self._cmap(self.fallback[role][0])))
        raise ValueError(f"글꼴에 없는 글자(두부가 됨): {missing!r} in {text!r}")


# ====================================================================== 줄 바꿈
NO_START = set("、。，．,.!?！？：:；;）)]］｝」』】〕〉》’”ー〜～・…‥ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ%％")
NO_END = set("（([［｛「『【〔〈《‘“")
UNITS = set("折元円%％張個件枚名人回倍號号樓楼歲歳才年月日時分秒點点萬万億千百")
RAW = re.compile(r"\s+|[!-~]+|.", re.S)


def _is_ascii(ch):
    return ch <= "~"


def _cls(ch):
    if "\u3040" <= ch <= "\u309f":
        return "hira"
    if "\u30a0" <= ch <= "\u30ff":
        return "kata"
    return "han"


BREAK_AFTER = set("、。，．！？：；…」』）】〕》")
OPENERS = set("（「『【〔《")
# 일본어 단어 경계 어림: 조사(히라가나) 뒤→한자·가타카나 앞은 좋고, 한자 뒤 히라가나(送り仮名·조사) 앞은 나쁘다
KANA_PENALTY = {
    ("hira", "han"): 5, ("hira", "kata"): 5,
    ("han", "kata"): 10, ("kata", "han"): 10,
    ("hira", "hira"): 25, ("han", "han"): 35,       # 漢字끼리는 熟語 안일 때가 많다
    ("kata", "kata"): 45,
    ("han", "hira"): 60, ("kata", "hira"): 60,
}


def atoms_of(text):
    """떼면 안 되는 덩어리로 자른다: ASCII 묶음, CJK 한 글자(+줄머리 금지 문자), 공백."""
    out = []
    for r in RAW.findall(text):
        if r.isspace():
            if out and out[-1][1] != "sp":
                out.append([" ", "sp"])
            continue
        if out and out[-1][1] != "sp":
            prev = out[-1][0]
            if (r[0] in NO_START or prev[-1] in NO_END
                    or (not _is_ascii(r[0]) and prev[-1].isdigit() and r in UNITS)):
                out[-1][0] += r
                continue
        out.append([r, "w"])
    while out and out[0][1] == "sp":
        out.pop(0)
    while out and out[-1][1] == "sp":
        out.pop()
    return out


def _break_penalty(atoms, j):
    """atoms[j] 앞에서 줄을 바꿀 때의 벌점. 공백 앞만 공백 자리로 본다."""
    left, right = atoms[j - 1], atoms[j]
    if left[1] == "sp":
        return INF
    if right[1] == "sp":
        nxt = atoms[j + 1][0] if j + 1 < len(atoms) else ""
        if left[0][-1].isdigit() and nxt and nxt[0] in UNITS:      # 「9 張」은 떼지 않는다
            return INF
        if nxt and _is_ascii(left[0][-1]) != _is_ascii(nxt[0]):
            return 15                           # 「滿 3000」 같은 한·영 사이 띄어쓰기는 구 경계가 아닐 때가 많다
        return 0
    a, b = left[0][-1], right[0][0]
    if a in BREAK_AFTER:                        # 「先存起來，|要用…」 문장부호 뒤가 가장 자연스럽다
        return 0
    if b in OPENERS and not _is_ascii(a):       # 여는 괄호 앞(단, 「12/9（二）」는 아래 ASCII 규칙)
        return 5
    if _is_ascii(a) or _is_ascii(b):
        return 40
    return KANA_PENALTY.get((_cls(a), _cls(b)), 25)


CLEAN = 5                                   # 이 벌점 이하만 「깨끗한」 자리(문장부호 뒤·구 사이 공백·조사 뒤)


def wrap(text, font, max_w, max_lines, clean=False):
    """고른 줄 바꿈(모든 줄의 남는 폭 제곱합 + 끊는 자리 벌점이 가장 작게). 안 되면 None.
    clean=True면 깨끗한 자리에서만 끊는다."""
    atoms = atoms_of(text)
    if not atoms:
        return []
    # 칸보다 넓은 ASCII 덩어리만 글자 단위로 쪼갠다
    exploded = []
    for a in atoms:
        if a[1] != "sp" and font.getlength(a[0]) > max_w:
            exploded.extend([[ch, "w"] for ch in a[0]])
        else:
            exploded.append(a)
    atoms = exploded
    n = len(atoms)
    ws = [font.getlength(a[0]) for a in atoms]
    pre = [0.0]
    for w_ in ws:
        pre.append(pre[-1] + w_)

    def span(i, j):
        while i < j and atoms[i][1] == "sp":
            i += 1
        while j > i and atoms[j - 1][1] == "sp":
            j -= 1
        return i, j

    def width(i, j):
        i, j = span(i, j)
        return pre[j] - pre[i]

    limit = CLEAN if clean else INF - 1
    pos = [0] + [j for j in range(1, n) if _break_penalty(atoms, j) <= limit] + [n]
    pen = {j: (_break_penalty(atoms, j) if 0 < j < n else 0) for j in pos}
    # best[k][b] = (비용, 이전 자리): atoms[:pos[b]]를 k줄로
    best = [dict() for _ in range(max_lines + 1)]
    best[0][0] = (0.0, None)
    for k in range(1, max_lines + 1):
        for bi in range(1, len(pos)):
            b = pos[bi]
            cand = None
            for ai in range(bi):
                if ai not in best[k - 1]:
                    continue
                w_ = width(pos[ai], b)
                if w_ > max_w:
                    continue
                slack = (max_w - w_) / max_w
                cost = best[k - 1][ai][0] + slack * slack * 100 + pen[b]
                if b == n and k > 1:
                    i, j = span(pos[ai], b)
                    if sum(len(atoms[x][0]) for x in range(i, j) if atoms[x][1] != "sp") <= 1:
                        cost += 60                                      # 외톨이 한 글자 줄
                if cand is None or cost < cand[0]:
                    cand = (cost, ai)
            if cand:
                best[k][bi] = cand
        if len(pos) - 1 in best[k]:
            lines, bi = [], len(pos) - 1
            for kk in range(k, 0, -1):
                ai = best[kk][bi][1]
                i, j = span(pos[ai], pos[bi])
                lines.append("".join(atoms[x][0] for x in range(i, j)))
                bi = ai
            lines.reverse()
            if all(font.getlength(ln) <= max_w + 0.5 for ln in lines):
                return lines
            return None
    return None


class Fitter:
    def __init__(self, fonts):
        self.fonts = fonts
        self._memo = {}

    def wrap_at(self, text, role, size, max_w, max_lines, clean=False):
        mk = (text, role, size, max_w, max_lines, clean)
        if mk not in self._memo:
            self._memo[mk] = wrap(text, self.fonts.get(text, role, size), max_w, max_lines, clean)
        return self._memo[mk]

    def best_wrap(self, text, role, size, max_w, max_lines):
        return (self.wrap_at(text, role, size, max_w, max_lines, True)
                or self.wrap_at(text, role, size, max_w, max_lines))

    @staticmethod
    def _sizes(key, cap):
        smax, smin, _ = SIZES[key]
        top = smax if cap is None else max(smin, min(smax, int(cap)))
        return list(range(top, smin, -2)) + [smin]

    def fit(self, text, role, key, max_w, cap=None, field=""):
        """cap 이하에서 key 칸 최대 줄 수 안에 드는 가장 큰 크기와 줄들. 최소 크기로도 안 되면 ValueError."""
        _, smin, max_lines = SIZES[key]
        first = None            # 아무 자리에서나 끊어 들어가는 가장 큰 크기
        for size in self._sizes(key, cap):
            if first and size < first[0] * CLEAN_SHRINK:
                break
            lines = self.wrap_at(text, role, size, max_w, max_lines, clean=True)
            if lines:
                return size, lines
            if first is None:
                lines = self.wrap_at(text, role, size, max_w, max_lines)
                if lines:
                    first = (size, lines)
        if first:
            return first
        raise ValueError(f"{field}: 「{text}」이(가) {smin}px로도 {max_lines}줄(폭 {max_w}px) 안에 안 들어간다 — 줄여 써라")

    def fit_group(self, texts, role, key, max_w, cap, fields, one_line_floor=None):
        """같은 층위 글(점 목록·목록 행)은 한 크기로. one_line_floor까지는 모두 한 줄에 드는 크기를 먼저 찾는다."""
        if one_line_floor:
            for size in self._sizes(key, cap):
                if size < one_line_floor:
                    break
                got = [self.wrap_at(x, role, size, max_w, 1) for x in texts]
                if all(got):
                    return size, got
        size = min(self.fit(x, role, key, max_w, cap, fd)[0] for x, fd in zip(texts, fields))
        return size, [self.best_wrap(x, role, size, max_w, SIZES[key][2]) for x in texts]


# ====================================================================== 날짜·요일
MD_SLASH = r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])"
MD_KANJI = r"(?<!\d)(\d{1,2})月(\d{1,2})日"
WD_RE = re.compile(rf"{MD_SLASH}（([^（）]{{1,6}})）|{MD_KANJI}（([^（）]{{1,6}})）")
HALF_PAREN = re.compile(rf"((?<![\d/])\d{{1,2}}/\d{{1,2}}(?![\d/])|(?<!\d)\d{{1,2}}月\d{{1,2}}日)\s*[\(（]\s*([^()（）\x00-\x7f]{{1,6}})\s*[\)）]")
DATE_TOKEN = re.compile(rf"{MD_SLASH}(（[^（）]{{1,6}}）)?|{MD_KANJI}(（[^（）]{{1,6}}）)?")


def normalize_dates(s):
    """「12/9 (二)」「12/9(二)」→「12/9（二）」."""
    return HALF_PAREN.sub(lambda m: f"{m.group(1)}（{m.group(2)}）", s)


def resolve_date(month, day, year, today):
    if not (1 <= month <= 12 and 1 <= day <= 31):
        raise ValueError(f"없는 날짜: {month}/{day}")
    if year:
        try:
            return dt.date(year, month, day)
        except ValueError:
            raise ValueError(f"{year}년에 없는 날짜: {month}/{day}") from None
    for y in range(today.year, today.year + 9):
        try:
            d = dt.date(y, month, day)
        except ValueError:
            continue
        if d >= today:
            return d
    raise ValueError(f"없는 날짜: {month}/{day}")


def check_weekdays(text, country, year, today, field):
    own = WEEKDAYS[country]
    other = WEEKDAYS["JP" if country == "TW" else "TW"]
    for m in WD_RE.finditer(text):
        if m.group(1):
            mo, d, inner = int(m.group(1)), int(m.group(2)), m.group(3)
        else:
            mo, d, inner = int(m.group(4)), int(m.group(5)), m.group(6)
        tok = inner
        for p in ("星期", "週", "周"):
            if tok.startswith(p):
                tok = tok[len(p):]
        tok = re.split(r"[・･,、/]", tok)[0].replace("曜日", "").replace("曜", "")
        if tok == "天":
            tok = "日"
        if len(tok) != 1 or tok not in own + other:
            continue                                   # （祝）（假） 같은 것은 요일이 아니다
        if tok not in own:
            raise ValueError(f"{field}: 「{m.group(0)}」의 （{tok}）는 {country} 요일 표기가 아니다({own})")
        try:
            date = resolve_date(mo, d, year, today)
        except ValueError as e:
            raise ValueError(f"{field}: {e}") from None
        actual = own[date.weekday()]
        if tok != actual:
            raise ValueError(f"{field}: 「{m.group(0)}」 요일이 틀림 — {date.isoformat()}은 （{actual}）")


# ====================================================================== 입력 검사
URL_RE = re.compile(r"https?://|www\.|\b[\w-]+\.(?:com|net|org|tw|jp|io|app|co|ly|me|link|cc)\b", re.I)
AD_RE = re.compile(r"広告|廣告|광고|業配|(?<![A-Za-z])PR(?![A-Za-z])|sponsored", re.I)
STEM_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
HANDLE_RE = re.compile(r"^@[A-Za-z0-9._]{1,30}$")
KIND_KEYS = {
    "cover": ({"title"}, {"sub", "badge"}),
    "item": ({"date", "title"}, {"lines"}),
    "list": ({"title", "rows"}, set()),
    "end": ({"text"}, {"sub"}),
}
ZW = {0xFE0F, 0xFE0E, 0x200D, 0x20E3}


def clean_text(s, field, fonts, warnings):
    if not isinstance(s, str):
        raise ValueError(f"{field}: 글자(str)여야 한다")
    kept, dropped = [], []
    for ch in s:
        cp = ord(ch)
        if cp in ZW or 0x1F3FB <= cp <= 0x1F3FF or 0xE0020 <= cp <= 0xE007F:
            dropped.append(ch)
        elif unicodedata.category(ch) == "So" and not fonts.covers(ch):
            dropped.append(ch)
        else:
            kept.append(ch)
    if dropped:
        warnings.append(f"{field}: 이모지 지움 {''.join(dropped)!r}")
    missing = "".join(ch for ch in kept if not ch.isspace() and not fonts.covers(ch))
    if missing:
        raise ValueError(f"{field}: 글꼴에 없는 글자(두부가 됨): {missing!r}")
    out = re.sub(r"[ \t　]+", " ", "".join(kept)).strip()
    if "\n" in out:
        raise ValueError(f"{field}: 줄바꿈 문자는 쓰지 않는다(줄은 자동으로 바꾼다)")
    if not out:
        raise ValueError(f"{field}: 비어 있다")
    if URL_RE.search(out):
        raise ValueError(f"{field}: 링크·도메인은 카드에 넣지 않는다: {out!r}")
    if AD_RE.search(out):
        raise ValueError(f"{field}: 광고 표기 글자는 카드에 넣지 않는다: {out!r}")
    return normalize_dates(out)


def validate(spec, today=None):
    """spec을 검사하고 정리한 사본과 경고를 돌려준다. 틀리면 ValueError."""
    if not isinstance(spec, dict):
        raise ValueError("spec은 JSON 객체여야 한다")
    extra = set(spec) - {"country", "stem", "handle", "year", "cards"}
    if extra:
        raise ValueError(f"모르는 spec 키: {sorted(extra)}")
    country = spec.get("country")
    if country not in THEMES:
        raise ValueError(f"country는 TW 또는 JP: {country!r}")
    stem = spec.get("stem")
    if not isinstance(stem, str) or not STEM_RE.match(stem):
        raise ValueError(f"stem은 [A-Za-z0-9._-] 1~80자: {stem!r}")
    handle = spec.get("handle")
    if handle is not None and (not isinstance(handle, str) or not HANDLE_RE.match(handle)):
        raise ValueError(f"handle은 @아이디 꼴: {handle!r}")
    year = spec.get("year")
    if year is not None and (not isinstance(year, int) or isinstance(year, bool) or not 2000 <= year <= 2100):
        raise ValueError(f"year는 2000~2100 정수: {year!r}")
    cards = spec.get("cards")
    if not isinstance(cards, list) or not 3 <= len(cards) <= 7:
        raise ValueError(f"cards는 3~7장: {len(cards) if isinstance(cards, list) else cards!r}")
    today = today or dt.date.today()
    fonts = FontBook(THEMES[country])
    warnings, out = [], []
    for i, c in enumerate(cards):
        f = f"cards[{i}]"
        if not isinstance(c, dict):
            raise ValueError(f"{f}: 객체여야 한다")
        kind = c.get("kind")
        if kind not in KIND_KEYS:
            raise ValueError(f"{f}.kind: cover|item|list|end 중 하나: {kind!r}")
        if (kind == "cover") != (i == 0):
            raise ValueError(f"{f}: cover는 첫 장에만, 첫 장은 cover여야 한다(지금 {kind})")
        if kind == "end" and i != len(cards) - 1:
            raise ValueError(f"{f}: end는 마지막 장에만")
        need, opt = KIND_KEYS[kind]
        missing = need - set(c)
        if missing:
            raise ValueError(f"{f} ({kind}): 빠진 키 {sorted(missing)}")
        extra = set(c) - need - opt - {"kind"}
        if extra:
            raise ValueError(f"{f} ({kind}): 모르는 키 {sorted(extra)}")
        cc = {"kind": kind}
        for k in sorted((need | opt) - {"lines", "rows"}):
            if c.get(k) is not None:
                cc[k] = clean_text(c[k], f"{f}.{k}", fonts, warnings)
        if kind == "item":
            lines = c.get("lines") or []
            if not isinstance(lines, list) or len(lines) > MAX_LINES_ITEM:
                raise ValueError(f"{f}.lines: 0~{MAX_LINES_ITEM}줄 목록")
            cc["lines"] = [clean_text(s, f"{f}.lines[{j}]", fonts, warnings) for j, s in enumerate(lines)]
        if kind == "list":
            rows = c["rows"]
            if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
                raise ValueError(f"{f}.rows: 1~{MAX_ROWS}행 목록")
            cc["rows"] = []
            for j, r in enumerate(rows):
                if not isinstance(r, list) or len(r) != 2:
                    raise ValueError(f"{f}.rows[{j}]: [날짜, 내용] 두 칸")
                cc["rows"].append([clean_text(r[0], f"{f}.rows[{j}][0]", fonts, warnings),
                                   clean_text(r[1], f"{f}.rows[{j}][1]", fonts, warnings)])
        # 모든 글자 칸에서 요일 대조
        for k, v in _fields(cc, f):
            check_weekdays(v, country, year, today, k)
        out.append(cc)
    return dict(country=country, stem=stem, handle=handle, year=year, cards=out), warnings


def _fields(card, prefix):
    for k in ("title", "sub", "badge", "date", "text"):
        if k in card:
            yield f"{prefix}.{k}", card[k]
    for j, s in enumerate(card.get("lines", [])):
        yield f"{prefix}.lines[{j}]", s
    for j, (a, b) in enumerate(card.get("rows", [])):
        yield f"{prefix}.rows[{j}][0]", a
        yield f"{prefix}.rows[{j}][1]", b


# ====================================================================== 배치
def T(x, y, text, role, size, fill, anchor="ls", group=None):
    return dict(op="text", x=x, y=y, text=text, role=role, size=size, fill=fill, anchor=anchor, group=group)


def shift(ops, dy):
    out = []
    for o in ops:
        o = dict(o)
        if o["op"] == "text":
            o["y"] += dy
        else:
            x0, y0, x1, y1 = o["box"]
            o["box"] = (x0, y0 + dy, x1, y1 + dy)
        out.append(o)
    return out


def text_lines(lines, size, lh, x, role, fill, anchor="ls", group=None):
    """줄 상자를 위에서부터 쌓는다. (ops, 높이)."""
    ops, y = [], 0.0
    for ln in lines:
        base = y + (lh - 1) * size / 2 + EM_TOP * size
        ops.append(T(x, base, ln, role, size, fill, anchor, group))
        y += lh * size
    return ops, y


# 날짜 줄: 「12/9」는 크게, 「（二）」「12:00」「前」은 작게, 같은 기준선
DATE_REL = {
    "item": {"md": 1.0, "wd": 0.42, "unit": 0.50, "ot": 0.50, "range": 0.56},
    "list": {"md": 1.0, "wd": 0.56, "unit": 0.60, "ot": 0.62, "range": 0.62},
}
DATE_TOP, DATE_BOTTOM = 0.80, 0.18       # 숫자 위끝·괄호 아래끝(em)
DATE_GAP = 0.14                           # 줄 사이(em)


RANGE = {"～", "〜", "~", "-", "–", "—"}


def date_segments(s):
    """[(역할, 글자, 앞에 공백?)]. 역할 md(월/일 숫자) wd(（요일）) unit(月·日) ot(그 밖)."""
    segs, pos = [], 0

    def other(chunk):
        parts = chunk.split(" ")
        for k, p in enumerate(parts):
            if p:
                role = "range" if p in RANGE else "ot"
                segs.append([role, "～" if role == "range" else p, k > 0 or (chunk.startswith(" ") and k == 0)])

    for m in DATE_TOKEN.finditer(s):
        if m.start() > pos:
            other(s[pos:m.start()])
        sp = m.start() > 0 and s[m.start() - 1] == " "
        if m.group(1):
            segs.append(["md", f"{m.group(1)}/{m.group(2)}", sp])
            wd = m.group(3)
        else:
            segs += [["md", m.group(4), sp], ["unit", "月", False], ["md", m.group(5), False],
                     ["unit", "日", False]]
            wd = m.group(6)
        if wd:
            segs.append(["wd", wd, False])
        pos = m.end()
    if pos < len(s):
        other(s[pos:])
    return segs


def date_layout(fonts, segs, S, max_w, max_lines, ctx, split_all=False):
    """크기 S로 날짜 조각을 줄에 담는다. [(줄 조각들[(글자, 크기, x)], 폭)] 또는 None."""
    items = []
    for role, text, sp in segs:
        size = max(12, round(S * DATE_REL[ctx][role]))
        f = fonts.get(text, "date", size)
        prev = items[-1][0] if items else None
        if role == "range":
            gap = round(S * 0.03)
        elif prev == "range":
            gap = round(S * 0.10)
        else:
            gap = round(S * 0.12) if sp else 0
        items.append((role, text, size, f.getlength(text), gap))
    lines, cur, cur_w = [], [], 0.0
    for idx, (role, text, size, w_, gap) in enumerate(items):
        glued = idx > 0 and (role in ("wd", "unit", "range") or (role == "md" and items[idx - 1][0] == "unit"))
        g = gap if cur else 0
        if cur and not glued and (split_all or cur_w + g + w_ > max_w):
            lines.append((cur, cur_w))
            cur, cur_w, g = [], 0.0, 0
        cur.append((text, size, cur_w + g))
        cur_w += g + w_
    if cur:
        lines.append((cur, cur_w))
    if len(lines) > max_lines or any(lw > max_w for _, lw in lines):
        return None
    return lines


def fit_date(fonts, text, key, max_w, cap, field):
    ctx = key.split(".")[0]
    smax, smin, max_lines = SIZES[key]
    top = max(smin, min(smax, int(cap))) if cap else smax
    segs = date_segments(text)
    sizes = list(range(top, smin, -2)) + [smin]
    one = next((S for S in sizes if date_layout(fonts, segs, S, max_w, 1, ctx)), None)
    many = next((S for S in sizes if date_layout(fonts, segs, S, max_w, max_lines, ctx)), None)
    if many is None:
        raise ValueError(f"{field}: 「{text}」이(가) {smin}px로도 {max_lines}줄(폭 {max_w}px) 안에 안 들어간다 — 줄여 써라")
    S = one if one is not None and one >= 0.72 * many else many
    return S, date_layout(fonts, segs, S, max_w, max_lines, ctx)


def date_ops(lines, S, x, fill, group, align="left", width=None):
    ops, y = [], 0.0
    for k, (parts, lw) in enumerate(lines):
        base = y + DATE_TOP * S
        x0 = x if align == "left" else x + (width - lw)
        for text, size, dx in parts:
            ops.append(T(x0 + dx, base, text, "date", size, fill, "ls", group))
        y += (DATE_TOP + DATE_BOTTOM) * S + (DATE_GAP * S if k < len(lines) - 1 else 0)
    return ops, y


def lerp(key, t):
    smax, smin, _ = SIZES[key]
    return smax - (smax - smin) * t


class Layout:
    def __init__(self, country, fonts):
        self.th = THEMES[country]
        self.fonts = fonts
        self.fit = Fitter(fonts)
        self.cw = CX1 - CX0

    # ---- 표지: (배지) 큰 제목 + 보조 한 줄
    def cover(self, c, t, f):
        th, ops, y = self.th, [], 0.0
        if "badge" in c:
            size, lines = self.fit.fit(c["badge"], "date", "cover.badge", self.cw - 80, field=f + ".badge")
            font = self.fonts.get(lines[0], "date", size)
            bw = font.getlength(lines[0]) + size * 1.2
            bh = size * 1.6
            ops.append(dict(op="rrect", box=(CX0, y, CX0 + bw, y + bh), r=bh / 2, fill=th["accent"]))
            ops.append(T(CX0 + size * 0.6, y + bh / 2 + 0.36 * size, lines[0], "date", size, (255, 255, 255),
                         "ls", "badge"))
            y += bh + 44
        size, lines = self.fit.fit(c["title"], "title", "cover.title", self.cw, lerp("cover.title", t),
                                   f + ".title")
        o, h = text_lines(lines, size, 1.14, CX0, "title", INK, group="title")
        ops += shift(o, y)
        y += h
        if "sub" in c:
            y += 40
            size, lines = self.fit.fit(c["sub"], "body", "cover.sub", self.cw, lerp("cover.sub", t), f + ".sub")
            o, h = text_lines(lines, size, LH["body"], CX0, "body", SUB, group="sub")
            ops += shift(o, y)
            y += h
        return ops, y

    # ---- 한 건: 큰 날짜 + 제목 + 점 목록
    def item(self, c, t, f):
        th, ops, y = self.th, [], 0.0
        S, dlines = fit_date(self.fonts, c["date"], "item.date", self.cw, lerp("item.date", t), f + ".date")
        o, h = date_ops(dlines, S, CX0, th["accent"], "date")
        ops += o
        y += h + 52
        size, lines = self.fit.fit(c["title"], "title", "item.title", self.cw, lerp("item.title", t), f + ".title")
        o, h = text_lines(lines, size, LH["title"], CX0, "title", INK, group="title")
        ops += shift(o, y)
        y += h
        if c["lines"]:
            y += 36
            ops.append(dict(op="rect", box=(CX0, y, CX1, y + 3), fill=th["rule"]))
            y += 3 + 34
            indent = 40
            size, wrapped = self.fit.fit_group(c["lines"], "body", "item.line", self.cw - indent,
                                               lerp("item.line", t),
                                               [f"{f}.lines[{j}]" for j in range(len(c["lines"]))])
            for j, lines in enumerate(wrapped):
                o, h = text_lines(lines, size, LH["body"], CX0 + indent, "body", INK, group=f"line{j}")
                # 점: 첫 줄 글자 몸통 가운데
                r = size * 0.15
                cy = y + (LH["body"] - 1) * size / 2 + EM_TOP * size - size * 0.36
                ops.append(dict(op="ellipse", box=(CX0 + 6, cy - r, CX0 + 6 + 2 * r, cy + r), fill=th["accent"]))
                ops += shift(o, y)
                y += h + (20 if j < len(c["lines"]) - 1 else 0)
        return ops, y

    # ---- 목록: 제목 + [날짜 | 내용] 행
    def rows(self, c, t, f):
        th, ops, y = self.th, [], 0.0
        size, lines = self.fit.fit(c["title"], "title", "list.title", self.cw, lerp("list.title", t), f + ".title")
        o, h = text_lines(lines, size, LH["title"], CX0, "title", INK, group="title")
        ops += o
        y += h + 30
        # 날짜 칸 폭: 행 날짜 중 가장 긴 것(칸 폭의 44%까지)
        col_max = round(self.cw * 0.44)
        fitted = [fit_date(self.fonts, d, "list.date", col_max, lerp("list.date", t), f"{f}.rows[{j}][0]")
                  for j, (d, _) in enumerate(c["rows"])]
        S = min(s for s, _ in fitted)                       # 행끼리 날짜 크기를 맞춘다
        segs = [date_segments(d) for d, _ in c["rows"]]
        # 칸 폭은 가장 넓은 「떼지 않는 덩어리」(12/10（四）)까지로 좁히고, 시각 같은 꼬리는 둘째 줄로
        unit_w = max(lw for sg in segs for _, lw in date_layout(self.fonts, sg, S, 10 ** 6, 99, "list",
                                                                   split_all=True))
        dl = [date_layout(self.fonts, sg, S, unit_w, SIZES["list.date"][2], "list") for sg in segs]
        if not all(dl):
            dl = [date_layout(self.fonts, sg, S, col_max, SIZES["list.date"][2], "list") for sg in segs]
        col_w = max(lw for lines_ in dl for _, lw in lines_)
        gap = 32
        tx = CX0 + col_w + gap
        text_w = CX1 - tx
        pad = 30
        tsize, wrapped = self.fit.fit_group([r[1] for r in c["rows"]], "body", "list.text", text_w,
                                            lerp("list.text", t),
                                            [f"{f}.rows[{j}][1]" for j in range(len(c["rows"]))],
                                            one_line_floor=40)
        for j, (dlines, tlines) in enumerate(zip(dl, wrapped)):
            ops.append(dict(op="rect", box=(CX0, y, CX1, y + 2), fill=th["rule"]))
            y += 2 + pad
            d_ops, dh = date_ops(dlines, S, CX0, th["accent"], f"rowdate{j}")
            t_ops, tht = text_lines(tlines, tsize, LH["body"], tx, "body", INK, group=f"rowtext{j}")
            # 첫 줄 기준선을 맞춘다
            d_base = DATE_TOP * S
            t_base = (LH["body"] - 1) * tsize / 2 + EM_TOP * tsize
            off = max(d_base, t_base)
            ops += shift(d_ops, y + off - d_base)
            ops += shift(t_ops, y + off - t_base)
            y += max(off - d_base + dh, off - t_base + tht) + pad
        ops.append(dict(op="rect", box=(CX0, y, CX1, y + 2), fill=th["rule"]))
        y += 2
        return ops, y

    # ---- 끝: 가운데 정렬 한 마디 + 보조
    def end(self, c, t, f):
        ops, y = [], 0.0
        mid = (CX0 + CX1) / 2
        size, lines = self.fit.fit(c["text"], "title", "end.text", self.cw, lerp("end.text", t), f + ".text")
        o, h = text_lines(lines, size, 1.3, mid, "title", INK, anchor="ms", group="text")
        ops += o
        y += h
        if "sub" in c:
            y += 36
            size, lines = self.fit.fit(c["sub"], "body", "end.sub", self.cw, lerp("end.sub", t), f + ".sub")
            o, h = text_lines(lines, size, LH["body"], mid, "body", SUB, anchor="ms", group="sub")
            ops += shift(o, y)
            y += h
        return ops, y

    def ink_span(self, ops):
        """ops가 실제로 칠하는 세로 범위(줄 간격·글자 상자 여백 제외)."""
        ys = []
        for o in ops:
            if o["op"] == "text":
                _, t0, _, t1 = self.fonts.get(o["text"], o["role"], o["size"]).getbbox(o["text"], anchor=o["anchor"])
                ys += [o["y"] + t0, o["y"] + t1]
            else:
                ys += [o["box"][1], o["box"][3]]
        return min(ys), max(ys)

    def card(self, c, f):
        build = {"cover": self.cover, "item": self.item, "list": self.rows, "end": self.end}[c["kind"]]
        avail = CY1 - CY0
        for step in range(0, 11):
            t = step / 10
            ops, h = build(c, t, f)
            if h <= avail:
                if c["kind"] == "end":
                    top = CY0 + (avail - h) * END_BIAS
                else:
                    # 칠한 범위의 가운데를 광학 중심에; 판을 거의 채우면 글자 칸 위에서 시작(넘치지 않게)
                    i0, i1 = self.ink_span(ops)
                    top = min(max(OPTICAL_CY - (i0 + i1) / 2, CY0), CY1 - h)
                return shift(ops, round(top))
        raise ValueError(f"{f} ({c['kind']}): 최소 크기로도 높이가 넘친다(필요 {h:.0f}px > {avail}px) — "
                         "줄·행 수를 줄여라")


# ====================================================================== 그리기
def _shapes_layer(ops):
    layer = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    def sc(box):
        return tuple(round(v * SS) for v in box)

    for o in ops:
        if o["op"] == "rrect":
            d.rounded_rectangle(sc(o["box"]), radius=round(o["r"] * SS), fill=o["fill"])
        elif o["op"] == "rect":
            d.rectangle(sc(o["box"]), fill=o["fill"])
        elif o["op"] == "ellipse":
            d.ellipse(sc(o["box"]), fill=o["fill"])
    return layer.resize((W, H), Image.LANCZOS)


def _background(theme):
    img = Image.new("RGBA", (W, H), theme["bg"] + (255,))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    x0, y0, x1, y1 = PANEL
    ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 8, x1, y1 + 8), radius=PANEL_R, fill=theme["shadow"])
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(16)))
    img.alpha_composite(_shapes_layer([dict(op="rrect", box=PANEL, r=PANEL_R, fill=(255, 255, 255, 255))]))
    return img


def check_boxes(log, f):
    """모든 글자가 제자리(판 안 글자 칸 / 바닥 줄)에 있고, 서로 다른 묶음끼리 겹치지 않는지."""
    for text, group, (x0, y0, x1, y1) in log:
        if x0 < SAFE or y0 < SAFE or x1 > W - SAFE or y1 > H - SAFE:
            raise ValueError(f"{f}: 안전 여백(64px) 밖 글자 {text!r} {x0, y0, x1, y1}")
        if group != "foot" and (x0 < CX0 - 6 or x1 > CX1 + 6 or y0 < PANEL[1] + 24 or y1 > PANEL[3] - 24):
            raise ValueError(f"{f}: 글자 칸 밖으로 나간 글자 {text!r} {x0, y0, x1, y1}")
    for i in range(len(log)):
        ti, gi, (a0, b0, a1, b1) = log[i]
        for j in range(i + 1, len(log)):
            tj, gj, (c0, d0, c1, d1) = log[j]
            if gi == gj and gi is not None:
                continue
            if a0 < c1 and c0 < a1 and b0 < d1 and d0 < b1:
                raise ValueError(f"{f}: 글자 겹침 {ti!r} / {tj!r}")


def render_card(spec, idx, fonts, layout):
    th = THEMES[spec["country"]]
    c = spec["cards"][idx]
    f = f"cards[{idx}]"
    ops = layout.card(c, f)
    img = _background(th)
    img.alpha_composite(_shapes_layer(ops))
    draw = ImageDraw.Draw(img)
    log = []

    def put(o):
        font = fonts.get(o["text"], o["role"], o["size"])
        x, anchor = o["x"], o["anchor"]
        if anchor == "ms":
            # 가운데 정렬은 잉크 기준: 줄 끝 「，」「。」의 빈 오른쪽 반 때문에 왼쪽으로 쏠려 보이지 않게
            bx0, _, bx1, _ = font.getbbox(o["text"], anchor="ls")
            x, anchor = x - (bx0 + bx1) / 2, "ls"
        xy = (round(x), round(o["y"]))
        draw.text(xy, o["text"], font=font, fill=o["fill"], anchor=anchor)
        log.append((o["text"], o["group"], draw.textbbox(xy, o["text"], font=font, anchor=anchor)))

    for o in ops:
        if o["op"] == "text":
            put(o)
    n = len(spec["cards"])
    put(T(CX1, FOOT_BASE, f"{idx + 1}/{n}", "meta", FOOT_SIZE, SUB, "rs", "foot"))
    if spec.get("handle"):
        put(T(CX0, FOOT_BASE, spec["handle"], "meta", FOOT_SIZE, SUB, "ls", "foot"))
    check_boxes(log, f)
    return img.convert("RGB")


def render(spec, out_dir, today=None):
    """spec(dict)을 검사·그려 out_dir에 쓴다. 한 장이라도 안 되면 아무것도 쓰지 않는다. (경로들, 경고들)."""
    clean, warnings = validate(spec, today)
    fonts = FontBook(THEMES[clean["country"]])
    layout = Layout(clean["country"], fonts)
    images = [render_card(clean, i, fonts, layout) for i in range(len(clean["cards"]))]
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, img in enumerate(images, 1):
        p = out / f"{clean['stem']}_{i}.png"
        img.save(p, optimize=True)
        paths.append(p)
    return paths, warnings


# ====================================================================== 자체 점검
SAMPLE_TW = {
    "country": "TW", "stem": "selfcheck_tw", "handle": "@yuting._066", "year": 2026,
    "cards": [
        {"kind": "cover", "title": "雙12 優惠整理", "sub": "12/8 更新・先存起來", "badge": "12/12"},
        {"kind": "item", "date": "12/9（三）12:00", "title": "台鐵春節車票開賣",
         "lines": ["官網・App 都可以訂", "一人最多 9 張"]},
        {"kind": "list", "title": "這週截止", "rows": [["12/10", "某某 買一送一"], ["12/12", "某某 8 折"]]},
        {"kind": "end", "text": "先存起來，要用的時候直接翻", "sub": "日期以官方公告為準"},
    ],
}
SAMPLE_JP = {
    "country": "JP", "stem": "selfcheck_jp", "handle": "@haru._81a",       # year 없음 → 기준일 이후 가장 가까운 날
    "cards": [
        {"kind": "cover", "title": "冬の値上げまとめ", "sub": "12月〜1月に変わるもの", "badge": "保存版"},
        {"kind": "item", "date": "12/15（火）", "title": "ポテトチップス 一部値上げ",
         "lines": ["内容量はそのまま", "コンビニ価格も変わる"]},
        {"kind": "list", "title": "1月から", "rows": [["1/1（金）", "はがき 85円→95円"], ["1/5", "冷凍食品 数%"]]},
        {"kind": "end", "text": "買い置きは早めに", "sub": "価格は各社の発表を確認"},
    ],
}


def selfcheck():
    import copy
    ref = dt.date(2026, 12, 2)                                       # 기준일을 고정해 언제 돌려도 같게
    with tempfile.TemporaryDirectory() as tmp:
        for sample in (SAMPLE_TW, SAMPLE_JP):
            paths, _ = render(sample, tmp, today=ref)
            assert len(paths) == len(sample["cards"]), paths
            for p in paths:
                with Image.open(p) as im:
                    assert im.size == (W, H), (p, im.size)

        def raises(spec, needle):
            try:
                render(spec, tmp, today=ref)
            except ValueError as e:
                assert needle in str(e), (needle, str(e))
                return
            raise AssertionError(f"ValueError가 나야 한다: {needle}")

        bad = copy.deepcopy(SAMPLE_TW)
        bad["cards"][0]["title"] = "這是一個非常非常長的標題" * 6
        raises(bad, "cards[0].title")
        bad = copy.deepcopy(SAMPLE_TW)
        bad["cards"][1]["date"] = "12/9（二）12:00"                 # 2026-12-09는 수요일
        raises(bad, "요일이 틀림")
        bad = copy.deepcopy(SAMPLE_JP)
        bad["cards"][2]["rows"][0][0] = "1/1(木)"                   # 반각 괄호도 바꿔서 대조
        raises(bad, "요일이 틀림")
        bad = copy.deepcopy(SAMPLE_TW)
        bad["cards"][1]["date"] = "12/9（水）"                       # 일본 요일 글자
        raises(bad, "요일 표기가 아니다")
        bad = copy.deepcopy(SAMPLE_TW)
        bad["cards"] = bad["cards"][1:]
        raises(bad, "cover")
        bad = copy.deepcopy(SAMPLE_TW)
        bad["cards"] = bad["cards"][:2]
        raises(bad, "3~7")
        bad = copy.deepcopy(SAMPLE_TW)
        bad["cards"][1]["lines"].append("詳情 https://example.com")
        raises(bad, "링크")
        bad = copy.deepcopy(SAMPLE_JP)
        bad["cards"][3]["sub"] = "PR"
        raises(bad, "광고")
        # 기본 해: 오늘 이후 가장 가까운 날
        assert resolve_date(1, 5, None, dt.date(2026, 12, 2)) == dt.date(2027, 1, 5)
        assert resolve_date(12, 9, None, dt.date(2026, 12, 2)) == dt.date(2026, 12, 9)
    # 줄 바꿈: 숫자·단위는 붙이고, 줄머리 금지 문자는 줄 앞에 오지 않는다
    fb = FontBook(THEMES["TW"])
    font = fb.get("一人最多 9 張", "body", 48)
    for w_ in range(120, 600, 20):
        for ln in wrap("一人最多 9 張，官網・App 都可以訂。", font, w_, 8) or []:
            assert ln[0] not in NO_START, ln
            assert not ln.endswith("9"), ln
    print("ok")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["selfcheck"] and len(argv) == 1:
        selfcheck()
        return 0
    if argv[:1] == ["render"] and len(argv) == 3:
        spec = json.loads(pathlib.Path(argv[1]).read_text(encoding="utf-8"))
        try:
            paths, warnings = render(spec, argv[2])
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        for w_ in warnings:
            print(f"warn: {w_}", file=sys.stderr)
        for p in paths:
            print(p)
        return 0
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())

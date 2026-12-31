#!/usr/bin/env python3
"""뉴스 계정 도구(2026-12-01~). 앱과 어울리는 화제 글을 올리고 홍보는 간간이 끼운다.
2026-12-31부터 회사 공식 계정을 나라마다 하나씩, 계정마다 하루 1개(news.json accounts. 계정 하나에 요일별로 나라를 바꾸는 week·countries 형태도 읽는다).

글을 고르고 쓰는 건 /news 스킬(사람 또는 news_daily.sh의 claude -p)이 한다. 이 파일은 그 앞뒤만 맡는다:
모으기 → 채울 자리 계산 → 초안 검사 → 예약(gate.py 통과 때만) → 성과 비교.

  python3 news.py collect [KR JP TW] [--no-threads]   후보 모으기 → ~/.cache/trace-news/<날짜>/<나라>.json + snap/
  python3 news.py due [--hours N]           앞으로 채울 자리(계정·나라·현지 시각·뉴스/홍보·언어). 기본 news.json lookahead_hours 안
  python3 news.py check <계정> <본문> [--at <현지 YYYY-MM-DDTHH:MM>] [--promo]   --at을 주면 그 칸의 나라로, 없으면 본문 폴더의 나라로 본다
  python3 news.py add <계정> <현지 YYYY-MM-DDTHH:MM> <본문> --topic 키 [--source URL …(여러 번)] --format 형식 [--cards trace/news/…png,…] (--cluster 후보ID | --evergreen | --promo 이미지,…) [--allow 낱말]
  python3 news.py probe <나라> "<검색어>"      그 소재가 지금 Threads에서 도는지(최근 글 좋아요). 판정 근거로 쓴다
  python3 news.py judge <나라>  < 줄마다 {"id","verdict":"pass|fail","fit":0~100,"reason","q"}   판정 기록 → news/judgments.jsonl
  python3 news.py outcome [--max N]          24~60시간 지난 판정의 소재를 다시 검색해 결과를 남긴다(~/.cache/trace-news/outcomes.jsonl)
  python3 news.py learn                     나간 글 조회수·판정 적중률(precision@k)·고칠 점 → research/news/learn.md
  python3 news.py cancel <본문>             아직 안 나간 예약을 지우고 기록에 취소로 남긴다
  python3 news.py report                    뉴스·홍보·기준값·대조 계정 비교 → research/news/report.md
  python3 news.py ship [-m 메시지]          뉴스 경로만 커밋해 main에 올린다(부딪히면 schedule.txt만 다시 맞춘다)
  python3 news.py cachedir                  캐시 폴더 경로. 환경변수 TRACE_NEWS_CACHE가 있으면 그 폴더, 없으면 ~/.cache/trace-news

지키는 것: robots.txt가 허용한 공개 RSS·목록만 읽는다. 한 사이트에 5초 간격. 막히면 그 소스만 건너뛴다(우회하지 않는다).
"""
import hashlib
import html
import json
import os
import re
import statistics
import subprocess
from collections import defaultdict
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from locale_lint import news_country

ROOT = Path(__file__).resolve().parent
CONF = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))
LOG = ROOT / "news" / "log.jsonl"
SCHEDULE = ROOT / "schedule.txt"
POSTED = ROOT / "posted.log"
CACHE = Path(os.environ.get("TRACE_NEWS_CACHE") or Path.home() / ".cache" / "trace-news").expanduser()   # news_radar.py와 같다
UA = "Mozilla/5.0 (compatible; trace-news/0.1)"
NEWS_DIR = "texts/trace/news/"      # 뉴스 글. 이 아래가 아니면 홍보로 센다
PROMO_DIR = "texts/trace/npromo/"   # 파일럿·대조 계정의 홍보 글
CARDS_DIR = "trace/news/"            # 뉴스 카드 그림(images/ 아래). news_cards.py가 만든 1080x1350만 받는다
CARDS_SIZE = (1080, 1350)
CARDS_CAPTION = 80                   # 카드 글의 본문(캡션) 상한 — 정보는 카드에, 글은 짧게(formats.md "카드")
CARDS_COUNTRIES = ("TW", "JP")       # KR은 캐러셀 효과 근거가 없다(12/02 조사)
MAX_CHARS = 500                      # Threads 본문 상한
WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")   # news.json week의 요일 키
# due는 veto_hours보다 이만큼 더 남은 칸만 낸다. 글 쓰는 동안(7~60분) veto_hours 안으로 들어온 칸은 올릴 때 관문
# (ops/news_ship_check.py)이 그 회차의 묶음을 통째로 거부하고, 다음 회차 창에도 안 잡혀 그날 글이 없어진다
WRITE_HOURS = 1

# 오너 결정(2026-12-01): 홍보 글에 광고 표기를 하지 않는다. 뉴스 글에도 넣지 않는다.
AD_LABEL = re.compile(r"(#?광고|#?협찬|#?유료광고|(?<![A-Za-z])#?PR(?![A-Za-z])|広告|プロモーション|#?廣告|業配|#ad(?![a-z])|sponsored)", re.I)
APP = re.compile(r"(apps\.apple\.com|trace|트레이스|トレース)", re.I)
# 본문·답글에서 링크나 다른 계정으로 눌릴 수 있는 것. 홍보 글의 우리 앱스토어 주소(APP_LINK)만 된다. add와 관문(ops/news_ship_check.py)이 check를 거쳐 같이 쓴다.
# 끝 이름이 소문자면 모두 도메인으로 보고, 대문자가 섞이면 도메인다운 것만 본다(Mr.Children·E.SUN·B.LEAGUE는 이름이다)
LINK = re.compile(r"""(?x)
    (?i:[a-z][a-z0-9+.-]*://|www\.)\S+                       # 주소, www.
  | (?i:xn--[a-z0-9])\S*                                     # 한글·한자 도메인의 속 이름
  | (?i:[a-z0-9-]+\.[a-z]{2,}/)\S*                           # 도메인/경로
  | [\w-]+\.(?:[a-z]{2,}|(?i:[a-z]{2}|com|net|org|info|biz|app|dev|xyz|top|shop|store|site|online|link|click|live|club))(?![A-Za-z0-9-])
  | [A-Za-z0-9-]{2,}\.[A-Z]{2,}(?![A-Za-z0-9-])              # EVIL.WORLD. 앞이 한 글자면 위 줄의 끝 이름만 본다
  | [A-Za-z0-9-]+[。．｡][A-Za-z0-9]\S*                        # 전각 마침표도 주소에서는 점이다
  | (?<!\d)(?<!\d\.)(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)(?:[:/]\S*)?   # 숫자 주소
  | @\S*                                                     # 다른 계정 부르기
""")
APP_LINK = re.compile(r"https://apps\.apple\.com/[\w/-]*id6503812022(\?[\w=&.-]*)?", re.A)
# 앱 링크를 다는 계정이라 이런 소재는 올리지 않는다(profile.md "올리지 않는 글"). 걸리면 --allow로 낱말을 밝혀야 넘어간다
BANNED = {
    "KR": ["사망", "숨진", "숨져", "살해", "살인", "참사", "열애", "이혼", "불륜", "대통령", "국회", "선거", "탄핵", "여당", "야당", "검찰"],
    "JP": ["死亡", "死去", "殺害", "殺人", "惨事", "熱愛", "離婚", "不倫", "首相", "選挙", "国会", "与党", "野党", "逮捕"],
    "TW": ["死亡", "身亡", "命案", "殺害", "車禍", "緋聞", "離婚", "外遇", "總統", "選舉", "立委", "藍綠", "罷免", "起訴"],
}


# ── 공통 ─────────────────────────────────────────────

def country_cfg(account, cc=None):
    """그 계정이 그 나라에 쓰는 설정 {country, lang, slots, …}. 나라 하나짜리(옛 형태)는 계정 설정이 곧 나라 설정이다."""
    cfg = CONF["accounts"][account]
    return {**cfg["countries"][cc], "country": cc} if "countries" in cfg else cfg


def cell(account, d):
    """그 날짜 칸의 나라 설정. 요일 배정(week)에 없는 요일은 쉬는 날이라 None."""
    cfg = CONF["accounts"][account]
    cc = cfg["week"].get(WEEK[d.weekday()]) if "countries" in cfg else cfg["country"]
    return country_cfg(account, cc) if cc else None


def tz(account, cc=None):
    """그 나라 칸의 시간대. 나라별 설정이 없으면(나라 하나짜리·대조·지난 계정) 계정 meta.txt."""
    z = CONF["accounts"].get(account, {}).get("countries", {}).get(cc, {}).get("tz")
    return ZoneInfo(z or (ROOT / "accounts" / account / "meta.txt").read_text(encoding="utf-8").split()[1])


def baseline(account, cc):
    """그 계정(나라)의 기준 조회수. 없으면 None — 비교를 건너뛴다."""
    cfg = CONF["accounts"].get(account) or CONF.get("past_accounts", {}).get(account) or {}
    return cfg.get("countries", {}).get(cc, cfg).get("baseline")


def per_day(d, account=None):
    """그 날짜의 하루 글 수: 전역 단계(ramp)와 계정 상한(per_day) 중 작은 쪽."""
    n = 0
    for step in CONF["ramp"]:
        if date.fromisoformat(step["from"]) <= d:
            n = step["per_day"]
    return min(n, CONF["accounts"].get(account, {}).get("per_day", n))


def start():
    return date.fromisoformat(CONF["ramp"][0]["from"])


def read_log():
    if not LOG.exists():
        return []
    return [json.loads(x) for x in LOG.read_text(encoding="utf-8").split("\n") if x.strip()]


def schedule_rows():
    """(utc, 계정, 본문, 나감 여부). 지운 줄·주석은 뺀다."""
    rows = []
    if SCHEDULE.exists():
        for line in SCHEDULE.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            f = line.split("\t")
            done = f[5] if len(f) > 5 else ""
            rows.append((f[0], f[1], f[2], "threads" in done))
    return rows


def posted_rows():
    """posted.log: utc 계정 플랫폼 id 본문."""
    rows = []
    if POSTED.exists():
        for line in POSTED.read_text(encoding="utf-8").splitlines():
            f = line.split("\t")
            if len(f) >= 5 and f[2] == "threads":
                rows.append((f[0], f[1], f[3], f[4]))
    return rows


def post_country(account, utc, tf, logged):
    """글의 나라: 뉴스 폴더 → 예약 기록(logged: 본문→나라) → 그 날짜 칸."""
    return (news_country(tf) or logged.get(tf)
            or (cell(account, datetime.fromisoformat(utc).astimezone(tz(account)).date()) or {}).get("country"))


def logged_countries():
    return {e["textfile"]: e["country"] for e in read_log() if e.get("country")}


def timeline(account):
    """파일럿 시작 뒤 이 계정의 글(나간 것 + 예약) 시간순: (utc, 본문, 'news'|'promo', 나라)."""
    since = datetime.combine(start(), datetime.min.time(), tz(account)).astimezone(timezone.utc)
    seen = {}
    for utc, a, _, tf in posted_rows():
        if a == account:
            seen[tf] = utc
    for utc, a, tf, _ in schedule_rows():
        if a == account:
            seen.setdefault(tf, utc)
    logged = logged_countries()
    out = [(u, tf, "news" if tf.startswith(NEWS_DIR) else "promo", post_country(account, u, tf, logged))
           for tf, u in seen.items() if datetime.fromisoformat(u) >= since]
    return sorted(out)


def jitter(account, d, slot):
    """같은 현지 시각이 사흘 이어지지 않게 날짜마다 ±25분 흔든다(gate.py 규칙). 같은 입력이면 같은 값."""
    h = int(hashlib.sha1(f"{account}{d}{slot}".encode()).hexdigest(), 16)
    hh, mm = map(int, slot.split(":"))
    return datetime(d.year, d.month, d.day, hh, mm) + timedelta(minutes=h % 51 - 25)


# ── 모으기 ───────────────────────────────────────────

_last_hit = {}


def get(url):
    host = urllib.parse.urlparse(url).netloc
    wait = 5 - (time.time() - _last_hit.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    _last_hit[host] = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def _text(el, *names):
    for n in names:
        x = el.find(n)
        if x is not None and (x.text or "").strip():
            return x.text.strip()
    return ""


def parse_feed(raw, src):
    """RSS 2.0·RDF 1.0·Atom을 같은 모양으로. 인기 지표가 있으면 signal에 싣는다."""
    raw = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", raw)   # 自由時報 피드에 \b가 섞여 온다
    root = ET.fromstring(raw)
    ns = {"rss1": "http://purl.org/rss/1.0/", "atom": "http://www.w3.org/2005/Atom",
          "dc": "http://purl.org/dc/elements/1.1/", "ht": "https://trends.google.com/trending/rss",
          "hatena": "http://www.hatena.ne.jp/info/xmlns#"}
    items = root.findall(".//item") or root.findall(".//rss1:item", ns) or root.findall(".//atom:entry", ns)
    out = []
    for it in items:
        title = _text(it, "title", "{http://purl.org/rss/1.0/}title", "{http://www.w3.org/2005/Atom}title")
        link = _text(it, "link", "{http://purl.org/rss/1.0/}link")
        if not link:
            a = it.find("{http://www.w3.org/2005/Atom}link")
            link = a.get("href") if a is not None else ""
        when = _text(it, "pubDate", "{http://purl.org/dc/elements/1.1/}date", "{http://www.w3.org/2005/Atom}updated")
        desc = "" if src.get("title_only") else re.sub(r"<[^>]+>", "", _text(
            it, "description", "{http://purl.org/rss/1.0/}description", "{http://www.w3.org/2005/Atom}summary"))[:200]
        row = {"source": src["name"], "title": html.unescape(title), "link": link, "time": when,
               "summary": html.unescape(desc)}
        bm = it.find("{http://www.hatena.ne.jp/info/xmlns#}bookmarkcount")
        if bm is not None:
            row["signal"] = f"북마크 {bm.text}"
        tr = it.find("{https://trends.google.com/trending/rss}approx_traffic")
        if tr is not None:
            row["signal"] = f"검색 {tr.text}"
            news = it.findall("{https://trends.google.com/trending/rss}news_item")
            row["related"] = [_text(n, "{https://trends.google.com/trending/rss}news_item_title") for n in news][:3]
        out.append(row)
    return out


def parse_ptt(raw, src):
    """PTT 목록: 추천 수(nrec)·제목·링크. 고정글(검색 표시 아래)은 뺀다."""
    html = raw.decode("utf-8", "replace").split('class="r-list-sep"')[0]
    out = []
    for m in re.finditer(r'<div class="nrec">(?:<span[^>]*>)?([^<]*)(?:</span>)?</div>.*?'
                         r'<div class="title">\s*(?:<a href="([^"]+)">([^<]+)</a>)?', html, re.S):
        rec, href, title = m.group(1).strip(), m.group(2), (m.group(3) or "").strip()
        if not href:
            continue
        out.append({"source": src["name"], "title": title, "link": "https://www.ptt.cc" + href,
                    "time": "", "summary": "", "signal": f"推 {rec or 0}"})
    return out


def signal_n(sig):
    """'북마크 211'·'推 85'·'推 爆'·'推 X3'·'검색 2000+' → 숫자. 없으면 None."""
    if not sig:
        return None
    if "爆" in sig:
        return 100
    m = re.search(r"(-?)X(\d+)", sig)
    if m:
        return -10 * int(m.group(2))
    m = re.search(r"([\d,]+)", sig)
    return int(m.group(1).replace(",", "")) if m else 0


def collect(countries, threads_too=True):
    """소스를 읽어 오늘 파일(<날짜>/<나라>.json, 마지막 값)과 스냅샷(snap/<나라>/<UTC>.json)에 쓴다.
    스냅샷이 쌓여야 news_radar가 오르는 속도를 잰다. threads_too=False면 Threads 검색은 건너뛴다(자주 도는 수집용)."""
    sys.path.insert(0, str(ROOT))
    import scout                     # Threads 로그아웃 검색(이 레포의 정찰과 같은 방식)
    day = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    outdir = CACHE / day
    outdir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M")
    for cc in countries:
        items, errors = [], []
        for src in CONF["sources"][cc]:
            try:
                raw = get(src["url"])
                items += parse_ptt(raw, src) if src.get("kind") == "ptt" else parse_feed(raw, src)
            except Exception as e:       # 막히거나 깨진 소스는 그 소스만 건너뛴다
                errors.append(f"{src['name']}: {e}")
        for it in items:
            it["n"] = signal_n(it.get("signal"))
        threads = []
        for q in (CONF["threads_keywords"][cc] if threads_too else []):
            try:
                posts = scout.parse(scout.fetch(q))
            except Exception as e:
                errors.append(f"threads {q}: {e}")
                posts = []
            recent = [p for p in posts if p["utc"] >= (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()]
            threads.append({"q": q, "top": [{k: p[k] for k in ("likes", "replies", "reposts", "kind", "utc", "user", "link")}
                                            | {"text": p["text"][:160]} for p in recent[:5]]})
            time.sleep(4)
        path = outdir / f"{cc}.json"
        doc = {"generated": datetime.now(timezone.utc).isoformat(), "country": cc,
               "items": items, "threads": threads, "errors": errors}
        if not threads_too and path.exists():     # 오늘 파일의 Threads 검색 결과는 마지막으로 잰 값을 남긴다
            doc["threads"] = json.loads(path.read_text(encoding="utf-8")).get("threads", [])
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        snap = CACHE / "snap" / cc
        snap.mkdir(parents=True, exist_ok=True)
        (snap / f"{stamp}.json").write_text(json.dumps({**doc, "threads": threads}, ensure_ascii=False), encoding="utf-8")
        for old in snap.glob("*.json"):           # 7일 넘은 스냅샷은 지운다
            if old.stem < (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y%m%dT%H%M"):
                old.unlink()
        print(f"{cc}: 기사 {len(items)}건 · 스레드 검색 {len(threads)}개 · 실패 {len(errors)} → {path}")
        for e in errors:
            print("   !", e)


# ── 자리 계산 ─────────────────────────────────────────

def due(now=None, hours=None):
    """빈 자리 가운데 예약 시각이 now + veto_hours(오너가 거를 시간) + WRITE_HOURS(글 쓰는 시간) 뒤이고 now + hours(소식이 묵지 않게) 안인 것.
    나라·언어·시간대·칸 시각은 날짜마다 그 칸의 나라로 정한다."""
    now = now or datetime.now(timezone.utc)
    earliest = now + timedelta(hours=CONF["veto_hours"] + WRITE_HOURS)
    latest = now + timedelta(hours=hours or CONF["lookahead_hours"])
    out = []
    for a in CONF["accounts"]:
        tl = timeline(a)
        today = now.astimezone(tz(a)).date()
        # 칸의 나라가 계정 시간대보다 늦을 수 있어 하루 앞부터 본다(지난 칸은 아래 earliest가 거른다)
        for d in (today + timedelta(days=i) for i in range(-1, (latest - now).days + 2)):
            n, cfg = per_day(d, a), cell(a, d)
            if not n or not cfg:
                continue
            z = tz(a, cfg["country"])
            taken = [datetime.fromisoformat(x[0]).astimezone(z) for x in tl
                     if datetime.fromisoformat(x[0]).astimezone(z).date() == d]
            need = n - len(taken)
            # 하루 1개인 주에는 아침·저녁을 날짜마다 번갈아 — 시간대 효과를 같이 본다
            slots = cfg["slots"] if n >= len(cfg["slots"]) else [cfg["slots"][d.toordinal() % len(cfg["slots"])]]
            for slot in slots:
                if need <= 0:
                    break
                t = jitter(a, d, slot).replace(tzinfo=z)
                if any(abs((t - x).total_seconds()) < 3 * 3600 for x in taken):
                    continue
                if not earliest <= t.astimezone(timezone.utc) <= latest:
                    continue
                out.append({"account": a, "country": cfg["country"], "lang": cfg["lang"],
                            "local": t.strftime("%Y-%m-%dT%H:%M"),
                            # 홍보 차례는 나라별로 센다. 계정으로 세면 일주일 = 7칸이라 홍보가 늘 같은 요일(같은 나라)에 걸린다
                            "kind": kind_next([x for x in tl if x[3] == cfg["country"]])})
                tl = tl + [(t.astimezone(timezone.utc).isoformat(), "(자리)", out[-1]["kind"], cfg["country"])]
                need -= 1
    return out


def kind_next(tl):
    """뉴스 promo_min_news개가 쌓인 뒤, 마지막 홍보 이후 뉴스가 promo_every-1개면 홍보 차례."""
    kinds = [x[2] for x in tl]
    if kinds.count("news") < CONF["promo_min_news"]:
        return "news"
    since = len(kinds) - 1 - kinds[::-1].index("promo") if "promo" in kinds else -1
    return "promo" if kinds[since + 1:].count("news") >= CONF["promo_every"] - 1 else "news"


# ── 검사 ─────────────────────────────────────────────

def formats(text=None):
    """research/news/formats.md의 쓸 수 있는 형식 키와 글자 상한.

    머리줄 `### \`key\` — 이름 (≤330자, JP ≤100자)` → {"key": {"*": 330, "JP": 100}}. 파일이 없으면 빈 dict(검사하지 않는다).
    """
    if text is None:
        f = ROOT / "research" / "news" / "formats.md"
        if not f.exists():
            return {}
        text = f.read_text(encoding="utf-8")
    out = {}
    for key, rest in re.findall(r"^### `([a-z0-9-]+)`(.*)$", text, re.M):
        out[key] = {(cc or "*"): int(n) for cc, n in re.findall(r"(?:(KR|JP|TW) )?≤(\d+)자", rest)}
    return out


def fmt_max(fmt, cc, known=None):
    lim = (known if known is not None else formats()).get(fmt) or {}
    return lim.get(cc, lim.get("*"))


def cards_errs(cc, cards):
    """뉴스 카드 그림 검사: 나라, 장 수, 경로, 크기. 기사 사진·캡처가 섞이지 않게 news_cards.py 출력만 받는다."""
    errs = []
    if cc not in CARDS_COUNTRIES:
        errs.append(f"{cc}은 카드 글을 쓰지 않는다(formats.md 카드: {'·'.join(CARDS_COUNTRIES)}만)")
    if not 3 <= len(cards) <= 7:
        errs.append(f"카드는 3~7장 — 지금 {len(cards)}장")
    for c in cards:
        if not c.startswith(CARDS_DIR) or not c.endswith(".png"):
            errs.append(f"카드는 images/{CARDS_DIR} 아래 news_cards.py가 만든 png만: {c}")
            continue
        f = ROOT / "images" / c
        if not f.exists():
            errs.append(f"카드 그림 없음: images/{c}")
            continue
        from PIL import Image
        with Image.open(f) as im:
            if im.size != CARDS_SIZE:
                errs.append(f"카드 크기 {im.size} — news_cards.py 출력({CARDS_SIZE[0]}x{CARDS_SIZE[1]})이 아니다: {c}")
    return errs


def sources_of(e):
    return set(e.get("sources") or ([e["source"]] if e.get("source") else []))


def cancelled_files(log=None):
    """마지막 기록이 취소인 본문(취소 뒤 다시 넣었으면 살아 있다)."""
    live = {}
    for e in log if log is not None else read_log():
        live[e["textfile"]] = e.get("status") != "cancelled"
    return {tf for tf, ok in live.items() if not ok}


def account_cfg(account, d=None, textfile=""):
    """글 하나에 쓸 나라 설정. 여러 나라 계정은 그 날짜(d)의 칸, 날짜를 모르면 본문 폴더의 나라(둘 다 없으면 빈 dict).
    대조 계정이면 짝 파일럿의 나라와 control_of, news.json에 없는 계정이면 None."""
    cfg = CONF["accounts"].get(account)
    if cfg and "countries" in cfg:
        cc = news_country(textfile)
        return (cell(account, d) if d else country_cfg(account, cc) if cc in cfg["countries"] else None) or {}
    if cfg:
        return cfg
    for pilot, cfg in CONF["accounts"].items():
        if cfg.get("control") == account:
            return {"country": cfg["country"], "lang": cfg["lang"], "control_of": pilot}
    return None


def link_errs(raw):
    """받지 않는 링크. 본문과 답글을 같이 본다."""
    wrong = [m.group(0) for m in LINK.finditer(raw) if not APP_LINK.fullmatch(m.group(0))]
    return [f"받지 않는 링크 {wrong[0][:80]} — 주소가 아니면 점 뒤를 띄우거나 바꿔 쓴다"] if wrong else []


def check(account, textfile, promo=False, topic=None, source=None, allow=(), fmt=None, cards=None, d=None):
    """d는 그 칸의 현지 날짜. 금지어·형식 길이·카드 가능 여부를 그 칸의 나라로 본다."""
    errs = []
    cfg = account_cfg(account, d, textfile)
    if cfg is None:
        return [f"news.json에 없는 계정: {account}"]
    cc = cfg.get("country")
    if d and not cc:
        return [f"{d:%m/%d}({WEEK[d.weekday()]})은 {account}가 쉬는 요일이다(news.json week)"]
    if not promo and not cc:
        return [f"{textfile}: 나라를 알 수 없다 — {NEWS_DIR}<나라 소문자>/ 아래에 두거나 --at으로 칸을 준다"]
    if cfg.get("control_of") and not promo:
        errs.append("대조 계정에는 뉴스를 올리지 않는다(홍보 짝 글만 --promo로)")
    raw = (ROOT / textfile).read_text(encoding="utf-8")
    body, _, reply = raw.partition("\n---\n")
    body, reply = body.strip(), reply.strip()
    if not body:
        errs.append("본문이 비었다")
    if len(body) > MAX_CHARS:
        errs.append(f"본문 {len(body)}자 — {MAX_CHARS}자 넘음")
    if AD_LABEL.search(raw):
        errs.append(f"광고 표기 낱말 '{AD_LABEL.search(raw).group(0)}' — 오너 결정으로 쓰지 않는다")
    errs += link_errs(raw)
    if body.count("#") > 1:
        errs.append("해시태그는 하나까지(Threads 주제 태그 1개)")
    if promo and not textfile.startswith(PROMO_DIR):
        errs.append(f"홍보 본문은 {PROMO_DIR} 아래에 둔다(뉴스와 갈라 세려고)")
    if promo and "countries" in CONF["accounts"].get(account, {}) and not reply:
        errs.append("여러 나라 계정이라 고정 답글이 없다 — 앱 링크 답글을 그 칸의 언어로 --- 아래에 직접 쓴다")
    if not promo:
        if not textfile.startswith(f"{NEWS_DIR}{cc.lower()}/"):
            errs.append(f"이 칸은 {cc}({cfg['lang']}) — 뉴스 본문은 {NEWS_DIR}{cc.lower()}/ 아래에 둔다: {textfile}")
        if APP.search(body) or APP.search(reply):
            errs.append("뉴스 글에 앱 이름·링크를 넣지 않는다")
        if reply.strip() != "noreply":   # 오너 결정 12/02: 출처 답글을 달지 않는다. 비우면 계정 고정 답글(앱 링크)이 붙는다
            errs.append("뉴스 글은 답글 없이 낸다 — --- 아래에 noreply 한 줄만(출처는 --source로 기록에만 남긴다)")
        if re.search(r"https?://", body):
            errs.append("뉴스 본문에 링크를 넣지 않는다")
        for w in BANNED[cc]:
            if w in body and w not in allow:
                errs.append(f"올리지 않는 소재 낱말 '{w}' — 정말 괜찮으면 --allow {w}")
        lim = fmt_max(fmt, cc) if fmt else None
        if cards:
            errs += cards_errs(cc, cards)
            if len(body) > CARDS_CAPTION:
                errs.append(f"카드 글의 본문은 {CARDS_CAPTION}자까지(정보는 카드에) — 지금 {len(body)}자")
        elif lim and len(body) > lim:
            errs.append(f"형식 {fmt}은 본문 {lim}자까지({cc}) — 지금 {len(body)}자. 줄인다(research/news/formats.md)")
    gap = timedelta(days=CONF["topic_gap_days"])
    cut = (datetime.now(timezone.utc) - gap).isoformat()
    gone = cancelled_files()
    for e in read_log():
        if e.get("status") == "cancelled" or e["textfile"] in gone or e["at"] < cut or (promo and e.get("kind") == "promo"):
            continue
        if topic and e.get("topic") == topic:
            errs.append(f"같은 소재 '{topic}'를 {e['account']}가 {CONF['topic_gap_days']}일 안에 썼다")
        mine = set(source if isinstance(source, (list, tuple)) else [source] if source else [])
        if mine & sources_of(e):
            errs.append(f"같은 출처를 {e['account']}가 {CONF['topic_gap_days']}일 안에 썼다")
    return errs


def gate_ok():
    """gate.py를 돌린다. 막히면 이유를 찍는다 — 예외로 죽으면 이유가 stderr에만 있다."""
    gate = subprocess.run([sys.executable, str(ROOT / "gate.py")], capture_output=True, text=True, cwd=ROOT)
    if gate.returncode:
        print(gate.stdout[-1500:])
        if gate.stderr.strip():
            print(gate.stderr[-1500:])
    return gate.returncode == 0


def add(account, local, textfile, topic, source=None, promo_images=None, allow=(), now=None, cluster=None, evergreen=False,
        owner=False, fmt=None, cards=None):
    now = now or datetime.now(timezone.utc)
    promo = promo_images is not None
    srcs = list(source) if isinstance(source, (list, tuple)) else [source] if source else []
    source = srcs[0] if srcs else None   # 정리형은 출처가 여럿 — 첫째는 source, 모두는 sources에 남긴다
    d = datetime.fromisoformat(local).date()
    cc = (account_cfg(account, d) or {}).get("country")      # 그 칸의 나라
    errs = check(account, textfile, promo, topic, srcs, allow, fmt, cards, d)
    if not cc:                       # 없는 계정·쉬는 요일. 나라를 모르면 시간대도 못 정한다
        print("\n".join(f"  ✗ {e}" for e in errs))
        return False
    if promo and cards:
        errs.append("홍보 글은 --promo 그림을 쓴다(--cards는 뉴스 글만)")
    picked = None
    if not promo:                    # 뉴스 글은 어디서 골랐는지 남겨야 배울 수 있다
        if cluster:
            import news_radar
            picked = news_radar.find(cc, cluster)
            if not picked:
                errs.append(f"후보표({news_radar.RANK}/)에 없는 cluster {cluster} — news_radar.py rank를 먼저 돌린다")
        elif not evergreen:
            errs.append("뉴스 글은 --cluster <후보ID>(후보표에서 고름)나 --evergreen(queue.md 상시 소재)을 단다")
        known = formats()
        if known and fmt not in known:
            errs.append(f"뉴스 글은 --format <형식 키>를 단다(research/news/formats.md): {', '.join(sorted(known))}")
    when = datetime.fromisoformat(local).replace(tzinfo=tz(account, cc)).astimezone(timezone.utc)
    if owner:                        # 오너가 세션에서 직접 "지금 올려"라고 한 글: 거를 시간은 생략, 발행 회차(:00·:30)까지 여유만
        if when < now + timedelta(minutes=10):
            errs.append("예약 시각이 10분 안 — 발행 회차에 못 맞춘다")
    elif when < now + timedelta(hours=CONF["veto_hours"]):
        errs.append(f"예약 시각이 {CONF['veto_hours']}시간 안 — 오너가 거를 시간을 둔다(오너가 세션에서 직접 요청했으면 --owner)")
    for img in promo_images or []:
        if not (ROOT / "images" / img).exists():
            errs.append(f"이미지 없음: images/{img}")
    if errs:
        for e in errs:
            print("  ✗", e)
        return False
    media = ",".join(promo_images) if promo else ",".join(cards) if cards else "text"
    line = "\t".join([when.isoformat(), account, textfile, media, "-"])
    before_sched = SCHEDULE.read_text(encoding="utf-8") if SCHEDULE.exists() else ""
    before_log = LOG.read_text(encoding="utf-8") if LOG.exists() else ""
    SCHEDULE.write_text(before_sched.rstrip("\n") + "\n" + line + "\n", encoding="utf-8")
    LOG.parent.mkdir(exist_ok=True)
    entry = {"at": now.isoformat(), "account": account, "country": cc,
             "when": when.isoformat(), "textfile": textfile, "topic": topic, "source": source,
             "kind": "promo" if promo else "news", "allow": list(allow)}
    if len(srcs) > 1:
        entry["sources"] = srcs
    if picked:
        entry["cluster"] = {k: picked[k] for k in ("id", "title", "score", "parts", "beat", "links")}
    if evergreen:
        entry["evergreen"] = True
    if owner:
        entry["owner"] = True
    if fmt:
        entry["format"] = fmt
    if cards:
        entry["media"] = "cards"
        entry["cards"] = list(cards)
    LOG.write_text(before_log + json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8")
    if not gate_ok():
        SCHEDULE.write_text(before_sched, encoding="utf-8")       # 되돌린다
        LOG.write_text(before_log, encoding="utf-8")
        print("  ✗ gate.py가 막았다 — 예약하지 않았다")
        return False
    print(f"예약: {account} {local} (현지) {textfile}")
    return True


def cancel(textfile):
    kept, hit = [], False
    for line in SCHEDULE.read_text(encoding="utf-8").splitlines():
        f = line.split("\t")
        if len(f) > 2 and f[2] == textfile and not line.startswith("#"):
            if "threads" in (f[5] if len(f) > 5 else ""):
                print("이미 나갔다 — 앱에서 직접 지워야 한다")
                return False
            hit = True
            continue
        kept.append(line)
    if not hit:
        print("예약에 없다")
        return False
    SCHEDULE.write_text("\n".join(kept) + "\n", encoding="utf-8")
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "textfile": textfile,
                             "status": "cancelled"}, ensure_ascii=False) + "\n")
    print("취소:", textfile)
    return True


# ── 올리기 ───────────────────────────────────────────

UNION = ["schedule.txt", "news/log.jsonl", "news/judgments.jsonl", "news/outcomes.jsonl"]
REGEN = ["research/news/learn.md", "research/news/report.md"]
SHIP_PATHS = ["schedule.txt", "news", "texts/trace/news", "texts/trace/npromo", "images/trace/npromo", "images/trace/news",
              "research/news"]
# 발행이 폴더의 마지막 글을 done/으로 옮기면 git이 폴더 이름이 바뀐 것으로 보고 새 글까지 done/으로 옮기려다 부딪힌다. 그 추측을 끈다
REBASE = ("-c", "merge.directoryRenames=false", "-c", "core.editor=true", "rebase")
TRAILER = "\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"


def git(*a):
    return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True)


def ship(msg, tries=5):
    """뉴스 경로만 커밋해 main에 올린다. 밀려서 부딪히면:
    - 줄 단위 추가 파일(UNION: schedule.txt·news/*.jsonl)은 저쪽 판에 우리가 더한 줄만 다시 붙인다.
    - 매번 새로 만드는 보고서(REGEN)는 우리 판을 쓴다.
    - 나머지 research/news/*.md(소재 목록·상태 메모)는 저쪽 판을 쓴다. 우리가 고친 메모는 버려진다 — 예약을 잃는 것보다 낫다.
    - 그 밖의 파일이 부딪히면 멈춘다(덮어쓰지 않는다)."""
    paths = [p for p in SHIP_PATHS if (ROOT / p).exists()]
    git("add", "--", *paths)
    if git("diff", "--cached", "--quiet").returncode == 0:
        print("올릴 변경 없음")
        return True
    added = {f: [x[1:] for x in git("diff", "--cached", "-U0", "--", f).stdout.split("\n")
                 if x.startswith("+") and not x.startswith("+++")] for f in UNION}
    if git("commit", "-q", "-m", msg + TRAILER).returncode:
        print("커밋 실패")
        return False
    mine = git("rev-parse", "HEAD").stdout.strip()
    for _ in range(tries):
        if git("push", "-q", "origin", "HEAD:main").returncode == 0:
            print("푸시:", git("rev-parse", "--short", "HEAD").stdout.strip())
            return True
        git("fetch", "-q", "origin")
        r = git(*REBASE, "--autostash", "origin/main")
        while r.returncode:
            stuck = git("diff", "--name-only", "--diff-filter=U").stdout.split()
            notes = [f for f in stuck if f.startswith("research/news/") and f.endswith(".md") and f not in REGEN]
            other = [f for f in stuck if f not in UNION and f not in REGEN and f not in notes]
            if not stuck or other:
                git("rebase", "--abort")
                print("부딪힌 파일:", other or stuck, "— 손으로 풀어야 한다. 커밋은 로컬에 남았다(판정은 캐시에도 있다)")
                return False
            for f in stuck:
                if f in notes:
                    print("부딪혀서 저쪽 판을 썼다:", f)
                    if git("checkout", "origin/main", "--", f).returncode:      # 저쪽이 지운 파일
                        git("rm", "-q", "-f", "--", f)
                    continue
                if f in REGEN:
                    (ROOT / f).write_text(git("show", f"{mine}:{f}").stdout, encoding="utf-8")
                else:
                    theirs = git("show", f"origin/main:{f}").stdout.rstrip("\n").split("\n")
                    have = set(theirs)
                    (ROOT / f).write_text("\n".join(theirs + [x for x in added[f] if x not in have]) + "\n", encoding="utf-8")
                git("add", f)
            r = git(*REBASE, "--continue")
        if not gate_ok():
            print("다시 맞춘 뒤 gate.py가 막았다 — 푸시하지 않았다")
            return False
    print("푸시 실패(재시도 끝)")
    return False


# ── 알림 ─────────────────────────────────────────────

def since(utc):
    """utc 뒤에 add한 예약: 오너 알림용 한 줄씩."""
    out = []
    for e in read_log():
        if e["at"] < utc or "account" not in e:
            continue
        local = datetime.fromisoformat(e["when"]).astimezone(tz(e["account"], e.get("country")))
        tf = ROOT / e["textfile"]
        first = tf.read_text(encoding="utf-8").strip().splitlines()[0][:60] if tf.exists() else "(본문 없음)"
        out.append(f"- {e['account']} {e.get('country', '')} {local:%m/%d %H:%M} 현지 [{e['kind']}] {first}  ← `{e['textfile']}`")
    return out


def posted_since(hours):
    """최근 hours시간에 나간 파일럿·대조 계정 글. 링크는 대시보드 수집분에 있으면 붙인다."""
    accts = set(CONF["accounts"]) | {c["control"] for c in CONF["accounts"].values() if c.get("control")}
    links = {}
    for f in ROOT.glob("dashboard*.json"):
        try:
            links |= {p["id"]: p.get("link") for p in json.loads(f.read_text(encoding="utf-8")).get("posts", [])}
        except (ValueError, KeyError):
            continue
    cut = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    return [f"- {a} {tf}  {links.get(pid) or 'https://www.threads.com/@' + a}"
            for utc, a, pid, tf in posted_rows() if a in accts and utc >= cut]


# ── 성과 비교 ─────────────────────────────────────────

def views_by_id():
    out = {}
    for f in ROOT.glob("dashboard*.json"):
        try:
            for p in json.loads(f.read_text(encoding="utf-8")).get("posts", []):
                out[p["id"]] = p.get("views")
        except (ValueError, KeyError):
            continue
    return out


# ── 판정·결과·배우기 ───────────────────────────────────

JUDGE = ROOT / "news" / "judgments.jsonl"
OUTCOMES = ROOT / "news" / "outcomes.jsonl"            # 커밋되는 사본(learn이 캐시에서 합친다)
OUT_CACHE = CACHE / "outcomes.jsonl"                   # 2시간 수집이 쓰는 곳(작업 트리는 매번 초기화된다)
JUDGE_CACHE = CACHE / "judgments.jsonl"                # 판정 캐시 사본


def jsonl(path):
    return [json.loads(x) for x in (path.read_text(encoding="utf-8").split("\n") if path.exists() else []) if x.strip()]   # splitlines는 본문 속 U+2028에서도 자른다


def probe(cc, q, since=None, quiet=False, kind="judge"):
    """Threads 로그아웃 검색. since(UTC) 뒤의 글만 센다(기본 7일)."""
    sys.path.insert(0, str(ROOT))
    import scout
    since = since or datetime.now(timezone.utc) - timedelta(days=7)
    posts = [p for p in scout.parse(scout.fetch(q)) if p["utc"] >= since.isoformat()]
    posts.sort(key=lambda p: -(p["likes"] or 0))
    res = {"q": q, "country": cc, "kind": kind, "at": datetime.now(timezone.utc).isoformat(), "n": len(posts),
           "max_likes": max([p["likes"] or 0 for p in posts], default=0),
           "top": [{"likes": p["likes"], "replies": p["replies"], "utc": p["utc"], "link": p["link"], "text": p["text"][:80]}
                   for p in posts[:3]]}
    (CACHE / "probe").mkdir(parents=True, exist_ok=True)
    with open(CACHE / "probe" / f"{datetime.now(timezone.utc):%Y-%m-%d}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(res, ensure_ascii=False) + "\n")
    if not quiet:
        print(f"{q}: 최근 글 {res['n']}개 · 최고 좋아요 {res['max_likes']}")
        for p in res["top"]:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(p["utc"])).total_seconds() / 3600
            print(f"  ♥{p['likes']} 💬{p['replies']} {age:.0f}시간 전 {p['text']}")
    return res


def judge(cc, lines):
    """후보표 판정을 기록한다. 고른 것과 안 고른 것을 다 남긴다(배우기의 재료)."""
    import news_radar
    now = datetime.now(timezone.utc)
    probes = {}                       # 이번 판정 앞 6시간 안의 판정용 probe만(결과 확인 probe는 섞지 않는다)
    for d in (now - timedelta(days=1), now):
        for r in jsonl(CACHE / "probe" / f"{d:%Y-%m-%d}.jsonl"):
            if r.get("kind", "judge") == "judge" and r["at"] >= (now - timedelta(hours=6)).isoformat():
                probes[r["q"]] = r["max_likes"]
    out, errs = [], []
    for x in lines:
        if not x.strip():
            continue
        j = json.loads(x)
        c = news_radar.find(cc, j.get("id"))
        if not c:
            errs.append(f"후보표(최근 3일)에 없는 id {j.get('id')}")
        elif j.get("verdict") not in ("pass", "fail") or not str(j.get("reason", "")).strip() or not isinstance(j.get("fit"), int):
            errs.append(f"{j.get('id')}: verdict(pass|fail)·fit(정수)·reason이 다 있어야 한다")
        elif not str(j.get("q") or "").strip():
            errs.append(f"{j.get('id')}: q(그 소식에만 있는 가장 좁은 검색어)가 있어야 한다 — 탈락도 결과를 재야 평가가 기운다")
        else:
            out.append({"at": now.isoformat(), "country": cc, "rank_at": c["rank_at"],
                        "id": c["id"], "title": c["title"], "score": c["score"], "parts": c["parts"], "beat": c["beat"],
                        "verdict": j["verdict"], "fit": j["fit"], "reason": j["reason"].strip(),
                        "q": (j.get("q") or "").strip() or None, "probe_likes": probes.get((j.get("q") or "").strip())})
    for e in errs:
        print("  ✗", e)
    if errs:
        return False
    JUDGE.parent.mkdir(exist_ok=True)
    JUDGE_CACHE.parent.mkdir(parents=True, exist_ok=True)
    for path in (JUDGE, JUDGE_CACHE):  # 캐시 사본: 올리기가 실패해 작업 트리가 초기화돼도 learn이 되살린다
        with open(path, "a", encoding="utf-8") as f:
            for r in out:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{cc} 판정 {len(out)}건 기록(통과 {sum(r['verdict'] == 'pass' for r in out)})")
    return True


def outcome(max_n=8, now=None):
    """판정 24~60시간 뒤 그 소재를 Threads에서 다시 검색해 터졌는지 남긴다. 2시간 수집이 부른다."""
    now = now or datetime.now(timezone.utc)
    done = {(r["id"], r["q"]) for r in jsonl(OUT_CACHE) + jsonl(OUTCOMES)}
    first = {}
    for j in all_judgments():         # 같은 (id, q)를 여러 번 판정했으면 첫 판정 기준으로 한 번만 잰다
        if j.get("q"):
            first.setdefault((j["id"], j["q"]), j)
    todo = [j for k, j in first.items() if k not in done
            and now - timedelta(hours=60) <= datetime.fromisoformat(j["at"]) <= now - timedelta(hours=24)]
    seen = set()
    for j in todo[:max_n]:
        if (j["id"], j["q"]) in seen:
            continue
        seen.add((j["id"], j["q"]))
        try:
            # 판정 뒤에 올라온 글만 센다("이미 뜨거웠나"가 아니라 "그 뒤 떴나")
            r = probe(j["country"], j["q"], since=datetime.fromisoformat(j["at"]), quiet=True, kind="outcome")
        except Exception as e:
            print("  ! 검색 실패", j["q"], e)
            break                     # 막히면 이번 회차는 멈춘다(다음 회차에 다시)
        OUT_CACHE.parent.mkdir(parents=True, exist_ok=True)
        with open(OUT_CACHE, "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": j["id"], "q": j["q"], "country": j["country"], "judged_at": j["at"],
                                "at": r["at"], "n": r["n"], "max_likes": r["max_likes"]}, ensure_ascii=False) + "\n")
        time.sleep(4)
    print(f"결과 확인 {len(seen)}건")


def all_judgments():
    """커밋 사본 + 캐시 사본(같은 판정은 한 번)."""
    seen, out = set(), []
    for j in jsonl(JUDGE) + jsonl(JUDGE_CACHE):
        k = (j["at"], j["id"])
        if k not in seen:
            seen.add(k)
            out.append(j)
    return sorted(out, key=lambda j: j["at"])


def spearman(xs, ys):
    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(v):
            j = i
            while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2
            i = j + 1
        return r
    if len(xs) < 3:
        return None
    rx, ry = ranks(xs), ranks(ys)
    mx, my = statistics.mean(rx), statistics.mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return num / den if den else None


def judged_eval(judgments, outcomes, hit_likes, k=3):
    """나라 하나의 판정 평가. 반환: dict(n, base, prec_pass, lift, p_at_k, rho_score, rho_fit)"""
    res = {(o["id"], o["q"]): o["max_likes"] for o in outcomes}
    rows, seen = [], set()
    for j in sorted(judgments, key=lambda j: j["at"]):      # 같은 (id, q)는 첫 판정 하나만
        key = (j["id"], j.get("q"))
        if j.get("q") and key in res and key not in seen:
            seen.add(key)
            rows.append((j, res[key]))
    if not rows:
        return {"n": 0, "n_fail": 0}
    hit = lambda likes: likes >= hit_likes
    base = sum(hit(l) for _, l in rows) / len(rows)
    passed = [(j, l) for j, l in rows if j["verdict"] == "pass"]
    n_fail = len(rows) - len(passed)
    prec = sum(hit(l) for _, l in passed) / len(passed) if passed else None
    runs = defaultdict(list)
    for j, l in rows:
        runs[j["rank_at"]].append((j, l))
    topk = [x for r in runs.values() for x in sorted(r, key=lambda t: -t[0]["fit"])[:k]]
    pk = sum(hit(l) for _, l in topk) / len(topk)
    return {"n": len(rows), "n_fail": n_fail, "base": base, "prec_pass": prec,
            "lift": (prec / base) if prec is not None and base and n_fail else None,
            "p_at_k": pk, "rho_score": spearman([j["score"] for j, _ in rows], [l for _, l in rows]),
            "rho_fit": spearman([j["fit"] for j, _ in rows], [l for _, l in rows])}


def learn():
    """캐시의 결과를 커밋 사본에 합치고, 나간 글·판정 성적과 고칠 점을 research/news/learn.md에 쓴다."""
    have_j = {(j["at"], j["id"]) for j in jsonl(JUDGE)}
    lost = [j for j in jsonl(JUDGE_CACHE) if (j["at"], j["id"]) not in have_j]
    if lost:                          # 올리기 실패로 작업 트리에서 사라진 판정을 되살린다
        JUDGE.parent.mkdir(exist_ok=True)
        with open(JUDGE, "a", encoding="utf-8") as f:
            for j in lost:
                f.write(json.dumps(j, ensure_ascii=False) + "\n")
    have = {(r["id"], r["q"]) for r in jsonl(OUTCOMES)}
    new = [r for r in jsonl(OUT_CACHE) if (r["id"], r["q"]) not in have]
    if new:
        OUTCOMES.parent.mkdir(exist_ok=True)
        with open(OUTCOMES, "a", encoding="utf-8") as f:
            for r in new:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    outcomes, judgments, log = jsonl(OUTCOMES), all_judgments(), jsonl(LOG)
    v = views_by_id()
    pid_of = {tf: pid for _, _, pid, tf in posted_rows()}
    cancelled = cancelled_files(log)
    adds = [e for e in log if "account" in e and e["textfile"] not in cancelled]
    fit_of = {j["id"]: j["fit"] for j in judgments}
    md = ["# 뉴스 계정 배우기", "", f"갱신 {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. news.py learn이 만든다. "
          "조회수는 dashboard*.json 수집분이라 막 나간 글은 낮다.", "", "## 나간 글", "",
          "| 나간 시각(UTC) | 계정 | 나라 | 종류 | 소재(beat) | 형식 | 후보 점수 | 판정 fit | 조회 | 기준 배수 |", "|---|---|---|---|---|---|---|---|---|---|"]
    by_beat, by_slot, by_fmt = defaultdict(list), defaultdict(list), defaultdict(list)
    no_base = defaultdict(int)         # 기준값이 없어 배수 비교에서 뺀 뉴스 글 수
    for e in adds:
        pid = pid_of.get(e["textfile"])
        if not pid:
            continue
        views = v.get(pid)
        cc = e["country"]
        base = baseline(e["account"], cc)
        c = e.get("cluster") or {}
        beat = c.get("beat") or ("상시" if e.get("evergreen") else e["kind"])
        mult = f"{views / base:.1f}" if views is not None and base else "-"
        fmt_key = (e.get("format") or "-") + ("+카드" if e.get("media") == "cards" else "")
        md.append(f"| {e['when'][:16]} | {e['account']} | {cc} | {e['kind']} | {beat} | {fmt_key} | {c.get('score', '-')} | "
                  f"{fit_of.get(c.get('id'), '-')} | {views if views is not None else '-'} | {mult} |")
        if e["kind"] == "news" and not base:
            no_base[f"{e['account']} {cc}"] += 1
        elif views is not None and e["kind"] == "news":
            by_beat[(cc, beat)].append(views / base)
            by_fmt[(cc, fmt_key)].append(views / base)
            hour = datetime.fromisoformat(e["when"]).astimezone(tz(e["account"], cc)).hour
            by_slot[(cc, "아침" if hour < 14 else "저녁")].append(views / base)
    md += ["", "## 소재별·형식별·시간대별(뉴스 글, 기준값 배수의 중앙값)", ""]
    for name, d in (("소재", by_beat), ("형식", by_fmt), ("시간대", by_slot)):
        for (cc, b), xs in sorted(d.items()):
            md.append(f"- {cc} {name} {b}: {len(xs)}개, 중앙값 {statistics.median(xs):.1f}배")
    skipped = ", ".join(f"{k} {n}개" for k, n in sorted(no_base.items()))
    if skipped:
        md.append(f"- 기준값(news.json baseline)이 없어 배수 비교에서 뺀 글: {skipped}. 조회수는 위 표에 있다")
    md += ["", "## 판정 적중(Threads에서 그 소재가 터졌나)", "",
           "판정 24~60시간 뒤 같은 검색어로 다시 찾아, 최고 좋아요가 나라별 기준(news.json outcome_hit_likes) 이상이면 터짐으로 센다. "
           "precision@3은 회차마다 fit 상위 3개 중 터진 비율, lift는 통과 판정의 적중률 ÷ 전체 적중률, ρ는 순위 상관이다.", "",
           "| 나라 | 결과 있는 판정 | 전체 적중률 | 통과 적중률 | lift | precision@3 | ρ(후보 점수) | ρ(fit) |", "|---|---|---|---|---|---|---|---|"]
    f = lambda x, p=False: "-" if x is None else (f"{x:.0%}" if p else f"{x:.2f}")
    evals = {}
    for cc in CONF["sources"]:
        r = judged_eval([j for j in judgments if j["country"] == cc], outcomes, CONF["outcome_hit_likes"][cc])
        evals[cc] = r
        if r["n"]:
            md.append(f"| {cc} | {r['n']} | {f(r['base'], 1)} | {f(r['prec_pass'], 1)} | {f(r['lift'])} | {f(r['p_at_k'], 1)} | "
                      f"{f(r['rho_score'])} | {f(r['rho_fit'])} |")
        else:
            md.append(f"| {cc} | 0 | - | - | - | - | - | - |")
    md += ["", "## 오너가 뺀 글(거부 라벨)", ""]
    md += [f"- {e['at'][:16]} {e['textfile']}" for e in log if e.get("status") == "cancelled"] or ["- 없음"]
    md += ["", "## 고칠 점 제안(자동)", ""]
    tips = []
    for (cc, b), xs in sorted(by_beat.items()):
        if len(xs) >= 3 and statistics.median(xs) < 2:
            tips.append(f"{cc} 소재 {b}: {len(xs)}개 중앙값 {statistics.median(xs):.1f}배 — 줄이거나 쓰는 법을 바꾼다")
        if len(xs) >= 2 and statistics.median(xs) >= 5:
            tips.append(f"{cc} 소재 {b}: {len(xs)}개 중앙값 {statistics.median(xs):.1f}배 — 늘린다(news.json beats 가중치↑)")
    for cc, r in evals.items():
        if r["n"] >= 15 and r["n_fail"] >= 5 and r.get("lift") is not None and r["lift"] <= 1.1:
            tips.append(f"{cc} 판정: 통과 적중률이 전체와 다르지 않다(lift {r['lift']:.2f}) — profile 고르는 법을 다시 본다")
        if r["n"] >= 15 and r.get("rho_score") is not None and r["rho_score"] < 0.1:
            tips.append(f"{cc} 후보 점수가 결과와 상관이 없다(ρ {r['rho_score']:.2f}) — news_radar 가중치를 다시 본다")
    md += [f"- {t}" for t in tips] or ["- 아직 근거가 모자란다(소재별 3개·판정 결과 15개부터 제안한다)"]
    out = ROOT / "research" / "news" / "learn.md"
    out.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"learn: 판정 {len(lost)}건·결과 {len(new)}건 되살림/합침 · 판정 {len(judgments)}건 · 제안 {len(tips)}건 → {out.relative_to(ROOT)}")
    if skipped:
        print(f"learn: 기준값이 없어 배수 비교를 건너뜀 — {skipped}")


def report():
    v = views_by_id()
    rows = ["# 뉴스 계정 파일럿 성과", "",
            f"갱신 {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC · 판정일 {CONF['judge_on']} · "
            "조회수는 dashboard*.json 수집분(글마다 나이가 달라 막 나간 글은 낮다)", "",
            "| 계정 | 구분 | 기준(이전 30일 중앙값) | 뉴스 글 수 | 뉴스 중앙값 | 홍보 글 수 | 홍보 중앙값 | 뉴스/기준 |",
            "|---|---|---|---|---|---|---|---|"]
    since = start().isoformat()
    logged = logged_countries()
    skipped, compared = [], False      # 기준값·대조가 없어 비교를 건너뛴 줄 / 둘 다 있어 판정할 수 있는 줄이 있나
    past = {a: c for a, c in CONF.get("past_accounts", {}).items() if a not in CONF["accounts"]}     # 지난 계정의 집계도 계속 보여 준다
    for a, conf in {**CONF["accounts"], **past}.items():
        multi = "countries" in conf
        for cfg in [country_cfg(a, cc) for cc in conf["countries"]] if multi else [conf]:
            cc = cfg["country"]
            name = f"{a} {cc}" if multi else a
            lacks = [label for label, x in (("기준값", baseline(a, cc)), ("대조 계정", cfg.get("control"))) if not x]
            if lacks:
                skipped.append(f"{name}({'·'.join(lacks)} 없음)")
            compared |= not lacks
            for acc, role in ((a, "뉴스"), (cfg.get("control"), "대조")):
                if not acc:
                    continue
                news, promo = [], []
                for utc, who, pid, tf in posted_rows():
                    if who != acc or utc < since or v.get(pid) is None:
                        continue
                    if multi and post_country(a, utc, tf, logged) != cc:
                        continue
                    (news if tf.startswith(NEWS_DIR) else promo).append(v[pid])
                med = lambda xs: statistics.median(xs) if xs else None
                base = baseline(a, cc) if role == "뉴스" else None
                ratio = f"{med(news) / base:.1f}배" if news and base else "-"
                rows.append(f"| {name if role == '뉴스' else acc} | {role} | {base or '-'} | {len(news)} | {med(news) or '-'} | "
                            f"{len(promo)} | {med(promo) or '-'} | {ratio} |")
    if skipped:
        rows += ["", "비교를 건너뜀: " + ", ".join(skipped)]
    if compared:
        rows += ["", "판정(12/17): 뉴스 중앙값이 기준의 5배를 넘고, 그 뒤 홍보 글이 대조 계정의 홍보 글보다 높으면 계속한다. "
                 "둘 다 아니면 접는다. 하나만이면 소재·시각을 바꿔 1주 더."]
    out = ROOT / "research" / "news" / "report.md"
    out.write_text("\n".join(rows) + "\n", encoding="utf-8")
    print("\n".join(rows))


# ── 자체 시험 ─────────────────────────────────────────

def _selfcheck_week():
    """요일별 나라 계정과 나라 하나 계정. 실제 예약·기록·계정 설정과 섞이지 않게 임시 폴더와 아래 설정으로 본다."""
    import tempfile
    global ROOT, CONF, SCHEDULE, POSTED, LOG
    saved = ROOT, CONF, SCHEDULE, POSTED, LOG
    a, monday = "trace.app_official", date(2027, 1, 4)
    by_week = {"per_day": 1, "week": {"mon": "TW", "tue": "JP", "wed": "KR", "thu": "TW", "fri": "JP", "sat": "TW", "sun": "KR"},
               "countries": {"KR": {"lang": "ko", "tz": "Asia/Seoul", "slots": ["07:40", "19:10"]},
                             "JP": {"lang": "ja", "tz": "Asia/Tokyo", "slots": ["07:20", "21:10"]},
                             "TW": {"lang": "zh-TW", "tz": "Asia/Taipei", "slots": ["08:10", "20:40"]}}}
    try:
        CONF = {**CONF, "accounts": {a: by_week}}
        with tempfile.TemporaryDirectory() as tmp:
            ROOT = Path(tmp)
            SCHEDULE, POSTED, LOG = ROOT / "schedule.txt", ROOT / "posted.log", ROOT / "log.jsonl"
            meta = ROOT / "accounts" / a / "meta.txt"
            meta.parent.mkdir(parents=True)
            meta.write_text("KR Asia/Seoul", encoding="utf-8")
            week = lambda out: [s for s in out if "2027-01-04" <= s["local"][:10] <= "2027-01-10"]
            sunday = datetime(2027, 1, 3, tzinfo=timezone.utc)

            # 일주일: 월 TW · 화 JP · 수 KR · 목 TW · 금 JP · 토 TW · 일 KR, 하루 1개(전역 ramp는 2)
            assert per_day(monday) == 2 and per_day(monday, a) == 1
            got = week(due(now=sunday, hours=24 * 9))
            assert [s["country"] for s in got] == ["TW", "JP", "KR", "TW", "JP", "TW", "KR"], got
            assert [s["lang"] for s in got] == ["zh-TW", "ja", "ko", "zh-TW", "ja", "zh-TW", "ko"], got
            assert [s["local"][:10] for s in got] == [str(monday + timedelta(days=i)) for i in range(7)], got
            for s in got:                               # 그 칸 나라의 slots 시각(±25분)
                slots = [datetime.fromisoformat(f"{s['local'][:10]}T{x}") for x in country_cfg(a, s["country"])["slots"]]
                assert any(abs((datetime.fromisoformat(s["local"]) - x).total_seconds()) <= 25 * 60 for x in slots), s
            assert str(tz(a, "TW")) == "Asia/Taipei" and str(tz(a, "JP")) == "Asia/Tokyo" and str(tz(a)) == "Asia/Seoul"

            # 이미 예약된 날은 비지 않는다. 그 칸의 현지 날짜로 센다(대만 월요일 20:40 = 12:40 UTC)
            SCHEDULE.write_text(f"2027-01-04T12:40:00+00:00\t{a}\t{NEWS_DIR}tw/x.txt\ttext\t-\n", encoding="utf-8")
            assert [s["local"][:10] for s in week(due(now=sunday, hours=24 * 9))][0] == "2027-01-05"

            # 홍보 차례는 나라별: 대만 뉴스 6개가 쌓이면 대만 칸만 홍보
            SCHEDULE.write_text("".join(f"2026-12-{d:02}T12:40:00+00:00\t{a}\t{NEWS_DIR}tw/{d}.txt\ttext\t-\n"
                                        for d in range(14, 20)), encoding="utf-8")
            kinds = {}
            for s in week(due(now=sunday, hours=24 * 9)):
                kinds.setdefault(s["country"], s["kind"])
            assert kinds == {"TW": "promo", "JP": "news", "KR": "news"}, kinds

            # 검사: 나라는 칸(날짜), 날짜가 없으면 본문 폴더로 정한다
            for cc, body in (("jp", "首相"), ("tw", "總統"), ("kr", "대통령")):
                p = ROOT / NEWS_DIR / cc / "x.txt"
                p.parent.mkdir(parents=True)
                p.write_text(body + "\n---\nnoreply\n", encoding="utf-8")
            jp = NEWS_DIR + "jp/x.txt"
            assert any("首相" in e for e in check(a, jp)) and check(a, jp, allow=("首相",)) == []
            assert any("總統" in e for e in check(a, NEWS_DIR + "tw/x.txt")) and any("대통령" in e for e in check(a, NEWS_DIR + "kr/x.txt"))
            assert check(a, jp, allow=("首相",), d=date(2027, 1, 5)) == []                    # 화요일 = 일본
            assert any("이 칸은 TW" in e for e in check(a, jp, allow=("首相",), d=monday))    # 월요일 = 대만
            assert any("KR은 카드" in e for e in check(a, NEWS_DIR + "kr/x.txt", cards=["x.png"] * 3))
            p = ROOT / PROMO_DIR / "x.txt"
            p.parent.mkdir(parents=True)
            p.write_text("本文", encoding="utf-8")
            assert any("고정 답글이 없다" in e for e in check(a, PROMO_DIR + "x.txt", promo=True, d=monday))
            p.write_text("本文\n---\nT.ME\n", encoding="utf-8")                             # 본문도 답글도, 홍보 글도 본다
            assert any("받지 않는 링크 T.ME" in e for e in check(a, PROMO_DIR + "x.txt", promo=True, d=monday))

            # 기준값·대조가 없어도 죽지 않는다
            assert baseline(a, "TW") is None and account_cfg("nobody") is None and posted_since(12) == []

            # 옛 형태: 계정 하나에 나라 하나. 시간대는 meta.txt, 하루 글 수는 ramp 그대로
            SCHEDULE.unlink()
            old = {"country": "TW", "lang": "zh-TW", "control": "pair", "baseline": 44, "slots": ["08:10", "20:40"]}
            CONF = {**CONF, "accounts": {a: old}}
            meta.write_text("TW Asia/Taipei", encoding="utf-8")
            got = week(due(now=sunday, hours=24 * 9))
            assert len(got) == 14 and {(s["country"], s["lang"]) for s in got} == {("TW", "zh-TW")}, got
            assert str(tz(a)) == "Asia/Taipei" and per_day(monday, a) == 2 and baseline(a, "TW") == 44
            assert account_cfg("pair")["control_of"] == a and any("總統" in e for e in check(a, NEWS_DIR + "tw/x.txt"))
            CONF["accounts"][a] = {**old, "per_day": 1}       # 계정 상한은 옛 형태에서도 듣는다
            assert len(week(due(now=sunday, hours=24 * 9))) == 7
    finally:
        ROOT, CONF, SCHEDULE, POSTED, LOG = saved
    for acc, cfg in CONF["accounts"].items():           # 실제 설정: 요일이 가리키는 나라가 다 정의돼 있다
        if "countries" in cfg:
            assert set(cfg["week"]) <= set(WEEK) and set(cfg["week"].values()) <= set(cfg["countries"]), acc
        else:                                           # 나라 하나 계정: 나라·언어·칸 시각, 시간대는 meta.txt
            assert cfg["country"] and cfg["lang"] and cfg["slots"] and str(tz(acc)), acc


def _selfcheck():
    tl = [("2026-12-03T00:00:00+00:00", NEWS_DIR + f"x{i}.txt", "news") for i in range(5)]
    assert kind_next(tl[:4]) == "news"                  # 뉴스 5개 전엔 홍보 없음
    assert kind_next(tl + [("", NEWS_DIR + "y", "news")]) == "promo"   # 뉴스 6개 → 7번째는 홍보
    assert kind_next(tl + [("", "texts/trace/x1128/a.txt", "promo")]) == "news"
    assert per_day(date(2026, 12, 2)) == 0 and per_day(date(2026, 12, 3)) == 1 and per_day(date(2026, 12, 10)) == 2
    a = jitter("ac_dd91", date(2026, 12, 3), "07:40")
    assert abs((a - datetime(2026, 12, 3, 7, 40)).total_seconds()) <= 25 * 60
    assert AD_LABEL.search("#광고") and AD_LABEL.search("PR") and AD_LABEL.search("広告") and AD_LABEL.search("廣告")
    assert not AD_LABEL.search("iPhone PRO") and not AD_LABEL.search("APRIL") and not AD_LABEL.search("PRADA")
    sample = '<rss><channel><item><title>T</title><link>L</link><pubDate>D</pubDate><description>&lt;b&gt;x&lt;/b&gt;</description></item></channel></rss>'
    assert parse_feed(sample.replace("<title>T", "<title>\bT").encode(), {"name": "s"})[0]["title"] == "T"
    assert parse_feed(sample.encode(), {"name": "s"})[0] == {"source": "s", "title": "T", "link": "L", "time": "D", "summary": "x"}
    ptt = ('<div class="r-ent"><div class="nrec"><span class="hl f3">12</span></div><div class="title">\n'
           '<a href="/bbs/Lifeismoney/M.1.A.html">[情報] 測試</a></div></div><div class="r-list-sep"></div>'
           '<div class="r-ent"><div class="nrec"></div><div class="title"><a href="/bbs/x">[公告] 置底</a></div></div>')
    assert [signal_n(x) for x in ("북마크 211", "推 85", "推 爆", "推 X3", "검색 2,000+", None)] == [211, 85, 100, -30, 2000, None]
    got = parse_ptt(ptt.encode(), {"name": "p"})
    assert len(got) == 1 and got[0]["signal"] == "推 12" and got[0]["title"] == "[情報] 測試", got
    assert parse_feed(sample.replace("<title>T", "<title>A&amp;#13197;B").encode(), {"name": "s"})[0]["title"] == "A㎍B"
    app = "https://apps.apple.com/app/apple-store/id6503812022?pt=126570331&ct=of_jp&mt=8"
    assert link_errs("Mr.Children・玉山E.SUN・T.M.Revolution・iOS 26.2・No.1・12/31(木)・3.5折・p.m.・今年のB.LEAGUE・S.H.E・2026.12.31.\n"
                     "締切は12/31。\niPhoneは対象外です。Appleは1.2.3・Ver.1.2.3.4.5\n" + app + "\n") == []
    for x in ("https://evil.example/login", "www.evil.example", "evil.example/login", "Evil.Example/login", "evil.world", "evil.com", "Evil.COM", "見てevil.comを", "例え.jp",
              "https://apps.apple.com/app/id999", "EVIL.IO", "T.ME", "見てT.MEを", "X.APP", "Evil.Shop", "EVIL.WORLD", "evil。com", "EVIL．com", "evil｡com",
              "1.2.3.4", "1.2.3.4:8080/login", ".1.2.3.4", "1。2。3。4", "evil.xn--p1ai", "XN--e1afmkfd", "@other_account", "a@b"):
        assert link_errs(f"本文 {x}\n---\n{app}\n") and link_errs(f"本文\n---\n{app}\n{x}。\n"), x
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as t:
        t.write(json.dumps({"text": "a\u2028b"}, ensure_ascii=False) + "\n")
    assert jsonl(Path(t.name)) == [{"text": "a\u2028b"}]       # 본문 속 줄 구분 문자에서 자르지 않는다
    assert abs(spearman([1, 2, 3, 4], [10, 20, 30, 40]) - 1) < 1e-9 and spearman([1, 2], [1, 2]) is None
    js = [{"id": str(i), "q": "q", "verdict": "pass" if i < 2 else "fail", "fit": 90 - i * 10, "score": 50 - i,
           "rank_at": "r"} for i in range(4)]
    for j in js:
        j["at"] = "2026-12-01T00:00:0" + j["id"]
    ev = judged_eval(js + [dict(js[0], at="2026-12-02")], [{"id": str(i), "q": "q", "max_likes": l} for i, l in enumerate([500, 0, 0, 200])], 150)
    assert ev["n"] == 4 and ev["n_fail"] == 2 and ev["base"] == 0.5 and ev["prec_pass"] == 0.5 and abs(ev["p_at_k"] - 1 / 3) < 1e-9, ev
    assert judged_eval(js[:2], [{"id": "0", "q": "q", "max_likes": 500}, {"id": "1", "q": "q", "max_likes": 0}], 150)["lift"] is None
    lg = [{"textfile": "a"}, {"textfile": "a", "status": "cancelled"}, {"textfile": "b", "status": "cancelled"}, {"textfile": "b"}]
    assert cancelled_files(lg) == {"a"}
    fm = formats("### `a-b` — 정리 (≤330자, JP ≤100자)\n### `c` — x (≤90자)\n#### 다음: `cards`\n")
    assert fm == {"a-b": {"*": 330, "JP": 100}, "c": {"*": 90}}, fm
    assert fmt_max("a-b", "JP", fm) == 100 and fmt_max("a-b", "KR", fm) == 330 and fmt_max("zz", "KR", fm) is None
    assert sources_of({"source": "u1", "sources": ["u1", "u2"]}) == {"u1", "u2"} and sources_of({"source": None}) == set()
    ce = cards_errs("KR", ["x.png"])
    assert any("KR" in x for x in ce) and any("3~7" in x for x in ce) and any("news_cards" in x for x in ce), ce
    assert any("없음" in x for x in cards_errs("TW", [CARDS_DIR + f"nope_{i}.png" for i in range(3)]))
    _selfcheck_week()
    print("ok")


if __name__ == "__main__":
    args = sys.argv[1:]
    cmd = args[0] if args else ""

    def opt(name, default=None):
        return args[args.index(name) + 1] if name in args else default

    if cmd == "collect":
        collect([x for x in args[1:] if not x.startswith("--")] or list(CONF["sources"]), "--no-threads" not in args)
    elif cmd == "due":
        for s in due(hours=float(opt("--hours", 0)) or None):
            print(f"{s['account']}\t{s['country']}\t{s['local']}\t{s['kind']}\t{s['lang']}")
    elif cmd == "check":
        cd, at = opt("--cards"), opt("--at")
        e = check(args[1], args[2], "--promo" in args, fmt=opt("--format"), cards=cd.split(",") if cd else None,
                  d=datetime.fromisoformat(at).date() if at else None)
        print("\n".join("  ✗ " + x for x in e) or "  통과")
        sys.exit(1 if e else 0)
    elif cmd == "add":
        imgs = opt("--promo")
        ok = add(args[1], args[2], args[3], opt("--topic"), [x for i, x in enumerate(args) if i and args[i - 1] == "--source"],
                 imgs.split(",") if imgs else None, tuple(x for i, x in enumerate(args) if i and args[i - 1] == "--allow"),
                 cluster=opt("--cluster"), evergreen="--evergreen" in args, owner="--owner" in args, fmt=opt("--format"),
                 cards=opt("--cards").split(",") if opt("--cards") else None)
        sys.exit(0 if ok else 1)
    elif cmd == "cancel":
        sys.exit(0 if cancel(args[1]) else 1)
    elif cmd == "report":
        report()
    elif cmd == "probe":
        probe(args[1], args[2])
    elif cmd == "judge":
        sys.exit(0 if judge(args[1], sys.stdin.read().splitlines()) else 1)
    elif cmd == "outcome":
        outcome(int(opt("--max", 8)))
    elif cmd == "learn":
        learn()
    elif cmd == "since":
        print("\n".join(since(args[1])))
    elif cmd == "posted":
        print("\n".join(posted_since(float(args[1]) if len(args) > 1 else 12)))
    elif cmd == "ship":
        sys.exit(0 if ship(opt("-m", "news: 뉴스 계정 예약")) else 1)
    elif cmd == "cachedir":
        print(CACHE)
    elif cmd == "selfcheck":
        _selfcheck()
    else:
        print(__doc__)

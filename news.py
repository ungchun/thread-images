#!/usr/bin/env python3
"""뉴스 계정 파일럿 도구(2026-12-01~). 한중일 죽은 계정에 앱과 어울리는 화제 글을 올리고 홍보는 간간이 끼운다.

글을 고르고 쓰는 건 /news 스킬(사람 또는 news_daily.sh의 claude -p)이 한다. 이 파일은 그 앞뒤만 맡는다:
모으기 → 채울 자리 계산 → 초안 검사 → 예약(gate.py 통과 때만) → 성과 비교.

  python3 news.py collect [KR JP TW]        후보 모으기 → ~/.cache/trace-news/<날짜>/<나라>.json
  python3 news.py due [--hours N]           앞으로 채울 자리(계정·현지 시각·뉴스/홍보). 기본 news.json lookahead_hours 안
  python3 news.py check <계정> <본문> [--promo]
  python3 news.py add <계정> <현지 YYYY-MM-DDTHH:MM> <본문> --topic 키 [--source URL] [--promo 이미지,이미지] [--allow 낱말]
  python3 news.py cancel <본문>             아직 안 나간 예약을 지우고 기록에 취소로 남긴다
  python3 news.py report                    뉴스·홍보·기준값·대조 계정 비교 → research/news/report.md
  python3 news.py ship [-m 메시지]          뉴스 경로만 커밋해 main에 올린다(부딪히면 schedule.txt만 다시 맞춘다)

지키는 것: robots.txt가 허용한 공개 RSS·목록만 읽는다. 한 사이트에 5초 간격. 막히면 그 소스만 건너뛴다(우회하지 않는다).
"""
import hashlib
import json
import re
import statistics
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
CONF = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))
LOG = ROOT / "news" / "log.jsonl"
SCHEDULE = ROOT / "schedule.txt"
POSTED = ROOT / "posted.log"
CACHE = Path.home() / ".cache" / "trace-news"
UA = "Mozilla/5.0 (compatible; trace-news/0.1)"
NEWS_DIR = "texts/trace/news/"      # 뉴스 글. 이 아래가 아니면 홍보로 센다
PROMO_DIR = "texts/trace/npromo/"   # 파일럿·대조 계정의 홍보 글
MAX_CHARS = 500                      # Threads 본문 상한

# 오너 결정(2026-12-01): 홍보 글에 광고 표기를 하지 않는다. 뉴스 글에도 넣지 않는다.
AD_LABEL = re.compile(r"(#?광고|#?협찬|#?유료광고|(?<![A-Za-z])#?PR(?![A-Za-z])|広告|プロモーション|#?廣告|業配|#ad(?![a-z])|sponsored)", re.I)
APP = re.compile(r"(apps\.apple\.com|trace|트레이스|トレース)", re.I)
# 앱 링크를 다는 계정이라 이런 소재는 올리지 않는다(profile.md "올리지 않는 글"). 걸리면 --allow로 낱말을 밝혀야 넘어간다
BANNED = {
    "KR": ["사망", "숨진", "숨져", "살해", "살인", "참사", "열애", "이혼", "불륜", "대통령", "국회", "선거", "탄핵", "여당", "야당", "검찰"],
    "JP": ["死亡", "死去", "殺害", "殺人", "惨事", "熱愛", "離婚", "不倫", "首相", "選挙", "国会", "与党", "野党", "逮捕"],
    "TW": ["死亡", "身亡", "命案", "殺害", "車禍", "緋聞", "離婚", "外遇", "總統", "選舉", "立委", "藍綠", "罷免", "起訴"],
}


# ── 공통 ─────────────────────────────────────────────

def tz(account):
    return ZoneInfo((ROOT / "accounts" / account / "meta.txt").read_text(encoding="utf-8").split()[1])


def per_day(d):
    n = 0
    for step in CONF["ramp"]:
        if date.fromisoformat(step["from"]) <= d:
            n = step["per_day"]
    return n


def start():
    return date.fromisoformat(CONF["ramp"][0]["from"])


def read_log():
    if not LOG.exists():
        return []
    return [json.loads(x) for x in LOG.read_text(encoding="utf-8").splitlines() if x.strip()]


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


def timeline(account):
    """파일럿 시작 뒤 이 계정의 글(나간 것 + 예약) 시간순: (utc, 본문, 'news'|'promo')."""
    since = datetime.combine(start(), datetime.min.time(), tz(account)).astimezone(timezone.utc)
    seen = {}
    for utc, a, _, tf in posted_rows():
        if a == account:
            seen[tf] = utc
    for utc, a, tf, _ in schedule_rows():
        if a == account:
            seen.setdefault(tf, utc)
    out = [(u, tf, "news" if tf.startswith(NEWS_DIR) else "promo") for tf, u in seen.items()
           if datetime.fromisoformat(u) >= since]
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
        row = {"source": src["name"], "title": title, "link": link, "time": when, "summary": desc}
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


def collect(countries):
    sys.path.insert(0, str(ROOT))
    import scout                     # Threads 로그아웃 검색(이 레포의 정찰과 같은 방식)
    day = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    outdir = CACHE / day
    outdir.mkdir(parents=True, exist_ok=True)
    for cc in countries:
        items, errors = [], []
        for src in CONF["sources"][cc]:
            try:
                raw = get(src["url"])
                items += parse_ptt(raw, src) if src.get("kind") == "ptt" else parse_feed(raw, src)
            except Exception as e:       # 막히거나 깨진 소스는 그 소스만 건너뛴다
                errors.append(f"{src['name']}: {e}")
        threads = []
        for q in CONF["threads_keywords"][cc]:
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
        path.write_text(json.dumps({"generated": datetime.now(timezone.utc).isoformat(), "country": cc,
                                    "items": items, "threads": threads, "errors": errors},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{cc}: 기사 {len(items)}건 · 스레드 검색 {len(threads)}개 · 실패 {len(errors)} → {path}")
        for e in errors:
            print("   !", e)


# ── 자리 계산 ─────────────────────────────────────────

def due(now=None, hours=None):
    """빈 자리 가운데 예약 시각이 now + veto_hours(오너가 거를 시간) 뒤이고 now + hours(소식이 묵지 않게) 안인 것."""
    now = now or datetime.now(timezone.utc)
    earliest = now + timedelta(hours=CONF["veto_hours"])
    latest = now + timedelta(hours=hours or CONF["lookahead_hours"])
    out = []
    for a, cfg in CONF["accounts"].items():
        z = tz(a)
        tl = timeline(a)
        today = now.astimezone(z).date()
        for d in (today + timedelta(days=i) for i in range((latest - now).days + 2)):
            n = per_day(d)
            if not n:
                continue
            taken = [datetime.fromisoformat(u).astimezone(z) for u, _, _ in tl
                     if datetime.fromisoformat(u).astimezone(z).date() == d]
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
                            "local": t.strftime("%Y-%m-%dT%H:%M"), "kind": kind_next(tl)})
                tl = tl + [(t.astimezone(timezone.utc).isoformat(), "(자리)", out[-1]["kind"])]
                need -= 1
    return out


def kind_next(tl):
    """뉴스 promo_min_news개가 쌓인 뒤, 마지막 홍보 이후 뉴스가 promo_every-1개면 홍보 차례."""
    kinds = [k for _, _, k in tl]
    if kinds.count("news") < CONF["promo_min_news"]:
        return "news"
    since = len(kinds) - 1 - kinds[::-1].index("promo") if "promo" in kinds else -1
    return "promo" if kinds[since + 1:].count("news") >= CONF["promo_every"] - 1 else "news"


# ── 검사 ─────────────────────────────────────────────

def account_cfg(account):
    """파일럿 계정이면 그 설정, 대조 계정이면 짝 파일럿의 나라와 control_of, 아니면 None."""
    if account in CONF["accounts"]:
        return CONF["accounts"][account]
    for pilot, cfg in CONF["accounts"].items():
        if cfg["control"] == account:
            return {"country": cfg["country"], "lang": cfg["lang"], "control_of": pilot}
    return None


def check(account, textfile, promo=False, topic=None, source=None, allow=()):
    errs = []
    cfg = account_cfg(account)
    if not cfg:
        return [f"news.json에 없는 계정: {account}"]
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
    if body.count("#") > 1:
        errs.append("해시태그는 하나까지(Threads 주제 태그 1개)")
    if promo and not textfile.startswith(PROMO_DIR):
        errs.append(f"홍보 본문은 {PROMO_DIR} 아래에 둔다(뉴스와 갈라 세려고)")
    if not promo:
        if not textfile.startswith(NEWS_DIR):
            errs.append(f"뉴스 본문은 {NEWS_DIR} 아래에 둔다")
        if APP.search(body) or APP.search(reply):
            errs.append("뉴스 글에 앱 이름·링크를 넣지 않는다")
        lines = reply.splitlines()
        if not lines or lines[0].strip() != "media: -":
            errs.append("뉴스 글 답글 첫 줄은 'media: -' — 없으면 계정 고정 답글(앱 링크·튜토리얼)이 붙는다")
        if not re.search(r"https?://", reply):
            errs.append("답글에 출처 링크가 없다")
        for w in BANNED[cfg["country"]]:
            if w in body and w not in allow:
                errs.append(f"올리지 않는 소재 낱말 '{w}' — 정말 괜찮으면 --allow {w}")
    gap = timedelta(days=CONF["topic_gap_days"])
    cut = (datetime.now(timezone.utc) - gap).isoformat()
    for e in read_log():
        if e.get("status") == "cancelled" or e["at"] < cut or (promo and e.get("kind") == "promo"):
            continue
        if topic and e.get("topic") == topic:
            errs.append(f"같은 소재 '{topic}'를 {e['account']}가 {CONF['topic_gap_days']}일 안에 썼다")
        if source and e.get("source") == source:
            errs.append(f"같은 출처를 {e['account']}가 {CONF['topic_gap_days']}일 안에 썼다")
    return errs


def add(account, local, textfile, topic, source=None, promo_images=None, allow=(), now=None):
    now = now or datetime.now(timezone.utc)
    promo = promo_images is not None
    errs = check(account, textfile, promo, topic, source, allow)
    when = datetime.fromisoformat(local).replace(tzinfo=tz(account)).astimezone(timezone.utc)
    if when < now + timedelta(hours=CONF["veto_hours"]):
        errs.append(f"예약 시각이 {CONF['veto_hours']}시간 안 — 오너가 거를 시간을 둔다")
    for img in promo_images or []:
        if not (ROOT / "images" / img).exists():
            errs.append(f"이미지 없음: images/{img}")
    if errs:
        for e in errs:
            print("  ✗", e)
        return False
    line = "\t".join([when.isoformat(), account, textfile, ",".join(promo_images) if promo else "text", "-"])
    before_sched = SCHEDULE.read_text(encoding="utf-8") if SCHEDULE.exists() else ""
    before_log = LOG.read_text(encoding="utf-8") if LOG.exists() else ""
    SCHEDULE.write_text(before_sched.rstrip("\n") + "\n" + line + "\n", encoding="utf-8")
    LOG.parent.mkdir(exist_ok=True)
    entry = {"at": now.isoformat(), "account": account, "country": account_cfg(account)["country"],
             "when": when.isoformat(), "textfile": textfile, "topic": topic, "source": source,
             "kind": "promo" if promo else "news", "allow": list(allow)}
    LOG.write_text(before_log + json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8")
    gate = subprocess.run([sys.executable, str(ROOT / "gate.py")], capture_output=True, text=True, cwd=ROOT)
    if gate.returncode:
        SCHEDULE.write_text(before_sched, encoding="utf-8")       # 되돌린다
        LOG.write_text(before_log, encoding="utf-8")
        print(gate.stdout[-1500:])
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

SHIP_PATHS = ["schedule.txt", "news", "texts/trace/news", "texts/trace/npromo", "images/trace/npromo", "research/news"]
TRAILER = "\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"


def git(*a):
    return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True)


def ship(msg, tries=5):
    """뉴스 경로만 커밋해 main에 올린다. Actions(run.py)가 schedule.txt를 같이 고쳐 부딪히면
    저쪽 schedule.txt에 우리가 더한 줄만 다시 붙여 이어 간다. 다른 파일이 부딪히면 멈춘다(덮어쓰지 않는다)."""
    paths = [p for p in SHIP_PATHS if (ROOT / p).exists()]
    git("add", "--", *paths)
    if git("diff", "--cached", "--quiet").returncode == 0:
        print("올릴 변경 없음")
        return True
    added = [x[1:] for x in git("diff", "--cached", "-U0", "--", "schedule.txt").stdout.splitlines()
             if x.startswith("+") and not x.startswith("+++")]
    if git("commit", "-q", "-m", msg + TRAILER).returncode:
        print("커밋 실패")
        return False
    for _ in range(tries):
        if git("push", "-q", "origin", "HEAD:main").returncode == 0:
            print("푸시:", git("rev-parse", "--short", "HEAD").stdout.strip())
            return True
        git("fetch", "-q", "origin")
        r = git("rebase", "--autostash", "origin/main")
        while r.returncode:
            stuck = git("diff", "--name-only", "--diff-filter=U").stdout.split()
            if stuck != ["schedule.txt"]:
                git("rebase", "--abort")
                print("부딪힌 파일:", stuck, "— 손으로 풀어야 한다. 커밋은 로컬에 남았다")
                return False
            theirs = git("show", "origin/main:schedule.txt").stdout.rstrip("\n").split("\n")
            have = set(theirs)
            (ROOT / "schedule.txt").write_text("\n".join(theirs + [x for x in added if x not in have]) + "\n", encoding="utf-8")
            git("add", "schedule.txt")
            r = subprocess.run(["git", "-C", str(ROOT), "-c", "core.editor=true", "rebase", "--continue"],
                               capture_output=True, text=True)
        gate = subprocess.run([sys.executable, str(ROOT / "gate.py")], capture_output=True, text=True, cwd=ROOT)
        if gate.returncode:
            print(gate.stdout[-1500:])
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
        local = datetime.fromisoformat(e["when"]).astimezone(tz(e["account"]))
        tf = ROOT / e["textfile"]
        first = tf.read_text(encoding="utf-8").strip().splitlines()[0][:60] if tf.exists() else "(본문 없음)"
        out.append(f"- {e['account']} {local:%m/%d %H:%M} 현지 [{e['kind']}] {first}  ← `{e['textfile']}`")
    return out


def posted_since(hours):
    """최근 hours시간에 나간 파일럿·대조 계정 글. 링크는 대시보드 수집분에 있으면 붙인다."""
    accts = set(CONF["accounts"]) | {c["control"] for c in CONF["accounts"].values()}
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


def report():
    v = views_by_id()
    rows = ["# 뉴스 계정 파일럿 성과", "",
            f"갱신 {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC · 판정일 {CONF['judge_on']} · "
            "조회수는 dashboard*.json 수집분(글마다 나이가 달라 막 나간 글은 낮다)", "",
            "| 계정 | 구분 | 기준(이전 30일 중앙값) | 뉴스 글 수 | 뉴스 중앙값 | 홍보 글 수 | 홍보 중앙값 | 뉴스/기준 |",
            "|---|---|---|---|---|---|---|---|"]
    since = start().isoformat()
    for a, cfg in CONF["accounts"].items():
        for acc, role in ((a, "뉴스"), (cfg["control"], "대조")):
            news, promo = [], []
            for utc, who, pid, tf in posted_rows():
                if who != acc or utc < since or v.get(pid) is None:
                    continue
                (news if tf.startswith(NEWS_DIR) else promo).append(v[pid])
            med = lambda xs: statistics.median(xs) if xs else None
            base = cfg["baseline"] if role == "뉴스" else None
            ratio = f"{med(news) / base:.1f}배" if news and base else "-"
            rows.append(f"| {acc} | {role} | {base or '-'} | {len(news)} | {med(news) or '-'} | "
                        f"{len(promo)} | {med(promo) or '-'} | {ratio} |")
    rows += ["", "판정(12/17): 뉴스 중앙값이 기준의 5배를 넘고, 그 뒤 홍보 글이 대조 계정의 홍보 글보다 높으면 계속한다. "
             "둘 다 아니면 접는다. 하나만이면 소재·시각을 바꿔 1주 더."]
    out = ROOT / "research" / "news" / "report.md"
    out.write_text("\n".join(rows) + "\n", encoding="utf-8")
    print("\n".join(rows))


# ── 자체 시험 ─────────────────────────────────────────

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
    got = parse_ptt(ptt.encode(), {"name": "p"})
    assert len(got) == 1 and got[0]["signal"] == "推 12" and got[0]["title"] == "[情報] 測試", got
    print("ok")


if __name__ == "__main__":
    args = sys.argv[1:]
    cmd = args[0] if args else ""

    def opt(name, default=None):
        return args[args.index(name) + 1] if name in args else default

    if cmd == "collect":
        collect([x for x in args[1:]] or list(CONF["sources"]))
    elif cmd == "due":
        for s in due(hours=float(opt("--hours", 0)) or None):
            print(f"{s['account']}\t{s['country']}\t{s['local']}\t{s['kind']}")
    elif cmd == "check":
        e = check(args[1], args[2], "--promo" in args)
        print("\n".join("  ✗ " + x for x in e) or "  통과")
        sys.exit(1 if e else 0)
    elif cmd == "add":
        imgs = opt("--promo")
        ok = add(args[1], args[2], args[3], opt("--topic"), opt("--source"),
                 imgs.split(",") if imgs else None, tuple(x for i, x in enumerate(args) if i and args[i - 1] == "--allow"))
        sys.exit(0 if ok else 1)
    elif cmd == "cancel":
        sys.exit(0 if cancel(args[1]) else 1)
    elif cmd == "report":
        report()
    elif cmd == "since":
        print("\n".join(since(args[1])))
    elif cmd == "posted":
        print("\n".join(posted_since(float(args[1]) if len(args) > 1 else 12)))
    elif cmd == "ship":
        sys.exit(0 if ship(opt("-m", "news: 뉴스 계정 예약")) else 1)
    elif cmd == "selfcheck":
        _selfcheck()
    else:
        print(__doc__)

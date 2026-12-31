#!/usr/bin/env python3
"""뉴스 계정의 고르는 머리. btprus(소재 레이더)의 heat·cluster·rank를 우리 규모(나라 3곳, 하루 1~2개)에 맞게 옮겼다.

  스냅샷(news.py collect가 쌓는 ~/.cache/trace-news/snap/<나라>/<UTC>.json)
    → 글 heat: 지금 빠르게 오르는 글(북마크·推·검색량의 시간당 증가를 소스별 기준값으로 나눈 값)
    → 묶기: 같은 소식을 다룬 기사·글을 idf 가중 겹침으로 한 소재로
    → 순위: heat + 퍼짐(여러 매체) + 검색 급상승 + 계정 소재(beat) + 날짜 가까움 − 금지·이미 쓴 소재
    → ~/.cache/trace-news/rank/<나라>.json (스킬은 원자료 대신 이 후보표를 보고 판정한다)

판정(news.py judge)과 예약(news.py add --cluster)이 후보표의 점수 부분을 같이 남겨서, 나간 글의 조회수와 이어
무엇이 맞았는지 배운다(news.py learn).
"""
import hashlib
import json
import math
import os
import re
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONF = json.loads((ROOT / "news.json").read_text(encoding="utf-8"))
CACHE = Path(os.environ.get("TRACE_NEWS_CACHE") or Path.home() / ".cache" / "trace-news").expanduser()   # news.py와 같다
SNAP = CACHE / "snap"
RANK = CACHE / "rank"
HIST_D = 3             # 지난 후보표를 이만큼 남긴다(판정과 예약 사이에 표가 다시 만들어져도 id를 찾게)

WINDOW_H = 24          # 묶기·순위 대상: 최근 24시간 스냅샷에 보인 글
VEL_GAP_H = 1.0        # 속도는 최신 스냅샷과 이만큼 이상 앞선 스냅샷을 비교한다
MIN_AGE_H = 1.0        # 스냅샷이 하나뿐일 때 나누는 글 나이 하한
SCALE_PCT = 0.95       # 소스 기준값: 그 소스 속도의 상위 5%
S_CAP = 2.0            # 기준값의 몇 배에서 heat 만점인지
SIM = 0.4              # 이 이상이면 같은 소재. 12/01 실측: 0.5는 한국 같은 소식을 덜 묶고, 0.33은 일본에서 다른 소식을 섞었다
TOP = 40

PARTICLES = tuple(sorted("은 는 이 가 을 를 의 에 에서 도 와 과 로 으로 만 까지 부터 한테 에게".split(), key=len, reverse=True))
STOP = set("""속보 단독 종합 포토 영상 사진 오늘 내일 어제 올해 내년 발표 공개 관련 이번 결국 기자 뉴스
速報 動画 写真 発表 公開 今日 明日 昨日 今年 来年 まとめ 紹介 登場 記者 新聞 快訊 影片 照片 今天 明天 今年 明年 記者 報導""".split())
DATE_RE = {
    "KR": re.compile(r"(\d{1,2})월\s?(\d{1,2})일|(\d{1,2})/(\d{1,2})|내년|다음\s?달|이번\s?주|오는\s?\d"),
    "JP": re.compile(r"(\d{1,2})月(\d{1,2})日|(\d{1,2})/(\d{1,2})|来年|年明け|来週|今週末"),
    "TW": re.compile(r"(\d{1,2})月(\d{1,2})日|(\d{1,2})/(\d{1,2})|明年|下週|本週"),
}
# 날짜가 걸린 시작·마감 말. から·起 같은 흔한 조사·글자는 날짜 바로 뒤일 때만 센다(一起·引起 제외)
EFFECT_RE = re.compile(r"부터|시행|마감|(?:日|月|時)から|開始|スタート|締め切り|(?:日|月|號|号)起|上路|開賣|開放|截止")
SUBJ_RE = re.compile(r"[「『《〈]([^」』》〉]{1,30})[」』》〉]")   # 일본·대만 제목의 주어(상호·작품명)


# ── 스냅샷 ───────────────────────────────────────────

def snapshots(cc, now=None, hours=48):
    """[(시각, doc)] 오래된 것부터."""
    now = now or datetime.now(timezone.utc)
    out = []
    for f in sorted((SNAP / cc).glob("*.json")):
        t = datetime.strptime(f.stem, "%Y%m%dT%H%M").replace(tzinfo=timezone.utc)
        if now - timedelta(hours=hours) <= t <= now:
            out.append((t, json.loads(f.read_text(encoding="utf-8"))))
    return out


def key(item):
    """글 하나의 이름. Google Trends 피드는 모든 항목의 link가 같아 제목으로 가른다."""
    if "Trends" in item.get("source", "") or not item.get("link"):
        return item["source"] + "|" + item["title"]
    return item["link"]


def published(item):
    t = item.get("time") or ""
    try:
        return parsedate_to_datetime(t).astimezone(timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        d = datetime.fromisoformat(t.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ── heat ────────────────────────────────────────────

def velocities(snaps):
    """글마다 시간당 증가량. 숫자 지표가 없는 글(기사)은 넣지 않는다. → {key: (속도, 마지막 n, 소스)}"""
    hist = defaultdict(list)                       # key → [(t, n, source)]
    for t, doc in snaps:
        for it in doc.get("items", []):
            if it.get("n") is not None:
                hist[key(it)].append((t, it["n"], it["source"], it))
    out = {}
    for k, rows in hist.items():
        t1, n1, src, it = rows[-1]
        prev = [r for r in rows[:-1] if (t1 - r[0]).total_seconds() >= VEL_GAP_H * 3600]
        if prev:
            t0, n0 = prev[-1][0], prev[-1][1]
            v = (n1 - n0) / ((t1 - t0).total_seconds() / 3600)
        else:                                      # 처음 본 글: 지금까지 쌓인 값 / 글 나이
            p = published(it) or rows[0][0] - timedelta(hours=MIN_AGE_H)
            v = n1 / max((t1 - p).total_seconds() / 3600, MIN_AGE_H)
        out[k] = (max(v, 0.0), n1, src)
    return out


def item_heat(vel):
    """속도를 소스 기준값(상위 5%)으로 나눠 0~1."""
    by_src = defaultdict(list)
    for v, _, s in vel.values():
        by_src[s].append(v)
    scale = {}
    for s, vs in by_src.items():
        vs = sorted(vs)
        scale[s] = max(vs[min(len(vs) - 1, int(len(vs) * SCALE_PCT))], 1e-9)
    return {k: min(v / (scale[s] * S_CAP), 1.0) if v > 0 else 0.0 for k, (v, _, s) in vel.items()}


# ── 묶기 ─────────────────────────────────────────────

def tokens(title):
    """한국어는 낱말(조사 뗌), 일본어·중국어는 한자·가나 2글자 조각(히라가나끼리는 뺀다), 영문·숫자는 낱말.
    [속보]·【漫画】 같은 짧은 머리표만 지운다. 「」『』《》 안은 주어라 남긴다."""
    t = re.sub(r"[\[【][^\]】]{0,10}[\]】]", " ", title)
    out = set()
    for w in re.findall(r"[가-힣]+", t):
        for p in PARTICLES:
            if w.endswith(p) and len(w) > len(p) + 1:
                w = w[: -len(p)]
                break
        if len(w) >= 2 and w not in STOP:
            out.add(w)
    for run in re.findall(r"[぀-ヿ一-鿿]+", t):
        out |= {run[i:i + 2] for i in range(len(run) - 1)
                if not re.fullmatch(r"[぀-ゟ]{2}", run[i:i + 2])} - STOP   # から·ます 같은 문법 조각 제외
    out |= {w.lower() for w in re.findall(r"[A-Za-z]{2,}|\d{2,}", t)}
    return out


def subject(title):
    """「すき家」·《進擊的巨人》처럼 괄호로 짚은 주어의 조각."""
    out = set()
    for m in SUBJ_RE.findall(title):
        out |= tokens(m) or {m}
    return out


def different_subject(a, b):
    """둘 다 주어를 짚었는데 겹치지 않으면 같은 틀의 다른 소식이다(「丸亀製麺」が値上げ vs 「すき家」が値上げ)."""
    return bool(a) and bool(b) and not (a & b)


def cluster(items):
    """[{items, toks, subj}] — idf 가중 겹침(작은 쪽 기준)이 SIM 이상이고 주어가 갈리지 않으면 같은 소재."""
    toks = [tokens(i["title"]) for i in items]
    subs = [subject(i["title"]) for i in items]
    df = defaultdict(int)
    for ts in toks:
        for w in ts:
            df[w] += 1
    n = max(len(items), 1)
    idf = {w: math.log(1 + n / c) for w, c in df.items()}
    groups = []
    for it, ts, sj in zip(items, toks, subs):
        if not ts:
            continue
        best, best_s = None, 0.0
        for g in groups:
            shared = ts & g["toks"]
            if len(shared) < 2 or different_subject(sj, g["subj"]):
                continue
            s = sum(idf[w] for w in shared) / min(sum(idf[w] for w in ts), sum(idf[w] for w in g["toks"]))
            if s > best_s:
                best, best_s = g, s
        if best and best_s >= SIM:
            best["items"].append(it)
            best["toks"] |= ts
            best["subj"] |= sj
        else:
            groups.append({"items": [it], "toks": set(ts), "subj": set(sj)})
    return groups


# ── 순위 ─────────────────────────────────────────────

def outlet(source):
    return source.split()[0]


def beat_of(cc, text):
    """(beat 키, 가중치, 맞은 낱말) — 가장 무거운 beat."""
    best = (None, 0, None)
    for b, cfg in CONF["beats"][cc].items():
        for w in cfg["words"]:
            if w.lower() in text.lower() and cfg["w"] > best[1]:
                best = (b, cfg["w"], w)
    return best


def date_pts(cc, text, today):
    pts = 0
    for m in DATE_RE[cc].finditer(text):
        g = [x for x in m.groups() if x]
        if len(g) >= 2:
            try:
                d = date(today.year, int(g[0]), int(g[1]))
                if d < today - timedelta(days=60):
                    d = d.replace(year=today.year + 1)
                gap = (d - today).days
                pts = max(pts, 15 if 0 <= gap <= 14 else 8 if 0 <= gap <= 45 else 3)
            except ValueError:
                continue
        else:
            pts = max(pts, 6)                      # 내년·다음 달 같은 말
    if pts and EFFECT_RE.search(text):            # 날짜가 있을 때만 "그날부터"를 더 친다
        pts = min(15, pts + 4)
    return pts


def beat_hot(doc, cc):
    """Threads 검색 낱말별 최근 48시간 상위 글 좋아요 합 → beat별 0~5점. 판에서 그 소재가 지금 도는지."""
    cut = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
    likes = defaultdict(int)
    for q in doc.get("threads", []):
        b, _, _ = beat_of(cc, q["q"])
        if b:
            likes[b] += sum(p.get("likes") or 0 for p in q["top"] if (p.get("utc") or "") >= cut)
    return {b: min(5.0, math.log10(1 + v)) for b, v in likes.items()}


def used_recent(days=7):
    """최근에 쓴 소재의 출처 링크와 제목 낱말(같은 소식 다시 쓰지 않기)."""
    from news import cancelled_files
    f = ROOT / "news" / "log.jsonl"
    cut = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    gone = cancelled_files()                       # 오너가 뺀 글의 소식은 다시 후보가 될 수 있다
    links, toks = set(), []                      # toks: [(낱말, 주어)]
    for x in (f.read_text(encoding="utf-8").split("\n") if f.exists() else []):
        e = json.loads(x) if x.strip() else {}
        if e.get("at", "") >= cut and e.get("status") != "cancelled" and e.get("textfile") not in gone:
            if e.get("source"):
                links.add(e["source"])
            for l in (e.get("cluster") or {}).get("links", []):
                links.add(l)
            if (e.get("cluster") or {}).get("title"):
                toks.append((tokens(e["cluster"]["title"]), subject(e["cluster"]["title"])))
    return links, toks


def rank(cc, now=None):
    from news import BANNED
    now = now or datetime.now(timezone.utc)
    snaps = snapshots(cc, now)
    if not snaps:
        return []
    heat = item_heat(velocities(snaps))
    latest, first = {}, {}
    for t, doc in snaps:
        for it in doc.get("items", []):
            first.setdefault(key(it), t.isoformat())
            if now - t <= timedelta(hours=WINDOW_H):
                latest[key(it)] = {**it, "seen": t.isoformat(), "first": first[key(it)]}
    trends = [i for i in latest.values() if "Trends" in i["source"]]
    items = [i for i in latest.values() if "Trends" not in i["source"]]
    with_threads = [d for _, d in snaps if d.get("threads")]
    threads = with_threads[-1]["threads"] if with_threads else []   # 2시간 수집은 Threads 검색을 건너뛴다
    hot_beats = beat_hot({"threads": threads}, cc)
    used_links, used_toks = used_recent()
    today = now.astimezone(timezone(timedelta(hours=9 if cc != "TW" else 8))).date()
    out = []
    for g in cluster(items):
        its = g["items"]
        text = " ".join(i["title"] + " " + (i.get("summary") or "") for i in its)
        if any(w in text for w in BANNED[cc]):
            continue
        links = [i["link"] for i in its if i.get("link")]
        if used_links & set(links) or any(not different_subject(g["subj"], us)
                                          and len(g["toks"] & u) >= max(3, 0.6 * min(len(u), len(g["toks"])))
                                          for u, us in used_toks):
            continue
        h = max(heat.get(key(i), 0.0) for i in its)
        srcs = {i["source"] for i in its}
        outlets = {outlet(s) for s in srcs}           # 같은 매체의 피드 여러 개는 하나로 센다
        hot_srcs = {outlet(i["source"]) for i in its if heat.get(key(i), 0) >= 0.2}
        heat_p = min(35.0, 35 * h * (1 + 0.25 * max(len(hot_srcs) - 1, 0)))
        spread_p = min(15.0, 5 * (len(outlets) - 1) + (5 if any("Yahoo" in s for s in srcs) else 0))
        trend_p = 0.0
        for tr in trends:
            if tr["title"] and (tr["title"] in text or any(tokens(r) & g["toks"] and len(tokens(r) & g["toks"]) >= 3
                                                            for r in tr.get("related", []) if r)):
                trend_p = max(trend_p, min(10.0, 2.5 * math.log10(1 + (tr.get("n") or 0))))
        b, w, word = beat_of(cc, " ".join(i["title"] for i in its))   # 소재는 제목으로만 본다(요약의 곁말에 걸리지 않게)
        beat_p = min(25.0, w + hot_beats.get(b, 0)) if b else 0.0
        date_p = date_pts(cc, text, today)
        score = round(heat_p + spread_p + trend_p + beat_p + date_p, 1)
        rep = max(its, key=lambda i: (heat.get(key(i), 0), len(i.get("summary") or "")))
        # id는 묶음에서 가장 먼저 본 글로 정한다. 새 기사가 붙거나 빠져도 그 글이 창 안에 있는 한 같은 id다
        anchor = min(its, key=lambda i: (i["first"], key(i)))
        cid = hashlib.sha1(key(anchor).encode()).hexdigest()[:10]
        out.append({"id": cid, "country": cc, "title": rep["title"], "score": score,
                    "parts": {"heat": round(heat_p, 1), "spread": spread_p, "trend": round(trend_p, 1),
                              "beat": round(beat_p, 1), "date": date_p},
                    "beat": b, "beat_word": word, "sources": sorted(srcs), "links": links[:5],
                    "items": [{k: i.get(k) for k in ("source", "title", "link", "signal", "time", "summary")} for i in its[:6]]})
    out.sort(key=lambda c: -c["score"])
    doc = json.dumps({"generated": now.isoformat(), "country": cc, "snapshots": len(snaps), "top": out[:TOP],
                      "threads": threads}, ensure_ascii=False, indent=1)
    hist = RANK / "hist" / cc
    hist.mkdir(parents=True, exist_ok=True)
    write_atomic(RANK / f"{cc}.json", doc)        # 판정 세션이 읽는 중에 2시간 수집이 다시 써도 반쯤 쓴 파일을 보지 않게
    write_atomic(hist / f"{now:%Y%m%dT%H%M}.json", doc)
    for f in hist.glob("*.json"):
        if f.stem < f"{now - timedelta(days=HIST_D):%Y%m%dT%H%M}":
            f.unlink()
    return out[:TOP]


def write_atomic(path, text):
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def find(cc, cid):
    """지금 후보표에서, 없으면 지난 3일 후보표(최신부터)에서 id를 찾는다. 찾은 표의 시각을 rank_at으로 단다."""
    files = [RANK / f"{cc}.json"] + sorted((RANK / "hist" / cc).glob("*.json"), reverse=True)
    for f in files:
        if f.exists():
            doc = json.loads(f.read_text(encoding="utf-8"))
            for c in doc["top"]:
                if c["id"] == cid:
                    return {**c, "rank_at": doc["generated"]}
    return None


# ── 자체 시험 ─────────────────────────────────────────

def _selfcheck():
    assert {"서울", "지하철"} <= tokens("[속보] 서울 지하철 요금 내년부터 오른다")
    assert "連休" in tokens("【まとめ】2027年の3連休") and "まと" not in tokens("【まとめ】2027年の3連休")
    items = [{"source": "a", "title": "포카리스웨트 내년부터 한 캔 1800원 음료값 인상", "link": "1"},
             {"source": "b", "title": "동아오츠카 포카리스웨트 1800원으로 인상 음료값", "link": "2"},
             {"source": "c", "title": "강릉 동해고속도로 통행 재개", "link": "3"}]
    gs = cluster(items)
    assert len(gs) == 2 and len(gs[0]["items"]) == 2, [len(g["items"]) for g in gs]
    assert beat_of("KR", "올리브영 세일 일정")[0] == "sale" and outlet("연합뉴스 경제") == outlet("연합뉴스 사회")
    assert beat_of("TW", "2027連假一次看")[0] == "holiday"
    today = date(2026, 12, 1)
    assert date_pts("KR", "12월 5일부터 시행", today) == 15
    assert date_pts("JP", "来年の連休", today) == 6
    assert date_pts("TW", "12月25日開獎", today) == 8 and date_pts("TW", "1月25日開獎", today) == 3
    t0 = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    snaps = [(t0, {"items": [{"source": "h", "title": "x", "link": "L", "n": 10}]}),
             (t0 + timedelta(hours=2), {"items": [{"source": "h", "title": "x", "link": "L", "n": 50}]})]
    assert velocities(snaps)["L"][0] == 20.0
    # 리뷰(12/01) 회귀: 같은 틀 다른 주어는 따로, Trends는 제목으로 가르기, 흔한 から·起에 날짜 점수 없음, 기준값 2배에서 만점
    jp = [{"source": "a", "title": "「丸亀製麺」が12月から値上げ 一部商品", "link": "j1"},
          {"source": "b", "title": "「すき家」が12月から値上げへ 一部商品", "link": "j2"},
          {"source": "c", "title": "丸亀製麺、12月から値上げ 一部商品で", "link": "j3"}]
    assert sorted(len(g["items"]) for g in cluster(jp)) == [1, 2], [[i["link"] for i in g["items"]] for g in cluster(jp)]
    tr = "https://trends.google.com/trending/rss?geo=JP"
    assert key({"source": "Google Trends JP", "title": "a", "link": tr}) != key({"source": "Google Trends JP", "title": "b", "link": tr})
    assert date_pts("JP", "新商品がこれから登場", today) == 0 and date_pts("TW", "一起來看", today) == 0
    assert date_pts("JP", "12月5日から開始", today) == 15
    h = item_heat({str(i): (float(i), 0, "s") for i in range(1, 101)})
    assert abs(h["50"] - 50 / 192) < 1e-9 and h["96"] == 0.5 and h["100"] < 1, (h["50"], h["96"])
    print("ok")


if __name__ == "__main__":
    import sys
    a = sys.argv[1:]
    if a and a[0] == "rank":
        show = int(a[a.index("--show") + 1]) if "--show" in a else 10
        for cc in [x for x in a[1:] if x in CONF["sources"]] or list(CONF["sources"]):
            top = rank(cc)
            print(f"== {cc} 후보 {len(top)}개 → {RANK / (cc + '.json')}")
            for c in top[:show]:
                p = c["parts"]
                print(f"  {c['id']} {c['score']:5.1f} (열기{p['heat']:.0f} 퍼짐{p['spread']:.0f} 검색{p['trend']:.0f} "
                      f"소재{p['beat']:.0f} 날짜{p['date']}) {c['beat'] or '-'} · {c['title'][:50]}")
    else:
        _selfcheck()

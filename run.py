#!/usr/bin/env python3
"""schedule.txt 에서 시각이 지난 예약을 Threads·Instagram에 올린다. cron이 30분마다 부른다.

schedule.txt 한 줄 (탭 구분):
    <ISO시각(UTC)>  <계정명>  <본문파일>  <threads미디어|->  <ig미디어|->  [완료표시]

미디어는 쉼표로 여러 개. 확장자로 이미지/영상을 가르므로 영상(.mp4/.mov)을
그냥 섞어 쓰면 된다. 예: intro.mp4,a.png,b.png (캐러셀 최대 20개).

완료표시는 이미 올라간 플랫폼을 기록한다(done:threads / done:ig). 한쪽만 성공하면
그 표시를 남기고 줄을 유지해, 다음 회차가 실패한 쪽만 다시 시도한다. 같은 글이
두 번 올라가는 일은 이 표시로 막는다.

Threads 답글은 본문 다음 회차(약 30분 뒤)에 단다. 본문을 올리면 done:reply-threads:<게시물id>
를 남기고 시각을 25분 뒤로 미룬다. 답글이 실패해도 같은 표시로 다음 회차가 답글만 다시 민다.
답글까지 끝나야 줄을 지우고 본문·이미지를 done/ 으로 옮긴다.

발행 직전에 운영 규칙(accounts/status.json, 2026-10-22 재정비)을 본다. 휴식·중단 계정이거나
그 계정이 현지 날짜로 오늘 이미 올렸으면 줄을 지우지 않고 done:hold-<사유>를 붙여 세운다.
다음 날로 미뤄 내보내면 시각이 틀어지므로 자동으로 풀지 않는다 — 사람이 다시 잡거나 지운다.
발행한 글은 posted.log에 남는다. 대시보드가 이 기록과 대조해 루프 밖 발행을 잡는다.

깨진 줄(본문 파일 없음, 못 읽는 delay 등)은 그 줄만 건너뛰고 표준 오류에 SKIP-LINE으로 이유를 남긴다.
줄은 그대로 두고, 나머지 줄의 발행과 기록 저장은 계속한다.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import campaign_publish
import kitty_campaign
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
SCHEDULE = ROOT / "schedule.txt"
DONE = ROOT / "done"
STATUS = ROOT / "accounts" / "status.json"
POSTED_LOG = ROOT / "posted.log"
DAILY_CAP = 1          # 계정당 하루(현지 날짜) 1개. status.json의 daily_cap이 있으면 그 계정만 그 값(뉴스 계정 단계 늘리기)
REST_TESTS = 2         # 휴식 종료 뒤 복귀 테스트 건수. 1건은 우연에 너무 흔들려 2건으로 본다(2026-10-22 승인)
OPEN_STATES = {"active", "official"}
REPLY_DELAY_MIN = 25   # cron이 30분 간격이라 25분이면 바로 다음 회차에 답글이 나간다
RAW = "https://raw.githubusercontent.com/ungchun/thread-images/main"

# 두 플랫폼은 호스트도 필드 이름도 다르다. 나머지 흐름(컨테이너→대기→발행)은 같다.
THREADS = {
    "base": "https://graph.threads.net/v1.0",
    "images": "images",          # 이미지 폴더
    "create": "threads",         # 컨테이너 생성 엔드포인트
    "publish": "threads_publish",
    "status": "status",          # 상태 필드명
    "reply": "reply.txt",
}
INSTAGRAM = {
    "base": "https://graph.instagram.com/v23.0",
    "images": "images-ig",
    "create": "media",
    "publish": "media_publish",
    "status": "status_code",
    "reply": "reply_ig.txt",
}


def api(plat, path, token, get=False, **params):
    """API 호출. GET은 본문을 못 읽고 190을 내주므로 반드시 쿼리로 보낸다."""
    params["access_token"] = token
    query = urllib.parse.urlencode(params)
    url = f"{plat['base']}/{path}"
    req = (urllib.request.Request(f"{url}?{query}") if get
           else urllib.request.Request(url, data=query.encode()))
    try:
        with urllib.request.urlopen(req) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:  # 실패 이유는 본문에 담겨 온다
        raise RuntimeError(f"{e.code} {e.read().decode()[:800]}") from None


def wait_ready(plat, container, token, tries=20):
    """컨테이너가 FINISHED 될 때까지 기다린다. 캐러셀은 묶기 전에 반드시 확인해야 한다."""
    field = plat["status"]
    for _ in range(tries):
        st = api(plat, container, token, get=True, fields=field)
        if st.get(field) == "FINISHED":
            return
        if st.get(field) in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"container {container}: {st}")
        time.sleep(5)
    raise RuntimeError(f"container {container}: 준비 안 됨")


def creds(account, ig=False):
    """계정별 토큰. 암호화한 토큰 파일(공식 계정)이 있으면 그것, 다음은 THREADS_ACCOUNTS(JSON), 없으면 로컬 파일."""
    enc = ROOT / "accounts" / account / "token.enc"
    if enc.exists():
        if ig:   # KeyError인 이유: dashboard.py ig_token()이 '인스타 토큰 없는 계정'으로 알아듣고 넘긴다
            raise KeyError(f"{account}: 인스타그램을 지원하지 않는 계정이다(token.enc에는 Threads 토큰만 있다)")
        from ops.official_token import load
        return load(enc)
    # The team secret does not contain this account. Its dedicated
    # binding avoids replacing any other account's existing team credentials.
    blob = os.environ.get("THREADS_JEONGMIN_TRACE") if account == "jeongmin_trace" else None
    blob = blob or os.environ.get("THREADS_ACCOUNTS")
    if blob:
        accs = json.loads(blob)
        if account not in accs:   # 팀원 계정은 THREADS_<아이디> 시크릿에 따로 있다. 2026-10-22부터 전 계정을 이 러너로 발행한다
            accs = json.loads(os.environ.get(team_secret(account)) or "{}")
        a = accs[account]
        return (a["ig_token"], a["ig_user_id"]) if ig else (a["token"], a["user_id"])
    d = ROOT / "accounts" / account
    if ig:
        return (d / "ig_token.txt").read_text().strip(), (d / "ig_user_id.txt").read_text().strip()
    env = {}
    for line in (d / "env.sh").read_text().splitlines():
        if line.startswith("export "):
            k, _, v = line[7:].partition("=")
            env[k.strip()] = v.strip().strip("'\"")
    return env["THREADS_TOKEN"], env["THREADS_USER_ID"]


def _meta(account):
    f = ROOT / "accounts" / account / "meta.txt"
    return f.read_text(encoding="utf-8").split() if f.exists() else []


def team_secret(account):
    """팀원 토큰 시크릿 이름. meta.txt 3번째 토큰(소유자) → THREADS_SEONGJI_CODE 식."""
    parts = _meta(account)
    return "THREADS_" + parts[2].upper().replace("-", "_") if len(parts) > 2 else "THREADS_ACCOUNTS"


def local_tz(account):
    parts = _meta(account)
    return ZoneInfo(parts[1]) if len(parts) > 1 else ZoneInfo("Asia/Seoul")


def posts_since(account, since):
    """since(UTC) 이후 이 계정이 올린 본문 글 수. 리포스트는 우리 글이 아니라 뺀다.
    어느 경로로 올렸든(앱 직접 포함) 잡히도록 API로 직접 센다."""
    token, uid = creds(account)
    q = urllib.parse.urlencode({"fields": "id,timestamp,media_type", "limit": 25,
                                "since": int(since.timestamp()), "access_token": token})
    with urllib.request.urlopen(f"{THREADS['base']}/{uid}/threads?{q}", timeout=25) as r:
        data = json.load(r).get("data", [])
    return sum(1 for p in data if p.get("media_type") != "REPOST_FACADE"
               and datetime.fromisoformat(p["timestamp"].replace("+0000", "+00:00")) >= since)


def hold_reason(account, now, states, count=None):
    """발행해도 되는가. 걸리면 hold 사유 코드, 통과면 None.
    API 조회가 실패하면 예외를 그대로 던진다 — 호출자가 이번 회차만 건너뛴다."""
    count = count or posts_since
    info = states.get(account)
    if info is None:
        return "unknown"            # status.json에 없는 새 계정은 상태를 정하기 전까지 안 올린다
    tz = local_tz(account)
    today = now.astimezone(tz).date()
    state = info.get("state")
    if state == "rest":
        until = date.fromisoformat(info["until"])
        if today < until:
            return "rest"
        if count(account, datetime.combine(until, datetime.min.time(), tz)) >= REST_TESTS:
            return "resttest"       # 복귀 테스트는 끝났다. 48시간 판정 뒤 status.json을 바꾼다
    elif state not in OPEN_STATES:
        return state or "unknown"   # paused·banned·dead
    if count(account, datetime.combine(today, datetime.min.time(), tz)) >= info.get("daily_cap", DAILY_CAP):
        return "cap"
    return None


def log_post(name, post_id, account, textfile):
    """발행 기록. 대시보드가 게시물 id와 대조해 이 러너를 거치지 않은 발행을 찾는다."""
    new = not POSTED_LOG.exists()
    with POSTED_LOG.open("a", encoding="utf-8") as f:
        if new:
            f.write("# utc\taccount\tplatform\tpost_id\ttextfile\n")
        f.write(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')}\t{account}\t{name}\t{post_id}\t{textfile}\n")


VIDEO_EXT = {".mp4", ".mov"}


def media_kind(name, url, ig=False):
    """파일 확장자로 이미지/영상을 가른다. 필드 이름부터 다르다.

    인스타는 이미지에 media_type을 안 받지만 영상에는 REELS가 필요하다.
    영상 컨테이너는 준비에 30초쯤 걸리는데 wait_ready(5초x20)가 이미 감당한다.
    """
    if Path(name).suffix.lower() in VIDEO_EXT:
        return {"media_type": "REELS" if ig else "VIDEO", "video_url": url}
    return {"image_url": url} if ig else {"media_type": "IMAGE", "image_url": url}


def spoilers(text):
    """본문의 ||구간|| 을 Threads 스포일러로 바꾼다. (표시 제거한 본문, text_entities) 반환.

    offset/length 단위는 문서에 명시가 없다. 우선 코드포인트로 보내고, 이모지·태국어가
    섞인 글로 실제 결과를 한 번 확인한 뒤 SPOILER_UTF16 을 조정한다. 최대 10구간.
    """
    out, ents, pos = [], [], 0
    parts = text.split("||")
    for i, part in enumerate(parts):
        if i % 2 == 1 and part:                  # 홀수 조각 = 스포일러 구간
            ents.append({"entity_type": "SPOILER", "offset": pos, "length": _slen(part)})
        out.append(part)
        pos += _slen(part)
    if len(ents) > 10:
        raise RuntimeError(f"스포일러 구간 {len(ents)}개 — 최대 10")
    return "".join(out), ents


SPOILER_UTF16 = True    # 실측(2026-09-10 daily03dew): 이모지 뒤 구간이 한 글자 밀렸다 → UTF-16. True면 offset/length를 UTF-16 코드 유닛으로 센다


def _slen(s):
    return len(s.encode("utf-16-le")) // 2 if SPOILER_UTF16 else len(s)


def fixed_reply(account, plat):
    """계정 고정 답글. 본문에 ---로 직접 쓰면 그쪽이 우선한다.

    reply_full.txt(링크+튜토리얼)가 있으면 그쪽을 먼저 쓴다. 없으면 링크만.
    """
    d = ROOT / "accounts" / account
    # Threads만 링크+튜토리얼 합본을 쓴다. 인스타는 본문 링크가 안 눌려서
    # "링크는 프로필에" 문구(reply_ig.txt)를 그대로 써야 한다.
    names = (plat["reply"],) if plat["reply"] == "reply_ig.txt" else ("reply_full.txt", plat["reply"])
    for name in names:
        f = d / name
        if f.exists():
            return f.read_text(encoding="utf-8").strip()
    return None


def reply_media(account):
    """고정 답글에 붙일 미디어. accounts/<계정>/reply_media.txt 한 줄, 쉼표 구분."""
    f = ROOT / "accounts" / account / "reply_media.txt"
    if not f.exists():
        return []
    return [x.strip() for x in f.read_text(encoding="utf-8").strip().split(",") if x.strip()]


def reply_block(inline, account):
    """본문 파일의 --- 아래 답글 블록. 첫 줄이 'media: a.mp4,b.png'면 답글 미디어(앞에 !면 스포일러).
    없으면 계정 고정 미디어(reply_media.txt). 반환 (답글 본문, 미디어 목록, 스포일러 여부)."""
    if not inline:
        return None, reply_media(account), False
    lines = inline.splitlines()
    if lines and lines[0].lower().startswith("media:"):
        spec = lines[0].split(":", 1)[1].strip()
        if spec == "-":                      # 답글에 미디어 없음 (계정 기본 tut 영상도 안 붙인다)
            return "\n".join(lines[1:]).strip(), [], False
        spoil = spec.startswith("!")
        media = [x.strip() for x in spec.lstrip("!").split(",") if x.strip()]
        return "\n".join(lines[1:]).strip(), media, spoil
    return inline, reply_media(account), False


def publish(plat, account, text, images, reply=None, ig=False, spoiler_media=False,
            rmedia=None, rspoiler=False):
    token, user = creds(account, ig)
    base = f"{RAW}/{plat['images']}"
    create = f"{user}/{plat['create']}"
    text, ents = spoilers(text)              # 인스타는 스포일러가 없다 — 표시만 지운다
    extra = {}
    if not ig:
        if ents:
            extra["text_entities"] = json.dumps(ents)
        if spoiler_media and images:
            extra["is_spoiler_media"] = "true"
    if len(images) > 1:  # 캐러셀: 장마다 컨테이너를 만들고 전부 준비된 뒤 묶는다
        items = [api(plat, create, token, is_carousel_item="true",
                     **media_kind(i, f"{base}/{i}", ig))["id"] for i in images]
        for i in items:
            wait_ready(plat, i, token)
        kind = {"media_type": "CAROUSEL", "children": ",".join(items)}
    elif images:
        kind = media_kind(images[0], f"{base}/{images[0]}", ig)
    else:
        kind = {"media_type": "TEXT"}
    key = "caption" if ig else "text"
    container = api(plat, create, token, **{key: text}, **kind, **extra)["id"]
    wait_ready(plat, container, token)
    post_id = api(plat, f"{user}/{plat['publish']}", token, creation_id=container)["id"]
    # 본문은 이미 올라갔다. 여기서부터 실패해도 예외를 위로 던지면 안 된다 —
    # 던지면 FAIL로 잡혀 줄이 남고, 30분 뒤 회차가 본문을 또 올린다.
    # 2026-09-11 실제 발생: 말레이시아·터키 계정 reply_full.txt가 500자를 넘어
    # 답글만 거부됐는데 본문이 12회 중복 발행됐다.
    if reply:   # 실패하면 ReplyFailed — 본문은 올라갔으니 호출자가 답글만 예약에 남긴다
        reply_with_retry(plat, account, token, user, base, create, post_id, reply, ig, rmedia, rspoiler)
    return post_id


class ReplyFailed(Exception):
    """본문은 올라갔는데 답글이 REPLY_TRIES번 다 실패했다. post_id를 실어 올린다."""
    def __init__(self, post_id, err):
        super().__init__(err)
        self.post_id = post_id


REPLY_TRIES = 3


def reply_with_retry(plat, account, token, user, base, create, post_id, reply, ig, rmedia, rspoiler):
    """Threads가 방금 만든 답글 컨테이너를 못 찾는 일시 오류(4279009)가 잦다.
    2026-09-13 주말 8건이 이걸로 링크 없이 나갔다. 몇 번 더 밀고, 그래도 안 되면 예약에 남긴다."""
    for i in range(1, REPLY_TRIES + 1):
        try:
            _reply(plat, account, token, user, base, create, post_id, reply, ig, rmedia, rspoiler)
            return
        except Exception as e:
            print(f"REPLY-RETRY {account} {post_id} ({i}/{REPLY_TRIES}): {e}", flush=True)
            if i < REPLY_TRIES:
                time.sleep(10 * i)
    raise ReplyFailed(post_id, f"답글 {REPLY_TRIES}회 실패")


def _reply(plat, account, token, user, base, create, post_id, reply, ig, rmedia, rspoiler):
    if ig:  # 인스타는 댓글 엔드포인트 하나로 끝난다 (스포일러·미디어 없음)
        api(plat, f"{post_id}/comments", token, message=spoilers(reply)[0])
    else:   # Threads는 본문과 똑같이 컨테이너→발행 2단계
        rm = reply_media(account) if rmedia is None else rmedia
        rextra = {"is_spoiler_media": "true"} if (rspoiler and rm) else {}
        if len(rm) > 1:      # 캐러셀: 장마다 컨테이너를 만들고 전부 준비된 뒤 묶는다
            kids = [api(plat, create, token, is_carousel_item="true",
                        **media_kind(m, f"{base}/{m}"))["id"] for m in rm]
            for k in kids:
                wait_ready(plat, k, token)
            rkind = {"media_type": "CAROUSEL", "children": ",".join(kids)}
        elif rm:
            rkind = media_kind(rm[0], f"{base}/{rm[0]}")
        else:
            rkind = {"media_type": "TEXT"}
        reply, rents = spoilers(reply)
        if rents:
            rextra["text_entities"] = json.dumps(rents)
        c = api(plat, create, token, text=reply, reply_to_id=post_id, **rkind, **rextra)["id"]
        wait_ready(plat, c, token)
        api(plat, f"{user}/{plat['publish']}", token, creation_id=c)


def parse(line):
    """한 줄을 (시각, 계정, 본문, threads이미지, ig이미지, 완료집합)으로 푼다."""
    f = line.split("\t")
    when, account, textfile = f[0], f[1], f[2]
    tw = [] if len(f) < 4 or f[3] in ("-", "text") else f[3].lstrip("!").split(",")
    ig = [] if len(f) < 5 or f[4] == "-" else f[4].split(",")
    done = set(f[5].replace("done:", "").split(",")) if len(f) > 5 and f[5] else set()
    if len(f) > 3 and f[3].startswith("!"):
        done.add("!")                          # 스포일러 표시. done 집합에 실어 render까지 보존한다
    if len(f) > 3 and f[3] == "text":
        done.add("text")                       # 글만 올리는 Threads 글(뉴스 계정). 같은 방식으로 render까지 보존한다
    return when, account, textfile, tw, ig, done


def render(when, account, textfile, tw, ig, done):
    mark = "!" if "!" in done else ""
    col = "text" if "text" in done else mark + (",".join(tw) or "-")
    done = done - {"!", "text"}
    cols = [when, account, textfile, col, ",".join(ig) or "-"]
    if done:
        cols.append("done:" + ",".join(sorted(done)))
    return "\t".join(cols)


def main():
    if not os.environ.get("GITHUB_ACTIONS"):
        subprocess.run(["git", "-C", str(ROOT), "pull", "--quiet", "--rebase"], check=False)
    if not SCHEDULE.exists():
        return
    now = datetime.now(timezone.utc)
    kept, finished, changed = [], [], False
    states = json.loads(STATUS.read_text(encoding="utf-8")).get("accounts", {}) if STATUS.exists() else {}

    for line in SCHEDULE.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            kept.append(line)
            continue
        touched = False   # 이 줄에서 이미 나간 것이 있는가
        # 줄 하나가 깨져도(본문 없음, delay: abc 등) 그 줄만 건너뛴다. 여기서 죽으면 앞 줄의 발행 기록까지
        # 저장되지 않아 다음 회차가 같은 글을 또 올린다.
        try:
            when, account, textfile, tw_imgs, ig_imgs, done = parse(line)
            if datetime.fromisoformat(when) > now or any(d.startswith("hold-") for d in done):
                kept.append(line)
                continue

            body, _, inline = (ROOT / textfile).read_text(encoding="utf-8").partition("\n---\n")
            body, inline = body.strip(), inline.strip()
            campaign = campaign_publish.entry(when, account, textfile, tw_imgs, body)
            no_reply = campaign is not None or inline == "noreply"   # 바이럴 글: 고정 답글 없음
            inline = "" if no_reply else inline
            # 답글 블록 첫 줄 "delay: 60"이면 답글을 본문 60분 뒤(그 직전 회차)에 단다. 없으면 다음 회차
            delay = REPLY_DELAY_MIN
            if inline.startswith("delay:"):
                first, _, inline = inline.partition("\n")
                delay = int(first.split(":", 1)[1]) - 5   # cron 30분 주기라 5분 당겨 둬야 그 회차에 걸린다
                inline = inline.strip()
            reply_at = (now + timedelta(minutes=delay)).isoformat()   # 올리기 전에 계산한다. 못 쓸 값(너무 큰 수)이면 여기서 걸려 본문도 안 나간다
            inline, rmedia, rspoiler = reply_block(inline, account)
            if no_reply:
                rmedia = []

            # 지난 회차에 본문만 올라가고 답글이 빠진 행. 답글만 다시 민다.
            for mark in [d for d in done if d.startswith("reply-")]:
                name, post_id = mark[len("reply-"):].split(":", 1)
                plat, is_ig = (INSTAGRAM, True) if name == "ig" else (THREADS, False)
                try:   # 토큰이 없으면(팀원 시크릿 누락) 여기서 죽으면 안 된다 — 앞 줄 발행 기록까지 날아가 중복이 난다
                    token, user = creds(account, is_ig)
                except Exception as e:
                    print(f"REPLY-FAIL {account} {post_id}: 토큰 없음 {e} — 다음 회차 재시도", flush=True)
                    continue
                try:
                    reply_with_retry(plat, account, token, user, f"{RAW}/{plat['images']}",
                                     f"{user}/{plat['create']}", post_id,
                                     inline or fixed_reply(account, plat), is_ig, rmedia, rspoiler)
                except ReplyFailed as e:
                    print(f"REPLY-FAIL {account} {post_id}: {e} — 다음 회차 재시도", flush=True)
                    continue
                print(f"reply-ok {name} {post_id} {account} {textfile}", flush=True)
                done.discard(mark)
                changed = touched = True

            # 새 본문을 올리기 직전에만 운영 규칙을 본다. 답글 재시도(위)는 이미 나간 글이라 막지 않는다.
            tw_on = bool(tw_imgs) or "text" in done   # 글만 올리는 줄도 Threads 대상이다
            if "threads" not in done and tw_on and campaign is None:
                try:
                    scoped_states = kitty_campaign.authorized_states(
                        states, when, account, textfile, tw_imgs, body)
                    why = hold_reason(account, now, scoped_states)
                except Exception as e:   # 하루 건수를 못 세면 이번 회차는 올리지 않는다
                    print(f"SKIP {account}: 하루 건수 조회 실패 {e}", flush=True)
                    # 위에서 답글이 나갔으면 그 표시를 지운 줄로 남긴다. 원래 줄을 남기면 회차마다 같은 답글이 또 달린다
                    kept.append(render(when, account, textfile, tw_imgs, ig_imgs, done) if touched else line)
                    continue
                if why:
                    print(f"HOLD {account} {textfile}: {why}", flush=True)
                    done.add(f"hold-{why}")
                    kept.append(render(when, account, textfile, tw_imgs, ig_imgs, done))
                    changed = True
                    continue

            # 이미지가 준비 안 된 플랫폼은 건너뛴다. 예약은 남아 다음 회차에 다시 본다.
            targets = []
            if "threads" not in done and tw_on:
                targets.append(("threads", THREADS, tw_imgs, False))
            if "ig" not in done and ig_imgs:
                targets.append(("ig", INSTAGRAM, ig_imgs, True))

            for name, plat, imgs, is_ig in targets:
                missing = [i for i in imgs if not (ROOT / plat["images"] / i).exists()]
                if not is_ig:
                    missing += [m for m in rmedia if not (ROOT / plat["images"] / m).exists()]
                if missing:
                    print(f"SKIP {account} {name}: 이미지 없음 {missing}", flush=True)
                    continue
                reply = None if no_reply else (inline or fixed_reply(account, plat))
                # Threads 답글은 본문과 같이 달지 않고 다음 회차(약 30분 뒤)에 단다.
                # 시각을 25분 뒤로 당겨 두면 아래 '답글만 다시 민다' 경로가 다음 회차에 집어간다.
                defer = bool(reply) and not is_ig
                try:
                    post_id = campaign_publish.publish(campaign) if campaign else publish(plat, account, body, imgs,
                                      None if defer else reply, is_ig,
                                      spoiler_media="!" in done, rmedia=rmedia, rspoiler=rspoiler)
                    if defer:
                        done.add(f"reply-{name}:{post_id}")
                        when = reply_at
                except ReplyFailed as e:  # 본문은 올라갔다. 답글만 표시해 두고 다음 회차에 재시도
                    print(f"posted {name} {e.post_id} {account} {textfile}", flush=True)
                    done.add(name)
                    done.add(f"reply-{name}:{e.post_id}")
                    changed = touched = True
                    log_post(name, e.post_id, account, textfile)
                    print(f"REPLY-FAIL {account} {e.post_id}: {e} — 예약에 남김", flush=True)
                    continue
                except Exception as e:  # 실패한 플랫폼만 다음 회차에 재시도
                    print(f"FAIL {account} {name} {textfile}: {e}", flush=True)
                    continue
                print(f"posted {name} {post_id} {account} {textfile}", flush=True)
                done.add(name)
                changed = touched = True
                log_post(name, post_id, account, textfile)   # 표시 뒤에 — 기록 파일이 안 써져도 줄에는 나갔다고 남는다

            # 예약한 플랫폼이 전부 끝났을 때만 줄을 지운다. 파일 정리는 루프 뒤에서 한다 —
            # 여러 줄이 같은 파일(공통 인트로 영상 등)을 쓰면 여기서 옮기는 순간
            # 뒤 줄이 "이미지 없음"으로 죽는다.
            need = {n for n, on in (("threads", tw_on), ("ig", bool(ig_imgs))) if on}
            reply_pending = any(d.startswith("reply-") for d in done)
            if need and need <= (done - {"!", "text"}) and not reply_pending:
                finished.append((textfile, tw_imgs, ig_imgs))
                changed = True
            else:
                kept.append(render(when, account, textfile, tw_imgs, ig_imgs, done))
        except Exception as e:
            print(f"SKIP-LINE {' '.join(line.split()[:3])}: {type(e).__name__} {' '.join(str(e).split())} — 이 줄만 건너뜀",
                  file=sys.stderr, flush=True)
            # 줄은 그대로 둔다. 다만 이미 나간 것이 있으면 그 표시는 남긴다 — 지우면 또 올라간다
            kept.append(render(when, account, textfile, tw_imgs, ig_imgs, done) if touched else line)

    archive(finished, kept)

    if changed:
        SCHEDULE.write_text("\n".join(kept) + "\n", encoding="utf-8")
        sync()


KEEP = ("intro.", "shared.")   # 매 라운드 재사용하는 공통 미디어. done/으로 치우지 않는다.


def archive(finished, kept):
    """끝난 예약의 파일을 done/으로 옮긴다. 남은 예약이 아직 쓰는 파일은 놔둔다."""
    live_text, live = set(), {THREADS["images"]: set(), INSTAGRAM["images"]: set()}
    for line in kept:
        if not line.strip() or line.startswith("#"):
            continue
        try:
            _, _, textfile, tw, ig, _ = parse(line)
        except IndexError:        # 칸이 모자란 깨진 줄(main이 건너뛰고 남긴 것). 가리키는 파일도 없다
            continue
        live_text.add(textfile)
        live[THREADS["images"]] |= set(tw)
        live[INSTAGRAM["images"]] |= set(ig)

    for textfile, tw_imgs, ig_imgs in finished:
        try:
            if textfile not in live_text:
                src = ROOT / textfile
                if src.exists():   # texts/cortex/kr01.txt → done/cortex/kr01.txt (프로젝트 폴더 유지)
                    dst = DONE / Path(textfile).relative_to("texts")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(src, dst)
            # 두 폴더에 같은 파일명이 있을 수 있어 done 아래에서도 폴더를 나눈다
            for folder, imgs in ((THREADS["images"], tw_imgs), (INSTAGRAM["images"], ig_imgs)):
                dest = DONE / folder
                for i in imgs:
                    src = ROOT / folder / i
                    if Path(i).name.startswith(KEEP) or i in live[folder] or not src.exists():
                        continue
                    (dest / i).parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(src, dest / i)
        except Exception as e:    # 이미 나간 글이다. 파일을 못 옮겨도 schedule.txt 저장은 막지 않는다
            print(f"ARCHIVE-FAIL {textfile}: {type(e).__name__} {' '.join(str(e).split())} — 파일은 그 자리에 남음",
                  file=sys.stderr, flush=True)


def sync():
    """게시 결과를 리포에 반영해 다른 기기와 맞춘다. Actions에선 워크플로가 한다."""
    if os.environ.get("GITHUB_ACTIONS"):
        return
    git = ["git", "-C", str(ROOT)]
    subprocess.run(git + ["add", "-A"], check=False)
    subprocess.run(git + ["commit", "--quiet", "-m", "posted"], check=False)
    subprocess.run(git + ["push", "--quiet"], check=False)


if __name__ == "__main__":
    main()


def _selfcheck():
    """확장자 분기만 검사. 영상은 필드 이름부터 달라서 조용히 틀리면 발행이 통째로 깨진다."""
    assert media_kind("a.png", "U") == {"media_type": "IMAGE", "image_url": "U"}
    assert media_kind("a.png", "U", ig=True) == {"image_url": "U"}
    assert media_kind("a.MP4", "U") == {"media_type": "VIDEO", "video_url": "U"}
    assert media_kind("a.mov", "U", ig=True) == {"media_type": "REELS", "video_url": "U"}
    _check_archive()
    _check_hold()
    _check_text_only()
    t, e = spoilers("a||bc||d ||éf||")
    assert t == "abcd éf" and e == [{"entity_type": "SPOILER", "offset": 1, "length": 2},
                                    {"entity_type": "SPOILER", "offset": 5, "length": 2}], (t, e)
    assert spoilers("🐰||x||")[1] == [{"entity_type": "SPOILER", "offset": 2, "length": 1}]  # 이모지 = UTF-16 2유닛
    assert spoilers("no spoiler") == ("no spoiler", [])
    assert reply_block("media: !shared.x.mp4\n링크 https://a", "acc") == ("링크 https://a", ["shared.x.mp4"], True)
    assert reply_block("그냥 답글", "acc")[0] == "그냥 답글" and reply_block("그냥 답글", "acc")[2] is False
    assert reply_block("media: -\n답글만", "acc") == ("답글만", [], False)
    w, a, tf, tw, ig, d = parse("2026-01-01T00:00:00+00:00\tacc\ttexts/x.txt\t!a.png,b.png\t-")
    assert tw == ["a.png", "b.png"] and "!" in d, (tw, d)
    assert render(w, a, tf, tw, ig, d).split("\t")[3] == "!a.png,b.png"
    w, a, tf, tw, ig, d = parse("2026-01-01T00:00:00+00:00\tacc\ttexts/x.txt\ta.png\t-\tdone:threads,reply-threads:123")
    assert "reply-threads:123" in d and render(w, a, tf, tw, ig, d).endswith("done:reply-threads:123,threads"), d
    print("ok")


def _check_hold():
    """운영 규칙 판정. 발행 건수는 가짜 count로 넣는다 — API를 부르지 않는다."""
    now = datetime(2026, 11, 5, 3, 0, tzinfo=timezone.utc)          # 방콕 11/05 10:00
    st = {"pim.pm_02": {"state": "active"}, "o2ndot": {"state": "paused"},
          "inkling01": {"state": "rest", "until": "2026-11-06"},
          "shu.lin_03": {"state": "rest", "until": "2026-11-05"}}
    zero, one, two = (lambda a, s: 0), (lambda a, s: 1), (lambda a, s: 2)
    assert hold_reason("pim.pm_02", now, st, zero) is None
    assert hold_reason("pim.pm_02", now, st, one) == "cap"
    assert hold_reason("o2ndot", now, st, zero) == "paused"
    assert hold_reason("nobody", now, st, zero) == "unknown"
    assert hold_reason("inkling01", now, st, zero) == "rest"      # 대만 11/05 11:00 < until
    assert hold_reason("shu.lin_03", now, st, zero) is None       # 복귀 테스트 첫 건
    assert hold_reason("shu.lin_03", now, st, two) == "resttest"
    st["ac_dd91"] = {"state": "active", "daily_cap": 2}           # 뉴스 계정: 그 계정만 하루 2개
    assert hold_reason("ac_dd91", now, st, one) is None
    assert hold_reason("ac_dd91", now, st, two) == "cap"
    seen = []
    hold_reason("pim.pm_02", now, st, lambda a, s: seen.append(s) or 0)
    assert seen[0].isoformat() == "2026-11-05T00:00:00+07:00", seen   # 현지 자정부터 센다


def _check_text_only():
    """글만 올리는 줄(4열 text): 미디어 없이 Threads 대상이고, 다시 쓸 때 text 표시가 남는다."""
    line = "2026-12-03T10:00:00+00:00\tac_dd91\ttexts/trace/news/kr/a.txt\ttext\t-"
    when, a, tf, tw, ig, done = parse(line)
    assert tw == [] and ig == [] and done == {"text"}, (tw, ig, done)
    assert render(when, a, tf, tw, ig, done) == line
    done |= {"reply-threads:123"}
    assert render(when, a, tf, tw, ig, done).endswith("\ttext\t-\tdone:reply-threads:123")
    assert parse(render(when, a, tf, tw, ig, done))[5] == {"text", "reply-threads:123"}


def _check_archive():
    """여러 줄이 같은 영상을 쓸 때 첫 발행이 그 파일을 뺏어가지 않는지 본다."""
    import tempfile
    global ROOT, DONE
    keep_root, keep_done = ROOT, DONE
    try:
        ROOT = Path(tempfile.mkdtemp())
        DONE = ROOT / "done"
        DONE.mkdir()
        (ROOT / "images").mkdir()
        for n in ("shared.mov", "a.png", "b.png", "intro.mov"):
            (ROOT / "images" / n).write_text("x")
        (ROOT / "texts").mkdir()
        for n in ("one.txt", "two.txt"):
            (ROOT / "texts" / n).write_text("x")

        kept = ["2030-01-01T00:00:00+00:00\tacc\ttexts/two.txt\tshared.mov,b.png\t-"]
        archive([("texts/one.txt", ["shared.mov", "a.png", "intro.mov"], [])], kept)

        assert (ROOT / "images/shared.mov").exists(), "공유 영상이 사라졌다"
        assert (ROOT / "images/b.png").exists()
        assert (DONE / "images/a.png").exists(), "다 쓴 이미지는 치워야 한다"
        assert (ROOT / "images/intro.mov").exists(), "공통 인트로는 늘 남아야 한다"
        assert (DONE / "one.txt").exists()
        assert (ROOT / "texts/two.txt").exists()
    finally:
        ROOT, DONE = keep_root, keep_done

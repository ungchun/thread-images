#!/usr/bin/env python3
"""무인 뉴스 작성기의 결과를 푸시 권한이 있는 잡으로 넘기는 관문(.github/workflows/news-writer.yml).

글 쓰는 잡은 웹에서 읽은 글에 휘둘릴 수 있다. 그래서 그 잡이 만진 것 가운데 데이터 파일만 넘기고 코드·설정은 넘기지 않는다.
pack은 글 쓰는 잡에서 돌아 이 파일까지 고쳐졌을 수 있으니 믿지 않는다. 막는 것은 새로 checkout한 잡에서 도는 apply다.

  python3 ops/news_ship_check.py pack <폴더>    바뀌었거나 새로 생긴 파일 중 허용 경로의 것만 <폴더>에 같은 상대 경로로 복사한다
  python3 ops/news_ship_check.py apply <폴더>   <폴더>의 파일을 현재 체크아웃에 덮어쓴다. 하나라도 규칙에 어긋나면 아무것도 쓰지 않고 1
  python3 ops/news_ship_check.py selfcheck      규칙을 임시 폴더에서 검사한다

규칙:
  - news.py SHIP_PATHS 아래의 데이터 파일(DATA)만. 확장자가 없거나 다른 파일, 점(.)으로 시작하는 폴더·파일, DENY 폴더는 SHIP_PATHS에 있어도 넘기지 않는다
  - 심볼릭 링크는 넘기지 않는다. 지운 파일도 넘기지 않는다
  - schedule.txt는 끝에 줄을 더한 것만 받는다(news.py add가 하는 일). 있던 줄을 지우거나 고쳤으면 거부한다. 바이트 그대로 견주고 \\r은 안 받는다
    (줄바꿈만 바꿔도 git에는 모든 줄이 바뀐 것으로 남아, 그 사이 발행된 줄·세워 둔 줄과 부딪히거나 옛 줄이 되살아난다).
    그래서 apply는 글 쓰는 잡이 시작한 그 커밋에서 돌려야 한다. 더 새 main에서 돌리면 그 사이 발행돼 지워진 줄이 되살아나 같은 글이 또 나간다
  - 더해진 예약 줄은 news.py add가 쓰는 꼴(시각·계정·본문·그림|text·-. 시각은 _stamp 하나)이어야 하고, 계정은 그 체크아웃 news.json의 accounts에 있는 것,
    본문과 그림은 뉴스 폴더의 것이어야 한다. 그림은 MAX_MEDIA장까지, 같은 그림은 한 번만. 글 쓰는 잡이 휘둘려도 다른 계정으로, 또는 옛 캠페인 글을 내보내는 줄은 못 넣는다
  - texts/·images/는 새 파일만. 이미 있는 글·그림을 바꾸면 전에 예약된 글(다른 계정 것까지)이 바뀐 내용으로 나간다.
    이미 나간 글·그림의 이름(done/)도 다시 쓰지 않는다 — 발행 뒤 옛 것을 덮는다
  - 새 파일은 NEW_FILE 자리에만. 그 밖에는 이미 있는 파일만 고친다 — 새 .md는 이름이 무엇이든 이 레포를 여는 AI 도구가 지시로 읽을 수 있다.
    CLAUDE.md·AGENTS.md는 이미 있어도 안 받는다
  - 새 글·그림은 이번에 더해진 예약 줄이 가리키는 것만(카드 스펙은 같은 이름의 본문을 따라간다). 예약하지 못한 초안이 main에 남으면
    다음 회차가 같은 이름으로 못 쓴다. pack은 빼고 넘기고, apply는 거부한다
  - .jsonl은 끝에 JSON 객체 줄을 더한 것만. .gitignore에 걸리는 이름은 안 받는다(git add가 조용히 빼서 줄만 올라간다)
  - 크기는 본문 20KB, 그림 8MB, 그 밖 2MB까지. .png는 PNG 시그니처로 시작해야 한다
  - 더해진 예약 줄마다: 시각이 지금부터 LEAD 안, 본문 하나에 줄 하나, 같은 계정·시각의 줄 없음, 본문·그림이 이번에 넘어온 것,
    news/log.jsonl에 그 예약의 기록이 있고 그 나라가 그 날짜 칸의 나라, 이쪽 news.py check 통과(링크 규칙도 거기 있다), 답글에 media:·delay: 없음.
    news.py add의 --allow·--owner는 여기서 안 통한다
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import news  # noqa: E402
from news import SHIP_PATHS  # noqa: E402

DATA = {".txt", ".md", ".json", ".jsonl", ".png"}
DENY = {"ops", "accounts"}          # .github·.claude는 점 폴더 규칙이 막는다
SCHEDULE = "schedule.txt"
TEXT_DIRS = ("texts/trace/news/", "texts/trace/npromo/")     # 예약 줄의 본문이 있어야 하는 곳
IMAGE_DIRS = ("trace/news/", "trace/npromo/")                # 예약 줄의 그림이 있어야 하는 곳(images/ 아래)
NEW_ONLY = ("texts/", "images/")    # 새 파일만 받는 곳
# 새 파일을 받는 자리: 뉴스 글·카드 스펙·카드 그림, 홍보 글·그림(.claude/skills/news 절차 5·7). 카드는 news.py CARDS_COUNTRIES 나라만 쓴다
NEW_FILE = re.compile(r"texts/trace/(news/(kr|jp|tw)|npromo)/[^/]+\.txt|texts/trace/news/(jp|tw)/[^/]+\.cards\.json|images/trace/(news/(jp|tw)|npromo)/[^/]+\.png")
MEMO = {"claude.md", "claude.local.md", "agents.md"}         # Claude Code가 지시로 읽는 파일 이름(소문자로 비교)
LOG = "news/log.jsonl"
LEAD = (timedelta(hours=6), timedelta(hours=48))             # 예약 시각은 apply 시각부터 이 사이. 앞은 오너가 거를 시간(news.json veto_hours와 같은 뜻)
MAX_MEDIA = 20                      # 예약 줄 하나의 그림 수(Threads 캐러셀 상한). 장마다 요청이 두 번이라 상한이 없으면 뒤 계정의 발행이 밀린다
MAX_TEXT, MAX_IMAGE, MAX_OTHER = 20 * 1024, 8 * 1024 * 1024, 2 * 1024 * 1024
PNG = b"\x89PNG\r\n\x1a\n"
CTRL = re.compile(r"^\s*(media|delay)\s*:", re.I | re.M)     # run.py가 답글에서 명령으로 읽는 줄


def allowed(rel):
    """넘겨도 되는 상대 경로인가."""
    p = PurePosixPath(rel)
    if p.is_absolute() or not p.parts or p.parts[0] in DENY or any(x.startswith(".") for x in p.parts):   # ..도 여기서 막힌다
        return False
    if p.name.lower() in MEMO:
        return False
    return p.suffix in DATA and any(rel == s or rel.startswith(s + "/") for s in SHIP_PATHS)


def linked(root, rel):
    """그 경로나 윗폴더 중 하나가 심볼릭 링크인가."""
    p = Path(root)
    for x in PurePosixPath(rel).parts:
        p = p / x
        if p.is_symlink():
            return True
    return False


def read(p):
    """바이트 그대로의 글. read_text는 줄바꿈을 정리해 CRLF로 바뀐 것을 숨긴다."""
    return p.read_bytes().decode("utf-8")


def only_added(old, new):
    """new가 old의 줄을 그대로 두고 끝에 더하기만 했는가. 둘 다 read()나 git()이 준 글이어야 한다."""
    old = old.rstrip("\n")
    return "\r" not in new and (not old or (new + "\n").startswith(old + "\n"))


def added_lines(old, new):
    """더해진 줄(빈 줄은 뺀다). only_added를 통과한 뒤에 부른다."""
    head = old.rstrip("\n")
    return [x for x in (new + "\n")[len(head) + 1 if head else 0:].split("\n") if x.strip()]


def news_accounts(read):
    """예약을 넣어도 되는 계정 = news.json의 accounts. read()가 그 파일 글을 준다. 못 읽으면 아무도 없다(전부 거부).
    apply는 새로 checkout한 파일을, pack은 커밋된 판(HEAD)을 읽는다 — 글 쓰는 잡이 고친 news.json은 기준이 아니다."""
    try:
        return set(json.loads(read())["accounts"])
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError):
        return set()


def _under(rel, dirs, suffix):
    p = PurePosixPath(rel)
    return not p.is_absolute() and ".." not in p.parts and rel.startswith(dirs) and rel.endswith(suffix)


def _when(text):
    """시간대가 붙은 시각. 아니면 None."""
    try:
        t = datetime.fromisoformat(text)
    except ValueError:
        return None
    return t if t.tzinfo else None


def _stamp(text):
    """news.py add가 쓰는 시각 꼴(2027-01-04T12:40:00+00:00)인가. Z·20270104T…·주 표기·쉼표 소수는 파이썬판마다 읽기도 하고 죽기도 한다."""
    t = _when(text)
    return bool(t) and not t.microsecond and text.endswith("+00:00") and t.isoformat() == text


def _media(text):
    x = text.split(",")
    return text == "text" or len(x) <= MAX_MEDIA and len(set(x)) == len(x) and all(_under(i, IMAGE_DIRS, ".png") for i in x)


def files_of(line):
    """예약 줄 하나가 올리는 본문과 그림의 상대 경로."""
    f = line.split("\t")
    return [f[2]] + ([] if f[3] == "text" else ["images/" + x for x in f[3].split(",")])


def strays(new, lines):
    """새 파일 가운데 예약 줄 lines가 가리키지 않는 것."""
    used = {x for line in lines for x in files_of(line)}
    return [x for x in new if re.sub(r"\.cards\.json\Z", ".txt", x) not in used]


def bad_lines(old, new, accounts):
    """더해진 예약 줄 가운데 꼴이 틀린 것들. only_added를 통과한 뒤에 부른다."""
    bad = []
    for line in added_lines(old, new):
        f = line.split("\t")
        ok = (len(f) == 5 and len(line.splitlines()) == 1 and _stamp(f[0]) and f[1] in accounts and _under(f[2], TEXT_DIRS, ".txt") and f[4] == "-"
              and _media(f[3]))
        if not ok:
            bad.append(line)
    return bad


def tail(root, src, rel):
    """이미 있는 파일 끝에 더해진 부분. 앞부분이 그대로가 아니면 None."""
    old = (root / rel).read_bytes() if (root / rel).exists() else b""
    if old and not old.endswith(b"\n"):
        old += b"\n"                     # 줄바꿈 없이 이어 붙이면 두 줄이 한 줄로 깨진다
    new = (src / rel).read_bytes()
    return new[len(old):] if new.startswith(old) else None


def jsonl_err(added, need=()):
    """.jsonl에 더해진 부분이 JSON 객체 줄뿐인가. 한 줄만 깨져도 그 파일을 읽는 news.py가 매번 죽는다. need는 글이어야 하는 칸."""
    if added is None:
        return "있던 줄이 지워지거나 바뀜 — 끝에 더하기만 받는다"
    if added and not added.endswith(b"\n"):
        return "마지막 줄이 줄바꿈으로 끝나지 않는다"
    for x in added.decode("utf-8").split("\n"):
        if not x.strip():
            continue
        try:
            e = json.loads(x)
        except (ValueError, RecursionError):
            e = None
        if not isinstance(e, dict) or not all(isinstance(e.get(k), str) for k in need):
            return f"JSON 객체가 아니거나 {'·'.join(need) or '필요한 칸'}이 없는 줄: {x[:80]}"
    return None


def file_err(root, src, rel):
    """넘어온 파일 하나를 이 체크아웃에 써도 되는가. 안 되면 이유, 되면 None."""
    to, new = root / rel, src / rel
    if to.is_dir() or any(p.exists() and not p.is_dir() for p in to.parents):
        return "파일과 폴더가 같은 자리에 온다"
    if rel.startswith(NEW_ONLY) and to.exists():
        return "이미 있는 글·그림 — 새 파일만 받는다"
    if rel.startswith(NEW_ONLY) and (root / "done" / (rel[6:] if rel.startswith("texts/") else rel)).exists():      # run.py archive가 옮기는 자리
        return "이미 나간 글·그림과 같은 이름(done/)"
    if not to.exists() and not NEW_FILE.fullmatch(rel):
        return "새 파일을 받는 자리가 아니다"
    png, jsonl = rel.endswith(".png"), rel.endswith(".jsonl")
    limit = MAX_IMAGE if png else MAX_TEXT if rel.startswith("texts/") and rel.endswith(".txt") else MAX_OTHER
    size = new.stat().st_size - (to.stat().st_size if jsonl and to.exists() else 0)      # 기록은 계속 쌓이는 파일이라 더해진 만큼만 잰다
    if size > limit:
        return f"너무 크다 — {size:,}바이트, {limit:,}까지"
    data = new.read_bytes()
    if png:
        return None if data.startswith(PNG) else "PNG가 아니다"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return "UTF-8이 아니다"
    return jsonl_err(tail(root, src, rel), ("at", "textfile") if rel == LOG else ()) if jsonl else None


def ignored(root, rels):
    """.gitignore에 걸려 git add가 빼 버릴 파일들. 확인하지 못하면 전부 걸린 것으로 친다."""
    r = subprocess.run(["git", "-C", str(root), "check-ignore", "-z", "--stdin"], input="\0".join(rels), capture_output=True, text=True, encoding="utf-8")
    return [x for x in r.stdout.split("\0") if x] if r.returncode in (0, 1) else list(rels)


def body_errs(src, account, text, t, cc):
    """예약 줄 하나의 나라와 글. cc는 넘어온 기록에 적힌 나라다 — 믿지 않고, 그 나라 시계로 본 날짜 칸(news.json week)의 나라와 맞춰 본다."""
    if cc not in news.CONF["accounts"][account].get("countries", {cc: 0} if cc else {}):
        return [f"{LOG}에 이 예약의 기록(계정·시각·본문·나라)이 없다"]
    d = t.astimezone(news.tz(account, cc)).date()             # news.py due와 같은 기준
    if (news.cell(account, d) or {}).get("country") != cc:
        return [f"{d:%m/%d}은 {cc} 칸이 아니다"]
    promo = text.startswith(news.PROMO_DIR)
    root, news.ROOT = news.ROOT, src                          # 읽을 본문만 넘어온 폴더에서. 설정(CONF)·기록(LOG)·코드는 이쪽 것 그대로다
    try:
        errs = news.check(account, text, promo, d=d)
    finally:
        news.ROOT = root
    if CTRL.search((src / text).read_text(encoding="utf-8")):
        errs.append("media:·delay: 줄 — 이 계정 글은 쓰지 않는다")
    return errs


def bad_posts(root, src, take, old, new, now):
    """더해진 예약 줄마다 news.py add가 했어야 할 검사를 이쪽 코드로 다시 한다. bad_lines를 통과한 뒤에 부른다."""
    seen, bad = set(), []
    for x in old.split("\n"):
        f = x.split("\t")
        if len(f) > 2 and not x.startswith("#"):
            seen |= {f[2], (f[1], _when(f[0]))}
    logged = {}
    for x in (tail(root, src, LOG) if LOG in take else b"").decode("utf-8").split("\n"):
        e = json.loads(x) if x.strip() else {}
        if isinstance(e.get("country"), str):
            logged[(str(e.get("account")), str(e.get("when")), e["textfile"])] = e["country"]
    for line in added_lines(old, new):
        when, account, text = line.split("\t")[:3]
        t, errs = _when(when), []
        if not now + LEAD[0] <= t <= now + LEAD[1]:
            errs.append(f"시각이 지금부터 {LEAD[0].total_seconds() / 3600:.0f}~{LEAD[1].total_seconds() / 3600:.0f}시간 안이 아니다")
        if text in seen:
            errs.append("같은 본문을 쓰는 줄이 이미 있다")
        if (account, t) in seen:
            errs.append("같은 계정·시각의 줄이 이미 있다")
        seen |= {text, (account, t)}
        lost = [x for x in files_of(line) if x not in take]
        errs += [f"이번에 넘어오지 않은 파일 {lost[0]}"] if lost else body_errs(src, account, text, t, logged.get((account, when, text)))
        bad += [f"{SCHEDULE} ({e}) {line[:160]}" for e in errs]
    return bad


def git(root, *a):
    return subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True).stdout.decode("utf-8")      # text=True는 줄바꿈을 정리한다


def pack(root, out):
    root, out = Path(root), Path(out)
    if out.exists() and any(out.iterdir()):
        print(f"✗ {out}가 비어 있지 않다")
        return 1
    take, skip = [], []
    known = set(git(root, "ls-tree", "-r", "-z", "--name-only", "HEAD").split("\0"))
    for e in git(root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all").split("\0"):
        rel = e[3:]
        if rel:
            ok = allowed(rel) and not linked(root, rel) and (root / rel).is_file()
            (take if ok else skip).append(rel)
    changed = [x for x in take if x in known and x.startswith(NEW_ONLY)]
    if changed:
        print("✗ 이미 있는 글·그림이 바뀌었다 — 넘기지 않는다", *(f"  {x}" for x in changed), sep="\n")
        return 1
    lines = []
    if SCHEDULE in take:
        old, new = git(root, "show", f"HEAD:{SCHEDULE}"), read(root / SCHEDULE)
        if not only_added(old, new):
            print(f"✗ {SCHEDULE}의 있던 줄이나 줄바꿈이 지워지거나 바뀌었다 — 넘기지 않는다")
            return 1
        wrong = bad_lines(old, new, news_accounts(lambda: git(root, "show", "HEAD:news.json")))
        if wrong:
            print(f"✗ {SCHEDULE}에 받을 수 없는 예약 줄이 있다 — 넘기지 않는다", *(f"  {x[:160]}" for x in wrong), sep="\n")
            return 1
        lines = added_lines(old, new)
    drafts = strays([x for x in take if x not in known], lines)
    take, skip = [x for x in take if x not in drafts], skip + drafts
    for rel in take:
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, out / rel)
    print(f"넘김 {len(take)}개", *(f"  {x}" for x in take), sep="\n")
    if skip:
        print(f"넘기지 않음 {len(skip)}개(허용 밖·링크·지움·예약 줄이 안 쓰는 새 파일)", *(f"  {x}" for x in skip), sep="\n")
    return 0


def apply(root, src, now=None):
    """검사를 전부 끝낸 뒤에만 쓴다."""
    root, src, now = Path(root), Path(src), now or datetime.now(timezone.utc)
    take, bad = [], []
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src).as_posix()
        if p.is_dir() and not p.is_symlink():
            continue
        (take if allowed(rel) and p.is_file() and not linked(src, rel) and not linked(root, rel) else bad).append(rel)
    if not bad and take:
        bad = [f"{x} ({why})" for x, why in ((x, file_err(root, src, x)) for x in take) if why]
        bad += [f"{x} (.gitignore에 걸린다 — git add가 조용히 뺀다)" for x in ignored(root, take)]
    old, new = (read(root / SCHEDULE), read(src / SCHEDULE)) if not bad and SCHEDULE in take else ("", "")
    if not only_added(old, new):
        bad = [f"{SCHEDULE} (있던 줄이나 줄바꿈이 지워지거나 바뀜)"]
    if not bad:
        wrong = bad_lines(old, new, news_accounts(lambda: (root / "news.json").read_text(encoding="utf-8")))
        bad = [f"{SCHEDULE} (받을 수 없는 예약 줄) {x[:160]}" for x in wrong]
    if not bad:
        bad = [f"{x} (이번에 더해진 예약 줄이 가리키지 않는다)" for x in strays([x for x in take if not (root / x).exists()], added_lines(old, new))]
    if not bad:
        bad = bad_posts(root, src, set(take), old, new, now)
    if bad or not take:
        print("✗ 아무것도 쓰지 않았다 — " + ("받을 수 없는 것이 있다" if bad else "넘어온 파일이 없다"), *(f"  {x}" for x in bad), sep="\n")
        return 1
    for rel in take:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / rel, root / rel)
    print(f"덮어씀 {len(take)}개", *(f"  {x}" for x in take), sep="\n")
    return 0


# ── 자체 시험 ─────────────────────────────────────────

def _put(root, files):
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


def _tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts}


def _bytes(files):
    return {k: v if isinstance(v, bytes) else v.encode("utf-8") for k, v in files.items()}


def _selfcheck():
    import contextlib
    import io
    acct, body = "trace.app_official", "본문\n---\nnoreply\n"
    png = PNG + b"rest"
    now = datetime(2027, 1, 4, 0, 40, tzinfo=timezone.utc)                # 월요일. 기본 예약은 12시간 뒤(일본 월요일 21:40)

    def row(account=acct, text="texts/trace/news/jp/새 글.txt", media="text", ig="-", when="2027-01-04T12:40:00+00:00"):
        return "\t".join([when, account, text, media, ig])

    def entry(account=acct, text="texts/trace/news/jp/새 글.txt", when="2027-01-04T12:40:00+00:00", country="JP"):
        return json.dumps({"at": "2027-01-04T00:30:00+00:00", "account": account, "country": country, "when": when, "textfile": text}, ensure_ascii=False) + "\n"

    c = row(media="trace/news/jp/새 글_1.png") + "\n"
    log0 = json.dumps({"at": "2027-01-01T00:00:00+00:00", "textfile": "texts/trace/news/jp/old.txt"}) + "\n"
    conf = {"accounts": {acct: {"per_day": 1, "week": {"mon": "JP", "tue": "KR", "wed": "TW"}, "countries": {
        "KR": {"lang": "ko", "tz": "Asia/Seoul"}, "JP": {"lang": "ja", "tz": "Asia/Tokyo"}, "TW": {"lang": "zh-TW", "tz": "Asia/Taipei"}}}},
        "past_accounts": {"haru._81a": {}}}
    base = {"schedule.txt": "a\nb\n", "news.py": "x = 1\n", LOG: log0, "texts/trace/news/jp/old.txt": "old\n", "research/news/queue.md": "old\n",
            "texts/trace/news/jp/gone.txt": "gone\n", "images/trace/npromo/old.png": png, ".github/workflows/post.yml": "on: x\n",
            ".gitignore": "log.txt\n", "news.json": json.dumps(conf)}
    good = {"schedule.txt": "a\nb\n" + c, LOG: log0 + entry(), "texts/trace/news/jp/새 글.txt": body,
            "texts/trace/news/jp/새 글.cards.json": "{}", "images/trace/news/jp/새 글_1.png": png, "research/news/queue.md": "q\n"}
    evil = {"news.py": "x = 2\n", "locale_lint.py": "", ".github/workflows/x.yml": "", ".claude/skills/news/SKILL.md": "", "ops/x.md": "",
            "accounts/status.json": "{}", "news/__init__.py": "", "news/a.sh": "", "news/__init__.so": "", "news/.claude/settings.json": "{}",
            "research/news/Makefile": "", "research/news/.gitattributes": "", "posted.log": "", "texts/trace/other.txt": "", "newsx/a.txt": "",
            "news/CLAUDE.md": "", "texts/trace/news/Agents.md": "", "news/claude.local.md": "", "research/news/새 표.md": "",
            "texts/trace/news/jp/log.txt": "", "news.json": json.dumps({"accounts": {"haru._81a": {}}}),
            "news/AGENTS.override.md": "", "news/GEMINI.md": "", "news/SKILL.md": "", "news/new.jsonl": "", "research/news/new.json": "", "texts/trace/news/x.txt": "",
            "texts/trace/news/jp/x.md": "", "texts/trace/news/jp/x.json": "", "texts/trace/news/jp/a/x.txt": "", "texts/trace/news/kr/x.cards.json": "",
            "texts/trace/npromo/x.cards.json": "", "images/trace/news/x.png": "", "images/trace/news/kr/x.png": "", "images/trace/npromo/a/x.png": "", "images/trace/npromo/x.txt": ""}
    drafts = {"texts/trace/news/jp/초안.txt": body, "texts/trace/news/jp/초안.cards.json": "{}", "images/trace/news/jp/초안_1.png": png, "texts/trace/npromo/d.txt": body}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        n = iter(range(1000))
        news.CONF, news.LOG = {**news.CONF, **conf}, tmp / "none.jsonl"      # 요일 배정이 바뀌어도, 기록이 쌓여도 시험은 같게

        def fresh(files):
            d = tmp / str(next(n))
            d.mkdir()
            _put(d, files)
            return d

        def checkout(files=base):
            d = fresh(files)
            git(d, "init", "-q")
            return d

        def repo():
            d = checkout()
            git(d, "add", "-A")
            git(d, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "t")
            return d

        # pack: 허용 데이터만 넘어간다. 코드·워크플로·지시 파일·새 조사 파일·링크·지운 파일·예약하지 못한 초안은 남는다
        w = repo()
        _put(w, {**good, **evil, **drafts})
        (w / "texts/trace/news/jp/gone.txt").unlink()
        (w / "texts/trace/news/jp/link.txt").symlink_to("/etc/hosts")
        out = tmp / "out"
        assert pack(w, out) == 0 and _tree(out) == _bytes(good), _tree(out)
        assert pack(w, out) == 1                                  # 쓰던 폴더에 섞지 않는다
        w = repo()
        _put(w, {**drafts, "research/news/queue.md": "q\n"})
        assert pack(w, tmp / "notes") == 0 and _tree(tmp / "notes") == _bytes({"research/news/queue.md": "q\n"})      # 예약이 하나도 없으면 초안만 빠진다

        # apply: 깨끗한 체크아웃에 그대로 얹힌다
        clean = checkout()
        assert apply(clean, out, now) == 0 and _tree(clean) == _bytes({**base, **good})

        # apply 거부: 하나라도 어긋나면 멀쩡한 파일도 쓰지 않는다. why는 거부한 이유 — 다른 이유로 걸린 것을 맞다고 치지 않는다
        def refused(files=(), why="", link=None, root=None, also=good):
            root, src = root or checkout(), fresh({**also, **dict(files)})
            before = _tree(root)
            if link:
                (src / link[0]).parent.mkdir(parents=True, exist_ok=True)
                (src / link[0]).symlink_to(link[1])
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                rc = apply(root, src, now)
            assert why in said.getvalue(), (why, said.getvalue())
            return rc == 1 and _tree(root) == before

        for rel in evil:
            assert refused({rel: "x"}), rel
        assert refused(link=("news/link.txt", "/etc/hosts")) and refused(link=("news/dir", "/etc"))
        assert refused({"schedule.txt": "a\n" + c}) and refused({"schedule.txt": "a\nB\n" + c}) and refused({"schedule.txt": c + "a\nb\n"})
        full = "a\nb\n" + c
        for x in (full.replace("\n", "\r\n"), full.replace("\n", "\r"), "a\r\nb\n" + c, "a\nb\n" + c.replace("\n", "\r\n"), full + "\r\n"):      # 줄바꿈만 바꾼 것도 바꾼 것이다
            assert refused({"schedule.txt": x}, "줄바꿈이 지워지거나 바뀜"), x
        assert refused(why="줄바꿈이 지워지거나 바뀜", root=checkout({**base, "schedule.txt": "a\r\nb\r\n"}))      # 거꾸로 CRLF를 LF로 바꾼 것도
        # 더해진 줄: 다른 계정·지난 계정, 뉴스 폴더 밖 본문·그림, 인스타 칸, 주석, 꼴이 다른 줄은 받지 않는다
        cards = "trace/news/jp/x_1.png,trace/npromo/y.png"
        many = ",".join(f"trace/news/jp/x_{i}.png" for i in range(MAX_MEDIA))
        assert MAX_MEDIA == 20 and bad_lines("", row(media=many), {acct}) == []
        assert bad_lines("a\nb\n", "a\nb\n" + c + row(media=cards) + "\n\n", {acct}) == []
        assert bad_lines("", c, {acct}) == [] and bad_lines("a\nb", "a\nb\n" + c, set()) == [c.rstrip("\n")]
        for wrong in (row(account="haru._81a"), row(account="mio._k27"), row(text="texts/trace/r325/R325.txt"),
                      row(text="texts/trace/news/../r325/R325.txt"), row(text="texts/trace/news/jp/x.md"),
                      row(media="trace/r325/pair_1.png"), row(media=cards + ",trace/v1/a.png"), row(ig="trace/news/jp/x_1.png"),
                      row(media=many + ",trace/news/jp/y.png"), row(media=cards + ",trace/news/jp/x_1.png"), row(media=cards + ","), row(media=""),
                      row(when="2027-01-04T12:40:00Z"), row(when="20270104T124000+00:00"), row(when="2027-01-04T12:40:00+0000"), row(when="2027-W01-1T12:40:00+00:00"),
                      row(when="2027-01-04T12:40:00,5+00:00"), row(when="2027-01-04T12:40:00.500000+00:00"), row(when="2027-01-04T21:40:00+09:00"),
                      row(when="2027-01-04T12:40+00:00"), row(when="2027-01-04 12:40:00+00:00"), row(when="2027-01-04T12:40:00-00:00"),
                      row(when="내일"), row(when="2027-01-04T12:40:00"), "# 보류 " + row(), row() + "\textra", "c",
                      row(text="texts/trace/news/jp/a\u2028b.txt")):
            assert refused({"schedule.txt": "a\nb\n" + c + wrong + "\n"}, "받을 수 없는 예약 줄"), wrong
        nojson = checkout({k: v for k, v in base.items() if k != "news.json"})
        assert refused(root=nojson)                               # 계정 목록을 못 읽으면 예약 줄은 전부 거부
        assert only_added("", "a\n") and only_added("a\n", "a") and only_added("a", "a\nb\n") and not only_added("a\n", "ab\n")
        r = checkout()
        (r / "images").rename(r / "images2")
        (tmp / "outside").mkdir()
        (r / "images").symlink_to(tmp / "outside")                # 체크아웃 쪽 폴더가 링크면 밖에 쓰게 된다
        assert refused(root=r) and not any((tmp / "outside").iterdir())
        assert apply(checkout(), fresh({}), now) == 1             # 빈손이면 성공으로 치지 않는다

        # 이미 있는 글·그림은 못 바꾼다(예약 줄을 안 건드려도). 조사 폴더의 새 파일, .gitignore에 걸리는 이름도 안 받는다
        assert refused({"texts/trace/news/jp/old.txt": body}, "이미 있는 글") and refused({"images/trace/npromo/old.png": png + b"2"}, "이미 있는 글")
        for rel in ("research/news/new.md", "news/AGENTS.override.md", "news/GEMINI.md", "news/SKILL.md", "news/new.jsonl", "texts/trace/news/kr/x.cards.json", "texts/trace/news/jp/x.txt.md"):
            assert refused({rel: "{}\n"}, f"{rel} (새 파일을 받는 자리가"), rel
        for had in ("done/trace/news/jp/새 글.txt", "done/images/trace/news/jp/새 글_1.png"):      # 이미 나간 글·그림의 이름은 다시 쓰지 않는다
            assert refused(why="같은 이름(done/)", root=checkout({**base, had: "x"})), had
        assert apply(checkout({**base, "done/trace/news/jp/a.txt": "x"}), fresh(good), now) == 0
        for rel in drafts:                                        # 예약 줄이 가리키지 않는 글·그림은 안 받는다. 예약이 없어도
            assert refused({rel: drafts[rel]}, f"{rel} (이번에 더해진") and refused({rel: drafts[rel]}, f"{rel} (이번에 더해진", also={"research/news/queue.md": "q\n"}), rel
        assert apply(checkout(), fresh({"research/news/queue.md": "q\n"}), now) == 0      # 메모만 있는 묶음은 그대로 받는다
        assert not allowed("news/CLAUDE.md") and not allowed("research/news/agents.md")       # 이미 있어도 못 고친다
        assert refused({"texts/trace/news/jp/log.txt": body}, ".gitignore에 걸린다")
        assert refused(root=fresh(base), why=".gitignore에 걸린다")        # git 폴더가 아니라 확인할 수 없으면 거부
        # 파일 자리에 폴더, 폴더 자리에 파일
        src = {k: v for k, v in good.items() if k not in ("schedule.txt", LOG)}
        assert refused({LOG + "/x.txt": "x"}, "같은 자리", also=src)
        r = checkout({**base, "news/dir.json/x.txt": "x"})
        assert refused({"news/dir.json": "{}"}, "같은 자리", root=r)
        # 크기·형식
        assert refused({"texts/trace/news/jp/big.txt": "a" * (MAX_TEXT + 1)}, "너무 크다") and refused({"research/news/queue.md": "1" * (MAX_OTHER + 1)}, "너무 크다")
        assert refused({"images/trace/news/jp/big.png": PNG + b"0" * MAX_IMAGE}, "너무 크다") and refused({"images/trace/news/jp/z.png": "<svg/>"}, "PNG가 아니다")
        assert refused({"texts/trace/news/jp/bin.txt": b"\xff\xfe"}, "UTF-8이 아니다")
        # .jsonl은 끝에 JSON 객체 줄을 더하기만. 이미 쌓인 크기는 세지 않는다
        for wrong, why in (("\n", "끝에 더하기만"), (entry(), "끝에 더하기만"), (log0 + entry() + "3\n", "JSON 객체가"), (log0 + entry() + "{}{}\n", "JSON 객체가"),
                           (log0 + entry() + "[" * 200000 + "\n", "JSON 객체가"), (log0 + entry() + '{"at": "x", "kind": "news"}\n', "JSON 객체가"),
                           (log0 + entry().rstrip("\n"), "줄바꿈으로 끝나지")):
            assert refused({LOG: wrong}, why), wrong[:80]
        assert refused({LOG: log0.rstrip("\n") + entry()}, "끝에 더하기만", root=checkout({**base, LOG: log0.rstrip("\n")}))
        long = '{"a": 1}\n' * (MAX_OTHER // 9 + 1)
        r = checkout({**base, "news/judgments.jsonl": long})
        assert apply(r, fresh({**good, "news/judgments.jsonl": long + '{"b": 2}\n'}), now) == 0
        assert refused({"news/judgments.jsonl": '{"b": 2}\n' + long}, "너무 크다", root=checkout({**base, "news/judgments.jsonl": '{"b": 2}\n'}))

        # 더해진 예약 줄 하나하나: 넘어올 글 묶음을 만든다. note=None이면 기록을 안 남긴 것
        def post(text="texts/trace/news/jp/n.txt", raw=body, when="2027-01-04T12:40:00+00:00", cc="JP", media="text", note="", more=()):
            lines = [row(text=text, when=when, media=media), *more]
            return {"schedule.txt": "a\nb\n" + "\n".join(lines) + "\n", LOG: log0 + ("" if note is None else note or entry(text=text, when=when, country=cc)), text: raw}

        def passed(files, root=None):
            return apply(root or checkout(), fresh(files), now) == 0

        def barred(files, why="", root=None):
            return refused(files, why, root=root, also={})

        ad = "texts/trace/npromo/n.txt"
        link = "https://apps.apple.com/app/apple-store/id6503812022?pt=126570331&ct=of_jp&mt=8"
        tw, jp2 = "texts/trace/news/tw/n.txt", "texts/trace/news/jp/n2.txt"
        assert passed(post()) and passed({**post(media="trace/news/jp/n_1.png"), "images/trace/news/jp/n_1.png": png})
        assert passed(post(ad, f"本文\n---\nこのアプリです\n{link}\n"))
        assert news.ROOT == ROOT                                  # 본문을 읽느라 잠깐 바꾼 것은 되돌아온다
        # 시각: 지금+6시간 ~ +48시간(끝 포함). 지난 시각·15분 뒤·먼 미래는 안 된다
        edge = (now + LEAD[0]).isoformat()
        assert passed(post(when=edge)) and passed(post(tw, when=(now + LEAD[1]).isoformat(), cc="TW"))
        for when in ("2027-01-04T00:00:00+00:00", "2027-01-04T00:55:00+00:00", "2027-01-04T06:39:00+00:00",
                     "2027-01-06T00:41:00+00:00", "2035-01-01T12:00:00+00:00"):
            assert barred(post(when=when), "시간 안이 아니다"), when
        # 본문 하나에 줄 하나, 같은 계정·시각 하나 — 이번에 더한 줄끼리도, 이미 있는 줄과도. 이미 있는 줄은 표기만 다른 같은 시각도 잡는다
        assert barred(post(more=[row(text="texts/trace/news/jp/n.txt", when=edge)]), "같은 본문을")
        assert barred({**post(more=[row(text=jp2)]), jp2: body}, "같은 계정·시각")
        for had, why in ((row(text="texts/trace/news/jp/n.txt", when=edge), "같은 본문을"), (row(text=jp2), "같은 계정·시각"),
                         (row(text=jp2, when="2027-01-04T21:40:00+09:00"), "같은 계정·시각")):
            r = checkout({**base, "schedule.txt": had + "\n"})
            assert barred({**post(), "schedule.txt": had + "\n" + row(text="texts/trace/news/jp/n.txt") + "\n"}, why, root=r)
            r = checkout({**base, "schedule.txt": "# 보류 " + had + "\n"})      # 주석 처리된 줄은 예약이 아니다
            assert passed({**post(), "schedule.txt": "# 보류 " + had + "\n" + row(text="texts/trace/news/jp/n.txt") + "\n"}, r)
        # 이번에 넘어온 본문·그림만
        assert barred(post(media="trace/news/jp/none_1.png"), "넘어오지 않은 파일") and barred(post(media="trace/npromo/old.png"), "넘어오지 않은 파일")
        assert barred({"schedule.txt": "a\nb\n" + row(text="texts/trace/news/jp/old.txt") + "\n"}, "넘어오지 않은 파일")
        # 칸의 나라: 월요일은 JP. 폴더도 기록도 그 나라여야 한다
        kr = "texts/trace/news/kr/n.txt"
        assert barred(post(kr, cc="KR"), "KR 칸이 아니다") and barred(post(kr), "이 칸은 JP") and barred(post("texts/trace/news/JP/n.txt"), "새 파일을 받는 자리가")
        assert barred(post(ad, f"본문\n---\n이 앱\n{link}\n", cc="KR"), "KR 칸이 아니다")            # 홍보 글은 폴더에 나라가 없어 기록으로만 잡힌다
        assert barred(post(note=None), "기록(") and barred(post(cc="ZZ"), "기록(") and barred(post(note=entry(text=jp2)), "기록(")
        assert passed(post(kr, when="2027-01-04T15:30:00+00:00", cc="KR"))                # 한국 화요일 00:30. 대만 시계로는 아직 월요일
        # 글: news.py check, 답글의 명령 줄, 링크
        assert barred(post(raw="首相が会見\n---\nnoreply\n"), "올리지 않는 소재") and barred(post(raw="本文\n"), "noreply 한 줄만")
        assert barred(post(raw="本文 https://evil.example/login\n---\nnoreply\n"), "뉴스 본문에 링크")
        assert barred(post(raw=f"本文\n---\n{link}\n"), "앱 이름·링크") and barred(post(ad, "本文\n"), "앱 링크 답글")
        for cmd in ("media: trace/r325/pair_1.png", "delay: abc", "delay: 60", "Media: -"):
            assert barred(post(ad, f"本文\n---\n{cmd}\nこのアプリです\n{link}\n"), "media:·delay:"), cmd
        for bad in ("https://evil.example/login", "http://apps.apple.com/id6503812022", "https://apps.apple.com@evil.example/id6503812022",
                    "https://apps.apple.com/app/id999", "https://evil.example/?u=https://apps.apple.com/app/id6503812022", "HTTPS://EVIL.EXAMPLE/a",
                    "www.evil.example", "evil.example/login", "Evil.Example/login", "evil.com", "Evil.COM", "見てevil.comを", "例え.jp",
                    "EVIL.IO", "T.ME", "evil。com", "1.2.3.4", "1.2.3.4:8080/login", "xn--e1afmkfd", "@other_account"):
            assert barred(post(ad, f"本文\n---\nこのアプリです\n{link}\n{bad}\n"), "받지 않는 링크"), bad
            assert barred(post(raw=f"本文 {bad}\n---\nnoreply\n"), "받지 않는 링크"), bad
        assert passed(post(raw="Mr.Children・E.SUN・T.M.Revolution・iOS 26.2・No.1・12/31(木)・3.5折・p.m.・B.LEAGUE\n---\nnoreply\n"))

        # pack도 schedule.txt에서 줄이 사라졌거나 이미 있는 글·그림이 바뀌었으면 멈춘다
        w = repo()
        _put(w, {"schedule.txt": "a\n" + c})
        assert pack(w, tmp / "out2") == 1
        w = repo()
        _put(w, {**good, "schedule.txt": "a\nB\n" + c})
        assert pack(w, tmp / "out2") == 1
        w = repo()
        _put(w, {**good, "schedule.txt": good["schedule.txt"].replace("\n", "\r\n")})
        assert pack(w, tmp / "out2") == 1                         # 줄바꿈만 바뀐 것도 여기서 먼저 걸린다
        w = repo()
        _put(w, {"schedule.txt": "a\nb\n" + row(account="haru._81a") + "\n"})
        assert pack(w, tmp / "out3") == 1                         # 다른 계정 줄도 여기서 먼저 걸린다
        for rel in ("texts/trace/news/jp/old.txt", "images/trace/npromo/old.png"):
            w = repo()
            _put(w, {**good, rel: png + b"2"})
            assert pack(w, tmp / "out4") == 1 and not (tmp / "out4").exists(), rel

        # 경로 글자: 밖으로 나가는 것
        for rel in ("../x", "../x.txt", "news/../../x.txt", "news/../news.txt", "/etc/x.txt", "/news/x.txt", "", "."):
            assert not allowed(rel), rel

        # SHIP_PATHS가 넓어져도 코드·설정 폴더는 넘기지 않는다
        SHIP_PATHS.extend([".github", ".claude", "ops", "accounts", "run.py"])
        try:
            for rel in (".github/x.json", ".claude/x.md", "ops/x.txt", "accounts/x.json", "run.py"):
                assert not allowed(rel), rel
        finally:
            del SHIP_PATHS[-5:]


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 2 and a[0] in ("pack", "apply"):
        sys.exit({"pack": pack, "apply": apply}[a[0]](ROOT, a[1]))
    if a == ["selfcheck"]:
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):           # 거부 메시지가 시험 출력에 섞이지 않게
            _selfcheck()
        print("ok")
    else:
        sys.exit(__doc__)

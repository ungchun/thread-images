#!/usr/bin/env python3
"""회사 공식 계정들의 토큰을 암호화해 레포에 두고, 사람 손 없이 계속 살린다. 계정마다 토큰이 따로다.

  python3 ops/official_token.py seed --account <계정>                            표준 입력의 토큰을 넣는다(처음, 그리고 죽은 토큰을 바꿀 때)
  python3 ops/official_token.py refresh [--min-age-days 7] [--account <계정>]    60일을 다시 채운다(.github/workflows/token-refresh.yml이 매주 부른다)
  python3 ops/official_token.py status [--account <계정>]                        계정마다 만료까지 남은 날 수 한 줄. 네트워크를 쓰지 않는다

<계정>은 accounts/ 아래 폴더 이름이자 Threads username이다. seed는 토큰 주인의 username이 다르거나 폴더가 없으면 아무것도 쓰지 않는다.
refresh·status에 --account가 없으면 아래 두 파일 중 하나라도 있는 계정을 전부 돈다. 한 계정이 실패해도 나머지는 계속하고, 하나라도 실패하면 종료 코드 1이다.

GitHub Actions는 자기 시크릿을 고쳐 쓸 수 없다. 그래서 바뀌는 토큰은 파일로 커밋하고, 바뀌지 않는 열쇠만 시크릿에 둔다. 열쇠는 모든 계정이 같이 쓴다.
  accounts/<계정>/token.enc          토큰과 user_id를 OFFICIAL_TOKEN_KEY(32바이트 hex)로 암호화한 글자 + 변조 확인 줄
  accounts/<계정>/token_status.json  갱신·만료 시각과 마지막 결과. 비밀 없음
발행·수집은 run.py creds()가 load()로 푼다. 열쇠를 잃으면 새 열쇠를 시크릿에 넣고 계정마다 seed를 다시 하면 된다.
계정을 내릴 때는 두 파일을 같이 지운다. token.enc만 없으면 사고로 보고 매주 실패로 알린다.

이 레포는 공개라 파일도 실행 로그도 누구나 본다. 토큰·열쇠는 출력에도 오류 글에도 넣지 않는다.
"""
import argparse
import getpass
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))            # _get이 run.py의 API 주소를 읽는다

KEY_ENV = "OFFICIAL_TOKEN_KEY"
# -md를 적는 이유: 안 적으면 openssl 판마다 다른 기본값을 따른다. 이 맥은 LibreSSL, 러너는 OpenSSL 3이다
CIPHER = ("openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-md", "sha256", "-salt", "-a", "-pass", f"env:{KEY_ENV}")
SEALED = re.compile(r"((?:[A-Za-z0-9+/=]+\n)+)hmac:([0-9a-f]{64})\n")
FILES = ("token.enc", "token_status.json")  # 이 중 하나라도 있으면 여기서 관리하는 계정이다
SOON = timedelta(days=14)                # 이만큼도 안 남았으면 최근에 갱신했어도 다시 갱신한다. 주 1회라 한 번 건너뛰면 두 주가 빈다


class TokenError(RuntimeError):
    """그대로 찍어도 되는 글만 담는다."""


def now():
    return datetime.now(timezone.utc)


def clean(text, *secrets):
    """토큰을 가린 한 줄. 자르기 전에 가린다 — 먼저 자르면 잘린 토큰이 못 가려진 채 남는다."""
    for s in secrets:
        text = text.replace(s, "***").replace(urllib.parse.quote_plus(s), "***")
    text = re.sub(r"((?:access|input)_token=)[^&\s\"']+", r"\1***", text)
    return " ".join(re.sub(r"[\w-]{40,}", "***", text).split())[:200]


# ── 암호화 ──

def _key():
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        raise TokenError(f"{KEY_ENV}가 없다 — 공식 계정 토큰을 풀 수 없다")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", key):
        raise TokenError(f"{KEY_ENV}가 32바이트 hex(64자)가 아니다")
    return key


def _openssl(data, key, *flags):
    """열쇠는 환경변수로만 넘긴다. 명령줄 인자는 다른 프로세스가 볼 수 있다."""
    try:
        r = subprocess.run([*CIPHER, *flags], input=data, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=60, env={**os.environ, KEY_ENV: key})
    except (OSError, subprocess.TimeoutExpired) as e:
        raise TokenError(f"openssl을 돌리지 못했다: {type(e).__name__}") from None
    if r.returncode:
        raise TokenError(f"openssl 실패: {clean(r.stderr, key)}")
    return r.stdout


def _mac(body, key):
    derived = hashlib.sha256(b"token.enc hmac:" + key.encode()).digest()      # 암호화 열쇠를 그대로 두 번 쓰지 않는다
    return hmac.new(derived, body.encode(), hashlib.sha256).hexdigest()


def seal(token, user_id):
    key = _key()
    body = _openssl(json.dumps({"token": token, "user_id": user_id}), key).rstrip("\n") + "\n"
    text = f"{body}hmac:{_mac(body, key)}\n"
    if unseal(text) != (token, user_id):          # 못 푸는 파일로 덮으면 토큰을 잃는다
        raise TokenError("암호화한 것을 다시 풀었더니 다르다")
    return text


def unseal(text):
    """(토큰, user_id). 깨졌거나 바뀐 파일은 풀기 전에 멈춘다."""
    key, m = _key(), SEALED.fullmatch(text)
    if not m:
        raise TokenError("token.enc가 깨졌다 — 암호문이나 hmac 줄의 꼴이 아니다")
    if not hmac.compare_digest(_mac(m[1], key), m[2]):
        raise TokenError(f"token.enc가 바뀌었거나 {KEY_ENV}가 이 파일을 만든 열쇠가 아니다")
    d = json.loads(_openssl(m[1], key, "-d"))
    return d["token"], d["user_id"]


def load(path):
    return unseal(Path(path).read_text(encoding="utf-8", errors="replace"))


# ── API ──

def _get(path, token, **params):
    """run.py api()와 같은 주소·방식(GET, 토큰은 쿼리). 기다리는 시간에 끝이 있고, 오류 글에서 토큰을 가린다."""
    from run import THREADS
    base = THREADS["base"]
    if path == "refresh_access_token":            # 이 주소만 버전이 안 붙는다(refresh.yml과 같다)
        base = base.rsplit("/", 1)[0]
    query = urllib.parse.urlencode({**params, "access_token": token})
    try:
        with urllib.request.urlopen(f"{base}/{path}?{query}", timeout=20) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:           # 실패 이유는 본문에 담겨 온다
        raise TokenError(clean(f"{path} {e.code} {e.read().decode('utf-8', 'replace')}", token)) from None
    except Exception as e:
        raise TokenError(clean(f"{path} {type(e).__name__} {e}", token)) from None
    if not isinstance(d, dict):
        raise TokenError(f"{path} 응답이 JSON 객체가 아니다")
    return d


def whoami(token, account):
    """이 토큰의 user_id. account의 토큰이 아니면 거절한다."""
    me = _get("me", token, fields="id,username")
    if me.get("username") != account:
        raise TokenError(clean(f"토큰 주인이 다르다 — 기대한 계정 {account}, 실제 계정 {me.get('username')}", token))
    if not me.get("id"):
        raise TokenError("me 응답에 id가 없다")
    return str(me["id"])


def debug_expiry(token):
    """debug_token이 말하는 만료 시각. 못 얻으면 None — 모르는 채로도 쓸 수는 있다."""
    try:
        at = int(_get("debug_token", token, input_token=token)["data"]["expires_at"])
        return datetime.fromtimestamp(at, timezone.utc) if at > 0 else None
    except (TokenError, KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


# ── 파일 ──

def managed():
    return sorted({p.parent.name for f in FILES for p in (ROOT / "accounts").glob(f"*/{f}")})


def known(account):
    """accounts/에 있는 폴더 이름만 받는다. 오타로 새 폴더가 생기거나 accounts/ 밖에 쓰는 일이 없다."""
    if account not in {p.name for p in (ROOT / "accounts").glob("*") if p.is_dir()}:
        if not re.fullmatch(r"[\w.]{1,30}", account, re.A):      # 토큰을 이름 자리에 넣은 실수일 수 있다. 되풀이해 찍지 않는다
            raise TokenError("--account에 온 것이 계정 이름의 꼴이 아니다")
        raise TokenError(f"accounts/{account}/ 폴더가 없다 — 이름을 확인한다")
    return account


def _file(account, name):
    return ROOT / "accounts" / account / name


def _write(account, name, text):
    """쓰다 죽어도 반쪽짜리 파일이 남지 않게 옆에 쓰고 바꿔 끼운다."""
    tmp = _file(account, name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, _file(account, name))


def _iso(t):
    return t.isoformat(timespec="seconds") if t else None


def _time(text):
    try:
        t = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else None


def read_status(account):
    try:
        d = json.loads(_file(account, "token_status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def write_status(account, ok, refreshed_at, expires_at, note):
    d = {"ok": ok, "refreshed_at": refreshed_at, "expires_at": expires_at, "checked_at": _iso(now()), "note": note}
    _write(account, "token_status.json", json.dumps(d, ensure_ascii=False, indent=2) + "\n")


def save(account, token, user_id, expires, note):
    _write(account, "token.enc", seal(token, user_id))
    write_status(account, True, _iso(now()), _iso(expires), note)


# ── 명령 ──

def why(e):
    """오류를 그대로 찍어도 되는 글로. 다른 오류의 글에는 무엇이 실렸는지 모르니 종류만 남긴다."""
    return str(e) if isinstance(e, TokenError) else type(e).__name__


def seed(account):
    _key()                                        # 열쇠가 없으면 토큰을 받기 전에 멈춘다
    raw = getpass.getpass(f"{account} 토큰(화면에 안 보인다): ") if sys.stdin.isatty() else sys.stdin.read()
    token = raw.strip()
    if not re.fullmatch(r"[\w.|-]+", token, re.A):
        raise TokenError("표준 입력이 토큰 하나가 아니다 — 비었거나 다른 글자가 섞였다")
    uid, expires = whoami(token, account), debug_expiry(token)
    save(account, token, uid, expires, "처음 넣음")
    print(f"{account}: 저장했다 — {left(account)}")
    if expires and expires - now() < timedelta(days=2):
        print("주의: 곧 만료된다. 60일짜리 장기 토큰이 아니면 연장할 수 없다", file=sys.stderr)
    return 0


def refresh(accounts, min_age_days):
    if not accounts:
        print("아직 연결 전 — token.enc가 있는 계정이 없다(seed로 넣는다)")
        return 0
    code = 0
    for account in accounts:
        try:
            print(f"{account}: {refresh_one(account, min_age_days)}")
        except Exception as e:                    # 한 계정 때문에 나머지 계정의 토큰까지 죽게 두지 않는다
            code = 1
            print(f"{account}: 갱신 실패 — {why(e)}. {left(account)}", file=sys.stderr)
    return code


def refresh_one(account, min_age_days):
    """결과를 말하는 글. 실패하면 token_status.json에 까닭을 적고 그 오류를 다시 낸다."""
    enc = _file(account, "token.enc")
    if not any(_file(account, f).exists() for f in FILES):
        return "아직 연결 전 — token.enc가 없다(seed로 넣는다)"
    st = read_status(account)
    try:
        if not enc.exists():                      # 연결했던 계정인데 토큰 파일만 사라졌다. 조용히 넘기면 발행이 멈춘 것을 아무도 모른다
            raise TokenError("token.enc가 없다(seed로 다시 넣는다)")
        token, _ = load(enc)                      # 건너뛸 때도 풀어 본다. 열쇠가 어긋난 것을 만료 전에 안다
        last, expires = _time(st.get("refreshed_at")), _time(st.get("expires_at"))
        recent = last and now() - last < timedelta(days=min_age_days)
        if st.get("ok") is True and recent and not (expires and expires - now() < SOON):
            return f"건너뜀 — {_iso(last)}에 갱신했다. {left(account)}"
        d = _get("refresh_access_token", token, grant_type="th_refresh_token")
        new, life = d.get("access_token"), d.get("expires_in")
        if not isinstance(new, str) or not new:
            raise TokenError("refresh_access_token 응답에 새 토큰이 없다")
        uid = whoami(new, account)
        save(account, new, uid, now() + timedelta(seconds=life) if isinstance(life, int) and life > 0 else debug_expiry(new), "연장함")
    except Exception as e:                        # 옛 token.enc는 그대로 둔다. 만료 전까지는 그것으로 발행된다
        write_status(account, False, st.get("refreshed_at"), st.get("expires_at"), why(e))
        raise
    return f"갱신했다 — {left(account)}"


def left(account):
    enc, status = (_file(account, f).exists() for f in FILES)
    if not enc:
        return "토큰 없음" if status else "아직 연결 전"      # 토큰이 사라졌는데 적힌 만료일로 "N일 남음"이라 하지 않는다
    expires = _time(read_status(account).get("expires_at"))
    if not expires:
        return "만료 시각 모름"
    return f"만료까지 {(expires - now()).days}일" if expires > now() else "이미 만료됨"


def status(accounts):
    for account in accounts:
        print(f"{account}: {left(account)}")
    if not accounts:
        print("아직 연결 전")
    return 0


class Parser(argparse.ArgumentParser):
    def error(self, message):
        """기본 오류 글은 받은 인자를 그대로 찍는다. 토큰을 인자로 준 실수까지 화면에 남기지 않는다."""
        self.exit(2, "인자가 틀렸다 — 토큰은 인자가 아니라 표준 입력으로 주고, seed에는 --account <계정>을 붙인다. 쓰는 법은 --help\n")


def main(argv=None):
    p = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for cmd in ("seed", "refresh", "status"):
        c = sub.add_parser(cmd)
        c.add_argument("--account", metavar="<계정>", required=cmd == "seed",
                       help="accounts/ 아래 폴더 이름" + ("" if cmd == "seed" else ". 없으면 관리하는 계정 전부"))
        if cmd == "refresh":
            c.add_argument("--min-age-days", type=int, default=7, metavar="N", help="갱신한 지 N일이 안 됐으면 건너뛴다(기본 7)")
    a = p.parse_args(argv)
    try:
        if a.cmd == "seed":
            return seed(known(a.account))
        accounts = managed() if a.account is None else [known(a.account)]
        return refresh(accounts, a.min_age_days) if a.cmd == "refresh" else status(accounts)
    except Exception as e:                        # 트레이스백을 찍지 않는다
        print(f"✗ {why(e)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

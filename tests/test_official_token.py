"""ops/official_token.py와 run.py creds(): 토큰을 암호화해 두고 갱신한다. 값은 전부 가짜고, 소켓을 열면 실패한다."""
import contextlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import textwrap
import unittest
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import run  # noqa: E402
from ops import news_ship_check  # noqa: E402
from ops import official_token as ot  # noqa: E402

A, B = "official.one", "official_two"        # 이름순으로 A가 먼저다
KEY, OTHER_KEY = "0123456789abcdef" * 4, "fedcba9876543210" * 4
OLD, NEW, STRANGER = "FAKEold" + "a1B2" * 20, "FAKEnew" + "c3D4" * 20, "FAKEstranger" + "e5F6" * 20
B_OLD, B_NEW = "FAKEtwo_old" + "g7H8" * 20, "FAKEtwo_new" + "i9J0" * 20
SECRETS = (OLD, NEW, STRANGER, B_OLD, B_NEW, KEY, OTHER_KEY)
T0 = datetime(2027, 1, 4, 3, 37, tzinfo=timezone.utc)
DAY = timedelta(days=1)
# 가짜 토큰을 KEY로 잠근 것. 한쪽에서 만든 파일을 다른 쪽이 풀어야 한다(seed는 맥의 LibreSSL, 갱신은 러너의 OpenSSL 3)
BY_OPENSSL_3 = """U2FsdGVkX1+hkrIeDhGbsYnaXm7Il11KCWSk5iOeYjp+38Ner+4gTkVz2tAYDxbX
hjKt0llq3h2YWsmaL10dnTeGKxYaIiA5NeEW5pBvn5o=
hmac:7737ac99d069bd4cb1374240ba90cd471c744bcc55f5ceb776cc35221989fb6b
"""
BY_LIBRESSL = """U2FsdGVkX1974TUAMUkexsg2U1/E7rKGb79GfbbC864NI43lXDO8BiLZDU/zzv+s
cF4wTS9rgIoVS4JbzqLXfmvMSFTHq+G2XllLWD2gJgM=
hmac:8dd2d60ecc74f9b9d45f23a457a5d77a49ae27c27875ab6f073896a4cf9ca7df
"""


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dir, self.dir_b = self.root / "accounts" / A, self.root / "accounts" / B
        for d in (self.dir, self.dir_b, self.root / "accounts/ordinary"):        # ordinary: 토큰 파일이 없는 보통 계정
            d.mkdir(parents=True)
        self.enc, self.status = self.dir / "token.enc", self.dir / "token_status.json"
        self.now, self.said, self.calls = T0, "", []
        self.owner = {OLD: A, NEW: A, STRANGER: "someone_else", B_OLD: B, B_NEW: B}
        self.debug = {"data": {"expires_at": int((T0 + 60 * DAY).timestamp())}}
        self.renewed = {"access_token": NEW, "token_type": "bearer", "expires_in": 60 * 86400}
        self.renewed_b = {"access_token": B_NEW, "token_type": "bearer", "expires_in": 60 * 86400}
        env = {k: v for k, v in os.environ.items() if not k.startswith("THREADS_")}
        for p in (patch.object(ot, "ROOT", self.root), patch.object(run, "ROOT", self.root),
                  patch.object(ot, "now", lambda: self.now), patch.object(ot, "_get", self.api),
                  patch.object(socket, "socket", side_effect=AssertionError("네트워크를 쓰려 했다")),
                  patch.dict(os.environ, {**env, ot.KEY_ENV: KEY}, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def api(self, path, token, **params):
        """official_token._get 자리의 가짜 Threads."""
        self.calls.append(path)
        d = {"me": {"id": "77" if self.owner.get(token) == B else "42", "username": self.owner.get(token)}, "debug_token": self.debug,
             "refresh_access_token": self.renewed_b if token in (B_OLD, B_NEW) else self.renewed}[path]
        if isinstance(d, Exception):
            raise d
        return d

    def cli(self, *argv, stdin=""):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), patch.object(sys, "stdin", io.StringIO(stdin)):
            try:
                code = ot.main(list(argv))
            except SystemExit as e:
                code = e.code
        self.said += out.getvalue()
        return code

    def seed(self, token, account=A):
        return self.cli("seed", "--account", account, stdin=token)

    def seeded(self, both=False):
        self.assertEqual(self.seed(OLD + "\n"), 0, self.said)
        if both:
            self.assertEqual(self.seed(B_OLD, B), 0, self.said)
        self.calls.clear()

    def state(self, account=A):
        return json.loads((self.root / "accounts" / account / "token_status.json").read_text(encoding="utf-8"))

    def files(self, account=A):
        return {p.name: p.read_bytes() for p in (self.root / "accounts" / account).iterdir()}

    def error(self, f, *a, **k):
        """f가 낸 오류 글. 분명한 오류(TokenError·KeyError)여야 한다."""
        with self.assertRaises((ot.TokenError, KeyError)) as c:
            f(*a, **k)
        self.said += str(c.exception)
        return str(c.exception)

    def tearDown(self):
        """어느 시험이든 출력·오류 글·파일에 토큰과 열쇠가 없다."""
        seen = [self.said] + [p.read_text(encoding="utf-8", errors="replace") for p in self.root.rglob("*") if p.is_file() and p.name != "env.sh"]
        for text in seen:
            for s in SECRETS:
                self.assertNotIn(s[:20], text)


class Seal(Base):
    def test_seed_then_creds(self):
        self.seeded()
        self.assertEqual(run.creds(A), (OLD, "42"))
        self.assertEqual(self.state(), {"ok": True, "refreshed_at": "2027-01-04T03:37:00+00:00", "expires_at": "2027-03-05T03:37:00+00:00",
                                        "checked_at": "2027-01-04T03:37:00+00:00", "note": "처음 넣음"})
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["token.enc", "token_status.json"])

    def test_token_file_wins_over_the_secret_blob(self):
        self.seeded()
        os.environ["THREADS_ACCOUNTS"] = json.dumps({A: {"token": "blob", "user_id": "1"}})
        self.assertEqual(run.creds(A), (OLD, "42"))

    def test_wrong_or_missing_key(self):
        self.seeded()
        os.environ[ot.KEY_ENV] = OTHER_KEY
        self.assertIn("만든 열쇠가 아니다", self.error(run.creds, A))
        os.environ[ot.KEY_ENV] = KEY[:-1]
        self.assertIn("64자", self.error(run.creds, A))
        del os.environ[ot.KEY_ENV]
        self.assertIn("OFFICIAL_TOKEN_KEY가 없다", self.error(run.creds, A))

    def test_changed_file_stops_before_decrypting(self):
        self.seeded()
        good = self.enc.read_text()
        body, mac = good.split("hmac:")
        other = {"A": "B"}
        with patch.object(ot, "_openssl", side_effect=AssertionError("풀기 전에 멈춰야 한다")):
            for i in range(0, len(good), 7):          # 어느 글자를 바꾸든
                self.enc.write_text(good[:i] + other.get(good[i], "A") + good[i + 1:])
                self.assertIn("token.enc가", self.error(run.creds, A))
            for bad in (body, body + "hmac:\n", "hmac:" + mac, good + "x\n", good.upper(), ""):
                self.enc.write_text(bad)
                self.assertIn("token.enc가", self.error(run.creds, A))
            self.enc.write_bytes(b"\xff\xfe" + good.encode())
            self.assertIn("token.enc가", self.error(run.creds, A))

    def test_both_openssl_kinds_read_each_other(self):
        self.assertEqual(ot.unseal(BY_OPENSSL_3), ("FAKE-openssl3-token", "111"))
        self.assertEqual(ot.unseal(BY_LIBRESSL), ("FAKE-libressl-token", "222"))

    def test_key_never_goes_on_the_command_line(self):
        real, seen = subprocess.run, []
        with patch.object(ot.subprocess, "run", side_effect=lambda cmd, **k: seen.append(cmd) or real(cmd, **k)):
            ot.seal(OLD, "42")
        self.assertEqual(len(seen), 2)
        self.assertFalse([x for cmd in seen for x in cmd if KEY in x or OLD in x])

    def test_openssl_failure_is_a_clear_error(self):
        with patch.object(ot, "CIPHER", ("openssl", "enc", "-no-such-cipher")):
            self.assertIn("openssl 실패", self.error(ot.seal, OLD, "42"))
        with patch.object(ot, "CIPHER", ("no-such-openssl",)):
            self.assertIn("openssl을 돌리지 못했다", self.error(ot.seal, OLD, "42"))

    def test_unreadable_result_does_not_replace_the_file(self):
        self.seeded()
        before = self.enc.read_bytes()
        with patch.object(ot, "unseal", return_value=("다른 것", "42")):
            self.assertEqual(self.seed(NEW), 1)
        self.assertEqual(self.enc.read_bytes(), before)


class Seed(Base):
    def test_refuses_another_accounts_token(self):
        self.assertEqual(self.seed(STRANGER), 1)
        self.assertIn(f"기대한 계정 {A}, 실제 계정 someone_else", self.said)
        self.assertEqual(list(self.dir.iterdir()), [])
        self.seeded(both=True)                    # 우리 계정끼리 바꿔 넣어도 있던 파일을 덮지 않는다
        before = self.files(A), self.files(B)
        self.assertEqual((self.seed(B_OLD, A), self.seed(OLD, B)), (1, 1))
        self.assertEqual((self.files(A), self.files(B)), before)

    def test_refuses_an_account_without_a_folder(self):
        before = sorted(self.root.rglob("*"))
        self.owner[OLD] = "typo"                  # 토큰 주인까지 맞아도 폴더가 없으면 멈춘다
        for name in ("typo", "..", ".", "ordinary/", f"../accounts/{A}"):
            self.said = ""
            self.assertEqual(self.seed(OLD, name), 1, name)
            self.assertRegex(self.said, "폴더가 없다|이름의 꼴이 아니다")
        self.assertEqual((self.seed(OLD, ""), self.seed(OLD, STRANGER)), (1, 1))       # 토큰을 이름 자리에 넣은 실수도 찍지 않는다(tearDown)
        self.assertEqual((self.calls, sorted(self.root.rglob("*"))), ([], before))

    def test_account_is_required(self):
        self.assertEqual((self.cli("seed", stdin=OLD), self.calls), (2, []))
        self.assertIn("--account", self.said)

    def test_each_account_keeps_its_own_token(self):
        self.seeded(both=True)
        self.assertEqual((run.creds(A), run.creds(B)), ((OLD, "42"), (B_OLD, "77")))

    def test_refuses_input_that_is_not_one_token(self):
        for bad in ("", "\n", f"{OLD}\n{NEW}", f"export THREADS_TOKEN='{OLD}'"):
            self.assertEqual(self.seed(bad), 1, bad)
        self.assertEqual((self.calls, list(self.dir.iterdir())), ([], []))

    def test_needs_the_key_before_calling_anything(self):
        del os.environ[ot.KEY_ENV]
        self.assertEqual(self.seed(OLD), 1)
        self.assertEqual((self.calls, list(self.dir.iterdir())), ([], []))

    def test_unknown_expiry_is_null_and_still_saved(self):
        for self.debug in (ot.TokenError("400"), {}, {"data": {"expires_at": 0}}, {"data": None}):
            self.seeded()
            self.assertEqual((self.state()["ok"], self.state()["expires_at"]), (True, None))
        self.assertEqual(run.creds(A), (OLD, "42"))

    def test_short_lived_token_is_flagged(self):
        self.debug = {"data": {"expires_at": int((T0 + timedelta(hours=1)).timestamp())}}
        self.seeded()
        self.assertIn("장기 토큰이 아니면", self.said)

    def test_token_given_as_an_argument_is_not_echoed(self):
        for argv in ((OLD,), ("seed", OLD), ("seed", "--account", A, OLD), ("refresh", "--min-age-days", OLD)):
            self.assertEqual(self.cli(*argv), 2)
        self.assertIn("표준 입력", self.said)


class Refresh(Base):
    def test_not_connected_yet(self):
        del os.environ[ot.KEY_ENV]                # 연결 전에는 시크릿도 없다. 매주 실패 알림이 오면 안 된다
        self.assertEqual(self.cli("refresh"), 0)
        self.assertIn("아직 연결 전", self.said)
        self.assertEqual((self.calls, list(self.dir.iterdir())), ([], []))

    def test_token_file_gone_after_connecting(self):
        self.seeded()
        self.enc.unlink()                         # "아직 연결 전"으로 조용히 넘어가면 발행이 멈춘 것을 아무도 모른다
        self.calls.clear()
        self.assertEqual(self.cli("refresh"), 1)
        self.assertEqual((self.calls, self.state()["ok"]), ([], False))
        self.assertFalse(self.enc.exists())
        self.assertIn(f"{A}: 갱신 실패 — token.enc가 없다", self.said)

    def test_recent_is_skipped(self):
        self.seeded()
        before = self.enc.read_bytes(), self.status.read_bytes()
        self.now = T0 + 7 * DAY - timedelta(minutes=1)
        self.assertEqual(self.cli("refresh"), 0)
        self.assertEqual((self.calls, self.enc.read_bytes(), self.status.read_bytes()), ([], *before))
        self.now = T0 + 7 * DAY
        self.assertEqual(self.cli("refresh"), 0)
        self.assertIn("refresh_access_token", self.calls)

    def test_min_age_days(self):
        self.seeded()
        self.now = T0 + 3 * DAY
        self.assertEqual((self.cli("refresh", "--min-age-days", "4"), self.calls), (0, []))
        self.assertEqual((self.cli("refresh", "--min-age-days", "3"), self.calls[0]), (0, "refresh_access_token"))

    def test_success_saves_the_new_token(self):
        self.seeded()
        self.now = T0 + 8 * DAY
        self.assertEqual(self.cli("refresh"), 0)
        self.assertEqual(run.creds(A), (NEW, "42"))
        self.assertEqual(self.state(), {"ok": True, "refreshed_at": "2027-01-12T03:37:00+00:00", "expires_at": "2027-03-13T03:37:00+00:00",
                                        "checked_at": "2027-01-12T03:37:00+00:00", "note": "연장함"})

    def test_missing_expires_in_asks_debug_token(self):
        self.seeded()
        self.now = T0 + 8 * DAY
        self.renewed = {"access_token": NEW}
        self.debug = {"data": {"expires_at": int((T0 + 68 * DAY).timestamp())}}
        self.assertEqual(self.cli("refresh"), 0)
        self.assertEqual(self.state()["expires_at"], "2027-03-13T03:37:00+00:00")

    def test_rejected_keeps_the_old_token(self):
        self.seeded()
        before = self.enc.read_bytes()
        self.now = T0 + 8 * DAY
        self.owner[NEW] = None
        for self.renewed, why in ((ot.TokenError("refresh_access_token 400 만료"), "400 만료"), ({}, "새 토큰이 없다"), ({"access_token": ""}, "새 토큰이 없다"),
                                  ({"access_token": NEW}, "토큰 주인이"), (OSError(OLD), "OSError")):
            self.assertEqual(self.cli("refresh"), 1)
            self.assertEqual(self.enc.read_bytes(), before)
            st = self.state()
            self.assertEqual((st["ok"], st["refreshed_at"], st["expires_at"], st["checked_at"]),
                             (False, "2027-01-04T03:37:00+00:00", "2027-03-05T03:37:00+00:00", "2027-01-12T03:37:00+00:00"))
            self.assertIn(why, st["note"])
        self.assertEqual(run.creds(A), (OLD, "42"))

    def test_failed_last_time_is_not_skipped(self):
        self.seeded()
        self.now, self.renewed = T0 + 1 * DAY, ot.TokenError("500")
        self.assertEqual(self.cli("refresh", "--min-age-days", "0"), 1)
        self.renewed = {"access_token": NEW, "expires_in": 60 * 86400}
        self.assertEqual(self.cli("refresh"), 0)
        self.assertEqual((run.creds(A)[0], self.state()["ok"]), (NEW, True))

    def test_nearly_expired_is_not_skipped(self):
        self.debug = {"data": {"expires_at": int((T0 + 10 * DAY).timestamp())}}      # 발급받은 지 오래된 토큰을 넣었다
        self.seeded()
        self.now = T0 + 5 * DAY
        self.assertEqual(self.cli("refresh"), 0)
        self.assertEqual(run.creds(A)[0], NEW)

    def test_wrong_key_shows_up_before_the_token_dies(self):
        self.seeded()
        os.environ[ot.KEY_ENV] = OTHER_KEY
        self.assertEqual((self.cli("refresh"), self.state()["ok"], self.calls), (1, False, []))


class RefreshMany(Base):
    def refresh(self, *argv):
        """(종료 코드, 찍은 줄들)"""
        self.said = ""
        code = self.cli("refresh", *argv)
        return code, self.said.splitlines()

    def test_one_failure_does_not_stop_the_others(self):
        self.seeded(both=True)
        self.now, self.renewed = T0 + 8 * DAY, ot.TokenError("refresh_access_token 400 만료")
        code, lines = self.refresh()                                                  # 앞 계정이 실패한다
        self.assertEqual((code, run.creds(A)[0], run.creds(B)[0]), (1, OLD, B_NEW))
        self.assertEqual((self.state(A)["ok"], self.state(B)["ok"]), (False, True))
        self.assertEqual(lines, [f"{A}: 갱신 실패 — refresh_access_token 400 만료. 만료까지 52일", f"{B}: 갱신했다 — 만료까지 60일"])
        self.now, self.renewed, self.renewed_b = T0 + 16 * DAY, {"access_token": NEW, "expires_in": 60 * 86400}, ot.TokenError("500")
        self.assertEqual((self.refresh()[0], run.creds(A)[0], run.creds(B)[0]), (1, NEW, B_NEW))      # 뒤 계정이 실패한다
        self.assertEqual((self.state(A)["ok"], self.state(B)["ok"]), (True, False))

    def test_all_accounts_and_only_managed_ones(self):
        self.seeded(both=True)
        self.now = T0 + 8 * DAY
        self.assertEqual(self.refresh(), (0, [f"{A}: 갱신했다 — 만료까지 60일", f"{B}: 갱신했다 — 만료까지 60일"]))
        self.assertEqual(list((self.root / "accounts/ordinary").iterdir()), [])
        code, lines = self.refresh()
        self.assertEqual((code, [x.split(" — ")[0] for x in lines]), (0, [f"{A}: 건너뜀", f"{B}: 건너뜀"]))

    def test_gone_file_does_not_stop_the_others(self):
        self.seeded(both=True)
        self.enc.unlink()
        self.now = T0 + 8 * DAY
        self.assertEqual((self.refresh()[0], self.state(A)["ok"], run.creds(B)[0]), (1, False, B_NEW))

    def test_unwritable_account_does_not_stop_the_others(self):
        """실패했다는 기록조차 못 쓰는 계정이 있어도."""
        self.seeded(both=True)
        self.now, real = T0 + 8 * DAY, ot._write

        def write(account, *a):
            if account == A:
                raise OSError("No space left")
            real(account, *a)
        with patch.object(ot, "_write", write):
            code, lines = self.refresh()
        self.assertEqual((code, len(lines), run.creds(B)[0]), (1, 2, B_NEW))

    def test_named_account_only(self):
        self.seeded(both=True)
        before = self.files(A)
        self.now = T0 + 8 * DAY
        self.assertEqual(self.refresh("--account", B), (0, [f"{B}: 갱신했다 — 만료까지 60일"]))
        self.assertEqual((self.files(A), run.creds(B)[0], self.calls.count("refresh_access_token")), (before, B_NEW, 1))

    def test_named_account_that_is_not_connected_or_not_there(self):
        self.seeded()
        self.assertEqual(self.refresh("--account", B), (0, [f"{B}: 아직 연결 전 — token.enc가 없다(seed로 넣는다)"]))
        for name in ("typo", ""):                 # 빈 이름을 "전부"로 읽지 않는다
            code, lines = self.refresh("--account", name)
            self.assertEqual((code, len(lines)), (1, 1), name)
        self.assertEqual(self.calls, [])

    def test_renewed_token_of_another_account_is_not_saved(self):
        self.seeded(both=True)
        before = self.enc.read_bytes()
        self.now, self.renewed = T0 + 8 * DAY, {"access_token": B_NEW, "expires_in": 60 * 86400}
        self.assertEqual((self.refresh()[0], self.enc.read_bytes()), (1, before))


class Status(Base):
    def line(self, *argv):
        self.said = ""
        self.assertEqual(self.cli("status", *argv), 0)
        return self.said.strip()

    def test_days_left(self):
        self.assertEqual(self.line(), "아직 연결 전")
        self.seeded()
        self.now, os.environ[ot.KEY_ENV] = T0 + 19.5 * DAY, ""
        self.assertEqual((self.line(), self.calls), (f"{A}: 만료까지 40일", []))
        self.now = T0 + 60 * DAY
        self.assertEqual(self.line(), f"{A}: 이미 만료됨")
        for broken in ('{"ok": true, "expires_at": null}', "{", "[]", '{"expires_at": "2027-01-01"}'):
            self.status.write_text(broken)
            self.assertEqual(self.line(), f"{A}: 만료 시각 모름")
        self.status.unlink()                      # 토큰은 있는데 상태 파일이 없다
        self.assertEqual(self.line(), f"{A}: 만료 시각 모름")

    def test_one_line_per_account(self):
        self.seeded()
        self.now = T0 + 10 * DAY
        self.debug = {"data": {"expires_at": int((T0 + 40 * DAY).timestamp())}}
        self.assertEqual(self.seed(B_OLD, B), 0)
        self.calls.clear()
        self.assertEqual((self.line(), self.calls), (f"{A}: 만료까지 50일\n{B}: 만료까지 30일", []))
        self.assertEqual(self.line("--account", B), f"{B}: 만료까지 30일")
        self.assertEqual(self.line("--account", "ordinary"), "ordinary: 아직 연결 전")
        self.assertEqual(self.cli("status", "--account", "typo"), 1)
        self.enc.unlink()                         # 적힌 만료일은 남아 있어도 토큰이 없으면 "50일 남음"이 아니다
        self.assertEqual(self.line(), f"{A}: 토큰 없음\n{B}: 만료까지 30일")


class Api(Base):
    """진짜 _get. urlopen만 가짜다."""

    def setUp(self):
        self.real = ot._get
        super().setUp()

    def ask(self, answer, path="me", **params):
        self.asked = None

        def urlopen(url, timeout=None):
            self.asked, self.timeout = urllib.parse.urlsplit(url), timeout
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer)
        with patch("urllib.request.urlopen", urlopen):
            return self.real(path, OLD, **params)

    def test_same_addresses_as_run(self):
        self.assertEqual(self.ask(b'{"id": "1"}', fields="id,username"), {"id": "1"})
        self.assertEqual(self.asked.geturl().split("?")[0], run.THREADS["base"] + "/me")
        self.assertEqual(urllib.parse.parse_qs(self.asked.query), {"fields": ["id,username"], "access_token": [OLD]})
        self.assertTrue(self.timeout)
        self.ask(b"{}", "refresh_access_token", grant_type="th_refresh_token")
        self.assertEqual(self.asked.geturl().split("?")[0], "https://graph.threads.net/refresh_access_token")      # refresh.yml과 같은 주소

    def test_errors_do_not_carry_the_token(self):
        url = f"https://graph.threads.net/v1.0/me?access_token={OLD}"
        for body in (f"Malformed access token {OLD}", f"bad url {url}&x=1", "x " * 70 + OLD):      # 셋째: 가리기 전에 자르면 토큰 앞 30자가 남는다
            e = urllib.error.HTTPError(url, 400, "Bad", {}, io.BytesIO(json.dumps({"error": {"message": body}}).encode()))
            said = self.error(self.ask, e)
            self.assertIn("me 400", said)
        self.assertIn("timed out", self.error(self.ask, TimeoutError(f"timed out {url}")))
        self.assertIn("JSON", self.error(self.ask, b"<html>"))
        self.assertIn("JSON", self.error(self.ask, b"[]"))
        self.assertEqual(ot.clean("GET ?access_token=short&input_token=tiny&x=1"), "GET ?access_token=***&input_token=***&x=1")
        self.assertEqual(ot.clean("Malformed ab|cd ab%7Ccd", "ab|cd"), "Malformed *** ***")      # 짧은 토큰도, 주소에 실린 꼴도


class OtherAccounts(Base):
    """token.enc가 없는 계정은 전과 똑같다. 열쇠가 없어도 된다."""

    def setUp(self):
        super().setUp()
        del os.environ[ot.KEY_ENV]
        (self.root / "accounts/team").mkdir()
        (self.root / "accounts/team/meta.txt").write_text("KR Asia/Seoul seongji-code")

    def test_env_json(self):
        os.environ["THREADS_ACCOUNTS"] = json.dumps({"a": {"token": "t", "user_id": "1", "ig_token": "i", "ig_user_id": "2"},
                                                     A: {"token": "blob", "user_id": "3"}})
        os.environ["THREADS_SEONGJI_CODE"] = json.dumps({"team": {"token": "tt", "user_id": "9"}})
        self.assertEqual((run.creds("a"), run.creds("a", ig=True), run.creds("team"), run.creds(A)),
                         (("t", "1"), ("i", "2"), ("tt", "9"), ("blob", "3")))
        self.assertRaises(KeyError, run.creds, "nobody")

    def test_local_files(self):
        d = self.root / "accounts/team"
        (d / "env.sh").write_text("export THREADS_TOKEN='t'\nexport THREADS_USER_ID='1'\n")
        (d / "ig_token.txt").write_text("i\n")
        (d / "ig_user_id.txt").write_text("2\n")
        self.assertEqual((run.creds("team"), run.creds("team", ig=True)), (("t", "1"), ("i", "2")))
        self.assertRaises(FileNotFoundError, run.creds, A)

    def test_official_account_has_no_instagram(self):
        os.environ[ot.KEY_ENV] = KEY
        self.seeded()
        os.environ["THREADS_ACCOUNTS"] = json.dumps({A: {"ig_token": "i", "ig_user_id": "2"}})
        self.assertIn("인스타그램을 지원하지 않는", self.error(run.creds, A, ig=True))
        import dashboard
        with patch.object(dashboard, "ROOT", self.root):
            self.assertIsNone(dashboard.ig_token(A))        # 수집은 이 계정의 인스타만 조용히 넘긴다


class Writer(Base):
    def test_news_writer_cannot_change_the_token_files(self):
        """글 쓰는 잡이 만든 묶음은 토큰 파일을 못 바꾼다."""
        for name in ("token.enc", "token_status.json"):
            rel = f"accounts/{A}/{name}"
            (self.root / rel).write_text("있던 것")
            with tempfile.TemporaryDirectory() as src:
                (Path(src) / rel).parent.mkdir(parents=True)
                (Path(src) / rel).write_text("바꾼 것")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = news_ship_check.apply(self.root, src)
            self.assertEqual((code, (self.root / rel).read_text()), (1, "있던 것"))
            self.assertIn(rel, out.getvalue())
            with patch.object(news_ship_check, "SHIP_PATHS", [*news_ship_check.SHIP_PATHS, "accounts"]):
                self.assertFalse(news_ship_check.allowed(rel))


class Workflows(unittest.TestCase):
    FILES = {p.name: p.read_text(encoding="utf-8") for p in (REPO / ".github/workflows").glob("*.yml")}

    def test_every_step_that_uses_creds_gets_the_key(self):
        uses = re.compile(r"python3 (run|dashboard|check|replies|peek)\.py(?! --merge-h48)")      # --merge-h48은 파일만 합친다
        found = {}
        for name, text in self.FILES.items():
            for step in re.split(r"\n      - ", text)[1:]:
                step = "\n".join(x for x in step.split("\n") if not x.lstrip().startswith("#"))
                for m in uses.finditer(step):
                    found.setdefault(m[1], set()).add(name)
                    self.assertIn("OFFICIAL_TOKEN_KEY: ${{ secrets.OFFICIAL_TOKEN_KEY }}", step, name)
        self.assertEqual(found, {"run": {"post.yml"}, "dashboard": {"dashboard.yml", "notion-sync.yml"}, "check": {"check.yml"},
                                 "replies": {"replies.yml"}, "peek": {"peek.yml"}})

    def test_writer_never_gets_the_key(self):
        for name in ("news-writer.yml", "news-snap.yml"):           # 웹 글을 읽는 claude가 도는 워크플로다
            self.assertNotIn("OFFICIAL_TOKEN_KEY", self.FILES[name], name)

    def test_refresh_workflow_keeps_its_promises(self):
        text = self.FILES["token-refresh.yml"]
        steps = {re.search(r"name: (\w+)|uses: (\S+)", s).group(0): s for s in re.split(r"\n      - ", text)[1:]}
        self.assertIn("contents: write", text)
        self.assertIn("ref: ${{ github.ref }}", steps["uses: actions/checkout@v4"])          # 줄 서 있는 동안 바뀐 token.enc를 받는다
        self.assertIn("refresh --min-age-days 6", steps["name: Refresh"])                    # 7이면 늦게 돈 다음 주를 건너뛴다
        self.assertIn("if: ${{ !cancelled() }}", steps["name: commit"])                      # 갱신이 실패해도 ok: false를 올린다
        slack = steps["name: Slack"]
        self.assertIn("if: failure()", slack)
        self.assertLess(slack.index('git restore -q --source "origin/$GITHUB_REF_NAME"'),
                        slack.index("official_token.py status"))                             # 레포에 올라간 상태로 남은 날을 센다

    def test_no_account_name_is_written_in(self):
        """계정이 늘어도 고칠 곳이 없어야 한다."""
        names = {d.name for d in (REPO / "accounts").iterdir() if d.is_dir()} | {"trace.app_official"}      # 폴더가 없어진 옛 공식 계정까지
        for text in (self.FILES["token-refresh.yml"], (REPO / "ops/official_token.py").read_text(encoding="utf-8")):
            self.assertLessEqual(set(re.findall(r"accounts/([^/\s\"']+)/", text)), {"*", "<계정>", "{account}"})
            self.assertEqual([n for n in names if n in text], [])

    def test_refresh_waits_in_the_same_line_as_posting(self):
        block = re.compile(r"^concurrency:\n(?:  .+\n)+", re.M)
        self.assertEqual(block.search(self.FILES["token-refresh.yml"])[0], block.search(self.FILES["post.yml"])[0])


class RefreshSteps(unittest.TestCase):
    """token-refresh.yml의 commit·Slack 단계를 임시 레포에서 그대로 돌린다. curl과 sleep은 가짜다."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.remote, self.work, fake, self.sent = root / "remote.git", root / "work", root / "bin", root / "sent"
        fake.mkdir()
        for name, body in (("curl", 'printf "%s\\0" "$@" > "$SENT"'), ("sleep", "exit 0")):
            (fake / name).write_text(f"#!/bin/bash\n{body}\n")
            (fake / name).chmod(0o755)
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != ot.KEY_ENV},
                    "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "GITHUB_REF_NAME": "main", "SLACK_WEBHOOK_URL": "https://hooks.invalid/x", "SENT": str(self.sent)}
        self.work.mkdir()
        self.git("init", "-q", "--bare", str(self.remote))
        self.git("init", "-q")
        self.git("checkout", "-q", "-b", "main")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.invalid")
        self.git("remote", "add", "origin", str(self.remote))
        self.put("ops/official_token.py", (REPO / "ops/official_token.py").read_text(encoding="utf-8"))
        self.put("accounts/ordinary/meta.txt", "KR Asia/Seoul")

    def git(self, *a):
        return subprocess.run(["git", *a], cwd=self.work, env=self.env, check=True, capture_output=True, encoding="utf-8").stdout

    def put(self, rel, text):
        (self.work / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.work / rel).write_text(text, encoding="utf-8")

    def days(self, account, n):
        at = datetime.now(timezone.utc) + timedelta(days=n, hours=1)
        self.put(f"accounts/{account}/token_status.json", json.dumps({"ok": True, "expires_at": at.isoformat()}))

    def publish(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        self.git("push", "-q", "-u", "origin", "main")

    def step(self, name):
        text = Workflows.FILES["token-refresh.yml"]
        step = next(s for s in re.split(r"\n      - ", text) if s.startswith(f"name: {name}\n"))
        return subprocess.run(["bash", "-e", "-c", textwrap.dedent(step.split("run: |\n", 1)[1])], cwd=self.work, env=self.env,
                              capture_output=True, encoding="utf-8")

    def said(self):
        args = self.sent.read_text(encoding="utf-8").split("\0")
        return json.loads(args[args.index("--data") + 1])["text"]

    def test_commit_takes_every_accounts_files_and_nothing_else(self):
        self.put(f"accounts/{A}/token.enc", "a")
        self.put(f"accounts/{B}/token.enc", "b")
        self.publish()
        self.put(f"accounts/{A}/token.enc", "a2")
        self.days(A, 60)
        self.days(B, 60)
        self.put("accounts/ordinary/meta.txt", "바뀜")
        self.put("stray.txt", "x")
        r = self.step("commit")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("diff", "--name-only", "origin/main~1", "origin/main").split(),
                         [f"accounts/{A}/token.enc", f"accounts/{A}/token_status.json", f"accounts/{B}/token_status.json"])

    def test_commit_with_no_account_yet(self):
        self.publish()
        r = self.step("commit")
        self.assertEqual((r.returncode, self.git("rev-list", "--count", "HEAD").strip()), (0, "1"), r.stderr)

    def test_slack_says_what_the_repo_has_when_the_push_failed(self):
        self.put(f"accounts/{A}/token.enc", "a")
        self.days(A, 40)
        self.put(f"accounts/{B}/token.enc", "b")                # B의 상태 파일은 레포에 아직 없다
        self.publish()
        self.days(A, 60)
        self.days(B, 60)
        (self.remote / "hooks/pre-receive").write_text("#!/bin/sh\nexit 1\n")
        (self.remote / "hooks/pre-receive").chmod(0o755)
        self.assertEqual(self.step("commit").returncode, 1)
        r = self.step("Slack")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.said(), f"공식 계정 토큰 갱신 실패\n{A}: 만료까지 40일\n{B}: 만료 시각 모름")

    def test_slack_after_a_rebase_conflict(self):
        """기다리는 사이 누가 같은 계정을 seed했다. commit이 rebase 도중에 멈춘 채로 Slack이 돈다."""
        self.put(f"accounts/{A}/token.enc", "a")
        self.days(A, 40)
        self.days(B, 20)
        self.publish()
        self.days(A, 50)
        self.publish()
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.days(A, 60)
        self.assertEqual(self.step("commit").returncode, 1)
        r = self.step("Slack")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.said(), f"공식 계정 토큰 갱신 실패\n{A}: 만료까지 50일\n{B}: 토큰 없음")


if __name__ == "__main__":
    unittest.main()

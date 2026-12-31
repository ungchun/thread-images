"""run.py: 예약 줄 하나가 깨져도 나머지 줄의 발행과 기록 저장은 계속한다. 발행 함수는 가짜라 네트워크를 쓰지 않는다."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import run  # noqa: E402

PAST = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="seconds")
OK = "본문\n---\nnoreply\n"


class Rows(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sent = []
        for d in ("texts", "images", "images-ig", "accounts/a", "accounts/b"):
            (self.root / d).mkdir(parents=True)
        # 상한 2: 기록이 안 남으면 다음 회차가 같은 글을 정말로 또 올릴 수 있는 계정
        states = {a: {"state": "active", "daily_cap": 2} for a in "ab"}
        (self.root / "accounts/status.json").write_text(json.dumps({"accounts": states}), encoding="utf-8")
        for p in (patch.object(run, "ROOT", self.root), patch.object(run, "SCHEDULE", self.root / "schedule.txt"),
                  patch.object(run, "DONE", self.root / "done"), patch.object(run, "STATUS", self.root / "accounts/status.json"),
                  patch.object(run, "POSTED_LOG", self.root / "posted.log"),
                  patch.dict(os.environ, {"GITHUB_ACTIONS": "1"}),       # git pull·push를 하지 않는다
                  patch.object(run, "creds", lambda account, ig=False: ("t", "u")),
                  patch.object(run, "posts_since", lambda account, since: sum(a == account for a, _ in self.sent)),
                  patch.object(run, "publish", self.publish)):
            p.start()
            self.addCleanup(p.stop)

    def publish(self, plat, account, text, images, *a, **k):
        self.sent.append((account, text))
        return f"id{len(self.sent)}"

    def row(self, account, name, text=OK, when=PAST, ig="-"):
        if text is not None:
            (self.root / "texts" / name).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return f"{when}\t{account}\ttexts/{name}\ttext\t{ig}"

    def turns(self, rows, n=1):
        """예약표를 쓰고 n회차 돌린다. (남은 줄, 표준 오류)."""
        if rows is not None:
            run.SCHEDULE.write_text("\n".join(rows) + "\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            for _ in range(n):
                run.main()
        return run.SCHEDULE.read_text(encoding="utf-8").splitlines(), err.getvalue()

    def logged(self):
        return [x.split("\t")[4] for x in run.POSTED_LOG.read_text(encoding="utf-8").splitlines()[1:]]

    def test_broken_row_does_not_stop_others_or_repeat_posts(self):
        broken = {
            "못 읽는 delay": self.row("b", "bad.txt", "본문\n---\ndelay: abc\n답글\n"),
            "본문 파일 없음": self.row("b", "none.txt", None),
            "본문이 UTF-8이 아님": self.row("b", "bytes.txt", b"\xff\xfe\x00"),
            "못 읽는 시각": self.row("b", "when.txt", when="내일"),
            "칸이 모자람": PAST + "\tb",
        }
        for name, bad in broken.items():
            with self.subTest(name):
                self.sent.clear()
                run.POSTED_LOG.unlink(missing_ok=True)
                rows, err = self.turns([self.row("a", "one.txt", "앞 줄\n---\nnoreply\n"), bad,
                                        self.row("b", "two.txt", "뒤 줄\n---\nnoreply\n")], n=3)
                self.assertEqual(self.sent, [("a", "앞 줄"), ("b", "뒤 줄")])
                self.assertEqual(self.logged(), ["texts/one.txt", "texts/two.txt"])
                self.assertEqual(rows, [bad])                       # 깨진 줄은 손대지 않고 그대로 둔다
                self.assertEqual(len(err.splitlines()), 3, err)     # 회차마다 이유 한 줄
                self.assertIn("SKIP-LINE", err)

    def test_unusable_delay_is_caught_before_publishing(self):
        # 큰 수는 글을 올린 뒤에야 넘침 오류가 나, 나갔다는 표시 없이 줄이 남았다
        bad = self.row("a", "x.txt", "본문\n---\ndelay: 99999999999999\n답글\n")
        rows, err = self.turns([bad], n=3)
        self.assertEqual((self.sent, rows), ([], [bad]))
        self.assertIn("SKIP-LINE", err)

    def test_mark_survives_when_row_breaks_after_publishing(self):
        # Threads는 나갔는데 그 뒤 인스타 답글 파일을 읽다가 깨지는 줄: 나갔다는 표시까지 잃으면 또 올라간다
        (self.root / "accounts/a/reply_ig.txt").write_bytes(b"\xff\xfe")
        (self.root / "images-ig/i.png").write_text("x")
        rows, err = self.turns([self.row("a", "x.txt", "본문\n---\nmedia: -\n", ig="i.png")], n=3)
        self.assertEqual(self.sent, [("a", "본문")])
        self.assertTrue(rows[0].endswith("done:threads"), rows)
        self.assertIn("SKIP-LINE", err)

    def test_mark_survives_when_log_cannot_be_written(self):
        run.POSTED_LOG.mkdir()                                      # 기록 파일을 못 여는 상황
        self.turns([self.row("a", "x.txt")], n=3)
        self.assertEqual(self.sent, [("a", "본문")])

    def reply_only_turns(self, row, n=3):
        """본문은 이미 나가 답글만 남은 줄을 n회차 돌린다. (단 답글의 글 id들, 남은 줄)."""
        replied = []
        with patch.object(run, "reply_with_retry", lambda plat, account, token, user, base, create, post_id, *a: replied.append(post_id)):
            rows, _ = self.turns([row], n)
        return replied, rows

    def test_reply_is_not_repeated_when_daily_count_fails(self):
        # 인스타 답글을 단 바로 뒤, 같은 줄의 Threads를 올리려다 하루 건수를 못 센 회차: 단 답글을 잊으면 회차마다 또 단다
        line = self.row("a", "x.txt", "본문\n---\n답글\n", ig="i.png") + "\tdone:ig,reply-ig:88"
        with patch.object(run, "posts_since", side_effect=RuntimeError("timeout")):
            replied, rows = self.reply_only_turns(line)
        self.assertEqual((replied, self.sent), (["88"], []))
        self.assertEqual(rows, [line.replace(",reply-ig:88", "")])      # 인스타는 나갔고 Threads는 다음 회차에 다시 본다
        rows, _ = self.turns(None)                                  # 건수를 셀 수 있게 되면 이어서 Threads를 올린다
        self.assertTrue(rows[0].endswith("done:ig,reply-threads:id1,threads"), rows)
        self.assertEqual(self.sent, [("a", "본문")])

    def test_untouched_row_stays_as_it_was_when_daily_count_fails(self):
        # 옆 줄이 나가 예약표를 다시 쓰는 회차라도, 아무것도 안 나간 줄은 표시 순서까지 한 글자도 안 바뀐다
        (self.root / "images-ig/i.png").write_text("x")
        line = self.row("a", "x.txt", ig="i.png") + "\tdone:x,ig"
        other = self.row("b", "y.txt", "옆 줄\n---\nnoreply\n", ig="i.png").replace("\ttext\t", "\t-\t")
        with patch.object(run, "posts_since", side_effect=RuntimeError("timeout")):
            self.assertEqual(self.reply_only_turns(line + "\n" + other), ([], [line]))
        self.assertEqual(self.sent, [("b", "옆 줄")])

    def test_reply_is_not_repeated_when_row_breaks_after_it(self):
        # Threads 답글을 단 뒤 인스타 답글 파일을 읽다가 깨지는 줄
        (self.root / "accounts/a/reply.txt").write_text("답글", encoding="utf-8")
        (self.root / "accounts/a/reply_ig.txt").write_bytes(b"\xff\xfe")
        (self.root / "images-ig/i.png").write_text("x")
        line = self.row("a", "x.txt", "본문\n", ig="i.png") + "\tdone:reply-threads:55,threads"
        replied, rows = self.reply_only_turns(line)
        self.assertEqual((replied, self.sent), (["55"], []))
        self.assertTrue(rows[0].endswith("done:threads"), rows)

    def test_mark_survives_when_reply_failed_and_log_cannot_be_written(self):
        # 본문은 올라가고 답글만 실패했는데 기록 파일도 안 써지는 상황: 나갔다는 표시를 잃으면 본문이 또 올라간다
        run.POSTED_LOG.mkdir()
        (self.root / "images-ig/i.png").write_text("x")
        line = self.row("a", "x.txt", "본문\n---\n답글\n", ig="i.png").replace("\ttext\t", "\t-\t")

        def publish(plat, account, text, images, *a, **k):
            self.sent.append((account, text))
            raise run.ReplyFailed("id1", "x")
        with patch.object(run, "publish", publish):
            rows, _ = self.turns([line])
        self.assertEqual(rows, [line + "\tdone:ig,reply-ig:id1"])
        self.assertEqual(self.reply_only_turns(rows[0]), (["id1"], [""]))
        self.assertEqual(self.sent, [("a", "본문")])

    def test_archive_failure_does_not_lose_the_record(self):
        (self.root / "elsewhere.txt").write_text(OK, encoding="utf-8")       # texts/ 밖이라 done/으로 못 옮긴다
        rows, err = self.turns([f"{PAST}\ta\telsewhere.txt\ttext\t-", self.row("b", "ok.txt")], n=2)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual([x for x in rows if x], [])
        self.assertIn("ARCHIVE-FAIL elsewhere.txt", err)
        self.assertTrue((self.root / "done/ok.txt").exists())


if __name__ == "__main__":
    unittest.main()

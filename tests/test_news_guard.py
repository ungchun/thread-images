"""gate.py 하루 건수, news.py ship·report, 작성기 회차. 임시 폴더와 가짜 원격만 쓴다(네트워크 없음)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import news  # noqa: E402

A = "trace.app_official"                # 테스트 안에서만 쓰는 계정. 실제 news.json·status.json과 상관없이 아래 설정으로 돈다
BY_WEEK = {"per_day": 1, "week": {"mon": "TW", "tue": "JP", "wed": "KR", "thu": "TW", "fri": "JP", "sat": "TW", "sun": "KR"},
           "countries": {"KR": {"lang": "ko", "tz": "Asia/Seoul", "slots": ["07:40", "19:10"]},
                         "JP": {"lang": "ja", "tz": "Asia/Tokyo", "slots": ["07:20", "21:10"]},
                         "TW": {"lang": "zh-TW", "tz": "Asia/Taipei", "slots": ["08:10", "20:40"]}}}
WHEN = "2027-01-04T12:46:00+00:00"      # 월요일 = 대만 저녁 칸
NEWS, PROMO = "texts/trace/news/tw/", "texts/trace/npromo/"
NOTES = "research/news/queue.md"
BODY = "週一要記得的三件事 {}\n---\nnoreply\n"


def row(text, when=WHEN):
    return f"{when}\t{A}\t{text}\ttext\t-"


class Repo(unittest.TestCase):
    """gate.py와 news.py가 도는 가장 작은 레포."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.root = self.tmp / "seed"
        (self.root / "accounts" / A).mkdir(parents=True)
        for f in REPO.glob("*.py"):
            shutil.copy(f, self.root)
        for f in ("team.json", ".gitignore"):
            shutil.copy(REPO / f, self.root / f)
        conf = json.loads((REPO / "news.json").read_text(encoding="utf-8"))          # 나머지 설정은 실제 것 그대로
        self.write(self.root, "news.json", json.dumps({**conf, "accounts": {A: BY_WEEK}}, ensure_ascii=False))
        status = json.loads((REPO / "accounts/status.json").read_text(encoding="utf-8"))
        status["accounts"][A] = {"state": "official", "daily_cap": 1}
        self.write(self.root, "accounts/status.json", json.dumps(status, ensure_ascii=False))
        self.write(self.root, f"accounts/{A}/meta.txt", "KR Asia/Seoul\n")
        shutil.copytree(REPO / "research/lint", self.root / "research/lint")
        self.write(self.root, NOTES, "# 소재\n- 처음 소재\n")
        self.write(self.root, "schedule.txt", "# 예약\n")
        self.write(self.root, "posted.log", "# utc\taccount\tplatform\tpost_id\ttextfile\n")
        self.write(self.root, "news/log.jsonl", "")
        self.env = {**os.environ, "TRACE_NEWS_CACHE": str(self.tmp / "cache"), "PYTHONDONTWRITEBYTECODE": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    **{f"GIT_{who}_{k}": "t@t" for who in ("AUTHOR", "COMMITTER") for k in ("NAME", "EMAIL")}}

    def write(self, root, path, text):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")

    def append(self, root, path, text):
        self.write(root, path, (root / path).read_text(encoding="utf-8") + text)

    def book(self, root, text, when=WHEN, body=True):
        """news.py add가 남기는 것과 같은 모양: 본문 + 예약 줄 + 기록."""
        if body:
            self.write(root, text, BODY.format(Path(text).stem))
        self.append(root, "schedule.txt", row(text, when) + "\n")
        self.append(root, "news/log.jsonl", json.dumps({"at": "2026-12-30T00:00:00+00:00", "account": A, "country": "TW",
                                                        "when": when, "textfile": text, "kind": "news"}) + "\n")

    def py(self, *args, root=None):
        p = subprocess.run([sys.executable, "-W", "ignore", *args], cwd=root or self.root, capture_output=True, text=True, env=self.env)
        return p.returncode, p.stdout + p.stderr


class Gate(Repo):
    def test_same_minute_rows_count_separately(self):
        self.book(self.root, NEWS + "a1.txt")
        self.assertEqual(self.py("gate.py")[0], 0)
        self.book(self.root, NEWS + "a2.txt")
        code, out = self.py("gate.py")
        self.assertEqual(code, 1)
        self.assertIn("하루 1개 상한 초과 (2건", out)

    def test_add_shows_why_gate_crashed(self):
        self.book(self.root, NEWS + "gone.txt", "2027-01-07T12:46:00+00:00", body=False)      # 본문 없는 줄이 있으면 gate가 예외로 죽는다
        self.write(self.root, NEWS + "a1.txt", BODY.format("a1"))
        before = (self.root / "schedule.txt").read_text(encoding="utf-8")
        code, out = self.py("news.py", "add", A, "2027-01-04T20:46", NEWS + "a1.txt", "--topic", "t", "--evergreen")
        self.assertEqual(code, 1)
        self.assertIn("FileNotFoundError", out)
        self.assertIn("gone.txt", out)
        self.assertEqual((self.root / "schedule.txt").read_text(encoding="utf-8"), before)

    def test_add_rejects_links_so_the_writer_can_fix_them(self):
        # 관문(ops/news_ship_check.py)과 같은 규칙. 여기서 못 걸러 내면 그 회차의 묶음이 통째로 버려진다
        before = (self.root / "schedule.txt").read_text(encoding="utf-8")
        add = ("news.py", "add", A, "2027-01-04T20:46", NEWS + "a1.txt", "--topic", "t", "--evergreen")
        for bad in ("evil.com", "T.ME", "evil。com", "1.2.3.4:8080/login", "@other"):
            self.write(self.root, NEWS + "a1.txt", BODY.format(bad))
            code, out = self.py(*add)
            self.assertEqual(code, 1, out)
            self.assertIn(f"받지 않는 링크 {bad} ", out)
            self.assertEqual((self.root / "schedule.txt").read_text(encoding="utf-8"), before)
        self.write(self.root, NEWS + "a1.txt", BODY.format("Mr.Children"))
        self.assertNotIn("받지 않는 링크", self.py(*add)[1])


class Report(Repo):
    def test_past_accounts_keep_their_rows(self):
        past = {"ac_dd91": ("KR", 12), "haru._81a": ("JP", 67), "yuting._066": ("TW", 44)}
        posts = []
        for i, a in enumerate(past):
            posts += [{"id": f"{a}n", "views": 100 + i}, {"id": f"{a}p", "views": 10 + i}]
            self.append(self.root, "posted.log", f"2026-12-10T00:00:00+00:00\t{a}\tthreads\t{a}n\ttexts/trace/news/kr/{i}.txt\n"
                                                 f"2026-12-11T00:00:00+00:00\t{a}\tthreads\t{a}p\ttexts/trace/npromo/{i}.txt\n")
        self.write(self.root, "dashboard.json", json.dumps({"posts": posts}))
        conf = json.loads((self.root / "news.json").read_text(encoding="utf-8"))
        conf["past_accounts"] = {a: {"country": cc, "baseline": b} for a, (cc, b) in past.items()}

        def rows(c):
            self.write(self.root, "news.json", json.dumps(c, ensure_ascii=False))
            code, out = self.py("news.py", "report")
            self.assertEqual(code, 0, out)
            return [x for x in out.splitlines() if x.startswith(tuple(f"| {a} |" for a in past))]

        old = {**conf, "accounts": {a: {**c, "lang": "x", "slots": ["07:40"]} for a, c in conf["past_accounts"].items()}}
        del old["past_accounts"]
        self.assertEqual(rows(old)[0], "| ac_dd91 | 뉴스 | 12 | 1 | 100 | 1 | 10 | 8.3배 |")
        self.assertEqual(rows(conf), rows(old))        # 계정을 past_accounts로 옮겨도 같은 줄이 나온다
        both = {**conf, "accounts": {**conf["accounts"], "ac_dd91": old["accounts"]["ac_dd91"]}}
        self.assertEqual(Counter(rows(both)), Counter(rows(old)))      # 양쪽에 있어도 한 번만


class Ship(Repo):
    """글을 쓰는 사이 main이 바뀐 경우. ship = 작성기 체크아웃, post = 발행 회차(또는 사람)의 체크아웃."""

    def setUp(self):
        super().setUp()
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", "origin.git")
        self.git(self.root, "init", "-q", "-b", "main")
        self.git(self.root, "remote", "add", "origin", str(self.tmp / "origin.git"))

    def git(self, root, *args):
        p = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, f"{args}: {p.stderr}")
        return p.stdout

    def start(self, *texts):
        for i, text in enumerate(texts):
            self.book(self.root, text, f"2026-12-{29 + i}T12:23:00+00:00")
        self.push(self.root, "seed")
        for name in ("ship", "post"):
            self.git(self.tmp, "clone", "-q", "origin.git", name)
        self.ship, self.post = self.tmp / "ship", self.tmp / "post"
        self.git(self.ship, "checkout", "-q", "--detach")

    def push(self, root, msg):
        self.git(root, "add", "-A")
        self.git(root, "commit", "-qm", msg)
        self.git(root, "push", "-q", "origin", "HEAD:main")

    def published(self, text):
        """run.py가 그 줄을 올린 뒤의 모습: 줄이 지워지고 본문은 done/으로."""
        lines = (self.post / "schedule.txt").read_text(encoding="utf-8").splitlines()
        when, = [x.split("\t")[0] for x in lines if text in x]
        self.write(self.post, "schedule.txt", "\n".join(x for x in lines if text not in x) + "\n")
        dst = self.post / "done" / Path(text).relative_to("texts")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(self.post / text), str(dst))
        self.append(self.post, "posted.log", f"{when}\t{A}\tthreads\t{text}\t{text}\n")

    def main(self, path):
        return self.git(self.tmp / "origin.git", "show", f"main:{path}")

    def booked(self):
        return [x.split("\t")[2] for x in self.main("schedule.txt").splitlines() if x and not x.startswith("#")]

    def check_after_publish(self, old, gone, new):
        """글을 쓰는 사이 old[gone]이 나갔다. 새 줄은 남고, 나간 줄은 되살아나지 않는다."""
        self.start(*old)
        self.book(self.ship, new)
        for i in gone:
            self.published(old[i])
        self.push(self.post, "posted")
        code, out = self.py("news.py", "ship", root=self.ship)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.booked(), [x for i, x in enumerate(old) if i not in gone] + [new])
        self.assertIn(Path(new).stem, self.main(new))

    # 발행이 그 폴더의 마지막 글을 done/으로 옮긴 경우. git이 폴더 이름이 바뀐 것으로 보면 부딪힌다
    def test_promo_folder_emptied_by_publish(self):
        self.check_after_publish([PROMO + "old.txt"], [0], PROMO + "new.txt")

    def test_news_folder_emptied_by_publish(self):
        self.check_after_publish([NEWS + "old0.txt", NEWS + "old1.txt"], [0, 1], NEWS + "new.txt")

    def test_middle_row_published(self):
        self.check_after_publish([NEWS + "old0.txt", NEWS + "old1.txt"], [0], NEWS + "new.txt")

    def test_last_row_published(self):
        self.check_after_publish([NEWS + "old0.txt", NEWS + "old1.txt"], [1], NEWS + "new.txt")

    def test_notes_conflict_takes_theirs_and_keeps_the_booking(self):
        self.start(NEWS + "old.txt")
        self.book(self.ship, NEWS + "new.txt")
        self.append(self.ship, NOTES, "- 작성기가 넣은 소재\n")
        self.append(self.post, NOTES, "- 사람이 넣은 소재\n")
        self.push(self.post, "human")
        code, out = self.py("news.py", "ship", root=self.ship)
        self.assertEqual(code, 0, out)
        self.assertIn(NOTES, out)                                          # 버린 쪽이 있으면 알린다
        self.assertEqual(self.main(NOTES), "# 소재\n- 처음 소재\n- 사람이 넣은 소재\n")
        self.assertEqual(self.booked(), [NEWS + "old.txt", NEWS + "new.txt"])

    def test_notes_deleted_on_main_stay_deleted(self):
        self.start(NEWS + "old.txt")
        self.book(self.ship, NEWS + "new.txt")
        self.append(self.ship, NOTES, "- 작성기가 넣은 소재\n")
        (self.post / NOTES).unlink()
        self.push(self.post, "human")
        code, out = self.py("news.py", "ship", root=self.ship)
        self.assertEqual(code, 0, out)
        self.assertNotIn(NOTES, self.git(self.tmp / "origin.git", "ls-tree", "-r", "--name-only", "main").split())
        self.assertEqual(self.booked()[-1], NEWS + "new.txt")

    def test_other_conflicts_still_stop(self):
        self.start(NEWS + "old.txt")
        self.book(self.ship, NEWS + "new.txt")
        self.write(self.post, NEWS + "new.txt", "저쪽이 만든 같은 이름의 글\n")
        self.push(self.post, "human")
        code, out = self.py("news.py", "ship", root=self.ship)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.booked(), [NEWS + "old.txt"])

    def test_ship_shows_why_gate_crashed(self):
        self.start(NEWS + "old.txt")
        self.book(self.ship, NEWS + "new.txt")
        self.book(self.post, NEWS + "gone.txt", "2027-01-07T12:46:00+00:00", body=False)
        self.push(self.post, "human")
        code, out = self.py("news.py", "ship", root=self.ship)
        self.assertEqual(code, 1)
        self.assertIn("FileNotFoundError", out)


class WriterRuns(unittest.TestCase):
    def test_every_slot_is_seen_by_two_runs(self):
        """news-writer.yml의 회차가 정시에 돌 때, 어느 한 회차가 실패해도 다른 회차가 그 칸을 본다.
        due가 낸 칸은 글을 쓰고 올릴 때까지도 veto_hours보다 멀어야 한다(아니면 관문이 그 회차를 통째로 거부한다)."""
        yml = (REPO / ".github/workflows/news-writer.yml").read_text(encoding="utf-8")
        crons = [(int(h), int(m)) for m, h in re.findall(r"^\s*- cron: '(\d+) (\d+) \* \* \*'", yml, re.M)]
        first, days, writing = date(2027, 1, 1), 120, timedelta(minutes=60)      # 글 쓰는 데 7~60분
        with tempfile.TemporaryDirectory() as tmp:
            nothing = Path(tmp) / "none"
            with patch.object(news, "SCHEDULE", nothing), patch.object(news, "POSTED", nothing), patch.object(news, "LOG", nothing):
                got = [(now, s) for i in range(-2, days + 1) for h, m in crons
                       for now in [datetime(first.year, first.month, first.day, h, m, tzinfo=timezone.utc) + timedelta(days=i)]
                       for s in news.due(now=now)]
        seen = Counter(s["local"][:10] for _, s in got)
        short = {d: seen[d] for d in ((first + timedelta(days=i)).isoformat() for i in range(days))
                 if seen[d] < 2 and any(news.cell(a, date.fromisoformat(d)) for a in news.CONF["accounts"])}
        self.assertEqual(short, {})
        for now, s in got:
            when = datetime.fromisoformat(s["local"]).replace(tzinfo=news.tz(s["account"], s["country"]))
            self.assertGreaterEqual(when - (now + writing), timedelta(hours=news.CONF["veto_hours"]), s)

    def test_due_leaves_time_to_write(self):
        """veto_hours를 막 넘긴 칸은 내지 않는다. 글을 다 쓰면 veto_hours 안으로 들어와 관문이 거부한다."""
        with tempfile.TemporaryDirectory() as tmp:
            nothing = Path(tmp) / "none"
            with patch.object(news, "SCHEDULE", nothing), patch.object(news, "POSTED", nothing), patch.object(news, "LOG", nothing):
                s = news.due(now=datetime(2027, 1, 4, 0, 0, tzinfo=timezone.utc))[0]
                when = datetime.fromisoformat(s["local"]).replace(tzinfo=news.tz(s["account"], s["country"]))
                lead = timedelta(hours=news.CONF["veto_hours"])
                shown = {m: s["local"] in [x["local"] for x in news.due(now=when - lead - timedelta(minutes=m))] for m in (0, 5, 59, 60)}
        self.assertEqual(shown, {0: False, 5: False, 59: False, 60: True})


if __name__ == "__main__":
    unittest.main()

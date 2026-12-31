import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import locale_lint as L  # noqa: E402
import separation as S  # noqa: E402


def rules(text, lang, sev="block"):
    return [f for f in L.lint(text, lang) if f.severity == sev]


def has(text, lang, match, sev="block"):
    return any(match in f.match for f in rules(text, lang, sev))


class TW(unittest.TestCase):
    def test_mainland_terms(self):
        self.assertTrue(has("這個視頻很好看", "zh-TW", "視頻"))
        self.assertFalse(rules("這個影片很好看", "zh-TW"))

    def test_interjection_and_cloud(self):
        self.assertTrue(has("好哦", "zh-TW", "哦"))
        self.assertFalse(rules("好喔，雲在這裡", "zh-TW"))
        self.assertTrue(has("云在這裡", "zh-TW", "云"))

    def test_japanese_nakaguro_and_halfwidth(self):
        self.assertTrue(has("Trace・行事曆", "zh-TW", "・"))
        self.assertTrue(has("今天好累,想睡", "zh-TW", ","))
        self.assertFalse(rules("今天好累，想睡。Trace, 行事曆", "zh-TW"))

    def test_simplified_and_gyeop(self):
        self.assertTrue(has("这是我们的软件", "zh-TW", "这"))
        self.assertTrue(has("我們沒業配", "zh-TW", "沒業配"))
        self.assertFalse(rules("皇后大道走了三公里", "zh-TW"))          # 后·里는 번체에도 있다
        self.assertTrue(has("走了三公里，在后面", "zh-TW", "后", "warn"))

    def test_emoji_thresholds(self):
        self.assertTrue(has("好喔💕", "zh-TW", "💕", "warn"))
        self.assertFalse(rules("好喔", "zh-TW", "warn"))
        self.assertTrue(rules("好喔💕✨🔥", "zh-TW", "block"))
        self.assertFalse(rules("好喔💕✨", "zh-TW", "block"))


class JA(unittest.TestCase):
    def test_tilde_and_exclaim(self):
        self.assertTrue(has("すごい~", "ja", "~"))
        self.assertTrue(has("すごい!!", "ja", "!!"))
        self.assertTrue(has("すごい！！", "ja", "！！"))
        self.assertFalse(rules("すごい〜！", "ja"))

    def test_weekday(self):
        self.assertTrue(has("12/1は休みです", "ja", "12/1"))
        self.assertFalse(rules("12/1(火)は休みです", "ja"))
        self.assertFalse(rules("12/25〜12/27(日)は連休です", "ja"))

    def test_style_is_warn_only(self):
        t = "あなたの予定をアップグレードしましょう！ぜひ！"
        self.assertFalse(rules(t, "ja"))
        self.assertTrue(rules(t, "ja", "warn"))
        self.assertTrue(has("☁️と👇", "ja", "☁", "warn"))

    def test_url_and_control_lines_ignored(self):
        t = "予定です\n---\ndelay: 30\nmedia: a~b!!.png\nhttps://apps.apple.com/app/x?a=1~2&b=12/1!!\n{link}"
        self.assertEqual(L.lint(t, "ja"), [])

    def test_body_and_reply_separate(self):
        f = L.lint("予定です☁️\n---\n返信です~", "ja")
        self.assertEqual([(x.part, x.rule) for x in f if x.severity == "block"], [("reply", "punct")])
        self.assertEqual([x for x in L.lint("☁️\n---\n☁️", "ja") if x.rule == "emoji"], [])   # 각각 1개라 통과


class Accounts(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.root = Path(self.d.name)
        a = self.root / "accounts"
        for name, meta in (("off_jp", "JP Asia/Tokyo"), ("team_jp", "JP Asia/Tokyo"), ("x_jp", "JP Asia/Tokyo")):
            (a / name).mkdir(parents=True)
            (a / name / "meta.txt").write_text(meta)
        (a / "status.json").write_text(json.dumps({"accounts": {
            "off_jp": {"state": "official"}, "team_jp": {"state": "active"}}}))
        (a / "x.json").write_text(json.dumps({"accounts": {"x_jp": {"country": "JP", "state": "active"}}}))

    def tearDown(self):
        self.d.cleanup()

    def test_block_only_for_official(self):
        t = "すごい!!"
        blocks, _ = L.lint_for_account(t, "off_jp", self.root)
        self.assertTrue(blocks)
        blocks, notes = L.lint_for_account(t, "team_jp", self.root)
        self.assertEqual(blocks, [])
        self.assertTrue(any(f.severity == "block" for f in notes))   # 알리기만
        self.assertTrue(L.lint_for_account(t, "x_jp", self.root)[0])  # X 계정은 공식

    def test_news_language_comes_from_post_not_account(self):
        """공식 계정 하나(meta는 KR)가 요일마다 다른 언어로 올린다. 뉴스 글은 폴더의 나라로 검사한다."""
        a = self.root / "accounts"
        (a / "off_multi").mkdir()
        (a / "off_multi" / "meta.txt").write_text("KR Asia/Seoul")
        (a / "status.json").write_text(json.dumps({"accounts": {"off_multi": {"state": "official"}, "team_jp": {"state": "active"}}}))

        def go(text, path, account="off_multi"):
            return L.lint_for_account(text, account, self.root, country=L.news_country(path))

        self.assertEqual([L.news_country(p) for p in ("texts/trace/news/jp/a.txt", "done/trace/news/tw/a.txt", "texts/trace/news/kr/a.txt",
                                                      "texts/trace/npromo/a.txt", "texts/a.txt")], ["JP", "TW", "KR", None, None])
        self.assertEqual([f.match for f in go("すごい!!", "texts/trace/news/jp/a.txt")[0]], ["!!"])
        self.assertEqual([f.match for f in go("這個視頻很好看", "texts/trace/news/tw/a.txt")[0]], ["視頻"])
        self.assertEqual(go("這個視頻很好看", "texts/trace/news/jp/a.txt")[0], [])      # 대만 규칙은 일본 글에 안 건다
        # 한국어는 규칙 표가 없다: 통과시키되 한 줄 알린다
        blocks, notes = go("대박!!", "texts/trace/news/kr/a.txt")
        self.assertEqual((blocks, [(n.severity, n.rule, n.match) for n in notes]), ([], [("warn", "표 없음", "KR")]))
        # 뉴스가 아닌 글은 전처럼 계정의 나라로 본다(KR 계정은 조용히 통과)
        self.assertEqual(go("すごい!!", "texts/trace/x/a.txt"), ([], []))
        self.assertTrue(go("すごい!!", "texts/trace/x/a.txt", "team_jp")[1])
        # --scan도 뉴스 글은 폴더의 나라로 고른다
        p = self.root / "texts/trace/news/tw/n0104am_tw_off_multi.txt"
        self.assertEqual(L.file_country(p, self.root, {}, ["off_multi"])[0], "TW")

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def test_separation(self):
        self.write("images/a/pic.png", "same-bytes")
        self.write("images/b/other_name.png", "same-bytes")      # 이름은 달라도 같은 파일
        self.write("texts/off.txt", "本文\n---\nアプリの名前は Trace だよ\nhttps://x.example/1")
        self.write("texts/team.txt", "別の本文\n---\nアプリの名前は Trace だよ\n👇")
        self.write("schedule.txt", "2026-11-20T03:00:00+00:00\tteam_jp\ttexts/team.txt\tb/other_name.png\t-\n")
        got = S.check_row(self.root, "off_jp", "2026-11-25T03:00:00+00:00", ["a/pic.png"], "texts/off.txt")
        kinds = {m.split(" ")[0] for sev, m in got if sev == "block"}
        self.assertEqual(kinds, {"이미지", "답글"})
        # 30일 밖이면 통과
        self.assertEqual(S.check_row(self.root, "off_jp", "2027-01-25T03:00:00+00:00", ["a/pic.png"], "texts/off.txt"), [])
        # 반대 방향은 warn
        rev = S.check_row(self.root, "team_jp", "2026-11-26T03:00:00+00:00", ["a/pic.png"], "texts/team.txt",
                          used=[{"account": "off_jp", "when": S._utc("2026-11-25T03:00:00+00:00"),
                                 "images": [S.image_key(self.root, "a/pic.png")], "sentences": set()}])
        self.assertEqual([sev for sev, _ in rev], ["warn"])


if __name__ == "__main__":
    unittest.main()

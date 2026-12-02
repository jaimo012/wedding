"""추천 게시판 글 — 공개 검사(예산·지번·전화)와 Chatty 칸 채우기·다시 돌려도 칸 유지(2026-12-02 알파 요청)."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from naver_land import recommend_post as rp


def card(no="1", lot="묵동 243-120"):
    return {"id": f"v:{no}", "no": no, "rank": 1, "tier": 2, "title": "중랑구 묵동", "verdict": "", "line": "", "memo": "",
            "answers": [], "_lot": lot, "pros": [], "cons": [], "checks": [], "sameZone": []}


class PublicCheckTest(unittest.TestCase):
    def test_blocks_budget_lot_phone(self):
        self.assertTrue(rp.public_problems("자기자본 3억 기준", []))
        self.assertTrue(rp.public_problems("남는 현금 1.1억", []))
        self.assertTrue(rp.public_problems("문의 010-1234-5678", []))
        self.assertTrue(rp.public_problems("묵동 243-120 건물", ["묵동 243-120"]))

    def test_allows_zone_text(self):
        self.assertEqual(rp.public_problems("묵2동 243-7 일대 모아타운 관리계획 고시 2026-05-14", ["묵동 243-120"]), [])


class FillTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(rp, "POSTS_DIR", Path(self.tmp.name))
        self.patch.start()
        post = {"date": "2026-12-02", "title": "t", "notice": "", "cards": [card()]}
        (Path(self.tmp.name) / "2026-12-02.json").write_text(json.dumps(post, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_fill_and_reject(self):
        self.assertEqual(rp.fill("2026-12-02", no="1", verdict="추천", line="넓고 평지"), [])
        self.assertTrue(rp.fill("2026-12-02", notice="대출 한도 3.4억"))
        self.assertTrue(rp.fill("2026-12-02", no="1", memo="묵동 243-120 이라서"))
        saved = rp.load_post("2026-12-02")
        self.assertEqual((saved["cards"][0]["verdict"], saved["cards"][0]["line"], saved["notice"]), ("추천", "넓고 평지", ""))

    def test_answers_accumulate_and_site_strips_lot(self):
        rp.fill("2026-12-02", no="1", answer="기준일은 2023-11 전후야")
        rp.fill("2026-12-02", no="1", answer="조합설립은 2027 상반기")
        posts = rp.site_posts(Path(self.tmp.name))
        self.assertEqual(len(posts[0]["cards"][0]["answers"]), 2)
        self.assertNotIn("_lot", posts[0]["cards"][0])
        self.assertEqual(posts[0]["cards"][0]["again"], 1)

    def test_site_masks_bad_text_written_by_hand(self):
        path = Path(self.tmp.name) / "2026-12-02.json"
        post = json.loads(path.read_text(encoding="utf-8"))
        post["cards"][0]["memo"] = "지번 묵동 243-120"
        path.write_text(json.dumps(post, ensure_ascii=False), encoding="utf-8")
        self.assertIn("가렸어", rp.site_posts(Path(self.tmp.name))[0]["cards"][0]["memo"])

    def test_again_counts_repeat_recommendations(self):
        later = {"date": "2026-12-03", "title": "t2", "notice": "", "cards": [card()]}
        (Path(self.tmp.name) / "2026-12-03.json").write_text(json.dumps(later, ensure_ascii=False), encoding="utf-8")
        posts = rp.site_posts(Path(self.tmp.name))
        self.assertEqual(posts[0]["date"], "2026-12-03")
        self.assertEqual(posts[0]["cards"][0]["again"], 2)


if __name__ == "__main__":
    unittest.main()

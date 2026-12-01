"""재개발닷컴 구역명 → 동 추정 테스트."""
import unittest

from naver_land.jaegebal_catalog import guess_dong, parse_items


class GuessDongTest(unittest.TestCase):
    def test_variants(self):
        self.assertEqual(guess_dong("신통 (가)송정동 73-735"), "송정동")
        self.assertEqual(guess_dong("태평동 3307-6"), "태평동")
        self.assertEqual(guess_dong("신통 (가)자양4동B(자양4동 858)"), "자양동")
        self.assertEqual(guess_dong("신통 (가)금호동3가 1198"), "금호동3가")
        self.assertEqual(guess_dong("신통 (가)한강로3가65-100"), "한강로3가")
        self.assertEqual(guess_dong("모아 양재동 397-1"), "양재동")
        self.assertEqual(guess_dong("신통 (가)사당23"), "사당동*")
        self.assertEqual(guess_dong("신통 (가)신길16-1"), "신길동*")
        self.assertEqual(guess_dong("신통 방배동 전원마을"), "방배동")
        self.assertEqual(guess_dong("신통 (가)법원단지2"), "법원단지동*")


class ParseItemsTest(unittest.TestCase):
    def test_keeps_only_stage_rows(self):
        items = [
            {"href": "/develops/1", "name": "신통 (가)송정동 73-735", "lines": ["신통 (가)송정동 73-735", "연번부여 · 26.11.24"]},
            {"href": "/develops/1", "name": "중복", "lines": ["중복", "연번부여 · 26.11.24"]},
            {"href": "/develops/2", "name": "지도 링크", "lines": ["지도 링크"]},
        ]
        rows = parse_items("연번부여", items)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["등록일"], "26.11.24")
        self.assertEqual(rows[0]["링크"], "https://jaegebal.com/develops/1")


if __name__ == "__main__":
    unittest.main()

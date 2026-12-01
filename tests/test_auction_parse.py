"""auction.parse 테스트 — 오늘의경매 화면(2026-12-01)에서 본 실제 줄 모양으로 만든다."""
import unittest

from auction.parse import build_auction_row, guess_dong, parse_floor, parse_status, split_case_cell


def cells(case_cell, status="신건 (100%)", prices="295,000,000 295,000,000"):
    return ["", "", "2026.12.07 서울동부지방법원 다세대(빌라)", case_cell, prices, status, "0"]


class SplitTest(unittest.TestCase):
    def test_item_no_and_tags(self):
        parts = split_case_cell("2024-63752 [5] 서울특별시 광진구 능동로12길 9, 9층901호 (화양동,에이스빌) [대항력임차인][토지 2.42평 / 건물 7.77평]")
        self.assertEqual(parts["사건번호"], "2024-63752")
        self.assertEqual(parts["물건번호"], "5")
        self.assertEqual(parts["특수태그"], ["대항력임차인"])
        self.assertEqual(parts["건물평"], 7.77)
        self.assertTrue(parts["주소"].endswith("(화양동,에이스빌)"))

    def test_multi_tags(self):
        parts = split_case_cell("2023-4462 서울특별시 도봉구 창동 609-153 4층401호 [토지및건물 지분매각] [지분매각,대항력임차인][토지 3.58평 / 건물 8.09평]")
        self.assertEqual(parts["특수태그"], ["토지및건물 지분매각", "지분매각", "대항력임차인"])


class FloorDongTest(unittest.TestCase):
    def test_floor(self):
        self.assertEqual(parse_floor("서울특별시 광진구 능동로12길 9, 9층901호 (화양동,에이스빌)"), ("", 9))
        self.assertEqual(parse_floor("서울특별시 성북구 정릉동 227-79 제3층 제302호"), ("", 3))
        self.assertEqual(parse_floor("서울특별시 중랑구 동일로 62-8, 1층101호 (면목동)"), ("1층", 1))
        self.assertEqual(parse_floor("서울특별시 관악구 신림동 1-2 제지1층 비01호"), ("지하", None))
        self.assertEqual(parse_floor("서울특별시 관악구 신림동 1-2 301호"), ("", 3))

    def test_dong(self):
        self.assertEqual(guess_dong("서울특별시 광진구 능동로12길 9, 9층901호 (화양동,에이스빌)"), "화양동")
        self.assertEqual(guess_dong("서울특별시 도봉구 창동 609-153 4층401호"), "창동")
        self.assertEqual(guess_dong("서울특별시 성동구 금호동3가 1198 2층"), "금호동3가")

    def test_status(self):
        self.assertEqual(parse_status("유찰 (4회) (41%)"), ("유찰", 4, 41))
        self.assertEqual(parse_status("신건 (100%)"), ("신건", 0, 100))


class ScreenTest(unittest.TestCase):
    def test_verdicts_mixed(self):
        ok = build_auction_row(cells("2025-1 서울특별시 광진구 중곡동 1-1 제3층 제302호 [토지 8.0평 / 건물 18.0평]"), "서울시 광진구", "2026-12-01")
        self.assertEqual(ok["1차판정"], "통과")
        share = build_auction_row(cells("2025-2 서울특별시 광진구 중곡동 1-2 3층301호 [지분매각][토지 8.0평 / 건물 18.0평]"), "서울시 광진구", "2026-12-01")
        self.assertEqual(share["1차판정"], "탈락")
        tenant = build_auction_row(cells("2025-3 서울특별시 광진구 중곡동 1-3 3층301호 [대항력임차인][토지 8.0평 / 건물 18.0평]"), "서울시 광진구", "2026-12-01")
        self.assertEqual(tenant["1차판정"], "권리확인")
        small = build_auction_row(cells("2025-4 서울특별시 광진구 중곡동 1-4 3층301호 [토지 3.0평 / 건물 9.0평]"), "서울시 광진구", "2026-12-01")
        self.assertEqual(small["1차판정"], "탈락")
        first = build_auction_row(cells("2025-5 서울특별시 광진구 중곡동 1-5 1층101호 [토지 8.0평 / 건물 18.0평]"), "서울시 광진구", "2026-12-01")
        self.assertEqual(first["1차판정"], "탈락")
        high = build_auction_row(cells("2025-6 서울특별시 광진구 중곡동 1-6 4층401호 [토지 8.0평 / 건물 18.0평]"), "서울시 광진구", "2026-12-01")
        self.assertEqual(high["1차판정"], "보류")

    def test_prices_and_keys(self):
        row = build_auction_row(cells("2024-63752 [5] 서울특별시 광진구 능동로 9, 3층301호 [토지 8.0평 / 건물 18.0평]",
                                      status="유찰 (1회) (80%)", prices="420,000,000 336,000,000"), "서울시 광진구", "2026-12-01")
        self.assertEqual(row["감정가"], 420000000)
        self.assertEqual(row["최저가"], 336000000)
        self.assertEqual(row["사건키"], "2024-63752#5")
        self.assertEqual(row["매각기일"], "2026-12-07")
        self.assertEqual(row["법원"], "서울동부지방법원")


if __name__ == "__main__":
    unittest.main()

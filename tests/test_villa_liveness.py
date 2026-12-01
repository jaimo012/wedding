"""매매 생존 확인·가격 이력 테스트 — 수집이 끊긴 날 이어 붙이기, 가격 변동 누적, 내려감·다시 올라옴."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from naver_land.villa import DongResult, carry_over_rows
from naver_land.zone_tag import apply_villa_state
from publish_site import gone_villa_items, parse_price_history


def villa_row(no, price, area="서울시 관악구", dong="봉천동", seen="2026-12-02 03:10"):
    return {"매물번호": no, "가격(만원)": price, "지역": area, "동": dong, "건물명": "빌라", "전용㎡": "55", "수집시각": seen}


def dong_result(dong, complete):
    result = DongResult(area_name="서울시 관악구", dong_name=dong, cortar_no="0")
    result.complete = complete
    return result


class CarryOverTest(unittest.TestCase):
    def test_incomplete_dong_keeps_previous_rows(self):
        previous = [villa_row("1", "40000", dong="봉천동", seen="2026-12-01 03:10"),
                    villa_row("2", "41000", dong="신림동", seen="2026-12-01 03:10")]
        today_rows = [villa_row("3", "42000", dong="봉천동")]
        results = [dong_result("봉천동", True), dong_result("신림동", False)]
        merged, carried = carry_over_rows(today_rows, results, previous, date(2026, 12, 2))
        # 봉천동은 끝까지 받았으니 1번은 내려간 것, 신림동은 못 받았으니 2번은 남긴다
        self.assertEqual([r["매물번호"] for r in merged], ["3", "2"])
        self.assertEqual(carried, 1)

    def test_unreached_dong_kept_but_old_rows_dropped(self):
        previous = [villa_row("2", "41000", dong="신림동", seen="2026-11-20 03:10")]
        merged, carried = carry_over_rows([], [], previous, date(2026, 12, 2))
        self.assertEqual(carried, 0)  # 7일 넘게 확인 못 한 매물은 버린다
        self.assertEqual(merged, [])

    def test_same_listing_not_duplicated(self):
        previous = [villa_row("1", "40000", dong="신림동", seen="2026-12-01 03:10")]
        today_rows = [villa_row("1", "39000", dong="신림동")]
        merged, _ = carry_over_rows(today_rows, [dong_result("신림동", False)], previous, date(2026, 12, 2))
        self.assertEqual([r["가격(만원)"] for r in merged], ["39000"])


class StateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "state.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_day(self, rows, today, candidates=None):
        return apply_villa_state(rows, today, self.path, candidate_keys=candidates)

    def test_price_history_accumulates_and_persists(self):
        self.run_day([villa_row("1", "40000", seen="2026-12-01 03:00")], "2026-12-01", {"1"})
        day2 = [villa_row("1", "38000", seen="2026-12-02 03:00")]
        self.run_day(day2, "2026-12-02", {"1"})
        self.assertEqual(day2[0]["변동"], "가격 40000→38000")
        day3 = [villa_row("1", "38000", seen="2026-12-03 03:00")]
        self.run_day(day3, "2026-12-03", {"1"})
        self.assertEqual(day3[0]["변동"], "")  # 바뀐 날만 '변동'
        self.assertEqual(day3[0]["처음가격"], "40000")  # 처음 가격·이력은 계속 남는다
        self.assertEqual(day3[0]["가격이력"], "2026-12-01:40000|2026-12-02:38000")

    def test_gone_and_back(self):
        self.run_day([villa_row("1", "40000", seen="2026-12-01 03:00")], "2026-12-01", {"1"})
        gone = self.run_day([villa_row("9", "30000", seen="2026-12-02 03:00")], "2026-12-02", set())
        self.assertEqual(gone, ["1"])
        state = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(state["1"]["내려간날"], "2026-12-02")
        back = [villa_row("1", "40000", seen="2026-12-03 03:00")]
        self.run_day(back, "2026-12-03", {"1"})
        self.assertEqual(back[0]["변동"], "다시 올라옴")
        self.assertNotIn("내려간날", json.loads(self.path.read_text(encoding="utf-8"))["1"])

    def test_carried_row_is_not_gone_and_keeps_last_seen(self):
        self.run_day([villa_row("1", "40000", seen="2026-12-01 03:00")], "2026-12-01", {"1"})
        carried = [villa_row("1", "40000", seen="2026-12-01 03:00"), villa_row("5", "30000", seen="2026-12-02 03:00")]
        gone = self.run_day(carried, "2026-12-02", {"1"})
        self.assertEqual(gone, [])
        self.assertEqual(carried[0]["마지막확인"], "2026-12-01")  # 오늘 다시 확인한 건 아니다

    def test_old_gone_records_are_removed(self):
        self.run_day([villa_row("1", "40000", seen="2026-11-01 03:00")], "2026-11-01", {"1"})
        self.run_day([], "2026-11-02", set())
        self.run_day([], "2026-12-05", set())  # 내려간 지 33일
        self.assertNotIn("1", json.loads(self.path.read_text(encoding="utf-8")))

    def test_publish_gone_items_only_candidates(self):
        self.run_day([villa_row("1", "40000", seen="2026-12-01 03:00"), villa_row("2", "50000", seen="2026-12-01 03:00")],
                     "2026-12-01", {"1"})
        self.run_day([], "2026-12-02", set())
        items = gone_villa_items(self.path, date(2026, 12, 2))
        self.assertEqual([i["id"] for i in items], ["v:1"])
        self.assertEqual(items[0]["gone"], "2026-12-02")
        self.assertEqual(items[0]["link"], "https://fin.land.naver.com/articles/1")


class PriceHistoryParseTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_price_history("2026-12-01:58000|2026-12-05:56000"),
                         [["2026-12-01", 58000], ["2026-12-05", 56000]])
        self.assertEqual(parse_price_history(""), [])


if __name__ == "__main__":
    unittest.main()

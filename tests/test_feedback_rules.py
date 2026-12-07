"""알파 피드백 기준 ② 장기 미진 · ③ 노후 건물 (2026-12-07)."""
import unittest
from datetime import date
from pathlib import Path

from naver_land.feedback_rules import (Candidate, load_candidates, match_candidate, months_between, old_building_item,
                                       stale_item)

TODAY = date(2026, 12, 7)
JEONGNEUNG = Candidate("정릉동", "898-16", "정릉동 898-16 일대", date(2024, 3, 28))
MYEONMOK = Candidate("면목동", "174-1", "면목동 174-1 일대", date(2024, 12, 13))
CANDIDATES = [JEONGNEUNG, MYEONMOK]


class StaleTest(unittest.TestCase):
    def test_over_24_months_still_early_gets_penalty(self):
        item = stale_item("정릉동 898-16 일대", "대상지선정(추진중)", TODAY, CANDIDATES)
        self.assertEqual(item[0], -1)
        self.assertIn("32개월", item[1])

    def test_24_months_or_less_is_fine(self):
        self.assertIsNone(stale_item("면목동 174-1 일대", "대상지선정(추진중)", TODAY, CANDIDATES))

    def test_advanced_stage_is_fine_even_if_old(self):
        self.assertIsNone(stale_item("정릉동 898-16 일대", "정비구역 지정", TODAY, CANDIDATES))
        self.assertIsNone(stale_item("정릉동 898-16 일대", "기획완료", TODAY, CANDIDATES))
        self.assertIsNone(stale_item("정릉동 898-16 일대", "정비계획 입안·수립 중", TODAY, CANDIDATES))

    def test_unknown_stage_or_unmatched_zone_is_skipped(self):
        self.assertIsNone(stale_item("정릉동 898-16 일대", "", TODAY, CANDIDATES))
        self.assertIsNone(stale_item("성산동 200-258", "대상지선정", TODAY, CANDIDATES))
        self.assertIsNone(stale_item("", "대상지선정", TODAY, CANDIDATES))

    def test_lot_must_not_match_longer_lot(self):
        self.assertIsNone(match_candidate("면목동 174-12 일대", CANDIDATES))
        self.assertIsNone(match_candidate("면목동 1174-1 일대", CANDIDATES))
        self.assertEqual(match_candidate("(가칭)면목동 174-1 일대 신통", CANDIDATES), MYEONMOK)

    def test_custom_months_from_rules(self):
        self.assertIsNone(stale_item("정릉동 898-16 일대", "대상지선정", TODAY, CANDIDATES, {"장기미진_개월": 40}))

    def test_months_between_counts_full_months(self):
        self.assertEqual(months_between(date(2024, 12, 13), date(2026, 12, 7)), 23)
        self.assertEqual(months_between(date(2024, 12, 7), date(2026, 12, 7)), 24)

    def test_real_candidate_file_loads(self):
        candidates = load_candidates()
        self.assertTrue(any(c.dong == "정릉동" and c.lot == "898-16" for c in candidates))
        self.assertEqual(load_candidates(Path("없는파일.csv")), [])


class OldBuildingTest(unittest.TestCase):
    def test_1992_and_before_gets_penalty(self):
        self.assertEqual(old_building_item(1992)[0], -1)
        self.assertEqual(old_building_item(1980)[0], -1)

    def test_1993_and_after_or_unknown_is_fine(self):
        self.assertIsNone(old_building_item(1993))
        self.assertIsNone(old_building_item(None))

    def test_brick_building_note(self):
        self.assertIn("벽돌", old_building_item(1991, "벽돌구조")[1])

    def test_custom_year_from_rules(self):
        self.assertIsNone(old_building_item(1992, rules={"노후기준_사용승인연도미만": 1990}))


if __name__ == "__main__":
    unittest.main()

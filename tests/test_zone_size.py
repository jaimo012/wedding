"""구역 사업 규모(세대수) 기준 — 2026-12-07 알파 결정."""
import json
import unittest
from pathlib import Path

from naver_land.zone_size import ZONE_SIZE_PATH, find_size, general_sale_item, load_sizes, size_verdict


def entry(plan=None, now=None, scope="사업 단위", words=("테스트동 1-1",)):
    return {"포함": list(words), "이름": "테스트 구역", "범위": scope, "기존": now, "계획": plan}


class PlanCountTest(unittest.TestCase):
    def test_plan_1000_or_more_gets_bonus(self):
        verdict = size_verdict(entry(plan=1000))
        self.assertEqual((verdict.drop, verdict.item[0], verdict.known), ("", 2, True))

    def test_plan_between_500_and_999_gets_penalty(self):
        self.assertEqual(size_verdict(entry(plan=999)).item[0], -2)
        self.assertEqual(size_verdict(entry(plan=500)).item[0], -2)

    def test_plan_below_500_is_dropped(self):
        verdict = size_verdict(entry(plan=499))
        self.assertIn("사업 규모 작음", verdict.drop)
        self.assertIsNone(verdict.item)

    def test_plan_overrides_existing_count(self):
        # 기존이 300 미만이어도 계획을 알면 계획만 본다
        self.assertEqual(size_verdict(entry(plan=1200, now=200)).item[0], 2)

    def test_whole_moa_town_gets_no_bonus(self):
        verdict = size_verdict(entry(plan=2334, scope="모아타운 전체"))
        self.assertEqual((verdict.drop, verdict.item[0]), ("", 0))
        self.assertIn("소구역", verdict.item[1])

    def test_whole_moa_town_small_still_penalized_or_dropped(self):
        self.assertEqual(size_verdict(entry(plan=871, scope="모아타운 전체")).item[0], -2)
        self.assertTrue(size_verdict(entry(plan=454, scope="모아타운 전체")).drop)


class ExistingCountTest(unittest.TestCase):
    def test_existing_below_300_is_dropped(self):
        self.assertTrue(size_verdict(entry(now=299)).drop)

    def test_existing_300_to_499_gets_penalty(self):
        self.assertEqual(size_verdict(entry(now=300)).item[0], -2)
        self.assertEqual(size_verdict(entry(now=499)).item[0], -2)

    def test_existing_500_or_more_is_note_only(self):
        verdict = size_verdict(entry(now=500))
        self.assertEqual((verdict.drop, verdict.item[0]), ("", 0))


class UnknownAndMatchTest(unittest.TestCase):
    def test_no_entry_or_no_numbers_does_nothing(self):
        self.assertEqual(size_verdict(None).known, False)
        verdict = size_verdict(entry())
        self.assertEqual((verdict.drop, verdict.item, verdict.known), ("", None, False))

    def test_bad_numbers_are_ignored(self):
        self.assertFalse(size_verdict(entry(plan="모름", now=0)).known)

    def test_custom_thresholds_from_rules(self):
        rules = {"세대수기준": {"계획가점이상": 1500}}
        self.assertEqual(size_verdict(entry(plan=1200), rules).item[0], -2)

    def test_find_prefers_project_unit_over_whole_town(self):
        sizes = [entry(plan=2000, scope="모아타운 전체", words=("면목동", "453-1")),
                 entry(plan=400, words=("면목동", "453-1", "가로주택"))]
        found = find_size("서울시 중랑구 면목동 (가칭)면목동 453-1 일대 가로주택정비사업", sizes)
        self.assertEqual(found["계획"], 400)

    def test_find_needs_all_words(self):
        self.assertIsNone(find_size("서울시 중랑구 면목동 100", [entry(plan=900, words=("면목동", "453-1"))]))

    def test_real_file_loads_and_matches_known_zone(self):
        sizes = load_sizes()
        self.assertTrue(sizes, f"{ZONE_SIZE_PATH} 가 비어 있음")
        found = find_size("서울시 종로구 숭인동 공공재개발 숭인동 1169", sizes)
        self.assertEqual(size_verdict(found).item[0], -2)

    def test_missing_or_broken_file_returns_empty(self):
        self.assertEqual(load_sizes(Path("없는파일.json")), [])
        broken = Path(__file__).with_name("_broken_zone_size.json")
        broken.write_text("{깨짐", encoding="utf-8")
        try:
            self.assertEqual(load_sizes(broken), [])
        finally:
            broken.unlink()

    def test_real_file_every_entry_has_words_and_source(self):
        data = json.loads(ZONE_SIZE_PATH.read_text(encoding="utf-8"))
        for item in data["구역"]:
            self.assertTrue(item.get("포함"), item)
            self.assertTrue(item.get("출처"), item)
            self.assertIn(item.get("범위"), ("사업 단위", "모아타운 전체"), item)


class GeneralSaleTest(unittest.TestCase):
    """2026-12-07 알파: 일반분양이 공급의 20% 미만이면 감점(제외는 안 함)."""

    def test_below_20_percent_is_penalized(self):
        item = general_sale_item({"이름": "신림5구역", "일반분양%": 19.6})
        self.assertEqual(item[0], -2)
        self.assertIn("20% 미만", item[1])

    def test_20_percent_or_unknown_is_not_penalized(self):
        self.assertIsNone(general_sale_item({"이름": "가", "일반분양%": 20}))
        self.assertIsNone(general_sale_item({"이름": "가"}))
        self.assertIsNone(general_sale_item({"이름": "가", "일반분양%": "모름"}))
        self.assertIsNone(general_sale_item(None))

    def test_rules_override_limit(self):
        self.assertEqual(general_sale_item({"이름": "가", "일반분양%": 25}, {"일반분양기준": {"감점미만%": 30}})[0], -2)

    def test_real_config_has_ratios(self):
        sizes = load_sizes(ZONE_SIZE_PATH)
        found = find_size("서울 관악구 신림동 신림5구역 신속통합기획 기획완료", sizes)
        self.assertEqual(general_sale_item(found)[0], -2)


if __name__ == "__main__":
    unittest.main()

"""잠긴 주소(공개 사이트)·평당가 분석(2026-12-02 알파 요청)."""
import base64
import unittest

from naver_land.price_analysis import analyze, per_pyeong, zone_land_medians
from naver_land.site_vault import build_vault, derive_key, full_address, open_sealed


class VaultTest(unittest.TestCase):
    def test_roundtrip_and_wrong_secret(self):
        vault = build_vault({"v:1": "서울특별시 관악구 봉천동 635-124"}, "비밀")
        self.assertNotIn("봉천동", str(vault))
        key = derive_key("비밀", base64.b64decode(vault["salt"]), vault["iter"])
        self.assertEqual(open_sealed(vault["items"]["v:1"], key), "서울특별시 관악구 봉천동 635-124")
        wrong = derive_key("다른", base64.b64decode(vault["salt"]), vault["iter"])
        with self.assertRaises(ValueError):
            open_sealed(vault["items"]["v:1"], wrong)

    def test_no_secret_means_no_addresses(self):
        self.assertIsNone(build_vault({"v:1": "주소"}, ""))

    def test_full_address(self):
        self.assertEqual(full_address("서울시 관악구", "봉천동 635-124"), "서울특별시 관악구 봉천동 635-124")
        self.assertEqual(full_address("경기도 성남시 중원구", "상대원동 1"), "경기도 성남시 중원구 상대원동 1")
        self.assertEqual(full_address("서울시 관악구", ""), "")


class PriceTest(unittest.TestCase):
    def test_per_pyeong(self):
        self.assertAlmostEqual(per_pyeong(50000, 33.058), 5000, places=0)
        self.assertIsNone(per_pyeong(50000, None))
        self.assertIsNone(per_pyeong(50000, 0))

    def test_zone_compare(self):
        medians = zone_land_medians([("A", 50000, 33.058), ("A", 40000, 33.058), ("A", 60000, 33.058), ("B", 1, 1)])
        self.assertEqual(medians["A"], (5000, 3))
        self.assertNotIn("B", medians)
        cheap = analyze(40000, 50, 33.058, medians["A"])
        self.assertEqual(cheap["compare"], "싼 편")
        self.assertIn("대지지분 평당 4,000만", cheap["text"])
        self.assertEqual(analyze(50000, 50, None)["land"], None)


if __name__ == "__main__":
    unittest.main()


class AssignTiersTest(unittest.TestCase):
    """보드 군 버튼용 군 붙이기(2026-12-02 알파 — 필터 3단 정리)."""
    RULES = {"지역군": {"1군_서울구": ["송파구"], "3군_서울구": ["은평구"], "서울_기본군": 2, "경기_군": 4,
                       "역예외": {"역": ["연신내역"], "반경m": 800, "군": 2}}}

    def test_tiers_and_station_exception(self):
        from unittest.mock import patch

        from publish_site import assign_tiers
        items = [{"region": "서울시 송파구"}, {"region": "서울시 마포구"}, {"region": "경기도 하남시"},
                 {"region": "서울시 은평구", "lat": 37.6192, "lng": 126.9211},  # 연신내역 바로 옆 → 2군
                 {"region": "서울시 은평구", "lat": 37.60, "lng": 126.93}]       # 약 2km → 3군
        with patch("naver_land.recommend_rules.load_rules", return_value=self.RULES), \
                patch("naver_land.recommend.tier_station_points", return_value={"연신내역": (37.6192, 126.9211)}):
            assign_tiers(items)
        self.assertEqual([item["tier"] for item in items], [1, 2, 4, 2, 3])

    def test_missing_rules_leaves_no_tier(self):
        from unittest.mock import patch

        from publish_site import assign_tiers
        items = [{"region": "서울시 송파구"}]
        with patch("naver_land.recommend_rules.load_rules", side_effect=FileNotFoundError("없음")):
            assign_tiers(items)
        self.assertNotIn("tier", items[0])

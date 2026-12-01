"""naver_land.parse 단위 테스트 — 실행: .venv\\Scripts\\python.exe -m unittest discover -s tests"""
import unittest

from naver_land.collect import marker_article_count
from naver_land.parse import (
    belongs_to_region,
    build_article_row,
    build_region_box,
    parse_price_manwon,
    passes_article_filter,
    region_code_prefix,
)


class ParsePriceTest(unittest.TestCase):
    def test_eok_and_remainder(self):
        self.assertEqual(parse_price_manwon("23억 5,000"), 235000)

    def test_eok_only(self):
        self.assertEqual(parse_price_manwon("8억"), 80000)

    def test_eok_small_remainder(self):
        self.assertEqual(parse_price_manwon("5억 500"), 50500)

    def test_manwon_only(self):
        self.assertEqual(parse_price_manwon("9,500"), 9500)

    def test_unparseable_is_none_not_zero(self):
        # 0 으로 바꾸면 '가격 상한 이하' 조건을 거짓으로 통과한다 → None 이어야 한다
        self.assertIsNone(parse_price_manwon("협의"))
        self.assertIsNone(parse_price_manwon(""))
        self.assertIsNone(parse_price_manwon(None))


class RegionTest(unittest.TestCase):
    def test_prefix_gu_and_dong(self):
        self.assertEqual(region_code_prefix("1120000000"), "11200")
        self.assertEqual(region_code_prefix("1120010900"), "11200109")
        self.assertEqual(region_code_prefix("1121500000"), "11215")
        self.assertEqual(region_code_prefix("1100000000"), "11")
        self.assertEqual(region_code_prefix("4113510300"), "41135103")

    def test_prefix_rejects_bad_code(self):
        with self.assertRaises(ValueError):
            region_code_prefix("11200")

    def test_belongs(self):
        self.assertTrue(belongs_to_region("1120011400", "1120000000"))
        self.assertFalse(belongs_to_region("1121510500", "1120000000"))  # 광진구 단지
        self.assertFalse(belongs_to_region(None, "1120000000"))          # 코드 없으면 제외

    def test_box_from_many_points(self):
        box = build_region_box([(37.55, 127.02), (37.57, 127.05)])
        self.assertAlmostEqual(box["leftLon"], 127.008)
        self.assertAlmostEqual(box["rightLon"], 127.062)
        self.assertAlmostEqual(box["topLat"], 37.582)
        self.assertAlmostEqual(box["bottomLat"], 37.538)

    def test_box_from_single_point_and_empty(self):
        self.assertAlmostEqual(build_region_box([(37.5, 127.0)])["rightLon"], 127.015)
        self.assertIsNone(build_region_box([]))
        self.assertIsNone(build_region_box([(None, None)]))


class FilterTest(unittest.TestCase):
    ROW = {"가격(만원)": 95000, "전용㎡": 84.9}

    def test_mixed_pass_and_fail(self):
        # 통과·탈락이 섞여야 필터가 실제로 일하는지 보인다
        self.assertTrue(passes_article_filter(self.ROW, {"priceMaxManwon": 100000, "exclusiveAreaMin": 59}))
        self.assertFalse(passes_article_filter(self.ROW, {"priceMaxManwon": 90000}))
        self.assertFalse(passes_article_filter(self.ROW, {"exclusiveAreaMin": 85}))
        self.assertTrue(passes_article_filter(self.ROW, {"priceMinManwon": None, "priceMaxManwon": None}))

    def test_missing_value_fails_when_condition_set(self):
        self.assertFalse(passes_article_filter({"가격(만원)": None, "전용㎡": 84}, {"priceMaxManwon": 100000}))
        self.assertTrue(passes_article_filter({"가격(만원)": None, "전용㎡": 84}, {}))

    def test_marker_count_by_trade_type(self):
        marker = {"dealCount": 3, "leaseCount": 5, "rentCount": 2, "totalArticleCount": 10}
        self.assertEqual(marker_article_count(marker, {"tradeType": "A1"}), 3)
        self.assertEqual(marker_article_count(marker, {"tradeType": "B1"}), 5)
        self.assertEqual(marker_article_count(marker, {"tradeType": "A1:B1"}), 8)


class BuildRowTest(unittest.TestCase):
    def test_row_fields(self):
        article = {
            "articleNo": "2664735556", "dealOrWarrantPrc": "23억 5,000", "area1": 116, "area2": 84,
            "floorInfo": "20/28", "direction": "남동향", "buildingName": "129동",
            "articleConfirmYmd": "20261130", "tagList": ["10년이내", "대단지"], "tradeTypeName": "매매",
        }
        info = {"complexNo": "109910", "complexName": "텐즈힐", "address": "서울시 성동구 하왕십리동",
                "detailAddress": "1000", "totalHouseholdCount": 1702, "useApproveYmd": "20140630"}
        row = build_article_row(article, info, "성동구", "2026-12-01 10:00")
        self.assertEqual(row["가격(만원)"], 235000)
        self.assertEqual(row["전용평"], 25.4)
        self.assertEqual(row["주소"], "서울시 성동구 하왕십리동 1000")
        self.assertEqual(row["태그"], "10년이내|대단지")
        self.assertEqual(row["링크"], "https://new.land.naver.com/complexes/109910?articleNo=2664735556")


if __name__ == "__main__":
    unittest.main()

"""naver_land.villa_parse / villa 순수 함수 테스트 — 실행: .venv\\Scripts\\python.exe -m unittest discover -s tests"""
import unittest

from naver_land.villa import build_list_query, select_dongs
from naver_land.villa_parse import build_villa_row, parse_floor, screen_villa

FILTER = {"realEstateTypes": "VL:DSD:YR", "priceMaxManwon": 65000, "exclusiveAreaMin": 50,
          "serverSupplyAreaMin": 50, "serverSupplyAreaMax": 200}


class FloorTest(unittest.TestCase):
    def test_floor_variants(self):
        self.assertEqual(parse_floor("3/5"), ("", 3, 5))
        self.assertEqual(parse_floor("1/4"), ("1층", 1, 4))
        self.assertEqual(parse_floor("B1/4"), ("지하", -1, 4))
        self.assertEqual(parse_floor("저/4"), ("저층", None, 4))
        self.assertEqual(parse_floor("고/5"), ("고층", None, 5))
        self.assertEqual(parse_floor(""), ("알수없음", None, None))
        self.assertEqual(parse_floor(None), ("알수없음", None, None))


class ScreenTest(unittest.TestCase):
    def row(self, **overrides):
        base = {"가격(만원)": 50000, "전용㎡": 55.0, "층표시": "", "해당층": 3}
        base.update(overrides)
        return base

    def test_mixed_verdicts(self):
        # 통과·보류·탈락이 한 묶음에 섞여야 판정기가 실제로 일하는지 보인다
        self.assertEqual(screen_villa(self.row(), FILTER), ("통과", ""))
        self.assertEqual(screen_villa(self.row(**{"가격(만원)": 70000}), FILTER)[0], "탈락")
        self.assertEqual(screen_villa(self.row(**{"전용㎡": 45.0}), FILTER)[0], "탈락")
        self.assertEqual(screen_villa(self.row(층표시="지하", 해당층=-1), FILTER)[0], "탈락")
        self.assertEqual(screen_villa(self.row(층표시="1층", 해당층=1), FILTER)[0], "보류")
        self.assertEqual(screen_villa(self.row(해당층=4), FILTER)[0], "보류")
        self.assertEqual(screen_villa(self.row(**{"가격(만원)": None}), FILTER)[0], "보류")

    def test_drop_wins_over_hold(self):
        verdict, reason = screen_villa(self.row(**{"가격(만원)": 70000}, 층표시="1층", 해당층=1), FILTER)
        self.assertEqual(verdict, "탈락")
        self.assertIn("가격", reason)

    def test_boundary_values_pass(self):
        self.assertEqual(screen_villa(self.row(**{"가격(만원)": 65000, "전용㎡": 50.0}), FILTER)[0], "통과")


class BuildRowTest(unittest.TestCase):
    def test_row(self):
        article = {"articleNo": "2600000001", "realEstateTypeName": "빌라", "dealOrWarrantPrc": "4억 8,000",
                   "area1": 66, "area2": 52, "floorInfo": "2/4", "direction": "남향", "buildingName": "OO빌라",
                   "latitude": "37.56", "longitude": "126.95", "tagList": ["역세권"]}
        row = build_villa_row(article, "서울시 서대문구", "북아현동", 2, "2026-12-01 10:00", FILTER)
        self.assertEqual(row["가격(만원)"], 48000)
        self.assertEqual(row["전용평"], 15.7)
        self.assertEqual(row["해당층"], 2)
        self.assertEqual(row["1차판정"], "통과")
        self.assertEqual(row["링크"], "https://fin.land.naver.com/articles/2600000001")


class QueryTest(unittest.TestCase):
    def test_query(self):
        query = build_list_query("1141011000", 3, FILTER)
        self.assertIn("realEstateType=VL%3ADSD%3AYR", query)
        self.assertIn("priceMax=65000", query)
        self.assertIn("areaMin=50", query)
        self.assertTrue(query.endswith("page=3"))

    def test_query_rejects_bad_code(self):
        with self.assertRaises(ValueError):
            build_list_query("11410", 1, FILTER)


class SelectDongsTest(unittest.TestCase):
    DONGS = [{"cortarName": "신길동", "cortarNo": "1156013200"}, {"cortarName": "당산동", "cortarNo": "1156011700"}]

    def test_select(self):
        self.assertEqual(len(select_dongs(self.DONGS, None)), 2)
        self.assertEqual(select_dongs(self.DONGS, ["신길동"])[0]["cortarNo"], "1156013200")

    def test_missing_dong_is_error_not_silent_zero(self):
        with self.assertRaises(ValueError):
            select_dongs(self.DONGS, ["신길1동"])


if __name__ == "__main__":
    unittest.main()

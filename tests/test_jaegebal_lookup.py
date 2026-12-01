"""재개발닷컴 지번 검색 판정 테스트 — 2026-12-01 실제 자동완성 결과 모양."""
import unittest

from auction.zone import zone_fields
from naver_land.jaegebal_lookup import lot_key, parse_results, parse_zone_title


class LookupParseTest(unittest.TestCase):
    def test_lot_key(self):
        self.assertEqual(lot_key("서울특별시 서초구 서초동 1603-71 서초동베스트원주건축물 1 2층202호"), "서초동 1603-71")
        self.assertEqual(lot_key("서울특별시 종로구 구기동 33-1 주건축물 1동 2층201호"), "구기동 33-1")
        self.assertEqual(lot_key("봉천동 산 12"), "봉천동 산 12")
        self.assertEqual(lot_key("서울특별시 중랑구 면목천로19길 33, 3층302호"), "")  # 도로명만 — 사람이 확인

    def test_inside_zone(self):
        result = parse_results("봉천동 1533-25", [("/develops/1368/addresses/166254", "봉천동 1533-25 청룡동 1535 ›")])
        self.assertEqual(result["판정"], "안")
        self.assertEqual(result["구역번호"], "1368")
        self.assertEqual(result["구역이름"], "청룡동 1535")

    def test_outside_zone(self):
        result = parse_results("천호동 29-13", [("/addresses/73288", "천호동 29-13 서울특별시 강동구 ›")])
        self.assertEqual(result["판정"], "밖")

    def test_other_lot_ignored(self):
        result = parse_results("봉천동 635", [("/addresses/1", "봉천동 635-1 서울특별시 관악구 ›")])
        self.assertEqual(result["판정"], "검색 결과 없음")

    def test_zone_title(self):
        self.assertEqual(parse_zone_title("청룡동 1535 모아타운 | 실거래가, 진행단계"), {"이름": "청룡동 1535", "유형": "모아타운"})
        self.assertEqual(parse_zone_title("봉천동 635-108 (은천2-1) 가로주택 | 실거래가")["유형"], "가로주택")


class AuctionZoneFieldsTest(unittest.TestCase):
    def test_inside_moa_cooperative_is_middle_with_warning(self):
        fields = zone_fields({"판정": "안", "구역번호": "1368", "주소번호": "166254", "지번": "봉천동 1533-25"},
                             {"이름": "청룡동 1535", "유형": "모아타운", "단계": "조합설립인가"}, [])
        self.assertEqual(fields["구역판정"], "안")
        self.assertEqual(fields["단계구분"], "중기")
        self.assertTrue(fields["매수주의"])
        self.assertEqual(fields["재개발닷컴링크"], "https://jaegebal.com/develops/1368/addresses/166254")

    def test_outside_with_early_same_dong(self):
        fields = zone_fields({"판정": "밖", "주소번호": "73288", "지번": "천호동 29-13"}, None, ["(가)천호동 82-28(연번부여)"])
        self.assertEqual(fields["구역판정"], "초기구역 같은 동")

    def test_unknown_goes_to_manual_check(self):
        self.assertEqual(zone_fields({"판정": "검색 결과 없음"}, None, [])["구역판정"], "재개발닷컴 확인")


if __name__ == "__main__":
    unittest.main()

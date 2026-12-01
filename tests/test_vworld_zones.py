"""브이월드 정비예정구역 판정 테스트 — 공식 지도 '밖'·'초기구역 같은 동'이 초기 구역 안이면 '안'으로 올린다."""
import unittest

from shapely.geometry import box

from naver_land.geodata import wgs84_to_source
from naver_land.vworld_zones import VworldJudge, VworldZone, apply_vworld


class VworldTest(unittest.TestCase):
    def setUp(self):
        x, y = wgs84_to_source(37.6080, 126.9180)  # 대조동 근처 임의 점
        zone = VworldZone("정비예정구역(계획 수립 중)", "구산역세권(대조)", "행위제한", "20260903", box(x - 50, y - 50, x + 50, y + 50))
        self.judge = VworldJudge([zone])
        self.inside = {"위도": "37.6080", "경도": "126.9180"}
        self.outside = {"위도": "37.5000", "경도": "127.0000"}

    def test_outside_becomes_inside_early(self):
        fields = apply_vworld({"구역판정": "밖", "구역명": "", "구역유형": "", "구역단계": ""}, self.inside, self.judge)
        self.assertEqual(fields["구역판정"], "안")
        self.assertEqual(fields["구역명"], "구산역세권(대조)")
        self.assertIn("2026-09-03", fields["구역단계"])

    def test_same_dong_early_becomes_inside(self):
        fields = apply_vworld({"구역판정": "초기구역 같은 동"}, self.inside, self.judge)
        self.assertEqual(fields["구역판정"], "안")

    def test_not_in_zone_unchanged(self):
        fields = apply_vworld({"구역판정": "초기구역 같은 동"}, self.outside, self.judge)
        self.assertEqual(fields["구역판정"], "초기구역 같은 동")

    def test_gyeonggi_not_in_zone_stays_for_jaegebal(self):
        row = {**self.outside, "지역": "경기도 성남시 수정구"}
        fields = apply_vworld({"구역판정": "재개발닷컴 확인"}, row, self.judge)
        self.assertEqual(fields["구역판정"], "재개발닷컴 확인")  # 지도에 없다고 '밖'으로 정하지 않는다

    def test_null_filled_name_falls_back(self):
        from naver_land.vworld_zones import _zone_name

        record = {"ALIAS": "\x00" * 20, "REMARK": "정비사업 후보지 행위제한지역\x00\x00"}
        self.assertEqual(_zone_name(record, "정비구역(국토부)"), "정비사업 후보지 행위제한지역")
        self.assertEqual(_zone_name({"ALIAS": "\x00", "REMARK": "\x00"}, "정비구역(국토부)"), "정비구역(국토부)")

    def test_official_inside_kept(self):
        fields = apply_vworld({"구역판정": "안", "구역명": "신림10구역"}, self.inside, self.judge)
        self.assertEqual(fields["구역명"], "신림10구역")


if __name__ == "__main__":
    unittest.main()

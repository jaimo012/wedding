"""구역 단계 구분·매수 주의 테스트 (11월 핸드오프 '유형별 매도 제한' 기준)."""
import unittest

from naver_land.zone_tag import STAGE_EARLY, STAGE_LATE, STAGE_MIDDLE, classify_stage


class ClassifyStageTest(unittest.TestCase):
    def test_small_scale_after_union_warns(self):
        stage, warning = classify_stage("가로주택정비사업", "조합설립인가")
        self.assertEqual(stage, STAGE_MIDDLE)
        self.assertIn("조합원 불가", warning)

    def test_redevelopment_early(self):
        self.assertEqual(classify_stage("신속통합기획", "대상지선정"), (STAGE_EARLY, ""))
        self.assertEqual(classify_stage("재개발(주택정비형)", "구역지정"), (STAGE_EARLY, ""))

    def test_late(self):
        stage, warning = classify_stage("재개발(주택정비형)", "관리처분계획인가")
        self.assertEqual(stage, STAGE_LATE)
        self.assertIn("후기", warning)

    def test_reconstruction_middle_warns(self):
        self.assertIn("지위양도", classify_stage("재건축(단독)", "조합설립인가")[1])

    def test_multi_zone_takes_earliest(self):
        stage, warning = classify_stage("가로주택정비사업 / 신속통합기획", "착공 / 대상지선정")
        self.assertEqual(stage, STAGE_EARLY)
        self.assertEqual(warning, "")

    def test_empty(self):
        self.assertEqual(classify_stage("", ""), ("", ""))


if __name__ == "__main__":
    unittest.main()

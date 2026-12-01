"""역 접근성·언덕 기준(알파 피드백 2026-12-02)."""
import unittest

from naver_land.access import evaluate, gu_of

RULES = {"서울_역최대m": 800, "경기_역감점m": 800, "언덕_역보다높이m": 30, "허용역반경m": 800,
         "구별허용역": {"은평구": ["연신내역", "불광역"]}, "신축경고_사용승인연도": 2019}


class AccessTest(unittest.TestCase):
    def test_gu(self):
        self.assertEqual(gu_of("서울시 은평구"), "은평구")
        self.assertEqual(gu_of("경기도 성남시 중원구"), "중원구")

    def test_far_station_seoul_drop_gyeonggi_minus(self):
        self.assertEqual(evaluate("서울시 성북구", "미아사거리역", 1115, 5, None, None, RULES)["접근판정"], "탈락")
        self.assertEqual(evaluate("경기도 성남시 중원구", "단대오거리역", 1395, 5, None, None, RULES)["접근판정"], "감점")
        self.assertEqual(evaluate("서울시 중랑구", "먹골역", 340, 1, None, None, RULES)["접근판정"], "통과")

    def test_hill(self):
        r = evaluate("서울시 성북구", "길음역", 582, 73, None, None, RULES)
        self.assertEqual(r["접근판정"], "탈락")
        self.assertIn("73m 높음", r["접근사유"])

    def test_allowed_station_rule(self):
        far = evaluate("서울시 은평구", "구산역", 437, 4, {"연신내역": 1500, "불광역": 1900}, None, RULES)
        self.assertEqual(far["접근판정"], "탈락")
        self.assertIn("연신내", far["접근사유"])
        near = evaluate("서울시 은평구", "연신내역", 300, 4, {"연신내역": 300, "불광역": 1200}, None, RULES)
        self.assertEqual(near["접근판정"], "통과")

    def test_new_build_warning_only(self):
        r = evaluate("서울시 중랑구", "먹골역", 340, 1, None, 2022, RULES)
        self.assertEqual(r["접근판정"], "통과")
        self.assertIn("2022년 신축", r["입주권확인"])
        self.assertEqual(evaluate("서울시 중랑구", "먹골역", 340, 1, None, None, RULES)["입주권확인"], "")

    def test_unknown_point(self):
        self.assertEqual(evaluate("서울시 중랑구", "", None, None, None, None, RULES)["접근판정"], "모름")


if __name__ == "__main__":
    unittest.main()

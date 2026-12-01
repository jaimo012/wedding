"""역 접근성·언덕 기준(알파 피드백 2026-12-02)."""
import unittest

from naver_land.access import AccessJudge, evaluate, gu_of, is_light_rail

RULES = {"서울_역최대m": 800, "경기_역감점m": 800, "언덕_역보다높이m": 30, "허용역반경m": 800,
         "구별허용역": {"은평구": ["연신내역", "불광역"]}, "신축경고_사용승인연도": 2019}
LIGHT_RULES = {**RULES, "경전철노선": ["신림선", "우이신설선"]}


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

    def test_light_rail_only_is_minus_not_drop(self):
        r = evaluate("서울시 관악구", "신림역 2호선", 1100, 10, None, None, LIGHT_RULES, "서원역 신림선", 414)
        self.assertEqual(r["접근판정"], "감점")
        self.assertIn("경전철", r["접근사유"])
        far = evaluate("서울시 관악구", "신림역 2호선", 1100, 10, None, None, LIGHT_RULES, "서원역 신림선", 900)
        self.assertEqual(far["접근판정"], "탈락")
        none = evaluate("서울시 강북구", "", None, 5, None, None, LIGHT_RULES, "솔샘역 우이신설선", 300)
        self.assertEqual(none["접근판정"], "감점")

    def test_light_rail_closer_but_heavy_ok_passes(self):
        r = evaluate("서울시 관악구", "신림역 2호선", 600, 10, None, None, LIGHT_RULES, "서원역 신림선", 200)
        self.assertEqual(r["접근판정"], "통과")
        self.assertIn("일반역 기준", r["접근사유"])

    def test_is_light_rail(self):
        self.assertTrue(is_light_rail("북한산보국문역 우이신설선", LIGHT_RULES))
        self.assertFalse(is_light_rail("신림역 2호선", LIGHT_RULES))


class NearestTest(unittest.TestCase):
    """카카오 호출은 가짜로 바꾼다. 캐시 파일은 건드리지 않는다(save 막음)."""

    def make(self, pages):
        judge = AccessJudge(rules=LIGHT_RULES, key="test-key")
        judge.stations, judge.elev = {}, {}
        judge.save = lambda: None
        calls = []

        def fake(url, params):
            calls.append(params.get("page"))
            return pages.get(params.get("page"), [])

        judge._kakao = fake
        return judge, calls

    @staticmethod
    def doc(name, meters):
        return {"place_name": name, "distance": str(meters), "y": "37.5", "x": "127.0"}

    def test_skips_light_rail_for_heavy(self):
        judge, _ = self.make({1: [self.doc("서원역 신림선", 400), self.doc("신림역 2호선", 1100)]})
        entry = judge.nearest(37.48, 126.93)
        self.assertEqual(entry["역"], "서원역 신림선")
        self.assertEqual(entry["일반"]["역"], "신림역 2호선")

    def test_old_cache_heavy_entry_needs_no_call(self):
        judge, calls = self.make({})
        judge.stations["37.4800,126.9300"] = {"역": "먹골역 7호선", "거리m": 300, "위도": 37.5, "경도": 127.0}
        entry = judge.nearest(37.48, 126.93)
        self.assertEqual(entry["일반"]["역"], "먹골역 7호선")
        self.assertEqual(calls, [])

    def test_old_cache_light_entry_refetches(self):
        judge, calls = self.make({1: [self.doc("서원역 신림선", 400), self.doc("신림역 2호선", 1100)]})
        judge.stations["37.4800,126.9300"] = {"역": "서원역 신림선", "거리m": 400, "위도": 37.5, "경도": 127.0}
        self.assertEqual(judge.nearest(37.48, 126.93)["일반"]["역"], "신림역 2호선")
        self.assertEqual(calls, [1])

    def test_judge_rows_uses_heavy_distance(self):
        judge, _ = self.make({1: [self.doc("서원역 신림선", 400), self.doc("신림역 2호선", 1100)]})
        judge.fill_elevations = lambda points, max_points=0: None
        judge.rules = {**LIGHT_RULES, "구별허용역": {}}
        out = judge.judge_rows([{"매물번호": "1", "지역": "서울시 관악구", "위도": "37.48", "경도": "126.93"}])[0]
        self.assertEqual(out["가까운역"], "신림역 2호선")
        self.assertEqual(out["역거리m"], "1100")
        self.assertEqual(out["접근판정"], "감점")


if __name__ == "__main__":
    unittest.main()

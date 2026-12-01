"""정비구역 판정기 대조 테스트 — 지도 zip(data/geo) 이 있을 때만 돈다.

안 나와야 할 곳(한강 위)과 안에 있어야 할 곳(공식 목록의 구역 중심점)을 한 묶음에 넣는다.
둘 다 같은 값이 나오면 판정기가 아니라 하네스(좌표계·지도 로드)를 의심한다.
"""
import unittest
from pathlib import Path

from naver_land.zone_judge import ZONE_INSIDE, ZONE_OUTSIDE, build_zone_judge

GEO_DIR = Path(__file__).resolve().parent.parent / "data" / "geo"
HAS_MAP = GEO_DIR.exists() and any(GEO_DIR.glob("*.zip"))


@unittest.skipUnless(HAS_MAP, "정비구역 지도 zip 없음 — `python -m naver_land.fetch_zones` 먼저")
class ZoneJudgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.judge = build_zone_judge(GEO_DIR)

    def test_map_loaded(self):
        self.assertGreater(len(self.judge), 1000)

    def test_inside_and_outside_mixed(self):
        # 고덕 현대(신속통합기획) 중심점 — naver-land-monitor 공식 목록 CSV 값
        inside = self.judge.judge(37.550504, 127.153526)
        self.assertEqual(inside.verdict, ZONE_INSIDE, inside)
        self.assertIn("고덕", inside.names)
        # 한강 한가운데(반포대교 부근)
        outside = self.judge.judge(37.5150, 126.9960)
        self.assertEqual(outside.verdict, ZONE_OUTSIDE, outside)

    def test_bad_coordinates_are_no_map_not_outside(self):
        self.assertNotEqual(self.judge.judge(None, None).verdict, ZONE_OUTSIDE)
        self.assertNotEqual(self.judge.judge("", "").verdict, ZONE_OUTSIDE)


if __name__ == "__main__":
    unittest.main()

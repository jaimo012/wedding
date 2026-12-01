"""구역 감시: 탈락·밖 매물에 새 신호가 생기면 알린다(첫 실행은 알리지 않는다)."""
import unittest

from naver_land.zone_tag import apply_revived
from naver_land.zone_watch import alive_reasons, diff_status, outside_rotation


class ZoneWatchTest(unittest.TestCase):
    def test_first_run_no_alarm(self):
        self.assertEqual(diff_status(None, {"공식지도": "안"}), [])

    def test_new_landuse_signal_and_new_announcement(self):
        before = {"공식지도": "밖", "토지이용": [], "재개발닷컴": "밖", "발표근처": ""}
        after = {"공식지도": "밖", "토지이용": ["건축허가·착공제한지역"], "재개발닷컴": "밖",
                 "발표근처": "신통 재개발 후보지 근처: 대조동 212 일대(120m)"}
        found = diff_status(before, after)
        self.assertIn("토지이용계획: 건축허가·착공제한지역", found)
        self.assertTrue(any("대조동 212" in f for f in found))

    def test_no_change_no_alarm(self):
        same = {"공식지도": "안", "토지이용": ["정비구역"], "재개발닷컴": "안", "발표근처": ""}
        self.assertEqual(diff_status(same, dict(same)), [])
        self.assertEqual(len(alive_reasons(same)), 3)

    def test_rotation_oldest_first(self):
        rows = [{"매물번호": "a", "구역판정": "밖", "1차판정": "통과", "위도": "1"},
                {"매물번호": "b", "구역판정": "밖", "1차판정": "보류", "위도": "1"},
                {"매물번호": "c", "구역판정": "밖", "1차판정": "탈락", "위도": "1"},
                {"매물번호": "d", "구역판정": "안", "1차판정": "통과", "위도": "1"}]
        status = {"v:a": {"확인일": "2026-12-01"}}
        self.assertEqual([r["매물번호"] for r in outside_rotation(rows, status, 5)], ["b", "a"])

    def test_revived_becomes_inside(self):
        revived = {"77": {"지정": ["정비구역"], "확인일": "2026-12-02"}}
        self.assertEqual(apply_revived({"매물번호": "77", "구역판정": "밖"}, revived)["구역판정"], "안")
        self.assertEqual(apply_revived({"매물번호": "77", "구역판정": "안"}, revived), {})
        self.assertEqual(apply_revived({"매물번호": "88", "구역판정": "밖"}, revived), {})


if __name__ == "__main__":
    unittest.main()

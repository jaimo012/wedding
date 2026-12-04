"""깔때기(단계별 거르기) 테스트 — 앞 단계에서 떨어진 매물은 뒤 작업을 안 한다."""
import unittest
from datetime import date

import funnel
from funnel import auction_ready_for_docs, villa_ready_for_field_work, villa_zone
from naver_land.villa_jaegebal import pick_targets


class FunnelTest(unittest.TestCase):
    def setUp(self):
        self.details = {"1": {"상세판정": "통과", "지번": "봉천동 1"}, "2": {"상세판정": "탈락", "지번": "봉천동 2"},
                        "3": {"상세판정": "확인", "지번": "봉천동 3"}, "4": {"상세판정": "통과", "지번": ""}}
        self.rows = [{"매물번호": n, "구역판정": z} for n, z in (("1", "경계"), ("2", "경계"), ("3", "초기구역 같은 동"), ("4", "경계"))]

    def test_jaegebal_skips_detail_drop_and_no_jibun_and_user_drop(self):
        picked = pick_targets(self.rows, self.details, {}, date(2026, 12, 2), 10, dropped={"v:3"})
        self.assertEqual([no for no, _ in picked], ["1"])

    def test_jaegebal_orders_by_attractiveness(self):  # 경계(+3)·통과(+1) > 같은 동(+1)
        picked = pick_targets(self.rows, self.details, {}, date(2026, 12, 2), 10)
        self.assertEqual([no for no, _ in picked], ["1", "3"])

    def test_public_map_inside_skips_jaegebal_seoul_and_gyeonggi(self):
        rows = [{"매물번호": "1", "구역판정": "안", "지역": "서울시 관악구"}, {"매물번호": "3", "구역판정": "초기구역 같은 동", "지역": "서울시 관악구"},
                {"매물번호": "5", "구역판정": "안", "지역": "경기도 성남시 수정구"}]
        details = {**self.details, "5": {"상세판정": "통과", "지번": "태평동 1"}}
        picked = pick_targets(rows, details, {}, date(2026, 12, 2), 10)
        self.assertEqual([no for no, _ in picked], ["3"])  # 공공 지도 '안'은 서울·경기 모두 빼고 초기구역 같은 동만(2026-12-01)

    def test_final_zone_prefers_jaegebal(self):
        self.assertEqual(villa_zone("3", self.rows[2], {"3": {"판정": "밖"}}), "밖")
        self.assertEqual(villa_zone("1", {"구역판정": "안"}, {}), "안")  # 재개발닷컴 미확인이면 공식 지도

    def test_field_work_needs_inside_and_detail_pass(self):
        jz = {"1": {"판정": "안"}, "3": {"판정": "밖"}}
        self.assertTrue(villa_ready_for_field_work("1", self.rows[0], self.details, jz, set()))
        self.assertFalse(villa_ready_for_field_work("2", self.rows[1], self.details, jz, set()))  # 상세 탈락
        self.assertFalse(villa_ready_for_field_work("3", self.rows[2], self.details, jz, set()))  # 재개발닷컴 밖
        self.assertFalse(villa_ready_for_field_work("1", self.rows[0], self.details, jz, {"v:1"}))  # 내 판단 탈락

    def test_auction_docs_only_inside_or_unknown(self):
        self.assertTrue(auction_ready_for_docs({"사건키": "k", "1차판정": "통과", "구역판정": "안"}, set()))
        self.assertTrue(auction_ready_for_docs({"사건키": "k", "1차판정": "보류", "구역판정": "재개발닷컴 확인"}, set()))
        self.assertFalse(auction_ready_for_docs({"사건키": "k", "1차판정": "통과", "구역판정": "밖"}, set()))
        self.assertFalse(auction_ready_for_docs({"사건키": "k", "1차판정": "통과", "구역판정": "초기구역 같은 동"}, set()))
        self.assertFalse(auction_ready_for_docs({"사건키": "k", "1차판정": "탈락", "구역판정": "안"}, set()))
        self.assertFalse(auction_ready_for_docs({"사건키": "k", "1차판정": "통과", "구역판정": "안"}, {"a:k"}))


if __name__ == "__main__":
    unittest.main()


class LatestRowsTest(unittest.TestCase):
    """시트 날짜가 같으면 알파 판단이 Chatty 대리 입력보다 우선한다(2026-12-04 50769)."""

    def test_same_day_human_beats_chatty_proxy(self):
        rows = [
            {"id": "a:1", "who": "Chatty(알파 지시)", "decision": "검토", "at": "2026-12-03T15:00:00.000Z"},
            {"id": "a:1", "who": "알파", "decision": "제외", "at": "2026-12-03T15:00:00.000Z"},
        ]
        self.assertEqual(funnel.latest_decisions(rows)["a:1"], "제외")
        self.assertEqual(funnel.latest_decisions(list(reversed(rows)))["a:1"], "제외")

    def test_same_day_stricter_chatty_beats_human(self):
        rows = [
            {"id": "a:3", "who": "알파", "decision": "검토", "at": "2026-12-03T15:00:00.000Z"},
            {"id": "a:3", "who": "Chatty(알파 지시)", "decision": "제외", "at": "2026-12-03T15:00:00.000Z"},
        ]
        self.assertEqual(funnel.latest_decisions(rows)["a:3"], "제외")
        self.assertEqual(funnel.latest_decisions(list(reversed(rows)))["a:3"], "제외")

    def test_newer_chatty_still_wins(self):
        rows = [
            {"id": "a:2", "who": "알파", "decision": "보류", "at": "2026-12-02T15:00:00.000Z"},
            {"id": "a:2", "who": "Chatty(알파 지시)", "decision": "검토", "at": "2026-12-03T15:00:00.000Z"},
        ]
        self.assertEqual(funnel.latest_decisions(rows)["a:2"], "검토")

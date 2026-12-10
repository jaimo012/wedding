"""중복 매물 묶기(naver_land.duplicates) 테스트 — 2026-12-09 알파 피드백의 실제 사례로 만든다."""
from __future__ import annotations

import unittest
from typing import Any, Optional

from naver_land.duplicates import mark_duplicates, same_listing


def item(no: str, dong: str, lot: str, floor: Optional[int], area: float, price: float, kind: str = "빌라",
         first: str = "2026-12-01") -> dict[str, Any]:
    """보드 매매 항목 모양."""
    return {"id": f"v:{no}", "dong": dong, "type": kind, "floorNo": floor, "areaSqm": area, "priceManwon": price,
            "firstSeen": first, "detail": {"jibun": lot} if lot else None}


class SameListingTest(unittest.TestCase):
    def test_same_lot_area_floor_price(self) -> None:
        # 성남동 3063, 3층 53㎡ 3.4억 — 중개사만 다름(알파 '중복')
        self.assertTrue(same_listing(item("2665073870", "성남동", "성남동 3063", 3, 53.0, 34000),
                                     item("2662846586", "성남동", "성남동 3063", 3, 53.0, 34000)))

    def test_unknown_floor_still_same(self) -> None:
        self.assertTrue(same_listing(item("1", "사당동", "사당동 300-65", 3, 53.0, 65000),
                                     item("2", "사당동", "사당동 300-65", None, 53.0, 65000)))

    def test_different_floor_is_other_unit(self) -> None:
        # 중앙동 1853 5층 3.9억 vs 4층 3.6억 — 같은 건물 다른 호
        self.assertFalse(same_listing(item("2662520907", "중앙동", "중앙동 1853", 5, 54.0, 39000),
                                      item("2662124731", "중앙동", "중앙동 1853", 4, 54.0, 36000)))

    def test_price_gap_over_five_percent(self) -> None:
        self.assertFalse(same_listing(item("1", "수택동", "수택동 477-1", 4, 53.0, 52000),
                                      item("2", "수택동", "수택동 477-1", 4, 53.0, 56000)))

    def test_no_lot_needs_exact_match(self) -> None:
        # 성산동 3층 64㎡ 5.3억, 한쪽은 지번 비공개
        with_lot = item("2664100633", "성산동", "성산동 141-1", 3, 64.0, 53000)
        no_lot = item("2663945889", "성산동", "", 3, 64.0, 53000)
        self.assertTrue(same_listing(no_lot, item("x", "성산동", "", 3, 64.0, 53000)))
        self.assertFalse(same_listing(no_lot, item("y", "성산동", "", None, 64.0, 53000)))
        self.assertTrue(same_listing(no_lot, with_lot))
        # 중개사마다 유형을 다르게 적는다(연립·빌라)
        self.assertTrue(same_listing(item("a", "성산동", "", 3, 64.0, 53000, kind="연립"), with_lot))

    def test_lot_without_number_is_no_lot(self) -> None:
        # '성동구 금호동3가' 처럼 번지 숫자가 없는 지번은 같은 집 근거가 아니다(층을 모르면 안 묶음)
        fake = item("2665810170", "금호동3가", "성동구 금호동3가", None, 59.0, 60000)
        self.assertFalse(same_listing(fake, item("b", "금호동3가", "성동구 금호동3가", None, 59.0, 60000)))


class MarkDuplicatesTest(unittest.TestCase):
    def test_groups_and_rank(self) -> None:
        items = [item("2664100633", "성산동", "성산동 141-1", 3, 64.0, 53000, first="2026-12-03"),
                 item("2662015201", "성산동", "성산동 141-1", 3, 64.0, 53000, first="2026-12-02"),
                 item("2663945889", "성산동", "", 3, 64.0, 53000, first="2026-12-01"),
                 item("9", "성산동", "성산동 1", 2, 40.0, 30000)]
        self.assertEqual(mark_duplicates(items), 1)
        group = {i["id"]: (i.get("dupGroup"), i.get("dupRank")) for i in items}
        self.assertEqual(group["v:2662015201"], ("d:2662015201", 0))  # 같은 값이면 지번 있는 것 → 먼저 본 것
        self.assertEqual(group["v:2664100633"][1], 1)
        self.assertEqual(group["v:2663945889"][1], 2)
        self.assertNotIn("dupGroup", items[3])

    def test_no_chain_across_different_lots(self) -> None:
        # 지번 없는 매물이 두 집과 다 같아 보여도 지번이 다른 두 집은 한 묶음이 아니다
        items = [item("2661182716", "사당동", "사당동 300-65", 3, 53.0, 65000),
                 item("x", "사당동", "", 3, 53.0, 65000),
                 item("2660736231", "사당동", "사당동 316-290", 3, 53.0, 65000)]
        mark_duplicates(items)
        self.assertNotEqual(items[0].get("dupGroup"), items[2].get("dupGroup"))

    def test_empty_and_missing_fields(self) -> None:
        self.assertEqual(mark_duplicates([]), 0)
        self.assertEqual(mark_duplicates([{"id": "v:1"}, {"id": "v:2"}]), 0)


if __name__ == "__main__":
    unittest.main()

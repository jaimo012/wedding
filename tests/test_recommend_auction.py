"""경매도 추천에 포함(2026-12-07 알파 "경매도 당연 포함이야")."""
import unittest
from datetime import date

from naver_land.recommend_auction import card_no, drop_reason, pick_auctions, public_card

TODAY = date(2026, 12, 7)
RULES = {"매수가상한만원": {"구축": 50000, "최근연식": 55000}, "1층제외": True, "LTV": 0.7, "대출기본만원": 30000,
         "수리비만원": {"구축": 2000, "최근연식": 500}, "부대비율": 0.04, "예비비만원": 500, "자기자본만원": 20000,
         "최근연식_사용승인연도": 2010}


def row(**over):
    base = {"사건키": "2026-1#1", "지역": "서울 강동구", "동": "천호동", "주소": "서울특별시 강동구 천호동 1-1 2층",
            "구역판정": "안", "구역명": "천호동 1 일대", "구역유형": "신속통합기획", "구역단계": "정비구역 지정",
            "특수태그": "", "접근판정": "통과", "매각기일": "2026-12-20", "층": "2", "최저가": "300000000",
            "감정가": "375000000", "유찰횟수": "1", "최저가율%": "80", "1차판정": "통과", "법원": "서울동부지방법원",
            "사건번호": "2026-1", "물건번호": "", "토지평": "9", "가까운역": "천호역", "역거리m": "300", "역보다높이m": "2",
            "건물㎡": "50"}
    base.update(over)
    return base


def tier_of(region, lat, lng):
    return 1 if "강동" in region else 3


class DropTest(unittest.TestCase):
    def test_zone_inside_passes(self):
        self.assertEqual(drop_reason(row(), RULES, TODAY), "")

    def test_outside_or_unchecked_zone_is_dropped(self):
        self.assertIn("구역", drop_reason(row(구역판정="밖"), RULES, TODAY))
        self.assertIn("구역", drop_reason(row(구역판정="초기구역 같은 동"), RULES, TODAY))
        self.assertIn("구역", drop_reason(row(구역판정=""), RULES, TODAY))

    def test_risky_tags_are_dropped_but_lease_registration_is_not(self):
        self.assertIn("특수물건", drop_reason(row(특수태그="대항력임차인"), RULES, TODAY))
        self.assertIn("특수물건", drop_reason(row(특수태그="HUG 임차권 인수조건변경"), RULES, TODAY))
        self.assertEqual(drop_reason(row(특수태그="임차권등기"), RULES, TODAY), "")

    def test_past_sale_date_first_floor_price_and_access(self):
        self.assertEqual(drop_reason(row(매각기일="2026-12-06"), RULES, TODAY), "매각기일 지남")
        self.assertEqual(drop_reason(row(층="1"), RULES, TODAY), "1층")
        self.assertIn("상한", drop_reason(row(최저가="600000000"), RULES, TODAY))
        self.assertEqual(drop_reason(row(접근판정="탈락"), RULES, TODAY), "역·언덕 탈락")


class PickTest(unittest.TestCase):
    def pick(self, rows, **kw):
        args = {"dropped": set(), "decisions": {}}
        args.update(kw)
        return pick_auctions(RULES, TODAY, {1: 3, 2: 2, 3: 1, 4: 1}, tier_of, rows, args.pop("dropped"), args.pop("decisions"), **args)

    def test_my_drop_and_decided_are_skipped(self):
        cards, counts = self.pick([row()], dropped={"a:2026-1#1"})
        self.assertEqual(cards, [])
        self.assertEqual(counts["내 판단·1차 탈락"], 1)
        cards, _ = self.pick([row()], decisions={"a:2026-1#1": "보류"}, skip_decided=True)
        self.assertEqual(cards, [])

    def test_quota_per_tier_and_sale_date_order(self):
        rows = [row(사건키="A#1", 지역="서울 관악구", 매각기일="2026-12-30"), row(사건키="B#1", 지역="서울 관악구", 매각기일="2026-12-10")]
        cards, _ = self.pick(rows)
        self.assertEqual([c["no"] for c in cards], ["B_1"])  # 3군 1건, 매각기일 빠른 것

    def test_only_keeps_dropped_with_caution(self):
        cards, _ = self.pick([row(구역판정="밖")], only={"2026-1_1"})
        self.assertEqual(len(cards), 1)
        self.assertIn("추천 기준에선 빠지는", cards[0]["cautions"][0])


class CardTest(unittest.TestCase):
    def test_public_card_has_board_fields_and_no_budget_numbers(self):
        card = public_card(row(특수태그="임차권등기"), RULES, 1, TODAY, (37.5, 127.1))
        self.assertEqual((card["id"], card["no"], card["kind"]), ("a:2026-1#1", "2026-1_1", "auction"))
        self.assertEqual(card["price"], 30000)
        self.assertEqual(card["auction"]["item"], "1")
        self.assertIn(card["budget"], ("여유", "빠듯"))
        self.assertTrue(card["roadview"].endswith("37.5,127.1"))
        self.assertTrue(any("임차권등기" in text for text in card["cautions"]))
        for key in ("home", "building", "place", "zone", "sale", "moveIn", "pros", "cons", "checks", "sameZone"):
            self.assertIn(key, card)

    def test_card_no_replaces_hash(self):
        self.assertEqual(card_no("2025-52590#1"), "2025-52590_1")


if __name__ == "__main__":
    unittest.main()

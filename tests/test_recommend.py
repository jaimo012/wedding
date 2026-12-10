"""입주 시점(세입자 만기)·매수 제한·필요 현금·추천 카드 양식(2026-12-02 알파 요청)."""
import unittest
from collections import Counter
from datetime import date

from naver_land.move_in import move_in
from naver_land.recommend_card import FILL_ME, render_report
from naver_land.recommend_rules import cash_needed, cautions, housing_problem, region_tier, sale_rule, score_items

TODAY = date(2026, 12, 2)
DEADLINE = date(2027, 12, 31)
RULES = {"계약마감": "2027-05-01", "입주마감": "2027-12-31", "자기자본만원": 30000, "대출기본만원": 34000, "LTV": 0.7,
         "부대비율": 0.016, "예비비만원": 150, "최근연식_사용승인연도": 2000,
         "수리비만원": {"구축": 5000, "최근연식": 2000}, "매수가상한만원": {"구축": 60000, "최근연식": 65000}}


def judge(text, field="즉시입주"):
    return move_in({"설명": text, "입주": field}, DEADLINE, TODAY)


class MoveInTest(unittest.TestCase):
    def test_tenant_expiry_overrides_immediate_field(self):
        r = judge("현재 임대중이며, 27년 5월 만기입니다.")
        self.assertEqual((r["세입자"], r["입주가능"], r["입주판정"]), ("있음", "2027-05", "일정 안"))

    def test_ad_block_move_in_date_beats_immediate_field(self):
        # 2026-12-03 하남 신장동: 네이버 입주 칸 '즉시입주'인데 광고 정형 문구엔 '입주가능일 :20270415'
        r = judge("<중개대상물의 표시 · 광고 명시사항 관련정보> 입주가능일 :20270415 방향기준 :거실")
        self.assertEqual((r["입주가능"], r["입주판정"]), ("2027-04", "일정 안"))
        self.assertEqual(judge("입주가능일 :즉시입주 방향기준 :거실")["입주가능"], "즉시")
        self.assertEqual(judge("입주가능일 :20261101")["입주가능"], "즉시")  # 이미 지난 날짜

    def test_jeonse_price_wording_and_headline(self):
        # 2026-12-03 구리 수택: '전세가격 2억'을 세입자로 못 봤고, 한 줄 특징 '28년3월입주가능'을 안 봤다
        self.assertEqual(judge("매매가격 5억 2천 전세가격 2억 필요현금 3억 2천")["세입자"], "있음")
        r = move_in({"한줄특징": "재개발 투자 매물 28년3월입주가능", "설명": "임차인 1.8억 안고 매매", "입주": "즉시입주"}, DEADLINE, TODAY)
        self.assertEqual((r["입주가능"], r["입주판정"]), ("2028-03", "일정 밖"))

    def test_small_land_caution_only_below_10_pyeong(self):
        # 2026-12-03 알파: 세입자 있는 매물은 빼고, 대지 10평 미만엔 경고만
        from naver_land.recommend_rules import small_land_caution
        self.assertIn("대지 작음", small_land_caution(31.74)[0])
        self.assertEqual(small_land_caution(40.38), [])
        self.assertEqual(small_land_caution(None), [])
        self.assertEqual(small_land_caution(0.0), [])

    def test_office_purpose_is_dropped_in_detail(self):
        from naver_land.villa_detail_parse import NOT_HOUSING_PURPOSE
        self.assertTrue(NOT_HOUSING_PURPOSE.search("업무시설"))
        self.assertTrue(NOT_HOUSING_PURPOSE.search("제2종 근린생활시설"))
        self.assertFalse(NOT_HOUSING_PURPOSE.search("공동주택"))

    def test_date_formats(self):
        self.assertEqual(judge("현 임차인 2억4000 만기 27.09.15일")["입주가능"], "2027-09")
        self.assertEqual(judge("전세2.1억:만기271230협상가")["입주가능"], "2027-12")
        self.assertEqual(judge("현전세 2027년4월 초 만기(보증금 2억)")["입주가능"], "2027-04")

    def test_late_expiry_is_out_of_schedule(self):
        r = judge("현재 임차인 살고 있고 2029년1월 임대차기간 만료일 입니다")
        self.assertEqual((r["입주가능"], r["입주판정"]), ("2029-01", "일정 밖"))

    def test_picks_date_next_to_expiry_word_not_area(self):
        r = judge("임차인만기 27년4월5일로 실거주 협의가능 - 아래층(26.2㎡) 30.6평")
        self.assertEqual(r["입주가능"], "2027-04")

    def test_tenant_without_date_needs_check(self):
        self.assertEqual(judge("전세 3억 안고 매매 가능 합니다.")["입주판정"], "확인 필요")

    def test_years_left(self):
        self.assertEqual(judge("현 임차 1.3억/30만, 만기 1년가량 남음")["입주가능"], "2027-12")

    def test_past_expiry_needs_check(self):
        r = judge("임차인 거주 중 (2026년 2월 만기 연장 완료)")
        self.assertEqual(r["입주판정"], "확인 필요")
        self.assertIn("지남", r["입주가능"])

    def test_owner_rent_back_is_not_tenant(self):
        r = judge("입주, 투자 가능해요(투자시 현 소유자전세가능)")
        self.assertEqual((r["입주가능"], r["입주판정"]), ("즉시", "일정 안"))

    def test_rental_business_takeover_blocks(self):
        self.assertEqual(judge("월세15만원(28년2월만기) -임대사업자 승계조건")["입주판정"], "일정 밖")

    def test_field_date_when_no_tenant_text(self):
        r = judge("깨끗한 집", "2027년 03월 중순")
        self.assertEqual((r["입주가능"], r["입주판정"]), ("2027-03", "일정 안"))
        self.assertEqual(judge("깨끗한 집", "2028년 06월 하순")["입주판정"], "일정 밖")


class SaleRuleTest(unittest.TestCase):
    def test_redevelopment_ok_until_management(self):
        self.assertEqual(sale_rule("신속통합기획 / 재개발(주택정비형)", "기획완료 / 구역지정")[0], "가능")
        self.assertEqual(sale_rule("재개발", "관리처분인가")[0], "불가")
        self.assertEqual(sale_rule("정비예정구역(계획 수립 중)", "정비계획 입안")[0], "가능")

    def test_moa_before_and_after_union(self):
        self.assertEqual(sale_rule("모아타운", "대상지선정")[0], "조건부")
        self.assertEqual(sale_rule("모아타운 / 가로주택정비사업", "관리지역고시 / 조합설립인가추진중(연번부여)")[0], "조건부")
        self.assertEqual(sale_rule("모아타운 / 가로주택정비사업", "관리지역고시 / 사업시행인가")[0], "불가")
        self.assertEqual(sale_rule("가로주택정비사업 / 모아타운", "조합설립인가 / 위원회심의")[0], "불가")

    def test_public_complex_blocked(self):
        self.assertEqual(sale_rule("도심공공주택복합", "지구지정")[0], "불가")
        self.assertEqual(sale_rule("", "", ["도심 공공주택 복합지구"])[0], "불가")

    def test_conservation_projects_blocked(self):
        self.assertEqual(sale_rule("정비구역(국토부)", "정비구역 지정", None, "명륜 혜화 성곽마을 주거환경관리사업")[0], "불가")
        self.assertEqual(sale_rule("정비구역(국토부)", "정비구역 지정", None, "자세한사항별도확인:도시재생디자인과")[0], "불가")

    def test_unknown_type(self):
        self.assertEqual(sale_rule("", "")[0], "확인 필요")


class HousingTest(unittest.TestCase):
    def test_not_housing(self):
        self.assertTrue(housing_problem({"주용도": "업무시설", "설명": ""}))
        self.assertTrue(housing_problem({"주용도": "공동주택", "설명": "입주 가능  ※ 건축물대장상 제2종 근린생활시설"}))
        self.assertTrue(housing_problem({"주용도": "공동주택", "설명": "전용이 넓은 오피스텔입니다 방3 화 2"}))
        self.assertTrue(housing_problem({"주용도": "", "설명": "✔️ 오피스텔등기 취득세 지원"}))

    def test_agent_ads_are_not_flagged(self):
        self.assertEqual(housing_problem({"주용도": "공동주택", "설명": "🏠 아파트·빌라·오피스텔·단독·전원·상가주택"}), "")
        self.assertEqual(housing_problem({"주용도": "공동주택", "설명": "주변 근생시설이 많이 있어 생활이 편리함"}), "")


class RegionTierTest(unittest.TestCase):
    RULES = {"지역군": {"1군_서울구": ["강동구", "광진구", "동대문구", "동작구", "서초구", "성동구", "송파구", "용산구", "강남구"],
                       "3군_서울구": ["은평구", "노원구", "성북구", "관악구", "중랑구"], "서울_기본군": 2, "경기_군": 4,
                       "역예외": {"역": ["평촌역", "연신내역"], "반경m": 800, "군": 2}}}

    def test_tiers(self):
        self.assertEqual(region_tier("서울시 송파구", self.RULES), 1)
        self.assertEqual(region_tier("서울시 강남구", self.RULES), 1)
        self.assertEqual(region_tier("서울시 마포구", self.RULES), 2)
        self.assertEqual(region_tier("서울시 중랑구", self.RULES), 3)
        self.assertEqual(region_tier("경기도 성남시 중원구", self.RULES), 4)

    def test_station_exception_lifts_to_tier_two(self):
        self.assertEqual(region_tier("경기도 안양시 동안구", self.RULES, {"평촌역": 500}), 2)
        self.assertEqual(region_tier("서울시 은평구", self.RULES, {"연신내역": 600}), 2)
        self.assertEqual(region_tier("서울시 은평구", self.RULES, {"연신내역": 1200}), 3)
        self.assertEqual(region_tier("서울시 송파구", self.RULES, {"연신내역": 100}), 1)


class ByTierTest(unittest.TestCase):
    def test_quota_per_tier(self):
        from naver_land.recommend import by_tier
        cards = [{"군": 1, "n": i} for i in range(5)] + [{"군": 2, "n": 9}, {"군": 3, "n": 10}, {"군": 3, "n": 11}]
        picked = by_tier(cards, {1: 3, 2: 2, 3: 1, 4: 0})
        self.assertEqual([c["n"] for c in picked], [0, 1, 2, 9, 10])


class FeedbackRuleTest(unittest.TestCase):
    """알파 기준(2026-12-02): 역세권 장기전세 계열 감점, 사전검토 단계는 경고."""

    def base(self, name, kind, stage):
        row = {"단계구분": "초기", "역거리m": "300", "역보다높이m": "1", "전용㎡": "60"}
        extra = {"매수제한": "가능", "연식": 2002, "최근연식기준": 2000, "로드뷰등급": "", "로드뷰평": "", "피드백": "",
                 "입주": {"입주판정": "일정 안", "입주근거": ""}, "돈": {"남는현금": 0}, "구역": {"이름": name, "유형": kind, "단계": stage}}
        return score_items(row, {}, extra)

    def test_station_rental_penalty(self):
        items = self.base("역촌역세권(녹번동) 도시정비형 재개발", "정비예정구역(계획 수립 중)", "입안")
        self.assertTrue(any(p == -2 and "역세권 장기전세" in t for p, t in items))
        self.assertFalse(any("역세권 장기전세" in t for _, t in self.base("묵동 243-7", "모아타운", "대상지선정")))

    def test_station_rules(self):
        def items(dist, station, dislike=()):
            row = {"역거리m": str(dist), "역보다높이m": "1", "전용㎡": "50", "가까운역": station}
            extra = {"매수제한": "가능", "연식": 1990, "최근연식기준": 2000, "로드뷰등급": "", "로드뷰평": "", "피드백": "",
                     "입주": {"입주판정": "일정 안", "입주근거": ""}, "돈": {"남는현금": 0}, "구역": {}, "비선호역": list(dislike)}
            return score_items(row, {}, extra)
        self.assertTrue(any(p == -1 and "역이 멀어" in t for p, t in items(631, "아차산역 5호선")))
        self.assertFalse(any("역이 멀어" in t for _, t in items(550, "아차산역 5호선")))
        self.assertTrue(any(p == 1 and "환승역" in t for p, t in items(292, "불광역 3호선")))
        self.assertTrue(any(p == -1 and "비선호역" in t for p, t in items(349, "먹골역 7호선", ["먹골역"])))

    def test_lock_in_penalty_and_caution(self):
        items = self.base("묵동 243-7", "모아타운", "대상지선정")
        self.assertTrue(any(p == -2 and "중도 하차" in t for p, t in items))
        soon = cautions("대조동 89", "모아타운 / 가로주택정비사업", "관리지역고시 / 조합설립인가추진중(연번부여)")
        self.assertTrue(any("중도 하차" in c and "인가가 가까워" in c for c in soon))
        self.assertFalse(any("중도 하차" in t for _, t in self.base("중화6구역", "신속통합기획", "기획완료")))

    def test_moa_town_subzone_caution(self):
        found = cautions("면목동 139-52", "모아타운", "대상지선정")
        self.assertTrue(any("초록 소구역" in c for c in found))
        self.assertFalse(any("초록 소구역" in c for c in cautions("신림5구역", "신속통합기획", "기획완료")))

    def test_pre_review_caution(self):
        self.assertEqual(len(cautions("중동 112", "장기전세주택", "사전검토")), 1)
        self.assertEqual(cautions("중화6구역", "신속통합기획", "기획완료"), [])


class CashTest(unittest.TestCase):
    def test_loan_capped(self):
        money = cash_needed(50000, 1992, RULES)
        self.assertEqual(money["대출"], 34000)
        self.assertAlmostEqual(money["필요현금"], 50000 - 34000 + 800 + 150 + 5000)

    def test_recent_building_cheaper_repair(self):
        self.assertEqual(cash_needed(35000, 2002, RULES)["수리비"], 2000)
        self.assertEqual(cash_needed(35000, 2002, RULES)["대출"], 24500)


class CardTest(unittest.TestCase):
    def card(self):
        row = {"지역": "서울시 중랑구", "동": "묵동", "가격(만원)": "50000", "전용㎡": "73.0", "층": "2/4", "해당층": "2", "총층": "4",
               "방향": "남동향", "링크": "https://fin.land.naver.com/articles/1", "위도": "37.6", "경도": "127.0",
               "가까운역": "먹골역 7호선", "역거리m": "349", "역보다높이m": "3", "접근판정": "통과", "단계구분": "초기"}
        detail = {"방": "3", "욕실": "2", "엘리베이터": "0", "구조": "철근콘크리트구조", "세대수": "8", "주차가능": "Y", "대지지분㎡": "36.3",
                  "설명": "현재 임대중이며, 27년 5월 만기입니다.", "입주": "즉시입주", "확인할것": "[]"}
        card = {"row": row, "detail": detail, "구역": {"이름": "묵동 243-7", "유형": "모아타운", "단계": "대상지선정", "근거": "공공 지도"},
                "매수제한": "조건부", "매수제한사유": ["모아"], "연식": 2002, "최근연식기준": 2000, "가격": 50000.0,
                "돈": cash_needed(50000, 2002, RULES), "입주": move_in(detail, DEADLINE, TODAY), "로드뷰등급": "", "로드뷰평": "", "피드백": ""}
        card["점수항목"] = score_items(row, detail, card)
        card["점수"] = sum(p for p, _ in card["점수항목"])
        return card

    def test_card_has_fixed_sections_in_order(self):
        text = render_report([self.card()], Counter({"추천 후보": 1}), RULES, TODAY)
        order = ["한 줄 결론", "[매물 보기]", "| 집 |", "| 건물 |", "| 위치 |", "| 구역 |", "| 매수 제한 |", "| 입주 |", "| 돈 |",
                 "**추천 이유**", "**걸리는 점**", "**확인할 것**", "**조사 메모**", "## 걸러진 매물"]
        positions = [text.index(part) for part in order]
        self.assertEqual(positions, sorted(positions))
        self.assertIn(FILL_ME, text)

    def test_tenant_card_lists_move_in_checks(self):
        text = render_report([self.card()], Counter(), RULES, TODAY)
        self.assertIn("입주 가능 **2027-05**", text)
        self.assertIn("계약갱신요구권", text)
        self.assertIn("6개월", text)


if __name__ == "__main__":
    unittest.main()


class ZoneFlagsTest(unittest.TestCase):
    """구역 메모·보존형 사업(2026-12-02 알파 기준 ②③④⑤)."""
    NOTES = [{"포함": ["자양2동 681"], "처리": "제외", "글": "대상지 철회"},
             {"포함": ["상도동", "모아타운"], "처리": "경고", "글": "신탁 시행자 지정"}]

    def test_flags(self):
        from naver_land.recommend_rules import PRESERVATION_REASON, zone_flags
        self.assertEqual(zone_flags("서울시 광진구 자양동 자양2동 681 모아타운", "자양2동 681", "모아타운", self.NOTES), ("대상지 철회", []))
        self.assertEqual(zone_flags("서울시 동작구 상도동 소규모주택정비 관리지역(모아타운)", "", "관리지역(모아타운)", self.NOTES),
                         ("", ["신탁 시행자 지정"]))
        self.assertEqual(zone_flags("혜화동 성곽마을 주거환경관리사업", "성곽마을 주거환경관리사업", "정비구역", self.NOTES)[0], PRESERVATION_REASON)
        self.assertEqual(zone_flags("서울시 강동구 천호동 신통", "천호6", "신속통합기획", self.NOTES), ("", []))

    def test_done_project(self):
        from naver_land.recommend_rules import DONE_REASON, zone_flags
        self.assertEqual(zone_flags("서울시 마포구 상암동 상암2-1 주거환경개선(정비형) 준공", "상암2-1", "주거환경개선(정비형)", [])[0], DONE_REASON)

    def test_small_alone_project(self):
        from naver_land.recommend_rules import SMALL_ALONE_REASON, zone_flags
        self.assertEqual(zone_flags("서울시 강동구 길동 동성타운 가로주택정비사업", "동성타운 가로주택정비사업", "가로주택정비사업", [])[0],
                         SMALL_ALONE_REASON)
        self.assertEqual(zone_flags("서울시 광진구 중곡동 대원빌라 소규모재건축", "중곡동 대원빌라", "소규모재건축", [])[0], SMALL_ALONE_REASON)
        # 모아타운(관리지역) 안 가로주택은 빼지 않는다
        self.assertEqual(zone_flags("서울시 중랑구 묵동 모아타운 가로주택정비사업", "묵2동 243-7 일대", "가로주택정비사업 / 모아타운", [])[0], "")


class OnePerZoneTest(unittest.TestCase):
    """같은 구역 묶기 — 자동 추천은 1건만, Chatty 가 고른 목록(--only)은 다 카드로."""

    def cards(self):
        return [{"구역": {"이름": "대조동 89"}, "row": {"매물번호": "1"}}, {"구역": {"이름": "대조동 89"}, "row": {"매물번호": "2"}}]

    def test_auto_groups_same_zone(self):
        from naver_land.recommend import one_per_zone
        out = one_per_zone(self.cards())
        self.assertEqual(len(out), 1)
        self.assertEqual(len(out[0]["같은구역"]), 1)

    def test_only_keeps_every_card(self):
        from naver_land.recommend import one_per_zone
        out = one_per_zone(self.cards(), keep_all=True)
        self.assertEqual([c["row"]["매물번호"] for c in out], ["1", "2"])
        self.assertTrue(all(c["같은구역"] == [] for c in out))


class ExcludedPlaceTest(unittest.TestCase):
    """내가 제외한 곳은 다시 추천하지 않는다(2026-12-03 알파)."""

    def setUp(self):
        from naver_land.excluded_places import dropped_places
        rows = {"1": {"위도": "37.5790", "경도": "126.9140"}}
        details = {"1": {"지번": "북가좌동 74-169"}}

        def places(reasons):
            return dropped_places([{"id": "v:1", "decision": "제외", "reasons": reasons}], rows, details, {"1": "북가좌 구역"})
        self.places = places

    def judge(self, reasons, lot="", zone="", lat="37.5790", lng="126.9140", no="2"):
        from naver_land.excluded_places import place_reason
        return place_reason(no, {"위도": lat, "경도": lng}, lot, zone, self.places(reasons))

    def test_same_lot_any_reason(self):
        self.assertIn("같은 건물", self.judge(["가격"], lot="북가좌동 74-169", lat="37.60", lng="127.0"))

    def test_hidden_lot_within_20m_is_same_building(self):
        self.assertIn("같은 건물", self.judge(["가격"], lat="37.57910"))  # 약 11m

    def test_price_reason_does_not_spread_to_neighbor(self):
        self.assertEqual(self.judge(["가격"], lot="북가좌동 75-1", lat="37.5800"), "")  # 약 110m

    def test_hill_reason_spreads_150m(self):
        self.assertIn("옆", self.judge(["언덕·경사"], lot="북가좌동 75-1", lat="37.5800"))
        self.assertEqual(self.judge(["언덕·경사"], lot="북가좌동 75-1", lat="37.5810"), "")  # 약 220m

    def test_zone_reason_spreads_to_same_zone(self):
        self.assertIn("같은 구역", self.judge(["구역·단계"], lot="북가좌동 80-1", zone="북가좌 구역", lat="37.59"))
        self.assertEqual(self.judge(["언덕·경사"], lot="북가좌동 80-1", zone="북가좌 구역", lat="37.59"), "")

    def test_generic_or_far_zone_name_is_not_same_zone(self):
        # 2026-12-03: 아현1(정비구역(국토부)) 제외가 구리 수택 등 39건을 잘못 뺐다
        from naver_land.excluded_places import dropped_places, place_reason
        rows = {"1": {"위도": "37.5790", "경도": "126.9140"}}
        generic = dropped_places([{"id": "v:1", "reasons": ["구역·단계"]}], rows, {"1": {"지번": "아현동 1-1"}}, {"1": "정비구역(국토부)"})
        self.assertEqual(place_reason("2", {"위도": "37.5900", "경도": "126.9140"}, "수택동 1-1", "정비구역(국토부)", generic), "")
        self.assertEqual(self.judge(["구역·단계"], lot="북가좌동 80-1", zone="북가좌 구역", lat="37.61"), "")  # 약 3.4km

    def test_itself_and_auction_ignored(self):
        from naver_land.excluded_places import dropped_places
        self.assertEqual(self.judge(["가격"], lot="북가좌동 74-169", no="1"), "")
        self.assertEqual(dropped_places([{"id": "a:2025-1#1", "reasons": ["구역·단계"]}], {}, {}, {}), [])


class TenantDropTest(unittest.TestCase):
    """2026-12-03 알파: 세입자 있는 매물은 만기와 상관없이 추천에서 뺀다."""

    def card(self, tenant):
        return {"구역제외": "", "detail": {"주용도": "공동주택"}, "row": {"접근판정": "통과", "해당층": "3", "층": "3/4"},
                "돈": {"최근연식": False, "남는현금": 1000}, "가격": 40000, "매수제한": "가능",
                "입주": {"입주판정": "일정 안", "세입자": tenant}}

    def test_tenant_dropped_others_kept(self):
        from naver_land.recommend import drop_reason
        self.assertEqual(drop_reason(self.card("있음"), RULES), "세입자 있음")
        self.assertEqual(drop_reason(self.card("없음(추정)"), RULES), "")
        self.assertEqual(drop_reason(self.card("모름"), RULES), "")


class TenantSoonTest(unittest.TestCase):
    """2026-12-03 알파: 세입자가 있어도 4개월 안(2027-04까지) 입주 가능하면 살린다."""

    def card(self, when):
        return {"구역제외": "", "detail": {"주용도": "공동주택"}, "row": {"접근판정": "통과", "해당층": "3", "층": "3/4"},
                "돈": {"최근연식": False, "남는현금": 1000}, "가격": 40000, "매수제한": "가능", "기준일": "2026-12-03",
                "입주": {"입주판정": "일정 안", "세입자": "있음", "입주가능": when}}

    def test_within_four_months_kept(self):
        from naver_land.recommend import drop_reason
        self.assertEqual(drop_reason(self.card("2027-03"), RULES), "")
        self.assertEqual(drop_reason(self.card("2027-04"), RULES), "")
        self.assertEqual(drop_reason(self.card("2027-05"), RULES), "세입자 있음")
        self.assertEqual(drop_reason(self.card("만기 모름"), RULES), "세입자 있음")


class DecidedZoneTest(unittest.TestCase):
    """2026-12-04: 새 추천은 알파가 이미 검토·보류한 구역을 건너뛴다(같은 건물 광고 포함)."""

    def test_same_zone_or_building_skipped(self):
        from naver_land.excluded_places import DroppedPlace
        from naver_land.recommend import decided_zone
        place = DroppedPlace("1", "", "중동 112", 37.5680, 126.9116, frozenset())
        self.assertTrue(decided_zone("2", {"위도": "37.5690", "경도": "126.9116"}, "중동 112", [place]))  # 같은 구역 약 110m
        self.assertTrue(decided_zone("3", {"위도": "37.56805", "경도": "126.9116"}, "", [place]))  # 같은 건물 약 6m
        self.assertFalse(decided_zone("4", {"위도": "37.5900", "경도": "126.9116"}, "성산동 160-4", [place]))
        generic = DroppedPlace("1", "", "정비구역(국토부)", 37.60, 127.15, frozenset())
        self.assertFalse(decided_zone("5", {"위도": "37.6005", "경도": "127.159"}, "정비구역(국토부)", [generic]))  # 공통 이름은 같은 구역 아님


class FeedbackCriteria1210Test(unittest.TestCase):
    """2026-12-10 알파 '적용해': ① 매도인 잔류 조건 제외 ② 역보다 20m+ 언덕 −2·경고 ③ 추진준비·사전검토 −1·경고."""

    def test_seller_stays_condition_vs_option(self):
        from naver_land.recommend_rules import seller_stays
        condition = ["- 매도인이 임차인으로 계속 거주하는 조건 - 토지거래허가 구역",  # 2666077079
                     "(매도인 잔금과 동시 4억전세로 거주의사 있음/장기간 거주의사 있음)",  # 2663957588
                     "매도인이 매도 후 전세로 거주하도자 합니다."]
        option = ["주인이 매매후 전세로도 거주가능 (갭투가능)",
                  "현 집주인 2년까지 전세35000만원으로 거주할수 있는 갭투자 매물입니다",
                  "매도인 전세 2억원/또는 월세거주가능"]
        for text in condition:
            self.assertEqual(seller_stays({"설명": text}), "조건", text)
        for text in option:
            self.assertEqual(seller_stays({"설명": text}), "선택", text)
        for text in ["집주인 거주 중으로 입주 협의", "현주인 전세로도 가능합니다", ""]:
            self.assertEqual(seller_stays({"설명": text}), "", text)
        self.assertEqual(seller_stays(None), "")

    def test_seller_condition_is_dropped(self):
        from naver_land.recommend import drop_reason
        card = {"row": {"해당층": "3"}, "detail": {}, "가격": 1, "돈": {"최근연식": False, "남는현금": 1},
                "매수제한": "가능", "입주": {"입주판정": "일정 안", "세입자": "없음(추정)"}, "매도인잔류": "조건"}
        rules = {"매수가상한만원": {"구축": 10, "최근연식": 10}}
        self.assertEqual(drop_reason(card, rules), "매도인이 세입자로 남는 조건")
        self.assertEqual(drop_reason({**card, "매도인잔류": "선택"}, rules), "")
        self.assertEqual(drop_reason(card, {**rules, "매도인잔류제외": False}), "")

    def test_hill_penalty_and_caution(self):
        from naver_land.recommend_rules import hill_caution
        extra = {"매수제한": "", "연식": None, "최근연식기준": 2010, "로드뷰등급": "", "로드뷰평": "",
                 "입주": {"입주판정": "일정 안"}, "돈": {"남는현금": 0}, "피드백": ""}
        def climb_points(climb: str) -> int:
            return sum(p for p, text in score_items({"역보다높이m": climb}, {}, extra) if "높음" in text or "평지" in text)
        self.assertEqual(climb_points("28"), -2)
        self.assertEqual(climb_points("20"), -2)
        self.assertEqual(climb_points("19"), 0)
        self.assertEqual(climb_points("5"), 1)
        self.assertEqual(hill_caution("21"), ["언덕 — 역보다 21m 높아. 로드뷰로 골목 경사·계단부터 확인"])
        self.assertEqual(hill_caution("19.9"), [])
        self.assertEqual(hill_caution(""), [])

    def test_very_early_penalty_and_caution(self):
        from naver_land.recommend_rules import PREP_CAUTION, PRE_REVIEW_CAUTION
        extra = {"매수제한": "", "연식": None, "최근연식기준": 2010, "로드뷰등급": "", "로드뷰평": "",
                 "입주": {"입주판정": "일정 안"}, "돈": {"남는현금": 0}, "피드백": ""}
        def early_points(stage: str) -> int:
            items = score_items({}, {}, {**extra, "구역": {"이름": "갈현동 434", "유형": "재개발", "단계": stage}})
            return sum(p for p, text in items if "추진준비" in text)
        self.assertEqual(early_points("추진준비"), -1)
        self.assertEqual(early_points("사전검토"), -1)
        self.assertEqual(early_points("후보지 선정"), 0)
        self.assertIn(PREP_CAUTION, cautions("갈현동 434", "재개발", "추진 준비"))
        both = cautions("중동 112", "장기전세주택", "사전검토")
        self.assertIn(PRE_REVIEW_CAUTION, both)
        self.assertNotIn(PREP_CAUTION, both)  # 사전검토는 원래 경고 하나만

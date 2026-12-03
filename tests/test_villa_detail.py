"""매물 상세 분석 테스트 — 2026-12-01 실제 상세 응답 2건의 모양을 줄여서 쓴다(중개사·전화번호 제거)."""
import unittest
from datetime import date

from naver_land.villa_detail import needs_fetch, pick_targets
from naver_land.villa_detail_parse import (
    STATUS_CHECK, STATUS_DROP, STATUS_PASS, jibun_from_pnu, mask_phone, move_in_year, summarize_detail,
)

# 봉천동 1533-25 — 1986년 벽돌, 2층 중 1층, 엘베 0, '오르막' 언급
OLD_BRICK = {
    "articleDetail": {"pnu": "1162010100115330025", "exposureAddress": "서울시 관악구 봉천동 1533-25",
                      "walkingTimeToNearSubway": 7, "roomCount": "3", "bathroomCount": "1", "moveInTypeName": "즉시입주",
                      "moveInPossibleYmd": "NOW", "parkingPossibleYN": "N", "lawUsage": "공동주택",
                      "articleFeatureDescription": "지분많은 빌라 쓰리룸 매매",
                      "detailDescription": "-봉천역 도보6분정도 오르막\n-주차안되고 내부 수리는 안되어있어요"},
    "articleFacility": {"buildingUseAprvYmd": "19860901"},
    "articleFloor": {"totalFloorCount": "2", "correspondingFloorCount": "1"},
    "articleSpace": {"groundShareSpace": "33.5"},
    "articleBuildingRegister": {"useAprDay": "1986.09", "strctCdNm": "벽돌구조", "mainPurpsCdNm": "공동주택", "hhldCnt": 3,
                                "grndFlrCnt": 2, "totalElvtCnt": 0, "totalParkingCnt": 0},
}
# 지번 비공개, 설명에 '위반건축물표기로 대출은 제한' — 생애최초 대출 불가
VIOLATION = {
    "articleDetail": {"pnu": None, "exposureAddress": "서울시 관악구 봉천동", "moveInTypeName": "즉시입주",
                      "moveInPossibleYmd": "NOW", "articleFeatureDescription": "방3화2 넓은거실 남향 수리 깔끔 대출제한 입주협의",
                      "detailDescription": "* 위반건축물표기로  대출은 제한됩니다\n▶문의 010-1234-5678"},
    "articleFloor": {"totalFloorCount": "4", "correspondingFloorCount": "4"},
    "articleBuildingRegister": {},
}


class ParseTest(unittest.TestCase):
    def test_jibun_from_pnu(self):
        self.assertEqual(jibun_from_pnu("1162010100115330025", "봉천동"), "봉천동 1533-25")
        self.assertEqual(jibun_from_pnu("1162010100215330000", "봉천동"), "봉천동 산 1533")
        self.assertEqual(jibun_from_pnu("", "봉천동"), "")
        self.assertEqual(jibun_from_pnu("123", "봉천동"), "")

    def test_mask_phone(self):
        self.assertEqual(mask_phone("문의 010-1234-5678 주세요"), "문의 (전화번호 생략) 주세요")
        self.assertEqual(mask_phone("02 123 4567"), "(전화번호 생략)")

    def test_move_in_year(self):
        self.assertIsNone(move_in_year("즉시입주", "NOW"))
        self.assertEqual(move_in_year("2028년 03월 중순", ""), 2028)
        self.assertEqual(move_in_year("", "20270815"), 2027)

    def test_old_brick_is_check_with_hill(self):
        summary = summarize_detail(OLD_BRICK, "봉천동", 1)
        self.assertEqual(summary["상세판정"], STATUS_CHECK)
        self.assertEqual(summary["지번"], "봉천동 1533-25")
        self.assertEqual(summary["사용승인연도"], 1986)
        self.assertEqual(summary["엘리베이터"], 0)
        self.assertTrue(any("오르막" in c for c in summary["확인할것"]))
        self.assertEqual(summary["대지지분㎡"], 33.5)

    def test_violation_building_is_drop_and_phone_masked(self):
        summary = summarize_detail(VIOLATION, "봉천동", 4)
        self.assertEqual(summary["상세판정"], STATUS_DROP)
        self.assertTrue(any("대출" in d for d in summary["탈락사유"]))
        self.assertNotIn("010-1234-5678", summary["설명"])
        self.assertEqual(summary["지번"], "")

    def test_tenant_until_2028_is_drop(self):
        detail = {"articleDetail": {"moveInTypeName": "2028년 03월 중순", "detailDescription": "세입자 있음"},
                  "articleBuildingRegister": {"useAprDay": "2015.01", "totalElvtCnt": 1}}
        summary = summarize_detail(detail, "신길동", 3)
        self.assertEqual(summary["상세판정"], STATUS_DROP)

    def test_no_elevator_high_floor_is_check(self):
        detail = {"articleDetail": {"moveInTypeName": "즉시입주"}, "articleBuildingRegister": {"useAprDay": "2015.01", "totalElvtCnt": 0}}
        self.assertTrue(any("엘리베이터 없음" in c for c in summarize_detail(detail, "신길동", 4)["확인할것"]))

    def test_clean_listing_passes(self):
        detail = {"articleDetail": {"moveInTypeName": "즉시입주", "detailDescription": "올수리 남향"},
                  "articleBuildingRegister": {"useAprDay": "2018.05", "totalElvtCnt": 1, "mainPurpsCdNm": "공동주택"}}
        self.assertEqual(summarize_detail(detail, "신길동", 3)["상세판정"], STATUS_PASS)

    def test_neighborhood_facility_purpose_is_drop(self):
        detail = {"articleDetail": {"moveInTypeName": "즉시입주"},
                  "articleBuildingRegister": {"useAprDay": "2018.05", "mainPurpsCdNm": "제2종근린생활시설"}}
        self.assertEqual(summarize_detail(detail, "신길동", 3)["상세판정"], STATUS_DROP)


class RealtorTest(unittest.TestCase):
    def test_only_exposed_phones(self):
        detail = {"articleDetail": {}, "articleRealtor": {
            "realtorName": "OO공인중개사사무소", "representativeName": "홍길동", "address": "서울시 관악구 봉천동",
            "representativeTelNo": "02-000-0000", "cellPhoneNo": "010-0000-0000",
            "isRepresentativeTelExposure": True, "isCellPhoneExposure": False, "establishRegistrationNo": "11620-2020-00001"}}
        summary = summarize_detail(detail, "봉천동", 2)
        self.assertEqual(summary["중개사"], "OO공인중개사사무소")
        self.assertEqual(summary["중개사전화"], "02-000-0000")  # 노출 안 한 휴대폰은 뺀다

    def test_old_raw_without_realtor_is_refetched(self):
        row = {"매물번호": "1", "가격(만원)": "40000"}
        self.assertTrue(needs_fetch(row, {"가격": "40000", "받은날": "2026-12-05", "원본": {"articleDetail": {}}}, date(2026, 12, 10)))


class FalsePositiveTest(unittest.TestCase):
    """2026-12-01 첫 50건에서 나온 오탐."""

    def base(self, text):
        return {"articleDetail": {"moveInTypeName": "즉시입주", "detailDescription": text},
                "articleBuildingRegister": {"useAprDay": "2015.01", "totalElvtCnt": 1}}

    def test_negated_violation_is_not_drop(self):
        self.assertNotEqual(summarize_detail(self.base("위반건축물 아님, 대출 가능"), "신길동", 2)["상세판정"], STATUS_DROP)
        self.assertNotEqual(summarize_detail(self.base("근생 아닙니다 주택입니다"), "신길동", 2)["상세판정"], STATUS_DROP)

    def test_loan_boilerplate_is_not_drop(self):
        for text in ("✔️ 대출불가시 계약금 반환 특약 협의", "주택담보대출 불가능을 가능하게 만들다", "대출 불가 시 계약금 전액 반환",
                     "위반건축물 : 비해당", "편의점·마트 등 근린생활시설 ✔ 주거지역", "(등기부,위반건축물,임대인 국세 납입증명서)"):
            with self.subTest(text=text):
                self.assertNotEqual(summarize_detail(self.base(text), "신길동", 2)["상세판정"], STATUS_DROP)

    def test_loan_block_real_cases_are_drop(self):
        for text in ("위반건축물여부 : 해당 사용승인일 :19990408", "위반건축물표기로 대출은 제한됩니다", "대출안됨.협동주택임",
                     "근생인데 주택으로사용", "전용20P 근생빌라", "용도은 근린생활이나 주거로 사용"):
            with self.subTest(text=text):
                self.assertEqual(summarize_detail(self.base(text), "신길동", 2)["상세판정"], STATUS_DROP)

    def test_tenant_with_2027_expiry_is_check(self):
        for text in ("▶세입자 거주 중(27년8월 만료)", "현재 임대중이며, 27년 5월 만기입니다.", "세안고 또는 세만기입주조건"):
            with self.subTest(text=text):
                self.assertEqual(summarize_detail(self.base(text), "신길동", 2)["상세판정"], STATUS_CHECK)

    def test_tenant_until_2028_or_unknown_is_drop(self):
        for text in ("2억2500/36만원 임대 중 - 2028.10.23 만기", "전세끼고 (보증금2억9500/만기2028년11월)", "전세 안고 매매가능"):
            with self.subTest(text=text):
                self.assertEqual(summarize_detail(self.base(text), "신길동", 2)["상세판정"], STATUS_DROP)

    def test_gap_boilerplate_is_check_not_drop(self):
        summary = summarize_detail(self.base("매매·전세·갭투자 상담 환영합니다"), "신길동", 2)
        self.assertEqual(summary["상세판정"], STATUS_CHECK)

    def test_tenant_living_is_drop(self):
        self.assertEqual(summarize_detail(self.base("세입자 거주중이며, 세안고 매매 진행합니다"), "봉천동", 2)["상세판정"], STATUS_DROP)

    def test_immediate_move_in_is_not_check(self):
        detail = self.base("올수리")
        detail["articleDetail"]["moveInPossibleYmd"] = "20270105"
        self.assertEqual(summarize_detail(detail, "신길동", 2)["상세판정"], STATUS_PASS)

    def test_rescore_from_slim_raw(self):
        from naver_land.villa_detail import rescore
        from naver_land.villa_detail_parse import slim_raw
        details = {"1": {"동": "봉천동", "해당층": 1, "상세판정": "통과", "원본": slim_raw(OLD_BRICK)}}
        self.assertEqual(rescore(details), {STATUS_CHECK: 1})
        self.assertEqual(details["1"]["지번"], "봉천동 1533-25")


class TargetTest(unittest.TestCase):
    def test_needs_fetch(self):
        today = date(2026, 12, 10)
        row = {"매물번호": "1", "가격(만원)": "40000"}
        self.assertTrue(needs_fetch(row, None, today))
        self.assertFalse(needs_fetch(row, {"가격": "40000", "받은날": "2026-12-05", "원본": {"articleRealtor": {}}}, today))
        self.assertTrue(needs_fetch(row, {"가격": "40000", "받은날": "2026-12-05"}, today))  # 원본 없음
        self.assertTrue(needs_fetch(row, {"가격": "39000", "받은날": "2026-12-09", "원본": {"articleRealtor": {}}}, today))  # 가격 바뀜
        self.assertTrue(needs_fetch(row, {"가격": "40000", "받은날": "2026-11-20", "원본": {"articleRealtor": {}}}, today))  # 14일 지남

    def test_pick_order_new_first_then_early_inside(self):
        rows = [
            {"매물번호": "a", "가격(만원)": "1", "단계구분": "후기", "구역판정": "안"},
            {"매물번호": "b", "가격(만원)": "1", "단계구분": "초기", "구역판정": "안"},
            {"매물번호": "c", "가격(만원)": "1", "단계구분": "후기", "구역판정": "안", "신규": "Y"},
            {"매물번호": "d", "가격(만원)": "1", "단계구분": "초기", "구역판정": "초기구역 같은 동"},
        ]
        picked = pick_targets(rows, {}, date(2026, 12, 10), limit=3)
        self.assertEqual([r["매물번호"] for r in picked], ["c", "b", "d"])

    def test_watched_listing_first_even_if_old(self):
        # 2026-12-03: 중개사 정보 없이 받은 옛 상세가 새 매물에 밀려 임장 후보의 문자·연락처 칸이 비었다
        rows = [{"매물번호": "new", "가격(만원)": "1", "신규": "Y", "구역판정": "안"},
                {"매물번호": "old", "가격(만원)": "1", "구역판정": "경계"}]
        details = {"old": {"가격": "1", "받은날": "2026-12-01", "원본": {"articleDetail": {}}}}
        picked = pick_targets(rows, details, date(2026, 12, 3), limit=1, watched={"old"})
        self.assertEqual([r["매물번호"] for r in picked], ["old"])


class MaskPhoneParenTest(unittest.TestCase):
    def test_paren_and_space(self):
        # 2026-12-03 상세 창에 '031) 422-0083' 이 그대로 보였다
        self.assertNotIn("422-0083", mask_phone("대표 ☏ 031) 422-0083 ☎"))
        self.assertNotIn("1234", mask_phone("010-5678-1234"))


if __name__ == "__main__":
    unittest.main()

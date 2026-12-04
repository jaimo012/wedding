"""경매 문서 분석 테스트 — 2026-12-01 실제 법원 화면 글자 모양(이름은 가림)."""
import unittest

from auction.court_docs import split_case_no
from auction.doc_analysis import analyze, parse_case, parse_survey

CASE_TEXT = """사건기본내역
청구금액
\t136,255,747원\t
물건상태
\t매각준비 -> 매각공고 -> 매각 -> 매각허가결정 -> 대금미납

기일정보
\t2027.01.06\t
최근입찰결과
\t2026.09.08 매각( 237,100,000원 )
당사자내역
당사자구분\t당사자명\t당사자구분\t당사자명
채권자\t주OOO OOOO\t채무자\t이OO
소유자\t최OO\t임차인\t곽OO
근저당권자\t조OO\t압류권자\t국OOOO
"""
SURVEY_TENANT = """부동산의 점유관계
점유관계
\t임차인(별지)점유

기타
\t
1) 현지 방문하였으나 폐문부재로 아무도 만나지 못함.
임대차관계 조사서
1
\t
점유인
\t곽OO\t
당사자구분
\t임차인

용도
\t기타 - 미상

보증(전세)금
\t미상\t
차임
\t미상

전입일자
\t2018.02.22.\t
확정일자
\t미상
"""
SURVEY_OWNER = """부동산의 점유관계
점유관계
\t채무자(소유자)점유

기타
\t
1) 채무자(소유자)를 만나 점유관계 조사함.
"""


class AuctionDocTest(unittest.TestCase):
    def test_split_case_no(self):
        self.assertEqual(split_case_no("2025-2620"), ("2025", "2620"))
        self.assertEqual(split_case_no("2025타경2620"), ("2025", "2620"))

    def test_parse_case(self):
        case = parse_case(CASE_TEXT)
        self.assertTrue(case["대금미납"])
        self.assertEqual(case["기일"], "2027-01-06")
        self.assertEqual(case["당사자"].get("임차인"), 1)

    def test_parse_survey_tenant(self):
        survey = parse_survey(SURVEY_TENANT)
        self.assertTrue(survey["폐문부재"])
        self.assertEqual(survey["임차인"][0]["전입일"], "2018-02-22")
        self.assertEqual(survey["임차인"][0]["보증금"], "미상")

    def test_tenant_without_spec_is_check(self):
        result = analyze({"사건화면": CASE_TEXT, "현황조사서": SURVEY_TENANT, "명세서상태": "미공개"})
        self.assertEqual(result["status"], "확인")
        self.assertTrue(any("선순위면 제외" in c for c in result["checks"]))
        self.assertTrue(any("재매각" in c for c in result["checks"]))
        self.assertNotIn("곽", str(result))  # 공개용 결과에 이름이 없다

    def test_senior_tenant_unknown_deposit_is_drop(self):
        spec = "최선순위 설정\n2019.05.10. 근저당권\n"
        result = analyze({"사건화면": CASE_TEXT, "현황조사서": SURVEY_TENANT, "명세서상태": "열람", "매각물건명세서": spec})
        self.assertEqual(result["status"], "탈락")

    def test_junior_tenant_is_good(self):
        spec = "최선순위 설정\n2015.03.02. 근저당권\n"
        result = analyze({"사건화면": CASE_TEXT.replace("대금미납", "매각공고"), "현황조사서": SURVEY_TENANT,
                          "명세서상태": "열람", "매각물건명세서": spec})
        self.assertTrue(any("대항력 없음" in g for g in result["goods"]))

    def test_owner_occupied_passes(self):
        result = analyze({"사건화면": CASE_TEXT.replace("대금미납", "매각공고").replace("임차인\t곽OO", ""),
                          "현황조사서": SURVEY_OWNER, "명세서상태": "미공개"})
        self.assertEqual(result["status"], "통과")
        self.assertTrue(result["goods"])

    def test_real_spec_viewer_text_with_hug_waiver(self):
        # 2026-12-01 서울서부 2024타경65156 명세서 뷰어 글자 모양(이름 가림)
        spec = ("매각물건명세서 /  / 부동산 및 감정평가액 최선순위 /  / 별지 기재와 같음 2021.7.29.근저당권설정 배당요구종기 2025. 3. 10.\n"
                "분 임차권 2021.4.15 280,000,000 2021.4.15 2021.3.24\n"
                "등기된 부동산에 관한 권리 또는 가처분으로 매각으로 그 효력이 소멸되지 아니하는 것\n"
                "매각에 따라 설정된 것으로 보는 지상권의 개요\n비고란\n"
                "신청채권자는 배당금으로 보증금 전액을 변제받지 못하더라도 매수인에 대하여 잔존 임대차보증금반환청구권을 포기하며 "
                "임차권등기 말소에 동의한다는 확약서를 제출함")
        survey = SURVEY_TENANT.replace("2018.02.22.", "2021.04.15.")
        result = analyze({"사건화면": CASE_TEXT.replace("대금미납", "매각공고"), "현황조사서": survey,
                          "명세서상태": "열람", "매각물건명세서": spec})
        self.assertEqual(result["seniorDate"], "2021-07-29")
        self.assertEqual(result["status"], "확인")  # 선순위지만 포기 확약 → 탈락이 아니라 원문 확인
        self.assertTrue(any("확약서" in c for c in result["checks"]))

    def test_assumed_lease_starting_with_maesuin_is_drop(self):
        # 2026-12-01 연희동 2025타경51373: 칸이 '매수인에게…'로 시작해 놓쳤던 모양
        spec = ("최선순위 설정일자보다 대항요건을 먼저 갖춘 주택상가건물 임차인의 임차보증금은 매수인에게 인수되는 경우가 발생 할\n"
                "등기된 부동산에 관한 권리 또는 가처분으로 매각으로 그 효력이 소멸되지 아니하는 것\n\n"
                "매수인에게 대항할 수 있는 을구 순위 3번 임차권등기(2021. 8. 17. 등기) 있음(임대차보증금 375,000,000원). "
                "배당에서 보증금이 전액 변제되지 아니하면 잔액을 매수인이 인수함\n\n매각에 따라 설정된 것으로 보는 지상권의 개요\n비고란\n")
        result = analyze({"사건화면": CASE_TEXT.replace("대금미납", "매각공고"), "현황조사서": SURVEY_OWNER,
                          "명세서상태": "열람", "매각물건명세서": spec})
        self.assertEqual(result["status"], "탈락")
        self.assertTrue(any("떠안는" in d for d in result["drops"]))

    def test_empty_assumed_field_is_not_drop(self):
        spec = ("최선순위\n별지 기재와 같음 2015. 3. 2. 근저당권\n그 효력이 소멸되지 아니하는 것\n\n"
                "매각에 따라 설정된 것으로 보는 지상권의 개요\n비고란\n")
        result = analyze({"사건화면": CASE_TEXT.replace("대금미납", "매각공고"), "현황조사서": SURVEY_OWNER,
                          "명세서상태": "열람", "매각물건명세서": spec})
        self.assertNotEqual(result["status"], "탈락")
        self.assertEqual(result["seniorDate"], "2015-03-02")

    def test_missing_survey_is_check(self):
        result = analyze({"사건화면": CASE_TEXT.replace("대금미납", "매각공고"), "현황조사서": "", "명세서상태": "미공개"})
        self.assertEqual(result["status"], "확인")

    def test_spec_special_rights_drop(self):
        spec = "최선순위 설정\n2015.03.02. 근저당권\n비고란\n유치권 신고 있음(공사대금)\n"
        result = analyze({"사건화면": CASE_TEXT, "현황조사서": SURVEY_OWNER, "명세서상태": "열람", "매각물건명세서": spec})
        self.assertEqual(result["status"], "탈락")



MULTI_LOT_SURVEY = """현황조사서
1. 부동산의 점유관계
소재지,점유관계,기타 을(를) 나타낸 표
소재지
\t1. 경기도 구리시 수택동 684-18 에이동 2층201호

점유관계
\t임차인(별지)점유

소재지,점유관계,기타 을(를) 나타낸 표
소재지
\t2. 경기도 구리시 수택동 684-18 에이동 4층401호

점유관계
\t임차인(별지)점유

기타
\t
페문부재로 현장에서 아무도 만나지 못하여

소재지,점유관계,기타 을(를) 나타낸 표
소재지
\t3. 경기도 구리시 수택동 684-18 에이동 5층501호

점유관계
\t미상

기타
\t
교회로 쓰고 있다고 함

2. 부동산의 현황
목록 3은 교회로 이용 중

임대차관계 조사서
[소재지] 1. 경기도 구리시 수택동 684-18 에이동 2층201호

1
\t
점유인
\tOOO\t
당사자구분
\t임차인

전입일자
\t2025.10.21.\t
[소재지] 2. 경기도 구리시 수택동 684-18 에이동 4층401호

1
\t
점유인
\tOOO\t
당사자구분
\t임차인

보증(전세)금
\t\t
전입일자
\t2023.04.27.\t
2. 기타
목록 1의 임차인은 월세
"""
MULTI_LOT_SPEC = "부동산 및 감정평가액 최선순위\n별지 기재와 같음 2023.6.26. 근저당권\n조사된 임차내역없음\n비고란\n"


class MultiLotSurveyTest(unittest.TestCase):
    """한 사건에 호실이 여럿이면 이 물건 호실의 점유·임차인만 본다(2026-12-04 2026타경20002 물건3 오판)."""

    def test_other_unit_tenant_not_attached(self):
        doc = {"사건화면": "", "현황조사서": MULTI_LOT_SURVEY, "명세서상태": "열람", "매각물건명세서": MULTI_LOT_SPEC,
               "주소": "경기도 구리시 수택동 684-18 에이동 5층501호"}
        result = analyze(doc)
        self.assertEqual(result["tenants"], [])
        self.assertEqual(result["occupancy"], "미상")
        self.assertFalse(result["drops"])

    def test_own_unit_senior_tenant_still_dropped(self):
        doc = {"사건화면": "", "현황조사서": MULTI_LOT_SURVEY, "명세서상태": "열람", "매각물건명세서": MULTI_LOT_SPEC,
               "주소": "경기도 구리시 수택동 684-18 에이동 4층401호"}
        result = analyze(doc)
        self.assertEqual([t["전입일"] for t in result["tenants"]], ["2023-04-27"])
        self.assertTrue(result["drops"])

    def test_unknown_address_keeps_everything(self):
        doc = {"사건화면": "", "현황조사서": MULTI_LOT_SURVEY, "명세서상태": "열람", "매각물건명세서": MULTI_LOT_SPEC, "주소": ""}
        self.assertEqual(len(analyze(doc)["tenants"]), 2)

if __name__ == "__main__":
    unittest.main()

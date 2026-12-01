"""브이월드 토지이용계획 신호·순번 테스트(네트워크 없이)."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from naver_land.landuse import LandUseClient, pnu_of, signals, weak_signals
from naver_land.villa_jaegebal import pick_targets
from naver_land.zone_judge import NON_VERDICT_CODES

PNU = "1162010200106100056"


class LandUseTest(unittest.TestCase):
    def test_signals_ignore_touch_and_tdc(self):
        entries = [["UQQ600", "토지거래계약에관한허가구역", "포함"], ["UDX100", "건축허가·착공제한지역", "포함"],
                   ["UDT100", "정비구역", "접함"], ["UDA100", "재정비촉진지구", "포함"], ["UDX100", "건축허가·착공제한지역", "포함"]]
        self.assertEqual(signals(entries), ["건축허가·착공제한지역"])
        self.assertEqual(weak_signals(entries), ["재정비촉진지구"])
        self.assertEqual(signals(None), [])

    def test_pnu_of(self):
        self.assertEqual(pnu_of({"원본": {"articleDetail": {"pnu": PNU}}}), PNU)
        self.assertEqual(pnu_of({"원본": {"articleDetail": {"pnu": None}}}), "")
        self.assertEqual(pnu_of(None), "")

    def test_cache_fresh_without_key(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "c.json"
            path.write_text('{"%s": {"확인일": "2026-11-20", "지정": [["UDT100", "정비구역", "포함"]]}}' % PNU, encoding="utf-8")
            client = LandUseClient(key="", cache_path=path, today=date(2026, 12, 1))
            self.assertTrue(client.is_fresh(PNU))
            self.assertEqual(signals(client.fetch(PNU)), ["정비구역"])
            self.assertFalse(LandUseClient(key="", cache_path=path, today=date(2027, 1, 30)).is_fresh(PNU))

    def test_landuse_signal_goes_first(self):
        rows = [{"매물번호": "kw", "구역판정": "경계", "지역": "서울시 성북구", "경계거리m": "10"},
                {"매물번호": "sig", "구역판정": "초기구역 같은 동", "지역": "서울시 성북구", "경계거리m": ""}]
        details = {"kw": {"지번": "가동 1", "상세판정": "통과", "설명": "재개발 기대"},
                   "sig": {"지번": "가동 2", "상세판정": "확인", "원본": {"articleDetail": {"pnu": PNU}}}}
        landuse = {PNU: {"확인일": "2026-12-01", "지정": [["UDX100", "건축허가·착공제한지역", "포함"]]}}
        picked = pick_targets(rows, details, {}, date(2026, 12, 1), 10, set(), landuse)
        self.assertEqual([no for no, _ in picked], ["sig", "kw"])

    def test_managed_type_not_verdict(self):
        self.assertIn("BZ107", NON_VERDICT_CODES)  # 주거환경개선(관리형) — 길음동 1238 오판


if __name__ == "__main__":
    unittest.main()


class KakaoPnuTest(unittest.TestCase):
    def test_pnu_from_kakao_address(self):
        from naver_land.kakao import pnu_from_address

        self.assertEqual(pnu_from_address({"b_code": "1174010900", "mountain_yn": "N", "main_address_no": "29",
                                           "sub_address_no": "13"}), "1174010900100290013")
        self.assertEqual(pnu_from_address({"b_code": "1174010900", "mountain_yn": "Y", "main_address_no": "5",
                                           "sub_address_no": ""}), "1174010900200050000")
        self.assertEqual(pnu_from_address({"b_code": "", "main_address_no": "5"}), "")

    def test_auction_signal_goes_first_within_group(self):
        from auction.zone import lookup_order

        rows = [{"1차판정": "통과", "매각기일": "2026-12-03", "토지이용계획": "재개발 관련 지정 없음"},
                {"1차판정": "통과", "매각기일": "2026-12-20", "토지이용계획": "건축허가·착공제한지역"},
                {"1차판정": "권리확인", "매각기일": "2026-12-02", "토지이용계획": "정비구역"}]
        ordered = sorted(rows, key=lookup_order)
        self.assertEqual([r["매각기일"] for r in ordered], ["2026-12-20", "2026-12-03", "2026-12-02"])

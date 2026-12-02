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

    def test_landuse_signal_goes_last_because_already_alive(self):  # 2026-12-01 '하나라도 안이면 살림' 규칙
        rows = [{"매물번호": "kw", "구역판정": "경계", "지역": "서울시 성북구", "경계거리m": "10"},
                {"매물번호": "sig", "구역판정": "초기구역 같은 동", "지역": "서울시 성북구", "경계거리m": ""}]
        details = {"kw": {"지번": "가동 1", "상세판정": "통과", "설명": "재개발 기대"},
                   "sig": {"지번": "가동 2", "상세판정": "확인", "원본": {"articleDetail": {"pnu": PNU}}}}
        landuse = {PNU: {"확인일": "2026-12-01", "지정": [["UDX100", "건축허가·착공제한지역", "포함"]]}}
        picked = pick_targets(rows, details, {}, date(2026, 12, 1), 10, set(), landuse)
        self.assertEqual([no for no, _ in picked], ["kw", "sig"])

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

    def test_auction_alive_by_landuse_goes_last_within_group(self):  # 2026-12-01 하나라도 안이면 살림
        from auction.zone import lookup_order

        rows = [{"1차판정": "통과", "매각기일": "2026-12-03", "토지이용계획": "재개발 관련 지정 없음"},
                {"1차판정": "통과", "매각기일": "2026-12-20", "토지이용계획": "건축허가·착공제한지역"},
                {"1차판정": "권리확인", "매각기일": "2026-12-02", "토지이용계획": "정비구역"}]
        ordered = sorted(rows, key=lookup_order)
        self.assertEqual([r["매각기일"] for r in ordered], ["2026-12-03", "2026-12-20", "2026-12-02"])


class EarlyListTest(unittest.TestCase):
    def test_near_and_address_formats(self):
        from naver_land.early_list import EarlyList, site_address

        class FakeGeo:
            def geocode(self, address):
                return {"lat": 37.5400, "lng": 127.0860} if "80-55" in address else None

        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "seoul_candidates.csv").write_text(
                "구분,선정일,자치구,동,대표지번,구역이름,면적㎡,출처URL,비고\n"
                "신통 재개발 후보지,2026-11-13,광진구,구의동,80-55,구의동 80-55 일대,,,\n"
                "신통 재개발 후보지,2026-11-13,광진구,구의동,,지번 모름,,,\n", encoding="utf-8-sig")
            early = EarlyList.load(FakeGeo(), Path(folder))
        self.assertEqual(len(early.sites), 1)
        self.assertIn("구의동 80-55 일대", early.signal(37.5409, 127.0860))  # 약 100m
        self.assertEqual(early.signal(37.5500, 127.0860), "")  # 약 1.1km
        label, name, address, when, stage = site_address({"시": "성남시", "구": "중원구", "동": "상대원동", "대표지번": "3309",
                                                          "구역이름": "상대원3", "유형": "재개발", "단계": "예정구역", "기준일": "2024-01-01"})
        self.assertEqual(address, "경기 성남시 중원구 상대원동 3309")
        self.assertEqual(label, "성남시 재개발")


class ZoneEvidenceTest(unittest.TestCase):
    """제한 고시만으로는 '구역 안'이 아니다(2026-12-02 알파)."""

    def test_restriction_only_is_not_evidence(self):
        from naver_land.landuse import zone_evidence
        self.assertEqual(zone_evidence(["개발행위허가제한지역"]), [])
        self.assertEqual(zone_evidence(["건축허가·착공제한지역", "정비구역"]), ["정비구역"])

    def test_villa_zone_waits(self):
        from funnel import villa_zone
        self.assertEqual(villa_zone("1", {"구역판정": "초기구역 같은 동"}, {}, ["개발행위허가제한지역"]), "재개발닷컴 확인")
        self.assertEqual(villa_zone("1", {"구역판정": "초기구역 같은 동"}, {}, ["정비구역"]), "안")
        self.assertEqual(villa_zone("1", {"구역판정": ""}, {"1": {"판정": "밖"}}, ["개발행위허가제한지역"]), "밖")

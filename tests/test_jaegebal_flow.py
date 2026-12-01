"""재개발닷컴 조회 줄이기(2026-12-01 알파 결정) — 하루 공용 한도, 경매 임차인 관문, 매매 순번."""
import tempfile
import unittest
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from auction.zone import tag_auction_rows
from auction.zone_gate import tenant_cleared
from naver_land.jaegebal_budget import DailyBudget
from naver_land.villa_jaegebal import pick_targets
from naver_land.villa_priority import attractiveness, keyword_hits


class BudgetTest(unittest.TestCase):
    def test_shared_cap_across_instances_and_day_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "budget.json"
            first = DailyBudget(path, cap=2, today=date(2026, 12, 1))
            self.assertTrue(first.take())
            second = DailyBudget(path, cap=2, today=date(2026, 12, 1))  # 다른 실행(낮 재시도)
            self.assertTrue(second.take())
            self.assertFalse(first.take())
            self.assertEqual(second.remaining(), 0)
            self.assertEqual(DailyBudget(path, cap=2, today=date(2026, 12, 2)).remaining(), 2)


class TenantGateTest(unittest.TestCase):
    def test_clean_item_goes_now(self):
        self.assertTrue(tenant_cleared({"1차판정": "통과"}, None))
        self.assertTrue(tenant_cleared({"1차판정": "보류"}, None))

    def test_tenant_item_waits_for_spec(self):
        row = {"1차판정": "권리확인"}
        self.assertFalse(tenant_cleared(row, None))
        self.assertFalse(tenant_cleared(row, {"specState": "미공개", "status": "확인", "checks": []}))
        self.assertFalse(tenant_cleared(row, {"specState": "열람", "status": "탈락", "checks": []}))
        self.assertFalse(tenant_cleared(row, {"specState": "열람", "status": "확인",
                                              "checks": ["선순위 임차인 있음(전입 2020-01-01) — 보증금 인수 여부·배당요구 확인"]}))
        self.assertTrue(tenant_cleared(row, {"specState": "열람", "status": "통과", "checks": []}))
        self.assertTrue(tenant_cleared(row, {"specState": "열람", "status": "확인",
                                             "checks": ["선순위 임차인(전입 2020-01-01)이지만 보증금 청구 포기·임차권 말소 동의 확약서 있음"]}))


class FakeMapper:
    def __init__(self, inside_keys):
        self.inside_keys = inside_keys

    def inside_fields(self, row):
        if row["사건키"] in self.inside_keys:
            return {"구역판정": "안", "구역명": "지도구역", "구역근거": "서울시 공식 지도(신통·모아타운 포함)"}
        return None

    def save(self):
        pass


class FakeLookup:
    def __init__(self):
        self.network_calls = []
        self.requests = 0
        self.blocked = False
        self.exhausted = False

    def search(self, address, network=True):
        if network:
            self.network_calls.append(address)
            return {"판정": "밖", "구역번호": "", "주소번호": "9", "구역이름": "", "지번": address}
        return {"판정": "모름", "구역번호": "", "주소번호": "", "구역이름": "", "지번": address, "오류": "조회 미룸"}

    def zone(self, zone_id, network=True):
        return {}


class AuctionFlowTest(unittest.TestCase):
    def test_map_first_then_clean_then_cleared_tenant(self):
        rows = [
            {"사건키": "map", "1차판정": "통과", "주소": "가동 1", "동": "가동", "매각기일": "2026-12-20"},
            {"사건키": "tenant-wait", "1차판정": "권리확인", "주소": "가동 2", "동": "가동", "매각기일": "2026-12-05"},
            {"사건키": "tenant-ok", "1차판정": "권리확인", "주소": "가동 3", "동": "가동", "매각기일": "2026-12-06"},
            {"사건키": "clean", "1차판정": "보류", "주소": "가동 4", "동": "가동", "매각기일": "2026-12-30"},
            {"사건키": "drop", "1차판정": "탈락", "주소": "가동 5", "동": "가동", "매각기일": "2026-12-01"},
            {"사건키": "mine-drop", "1차판정": "통과", "주소": "가동 6", "동": "가동", "매각기일": "2026-12-01"},
        ]
        analyses = {"tenant-ok": {"specState": "열람", "status": "통과", "checks": []},
                    "tenant-wait": {"specState": "미공개", "status": "확인", "checks": []}}
        lookup = FakeLookup()

        @contextmanager
        def factory():
            yield lookup

        tag_auction_rows(rows, map_zoner=FakeMapper({"map"}), analysis_of=analyses.get,
                         dropped={"a:mine-drop"}, lookup_factory=factory, access_judge=None)
        self.assertEqual(lookup.network_calls, ["가동 4", "가동 3"])  # 특수태그 없는 것 먼저, 임차인 확인된 것 다음
        by_key = {r["사건키"]: r for r in rows}
        self.assertEqual(by_key["map"]["구역판정"], "안")
        self.assertEqual(by_key["clean"]["구역근거"], "재개발닷컴 지번 확인")
        self.assertEqual(by_key["tenant-wait"]["구역판정"], "재개발닷컴 확인")
        self.assertIn("명세서 공개 대기", by_key["tenant-wait"]["구역단계"])
        self.assertNotIn("구역판정", by_key["drop"])
        self.assertNotIn("구역판정", by_key["mine-drop"])


class VillaOrderTest(unittest.TestCase):
    def test_keyword_first_then_attractiveness_and_map_inside_skipped(self):
        rows = [
            {"매물번호": "plain", "구역판정": "초기구역 같은 동", "지역": "서울시 은평구", "특징": "", "경계거리m": ""},
            {"매물번호": "near", "구역판정": "경계", "지역": "서울시 은평구", "특징": "", "경계거리m": "20"},
            {"매물번호": "kw", "구역판정": "재개발닷컴 확인", "지역": "경기도 성남시 중원구", "특징": "", "경계거리m": ""},
            {"매물번호": "gg-in", "구역판정": "안", "지역": "경기도 안양시 동안구", "특징": "", "경계거리m": ""},
        ]
        details = {
            "plain": {"지번": "가동 1", "상세판정": "통과"},
            "near": {"지번": "가동 2", "상세판정": "확인"},
            "kw": {"지번": "나동 3", "상세판정": "확인", "설명": "신통 후보지 인근, 재개발 기대"},
            "gg-in": {"지번": "다동 4", "상세판정": "통과"},
        }
        targets = pick_targets(rows, details, {}, date(2026, 12, 1), 10, set())
        self.assertEqual([no for no, _ in targets], ["kw", "near", "plain"])

    def test_scores(self):
        self.assertEqual(keyword_hits({"특징": "갭투자 상담 환영"}, {}), [])
        self.assertIn("모아타운", keyword_hits({}, {"설명": "모아 타운 추진 중"}))
        old_near = attractiveness({"구역판정": "경계", "경계거리m": "50"},
                                  {"사용승인연도": 1990, "대지지분㎡": 40, "역도보분": 7, "엘리베이터": 1, "상세판정": "통과"})
        self.assertEqual(old_near, 3 + 2 + 2 + 1 + 1 + 1 + 1)
        self.assertEqual(attractiveness({}, {"역도보분": 0, "엘리베이터": 0}), 0)


if __name__ == "__main__":
    unittest.main()


class LotRecheckTest(unittest.TestCase):
    def test_saved_result_expires_after_30_days(self):
        from datetime import timedelta

        from naver_land.jaegebal_lookup import LOT_RECHECK_DAYS, JaegebalLookup, _fresh

        today = date.today()
        self.assertTrue(_fresh(today.isoformat(), LOT_RECHECK_DAYS))
        self.assertFalse(_fresh((today - timedelta(days=31)).isoformat(), LOT_RECHECK_DAYS))
        self.assertFalse(_fresh("", LOT_RECHECK_DAYS))
        with tempfile.TemporaryDirectory() as folder:
            lookup = JaegebalLookup(None, cache_path=Path(folder) / "c.json")  # 접속 못 하는 조회기(한도 소진과 같음)
            old = {"판정": "밖", "구역번호": "", "주소번호": "1", "구역이름": "", "확인일": (today - timedelta(days=40)).isoformat()}
            lookup.cache["지번"]["대조동 220-26"] = old
            self.assertEqual(lookup.search("대조동 220-26")["판정"], "밖")  # 다시 못 보면 옛 결과를 쓴다
            self.assertEqual(lookup.search("대조동 220-26", network=False)["판정"], "밖")


class AuctionOrRuleTest(unittest.TestCase):
    def test_landuse_keeps_alive_when_jaegebal_says_out(self):
        from auction.zone import apply_public_data, lookup_order

        row = {"토지이용계획": "건축허가·착공제한지역 · 재정비촉진지구(존치구역일 수 있음)"}
        fields = apply_public_data({"구역판정": "밖", "구역명": "", "구역근거": "재개발닷컴 지번 확인"}, row)
        self.assertEqual(fields["구역판정"], "안")
        self.assertIn("재개발닷컴엔 없음", fields["구역근거"])
        self.assertEqual(fields["구역단계"], "건축허가·착공제한지역")
        weak_only = apply_public_data({"구역판정": "밖"}, {"토지이용계획": "재정비촉진지구(존치구역일 수 있음)"})
        self.assertEqual(weak_only["구역판정"], "밖")  # 약한 신호만으로는 살리지 않는다(길음동 1238)
        none = apply_public_data({"구역판정": "밖"}, {"토지이용계획": "재개발 관련 지정 없음"})
        self.assertEqual(none["구역판정"], "밖")
        rows = [{"1차판정": "통과", "매각기일": "2026-12-01", "토지이용계획": "정비구역"},
                {"1차판정": "통과", "매각기일": "2026-12-09", "발표후보지": "신통 재개발 후보지 근처: 대조동 212 일대(173m)"},
                {"1차판정": "통과", "매각기일": "2026-12-05", "토지이용계획": "재개발 관련 지정 없음"}]
        self.assertEqual([r["매각기일"] for r in sorted(rows, key=lookup_order)], ["2026-12-09", "2026-12-05", "2026-12-01"])

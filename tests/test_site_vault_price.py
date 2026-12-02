"""잠긴 주소(공개 사이트)·평당가 분석(2026-12-02 알파 요청)."""
import base64
import unittest

from naver_land.price_analysis import analyze, per_pyeong, zone_land_medians
from naver_land.site_vault import build_vault, derive_key, full_address, open_sealed


class VaultTest(unittest.TestCase):
    def test_roundtrip_and_wrong_secret(self):
        vault = build_vault({"v:1": "서울특별시 관악구 봉천동 635-124"}, "비밀")
        self.assertNotIn("봉천동", str(vault))
        key = derive_key("비밀", base64.b64decode(vault["salt"]), vault["iter"])
        self.assertEqual(open_sealed(vault["items"]["v:1"], key), "서울특별시 관악구 봉천동 635-124")
        wrong = derive_key("다른", base64.b64decode(vault["salt"]), vault["iter"])
        with self.assertRaises(ValueError):
            open_sealed(vault["items"]["v:1"], wrong)

    def test_no_secret_means_no_addresses(self):
        self.assertIsNone(build_vault({"v:1": "주소"}, ""))

    def test_full_address(self):
        self.assertEqual(full_address("서울시 관악구", "봉천동 635-124"), "서울특별시 관악구 봉천동 635-124")
        self.assertEqual(full_address("경기도 성남시 중원구", "상대원동 1"), "경기도 성남시 중원구 상대원동 1")
        self.assertEqual(full_address("서울시 관악구", ""), "")


class PriceTest(unittest.TestCase):
    def test_per_pyeong(self):
        self.assertAlmostEqual(per_pyeong(50000, 33.058), 5000, places=0)
        self.assertIsNone(per_pyeong(50000, None))
        self.assertIsNone(per_pyeong(50000, 0))

    def test_zone_compare(self):
        medians = zone_land_medians([("A", 50000, 33.058), ("A", 40000, 33.058), ("A", 60000, 33.058), ("B", 1, 1)])
        self.assertEqual(medians["A"], (5000, 3))
        self.assertNotIn("B", medians)
        cheap = analyze(40000, 50, 33.058, medians["A"])
        self.assertEqual(cheap["compare"], "싼 편")
        self.assertIn("대지지분 평당 4,000만", cheap["text"])
        self.assertEqual(analyze(50000, 50, None)["land"], None)


if __name__ == "__main__":
    unittest.main()


class AssignTiersTest(unittest.TestCase):
    """보드 군 버튼용 군 붙이기(2026-12-02 알파 — 필터 3단 정리)."""
    RULES = {"지역군": {"1군_서울구": ["송파구"], "3군_서울구": ["은평구"], "서울_기본군": 2, "경기_군": 4,
                       "역예외": {"역": ["연신내역"], "반경m": 800, "군": 2}}}

    def test_tiers_and_station_exception(self):
        from unittest.mock import patch

        from publish_site import assign_tiers
        items = [{"region": "서울시 송파구"}, {"region": "서울시 마포구"}, {"region": "경기도 하남시"},
                 {"region": "서울시 은평구", "lat": 37.6192, "lng": 126.9211},  # 연신내역 바로 옆 → 2군
                 {"region": "서울시 은평구", "lat": 37.60, "lng": 126.93}]       # 약 2km → 3군
        with patch("naver_land.recommend_rules.load_rules", return_value=self.RULES), \
                patch("naver_land.recommend.tier_station_points", return_value={"연신내역": (37.6192, 126.9211)}):
            assign_tiers(items)
        self.assertEqual([item["tier"] for item in items], [1, 2, 4, 2, 3])

    def test_missing_rules_leaves_no_tier(self):
        from unittest.mock import patch

        from publish_site import assign_tiers
        items = [{"region": "서울시 송파구"}]
        with patch("naver_land.recommend_rules.load_rules", side_effect=FileNotFoundError("없음")):
            assign_tiers(items)
        self.assertNotIn("tier", items[0])


class LoginWrapTest(unittest.TestCase):
    """비밀번호 로그인(2026-12-02 알파): 비밀 문구를 비밀번호로 잠근다."""

    def test_roundtrip_wrong_password_and_short(self):
        from naver_land.site_vault import unwrap_login, wrap_login
        login = wrap_login("시트비밀문구123", "좋은비밀번호2027", salt=b"0" * 16)
        self.assertNotIn("시트비밀문구", str(login))
        self.assertEqual(unwrap_login(login, "좋은비밀번호2027"), "시트비밀문구123")
        with self.assertRaises(ValueError):
            unwrap_login(login, "틀린비밀번호2027")
        with self.assertRaises(ValueError):
            wrap_login("시트비밀문구123", "짧음")

    def test_publish_writes_only_public_keys(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        import publish_site
        with tempfile.TemporaryDirectory() as folder:
            source, site = Path(folder) / "board_login.json", Path(folder) / "site"
            source.write_text(json.dumps({"v": 1, "salt": "c2FsdA==", "iter": 600000, "token": "dG9r", "set_at": "x"}), encoding="utf-8")
            # 진짜 .env(BOARD_PASSWORD)를 읽지 않게 없는 경로로 막는다
            with patch.object(publish_site, "LOGIN_SOURCE", source), patch.object(publish_site, "SITE_DIR", site),                     patch.object(publish_site, "ENV_PATH", Path(folder) / "없는.env"):
                publish_site.write_login()
                self.assertEqual(set(json.loads((site / "login.json").read_text(encoding="utf-8"))), {"v", "salt", "iter", "token"})
                source.unlink()
                publish_site.write_login()
                self.assertFalse((site / "login.json").exists())


class LoginFromEnvTest(unittest.TestCase):
    """.env BOARD_PASSWORD 로 잠그기(2026-12-02 알파: 터미널 입력 대신 .env 에 직접)."""

    def test_env_password_wraps_once(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        import publish_site
        from naver_land.site_vault import unwrap_login
        with tempfile.TemporaryDirectory() as folder:
            env, source, site = Path(folder) / ".env", Path(folder) / "board_login.json", Path(folder) / "site"
            env.write_text("﻿FEEDBACK_SECRET=시트비밀\nBOARD_PASSWORD=\"좋은비밀번호2027\"\n", encoding="utf-8")
            with patch.object(publish_site, "ENV_PATH", env), patch.object(publish_site, "LOGIN_SOURCE", source), \
                    patch.object(publish_site, "SITE_DIR", site), patch.object(publish_site, "feedback_secret", return_value="시트비밀"):
                self.assertEqual(publish_site.board_password(), "좋은비밀번호2027")
                publish_site.write_login()
                first = (site / "login.json").read_text(encoding="utf-8")
                self.assertEqual(unwrap_login(json.loads(first), "좋은비밀번호2027"), "시트비밀")
                publish_site.write_login()  # 비밀번호가 그대로면 다시 잠그지 않는다
                self.assertEqual((site / "login.json").read_text(encoding="utf-8"), first)


class LotGuessTest(unittest.TestCase):
    """번지 숨긴 매물 번지 채우기(2026-12-03 알파: 로그인해도 주소 복사가 막힘)."""
    ITEMS = [
        {"id": "v:1", "dong": "녹번동", "areaSqm": 58, "floor": "3/4", "priceManwon": 42000, "lat": 37.603678, "lng": 126.934360},
        {"id": "v:2", "dong": "녹번동", "areaSqm": 58, "floor": "3/4", "priceManwon": 42000, "lat": 37.603690, "lng": 126.934370},
        {"id": "v:3", "dong": "녹번동", "areaSqm": 60, "floor": "2/4", "priceManwon": 40000, "lat": 37.604000, "lng": 126.935000},
    ]

    def test_twin_then_coordinate(self):
        import tempfile
        from pathlib import Path

        from naver_land.lot_guess import coord_lots, twin_lots
        lots = {"v:1": "녹번동 35-78"}
        twins = twin_lots(self.ITEMS, lots)
        self.assertEqual(twins, {"v:2": "녹번동 35-78"})
        calls = []
        def fetch(lat, lng):
            calls.append((lat, lng))
            return "녹번동 35-90"
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "cache.json"
            found = coord_lots(self.ITEMS, skip=set(lots) | set(twins), fetch=fetch, cache_path=cache)
            self.assertEqual(found, {"v:3": "녹번동 35-90"})
            again = coord_lots(self.ITEMS, skip=set(lots) | set(twins), fetch=fetch, cache_path=cache)
            self.assertEqual(again, found)
        self.assertEqual(len(calls), 1)  # 두 번째는 캐시

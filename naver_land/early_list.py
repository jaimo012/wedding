"""초기 구역 발표 목록(서울 신통·공공재개발 후보지, 경기 시별 예정구역) — 매물이 대표 지번 근처인지 본다.

2026-12-01 알파 결정: 공식 지도에 아직 없는 초기 구역을 잡는 검증 수단을 계속 붙인다.
- 목록: data/early/*.csv (서울 seoul_candidates.csv, 경기 gyeonggi_zones.csv — 공개 발표·고시에서 모은 것)
- 발표문은 '○○동 ○○번지 일대'까지만 적혀 경계가 없다 → 대표 지번을 카카오로 좌표로 바꾸고 거리로 본다.
- 거리 NEAR_M 이내면 '후보지 근처' 신호(재개발닷컴 조회 1순위). 안/밖 확정은 하지 않는다.
"""
from __future__ import annotations

import csv
import logging
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EARLY_DIR = PROJECT_ROOT / "data" / "early"
NEAR_M = 200.0  # '일대' 구역은 보통 3만~10만㎡(반경 100~180m) — 대표 지번에서 200m 안이면 근처로 본다
EARTH_RADIUS_M = 6_371_000.0
DONE_STAGE_WORDS = ("완료", "준공", "해산", "청산")  # 이미 다 지어진 구역 — 초기 신호가 아니다
ADMIN_DONG = re.compile(r"(\S+?)\d+동 ")

log = logging.getLogger("early_list")


class Geocoder(Protocol):
    def geocode(self, address: str) -> dict[str, Any] | None: ...


@dataclass(frozen=True)
class EarlySite:
    label: str      # 예: '신통 재개발 후보지' / '성남 재개발 예정구역'
    name: str       # 예: '구의동 80-55 일대'
    address: str    # 좌표로 바꿀 주소(시·구·동·지번)
    date: str
    stage: str
    lat: float
    lng: float


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """두 위경도 사이 거리(m, 구면 근사)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def _rows(path: Path) -> list[dict[str, str]]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))
    except (OSError, csv.Error) as error:
        log.warning("초기 구역 목록을 못 읽음 %s: %s", path.name, error)
        return []


def site_address(row: dict[str, str]) -> tuple[str, str, str, str, str]:
    """CSV 한 줄 → (라벨, 이름, 주소, 날짜, 단계). 서울·경기 두 형식을 받는다. 대표지번이 없으면 주소는 빈 문자열."""
    lot = (row.get("대표지번") or "").strip()
    if "자치구" in row:  # 서울 형식
        address = f"서울 {row.get('자치구', '')} {row.get('동', '')} {lot}".strip() if lot else ""
        name = row.get("구역이름") or f"{row.get('동', '')} {lot} 일대"
        return row.get("구분") or "서울 후보지", name, address, row.get("선정일", ""), ""  # 비고는 단계가 아니다(완료 거르기에 걸리지 않게)
    city = row.get("시", "")
    address = f"경기 {city} {row.get('구', '')} {row.get('동', '')} {lot}".replace("  ", " ").strip() if lot else ""
    label = f"{city} {row.get('유형', '')}".strip()
    return label, row.get("구역이름", ""), address, row.get("기준일", ""), row.get("단계", "")


class EarlyList:
    """대표 지번 좌표 목록. near(lat, lng) 로 가장 가까운 후보지(NEAR_M 이내)를 돌려준다."""

    def __init__(self, sites: list[EarlySite]) -> None:
        self.sites = sites

    @classmethod
    def load(cls, geocoder: Geocoder, folder: Path = EARLY_DIR) -> "EarlyList":
        sites: list[EarlySite] = []
        skipped = 0
        for path in sorted(folder.glob("*.csv")) if folder.exists() else []:
            for row in _rows(path):
                label, name, address, when, stage = site_address(row)
                if any(word in stage for word in DONE_STAGE_WORDS):
                    continue  # 이미 다 지어진 구역은 초기 신호가 아니다
                point = geocoder.geocode(address) if address else None
                if not point and address and ADMIN_DONG.search(address):
                    point = geocoder.geocode(ADMIN_DONG.sub(r"\1동 ", address))  # '신정4동' → '신정동'(행정동 → 법정동)
                if not point:
                    skipped += 1
                    continue
                sites.append(EarlySite(label, name, address, when, stage, float(point["lat"]), float(point["lng"])))
        log.info("초기 구역 목록 %d곳(좌표 못 얻은 %d곳 제외)", len(sites), skipped)
        return cls(sites)

    def near(self, lat: Any, lng: Any, within_m: float = NEAR_M) -> tuple[EarlySite, float] | None:
        try:
            lat_f, lng_f = float(lat), float(lng)
        except (TypeError, ValueError):
            return None
        best = min(((site, distance_m(lat_f, lng_f, site.lat, site.lng)) for site in self.sites),
                   key=lambda pair: pair[1], default=None)
        return best if best and best[1] <= within_m else None

    def signal(self, lat: Any, lng: Any) -> str:
        """'신통 재개발 후보지 근처: 구의동 80-55 일대(120m, 2026-11-13)' 또는 빈 문자열."""
        found = self.near(lat, lng)
        if not found:
            return ""
        site, meters = found
        when = f", {site.date}" if site.date else ""
        stage = f", {site.stage[:20]}" if site.stage and "자치구" not in site.label else ""
        return f"{site.label} 근처: {site.name}({meters:.0f}m{when}{stage})"


def main(argv: list[str] | None = None) -> int:
    """발표 목록 근처 매물·경매를 보여 준다. --since 를 주면 그 날짜 이후 발표된 곳만(아침 브리핑 '새 발표' 확인용)."""
    import argparse
    import sys

    from naver_land.kakao import KakaoGeocoder

    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    logging.basicConfig(level=logging.WARNING)
    parser = argparse.ArgumentParser(description="발표 후보지·예정구역 근처 매물·경매")
    parser.add_argument("--since", default="", help="YYYY-MM-DD — 이 날짜 이후 발표된 곳만")
    args = parser.parse_args(argv)
    geocoder = KakaoGeocoder()
    early = EarlyList.load(geocoder)
    if args.since:
        early = EarlyList([s for s in early.sites if s.date and s.date >= args.since])
    print(f"[발표 목록] {len(early.sites)}곳{' (' + args.since + ' 이후)' if args.since else ''}")
    villa_path = PROJECT_ROOT / "data" / "villa" / "candidates_latest.csv"
    for row in _rows(villa_path) if villa_path.exists() else []:
        text = early.signal(row.get("위도"), row.get("경도"))
        if text:
            print(f"매매 {row.get('매물번호')} {row.get('지역')} {row.get('동')} {row.get('가격(만원)')}만 | {text}")
    auctions = sorted((PROJECT_ROOT / "data" / "auction").glob("candidates_2*.csv"))
    for row in _rows(auctions[-1]) if auctions else []:
        point = geocoder.geocode(str(row.get("주소") or ""))
        text = early.signal(point["lat"], point["lng"]) if point else ""
        if text and row.get("1차판정") != "탈락":
            print(f"경매 {row.get('사건번호')} {row.get('매각기일')} {row.get('주소', '')[:30]} | {text}")
    geocoder.save()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

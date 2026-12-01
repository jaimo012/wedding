"""경매 물건 공공 지도 1차 판정 — 주소를 좌표로 바꿔 서울시 공식 지도·국토부(브이월드) 지도로 '안'인지 본다.

2026-12-01 알파 결정: 경매도 먼저 공공 데이터로 거르고, 남은 것만 재개발닷컴에 묻는다(봇 검사 위험 최소).
- 지도 '안'이면 확정(재개발닷컴 생략). 지도에 없다고 '밖'으로 정하지는 않는다 — 그건 재개발닷컴이 한다.
- 주소 → 좌표는 카카오 로컬 API(naver_land.kakao, 캐시). 카카오 '카카오맵' 사용 설정이 꺼져 있으면(403)
  이 단계는 조용히 건너뛰고 모든 물건이 재개발닷컴으로 간다(로그에 한 번 경고).
"""
from __future__ import annotations

import logging
from typing import Any

from naver_land.jaegebal_lookup import lot_key
from naver_land.kakao import KakaoGeocoder
from naver_land.landuse import LandUseClient, signals, weak_signals
from naver_land.vworld_zones import apply_vworld
from naver_land.zone_judge import ZoneJudge, build_zone_judge
from naver_land.zone_tag import GEO_DIR, VERDICT_INSIDE, classify_stage, judge_row

SOURCE_SEOUL_MAP = "서울시 공식 지도(신통·모아타운 포함)"
SOURCE_VWORLD_MAP = "국토부 정비예정구역·정비구역 지도(브이월드)"
VWORLD_KIND_PREFIXES = ("정비예정구역", "정비구역(국토부)")

log = logging.getLogger("auction.zone_map")


class MapZoner:
    """경매 주소 → 공공 지도 '안' 칸(아니면 None)."""

    def __init__(self, geocoder: KakaoGeocoder | None = None, judge: ZoneJudge | None = None,
                 landuse: LandUseClient | None = None) -> None:
        self.geocoder = geocoder if geocoder is not None else KakaoGeocoder()
        self.landuse = landuse if landuse is not None else LandUseClient()
        self._early: Any = None
        self._judge = judge
        self.warned = False
        self.inside = 0

    @property
    def judge(self) -> ZoneJudge:
        if self._judge is None:
            self._judge = build_zone_judge(GEO_DIR)
        return self._judge

    def _ready(self) -> bool:
        if self.geocoder.ready:
            return True
        if not self.warned:
            log.warning("카카오 주소 검색을 못 씀(키 없음 또는 '카카오맵' 사용 설정 꺼짐) — 경매 지도 판정을 건너뛰고 재개발닷컴으로 넘긴다")
            self.warned = True
        return False

    def inside_fields(self, row: dict[str, Any]) -> dict[str, str] | None:
        """공공 지도로 '안'이면 구역 칸, 아니면(밖·모름·좌표 없음) None."""
        if not self._ready():
            return None
        address = str(row.get("주소") or "")
        point = self.geocoder.geocode(address)
        if not point:
            self._ready()  # 403 으로 키가 꺼졌으면 여기서 한 번 경고
            return None
        probe = {"지역": row.get("지역", ""), "위도": point["lat"], "경도": point["lng"]}
        fields = apply_vworld(judge_row(self.judge, probe), probe)
        if fields.get("구역판정") != VERDICT_INSIDE:
            return None
        zone_type = str(fields.get("구역유형") or "")
        stage_class, caution = classify_stage(zone_type, str(fields.get("구역단계") or ""))
        self.inside += 1
        return {
            "지번": lot_key(address) or lot_key(point.get("jibun", "")),
            "구역판정": VERDICT_INSIDE, "구역명": str(fields.get("구역명") or ""), "구역유형": zone_type,
            "구역단계": str(fields.get("구역단계") or ""), "단계구분": stage_class, "매수주의": caution,
            "재개발닷컴링크": "",
            "구역근거": SOURCE_VWORLD_MAP if zone_type.startswith(VWORLD_KIND_PREFIXES) else SOURCE_SEOUL_MAP,
        }

    def lot_address(self, row: dict[str, Any]) -> str:
        """도로명뿐인 주소의 지번 주소(카카오, 캐시 우선). 모르면 빈 문자열 — 재개발닷컴은 지번으로만 찾는다."""
        point = self.geocoder.geocode(str(row.get("주소") or ""))
        return str((point or {}).get("jibun") or "")

    def landuse_text(self, row: dict[str, Any]) -> str:
        """브이월드 토지이용계획의 재개발 관련 지정(공식). 예: '정비구역 · 건축허가·착공제한지역'. 모르면 빈 문자열."""
        point = self.geocoder.geocode(str(row.get("주소") or ""))
        pnu = str((point or {}).get("pnu") or "")
        if not pnu:
            return ""
        entries = self.landuse.fetch(pnu)
        found = signals(entries) + [f"{w}(존치구역일 수 있음)" for w in weak_signals(entries)]
        return " · ".join(found) if entries is not None and found else ("재개발 관련 지정 없음" if entries is not None else "")

    def early_text(self, row: dict[str, Any]) -> str:
        """발표 후보지·예정구역 목록(data/early) 근처면 한 줄, 아니면 빈 문자열."""
        if self._early is None:
            from naver_land.early_list import EarlyList

            self._early = EarlyList.load(self.geocoder)
        point = self.geocoder.geocode(str(row.get("주소") or ""))
        return self._early.signal(point["lat"], point["lng"]) if point else ""

    def save(self) -> None:
        self.geocoder.save()
        self.landuse.save()

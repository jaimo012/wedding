# 출처: naver-land-monitor/src/nonapt/redev_villa/zone_judge.py (2026-11-11 판) 을 그대로 옮기고 import 2줄만 바꿨다.
"""매물 좌표 → 정비구역 판정 (안 / 밖 / 지도없음).

기본 cycle 의 :mod:`src.nonapt.zones` 를 쓰지 않는 이유
------------------------------------------------------
1. 그쪽 진행단계 표(``STAGE_NAMES``)가 서울시 코드정의표와 어긋난다
   (2026-11-11 zip 안 「서울플랜+코드정의표」 대조). 예: ``PP0204`` 는
   '구역지정'인데 '조합설립인가'로, ``PP0209`` 는 '관리처분계획인가'인데
   '해제'로 적혀 있다. 기본 cycle 은 손대지 않기로 했으므로 여기서 바른 표를 쓴다.
2. 그쪽은 점수용 가중치·버퍼가 붙어 있다. 이 모드는 '폴리곤 안에 있는가'만
   사실대로 기록하고 판단은 사람이 한다.

지도에 없는 것
------------
지도 기준일(속성 ``CREATE_DAT``) 이후에 생긴 신통 후보지·연번 구역은 없다.
이 모드는 지도 판정만 하고, 그런 구역은 사용자가 별도로 판정한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from naver_land._log import logger

from naver_land.geodata import ZONE_TYPE_NAMES, Zone, load_zones, wgs84_to_source

ZONE_INSIDE: str = "안"
ZONE_OUTSIDE: str = "밖"
ZONE_NO_MAP: str = "지도없음"
ZONE_JOIN: str = " / "

# 판정 대상 사업유형 — 빌라 매수 관점에서 '구역 안'이 의미 있는 것.
# 제외: BZ105 재건축(공동, 아파트 단지), BZ303 청년안심주택·BZ306 미리내집(단일 부지
# 임대주택), BZ6xx 도시개발·리모델링·시장정비·도시재생(정비구역이 아니다).
REDEV_ZONE_CODES: tuple[str, ...] = (
    "BZ101", "BZ102", "BZ103", "BZ104", "BZ107", "BZ108",
    "BZ201", "BZ202", "BZ203", "BZ204", "BZ205",
    "BZ301", "BZ302",
    "BZ401", "BZ402", "BZ403", "BZ404",
    "BZ501", "BZ502",
)
_EXTRA_TYPE_NAMES: dict[str, str] = {"BZ501": "공공주택지구조성사업"}
# 이 유형에만 걸리면 '안'으로 보지 않는다(구역명·유형 칸에는 남긴다).
# - BZ401 재정비촉진지구: 지구 전체 경계라 그 안의 존치구역까지 덮는다.
# - BZ403/404 존치정비·존치관리구역: 개발에서 제외된 곳이다.
# - BZ107 주거환경개선(관리형): 허물지 않고 고쳐 쓰는 사업이라 재개발이 아니다.
#   2026-12-01 길음동 1238(경매 10건): 재정비촉진지구 + 존치관리구역 + 관리형(준공)만 걸려 '안'으로 잘못 나왔다(재개발닷컴 '밖').
# 2026-11-11 천호동 시험에서 '안' 4건이 전부 이 조합이었다.
NON_VERDICT_CODES: frozenset[str] = frozenset({"BZ401", "BZ403", "BZ404", "BZ107"})

# 서울시 「서울플랜+코드정의표(대민용)」 시트02 전문 (2026-02 배포본).
STAGE_NAMES_OFFICIAL: dict[str, str] = {
    "PP0101": "대상지선정(추진중)", "PP0102": "대상지선정", "PP0103": "기획완료", "PP0104": "보류",
    "PP0201": "입안제안", "PP0202": "열람공고", "PP0203": "위원회심의", "PP0204": "구역지정",
    "PP0205": "추진위구성", "PP0206": "조합설립인가", "PP0207": "건축심의", "PP0208": "사업시행인가",
    "PP0209": "관리처분계획인가", "PP0210": "착공", "PP0211": "준공",
    "PP0301": "대상지선정", "PP0302": "정비계획수립", "PP0303": "위원회심의", "PP0304": "구역지정",
    "PP0305": "사업시행인가", "PP0306": "착공", "PP0307": "준공(일부)", "PP0308": "준공",
    "PP0401": "수립범위자문", "PP0402": "대상지선정", "PP0403": "관리지역고시", "PP0404": "사전자문",
    "PP0405": "위원회심의", "PP0406": "관리지역고시",
    "PP0500": "조합설립인가추진중(연번부여)", "PP0501": "조합설립인가", "PP0502": "건축심의",
    "PP0503": "사업시행인가", "PP0504": "착공", "PP0505": "준공",
    "PP0601": "주민합의체구성", "PP0602": "건축심의", "PP0603": "사업시행인가", "PP0604": "착공",
    "PP0605": "준공",
    "PP0701": "조합설립추진중", "PP0702": "조합설립인가", "PP0703": "건축심의",
    "PP0704": "사업시행계획인가", "PP0705": "착공", "PP0706": "준공",
    "PP0801": "대상지선정", "PP0802": "사전검토", "PP0803": "입안제안", "PP0804": "열람공고",
    "PP0805": "위원회심의", "PP0806": "구역지정", "PP0807": "건축심의", "PP0808": "사업계획승인",
    "PP0809": "착공", "PP0810": "준공",
    "PP1801": "대상지선정", "PP1802": "통심위사전자문", "PP1803": "입안제안", "PP1804": "열람공고",
    "PP1805": "위원회심의", "PP1806": "구역지정", "PP1807": "건축심의/통합심의",
    "PP1808": "사업계획승인", "PP1809": "착공", "PP1810": "준공",
    "PP1001": "지구지정", "PP1002": "지구변경",
    "PP1101": "대상지선정", "PP1102": "촉진계획수립(변경)", "PP1103": "열람공고", "PP1104": "위원회심의",
    "PP1105": "구역지정", "PP1107": "추진위구성", "PP1108": "조합설립인가", "PP1109": "건축심의",
    "PP1110": "사업시행인가", "PP1111": "관리처분계획인가", "PP1112": "착공", "PP1113": "준공",
    "PP2101": "구역지정", "PP2102": "구역변경",
    "PP2001": "입안제안", "PP2002": "열람공고", "PP2003": "위원회심의", "PP2004": "구역지정",
    "PP2005": "지구계획승인(변경)", "PP2006": "착공", "PP2007": "준공",
    "PP1201": "예정지구지정", "PP1202": "후보지선정", "PP1203": "지구지정", "PP1204": "설계공모완료",
    "PP1205": "사업계획승인", "PP1206": "착공", "PP1207": "준공", "PP1208": "입주중",
    "PP1209": "후보지철회",
}


@dataclass(frozen=True)
class ZoneJudgement:
    """구역 판정 결과 (불변).

    Attributes:
        verdict: ``안`` / ``밖`` / ``지도없음``.
        names: 걸린 구역명 (``" / "`` 로 연결).
        types: 걸린 구역 유형명.
        stages: 걸린 구역 진행단계명.
    """

    verdict: str
    names: str = ""
    types: str = ""
    stages: str = ""


def type_name(type_code: str) -> str:
    """사업유형 코드를 이름으로 바꾼다.

    Args:
        type_code: ``"BZ103"`` 등.

    Returns:
        유형명. 모르면 코드 그대로.
    """
    return ZONE_TYPE_NAMES.get(type_code) or _EXTRA_TYPE_NAMES.get(type_code) or type_code


def stage_name(stage_code: str) -> str:
    """진행단계 코드를 이름으로 바꾼다.

    Args:
        stage_code: ``"PP0204"`` 등. 빈 값이면 빈 문자열.

    Returns:
        단계명. 모르면 코드 그대로.
    """
    return STAGE_NAMES_OFFICIAL.get(stage_code, stage_code)


class ZoneJudge:
    """폴리곤 목록으로 점 판정을 하는 판정기.

    Args:
        zones: :class:`~src.nonapt.geodata.Zone` 목록. 비어 있으면 모든 판정이 ``지도없음``.
    """

    def __init__(self, zones: Sequence[Zone]) -> None:
        self._zones = list(zones)
        self._tree: Any = None
        if self._zones:
            from shapely.strtree import STRtree

            # 공간 색인 — 매물마다 전 폴리곤을 비교하지 않고 경계상자 후보만 본다.
            self._tree = STRtree([zone.polygon for zone in self._zones])

    def __len__(self) -> int:
        """폴리곤 수.

        Returns:
            적재된 폴리곤 수.
        """
        return len(self._zones)

    def judge(self, lat: Any, lon: Any) -> ZoneJudgement:
        """좌표가 어느 구역 폴리곤 안에 있는지 판정한다.

        Args:
            lat: 위도 (문자열·숫자 허용).
            lon: 경도.

        Returns:
            :class:`ZoneJudgement`. 지도가 없거나 좌표가 없으면 ``지도없음``.
        """
        if not self._zones:
            return ZoneJudgement(ZONE_NO_MAP)
        try:
            lat_value, lon_value = float(lat), float(lon)
        except (TypeError, ValueError):
            return ZoneJudgement(ZONE_NO_MAP)
        if not lat_value or not lon_value:
            return ZoneJudgement(ZONE_NO_MAP)

        from shapely.geometry import Point

        x, y = wgs84_to_source(lat_value, lon_value)
        point = Point(x, y)
        candidates = (self._zones[int(i)] for i in self._tree.query(point))
        hits = [zone for zone in candidates if zone.polygon.contains(point)]
        if not hits:
            return ZoneJudgement(ZONE_OUTSIDE)
        verdict = ZONE_INSIDE if any(z.type_code not in NON_VERDICT_CODES for z in hits) else ZONE_OUTSIDE
        return ZoneJudgement(
            verdict=verdict,
            names=ZONE_JOIN.join(zone.name for zone in hits),
            types=ZONE_JOIN.join(type_name(zone.type_code) for zone in hits),
            stages=ZONE_JOIN.join(stage_name(zone.stage_code) or "-" for zone in hits),
        )

    def boundary_distance_m(self, lat: Any, lon: Any, within_m: float) -> float | None:
        """판정 대상 구역 경계선까지의 최단 거리(m). ``within_m`` 안에 경계가 없으면 ``None``.

        구역 안·밖 모두 잰다. 존치·촉진지구 경계(:data:`NON_VERDICT_CODES`)는 제외한다.
        좌표계 EPSG:5174 는 미터 단위라 그대로 잰다.

        Args:
            lat: 위도.
            lon: 경도.
            within_m: 찾을 반경(m).

        Returns:
            거리(m) 또는 ``None``.
        """
        if not self._zones:
            return None
        try:
            lat_value, lon_value = float(lat), float(lon)
        except (TypeError, ValueError):
            return None
        if not lat_value or not lon_value:
            return None

        from shapely.geometry import Point

        point = Point(*wgs84_to_source(lat_value, lon_value))
        candidates = (self._zones[int(i)] for i in self._tree.query(point.buffer(within_m)))
        distances = [
            zone.polygon.boundary.distance(point)
            for zone in candidates if zone.type_code not in NON_VERDICT_CODES
        ]
        nearest = min(distances, default=None)
        return nearest if nearest is not None and nearest <= within_m else None


def build_zone_judge(geo_dir: Path) -> ZoneJudge:
    """지도 zip 을 찾아 판정기를 만든다. 실패하면 빈 판정기(전부 ``지도없음``)를 돌려준다.

    지도가 없을 때 수집을 막지 않는다. 대신 모든 행이 ``지도없음`` 으로 남아
    시트에서 바로 보인다 — 기본 cycle 처럼 조용히 빠지지 않는다.

    Args:
        geo_dir: ``data/geo`` 경로.

    Returns:
        :class:`ZoneJudge`.
    """
    candidates = sorted(geo_dir.glob("*.zip"), reverse=True) if geo_dir.exists() else []
    if not candidates:
        logger.error("정비구역 지도 파일 없음 — 모든 매물이 '지도없음'으로 기록된다: {}", geo_dir)
        return ZoneJudge([])
    try:
        zones = load_zones(candidates[0], target_codes=REDEV_ZONE_CODES)
    except Exception as exc:  # noqa: BLE001 — 지도 실패가 수집을 막으면 안 된다
        logger.error("정비구역 지도 로드 실패 — '지도없음'으로 기록한다: {}", exc)
        return ZoneJudge([])
    logger.info("정비구역 지도 {}개 폴리곤 로드 ({})", len(zones), candidates[0].name)
    return ZoneJudge(zones)


__all__ = [
    "ZONE_INSIDE",
    "ZONE_OUTSIDE",
    "ZONE_NO_MAP",
    "REDEV_ZONE_CODES",
    "STAGE_NAMES_OFFICIAL",
    "ZoneJudgement",
    "ZoneJudge",
    "build_zone_judge",
    "type_name",
    "stage_name",
]

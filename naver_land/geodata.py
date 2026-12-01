# 출처: naver-land-monitor/src/nonapt/geodata.py (2026-11-11 판) 을 그대로 옮기고 import 2줄만 바꿨다.
"""서울시 도시계획사업 폴리곤 로더 — 개발구역 공간매칭의 데이터 계층.

데이터 출처
----------
서울 열린데이터광장 **OA-22712 «서울시 도시계획사업 현황(서울플랜+) 공간정보»**
(공공누리 4유형: 출처표시·상업적이용금지·변경금지 / 반기 갱신 / 무인증 다운로드)

    POST https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?useCache=false
    body: infId=OA-22712&seq=4&seqNo=4&infSeq=1

이 파일 하나가 축A(정비구역)와 축B(모아타운)를 동시에 해결한다. 2,585개 폴리곤에
정비사업·소규모정비사업·신속통합기획이 모두 들어 있다.

왜 이게 필요한가
--------------
축B 를 **동 단위**로 판정하면 판별력이 0 이다 — 면목동에 모아타운이 9곳 있어도
동 전체가 모아타운은 아니라, 동으로 잡으면 그 동 매물 1,200건이 전부 감지된다
(실제로 첫 적재에서 감지율 100% 가 나왔다). 필지 단위 폴리곤 판정이 필요하다.
실측 판별력: 면목동 랜덤 1,000점 중 모아타운 내부 115점(11.5%).

좌표계 주의
----------
shp 는 **EPSG:5174** (Korean 1985 / Modified Central Belt, Bessel 1841)이고
네이버 매물 좌표는 **WGS84(EPSG:4326)** 다. 변환 없이 비교하면 전부 미스가 난다.

의존성
------
``shapely`` (폴리곤 판정) + ``pyproj`` (좌표 변환). shp/dbf 파싱은 외부 의존
없이 직접 한다 — 바이너리 포맷이 단순하고, geopandas 를 끌어오면 설치 부담이 크다.
"""

from __future__ import annotations

import struct
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator, Sequence

from naver_land._log import logger

# 서울시 코드정의표(zip 내 「서울플랜+코드정의표(대민용).xlsx」 시트01) 전문.
# 대분류
CODE_JEONGBI: str = "BZ100"          # 정비사업
CODE_SOGYUMO: str = "BZ200"          # 소규모 정비사업
CODE_YEOKSEGWON: str = "BZ300"       # 역세권사업
CODE_CHOKJIN: str = "BZ400"          # 재정비촉진사업
CODE_GUKTOBU: str = "BZ500"          # 국토부사업

# 정비사업 (BZ100)
CODE_SIN_TONG: str = "BZ101"         # 신속통합기획
CODE_JAEGAEBAL_DOSI: str = "BZ102"   # 재개발(도시정비형)
CODE_JAEGAEBAL_JUTAEK: str = "BZ103" # 재개발(주택정비형)
CODE_JAEGEONCHUK_DANDOK: str = "BZ104"  # 재건축(단독)
CODE_JAEGEONCHUK_GONGDONG: str = "BZ105"  # 재건축(공동) — 아파트라 제외
CODE_JUGEO_GWANRI: str = "BZ107"     # 주거환경개선(관리형)
CODE_JUGEO_JEONGBI: str = "BZ108"    # 주거환경개선(정비형)

# 소규모 정비사업 (BZ200)
CODE_MOATOWN: str = "BZ201"          # 모아타운
CODE_GARO_JUTAEK: str = "BZ202"      # 가로주택정비사업
CODE_JAYUL_JUTAEK: str = "BZ203"     # 자율주택정비사업
CODE_SOGYUMO_JAEGEONCHUK: str = "BZ204"  # 소규모재건축사업
CODE_SOGYUMO_JAEGAEBAL: str = "BZ205"    # 소규모재개발사업

# 역세권사업 (BZ300)
CODE_JANGGI_JEONSE: str = "BZ301"    # 장기전세주택 (역세권시프트)
CODE_YEOKSEGWON_HWALSEONG: str = "BZ302"  # 역세권 활성화

# 재정비촉진사업 (BZ400)
CODE_CHOKJIN_JIGU: str = "BZ401"     # 재정비촉진지구
CODE_CHOKJIN_GUYEOK: str = "BZ402"   # 재정비촉진구역
CODE_JONCHI_JEONGBI: str = "BZ403"   # 존치정비구역 — 개발 제외
CODE_JONCHI_GWANRI: str = "BZ404"    # 존치관리구역 — 개발 제외

# 국토부사업 (BZ500)
CODE_DOSIM_BOKHAP: str = "BZ502"     # 도심 공공주택 복합사업

ZONE_TYPE_NAMES: dict[str, str] = {
    CODE_SIN_TONG: "신속통합기획",
    CODE_JAEGAEBAL_DOSI: "재개발(도시정비형)",
    CODE_JAEGAEBAL_JUTAEK: "재개발(주택정비형)",
    CODE_JAEGEONCHUK_DANDOK: "재건축(단독)",
    CODE_JUGEO_GWANRI: "주거환경개선(관리형)",
    CODE_JUGEO_JEONGBI: "주거환경개선(정비형)",
    CODE_MOATOWN: "모아타운",
    CODE_GARO_JUTAEK: "가로주택정비사업",
    CODE_JAYUL_JUTAEK: "자율주택정비사업",
    CODE_SOGYUMO_JAEGEONCHUK: "소규모재건축",
    CODE_SOGYUMO_JAEGAEBAL: "소규모재개발",
    CODE_JANGGI_JEONSE: "장기전세주택",
    CODE_YEOKSEGWON_HWALSEONG: "역세권활성화",
    CODE_CHOKJIN_JIGU: "재정비촉진지구",
    CODE_CHOKJIN_GUYEOK: "재정비촉진구역",
    CODE_DOSIM_BOKHAP: "도심공공주택복합",
    CODE_JONCHI_JEONGBI: "존치정비구역",
    CODE_JONCHI_GWANRI: "존치관리구역",
}

# 개발소요 **양(陽)** 신호 — 비아파트 재개발 관점에서 가치가 있는 유형.
# 재건축(공동, BZ105)은 아파트 단지 재건축이라 제외한다.
# 청년안심주택·미리내집(BZ303/306)은 임대주택 공급이라 매수 가치와 무관해 제외.
POSITIVE_CODES: tuple[str, ...] = (
    CODE_MOATOWN, CODE_SOGYUMO_JAEGAEBAL, CODE_JAEGAEBAL_JUTAEK,
    CODE_JAEGAEBAL_DOSI, CODE_CHOKJIN_GUYEOK, CODE_SIN_TONG,
    CODE_GARO_JUTAEK, CODE_DOSIM_BOKHAP, CODE_SOGYUMO_JAEGEONCHUK,
    CODE_JAEGEONCHUK_DANDOK, CODE_JUGEO_GWANRI, CODE_JUGEO_JEONGBI,
    CODE_CHOKJIN_JIGU, CODE_JAYUL_JUTAEK,
    CODE_JANGGI_JEONSE, CODE_YEOKSEGWON_HWALSEONG,
)
# 개발소요 **음(陰)** 신호 — 존치구역은 개발에서 제외된 곳이라 오히려 감점 사유다.
NEGATIVE_CODES: tuple[str, ...] = (CODE_JONCHI_JEONGBI, CODE_JONCHI_GWANRI)

# 기본 대상 = 양 + 음 (음도 로드해야 감점할 수 있다).
# 중개사가 '모아타운'이라 부르는 것이 행정 코드로는 가로주택정비인 경우가
# 실측됐고(상봉역 6구역), '공공재개발'은 BZ103 재개발(주택정비형)이었다.
# 어휘와 코드가 1:1이 아니므로 계열을 넓게 본다.
DEFAULT_TARGET_CODES: tuple[str, ...] = POSITIVE_CODES + NEGATIVE_CODES

SOURCE_CRS: str = "EPSG:5174"
TARGET_CRS: str = "EPSG:4326"
SHP_MEMBER_SUFFIX: str = "UPIS_C_UQ120.shp"
DBF_MEMBER_SUFFIX: str = "UPIS_C_UQ120.dbf"
_SHAPE_TYPE_POLYGON: int = 5
_DBF_DELETED_FLAG: bytes = b"*"
_DBF_ENCODING: str = "cp949"


@dataclass(frozen=True)
class Zone:
    """개발구역 1건 (불변).

    Attributes:
        zone_uid: 고유 식별자 (레코드 인덱스 기반).
        type_code: 사업유형 코드 (``BZ201`` 등).
        type_name: 사람이 읽는 유형명.
        name: 구역명 / 대표지번 (``DGM_NM``).
        stage_code: 추진단계 코드 (``PROPEL_CD``).
        area_sqm: 면적(㎡).
        district_code: 자치구 코드 (``SIGNGU_SE``).
        polygon: shapely Polygon/MultiPolygon (EPSG:5174 좌표).
    """

    zone_uid: str
    type_code: str
    type_name: str
    name: str
    stage_code: str
    area_sqm: float
    district_code: str
    polygon: Any


def _read_dbf_records(data: bytes) -> tuple[list[str], list[dict[str, str]]]:
    """DBF 바이너리에서 필드명과 레코드를 읽는다.

    Args:
        data: ``.dbf`` 파일 전체 바이트.

    Returns:
        ``(필드명 리스트, 레코드 dict 리스트)``.

    Raises:
        ValueError: 헤더가 손상됐을 때.
    """
    if len(data) < 32:
        raise ValueError("DBF 헤더가 너무 짧다")
    _ver, _yy, _mm, _dd, record_count, header_len, record_len = struct.unpack(
        "<BBBBIHH", data[:12]
    )
    fields: list[tuple[str, int]] = []
    position = 32
    while position < header_len - 1:
        chunk = data[position:position + 32]
        if not chunk or chunk[0] == 0x0D:
            break
        name = chunk[:11].split(b"\x00")[0].decode("ascii", "ignore").strip()
        length = chunk[16]
        fields.append((name, length))
        position += 32

    records: list[dict[str, str]] = []
    offset = header_len
    for _ in range(record_count):
        row = data[offset:offset + record_len]
        offset += record_len
        if not row or row[:1] == _DBF_DELETED_FLAG:
            records.append({})
            continue
        cursor = 1
        entry: dict[str, str] = {}
        for name, length in fields:
            raw = row[cursor:cursor + length]
            cursor += length
            entry[name] = raw.decode(_DBF_ENCODING, "ignore").strip()
        records.append(entry)
    return [name for name, _ in fields], records


def _iter_shp_polygons(data: bytes) -> Iterator[tuple[int, list[list[tuple[float, float]]]]]:
    """SHP 바이너리에서 폴리곤 링을 순회한다.

    Args:
        data: ``.shp`` 파일 전체 바이트.

    Yields:
        ``(레코드 인덱스(0-based), 링 리스트)``. 각 링은 (x, y) 좌표 리스트.
    """
    position = 100  # 헤더 고정 길이
    index = 0
    total = len(data)
    while position + 8 <= total:
        _record_number, content_len = struct.unpack(">II", data[position:position + 8])
        position += 8
        end = position + content_len * 2
        body = data[position:end]
        position = end
        if len(body) < 4:
            index += 1
            continue
        shape_type = struct.unpack("<I", body[:4])[0]
        if shape_type != _SHAPE_TYPE_POLYGON:
            index += 1
            continue
        part_count, point_count = struct.unpack("<II", body[36:44])
        parts = list(struct.unpack(f"<{part_count}I", body[44:44 + part_count * 4]))
        points_offset = 44 + part_count * 4
        coords = struct.unpack(
            f"<{point_count * 2}d", body[points_offset:points_offset + point_count * 16]
        )
        rings: list[list[tuple[float, float]]] = []
        for part_index, start in enumerate(parts):
            stop = parts[part_index + 1] if part_index + 1 < len(parts) else point_count
            ring = [
                (coords[i * 2], coords[i * 2 + 1]) for i in range(start, stop)
            ]
            if len(ring) >= 4:
                rings.append(ring)
        yield index, rings
        index += 1


def rings_to_geometry(rings: Sequence[Sequence[tuple[float, float]]]) -> Any:
    """shp 링 목록을 조각·구멍을 가려 도형으로 만든다.

    shp 규약: 바깥 링은 시계 방향, 구멍은 반시계 방향이다. 구멍은 자기를 품은 바깥 링에 붙인다.
    바깥 링이 하나도 없으면(방향이 뒤집혀 저장된 자료) 예전 방식(첫 링 + 구멍)으로 읽는다.

    Args:
        rings: 링 목록. 각 링은 (x, y) 좌표 목록.

    Returns:
        shapely Polygon 또는 MultiPolygon.

    Raises:
        ValueError: 링이 비었을 때.
    """
    from shapely.geometry import LinearRing, MultiPolygon, Polygon

    usable = [list(ring) for ring in rings if len(ring) >= 4]
    if not usable:
        raise ValueError("쓸 수 있는 링이 없다")
    shells = [ring for ring in usable if not LinearRing(ring).is_ccw]
    holes = [ring for ring in usable if LinearRing(ring).is_ccw]
    if not shells:
        return Polygon(usable[0], usable[1:] or None)
    shell_polygons = [Polygon(shell) for shell in shells]
    holes_by_shell: dict[int, list[list[tuple[float, float]]]] = {i: [] for i in range(len(shells))}
    for hole in holes:
        probe = Polygon(hole).representative_point()
        owner = next((i for i, shell in enumerate(shell_polygons) if shell.contains(probe)), None)
        if owner is not None:
            holes_by_shell[owner].append(hole)
    parts = [Polygon(shell, holes_by_shell[i] or None) for i, shell in enumerate(shells)]
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def load_zones(
    zip_path: Path,
    *,
    target_codes: Sequence[str] = DEFAULT_TARGET_CODES,
    district_code: str | None = None,
) -> list[Zone]:
    """서울시 도시계획사업 zip 에서 대상 구역 폴리곤을 로드한다.

    Args:
        zip_path: 다운로드한 zip 경로.
        target_codes: 로드할 사업유형 코드. 기본은 소규모정비 계열 + 신통기획.
        district_code: 자치구 코드로 필터 (``"11260"`` 중랑구 등). ``None`` 이면 전체.

    Returns:
        :class:`Zone` 리스트.

    Raises:
        FileNotFoundError: zip 안에 shp/dbf 가 없을 때.
        RuntimeError: shapely 가 설치되지 않았을 때.
    """
    try:
        import shapely  # noqa: F401 — 설치 확인만 한다(도형은 rings_to_geometry 가 만든다)
    except ImportError as exc:  # pragma: no cover — 설치 누락 시
        raise RuntimeError("shapely 가 필요하다: pip install shapely") from exc

    with zipfile.ZipFile(zip_path) as archive:
        shp_name = next(
            (n for n in archive.namelist() if n.endswith(SHP_MEMBER_SUFFIX)), None
        )
        dbf_name = next(
            (n for n in archive.namelist() if n.endswith(DBF_MEMBER_SUFFIX)), None
        )
        if not shp_name or not dbf_name:
            raise FileNotFoundError(f"zip 안에 shp/dbf 가 없다: {zip_path}")
        shp_data = archive.read(shp_name)
        dbf_data = archive.read(dbf_name)

    _fields, records = _read_dbf_records(dbf_data)
    wanted = set(target_codes)
    zones: list[Zone] = []

    for index, rings in _iter_shp_polygons(shp_data):
        if index >= len(records):
            break
        attributes = records[index]
        if not attributes:
            continue
        type_code = attributes.get("SCLAS_CL", "")
        if type_code not in wanted:
            continue
        if district_code and attributes.get("SIGNGU_SE", "") != district_code:
            continue
        if not rings:
            continue
        # 링 방향으로 조각·구멍을 가린다. 예전처럼 '첫 링 + 나머지는 구멍'으로 읽으면
        # 떨어진 조각이 여러 개인 구역(서울 80건)의 두 번째 조각부터 판정에서 빠졌다.
        try:
            polygon = rings_to_geometry(rings)
            if not polygon.is_valid:
                polygon = polygon.buffer(0)
        except Exception as exc:  # noqa: BLE001 — 손상 도형 1건이 전체를 막으면 안 된다
            logger.warning("폴리곤 생성 실패 idx={}: {}", index, exc)
            continue
        try:
            area = float(attributes.get("DGM_AR") or 0)
        except ValueError:
            area = 0.0
        zones.append(Zone(
            zone_uid=f"UQ120-{index}",
            type_code=type_code,
            type_name=ZONE_TYPE_NAMES.get(type_code, type_code),
            name=attributes.get("DGM_NM", ""),
            stage_code=attributes.get("PROPEL_CD", ""),
            area_sqm=area,
            district_code=attributes.get("SIGNGU_SE", ""),
            polygon=polygon,
        ))
    logger.info(
        "구역 폴리곤 {}개 로드 (유형 {}, 자치구={})",
        len(zones), sorted(wanted), district_code or "전체",
    )
    return zones


@lru_cache(maxsize=2)
def _get_transformer(source_crs: str, target_crs: str) -> Any:
    """좌표 변환기를 캐시해서 반환한다.

    Args:
        source_crs: 원본 좌표계.
        target_crs: 대상 좌표계.

    Returns:
        pyproj Transformer.

    Raises:
        RuntimeError: pyproj 가 설치되지 않았을 때.
    """
    try:
        from pyproj import Transformer
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("pyproj 가 필요하다: pip install pyproj") from exc
    return Transformer.from_crs(source_crs, target_crs, always_xy=True)


def wgs84_to_source(lat: float, lon: float) -> tuple[float, float]:
    """WGS84 위경도를 shp 좌표계(EPSG:5174)로 변환한다.

    네이버 매물 좌표는 WGS84 이고 shp 는 EPSG:5174 다. 변환 없이 비교하면
    전부 미스가 난다.

    Args:
        lat: 위도.
        lon: 경도.

    Returns:
        ``(x, y)`` EPSG:5174 좌표.
    """
    transformer = _get_transformer(TARGET_CRS, SOURCE_CRS)
    x, y = transformer.transform(lon, lat)
    return float(x), float(y)


__all__ = [
    "Zone",
    "load_zones",
    "rings_to_geometry",
    "wgs84_to_source",
    "ZONE_TYPE_NAMES",
    "DEFAULT_TARGET_CODES",
    "POSITIVE_CODES",
    "NEGATIVE_CODES",
    "CODE_MOATOWN",
    "CODE_SIN_TONG",
    "CODE_GARO_JUTAEK",
    "CODE_JAYUL_JUTAEK",
    "CODE_SOGYUMO_JAEGEONCHUK",
    "CODE_SOGYUMO_JAEGAEBAL",
    "CODE_JAEGAEBAL_DOSI",
    "CODE_JAEGAEBAL_JUTAEK",
    "CODE_JAEGEONCHUK_DANDOK",
    "CODE_JUGEO_GWANRI",
    "CODE_JUGEO_JEONGBI",
    "CODE_CHOKJIN_JIGU",
    "CODE_CHOKJIN_GUYEOK",
    "CODE_JONCHI_JEONGBI",
    "CODE_JONCHI_GWANRI",
    "CODE_DOSIM_BOKHAP",
    "CODE_JANGGI_JEONSE",
    "CODE_YEOKSEGWON_HWALSEONG",
    "SOURCE_CRS",
    "TARGET_CRS",
]

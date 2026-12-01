"""브이월드(국토교통부 연속주제) 정비 구역 지도 — 서울 공식 지도에 없는 아주 초기 구역·경기도 구역을 지도로 판정한다.

- 30410 정비예정구역/정비계획을수립중인지역(UD630): '정비예정구역 입안(사가정역세권)', '정비계획 수립중인 지역' 같은
  행위제한 구역. 서울시 도시계획사업 지도(OA-22712)에 아직 없는 초기 단계다.
- 30335 정비구역(UD602): 지정·고시된 정비구역(전국 — 경기도 판정용).
파일: data/geo/vworld/{dsId}_LSMD_CONT_*_5174_{시도}.zip (EPSG:5174 판 — 기존 서울 지도와 같은 좌표계).
알파가 브이월드에 로그인해 받은 파일만 쓴다(로그인 확인을 건너뛰지 않는다).
"""
from __future__ import annotations

import logging
import re
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from naver_land.geodata import _iter_shp_polygons, _read_dbf_records, rings_to_geometry, wgs84_to_source

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VWORLD_DIR = PROJECT_ROOT / "data" / "geo" / "vworld"
KIND = {"30410": "정비예정구역(계획 수립 중)", "30335": "정비구역(국토부)"}

log = logging.getLogger("vworld_zones")


@dataclass(frozen=True)
class VworldZone:
    kind: str
    name: str
    remark: str
    notice_date: str
    polygon: Any
    crs: str = "EPSG:5174"  # 파일마다 다르다(_5174_ 판 = 5174, 아니면 .prj 의 좌표계 — 2026-11판은 EPSG:5186)


def _clean(value: str | None) -> str:
    """dbf 빈 칸은 널 문자(\x00)로 채워져 온다 — 지우고 앞뒤 공백도 지운다."""
    return (value or "").replace("\x00", "").strip()


def _zone_name(record: dict[str, str], kind: str) -> str:
    alias = _clean(record.get("ALIAS"))
    if alias:
        return alias
    remark = _clean(record.get("REMARK"))
    return (remark[:30] + "…") if len(remark) > 30 else (remark or kind)


def _file_crs(archive: zipfile.ZipFile) -> str:
    """압축 안 .prj 로 좌표계를 정한다. 못 읽으면 EPSG:5174."""
    prj = next((n for n in archive.namelist() if n.lower().endswith(".prj")), None)
    if not prj:
        return "EPSG:5174"
    try:
        from pyproj import CRS

        crs = CRS.from_wkt(archive.read(prj).decode("utf-8", "replace"))
        if crs.is_bound:  # 브이월드 2026-11판 .prj 는 'EPSG:5186 → WGS84' 묶음 모양이다
            crs = crs.source_crs
        epsg = crs.to_epsg()
        return f"EPSG:{epsg}" if epsg else crs.to_wkt()
    except Exception:  # noqa: BLE001
        return "EPSG:5174"


def load_vworld_zones(folder: Path = VWORLD_DIR) -> list[VworldZone]:
    zones: list[VworldZone] = []
    for path in sorted(folder.glob("*.zip")) if folder.exists() else []:
        ds = path.name.split("_", 1)[0]
        kind = KIND.get(ds, "정비 구역")
        try:
            archive = zipfile.ZipFile(path)
            dbf = next(n for n in archive.namelist() if n.lower().endswith(".dbf"))
            _, records = _read_dbf_records(archive.read(dbf))
            shapes = list(_iter_shp_polygons(archive.read(dbf[:-4] + ".shp")))
            crs = _file_crs(archive)
        except (OSError, StopIteration, zipfile.BadZipFile) as error:
            log.warning("브이월드 파일을 못 읽음 %s: %s", path.name, error)
            continue
        for (index, rings), record in zip(shapes, records):
            geometry = rings_to_geometry(rings)
            if geometry is None or geometry.is_empty:
                continue
            zones.append(VworldZone(kind, _zone_name(record, kind), _clean(record.get("REMARK")),
                                    _clean(record.get("NTFDATE")), geometry, crs))
    return zones


class VworldJudge:
    """위경도 → 들어 있는 브이월드 구역(없으면 None)."""

    def __init__(self, zones: list[VworldZone]) -> None:
        self.zones = zones
        # 좌표계별로 나눠 따로 찾는다(파일마다 좌표계가 다를 수 있다)
        self._groups: dict[str, tuple[list[VworldZone], Any, Any]] = {}
        if zones:
            from pyproj import Transformer
            from shapely.strtree import STRtree

            by_crs: dict[str, list[VworldZone]] = {}
            for zone in zones:
                by_crs.setdefault(zone.crs, []).append(zone)
            for crs, group in by_crs.items():
                transformer = None if crs == "EPSG:5174" else Transformer.from_crs("EPSG:4326", crs, always_xy=True)
                self._groups[crs] = (group, STRtree([z.polygon for z in group]), transformer)

    def __len__(self) -> int:
        return len(self.zones)

    def find(self, lat: Any, lon: Any) -> VworldZone | None:
        if not self._groups:
            return None
        try:
            lat_f, lon_f = float(lat), float(lon)
        except (TypeError, ValueError):
            return None
        from shapely.geometry import Point

        # 초기 단계(정비예정구역)를 먼저 돌려준다 — 같은 필지가 둘 다에 들면 더 이른 단계가 의미 있다
        hits: list[VworldZone] = []
        for crs, (group, tree, transformer) in self._groups.items():
            x, y = wgs84_to_source(lat_f, lon_f) if transformer is None else transformer.transform(lon_f, lat_f)
            point = Point(x, y)
            hits.extend(group[int(i)] for i in tree.query(point) if group[int(i)].polygon.covers(point))
        hits.sort(key=lambda z: 0 if z.kind.startswith("정비예정") else 1)
        return hits[0] if hits else None


@lru_cache(maxsize=1)
def default_judge() -> VworldJudge:
    judge = VworldJudge(load_vworld_zones())
    log.info("브이월드 구역 %d개 로드", len(judge))
    return judge


def apply_vworld(fields: dict[str, Any], row: dict[str, Any], judge: VworldJudge | None = None) -> dict[str, Any]:
    """공식 지도로 '안'이 아닌 매물이 브이월드 구역 안이면 '안'으로 올린다(초기 단계).
    지도에 없다고 '밖'으로 정하지 않는다 — 경기 국토부 지도는 성남·안양·하남 정비예정구역이 거의 비어 있다
    (2026-12-01 확인). '밖' 확정은 재개발닷컴이 한다."""
    if fields.get("구역판정") in ("안",):
        return fields
    judge = judge or default_judge()
    zone = judge.find(row.get("위도"), row.get("경도"))
    if not zone:
        return fields
    stage = "정비계획 입안·수립 중" if zone.kind.startswith("정비예정") else "정비구역 지정"
    date = re.sub(r"(\d{4})(\d{2})(\d{2})", r"\1-\2-\3", zone.notice_date) if zone.notice_date else ""
    fields.update({"구역판정": "안", "구역명": zone.name, "구역유형": zone.kind,
                   "구역단계": f"{stage}{f' (고시 {date})' if date else ''}", "경계거리m": ""})
    return fields

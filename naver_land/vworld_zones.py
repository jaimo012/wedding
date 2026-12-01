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


def _zone_name(record: dict[str, str], kind: str) -> str:
    alias = (record.get("ALIAS") or "").strip()
    if alias:
        return alias
    remark = (record.get("REMARK") or "").strip()
    return (remark[:30] + "…") if len(remark) > 30 else (remark or kind)


def load_vworld_zones(folder: Path = VWORLD_DIR) -> list[VworldZone]:
    zones: list[VworldZone] = []
    for path in sorted(folder.glob("*_5174_*.zip")) if folder.exists() else []:
        ds = path.name.split("_", 1)[0]
        kind = KIND.get(ds, "정비 구역")
        try:
            archive = zipfile.ZipFile(path)
            dbf = next(n for n in archive.namelist() if n.lower().endswith(".dbf"))
            _, records = _read_dbf_records(archive.read(dbf))
            shapes = list(_iter_shp_polygons(archive.read(dbf[:-4] + ".shp")))
        except (OSError, StopIteration, zipfile.BadZipFile) as error:
            log.warning("브이월드 파일을 못 읽음 %s: %s", path.name, error)
            continue
        for (index, rings), record in zip(shapes, records):
            geometry = rings_to_geometry(rings)
            if geometry is None or geometry.is_empty:
                continue
            zones.append(VworldZone(kind, _zone_name(record, kind), (record.get("REMARK") or "").strip(),
                                    (record.get("NTFDATE") or "").strip(), geometry))
    return zones


class VworldJudge:
    """위경도 → 들어 있는 브이월드 구역(없으면 None)."""

    def __init__(self, zones: list[VworldZone]) -> None:
        self.zones = zones
        self._tree = None
        if zones:
            from shapely.strtree import STRtree

            self._tree = STRtree([z.polygon for z in zones])

    def __len__(self) -> int:
        return len(self.zones)

    def find(self, lat: Any, lon: Any) -> VworldZone | None:
        if not self._tree:
            return None
        try:
            x, y = wgs84_to_source(float(lat), float(lon))
        except (TypeError, ValueError):
            return None
        from shapely.geometry import Point

        point = Point(x, y)
        for index in self._tree.query(point):
            zone = self.zones[int(index)]
            if zone.polygon.covers(point):
                return zone
        return None


@lru_cache(maxsize=1)
def default_judge() -> VworldJudge:
    judge = VworldJudge(load_vworld_zones())
    log.info("브이월드 구역 %d개 로드", len(judge))
    return judge


def apply_vworld(fields: dict[str, Any], row: dict[str, Any], judge: VworldJudge | None = None) -> dict[str, Any]:
    """공식 지도로 '안'이 아닌 매물이 브이월드 구역 안이면 '안'으로 올린다(초기 단계)."""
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

"""오늘의경매 목록 한 줄을 표 한 줄로 바꾸고 1차 판정(특수물건·층·면적)을 붙이는 순수 함수."""
from __future__ import annotations

import re
from typing import Any, Sequence

SQUARE_METER_PER_PYEONG = 3.3058
EXCLUSIVE_MIN_SQM = 50.0
EXCLUSIVE_MIN_PYEONG = round(EXCLUSIVE_MIN_SQM / SQUARE_METER_PER_PYEONG, 2)  # 15.13평
NO_ELEVATOR_FLOOR_LIMIT = 4

# 실거주 목적이라 무조건 뺀다 (2026-12-01 알파 지시 + 11월 핸드오프 교훈).
EXCLUDE_TAG_KEYWORDS: tuple[str, ...] = (
    "지분", "법정지상권", "유치권", "건물만", "토지만", "대지권미등기", "대지권 미등기",
    "위반건축물", "분묘", "농지취득", "재매각", "재진행",
)
# 매각물건명세서로 보증금·배당요구를 확인해야 통과. 확인 못 하면 제외.
RIGHTS_CHECK_KEYWORDS: tuple[str, ...] = (
    "대항력", "선순위", "임차권등기", "가처분", "가등기", "예고등기",
)

_CASE_PATTERN = re.compile(r"^\s*(\d{4}-\d+)\s*(?:\[(\d+)\])?\s*")
_BRACKET_PATTERN = re.compile(r"\[([^\]]*)\]")
_LAND_PATTERN = re.compile(r"토지\s*([\d.]+)\s*평")
_BUILDING_PATTERN = re.compile(r"건물\s*([\d.]+)\s*평")
_BASEMENT_PATTERN = re.compile(r"(지하|제지|지층|반지하|B\d)")
_FLOOR_PATTERN = re.compile(r"(?:제\s*)?(\d+)\s*층")
_DONG_IN_PARENS = re.compile(r"\(([가-힣]+\d*가?동?\d*가?)[,)]")
_DONG_IN_JIBUN = re.compile(r"(?:구|시)\s+([가-힣]+\d*가|[가-힣]+동\d*가?)\s+\d")


def to_won(text: str) -> int | None:
    """'295,000,000' → 295000000. 숫자가 없으면 None."""
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else None


def parse_status(text: str) -> tuple[str, int, int | None]:
    """'유찰 (4회) (41%)' → ('유찰', 4, 41). '신건 (100%)' → ('신건', 0, 100)."""
    status = (text or "").split("(")[0].strip()
    count_match = re.search(r"(\d+)\s*회", text or "")
    ratio_match = re.search(r"(\d+)\s*%", text or "")
    return status, int(count_match.group(1)) if count_match else 0, int(ratio_match.group(1)) if ratio_match else None


def parse_floor(address: str) -> tuple[str, int | None]:
    """주소에서 층을 읽는다. ('지하'|'1층'|''|'알수없음', 층수)."""
    without_parens = re.sub(r"\([^)]*\)", "", address)  # '(화양동,○○빌라)' 안의 쉼표를 먼저 걷어낸다
    unit_part = without_parens.split(",")[-1] if "," in without_parens else without_parens
    if _BASEMENT_PATTERN.search(unit_part):
        return "지하", None
    floors = _FLOOR_PATTERN.findall(unit_part)
    if not floors:
        unit_match = re.search(r"(\d{3,4})\s*호", unit_part)
        if unit_match:  # '301호' → 3층으로 추정
            floor = int(unit_match.group(1)) // 100
            return ("1층" if floor == 1 else ""), floor
        return "알수없음", None
    floor = int(floors[-1])
    return ("1층" if floor == 1 else ""), floor


def guess_dong(address: str) -> str:
    """'(화양동,○○빌라)' 또는 '광진구 중곡동 149-51' 에서 법정동을 뽑는다."""
    match = _DONG_IN_PARENS.search(address) or _DONG_IN_JIBUN.search(address)
    if not match:
        return ""
    dong = match.group(1)
    return re.sub(r"\d+동$", "동", dong) if not dong.endswith("가") else dong


def split_case_cell(cell: str) -> dict[str, Any]:
    """'2024-63752 [5] 서울특별시 광진구 ... [대항력임차인][토지 2.42평 / 건물 7.77평]' 을 나눈다."""
    text = (cell or "").strip()
    case_match = _CASE_PATTERN.match(text)
    case_no = case_match.group(1) if case_match else ""
    item_no = case_match.group(2) if case_match and case_match.group(2) else ""
    rest = text[case_match.end():] if case_match else text
    first_bracket = rest.find("[")
    address = (rest[:first_bracket] if first_bracket >= 0 else rest).strip()
    tags: list[str] = []
    for group in _BRACKET_PATTERN.findall(rest):
        if "평" in group and ("토지" in group or "건물" in group):
            continue
        tags.extend(t.strip() for t in group.split(",") if t.strip())
    land = _LAND_PATTERN.search(rest)
    building = _BUILDING_PATTERN.search(rest)
    return {
        "사건번호": case_no,
        "물건번호": item_no,
        "주소": address,
        "특수태그": tags,
        "토지평": float(land.group(1)) if land else None,
        "건물평": float(building.group(1)) if building else None,
    }


def screen_auction(row: dict[str, Any]) -> tuple[str, str]:
    """1차 판정 ('통과'|'권리확인'|'보류'|'탈락', 사유). 구역 판정은 하지 않는다."""
    drops: list[str] = []
    holds: list[str] = []
    rights: list[str] = []
    tags = row.get("특수태그") or []
    for tag in tags:
        if any(keyword in tag for keyword in EXCLUDE_TAG_KEYWORDS):
            drops.append(f"특수물건({tag})")
        elif any(keyword in tag for keyword in RIGHTS_CHECK_KEYWORDS):
            rights.append(tag)
    building = row.get("건물평")
    if building is None:
        holds.append("면적 확인 필요")
    elif building < EXCLUSIVE_MIN_PYEONG:
        drops.append(f"건물 {building}평 < {EXCLUSIVE_MIN_PYEONG}평(전용 50㎡)")
    floor_mark = row.get("층표시")
    if floor_mark in ("지하", "1층"):
        drops.append(floor_mark)
    elif floor_mark == "알수없음":
        holds.append("층 확인 필요")
    floor = row.get("층")
    if floor is not None and floor >= NO_ELEVATOR_FLOOR_LIMIT:
        holds.append(f"{floor}층 — 엘리베이터 확인(없으면 감점)")
    if drops:
        return "탈락", "; ".join(drops)
    if rights:
        return "권리확인", "매각물건명세서로 보증금·배당요구 확인 — 미확인이면 제외: " + ", ".join(rights)
    if holds:
        return "보류", "; ".join(holds)
    return "통과", ""


def build_auction_row(cells: Sequence[str], area_name: str, collected_on: str) -> dict[str, Any] | None:
    """목록 칸 배열(td 글자)로 표 한 줄을 만든다. 형식이 다르면 None."""
    if len(cells) < 6:
        return None
    date_court, case_cell, prices, status_cell = cells[2], cells[3], cells[4], cells[5]
    parts = split_case_cell(case_cell)
    if not parts["사건번호"]:
        return None
    date_match = re.search(r"(\d{4})\.(\d{2})\.(\d{2})", date_court)
    court_match = re.search(r"([가-힣]+지방법원(?:\s*[가-힣]+지원)?|[가-힣]+지원)", date_court)
    price_numbers = re.findall(r"[\d,]{5,}", prices)
    status, fail_count, ratio = parse_status(status_cell)
    floor_mark, floor = parse_floor(parts["주소"])
    row: dict[str, Any] = {
        "수집일": collected_on,
        "지역": area_name,
        "매각기일": "-".join(date_match.groups()) if date_match else "",
        "법원": court_match.group(1) if court_match else "",
        "사건번호": parts["사건번호"],
        "물건번호": parts["물건번호"],
        "사건키": f"{parts['사건번호']}#{parts['물건번호'] or '1'}",
        "주소": parts["주소"],
        "동": guess_dong(parts["주소"]),
        "특수태그": "|".join(parts["특수태그"]),
        "토지평": parts["토지평"],
        "건물평": parts["건물평"],
        "건물㎡": round(parts["건물평"] * SQUARE_METER_PER_PYEONG, 2) if parts["건물평"] else None,
        "감정가": to_won(price_numbers[0]) if price_numbers else None,
        "최저가": to_won(price_numbers[1]) if len(price_numbers) > 1 else None,
        "상태": status,
        "유찰횟수": fail_count,
        "최저가율%": ratio,
        "층표시": floor_mark,
        "층": floor,
    }
    verdict, reason = screen_auction({**row, "특수태그": parts["특수태그"]})
    row["1차판정"] = verdict
    row["판정사유"] = reason
    return row

"""매물 추천 규칙(순수 함수) — 매수 제한(유형별), 필요 현금, 추천 점수(장점·단점).
데이터를 읽고 거르는 건 naver_land.recommend, 카드 글은 naver_land.recommend_card.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = PROJECT_ROOT / "notes" / "recommend_rules.json"
SALE_OK, SALE_IF, SALE_CHECK, SALE_NO = "가능", "조건부", "확인 필요", "불가"
SALE_RANK = {SALE_OK: 0, SALE_IF: 1, SALE_CHECK: 2, SALE_NO: 3}
SMALL_TYPES = re.compile(r"가로|소규모|모아|자율주택")
AFTER_UNION = re.compile(r"조합설립인가(?!추진)|조합설립완료|사업시행|관리처분|착공")
# 아파트를 새로 짓지 않는 사업(저층 주거지 보존·개선) — 국토부 '정비구역' 지도에 섞여 나온다(혜화동 성곽마을 등)
NO_NEW_HOUSING = re.compile(r"주거환경관리|도시재생|관리형|존치")
# 집이 아닌 매물(근린생활시설·오피스텔) — 주택담보대출(생애최초 LTV)이 안 되고, 재개발에서 아파트 분양 대상이 아닐 수 있다.
# 중개사 광고 문구('아파트·빌라·오피스텔 전문')에 안 걸리게, 이 집을 가리키는 표현만 잡는다.
NOT_HOUSING_USE = re.compile(r"업무시설|근린생활|숙박|판매")
NOT_HOUSING_TEXT = re.compile(
    r"(건축물대장상|대장상|공부상|용\s*도\s*:?)\s*(은|는|으로)?\s*(제?\s*\d\s*종\s*)?(근린생활|근생|오피스텔|업무시설)"
    r"|주거용\s*오피스텔|오피스텔\s*(입니다|로\s*(되어|등재|등제)|등기|\s*취득세)|근생\s*(물건|빌라)|\d\s*종\s*근린생활시설")
# 알파 기준(2026-12-02): 역세권 장기전세 계열은 임대(장기전세) 비율이 높아 사업성이 낮은 곳이 많다 → 감점
STATION_RENTAL = re.compile(r"역세권|장기전세")
STATION_RENTAL_PENALTY = -2
# 알파 기준(2026-12-02): 모아·가로·소규모는 조합설립인가 뒤엔 조합원 지위를 넘길 수 없어(투기과열지구) 사실상 못 판다
#   → '살다가 단계 오르면 매도' 전략에서 중도 하차가 어렵다 = 위험. 감점 + 경고.
LOCK_IN_PENALTY = -2
LOCK_IN_CAUTION = ("중도 하차 어려움 — 모아·가로·소규모는 조합설립인가가 나면 팔아도 산 사람이 조합원이 못 돼(현금청산) "
                   "사실상 아파트 될 때까지 들고 가는 집이야(예외: 10년 보유·5년 거주 등).")
LOCK_IN_SOON = "조합설립인가추진"  # 단계에 이 말이 있으면 인가가 가까움
# 알파 기준(2026-12-02): '사전검토' 단계는 구역 경계·사업 방식이 안 정해졌다 → 감점 없이 눈에 띄게 경고
PRE_REVIEW = "사전검토"
PRE_REVIEW_CAUTION = ("사전검토 단계 — 구역 경계·사업 방식(조합 재개발인지)이 아직 안 정해졌어. "
                      "사전검토는 주민 동의 40%로 시작하는 첫 단계라 경계가 바뀌거나 사업이 멈출 수 있어. 신중히 봐.")
# 2026-12-10 알파 "적용해"(갈현 434 보류, 상도17·신림 10-10 제외): '추진준비·사전검토'는 감점 −1 + 경고
VERY_EARLY = re.compile(r"추진\s*준비|사전\s*검토")
VERY_EARLY_PENALTY = -1
PREP_CAUTION = ("추진준비 단계 — 주민들이 준비위를 꾸린 정도라 후보지 선정·구역 지정 전이야. "
                "사업이 시작될지부터 불확실해서 오래 묶일 수 있어.")
# 2026-12-10 알파 "적용해"(행촌 21m·봉천 28m 제외): 역보다 20m 넘게 높으면 −2 + 로드뷰 경사 확인 경고
HILL_CLIMB_M = 20
HILL_PENALTY = -2
# 2026-12-10 알파 "적용해"(2666077079·2663957588 제외): 매도인이 전세·월세로 남는 '조건'이면 추천에서 뺀다.
#   바로 못 들어가서 생애최초 대출의 6개월 안 전입과 부딪힌다. '전세로도 가능'처럼 고를 수 있는 건 경고만.
SELLER_STAYS = re.compile(r"(매도인|집주인|주인|소유자)[^.\n]{0,25}(전세|월세|임차)[^.\n]{0,20}(거주|살)")
SELLER_STAYS_OPTIONAL_TAIL = re.compile(r"^\s*(가능|할\s*수|하실\s*수)")  # '거주' 바로 뒤: '거주가능'·'거주할수 있는'
SELLER_STAYS_OPTIONAL_IN = re.compile(r"로도|또는")  # '전세로도 거주'·'전세/또는 월세거주'
SELLER_STAYS_REASON = "매도인이 세입자로 남는 조건"
SELLER_STAYS_CAUTION = "매도인이 전세·월세로 남는 선택지가 있는 매물 — 바로 입주(생애최초 6개월 전입) 조건인지 중개사에게 확인"
# 역 기준(2026-12-02 알파): 600m 넘으면 −1, 환승역 +1, 비선호역(notes 목록) −1
FAR_STATION_PENALTY = -1
STATION_PREFS_PATH = PROJECT_ROOT / "config" / "station_prefs.json"
try:
    STATION_PREFS: dict[str, Any] = json.loads(STATION_PREFS_PATH.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    STATION_PREFS = {}
REDEV_TYPES = re.compile(r"재개발|신속통합|재정비|주택정비형|정비구역|정비예정")


def load_rules(path: Path = RULES_PATH) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"추천 기준 파일 없음: {path} — 예산·일정은 notes/ 에 둔다")
    return json.loads(path.read_text(encoding="utf-8"))


def _pairs(zone_type: str, stage: str) -> list[tuple[str, str]]:
    """'A / B' 로 이어진 구역 유형·단계를 짝짓는다. 개수가 다르면 통째로 한 짝."""
    types, stages = [t.strip() for t in zone_type.split("/")], [s.strip() for s in stage.split("/")]
    return list(zip(types, stages)) if len(types) == len(stages) else [(zone_type, stage)]


def sale_rule(zone_type: str, stage: str, landuse_signals: list[str] | None = None, zone_name: str = "") -> tuple[str, list[str]]:
    """유형별 매수 제한(notes/criteria.md, 투기과열지구 기준) → (판정, 사유들). 여러 구역이면 가장 나쁜 판정."""
    found: list[tuple[str, str]] = []
    keep_type = NO_NEW_HOUSING.search(f"{zone_name} {zone_type}")
    if keep_type:
        found.append((SALE_NO, f"'{keep_type.group(0)}' 사업 — 아파트를 새로 짓는 재개발이 아님"))
    if any("도심 공공주택" in s for s in landuse_signals or []):
        found.append((SALE_NO, "도심공공주택 복합지구 — 후보지 발표 뒤 취득하면 현금청산"))
    for kind, step in _pairs(str(zone_type or ""), str(stage or "")):
        if "도심공공" in kind:
            found.append((SALE_NO, "도심공공주택 복합사업 — 후보지 발표 뒤 취득하면 현금청산"))
        elif SMALL_TYPES.search(kind) or "재건축" in kind:
            name = "모아·가로·소규모" if SMALL_TYPES.search(kind) else "재건축"
            if AFTER_UNION.search(step):
                found.append((SALE_NO, f"{name}: 조합설립인가 뒤 취득 — 조합원 못 됨({step})"))
            else:
                found.append((SALE_IF, f"{name}: 조합설립인가 전에 취득(잔금·등기)해야 조합원"))
        elif "장기전세" in kind:
            found.append((SALE_CHECK, "역세권 장기전세 — 조합원 규칙을 따로 확인"))
        elif REDEV_TYPES.search(kind):
            found.append((SALE_NO, "재개발: 관리처분인가 뒤 — 조합원 지위 승계 막힘") if "관리처분" in step
                         else (SALE_OK, "재개발: 관리처분인가 전까지 사고팔 수 있음"))
        elif kind:
            found.append((SALE_CHECK, f"'{kind}' 유형 규칙 확인 필요"))
    if not found:
        return SALE_CHECK, ["구역 유형 모름"]
    worst = max(found, key=lambda item: SALE_RANK[item[0]])[0]
    return worst, list(dict.fromkeys(reason for _, reason in found))


def housing_problem(detail: dict[str, Any]) -> str:
    """집(공동주택)이 아니면 그 이유 한 줄, 집이면 빈 글. 건축물대장 주용도 → 설명 글 순서로 본다."""
    use = str(detail.get("주용도") or "")
    if NOT_HOUSING_USE.search(use):
        return f"건축물대장 주용도 '{use}' — 주택 아님"
    found = NOT_HOUSING_TEXT.search(str(detail.get("설명") or ""))
    return f"설명에 '{found.group(0).strip()}' — 근생·오피스텔이면 주담대·입주권 막힘" if found else ""


def region_tier(region: str, rules: dict[str, Any], station_dists: dict[str, float] | None = None) -> int:
    """지역 군(2026-12-02 알파, 숫자·구 목록은 notes/recommend_rules.json '지역군'):
    1군 = 서울 중 1군 구(강동·광진·동대문·동작·서초·성동·송파·용산·강남), 2군 = 그 밖 서울,
    3군 = 서울 중 3군 구(은평·노원·성북·관악·중랑), 4군 = 경기.
    역예외(평촌역·연신내역) 반경 안이면 그 군(2군)까지 올린다. station_dists = {역 이름: 매물까지 직선거리m}."""
    tiers = rules.get("지역군") or {}
    region = str(region or "")
    parts = region.split()
    if not region.startswith("서울"):
        base = int(tiers.get("경기_군", 4))
    elif any(gu in parts for gu in tiers.get("1군_서울구", [])):
        base = 1
    elif any(gu in parts for gu in tiers.get("3군_서울구", [])):
        base = 3
    else:
        base = int(tiers.get("서울_기본군", 2))
    exception = tiers.get("역예외") or {}
    if any(dist <= exception.get("반경m", 800) for dist in (station_dists or {}).values()):
        return min(base, int(exception.get("군", 2)))
    return base


# 구역 메모(2026-12-02 알파 피드백 — 기준 ③철회 제외·④지주택 경고·⑤신탁 시행자 지정 경고): config/zone_notes.json
ZONE_NOTES_PATH = PROJECT_ROOT / "config" / "zone_notes.json"
NOTE_DROP, NOTE_WARN = "제외", "경고"
PRESERVATION_REASON = "아파트를 새로 짓지 않는 사업(주거환경관리·도시재생 등) — 새 아파트 권리 없음"
# 기준 ⑥(2026-12-02 알파 "적용해줘"): 모아타운 밖 작은 단독 사업은 뺀다. 근거: "사업 규모가 너무 작음" 피드백 6건.
SMALL_ALONE = re.compile(r"가로주택|소규모재건축|소규모재개발|자율주택")
SMALL_ALONE_EXCEPT = re.compile(r"모아|관리지역")
SMALL_ALONE_REASON = "작은 단독 사업(가로주택·소규모재건축, 모아타운 밖) — 사업 규모가 작아 사업성 매력이 낮아"
# 이미 끝난 사업(2026-12-03: 상암2-1·연희1 '준공' 구역이 추천 후보에 올라옴 — 새 아파트를 받을 길이 없다)
DONE_STAGE = re.compile(r"준공|이전고시|조합해산|청산")
DONE_REASON = "이미 끝난 사업(준공·이전고시) — 지금 사도 새 아파트 권리가 없어"
try:
    ZONE_NOTES: list[dict[str, Any]] = json.loads(ZONE_NOTES_PATH.read_text(encoding="utf-8")).get("메모", [])
except (OSError, json.JSONDecodeError):
    ZONE_NOTES = []


def zone_flags(text: str, zone_name: str, zone_type: str, notes: list[dict[str, Any]] | None = None) -> tuple[str, list[str]]:
    """매물 글(지역·동·구역·유형·초기구역을 이은 것) → (뺄 이유, 경고들).

    뺄 이유: 구역 메모 '제외'(예: 대상지 철회) > 보존형 사업(기준 ②) > 모아타운 밖 작은 단독 사업(기준 ⑥). 없으면 "".
    """
    notes = ZONE_NOTES if notes is None else notes
    hits = [note for note in notes if note.get("포함") and all(word in text for word in note["포함"])]
    drops = [note["글"] for note in hits if note.get("처리") == NOTE_DROP]
    warnings = [note["글"] for note in hits if note.get("처리") == NOTE_WARN]
    if drops:
        return drops[0], warnings
    if DONE_STAGE.search(text):
        return DONE_REASON, warnings
    if NO_NEW_HOUSING.search(f"{zone_name} {zone_type}"):
        return PRESERVATION_REASON, warnings
    if SMALL_ALONE.search(f"{zone_name} {zone_type}") and not SMALL_ALONE_EXCEPT.search(text):
        return SMALL_ALONE_REASON, warnings
    return "", warnings


def lock_in(zone_type: str) -> bool:
    """중도 하차가 어려운 사업 유형(모아·가로·소규모·재건축 — 조합설립인가 뒤 양도 제한)."""
    return bool(SMALL_TYPES.search(str(zone_type or "")) or "재건축" in str(zone_type or ""))


MOA_TOWN = "모아타운"
# 2026-12-07 알파 "해줘"(청룡동 1535 피드백): 관리지역(빨간 선) 안이어도 초록 소구역 밖이면 사업 대상이 아니다
MOA_SUBZONE_CAUTION = "모아타운 — 빨간 선(관리지역) 안이어도 초록 소구역 밖이면 새 아파트 대상이 아니야. 재개발닷컴 지도에서 이 집 소구역부터 확인"


def cautions(zone_name: str, zone_type: str, stage: str) -> list[str]:
    """카드 맨 위에 크게 띄울 경고(점수와 별개): '사전검토' 단계, 중도 하차가 어려운 모아·가로, 모아타운 소구역 확인."""
    found = []
    if MOA_TOWN in f"{zone_name} {zone_type}":
        found.append(MOA_SUBZONE_CAUTION)
    if PRE_REVIEW in f"{zone_name} {zone_type} {stage}":
        found.append(PRE_REVIEW_CAUTION)
    elif very_early(zone_name, zone_type, stage):
        found.append(PREP_CAUTION)
    if lock_in(zone_type):
        soon = " 지금 '조합설립인가 추진 중'이라 인가가 가까워 — 2년 실거주를 채우기 전에 막힐 수 있어." if LOCK_IN_SOON in str(stage) else ""
        found.append(LOCK_IN_CAUTION + soon)
    return found


def very_early(zone_name: str, zone_type: str, stage: str) -> bool:
    """구역이 '추진준비'·'사전검토' 단계인지(2026-12-10 알파 기준 ③)."""
    return bool(VERY_EARLY.search(f"{zone_name} {zone_type} {stage}"))


def hill_caution(climb_m: Any) -> list[str]:
    """역보다 HILL_CLIMB_M 넘게 높으면 경고 한 줄(2026-12-10 알파 기준 ②). 역도 언덕 위면 못 잡으니 로드뷰로 본다."""
    climb = _number(climb_m)
    if climb is None or climb < HILL_CLIMB_M:
        return []
    return [f"언덕 — 역보다 {climb:.0f}m 높아. 로드뷰로 골목 경사·계단부터 확인"]


def seller_stays(detail: dict[str, Any] | None) -> str:
    """매도인이 전세·월세로 남는지(2026-12-10 알파 기준 ①). 반환: '조건'(빼기) · '선택'(경고만) · ''(언급 없음)."""
    text = str((detail or {}).get("설명") or "")
    match = SELLER_STAYS.search(text)
    if not match:
        return ""
    tail = text[match.end():match.end() + 8]
    optional = SELLER_STAYS_OPTIONAL_TAIL.search(tail) or SELLER_STAYS_OPTIONAL_IN.search(match.group(0))
    return "선택" if optional else "조건"


SMALL_LAND_SQM: float = 33.0  # 10평 — 알파 "대지가 너무 작다"(2026-12-03, 9.6평 매물)
SQM_PER_PYEONG: float = 3.3058


def small_land_caution(land_sqm: Any, rules: dict[str, Any] | None = None) -> list[str]:
    """대지지분이 10평(33㎡) 미만이면 경고 한 줄(빼지는 않는다 — 대지 정보 없는 매물이 많아서, 2026-12-03 알파)."""
    limit = float((rules or {}).get("대지경고㎡", SMALL_LAND_SQM))
    land = _number(land_sqm)
    if land is None or land <= 0 or land >= limit:
        return []
    return [f"대지 작음 — 대지지분 {land:.1f}㎡({land / SQM_PER_PYEONG:.1f}평): 권리가액이 작아 분담금 부담이 커"]


def _number(value: Any) -> float | None:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def cash_needed(price_manwon: float, built_year: int | None, rules: dict[str, Any]) -> dict[str, float]:
    """필요 현금(만원) = 매수가 − 대출 + 세금·중개(부대비율) + 예비비 + 수리비. 대출 = min(매수가×LTV, 기본 대출)."""
    recent = bool(built_year and built_year >= rules["최근연식_사용승인연도"])
    loan = min(price_manwon * rules["LTV"], rules["대출기본만원"])
    repair = rules["수리비만원"]["최근연식" if recent else "구축"]
    cash = price_manwon - loan + price_manwon * rules["부대비율"] + rules["예비비만원"] + repair
    return {"대출": loan, "수리비": repair, "필요현금": cash, "남는현금": rules["자기자본만원"] - cash, "최근연식": recent}


def score_items(row: dict[str, Any], detail: dict[str, Any], extra: dict[str, Any]) -> list[tuple[int, str]]:
    """(점수, 설명) 목록. 양수 = 추천 이유, 0·음수 = 걸리는 점."""
    items: list[tuple[int, str]] = []
    add = items.append
    if row.get("단계구분") == "초기":
        add((2, f"초기 단계({row.get('구역단계') or '단계 미상'})"))
    if extra["매수제한"] == SALE_OK:
        add((1, "재개발 — 관리처분 전까지 사고팔 수 있어 '살다가 매도' 전략에 맞음"))
    dist, climb = _number(row.get("역거리m")), _number(row.get("역보다높이m"))
    if dist is not None:
        far = STATION_PREFS.get("멀다_m", 600)
        near = 2 if dist <= 300 else 1 if dist <= 500 else 0 if dist <= far else FAR_STATION_PENALTY
        add((near, f"{row.get('가까운역')} {dist:.0f}m" + ("" if near > 0 else f"({far}m 넘음 — 역이 멀어)" if near < 0 else "(500m 넘음)")))
    station_name = str(row.get("가까운역") or "").split(" ")[0]
    if station_name and station_name.removesuffix("역") in STATION_PREFS.get("환승역", []):
        add((1, f"{station_name} 환승역(더블역세권)"))
    if station_name and station_name in extra.get("비선호역", []):
        add((-1, f"{station_name} — 알파 비선호역"))
    if climb is not None:
        add((1, f"평지(역과 {climb:.0f}m 차)") if climb <= 10 else (HILL_PENALTY, f"역보다 {climb:.0f}m 높음(언덕)") if climb >= HILL_CLIMB_M else (0, f"역보다 {climb:.0f}m 높음"))
    if row.get("접근판정") == "감점":
        add((-2, row.get("접근사유") or "역 접근 감점"))
    area = _number(row.get("전용㎡")) or 0
    if area >= 60:
        add((2 if area >= 70 else 1, f"전용 {area:.0f}㎡로 넓음"))
    if (_number(detail.get("욕실")) or 0) >= 2:
        add((1, "욕실 2개"))
    year = extra["연식"]
    if year and year >= extra["최근연식기준"]:
        add((1, f"{year}년 건물 — 수리비 적음"))
    share = _number(detail.get("대지지분㎡"))
    if share:
        add((2 if share >= 40 else 1 if share >= 33 else 0, f"대지지분 {share:.1f}㎡"))
    parking = str(detail.get("주차가능") or "")
    if parking in ("Y", "N"):
        add((1, "주차 가능") if parking == "Y" else (-1, "주차 불가"))
    floor, top = _number(row.get("해당층")), _number(row.get("총층"))
    if str(detail.get("엘리베이터")) in ("0", "None", "") and floor and floor >= 4:
        add((-1, f"엘리베이터 없는 {floor:.0f}층"))
    if floor and top and floor == top:
        add((0, "꼭대기 층 — 누수·단열 확인"))
    grade = extra["로드뷰등급"]
    roadview = {"좋음": (1, "로드뷰 좋음"), "보통": (0, "로드뷰 보통"), "감점": (-2, f"로드뷰 감점: {extra['로드뷰평']}")}
    add(roadview.get(grade, (0, "로드뷰 아직 안 봄")))
    if extra["입주"]["입주판정"] == "확인 필요":
        add((-1, f"입주 시점 확인 필요: {extra['입주']['입주근거']}"))
    if row.get("입주권확인"):
        add((-3, row["입주권확인"]))
    zone = extra.get("구역") or {}
    if STATION_RENTAL.search(f"{zone.get('이름', '')} {zone.get('유형', '')}"):
        add((STATION_RENTAL_PENALTY, "역세권 장기전세 계열 — 임대 비율이 높아 사업성이 낮은 곳이 많아(알파 기준). 사업 방식도 확인 필요"))
    if lock_in(zone.get("유형", "")):
        add((LOCK_IN_PENALTY, "중도 하차 어려움 — 조합설립인가 뒤엔 팔기 어려워 장기 보유용(알파 기준)"))
    if very_early(zone.get("이름", ""), zone.get("유형", ""), zone.get("단계", "")):
        add((VERY_EARLY_PENALTY, "추진준비·사전검토 — 극초기라 구역·사업 방식이 안 정해짐(알파 기준)"))
    value = extra.get("가격분석") or {}
    if value.get("compare") == "싼 편":
        add((1, f"대지 평당가가 같은 구역 매물보다 쌈({value['land']:,}만 vs 중앙값 {value['zoneMedian']:,}만)"))
    elif value.get("compare") == "비싼 편":
        add((-1, f"대지 평당가가 같은 구역 매물보다 비쌈({value['land']:,}만 vs 중앙값 {value['zoneMedian']:,}만)"))
    if extra["돈"]["남는현금"] >= 10000:
        add((1, f"현금 여유 {extra['돈']['남는현금'] / 10000:.1f}억"))
    if extra["피드백"] == "검토":
        add((1, "알파가 '검토' 표시한 매물"))
    return items

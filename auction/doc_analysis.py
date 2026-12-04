"""법원 문서(사건 화면·현황조사서·매각물건명세서) → 경매 물건 분석(실거주·생애최초 기준). 네트워크 없음(테스트 대상).

알파 기준(2026-12-01): 실거주 목적이라 특수물건 제외 — 선순위 임차인인데 보증금 등 미확인, 지분, 법정지상권, 토지만 등.
- 탈락: 명세서상 임차인 전입이 최선순위 설정보다 빠르고(대항력) 보증금이 미상·배당요구 없음 / 명세서 비고에 유치권·법정지상권·
        인수되는 권리 / 위반건축물(대출 불가).
- 확인: 임차인이 있는데 명세서가 아직 미공개(선순위 여부 미정) / 재매각(대금미납 — 보증금 20%) / 폐문부재(점유자 미확인) /
        전세권·가처분·가등기 등 당사자.
- 좋은 점: 소유자(채무자) 직접 거주 → 임차인 위험 낮음.
공개 사이트에는 이름을 싣지 않는다(전입일·보증금 유무·건수만).
"""
from __future__ import annotations

import re
from typing import Any

STATUS_DROP, STATUS_CHECK, STATUS_PASS = "탈락", "확인", "통과"
ROLE_WORDS = ("임차인", "근저당권자", "가압류권자", "압류권자", "전세권자", "가처분권자", "가등기권자", "유치권자", "임금채권자",
              "배당요구권자", "교부권자", "채권자", "채무자", "소유자")
RISK_ROLES = ("전세권자", "가처분권자", "가등기권자", "유치권자")
DATE = re.compile(r"(\d{4})[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})")


def _norm_date(text: str) -> str:
    match = DATE.search(text or "")
    return f"{match.group(1)}-{int(match.group(2)):02d}-{int(match.group(3)):02d}" if match else ""


def _field(block: str, label: str) -> str:
    """'라벨\\n\\t값' 모양에서 값."""
    # 줄 처음에서만 찾는다: '부동산의 점유관계' 제목 줄이 '점유관계' 칸으로 잡히지 않게
    match = re.search(rf"(?:^|\n){re.escape(label)}[ \t]*\n\t?([^\n]*)", block)
    return match.group(1).strip() if match else ""


def parse_case(text: str) -> dict[str, Any]:
    """사건 화면 글자 → 물건 상태·기일·최근 입찰·청구금액·당사자 역할."""
    roles: dict[str, int] = {}
    party = text[text.find("당사자내역"):] if "당사자내역" in text else ""
    for line in party.splitlines():
        cells = [c.strip() for c in line.split("\t")]
        for i in range(0, len(cells) - 1, 2):
            if cells[i] in ROLE_WORDS:
                roles[cells[i]] = roles.get(cells[i], 0) + 1
    state = _field(text, "물건상태")
    recent = _field(text, "최근입찰결과")
    return {
        "청구금액": _field(text, "청구금액"),
        "물건상태": state,
        "대금미납": "대금미납" in state or "미납" in recent,
        "기일": _norm_date(_field(text, "기일정보")),
        "최근입찰": recent,
        "개시결정일": _norm_date(_field(text, "개시결정일자")),
        "당사자": roles,
    }


_SURVEY_LOT = re.compile(r"(?:^|\n)소재지\n\t?(\d+)\.\s*([^\n]*)")
_SURVEY_TENANT_LOT = re.compile(r"\[소재지\]\s*(\d+)\.\s*([^\n]*)")


def _compact(text: str) -> str:
    return re.sub(r"[\s,]", "", text or "")


def survey_for_item(text: str, address: str) -> str:
    """한 사건에 목록(호실)이 여럿이면 현황조사서에서 이 물건 주소의 점유관계·임대차 부분만 남긴다.
    2026-12-04: 2026타경20002 물건3(501호)에 다른 호실(401호) 임차인이 붙어 '선순위 임차인' 오판.
    목록이 하나뿐이거나 주소가 어느 목록과도 안 맞으면 원문 그대로(안전한 쪽 — 임차인을 덜 보지 않는다)."""
    lots = {number: _compact(place) for number, place in _SURVEY_LOT.findall(text or "")}
    target = _compact(address)
    mine = {number for number, place in lots.items() if target and (place == target or place.endswith(target) or target.endswith(place))}
    if len(lots) < 2 or not mine:
        return text or ""
    parts: list[str] = []
    occupancy_starts = [m for m in _SURVEY_LOT.finditer(text)]
    for index, match in enumerate(occupancy_starts):
        if match.group(1) not in mine:
            continue
        end = occupancy_starts[index + 1].start() if index + 1 < len(occupancy_starts) else len(text)
        section = text[match.start():end]
        cut = section.find("2. 부동산의 현황")
        parts.append(section[:cut] if cut >= 0 else section)
    tenant_starts = [m for m in _SURVEY_TENANT_LOT.finditer(text)]
    for index, match in enumerate(tenant_starts):
        if match.group(1) not in mine:
            continue
        end = tenant_starts[index + 1].start() if index + 1 < len(tenant_starts) else len(text)
        section = text[match.start():end]
        cut = section.find("\n2. 기타")
        parts.append(section[:cut] if cut >= 0 else section)
    return "\n".join(parts)


def parse_survey(text: str) -> dict[str, Any]:
    """현황조사서 글자 → 점유관계·폐문부재·임차인 목록(전입일·보증금·확정일자)."""
    occupancy = _field(text, "점유관계")
    tenants = []
    for block in text.split("\n점유인\n")[1:]:
        kind = _field("\n" + block, "당사자구분") or ""
        tenants.append({
            "구분": kind,
            "용도": _field("\n" + block, "용도"),
            "보증금": _field("\n" + block, "보증(전세)금"),
            "차임": _field("\n" + block, "차임"),
            "전입일": _norm_date(_field("\n" + block, "전입일자")),
            "확정일자": _norm_date(_field("\n" + block, "확정일자")),
        })
    return {
        "점유관계": occupancy,
        "폐문부재": bool(re.search(r"폐문|페문|부재|아무도 만나지 못", text)),
        "소유자점유": "소유자" in occupancy or "채무자" in occupancy,
        "임차인": [t for t in tenants if "임차인" in t["구분"] or not t["구분"]],
    }


def parse_spec(text: str) -> dict[str, Any]:
    """매각물건명세서 글자 → 최선순위 설정일·인수/특수 비고."""
    # 뷰어 글자는 표가 풀려 나온다: '최선순위 / 별지 기재와 같음 2021.7.29.근저당권설정' → '최선순위' 뒤 첫 날짜
    # 표 칸 '별지 기재와 같음 2021.7.29.근저당권설정' 이 가장 확실하다. 없으면 '최선순위' 뒤 첫 날짜(안내 문장은 건너뜀).
    match = re.search(r"별지\s*기재와\s*같음\s*(\d{4}\.\s*\d{1,2}\.\s*\d{1,2})", text)
    if not match:
        for found in re.finditer(r"최선순위(?!\s*설정일자보다)[\s\S]{0,120}?(\d{4}\.\s*\d{1,2}\.\s*\d{1,2})", text):
            match = found
            break
    remark_text = text[text.find("비고란"):] if "비고란" in text else text
    remarks = [w for w in ("유치권", "법정지상권", "대지권 미등기", "대지권미등기", "위반건축물", "선순위 전세권", "가처분")
               if w in remark_text]
    # '매각으로 효력이 소멸되지 아니하는 것' 칸에 내용이 있으면 매수인이 떠안는 권리다(2026-12-01 연희동 오판 수정)
    assumed = re.search(r"소멸되지\s*아니하는\s*것([\s\S]*?)매각에\s*따라\s*설정된", text)
    assumed_text = re.sub(r"[\s/]+", " ", assumed.group(1)).strip() if assumed else ""
    if len(assumed_text) > 5:
        remarks.append("인수")
    waiver = bool(re.search(r"(잔존|나머지)[^\n]{0,40}(포기|청구하지)|말소에\s*동의|확약서", text))
    return {"최선순위설정일": _norm_date(match.group(1)) if match else "", "비고": remarks, "보증금포기확약": waiver,
            "인수내용": assumed_text[:200]}


def analyze(doc: dict[str, Any]) -> dict[str, Any]:
    """수집한 문서 하나를 분석해 판정·이유·공개용 요약을 만든다."""
    if doc.get("오류"):
        return {"status": "분석 전", "checks": [f"법원 문서 수집 실패: {doc['오류']}"], "drops": [], "goods": []}
    case = parse_case(doc.get("사건화면", ""))
    survey = parse_survey(survey_for_item(doc.get("현황조사서", ""), doc.get("주소", "")))
    spec = parse_spec(doc.get("매각물건명세서", "")) if doc.get("매각물건명세서") else None
    drops: list[str] = []
    checks: list[str] = []
    goods: list[str] = []
    tenants = survey["임차인"]
    unknown_deposit = [t for t in tenants if not t["보증금"] or "미상" in t["보증금"]]
    if not doc.get("현황조사서"):
        checks.append("현황조사서를 못 받음 — 점유·임차인 직접 확인")
    if spec and spec["최선순위설정일"]:
        senior = [t for t in tenants if t["전입일"] and t["전입일"] < spec["최선순위설정일"]]
        if senior and spec.get("보증금포기확약"):
            checks.append(f"선순위 임차인(전입 {senior[0]['전입일']})이지만 보증금 청구 포기·임차권 말소 동의 확약서 있음 — 확약 범위 원문 확인")
        elif senior and any(t in unknown_deposit for t in senior):
            drops.append(f"선순위 임차인(전입 {senior[0]['전입일']} < 최선순위 {spec['최선순위설정일']})인데 보증금 미확인 — 인수 위험")
        elif senior:
            checks.append(f"선순위 임차인 있음(전입 {senior[0]['전입일']}) — 보증금 인수 여부·배당요구 확인")
        elif tenants:
            goods.append(f"임차인 {len(tenants)}명 모두 최선순위({spec['최선순위설정일']})보다 늦게 전입 — 대항력 없음")
    elif tenants:
        first = min((t["전입일"] for t in tenants if t["전입일"]), default="")
        deposit = "보증금 미상" if unknown_deposit else "보증금 있음"
        checks.append(f"임차인 {len(tenants)}명(전입 {first or '미상'}, {deposit}) — 매각물건명세서 공개 뒤 선순위 여부 확정"
                      f"{'(선순위면 제외 대상)' if unknown_deposit else ''}")
    if spec and not spec["최선순위설정일"]:
        checks.append("매각물건명세서에서 최선순위 설정일을 못 읽음 — 원문 확인")
    if spec:
        special = [r for r in spec["비고"] if r in ("유치권", "법정지상권", "선순위 전세권")]
        if special:
            drops.append(f"명세서 비고: {', '.join(special)}")
        if "인수" in spec["비고"]:
            if spec.get("보증금포기확약"):
                checks.append(f"매수인 인수 권리 기재 + 포기 확약서 — 원문 확인: {spec['인수내용'][:80]}")
            else:
                drops.append(f"매수인이 떠안는 권리: {spec['인수내용'][:90]}")
        if "위반건축물" in spec["비고"]:
            drops.append("위반건축물 — 생애최초 대출 불가")
        if "대지권 미등기" in spec["비고"] or "대지권미등기" in spec["비고"]:
            checks.append("대지권 미등기 — 취득 뒤 등기 가능 여부 확인")
    if case["대금미납"]:
        checks.append(f"재매각(전 낙찰자 대금미납) — 보증금 20%, 미납 이유 확인 · 최근 {case['최근입찰']}")
    if survey["폐문부재"] and not survey["소유자점유"]:
        checks.append("현황조사 때 폐문부재 — 점유자 미확인, 명도 난이도 확인")
    elif "미상" in survey["점유관계"]:
        checks.append("점유관계 미상 — 누가 쓰는지 현장 확인, 명도 난이도 확인")
    risky = [r for r in RISK_ROLES if case["당사자"].get(r)]
    if risky:
        checks.append(f"당사자에 {', '.join(risky)} — 인수 여부 확인")
    if survey["소유자점유"] and not tenants:
        goods.append("소유자(채무자) 직접 거주 — 임차인 인수 위험 낮음")
    status = STATUS_DROP if drops else STATUS_CHECK if checks else STATUS_PASS
    return {
        "status": status, "drops": drops, "checks": checks, "goods": goods,
        "occupancy": survey["점유관계"], "tenants": [{k: t[k] for k in ("전입일", "확정일자")} | {"보증금": "미상" if t in unknown_deposit else "있음"} for t in tenants],
        "specState": doc.get("명세서상태", ""), "seniorDate": (spec or {}).get("최선순위설정일", ""),
        "caseState": case["물건상태"], "recentBid": case["최근입찰"], "claim": case["청구금액"],
        "roles": case["당사자"], "fetched": doc.get("받은날", ""),
    }

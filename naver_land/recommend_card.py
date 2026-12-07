"""추천 카드 글(마크다운) — 알파가 '추천해줘' 할 때 늘 같은 양식으로 답한다(2026-12-02 알파 요청).

카드 양식(순서 고정):
  제목(순위·구·동·가격·점수) → 한 줄 결론(Chatty 가 채움) → 링크(매물·로드뷰)
  → 표: 집 / 건물 / 위치 / 구역 / 매수 제한 / 입주 / 돈
  → 추천 이유 / 걸리는 점 / 확인할 것 / 조사 메모(Chatty 가 채움, 출처 등급 표시)
"""
from __future__ import annotations

import ast
from collections import Counter
from datetime import date
from typing import Any

FILL_ME = "(Chatty 작성)"
TIER_NAMES = {1: "서울 강동·광진·동대문·동작·서초·성동·송파·용산·강남", 2: "그 밖 서울 + 평촌역·연신내역 인근", 3: "서울 은평·노원·성북·관악·중랑", 4: "경기"}
ROADVIEW_URL = "https://map.kakao.com/link/roadview/{lat},{lng}"


def _eok(manwon: float) -> str:
    return f"{manwon / 10000:.2f}억".replace(".00억", "억")


def _list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value]
    try:
        parsed = ast.literal_eval(str(value or "[]"))
        return [str(v) for v in parsed] if isinstance(parsed, list) else []
    except (ValueError, SyntaxError):
        return []


def _value(detail: dict[str, Any], key: str, missing: str = "?") -> str:
    value = detail.get(key)
    return missing if value in (None, "", "None") else str(value)


def checks(card: dict[str, Any]) -> list[str]:
    """확인할 것 — 상세 분석이 적은 것 + 상황별 기본 항목(세입자·조합설립·신축)."""
    items = _list(card["detail"].get("확인할것"))
    move = card["입주"]
    if move["세입자"] == "있음":
        items += ["잔금일: 세입자 만기 6개월 전 이후로 — 생애최초 대출은 6개월 안에 전입해야 함",
                  "계약갱신요구권: 매수인이 등기를 마친 뒤 만기 6~2개월 전에 '실거주'로 거절 통지해야 함",
                  "토지거래허가구역이면 세입자 있는 집의 허가 조건(만기 후 실거주 등)을 구청에 먼저 확인"]
    elif move["입주근거"].startswith("입주 칸"):
        items.append("입주 칸에 날짜가 있음 — 세입자인지 매도인이 사는지 중개사에 확인")
    if card["매수제한"] == "조건부":
        items.append("조합설립인가 예정 시기 — 우리 잔금·등기가 먼저 끝나는지(구청·추진위)")
    if card.get("구역", {}).get("이름") and not card.get("세대수앎", True):
        items.append("구역 세대수(기존·계획) — 계획 1,000 미만이면 감점·500 미만 제외(알파 기준), 재개발닷컴·구청 고시")
    items += ["권리산정기준일(구청) · 등기부·건축물대장(위반건축물) · 은행 감정가와 대출 한도",
              "같은 구역 최근 실거래 대비 호가"]
    return list(dict.fromkeys(items))


def render_card(rank: int, card: dict[str, Any]) -> str:
    row, detail, zone, move, money = card["row"], card["detail"], card["구역"], card["입주"], card["돈"]
    elevator = _value(detail, "엘리베이터")
    lines = [
        f"## {rank}. [{card.get('군', '?')}군] {row.get('지역', '').split(' ')[-1]} {row.get('동', '')} — {_eok(card['가격'])} · 점수 {card['점수']}",
        f"> 한 줄 결론: {FILL_ME}",
        *[f"> ⚠ {text}" for text in card.get("경고", [])],
        "",
        f"[매물 보기]({row.get('링크', '')}) · [로드뷰]({ROADVIEW_URL.format(lat=row.get('위도'), lng=row.get('경도'))})",
        "",
        "| 항목 | 내용 |",
        "|---|---|",
        f"| 집 | 전용 {row.get('전용㎡')}㎡ · 방 {_value(detail, '방')} · 욕실 {_value(detail, '욕실')} · {row.get('방향') or '향 ?'}"
        f" · {row.get('층')}층 · 엘리베이터 {'없음' if elevator == '0' else '?' if elevator == '?' else '있음'} |",
        f"| 건물 | {card['연식'] or '?'}년 · {_value(detail, '구조')} · {_value(detail, '세대수')}세대"
        f" · 주차 {'가능' if detail.get('주차가능') == 'Y' else '불가' if detail.get('주차가능') == 'N' else '?'}"
        f" · 대지지분 {_value(detail, '대지지분㎡')}㎡ |",
        f"| 위치 | {row.get('가까운역') or '역 ?'} {row.get('역거리m') or '?'}m · 역보다 {row.get('역보다높이m') or '?'}m"
        f" · 접근 {row.get('접근판정') or '?'}{(' (' + row['접근사유'] + ')') if row.get('접근사유') else ''} |",
        f"| 구역 | {zone['이름'] or '이름 ?'} · {zone['유형'] or '유형 ?'} · {zone['단계'] or '단계 ?'} (근거: {zone['근거']}) |",
        f"| 매수 제한 | **{card['매수제한']}** — {' / '.join(card['매수제한사유'])} |",
        f"| 입주 | 세입자 {move['세입자']} · 입주 가능 **{move['입주가능']}** · {move['입주판정']} (근거: {move['입주근거']}) |",
        f"| 돈 | 매수가 {_eok(card['가격'])} · 대출 {_eok(money['대출'])} · 필요 현금 {_eok(money['필요현금'])}"
        f" (수리 {money['수리비'] / 10000:.1f}억 포함) · 남는 현금 {_eok(money['남는현금'])} |",
        "",
        "**추천 이유**",
        *[f"- {text}" for points, text in card["점수항목"] if points > 0],
        "",
        "**걸리는 점**",
        *([f"- {text}" for points, text in card["점수항목"] if points <= 0] or ["- 자동으로 찾은 것 없음"]),
        "",
        "**확인할 것**",
        *[f"- {text}" for text in checks(card)],
        "",
        "**같은 구역 다른 매물**",
        *([f"- [{_eok(o['가격'])} · 전용 {o['row'].get('전용㎡')}㎡ · {o['row'].get('층')}층 · 점수 {o['점수']}]({o['row'].get('링크', '')})"
           f" · 입주 {o['입주']['입주가능']}" for o in card.get("같은구역", [])[:5]] or ["- 없음"]),
        "",
        f"**조사 메모** {FILL_ME} — 구역 진행 상황·권리산정기준일, 출처 등급(Tier 1 고시·구청 / Tier 2 언론 / Tier 3 재개발닷컴·중개사)",
        "",
    ]
    return "\n".join(lines)


def render_report(cards: list[dict[str, Any]], counts: Counter, rules: dict[str, Any], today: date) -> str:
    head = [
        f"# 매물 추천 ({today.isoformat()})",
        "",
        "**꼭 알아야 할 것** " + FILL_ME,
        "",
        f"- 돈 계산 가정: 자기자본 {_eok(rules['자기자본만원'])}, 대출 = min(매수가×{rules['LTV']:.0%}, {_eok(rules['대출기본만원'])}),"
        f" 세금·중개 {rules['부대비율']:.1%}, 수리비 구축 {_eok(rules['수리비만원']['구축'])}·{rules['최근연식_사용승인연도']}년 이후"
        f" {_eok(rules['수리비만원']['최근연식'])}. 빌라는 감정가가 매매가보다 낮게 나오는 일이 많아 실제 현금은 더 든다.",
        f"- 입주 마감 {rules['입주마감']} · 계약 마감 {rules['계약마감']}. 세입자 만기가 입주 마감 뒤인 매물은 뺐다.",
        "",
    ]
    body = []
    for rank, card in enumerate(cards, start=1):
        if rank == 1 or card.get("군") != cards[rank - 2].get("군"):
            body.append(f"# {card.get('군', '?')}군 — {TIER_NAMES.get(card.get('군'), '')}\n")
        body.append(render_card(rank, card))
    tail = ["## 걸러진 매물", "", "| 이유 | 건수 |", "|---|---|", *[f"| {k} | {v} |" for k, v in counts.items()], ""]
    return "\n".join(head + body + tail)

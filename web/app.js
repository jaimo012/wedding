/* 재개발 빌라 후보 보드 — data.json 을 읽어 검색·필터·정렬·관심·판단(검토/탈락)·의견·지도·상세 패널을 보여 준다.
   관심·판단·의견·필터는 이 브라우저(localStorage)에만 저장된다. 외부 자료 글자는 모두 textContent 로 넣는다. */
(() => {
  "use strict";

  const STORE = { fav: "wd.fav.v1", hidden: "wd.hidden.v1", notes: "wd.notes.v1", ui: "wd.ui.v1", review: "wd.review.v1", sync: "wd.sync.v1" };
  const ZONE_ORDER = ["안", "경계", "초기구역 같은 동", "재개발닷컴 확인", "밖"];
  const VERDICT_ORDER = ["통과", "권리확인", "보류"];
  // 내 판단 3단계(2026-12-02 알파): 검토 대상 / 보류(목록에 남김) / 제외(정말 뺌). 이름은 여기 세 값만 바꾼다. 예전 "탈락"은 "제외"로 읽는다.
  const PICK = "검토", HOLD = "보류", DROP = "제외";
  const GUESS_MARK = " (추정)"; // 좌표로 찾은 번지 표시(publish_site.fill_hidden_lots 와 같은 글자)
  const DECISIONS = ["미정", PICK, HOLD, DROP];
  const LEGACY_STATE = { "탈락": DROP };
  const DEC_CLASS = { [PICK]: "pick", [HOLD]: "hold", [DROP]: "drop" }; // 내 판단 색(검토 초록·보류 주황·제외 빨강)
  const REASONS = ["가격", "면적·구조", "층·엘베", "1층 용도(상가·식당)", "언덕·경사", "노후·하자", "구역·단계", "역·교통", "세입자·입주일", "권리관계", "주변 환경", "기타"];
  const DAY_MS = 86400000;
  const PAGE_SIZE = 60; // 한 번에 그리는 개수 — 수천 건을 한꺼번에 그리면 휴대폰이 느려진다
  const JAEGEBAL_HOME = "https://jaegebal.com/";
  // 구간은 [아래, 위) — 4억은 '4~5억'에만 들어간다.
  const PRICE_BANDS = [["3억 미만", 0, 30000], ["3~4억", 30000, 40000], ["4~5억", 40000, 50000], ["5~6억", 50000, 60000], ["6억 이상", 60000, Infinity]];
  const AREA_BANDS = [["50㎡ 미만", 0, 50], ["50~60㎡", 50, 60], ["60~70㎡", 60, 70], ["70~85㎡", 70, 85], ["85㎡ 이상", 85, Infinity]];
  const ZONE_COLOR = { "안": "#10a36b", "경계": "#e0a100", "초기구역 같은 동": "#4f6bff", "재개발닷컴 확인": "#8c94a8" };
  const LEAFLET = {
    css: "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css", cssSri: "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=",
    js: "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js", jsSri: "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=",
  };

  const $ = (sel) => document.querySelector(sel);
  const load = (key, fallback) => { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } };
  const save = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* 저장 공간 없음 — 무시 */ } };
  // 한국 시간 기준 날짜(toISOString 은 세계 표준시라 오전 9시 전엔 하루 전으로 나왔다 — 2026-12-03 발견)
  const todayText = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);

  const fav = load(STORE.fav, {});
  const notes = load(STORE.notes, {});
  const review = load(STORE.review, {});
  // 예전 '숨기기'는 '탈락'으로 옮긴다.
  const legacyHidden = load(STORE.hidden, {});
  if (Object.keys(legacyHidden).length) {
    for (const [id, at] of Object.entries(legacyHidden)) if (!review[id]) review[id] = { state: DROP, reasons: [], at: typeof at === "string" ? at : todayText() };
    save(STORE.review, review);
    try { localStorage.removeItem(STORE.hidden); } catch { /* 무시 */ }
  }
  for (const entry of Object.values(review)) if (LEGACY_STATE[entry.state]) entry.state = LEGACY_STATE[entry.state];
  // 예전에 '검토'로 둔 것도 ★관심에 넣는다(이 브라우저)
  for (const [id, entry] of Object.entries(review)) if (entry.state === PICK && !fav[id]) fav[id] = { at: entry.at || todayText(), title: entry.title || "" };
  save(STORE.fav, fav);
  save(STORE.review, review);
  /* 필터 3단(2026-12-02 알파): 위 한 줄(군·가격·전용) · 상태 한 줄 · 접히는 상세.
     예전 구역 판정·1차 판정·상세 분석 칩과 '○○도 보기' 스위치 3개는 '상태' 하나로 합쳤다. */
  const STATES = ["볼 만한 것", "구역 확인 대기", "같은 동만", "분석 전", "빠진 것"];
  const DEFAULT_STATES = ["볼 만한 것", "구역 확인 대기"]; // 알파 A안: 1군은 확정 '안'이 적어서 확인 대기도 기본으로 보인다
  const STATE_HELP = {
    "볼 만한 것": "구역 안 + 상세 분석 통과·확인",
    "구역 확인 대기": "구역 경계에 걸쳤거나, 재개발닷컴 확인이 필요하거나, 제한 고시만 있는 것 — 구역 안인지 아직 몰라",
    "같은 동만": "같은 동에 초기 구역이 있을 뿐, 매물이 구역 안이라는 뜻은 아니야",
    "분석 전": "상세 분석(엘베·연식·입주·세입자)이 아직 안 된 것",
    "빠진 것": "구역 밖 · 철회·보존형·작은 단독 사업 구역 · 상세 분석 탈락 · 1차 탈락 · 내가 제외한 것",
  };
  const TIER_NAMES = { 1: "서울 강동·광진·동대문·동작·서초·성동·송파·용산·강남", 2: "그 밖 서울 + 평촌역·연신내역 인근",
    3: "서울 은평·노원·성북·관악·중랑", 4: "경기" };
  const CUSTOM = "__custom"; // 가격·전용 구간 '직접 입력'
  const FILTER_VER = 2;
  const SWITCH_LABELS = { onlyInside: "구역 안만", hideFirst: "1층 빼기", hideNoLift: "엘베 없는 4층 이상 빼기", onlyEarly: "초기 단계 구역만", onlyNew: "신규·변동만" };
  const NO_LIFT_FLOOR = 4;
  const defaults = { tab: "villa", q: "", tiers: [], regions: [], zoneNames: [], states: [...DEFAULT_STATES], reviews: [], priceMin: "", priceMax: "",
    areaMin: "", areaMax: "", priceBand: "", areaBand: "", ddayMax: "", onlyNew: false, onlyInside: false, hideFirst: false, hideNoLift: false, onlyEarly: false,
    sort: "smart", view: "card", filterVer: FILTER_VER };
  const savedUi = load(STORE.ui, {});
  if (savedUi.filterVer !== FILTER_VER) {
    // 예전 필터 저장값 옮기기: 없어진 칸은 버리고, 최소·최대를 넣어 뒀으면 '직접 입력' 구간으로 둔다
    for (const key of ["zones", "verdicts", "details", "showHidden", "showPending", "showOutside", "states"]) delete savedUi[key];
    if (!savedUi.priceBand && (savedUi.priceMin || savedUi.priceMax)) savedUi.priceBand = CUSTOM;
    if (!savedUi.areaBand && (savedUi.areaMin || savedUi.areaMax)) savedUi.areaBand = CUSTOM;
    savedUi.filterVer = FILTER_VER;
  }
  const ui = Object.assign({}, defaults, savedUi);
  for (const key of ["tiers", "regions", "zoneNames", "states", "reviews"]) ui[key] = Array.isArray(ui[key]) ? [...ui[key]] : [...defaults[key]];
  ui.reviews = ui.reviews.map((d) => LEGACY_STATE[d] || d).filter((d) => d !== DROP); // 제외는 상태 '빠진 것'으로 본다
  ui.states = ui.states.filter((s) => STATES.includes(s));
  ui.tiers = ui.tiers.map(Number).filter((t) => t >= 1 && t <= 4);
  let data = { villa: [], auction: [], gone: [], today: "", updated: "" };

  /* ---------- 도우미 ---------- */
  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : value);
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }
  const safeUrl = (url) => (typeof url === "string" && /^https:\/\//.test(url) ? url : null);
  function manwonLabel(manwon) {
    if (manwon === null || manwon === undefined || Number.isNaN(manwon)) return "";
    const eok = Math.floor(manwon / 10000), rest = Math.round(manwon % 10000);
    if (eok && rest) return `${eok}억 ${rest.toLocaleString()}만`;
    return eok ? `${eok}억` : `${rest.toLocaleString()}만`;
  }
  const priceText = (item) => (item.kind === "auction" ? manwonLabel(item.lowest / 10000) : (item.priceLabel || manwonLabel(item.priceManwon)));
  function dday(dateText) {
    if (!dateText || !data.today) return null;
    return Math.round((new Date(dateText) - new Date(data.today)) / DAY_MS);
  }
  function toast(message) {
    const node = $("#toast");
    node.textContent = message; node.hidden = false;
    clearTimeout(toast.timer); toast.timer = setTimeout(() => { node.hidden = true; }, 2600);
  }
  function persistUi() { save(STORE.ui, ui); }
  const shortRegion = (region) => String(region || "").replace(/^(서울시|서울특별시|경기도)\s*/, "");
  const decisionOf = (item) => review[item.id]?.state || "미정";
  const isDropped = (item) => decisionOf(item) === DROP;
  // 상세 분석: 매매 = 네이버 상세(엘베·연식·입주·세입자·대출 막힘), 경매 = 문서 분석(준비 중 — item.analysis).
  const analysisOf = (item) => (item.kind === "villa" ? item.detail : item.analysis) || null;
  const detailStatusOf = (item) => analysisOf(item)?.status || "분석 전";
  /** 빠진 이유(없으면 ""). 내가 제외 > 구역 제외(철회·보존형) > 구역 밖 > 상세 분석 탈락 > 1차 탈락 순으로 하나만. */
  function outReason(item) {
    if (decisionOf(item) === DROP) return "내가 제외";
    // 구역 메모 제외는 알파가 대화로 정한 판단이다 — 예전에 '검토'로 둔 물건이라도 뺀다(2026-12-04: 신사 50248·아현1이 '검토'로 다시 보임)
    if (item.outReason) return item.outReason; // 구역 철회·보존형 사업(config/zone_notes.json, recommend_rules.zone_flags)
    // 내가 검토·보류로 둔 건 자동 판정(구역 밖·1차 탈락 등)이 있어도 빼지 않는다(2026-12-04 알파: 면목 402가 '1차 탈락'으로 숨음)
    if (decisionOf(item) === PICK || decisionOf(item) === HOLD) return "";
    if (item.zone === "밖") return "구역 밖";
    if (detailStatusOf(item) === "탈락") {
      const first = (analysisOf(item)?.drops || [])[0];
      return first ? `상세 분석 탈락 — ${first}` : "상세 분석 탈락";
    }
    if (item.verdict === "탈락") return item.reason ? `1차 탈락 — ${item.reason}` : "1차 탈락";
    return "";
  }
  /** 구역 경고(2026-12-02 알파 기준 ①④⑤): 경계 매물 + 지주택·신탁 시행자 지정 등 구역 메모. */
  function zoneNotes(item) {
    const lines = [...(item.zoneWarnings || [])];
    if (item.zone === "경계") lines.unshift("구역 경계에 걸친 매물 — 재개발닷컴에서 구역 안인지 확인(경계 5건이 모두 밖이었어)");
    return lines;
  }
  /** 상태 한 줄의 칸 하나. 빠진 것 > 분석 전 > 구역 판정 순으로 정한다(한 매물은 한 칸에만). */
  function stateOf(item) {
    if (outReason(item)) return "빠진 것";
    if (detailStatusOf(item) === "분석 전") return "분석 전";
    if (item.zone === "안") return "볼 만한 것";  // '경계'는 확인 대기로(2026-12-02 알파: 경계 5건이 다 구역 밖이었다)
    if (item.zone === "초기구역 같은 동") return "같은 동만";
    return "구역 확인 대기"; // 재개발닷컴 확인·구역 미정
  }

  /* ---------- 가격 이력 ---------- */
  function priceDelta(item) {
    const history = item.priceHistory || [];
    if (history.length < 2) return null;
    return history[history.length - 1][1] - history[0][1];
  }
  function deltaBadge(item) {
    const delta = priceDelta(item);
    if (!delta) return null;
    return el("span", { class: `badge ${delta < 0 ? "good" : "bad"}`, title: "처음 본 가격 대비", text: `${delta < 0 ? "↓" : "↑"} ${manwonLabel(Math.abs(delta))}` });
  }
  const historyLine = (item) => (item.priceHistory || []).map(([day, price]) => `${manwonLabel(price)}(${String(day).slice(5)})`).join(" → ");
  function staleNote(item) {
    if (item.gone || item.kind !== "villa" || !item.lastSeen || !data.today || item.lastSeen >= data.today) return null;
    return `마지막 확인 ${item.lastSeen} — 이 동은 최근 수집이 끝까지 안 돼서 예전 정보야`;
  }

  /* ---------- 재개발닷컴 링크 ---------- */
  // 재개발닷컴은 검색 결과를 주소(URL)로 바로 열 수 없다(검색창 자동완성으로만 구역 페이지로 간다).
  // 그래서 링크를 누르면 첫 화면을 새 탭으로 열고, 검색창에 붙여 넣을 주소를 클립보드에 복사한다.
  function jaegebalTerm(item) {
    if (item.kind === "auction") {
      const text = String(item.title || "");
      const lot = text.match(/([가-힣0-9]+(?:동|가|리))\s+(산\s?\d+(?:-\d+)?|\d+(?:-\d+)?)/);
      if (lot) return `${lot[1]} ${lot[2]}`;
      return text.split(",")[0].replace(/^(서울특별시|서울시|경기도)\s+(\S+[시군]\s+)?\S+[구시군]\s+/, "").trim();
    }
    // 매매: 상세에서 지번을 얻었으면 지번, 아니면 동까지만(네이버가 지번을 가린 매물)
    return addresses[item.id] ? addressOf(item).text : item.dong || "";
  }
  /** 재개발닷컴·카카오맵 검색에 그대로 붙일 주소. 매매는 잠긴 주소를 못 풀면 '구 동'까지만(full=false). */
  function addressOf(item) {
    const region = String(item.region || "").replace("서울시", "서울특별시");
    if (item.kind === "auction") {
      const full = item.jibun ? `${region} ${item.jibun}` : String(item.title || "").split(",")[0];
      return { text: full.trim(), full: true };
    }
    if (addresses[item.id]) {
      // 번지 숨긴 매물은 같은 집 번지나 좌표로 찾은 번지 — 좌표 추정이면 끝에 ' (추정)'이 붙어 온다(publish_site.fill_hidden_lots)
      const raw = addresses[item.id], guess = raw.endsWith(GUESS_MARK);
      return { text: guess ? raw.slice(0, -GUESS_MARK.length) : raw, full: true, guess };
    }
    return { text: `${region} ${item.dong || ""}`.trim(), full: false };
  }
  // 중개사 연락처·설명 글은 잠긴 조각 파일(private/NN.json)에 있다 — 상세를 열 때 그 조각만 받아 비밀 문구로 푼다.
  const shardCache = {};
  const shardOf = (id) => (String(id).replace(/\D/g, "").slice(-2) || "00").padStart(2, "0");
  async function privateOf(item) {
    if (!syncReady() || !data.privateShards || !window.WDVault) return null;
    const name = shardOf(item.id);
    try {
      shardCache[name] = shardCache[name] || fetch(`private/${name}.json`, { cache: "no-cache" }).then((r) => (r.ok ? r.json() : {}));
      const token = (await shardCache[name])[item.id];
      const text = token ? await window.WDVault.openToken(data.vault, sync.secret, token) : null;
      return text ? JSON.parse(text) : null;
    } catch {
      return null;
    }
  }
  /** 상세 화면 'JSON 복사'(2026-12-02 알파) — 조사 자료 + 잠긴 중개사·설명(풀리면) + 내 판단·의견 + 다른 사람 판단. */
  async function copyItemJson(item) {
    const entry = review[item.id] || {};
    const payload = {
      주소: addressOf(item).full ? addressOf(item).text : null,
      매물: item,
      중개사와설명: item.kind === "villa" ? await privateOf(item) : null,
      내피드백: { 내판단: entry.state || "", 이유: entry.reasons || [], 의견: notes[item.id] || "", 판단일: entry.at || "", 남긴사람: sync.who || "", 관심: Boolean(fav[item.id]) },
      다른사람피드백: others[item.id] || [],
      복사한때: new Date().toISOString(),
    };
    const text = JSON.stringify(payload, null, 2);
    const ok = window.WDVault ? await window.WDVault.copyText(text) : false;
    toast(ok ? `JSON 복사했어 (${Math.round(text.length / 1000)}천 자)${syncReady() ? "" : " — 로그인 전이라 번지·중개사·다른 사람 판단은 빠짐"}` : "복사 실패 — 다시 눌러 줘");
  }
  /** 카톡 복사(2026-12-03 알파): 기본정보 → 구역정보 → 추천사유 → 검토필요. */
  function itemKakao(item) {
    const d = analysisOf(item) || {};
    const { text: address, full, guess } = addressOf(item);
    const lift = d.elevators === 0 ? "없음" : d.elevators ? "있음" : "?";
    const basic = item.kind === "villa" ? [
      `주소: ${address}${full ? (guess ? " (추정 번지)" : "") : ` (${lotNote(item)})`}`,
      `가격: ${priceText(item)}${item.value?.text ? ` (${item.value.text})` : ""}`,
      `면적: 전용 ${item.areaSqm ?? "?"}㎡${item.areaPyeong ? ` (${item.areaPyeong}평)` : ""}${d.rooms ? ` · 방 ${d.rooms}` : ""}${d.baths ? ` · 욕실 ${d.baths}` : ""}`,
      `층: ${item.floor || "?"}층 · 엘베 ${lift}${d.parking ? ` · 주차 ${d.parking === "Y" ? "가능" : "불가"}` : ""}`,
      d.builtYear || d.landShareSqm ? `건물: ${d.builtYear ? `${d.builtYear}년` : "?"}${d.landShareSqm ? ` · 대지지분 ${d.landShareSqm}㎡` : ""}` : "",
      item.station ? `역: ${item.station}` : "",
      d.moveIn ? `입주: ${d.moveIn}${d.moveInTalk ? ` (${d.moveInTalk})` : ""}` : "",
      safeUrl(item.link) ? `매물: ${item.link}` : "",
    ] : [
      `사건: ${item.caseNo}${item.itemNo ? ` [${item.itemNo}]` : ""} · ${item.court || ""}`,
      `주소: ${address}`,
      `가격: 최저 ${priceText(item)} · 감정 ${manwonLabel(item.appraisal / 10000)} (${item.ratio ?? "-"}%)`,
      `면적: 건물 ${item.areaPyeong ?? "?"}평(${item.areaSqm ?? "?"}㎡)${item.landPyeong ? ` · 토지 ${item.landPyeong}평` : ""}`,
      `매각기일: ${item.saleDate || "?"} · ${item.status || ""}${item.failCount ? ` ${item.failCount}회` : ""}`,
    ];
    const zoneLine = [...new Set([item.zoneName, item.zoneType, item.zoneStage].filter(Boolean))].join(" · ");
    return window.WDVault.kakaoText(
      [`[${stateOf(item)}${decisionOf(item) !== "미정" ? ` · 내 판단 ${decisionOf(item)}` : ""}] ${shortRegion(item.region)} ${item.kind === "villa" ? item.title || item.dong : item.title} · ${priceText(item)}`],
      [
        ["기본정보", basic],
        ["구역정보", [
          `구역 판정: ${item.zone || "?"}${zoneLine ? ` — ${zoneLine}` : ""}`,
          item.early ? `같은 동 초기 구역: ${item.early}` : "",
          item.zoneSource ? `근거: ${item.zoneSource}` : "",
        ]],
        ["추천사유", [
          item.stageClass === "초기" ? "초기 단계 구역" : "",
          ...(d.goods || []),
          item.roadview?.grade === "좋음" ? `로드뷰 좋음: ${item.roadview.note}` : "",
          item.value?.compare ? `가격: ${item.value.compare}` : "",
        ]],
        ["검토필요", [
          outReason(item) ? `빠진 이유: ${outReason(item)}` : "",
          item.buyWarning ? `⚠ ${item.buyWarning}` : "",
          ...zoneNotes(item).map((t) => `⚠ ${t}`),
          ...(d.drops || []).map((t) => `탈락 사유: ${t}`),
          ...(d.checks || []),
          item.roadview && item.roadview.grade !== "좋음" ? `로드뷰 ${item.roadview.grade}: ${item.roadview.note}` : "",
          item.reason ? `확인할 것: ${item.reason}` : "",
          notes[item.id] ? `내 메모: ${notes[item.id]}` : "",
        ]],
      ]);
  }
  /** 연락처 메모(2026-12-03 알파): 이 중개사의 어떤 매물로 저장했는지 몇 줄. */
  function contactNote(item) {
    const d = analysisOf(item) || {};
    const { text: address, full, guess } = addressOf(item);
    const zone = [...new Set([item.zoneName, item.zoneType, item.zoneStage].filter(Boolean))].join(" · ");
    return [
      `[매물] ${shortRegion(item.region)} ${item.title || item.dong} · ${priceText(item)}`,
      `전용 ${item.areaSqm ?? "?"}㎡${item.areaPyeong ? `(${item.areaPyeong}평)` : ""} · ${item.floor || "?"}층${d.rooms ? ` · 방${d.rooms}/욕${d.baths ?? "?"}` : ""}${d.builtYear ? ` · ${d.builtYear}년` : ""}`,
      `주소: ${address}${full ? (guess ? " (추정)" : "") : " (번지 미공개)"}`,
      zone ? `구역: ${zone}` : "",
      d.moveIn ? `입주: ${d.moveIn}` : "",
      safeUrl(item.link) ? `네이버: ${item.link}` : "",
      `저장: ${todayText()} 후보 보드`,
    ].filter(Boolean).join("\n");
  }
  async function copyItemKakao(item) {
    const ok = window.WDVault ? await window.WDVault.copyText(itemKakao(item)) : false;
    toast(ok ? `카톡용으로 복사했어${addressOf(item).full ? "" : " — 번지는 빠졌어"}` : "복사 실패 — 다시 눌러 줘");
  }
  function privateSection(item) {
    const box = section("중개사·설명", el("p", { class: "hint", text: syncReady() ? "불러오는 중…" : "중개사 연락처와 설명 글은 로그인한 기기에서만 보여." }));
    if (!syncReady()) return box;
    privateOf(item).then((p) => {
      const parts = p ? [kv([
        ["사무소", p.realtor || ""], ["대표", p.realtorCeo || ""],
        ["전화", p.realtorPhone ? p.realtorPhone.split(" / ").flatMap((phone, i) => [i ? " / " : null,
          el("a", { href: `tel:${phone.replace(/[^0-9+]/g, "")}`, text: phone })]) : ""],
        ["주소", p.realtorAddress || ""], ["등록번호", p.realtorRegNo || ""],
      ]),
      p.realtorPhone ? null : el("p", { class: "hint", text: "중개사 정보를 아직 못 받았어 — '매물 보기'(네이버)에서 확인해. 다음 아침 갱신 때 채워져." }),
      // 연락처 저장(2026-12-03 알파): '대표이름 중개사 (중개소명)' + 전화 + 주소를 휴대폰 연락처로
      p.realtorPhone ? el("div", { class: "json-row" }, el("button", { type: "button", class: "addr-copy contact-save", text: "주소록에 추가",
        onclick: () => {
          const kind = window.WDVault.openContact(p, contactNote(item));
          toast(window.WDVault.CONTACT_TOAST[kind]);
        } })) : null,
      p.description ? el("div", { class: "desc", text: p.description }) : null].filter(Boolean) : [el("p", { class: "hint", text: "중개사 정보를 아직 못 받았어 — '매물 보기'(네이버)에서 확인해. 다음 아침 갱신 때 채워져." })];
      box.replaceChildren(el("h3", { text: "중개사·설명" }), ...parts.filter(Boolean));
    });
    return box;
  }
  /** 번지가 안 보이는 이유(2026-12-02 알파: 로그인했는데도 '로그인하면 보여'가 떠서 헷갈림). */
  function lotNote(item) {
    if (!syncReady()) return "번지는 로그인하면 보여";
    if (item.kind === "villa" && !item.detail) return "상세 분석 전이라 번지를 아직 못 가져왔어";
    return "중개사가 번지를 안 올린 매물 — 중개사 문의";
  }
  function addressRow(item) {
    const { text, full, guess } = addressOf(item);
    if (!text) return null;
    return el("div", { class: "addr" },
      el("span", { class: "addr-text", text: full ? `${text}${guess ? " (좌표로 추정한 번지)" : ""}` : `${text} (${lotNote(item)})` }),
      el("button", { type: "button", class: "addr-copy", text: "주소 복사", onclick: async (event) => {
        event.stopPropagation();
        const ok = window.WDVault ? await window.WDVault.copyText(text) : false;
        toast(ok ? `'${text}' 복사했어${guess ? "(추정 번지)" : ""} — 재개발닷컴 검색창에 붙여 넣어` : "복사 실패 — 길게 눌러 직접 복사해");
      } }));
  }
  function jaegebalLink(item, label = "재개발닷컴") {
    // 지번 검색으로 이미 찾은 페이지가 있으면 그 필지 페이지로 바로 간다
    const direct = safeUrl(item.jaegebalLink);
    if (direct) return el("a", { href: direct, target: "_blank", rel: "noopener", text: label, title: "재개발닷컴 이 필지 페이지" });
    const term = jaegebalTerm(item);
    return el("a", {
      href: JAEGEBAL_HOME, target: "_blank", rel: "noopener", text: label,
      title: term ? `'${term}' 을 복사하고 재개발닷컴을 열어` : "재개발닷컴 열기",
      onclick: () => {
        if (!term) return;
        const dongOnly = item.kind === "villa" && !addresses[item.id];
        const done = () => toast(`'${term}' 복사했어 — 재개발닷컴 검색창에 붙여 넣어${dongOnly ? " (지번이 가려진 매물이라 동까지만)" : ""}`);
        if (navigator.clipboard) navigator.clipboard.writeText(term).then(done, () => toast(`재개발닷컴에서 '${term}' 검색해`));
        else toast(`재개발닷컴에서 '${term}' 검색해`);
      },
    });
  }
  function itemLinks(item) {
    // 기본 링크: 매매 = 네이버 매물 + 재개발닷컴, 경매 = 재개발닷컴만(알파 지정 2026-12-01).
    const links = [];
    if (item.kind === "villa") {
      const naver = safeUrl(item.link);
      if (naver) links.push(el("a", { href: naver, target: "_blank", rel: "noopener", text: "네이버 매물" }));
    }
    links.push(jaegebalLink(item));
    return links;
  }

  /* ---------- 정비구역 이름 ---------- */
  // 한 매물에 구역이 여럿이면 " / " 로 이어져 온다(예: "신림4구역 / 신림재정비촉진지구"). 나눠서 중복을 뺀다.
  const splitParts = (text) => [...new Set(String(text || "").split(" / ").map((part) => part.trim()).filter(Boolean))];
  function zonesOf(item) {
    if (!item._zones) item._zones = [...new Set([...splitParts(item.zoneName), ...splitParts(item.early)])];
    return item._zones;
  }
  const inPickedZone = (item) => zonesOf(item).some((name) => ui.zoneNames.includes(name));
  function focusZone(name) {
    if ($("#detail").open) $("#detail").close();
    ui.zoneNames = [name];
    refresh();
    const top = $("#main").getBoundingClientRect().top + scrollY - $("#toolbar").offsetHeight;
    scrollTo({ top: Math.max(0, top), behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    toast(`'${name}' 매물만 보는 중`);
  }
  function zoneButtons(text) {
    return splitParts(text).flatMap((name, index) => [index ? " / " : null,
      el("button", { class: "zone-link", type: "button", title: "이 구역 매물만 보기", onclick: () => focusZone(name) }, name)]);
  }

  /* ---------- 필터 ---------- */
  function allItems() { return [...data.villa, ...data.auction]; }
  function findItem(id) { return allItems().find((i) => i.id === id) || data.gone.find((i) => i.id === id) || null; }
  function baseItems() {
    if (ui.tab === "fav") return [...allItems(), ...data.gone].filter((item) => fav[item.id]);
    if (ui.tab === "all") return collapseDuplicates(allItems());
    return ui.tab === "villa" ? collapseDuplicates(data.villa || []) : data[ui.tab] || [];
  }
  /** 같은 집을 여러 중개사가 올린 매물(dupGroup, publish_site 가 붙임)은 대표 1건만 남긴다(2026-12-09 알파).
   *  대표: 내가 검토·보류한 것 → 제외하지 않은 것 중 dupRank 가 가장 작은 것 → 전부 제외했으면 dupRank 0. */
  let dupIndex = null; // 묶음 이름 → 매물들(데이터가 바뀌면 data 객체가 새로 생겨 다시 만든다)
  let dupIndexFor = null;
  function duplicateMembers(item) {
    if (!item.dupGroup) return [];
    if (dupIndexFor !== data) {
      dupIndex = new Map();
      for (const other of data.villa || []) if (other.dupGroup) dupIndex.set(other.dupGroup, [...(dupIndex.get(other.dupGroup) || []), other]);
      dupIndexFor = data;
    }
    return [...(dupIndex.get(item.dupGroup) || [])];
  }
  function collapseDuplicates(items) {
    const shown = new Set();
    const seen = new Set();
    for (const item of items) {
      if (!item.dupGroup || seen.has(item.dupGroup)) continue;
      seen.add(item.dupGroup);
      const members = duplicateMembers(item).sort((a, b) => (a.dupRank ?? 0) - (b.dupRank ?? 0));
      // 내가 검토·보류한 매물이 있으면 그걸 대표로(판단한 카드가 숨지 않게), 없으면 제외 안 한 것 중 순서가 앞선 것
      shown.add((members.find((m) => [PICK, HOLD].includes(decisionOf(m))) || members.find((m) => decisionOf(m) !== DROP) || members[0]).id);
    }
    return items.filter((item) => !item.dupGroup || shown.has(item.id));
  }
  function duplicateNote(item) {
    const others = duplicateMembers(item).filter((other) => other.id !== item.id);
    if (!others.length) return null;
    return el("div", { class: "reason" }, `같은 집 다른 중개사 매물 ${others.length}건: `,
      ...others.flatMap((other, index) => [index ? " · " : null,
        other.link ? el("a", { href: other.link, target: "_blank", rel: "noopener" }, manwonLabel(other.priceManwon)) : manwonLabel(other.priceManwon),
        decisionOf(other) !== "미정" ? ` (${decisionOf(other)})` : null]));
  }
  function inBand(bands, label, value) {
    const band = bands.find((b) => b[0] === label);
    if (!band) return true; // 모르는 구간 이름(예전 저장값)은 거르지 않는다
    return value !== null && value !== undefined && value >= band[1] && value < band[2];
  }
  const stateFilterOn = () => ui.tab !== "fav" && ui.states.length > 0; // 관심 탭은 상태와 상관없이 다 보인다
  /** skip: 개수를 셀 때 그 조건만 빼고 본다("state"·"tier"·"region"). */
  function matches(item, skip = "") {
    const decision = decisionOf(item);
    if (ui.reviews.length && !ui.reviews.includes(decision)) return false;
    if (skip !== "state" && stateFilterOn() && !ui.states.includes(stateOf(item))) return false;
    if (skip !== "tier" && ui.tiers.length && !ui.tiers.includes(item.tier)) return false;
    const q = ui.q.trim().toLowerCase();
    if (q) {
      const hay = [item.region, item.dong, item.title, item.zoneName, item.early, item.caseNo, item.court, item.feature,
        (item.tags || []).join(" "), (item.specialTags || []).join(" "), notes[item.id], (review[item.id]?.reasons || []).join(" ")].join(" ").toLowerCase();
      if (!q.split(/\s+/).every((word) => hay.includes(word))) return false;
    }
    if (skip !== "region" && ui.regions.length && !ui.regions.includes(item.region)) return false;
    if (ui.zoneNames.length && !inPickedZone(item)) return false;
    const price = item.priceManwon, area = item.areaSqm;
    const missing = (value) => value === null || value === undefined;
    if (ui.priceBand === CUSTOM) {
      if (ui.priceMin !== "" && (missing(price) || price < Number(ui.priceMin) * 10000)) return false;
      if (ui.priceMax !== "" && (missing(price) || price > Number(ui.priceMax) * 10000)) return false;
    } else if (ui.priceBand && !inBand(PRICE_BANDS, ui.priceBand, price)) return false;
    if (ui.areaBand === CUSTOM) {
      if (ui.areaMin !== "" && (missing(area) || area < Number(ui.areaMin))) return false;
      if (ui.areaMax !== "" && (missing(area) || area > Number(ui.areaMax))) return false;
    } else if (ui.areaBand && !inBand(AREA_BANDS, ui.areaBand, area)) return false;
    if (ui.ddayMax !== "" && item.kind === "auction") {
      const left = dday(item.saleDate);
      if (left === null || left > Number(ui.ddayMax)) return false;
    }
    if (ui.onlyInside && item.zone !== "안") return false; // 구역 판정 '안'만(경계·같은 동·확인 대기 빼기, 2026-12-02 알파)
    if (ui.onlyNew && !item.isNew && !item.change) return false;
    if (ui.hideFirst && (item.floorMark === "1층" || item.floorNo === 1)) return false;
    // 엘리베이터 수를 모르면(상세 분석 전) 빼지 않는다
    if (ui.hideNoLift && (item.floorNo ?? 0) >= NO_LIFT_FLOOR && analysisOf(item)?.elevators === 0) return false;
    if (ui.onlyEarly && (item.kind === "villa" ? item.stageClass !== "초기" : !item.early)) return false;
    return true;
  }
  const STAGE_RANK = { "초기": 0, "": 1, "중기": 2, "후기": 3 };
  function smartRank(item) {
    const fresh = item.isNew || item.change ? 0 : 1;
    const stage = STAGE_RANK[item.stageClass || ""] ?? 1;
    const detailRank = { "통과": 0, "확인": 1, "분석 전": 2, "탈락": 3 }[detailStatusOf(item)] ?? 2;
    const zone = ZONE_ORDER.indexOf(item.zone), verdict = VERDICT_ORDER.indexOf(item.verdict);
    if (item.kind === "villa") {
      return [item.gone ? 1 : 0, fresh, stage, zone < 0 ? 9 : zone, detailRank, verdict < 0 ? 9 : verdict];
    }
    return [0, fresh, item.zone ? stage : (item.early ? 0 : 1), zone < 0 ? 9 : zone, detailRank, verdict < 0 ? 9 : verdict];
  }
  function sortItems(items) {
    const by = {
      smart: (a, b) => { const x = smartRank(a), y = smartRank(b); for (let i = 0; i < x.length; i++) if (x[i] !== y[i]) return x[i] - y[i]; return (a.saleDate || "").localeCompare(b.saleDate || ""); },
      priceAsc: (a, b) => (a.priceManwon ?? 1e12) - (b.priceManwon ?? 1e12),
      priceDesc: (a, b) => (b.priceManwon ?? -1) - (a.priceManwon ?? -1),
      areaDesc: (a, b) => (b.areaSqm ?? -1) - (a.areaSqm ?? -1),
      dateAsc: (a, b) => (a.saleDate || "9999").localeCompare(b.saleDate || "9999"),
      ratioAsc: (a, b) => (a.ratio ?? 999) - (b.ratio ?? 999),
    };
    return [...items].sort(by[ui.sort] || by.smart);
  }

  /* ---------- 칩 ---------- */
  function buildChips(container, values, selected, onToggle) {
    container.replaceChildren(...values.map(([value, count]) => el("button", {
      class: "chip", type: "button", "aria-pressed": String(selected.includes(value)),
      onclick: () => onToggle(value),
    }, value, el("span", { class: "n", text: count }))));
  }
  function countBy(items, key) {
    const counts = new Map();
    for (const item of items) { const value = typeof key === "function" ? key(item) : item[key]; if (value) counts.set(value, (counts.get(value) || 0) + 1); }
    return counts;
  }
  function toggleIn(list, value) { const i = list.indexOf(value); if (i >= 0) list.splice(i, 1); else list.push(value); }
  const sameList = (a, b) => a.length === b.length && a.every((v) => b.includes(v));
  const PANEL_SWITCHES = ["onlyInside", "hideFirst", "hideNoLift", "onlyEarly", "onlyNew"];
  function renderFilters() {
    const items = baseItems();
    renderTierButtons(items);
    renderStateChips(items);
    renderRegionGroups(items);
    const decisions = countBy(items, decisionOf);
    buildChips($("#reviewChips"), ["미정", PICK, HOLD].map((d) => [d, decisions.get(d) || 0]), ui.reviews, (v) => { toggleIn(ui.reviews, v); refresh(); });
    renderZonePicker();
    renderQuick(items);
    renderActiveBar();
    $("#stateRow").hidden = ui.tab === "fav";
    $("#ddayGroup").hidden = ui.tab === "villa";
    // '상세 필터' 버튼 숫자 = 접힌 칸에서 건 조건 수(위 두 줄은 화면에 늘 보여서 빼고 센다)
    const active = ui.regions.length + ui.zoneNames.length + ui.reviews.length + (ui.ddayMax !== "" ? 1 : 0) +
      PANEL_SWITCHES.filter((k) => ui[k]).length;
    $("#filterBadge").hidden = active === 0;
    $("#filterBadge").textContent = active;
  }

  /* ---------- 위 한 줄: 군 버튼 ---------- */
  function renderTierButtons(items) {
    const box = $("#tierBtns");
    const counts = countBy(items.filter((i) => matches(i, "tier")), "tier");
    const tiers = [1, 2, 3, 4].filter((t) => items.some((i) => i.tier === t) || ui.tiers.includes(t));
    box.hidden = tiers.length === 0; // 군 정보가 없는 데이터(기준 파일 없이 만든 사이트)면 숨긴다
    box.replaceChildren(...tiers.map((tier) => el("button", {
      class: "tier-btn", type: "button", "aria-pressed": String(ui.tiers.includes(tier)), title: TIER_NAMES[tier],
      onclick: () => { toggleIn(ui.tiers, tier); refresh(); },
    }, `${tier}군`, el("span", { class: "n", text: counts.get(tier) || 0 }))));
  }

  /* ---------- 상태 한 줄 ---------- */
  function stateCounts(items) { return countBy(items.filter((i) => matches(i, "state")), stateOf); }
  function renderStateChips(items) {
    const counts = stateCounts(items);
    const total = [...counts.values()].reduce((a, b) => a + b, 0);
    const chip = (label, count, pressed, onclick, title, extra = "") => el("button", {
      class: `chip state-chip${extra}`, type: "button", "aria-pressed": String(pressed), title, onclick,
    }, label, el("span", { class: "n", text: count }));
    $("#stateChips").replaceChildren(...[
      chip("전체", total, ui.states.length === 0, () => { ui.states = []; refresh(); }, "상태와 상관없이 다 보기"),
      ...STATES.map((state) => chip(state, counts.get(state) || 0, ui.states.includes(state), () => {
        toggleIn(ui.states, state); refresh();
      }, STATE_HELP[state], state === "빠진 것" ? " out" : "")),
      sameList(ui.states, DEFAULT_STATES) ? null
        : el("button", { class: "mini-link subtle", type: "button", onclick: () => { ui.states = [...DEFAULT_STATES]; refresh(); } }, "기본으로"),
    ].filter(Boolean));
  }

  /* ---------- 상세: 구 고르기(군별로 묶음) ---------- */
  function renderRegionGroups(items) {
    const counts = countBy(items.filter((i) => matches(i, "region")), "region");
    const byTier = new Map();
    for (const item of items) {
      if (!item.region) continue;
      if (ui.tiers.length && !ui.tiers.includes(item.tier) && !ui.regions.includes(item.region)) continue;
      const key = item.tier || 0;
      if (!byTier.has(key)) byTier.set(key, new Set());
      byTier.get(key).add(item.region);
    }
    const groups = [...byTier].sort((a, b) => (a[0] || 9) - (b[0] || 9)).map(([tier, regions]) => el("div", { class: "region-group" },
      el("span", { class: "tier-label", text: tier ? `${tier}군` : "군 없음", title: TIER_NAMES[tier] || "" }),
      el("div", { class: "chips" }, [...regions].sort((a, b) => a.localeCompare(b, "ko")).map((region) => el("button", {
        class: "chip", type: "button", "aria-pressed": String(ui.regions.includes(region)), title: region,
        onclick: () => { toggleIn(ui.regions, region); refresh(); },
      }, shortRegion(region), el("span", { class: "n", text: counts.get(region) || 0 }))))));
    $("#regionGroups").replaceChildren(...groups);
  }

  /* ---------- 걸린 조건 줄 ---------- */
  function renderActiveBar() {
    const tags = [];
    const tag = (label, onRemove) => tags.push(el("button", {
      class: "chip active-tag", type: "button", "aria-pressed": "true", title: "이 조건 빼기", onclick: () => { onRemove(); refresh(); },
    }, label, el("span", { class: "x", text: "✕" })));
    if (ui.q.trim()) tag(`검색 '${ui.q.trim()}'`, () => { ui.q = ""; $("#q").value = ""; });
    for (const tier of ui.tiers) tag(`${tier}군`, () => toggleIn(ui.tiers, tier));
    for (const region of ui.regions) tag(shortRegion(region), () => toggleIn(ui.regions, region));
    for (const name of ui.zoneNames) tag(name, () => toggleIn(ui.zoneNames, name));
    if (ui.tab !== "fav" && !sameList(ui.states, DEFAULT_STATES)) {
      tag(`상태: ${ui.states.length ? ui.states.join("·") : "전체"}`, () => { ui.states = [...DEFAULT_STATES]; });
    }
    const rangeText = (min, max, unit) => `${min || ""}~${max || ""}${unit}`;
    if (ui.priceBand) tag(ui.priceBand === CUSTOM ? `가격 ${rangeText(ui.priceMin, ui.priceMax, "억")}` : `가격 ${ui.priceBand}`, () => { ui.priceBand = ""; });
    if (ui.areaBand) tag(ui.areaBand === CUSTOM ? `전용 ${rangeText(ui.areaMin, ui.areaMax, "㎡")}` : `전용 ${ui.areaBand}`, () => { ui.areaBand = ""; });
    for (const decision of ui.reviews) tag(`내 판단: ${decision}`, () => toggleIn(ui.reviews, decision));
    for (const key of PANEL_SWITCHES) if (ui[key]) tag(SWITCH_LABELS[key], () => { ui[key] = false; $(`#${key}`).checked = false; });
    if (ui.ddayMax !== "" && ui.tab !== "villa") tag(`기일 D-${ui.ddayMax} 안`, () => { ui.ddayMax = ""; $("#ddayMax").value = ""; });
    const bar = $("#activeBar");
    bar.hidden = tags.length === 0;
    if (tags.length > 1) tags.push(el("button", { class: "mini-link subtle", type: "button", onclick: () => $("#resetFilters").click() }, "모두 지우기"));
    bar.replaceChildren(...tags);
  }

  /* ---------- 위 한 줄: 가격·전용 구간 ---------- */
  function fillSelect(select, options, current) {
    select.replaceChildren(...options.map(([value, label]) => el("option", { value, text: label })));
    select.value = current;
  }
  function renderQuick(items) {
    const bandOptions = (bands, allLabel, value) => [["", allLabel],
      ...bands.map(([label, low, high]) => [label, `${label} (${items.filter((i) => { const v = value(i); return v !== null && v !== undefined && v >= low && v < high; }).length})`]),
      [CUSTOM, "직접 입력…"]];
    fillSelect($("#qPrice"), bandOptions(PRICE_BANDS, "가격 전체", (i) => i.priceManwon), ui.priceBand);
    fillSelect($("#qArea"), bandOptions(AREA_BANDS, "전용 전체", (i) => i.areaSqm), ui.areaBand);
    $("#priceCustom").hidden = ui.priceBand !== CUSTOM;
    $("#areaCustom").hidden = ui.areaBand !== CUSTOM;
  }

  /* ---------- 정비구역 고르기 ---------- */
  let zoneQuery = "";
  function renderZonePicker() {
    // 군·구를 골라 뒀으면 그 안 매물의 구역만 보여 준다.
    const items = baseItems().filter((item) => (!ui.regions.length || ui.regions.includes(item.region)) &&
      (!ui.tiers.length || ui.tiers.includes(item.tier)));
    const counts = new Map(), official = new Set();
    for (const item of items) {
      for (const name of zonesOf(item)) counts.set(name, (counts.get(name) || 0) + 1);
      for (const name of splitParts(item.zoneName)) official.add(name);
    }
    const words = zoneQuery.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const pool = [...counts]
      .filter(([name]) => !ui.zoneNames.includes(name) && words.every((word) => name.toLowerCase().includes(word)))
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "ko"));
    const shown = words.length ? pool.slice(0, 80) : []; // 칩은 검색했을 때만(2026-12-02 알파 — 30개가 늘 펼쳐져 난잡했다)
    const chip = (name, count, on) => el("button", {
      class: `chip${official.has(name) ? "" : " early"}`, type: "button", "aria-pressed": String(on),
      title: official.has(name) ? "구역 지도상 이 구역 안·경계 매물" : "같은 동에 있는 초기 구역 — 매물이 구역 안이라는 뜻은 아님",
      onclick: () => { toggleIn(ui.zoneNames, name); refresh(); },
    }, name, el("span", { class: "n", text: count }), on ? el("span", { class: "x", text: "✕" }) : null);
    $("#zoneNameChips").replaceChildren(
      ...ui.zoneNames.map((name) => chip(name, counts.get(name) || 0, true)),
      ...shown.map(([name, count]) => chip(name, count, false)));
    let hint;
    if (!counts.size) hint = "이 목록엔 구역 정보가 붙은 매물이 없어.";
    else if (!pool.length && words.length) hint = `'${zoneQuery.trim()}' 이 들어간 구역이 없어.`;
    else if (!words.length) hint = `구역 ${counts.size}개${ui.regions.length || ui.tiers.length ? "(고른 군·구 안)" : ""} — 이름으로 검색해서 골라.`;
    else hint = `'${zoneQuery.trim()}' 구역 ${pool.length}개${pool.length > shown.length ? ` 중 매물 많은 순 ${shown.length}개` : ""}. ` +
      "점선 칩은 '같은 동 초기 구역'이라 매물이 구역 안이라는 뜻은 아니야.";
    $("#zoneHint").textContent = hint;
  }

  /* ---------- 판단(검토·보류·제외)·의견 ---------- */
  function setDecision(item, state) {
    const entry = review[item.id] || { reasons: [] };
    if (!state || entry.state === state) entry.state = ""; else entry.state = state;
    // '검토'를 고르면 ★관심에도 넣는다(2026-12-02 알파). 검토를 풀어도 관심은 그대로 둔다(따로 넣었을 수도 있어서).
    if (entry.state === PICK && !fav[item.id]) { fav[item.id] = { at: todayText(), title: item.title }; save(STORE.fav, fav); }
    Object.assign(entry, { at: todayText(), title: item.title, kind: item.kind });
    if (!entry.state && !(entry.reasons || []).length) delete review[item.id]; else review[item.id] = entry;
    save(STORE.review, review);
    queueSync(item.id);
    toast(entry.state === DROP ? "제외했어 — 상태 '빠진 것'을 누르면 다시 보여" : entry.state === PICK ? "검토 대상 — ★관심에도 넣었어"
      : entry.state === HOLD ? "보류 — 목록에 남겨 둘게" : "판단을 지웠어");
  }
  function toggleReason(item, reason) {
    const entry = review[item.id] || { state: "", reasons: [] };
    entry.reasons = entry.reasons || [];
    toggleIn(entry.reasons, reason);
    Object.assign(entry, { at: todayText(), title: item.title, kind: item.kind });
    if (!entry.state && !entry.reasons.length) delete review[item.id]; else review[item.id] = entry;
    save(STORE.review, review);
    queueSync(item.id);
  }
  function decisionBadge(item) {
    const state = decisionOf(item);
    if (state === "미정") return null;
    return el("span", { class: `dec ${DEC_CLASS[state] || ""}`, text: `내 판단: ${state}` });
  }
  function feedbackRow(id) {
    const item = findItem(id) || {}, entry = review[id] || {};
    return {
      id, kind: item.kind || entry.kind || "", title: addresses[item.id] || item.title || entry.title || "", region: item.region || "",
      price: item.priceManwon ?? null, areaSqm: item.areaSqm ?? null, floor: item.floor || item.floorNo || "",
      zone: item.zone || "", zoneName: item.zoneName || "", stageClass: item.stageClass || "", early: item.early || "",
      autoVerdict: [item.verdict, analysisOf(item)?.status ? `상세 ${analysisOf(item).status}` : ""].filter(Boolean).join(" / "),
      decision: entry.state || "", reasons: entry.reasons || [], note: notes[id] || "",
      at: entry.at || todayText(), link: item.link || "", stillListed: Boolean(item.id) && !item.gone,
    };
  }

  /* ---------- 구글 시트 동기화(내 판단·이유·의견) ---------- */
  // 웹 앱 주소는 공개돼도 된다 — 비밀 문구가 맞아야 쓰고 읽는다. 비밀 문구는 각자 브라우저에만 저장한다.
  const FEEDBACK_URL = "https://script.google.com/macros/s/AKfycbykqad3GBN7p0WYdmVQBMWB_G_tcAqiB03GzulpMRhbpfekLQxhEfZMJ5U9SfmDIp9x/exec";
  const sync = load(STORE.sync, { who: "", secret: "", pending: [] });
  let others = {}; // 매물ID → [{who, decision, reasons, note, at}]
  // 매물 주소(번지)는 공개 자료에 잠겨 있다 — '시트 연결'한 브라우저만 비밀 문구로 푼다(vault.js). 경매 주소는 법원 공개라 그대로.
  let addresses = {};
  async function unlockAddresses() {
    addresses = syncReady() && window.WDVault ? await window.WDVault.openVault(data?.vault, sync.secret) : {};
  }
  const syncReady = () => Boolean(FEEDBACK_URL && sync.who && sync.secret);
  // 저장본과 합쳐 저장(다른 탭의 로그인을 안 지움) — vault.js
  const saveSync = (sent = []) => (window.WDVault ? window.WDVault.saveSync(sync, sent) : save(STORE.sync, sync));
  async function callSheet(body) {
    const response = await fetch(FEEDBACK_URL, { method: "POST", body: JSON.stringify({ secret: sync.secret, ...body }) });
    const result = await response.json();
    if (!result.ok) throw new Error(result.error || "실패");
    return result;
  }
  function queueSync(id) {
    if (!FEEDBACK_URL) return;
    if (!sync.pending.includes(id)) sync.pending.push(id);
    saveSync();
    if (!syncReady()) return;
    clearTimeout(queueSync.timer);
    queueSync.timer = setTimeout(flushSync, 1200);
  }
  async function flushSync() {
    if (!syncReady() || !sync.pending.length) return;
    const ids = [...sync.pending];
    try {
      await callSheet({ action: "save", who: sync.who, rows: ids.map(feedbackRow) });
      saveSync(ids);
      $("#syncState").textContent = `시트 저장됨 · ${sync.who}`;
    } catch (error) {
      $("#syncState").textContent = "시트 저장 실패 — 다음에 다시 보낼게";
    }
  }
  async function loadOthers() {
    if (!syncReady()) return;
    try {
      const { rows } = await callSheet({ action: "list" });
      others = {};
      const mine = {};
      const proxy = {};
      for (const row of rows || []) {
        if (row.who === sync.who) mine[row.id] = row;
        else if (row.who === `Chatty(${sync.who} 지시)`) proxy[row.id] = row;
        else (others[row.id] = others[row.id] || []).push(row);
      }
      restoreMine(mergeProxy(mine, proxy));
      $("#syncState").textContent = `로그인됨 · ${sync.who}`;
      refresh();
    } catch (error) {
      $("#syncState").textContent = "시트 연결 실패 — 다시 로그인해 줘";
    }
  }
  // 시트 날짜('2026-12-03T15:00:00.000Z' = 한국 12-04 0시) → '2026-12-04'
  const sheetDateText = (value) => {
    const time = Date.parse(value);
    if (Number.isNaN(time)) return String(value || "").slice(0, 10) || todayText();
    return new Date(time + 9 * 3600000).toISOString().slice(0, 10);
  };
  /* Chatty 가 대화에서 내 지시로 대신 넣은 판단('Chatty(알파 지시)')도 내 판단으로 본다(2026-12-04: 신사 50248 최종 탈락이 보드에서 '검토'로 남음).
     더 늦은 날짜가 이긴다. 시트 날짜는 하루 단위라 같은 날이면 더 엄격한 판단(제외 > 보류 > 검토)이 이긴다. 내 의견 글은 내 행 것을 지킨다. */
  const STRICTNESS = { 제외: 3, 탈락: 3, 보류: 2, 검토: 1 };
  function mergeProxy(mine, proxy) {
    const merged = { ...mine };
    for (const [id, row] of Object.entries(proxy)) {
      const own = mine[id];
      if (!own) { merged[id] = row; continue; }
      const ownTime = Date.parse(own.at) || 0, proxyTime = Date.parse(row.at) || 0;
      const proxyWins = proxyTime > ownTime || (proxyTime === ownTime && (STRICTNESS[row.decision] || 0) > (STRICTNESS[own.decision] || 0));
      if (proxyWins) merged[id] = { ...row, note: own.note || row.note };
    }
    return merged;
  }
  /* 내 판단을 시트에서 받아 이 브라우저에 채운다(2026-12-04 알파: PC 에서 남긴 판단이 휴대폰에 없음).
     시트가 기준이다. 단 아직 시트에 못 보낸 이 브라우저의 변경(pending)은 덮지 않는다. */
  function restoreMine(mine) {
    let changed = false;
    for (const [id, row] of Object.entries(mine)) {
      if (sync.pending.includes(id)) continue;
      const state = LEGACY_STATE[row.decision] || row.decision || "";
      const reasons = Array.isArray(row.reasons) ? row.reasons : String(row.reasons || "").split(/\s*,\s*/).filter(Boolean);
      if (!state && !reasons.length) delete review[id];
      else review[id] = { ...(review[id] || {}), state, reasons, at: sheetDateText(row.at), title: row.title || review[id]?.title || "", kind: row.kind || review[id]?.kind || "" };
      if (row.note) notes[id] = row.note; else delete notes[id];
      if (state === PICK && !fav[id]) fav[id] = { at: sheetDateText(row.at), title: row.title || "" };
      changed = true;
    }
    if (!changed) return;
    save(STORE.review, review);
    save(STORE.notes, notes);
    save(STORE.fav, fav);
  }
  async function setupSync() {
    if (!FEEDBACK_URL) { toast("시트 주소가 아직 없어 — Chatty 가 배포하면 켜져"); return; }
    // 비밀번호 로그인(2026-12-02 알파) — 비밀번호로 비밀 문구를 풀고, 시트가 받아 주는지 확인한다(vault.js)
    const answer = window.WDVault ? await window.WDVault.login(sync.who || "", FEEDBACK_URL) : null;
    if (!answer) return;
    Object.assign(sync, answer);
    // 지금까지 이 브라우저에 남긴 판단·의견을 한 번에 올린다
    sync.pending = [...new Set([...sync.pending, ...Object.keys(review), ...Object.keys(notes)])];
    saveSync();
    try {
      await callSheet({ action: "list" });
      await flushSync();
      // 새로 불러와야 번지·중개사·다른 사람 판단이 화면 전체에 다 풀린다(2026-12-02 알파: 로그인해도 주소 복사가 막힘)
      location.reload();
    } catch (error) {
      toast("로그인 실패 — 비밀번호를 다시 확인해");
      $("#syncState").textContent = "로그인 실패";
    }
  }
  function othersLine(item) {
    const list = others[item.id];
    if (!list || !list.length) return null;
    return el("div", { class: "note others" }, list.map((o, i) => [i ? " · " : "",
      el("b", { text: `${o.who}: ${o.decision || "의견"}` }),
      (o.reasons || []).length ? ` (${o.reasons.join(", ")})` : "", o.note ? ` — ${o.note}` : ""]));
  }

  function exportFeedback() {
    const ids = new Set([...Object.keys(review), ...Object.keys(notes)]);
    const rows = [...ids].map(feedbackRow);
    if (!rows.length) { toast("아직 남긴 판단·의견이 없어"); return; }
    const blob = new Blob([JSON.stringify({ exported: new Date().toISOString(), count: rows.length, feedback: rows }, null, 1)], { type: "application/json" });
    const link = el("a", { href: URL.createObjectURL(blob), download: `wedding_feedback_${data.today || todayText()}.json` });
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    toast(`판단·의견 ${rows.length}건 파일로 받았어 — Chatty 한테 주면 기준에 반영할게`);
  }

  /* ---------- 카드 ---------- */
  function analysisBadge(item) {
    const status = detailStatusOf(item);
    const cls = { "통과": "good", "확인": "warn", "탈락": "bad" }[status] ?? "";
    const what = item.kind === "auction" ? "문서" : "상세";
    return el("span", { class: `badge ${cls}`, title: item.kind === "auction" ? "법원 문서 분석 판정" : "네이버 상세 분석 판정",
      text: status === "분석 전" ? "분석 전" : `${what} ${status}` });
  }
  // 확정 판정: 재개발닷컴 지번 확인, 또는 서울시 공식 지도 '안'(신통·모아타운 경계 포함)
  const confirmedByJaegebal = (item) => /^(재개발닷컴|서울시 공식 지도|국토부)/.test(String(item.zoneSource || ""));
  function zoneBadge(item) {
    if (item.kind === "auction" && !item.zone) return item.early ? el("span", { class: "badge warn", text: "초기 구역 같은 동" }) : null;
    const cls = { "안": "good", "경계": "warn", "초기구역 같은 동": "warn", "재개발닷컴 확인": "", "밖": "bad" }[item.zone] ?? "";
    if (!item.zone) return null;
    // 재개발닷컴 지번 확인을 거친 판정은 ✓ 를 붙인다. 공식 지도만 본 판정은 '미확인'.
    const label = confirmedByJaegebal(item) ? `구역 ${item.zone} ✓` : `구역 ${item.zone} · 미확인`;
    return el("span", { class: `badge ${cls}`, title: item.zoneSource || "", text: label });
  }
  function verdictBadge(item) {
    const cls = { "통과": "good", "권리확인": "warn", "보류": "" }[item.verdict] ?? "";
    return item.verdict ? el("span", { class: `badge ${cls}`, text: item.verdict }) : null;
  }
  const stageBadge = (item) => (item.stageClass ? el("span", { class: `badge ${item.stageClass === "초기" ? "good" : item.stageClass === "후기" ? "bad" : "warn"}`, text: `${item.stageClass} 단계` }) : null);
  function topBadges(item) {
    if (item.kind === "auction") {
      const left = dday(item.saleDate);
      return [el("span", { class: "badge", text: "경매" }), item.isNew ? el("span", { class: "badge new", text: "NEW" }) : null,
        item.change ? el("span", { class: "badge change", text: item.change }) : null,
        left === null ? null : el("span", { class: `badge ${left <= 14 ? "bad" : ""}`, text: left >= 0 ? `D-${left}` : "지남" }),
        analysisBadge(item), verdictBadge(item), zoneBadge(item), stageBadge(item), decisionBadge(item)];
    }
    return [el("span", { class: "badge", text: "매매" }),
      item.gone ? el("span", { class: "badge bad", text: `내려감 ${String(item.gone).slice(5)}` }) : null,
      item.isNew ? el("span", { class: "badge new", text: "NEW" }) : null,
      item.change ? el("span", { class: "badge change", text: item.change }) : null,
      deltaBadge(item), analysisBadge(item), zoneBadge(item), stageBadge(item), decisionBadge(item)];
  }
  function cardActions(item) {
    const state = decisionOf(item);
    return el("div", { class: "links" },
      itemLinks(item),
      el("button", { type: "button", class: "detail-btn", text: "상세", onclick: () => openDetail(item) }),
      ...[PICK, HOLD, DROP].map((d) => el("button", { type: "button", "aria-pressed": String(state === d), text: d, onclick: () => { setDecision(item, d); refresh(); } })));
  }
  function starButton(item, mini = false) {
    const on = Boolean(fav[item.id]);
    return el("button", {
      class: mini ? "star-mini" : "star", type: "button", "aria-pressed": String(on),
      "aria-label": on ? "관심 해제" : "관심 등록", title: on ? "관심 해제" : "관심 등록",
      onclick: (event) => toggleFav(item, event.currentTarget),
    }, on ? "★" : "☆");
  }
  function villaCard(item) {
    const facts = el("div", { class: "facts" },
      el("div", {}, el("span", { text: "전용 " }), item.areaSqm ? `${item.areaSqm}㎡${item.areaPyeong ? ` (${item.areaPyeong}평)` : ""}` : "-"),
      el("div", {}, el("span", { text: "층 " }), item.floor || "-"),
      item.direction ? el("div", {}, el("span", { text: "방향 " }), item.direction) : null,
      item.type ? el("div", {}, el("span", { text: "유형 " }), item.type) : null,
      item.confirmed ? el("div", {}, el("span", { text: "확인 " }), item.confirmed) : null,
    );
    const zoneLine = item.zoneName || item.early ? el("div", { class: "zone" },
      item.zoneName ? el("div", {}, el("b", { text: "구역 " }), zoneButtons(item.zoneName),
        `${item.zoneStage ? ` · ${item.zoneStage}` : ""}${item.zoneType ? ` (${item.zoneType})` : ""}`) : null,
      item.early ? el("div", {}, el("b", { text: "같은 동 초기 구역 " }), zoneButtons(item.early)) : null,
    ) : null;
    const stale = staleNote(item);
    const d = item.detail;
    const detailFacts = d ? el("div", { class: "facts" },
      d.builtYear ? el("div", {}, el("span", { text: "준공 " }), `${d.builtYear}년`) : null,
      d.elevators !== undefined ? el("div", {}, el("span", { text: "엘베 " }), d.elevators ? `${d.elevators}대` : "없음") : null,
      d.subwayMin ? el("div", {}, el("span", { text: "역 " }), `도보 ${d.subwayMin}분`) : null,
      d.moveIn ? el("div", {}, el("span", { text: "입주 " }), d.moveIn) : null,
      d.rooms ? el("div", {}, el("span", { text: "방 " }), `${d.rooms}${d.baths ? `·욕실 ${d.baths}` : ""}`) : null,
      d.landShareSqm ? el("div", {}, el("span", { text: "대지지분 " }), `${d.landShareSqm}㎡`) : null,
    ) : null;
    return [
      el("div", { class: "card-top" }, topBadges(item)),
      el("h3", { text: item.title || item.dong }),
      addressRow(item),
      el("div", { class: "price" }, priceText(item)),
      duplicateNote(item),
      (item.priceHistory || []).length > 1 ? el("div", { class: "reason", text: `가격 이력 ${historyLine(item)}` }) : null,
      item.value?.land || item.value?.area ? el("div", { class: "reason", text: item.value.text }) : null,
      /사전검토/.test(`${item.zoneName || ""} ${item.zoneType || ""} ${item.zoneStage || ""}`)
        ? el("div", { class: "note warn-note", text: "⚠ 사전검토 단계 — 구역 경계·사업 방식이 아직 안 정해졌어. 경계가 바뀌거나 사업이 멈출 수 있어 신중히." }) : null,
      /가로|소규모|모아|자율주택|재건축/.test(item.zoneType || "")
        ? el("div", { class: "note warn-note", text: "⚠ 중도 하차 어려움 — 조합설립인가가 나면 사실상 팔 수 없어(산 사람은 조합원이 못 됨). 아파트 될 때까지 들고 갈 집인지 생각해." }) : null,
      facts, detailFacts, zoneLine,
      d?.drops?.length ? el("div", { class: "note warn-note", text: `상세 탈락: ${d.drops.join(" · ")}` }) : null,
      smallLandNote(d),
      item.roadview ? el("div", { class: `reason${item.roadview.grade === "좋음" ? " good-text" : ""}`, text: `로드뷰 ${item.roadview.grade}: ${item.roadview.note}` }) : null,
      d?.checks?.length ? el("div", { class: "reason", text: `상세 확인: ${d.checks.join(" · ")}` }) : null,
      item.gone ? el("div", { class: "note warn-note", text: `${item.gone} 수집부터 목록에 없어 — 거래됐거나 내렸을 가능성` }) : null,
      item.buyWarning ? el("div", { class: "note warn-note", text: `⚠ ${item.buyWarning}` }) : null,
      stale ? el("div", { class: "reason", text: stale }) : null,
      item.feature ? el("div", { class: "reason", text: item.feature }) : null,
      item.reason ? el("div", { class: "reason", text: `확인할 것: ${item.reason}` }) : null,
    ];
  }
  function auctionCard(item) {
    const left = dday(item.saleDate);
    const facts = el("div", { class: "facts" },
      el("div", {}, el("span", { text: "매각기일 " }), item.saleDate || "-"),
      el("div", {}, el("span", { text: "법원 " }), item.court || "-"),
      el("div", {}, el("span", { text: "건물 " }), item.areaPyeong ? `${item.areaPyeong}평 (${item.areaSqm}㎡)` : "-"),
      item.landPyeong ? el("div", {}, el("span", { text: "토지 " }), `${item.landPyeong}평`) : null,
      el("div", {}, el("span", { text: "상태 " }), `${item.status || "-"}${item.failCount ? ` ${item.failCount}회` : ""}`),
    );
    return [
      el("div", { class: "card-top" }, topBadges(item)),
      el("h3", { text: `${item.caseNo}${item.itemNo ? ` [${item.itemNo}]` : ""}` }),
      el("div", { class: "sub", text: item.title }),
      el("div", { class: "price" }, priceText(item), el("small", { text: `감정 ${manwonLabel(item.appraisal / 10000)} · ${item.ratio ?? "-"}%` })),
      facts,
      item.specialTags && item.specialTags.length ? el("div", { class: "zone" }, el("b", { text: "권리 표시 " }), item.specialTags.join(", ")) : null,
      item.zoneName ? el("div", { class: "zone" }, el("b", { text: "구역 " }), zoneButtons(item.zoneName),
        `${item.zoneStage ? ` · ${item.zoneStage}` : ""}${item.zoneType ? ` (${item.zoneType})` : ""}`) : null,
      item.early ? el("div", { class: "zone" }, el("b", { text: "같은 동 초기 구역 " }), zoneButtons(item.early)) : null,
      item.buyWarning ? el("div", { class: "note warn-note", text: `⚠ ${item.buyWarning}` }) : null,
      item.analysis?.drops?.length ? el("div", { class: "note warn-note", text: `문서 탈락: ${item.analysis.drops.join(" · ")}` }) : null,
      item.analysis?.checks?.length ? el("div", { class: "reason", text: `문서 확인: ${item.analysis.checks.join(" · ")}` }) : null,
      item.analysis?.goods?.length ? el("div", { class: "reason good-text", text: `좋은 점: ${item.analysis.goods.join(" · ")}` }) : null,
      left !== null && left <= 14 && left >= 0 ? el("div", { class: "reason", text: "기일 2주 이내 — 조사 시간 부족 주의" }) : null,
      item.reason ? el("div", { class: "reason", text: item.reason }) : null,
    ];
  }
  function renderCard(item) {
    const card = el("article", {
      class: `card${fav[item.id] ? " is-fav" : ""}${isDropped(item) ? " is-hidden" : ""}${item.gone ? " is-gone" : ""}`,
      "data-id": item.id, tabindex: "0", "aria-label": `${item.title || item.caseNo} 상세 보기`,
    });
    card.append(starButton(item), ...(item.kind === "villa" ? villaCard(item) : auctionCard(item)).filter(Boolean));
    const out = outReason(item);
    if (out) card.append(el("div", { class: "out-reason", text: `빠진 이유: ${out}` }));
    for (const line of zoneNotes(item)) card.append(el("div", { class: "note warn-note", text: `⚠ ${line}` }));
    if (notes[item.id]) card.append(el("div", { class: "note", text: notes[item.id] }));
    const otherNote = othersLine(item);
    if (otherNote) card.append(otherNote);
    card.append(cardActions(item));
    card.addEventListener("click", (event) => { if (!event.target.closest("a, button")) openDetail(item); });
    card.addEventListener("keydown", (event) => { if (event.key === "Enter" && event.target === card) openDetail(item); });
    return card;
  }

  /* ---------- 표 ---------- */
  function renderTable(items) {
    const head = ["★", "구분", "지역·동", "이름·주소", "가격", "전용㎡", "층", "구역·초기구역", "상태", "내 판단", "기일", "링크"];
    const rows = items.map((item) => {
      const price = item.kind === "villa" ? priceText(item) : `${priceText(item)} (${item.ratio ?? "-"}%)`;
      const row = el("tr", { class: "clickable" },
        el("td", {}, starButton(item, true)),
        el("td", { text: `${item.kind === "villa" ? "매매" : "경매"}${item.isNew ? " · NEW" : ""}${item.gone ? " · 내려감" : ""}` }),
        el("td", { text: `${shortRegion(item.region)} ${item.dong || ""}` }),
        el("td", { class: "wrap", text: item.kind === "villa" ? item.title : `${item.caseNo} ${item.title}` }),
        el("td", { text: price }),
        el("td", { text: item.areaSqm ?? "" }),
        el("td", { text: item.floor || (item.floorNo ?? "") }),
        el("td", { class: "wrap", text: [item.zone, item.zoneName, item.early].filter(Boolean).join(" · ") }),
        el("td", { text: stateOf(item), title: outReason(item) }),
        el("td", {}, decisionOf(item) === "미정" ? "" : el("span", { class: `dec ${DEC_CLASS[decisionOf(item)] || ""}`, text: decisionOf(item) })),
        el("td", { text: item.saleDate ? `${item.saleDate} (D-${dday(item.saleDate)})` : "" }),
        el("td", { class: "links" }, itemLinks(item)),
      );
      row.addEventListener("click", (event) => { if (!event.target.closest("a, button")) openDetail(item); });
      return row;
    });
    return el("table", {}, el("thead", {}, el("tr", {}, head.map((h) => el("th", { text: h })))), el("tbody", {}, rows));
  }

  /* ---------- 상세 패널 ---------- */
  let detailItem = null;
  function kv(pairs) {
    const shown = pairs.filter(([, value]) => value !== "" && value !== null && value !== undefined && !(Array.isArray(value) && !value.length));
    return el("dl", { class: "kv" }, shown.flatMap(([key, value]) => [el("dt", { text: key }), el("dd", {}, value)]));
  }
  const section = (title, ...body) => el("section", { class: "detail-section" }, el("h3", { text: title }), body);
  function historyList(item) {
    const history = item.priceHistory || [];
    if (history.length < 2) return null;
    return el("ol", { class: "history" }, history.map(([day, price], index) => {
      const diff = index ? price - history[index - 1][1] : 0;
      return el("li", {}, `${day} `, el("b", { text: manwonLabel(price) }),
        diff ? el("span", { class: diff < 0 ? "down" : "up", text: ` ${diff < 0 ? "↓" : "↑"}${manwonLabel(Math.abs(diff))}` }) : null);
    }));
  }
  function reviewSection(item) {
    const entry = review[item.id] || { state: "", reasons: [] };
    const stateButton = (state) => el("button", {
      class: `seg${entry.state === state ? " on" : ""}${state === DROP ? " drop" : ""}`, type: "button", "aria-pressed": String(entry.state === state),
      onclick: () => { setDecision(item, state); refresh(); renderDetail(); },
    }, state);
    const reasons = el("div", { class: "chips" }, REASONS.map((reason) => el("button", {
      class: "chip", type: "button", "aria-pressed": String((entry.reasons || []).includes(reason)),
      onclick: () => { toggleReason(item, reason); refresh(); renderDetail(); },
    }, reason)));
    const status = el("span", { class: "save-state", text: notes[item.id] ? "저장돼 있어" : "" });
    let timer;
    const area = el("textarea", { rows: "4", placeholder: "왜 검토·보류·제외인지, 임장·통화 메모… (예: 골목 경사 심함, 1층 노래방)" });
    area.value = notes[item.id] || "";
    area.addEventListener("input", () => {
      status.textContent = "저장 중…";
      clearTimeout(timer);
      timer = setTimeout(() => {
        const text = area.value.trim();
        if (text) notes[item.id] = text; else delete notes[item.id];
        save(STORE.notes, notes);
        queueSync(item.id);
        status.textContent = syncReady() ? "저장했어 · 시트로 보내는 중" : "저장했어";
        refresh();
      }, 500);
    });
    return section("내 판단",
      othersLine(item),
      el("div", { class: "segs", role: "group", "aria-label": "판단" }, stateButton(PICK), stateButton(HOLD), stateButton(DROP)),
      el("p", { class: "hint", text: "이유(여러 개 가능)" }), reasons,
      el("p", { class: "hint" }, "의견 ", status), area);
  }
  function renderDetail() {
    const item = detailItem;
    if (!item) return;
    const dialog = $("#detail");
    const isVilla = item.kind === "villa";
    const left = dday(item.saleDate);
    const title = isVilla ? (item.title || item.dong) : `${item.caseNo}${item.itemNo ? ` [${item.itemNo}]` : ""}`;
    // 위에 붙는 건 얇은 막대 한 줄(제목·가격·닫기)만 — 나머지 머리글은 같이 스크롤된다(2026-12-03 알파 "위에가 너무 가림")
    const bar = el("div", { class: "detail-bar" },
      el("span", { class: "detail-bar-title", text: title }),
      el("span", { class: "detail-bar-price", text: priceText(item) }),
      el("button", { class: "detail-close", type: "button", "aria-label": "닫기", text: "✕", onclick: () => dialog.close() }));
    const head = el("header", { class: "detail-head" },
      el("div", { class: "detail-top" }, el("div", { class: "card-top" }, topBadges(item))),
      el("h2", { id: "detailTitle", text: title }),
      el("div", { class: "sub", text: isVilla ? item.region : item.title }),
      addressRow(item),
      el("div", { class: "json-row" },
        el("button", { type: "button", class: "addr-copy kakao-copy", text: "카톡 복사", onclick: () => copyItemKakao(item) }),
        el("button", { type: "button", class: "addr-copy", text: "이 매물 JSON 복사", onclick: () => copyItemJson(item) })),
      el("div", { class: "detail-price" },
        el("span", { class: "price", text: priceText(item) }),
        isVilla ? null : el("small", { text: ` 감정 ${manwonLabel(item.appraisal / 10000)} · ${item.ratio ?? "-"}%` }),
        starButton(item)),
    );
    const body = [];
    if (item.gone) body.push(el("div", { class: "note warn-note", text: `${item.gone} 수집부터 네이버 목록에 없어 — 거래됐거나 내렸을 가능성이 커. 아래는 마지막으로 본 정보야.` }));
    if (item.buyWarning) body.push(el("div", { class: "note warn-note", text: `⚠ ${item.buyWarning}` }));
    for (const line of zoneNotes(item)) body.push(el("div", { class: "note warn-note", text: `⚠ ${line}` }));
    if (isVilla) {
      const d = item.detail;
      if (smallLandNote(d)) body.push(smallLandNote(d));
      body.push(d ? section(`상세 분석 — ${d.status}${d.fetched ? ` (${d.fetched} 기준)` : ""}`,
        d.drops?.length ? el("div", { class: "note warn-note", text: `탈락: ${d.drops.join(" · ")}` }) : null,
        d.checks?.length ? el("div", { class: "note", text: `확인할 것: ${d.checks.join(" · ")}` }) : null,
        kv([
          ["주소", addressOf(item).full ? addressRow(item) : lotNote(item)], ["준공", d.builtYear ? `${d.builtYear}년 (${new Date().getFullYear() - d.builtYear}년차)` : ""],
          ["구조·용도", [d.structure, d.purpose].filter(Boolean).join(" · ")], ["세대·층수", [d.households ? `${d.households}세대` : "", d.floors ? `지상 ${d.floors}층` : ""].filter(Boolean).join(" · ")],
          ["엘리베이터", d.elevators === undefined ? "" : d.elevators ? `${d.elevators}대` : "없음"],
          ["주차", [d.parkingCount !== undefined ? `${d.parkingCount}대` : "", d.parking === "N" ? "주차 불가" : d.parking === "Y" ? "주차 가능" : ""].filter(Boolean).join(" · ")],
          ["방·욕실", d.rooms ? `방 ${d.rooms} · 욕실 ${d.baths ?? "-"}` : ""], ["역까지", d.subwayMin ? `도보 ${d.subwayMin}분` : ""],
          ["입주", [d.moveIn, d.moveInTalk].filter(Boolean).join(" · ")], ["대지지분", d.landShareSqm ? `${d.landShareSqm}㎡ (${(d.landShareSqm / 3.3058).toFixed(1)}평)` : ""],
          ["한줄 특징", d.headline],
        ])) : section("상세 분석", el("p", { class: "hint", text: "아직 상세를 못 받은 매물이야 — 매일 새벽 순서대로 분석해." })));
      const rv = item.roadview;
      body.push(section("로드뷰 현황", rv
        ? el("div", { class: `note ${rv.grade === "탈락" || rv.grade === "감점" ? "warn-note" : rv.grade === "좋음" ? "good-note" : ""}` },
          el("b", { text: `${rv.grade || "평가"} ` }), rv.note || "", rv.shot ? ` (촬영 ${rv.shot})` : "")
        : el("p", { class: "hint", text: "아직 로드뷰 평가 전이야 — 상세 통과·구역 안 매물부터 매일 새벽 찍어서 아침에 평가해." }),
        item.lat && item.lng ? el("div", { class: "links" }, el("a", { href: `https://map.kakao.com/link/roadview/${item.lat},${item.lng}`, target: "_blank", rel: "noopener", text: "로드뷰 직접 보기" })) : null));
      if (isVilla && d) body.push(privateSection(item));
      body.push(section("가격", kv([
        ["지금", priceText(item)],
        ["처음 본 가격", item.firstPrice ? `${manwonLabel(item.firstPrice)}${item.firstSeen ? ` (${item.firstSeen})` : ""}` : ""],
        ["변동", historyList(item)],
      ])));
      body.push(section("매물 정보", kv([
        ["유형", item.type], ["전용", item.areaSqm ? `${item.areaSqm}㎡${item.areaPyeong ? ` (${item.areaPyeong}평)` : ""}` : ""],
        ["공급", item.supplySqm ? `${item.supplySqm}㎡` : ""], ["층", item.floor], ["방향", item.direction],
        ["중개사 확인일", item.confirmed], ["처음 본 날", item.firstSeen], ["마지막 확인", item.lastSeen],
        ["태그", (item.tags || []).join(", ")], ["특징", item.feature],
      ])));
      body.push(section("정비구역", kv([
        ["구역 판정", item.zone ? `${item.zone} — ${item.zoneSource || item.zoneWait || ""}` : ""], ["구역", item.zoneName ? zoneButtons(item.zoneName) : ""],
        ["발표 후보지", item.earlyNear || ""],
        ["입주권 확인", item.rightsWarning || ""],
        ["가까운 역", item.station ? `${item.station}${item.accessNote ? ` — ${item.accessNote}` : ""}` : ""],
        ["토지이용계획", item.landUse ? ([...item.landUse.signals, ...item.landUse.weak.map((w) => `${w}(존치구역일 수 있음)`)].join(" · ") || "재개발 관련 지정 없음") : ""],
        ["구역 유형", item.zoneType], ["구역 단계", item.zoneStage], ["단계 구분", item.stageClass],
        ["공식 지도", item.mapZone && item.mapZone !== item.zone ? `${item.mapZone} (참고)` : ""],
        ["같은 동 초기 구역", item.early ? zoneButtons(item.early) : ""],
      ]), el("p", { class: "hint", text: confirmedByJaegebal(item)
        ? (String(item.zoneSource).startsWith("재개발닷컴") ? "재개발닷컴 지번 검색으로 확인한 결과야. 최종은 구청 고시로 한 번 더."
          : String(item.zoneSource).startsWith("국토부")
            ? "국토부 정비예정구역(정비계획 수립 중·행위제한) 지도 기준이야 — 아주 초기 단계. 재개발닷컴 버튼으로 직접 확인할 수 있어."
            : "서울시 공식 구역 지도(신속통합기획·모아타운 경계 포함) 기준이야. 상세의 재개발닷컴 버튼으로 직접 확인할 수 있어.")
        : "공식 지도 1차 판정이야(재개발닷컴 미확인). 지번이 가려진 매물은 중개사에게 지번을 물어 재개발닷컴에서 확인해." })));
      body.push(section("1차 판정", kv([["판정", item.verdict], ["확인할 것", item.reason]])));
      const stale = staleNote(item);
      if (stale) body.push(el("p", { class: "hint", text: stale }));
    } else {
      body.push(section("경매 정보", kv([
        ["사건번호", `${item.caseNo}${item.itemNo ? ` [${item.itemNo}]` : ""}`], ["법원", item.court],
        ["매각기일", item.saleDate ? `${item.saleDate}${left !== null ? ` (${left >= 0 ? `D-${left}` : "지남"})` : ""}` : ""],
        ["감정가", manwonLabel(item.appraisal / 10000)], ["최저가", `${manwonLabel(item.lowest / 10000)} (${item.ratio ?? "-"}%)`],
        ["상태", `${item.status || ""}${item.failCount ? ` · 유찰 ${item.failCount}회` : ""}`],
        ["건물", item.areaPyeong ? `${item.areaPyeong}평 (${item.areaSqm}㎡)` : ""], ["토지", item.landPyeong ? `${item.landPyeong}평` : ""],
        ["층", item.floorNo ? `${item.floorNo}층` : item.floorMark], ["권리 표시", (item.specialTags || []).join(", ")],
        ["1차 판정", item.verdict], ["판정 사유", item.reason], ["같은 동 초기 구역", item.early ? zoneButtons(item.early) : ""],
      ])));
      if (left !== null && left >= 0 && left <= 14) body.push(el("div", { class: "note warn-note", text: "기일 2주 이내 — 조사 시간 부족 주의" }));
      body.push(section("정비구역", kv([
        ["지번", item.jibun], ["구역 판정", item.zone], ["구역", item.zoneName ? zoneButtons(item.zoneName) : ""], ["구역 유형", item.zoneType],
        ["구역 단계", item.zoneStage], ["단계 구분", item.stageClass],
      ]), el("p", { class: "hint", text: item.zone && item.zone !== "재개발닷컴 확인"
        ? "재개발닷컴 지번 검색 결과야(자동). 최종은 구청 고시로 확인해."
        : "지번을 못 뽑았거나 검색이 안 된 주소야. 재개발닷컴에서 직접 확인해." })));
      const a = item.analysis;
      body.unshift(a && a.status !== "분석 전" ? section(`법원 문서 분석 — ${a.status}${a.fetched ? ` (${a.fetched} 기준)` : ""}`,
        a.drops?.length ? el("div", { class: "note warn-note", text: `탈락: ${a.drops.join(" · ")}` }) : null,
        a.checks?.length ? el("div", { class: "note", text: `확인할 것: ${a.checks.join(" · ")}` }) : null,
        a.goods?.length ? el("div", { class: "note good-note", text: `좋은 점: ${a.goods.join(" · ")}` }) : null,
        kv([
          ["점유", a.occupancy], ["임차인", (a.tenants || []).length
            ? a.tenants.map((t) => `전입 ${t.전입일 || "미상"} · 보증금 ${t.보증금}${t.확정일자 ? ` · 확정 ${t.확정일자}` : ""}`).join(" / ") : "현황조사상 없음"],
          ["매각물건명세서", a.specState === "열람" ? `열람 — 최선순위 ${a.seniorDate || "미기재"}` : a.specState === "미공개" ? "아직 미공개(매각기일 약 1주 전 공개)" : a.specState],
          ["물건 상태", a.caseState], ["최근 입찰", a.recentBid], ["청구금액", a.claim],
          ["당사자", Object.entries(a.roles || {}).map(([k, v]) => `${k} ${v}`).join(", ")],
        ])) : section("법원 문서 분석", el("p", { class: "hint", text: a?.checks?.[0] || "아직 법원 문서를 못 받은 물건이야." })));
      body.splice(1, 0, appraisalSection(item));
    }
    body.push(mediaSection(item));
    body.push(reviewSection(item));
    body.push(section("링크", el("div", { class: "links" }, itemLinks(item))));
    dialog.replaceChildren(el("div", { class: "detail-inner" }, bar, head, el("div", { class: "detail-body" }, body)));
  }

  /* ---------- 감정평가서(사람이 법원경매에서 내려받아 inbox 에 넣으면 Chatty 가 읽는다) ---------- */
  // 감정평가사협회 뷰어는 자동 조회·주소 직접 열기를 막는다 → 법원경매 사건검색 화면을 열고 사건번호를 복사해 준다.
  const COURT_CASE_SEARCH = "https://www.courtauction.go.kr/pgj/index.on?w2xPath=/pgj/ui/pgj100/PGJ159M00.xml";
  function caseLabel(item) {
    const [year, number] = String(item.caseNo || "").split("-");
    return number ? `${item.court} ${year}타경${number}` : `${item.court} ${item.caseNo}`;
  }
  function appraisalSection(item) {
    const ap = item.appraisalDoc; // 감정평가서 분석(감정가 숫자는 item.appraisal)
    const open = el("a", {
      href: COURT_CASE_SEARCH, target: "_blank", rel: "noopener", class: "btn small", text: "법원경매에서 열기",
      onclick: () => {
        const label = caseLabel(item);
        const done = () => toast(`'${label}' 복사했어 — 법원·연도·번호 넣고 검색 → 감정평가서 → 내려받기`);
        if (navigator.clipboard) navigator.clipboard.writeText(label).then(done, () => toast(`'${label}' 검색해`)); else toast(`'${label}' 검색해`);
      },
    });
    if (ap) {
      // 자금(대출·현금) 계획은 잠긴 조각에만 있다 — 로그인한 브라우저에서 상세를 열 때 푼다(2026-12-04 알파 '다 넣어줘')
      let money = null;
      if (ap.hasMoney) {
        money = el("div", { class: "note", text: syncReady() ? "자금 계획 불러오는 중…" : "자금 계획(대출·현금)은 로그인하면 보여." });
        if (syncReady()) privateOf(item).then((p) => {
          money.textContent = p?.money?.length ? `자금 계획: ${p.money.join(" · ")}` : "자금 계획을 못 풀었어 — 다시 로그인해 줘.";
        });
      }
      return section(`감정평가서 — Chatty 분석${ap.read ? ` (${ap.read})` : ""}`,
        money,
        ap.risks?.length ? el("div", { class: "note warn-note", text: `주의: ${ap.risks.join(" · ")}` }) : null,
        ap.goods?.length ? el("div", { class: "note good-note", text: `좋은 점: ${ap.goods.join(" · ")}` }) : null,
        kv([["감정 기준시점", ap.baseDate], ["감정가", ap.value], ["토지·건물", ap.split], ["건물 상태", ap.building],
          ["비교 사례", ap.comparables], ["한 줄 평", ap.summary]]),
        el("div", { class: "links" }, open));
    }
    return section("감정평가서",
      el("p", { class: "hint", text: "자동으로는 못 받아(감정평가사협회가 막음). 관심 물건만 이렇게 해 줘:" }),
      el("ol", { class: "steps" },
        el("li", { text: "아래 '법원경매에서 열기' → 사건번호가 복사돼" }),
        el("li", { text: "법원·연도·번호 넣고 검색 → 위쪽 '감정평가서' 버튼" }),
        el("li", { text: "뷰어에서 PDF 내려받기 → D:\\Project\\wedding\\inbox\\감정평가서 폴더에 넣기(파일 이름은 그대로 둬도 돼)" }),
        el("li", { text: "다음 날 아침 Chatty 가 읽고 여기에 분석을 붙여" })),
      el("div", { class: "links" }, open));
  }

  /* ---------- 비공개 자료함(로드뷰·재개발닷컴 화면·법원 문서 원문·임차인 실명) ---------- */
  // 공개 사이트·저장소에는 없다. '시트 연결'한 브라우저에서만 구글 드라이브 자료함을 불러온다.
  const mediaCache = {};
  function mediaSection(item) {
    const box = el("div", { class: "media-box" });
    const wrap = section("자료(비공개)", box);
    if (!syncReady()) {
      box.append(el("p", { class: "hint", text: "로드뷰·재개발닷컴 화면·법원 문서 원문·임차인 실명은 로그인한 브라우저에서만 보여(맨 위 '로그인')." }));
      return wrap;
    }
    const draw = (files) => {
      if (!files.length) { box.replaceChildren(el("p", { class: "hint", text: "아직 쌓인 자료가 없어 — 새벽 자동 실행 때 모아서 올려." })); return; }
      // PDF 는 드라이브 주소로 연다(소유자 계정 로그인 필요 — 유진은 드라이브 폴더 공유 뒤 열림)
      const images = files.filter((f) => /^image\//.test(f.mime || "") && f.data);
      const texts = files.filter((f) => /^text\//.test(f.mime || "") && f.data);
      const priv = files.find((f) => f.name === "private.json" && f.data);
      const pdfs = files.filter((f) => f.mime === "application/pdf" && safeUrl(f.url));
      const parts = [];
      if (pdfs.length) parts.push(el("div", { class: "links" }, pdfs.map((f) => el("a", {
        href: safeUrl(f.url), target: "_blank", rel: "noopener", text: `📄 ${f.name.replace(/\.pdf$/, "")} (${Math.round((f.bytes || 0) / 1024 / 1024 * 10) / 10}MB)`,
      }))));
      if (images.length) parts.push(el("div", { class: "gallery" }, images.map((f) => {
        const src = `data:${f.mime};base64,${f.data}`;
        return el("figure", {}, el("img", { src, alt: f.name, loading: "lazy", onclick: () => openImage(src, f.name) }),
          el("figcaption", { text: f.name.replace(/\.[^.]+$/, "").replace(/_/g, " ") }));
      })));
      if (priv) {
        try {
          const info = JSON.parse(decodeBase64Utf8(priv.data));
          if ((info.임차인 || []).length) parts.push(kv(info.임차인.map((t, i) => [`임차인 ${i + 1}`,
            `${t.이름 || "?"} · ${t.구분 || ""} · 전입 ${t.전입일 || "미상"} · 보증금 ${t.보증금 || "미상"}${t.차임 ? ` · 차임 ${t.차임}` : ""}${t.확정일자 ? ` · 확정 ${t.확정일자}` : ""}`])));
        } catch { /* 깨진 파일은 건너뛴다 */ }
      }
      for (const f of texts) parts.push(el("details", { class: "doc" }, el("summary", { text: `${f.name.replace(/\.txt$/, "")} 원문` }),
        el("pre", { text: decodeBase64Utf8(f.data) })));
      const skipped = files.filter((f) => f.skipped).length;
      if (skipped) parts.push(el("p", { class: "hint", text: `용량이 커서 ${skipped}개는 못 불러왔어(드라이브 자료함에서 직접 보기).` }));
      box.replaceChildren(...parts);
    };
    if (mediaCache[item.id]) { draw(mediaCache[item.id]); return wrap; }
    box.append(el("p", { class: "hint", text: "자료 불러오는 중…" }));
    callSheet({ action: "media", id: item.id })
      .then((result) => { mediaCache[item.id] = result.files || []; if (detailItem?.id === item.id) draw(mediaCache[item.id]); })
      .catch(() => box.replaceChildren(el("p", { class: "hint", text: "자료함을 못 불러왔어 — 잠시 뒤 다시 열어 봐." })));
    return wrap;
  }
  function decodeBase64Utf8(data) {
    const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
    return new TextDecoder("utf-8").decode(bytes);
  }
  function openImage(src, name) {
    const viewer = el("dialog", { class: "image-viewer" }, el("img", { src, alt: name }),
      el("button", { class: "detail-close", type: "button", text: "✕", "aria-label": "닫기", onclick: () => viewer.close() }));
    viewer.addEventListener("close", () => viewer.remove());
    viewer.addEventListener("click", (e) => { if (e.target === viewer) viewer.close(); });
    document.body.append(viewer);
    viewer.showModal();
  }
  function openDetail(item) {
    detailItem = item;
    renderDetail();
    const dialog = $("#detail"), url = `${location.pathname}#item=${encodeURIComponent(item.id)}`;
    // 새로 열 때는 방문 기록을 하나 쌓는다 — 휴대폰 '뒤로 가기'로 상세만 닫히게(2026-12-03 알파 "새 창처럼")
    if (!dialog.open) { history.pushState({ detail: true }, "", url); dialog.showModal(); }
    else history.replaceState({ detail: true }, "", url);
    dialog.scrollTop = 0;
  }
  $("#detail").addEventListener("close", () => {
    detailItem = null;
    if (history.state?.detail) history.back(); // 닫기 버튼으로 닫으면 쌓아 둔 기록도 걷어 낸다
    else if (location.hash.startsWith("#item=")) history.replaceState(null, "", location.pathname);
  });
  window.addEventListener("popstate", () => {
    const dialog = $("#detail");
    if (dialog.open && !location.hash.startsWith("#item=")) dialog.close();
  });
  $("#detail").addEventListener("click", (event) => { if (event.target === event.currentTarget) event.currentTarget.close(); });

  /* ---------- 지도 ---------- */
  let map = null, markerLayer = null, leafletLoading = null, mapFitKey = "", mapToken = 0;
  function loadLeaflet() {
    if (window.L) return Promise.resolve();
    if (leafletLoading) return leafletLoading;
    leafletLoading = new Promise((resolve, reject) => {
      const css = document.createElement("link");
      Object.assign(css, { rel: "stylesheet", href: LEAFLET.css, integrity: LEAFLET.cssSri, crossOrigin: "" });
      const js = document.createElement("script");
      Object.assign(js, { src: LEAFLET.js, integrity: LEAFLET.jsSri, crossOrigin: "" });
      js.onload = () => resolve();
      js.onerror = () => { leafletLoading = null; reject(new Error("지도 도구 불러오기 실패")); };
      document.head.append(css, js);
    });
    return leafletLoading;
  }
  function renderLegend() {
    $("#mapLegend").replaceChildren(...Object.entries(ZONE_COLOR).map(([name, color]) =>
      el("span", { class: "legend-item" }, el("i", { style: `background:${color}` }), `구역 ${name}`)),
      el("span", { class: "legend-item" }, el("i", { class: "fav-ring" }), "관심"));
  }
  async function renderMap(items, fitKey) {
    const token = ++mapToken;
    try { await loadLeaflet(); } catch (error) { $("#mapNote").textContent = "지도 도구를 못 불러왔어 — 인터넷 연결을 확인하고 새로고침해 봐"; return; }
    if (token !== mapToken) return; // 그사이 조건이 또 바뀌었다
    const L = window.L;
    if (!map) {
      map = L.map("mapCanvas", { preferCanvas: true, zoomControl: true }).setView([37.55, 127.0], 11);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap 기여자" }).addTo(map);
      markerLayer = L.layerGroup().addTo(map);
      renderLegend();
    }
    map.invalidateSize();
    markerLayer.clearLayers();
    const points = items.filter((i) => typeof i.lat === "number" && typeof i.lng === "number");
    for (const item of points) {
      const starred = Boolean(fav[item.id]);
      const marker = L.circleMarker([item.lat, item.lng], {
        radius: starred ? 8 : 6, weight: starred ? 3 : 1, color: starred ? "#ffb800" : "#ffffff",
        fillColor: ZONE_COLOR[item.zone] || "#8c94a8", fillOpacity: isDropped(item) ? 0.35 : 0.9,
      });
      marker.bindTooltip(el("div", { text: `${item.title} · ${priceText(item)}${item.areaSqm ? ` · ${item.areaSqm}㎡` : ""}` }));
      marker.on("click", () => openDetail(item));
      markerLayer.addLayer(marker);
    }
    if (fitKey !== mapFitKey && points.length) {
      map.fitBounds(L.latLngBounds(points.map((p) => [p.lat, p.lng])), { padding: [24, 24], maxZoom: 16 });
      mapFitKey = fitKey;
    }
    const missing = items.length - points.length;
    $("#mapNote").textContent = `${points.length}건 표시 — 점을 누르면 상세가 열려` +
      (missing ? ` · 좌표 없는 ${missing}건(경매·내려간 매물)은 지도에서 빠짐` : "");
  }

  /* ---------- 그리기 ---------- */
  function refresh() {
    persistUi();
    renderFilters();
    for (const button of document.querySelectorAll(".tab[data-tab]")) button.setAttribute("aria-selected", String(button.dataset.tab === ui.tab));
    for (const button of document.querySelectorAll("[data-view]")) button.setAttribute("aria-pressed", String(button.dataset.view === ui.view));
    $('[data-count="all"]').textContent = data.villa.length + data.auction.length;
    $('[data-count="villa"]').textContent = data.villa.length;
    $('[data-count="auction"]').textContent = data.auction.length;
    $('[data-count="fav"]').textContent = [...allItems(), ...data.gone].filter((i) => fav[i.id]).length;
    $("#favBar").hidden = ui.tab !== "fav";

    const base = baseItems();
    const shown = sortItems(base.filter((item) => matches(item)));
    // 상태 줄에서 안 고른 칸은 몇 건이 숨었는지 한 줄로(다른 조건은 다 건 채로 센다)
    const hiddenStates = stateFilterOn() ? [...stateCounts(base)].filter(([state, n]) => n && !ui.states.includes(state))
      .sort((a, b) => STATES.indexOf(a[0]) - STATES.indexOf(b[0])) : [];
    $("#resultLine").textContent = `${shown.length}건 표시 / 전체 ${base.length}건` +
      (hiddenStates.length ? ` · 숨김: ${hiddenStates.map(([state, n]) => `${state} ${n}`).join(" · ")}` : "");
    const list = $("#list");
    const { sort: _sort, view: _view, ...filterState } = ui;
    const filterKey = JSON.stringify(filterState);
    const signature = `${filterKey}|${ui.sort}|${ui.view}`;
    if (signature !== refresh.lastSignature) { refresh.limit = PAGE_SIZE; refresh.lastSignature = signature; }
    const mapMode = ui.view === "map";
    list.hidden = mapMode;
    $("#mapWrap").hidden = !mapMode;
    const more = $("#more");
    if (mapMode) {
      list.replaceChildren();
      more.hidden = true;
      renderMap(shown, filterKey);
    } else {
      list.className = ui.view === "table" ? "cards as-table" : "cards";
      const visible = shown.slice(0, refresh.limit);
      if (ui.view === "table") list.replaceChildren(renderTable(visible));
      else list.replaceChildren(...visible.map(renderCard));
      more.hidden = shown.length <= visible.length;
      more.textContent = `더 보기 (${visible.length} / ${shown.length})`;
    }
    $("#empty").hidden = shown.length > 0;
    if (!shown.length) {
      const why = [];
      if (ui.q.trim()) why.push(`검색어 '${ui.q.trim()}'`);
      if ($("#filterBadge").textContent !== "0" && !$("#filterBadge").hidden) why.push(`필터 ${$("#filterBadge").textContent}개`);
      const hiddenByState = hiddenStates.reduce((sum, [, n]) => sum + n, 0);
      $("#emptyText").textContent = base.length === 0
        ? (ui.tab === "fav" ? "아직 관심 등록한 게 없어. 카드 오른쪽 위 ☆ 를 눌러." : "아직 데이터가 없어.")
        : hiddenByState
          ? `고른 상태에는 없어 — ${hiddenStates.map(([state, n]) => `'${state}' ${n}건`).join(", ")}은 상태 줄에서 누르면 보여.`
          : `${why.join(", ") || "조건"} 때문에 ${base.length}건이 다 가려졌어.`;
      $("#emptyReset").hidden = base.length === 0;
    }
  }

  /* 대지지분 10평(33㎡) 미만 경고(2026-12-03 알파 "대지가 너무 작다") — 빼지는 않고 표시만 */
  const SMALL_LAND_SQM = 33;
  function smallLandNote(d) {
    const land = Number(d?.landShareSqm);
    if (!land || land >= SMALL_LAND_SQM) return null;
    return el("div", { class: "note warn-note", text: `⚠ 대지 작음 — 대지지분 ${land.toFixed(1)}㎡(${(land / 3.3058).toFixed(1)}평): 권리가액이 작아 분담금 부담이 커` });
  }

  /* ---------- 도구 막대 숨기기(2026-12-03 알파 "위에 영역이 너무 가린다") ----------
     막대가 화면 높이의 25%를 넘을 때만(휴대폰): 아래로 내리면 숨기고, 위로 조금만 올려도 다시 보인다.
     상세 필터를 연 동안과 맨 위 근처에서는 숨기지 않는다. */
  // 숨은 뒤에는 위로 올려도 저절로 안 나온다 — '필터·검색' 버튼을 눌러야 내려온다(2026-12-03 알파).
  function watchToolbarScroll() {
    const bar = $("#toolbar"), pull = $("#toolbarPull"), STEP = 8, HIDE_AFTER = 60;
    let lastY = window.scrollY, shownAt = 0;
    const setHidden = (hidden) => { bar.classList.toggle("is-hidden", hidden); pull.hidden = !hidden; };
    window.addEventListener("scroll", () => {
      const y = window.scrollY, tall = bar.offsetHeight > window.innerHeight * 0.25;
      if (y < shownAt) shownAt = y; // 버튼으로 내린 뒤 위로 올렸으면 기준도 같이 올린다(안 그러면 다시 내려도 안 숨음)
      if (!tall || !$("#filters").hidden || y < bar.offsetHeight) setHidden(false);
      else if (y > lastY + STEP && y > shownAt + HIDE_AFTER) setHidden(true);
      lastY = y;
    }, { passive: true });
    pull.addEventListener("click", () => { shownAt = window.scrollY; setHidden(false); });
    bar.addEventListener("focusin", () => { shownAt = window.scrollY; setHidden(false); });
  }

  /* ---------- 관심 ---------- */
  function toggleFav(item, button) {
    if (fav[item.id]) delete fav[item.id]; else fav[item.id] = { at: todayText(), title: item.title };
    save(STORE.fav, fav);
    toast(fav[item.id] ? "관심 목록에 넣었어" : "관심에서 뺐어");
    refresh();
    if ($("#detail").open && detailItem) renderDetail();
    const star = document.querySelector(`.card[data-id="${CSS.escape(item.id)}"] .star`);
    if (fav[item.id] && star && button) star.classList.add("pop");
  }

  /* ---------- 공유 ---------- */
  function favShareUrl() {
    const ids = Object.keys(fav);
    return `${location.origin}${location.pathname}#fav=${encodeURIComponent(ids.join(","))}`;
  }
  $("#shareFav").addEventListener("click", async () => {
    const url = favShareUrl();
    try { await navigator.clipboard.writeText(url); toast("링크 복사했어 — 카톡에 붙여 넣으면 돼"); }
    catch { prompt("이 링크를 복사해", url); }
  });
  $("#exportFav").addEventListener("click", async () => {
    const lines = [...allItems(), ...data.gone].filter((i) => fav[i.id]).map((i) => {
      const head = i.kind === "villa" ? `[매매${i.gone ? "·내려감" : ""}] ${i.region} ${i.title} ${priceText(i)} 전용${i.areaSqm ?? "-"}㎡ ${i.floor || ""}` :
        `[경매] ${i.caseNo} ${i.title} 최저 ${manwonLabel(i.lowest / 10000)} 기일 ${i.saleDate}`;
      return `${head}${notes[i.id] ? `\n  메모: ${notes[i.id]}` : ""}${i.link ? `\n  ${i.link}` : ""}`;
    });
    const text = lines.join("\n\n") || "관심 목록이 비었어";
    try { await navigator.clipboard.writeText(text); toast("관심 목록을 글로 복사했어"); }
    catch { prompt("이 내용을 복사해", text); }
  });
  function importFromHash() {
    const itemMatch = location.hash.match(/item=([^&]+)/);
    if (itemMatch) {
      const item = findItem(decodeURIComponent(itemMatch[1]));
      // 주소로 바로 들어온 경우: 목록 주소로 바꾼 뒤 상세를 쌓는다(뒤로 가기 = 목록)
      history.replaceState(null, "", location.pathname);
      if (item) openDetail(item); else toast("그 매물은 지금 목록에 없어");
      return;
    }
    const match = location.hash.match(/fav=([^&]+)/);
    if (!match) return;
    const ids = decodeURIComponent(match[1]).split(",").filter(Boolean);
    const fresh = ids.filter((id) => !fav[id]);
    if (fresh.length && confirm(`공유받은 관심 ${ids.length}건 중 새로운 ${fresh.length}건을 내 관심 목록에 넣을까?`)) {
      for (const id of fresh) fav[id] = { at: todayText(), title: findItem(id)?.title || "", shared: true };
      save(STORE.fav, fav);
      ui.tab = "fav";
      toast(`관심 ${fresh.length}건 추가했어`);
    }
    history.replaceState(null, "", location.pathname);
  }

  /* ---------- 입력 연결 ---------- */
  const NUMBER_KEYS = ["priceMin", "priceMax", "areaMin", "areaMax", "ddayMax"];
  const SWITCH_KEYS = PANEL_SWITCHES;
  function bindInputs() {
    // 탭을 바꿔도 군·구·구역 선택은 그대로 둔다(매매·경매를 같은 지역으로 비교하려고).
    for (const button of document.querySelectorAll(".tab[data-tab]")) button.addEventListener("click", () => { ui.tab = button.dataset.tab; refresh(); });
    for (const button of document.querySelectorAll("[data-view]")) button.addEventListener("click", () => { ui.view = button.dataset.view; refresh(); });
    $("#qPrice").addEventListener("change", (e) => { ui.priceBand = e.target.value; refresh(); if (ui.priceBand === CUSTOM) $("#priceMin").focus(); });
    $("#qArea").addEventListener("change", (e) => { ui.areaBand = e.target.value; refresh(); if (ui.areaBand === CUSTOM) $("#areaMin").focus(); });
    let timer;
    $("#q").value = ui.q;
    $("#q").addEventListener("input", (e) => { clearTimeout(timer); timer = setTimeout(() => { ui.q = e.target.value; refresh(); }, 150); });
    let zoneTimer;
    $("#zoneQ").addEventListener("input", (e) => { clearTimeout(zoneTimer); zoneTimer = setTimeout(() => { zoneQuery = e.target.value; renderZonePicker(); }, 120); });
    $("#sort").value = ui.sort;
    $("#sort").addEventListener("change", (e) => { ui.sort = e.target.value; refresh(); });
    for (const key of NUMBER_KEYS) {
      const input = $(`#${key}`); input.value = ui[key];
      input.addEventListener("input", () => { ui[key] = input.value; refresh(); });
    }
    for (const key of SWITCH_KEYS) {
      const input = $(`#${key}`); input.checked = ui[key];
      input.addEventListener("change", () => { ui[key] = input.checked; refresh(); });
    }
    $("#filterToggle").addEventListener("click", () => {
      const panel = $("#filters"); panel.hidden = !panel.hidden;
      $("#filterToggle").setAttribute("aria-expanded", String(!panel.hidden));
    });
    watchToolbarScroll();
    $("#exportFeedback").addEventListener("click", exportFeedback);
    $("#syncSetup").addEventListener("click", setupSync);
    $("#emptyReset").addEventListener("click", () => $("#resetFilters").click());
    $("#more").addEventListener("click", () => { refresh.limit += PAGE_SIZE; refresh(); });
    $("#resetFilters").addEventListener("click", () => {
      zoneQuery = ""; $("#zoneQ").value = "";
      const { tab, sort, view } = ui;
      Object.assign(ui, defaults, { tab, sort, view, tiers: [], regions: [], zoneNames: [], reviews: [], states: [...DEFAULT_STATES] });
      $("#q").value = "";
      for (const key of NUMBER_KEYS) $(`#${key}`).value = "";
      for (const key of SWITCH_KEYS) $(`#${key}`).checked = false;
      refresh();
    });
  }

  /* ---------- 상단 반짝이 ---------- */
  function sparkle() {
    const canvas = $("#sparkle");
    if (!canvas || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const ctx = canvas.getContext("2d");
    let width = 0, height = 0, dots = [];
    const resize = () => {
      const ratio = devicePixelRatio || 1;
      width = canvas.clientWidth; height = canvas.clientHeight;
      canvas.width = width * ratio; canvas.height = height * ratio; ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      dots = Array.from({ length: Math.min(90, Math.round(width / 12)) }, () => ({
        x: Math.random() * width, y: Math.random() * height, r: Math.random() * 1.8 + 0.4,
        vx: (Math.random() - 0.5) * 0.25, vy: -Math.random() * 0.35 - 0.05, phase: Math.random() * Math.PI * 2,
      }));
    };
    resize(); addEventListener("resize", resize);
    const tick = (time) => {
      ctx.clearRect(0, 0, width, height);
      for (const d of dots) {
        d.x += d.vx; d.y += d.vy;
        if (d.y < -4) { d.y = height + 4; d.x = Math.random() * width; }
        if (d.x < -4) d.x = width + 4; if (d.x > width + 4) d.x = -4;
        const twinkle = 0.45 + 0.55 * Math.sin(time / 600 + d.phase);
        ctx.beginPath(); ctx.arc(d.x, d.y, d.r, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(255,255,255,${0.25 + twinkle * 0.6})`;
        ctx.shadowColor = "rgba(180,200,255,.9)"; ctx.shadowBlur = 6 * twinkle;
        ctx.fill();
      }
      if (!document.hidden) requestAnimationFrame(tick); else setTimeout(() => requestAnimationFrame(tick), 500);
    };
    requestAnimationFrame(tick);
  }

  /* ---------- 시작 ---------- */
  function renderStats() {
    const newVilla = data.villa.filter((i) => i.isNew || i.change).length;
    const newAuction = data.auction.filter((i) => i.isNew || i.change).length;
    const soon = data.auction.filter((i) => { const d = dday(i.saleDate); return d !== null && d >= 0 && d <= 14; }).length;
    const inside = data.villa.filter((i) => i.zone === "안").length;
    const favGone = data.gone.filter((i) => fav[i.id]).length;
    const stat = (value, label, alert = false) => el("div", { class: `stat${alert ? " alert" : ""}` }, el("b", { text: value }), el("span", { text: label }));
    $("#stats").replaceChildren(...[stat(newVilla, "매매 신규·변동"), stat(newAuction, "경매 신규·변동"), stat(inside, "매매 구역 안"),
      stat(soon, "경매 2주 이내"), favGone ? stat(favGone, "관심 중 내려감", true) : null].filter(Boolean));
    $("#updated").textContent = data.mode === "sample"
      ? `1차 런칭 전 샘플 미리보기 — 매매 ${data.villa.length} · 경매 ${data.auction.length}건만 · 갱신 ${data.updated}`
      : `갱신 ${data.updated} · 1차 자동 판정`;
  }
  async function start() {
    bindInputs(); sparkle();
    window.WDVault?.watchLogin(sync); // 다른 탭(추천 게시판)에서 로그인하면 이 탭도 새로 불러온다
    try {
      const response = await fetch(`data.json?ts=${Date.now()}`, { cache: "no-store" });
      data = await response.json();
      data.villa = data.villa || []; data.auction = data.auction || []; data.gone = data.gone || [];
      await unlockAddresses();
    } catch (error) {
      $("#updated").textContent = "데이터를 못 불러왔어 — 잠시 뒤 새로고침해 봐";
      return;
    }
    renderStats();
    refresh();
    importFromHash();
    $("#syncState").textContent = !FEEDBACK_URL ? "" : syncReady() ? `로그인됨 · ${sync.who}` : "로그인 전";
    if (syncReady()) { flushSync(); loadOthers(); }
  }
  start();
})();

/* 재개발 빌라 후보 보드 — data.json 을 읽어 검색·필터·정렬·관심·메모·숨김을 한다.
   관심·메모·숨김·필터는 이 브라우저(localStorage)에만 저장된다. 외부 자료 글자는 모두 textContent 로 넣는다. */
(() => {
  "use strict";

  const STORE = { fav: "wd.fav.v1", hidden: "wd.hidden.v1", notes: "wd.notes.v1", ui: "wd.ui.v1" };
  const ZONE_ORDER = ["안", "경계", "초기구역 같은 동", "재개발닷컴 확인", "밖"];
  const VERDICT_ORDER = ["통과", "권리확인", "보류"];
  const DAY_MS = 86400000;
  const PAGE_SIZE = 60; // 한 번에 그리는 개수 — 수천 건을 한꺼번에 그리면 휴대폰이 느려진다

  const $ = (sel) => document.querySelector(sel);
  const load = (key, fallback) => { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } };
  const save = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* 저장 공간 없음 — 무시 */ } };

  const fav = load(STORE.fav, {});
  const hidden = load(STORE.hidden, {});
  const notes = load(STORE.notes, {});
  const defaults = { tab: "villa", q: "", regions: [], zones: [], verdicts: [], priceMin: "", priceMax: "", areaMin: "",
    ddayMax: "", onlyNew: false, hideFirst: false, onlyEarly: false, showHidden: false, sort: "smart", view: "card" };
  const ui = Object.assign({}, defaults, load(STORE.ui, {}));
  let data = { villa: [], auction: [], today: "", updated: "" };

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
  function dday(dateText) {
    if (!dateText || !data.today) return null;
    return Math.round((new Date(dateText) - new Date(data.today)) / DAY_MS);
  }
  function toast(message) {
    const node = $("#toast");
    node.textContent = message; node.hidden = false;
    clearTimeout(toast.timer); toast.timer = setTimeout(() => { node.hidden = true; }, 2200);
  }
  function persistUi() { save(STORE.ui, ui); }

  /* ---------- 필터 ---------- */
  function allItems() { return [...data.villa, ...data.auction]; }
  function baseItems() {
    if (ui.tab === "fav") return allItems().filter((item) => fav[item.id]);
    return data[ui.tab] || [];
  }
  function matches(item) {
    if (!ui.showHidden && hidden[item.id] && ui.tab !== "fav") return false;
    const q = ui.q.trim().toLowerCase();
    if (q) {
      const hay = [item.region, item.dong, item.title, item.zoneName, item.early, item.caseNo, item.court, item.feature,
        (item.tags || []).join(" "), (item.specialTags || []).join(" "), notes[item.id]].join(" ").toLowerCase();
      if (!q.split(/\s+/).every((word) => hay.includes(word))) return false;
    }
    if (ui.regions.length && !ui.regions.includes(item.region)) return false;
    if (ui.zones.length && item.kind === "villa" && !ui.zones.includes(item.zone)) return false;
    if (ui.verdicts.length && !ui.verdicts.includes(item.verdict)) return false;
    const price = item.priceManwon;
    if (ui.priceMin !== "" && (price === null || price < Number(ui.priceMin) * 10000)) return false;
    if (ui.priceMax !== "" && (price === null || price > Number(ui.priceMax) * 10000)) return false;
    if (ui.areaMin !== "" && (item.areaSqm === null || item.areaSqm < Number(ui.areaMin))) return false;
    if (ui.ddayMax !== "" && item.kind === "auction") {
      const left = dday(item.saleDate);
      if (left === null || left > Number(ui.ddayMax)) return false;
    }
    if (ui.onlyNew && !item.isNew && !item.change) return false;
    if (ui.hideFirst && (item.floorMark === "1층" || item.floorNo === 1)) return false;
    if (ui.onlyEarly && (item.kind === "villa" ? item.stageClass !== "초기" : !item.early)) return false;
    return true;
  }
  const STAGE_RANK = { "초기": 0, "": 1, "중기": 2, "후기": 3 };
  function smartRank(item) {
    const fresh = item.isNew || item.change ? 0 : 1;
    const stage = STAGE_RANK[item.stageClass || ""] ?? 1;
    if (item.kind === "villa") {
      const zone = ZONE_ORDER.indexOf(item.zone), verdict = VERDICT_ORDER.indexOf(item.verdict);
      return [fresh, stage, zone < 0 ? 9 : zone, verdict < 0 ? 9 : verdict];
    }
    const verdict = VERDICT_ORDER.indexOf(item.verdict);
    return [fresh, item.early ? 0 : 1, 2, verdict < 0 ? 9 : verdict];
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
    for (const item of items) { const value = item[key]; if (value) counts.set(value, (counts.get(value) || 0) + 1); }
    return counts;
  }
  function toggleIn(list, value) { const i = list.indexOf(value); if (i >= 0) list.splice(i, 1); else list.push(value); }
  function renderChips() {
    const items = baseItems();
    const regions = [...countBy(items, "region")].sort((a, b) => a[0].localeCompare(b[0], "ko"));
    buildChips($("#regionChips"), regions, ui.regions, (v) => { toggleIn(ui.regions, v); refresh(); });
    const zones = [...countBy(items.filter((i) => i.kind === "villa"), "zone")].sort((a, b) => ZONE_ORDER.indexOf(a[0]) - ZONE_ORDER.indexOf(b[0]));
    buildChips($("#zoneChips"), zones, ui.zones, (v) => { toggleIn(ui.zones, v); refresh(); });
    const verdicts = [...countBy(items, "verdict")].sort((a, b) => VERDICT_ORDER.indexOf(a[0]) - VERDICT_ORDER.indexOf(b[0]));
    buildChips($("#verdictChips"), verdicts, ui.verdicts, (v) => { toggleIn(ui.verdicts, v); refresh(); });
    const active = ui.regions.length + ui.zones.length + ui.verdicts.length +
      ["priceMin", "priceMax", "areaMin", "ddayMax"].filter((k) => ui[k] !== "").length +
      ["onlyNew", "hideFirst", "onlyEarly", "showHidden"].filter((k) => ui[k]).length;
    $("#filterBadge").hidden = active === 0;
    $("#filterBadge").textContent = active;
  }

  /* ---------- 카드 ---------- */
  function zoneBadge(item) {
    if (item.kind === "auction") return item.early ? el("span", { class: "badge warn", text: "초기 구역 같은 동" }) : null;
    const cls = { "안": "good", "경계": "warn", "초기구역 같은 동": "warn", "재개발닷컴 확인": "", "밖": "bad" }[item.zone] ?? "";
    return item.zone ? el("span", { class: `badge ${cls}`, text: `구역 ${item.zone}` }) : null;
  }
  function verdictBadge(item) {
    const cls = { "통과": "good", "권리확인": "warn", "보류": "" }[item.verdict] ?? "";
    return item.verdict ? el("span", { class: `badge ${cls}`, text: item.verdict }) : null;
  }
  function linkButtons(item) {
    const links = [];
    const add = (label, url) => { const safe = safeUrl(url); if (safe) links.push(el("a", { href: safe, target: "_blank", rel: "noopener", text: label })); };
    if (item.kind === "villa") {
      add("네이버 원문", item.link);
      if (item.lat && item.lng) {
        add("지도", `https://map.kakao.com/link/map/${encodeURIComponent(item.title || "매물")},${item.lat},${item.lng}`);
        add("로드뷰", `https://map.kakao.com/link/roadview/${item.lat},${item.lng}`);
      }
    } else {
      const query = (item.title || "").replace(/\(.*?\)/g, "").split(",")[0].trim();
      add("지도·로드뷰", `https://map.kakao.com/?q=${encodeURIComponent(query)}`);
      add("오늘의경매", "https://www.today77.com/main/main.php");
    }
    add("재개발닷컴", "https://jaegebal.com/");
    links.push(el("button", { type: "button", text: notes[item.id] ? "메모 수정" : "메모", onclick: () => openNote(item) }));
    links.push(el("button", { type: "button", text: hidden[item.id] ? "다시 보이기" : "숨기기", onclick: () => toggleHidden(item) }));
    return el("div", { class: "links" }, links);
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
      el("div", {}, el("span", { text: "전용 " }), item.areaSqm ? `${item.areaSqm}㎡ (${item.areaPyeong ?? "-"}평)` : "-"),
      el("div", {}, el("span", { text: "층 " }), item.floor || "-"),
      item.direction ? el("div", {}, el("span", { text: "방향 " }), item.direction) : null,
      item.type ? el("div", {}, el("span", { text: "유형 " }), item.type) : null,
      item.confirmed ? el("div", {}, el("span", { text: "확인 " }), item.confirmed) : null,
    );
    const zoneLine = item.zoneName || item.early ? el("div", { class: "zone" },
      item.zoneName ? el("div", {}, el("b", { text: "구역 " }), `${item.zoneName}${item.zoneStage ? ` · ${item.zoneStage}` : ""}${item.zoneType ? ` (${item.zoneType})` : ""}`) : null,
      item.early ? el("div", {}, el("b", { text: "같은 동 초기 구역 " }), item.early) : null,
    ) : null;
    return [
      el("div", { class: "card-top" }, item.isNew ? el("span", { class: "badge new", text: "NEW" }) : null,
        item.change ? el("span", { class: "badge change", text: item.change }) : null, zoneBadge(item),
        item.stageClass ? el("span", { class: `badge ${item.stageClass === "초기" ? "good" : item.stageClass === "후기" ? "bad" : "warn"}`, text: `${item.stageClass} 단계` }) : null,
        verdictBadge(item)),
      el("h3", { text: item.title || item.dong }),
      el("div", { class: "sub", text: item.region }),
      el("div", { class: "price" }, item.priceLabel || manwonLabel(item.priceManwon)),
      facts, zoneLine,
      item.buyWarning ? el("div", { class: "note warn-note", text: `⚠ ${item.buyWarning}` }) : null,
      item.feature ? el("div", { class: "reason", text: item.feature }) : null,
      item.reason ? el("div", { class: "reason", text: `확인할 것: ${item.reason}` }) : null,
    ];
  }
  function auctionCard(item) {
    const left = dday(item.saleDate);
    const ddayBadge = left === null ? null : el("span", { class: `badge ${left <= 14 ? "bad" : ""}`, text: left >= 0 ? `D-${left}` : "지남" });
    const facts = el("div", { class: "facts" },
      el("div", {}, el("span", { text: "매각기일 " }), item.saleDate || "-"),
      el("div", {}, el("span", { text: "법원 " }), item.court || "-"),
      el("div", {}, el("span", { text: "건물 " }), item.areaPyeong ? `${item.areaPyeong}평 (${item.areaSqm}㎡)` : "-"),
      item.landPyeong ? el("div", {}, el("span", { text: "토지 " }), `${item.landPyeong}평`) : null,
      el("div", {}, el("span", { text: "상태 " }), `${item.status || "-"}${item.failCount ? ` ${item.failCount}회` : ""}`),
    );
    return [
      el("div", { class: "card-top" }, item.isNew ? el("span", { class: "badge new", text: "NEW" }) : null,
        item.change ? el("span", { class: "badge change", text: item.change }) : null, ddayBadge, verdictBadge(item), zoneBadge(item)),
      el("h3", { text: `${item.caseNo}${item.itemNo ? ` [${item.itemNo}]` : ""}` }),
      el("div", { class: "sub", text: item.title }),
      el("div", { class: "price" }, manwonLabel(item.lowest / 10000), el("small", { text: `감정 ${manwonLabel(item.appraisal / 10000)} · ${item.ratio ?? "-"}%` })),
      facts,
      item.specialTags && item.specialTags.length ? el("div", { class: "zone" }, el("b", { text: "권리 표시 " }), item.specialTags.join(", ")) : null,
      item.early ? el("div", { class: "zone" }, el("b", { text: "같은 동 초기 구역 " }), item.early) : null,
      left !== null && left <= 14 && left >= 0 ? el("div", { class: "reason", text: "기일 2주 이내 — 조사 시간 부족 주의" }) : null,
      item.reason ? el("div", { class: "reason", text: item.reason }) : null,
    ];
  }
  function renderCard(item) {
    const card = el("article", { class: `card${fav[item.id] ? " is-fav" : ""}${hidden[item.id] ? " is-hidden" : ""}`, "data-id": item.id });
    card.append(starButton(item), ...(item.kind === "villa" ? villaCard(item) : auctionCard(item)).filter(Boolean));
    if (notes[item.id]) card.append(el("div", { class: "note", text: notes[item.id] }));
    card.append(linkButtons(item));
    return card;
  }

  /* ---------- 표 ---------- */
  function renderTable(items) {
    const head = ["★", "구분", "지역·동", "이름·주소", "가격", "전용㎡", "층", "구역·초기구역", "1차", "기일", "링크"];
    const rows = items.map((item) => {
      const link = safeUrl(item.link) || (item.kind === "auction" ? `https://map.kakao.com/?q=${encodeURIComponent((item.title || "").split(",")[0])}` : null);
      const price = item.kind === "villa" ? (item.priceLabel || manwonLabel(item.priceManwon)) : `${manwonLabel(item.lowest / 10000)} (${item.ratio ?? "-"}%)`;
      return el("tr", {},
        el("td", {}, starButton(item, true)),
        el("td", { text: `${item.kind === "villa" ? "매매" : "경매"}${item.isNew ? " · NEW" : ""}` }),
        el("td", { text: `${item.region.replace(/^(서울시|경기도)\s*/, "")} ${item.dong || ""}` }),
        el("td", { class: "wrap", text: item.kind === "villa" ? item.title : `${item.caseNo} ${item.title}` }),
        el("td", { text: price }),
        el("td", { text: item.areaSqm ?? "" }),
        el("td", { text: item.floor || (item.floorNo ?? "") }),
        el("td", { class: "wrap", text: [item.zone, item.zoneName, item.early].filter(Boolean).join(" · ") }),
        el("td", { text: item.verdict }),
        el("td", { text: item.saleDate ? `${item.saleDate} (D-${dday(item.saleDate)})` : "" }),
        el("td", {}, link ? el("a", { href: link, target: "_blank", rel: "noopener", text: "열기" }) : ""),
      );
    });
    return el("table", {}, el("thead", {}, el("tr", {}, head.map((h) => el("th", { text: h })))), el("tbody", {}, rows));
  }

  /* ---------- 그리기 ---------- */
  function refresh() {
    persistUi();
    renderChips();
    for (const button of document.querySelectorAll(".tab")) button.setAttribute("aria-selected", String(button.dataset.tab === ui.tab));
    for (const button of document.querySelectorAll("[data-view]")) button.setAttribute("aria-pressed", String(button.dataset.view === ui.view));
    $('[data-count="villa"]').textContent = data.villa.length;
    $('[data-count="auction"]').textContent = data.auction.length;
    $('[data-count="fav"]').textContent = allItems().filter((i) => fav[i.id]).length;
    $("#favBar").hidden = ui.tab !== "fav";

    const base = baseItems();
    const shown = sortItems(base.filter(matches));
    const hiddenCount = base.filter((i) => hidden[i.id]).length;
    $("#resultLine").textContent = `${shown.length}건 표시 / 전체 ${base.length}건${hiddenCount && !ui.showHidden ? ` · 숨긴 ${hiddenCount}건 제외` : ""}`;
    const list = $("#list");
    list.className = ui.view === "table" ? "cards as-table" : "cards";
    const signature = JSON.stringify([ui.tab, ui.q, ui.regions, ui.zones, ui.verdicts, ui.priceMin, ui.priceMax, ui.areaMin,
      ui.ddayMax, ui.onlyNew, ui.hideFirst, ui.onlyEarly, ui.showHidden, ui.sort, ui.view]);
    if (signature !== refresh.lastSignature) { refresh.limit = PAGE_SIZE; refresh.lastSignature = signature; }
    const visible = shown.slice(0, refresh.limit);
    if (ui.view === "table") list.replaceChildren(renderTable(visible));
    else list.replaceChildren(...visible.map(renderCard));
    const more = $("#more");
    more.hidden = shown.length <= visible.length;
    more.textContent = `더 보기 (${visible.length} / ${shown.length})`;
    $("#empty").hidden = shown.length > 0;
    if (!shown.length) {
      const why = [];
      if (ui.q.trim()) why.push(`검색어 '${ui.q.trim()}'`);
      if ($("#filterBadge").textContent !== "0" && !$("#filterBadge").hidden) why.push(`필터 ${$("#filterBadge").textContent}개`);
      $("#emptyText").textContent = base.length === 0
        ? (ui.tab === "fav" ? "아직 관심 등록한 게 없어. 카드 오른쪽 위 ☆ 를 눌러." : "아직 데이터가 없어.")
        : `${why.join(", ") || "조건"} 때문에 ${base.length}건이 다 가려졌어.`;
      $("#emptyReset").hidden = base.length === 0;
    }
  }

  /* ---------- 관심·숨김·메모 ---------- */
  function toggleFav(item, button) {
    if (fav[item.id]) delete fav[item.id]; else fav[item.id] = { at: new Date().toISOString().slice(0, 10), title: item.title };
    save(STORE.fav, fav);
    toast(fav[item.id] ? "관심 목록에 넣었어" : "관심에서 뺐어");
    refresh();
    const star = document.querySelector(`.card[data-id="${CSS.escape(item.id)}"] .star`);
    if (fav[item.id] && star && button) star.classList.add("pop");
  }
  function toggleHidden(item) {
    if (hidden[item.id]) delete hidden[item.id]; else hidden[item.id] = new Date().toISOString().slice(0, 10);
    save(STORE.hidden, hidden);
    toast(hidden[item.id] ? "숨겼어 — '숨긴 것도 보기'로 다시 볼 수 있어" : "다시 보이게 했어");
    refresh();
  }
  let noteTarget = null;
  function openNote(item) {
    noteTarget = item;
    $("#noteTitle").textContent = `메모 — ${item.kind === "villa" ? item.title : item.caseNo}`;
    $("#noteText").value = notes[item.id] || "";
    $("#noteDialog").showModal();
  }
  $("#noteDialog").addEventListener("close", () => {
    if ($("#noteDialog").returnValue !== "save" || !noteTarget) return;
    const text = $("#noteText").value.trim();
    if (text) notes[noteTarget.id] = text; else delete notes[noteTarget.id];
    save(STORE.notes, notes);
    toast("메모 저장했어");
    refresh();
  });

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
    const lines = allItems().filter((i) => fav[i.id]).map((i) => {
      const head = i.kind === "villa" ? `[매매] ${i.region} ${i.title} ${i.priceLabel || ""} 전용${i.areaSqm ?? "-"}㎡ ${i.floor || ""}` :
        `[경매] ${i.caseNo} ${i.title} 최저 ${manwonLabel(i.lowest / 10000)} 기일 ${i.saleDate}`;
      return `${head}${notes[i.id] ? `\n  메모: ${notes[i.id]}` : ""}${i.link ? `\n  ${i.link}` : ""}`;
    });
    const text = lines.join("\n\n") || "관심 목록이 비었어";
    try { await navigator.clipboard.writeText(text); toast("관심 목록을 글로 복사했어"); }
    catch { prompt("이 내용을 복사해", text); }
  });
  function importFromHash() {
    const match = location.hash.match(/fav=([^&]+)/);
    if (!match) return;
    const ids = decodeURIComponent(match[1]).split(",").filter(Boolean);
    const known = new Map(allItems().map((i) => [i.id, i]));
    const fresh = ids.filter((id) => !fav[id]);
    if (fresh.length && confirm(`공유받은 관심 ${ids.length}건 중 새로운 ${fresh.length}건을 내 관심 목록에 넣을까?`)) {
      for (const id of fresh) fav[id] = { at: new Date().toISOString().slice(0, 10), title: known.get(id)?.title || "", shared: true };
      save(STORE.fav, fav);
      ui.tab = "fav";
      toast(`관심 ${fresh.length}건 추가했어`);
    }
    history.replaceState(null, "", location.pathname);
  }

  /* ---------- 입력 연결 ---------- */
  function bindInputs() {
    for (const button of document.querySelectorAll(".tab")) button.addEventListener("click", () => { ui.tab = button.dataset.tab; ui.regions = []; refresh(); });
    for (const button of document.querySelectorAll("[data-view]")) button.addEventListener("click", () => { ui.view = button.dataset.view; refresh(); });
    let timer;
    $("#q").value = ui.q;
    $("#q").addEventListener("input", (e) => { clearTimeout(timer); timer = setTimeout(() => { ui.q = e.target.value; refresh(); }, 150); });
    $("#sort").value = ui.sort;
    $("#sort").addEventListener("change", (e) => { ui.sort = e.target.value; refresh(); });
    for (const key of ["priceMin", "priceMax", "areaMin", "ddayMax"]) {
      const input = $(`#${key}`); input.value = ui[key];
      input.addEventListener("input", () => { ui[key] = input.value; refresh(); });
    }
    for (const key of ["onlyNew", "hideFirst", "onlyEarly", "showHidden"]) {
      const input = $(`#${key}`); input.checked = ui[key];
      input.addEventListener("change", () => { ui[key] = input.checked; refresh(); });
    }
    $("#filterToggle").addEventListener("click", () => {
      const panel = $("#filters"); panel.hidden = !panel.hidden;
      $("#filterToggle").setAttribute("aria-expanded", String(!panel.hidden));
    });
    $("#emptyReset").addEventListener("click", () => $("#resetFilters").click());
    $("#more").addEventListener("click", () => { refresh.limit += PAGE_SIZE; refresh(); });
    $("#resetFilters").addEventListener("click", () => {
      Object.assign(ui, { q: "", regions: [], zones: [], verdicts: [], priceMin: "", priceMax: "", areaMin: "", ddayMax: "",
        onlyNew: false, hideFirst: false, onlyEarly: false, showHidden: false });
      $("#q").value = "";
      for (const key of ["priceMin", "priceMax", "areaMin", "ddayMax"]) $(`#${key}`).value = "";
      for (const key of ["onlyNew", "hideFirst", "onlyEarly", "showHidden"]) $(`#${key}`).checked = false;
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
    const stat = (value, label) => el("div", { class: "stat" }, el("b", { text: value }), el("span", { text: label }));
    $("#stats").replaceChildren(stat(newVilla, "매매 신규·변동"), stat(newAuction, "경매 신규·변동"), stat(inside, "매매 구역 안"), stat(soon, "경매 2주 이내"));
    $("#updated").textContent = `갱신 ${data.updated} · 1차 자동 판정`;
  }
  async function start() {
    bindInputs(); sparkle();
    try {
      const response = await fetch(`data.json?ts=${Date.now()}`, { cache: "no-store" });
      data = await response.json();
    } catch (error) {
      $("#updated").textContent = "데이터를 못 불러왔어 — 잠시 뒤 새로고침해 봐";
      return;
    }
    importFromHash();
    renderStats();
    refresh();
  }
  start();
})();

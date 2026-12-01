/**
 * 재개발 후보 보드 — 피드백(내 판단·이유·의견) 저장 웹 앱.
 *
 * 진입점
 * - doPost(e): 사이트가 보내는 JSON 을 받는다. 본문 = {"secret": "...", "action": "save" | "list", "who": "알파", "rows": [...]}
 *   - save: (보낸사람, 매물ID) 기준으로 있으면 고치고 없으면 붙인다.
 *   - list: 모든 행을 돌려준다(사이트가 다른 사람 판단을 같이 보여 주려고).
 * - doGet(): 상태 확인용. 데이터는 돌려주지 않는다.
 *
 * 비밀 문구: Script Properties 'FEEDBACK_SECRET' 이 먼저, 없으면 Secret.gs 의 FEEDBACK_SECRET_FALLBACK.
 *   Secret.gs 는 깃에 올리지 않는다(.gitignore). 이 스크립트 프로젝트는 알파 드라이브 안에만 있다.
 * 트리거: 없음(웹 앱 요청으로만 돈다).
 */

const SHEET_NAME = '피드백';
const HEADERS = ['받은시각', '보낸사람', '매물ID', '종류', '제목', '지역', '가격(만원)', '전용㎡', '층', '구역판정', '구역명',
  '단계구분', '같은동 초기구역', '자동판정', '내판단', '이유', '의견', '판단일', '아직 올라와 있음', '링크'];
const FIELD_BY_HEADER = {
  '매물ID': 'id', '종류': 'kind', '제목': 'title', '지역': 'region', '가격(만원)': 'price', '전용㎡': 'areaSqm', '층': 'floor',
  '구역판정': 'zone', '구역명': 'zoneName', '단계구분': 'stageClass', '같은동 초기구역': 'early', '자동판정': 'autoVerdict',
  '내판단': 'decision', '이유': 'reasons', '의견': 'note', '판단일': 'at', '아직 올라와 있음': 'stillListed', '링크': 'link',
};
const MAX_ROWS_PER_REQUEST = 500;
const MAX_TEXT = 2000;

/** 처음 한 번 편집기에서 실행: 시트 권한 승인 + 머리줄 만들기. */
function setup() {
  const sheet = getSheet();
  const root = mediaRoot();  // 드라이브 권한 승인 + 자료함 폴더 만들기
  console.log('준비 완료: ' + sheet.getName() + ' / 자료함 ' + root.getUrl());
}

function doGet() {
  return jsonOut({ ok: true, service: 'wedding-feedback', time: new Date().toISOString() });
}

function doPost(e) {
  const started = Date.now();
  let body;
  try {
    body = JSON.parse((e && e.postData && e.postData.contents) || '{}');
  } catch (error) {
    console.warn('본문 JSON 파싱 실패: ' + error);
    return jsonOut({ ok: false, error: 'bad_json' });
  }
  if (!checkSecret(body.secret)) {
    console.warn('비밀 문구 불일치 — 거부');
    return jsonOut({ ok: false, error: 'unauthorized' });
  }
  try {
    if (body.action === 'list') {
      const rows = listRows();
      console.log('list ' + rows.length + '행 (' + (Date.now() - started) + 'ms)');
      return jsonOut({ ok: true, rows: rows });
    }
    if (body.action === 'upload') {
      const saved = withRetry(function () { return saveMedia(body); });
      console.log('upload ' + body.id + ' ' + body.name + ' (' + (Date.now() - started) + 'ms)');
      return jsonOut({ ok: true, saved: saved });
    }
    if (body.action === 'deleteAll') {
      // 모든 매물 폴더에서 같은 이름 파일을 한 번에 휴지통으로(요청 한 번 — 2026-12-01 하나씩 지우니 너무 느렸다)
      const name = String(body.name || '');
      let trashed = 0;
      const folders = mediaRoot().getFolders();
      while (folders.hasNext()) {
        const files = folders.next().getFilesByName(name);
        while (files.hasNext()) { files.next().setTrashed(true); trashed++; }
      }
      console.log('deleteAll ' + name + ' ' + trashed);
      return jsonOut({ ok: true, trashed: trashed });
    }
    if (body.action === 'delete') {
      const folder = itemFolder(cleanText(body.id, 80), false);
      let trashed = 0;
      if (folder) {
        const files = folder.getFilesByName(String(body.name || ''));
        while (files.hasNext()) { files.next().setTrashed(true); trashed++; }
      }
      console.log('delete ' + body.id + ' ' + body.name + ' ' + trashed);
      return jsonOut({ ok: true, trashed: trashed });
    }
    if (body.action === 'media') {
      const files = listMedia(cleanText(body.id, 80));
      console.log('media ' + body.id + ' ' + files.length + '개 (' + (Date.now() - started) + 'ms)');
      return jsonOut({ ok: true, files: files });
    }
    if (body.action === 'save') {
      const who = cleanText(body.who, 20);
      if (!who) return jsonOut({ ok: false, error: 'no_who' });
      const rows = Array.isArray(body.rows) ? body.rows.slice(0, MAX_ROWS_PER_REQUEST) : [];
      const result = withRetry(function () { return saveRows(who, rows); });
      console.log('save ' + who + ' ' + JSON.stringify(result) + ' (' + (Date.now() - started) + 'ms)');
      return jsonOut({ ok: true, saved: result });
    }
    return jsonOut({ ok: false, error: 'unknown_action' });
  } catch (error) {
    console.error('처리 실패: ' + (error && error.stack || error));
    return jsonOut({ ok: false, error: 'server_error' });
  }
}

function checkSecret(given) {
  const props = PropertiesService.getScriptProperties();
  const expected = props.getProperty('FEEDBACK_SECRET') ||
    (typeof FEEDBACK_SECRET_FALLBACK === 'string' ? FEEDBACK_SECRET_FALLBACK : '');
  return Boolean(expected) && typeof given === 'string' && given === expected;
}

function getSheet() {
  const book = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = book.getSheetByName(SHEET_NAME);
  if (!sheet) {
    sheet = book.insertSheet(SHEET_NAME, 0);
  }
  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight('bold');
    sheet.setFrozenRows(1);
  }
  return sheet;
}

function saveRows(who, rows) {
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const sheet = getSheet();
    const lastRow = sheet.getLastRow();
    const existing = lastRow > 1 ? sheet.getRange(2, 1, lastRow - 1, HEADERS.length).getValues() : [];
    const indexByKey = {};
    existing.forEach(function (row, i) { indexByKey[row[1] + '|' + row[2]] = i; });
    const now = new Date();
    const appended = [];
    let updated = 0, removed = 0;
    rows.forEach(function (input) {
      const id = cleanText(input && input.id, 80);
      if (!id) return;
      const values = HEADERS.map(function (header) {
        if (header === '받은시각') return now;
        if (header === '보낸사람') return who;
        const value = input[FIELD_BY_HEADER[header]];
        if (Array.isArray(value)) return cleanText(value.join(', '), MAX_TEXT);
        if (typeof value === 'number' || typeof value === 'boolean') return value;
        return cleanText(value, MAX_TEXT);
      });
      const key = who + '|' + id;
      const empty = !values[HEADERS.indexOf('내판단')] && !values[HEADERS.indexOf('이유')] && !values[HEADERS.indexOf('의견')];
      if (key in indexByKey) {
        existing[indexByKey[key]] = values;
        if (empty) removed++; else updated++;
      } else if (!empty) {
        indexByKey[key] = existing.length + appended.length;
        appended.push(values);
      }
    });
    if (existing.length) sheet.getRange(2, 1, existing.length, HEADERS.length).setValues(existing);
    if (appended.length) sheet.getRange(lastRow + 1, 1, appended.length, HEADERS.length).setValues(appended);
    return { appended: appended.length, updated: updated, cleared: removed };
  } finally {
    lock.releaseLock();
  }
}

function listRows() {
  const sheet = getSheet();
  const lastRow = sheet.getLastRow();
  if (lastRow < 2) return [];
  return sheet.getRange(2, 1, lastRow - 1, HEADERS.length).getValues().map(function (row) {
    return {
      who: row[1], id: row[2], decision: row[HEADERS.indexOf('내판단')],
      reasons: String(row[HEADERS.indexOf('이유')] || '').split(', ').filter(String),
      note: row[HEADERS.indexOf('의견')], at: row[HEADERS.indexOf('판단일')],
    };
  }).filter(function (row) { return row.id && (row.decision || row.reasons.length || row.note); });
}

/* ---------- 비공개 자료함(드라이브) ----------
 * 매물별 폴더: '재개발 후보 보드 자료' / {매물ID} / 파일.
 * 사진(로드뷰·재개발닷컴 화면·경매 사진)과 비공개 글(임차인 실명 등 private.json)을 둔다.
 * 공개 사이트·깃에는 올리지 않는 자료라, 비밀 문구가 맞을 때만 쓰고 읽는다. */
const MEDIA_ROOT_NAME = '재개발 후보 보드 자료';
const MAX_MEDIA_BYTES = 25 * 1024 * 1024;  // 감정평가서 PDF 가 크다(수 MB~20MB)
const MAX_LIST_BYTES = 12 * 1024 * 1024;

function mediaRoot() {
  const props = PropertiesService.getScriptProperties();
  const id = props.getProperty('MEDIA_ROOT_ID');
  if (id) {
    try { return DriveApp.getFolderById(id); } catch (error) { console.warn('자료함 폴더를 못 찾음 — 새로 만든다'); }
  }
  const folder = DriveApp.createFolder(MEDIA_ROOT_NAME);
  props.setProperty('MEDIA_ROOT_ID', folder.getId());
  return folder;
}

function itemFolder(itemId, create) {
  const name = String(itemId).replace(/[\\/:*?"<>|]/g, '_');
  const root = mediaRoot();
  const found = root.getFoldersByName(name);
  if (found.hasNext()) return found.next();
  return create ? root.createFolder(name) : null;
}

function saveMedia(body) {
  const itemId = cleanText(body.id, 80);
  const name = String(body.name || '').replace(/[\\/:*?"<>|]/g, '_').slice(0, 120);
  if (!itemId || !name || typeof body.data !== 'string') throw new Error('id·name·data 필요');
  const bytes = Utilities.base64Decode(body.data);
  if (bytes.length > MAX_MEDIA_BYTES) throw new Error('파일이 너무 큼: ' + bytes.length);
  const folder = itemFolder(itemId, true);
  const old = folder.getFilesByName(name);
  while (old.hasNext()) old.next().setTrashed(true);
  const blob = Utilities.newBlob(bytes, String(body.mime || 'application/octet-stream'), name);
  const file = folder.createFile(blob);
  if (body.note) file.setDescription(String(body.note).slice(0, 500));
  return { name: name, bytes: bytes.length };
}

function listMedia(itemId) {
  const folder = itemId ? itemFolder(itemId, false) : null;
  if (!folder) return [];
  const out = [];
  let total = 0;
  const files = folder.getFiles();
  while (files.hasNext()) {
    const file = files.next();
    const size = file.getSize();
    // PDF 는 내용을 보내지 않고 드라이브 주소만 준다(크고, 브라우저에서 바로 연다). 소유자 계정으로 로그인한 브라우저에서 열린다.
    if (file.getMimeType() === 'application/pdf') {
      out.push({ name: file.getName(), mime: 'application/pdf', note: file.getDescription() || '',
        updated: file.getLastUpdated().toISOString(), url: file.getUrl(), bytes: size });
      continue;
    }
    const blob = file.getBlob();
    if (total + size > MAX_LIST_BYTES) { out.push({ name: file.getName(), skipped: true }); continue; }
    total += size;
    out.push({ name: file.getName(), mime: blob.getContentType(), note: file.getDescription() || '',
      updated: file.getLastUpdated().toISOString(), data: Utilities.base64Encode(blob.getBytes()) });
  }
  out.sort(function (a, b) { return a.name < b.name ? -1 : 1; });
  return out;
}

function withRetry(fn) {
  let wait = 500;
  for (let attempt = 1; ; attempt++) {
    try {
      return fn();
    } catch (error) {
      if (attempt >= 4) throw error;
      console.warn('재시도 ' + attempt + ': ' + error);
      Utilities.sleep(wait);
      wait *= 2;
    }
  }
}

function cleanText(value, max) {
  if (value === null || value === undefined) return '';
  let text = String(value).trim();
  // 시트가 수식으로 읽지 않게 맨 앞 = + - @ 를 막는다.
  if (/^[=+\-@]/.test(text)) text = "'" + text;
  return text.slice(0, max);
}

function jsonOut(object) {
  return ContentService.createTextOutput(JSON.stringify(object)).setMimeType(ContentService.MimeType.JSON);
}

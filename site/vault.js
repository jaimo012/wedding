/* 잠긴 칸 풀기 — 사이트에 암호로 실린 매물 주소를 '시트 연결'한 브라우저(비밀 문구 저장)에서만 푼다.
   만드는 쪽: naver_land/site_vault.py (같은 방식: PBKDF2 → HMAC 키흐름 XOR, HMAC 검사값). */
(() => {
  "use strict";
  const enc = new TextEncoder();
  const b64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
  const concat = (...parts) => {
    const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let at = 0;
    for (const part of parts) { out.set(part, at); at += part.length; }
    return out;
  };
  // 키 만들기(PBKDF2, 15만 번)만 브라우저 암호 기능으로 한 번 한다. 칸마다 쓰는 HMAC 은 아래 SHA-256 을 직접 돌린다 —
  // 브라우저 기능을 칸·블록마다 부르면 1,585건에 100초 가까이 걸렸다(2026-12-02 실측).
  async function hmacKey(secret, salt, iterations) {
    const base = await crypto.subtle.importKey("raw", enc.encode(secret), "PBKDF2", false, ["deriveBits"]);
    const bits = new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations }, base, 256));
    const pad = (byte) => { const out = new Uint8Array(64); out.set(bits); return out.map((b) => b ^ byte); };
    return { inner: pad(0x36), outer: pad(0x5c) };
  }
  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
    0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
    0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
  /** SHA-256(표준 FIPS 180-4) — 짧은 입력을 아주 많이 해시할 때 쓴다. */
  function sha256(bytes) {
    const bitLen = bytes.length * 8;
    const total = ((bytes.length + 9 + 63) >> 6) << 6;
    const msg = new Uint8Array(total);
    msg.set(bytes);
    msg[bytes.length] = 0x80;
    const view = new DataView(msg.buffer);
    view.setUint32(total - 4, bitLen >>> 0);
    view.setUint32(total - 8, Math.floor(bitLen / 0x100000000));
    const h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
    const w = new Uint32Array(64);
    const rotr = (x, n) => (x >>> n) | (x << (32 - n));
    for (let off = 0; off < total; off += 64) {
      for (let i = 0; i < 16; i++) w[i] = view.getUint32(off + i * 4);
      for (let i = 16; i < 64; i++) {
        const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
        const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
      }
      let [a, b, c, d, e, f, g, hh] = h;
      for (let i = 0; i < 64; i++) {
        const t1 = (hh + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i]) >>> 0;
        const t2 = ((rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
        hh = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
      }
      h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    const out = new Uint8Array(32);
    const outView = new DataView(out.buffer);
    for (let i = 0; i < 8; i++) outView.setUint32(i * 4, h[i]);
    return out;
  }
  const mac = (key, data) => sha256(concat(key.outer, sha256(concat(key.inner, data))));
  async function openOne(token, key) {
    const raw = b64(token);
    const nonce = raw.slice(0, 16), cipher = raw.slice(16, raw.length - 16), tag = raw.slice(raw.length - 16);
    const expected = mac(key, concat(enc.encode("tag"), nonce, cipher)).slice(0, 16);
    if (expected.some((byte, i) => byte !== tag[i])) throw new Error("비밀 문구 불일치");
    const plain = new Uint8Array(cipher.length);
    const ks = enc.encode("ks");
    for (let block = 0; block * 32 < cipher.length; block++) {
      const counter = new Uint8Array([(block >>> 24) & 255, (block >>> 16) & 255, (block >>> 8) & 255, block & 255]);
      const stream = mac(key, concat(ks, nonce, counter));
      for (let i = 0; i < 32 && block * 32 + i < cipher.length; i++) plain[block * 32 + i] = cipher[block * 32 + i] ^ stream[i];
    }
    return new TextDecoder().decode(plain);
  }
  const keyCache = new Map(); // salt → 키(같은 사이트 버전이면 키를 한 번만 만든다)
  async function keyFor(meta, secret) {
    const cacheKey = `${meta.salt}|${meta.iter}|${secret}`; // 문구가 다르면 다른 키(같은 salt 라도) — 메모리에만 둔다
    if (!keyCache.has(cacheKey)) keyCache.set(cacheKey, hmacKey(secret, b64(meta.salt), meta.iter));
    return keyCache.get(cacheKey);
  }
  /** 잠긴 칸 하나 풀기(상세를 열 때). 실패하면 null. */
  async function openToken(meta, secret, token) {
    if (!meta || !secret || !token || !crypto?.subtle) return null;
    try { return await openOne(token, await keyFor(meta, secret)); } catch { return null; }
  }
  /** vault = {salt, iter, items:{id: token}} → {id: 주소}. 비밀 문구가 없거나 틀리면 빈 사전. */
  async function openVault(vault, secret) {
    if (!vault || !secret || !crypto?.subtle) return {};
    try {
      const key = await keyFor(vault, secret);
      const out = {};
      for (const [id, token] of Object.entries(vault.items || {})) out[id] = await openOne(token, key);
      return out;
    } catch {
      return {};
    }
  }
  /** 클립보드 복사(https·localhost). 안 되면 false. */
  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.append(area);
      area.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch { ok = false; }
      area.remove();
      return ok;
    }
  }
  if (typeof window !== "undefined") window.WDVault = { openVault, openToken, copyText };
  if (typeof module !== "undefined") module.exports = { openVault, openToken };
})();

import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const src = fs.readFileSync(new URL("../static/app.js", import.meta.url), "utf8");
const start = src.indexOf("// --- EXIF DateTimeOriginal & GPSInfo Parser (JPEG) ---");
const end = src.indexOf("// --- Geolocation helper");
assert.ok(start > 0 && end > start, "Could not locate EXIF parser block in static/app.js");

const block = src.slice(start, end) + "\nmodule.exports = { extractExifMeta };";
const mod = { exports: {} };
vm.runInThisContext(`(function(module, exports) {\n${block}\n})`)(mod, mod.exports);
const { extractExifMeta } = mod.exports;

function buildTestJpeg({
  little = true,
  dateStr = "2026:12:30 19:15:42",
  latRef = "N",
  latDms = [[59, 1], [19, 1], [462, 10]],
  lonRef = "E",
  lonDms = [[18, 1], [4, 1], [70, 10]],
  includeGps = true,
  prependXmp = false,
} = {}) {
  const buf = new ArrayBuffer(2048);
  const view = new DataView(buf);
  let pos = 0;
  const writeU16 = (v, le = false) => { view.setUint16(pos, v, le); pos += 2; };
  const writeU32 = (v, le = false) => { view.setUint32(pos, v, le); pos += 4; };
  const writeStr = (s) => { for (let i = 0; i < s.length; i++) view.setUint8(pos++, s.charCodeAt(i)); };

  writeU16(0xffd8, false);

  if (prependXmp) {
    const xmpPayload = "http://ns.adobe.com/xap/1.0/\0<x:xmpmeta/>";
    writeU16(0xffe1, false);
    writeU16(xmpPayload.length + 2, false);
    writeStr(xmpPayload);
  }

  writeU16(0xffe1, false);
  const lenPos = pos;
  writeU16(0, false);
  writeStr("Exif\0\0");
  const tiffStart = pos;

  writeU16(little ? 0x4949 : 0x4d4d, false);
  writeU16(42, little);
  writeU32(8, little);

  const ifd0Count = includeGps ? 2 : 1;
  writeU16(ifd0Count, little);
  const ifd0Size = 2 + ifd0Count * 12 + 4;
  const exifIfdRel = 8 + ifd0Size;
  const exifIfdSize = 2 + 1 * 12 + 4;
  const dtStrRel = exifIfdRel + exifIfdSize;
  const dtBytes = dateStr + "\0";
  const gpsIfdRel = dtStrRel + 24;
  const gpsIfdSize = 2 + 4 * 12 + 4;
  const latDataRel = gpsIfdRel + gpsIfdSize;
  const lonDataRel = latDataRel + 24;

  writeU16(0x8769, little); writeU16(4, little); writeU32(1, little); writeU32(exifIfdRel, little);
  if (includeGps) {
    writeU16(0x8825, little); writeU16(4, little); writeU32(1, little); writeU32(gpsIfdRel, little);
  }
  writeU32(0, little);

  assert.equal(pos - tiffStart, exifIfdRel);
  writeU16(1, little);
  writeU16(0x9003, little); writeU16(2, little); writeU32(dtBytes.length, little); writeU32(dtStrRel, little);
  writeU32(0, little);

  assert.equal(pos - tiffStart, dtStrRel);
  writeStr(dtBytes);
  while (pos - tiffStart < gpsIfdRel) view.setUint8(pos++, 0);

  if (includeGps) {
    assert.equal(pos - tiffStart, gpsIfdRel);
    writeU16(4, little);
    writeU16(0x0001, little); writeU16(2, little); writeU32(2, little);
    view.setUint8(pos, latRef.charCodeAt(0)); view.setUint8(pos + 1, 0); view.setUint8(pos + 2, 0); view.setUint8(pos + 3, 0); pos += 4;
    writeU16(0x0002, little); writeU16(5, little); writeU32(3, little); writeU32(latDataRel, little);
    writeU16(0x0003, little); writeU16(2, little); writeU32(2, little);
    view.setUint8(pos, lonRef.charCodeAt(0)); view.setUint8(pos + 1, 0); view.setUint8(pos + 2, 0); view.setUint8(pos + 3, 0); pos += 4;
    writeU16(0x0004, little); writeU16(5, little); writeU32(3, little); writeU32(lonDataRel, little);
    writeU32(0, little);

    assert.equal(pos - tiffStart, latDataRel);
    for (const [n, d] of latDms) { writeU32(n, little); writeU32(d, little); }
    assert.equal(pos - tiffStart, lonDataRel);
    for (const [n, d] of lonDms) { writeU32(n, little); writeU32(d, little); }
  }

  const segLen = pos - lenPos;
  view.setUint16(lenPos, segLen, false);
  writeU16(0xffd9, false);
  return buf.slice(0, pos);
}

// 1. Stockholm (Little Endian, N/E)
const s1 = extractExifMeta(buildTestJpeg({ little: true }));
assert.ok(s1.date instanceof Date && s1.date.getFullYear() === 2026 && s1.date.getHours() === 19);
assert.ok(Math.abs(s1.lat - 59.3295) < 0.0001);
assert.ok(Math.abs(s1.lon - 18.068611) < 0.0001);

// 2. Buenos Aires (Big Endian, S/W, prepended XMP APP1 segment)
const s2 = extractExifMeta(buildTestJpeg({
  little: false,
  prependXmp: true,
  latRef: "S",
  latDms: [[34, 1], [36, 1], [133, 10]],
  lonRef: "W",
  lonDms: [[58, 1], [22, 1], [538, 10]],
}));
assert.ok(Math.abs(s2.lat - (-34.603694)) < 0.0001);
assert.ok(Math.abs(s2.lon - (-58.381611)) < 0.0001);

// 3. Date only, no GPSInfo
const s3 = extractExifMeta(buildTestJpeg({ includeGps: false }));
assert.ok(s3.date instanceof Date && s3.lat === null && s3.lon === null);

// 4. Null Island (0, 0) ignored
const s4 = extractExifMeta(buildTestJpeg({ latDms: [[0, 1], [0, 1], [0, 1]], lonDms: [[0, 1], [0, 1], [0, 1]] }));
assert.equal(s4.lat, null);
assert.equal(s4.lon, null);

// 5. Non-JPEG (PNG)
const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 0]).buffer;
const s5 = extractExifMeta(png);
assert.deepEqual(s5, { date: null, lat: null, lon: null });

// 6. Truncated JPEG never throws
const trunc = buildTestJpeg({ little: true }).slice(0, 40);
const s6 = extractExifMeta(trunc);
assert.equal(s6.lat, null);
assert.equal(s6.lon, null);

console.log("All 6 EXIF GPS parser tests passed.");

// 7. Verify static/i18n.js EN/SV dictionary key parity and every data-i18n key in index.html
const i18nSrc = fs.readFileSync(new URL("../static/i18n.js", import.meta.url), "utf8");
const fakeWindow = {};
vm.runInThisContext(`(function(window, document, localStorage) {\n${i18nSrc}\n})`)(
  fakeWindow,
  { documentElement: {}, querySelectorAll: () => [], getElementById: () => null },
  { getItem: () => null, setItem: () => {} }
);
const { DICT } = fakeWindow.EfterklokI18n;
const enKeys = Object.keys(DICT.en).sort();
const svKeys = Object.keys(DICT.sv).sort();
assert.deepEqual(enKeys, svKeys, "EN and SV i18n dictionaries must have identical keys");

const html = fs.readFileSync(new URL("../static/index.html", import.meta.url), "utf8");
const htmlKeys = [...html.matchAll(/data-i18n(?:-[a-z]+)?="([^"]+)"/g)].map((m) => m[1]);
for (const key of htmlKeys) {
  assert.ok(DICT.en[key] != null, `Missing EN key referenced in index.html: ${key}`);
  assert.ok(DICT.sv[key] != null, `Missing SV key referenced in index.html: ${key}`);
}
const jsKeys = [...src.matchAll(/\bt\(\s*"([^"]+)"/g)].map((m) => m[1]);
for (const key of jsKeys) {
  assert.ok(DICT.en[key] != null, `Missing EN key referenced in app.js: ${key}`);
  assert.ok(DICT.sv[key] != null, `Missing SV key referenced in app.js: ${key}`);
}
console.log(`i18n parity verified (${enKeys.length} keys, ${htmlKeys.length} HTML bindings, ${jsKeys.length} JS calls).`);

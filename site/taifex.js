/* 期交所「期貨每筆成交資料」每日檔（Daily_YYYY_MM_DD.csv，Big5）→ 回測用的日盤報價。
   微台（MTX）近月、非價差、日盤 08:45–13:45，每 20 秒取最後一筆成交價，並附上到那一刻為止的日內高低（等於交易所的今日高低）。 */
(function (root) {
  "use strict";
  var STEP = 20;

  function parseText(text) {
    var rows = [], months = {}, pos = 0, len = text.length, first = true;
    while (pos < len) {
      var nl = text.indexOf("\n", pos); if (nl < 0) nl = len;
      var line = text.slice(pos, nl); pos = nl + 1;
      if (first) { first = false; continue; }
      if (line.indexOf("MTX") < 0) continue;
      var a = line.split(",");
      if (a.length < 7 || a[1].trim() !== "MTX") continue;
      var m = a[2].trim();
      if (!/^\d{6}$/.test(m)) continue;                       // 價差（含 /）、週選（含 W）不要
      var d = a[0].trim(), t = a[3].trim().padStart(6, "0"), price = parseFloat(a[4]);
      if (!(price > 0)) continue;
      var hms = +t;
      if (hms < 84000 || hms >= 150000) continue;             // 只留日盤（夜盤 15:00 後與凌晨不要）
      months[m] = 1;
      rows.push({ d: d, m: m, s: (+t.slice(0, 2)) * 3600 + (+t.slice(2, 4)) * 60 + (+t.slice(4, 6)), p: price });
    }
    var near = Object.keys(months).sort()[0];
    var by = {};
    rows.forEach(function (r) { if (r.m === near) (by[r.d] = by[r.d] || []).push(r); });
    return Object.keys(by).sort().map(function (d) {
      var rs = by[d]; rs.sort(function (x, y) { return x.s - y.s; });
      var t = [], p = [], h = [], l = [], hi = -Infinity, lo = Infinity, bucket = null, cur = null;
      rs.forEach(function (r) {
        hi = Math.max(hi, r.p); lo = Math.min(lo, r.p);
        var b = Math.floor(r.s / STEP);
        if (bucket !== null && b !== bucket) { t.push(cur.s); p.push(cur.p); h.push(cur.h); l.push(cur.l); }
        bucket = b; cur = { s: r.s, p: r.p, h: hi, l: lo };
      });
      if (cur) { t.push(cur.s); p.push(cur.p); h.push(cur.h); l.push(cur.l); }
      return { date: d.slice(0, 4) + "-" + d.slice(4, 6) + "-" + d.slice(6), t: t, p: p, h: h, l: l, closes: null, nearMonth: near };
    });
  }

  function decode(buf) { return new TextDecoder("big5").decode(buf); }

  var api = { parseText: parseText, decode: decode };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.Taifex = api;
})(typeof self !== "undefined" ? self : this);

/* 突破策略A 回測引擎：market_intel/trade/futures_day.py 的 step() 逐行移植（日盤、只做訊號的計畫帳）。
   另外加了兩個離線實驗開關（正式程式沒有）：加到 N 口後停損移到最後一次成交價、加到 N 口後從最有利價回檔就出（移動停利）。 */
(function (root) {
  "use strict";

  var DEF = {
    mult: 10,               // 每點元數（微台 10）
    fee_per_side: 20,       // 手續費：每口單邊
    tax_rate: 0.00002,      // 期交稅：十萬分之二，買賣各一次
    slip_pts: 0,            // 滑價：每口、每次成交（進場／加碼／出場各算一次）吃掉幾點；0＝不算（理想成交）
    stop_slip_pts: 0,       // 停損額外滑價：停損、虧損上限、提早出場這幾種「被動出場」每口再多吃幾點（快市場停損會滑得比進場多）；0＝不另外算
    capital: 1000000, daily_loss_pct: 3.0,
    unit_lots: 1, max_lots: 4,
    active_range_pct: 1.0,  // 振幅達此 % 才准加碼
    ext_add_pct: 0.04, ext_add_gap_sec: 15,
    bar_range_pct: 1.07, tick_jump_pct: 0.27,   // 斷頭日型提早出場
    stop_pct: 0.15,
    entry_start: "09:00", entry_until: "12:30",
    exit_times: ["13:10", "13:25"],
    max_entries: 2, min_open_range_pct: 0.3,
    session_start: "00:00",     // 一場的起點；夜盤 15:00 開、跨午夜，時間比較都以它為 0（跟 futures_day.py 的 _after 一樣）
    // 離線實驗（0＝關）
    lf_lots: 0, lf_buffer_pct: 0,     // 口數 ≥ lf_lots 時，停損至少移到最後一次成交價（再放寬 buffer %）
    trail_lots: 0, trail_pct: 0,      // 口數 ≥ trail_lots 時，從進場後最有利價回檔 trail_pct % 就全出
    be_lots: 0, be_off_pct: 0         // 口數 ≥ be_lots 時，停損至少移到平均成本（再加 off %）
  };

  function hm(s) { var p = String(s).split(":"); return (+p[0]) * 60 + (+p[1]); }
  function pyRound(x) {                  // 跟 Python round() 一樣：.5 取偶數
    var f = Math.floor(x), d = x - f;
    if (d < 0.5) return f; if (d > 0.5) return f + 1;
    return f % 2 === 0 ? f : f + 1;
  }
  function halfUp(x) { return Math.floor(x + 0.5); }
  function streak(c) {
    var n = 0;
    for (var i = c.length - 1; i >= 1; i--) {
      var a = c[i - 1], b = c[i], d = (b > a) - (b < a);
      if (d === 0 || (n && (d > 0) !== (n > 0))) break;
      n += d;
    }
    return n;
  }
  function hhmm(sec) { var h = Math.floor(sec / 3600) % 24, m = Math.floor(sec % 3600 / 60); return (h < 10 ? "0" : "") + h + ":" + (m < 10 ? "0" : "") + m; }

  /** day: {date:"YYYY-MM-DD", t:[秒], p:[價], h:[交易所今日高], l:[交易所今日低], closes:[前幾天日收，舊到新]} */
  function run(day, over) {
    var o = Object.assign({}, DEF, over || {});
    var unit = Math.max(1, o.unit_lots | 0);
    var dkey = day.date.replace(/-/g, "");
    var baseMin = hm(o.session_start);
    function rel(m) { return (((m - baseMin) % 1440) + 1440) % 1440; }      // 離一場起點幾分鐘（夜盤跨午夜也單調）
    var entryStart = rel(hm(o.entry_start)), entryUntil = rel(hm(o.entry_until));
    var exitHalf = rel(hm(o.exit_times[0])), exitFinal = rel(hm(o.exit_times[o.exit_times.length - 1]));
    var hasHalf = o.exit_times.length > 1;
    var cap = o.capital * o.daily_loss_pct / 100;
    var closes = day.closes || [];
    var blow = closes.length && Math.abs(streak(closes)) >= 3;

    var st = { n: 0, open: null, hi: null, lo: null, dir: null, lots: 0, avg: null, entries: 0, adds: 0,
      lastAddBar: null, entryBar: "", lastFill: null, lastFillT: null, halted: false, real: 0,
      done: {}, q: false, last: null, pkKey: null, peak: null };
    var keys = {}, fills = 0, ev = [], bars = [];

    function alert(key, kind, i, price, text) {
      if (keys[key]) return;
      keys[key] = 1;
      if (key.indexOf("enter") === 0 || key.indexOf("add:") === 0 || key.indexOf("ext:") === 0) fills++;
      ev.push({ i: i, sec: day.t[i], time: hhmm(day.t[i]), kind: kind, price: price, lots: st.lots, text: text });
    }
    function unreal(price) { return st.lots && st.avg !== null ? (price - st.avg) * (st.dir === "long" ? 1 : -1) * st.lots : 0; }
    function flat(i, price, key, kind, text) {
      var sign = st.dir === "long" ? 1 : -1, pts = (price - st.avg) * sign * st.lots, lots = st.lots;
      st.real += pts; st.lots = 0; st.avg = null;
      if (key.indexOf("stop") === 0 || key === "dailyloss" || key === "blowoff") st.stopLots = (st.stopLots || 0) + lots;
      alert(key, kind, i, price, text + "（" + lots + " 口，" + (pts >= 0 ? "+" : "") + Math.round(pts) + " 點）");
    }
    function stopPrice(price, sign) {       // 停損價：固定 stop_pct，再依實驗開關往有利方向收緊
      if (st.pkKey !== st.entries) { st.pkKey = st.entries; st.peak = price; }
      st.peak = sign > 0 ? Math.max(st.peak, price) : Math.min(st.peak, price);
      var stop = st.avg - sign * st.avg * o.stop_pct / 100;
      function tighten(t) { stop = sign > 0 ? Math.max(stop, t) : Math.min(stop, t); }
      if (o.be_lots && st.lots >= o.be_lots) tighten(st.avg + sign * st.avg * o.be_off_pct / 100);
      if (o.lf_lots && st.lots >= o.lf_lots && st.lastFill !== null) tighten(st.lastFill - sign * st.lastFill * o.lf_buffer_pct / 100);
      if (o.trail_pct && st.lots >= (o.trail_lots || 2)) tighten(st.peak - sign * st.peak * o.trail_pct / 100);
      return stop;
    }

    for (var i = 0; i < day.t.length; i++) {
      var sec = day.t[i], price = day.p[i], eh = day.h[i], el = day.l[i];
      var mins = rel(Math.floor(sec / 60)), hh = Math.floor(sec / 3600) % 24, mm = Math.floor(sec % 3600 / 60);
      var first = st.n === 0; st.n++;
      var prevHigh = st.hi, prevLow = st.lo, last = st.last;
      var bk = baseMin === 0 ? dkey + "-" + (hh < 10 ? "0" : "") + hh + ("0" + (Math.floor(mm / 5) * 5)).slice(-2)
                             : dkey + "-" + ("0000" + Math.floor(mins / 5) * 5).slice(-4);      // 夜盤：用離開盤的分鐘數當 5 分 K 的鍵，過午夜才不會倒退
      var lb = bars[bars.length - 1];
      if (lb && lb.key === bk) { lb.high = Math.max(lb.high, price); lb.low = Math.min(lb.low, price); lb.close = price; }
      else bars.push({ key: bk, open: price, high: price, low: price, close: price });
      st.last = price;
      if (first) st.open = price;
      var hi = Math.max(price, eh), lo = Math.min(price, el);
      st.hi = prevHigh === null ? hi : Math.max(prevHigh, hi);
      st.lo = prevLow === null ? lo : Math.min(prevLow, lo);
      if (first) { prevHigh = eh; prevLow = el; }
      var rng = st.open ? (st.hi - st.lo) / st.open * 100 : 0;
      if (!st.q && !st.halted && rng >= o.active_range_pct) {
        st.q = true; alert("qualified", "盤面", i, price, "盤面合格：振幅 " + rng.toFixed(2) + "% ≥ " + o.active_range_pct + "%");
      }
      if (st.halted) continue;
      var sign = st.dir === "long" ? 1 : -1;

      if (st.lots) {
        var stopPx = stopPrice(price, sign);
        var lossTwd = -(st.real + unreal(price)) * o.mult;
        if ((price - stopPx) * sign <= 0) {
          flat(i, price, "stop" + st.entries, "停損", "停損全出 " + Math.round(price) + "（停損價 " + stopPx.toFixed(1) + "）");
          continue;
        }
        if (lossTwd >= cap) {
          flat(i, price, "dailyloss", "停損", "當日虧損達上限 " + Math.round(cap) + " 元，全出、今天不再做");
          st.halted = true; continue;
        }
        if (blow && last !== null) {
          var jump = Math.abs(price - last) / last * 100, cur = bars[bars.length - 1];
          var brange = (cur.high - cur.low) / st.open * 100;
          if (jump >= o.tick_jump_pct || brange >= o.bar_range_pct) {
            flat(i, price, "blowoff", "出場", "日線連漲／連跌 3 天以上，行情亂跳，提早全出 " + Math.round(price));
            if (o.halt_after_blowoff !== false) st.halted = true;
            continue;
          }
        }
        if (mins >= exitFinal && !st.done.final) {
          st.done.final = 1; flat(i, price, "exit_final", "出場", "收盤前全出 " + Math.round(price)); continue;
        }
        if (hasHalf && mins >= exitHalf && !st.done.half && st.lots > unit) {
          st.done.half = 1;
          var n = Math.max(unit, Math.floor(Math.floor(st.lots / 2) / unit) * unit);
          st.real += (price - st.avg) * sign * n; st.lots -= n;
          alert("exit_half" + st.entries, "出場", i, price, "分批出場 " + n + " 口，剩 " + st.lots + " 口");
        }
        if (bars.length >= 2 && st.q && st.lots + unit <= o.max_lots && !st.done.half) {
          var b = bars[bars.length - 2];
          var pull = sign > 0 ? b.close < b.open : b.close > b.open;
          var above = sign > 0 ? b.low > st.avg : b.high < st.avg;
          if (pull && above && (price - st.avg) * sign > 0 && b.key !== st.lastAddBar && b.key > st.entryBar) {
            st.lastAddBar = b.key; st.adds++;
            st.avg = (st.avg * st.lots + price * unit) / (st.lots + unit); st.lots += unit;
            st.lastFill = price; st.lastFillT = sec;
            alert("add:" + b.key, "加碼", i, price, "拉回加碼 " + unit + " 口，累計 " + st.lots + " 口，均價 " + st.avg.toFixed(1));
            continue;
          }
        }
        var lf = st.lastFill;
        if (lf !== null && st.q && st.lots + unit <= o.max_lots && !st.done.half && (price - st.avg) * sign > 0 &&
            (price - lf) * sign >= lf * o.ext_add_pct / 100 &&
            (sign > 0 ? price >= st.hi : price <= st.lo) && (sec - st.lastFillT) >= o.ext_add_gap_sec) {
          st.avg = (st.avg * st.lots + price * unit) / (st.lots + unit); st.lots += unit; st.adds++;
          st.lastFill = price; st.lastFillT = sec;
          alert("ext:" + st.entries + ":" + st.lots, "加碼", i, price, "順勢加碼 " + unit + " 口，累計 " + st.lots + " 口，均價 " + st.avg.toFixed(1));
        }
        continue;
      }

      if (st.entries < o.max_entries && mins >= entryStart && !(mins >= entryUntil) && prevHigh !== null &&
          rng >= o.min_open_range_pct && !(mins >= exitFinal)) {
        var want = null;
        if (price > prevHigh && (st.dir === null || st.dir === "long")) want = "long";
        else if (price < prevLow && (st.dir === null || st.dir === "short")) want = "short";
        if (want) {
          st.dir = want; st.lots = unit; st.avg = price; st.adds = 0; st.entries++;
          st.entryBar = bk; st.lastFill = price; st.lastFillT = sec;
          alert("enter" + st.entries, "進場", i, price, (want === "long" ? "突破日內高點 " + Math.round(prevHigh) + " 做多 " : "跌破日內低點 " + Math.round(prevLow) + " 做空 ") + unit + " 口");
        }
      }
    }

    var lastP = st.last, pts = st.real + unreal(lastP);
    var gross = pyRound(pts * o.mult);
    var fee = Math.round(fills * unit * 2 * o.fee_per_side);
    var tax = fills * 2 * halfUp(st.open * o.mult * unit * o.tax_rate);
    var slipStop = Math.round((st.stopLots || 0) * (o.stop_slip_pts || 0) * o.mult);
    var slip = Math.round(fills * unit * 2 * (o.slip_pts || 0) * o.mult) + slipStop;
    var pos = null;                       // 目前持倉（給即時頁面顯示用，不影響回測數字）
    if (st.lots) { var sg = st.dir === "long" ? 1 : -1; pos = { dir: st.dir, lots: st.lots, avg: st.avg, stop: stopPrice(lastP, sg), unreal: unreal(lastP) }; }
    return { date: day.date, entries: st.entries, adds: st.adds, pts: pts, gross: gross, fee: fee, tax: tax, slip: slip, slipStop: slipStop,
      twd: gross - fee - tax - slip, lotsLeft: st.lots, events: ev, open: st.open, close: lastP, hi: st.hi, lo: st.lo,
      pos: pos, halted: st.halted, qualified: st.q, dir: st.dir };
  }

  function summarize(results) {
    var tw = results.map(function (r) { return r.twd; }), n = tw.length;
    var net = tw.reduce(function (a, b) { return a + b; }, 0), cum = 0, pk = 0, dd = 0, wins = 0, w = 0, l = 0;
    tw.forEach(function (x) { cum += x; pk = Math.max(pk, cum); dd = Math.min(dd, cum - pk); if (x > 0) { wins++; w += x; } else l += x; });
    var sorted = tw.slice().sort(function (a, b) { return b - a; });
    var h = Math.floor(n / 2);
    function sum(a) { return a.reduce(function (x, y) { return x + y; }, 0); }
    return { n: n, net: net, wins: wins, winRate: n ? wins / n : 0, dd: dd, pf: l ? w / -l : 0,
      avgWin: wins ? w / wins : 0, avgLoss: n - wins ? l / (n - wins) : 0,
      noBest1: n ? net - sorted[0] : 0, noBest2: n > 1 ? net - sorted[0] - sorted[1] : 0,
      firstHalf: sum(tw.slice(0, h)), secondHalf: sum(tw.slice(h)), fee: sum(results.map(function (r) { return r.fee; })), tax: sum(results.map(function (r) { return r.tax; })), slip: sum(results.map(function (r) { return r.slip || 0; })), slipStop: sum(results.map(function (r) { return r.slipStop || 0; })) };
  }

  var api = { DEF: DEF, run: run, summarize: summarize, hhmm: hhmm };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.Engine = api;
})(typeof self !== "undefined" ? self : this);

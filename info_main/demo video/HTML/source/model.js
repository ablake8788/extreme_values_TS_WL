/* model.js - Titanium Analytics TS & WL demo: fictional building data and the same cost rules as the app.
 * Everything is generated from a fixed seed, so the demo page and the video show the same numbers.
 * Illustrative data only: Harbor Point Tower and Northwind Properties are fictional.
 */
(function (root) {
  'use strict';

  // ------------------------------------------------------------------ random numbers (seeded)
  function rng(seed) {
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function normal(r) { let u = 0, v = 0; while (!u) u = r(); while (!v) v = r(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v); }
  function poisson(r, lam) { if (lam <= 0) return 0; if (lam > 30) return Math.max(0, Math.round(lam + Math.sqrt(lam) * normal(r))); let L = Math.exp(-lam), k = 0, p = 1; do { k++; p *= r(); } while (p > L); return k - 1; }

  // ------------------------------------------------------------------ the building
  const SITE = { customer: 'Northwind Properties', site: 'Harbor Point Tower', address: '100 Harbor Way (fictional)',
                 networkId: 'NW-HPT-01', start: '2025-01-01', days: 365 };
  const DAY = 86400000;
  const T0 = Date.UTC(2025, 0, 1);
  const FLOORS = Array.from({ length: 20 }, (_, i) => i + 3);          // floors 3..22
  const ROOMS = ['bath', 'kitchen', 'laundry'];

  // ------------------------------------------------------------------ cost rates (the app's defaults)
  const RATES = { incident_cost: 250, leak_flow_gpm: 0.5, water_price_per_kgal: 15, repeat_incidents: 3,
                  wl_avoided_share: 0.8, equipment_kw: 10, waste_share: 0.25, energy_price_kwh: 0.15, ts_avoided_share: 0.7 };
  const RULE_MIN_LENGTHS = [15, 60], RULE_WATER_CAP_MIN = 1440, RULE_ALT_ALERT_COST = 50;

  // ------------------------------------------------------------------ water leak data: sensors and alerts
  function wlData(seed = 20251) {
    const r = rng(seed);
    const sensors = [];
    for (const f of FLOORS) {
      for (let u = 1; u <= 6; u++) {
        const unit = `${f}${String(u).padStart(2, '0')}`;
        const rooms = u % 3 === 0 ? ROOMS : ROOMS.slice(0, 2);
        for (const room of rooms) sensors.push({ id: `${unit}-${room}`, group: `Floor ${f}`, floor: f, unit, room });
      }
    }
    for (const [id, room] of [['Roof-AHU-pan', 'mechanical'], ['Pump-room', 'mechanical'], ['Boiler-room', 'mechanical'],
                              ['Riser-A-B1', 'riser'], ['Riser-B-B1', 'riser'], ['Garage-sump', 'mechanical']]) {
      sensors.push({ id, group: 'Mechanical', floor: 0, unit: '', room });
    }
    // how often each sensor alerts: most rarely, a few are repeat leakers
    for (const s of sensors) {
      const x = r();
      s.rate = x < 0.55 ? 0 : x < 0.85 ? 0.6 + r() * 1.2 : x < 0.95 ? 3 + r() * 6 : 10 + r() * 30;   // alerts a year
      if (s.id === '1703-bath') s.rate = 64;
      if (s.id === '0905-laundry' || s.id === '905-laundry') s.rate = 30;
    }
    const alerts = [];                 // one row per sensor in an alert (as the app reads the export)
    let alertId = 0;
    const end = SITE.days * 1440;
    for (const s of sensors) {
      const n = poisson(r, s.rate);
      for (let k = 0; k < n; k++) {
        const start = Math.floor(r() * (end - 60));
        const wet = r() < 0.05;                                       // left wet for days
        let len = wet ? 1440 * (1 + r() * 8) : Math.exp(Math.log(28) + 1.35 * normal(r));
        len = Math.max(2, Math.min(len, end - start));
        const id = ++alertId;
        alerts.push({ alert: id, sensor: s.id, group: s.group, start, minutes: Math.round(len * 10) / 10 });
        if (s.group !== 'Mechanical' && r() < 0.07) {                // a group alert listing a neighbor as well
          const nb = sensors.filter(o => o.group === s.group && o.id !== s.id);
          const o = nb[Math.floor(r() * nb.length)];
          alerts.push({ alert: id, sensor: o.id, group: o.group, start, minutes: Math.round(len * 10) / 10 });
        }
      }
    }
    alerts.sort((a, b) => a.start - b.start);
    return { site: SITE, sensors, alerts };
  }

  // ------------------------------------------------------------------ water leak cost (the app's water_leak_costs)
  function wlCosts(d, rates = RATES) {
    const R = Object.assign({}, RATES, rates);
    const year = 365 / SITE.days;
    const wpm = R.leak_flow_gpm / 1000 * R.water_price_per_kgal;          // $ per leak minute
    const by = new Map(d.sensors.map(s => [s.id, { sensor: s.id, group: s.group, incidents: 0, minutes: 0, longest: 0 }]));
    const months = Array.from({ length: 12 }, (_, i) => ({ month: `2025-${String(i + 1).padStart(2, '0')}`, incidents: 0, minutes: 0 }));
    for (const a of d.alerts) {
      const b = by.get(a.sensor); b.incidents++; b.minutes += a.minutes; b.longest = Math.max(b.longest, a.minutes);
      const m = new Date(T0 + a.start * 60000).getUTCMonth(); months[m].incidents++; months[m].minutes += a.minutes;
    }
    const rows = [...by.values()].map(b => {
      const water = b.minutes * wpm, alertCost = b.incidents * R.incident_cost, total = water + alertCost;
      return Object.assign(b, { gallons: b.minutes * R.leak_flow_gpm, water, alertCost, total, perYear: total * year });
    });
    const sum = (k, xs = rows) => xs.reduce((t, x) => t + x[k], 0);
    const repeat = rows.filter(x => x.incidents >= R.repeat_incidents).sort((a, b) => b.perYear - a.perYear);
    const total = sum('total');
    const basis = { days: SITE.days, year, alerts: sum('incidents'), incident_cost: R.incident_cost, alert_cost: sum('alertCost'),
                    leak_minutes: sum('minutes'), gpm: R.leak_flow_gpm, gallons: sum('gallons'), price_kgal: R.water_price_per_kgal,
                    water_cost: sum('water'), total, per_year: total * year, repeat_sensors: repeat.length,
                    repeat_incidents: R.repeat_incidents, repeat_per_year: sum('perYear', repeat), avoided: R.wl_avoided_share };
    basis.savings_per_year = basis.repeat_per_year * R.wl_avoided_share;
    // counting rules - exact here, because the demo keeps the alert list
    const events = new Map();
    for (const a of d.alerts) { const e = events.get(a.alert); if (!e || a.minutes > e.minutes) events.set(a.alert, a); }
    const ev = [...events.values()];
    const capped = d.alerts.reduce((t, a) => t + Math.min(a.minutes, RULE_WATER_CAP_MIN), 0) * wpm;
    const rule = (key, label, alerts, price, water) => ({ key, label, alerts, alertCost: alerts * price, water,
                                                         perYear: (alerts * price + water) * year });
    const water = basis.water_cost, rate = R.incident_cost;
    const rules = [
      rule('now', `Now: each sensor in each alert, $${rate} per alert`, basis.alerts, rate, water),
      rule('once', 'Charged once per alert', ev.length, rate, water),
      rule('min15', 'Once per alert, only alerts of 15 minutes or more', ev.filter(e => e.minutes >= 15).length, rate, water),
      rule('min60', 'Once per alert, only alerts of 1 hour or more', ev.filter(e => e.minutes >= 60).length, rate, water),
      rule('cap', 'Water counted for at most 24 hours per alert', basis.alerts, rate, capped),
    ];
    if (rate > RULE_ALT_ALERT_COST) {
      rules.push(rule('alt', `$${RULE_ALT_ALERT_COST} per alert instead of $${rate}`, basis.alerts, RULE_ALT_ALERT_COST, water));
      rules.push(rule('all', `All together: once per alert, 15 minutes or more, water 24 hours, $${RULE_ALT_ALERT_COST} per alert`,
                      ev.filter(e => e.minutes >= 15).length, RULE_ALT_ALERT_COST, capped));
    }
    const recs = repeat.slice(0, 6).map((x, i) => ({ rank: i + 1, sensor: x.sensor, group: x.group, incidents: x.incidents,
      why: `${x.incidents} alerts, ${Math.round(x.minutes / 60)} leak hours`,
      action: x.longest > 1440 * 3 ? 'Repair and add an automatic shut-off valve'
        : x.minutes / x.incidents < 90 ? 'Check for condensation or a loose fitting (short repeat alerts)'
        : x.room === 'kitchen' || /kitchen/.test(x.sensor) ? 'Replace the dishwasher or sink supply line' : 'Inspect and repair the fixture',
      saving: x.perYear * R.wl_avoided_share }));
    months.forEach(m => { m.cost = m.incidents * rate + m.minutes * wpm; });
    return { rows, repeat, basis, rules, recs, months, events: ev.length, rates: R };
  }

  // ------------------------------------------------------------------ time series: AHU supply air and outside temperature
  const TS_SENSORS = [
    { id: 'AHU-1 supply air', setpoint: 55, unit: '°F' }, { id: 'AHU-2 supply air', setpoint: 55, unit: '°F' },
    { id: 'AHU-3 supply air', setpoint: 56, unit: '°F' }, { id: 'AHU-4 supply air', setpoint: 55, unit: '°F' },
    { id: 'CHW supply', setpoint: 44, unit: '°F' }, { id: 'CHW return', setpoint: 54, unit: '°F' },
  ];
  function outside(h) {                     // hour index -> outside temperature (°F), Boston-like
    const day = h / 24;
    return 51 - 22 * Math.cos(2 * Math.PI * (day - 18) / 365) + 8 * Math.sin(2 * Math.PI * ((h % 24) - 9) / 24);
  }
  function tsSeries(idx = 0, seed = 7300) {
    const s = TS_SENSORS[idx], r = rng(seed + idx * 101), n = SITE.days * 24;
    const v = new Float64Array(n), o = new Float64Array(n);
    let drift = 0;
    for (let h = 0; h < n; h++) {
      o[h] = outside(h) + 3 * normal(r) * 0.6;
      const load = (o[h] - 55) * 0.04;
      drift = drift * 0.97 + normal(r) * 0.12;
      v[h] = s.setpoint + load + drift + normal(r) * 0.35 + 0.4 * Math.sin(2 * Math.PI * (h % 24) / 24);
    }
    // events: spikes, a stuck damper (persistent), a setpoint shift
    const spikes = [900, 2400, 3301, 5150, 6020, 7710].map(h => h + idx * 37);
    for (const h of spikes) if (h < n) v[h] += (r() < 0.5 ? -1 : 1) * (5 + r() * 4);
    const stuck = 4100 + idx * 211;
    for (let h = stuck; h < stuck + 9 && h < n; h++) v[h] += 7.5 + r();
    if (idx === 1 || idx === 4) { const s0 = 230 * 24; for (let h = s0; h < n; h++) v[h] += 3.2; }
    return { sensor: s, values: v, outside: o };
  }
  // baseline = median of the previous 7 days, spread = MAD; extreme = |z| >= threshold;
  // persistent = extremes in a row for >= minRun hours; shift = 3-day mean away from the 28-day baseline for >= 3 days
  function tsAnalyze(series, p = {}) {
    const P = Object.assign({ threshold: 3.5, minRun: 3, shiftSigma: 2.5, adjustOutside: true }, p);
    const v = series.values, o = series.outside, n = v.length, W = 24 * 7;
    // weather adjustment: remove the linear part explained by outside temperature
    let x = v;
    if (P.adjustOutside) {
      let mo = 0, mv = 0; for (let i = 0; i < n; i++) { mo += o[i]; mv += v[i]; } mo /= n; mv /= n;
      let c = 0, vo = 0; for (let i = 0; i < n; i++) { c += (o[i] - mo) * (v[i] - mv); vo += (o[i] - mo) ** 2; }
      const b = c / vo; x = new Float64Array(n); for (let i = 0; i < n; i++) x[i] = v[i] - b * (o[i] - mo);
    }
    const base = new Float64Array(n), z = new Float64Array(n), state = new Array(n).fill('Normal');
    const med = a => { const s = Array.from(a).sort((p, q) => p - q); const m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
    let lastB = x[0], lastS = 0.5;
    for (let i = 0; i < n; i++) {
      if (i % 24 === 0 && i >= 48) {
        const w = x.subarray(Math.max(0, i - W), i);
        lastB = med(w); lastS = Math.max(0.2, 1.4826 * med(w.map(q => Math.abs(q - lastB))));
      }
      base[i] = lastB + (v[i] - x[i]); z[i] = (x[i] - lastB) / lastS;
      if (i >= 48 && Math.abs(z[i]) >= P.threshold) state[i] = 'Extreme';
    }
    for (let i = 0; i < n;) {
      if (state[i] !== 'Extreme') { i++; continue; }
      let j = i; while (j < n && state[j] === 'Extreme') j++;
      if (j - i >= P.minRun) for (let k = i; k < j; k++) state[k] = 'Persistent';
      i = j;
    }
    // confirmed shift: daily means
    const days = Math.floor(n / 24), dm = []; for (let d = 0; d < days; d++) dm.push(med(x.subarray(d * 24, d * 24 + 24)));
    const shifts = [];
    for (let d = 28; d < days - 7; d++) {
      const ref = dm.slice(d - 28, d), m = ref.reduce((a, b) => a + b, 0) / ref.length;
      const sd = Math.sqrt(ref.reduce((a, b) => a + (b - m) ** 2, 0) / ref.length) || 0.3;
      const wk = dm.slice(d, d + 7), now = wk.reduce((a, b) => a + b, 0) / 7;
      const held = wk.every(q => Math.sign(q - m) === Math.sign(now - m) && Math.abs(q - m) > 1.0);
      if (held && Math.abs(now - m) > P.shiftSigma * sd && Math.abs(now - m) > 1.5) {
        if (!shifts.length || d - shifts[shifts.length - 1].day > 60) shifts.push({ day: d, from: m, to: now });
      }
    }
    for (const sft of shifts) for (let h = sft.day * 24; h < Math.min(n, (sft.day + 14) * 24); h++) if (state[h] === 'Normal') state[h] = 'Confirmed shift';
    const count = k => state.filter(s => s === k).length;
    return { base, z, state, shifts, extreme: count('Extreme'), persistent: count('Persistent'), shift: count('Confirmed shift'),
             readings: n, params: P };
  }
  function tsCosts(results, rates = RATES) {
    const R = Object.assign({}, RATES, rates);
    const hours = results.reduce((t, a) => t + a.extreme + a.persistent + a.shift, 0);
    const kwh = hours * R.equipment_kw * R.waste_share, total = kwh * R.energy_price_kwh;
    return { abnormal_hours: hours, kwh, total, per_year: total * 365 / SITE.days, savings_per_year: total * R.ts_avoided_share * 365 / SITE.days,
             readings: results.reduce((t, a) => t + a.readings, 0), rates: R };
  }

  // ------------------------------------------------------------------ saved runs (history)
  function history(wl) {
    const runs = [
      { id: 118, kind: 'WL', when: '2025-04-02 09:14', by: 'a.blake', period: '2025-01-01 to 2025-03-31', scope: 'All floors' },
      { id: 121, kind: 'TS', when: '2025-04-02 09:40', by: 'a.blake', period: '2025-01-01 to 2025-03-31', scope: 'AHU-1..4, CHW' },
      { id: 133, kind: 'WL', when: '2025-07-03 08:55', by: 'm.ortiz', period: '2025-04-01 to 2025-06-30', scope: 'All floors' },
      { id: 134, kind: 'TS', when: '2025-07-03 09:20', by: 'm.ortiz', period: '2025-04-01 to 2025-06-30', scope: 'AHU-1..4, CHW' },
      { id: 152, kind: 'WL', when: '2025-10-01 10:02', by: 'a.blake', period: '2025-07-01 to 2025-09-30', scope: 'All floors' },
      { id: 153, kind: 'TS', when: '2025-10-01 10:31', by: 'a.blake', period: '2025-07-01 to 2025-09-30', scope: 'AHU-1..4, CHW' },
      { id: 171, kind: 'WL', when: '2026-01-05 08:47', by: 'm.ortiz', period: '2025-10-01 to 2025-12-31', scope: 'All floors' },
      { id: 172, kind: 'TS', when: '2026-01-05 09:12', by: 'm.ortiz', period: '2025-10-01 to 2025-12-31', scope: 'AHU-1..4, CHW' },
    ];
    for (const run of runs) {
      if (run.kind !== 'WL') continue;
      const q = Math.floor((runs.indexOf(run)) / 2);
      const ms = wl.months.slice(q * 3, q * 3 + 3);
      run.cost = ms.reduce((t, m) => t + m.cost, 0); run.alerts = ms.reduce((t, m) => t + m.incidents, 0);
    }
    return runs;
  }

  const api = { SITE, RATES, TS_SENSORS, FLOORS, rng, wlData, wlCosts, tsSeries, tsAnalyze, tsCosts, history, T0, DAY };
  root.TA = api;
  if (typeof module !== 'undefined') module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);

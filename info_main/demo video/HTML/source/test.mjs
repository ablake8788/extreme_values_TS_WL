// Checks of the demo's numbers: run with Node.js 20+ from the source folder:  node test.mjs
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const TA = require('./model.js');

const d = TA.wlData(), c = TA.wlCosts(d), b = c.basis;
const close = (x, y, eps = 0.01) => assert.ok(Math.abs(x - y) <= eps, `${x} != ${y}`);

// the same data every time (fixed seed)
assert.equal(JSON.stringify(TA.wlData().alerts.slice(0, 5)), JSON.stringify(d.alerts.slice(0, 5)));
// basis: alerts x rate + water = total; per year = total x 365 / days
close(b.alert_cost, b.alerts * TA.RATES.incident_cost);
close(b.water_cost, b.leak_minutes * 0.5 / 1000 * 15, 0.5);
close(b.per_year, (b.alert_cost + b.water_cost) * 365 / TA.SITE.days, 0.5);
close(b.savings_per_year, b.repeat_per_year * 0.8, 0.5);
// counting rules: "now" equals the totals; every other rule costs less
const now = c.rules.find(r => r.key === 'now');
close(now.perYear, b.per_year, 0.5);
for (const r of c.rules) if (r.key !== 'now') assert.ok(r.perYear < now.perYear, r.key);
assert.ok(c.events < b.alerts, 'group alerts are counted once');
// repeat leakers have 3 alerts or more and are sorted by cost
assert.ok(c.repeat.every(r => r.incidents >= 3));
assert.ok(c.repeat.every((r, i) => !i || c.repeat[i - 1].perYear >= r.perYear));
// time series: the injected setpoint shift is found on day 230 for AHU-2 and CHW supply only
const shifts = TA.TS_SENSORS.map((_, i) => TA.tsAnalyze(TA.tsSeries(i)).shifts.map(s => s.day));
assert.deepEqual(shifts, [[], [230], [], [], [230], []]);
// a higher threshold flags fewer extremes
const s1 = TA.tsSeries(1);
assert.ok(TA.tsAnalyze(s1, { threshold: 5 }).extreme <= TA.tsAnalyze(s1, { threshold: 3 }).extreme);
console.log('All checks passed:', b.alerts, 'sensor alerts,', c.events, 'alerts, $' + Math.round(b.per_year).toLocaleString('en-US'), 'a year');

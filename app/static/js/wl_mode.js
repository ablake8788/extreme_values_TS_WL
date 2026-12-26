/*
 * wl_mode.js - the Analysis page in water leak mode (/wl, shown inside the WL Analysis tab).
 *
 * Everything after the upload is the Analysis page as it is (columns, Site / Sensor group /
 * Sensor dropdowns, parameters, Run analysis, results, Generate report & chart, Word / Excel,
 * listings, email ...). Only the upload differs:
 *   - the file goes to /api/wl/upload with the chosen Time step (hour / day / week), which turns
 *     the leak incidents into one reading per sensor and time step (services/water_leak.py);
 *   - DateTime and Leak minutes are then chosen as the timestamp and value columns, and the
 *     upload status says what was found in the file.
 * Loaded before app.js.
 */
(function () {
  'use strict';
  if (window.TAL_wlMode) return;
  window.TAL_wlMode = true;
  let lastWl = null;

  // ---- the upload goes to /api/wl/upload with the time step
  const originalFetch = window.fetch.bind(window);
  window.fetch = async function (url, opts) {
    const u = typeof url === 'string' ? url : '';
    if (u === '/api/upload' && opts && opts.body instanceof FormData) {
      const step = document.getElementById('wlStep');
      opts.body.append('step', step ? step.value : 'day');
      const res = await originalFetch('/api/wl/upload', opts);
      try { lastWl = (await res.clone().json()).wl || null; } catch (e) { lastWl = null; }
      return res;
    }
    return originalFetch(url, opts);
  };

  const fmtN = (n) => Number(n || 0).toLocaleString();
  const day = (s) => String(s || '').slice(0, 10);

  function pick(id, value) {
    const sel = document.getElementById(id);
    if (!sel || !Array.from(sel.options).some((o) => o.value === value)) return;
    sel.value = value;
    sel.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function afterUpload(data, statusEl) {
    const wl = data && data.wl;
    if (!wl) return;
    pick('timestampColumn', wl.time_column);
    pick('valueColumn', wl.default_value);
    const el = statusEl || document.getElementById('uploadStatus');
    if (el) {
      el.innerHTML = '';
      el.appendChild(document.createTextNode(`Loaded "${data.filename}": ${fmtN(wl.incidents)} leak incidents on ${fmtN(wl.sensors)} sensors ` +
        `in ${fmtN(wl.sensor_groups)} sensor group(s), ${day(wl.first)} to ${day(wl.last)}` +
        (wl.open_incidents ? `, ${fmtN(wl.open_incidents)} still open at export` : '') +
        ` -> ${fmtN(wl.readings)} readings (one per sensor per ${wl.step}).` +
        (wl.step_asked ? ` One reading per ${wl.step_asked} would be too many for this file, so the time step was changed to ${wl.step}.` : '') +
        (wl.skipped_rows ? ` ${fmtN(wl.skipped_rows)} row(s) without a valid start time skipped.` : '')));
    }
  }

  function hook() {
    const orig = window.onDataLoaded;
    if (typeof orig !== 'function' || orig.__wl) return;
    const wrapped = function (data, statusEl) {
      if (data && !data.wl && lastWl) data.wl = lastWl;
      const r = orig.apply(this, arguments);
      afterUpload(data, statusEl);
      return r;
    };
    wrapped.__wl = true;
    window.onDataLoaded = wrapped;
  }

  // inside the WL Analysis tab: no page header / footer of its own; the frame is as tall as the
  // page and its dialogs stay in the part on screen (--wl-* set by water_leak.js)
  if (window.top !== window) document.documentElement.classList.add('wl-embedded');
  const st = document.createElement('style');
  st.textContent = `html.wl-embedded body > header, html.wl-embedded body > footer,
    html.wl-embedded body > button[aria-label="Build information"] { display: none !important; }
    html.wl-embedded body { background: transparent; }
    #wlStep { height: 38px; padding: 6px 10px; }
    html.wl-embedded, html.wl-embedded body { overflow: hidden !important; height: auto !important; min-height: 0 !important; }
    html.wl-embedded .busy-mask, html.wl-embedded .em-mask {
      top: var(--wl-top, 0px) !important; bottom: auto !important; height: var(--wl-h, 100vh) !important; }
    html.wl-embedded .busy-card { bottom: calc(var(--wl-bottom, 0px) + 58px) !important; }
    html.wl-embedded .em-toast { bottom: calc(var(--wl-bottom, 0px) + 18px) !important; }
    body[data-view=history] .ti-rail { display: none !important; }
    body[data-view=history] .ti-shell { display: block !important; }
    body[data-view=history] #historyPanel .hi-sid { max-width: 320px; font-family: inherit; font-size: inherit; }`;
  document.head.appendChild(st);

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hook); else hook();
})();

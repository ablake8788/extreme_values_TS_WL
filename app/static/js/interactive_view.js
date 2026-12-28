/*
 * interactive_view.js - an "Interactive view" button next to every Word report the app makes
 * (Generated report, AI report, Cost and savings, trends, due diligence, History, Analytics Summary,
 * Diagnostic modules ...), and "Email HTML".
 *
 *   Interactive view   GET  /api/ai-report/view/<token>        the report as one HTML page with its
 *                                                               interactive charts (opens in a new tab;
 *                                                               the page has "Save this page (.html)")
 *   Email HTML         POST /api/ai-report/view/<token>/file   the page kept as an .html report file,
 *                                                               then the app's Email dialog
 *
 * Works for every report list without changing them: the answers of the report routes are read as they
 * arrive ({"reports": [{token, filename}]}), and the button is added to the row that shows the file name.
 */
(function () {
  'use strict';
  if (window.__ivLoaded) return;
  window.__ivLoaded = true;
  const docs = new Map();             // Word file name -> token
  const add = (r) => { if (r && r.token && /\.docx$/i.test(r.filename || '')) docs.set(r.filename, r.token); };

  function scan(d) {
    if (!d || typeof d !== 'object') return;
    if (Array.isArray(d.reports)) d.reports.forEach(add);
    if (d.token && d.filename) add(d);
    ['history', 'files'].forEach((k) => { if (d[k] && Array.isArray(d[k].reports)) d[k].reports.forEach(add); });
  }

  const originalFetch = window.fetch.bind(window);
  window.fetch = function (url, opts) {
    const p = originalFetch(url, opts);
    const u = typeof url === 'string' ? url : (url && url.url) || '';
    if (/\/api\//.test(u) && !/\/api\/ai-report\/(file|view|open|print)/.test(u)) {
      p.then((res) => {
        const ct = res.headers.get('content-type') || '';
        if (res.ok && ct.includes('json')) res.clone().json().then((d) => { scan(d); schedule(); }).catch(() => {});
      }).catch(() => {});
    }
    return p;
  };

  function css() {
    if (document.getElementById('ivCss')) return;
    const s = document.createElement('style');
    s.id = 'ivCss';
    s.textContent = `.iv-btn { background:#eef4ff !important; color:#0b5cad !important; border:1px solid #bcd0f5 !important; font-weight:600; }
      .iv-btn:hover { background:#dfeaff !important; } .iv-btn::before { content:'◆ '; font-size:10px; }`;
    document.head.appendChild(s);
  }

  let timer = null;
  function schedule() { clearTimeout(timer); timer = setTimeout(decorate, 120); }

  function decorate() {
    if (!docs.size) return;
    css();
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const hits = [];
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const t = (n.nodeValue || '').trim();
      if (t && docs.has(t)) hits.push([n, t]);
    }
    hits.forEach(([n, name]) => {
      let row = n.parentElement;
      for (let i = 0; i < 4 && row && !row.querySelector('button'); i++) row = row.parentElement;
      if (!row || row.querySelector('.iv-btn') || row.closest('#ivSkip')) return;
      const token = docs.get(name);
      const view = document.createElement('button');
      view.type = 'button';
      view.className = 'iv-btn';
      view.textContent = 'Interactive view';
      view.title = 'Open this report as an interactive page: 3D charts you can turn, zoom and point at (save or email it as .html)';
      view.onclick = (e) => { e.preventDefault(); e.stopPropagation(); window.open(`/api/ai-report/view/${token}`, '_blank'); };
      const mail = document.createElement('button');
      mail.type = 'button';
      mail.className = 'iv-btn';
      mail.textContent = 'Email HTML';
      mail.title = 'Email the interactive page (.html) - it opens in any browser, offline';
      mail.onclick = async (e) => {
        e.preventDefault(); e.stopPropagation();
        mail.disabled = true;
        try {
          const res = await originalFetch(`/api/ai-report/view/${token}/file`, { method: 'POST' });
          const d = await res.json();
          if (!res.ok) throw new Error(d.error || res.status);
          if (window.TAL_email) window.TAL_email.open({ token: d.token, filename: d.filename });
          else window.open(`/api/ai-report/file/${d.token}`, '_blank');
        } catch (err) { alert(`Could not make the interactive page: ${err.message || err}`); }
        finally { mail.disabled = false; }
      };
      const anchor = [...row.querySelectorAll('button')].pop();
      anchor.insertAdjacentElement('afterend', mail);
      anchor.insertAdjacentElement('afterend', view);
    });
  }

  new MutationObserver(schedule).observe(document.documentElement, { childList: true, subtree: true });
  window.TAL_interactiveView = { remember: scan, refresh: decorate };
})();

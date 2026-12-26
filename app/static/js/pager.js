/*
 * pager.js - pages for every list in the app, for all users (admins and clients).
 *
 * A table with more than 200 rows gets a bar above and below it: rows per page (20, 50, 100,
 * 200 or 500), first / previous / next / last and the page number. Shorter lists stay as they are.
 * Nothing has to be called: the page is watched, so lists drawn later (and new ones) are paged too.
 * The rows stay in the page and are only hidden, so ticks and unsaved text on other pages are kept.
 *
 *   <table data-pager="off">          no pages (the Data listing has its own, data_listing.js)
 *   <table data-pager-keep="name">    drawn again with as many rows as before: stay on the same page
 *   <tr class="sp-current">           the row to keep in view when it changes (the sensor on screen)
 */
(function () {
  'use strict';
  if (window.TAL_pager) return;
  const SIZES = [20, 50, 100, 200, 500];
  const MIN_ROWS = 200;                       // pages only above this number of rows
  const LS = 'tal_rows_per_page';
  const lists = new Map();                    // table -> { table, rows, page, top, bottom }
  const kept = {};                            // data-pager-keep name -> { page, total, current }

  let size = 100;
  try { const n = Number(localStorage.getItem(LS)); if (SIZES.includes(n)) size = n; } catch (e) { /* storage blocked */ }

  const css = document.createElement('style');
  css.textContent = `
    tr.pg-off { display: none !important; }
    .pg { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 8px 0; font-size: 13px; color: #5b6b7c; }
    .pg .pg-range { margin-right: auto; }
    .pg.pg.pg select, .pg.pg.pg input { width: auto; min-width: 0; margin: 0; padding: 3px 6px; font-size: 13px; border: 1px solid #d7e0ea; border-radius: 7px; background: #fff; color: #16232e; }
    .pg.pg.pg input { width: 64px; }
    .pg.pg.pg button { width: auto; min-width: 0; margin: 0; padding: 4px 10px; font-size: 13px; font-weight: 500; border: 1px solid #d7e0ea; border-radius: 7px; background: #fff; color: #16232e; }
    .pg.pg.pg button:hover:not(:disabled) { background: #eef3fb; }
    .pg.pg.pg button:disabled { opacity: .4; cursor: default; }
    @media print { tr.pg-off { display: table-row !important; } .pg { display: none; } }`;
  document.head.appendChild(css);

  const pages = (s) => Math.max(1, Math.ceil(s.rows.length / size));

  function makeBar(s) {
    const bar = document.createElement('div');
    bar.className = 'pg';
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', 'Pages of this list');
    bar.innerHTML = `<span class="pg-range" role="status"></span>
      <span>Rows per page</span><select aria-label="Rows per page">${SIZES.map((n) => `<option value="${n}">${n}</option>`).join('')}</select>
      <button type="button" data-pg="first" title="First page" aria-label="First page">&#x23EE;</button>
      <button type="button" data-pg="prev" title="Previous page" aria-label="Previous page">&#x25C0;</button>
      <span>Page</span><input type="number" min="1" aria-label="Page number"><span class="pg-total"></span>
      <button type="button" data-pg="next" title="Next page" aria-label="Next page">&#x25B6;</button>
      <button type="button" data-pg="last" title="Last page" aria-label="Last page">&#x23ED;</button>`;
    bar.querySelector('select').onchange = (e) => {
      const first = s.page * size;                       // the first row on screen stays on screen
      size = Number(e.target.value);
      try { localStorage.setItem(LS, String(size)); } catch (err) { /* storage blocked */ }
      s.page = Math.floor(first / size);
      lists.forEach((o) => draw(o));                     // one choice for every list
    };
    bar.querySelector('input').onchange = (e) => go(s, Number(e.target.value) - 1);
    const to = { first: () => 0, prev: () => s.page - 1, next: () => s.page + 1, last: () => pages(s) - 1 };
    bar.querySelectorAll('[data-pg]').forEach((b) => { b.onclick = () => go(s, to[b.dataset.pg]()); });
    return bar;
  }

  function go(s, page) {
    s.page = page || 0;
    draw(s);
    const box = s.top.nextElementSibling;                // the list, or the box it scrolls in
    if (box) box.scrollTop = 0;
    if (s.top.getBoundingClientRect().top < 0) s.top.scrollIntoView({ block: 'start' });
  }

  function draw(s) {
    const n = pages(s), total = s.rows.length;
    s.page = Math.min(Math.max(0, Math.floor(s.page) || 0), n - 1);
    const a = s.page * size, b = Math.min(total, a + size);
    s.rows.forEach((tr, i) => tr.classList.toggle('pg-off', i < a || i >= b));
    [s.top, s.bottom].forEach((bar) => {
      const at = (k) => bar.querySelector(`[data-pg=${k}]`);
      bar.querySelector('.pg-range').textContent = `Showing ${(a + 1).toLocaleString()}-${b.toLocaleString()} of ${total.toLocaleString()} rows`;
      bar.querySelector('select').value = String(size);
      const inp = bar.querySelector('input'); inp.value = s.page + 1; inp.max = n;
      bar.querySelector('.pg-total').textContent = `of ${n.toLocaleString()}`;
      at('first').disabled = at('prev').disabled = s.page <= 0;
      at('next').disabled = at('last').disabled = s.page >= n - 1;
    });
    const k = s.table.dataset.pagerKeep;
    if (k) kept[k] = { page: s.page, total, current: currentOf(s) };
  }

  function currentOf(s) { const tr = s.table.querySelector('tr.sp-current'); return tr ? tr.dataset.k : null; }

  // the box the table scrolls in (the bars go outside it), else the table itself
  function boxOf(table) {
    let el = table;
    for (let p = table.parentElement, i = 0; p && i < 2 && p !== document.body; p = p.parentElement, i++) {
      if (p.childElementCount !== 1) break;
      if (/auto|scroll/.test(getComputedStyle(p).overflow)) el = p;
    }
    return el;
  }

  function remove(table) {
    const s = lists.get(table);
    if (!s) return;
    s.top.remove(); s.bottom.remove();
    s.rows.forEach((tr) => tr.classList.remove('pg-off'));
    lists.delete(table);
  }

  // a table that was just drawn, or whose rows changed
  function update(table) {
    if (!table.isConnected) { remove(table); return; }
    if (table.dataset.pager === 'off') return;
    const body = table.tBodies[0];
    const rows = body ? [...body.rows].filter((tr) => !tr.hidden) : [];
    if (rows.length <= MIN_ROWS) { remove(table); return; }
    let s = lists.get(table);
    if (!s) {
      const box = boxOf(table);
      s = { table, rows, page: 0 };
      s.top = makeBar(s); s.bottom = makeBar(s);
      box.before(s.top); box.after(s.bottom);
      lists.set(table, s);
    }
    s.rows = rows;
    s.page = 0;
    const k = kept[table.dataset.pagerKeep];
    if (k && k.total === rows.length) {
      s.page = k.page;
      const now = currentOf(s);
      if (now !== k.current) s.page = Math.floor(rows.findIndex((tr) => tr.dataset.k === now) / size);
    }
    draw(s);
  }

  function changed(records) {
    const todo = new Set();
    let removed = false;
    records.forEach((r) => {
      const t = r.target;
      if (t.tagName === 'TBODY' || t.tagName === 'TABLE') todo.add(t.closest('table'));
      r.addedNodes.forEach((x) => {
        if (x.nodeType !== 1) return;
        if (x.tagName === 'TABLE') todo.add(x);
        else if (x.childElementCount) x.querySelectorAll('table').forEach((q) => todo.add(q));
      });
      if (r.removedNodes.length) removed = true;
    });
    if (removed) [...lists.keys()].forEach((t) => { if (!t.isConnected) remove(t); });
    todo.forEach((t) => { if (t) update(t); });
  }

  // a click on a column title sorts the list: start again at page 1
  document.addEventListener('click', (e) => {
    const th = e.target.closest && e.target.closest('th');
    const k = th && kept[th.closest('table').dataset.pagerKeep];
    if (k) k.page = 0;
  }, true);

  function start() {
    document.querySelectorAll('table').forEach(update);
    new MutationObserver(changed).observe(document.body, { childList: true, subtree: true });
  }
  window.TAL_pager = { SIZES, MIN_ROWS, update };
  if (document.body) start(); else document.addEventListener('DOMContentLoaded', start);
})();

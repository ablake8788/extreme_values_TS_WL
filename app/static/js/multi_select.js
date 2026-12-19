/*
 * multi_select.js - turns a <select> into a multi-select dropdown: a button that opens a list of
 * check boxes, with "All" / "None" and a search box for long lists.
 *
 *   TAL_multi.enhance(select, {all: '__all__'})   select's "All" option value (optional): ticking it
 *                                                 clears the others, clearing everything ticks it
 *   TAL_multi.enhance(select, {min: 1})           no "All": at least one stays ticked (Value column)
 *   TAL_multi.values(select)                      ['a', 'b'] - the ticked values ([all] when All)
 *
 * The <select> itself stays in the page (hidden, multiple) and is the single source of truth:
 * code that fills it, sets .value or reads .value / selectedIndex keeps working (.value is the
 * first ticked value), and every change fires the select's own "change" event.
 */
(function () {
  'use strict';
  if (window.TAL_multi) return;
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const SEARCH_FROM = 8;               // options from which the search box is shown

  function css() {
    if (document.getElementById('msCss')) return;
    const st = document.createElement('style');
    st.id = 'msCss';
    st.textContent = `
      .ms { position: relative; display: block; min-width: 0; }
      .ms-btn { width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 8px; text-align: left;
        background: #fff; color: #1f2933; border: 1px solid #c9d1d9; border-radius: 8px; padding: 8px 10px; font: inherit;
        font-weight: 400; cursor: pointer; min-height: 38px; }
      .ms-btn:disabled { background: #f3f5f7; color: #8a94a0; cursor: default; }
      .ms-btn span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .ms-btn i { font-style: normal; color: #52606d; font-size: 12px; flex: none; }
      .ms-btn b.ms-n { background: #1d4ed8; color: #fff; border-radius: 9px; padding: 0 7px; font-size: 12px; font-weight: 600; flex: none; }
      .ms-pop { position: absolute; z-index: 80; left: 0; top: calc(100% + 2px); min-width: 100%; max-width: 520px; background: #fff;
        border: 1px solid #c9d1d9; border-radius: 8px; box-shadow: 0 8px 24px rgba(31,41,51,.16); padding: 6px; }
      .ms-pop[hidden] { display: none; }
      .ms .ms-q { width: 100%; box-sizing: border-box; margin: 0 0 6px; padding: 6px 8px; border: 1px solid #c9d1d9; border-radius: 6px; font: inherit; }
      .ms-acts { display: flex; gap: 6px; margin: 0 0 6px; flex-wrap: wrap; }
      .ms-acts button { padding: 3px 10px; font-size: 12px; border-radius: 6px; border: 1px solid #c9d1d9; background: #f7f9fb; color: #1f2933; cursor: pointer; }
      .ms-acts button.ms-done { margin-left: auto; background: #1d4ed8; border-color: #1d4ed8; color: #fff; }
      .ms-list { max-height: 280px; overflow: auto; }
      .ms .ms-list label { display: flex; text-transform: none; letter-spacing: normal; align-items: center; gap: 8px; padding: 5px 6px; border-radius: 5px; cursor: pointer;
        font-size: 14px; font-weight: 400; white-space: nowrap; margin: 0; color: #1f2933; }
      .ms-list label:hover { background: #eef4ff; }
      .ms-list label.ms-all { font-weight: 600; border-bottom: 1px solid #e6eaee; border-radius: 0; margin-bottom: 2px; }
      .ms .ms-list input[type=checkbox] { margin: 0 !important; width: 16px !important; min-width: 16px !important;
        height: 16px !important; padding: 0 !important; flex: 0 0 16px; }
      .ms .ms-list label span { flex: 1 1 auto; text-align: left; overflow: hidden; text-overflow: ellipsis; }
      .ms .ms-list label { justify-content: flex-start; text-align: left; flex-direction: row; }
      .ms-list .ms-none { color: #8a94a0; padding: 6px; font-size: 13px; }
      [data-theme=dark] .ms-btn, [data-theme=dark] .ms-pop, [data-theme=dark] .ms-q { background: #1f2933; color: #e5e7eb; border-color: #3e4c59; }
      [data-theme=dark] .ms-list label { color: #e5e7eb; }
      [data-theme=dark] .ms-list label:hover { background: #2d3a48; }`;
    document.head.appendChild(st);
  }

  function values(sel) {
    if (!sel) return [];
    const st = sel._ms;
    const on = [...sel.options].filter((o) => o.selected).map((o) => o.value);
    if (st && st.all !== undefined && (!on.length || on.includes(st.all))) return [st.all];
    return on;
  }

  function enhance(sel, opts) {
    if (!sel || sel._ms) return sel;
    css();
    opts = opts || {};
    const st = sel._ms = { all: opts.all, min: opts.min || 0, label: opts.label || '' };
    const keep = [...sel.options].filter((o) => o.selected).map((o) => o.value);
    sel.multiple = true;
    [...sel.options].forEach((o) => { o.selected = keep.includes(o.value); });
    sel.style.display = 'none';
    const box = document.createElement('div');
    box.className = 'ms';
    box.innerHTML = `<button type="button" class="ms-btn" aria-haspopup="listbox"><span></span><i>&#9662;</i></button>
      <div class="ms-pop" hidden><input class="ms-q" type="search" placeholder="Search..." autocomplete="off">
      <div class="ms-acts"><button type="button" data-ms="all">All</button><button type="button" data-ms="none">None</button>
      <button type="button" class="ms-done" data-ms="done">Done</button></div><div class="ms-list" role="listbox"></div></div>`;
    sel.after(box);
    if (sel.title) box.title = sel.title;
    const btn = box.querySelector('.ms-btn'), pop = box.querySelector('.ms-pop'), q = box.querySelector('.ms-q'),
      list = box.querySelector('.ms-list');
    let dirty = false;

    const opt = () => [...sel.options];
    const allOpt = () => (st.all !== undefined ? opt().find((o) => o.value === st.all) : null);
    const items = () => opt().filter((o) => o !== allOpt() && !o.disabled);

    function caption() {
      const on = items().filter((o) => o.selected);
      const all = allOpt();
      btn.disabled = sel.disabled || !items().length;
      let txt, n = '';
      if (all && (!on.length || all.selected)) txt = all.textContent;
      else if (!on.length) txt = st.min ? '- choose -' : 'None';
      else if (on.length === 1) txt = on[0].textContent;
      else if (on.length === items().length && !all) txt = `All (${on.length})`;
      else { txt = on.map((o) => o.textContent.replace(/\s*\([\d,]+ rows\)$/, '')).join(', '); n = on.length; }
      btn.querySelector('span').textContent = txt;
      btn.title = on.length > 1 ? on.map((o) => o.textContent).join('\n') : txt;
      const old = btn.querySelector('.ms-n');
      if (old) old.remove();
      if (n) btn.querySelector('i').insertAdjacentHTML('beforebegin', `<b class="ms-n">${n}</b>`);
    }
    function draw() {
      const words = q.value.toLowerCase().split(/\s+/).filter(Boolean);
      const all = allOpt();
      const shown = items().filter((o) => words.every((w) => o.textContent.toLowerCase().includes(w)));
      const allOn = all && (all.selected || !items().some((o) => o.selected));
      list.innerHTML = (all && !words.length ? `<label class="ms-all"><input type="checkbox" data-all ${allOn ? 'checked' : ''}><span>${esc(all.textContent)}</span></label>` : '') +
        (shown.length ? shown.map((o) => `<label><input type="checkbox" data-v="${esc(o.value)}" ${o.selected && !allOn ? 'checked' : ''}><span>${esc(o.textContent)}</span></label>`).join('')
          : '<div class="ms-none">No match</div>');
      q.hidden = items().length < SEARCH_FROM;
    }
    function fire() { dirty = false; caption(); sel.dispatchEvent(new Event('change', { bubbles: true })); }
    function setAll(on) {
      const all = allOpt();
      if (all) { opt().forEach((o) => { o.selected = on ? o === all : false; }); if (!on) all.selected = true; }
      else items().forEach((o, k) => { o.selected = on || (st.min && k === 0); });
      dirty = true; draw(); caption();
    }
    function open() { if (btn.disabled) return; pop.hidden = false; q.value = ''; draw(); if (!q.hidden) q.focus(); }
    function close() { if (pop.hidden) return; pop.hidden = true; if (dirty) fire(); }

    btn.addEventListener('click', () => (pop.hidden ? open() : close()));
    q.addEventListener('input', draw);
    q.addEventListener('keydown', (e) => { if (e.key === 'Escape' || e.key === 'Enter') { e.preventDefault(); close(); btn.focus(); } });
    pop.addEventListener('click', (e) => {
      const a = e.target.closest('[data-ms]');
      if (!a) return;
      if (a.dataset.ms === 'all') setAll(true);
      else if (a.dataset.ms === 'none') setAll(false);
      else { close(); btn.focus(); }
    });
    list.addEventListener('change', (e) => {
      const cb = e.target;
      const all = allOpt();
      if (cb.hasAttribute('data-all')) {
        setAll(cb.checked || !items().length);
        return;
      }
      const o = items().find((x) => x.value === cb.dataset.v);
      if (!o) return;
      o.selected = cb.checked;
      if (all) {
        const any = items().some((x) => x.selected);
        all.selected = !any;
      } else if (st.min && !items().some((x) => x.selected)) {
        o.selected = true; cb.checked = true;           // at least one stays ticked
      }
      dirty = true;
      draw(); caption();
    });
    document.addEventListener('mousedown', (e) => { if (!box.contains(e.target)) close(); });
    box.addEventListener('keydown', (e) => { if (e.key === 'Escape') { close(); btn.focus(); } });

    // code that refills the list, sets .value or disables the select: follow it
    new MutationObserver(() => { if (!pop.hidden) draw(); caption(); }).observe(sel, { childList: true, attributes: true, attributeFilter: ['disabled'] });
    sel.addEventListener('change', () => { if (!dirty) { caption(); if (!pop.hidden) draw(); } });
    const desc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
    Object.defineProperty(sel, 'value', {
      configurable: true,
      get() { return desc.get.call(sel); },
      set(v) { desc.set.call(sel, v); setTimeout(caption, 0); },
    });
    caption();
    return sel;
  }

  window.TAL_multi = { enhance, values };
})();

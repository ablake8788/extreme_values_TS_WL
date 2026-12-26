/*
 * security_admin.js - the Security tab (admins only): the app's users in the database.
 *
 *   Add a user (user name, name, email, role, password, pages), change a user's role, name, email or
 *   pages, disable / enable a user, set a new password.
 *   Pages (clients only): TS Analysis, TS History, WL Analysis, WL History, Summary - tick the TS pages
 *   for a TS client, the WL pages for a WL client, all of them for both.
 *   Activity log: who did what and when (sign-ins, uploads, analyses, reports, downloads, email, history,
 *   summaries, Security changes) with site, file, run and report - filters and a CSV download for Excel.
 *   Customers (clients only): whose saved runs and summaries the client sees in TS / WL History and on
 *   the Summary tab (plus the ones they saved themselves). None ticked = only their own runs.
 *   Roles: admin = everything, client = the analytics and its reports without the admin and
 *   maintenance parts. Server: /api/security/* (routes/security_admin.py, services/user_store.py).
 *
 * The tab button is added after "Analytics Summary"; history.js shows the tab.
 * Clients never get the tab (and the server refuses /api/security for them).
 */
(function () {
  'use strict';
  if (window.TAL_security || window.top !== window || window.TAL_ROLE === 'client') return;
  if (document.body && document.body.dataset.mode === 'wl') return;

  let panel = null, built = false, info = null;
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const q = (sel) => panel.querySelector(sel);

  async function call(url, body) {
    const opts = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
    const res = await fetch(url, opts);
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    return d;
  }
  function msg(t, kind) {
    const m = q('[data-se=msg]');
    m.className = 'se-msg ' + (kind || '');
    m.textContent = t || '';
  }

  function css() {
    if (document.getElementById('securityCss')) return;
    const st = document.createElement('style');
    st.id = 'securityCss';
    st.textContent = `
      body.tal-tab-security main > *:not(#talTabs):not(#securityPanel) { display: none !important; }
      body:not(.tal-tab-security) #securityPanel { display: none !important; }
      body.tal-tab-security .ti-rail { display: none !important; }          /* the Workflow steps are for TS Analysis */
      body.tal-tab-security .ti-shell { display: block !important; }
      body.tal-tab-activity main > *:not(#talTabs):not(#activityPanel) { display: none !important; }
      body:not(.tal-tab-activity) #activityPanel { display: none !important; }
      body.tal-tab-activity .ti-rail { display: none !important; }
      body.tal-tab-activity .ti-shell { display: block !important; }

      :is(#securityPanel, #activityPanel) .se-intro { color: var(--ti-muted, #5d6975); margin: 0 0 12px; }
      :is(#securityPanel, #activityPanel) table { width: 100%; border-collapse: collapse; font-size: 13px; }
      :is(#securityPanel, #activityPanel) th, :is(#securityPanel, #activityPanel) td { padding: 6px 8px; border-bottom: 1px solid var(--ti-line, #d5dbe1); text-align: left; vertical-align: middle; }
      :is(#securityPanel, #activityPanel) th { font-weight: 600; color: #3a4753; background: #f5f7f9; }
      :is(#securityPanel, #activityPanel) td input[type=text], :is(#securityPanel, #activityPanel) td input[type=email], :is(#securityPanel, #activityPanel) td select { width: 100%; min-width: 90px; height: 30px; }
      :is(#securityPanel, #activityPanel) tr.off td { color: #8a949d; }
      :is(#securityPanel, #activityPanel) .se-add { display: grid; grid-template-columns: repeat(5, minmax(120px, 1fr)) auto; gap: 8px; align-items: end; margin: 6px 0 6px; }
      :is(#securityPanel, #activityPanel) .se-pages { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 12.5px; align-items: center; }
      :is(#securityPanel, #activityPanel) .se-pages label { display: inline-flex; gap: 4px; align-items: center; white-space: nowrap; font-weight: 400; margin: 0; }
      :is(#securityPanel, #activityPanel) .se-pages .se-preset { min-height: 28px; padding: 4px 12px; font-size: 12.5px; }
      :is(#securityPanel, #activityPanel) td .se-pages { min-width: 220px; }
      :is(#securityPanel, #activityPanel) .se-addpages { margin: 0 0 16px; padding: 8px 10px; border: 1px solid var(--ti-line, #d5dbe1); border-radius: 6px; }
      :is(#securityPanel, #activityPanel) .se-all { color: #5d6975; font-size: 12.5px; }
      :is(#securityPanel, #activityPanel) .se-custs { margin-top: 8px; font-size: 12.5px; }
      :is(#securityPanel, #activityPanel) .se-custs b { font-weight: 600; color: #3a4753; }
      :is(#securityPanel, #activityPanel) .se-cl { display: flex; flex-wrap: wrap; gap: 2px 12px; max-height: 96px; overflow-y: auto; margin: 3px 0 4px;
        padding: 4px 6px; border: 1px solid var(--ti-line, #d5dbe1); border-radius: 4px; background: #fbfcfd; }
      :is(#securityPanel, #activityPanel) .se-cl label { display: inline-flex; gap: 4px; align-items: center; white-space: nowrap; font-weight: 400; margin: 0; }
      :is(#securityPanel, #activityPanel) .se-custs input[type=text] { min-width: 0 !important; width: 100%; height: 28px; font-size: 12.5px; }
      :is(#securityPanel, #activityPanel) .se-none { color: #8a949d; }
      :is(#securityPanel, #activityPanel) .se-temp { display: inline-block; margin-left: 6px; padding: 0 7px; border-radius: 999px; background: #fff4e5;
        color: #b45309; border: 1px solid #f5d0a1; font-size: 11px; font-weight: 600; vertical-align: 1px; white-space: nowrap; }
      :is(#securityPanel, #activityPanel) .se-st { display: inline-block; padding: 1px 9px; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap; }
      :is(#securityPanel, #activityPanel) .se-st.on { background: #e8f6ee; color: #17703f; border: 1px solid #b7e2c8; }
      :is(#securityPanel, #activityPanel) .se-st.off { background: #f1f3f5; color: #5d6975; border: 1px solid #d5dbe1; }
      :is(#securityPanel, #activityPanel) tr.off .se-st.off { color: #5d6975; }
      :is(#securityPanel, #activityPanel) .se-btns button.se-deact { color: #b42318; border-color: #f1b8b2; }
      :is(#securityPanel, #activityPanel) .se-btns button.se-deact.armed { background: #b42318; color: #fff; border-color: #b42318; }
      :is(#securityPanel, #activityPanel) .se-btns button.se-react { color: #17703f; border-color: #b7e2c8; }
      :is(#securityPanel, #activityPanel) .se-add label { font-size: 12.5px; font-weight: 600; color: #3a4753; display: block; margin-bottom: 4px; }
      :is(#securityPanel, #activityPanel) .se-add input, :is(#securityPanel, #activityPanel) .se-add select { width: 100%; height: 34px; }
      :is(#securityPanel, #activityPanel) .se-btns { display: flex; flex-direction: column; gap: 6px; align-items: stretch; }
      :is(#securityPanel, #activityPanel) button { height: auto; min-height: 34px; padding: 6px 16px; font-size: 13.5px; white-space: nowrap; line-height: 1.2; }
      :is(#securityPanel, #activityPanel) .se-btns button { min-width: 104px; padding: 6px 10px; }
      :is(#securityPanel, #activityPanel) td:last-child { min-width: 110px; }
      :is(#securityPanel, #activityPanel) td input[type=text], :is(#securityPanel, #activityPanel) td input[type=email] { min-width: 215px !important; display: block; }
      :is(#securityPanel, #activityPanel) td select { min-width: 96px !important; }
      :is(#securityPanel, #activityPanel) .se-changed { display: block; font-size: 11.5px; font-weight: 400; color: #8a949d; margin-top: 3px; white-space: nowrap; }
      :is(#securityPanel, #activityPanel) .se-msg { min-height: 20px; margin: 8px 0; font-size: 13.5px; }
      :is(#securityPanel, #activityPanel) .se-msg.ok { color: #1d6b37; } :is(#securityPanel, #activityPanel) .se-msg.error { color: #a1261c; }
      :is(#securityPanel, #activityPanel) .se-db { font-size: 13.5px; padding: 10px 12px; border-radius: 6px; background: #f3f7fc; border: 1px solid #d8e3f0; margin-bottom: 12px; }
      :is(#securityPanel, #activityPanel) .se-db.bad { background: #fdf0ef; border-color: #f0c9c4; color: #7c2219; }
      :is(#securityPanel, #activityPanel) h3 { font-size: 15px; margin: 14px 0 6px; }
      #securityPanel td .se-custs, #securityPanel td .se-custs > span, #securityPanel td .se-none { white-space: normal; }
      #securityPanel .se-uhead { display: flex; align-items: center; gap: 12px; margin: 14px 0 6px; }
      #securityPanel .se-uhead h3, #securityPanel .se-uhead h2 { margin: 0; }
      #securityPanel .se-uhead.se-top { margin: 0 0 10px; }
      #securityPanel .se-uhead button { min-height: 30px; padding: 4px 14px; font-size: 13px; }
      #securityPanel .se-when { color: #5d6975; font-size: 12.5px; }
      @media (max-width: 900px) { :is(#securityPanel, #activityPanel) .se-add { grid-template-columns: 1fr 1fr; } }
      :is(#securityPanel, #activityPanel) .se-actf { display: flex; flex-wrap: wrap; gap: 8px; align-items: end; margin: 6px 0 10px; }
      :is(#securityPanel, #activityPanel) .se-actf label { display: block; font-size: 12.5px; font-weight: 600; color: #3a4753; margin-bottom: 4px; }
      :is(#securityPanel, #activityPanel) .se-actf input, :is(#securityPanel, #activityPanel) .se-actf select { height: 34px; min-width: 0 !important; }
      :is(#securityPanel, #activityPanel) .se-actf input[type=date] { width: 140px; } :is(#securityPanel, #activityPanel) .se-actf input[type=text] { width: 150px; }
      #activityPanel .se-actf { flex-wrap: nowrap; } #activityPanel .se-actf > div { flex: 0 1 auto; min-width: 0; }
      #activityPanel .se-actf button { padding: 0 14px; }
      :is(#securityPanel, #activityPanel) .se-actf select { width: 170px; }
      #activityPanel button.se-actreset { white-space: nowrap; min-width: 128px; background: #fdecec; color: #c62828; border: 1px solid #f1b5b5; }
      #activityPanel button.se-actreset:hover { background: #fadada; filter: none; }
      #activityPanel button.se-actreset.armed { background: #c62828; color: #fff; border-color: #c62828; }
      :is(#securityPanel, #activityPanel) table.se-act { font-size: 12.5px; }
      :is(#securityPanel, #activityPanel) table.se-act td { vertical-align: top; }
      :is(#securityPanel, #activityPanel) table.se-act { table-layout: auto; width: 100%; }
      :is(#securityPanel, #activityPanel) table.se-act td:nth-child(5) { max-width: 260px; min-width: 160px; white-space: normal !important; word-break: break-word; }
      :is(#securityPanel, #activityPanel) table.se-act td:nth-child(8) { max-width: 260px; min-width: 180px; white-space: normal !important; word-break: break-word; overflow: visible; }
      :is(#securityPanel, #activityPanel) table.se-act td.nw { white-space: nowrap; }
      :is(#securityPanel, #activityPanel) .se-ok { color: #1d6b37; font-weight: 600; } :is(#securityPanel, #activityPanel) .se-ref { color: #b45309; font-weight: 600; }
      :is(#securityPanel, #activityPanel) .se-err { color: #a1261c; font-weight: 600; }
      :is(#securityPanel, #activityPanel) .se-sub { display: block; color: #6b7682; font-size: 11.5px; }
      :is(#securityPanel, #activityPanel) .se-actwrap { max-height: 560px; overflow: auto; border: 1px solid var(--ti-line, #d5dbe1); border-radius: 6px; }
      :is(#securityPanel, #activityPanel) .se-actwrap th { position: sticky; top: 0; z-index: 1; }
    `;
    document.head.appendChild(st);
  }

  function addTab() {
    const bar = document.getElementById('talTabs');
    if (!bar || bar.querySelector('[data-tab="security"]')) return;
    const sep = document.createElement('span');
    sep.className = 'tal-tab-sep';
    sep.setAttribute('aria-hidden', 'true');
    const b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('role', 'tab');
    b.dataset.tab = 'security';
    b.setAttribute('aria-selected', 'false');
    b.title = 'Users and roles (admins only)';
    b.textContent = 'Security';
    b.onclick = () => window.TAL_showTab && window.TAL_showTab('security');
    const a = b.cloneNode(false);
    a.dataset.tab = 'activity';
    a.title = 'Who did what and when (admins only)';
    a.textContent = 'Activity log';
    a.onclick = () => window.TAL_showTab && window.TAL_showTab('activity');
    bar.append(sep, b, a);
  }

  const PAGES = () => (info && info.client_tabs) || [
    { key: 'analysis', label: 'TS Analysis' }, { key: 'history', label: 'TS History' },
    { key: 'wl_analysis', label: 'WL Analysis' }, { key: 'wl_history', label: 'WL History' },
    { key: 'summary', label: 'Analytics Summary' }, { key: 'api', label: 'API load' }];
  const PRESETS = { TS: ['analysis', 'history'], WL: ['wl_analysis', 'wl_history'], Both: null };

  function pagesBox(have) {
    const on = new Set(have && have.length ? have : PAGES().map((p) => p.key));
    return `<div class="se-pages" data-k="pages">${PAGES().map((p) =>
      `<label${p.key === 'api' ? ' title="Upload data: the API choice on TS / WL Analysis, for the sites of the customers below"' : ''}><input type="checkbox" value="${p.key}" ${on.has(p.key) ? 'checked' : ''}> ${esc(p.label)}</label>`).join('')}
      ${Object.keys(PRESETS).map((n) => `<button type="button" class="secondary se-preset" data-preset="${n}" title="Tick the ${n === 'Both' ? 'TS and WL' : n} pages">${n}</button>`).join('')}</div>`;
  }
  function wirePages(box) {
    box.querySelectorAll('[data-preset]').forEach((b) => {
      b.onclick = () => {
        const want = PRESETS[b.dataset.preset];
        const keepSummary = box.querySelector('input[value=summary]').checked;
        box.querySelectorAll('input[type=checkbox]').forEach((c) => {
          if (c.value === 'api') return;                                   // a right, not a page: stays as it is
          c.checked = want ? (want.includes(c.value) || (c.value === 'summary' && keepSummary)) : true;
        });
      };
    });
  }
  function custBox(have) {
    const on = new Set((have || []).map((c) => c.toLowerCase()));
    const known = (info && info.customers) || [];
    const all = known.concat((have || []).filter((c) => !known.some((k) => k.toLowerCase() === c.toLowerCase())));
    return `<div class="se-custs" data-k="customers"><b>Customers</b> <span class="se-none">(runs, summaries and API sites they see; none = only their own runs, no API sites)</span>
      <div class="se-cl">${all.length ? all.map((c) =>
        `<label><input type="checkbox" value="${esc(c)}" ${on.has(c.toLowerCase()) ? 'checked' : ''}> ${esc(c)}</label>`).join('')
        : '<span class="se-none">No customers in the database yet - type one below.</span>'}</div>
      <input type="text" data-k="custextra" placeholder="Other customer(s), comma separated" maxlength="400"></div>`;
  }
  const custsOf = (box) => Array.from(box.querySelectorAll('.se-cl input[type=checkbox]:checked')).map((c) => c.value)
    .concat(String(box.querySelector('[data-k=custextra]').value || '').split(',').map((x) => x.trim()).filter(Boolean));
  const pagesOf = (box) => Array.from(box.querySelectorAll('input[type=checkbox]:checked')).map((c) => c.value);
  function showPages(scope, role) {        // pages only matter for clients
    const box = scope.querySelector('[data-k=pages]');
    const all = scope.querySelector('.se-all');
    const cb = scope.querySelector('[data-k=customers]');
    if (box) box.style.display = role === 'client' ? '' : 'none';
    if (cb) cb.style.display = role === 'client' ? '' : 'none';
    if (all) all.style.display = role === 'client' ? 'none' : '';
  }

  function roleSelect(value) {
    return `<select data-k="role">${(info && info.roles || ['admin', 'client']).map((r) =>
      `<option value="${r}"${r === value ? ' selected' : ''}>${r}</option>`).join('')}</select>`;
  }

  function build() {
    css();
    const main = document.querySelector('main');
    if (!main) return;
    if (!panel) {
      panel = document.createElement('section');
      panel.className = 'panel';
      panel.id = 'securityPanel';
      main.appendChild(panel);
    }
    if (built) { load(); return; }
    built = true;
    panel.innerHTML = `
      <div class="se-uhead se-top"><h2>Security - users and roles</h2>
        <button type="button" class="secondary" data-se="refresh" title="Load the users again from the database (unsaved changes in the rows are dropped)">&#8635; Refresh</button>
        <span class="se-when" data-se="when"></span></div>
      <p class="se-intro"><b>admin</b>: everything, including this tab. <b>client</b>: the analytics and all its reports,
        without the Utility tabs, the live system, the app evaluation / due diligence reports and the database upkeep -
        only on the <b>pages</b> ticked for them (TS, WL or both) and only with the data of their <b>customers</b> (plus what they saved themselves).
        The users are kept in the history database (ta.AppUser); only password hashes are stored.</p>
      <div class="se-db" data-se="db">Checking the user database...</div>
      <h3>Add a user</h3>
      <div class="se-add">
        <div><label for="seName">User name</label><input id="seName" type="text" maxlength="80" autocomplete="off" spellcheck="false"></div>
        <div><label for="seDisplay">Name</label><input id="seDisplay" type="text" maxlength="120" autocomplete="off"></div>
        <div><label for="seEmail">Email</label><input id="seEmail" type="email" maxlength="254" autocomplete="off"></div>
        <div><label for="seRole">Role</label><select id="seRole"><option value="client" selected>client</option><option value="admin">admin</option></select></div>
        <div><label for="sePw">Temporary password</label><input id="sePw" type="password" maxlength="200" autocomplete="new-password"
          title="The user must choose their own password the first time they sign in"></div>
        <div><button type="button" data-se="add">Add user</button></div>
      </div>
      <div class="se-addpages" data-se="addpages"><b style="font-size:12.5px">Pages for a client</b>
        <span class="se-all" style="display:none">Admins see every page.</span>
        <div data-se="addpagesbox"></div></div>
      <div data-se="msg" class="se-msg"></div>
      <h3>Users</h3>
      <div data-se="list"></div>`;
    q('[data-se=add]').onclick = addUser;
    q('[data-se=refresh]').onclick = async () => {
      const b = q('[data-se=refresh]'); b.disabled = true;
      try { await load(); } finally { b.disabled = false; }
    };

    q('#seRole').onchange = () => showPages(q('[data-se=addpages]'), q('#seRole').value);
    load();
  }

  async function load() {
    const db = q('[data-se=db]');
    try {
      info = await call('/api/security/status');
    } catch (e) {
      db.className = 'se-db bad'; db.textContent = `Not available: ${e.message || e}`; return;
    }
    q('[data-se=add]').disabled = !info.ready;
    if (!info.ready) {
      db.className = 'se-db bad';
      db.textContent = info.message || 'The user database is not available.';
      q('[data-se=list]').innerHTML = '';
      return;
    }
    const ab = q('[data-se=addpagesbox]');
    if (!ab.firstChild) { ab.innerHTML = pagesBox(null) + custBox([]); wirePages(ab); }
    db.className = 'se-db';
    db.textContent = `User database ready: ${info.users} user(s). Signed in as ${info.me}. ` +
      `Passwords need at least ${info.min_password} characters. The passwords in config.local.ini keep working as well.`;
    try {
      const d = await call('/api/security/users');
      draw(d.users || []);
      q('[data-se=when]').textContent = 'Updated ' + new Date().toLocaleTimeString();
    } catch (e) { msg(`Users not loaded: ${e.message || e}`, 'error'); }
  }

  // ------------------------------------------------------------------ Activity log tab (admins)
  let apanel = null, abuilt = false;
  const aq = (sel) => apanel.querySelector(sel);
  function buildActivity() {
    css();
    const main = document.querySelector('main');
    if (!main) return;
    if (!apanel) {
      apanel = document.createElement('section');
      apanel.className = 'panel';
      apanel.id = 'activityPanel';
      apanel.dataset.security = '1';           // same styles as the Security tab
      main.appendChild(apanel);
    }
    if (abuilt) { loadActivity(); return; }
    abuilt = true;
    apanel.innerHTML = `
      <h2>Activity log</h2>
      <p class="se-intro" style="margin:0 0 6px">Who did what and when: sign-ins, uploads, analyses, reports, downloads, email,
        history, summaries and Security changes, with site, file, run and report. Newest first.</p>
      <div class="se-actf">
        <div><label for="seAFrom">From</label><input id="seAFrom" type="date"></div>
        <div><label for="seATo">To</label><input id="seATo" type="date"></div>
        <div><label for="seAUser">User</label><select id="seAUser"><option value="">All users</option></select></div>
        <div><label for="seAAction">Action</label><select id="seAAction"><option value="">All actions</option></select></div>
        <div><label for="seAText">Site, customer, file, report</label><input id="seAText" type="text" placeholder="search"></div>
        <div><button type="button" data-se="actshow">Show</button></div>
        <div><button type="button" class="secondary" data-se="actcsv" title="The rows of these filters as a CSV file (opens in Excel)">Download CSV</button></div>
        <div><button type="button" class="reset-btn se-actreset" data-se="actreset"
          title="Empty the activity log (all entries, not only the filtered ones). The monthly log files on the server are kept.">↺ Reset log</button></div>
      </div>
      <div data-se="actmsg" class="se-msg"></div>
      <div data-se="act"></div>`;
    aq('[data-se=actshow]').onclick = loadActivity;
    aq('[data-se=actcsv]').onclick = () => { window.location.href = '/api/security/activity.csv?' + actParams().toString(); };
    aq('#seAText').addEventListener('keydown', (e) => { if (e.key === 'Enter') loadActivity(); });
    aq('#seAAction').onchange = loadActivity;
    aq('#seAUser').onchange = loadActivity;
    const rb = aq('[data-se=actreset]');
    let armed = null;
    rb.onclick = () => {                                // like Reset in the upload section: click, then Confirm reset
      if (armed) { clearTimeout(armed); armed = null; resetActivity(rb); return; }
      rb.textContent = 'Confirm reset';
      rb.classList.add('armed');
      armed = setTimeout(() => { armed = null; rb.textContent = '↺ Reset log'; rb.classList.remove('armed'); }, 4000);
    };
    const wk = new Date(Date.now() - 6 * 864e5);
    aq('#seAFrom').value = wk.toISOString().slice(0, 10);
    loadActivity();
  }
  function actParams() {
    const p = new URLSearchParams();
    const add = (k, id) => { const v = aq(id).value.trim(); if (v) p.set(k, v); };
    add('from', '#seAFrom'); add('to', '#seATo'); add('user', '#seAUser'); add('action', '#seAAction'); add('q', '#seAText');
    p.set('limit', '5000');
    return p;
  }
  function result(code) {
    const c = Number(code || 0);
    if (c && c < 400) return '<span class="se-ok">ok</span>';
    if (c === 401 || c === 403) return `<span class="se-ref">refused</span>`;
    if (c >= 400 && c < 500) return `<span class="se-ref">rejected (${c})</span>`;
    return c ? `<span class="se-err">error (${c})</span>` : '';
  }
  async function resetActivity(btn) {
    const m = aq('[data-se=actmsg]');
    btn.disabled = true;
    btn.textContent = 'Resetting...';
    try {
      const d = await call('/api/security/activity/reset', { confirm: true });
      await new Promise((r) => setTimeout(r, 1200));   // the "Reset activity log" entry is written in the background
      await loadActivity();                            // refresh the list
      m.className = 'se-msg ok';
      m.textContent = `Activity log reset: ${Number(d.removed || 0).toLocaleString()} entries removed. The reset itself is the first new entry.`;
    } catch (e) {
      m.className = 'se-msg error'; m.textContent = `Not reset: ${e.message || e}`;
    } finally {
      btn.disabled = false; btn.textContent = '↺ Reset log'; btn.classList.remove('armed');
    }
  }

  async function loadActivity() {
    const box = aq('[data-se=act]'), m = aq('[data-se=actmsg]');
    m.className = 'se-msg'; m.textContent = 'Loading the activity log...';
    try {
      const res = await fetch('/api/security/activity?' + actParams().toString());
      const d = await res.json().catch(() => ({}));
      const sel = aq('#seAAction');
      if (d.actions) {                                 // each action with its entries for these dates, user and text
        const keep = sel.value, c = d.action_counts;
        const label = (name, n) => esc(name) + (c ? ` (${Number(n || 0).toLocaleString()})` : '');
        sel.innerHTML = `<option value="">${label('All actions', c && Object.values(c).reduce((x, y) => x + y, 0))}</option>` +
          d.actions.map((a) => `<option value="${esc(a)}">${label(a, c && c[a])}</option>`).join('');
        if (d.actions.includes(keep)) sel.value = keep;
      }
      const us = aq('#seAUser');
      if (d.users) {                                   // keep the choice, add new names
        const keep = us.value;
        us.innerHTML = '<option value="">All users</option>' + d.users.map((u) => `<option>${esc(u)}</option>`).join('');
        if (keep && d.users.includes(keep)) us.value = keep;
      }
      if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
      const rows = d.rows || [];
      m.textContent = rows.length ? `${rows.length.toLocaleString()} entr${rows.length === 1 ? 'y' : 'ies'}${rows.length >= 5000 ? ' (the newest 5,000 - narrow the dates or filters to see older ones)' : ''}.` : 'No activity for these filters.';
      box.innerHTML = rows.length ? `<div class="se-actwrap"><table class="se-act"><thead><tr><th>Time</th><th>User</th><th>Action</th>
        <th>Site / customer</th><th>File / report</th><th>Run</th><th>Result</th><th>Detail</th><th>IP</th></tr></thead><tbody>
        ${rows.map((r) => `<tr>
          <td class="nw">${esc(r.At || '')}</td>
          <td class="nw"><b>${esc(r.UserName || '-')}</b><span class="se-sub">${esc(r.RoleName || '')}</span></td>
          <td>${esc(r.Action || '')}<span class="se-sub">${esc(r.Area || '')}</span></td>
          <td>${esc(r.SiteName || '')}<span class="se-sub">${esc([r.Customer, r.SensorName].filter(Boolean).join(' · '))}</span></td>
          <td>${esc(r.FileName || '')}<span class="se-sub">${esc(r.ReportName || '')}</span></td>
          <td class="nw">${r.AnalysisRunId ? '#' + esc(r.AnalysisRunId) : ''}</td>
          <td class="nw">${result(r.StatusCode)}<span class="se-sub">${r.DurationMs != null ? esc(r.DurationMs) + ' ms' : ''}</span></td>
          <td>${esc(r.Detail || '')}</td>
          <td class="nw">${esc(r.IpAddress || '')}</td></tr>`).join('')}
        </tbody></table></div>` : '';
    } catch (e) {
      m.className = 'se-msg error'; m.textContent = `Activity log not available: ${e.message || e}`; box.innerHTML = '';
    }
  }

  function draw(users) {
    const box = q('[data-se=list]');
    if (!users.length) { box.innerHTML = '<p class="se-intro">No users yet - add the first one above.</p>'; return; }
    box.innerHTML = `<div style="overflow-x:auto"><table data-pager-keep="users"><thead><tr><th>User name</th><th>Name / email</th><th>Role</th>
      <th>Pages and customers (clients)</th><th>Status</th><th>Last sign-in (UTC)</th><th></th></tr></thead><tbody>
      ${users.map((u) => `<tr data-id="${u.AppUserId}" class="${u.IsActive ? '' : 'off'}">
        <td><b>${esc(u.UserName)}</b>${u.MustChangePassword ? '<span class="se-temp" title="Set by an admin - the user must choose their own password at the next sign-in">temporary password</span>' : ''}<span class="se-changed" title="${esc(u.UpdatedBy || u.CreatedBy || '')}">changed ${esc(u.UpdatedAt || u.CreatedAt || '')}</span></td>
        <td><input type="text" data-k="display_name" maxlength="120" placeholder="Name" value="${esc(u.DisplayName || '')}">
          <input type="email" data-k="email" maxlength="254" placeholder="Email" value="${esc(u.Email || '')}" style="margin-top:6px"></td>
        <td>${roleSelect(u.RoleName)}</td>
        <td>${pagesBox(u.AllowedTabs)}${custBox(u.Customers)}<span class="se-all">Admin: every page and all data</span></td>
        <td><span class="se-st ${u.IsActive ? 'on' : 'off'}">${u.IsActive ? 'Active' : 'Inactive'}</span></td>
        <td>${esc(u.LastLoginAt || '-')}</td>
        <td><div class="se-btns"><button type="button" class="secondary" data-act="save">Save</button>
          <button type="button" class="secondary" data-act="pw" title="Set a new password for this user">Password</button>
          ${u.IsActive
            ? '<button type="button" class="secondary se-deact" data-act="active" data-on="0" title="Block sign-in (logical delete): the user and all their history are kept">Deactivate</button>'
            : '<button type="button" class="secondary se-react" data-act="active" data-on="1" title="Allow this user to sign in again">Activate</button>'}</div></td></tr>`).join('')}
      </tbody></table></div>`;
    box.querySelectorAll('tr[data-id]').forEach((tr) => {
      const id = tr.dataset.id;
      wirePages(tr.querySelector('[data-k=pages]'));
      showPages(tr, tr.querySelector('[data-k=role]').value);
      tr.querySelector('[data-k=role]').onchange = (e) => showPages(tr, e.target.value);
      tr.querySelector('[data-act=save]').onclick = () => save(id, tr);
      tr.querySelector('[data-act=pw]').onclick = () => newPassword(id, tr.querySelector('b').textContent);
      const ab = tr.querySelector('[data-act=active]');
      ab.onclick = () => setActive(id, tr.querySelector('b').textContent, ab);
    });
  }

  async function addUser() {
    const btn = q('[data-se=add]');
    const body = {
      user_name: q('#seName').value.trim(), display_name: q('#seDisplay').value.trim(),
      email: q('#seEmail').value.trim(), role: q('#seRole').value, password: q('#sePw').value,
      tabs: pagesOf(q('[data-se=addpagesbox]')),
      customers: custsOf(q('[data-se=addpagesbox]')),
    };
    btn.disabled = true;
    try {
      const d = await call('/api/security/users', body);
      ['#seName', '#seDisplay', '#seEmail', '#sePw'].forEach((s) => { q(s).value = ''; });
      msg(`Added ${d.user.UserName} - they must choose their own password at the first sign-in (${d.user.RoleName}${d.user.RoleName === 'client' ? ': ' + pageNames(d.user.AllowedTabs) + '; ' + custNames(d.user.Customers) : ''}).`, 'ok');
      const ab2 = q('[data-se=addpagesbox]'); ab2.innerHTML = ''; 
      load();
    } catch (e) { msg(`Not added: ${e.message || e}`, 'error'); }
    finally { btn.disabled = false; }
  }

  async function save(id, tr) {
    const v = (k) => tr.querySelector(`[data-k=${k}]`);
    try {
      const d = await call(`/api/security/users/${id}`, {
        role: v('role').value,
        display_name: v('display_name').value, email: v('email').value,
        tabs: v('role').value === 'client' ? pagesOf(v('pages')) : null,
        customers: v('role').value === 'client' ? custsOf(v('customers')) : null,
      });
      msg(`Saved ${d.user.UserName}: ${d.user.RoleName}${d.user.RoleName === 'client' ? ' (' + pageNames(d.user.AllowedTabs) + '; ' + custNames(d.user.Customers) + ')' : ''}, ` +
        `${d.user.IsActive ? 'active' : 'disabled'}. A signed-in user gets the change within 5 minutes.`, 'ok');
      load();
    } catch (e) { msg(`Not saved: ${e.message || e}`, 'error'); load(); }
  }

  // Deactivate = logical delete: IsActive = 0. The row, runs, audit and activity log stay; Activate undoes it.
  let armTimer = null;
  async function setActive(id, name, btn) {
    const on = btn.dataset.on === '1';
    if (!on && !btn.classList.contains('armed')) {        // two clicks, like Reset
      btn.classList.add('armed'); btn.textContent = 'Confirm';
      clearTimeout(armTimer);
      armTimer = setTimeout(() => { btn.classList.remove('armed'); btn.textContent = 'Deactivate'; }, 4000);
      return;
    }
    clearTimeout(armTimer);
    btn.disabled = true;
    try {
      await call(`/api/security/users/${id}`, { active: on });
      msg(on ? `${name} is active again and can sign in.`
             : `${name} is deactivated: they cannot sign in (a signed-in session ends within 5 minutes). Their history is kept - use Activate to undo.`, 'ok');
      load();
    } catch (e) { msg(`${on ? 'Not activated' : 'Not deactivated'}: ${e.message || e}`, 'error'); load(); }
  }

  function custNames(list) {
    return list && list.length ? 'customers ' + list.join(', ') : 'own runs only';
  }

  function pageNames(keys) {
    const all = PAGES();
    if (!keys || keys.length >= all.length) return 'all pages';
    return all.filter((p) => keys.includes(p.key)).map((p) => p.label).join(', ');
  }

  async function newPassword(id, name) {
    const pw = window.prompt(`Temporary password for ${name} (at least ${info ? info.min_password : 10} characters).\n` +
      'They must choose their own password at the next sign-in.');
    if (pw == null) return;
    try {
      await call(`/api/security/users/${id}/password`, { password: pw });
      msg(`Temporary password set for ${name}. They must choose their own password at the next sign-in.`, 'ok');
      load();
    } catch (e) { msg(`Password not changed: ${e.message || e}`, 'error'); }
  }

  window.TAL_security = { build, buildActivity };
  function start() { addTab(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

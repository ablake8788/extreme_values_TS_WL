/*
 * security_admin.js - the Security tab (admins only): the app's users in the database.
 *
 *   Add a user (user name, name, email, role, password, pages), change a user's role, name, email or
 *   pages, disable / enable a user, set a new password.
 *   Pages (clients only): TS Analysis, TS History, WL Analysis, WL History, Summary - tick the TS pages
 *   for a TS client, the WL pages for a WL client, all of them for both.
 *   Roles: admin = everything, client = the analytics and its reports without the admin and
 *   maintenance parts. Server: /api/security/* (routes/security_admin.py, services/user_store.py).
 *
 * The tab button is added after "Analytics TS & WL Summary"; history.js shows the tab.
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

      #securityPanel .se-intro { color: var(--ti-muted, #5d6975); margin: 0 0 12px; }
      #securityPanel table { width: 100%; border-collapse: collapse; font-size: 13px; }
      #securityPanel th, #securityPanel td { padding: 6px 8px; border-bottom: 1px solid var(--ti-line, #d5dbe1); text-align: left; vertical-align: middle; }
      #securityPanel th { font-weight: 600; color: #3a4753; background: #f5f7f9; }
      #securityPanel td input[type=text], #securityPanel td input[type=email], #securityPanel td select { width: 100%; min-width: 90px; height: 30px; }
      #securityPanel tr.off td { color: #8a949d; }
      #securityPanel .se-add { display: grid; grid-template-columns: repeat(5, minmax(120px, 1fr)) auto; gap: 8px; align-items: end; margin: 6px 0 6px; }
      #securityPanel .se-pages { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 12.5px; align-items: center; }
      #securityPanel .se-pages label { display: inline-flex; gap: 4px; align-items: center; white-space: nowrap; font-weight: 400; margin: 0; }
      #securityPanel .se-pages .se-preset { min-height: 28px; padding: 4px 12px; font-size: 12.5px; }
      #securityPanel td .se-pages { min-width: 300px; }
      #securityPanel .se-addpages { margin: 0 0 16px; padding: 8px 10px; border: 1px solid var(--ti-line, #d5dbe1); border-radius: 6px; }
      #securityPanel .se-all { color: #5d6975; font-size: 12.5px; }
      #securityPanel .se-add label { font-size: 12.5px; font-weight: 600; color: #3a4753; display: block; margin-bottom: 4px; }
      #securityPanel .se-add input, #securityPanel .se-add select { width: 100%; height: 34px; }
      #securityPanel .se-btns { display: flex; flex-direction: column; gap: 6px; align-items: stretch; }
      #securityPanel button { height: auto; min-height: 34px; padding: 6px 16px; font-size: 13.5px; white-space: nowrap; line-height: 1.2; }
      #securityPanel .se-btns button { min-width: 72px; }
      #securityPanel td:last-child { min-width: 150px; }
      #securityPanel td input[type=text], #securityPanel td input[type=email] { min-width: 210px !important; display: block; }
      #securityPanel td select { min-width: 96px !important; }
      #securityPanel .se-changed { display: block; font-size: 11.5px; font-weight: 400; color: #8a949d; margin-top: 3px; white-space: nowrap; }
      #securityPanel .se-msg { min-height: 20px; margin: 8px 0; font-size: 13.5px; }
      #securityPanel .se-msg.ok { color: #1d6b37; } #securityPanel .se-msg.error { color: #a1261c; }
      #securityPanel .se-db { font-size: 13.5px; padding: 10px 12px; border-radius: 6px; background: #f3f7fc; border: 1px solid #d8e3f0; margin-bottom: 12px; }
      #securityPanel .se-db.bad { background: #fdf0ef; border-color: #f0c9c4; color: #7c2219; }
      #securityPanel h3 { font-size: 15px; margin: 14px 0 6px; }
      @media (max-width: 900px) { #securityPanel .se-add { grid-template-columns: 1fr 1fr; } }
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
    bar.append(sep, b);
  }

  const PAGES = () => (info && info.client_tabs) || [
    { key: 'analysis', label: 'TS Analysis' }, { key: 'history', label: 'TS History' },
    { key: 'wl_analysis', label: 'WL Analysis' }, { key: 'wl_history', label: 'WL History' },
    { key: 'summary', label: 'Analytics TS & WL Summary' }];
  const PRESETS = { TS: ['analysis', 'history'], WL: ['wl_analysis', 'wl_history'], Both: null };

  function pagesBox(have) {
    const on = new Set(have && have.length ? have : PAGES().map((p) => p.key));
    return `<div class="se-pages" data-k="pages">${PAGES().map((p) =>
      `<label><input type="checkbox" value="${p.key}" ${on.has(p.key) ? 'checked' : ''}> ${esc(p.label)}</label>`).join('')}
      ${Object.keys(PRESETS).map((n) => `<button type="button" class="secondary se-preset" data-preset="${n}" title="Tick the ${n === 'Both' ? 'TS and WL' : n} pages">${n}</button>`).join('')}</div>`;
  }
  function wirePages(box) {
    box.querySelectorAll('[data-preset]').forEach((b) => {
      b.onclick = () => {
        const want = PRESETS[b.dataset.preset];
        const keepSummary = box.querySelector('input[value=summary]').checked;
        box.querySelectorAll('input[type=checkbox]').forEach((c) => {
          c.checked = want ? (want.includes(c.value) || (c.value === 'summary' && keepSummary)) : true;
        });
      };
    });
  }
  const pagesOf = (box) => Array.from(box.querySelectorAll('input[type=checkbox]:checked')).map((c) => c.value);
  function showPages(scope, role) {        // pages only matter for clients
    const box = scope.querySelector('[data-k=pages]');
    const all = scope.querySelector('.se-all');
    if (box) box.style.display = role === 'client' ? '' : 'none';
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
      <h2>Security - users and roles</h2>
      <p class="se-intro"><b>admin</b>: everything, including this tab. <b>client</b>: the analytics and all its reports,
        without the Utility tabs, the live system, the app evaluation / due diligence reports and the database upkeep.
        The users are kept in the history database (ta.AppUser); only password hashes are stored.</p>
      <div class="se-db" data-se="db">Checking the user database...</div>
      <h3>Add a user</h3>
      <div class="se-add">
        <div><label for="seName">User name</label><input id="seName" type="text" maxlength="80" autocomplete="off" spellcheck="false"></div>
        <div><label for="seDisplay">Name</label><input id="seDisplay" type="text" maxlength="120" autocomplete="off"></div>
        <div><label for="seEmail">Email</label><input id="seEmail" type="email" maxlength="254" autocomplete="off"></div>
        <div><label for="seRole">Role</label><select id="seRole"><option value="client" selected>client</option><option value="admin">admin</option></select></div>
        <div><label for="sePw">Password</label><input id="sePw" type="password" maxlength="200" autocomplete="new-password"></div>
        <div><button type="button" data-se="add">Add user</button></div>
      </div>
      <div class="se-addpages" data-se="addpages"><b style="font-size:12.5px">Pages for a client</b>
        <span class="se-all" style="display:none">Admins see every page.</span>
        <div data-se="addpagesbox"></div></div>
      <div data-se="msg" class="se-msg"></div>
      <h3>Users</h3>
      <div data-se="list"></div>`;
    q('[data-se=add]').onclick = addUser;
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
    if (!ab.firstChild) { ab.innerHTML = pagesBox(null); wirePages(ab); }
    db.className = 'se-db';
    db.textContent = `User database ready: ${info.users} user(s). Signed in as ${info.me}. ` +
      `Passwords need at least ${info.min_password} characters. The passwords in config.local.ini keep working as well.`;
    try {
      const d = await call('/api/security/users');
      draw(d.users || []);
    } catch (e) { msg(`Users not loaded: ${e.message || e}`, 'error'); }
  }

  function draw(users) {
    const box = q('[data-se=list]');
    if (!users.length) { box.innerHTML = '<p class="se-intro">No users yet - add the first one above.</p>'; return; }
    box.innerHTML = `<div style="overflow-x:auto"><table><thead><tr><th>User name</th><th>Name / email</th><th>Role</th>
      <th>Pages (clients)</th><th>Active</th><th>Last sign-in (UTC)</th><th></th></tr></thead><tbody>
      ${users.map((u) => `<tr data-id="${u.AppUserId}" class="${u.IsActive ? '' : 'off'}">
        <td><b>${esc(u.UserName)}</b><span class="se-changed" title="${esc(u.UpdatedBy || u.CreatedBy || '')}">changed ${esc(u.UpdatedAt || u.CreatedAt || '')}</span></td>
        <td><input type="text" data-k="display_name" maxlength="120" placeholder="Name" value="${esc(u.DisplayName || '')}">
          <input type="email" data-k="email" maxlength="254" placeholder="Email" value="${esc(u.Email || '')}" style="margin-top:6px"></td>
        <td>${roleSelect(u.RoleName)}</td>
        <td>${pagesBox(u.AllowedTabs)}<span class="se-all">Admin: every page</span></td>
        <td><input type="checkbox" data-k="active" ${u.IsActive ? 'checked' : ''}></td>
        <td>${esc(u.LastLoginAt || '-')}</td>
        <td><div class="se-btns"><button type="button" class="secondary" data-act="save">Save</button>
          <button type="button" class="secondary" data-act="pw">New password</button></div></td></tr>`).join('')}
      </tbody></table></div>`;
    box.querySelectorAll('tr[data-id]').forEach((tr) => {
      const id = tr.dataset.id;
      wirePages(tr.querySelector('[data-k=pages]'));
      showPages(tr, tr.querySelector('[data-k=role]').value);
      tr.querySelector('[data-k=role]').onchange = (e) => showPages(tr, e.target.value);
      tr.querySelector('[data-act=save]').onclick = () => save(id, tr);
      tr.querySelector('[data-act=pw]').onclick = () => newPassword(id, tr.querySelector('b').textContent);
    });
  }

  async function addUser() {
    const btn = q('[data-se=add]');
    const body = {
      user_name: q('#seName').value.trim(), display_name: q('#seDisplay').value.trim(),
      email: q('#seEmail').value.trim(), role: q('#seRole').value, password: q('#sePw').value,
      tabs: pagesOf(q('[data-se=addpagesbox]')),
    };
    btn.disabled = true;
    try {
      const d = await call('/api/security/users', body);
      ['#seName', '#seDisplay', '#seEmail', '#sePw'].forEach((s) => { q(s).value = ''; });
      msg(`Added ${d.user.UserName} (${d.user.RoleName}${d.user.RoleName === 'client' ? ': ' + pageNames(d.user.AllowedTabs) : ''}).`, 'ok');
      load();
    } catch (e) { msg(`Not added: ${e.message || e}`, 'error'); }
    finally { btn.disabled = false; }
  }

  async function save(id, tr) {
    const v = (k) => tr.querySelector(`[data-k=${k}]`);
    try {
      const d = await call(`/api/security/users/${id}`, {
        role: v('role').value, active: v('active').checked,
        display_name: v('display_name').value, email: v('email').value,
        tabs: v('role').value === 'client' ? pagesOf(v('pages')) : null,
      });
      msg(`Saved ${d.user.UserName}: ${d.user.RoleName}${d.user.RoleName === 'client' ? ' (' + pageNames(d.user.AllowedTabs) + ')' : ''}, ` +
        `${d.user.IsActive ? 'active' : 'disabled'}. A signed-in user gets the change within 5 minutes.`, 'ok');
      load();
    } catch (e) { msg(`Not saved: ${e.message || e}`, 'error'); load(); }
  }

  function pageNames(keys) {
    const all = PAGES();
    if (!keys || keys.length >= all.length) return 'all pages';
    return all.filter((p) => keys.includes(p.key)).map((p) => p.label).join(', ');
  }

  async function newPassword(id, name) {
    const pw = window.prompt(`New password for ${name} (at least ${info ? info.min_password : 10} characters):`);
    if (pw == null) return;
    try {
      await call(`/api/security/users/${id}/password`, { password: pw });
      msg(`New password set for ${name}.`, 'ok');
    } catch (e) { msg(`Password not changed: ${e.message || e}`, 'error'); }
  }

  window.TAL_security = { build };
  function start() { addTab(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

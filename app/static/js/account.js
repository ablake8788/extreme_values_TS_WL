/*
 * account.js - the user menu at the top right of every page after sign-in (admins and clients).
 *
 *   icon with the user's initials -> name, role, email
 *     My account         user name, role, last sign-in; clients: their pages and customers (read only);
 *                        own name and email (editable)
 *     Change password    current + new + confirm (database users; shared config.local.ini sign-ins
 *                        are changed on the server)
 *     Log out
 * Server: /api/account (routes/account.py). Not shown inside the WL frames.
 */
(function () {
  'use strict';
  if (window.__talAccount || window.top !== window) return;
  window.__talAccount = true;

  let me = null;
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  async function call(url, body) {
    const opts = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
    const res = await fetch(url, opts);
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    return d;
  }
  function initials(m) {
    const n = String((m && (m.display_name || m.user)) || '?').trim();
    const parts = n.split(/[\s._@-]+/).filter(Boolean);
    return ((parts[0] || '?')[0] + (parts.length > 1 ? parts[parts.length - 1][0] : (parts[0] || '')[1] || '')).toUpperCase();
  }
  const roleName = (r) => ({ admin: 'Admin', client: 'Client', local: 'Local' }[r] || r || '');

  function css() {
    const st = document.createElement('style');
    st.textContent = `
      .tal-logout { display: none !important; }
      #talUser { position: fixed; top: 14px; right: 16px; z-index: 80; font: 14px 'Segoe UI', Arial, sans-serif; }
      #talUser .tu-btn { display: flex; align-items: center; gap: 8px; height: 40px; padding: 0 10px 0 4px; border-radius: 22px;
        border: 1px solid rgba(255,255,255,.35); background: rgba(255,255,255,.10); color: #fff; cursor: pointer; }
      #talUser .tu-btn:hover { background: rgba(255,255,255,.18); }
      #talUser .tu-av { width: 32px; height: 32px; border-radius: 50%; display: grid; place-items: center; background: #fff; color: #2f6fed;
        font: 700 13px 'Segoe UI', Arial, sans-serif; letter-spacing: .3px; }
      #talUser .tu-name { font-weight: 600; max-width: 160px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      #talUser .tu-caret { width: 7px; height: 7px; border-right: 2px solid #fff; border-bottom: 2px solid #fff; transform: rotate(45deg); margin: -3px 2px 0; }
      #talUser .tu-menu { position: absolute; right: 0; top: 48px; width: 260px; background: #fff; color: #1f2a33; border: 1px solid #d5dbe1;
        border-radius: 10px; box-shadow: 0 10px 30px rgba(15,23,42,.18); padding: 6px; display: none; }
      #talUser.open .tu-menu { display: block; }
      #talUser .tu-head { display: flex; gap: 10px; align-items: center; padding: 10px 10px 12px; border-bottom: 1px solid #edf0f3; margin-bottom: 4px; }
      #talUser .tu-head .tu-av { width: 40px; height: 40px; background: #2f6fed; color: #fff; font-size: 15px; }
      #talUser .tu-head b { display: block; font-size: 14.5px; } #talUser .tu-head small { color: #5d6975; font-size: 12.5px; }
      #talUser .tu-role { display: inline-block; margin-top: 3px; font-size: 11px; font-weight: 700; padding: 1px 8px; border-radius: 999px; background: #e4ebf5; color: #2f6fed; }
      #talUser .tu-menu button { display: flex; width: 100%; align-items: center; gap: 10px; height: 38px; padding: 0 10px; border: 0; background: none;
        border-radius: 6px; color: #1f2a33; font: 14px 'Segoe UI', Arial, sans-serif; cursor: pointer; text-align: left; }
      #talUser .tu-menu button:hover { background: #f1f5fb; }
      #talUser .tu-menu .tu-out { color: #b42318; border-top: 1px solid #edf0f3; border-radius: 0 0 6px 6px; margin-top: 4px; }
      #talUser .tu-ico { width: 18px; text-align: center; color: #5d6975; }
      .tu-mask { position: fixed; inset: 0; background: rgba(15,23,42,.45); z-index: 90; display: grid; place-items: center; }
      .tu-dlg { width: min(560px, 94vw); max-height: 90vh; overflow: auto; background: #fff; border-radius: 12px; box-shadow: 0 20px 50px rgba(15,23,42,.3);
        font: 14px 'Segoe UI', Arial, sans-serif; color: #1f2a33; }
      .tu-dlg header { display: flex; align-items: center; justify-content: space-between; padding: 16px 20px; border-bottom: 1px solid #edf0f3; }
      .tu-dlg header h3 { margin: 0; font-size: 18px; }
      .tu-dlg header button { border: 0; background: none; font-size: 22px; cursor: pointer; color: #5d6975; }
      .tu-dlg section { padding: 14px 20px; border-bottom: 1px solid #f1f3f5; }
      .tu-dlg section:last-child { border-bottom: 0; }
      .tu-dlg h4 { margin: 0 0 10px; font-size: 14px; color: #7b5cf0; text-transform: uppercase; letter-spacing: .4px; }
      .tu-dlg .tu-grid { display: grid; grid-template-columns: 130px 1fr; gap: 6px 12px; font-size: 13.5px; }
      .tu-dlg .tu-grid span { color: #5d6975; }
      .tu-dlg label { display: block; font-size: 12.5px; font-weight: 700; color: #3a4753; margin: 10px 0 4px; }
      .tu-dlg input { width: 100%; height: 38px; padding: 0 10px; border: 1px solid #d5dbe1; border-radius: 6px; font: inherit; box-sizing: border-box; }
      .tu-dlg input:focus { outline: none; border-color: #2f6fed; box-shadow: 0 0 0 3px rgba(47,111,237,.18); }
      .tu-dlg .tu-row { display: flex; gap: 10px; align-items: center; margin-top: 12px; }
      .tu-dlg .tu-save { height: 38px; padding: 0 18px; border: 0; border-radius: 6px; background: #2f6fed; color: #fff; font: 600 14px 'Segoe UI', Arial, sans-serif; cursor: pointer; }
      .tu-dlg .tu-save:disabled { opacity: .5; cursor: default; }
      .tu-dlg .tu-msg { font-size: 13px; } .tu-dlg .tu-msg.ok { color: #1d6b37; } .tu-dlg .tu-msg.err { color: #a1261c; }
      .tu-dlg .tu-note { font-size: 13px; color: #5d6975; background: #f5f8fd; border: 1px solid #d8e3f0; border-radius: 6px; padding: 10px 12px; }
      .tu-dlg .tu-hint { font-size: 12px; color: #5d6975; margin-top: 4px; }`;
    document.head.appendChild(st);
  }

  function logout() {
    const f = document.querySelector('form.tal-logout');
    if (f) { f.submit(); return; }
    const x = document.createElement('form'); x.method = 'post'; x.action = '/logout'; document.body.appendChild(x); x.submit();
  }

  function menu() {
    const box = document.createElement('div');
    box.id = 'talUser';
    box.innerHTML = `<button type="button" class="tu-btn" aria-haspopup="true" aria-expanded="false" title="Your account">
        <span class="tu-av"></span><span class="tu-name"></span><span class="tu-caret"></span></button>
      <div class="tu-menu" role="menu">
        <div class="tu-head"><span class="tu-av"></span><div><b class="tu-full"></b><small class="tu-mail"></small><br><span class="tu-role"></span></div></div>
        <button type="button" data-act="account" role="menuitem"><span class="tu-ico">&#9881;</span>My account &amp; settings</button>
        <button type="button" data-act="password" role="menuitem"><span class="tu-ico">&#128274;</span>Change password</button>
        <button type="button" data-act="out" class="tu-out" role="menuitem"><span class="tu-ico">&#10162;</span>Log out</button>
      </div>`;
    document.body.appendChild(box);
    const btn = box.querySelector('.tu-btn');
    btn.onclick = (e) => { e.stopPropagation(); box.classList.toggle('open'); btn.setAttribute('aria-expanded', String(box.classList.contains('open'))); };
    document.addEventListener('click', (e) => { if (!box.contains(e.target)) box.classList.remove('open'); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') box.classList.remove('open'); });
    box.querySelector('[data-act=account]').onclick = () => { box.classList.remove('open'); dialog('account'); };
    box.querySelector('[data-act=password]').onclick = () => { box.classList.remove('open'); dialog('password'); };
    box.querySelector('[data-act=out]').onclick = logout;
    paint();
  }

  function paint() {
    const box = document.getElementById('talUser');
    if (!box || !me) return;
    box.querySelectorAll('.tu-av').forEach((a) => { a.textContent = initials(me); });
    box.querySelector('.tu-name').textContent = me.display_name || me.user;
    box.querySelector('.tu-full').textContent = me.display_name || me.user;
    box.querySelector('.tu-mail').textContent = me.email || (me.display_name ? me.user : '');
    box.querySelector('.tu-role').textContent = roleName(me.role);
  }

  function dialog(focus) {
    const old = document.querySelector('.tu-mask');
    if (old) old.remove();
    const m = me || {};
    const mask = document.createElement('div');
    mask.className = 'tu-mask';
    const clientInfo = m.role === 'client'
      ? `<span>Pages</span><div>${esc((m.pages || []).join(', ') || '-')}</div>
         <span>Customers</span><div>${esc((m.customers || []).join(', ') || 'only runs you saved yourself')}</div>` : '';
    mask.innerHTML = `<div class="tu-dlg" role="dialog" aria-modal="true" aria-label="My account">
      <header><h3>My account</h3><button type="button" data-x aria-label="Close">&times;</button></header>
      <section><h4>Account</h4><div class="tu-grid">
        <span>User name</span><div><b>${esc(m.user)}</b></div>
        <span>Role</span><div>${esc(roleName(m.role))}</div>
        ${m.last_login ? `<span>Last sign-in</span><div>${esc(m.last_login)} (UTC)</div>` : ''}
        ${clientInfo}</div>
        ${m.role === 'client' ? '<div class="tu-hint" style="margin-top:8px">Pages and customers are set by your administrator.</div>' : ''}</section>
      ${m.account ? `<section><h4>Name and email</h4>
        <label for="tuName">Name</label><input id="tuName" maxlength="120" value="${esc(m.display_name || '')}" autocomplete="name">
        <label for="tuMail">Email</label><input id="tuMail" type="email" maxlength="254" value="${esc(m.email || '')}" autocomplete="email">
        <div class="tu-row"><button type="button" class="tu-save" data-save="info">Save</button><span class="tu-msg" data-msg="info"></span></div></section>` : ''}
      <section id="tuPw"><h4>Change password</h4>
        ${m.account ? `<label for="tuCur">Current password</label><input id="tuCur" type="password" autocomplete="current-password">
        <label for="tuNew">New password</label><input id="tuNew" type="password" autocomplete="new-password">
        <div class="tu-hint">At least ${esc(m.min_password || 10)} characters, different from the current one.</div>
        <label for="tuNew2">New password again</label><input id="tuNew2" type="password" autocomplete="new-password">
        <div class="tu-row"><button type="button" class="tu-save" data-save="pw">Change password</button><span class="tu-msg" data-msg="pw"></span></div>`
        : `<div class="tu-note">${esc(m.note || 'This sign-in has no personal account.')}</div>`}
      </section></div>`;
    document.body.appendChild(mask);
    const close = () => mask.remove();
    mask.querySelector('[data-x]').onclick = close;
    mask.addEventListener('click', (e) => { if (e.target === mask) close(); });
    mask.addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
    const msg = (k, t, ok) => { const el = mask.querySelector(`[data-msg=${k}]`); el.className = 'tu-msg ' + (ok ? 'ok' : 'err'); el.textContent = t; };
    const info = mask.querySelector('[data-save=info]');
    if (info) info.onclick = async () => {
      info.disabled = true;
      try {
        const d = await call('/api/account', { display_name: mask.querySelector('#tuName').value, email: mask.querySelector('#tuMail').value });
        me.display_name = d.display_name; me.email = d.email; paint(); msg('info', 'Saved.', true);
      } catch (e) { msg('info', e.message || String(e)); } finally { info.disabled = false; }
    };
    const pw = mask.querySelector('[data-save=pw]');
    if (pw) pw.onclick = async () => {
      const cur = mask.querySelector('#tuCur').value, n1 = mask.querySelector('#tuNew').value, n2 = mask.querySelector('#tuNew2').value;
      if (!cur || !n1) { msg('pw', 'Fill in the current and the new password.'); return; }
      if (n1 !== n2) { msg('pw', 'The new password and its confirmation are not the same.'); return; }
      pw.disabled = true;
      try {
        await call('/api/account/password', { current: cur, new: n1, confirm: n2 });
        ['#tuCur', '#tuNew', '#tuNew2'].forEach((s) => { mask.querySelector(s).value = ''; });
        msg('pw', 'Password changed. Use the new password next time you sign in.', true);
      } catch (e) { msg('pw', e.message || String(e)); } finally { pw.disabled = false; }
    };
    const first = focus === 'password' ? (mask.querySelector('#tuCur') || mask.querySelector('#tuPw')) : mask.querySelector('#tuName');
    if (focus === 'password') mask.querySelector('#tuPw').scrollIntoView({ block: 'nearest' });
    if (first && first.focus) first.focus();
  }

  async function start() {
    try { me = await call('/api/account'); } catch (e) { return; }      // not signed in / local: no menu
    css();
    menu();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

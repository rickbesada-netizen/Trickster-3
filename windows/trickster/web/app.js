'use strict';
const $ = id => document.getElementById(id);
/** Builds an element. Text is always set as text, so a profile's name can never run as code. */
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (k === 'value' || k === 'checked' || k === 'disabled') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat().filter(x => x != null && x !== false).map(x => x.nodeType ? x : document.createTextNode(String(x))));
  return el;
}
async function call(name, args) {
  const r = await window.pywebview.api.call(name, args || {});
  if (r && r.error) throw new Error(r.error);
  return r && r.ok;
}

let info = {}, data = { profiles: [], open: [] }, view = { kind: 'all' }, sort = { key: 'number', down: false };
let picked = new Set(), shown = [], drawn = 0, opening = new Set();
const PAGE = 120;

// ---- status line ----
function status(text, kind) { $('status').textContent = text; $('status').title = text; $('dot').className = 'dot ' + (kind || ''); }
async function run(busy, work, done, popup) {
  status(busy, 'busy');
  try { const r = await work(); status(typeof done === 'function' ? done(r) : done || 'Done.', 'ok'); return r; }
  catch (e) {
    status(e.message, 'bad');
    // Things the person is waiting on (opening a profile) also show the reason in a
    // pop-up: the status line at the bottom is easy to miss.
    if (popup) modal({ title: popup, text: e.message, acts: [{ label: 'OK', main: true, run: () => {} }] });
    return undefined;
  }
}

// ---- pop-ups ----
let closeMenu = () => {};
function modal({ title, text, body, acts, big, wide }) {
  closeMenu();
  const before = document.activeElement, note = h('p', { class: 'note bad', role: 'alert' });
  const box = h('form', { class: 'modal' + (big ? ' big' : ''), role: 'dialog', 'aria-modal': 'true', 'aria-label': title }, h('h2', {}, title), text && h('p', {}, text), body, note);
  const over = h('div', { class: 'over' }, box);
  const close = () => { over.remove(); removeEventListener('keydown', key, true); if (before && before.isConnected) before.focus(); };
  const key = e => {
    if (over !== $('layer').lastElementChild) return;
    if (e.key === 'Escape') { e.preventDefault(); close(); }
    if (e.key === 'Tab') {
      const f = [...box.querySelectorAll('button,input,select,textarea')].filter(x => !x.disabled && x.offsetParent);
      if (!f.length) return;
      const i = f.indexOf(document.activeElement), n = e.shiftKey ? (i <= 0 ? f.length - 1 : i - 1) : (i === f.length - 1 ? 0 : i + 1);
      e.preventDefault(); f[n].focus();
    }
  };
  const row = h('div', { class: 'acts' }, (acts || [{ label: 'Close' }]).map(a => h('button', { type: a.main ? 'submit' : 'button', class: 'btn ' + (a.main ? 'primary ' : '') + (a.danger ? 'danger' : ''), onclick: a.main ? null : () => a.run ? a.run(api) : close() }, a.label)));
  const main = (acts || []).find(a => a.main), api = { close, box, say: t => { note.textContent = t; }, get: n => box.elements[n].value };
  box.addEventListener('submit', async e => {
    e.preventDefault(); if (!main) return;
    const b = row.querySelector('[type=submit]'); b.disabled = true; note.textContent = '';
    try { if (await main.run(api) !== false) close(); } catch (err) { note.textContent = err.message; } finally { b.disabled = false; }
  });
  box.append(row); $('layer').append(over); addEventListener('keydown', key, true);
  const first = box.querySelector('input,textarea,select') || row.lastElementChild; first && (first.focus(), first.select && first.select());
  return api;
}
const field = (label, name, value, extra) => h('label', { class: 'field' }, h('span', {}, label), h('input', { class: 'input', name, value: value ?? '', autocomplete: 'off', spellcheck: 'false', ...extra }));
const ask = (title, label, value, save, text) => modal({ title, text, body: field(label, 'v', value), acts: [{ label: 'Cancel' }, { label: 'Save', main: true, run: async m => { await save(m.get('v')); await refresh(); } }] });
const confirmBox = (title, text, label, yes, danger) => modal({ title, text, acts: [{ label: 'Cancel' }, { label, main: !danger, danger, run: danger ? async m => { try { await yes(); m.close(); } catch (e) { m.say(e.message); } } : yes }] });

function menu(at, items) {
  closeMenu();
  const box = h('div', { class: 'menu', role: 'menu' }, items.map(i => i === '-' ? h('hr') : h('button', { role: 'menuitem', class: i.bad ? 'bad' : '', onclick: () => { closeMenu(); i.run(); } }, i.label)));
  document.body.append(box);
  const r = at.getBoundingClientRect(), w = box.offsetWidth, t = box.offsetHeight;
  box.style.left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8)) + 'px';
  box.style.top = Math.max(8, r.bottom + t + 8 > innerHeight ? Math.min(r.top - t - 4, innerHeight - t - 8) : r.bottom + 4) + 'px';
  const away = e => { if (!box.contains(e.target)) closeMenu(); };
  const keys = e => {
    const b = [...box.querySelectorAll('button')], i = b.indexOf(document.activeElement);
    if (e.key === 'Escape') { closeMenu(); at.focus(); }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); b[(i + (e.key === 'ArrowDown' ? 1 : -1) + b.length) % b.length].focus(); }
  };
  closeMenu = () => { box.remove(); removeEventListener('mousedown', away, true); removeEventListener('keydown', keys, true); closeMenu = () => {}; };
  addEventListener('mousedown', away, true); addEventListener('keydown', keys, true); box.querySelector('button').focus();
}

// ---- looks ----
function applyLook() {
  const t = info.themes[info.theme];
  for (const [k, v] of Object.entries(t)) if (typeof v === 'string' && v[0] === '#') document.documentElement.style.setProperty('--' + k, v);
  document.documentElement.style.colorScheme = t.light ? 'light' : 'dark';
}
function looks() {
  const body = h('div');
  const m = modal({ title: 'Appearance', text: 'Any colour works with any layout.', body, big: true });
  const draw = () => body.replaceChildren(h('h3', {}, 'Colours'), h('div', { class: 'looks' }, Object.entries(info.themes).map(([k, t]) => h('button', { type: 'button', class: 'look' + (k === info.theme ? ' on' : ''), 'aria-pressed': String(k === info.theme), onclick: () => set(k, info.layout) },
      h('span', { class: 'sw' }, ['bg', 'raised', 'accent', 'text'].map(c => h('i', { style: 'background:' + t[c] }))), t.name))),
    h('h3', {}, 'Layout'), h('div', { class: 'looks' }, Object.entries(info.layouts).map(([k, n]) => h('button', { type: 'button', class: 'look' + (k === info.layout ? ' on' : ''), 'aria-pressed': String(k === info.layout), onclick: () => set(info.theme, k) }, n))));
  async function set(theme, layout) { try { await call('look', { theme, layout }); info.theme = theme; info.layout = layout; applyLook(); draw(); draw_list(); } catch (e) { m.say(e.message); } }
  draw();
}

// ---- side menu ----
function side() {
  const item = (label, on, run, n) => h('button', { class: 'item' + (on ? ' on' : ''), 'aria-current': on ? 'page' : null, onclick: run }, h('span', {}, label), n != null && h('span', { class: 'n' }, n));
  const go = v => () => { view = v; picked.clear(); side(); draw_list(); };
  const groups = {}, all = data.profiles; all.forEach(p => { groups[p.group] = (groups[p.group] || 0) + 1; });
  const clients = new Set(all.map(p => p.client).filter(Boolean)), top = $('side').scrollTop;
  $('side').replaceChildren(
    h('div', { class: 'brand' }, h('span', { class: 'glyph' }), 'Trickster 3'),
    h('div', { class: 'label', style: 'margin-top:0' }, 'Browser profile'),
    item('Profile List', view.kind === 'all', go({ kind: 'all' })), item('Proxy manager', false, () => proxyManager([])), item('Clients', view.kind === 'client', clientPicker, clients.size), item('Health & Backups', false, health), item('Fleet Schedule', false, fleetSchedule), item('Website Scheduler', false, websiteScheduler), item('Android Emulator', false, androidHub), item('My Computers', false, computersHub), item('Managed accounts', false, managedHub), item('Profile Task Manager', false, tasksHub), item('Auto Sign-In', false, autosigninHub), item('Team', false, teamHub),
    h('div', { class: 'label' }, 'Groups'),
    item('All Profiles', view.kind === 'all', go({ kind: 'all' }), all.length), item('Needs attention', view.kind === 'attention', go({ kind: 'attention' }), all.filter(p => p.attention).length),
    ...Object.keys(groups).sort((a, b) => a.localeCompare(b)).map(g => item(g, view.kind === 'group' && view.value === g, go({ kind: 'group', value: g }), groups[g])),
    h('div', { class: 'label' }, 'System'),
    item('Appearance', false, looks), item('App PIN', false, pin), item('API', false, apiBox), item('Check for Updates', false, () => updates(true)), item('Open Folder', false, () => run('Opening…', () => call('folder'), 'Opened your profiles folder.')), item('Classic window', false, classic),
    h('div', { class: 'label' }, 'Cloud sync'),
    h('div', { class: 'account' }, data.email ? [h('div', { class: 'who' }, data.email), h('button', { class: 'btn primary small', onclick: pull }, 'Pull profiles'), h('button', { class: 'btn small', onclick: signOut }, 'Sign out')]
      : h('button', { class: 'btn primary small', onclick: signIn }, 'Sign in')),
    h('div', { class: 'shield' }, '🛡 StrictBlocker filter: always on'));
  $('side').scrollTop = top;
}
// ---- Android Emulator: Google's official emulator, as in Trickster 2 ----
function androidHub() {
  const list = h('div', { class: 'fleet-rows' }), say = h('p', { class: 'note' }, 'Loading…'), warn = h('p', { class: 'note bad', hidden: true });
  const name = h('input', { type: 'text', maxlength: 40, placeholder: 'Phone name (optional)', onkeydown: e => { if (e.key === 'Enter') { e.preventDefault(); make.click(); } } });
  const make = h('button', { type: 'button', class: 'btn primary', onclick: () => act(() => call('android_create', { name: name.value }), () => { name.value = ''; }) }, '+ New phone');
  const studio = h('button', { type: 'button', class: 'btn', hidden: true, onclick: () => call('android_studio') }, 'Get Android Studio');
  const advanced = h('button', { type: 'button', class: 'btn', onclick: createAvd }, 'Create custom emulator');
  const m = modal({ title: 'Android Emulator', big: true,
    text: "Google's official Android Emulator. Make as many phones as you like; each has its own apps and sign-ins. They aren't linked to any profile.",
    body: h('div', {}, warn, h('div', { class: 'android-new' }, name, make), say, list),
    acts: [{ label: 'Refresh', run: () => { draw(); return false; } }, { label: 'Close', main: true, run: () => {} }] });
  m.box.querySelector('.acts')?.prepend(studio, advanced);
  let timer = null;
  async function act(work, after) {
    try { const r = await work(); if (r) say.textContent = r; if (after) after(); } catch (e) { say.textContent = e.message; }
    draw();
  }
  async function draw() {
    if (!m.box.isConnected) { clearTimeout(timer); return; }
    let s;
    try { s = await call('android_status'); } catch (e) { say.textContent = e.message; return; }
    const job = s.job || {};
    say.textContent = job.running || job.message ? job.message : (s.message || '');
    warn.hidden = !s.accel_warning; warn.textContent = s.accel_warning || '';
    studio.hidden = !!s.installed;
    make.disabled = !!job.running || !s.installed;
    advanced.disabled = !!job.running;
    make.textContent = s.template ? `+ New phone (copy of ${s.template})` : '+ New phone';
    list.replaceChildren(...(s.phones || []).map(ph => h('div', { class: 'fleet-row' },
      h('b', {}, '📱 ' + ph.name), ph.template ? h('span', { class: 'badge' }, 'Template') : '',
      h('span', {}, ph.running ? 'On' : 'Off'),
      ph.running
        ? h('button', { type: 'button', class: 'btn small', onclick: () => act(() => call('android_stop', { name: ph.name })) }, 'Turn off')
        : [h('button', { type: 'button', class: 'btn primary small', onclick: () => act(() => call('android_start', { name: ph.name })) }, 'Start'),
           h('button', { type: 'button', class: 'btn small', title: 'A new phone with the same apps', onclick: () => act(() => call('android_copy', { name: ph.name })) }, 'Copy'),
           h('button', { type: 'button', class: 'btn small', title: ph.template ? 'Stop making new phones from this one' : 'New phones will be copies of this one, with its apps',
             onclick: () => act(() => call('android_template', { name: ph.template ? '' : ph.name })) }, ph.template ? 'Not template' : 'Make template'),
           h('button', { type: 'button', class: 'btn small', onclick: () => confirmBox('Delete phone?', `Delete ${ph.name}? Its apps, sign-ins and files are removed for good.`, 'Delete', () => act(() => call('android_delete', { name: ph.name })), true) }, 'Delete')])));
    clearTimeout(timer);
    timer = setTimeout(draw, job.running ? 1500 : 5000);
  }
  function createAvd() {
    modal({ title: 'Create Android emulator', text: 'The Android SDK system image must already be installed in Android Studio > SDK Manager.', body: h('div', {},
      field('Emulator name', 'name', 'Trickster_Pixel_API_35'), field('Installed system image package', 'image', 'system-images;android-35;google_apis;x86_64'), field('Android Studio device ID', 'device', 'pixel_8')),
      acts: [{ label: 'Cancel' }, { label: 'Create', main: true, run: async x => {
        await call('emulator_create', { name: x.get('name'), system_image: x.get('image'), device: x.get('device') }); await draw(); status('Android emulator created.', 'ok');
      } }] });
  }
  draw();
}
// ---- Managed accounts: track the client accounts you run (shared with Trickster 2) ----
const PLATFORMS = ['YouTube', 'Instagram', 'TikTok', 'X', 'Facebook', 'Other'];
const TWOFA = { authenticator: 'Authenticator app (you hold it)', client_phone: "Client's phone", sms: 'SMS', none: 'No 2FA', unknown: 'Not set yet' };
const MSTATUS = { active: 'Active', needs_signin: 'Needs sign-in', paused: 'Paused' };
function pickField(label, name, value, options) {
  const sel = h('select', { class: 'input', name }, Object.entries(options).map(([v, t]) => h('option', { value: v, selected: v === value ? '' : null }, t)));
  return h('label', { class: 'field' }, h('span', {}, label), sel);
}
function checkField(label, name, on) {
  return h('label', { class: 'field row-check' }, h('input', { type: 'checkbox', name, checked: on ? '' : null }), h('span', {}, label));
}
function managedForm(a, onSave) {
  const platOpts = Object.fromEntries(PLATFORMS.map(x => [x, x]));
  modal({ title: a.id ? 'Edit account' : 'Add managed account', big: true,
    text: "One row per client account you run. Don't store passwords or backup codes here \u2014 keep those in your authenticator.",
    body: h('div', {},
      field('Client', 'client', a.client || ''),
      pickField('Platform', 'platform', a.platform || 'YouTube', platOpts),
      field('Trickster profile (NO. or name)', 'profile_ref', a.profile_ref || ''),
      pickField('2-step verification', 'twofa', a.twofa || 'unknown', TWOFA),
      checkField("Client's own email is a recovery option", 'recovery', a.recovery_email_client),
      pickField('Status', 'status', a.status || 'active', MSTATUS),
      field('Taken on', 'taken_on', (a.taken_on || '').slice(0, 10), { type: 'date' }),
      field('Notes', 'notes', a.notes || '')),
    acts: [{ label: 'Cancel' }, { label: a.id ? 'Save' : 'Add', main: true, run: async m => {
      const fields = { client: m.get('client'), platform: m.get('platform'), profile_ref: m.get('profile_ref'),
        twofa: m.get('twofa'), recovery_email_client: m.box.elements.recovery.checked, status: m.get('status'),
        taken_on: m.get('taken_on'), notes: m.get('notes') };
      if (a.id) await call('managed_update', { id: a.id, fields }); else await call('managed_add', { fields });
      await onSave();
    } }] });
}
function managedHub() {
  const body = h('div'), say = h('p', { class: 'note' }, 'Loading\u2026');
  const m = modal({ title: 'Managed accounts', big: true,
    text: 'The client accounts you run, shared with Trickster 2 and across your computers. A quick place to see how each one is secured and which need attention.',
    body: h('div', {}, say, body),
    acts: [{ label: '+ Add account', run: () => { managedForm({}, draw); return false; } }, { label: 'Close', main: true, run: () => {} }] });
  const act = async work => { try { await work(); } catch (e) { say.textContent = e.message; } draw(); };
  async function draw() {
    if (!m.box.isConnected) return;
    let s;
    try { s = await call('managed'); } catch (e) { say.textContent = e.message; return; }
    const rows = s.accounts;
    say.textContent = rows.length ? '' : 'No accounts yet. Add one as you take on clients.';
    const warn = t => t === 'needs_signin' ? ' warn' : '';
    body.replaceChildren(...rows.map(a => h('div', { class: 'fleet-row' + warn(a.status) },
      h('div', { style: 'flex:1' },
        h('b', {}, a.client + ' \u2014 ' + (a.platform || '?')),
        h('div', { class: 'tiny' }, [TWOFA[a.twofa] || a.twofa,
          a.profile_ref && ('profile ' + a.profile_ref),
          a.recovery_email_client ? 'client email recovery \u2713' : 'no client recovery \u26a0',
          MSTATUS[a.status] || a.status, a.notes].filter(Boolean).join(' \u00b7 '))),
      h('button', { type: 'button', class: 'btn small', onclick: () => managedForm(a, draw) }, 'Edit'),
      h('button', { type: 'button', class: 'btn small', onclick: () => confirmBox('Remove account?', `Stop tracking ${a.client}'s ${a.platform}? This only removes the note here; the account itself is untouched.`, 'Remove', () => act(() => call('managed_delete', { id: a.id })), true) }, 'Remove'))));
  }
  draw();
}
// ---- Auto Sign-In: stay signed in to YOUR OWN sites after one login.
// Never logs in to third-party sites (Google/Instagram/etc.); stores no passwords. ----
function autosigninForm(site, onSave) {
  site = site || {};
  modal({ title: site.id ? 'Edit site' : 'Add a site', big: true,
    text: 'A website you own and control (where you run the login). Register this redirect URL with your provider: http://127.0.0.1:8731/callback',
    body: h('div', {},
      field('Name', 'name', site.name || ''),
      field('Website URL (https)', 'url', site.url || ''),
      field('Login provider', 'provider', site.provider || ''),
      field('Client ID', 'client_id', site.client_id || ''),
      field('Client secret (optional, stored encrypted)', 'client_secret', '', { type: 'password' }),
      field('Authorize endpoint', 'authorize_endpoint', site.authorize_endpoint || ''),
      field('Token endpoint', 'token_endpoint', site.token_endpoint || ''),
      field('Userinfo endpoint (optional)', 'userinfo_endpoint', site.userinfo_endpoint || ''),
      field('Revoke endpoint (optional)', 'revoke_endpoint', site.revoke_endpoint || ''),
      field('Scopes', 'scopes', site.scopes || 'openid profile offline_access'),
      field('Access-token life (sec)', 'access_token_lifetime', site.access_token_lifetime || 3600, { type: 'number' }),
      field('Refresh-token life (sec)', 'refresh_token_lifetime', site.refresh_token_lifetime || 1209600, { type: 'number' }),
      field('Max session (sec)', 'max_session_seconds', site.max_session_seconds || 2592000, { type: 'number' })),
    acts: [{ label: 'Cancel' }, { label: site.id ? 'Save' : 'Add', main: true, run: async m => {
      const fields = { id: site.id || undefined, name: m.get('name'), url: m.get('url'),
        provider: m.get('provider'), client_id: m.get('client_id'),
        authorize_endpoint: m.get('authorize_endpoint'), token_endpoint: m.get('token_endpoint'),
        userinfo_endpoint: m.get('userinfo_endpoint'), revoke_endpoint: m.get('revoke_endpoint'),
        scopes: m.get('scopes'), access_token_lifetime: +m.get('access_token_lifetime') || 3600,
        refresh_token_lifetime: +m.get('refresh_token_lifetime') || 1209600,
        max_session_seconds: +m.get('max_session_seconds') || 2592000 };
      const secret = m.get('client_secret'); if (secret) fields.client_secret = secret;
      const r = await call('autosignin_save_site', { fields });
      if (!r.ok) { alert(r.message || 'Could not save.'); return false; }
      await onSave();
    } }] });
}
function autosigninHub() {
  const body = h('div'), say = h('p', { class: 'note' }, 'Loading\u2026');
  const m = modal({ title: 'Auto Sign-In', big: true,
    text: 'Stay signed in to your own websites after one login \u2014 skip the password on later visits. It never logs in to Google, Instagram, TikTok or other third-party sites for you, and stores no passwords.',
    body: h('div', {}, say, body),
    acts: [
      { label: '+ Add a site', run: () => { autosigninForm({}, draw); return false; } },
      { label: 'Import', run: () => { importAutosignin(draw); return false; } },
      { label: 'Export', run: async () => { const r = await call('autosignin_export'); showExport(r.json || ''); return false; } },
      { label: 'Close', main: true, run: () => {} }] });
  const act = async work => { try { await work(); } catch (e) { say.textContent = e.message; } draw(); };
  async function draw() {
    if (!m.box.isConnected) return;
    let s, sess;
    try { s = await call('autosignin_sites'); sess = await call('autosignin_sessions'); }
    catch (e) { say.textContent = e.message; return; }
    const sites = (s && s.sites) || [], sessions = (sess && sess.sessions) || [];
    say.textContent = sites.length ? '' : 'No sites yet. Click \u201c+ Add a site\u201d to register one of your own websites.';
    body.replaceChildren(...sites.map(site => {
      const mine = sessions.filter(x => x.site_id === site.id);
      const sessEls = mine.length ? mine.map(x => h('div', { class: 'fleet-row' + (x.label === 'needs login' ? ' warn' : '') },
        h('div', { style: 'flex:1' }, h('b', {}, x.subject || 'session'), h('span', { class: 'tiny' }, '  ' + x.label)),
        h('button', { type: 'button', class: 'btn small', onclick: () => act(() => call('autosignin_renew', { session_id: x.id, site_id: site.id })) }, 'Renew'),
        h('button', { type: 'button', class: 'btn small', onclick: () => act(() => call('autosignin_revoke', { session_id: x.id, site_id: site.id })) }, 'Revoke')))
        : [h('div', { class: 'tiny' }, 'No active session yet \u2014 click \u201cLog in\u201d.')];
      return h('div', { class: 'fleet-row', style: 'flex-direction:column;align-items:stretch' },
        h('div', { style: 'display:flex;gap:8px;align-items:flex-start' },
          h('div', { style: 'flex:1' }, h('b', {}, site.name), h('div', { class: 'tiny' },
            [site.url, 'provider: ' + (site.provider || '\u2014'), site.configured ? 'config ready' : 'needs client ID + endpoints'].join(' \u00b7 '))),
          h('button', { type: 'button', class: 'btn small primary', onclick: () => act(async () => { say.textContent = 'Opening your browser to sign in\u2026'; const r = await call('autosignin_login', { site_id: site.id }); if (!r.ok) alert(r.message || 'Login did not complete.'); }) }, 'Log in'),
          h('button', { type: 'button', class: 'btn small', onclick: () => autosigninForm(site, draw) }, 'Edit'),
          h('button', { type: 'button', class: 'btn small', onclick: () => confirmBox('Remove site?', `Remove ${site.name}? This forgets its saved sessions here; your account itself is untouched.`, 'Remove', () => act(() => call('autosignin_delete_site', { site_id: site.id })), true) }, 'Delete')),
        h('div', { style: 'margin-top:6px' }, ...sessEls));
    }));
  }
  draw();
}
function importAutosignin(onDone) {
  const area = h('textarea', { class: 'input', rows: '12', style: 'width:100%;font-family:monospace' });
  modal({ title: 'Import Auto Sign-In config', big: true, body: area,
    acts: [{ label: 'Cancel' }, { label: 'Import', main: true, run: async () => {
      const r = await call('autosignin_import', { text: area.value });
      if (!r.ok) { alert(r.message || 'Import failed.'); return false; }
      await onDone();
    } }] });
}

// ---- Profile Task Manager: to-do items for profiles. Scheduling is reminders; opening a URL is manual + confirmed. ----
const TASK_TYPES = { open_url: 'Open website', availability_check: 'Availability check', site_test: 'Test my own site', reminder: 'Reminder only' };
const TASK_PRIOS = { high: 'High', normal: 'Normal', low: 'Low' };
const TASK_STATES = { pending: 'Pending', ready: 'Ready', running: 'Running', paused: 'Paused', completed: 'Completed', failed: 'Failed', cancelled: 'Cancelled' };
const SCHED_MODES = { none: 'No schedule', once: 'Once (on a date)', daily: 'Every day', weekly: 'Every week', monthly: 'Every month' };
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

function resolveProfiles(textValue) {
  // turn "1, 5, 20-25, SomeName" into profile ids, using the loaded profile list
  const ids = new Set();
  String(textValue || '').split(',').map(x => x.trim()).filter(Boolean).forEach(tok => {
    const range = tok.match(/^(\d+)\s*-\s*(\d+)$/);
    if (range) { const a = +range[1], b = +range[2]; data.profiles.forEach(p => { if (p.number >= Math.min(a, b) && p.number <= Math.max(a, b)) ids.add(p.id); }); return; }
    if (/^\d+$/.test(tok)) { const p = data.profiles.find(p => p.number === +tok); if (p) ids.add(p.id); return; }
    const byName = data.profiles.find(p => (p.name || '').toLowerCase() === tok.toLowerCase());
    if (byName) ids.add(byName.id);
  });
  return [...ids];
}
function profilesToText(ids) {
  return (ids || []).map(id => { const p = data.profiles.find(p => p.id === id); return p ? p.number : null; }).filter(x => x != null).sort((a, b) => a - b).join(', ');
}

function taskForm(task, onSave) {
  task = task || {};
  const sch = task.schedule || {};
  const typeSel = h('select', { class: 'input', name: 'type' }, Object.entries(TASK_TYPES).map(([v, t]) => h('option', { value: v, selected: v === (task.type || 'open_url') ? '' : null }, t)));
  const prioSel = h('select', { class: 'input', name: 'priority' }, Object.entries(TASK_PRIOS).map(([v, t]) => h('option', { value: v, selected: v === (task.priority || 'normal') ? '' : null }, t)));
  const modeSel = h('select', { class: 'input', name: 'mode' }, Object.entries(SCHED_MODES).map(([v, t]) => h('option', { value: v, selected: v === (sch.mode || 'none') ? '' : null }, t)));
  const wdSel = h('select', { class: 'input', name: 'weekday' }, WEEKDAYS.map((t, i) => h('option', { value: i, selected: i === (sch.weekday || 0) ? '' : null }, t)));
  const assignText = task.profiles ? profilesToText(task.profiles) : profilesToText([...picked]);
  const schedWrap = h('div');
  const timeF = field('Time of day', 'time', sch.time || '09:00', { type: 'time' });
  const dateF = field('Date', 'date', sch.date || '', { type: 'date' });
  const dayF = field('Day of month (1-31)', 'day', sch.day || 1, { type: 'number', min: '1', max: '31' });
  const wdF = h('label', { class: 'field' }, h('span', {}, 'Day of week'), wdSel);
  function drawSched() {
    const m = modeSel.value;
    const parts = [];
    if (m === 'once') parts.push(dateF, timeF);
    if (m === 'daily') parts.push(timeF);
    if (m === 'weekly') parts.push(wdF, timeF);
    if (m === 'monthly') parts.push(dayF, timeF);
    schedWrap.replaceChildren(...parts);
  }
  modeSel.addEventListener('change', drawSched);
  const m = modal({ title: task.id ? 'Edit task' : 'New task', big: true,
    text: 'A to-do item for your profiles. A schedule reminds you when it is due; opening the website is a manual button you press.',
    body: h('div', {},
      field('Task name', 'name', task.name || ''),
      field('Description', 'description', task.description || ''),
      field('Website URL (optional)', 'url', task.url || '', { placeholder: 'https://…' }),
      h('label', { class: 'field' }, h('span', {}, 'Task type'), typeSel),
      h('label', { class: 'field' }, h('span', {}, 'Priority'), prioSel),
      field('Assign to profiles (NO.s, ranges or names)', 'assign', assignText, { placeholder: 'e.g. 1, 5, 20-25' }),
      h('p', { class: 'hint' }, 'Tip: tick profiles in the list first and they fill in here automatically.'),
      field('Group (optional)', 'group', task.group || ''),
      h('label', { class: 'field' }, h('span', {}, 'Schedule (reminder)'), modeSel),
      schedWrap,
      field('Notes (optional)', 'notes', task.notes || '')),
    acts: [{ label: 'Cancel' }, { label: task.id ? 'Save task' : 'Create task', main: true, run: async mm => {
      const fields = { id: task.id || '', name: mm.get('name'), description: mm.get('description'), url: mm.get('url'),
        type: typeSel.value, priority: prioSel.value, group: mm.get('group'), notes: mm.get('notes'),
        profiles: resolveProfiles(mm.get('assign')),
        schedule: { mode: modeSel.value, time: mm.get('time'), date: mm.get('date'), weekday: +wdSel.value, day: +(mm.get('day') || 1) } };
      if (!fields.name.trim()) { mm.say('Give the task a name.'); return false; }
      await call('task_save', { fields });
      await onSave();
    } }] });
  drawSched();
}

function tasksHub() {
  let filter = 'all';
  const body = h('div'), say = h('p', { class: 'note' }, 'Loading…');
  const m = modal({ title: 'Profile Task Manager', big: true,
    text: 'Plan and track jobs for your profiles. Schedules are reminders; nothing opens a website on its own.',
    body: h('div', {}, say, body),
    acts: [{ label: '+ New task', run: () => { taskForm(null, draw); return false; } },
      { label: 'Import JSON', run: () => { importTasks(draw); return false; } },
      { label: 'Export JSON', run: async () => { const r = await call('task_export'); showExport(r.json); return false; } },
      { label: 'Close', main: true, run: () => {} }] });
  const act = async work => { try { await work(); } catch (e) { say.textContent = e.message; } draw(); };
  async function draw() {
    if (!m.box.isConnected) return;
    let s;
    try { s = await call('tasks'); } catch (e) { say.textContent = e.message; return; }
    const counts = { all: s.tasks.length };
    Object.keys(TASK_STATES).forEach(k => counts[k] = s.tasks.filter(t => t.status === k).length);
    const dueCount = s.tasks.filter(t => t.due_now).length;
    const chips = h('div', { class: 'acts', style: 'justify-content:flex-start;flex-wrap:wrap;gap:6px;margin-bottom:10px' },
      chip('all', `All (${counts.all})`), dueCount ? chip('due', `Due now (${dueCount})`) : '',
      ...Object.entries(TASK_STATES).map(([k, t]) => counts[k] ? chip(k, `${t} (${counts[k]})`) : ''));
    const rows = s.tasks.filter(t => filter === 'all' || (filter === 'due' ? t.due_now : t.status === filter));
    say.textContent = s.tasks.length ? '' : 'No tasks yet. Create one to get started.';
    body.replaceChildren(chips, ...rows.map(t => taskRow(t)));
  }
  function chip(key, label) {
    return h('button', { type: 'button', class: 'btn small' + (filter === key ? ' primary' : ''), onclick: () => { filter = key; draw(); } }, label);
  }
  function taskRow(t) {
    const meta = [TASK_TYPES[t.type] || t.type, TASK_PRIOS[t.priority] + ' priority',
      t.schedule && t.schedule.mode !== 'none' ? (SCHED_MODES[t.schedule.mode] + (t.next_due ? ' · next ' + t.next_due : '')) : '',
      t.last_result].filter(Boolean).join(' · ');
    const when = t.last_activity ? new Date(t.last_activity).toLocaleString() : '';
    const prog = t.progress || { done: 0, total: (t.profile_names || []).length };
    const assigns = t.assignments || [];

    // per-assignment checklist
    const checkEls = assigns.length ? assigns.map(a => {
      const cb = h('input', { type: 'checkbox', ...(a.done ? { checked: '' } : {}), ...(a.missing ? { disabled: '' } : {}) });
      cb.addEventListener('change', () => act(() => call('task_assignment', { id: t.id, profile_id: a.id, done: cb.checked })));
      return h('label', { class: 'task-assign' + (a.missing ? ' dim' : '') }, cb,
        h('span', {}, a.label + (a.missing ? ' (profile not found)' : '')));
    }) : [h('div', { class: 'tiny' }, 'No profiles assigned. Edit the task to add some.')];

    // reminder = manual workflow note
    let workflow = '';
    if (t.type === 'reminder') {
      workflow = h('div', { class: 'tiny task-workflow' }, 'Manual steps: open ',
        t.url ? h('span', { class: 'task-url' }, t.url) : 'your site',
        ' yourself, sign in, do the task, then tick each profile below. Trickster won\u2019t sign in or verify for you.');
    } else if (t.url) {
      workflow = h('div', { class: 'tiny' }, h('span', { class: 'task-url' }, t.url));
    }

    const opener = t.url && (t.type === 'open_url' || t.type === 'site_test');
    const btns = [];
    const startThen = label => h('button', { type: 'button', class: 'btn small primary', onclick: () => {
      call('task_start', { id: t.id }).then(() => { if (opener) openTask(t); else draw(); }).catch(e => { say.textContent = e.message; draw(); });
    } }, label);
    if (t.status === 'pending' || t.status === 'ready') btns.push(startThen(opener ? '\u25b6 Start & open' : '\u25b6 Start'));
    if (t.status === 'completed' || t.status === 'cancelled') btns.push(startThen(opener ? 'Start & open again' : 'Start again'));
    if (t.status === 'running' && opener) btns.push(h('button', { type: 'button', class: 'btn small primary', onclick: () => openTask(t) }, '\u25b6 Open profiles now'));
    if (t.status === 'running') btns.push(h('button', { type: 'button', class: 'btn small', onclick: () => act(() => call('task_pause', { id: t.id })) }, 'Pause'));
    if (t.status === 'paused') btns.push(h('button', { type: 'button', class: 'btn small primary', onclick: () => {
      call('task_resume', { id: t.id }).then(() => { if (opener) openTask(t); else draw(); }).catch(e => { say.textContent = e.message; draw(); });
    } }, opener ? 'Resume & open' : 'Resume'));
    if (opener && t.status !== 'running') btns.push(h('button', { type: 'button', class: 'btn small', onclick: () => openTask(t) }, 'Open profiles'));
    if (t.url) btns.push(h('button', { type: 'button', class: 'btn small', onclick: () => act(() => call('task_check', { id: t.id })) }, 'Check'));
    btns.push(h('button', { type: 'button', class: 'btn small', onclick: () => taskForm(t, draw) }, 'Edit'));
    btns.push(h('button', { type: 'button', class: 'btn small', onclick: () => act(() => call('task_duplicate', { id: t.id })) }, 'Duplicate'));
    if (t.status !== 'completed') btns.push(h('button', { type: 'button', class: 'btn small', onclick: () => act(() => call('task_status', { id: t.id, status: 'completed' })) }, 'Complete'));
    if (t.status !== 'cancelled' && t.status !== 'completed') btns.push(h('button', { type: 'button', class: 'btn small', onclick: () => act(() => call('task_status', { id: t.id, status: 'cancelled' })) }, 'Cancel'));
    btns.push(h('button', { type: 'button', class: 'btn small', onclick: () => confirmBox('Delete task?', `Delete \u201c${t.name}\u201d? This can't be undone.`, 'Delete', () => act(() => call('task_delete', { id: t.id })), true) }, 'Delete'));

    return h('div', { class: 'task-card' + (t.due_now ? ' due' : '') },
      h('div', { class: 'task-card-head' },
        h('b', {}, (t.due_now ? '\u23f0 ' : '') + t.name),
        h('span', { class: 'pill ' + t.status }, TASK_STATES[t.status] || t.status)),
      h('div', { class: 'tiny' }, meta),
      t.description ? h('div', { class: 'task-desc' }, t.description) : '',
      workflow,
      assigns.length ? h('div', { class: 'task-progress' }, `${prog.done} of ${prog.total} assignments done`) : '',
      h('div', { class: 'task-assigns' }, ...checkEls),
      t.missing && t.missing.length ? h('div', { class: 'tiny', style: 'color:var(--warn)' }, t.missing.length + ' assigned profile(s) not found in your profile list') : '',
      when ? h('div', { class: 'tiny' }, 'Last activity: ' + when) : '',
      h('div', { class: 'acts', style: 'flex-wrap:wrap;gap:4px;margin-top:8px' }, ...btns));
  }
  function openTask(t) {
    confirmBox('Open this task?', `Open ${t.profile_names.length} profile(s) at:\n${t.url}\n\nThis opens the profiles now — nothing is automated.`, 'Open now', async () => {
      let msg = '';
      try { msg = await call('task_open', { id: t.id }); }
      catch (e) { msg = e.message; }
      draw();
      if (msg) modal({ title: 'Open profiles', text: String(msg), acts: [{ label: 'OK', main: true, run: () => {} }] });
    });
  }
  draw();
}
function showExport(jsonText) {
  const area = h('textarea', { class: 'input', rows: 12, readonly: '' }, jsonText);
  modal({ title: 'Export tasks (JSON)', big: true, text: 'Copy this and save it as a .json file to back up or move your tasks.',
    body: area, acts: [{ label: 'Copy', run: () => { area.select(); navigator.clipboard && navigator.clipboard.writeText(jsonText); return false; } }, { label: 'Done', main: true, run: () => {} }] });
}
function importTasks(after) {
  const area = h('textarea', { class: 'input', rows: 12, placeholder: 'Paste your tasks JSON here' });
  const repl = h('label', { class: 'check' }, h('input', { type: 'checkbox', name: 'replace' }), ' Replace all current tasks (otherwise add to them)');
  modal({ title: 'Import tasks (JSON)', big: true, text: 'Paste a tasks JSON file. Duplicate IDs are renumbered automatically so nothing is overwritten by accident.',
    body: h('div', {}, area, repl),
    acts: [{ label: 'Cancel' }, { label: 'Import', main: true, run: async mm => {
      try { const r = await call('task_import', { text: area.value, replace: repl.querySelector('input').checked }); mm.say(`Imported ${r.added} task(s).`); await after(); }
      catch (e) { mm.say(e.message); return false; }
    } }] });
}
// ---- My Computers: see and control your other computers (shared with Trickster 2 and the phone app) ----// ---- My Computers: see and control your other computers (shared with Trickster 2 and the phone app) ----
function computersHub() {
  const list = h('div', { class: 'fleet-rows' }), log = h('div', { class: 'fleet-rows' }), say = h('p', { class: 'note' }, 'Loading…');
  const who = h('input', { class: 'input', type: 'text', placeholder: 'Profile name or NO., e.g. 14' });
  const m = modal({ title: 'My Computers', big: true,
    text: 'Every computer signed in to your Trickster account, with Trickster 2 or 3. Open or close profiles on any of them from here. They show as online while Trickster is running.',
    body: h('div', {}, say, list, h('h3', {}, 'Recent'), log),
    acts: [{ label: 'Rename this computer', run: () => { ask('Rename this computer', 'Name', current, async v => { await call('computer_rename', { name: v }); draw(); }); return false; } },
      { label: 'Refresh', run: () => { draw(); return false; } }, { label: 'Close', main: true, run: () => {} }] });
  let current = '', timer = null;
  const ago = s => s < 60 ? 'just now' : s < 3600 ? Math.round(s / 60) + ' min ago' : s < 86400 ? Math.round(s / 3600) + ' h ago' : Math.round(s / 86400) + ' days ago';
  async function send(d, command) {
    if (command !== 'close_all' && !who.value.trim()) { say.textContent = 'Type the profile name or NO. first.'; who.focus(); return; }
    try {
      const r = await call('computer_send', { devices: [d.device_id], command, profile: who.value });
      say.textContent = r.sent.length ? `Sent to ${r.sent.join(', ')}.` : `Not sent: ${r.skipped.join(', ')}.`;
    } catch (e) { say.textContent = e.message; }
    setTimeout(draw, 2500);
  }
  async function draw() {
    if (!m.box.isConnected) { clearTimeout(timer); return; }
    let s;
    try { s = await call('computers'); } catch (e) { say.textContent = e.message; return; }
    current = s.name;
    say.textContent = s.error || (s.devices.length ? '' : 'No computers yet. Open Trickster on another computer and sign in.');
    list.replaceChildren(h('label', { class: 'field' }, h('span', {}, 'Profile'), who),
      ...s.devices.map(d => h('div', { class: 'fleet-row' },
        h('div', {}, h('b', {}, (d.online ? '🟢 ' : '⚪ ') + d.name + (d.this ? ' (this one)' : '')),
          h('div', { class: 'tiny' }, (d.online ? 'Online' : 'Offline, last seen ' + ago(d.seconds_ago)) + (d.open_profiles.length ? ' · open: ' + d.open_profiles.slice(0, 6).join(', ') + (d.open_profiles.length > 6 ? '…' : '') : ''))),
        d.online ? [h('button', { type: 'button', class: 'btn primary small', onclick: () => send(d, 'open') }, 'Open'),
                    h('button', { type: 'button', class: 'btn small', onclick: () => send(d, 'close') }, 'Close'),
                    h('button', { type: 'button', class: 'btn small', onclick: () => send(d, 'close_all') }, 'Close all')]
          : !d.this && h('button', { type: 'button', class: 'btn small', onclick: () => confirmBox('Remove computer?', `Take ${d.name} off the list? It comes back by itself if Trickster runs on it again.`, 'Remove', async () => { await call('computer_remove', { device: d.device_id }); draw(); }, true) }, 'Remove'))));
    log.replaceChildren(...(s.activity.length ? s.activity.map(a => h('div', { class: 'fleet-row' },
      h('div', {}, h('b', {}, a.what + ' → ' + a.device), h('div', { class: 'tiny' }, (a.when || '').replace('T', ' ').slice(0, 16) + ' · ' + a.status + (a.note ? ' · ' + a.note : ''))))) : [h('p', { class: 'tiny' }, 'Nothing sent yet.')]));
    clearTimeout(timer); timer = setTimeout(draw, 8000);
  }
  draw();
}
// ---- Team: members and invite codes (same team as Trickster 2 and the phone app) ----
function teamHub() {
  const body = h('div'), say = h('p', { class: 'note' }, 'Loading…');
  const m = modal({ title: 'Team', big: true, text: 'Everyone in your Trickster account. Owners and admins can invite people and change roles; staff can use the profiles.',
    body: h('div', {}, say, body),
    acts: [{ label: 'Join a team', run: () => { ask('Join a team', 'Invite code', '', async v => { status(await call('team_join', { code: v }), 'ok'); draw(); }, 'Joining moves this account into that team, and its profiles become the ones you see.'); return false; } },
      { label: 'Close', main: true, run: () => {} }] });
  const act = async work => { try { await work(); } catch (e) { say.textContent = e.message; } draw(); };
  async function draw() {
    let s;
    try { s = await call('team'); } catch (e) { say.textContent = e.message; return; }
    say.textContent = '';
    const boss = s.role === 'owner' || s.role === 'admin';
    const members = s.members.map(x => h('div', { class: 'fleet-row' },
      h('div', {}, h('b', {}, x.email + (x.you ? ' (you)' : '')), h('div', { class: 'tiny' }, x.role)),
      boss && !x.you && x.role !== 'owner' && [
        h('button', { type: 'button', class: 'btn small', onclick: () => act(() => call('team_role', { user: x.user_id, role: x.role === 'admin' ? 'staff' : 'admin' })) }, x.role === 'admin' ? 'Make staff' : 'Make admin'),
        h('button', { type: 'button', class: 'btn small', onclick: () => confirmBox('Remove member?', `Remove ${x.email} from the team? They lose access to the profiles.`, 'Remove', () => act(() => call('team_remove', { user: x.user_id })), true) }, 'Remove')]));
    const invite = role => act(async () => { const code = await call('team_invite', { role }); modal({ title: 'Invite code', text: `Send them this code. In Trickster 3 they open Team → Join a team; in Trickster 2, Members & Invites. It works once and expires in 7 days.`, body: h('p', { class: 'code-big' }, code), acts: [{ label: 'Copy', run: () => { navigator.clipboard?.writeText(code); return false; } }, { label: 'Done', main: true, run: () => {} }] }); });
    body.replaceChildren(h('h3', {}, 'Members'), h('div', { class: 'fleet-rows' }, members),
      ...(boss ? [h('h3', {}, 'Invites'),
        h('div', { class: 'acts', style: 'justify-content:flex-start' }, h('button', { type: 'button', class: 'btn primary small', onclick: () => invite('staff') }, '+ Invite staff'), h('button', { type: 'button', class: 'btn small', onclick: () => invite('admin') }, '+ Invite admin')),
        h('div', { class: 'fleet-rows' }, s.invites.length ? s.invites.map(i => h('div', { class: 'fleet-row' }, h('b', {}, i.code), h('span', {}, i.role), h('button', { type: 'button', class: 'btn small', onclick: () => act(() => call('team_invite_delete', { id: i.id })) }, 'Cancel'))) : [h('p', { class: 'tiny' }, 'No unused invites.')])] : []));
  }
  draw();
}
// ---- Fleet Schedule: Trickster 2-style JSON configuration and lifecycle controls ----
async function fleetSchedule() {
  const editor = h('textarea', { name: 'fleet-json', rows: 13, spellcheck: 'false', disabled: true, 'aria-label': 'Fleet configuration JSON' });
  const message = h('p', { class: 'note', role: 'status' }, 'Loading configuration…');
  const summary = h('p', { class: 'fleet-status', role: 'status' }, 'Checking status…');
  let expectedText = null, busy = false, active = false;
  const m = modal({ title: 'Fleet Schedule', big: true,
    text: 'Run this computer’s portion of the authorised fleet QA plan. Use the same ordered profile IDs on each laptop and its own machine_index (0–12). The daily schedule is eight hours active, sixteen hours idle, with four QA passes.',
    body: h('div', {}, h('label', { class: 'field fleet-config' }, h('span', {}, 'Fleet configuration JSON'), editor),
      h('p', { class: 'hint' }, 'Leave api_token empty to use the local API’s secure vault. Blank profile_ids uses this computer’s inventory. Campaign kinds: profile_integrity, privacy_regression, local_endpoint (loopback test URL only). Stop the fleet before editing. Existing clip playback campaigns require conversion to QA jobs.'),
      message, summary),
    acts: [{ label: 'Close' }, { label: 'Save configuration', run: () => change('fleet_config_save') },
      { label: 'Stop fleet', danger: true, run: () => change('fleet_stop') },
      { label: 'Start fleet', run: () => change('fleet_start') }] });
  m.box.classList.add('fleet-config-modal');
  const [, saveButton, stopButton, startButton] = m.box.querySelectorAll('.acts button');
  startButton.classList.add('primary');
  function buttons() {
    editor.disabled = busy || expectedText === null || active;
    saveButton.disabled = startButton.disabled = busy || expectedText === null || active;
    stopButton.disabled = busy || !active;
  }
  function showStatus(s) {
    active = !!s.active;
    summary.textContent = `Active: ${s.active} | Machine: ${s.machine ?? '—'} | Pass: ${s.pass_number}/4 | Assigned: ${s.assigned} | Running: ${s.running} | Completed: ${s.completed} | Failed: ${s.failed} | ${s.phase}` +
      (s.next_start ? '\nNext transition: ' + s.next_start : '') + (s.last_error ? '\nLast error: ' + s.last_error : '');
    buttons();
  }
  function applyConfig(r) {
    editor.value = expectedText = r.text;
    showStatus(r.status);
  }
  async function change(action) {
    if (busy || (action !== 'fleet_stop' && (expectedText === null || active))) return false;
    busy = true; buttons(); m.say(''); message.textContent = '';
    try {
      const r = await call(action, action === 'fleet_stop' ? {} : { text: editor.value, expected_text: expectedText });
      if (action === 'fleet_stop') showStatus(r); else applyConfig(r);
      const label = action === 'fleet_start' ? 'Fleet started.' : action === 'fleet_stop' ? 'Stop requested. Active QA checks will finish; no new checks will start.' : 'Configuration saved.';
      message.textContent = label; status(label, 'ok');
    } catch (e) { m.say(e.message); status(e.message, 'bad'); }
    finally { busy = false; buttons(); }
    return false;
  }
  async function poll() {
    if (!m.box.isConnected) return;
    if (!busy) {
      try { const s = await call('fleet_status'); if (m.box.isConnected && !busy) showStatus(s); }
      catch (e) { summary.textContent = 'Status unavailable: ' + e.message; }
    }
    if (m.box.isConnected) setTimeout(poll, 1500);
  }
  busy = true; buttons();
  try {
    applyConfig(await call('fleet_config_read'));
    message.textContent = 'Edit this machine’s configuration, then save or start the fleet.';
  } catch (e) { m.say(e.message); message.textContent = ''; }
  finally { busy = false; buttons(); if (expectedText !== null && m.box.isConnected) editor.focus(); }
  poll();
}

// ---- Website Scheduler: per-job management and device inventory ----
async function websiteScheduler() {
  const body = h('div', {}, h('p', { class: 'note', role: 'status' }, 'Loading schedules…'));
  const m = modal({ title: 'Website Scheduler', big: true, body,
    text: 'Manage this computer’s website research schedules and view the device inventory.',
    acts: [{ label: 'Close' }, { label: 'Refresh', run: () => draw() },
      { label: 'Pause all', run: () => action('Pausing website scheduling…', () => call('website_scheduler_active', { active: false })) },
      { label: 'Resume all', run: () => action('Resuming website scheduling…', () => call('website_scheduler_active', { active: true })) },
      { label: 'Add website schedule', main: true, run: () => { addScrape(); return false; } }] });
  const section = (name, hint) => h('div', {}, h('h3', {}, name), hint && h('p', {}, hint));
  const action = async (label, work) => {
    try { m.say(''); status(label, 'busy'); await work(); if (await draw() !== false) status('Schedule updated.', 'ok'); }
    catch (e) { m.say(e.message); status(e.message, 'bad'); }
  };
  async function draw() {
    if (!m.box.isConnected) return;
    let s;
    try { s = await call('fleet_schedule_state'); s.scheduler = await call('website_scheduler_status'); } catch (e) { body.replaceChildren(); m.say(e.message); status(e.message, 'bad'); return false; }
    if (!m.box.isConnected) return;
    m.say('');
    const rows = s.devices || [], scheduled = s.scrape_jobs || [];
    const enabled = scheduled.filter(j => j.enabled).length;
    const devices = h('div', { class: 'fleet-rows' }, rows.length ? rows.map(d => h('div', { class: 'fleet-row' }, h('b', {}, d.display_name || d.device_id), h('span', {}, (d.platform || '') + ' · ' + (d.device_class || '') + ' · ' + (d.status || 'unknown')))) : h('p', {}, 'No devices in the inventory.'));
    const jobs = h('div', { class: 'fleet-rows' }, scheduled.length ? scheduled.map(j => h('div', { class: 'fleet-row' },
      h('div', {}, h('b', {}, j.name), h('div', { class: 'tiny' }, j.url), h('span', {}, j.interval_minutes + ' min · ' + (j.last_status || 'queued') + (j.enabled ? '' : ' · paused'))),
      h('button', { type: 'button', class: 'btn small', onclick: () => action('Running scrape…', () => call('scrape_run', { id: j.id })) }, 'Run'),
      h('button', { type: 'button', class: 'btn small', onclick: () => action('Updating schedule…', () => call('scrape_toggle', { id: j.id, enabled: !j.enabled })) }, j.enabled ? 'Pause' : 'Resume'),
      h('button', { type: 'button', class: 'btn small', onclick: async () => {
        try { const r = await call('scrape_result', { id: j.id }); if (!r || !r.url) { m.say('No successful scrape result yet.'); return; } showScrapeResult(r); }
        catch (e) { m.say(e.message); }
      } }, 'Results'),
      h('button', { type: 'button', class: 'btn small', onclick: () => confirmBox('Delete schedule?', 'Delete ' + j.name + '? Existing result files are kept.', 'Delete', () => action('Deleting schedule…', () => call('scrape_delete', { id: j.id })), true) }, 'Delete'))) : h('p', {}, 'No website schedules yet.'));
    body.replaceChildren(section('Devices', 'This computer is shown as online. Other entries are inventory records until secure device pairing is implemented.'), devices,
      section('Website research schedules', 'Runs while Trickster is open. It respects robots.txt and public-site restrictions; it does not log in or bypass access controls.'), jobs,
      h('p', { class: 'note', role: 'status' }, `Automatic scheduling: ${s.scheduler.active ? "active" : "paused"} · Schedules: ${scheduled.length} · Enabled: ${enabled} · Paused: ${scheduled.length - enabled}`));
  }
  function showScrapeResult(r) {
    const text = 'Title: ' + (r.title || '') + '\nURL: ' + r.url + '\nFetched: ' + r.fetched_at + '\nKeyword matches: ' + (r.keyword_matches || []).join(', ') + '\n\n' + (r.text || '') + '\n\nLINKS\n' + (r.links || []).join('\n');
    modal({ title: 'Website scrape result', big: true, body: h('pre', { style: 'white-space:pre-wrap;max-height:55vh;overflow:auto;font-size:11px' }, text), acts: [{ label: 'Close', main: true, run: () => {} }] });
  }
  function addScrape() {
    modal({ title: 'Schedule a website scrape', text: 'Use a public URL you are authorised to access. Minimum interval: 15 minutes.', body: h('div', {},
      field('Job name', 'name', ''), field('Website URL', 'url', '', { placeholder: 'https://example.com/' }),
      field('Interval in minutes (15–10080)', 'interval', '60', { type: 'number', min: '15', max: '10080' }), field('Keywords to flag (comma-separated, optional)', 'keywords', '')),
      acts: [{ label: 'Cancel' }, { label: 'Add schedule', main: true, run: async x => {
        await call('scrape_add', { name: x.get('name'), url: x.get('url'), interval_minutes: Number(x.get('interval')), keywords: x.get('keywords') }); if (await draw() !== false) status('Website scrape scheduled.', 'ok');
      } }] });
  }
  await draw();
}
function clientPicker() {
  const counts = {}; data.profiles.forEach(p => { if (p.client) counts[p.client] = (counts[p.client] || 0) + 1; });
  const names = Object.keys(counts).sort((a, b) => a.localeCompare(b));
  const m = modal({ title: 'Clients', text: names.length ? 'Choose a client to see only their profiles.' : 'No clients yet. Use “+ Add client” under a profile’s name.',
    body: h('div', {}, names.map(n => h('button', { type: 'button', class: 'item', onclick: () => { m.close(); view = { kind: 'client', value: n }; picked.clear(); side(); draw_list(); } }, h('span', {}, n), h('span', { class: 'n' }, counts[n])))) });
}

// ---- profile list ----
const ago = ms => { if (!ms) return ''; const d = Math.floor((Date.now() - ms) / 864e5); return d < 1 ? 'used today' : d === 1 ? 'used yesterday' : `used ${d} days ago`; };
// Explicit "last opened" date/time for the profile list.
const lastOpened = ms => {
  if (!ms) return 'Never opened';
  const d = new Date(ms), now = new Date();
  const t = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  if (d.toDateString() === now.toDateString()) return 'Last opened: today, ' + t;
  const y = new Date(now); y.setDate(now.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return 'Last opened: yesterday, ' + t;
  return 'Last opened: ' + d.toLocaleDateString([], { day: 'numeric', month: 'short' }) + ', ' + t;
};
function colour(id) { let n = 0; for (const c of id) n = (n * 31 + c.charCodeAt(0)) >>> 0; n = Math.imul(n ^ n >>> 15, 2654435761) >>> 0; return `hsl(${n % 360} 26% 62%)`; }
const isOpen = p => data.open.includes(p.id), busy = p => opening.has(p.id);
const sorters = { number: p => p.number, name: p => p.name.toLowerCase(), device: p => p.device.toLowerCase(), locale: p => p.locale.toLowerCase(), proxy: p => p.proxy ? p.proxy.host : '' };
function filter() {
  const q = $('search').value.trim().toLowerCase(), key = sorters[sort.key];
  shown = data.profiles.filter(p => (view.kind === 'all' || (view.kind === 'attention' ? p.attention : p[view.kind] === view.value))
    && (!q || String(p.number) === q || `${p.name}\n${p.client}\n${p.group}\n${p.notes}`.toLowerCase().includes(q)));
  shown.sort((a, b) => (b.pinned - a.pinned) || ((key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0) * (sort.down ? -1 : 1)) || a.number - b.number);
  const ids = new Set(shown.map(p => p.id)); picked.forEach(id => { if (!ids.has(id)) picked.delete(id); });   // never act on something you can't see
}
const tick = p => h('input', { type: 'checkbox', checked: picked.has(p.id), 'aria-label': 'Select ' + p.name, onchange: e => { e.target.checked ? picked.add(p.id) : picked.delete(p.id); e.target.closest('[data-id]').classList.toggle('sel', e.target.checked); bulk(); } });
const no = p => h('span', { class: 'no', style: 'background:' + colour(p.id) }, p.number);
const title = p => h('div', { class: 'name' }, h('span', {}, p.pinned && '★ ', p.name.split(/(?<=[_.-])/).flatMap((x, i) => i ? [h('wbr'), x] : [x])), h('button', { class: 'mini', title: 'Rename', 'aria-label': 'Rename ' + p.name, onclick: () => ask('Rename profile', 'Name', p.name, v => call('rename', { id: p.id, name: v })) }, '✎'));
const about = p => [h('div', { class: 'sub' }, h('span', { class: 'tag' }, p.group), p.private && h('span', {}, 'private'), p.temporary && h('span', {}, 'temporary')),
  h('button', { class: 'add tiny', onclick: () => ask('Client', 'Client name', p.client, v => call('client', { id: p.id, client: v }), 'Leave it empty to remove the client.') }, p.client ? 'Client: ' + p.client : '+ Add client'),
  p.notes && h('div', { class: 'tiny note-line' }, p.notes.split('\n')[0].slice(0, 90)),
  h('div', { class: 'tiny' }, isOpen(p) && h('span', { class: 'tag live' }, 'Open now'), lastOpened(p.last))];
const badge = p => h('button', { class: 'badge' + (p.warning ? ' warn' : p.proxy_off ? ' none' : p.proxy ? '' : ' none'), title: p.warning || (p.proxy ? `${p.proxy.type} · ${p.proxy.host}:${p.proxy.port}` + (p.proxy_off ? ' (turned off)' : '') : 'Add a proxy'), onclick: () => connection(p) }, p.warning ? 'Needs login' : p.proxy_off ? 'Proxy off' : p.proxy ? 'Configured' : 'No proxy');
const main = p => isOpen(p) && !busy(p) ? h('button', { class: 'btn danger small wide-op', onclick: () => shut([p.id]) }, 'Close') : h('button', { class: 'btn primary small', disabled: busy(p), onclick: () => launch([p.id]) }, busy(p) ? 'Opening…' : 'Launch');
const ops = p => h('div', { class: 'ops' }, main(p), h('button', { class: 'btn small', title: 'Check the connection', onclick: () => check(p) }, 'Check'), h('button', { class: 'btn small', 'aria-label': 'More for ' + p.name, title: 'More', onclick: e => more(p, e.currentTarget) }, '⚙'));
function row(p) {
  if (info.layout === 'cards') return h('div', { class: 'tile' + (picked.has(p.id) ? ' sel' : ''), 'data-id': p.id }, h('div', { class: 'head' }, no(p), title(p), tick(p)), about(p), h('div', { class: 'detail' }, p.device + (p.locale ? ' · ' + p.locale : '')), h('div', {}, badge(p)), ops(p));
  return h('tr', { class: picked.has(p.id) ? 'sel' : '', 'data-id': p.id }, h('td', {}, tick(p)), h('td', {}, no(p)), h('td', {}, title(p), about(p)), h('td', { class: 'detail hide-small' }, p.device), h('td', { class: 'detail hide-small' }, p.locale || '–'), h('td', {}, badge(p)), h('td', {}, ops(p)));
}
let holder = null;
function grow() { if (!holder) return; const next = shown.slice(drawn, drawn + PAGE); drawn += next.length; holder.append(...next.map(row)); }
function draw_list(keep) {
  filter();
  const list = $('list'), top = keep ? list.scrollTop : 0, want = keep ? Math.max(drawn, PAGE) : PAGE; drawn = 0; holder = null;
  $('crumb').textContent = { all: 'Profile List', attention: 'Needs attention' }[view.kind] || (view.kind === 'client' ? 'Client: ' : '') + view.value;
  $('count').textContent = shown.length === data.profiles.length ? `${data.profiles.length} profiles` : `${shown.length} of ${data.profiles.length} profiles`;
  if (!shown.length) {
    const none = !data.profiles.length;
    list.replaceChildren(h('div', { class: 'empty' }, h('strong', {}, none ? 'No profiles yet' : 'Nothing matches'), none ? (data.email ? 'Pull the profiles from your account, or make a new one.' : 'Sign in to bring in your Trickster profiles, or make a new one.') : view.kind === 'attention' ? 'Profiles you haven’t opened for two weeks appear here.' : 'Try a different search or group.',
      none && h('div', {}, h('button', { class: 'btn primary', onclick: data.email ? pull : signIn }, data.email ? 'Pull profiles' : 'Sign in'), h('button', { class: 'btn', onclick: create }, '+ New profile'))));
  } else if (info.layout === 'cards') { holder = h('div', { class: 'cards' }); list.replaceChildren(holder); }
  else {
    const head = (k, label, small) => h('th', { class: small ? 'hide-small' : '', 'aria-sort': sort.key === k ? (sort.down ? 'descending' : 'ascending') : null }, h('button', { onclick: () => { sort = { key: k, down: sort.key === k && !sort.down }; draw_list(); } }, label + (sort.key === k ? (sort.down ? ' ▼' : ' ▲') : '')));
    const every = h('input', { type: 'checkbox', 'aria-label': 'Select all shown', checked: shown.length > 0 && shown.every(p => picked.has(p.id)), onchange: e => { picked = new Set(e.target.checked ? shown.map(p => p.id) : []); draw_list(true); } });
    holder = h('tbody'); list.replaceChildren(h('table', { class: info.layout === 'compact' ? 'compact' : '' }, h('thead', {}, h('tr', {}, h('th', { class: 'plain' }, every), head('number', 'No.'), head('name', 'Profile'), head('device', 'Device', true), head('locale', 'Locale / timezone', true), head('proxy', 'Proxy'), h('th', { class: 'plain' }, 'Operation'))), holder));
  }
  while (holder && drawn < Math.min(want, shown.length)) grow();
  list.scrollTop = top; bulk();
}
function bulk() {
  $('picked').hidden = !picked.size; $('picked-count').textContent = `${picked.size} selected`;
  $('open-count').textContent = data.open.length ? `${data.open.length} open` : ''; $('close-all').disabled = !data.open.length;
}
/** Redraws only the rows whose profile just opened or closed. */
function redraw(ids) { for (const id of ids) { const el = holder && [...holder.children].find(x => x.dataset.id === id), p = data.profiles.find(x => x.id === id); if (el && p) el.replaceWith(row(p)); } bulk(); }

// ---- actions ----
async function refresh() { data = await call('state'); if (view.value && !data.profiles.some(p => p[view.kind] === view.value)) view = { kind: 'all' }; side(); draw_list(true); }
async function launch(ids) {
  if (!ids.length) return;
  if (ids.length > 3 && !await new Promise(yes => { const m = confirmBox(`Open ${ids.length} profiles?`, 'Each one uses memory, so this can slow your computer down.', 'Open them', () => yes(true)); m.box.addEventListener('keydown', e => e.key === 'Escape' && yes(false)); m.box.querySelector('.acts button').addEventListener('click', () => yes(false)); })) return;
  ids.forEach(i => opening.add(i)); redraw(ids);
  const name = ids.length === 1 ? (data.profiles.find(p => p.id === ids[0]) || {}).name : `${ids.length} profiles`;
  await run(`Opening ${name}…`, () => call('open', { ids }), r => ids.length === 1 ? `${name} is open.` : r, `Couldn't open ${name}`);
  ids.forEach(i => opening.delete(i)); await refresh();
}
const shut = async ids => { await run('Closing…', () => call('close', { ids }), n => `Closed ${n} profile${n === 1 ? '' : 's'}.`); await refresh(); };
const check = p => run(`Checking the connection for ${p.name}…`, () => call('check', { id: p.id }), r => `${p.name}: ${r}`);
async function fingerprintOptions() {
  return call('fingerprint_catalogue');
}
async function create() {
  let catalogue;
  try { catalogue = await fingerprintOptions(); } catch (e) { status(e.message, 'bad'); return; }
  const kind = h('select', { class: 'input', name: 'device_class' }, catalogue.classes.map(x => h('option', { value: x }, x[0].toUpperCase() + x.slice(1))));
  const preset = h('select', { class: 'input', name: 'preset_label' });
  const locale = h('select', { class: 'input', name: 'locale_label' }, catalogue.locales.map(x => h('option', { value: x.label }, x.label)));
  const update = () => preset.replaceChildren(...(catalogue.presets[kind.value] || []).map(x => h('option', { value: x.label }, x.label)));
  kind.addEventListener('change', update); update();
  modal({ title: 'New profile', text: 'Choose a name and optionally start with a ready-made fingerprint configuration. Unsupported fingerprint properties remain native to Firefox.',
    body: h('div', {}, field('Profile name', 'v', ''), field('How many', 'count', '1', { type: 'number', min: '1', max: '1000' }), h('p', { class: 'hint' }, 'More than 1 numbers them: "Shop" with 3 makes Shop 1, Shop 2 and Shop 3.'), field('Client (optional)', 'client', ''), field('Group (optional)', 'group', ''), h('h3', {}, 'Fingerprint preset'), h('label', { class: 'field' }, h('span', {}, 'Device type'), kind),
      h('label', { class: 'field' }, h('span', {}, 'Device / GPU preset'), preset), h('label', { class: 'field' }, h('span', {}, 'Locale and timezone'), locale)),
    acts: [{ label: 'Cancel' }, { label: 'Create without preset', run: async m => { try { await makeMany(m, {}); m.close(); } catch (e) { m.say(e.message); } } },
      { label: 'Create profile', main: true, run: m => makeMany(m, { device_class: kind.value, preset_label: preset.value, locale_label: locale.value }) }] });
}
async function makeMany(m, preset) {
  const count = Number(m.get('count') || 1);
  m.say(count > 1 ? `Making ${count} profiles…` : '');
  const made = await call('create_many', { name: m.get('v'), count, client: m.get('client'), group: m.get('group'), ...preset });
  await refresh(); status(made === 1 ? 'Profile created.' : `${made} profiles created.`, 'ok');
}
async function fingerprintManager(targetIds = [...picked]) {
  let catalogue;
  try { catalogue = await fingerprintOptions(); } catch (e) { status(e.message, 'bad'); return; }
  const kind = h('select', { class: 'input', name: 'device_class' }, catalogue.classes.map(x => h('option', { value: x }, x[0].toUpperCase() + x.slice(1))));
  const preset = h('select', { class: 'input', name: 'preset_label' });
  const locale = h('select', { class: 'input', name: 'locale_label' }, catalogue.locales.map(x => h('option', { value: x.label }, x.label)));
  const saved = h('select', { class: 'input', name: 'saved_preset' }, [h('option', { value: '' }, 'Choose a saved configuration…')]);
  const target = h('select', { class: 'input', name: 'target' }, [
    h('option', { value: 'selected' }, targetIds.length ? `Selected profiles (${targetIds.length})` : 'Selected profiles (none)'),
    h('option', { value: 'all' }, 'All profiles'),
  ]);
  const update = () => {
    preset.replaceChildren(...(catalogue.presets[kind.value] || []).map(x => h('option', { value: x.label }, x.label)));
  };
  const savedForPlatform = () => catalogue.saved.filter(x => x.platform === catalogue.platform);
  const updateSaved = () => saved.replaceChildren(h('option', { value: '' }, 'Choose a saved configuration…'),
    ...savedForPlatform().map(x => h('option', { value: x.name }, x.name)));
  kind.addEventListener('change', update);
  saved.addEventListener('change', () => {
    const item = savedForPlatform().find(x => x.name === saved.value);
    if (!item) return;
    kind.value = item.device_class; update(); preset.value = item.preset_label; locale.value = item.locale_label;
  });
  update(); updateSaved();
  const name = field('Save current configuration as', 'save_name', '', { placeholder: 'e.g. Windows laptop - Melbourne' });
  modal({ title: 'Fingerprint configuration manager', big: true,
    text: `Platform: ${catalogue.platform}. Choose a device profile and locale, save named configurations for reuse, or apply one to selected/all profiles. Profiles must be closed before changes. Gecko keeps its native version-correct user-agent. Some catalogue values are reference metadata until the engine supports applying them.`,
    body: h('div', {}, h('label', { class: 'field' }, h('span', {}, 'Saved configurations'), saved),
      h('label', { class: 'field' }, h('span', {}, 'Apply to'), target),
      h('label', { class: 'field' }, h('span', {}, 'Device type'), kind),
      h('label', { class: 'field' }, h('span', {}, 'Device / GPU / model preset'), preset),
      h('label', { class: 'field' }, h('span', {}, 'Locale, timezone and location'), locale), name),
    acts: [{ label: 'Cancel' },
      { label: 'Delete saved', danger: true, run: async m => {
        if (!saved.value) { m.say('Choose a saved configuration to delete.'); return; }
        catalogue.saved = await call('fingerprint_delete', { name: saved.value }); updateSaved(); saved.value = ''; m.say('Saved configuration deleted.');
      } },
      { label: 'Save configuration', run: async m => {
        if (!m.get('save_name').trim()) { m.say('Enter a name before saving.'); return; }
        catalogue.saved = await call('fingerprint_save', { name: m.get('save_name'), device_class: kind.value, preset_label: preset.value, locale_label: locale.value });
        updateSaved(); saved.value = m.get('save_name').trim(); m.say('Configuration saved on this computer.');
      } },
      { label: 'Randomise selected', run: async m => {
        const ids = targetIds;
        if (!ids.length) { m.say('Select one or more profiles in the profile list first.'); return false; }
        const message = await call('fingerprint_randomize', { ids });
        picked.clear(); await refresh(); status(message, 'ok');
      } },
      { label: 'Randomise all profiles', run: async m => {
        const ids = data.profiles.map(p => p.id);
        if (!ids.length) { m.say('There are no profiles to randomise.'); return false; }
        const message = await call('fingerprint_randomize', { ids });
        picked.clear(); await refresh(); status(message, 'ok');
      } },
      { label: 'Apply configuration', main: true, run: async m => {
        const ids = target.value === 'all' ? data.profiles.map(p => p.id) : targetIds;
        if (!ids.length) { m.say('Tick one or more profiles in the profile list first, or choose All profiles.'); return false; }
        const message = await call('fingerprint_apply', { ids, device_class: kind.value, preset_label: preset.value, locale_label: locale.value });
        picked.clear(); await refresh(); status(message, 'ok');
      } }] });
}
async function connection(p) {
  let c; try { c = await call('connection', { id: p.id }); } catch (e) { status(e.message, 'bad'); return; }
  const paste = field('Paste proxy', 'paste', '', { placeholder: 'host:port:username:password  or  http://host:port,username,password' });
  const type = h('select', { class: 'input', name: 'type' }, ['http', 'socks5', 'socks4'].map(t => h('option', { value: t }, t.toUpperCase()))); type.value = c.type;
  const m = modal({ title: 'Proxy & start page', text: p.name + (p.warning ? ' — ' + p.warning : ''), body: h('div', {}, paste,
      h('div', { class: 'pair' }, field('Host', 'host', c.host, { placeholder: 'Empty for no proxy' }), field('Port', 'port', c.port, { inputmode: 'numeric' })),
      h('label', { class: 'field' }, h('span', {}, 'Type'), type), h('div', { class: 'pair even' }, field('Username', 'username', c.username), field('Password', 'password', c.password, { type: 'password' })),
      field('Start page', 'start_url', c.start_url, { placeholder: 'example.com' })),
    acts: [{ label: 'No proxy', danger: true, run: x => { for (const n of ['host', 'port', 'username', 'password']) x.box.elements[n].value = ''; x.say('Press Save to remove the proxy.'); } }, { label: 'Cancel' },
      { label: 'Save', main: true, run: async x => { await call('set_connection', { id: p.id, type: type.value, host: x.get('host'), port: x.get('port'), username: x.get('username'), password: x.get('password'), start_url: x.get('start_url') }); await refresh(); status(isOpen(p) ? 'Saved. Close and open the profile to use it.' : 'Saved.', 'ok'); } }] });
  m.box.elements.paste.addEventListener('input', e => { const r = parseProxy(e.target.value); if (!r) return; for (const k of ['host', 'port', 'username', 'password']) m.box.elements[k].value = r[k]; if (r.type) type.value = r.type; });
}
function parseProxy(text) {
  let t = text.trim(), type = ''; const s = t.match(/^(https?|socks5h?|socks4):\/\//i);
  if (s) { type = s[1].toLowerCase().replace('https', 'http').replace('socks5h', 'socks5'); t = t.slice(s[0].length); }
  let m = t.match(/^([^:@\s]+):([^@\s]*)@([^:\s]+):(\d+)\/?$/); if (m) return { type, host: m[3], port: m[4], username: m[1], password: m[2] };
  m = t.match(/^([^:,\s]+):(\d+)\/?(?:[,:]([^,:]*)(?:[,:](.*))?)?$/); return m ? { type, host: m[1], port: m[2], username: (m[3] || '').trim(), password: (m[4] || '').trim() } : null;
}
// ---- proxy manager: change proxies for hundreds or thousands of profiles at once ----
function proxyManager(ids) {
  const all = data.profiles, withProxy = all.filter(p => p.proxy), off = withProxy.filter(p => p.proxy_off);
  const which = ids.length ? `${ids.length} ticked profile${ids.length === 1 ? '' : 's'}` : '';
  const code = t => h('code', { class: 'chip' }, t);
  const help = h('div', { class: 'help' },
    h('p', {}, 'One line per proxy. Start a line with a profile\u2019s ', h('b', {}, 'NO.'), ' (the number in the first column) to send that proxy to it:'),
    h('p', {}, code('14,isp.decodo.com:10001:user:pass'), ' \u2014 profile 14'),
    h('p', {}, code('14-16,isp.decodo.com:10001:user:pass'), ' \u2014 profiles 14 to 16, same proxy'),
    h('p', {}, code('profile_014,...'), ' \u2014 by name instead'),
    h('p', { class: 'help-gap' }, h('b', {}, 'No number'), ' on a line spreads round-robin across the profiles you pick below (or the ticked ones), in NO. order.'),
    h('p', {}, 'Proxy formats: ', code('host:port:user:pass'), ' ', code('user:pass@host:port'), ' ', code('http://host:port,user,pass'), ' ', code('host:30001-30500:user:pass'), ' (a port range = one proxy per port).'),
    h('p', { class: 'help-gap' }, h('b', {}, 'Decodo targeting'), ' goes in the username: add ', code('-country-us'), ' to lock the country, or ', code('-asn-20055'), ' to lock to one network (ASN) instead of a random one \u2014 ask Decodo which ASN works best. E.g. ', code('user-XXXXXXXX-asn-20055'), ', so a line is ', code('14,isp.decodo.com:10004:user-XXXXXXXX-asn-20055:PASSWORD'), '.'));
  const nums = field('Which profiles (NO.) \u2014 for lines with no number', 'numbers', '', { placeholder: ids.length ? `Leave empty for the ${which}` : 'all  or  1-500  or  1,5,20-25' });
  const text = h('label', { class: 'field' }, h('span', {}, 'Proxies'),
    h('textarea', { name: 'text', rows: 7, placeholder: '14,isp.decodo.com:10001:user:pass\n15,isp.decodo.com:10002:user:pass\nisp.decodo.com:10003:user:pass' }));
  const repeat = h('label', { class: 'check' }, h('input', { type: 'checkbox', name: 'repeat' }), ' Reuse the list from the top if there are more profiles than proxies');
  const m = modal({ title: 'Proxy manager', big: true,
    text: `${withProxy.length} of ${all.length} profiles have a proxy` + (off.length ? `, ${off.length} turned off.` : '.') + ' Turned-off proxies are kept, so you can turn them back on.',
    body: h('div', {}, help, nums, text, repeat),
    acts: [
      { label: 'Turn proxies off', run: x => act(x, 'off') },
      { label: 'Turn proxies on', run: x => act(x, 'on') },
      { label: 'Remove proxies', danger: true, run: x => act(x, 'clear') },
      { label: 'Cancel' },
      { label: 'Give these proxies', main: true, run: x => act(x, 'assign') },
    ] });
  async function act(x, action) {
    const numbers = x.get('numbers').trim();
    if (!numbers && !ids.length) { x.say('Type which profiles first: all, or NO.s like 1-500 (or tick profiles in the list).'); return false; }
    if (action === 'clear' && !await new Promise(yes => confirmBox('Remove the proxies?', 'Their proxy settings and passwords are deleted. To keep them, turn them off instead.', 'Remove', () => yes(true)).box.querySelector('.acts button').addEventListener('click', () => yes(false)))) return false;
    x.say('Working…');
    try {
      const r = await call('proxies', { action, ids, numbers, text: x.box.elements.text.value, repeat: x.box.elements.repeat.checked });
      x.close(); status(r, 'ok'); picked.clear(); await refresh();
    } catch (e) { x.say(e.message); }
    return false;
  }
  return m;
}
function notes(p) { modal({ title: 'Notes', text: 'Kept on this computer. They aren’t encrypted, so don’t put passwords here.', body: h('label', { class: 'field' }, h('span', {}, p.name), h('textarea', { name: 'v', rows: 6 }, p.notes)), acts: [{ label: 'Cancel' }, { label: 'Save', main: true, run: async m => { await call('notes', { id: p.id, notes: m.get('v') }); await refresh(); } }] }); }
function groupBox(ids, now) {
  const list = h('datalist', { id: 'groups' }, [...new Set(data.profiles.map(p => p.group))].sort().map(g => h('option', { value: g })));
  modal({ title: ids.length > 1 ? `Group for ${ids.length} profiles` : 'Group', text: 'Choose a group you have, or type a new name.', body: h('div', {}, field('Group', 'v', now, { list: 'groups' }), list), acts: [{ label: 'Cancel' }, { label: 'Save', main: true, run: async m => { await call('group', { ids, group: m.get('v') }); picked.clear(); await refresh(); } }] });
}
const more = (p, at) => menu(at, [
  { label: 'Fingerprint configuration', run: () => fingerprintManager([p.id]) }, { label: 'Proxy & start page', run: () => connection(p) }, { label: 'Group', run: () => groupBox([p.id], p.group) }, { label: 'Notes', run: () => notes(p) },
  { label: p.pinned ? 'Unpin from top' : 'Pin to top', run: () => run('Saving…', async () => { await call('pin', { id: p.id, on: !p.pinned }); await refresh(); }) },
  { label: p.private ? 'Turn off private mode' : 'Turn on private mode', run: () => run('Saving…', async () => { await call('private', { id: p.id, on: !p.private }); await refresh(); }, 'Saved. It applies the next time the profile opens.') }, '-',
  { label: 'Duplicate', run: () => run('Copying…', async () => { await call('duplicate', { id: p.id }); await refresh(); }, 'Copied the settings. The copy is signed out.') },
  { label: 'Encrypted backup', run: () => modal({ title: 'Encrypted backup', text: 'Choose a password of at least 10 characters. Without it, the backup can’t be opened.', body: field('Backup password', 'v', '', { type: 'password' }), acts: [{ label: 'Cancel' }, { label: 'Choose where to save', main: true, run: async m => { const r = await call('backup', { id: p.id, password: m.get('v') }); if (!r) return false; status('Backup saved: ' + r, 'ok'); } }] }) },
  { label: 'Export settings', run: () => run('Exporting…', () => call('export', { id: p.id }), r => r ? 'Saved: ' + r : 'Nothing was saved.') }, '-',
  { label: 'Delete', bad: true, run: () => confirmBox(`Delete ${p.name}?`, 'This permanently deletes its logins and website data from this computer.' + (p.account ? ' It stays in your Trickster account and in Trickster 2.' : ''), 'Delete', async () => { await call('delete', { id: p.id }); await refresh(); status('Deleted.', 'ok'); }, true) }]);
const signIn = () => modal({ title: 'Sign in', text: 'Use the same email and password as Trickster 2. Your profiles are copied here, and nothing in Trickster 2 changes.', body: h('div', {}, field('Email', 'email', '', { type: 'email' }), field('Password', 'password', '', { type: 'password' })), acts: [{ label: 'Cancel' }, { label: 'Sign in', main: true, run: async m => { status('Signing in…', 'busy'); m.say('Signing in… this can take up to a minute.'); try { await call('sign_in', { email: m.get('email'), password: m.get('password') }); } catch (e) { status('Not signed in.', 'bad'); throw e; } await refresh(); pull(); } }] });
let pulling = false;
const pull = async () => {
  if (pulling) return;
  pulling = true;
  await run('Getting your profiles…', () => call('pull').finally(() => { pulling = false; }), r => `${r.total} in your account. ${r.added} added, ${r.updated} updated.` + (r.skipped ? ` ${r.skipped} left out because their proxy type isn’t supported.` : ''));
  await refresh();
};
const signOut = () => confirmBox('Sign out?', 'Profiles already copied to this computer stay here, with their logins.', 'Sign out', async () => { await call('sign_out'); await refresh(); });
function health() {
  const a = data.profiles, stat = (n, t) => h('div', {}, h('b', {}, n), t), trouble = a.filter(p => p.warning);
  const m = modal({ title: 'Health & Backups', big: true, body: h('div', {}, h('div', { class: 'stats' }, stat(a.length, 'profiles'), stat(data.open.length, 'open now'), stat(a.filter(p => p.attention).length, 'need attention'), stat(trouble.length, 'proxy problems')),
      h('p', {}, 'To back up a profile, close it and choose ⚙ > Encrypted backup. A backup includes its logins.'),
      trouble.length > 0 && h('p', { class: 'note-line' }, 'Proxy problems: ' + trouble.slice(0, 12).map(p => `NO. ${p.number}`).join(', ') + (trouble.length > 12 ? '…' : ''))),
    acts: [{ label: 'Import settings', run: x => { x.close(); run('Importing…', async () => { const r = await call('import'); await refresh(); return r; }, r => r ? 'Imported.' : 'Nothing was imported.'); } },
      { label: 'Restore a backup', run: x => { x.close(); modal({ title: 'Restore a backup', text: 'It comes back as a separate profile. Nothing is overwritten.', body: field('Backup password', 'v', '', { type: 'password' }), acts: [{ label: 'Cancel' }, { label: 'Choose the file', main: true, run: async y => { const r = await call('restore', { password: y.get('v') }); if (!r) return false; await refresh(); status('Restored ' + r + '.', 'ok'); } }] }); } }, { label: 'Close' }] });
}
function pin() {
  if (data.pin) modal({ title: 'App PIN', text: 'A PIN is on. Enter it to turn it off.', body: field('PIN', 'v', '', { type: 'password' }), acts: [{ label: 'Lock now', run: async m => { await call('lock'); m.close(); locked(); } }, { label: 'Cancel' }, { label: 'Turn off', main: true, run: async m => { await call('remove_pin', { pin: m.get('v') }); await refresh(); status('App PIN is off.', 'ok'); } }] });
  else modal({ title: 'Set an app PIN', text: 'Trickster asks for it each time it opens.', body: h('div', {}, field('PIN (at least 6 characters)', 'a', '', { type: 'password' }), field('PIN again', 'b', '', { type: 'password' })), acts: [{ label: 'Cancel' }, { label: 'Turn on', main: true, run: async m => { await call('set_pin', { pin: m.get('a'), again: m.get('b') }); await refresh(); status('App PIN is on.', 'ok'); } }] });
}
function apiBox() {
  const body = h('div'); const m = modal({ title: 'Local API', text: 'For connecting your own scripts. You don’t need it for normal use. Only this computer can reach it.', body, big: true });
  const draw = s => body.replaceChildren(s.on ? h('div', {}, field('Address', 'x', s.address, { readonly: true }), field('Token (keep it private)', 'y', s.token, { readonly: true, type: 'password' })) : '', h('button', { type: 'button', class: 'btn ' + (s.on ? 'danger' : 'primary'), onclick: () => set(!s.on) }, s.on ? 'Turn off' : 'Turn on'), ' ',
    s.on ? h('button', { type: 'button', class: 'btn', onclick: () => { const t = body.querySelector('[name=y]'); t.type = 'text'; t.select(); document.execCommand('copy'); t.type = 'password'; status('Token copied.', 'ok'); } }, 'Copy token') : '');
  const set = async on => { try { const s = await call('api', { on }); data.api = s.on; draw(s); } catch (e) { m.say(e.message); } };
  if (data.api) set(true); else draw({ on: false });
}
const classic = () => run('Opening the classic window…', () => call('classic'), 'The classic window has the fingerprint and diagnostics screens.');
async function updates(asked) {
  if (asked) status('Checking for updates…', 'busy');
  try {
    const r = await call('update_check');
    if (r.newest <= r.build) {
      if (asked) { status(`You’re using the latest version (build ${r.build}).`, 'ok');
        modal({ title: 'No update needed', text: `You’re using the latest version (build ${r.build}).`, acts: [{ label: 'OK', main: true, run: () => {} }] }); }
      return;
    }
    status(`Build ${r.newest} is available.`, 'ok');
    modal({ title: 'Update available', text: `You have build ${r.build}. Build ${r.newest} is ready.` + (data.open.length ? ' Your open profiles will close.' : ''), acts: [{ label: 'Later' }, { label: 'Update now', main: true, run: async m => { m.say('Downloading…'); status(await call('update_install'), 'ok'); } }] });
  } catch (e) { if (asked) { status(e.message, 'bad'); modal({ title: 'Couldn’t check for updates', text: e.message, acts: [{ label: 'OK', main: true, run: () => {} }] }); } }
}
/** "14", "3-8" or "1,5,20-25" */
function numbers(text) {
  const out = new Set();
  for (const part of text.split(/[,\s]+/).filter(Boolean)) {
    const m = part.match(/^(\d+)(?:-(\d+))?$/); if (!m) throw new Error(`“${part}” isn’t a number or a range.`);
    const a = +m[1], b = +(m[2] || m[1]); if (b < a || b - a > 500) throw new Error(`“${part}” isn’t a valid range.`);
    for (let i = a; i <= b; i++) out.add(i);
  }
  return out;
}
function byNumber() {
  try {
    const want = numbers($('byno').value), ids = data.profiles.filter(p => want.has(p.number)).map(p => p.id);
    if (!want.size) throw new Error('Enter a profile number first.'); if (!ids.length) throw new Error('There’s no profile with that number.');
    launch(ids);
  } catch (e) { status(e.message, 'bad'); }
}

// ---- start ----
function locked() { $('layer').replaceChildren(); $('shell').hidden = true; $('lock').hidden = false; $('lock-pin').value = ''; $('lock-pin').focus(); }
async function enter() { $('lock').hidden = true; $('shell').hidden = false; await refresh(); status(`Ready. Build ${info.build}.`); updates(false); if (data.email) pull(); }
async function pulse() {
  try {
    const r = await call('pulse'), changed = [...r.open.filter(i => !data.open.includes(i)), ...data.open.filter(i => !r.open.includes(i))];
    data.open = r.open; if (changed.length && !$('shell').hidden) redraw(changed);
    if (r.progress && pulling) status(r.progress, 'busy');
    for (const e of r.events) {
      if (e.kind === 'confirm_close') confirmBox('Close Trickster?', `${e.text} open profile(s) will close too, because StrictBlocker only protects them while Trickster is running.`, 'Close everything', () => call('quit'));
      else if (e.kind === 'filter') modal({ title: 'StrictBlocker', text: e.text }); else { status(e.text, e.kind === 'bad' ? 'bad' : 'ok'); if (e.kind === 'refresh') await refresh(); }
    }
  } catch (e) { /* the window is closing */ }
  setTimeout(pulse, 1500);
}
async function start() {
  info = await call('boot'); applyLook();
  $('new').onclick = create; $('fingerprints').onclick = () => fingerprintManager([...picked]); $('temp').onclick = async () => { await run('Opening a temporary profile…', () => call('temporary'), 'Open. It’s erased when you close it.'); await refresh(); };
  let wait; $('search').oninput = () => { clearTimeout(wait); wait = setTimeout(() => draw_list(), 120); };
  $('byno-go').onclick = byNumber; $('byno').onkeydown = e => { if (e.key === 'Enter') byNumber(); };
  $('close-all').onclick = () => confirmBox('Close all profiles?', `${data.open.length} open profile(s) will close.`, 'Close all', async () => { await shut(null); });
  $('picked-open').onclick = () => launch([...picked]); $('picked-close').onclick = () => shut([...picked]); $('picked-group').onclick = () => groupBox([...picked], ''); $('picked-proxies').onclick = () => proxyManager([...picked]); $('picked-clear').onclick = () => { picked.clear(); draw_list(true); };
  $('list').onscroll = e => { const l = e.target; if (l.scrollTop + l.clientHeight > l.scrollHeight - 900) grow(); };
  $('lock-form').onsubmit = async e => { e.preventDefault(); $('lock-note').textContent = ''; try { await call('unlock', { pin: $('lock-pin').value }); await enter(); } catch (x) { $('lock-note').textContent = x.message; $('lock-pin').select(); } };
  addEventListener('contextmenu', e => { const el = e.target.closest('[data-id]'); if (el) { e.preventDefault(); const p = data.profiles.find(x => x.id === el.dataset.id); more(p, el.querySelector('.ops').lastElementChild); } });
  if (info.locked) locked(); else await enter();
  pulse();
}
if (window.pywebview && window.pywebview.api && window.pywebview.api.call) start(); else addEventListener('pywebviewready', start, { once: true });

/* Shared view-switcher for single-page-per-role SPA-style navigation.
   Each role's HTML has multiple <div class="view" id="view-X"> blocks;
   only one is visible at a time. Sidebar items call switchView(id, this)
   instead of navigating to a new page. */

function switchView(viewId, navEl) {
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  const target = document.getElementById('view-' + viewId);
  if (target) {
    target.classList.add('active');
    // Start skeleton timers for anything in this tab that hasn't loaded
    // yet. Any chart living inside one of these containers should listen
    // for that container's "skeleton:loaded" event to build itself,
    // rather than building immediately here — building into a still-
    // skeleton-covered (though technically visible) container is fine
    // size-wise, but firing chart creation exactly at reveal time keeps
    // one single, consistent trigger point instead of two overlapping ones.
    if (window.triggerSkeletonsIn) window.triggerSkeletonsIn(target);
  }

  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
  if (navEl) navEl.classList.add('active');
}

// Basic keyboard support: Enter/Space triggers nav-items same as click
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.nav-item[tabindex]').forEach(el => {
    el.addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); el.click(); }
    });
  });
});

/* ---------- SIDEBAR ----------
   Desktop (>980px): a rail of icons (.collapsed) by default. Hovering it, or tabbing into it, opens the
   full menu over the page (.peek); leaving closes it again. Choosing a menu item, or the toolbar button,
   keeps it open beside the page until the toolbar button closes it.
   Phone (<=980px): hidden by default; the toolbar button slides it in over a dimmed page, and choosing a
   menu item or tapping the page closes it. */
const isPhoneLayout = () => window.matchMedia('(max-width: 980px)').matches;
function closeDrawer() {
  document.querySelector('.sidebar').classList.remove('mobile-open');
  const backdrop = document.querySelector('.sidebar-backdrop');
  if (backdrop) backdrop.classList.remove('visible');
}
function toggleSidebar() {
  const sidebar = document.querySelector('.sidebar');
  if (!sidebar) return;
  if (!isPhoneLayout()) { sidebar.classList.toggle('collapsed'); sidebar.classList.remove('peek'); return; }
  if (sidebar.classList.contains('mobile-open')) return closeDrawer();
  sidebar.classList.add('mobile-open');
  document.querySelector('.sidebar-backdrop').classList.add('visible');
}

document.addEventListener('DOMContentLoaded', () => {
  const sidebar = document.querySelector('.sidebar');
  if (!sidebar) return;
  let timer = 0;
  const peek = (on, delay) => { clearTimeout(timer); timer = setTimeout(() => sidebar.classList.toggle('peek', on), delay); };
  // A short wait, so crossing the rail on the way to something else does not open it
  sidebar.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse') peek(true, 120); });
  sidebar.addEventListener('pointerleave', () => peek(false, 150));
  sidebar.addEventListener('focusin', e => { if (e.target.matches(':focus-visible')) peek(true, 0); });
  sidebar.addEventListener('focusout', e => { if (!sidebar.contains(e.relatedTarget) && !sidebar.matches(':hover')) peek(false, 0); });
  sidebar.addEventListener('click', e => {
    if (!e.target.closest('.nav-item[tabindex]')) return;   // a page of the app, not Log Out
    if (isPhoneLayout()) closeDrawer();
    else sidebar.classList.remove('collapsed');
  });
  const backdrop = document.querySelector('.sidebar-backdrop');
  if (backdrop) backdrop.addEventListener('click', closeDrawer);
  // Rotating or resizing out of the phone layout must not leave the page dimmed
  window.addEventListener('resize', () => { if (!isPhoneLayout()) closeDrawer(); });
});

/* ---------- SHARED HELPERS: escaping, dates, CSV, hashing, modal, toast ---------- */
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function fmtDate(d) {
  return (d || new Date()).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
}
const normKey = h => String(h).toLowerCase().replace(/[^a-z0-9]/g, '');

// Minimal RFC-4180 parser: quotes, escaped quotes, CRLF, BOM. Skips blank lines.
// Separator is ',' or ';', whichever appears more in the header line (Excel uses
// ';' when Windows' list separator is ';'). Same rule as detect_delimiter in records.py.
function parseCSV(text) {
  text = text.replace(/^\uFEFF/, '');
  const head = text.split(/\r?\n/).find(l => l.trim() !== '') || '';
  const sep = (head.split(';').length > head.split(',').length) ? ';' : ',';
  const rows = []; let row = [], cell = '', q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) {
      if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; }
      else cell += c;
    } else if (c === '"') q = true;
    else if (c === sep) { row.push(cell); cell = ''; }
    else if (c === '\n' || c === '\r') {
      if (c === '\r' && text[i + 1] === '\n') i++;
      row.push(cell); cell = ''; rows.push(row); row = [];
    } else cell += c;
  }
  if (cell !== '' || row.length) { row.push(cell); rows.push(row); }
  const clean = rows.filter(r => r.some(c => c.trim() !== ''));
  if (!clean.length) return { header: [], rows: [] };
  return { header: clean[0].map(h => h.trim()), rows: clean.slice(1) };
}

// SHA-256 when the browser allows it; otherwise a non-cryptographic stand-in (mock only).
async function sha256Hex(text) {
  try {
    if (window.crypto && crypto.subtle) {
      const b = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
      return [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('');
    }
  } catch (e) { /* fall through */ }
  let out = '';
  for (let s = 0; s < 8; s++) {
    let h = 2166136261 ^ s;
    for (let i = 0; i < text.length; i++) { h ^= text.charCodeAt(i); h = Math.imul(h, 16777619); }
    out += (h >>> 0).toString(16).padStart(8, '0');
  }
  return out;
}

const checkingFile = (name, what) => `<div class="checking" role="status"><span class="spinner spinner-sm" aria-hidden="true"></span>Checking ${esc(name)}: ${esc(what)}…</div>`;
function readFileText(file, maxBytes) {
  return new Promise((resolve, reject) => {
    if (file.size > maxBytes) return reject(new Error('File is larger than ' + Math.round(maxBytes / 1048576) + ' MB.'));
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => reject(new Error('Could not read the file.'));
    r.readAsText(file);
  });
}

/* "What should my CSV look like?": an on-screen example table, plus a template download that holds
   only the headings, so the made-up example rows can never be uploaded by accident. */
function csvExample({ title, file, cols, required, rows }) {
  return `<div class="csv-example">
    <div class="csv-example-head"><span>${esc(title)}</span>
      <button type="button" class="link-btn" data-template="${esc(cols.join(','))}" data-file="${esc(file)}">Download template</button></div>
    <div class="table-wrap"><table>
      <thead><tr>${cols.map(c => `<th>${esc(c)}${required.includes(c) ? '<span class="req" title="required">*</span>' : ''}</th>`).join('')}</tr></thead>
      <tbody>${rows.map(r => `<tr>${r.map(v => `<td>${esc(String(v))}</td>`).join('')}</tr>`).join('')}</tbody>
    </table></div></div>`;
}
// Shown above the file picker of every CSV upload; matches what parse_csv_text in records.py accepts.
const CSV_FORMAT_NOTE = `<div class="preview-note csv-format-note">Columns can be separated by commas <strong>,</strong> or semicolons <strong>;</strong> (one kind per file). Write decimals with a dot: 14.5, not 14,5. <strong>Excel workbooks (.xlsx) are not accepted</strong>: in Excel, use File → Save As → CSV UTF-8.</div>`;
document.addEventListener('click', e => {
  const b = e.target.closest('[data-template]'); if (!b) return;
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([b.dataset.template + '\r\n'], { type: 'text/csv' }));
  a.download = b.dataset.file;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
});

function statPills(items) {
  return '<div class="preview-stats">' + items.map(i =>
    `<div class="stat-pill tone-${i.tone || 'neutral'}"><b>${i.value}</b><span>${esc(i.label)}</span></div>`).join('') + '</div>';
}
function rejectList(reasons) {
  if (!reasons.length) return '';
  const shown = reasons.slice(0, 6).map(r => `<li>${esc(r)}</li>`).join('');
  const more = reasons.length > 6 ? `<li>…and ${reasons.length - 6} more</li>` : '';
  return `<ul class="reject-list">${shown}${more}</ul>`;
}

// buttons: [{ id, label, cls, disabled, onClick }]
// wide: true gives a 680px popup instead of 520px, for forms with long lines.
function openModal({ title, body, buttons, wide }) {
  closeModal();
  const el = document.createElement('div');
  el.className = 'modal-backdrop'; el.id = 'appModal';
  el.innerHTML = `<div class="modal card${wide ? ' modal-wide' : ''}" role="dialog" aria-modal="true" aria-label="${esc(title)}">
    <div class="modal-head"><div class="card-title">${esc(title)}</div><button class="icon-btn" data-close aria-label="Close">&times;</button></div>
    <div class="modal-body">${body}</div>
    <div class="modal-foot">${(buttons || []).map(b => `<button class="btn ${b.cls || ''}" id="${b.id}" ${b.disabled ? 'disabled' : ''}>${esc(b.label)}</button>`).join('')}</div>
  </div>`;
  el.addEventListener('click', e => { if (e.target === el || e.target.closest('[data-close]')) closeModal(); });
  (buttons || []).forEach(b => { const n = el.querySelector('#' + b.id); if (n && b.onClick) n.addEventListener('click', b.onClick); });
  document.body.appendChild(el);
  return el;
}
function closeModal() { const m = document.getElementById('appModal'); if (m) m.remove(); }
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !document.getElementById('busyModal')) closeModal(); });

/* ---------- PROCESS LOG behind "Show more" ----------
   The steps the server really went through (app/steps.py), fetched once a second.
   newStepsKey() names a log: send it to the server as `steps`, then give it to processLog. */
const newStepsKey = () => 'run-' + [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, '0')).join('');
function processLog(key, { open = false, live = true, toggle = true, onPct } = {}) {
  const el = document.createElement('div');
  el.className = 'steps';
  el.innerHTML = `${toggle ? '<button type="button" class="steps-toggle"></button>' : ''}
    <div class="steps-fold"><div class="steps-clip"><div class="steps-box" role="log" tabindex="0" aria-label="Process log"></div></div></div>`;
  const btn = el.querySelector('.steps-toggle'), fold = el.querySelector('.steps-fold'), box = el.querySelector('.steps-box');
  let next = 0, timer = 0, stopped = false, busy = null, atEnd = true;
  const toEnd = () => { if (atEnd) box.scrollTop = box.scrollHeight; };
  function setOpen(v) {
    open = v; fold.classList.toggle('open', v); fold.inert = !v;
    if (btn) { btn.textContent = v ? '▾ Show less' : '▸ Show more'; btn.setAttribute('aria-expanded', v); }
    toEnd();
  }
  // Follow new lines, unless the reader has scrolled up.
  box.addEventListener('scroll', () => { atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 24; });
  if (btn) btn.addEventListener('click', () => setOpen(!open));
  async function fetchNew() {
    const r = await api('GET', `/admin/api/steps/${key}?after=${next}`);
    next += r.lines.length;
    r.lines.forEach(l => {
      if (l.pct !== null && onPct) onPct(l.pct);
      if (!l.text) return;
      box.insertAdjacentHTML('beforeend', `<div class="steps-line${l.bad ? ' bad' : ''}"><time>${esc(l.t)}</time><span>${esc(l.text)}</span></div>`);
    });
    if (r.lines.length) toEnd();
    return r.found;
  }
  // One request at a time, or the same lines would be added twice. Resolves to false when there is no log.
  const refresh = () => (busy = busy || fetchNew().catch(() => false).finally(() => { busy = null; }));
  async function loop() { await refresh(); if (!stopped) timer = setTimeout(loop, 1000); }
  setOpen(open);
  if (live) loop();
  return {
    el, refresh, isOpen: () => open,
    async finish() { stopped = true; clearTimeout(timer); if (busy) await busy; await refresh(); },
    stop() { stopped = true; clearTimeout(timer); },
    empty: () => !box.children.length,
    show: () => setOpen(true),
  };
}
/* The newest training or Auto-tune log of each subject, so it can be read after the screen has closed. */
const lastLog = {
  get(subID) { try { return localStorage.getItem('emse-last-log-' + subID); } catch (e) { return null; } },
  set(subID, key) { try { localStorage.setItem('emse-last-log-' + subID, key); } catch (e) { /* storage blocked */ } },
  async view(sub) {
    const log = processLog(this.get(sub.subID), { open: true, live: false, toggle: false });
    const found = await log.refresh();
    const el = openModal({ title: `Last training log: ${sub.code}`, wide: true, body: '<div id="lastLogBody"></div>',
      buttons: [{ id: 'llOk', label: 'Close', cls: 'btn-primary', onClick: closeModal }] });
    if (found) el.querySelector('#lastLogBody').append(log.el);
    else el.querySelector('#lastLogBody').textContent = 'This log is no longer available. Logs are kept for 7 days.';
  },
};

/* ---------- WAITING SCREEN for slow server work ----------
   const done = showBusy({ title, reason, estimateSec, tips, steps }); ... await done(error);
   steps: key of the process log, adds "Show more". If the log is open when the work ends, or the
   work failed, the screen stays until Close is clicked, so the log can be read.
   Says what is running, why it takes time and roughly how long is left. It cannot be closed, and
   the page behind it is locked, so nobody starts the same job twice. After 5 seconds the tips
   start to rotate. The bar is an estimate, so it stops at 95% until the server really answers. */
const waitText = sec => sec < 55 ? `about ${Math.max(5, Math.ceil(sec / 5) * 5)} seconds`
  : `about ${Math.round(sec / 60) || 1} minute${Math.round(sec / 60) > 1 ? 's' : ''}`;
function showBusy({ title, reason, estimateSec, tips = [], steps }) {
  const el = document.createElement('div'), start = Date.now(), back = document.activeElement;
  el.className = 'modal-backdrop'; el.id = 'busyModal';
  el.innerHTML = `<div class="modal card busy-card" role="dialog" aria-modal="true" aria-labelledby="busyTitle" aria-describedby="busyReason" tabindex="-1">
    <div class="spinner" aria-hidden="true"></div>
    <div class="busy-title" id="busyTitle">${esc(title)}</div>
    <div class="busy-reason" id="busyReason">${esc(reason)}</div>
    ${estimateSec || steps ? '<div class="busy-track" aria-hidden="true"><div class="busy-bar"></div></div>' : ''}
    <div class="busy-time"></div>
    <div class="busy-tip" aria-live="polite"></div>
    <div class="busy-keep">Please keep this page open.</div>
    <button type="button" class="btn btn-primary busy-close" hidden>Close</button></div>`;
  const locked = [...document.body.children].filter(n => !n.inert && n.tagName !== 'SCRIPT');
  locked.forEach(n => { n.inert = true; });
  document.body.appendChild(el);
  el.firstElementChild.focus();
  const time = el.querySelector('.busy-time'), bar = el.querySelector('.busy-bar'), tip = el.querySelector('.busy-tip');
  const track = el.querySelector('.busy-track');
  let shown = -1, pct = 0, total = estimateSec, width = 0;
  const log = steps && processLog(steps, { onPct: p => {   // real progress replaces the estimate
    pct = p;
    const sec = (Date.now() - start) / 1000;
    if (p >= 10) total = sec * 100 / p;
  } });
  if (log) el.querySelector('.busy-keep').before(log.el);
  const tick = () => {
    const sec = (Date.now() - start) / 1000, s = Math.floor(sec);
    if (track) track.hidden = !total;
    const left = !total ? '' : sec < total ? ` · ${waitText(total - sec)} left` : ' · taking a little longer than expected, still working';
    time.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} elapsed${left}`;
    if (bar && total) bar.style.width = (width = Math.max(width, pct || Math.min(95, 100 * sec / total))) + '%';
    const n = sec < 5 || !tips.length ? -1 : Math.floor((sec - 5) / 7) % tips.length;
    if (n !== shown) { shown = n; tip.innerHTML = n < 0 ? '' : `<span>${esc(tips[n])}</span>`; }
  };
  tick();
  const timer = setInterval(tick, 500);
  const warn = e => { e.preventDefault(); };
  window.addEventListener('beforeunload', warn);
  return async function done(error) {
    const early = 600 - (Date.now() - start);   // a quick job should not just flash by
    if (early > 0) await new Promise(r => setTimeout(r, early));
    clearInterval(timer); window.removeEventListener('beforeunload', warn);
    if (log) await log.finish();
    if (log && !log.empty() && (error || log.isOpen())) {
      if (error) { log.show(); error.shown = true; }
      el.querySelector('.busy-title').textContent = error ? 'This did not finish' : 'Finished';
      el.querySelector('.busy-reason').textContent = error ? error.message : 'Everything below was done.';
      if (bar) bar.style.width = error ? bar.style.width : '100%';
      time.textContent = time.textContent.split(' · ')[0];
      ['.spinner', '.busy-tip', '.busy-keep'].forEach(q => el.querySelector(q).remove());
      const close = el.querySelector('.busy-close');
      close.hidden = false; close.focus();
      await new Promise(r => {
        close.addEventListener('click', r);
        el.addEventListener('keydown', e => { if (e.key === 'Escape') r(); });
      });
    }
    locked.forEach(n => { n.inert = false; });
    el.remove();
    if (back && document.body.contains(back)) back.focus();
  };
}
/* Training: the estimate is how long this subject took last time in this browser (none the first time). */
async function withTrainingScreen(sub, title, work) {
  const key = 'emse-train-sec-' + sub.subID;
  let last = 0;
  try { last = Number(localStorage.getItem(key)) || 0; } catch (e) { /* storage blocked */ }
  const start = Date.now(), steps = newStepsKey();
  let failed;
  const done = showBusy({ title, steps, estimateSec: last,
    reason: `The model is learning from all of ${sub.code}'s past student records, then being tested on how well it predicts. More records take longer.`,
    tips: ['XGBoost builds hundreds of small decision trees. Each new one corrects the mistakes of the ones before it.',
           'Lecturers can keep working. Predictions use the current model until a new one is active.',
           'The model is tested at every carry-mark checkpoint, so you can see how early in the semester it becomes reliable.',
           'Predictions that lecturers already made are kept.'] });
  try {
    const r = await work(steps);
    lastLog.set(sub.subID, steps);
    try { localStorage.setItem(key, String(Math.ceil((Date.now() - start) / 1000))); } catch (e) { /* storage blocked */ }
    return r;
  } catch (err) { failed = err; throw err; }   // done() marks it as shown when the screen displayed it
  finally { await done(failed); }
}

function toast(msg, tone) {
  const t = document.createElement('div');
  t.className = 'toast' + (tone ? ' toast-' + tone : '');
  t.setAttribute('role', 'status');
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 3600);
}


/* ---------- CHART THEME: read colors from CSS variables, restyle on theme toggle ---------- */
function cssVar(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }
function chartTheme() {
  return { grid: cssVar('--border-subtle'), tick: cssVar('--text-muted'), label: cssVar('--text-secondary'),
           atRisk: cssVar('--tier-at-risk'), monitor: cssVar('--tier-monitor'), onTrack: cssVar('--tier-on-track'), accent: cssVar('--accent-blue') };
}
/* Entry animation for a new chart, used as options.animation.
   'bar'   bars rise from the axis one after another (left to right; stacked segments bottom-up)
   'radar' each polygon grows out from the centre, one dataset after another
   Chart.js starts bars at the axis and radar points at the centre; this sets the pace and the
   stagger. The stagger applies to the first draw only, so a theme change restyles without
   replaying it. Off when the device asks for reduced motion.
   startDelay (ms) holds the whole chart back, e.g. to start several charts one after another. */
function chartMotion(kind, startDelay = 0) {
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return false;
  const step = kind === 'radar' ? 180 : 110;
  return {
    duration: kind === 'radar' ? 1100 : 900,
    easing: 'easeOutQuart',
    delay: ctx => (ctx.type === 'data' && ctx.mode === 'default' && !ctx.chart.$introDone)
      ? startDelay + (kind === 'radar' ? ctx.datasetIndex * step : ctx.dataIndex * step + ctx.datasetIndex * 60) : 0,
    onComplete: ({ chart }) => { chart.$introDone = true; }
  };
}

const _charts = [];
// colorsFn (optional): t => backgroundColor array for dataset 0, re-applied on theme change.
function registerChart(chart, colorsFn, extraFn) { _charts.push({ chart, colorsFn, extraFn }); return chart; }
document.addEventListener('themechange', () => {
  const t = chartTheme();
  styleChartTooltips();
  _charts.forEach(({ chart, colorsFn, extraFn }) => {
    if (!chart.canvas || !document.body.contains(chart.canvas)) return;
    // Set the colours in place: Chart.js options are proxies, and assigning one back into itself
    // (e.g. ax.ticks = ax.ticks) recurses until the stack overflows.
    Object.values(chart.options.scales || {}).forEach(ax => {
      if (ax.ticks) ax.ticks.color = t.tick;
      if (ax.grid) ax.grid.color = t.grid;
      if (ax.angleLines) ax.angleLines.color = t.grid;
      if (ax.pointLabels) ax.pointLabels.color = t.label;
    });
    if (extraFn) extraFn(chart, t);
    if (colorsFn) chart.data.datasets[0].backgroundColor = colorsFn(t);
    chart.update();
  });
});

/* ---------- LOGOUT + BACK BUTTON ----------
   Log out with replace(), so the dashboard is not left in the history for Back to return to.
   And if the browser still restores this page from its back/forward cache, check the
   session once and leave for the landing page when it is gone. */
document.addEventListener('click', e => {
  const a = e.target.closest('a[href="/logout"]');
  if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  if (document.querySelector('.is-leaving')) return;   // already logging out
  const label = a.querySelector('.nav-label') || a;
  a.classList.add('is-leaving'); a.setAttribute('aria-disabled', 'true');
  label.textContent = 'Logging out…';
  a.insertAdjacentHTML('afterbegin', '<span class="spinner spinner-sm" aria-hidden="true"></span>');
  window.location.replace('/logout');
});
window.addEventListener('pageshow', e => {
  if (!e.persisted) return;
  document.querySelectorAll('.is-leaving').forEach(a => {
    a.classList.remove('is-leaving'); a.removeAttribute('aria-disabled');
    a.querySelector('.spinner').remove(); (a.querySelector('.nav-label') || a).textContent = 'Log Out';
  });
  fetch('/api/me', { credentials: 'same-origin', cache: 'no-store' })
    .then(r => { if (r.status === 401) window.location.replace('/'); })
    .catch(() => { /* offline: leave the page as it is */ });
});

/* ---------- SERVER API ----------
   api('GET', '/student/api/subjects') -> parsed JSON. Throws an Error with the server's
   message on a non-2xx reply. A 401 means the session is gone: back to the landing page. */
window.pendingGets = 0;   // skeleton.js keeps the placeholder up until page data has arrived
async function api(method, url, body) {
  if (method !== 'GET') return request(method, url, body);
  window.pendingGets++;
  try { return await request(method, url, body); } finally { window.pendingGets--; }
}
async function request(method, url, body) {
  const opts = { method, headers: { 'Accept': 'application/json' }, credentials: 'same-origin' };
  if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  let res;
  try { res = await fetch(url, opts); } catch (e) { throw new Error('Cannot reach the server.'); }
  if (res.status === 401) { window.location.replace('/'); throw new Error('Signed out.'); }
  let data = null;
  try { data = await res.json(); } catch (e) { /* empty or HTML error page */ }
  if (!res.ok) throw new Error((data && data.error) || `Request failed (${res.status}).`);
  return data;
}

/* ---------- PASSWORD FIELDS: eye button on each, strength meter where a new one is chosen ----------
   Same markup and look as the eye on the login page (landing.html). */
const PW_EYES = `<svg class="pw-eye" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg><svg class="pw-eye-off" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.9 4.24A9.1 9.1 0 0 1 12 4c6.5 0 10 8 10 8a17.6 17.6 0 0 1-2.16 3.19M6.6 6.6A17.4 17.4 0 0 0 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/><path d="M14.1 14.1a3 3 0 0 1-4.2-4.2"/><line x1="2" y1="2" x2="22" y2="22"/></svg>`;
function pwField(id, label, { fresh = false, meter = false } = {}) {
  return `<div class="form-row"><label class="form-label" for="${id}">${esc(label)}</label>
    <div class="pw-wrap"><input class="text-input" id="${id}" type="password" autocomplete="${fresh ? 'new' : 'current'}-password"${meter ? ` data-meter aria-describedby="${id}-meter"` : ''}>
      <button type="button" class="pw-toggle" aria-label="Show password" aria-pressed="false" title="Show password">${PW_EYES}</button></div>
    ${meter ? `<div class="pw-meter" data-level="0"><div class="pw-bars" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
      <div class="pw-meter-text" id="${id}-meter" aria-live="polite"></div></div>` : ''}</div>`;
}
function showPassword(input, show) {
  const b = input.parentElement.querySelector('.pw-toggle'), text = show ? 'Hide password' : 'Show password';
  input.type = show ? 'text' : 'password';
  b.classList.toggle('on', show); b.setAttribute('aria-pressed', show); b.setAttribute('aria-label', text); b.title = text;
}
function clearPassword(input) {
  input.value = ''; showPassword(input, false);
  if ('meter' in input.dataset) paintMeter(input);
}
/* How hard a password is to guess: { level: 0 empty, 1 weak .. 4 strong, tip }. Mostly length, but the
   parts a guesser tries first (common words, runs like 1234 or aaaa, the user's own name, email or
   number) count as one character each. Advice only: the server's rule is still 8 characters. */
const PW_COMMON = ['password', 'qwerty', 'asdf', 'zxcv', 'letmein', 'welcome', 'iloveyou', 'monkey', 'dragon', 'football',
  'admin', 'student', 'lecturer', 'emse', 'login', 'master', 'secret', 'abc123'];
let pwOwn = [];   // the signed-in user's name parts, email name and ID number, set in loadSession
function passwordStrength(pw) {
  if (!pw) return { level: 0, tip: '' };
  if (pw.length < 8) return { level: 1, tip: `${8 - pw.length} more character${pw.length === 7 ? '' : 's'} needed` };
  const plain = s => s.toLowerCase().replace(/[@4]/g, 'a').replace(/0/g, 'o').replace(/3/g, 'e').replace(/[$5]/g, 's').replace(/[1!]/g, 'i');
  let left = plain(pw), known = false, own = false;
  const strip = (words, found) => words.map(plain).filter(w => w.length >= 3).sort((a, b) => b.length - a.length)
    .forEach(w => { if (left.includes(w)) { left = left.split(w).join('*'); found(); } });
  strip(pwOwn, () => { own = true; });
  strip(PW_COMMON, () => { known = true; });
  // Runs are looked for in the real characters, because the swaps above would hide 1234.
  let runs = 0;
  const low = pw.toLowerCase();
  for (let i = 0; i < low.length;) {
    let j = i + 1;
    const step = j < low.length ? low.charCodeAt(j) - low.charCodeAt(i) : 9;
    if (Math.abs(step) <= 1) while (j < low.length && low.charCodeAt(j) - low.charCodeAt(j - 1) === step) j++;
    if (j - i >= 3) { runs += j - i - 1; i = j; } else i++;
  }
  const kinds = [/[a-z]/, /[A-Z]/, /[0-9]/, /[^A-Za-z0-9]/].filter(r => r.test(pw)).length;
  const size = Math.min(left.length, pw.length - runs) + (kinds >= 3 ? 2 : 0);
  const level = size < 8 ? 1 : size < 11 ? 2 : size < 14 ? 3 : 4;
  const tip = level === 4 ? '' : own ? 'avoid your own name, email or ID number' : known ? 'avoid common words like "password"'
    : runs ? 'avoid runs like 1234 or aaaa' : 'make it longer; a few unrelated words work well';
  return { level, tip };
}
function paintMeter(input) {
  const { level, tip } = passwordStrength(input.value), m = input.closest('.form-row').querySelector('.pw-meter');
  m.dataset.level = level;
  m.querySelector('.pw-meter-text').innerHTML = level ? `<strong>${['', 'Weak', 'Fair', 'Good', 'Strong'][level]}</strong>${tip ? ': ' + esc(tip) : ''}` : '';
}
document.addEventListener('click', e => {
  const b = e.target.closest('.pw-toggle'); if (!b) return;
  const input = b.parentElement.querySelector('input');
  showPassword(input, input.type === 'password'); input.focus({ preventScroll: true });
});
document.addEventListener('input', e => { if (e.target.dataset && 'meter' in e.target.dataset) paintMeter(e.target); });

/* Signed-in user. Fills the name/avatar slots, and if the account still has its
   default password, blocks the page until a new one is set. Resolves only after that. */
async function loadSession() {
  const me = await api('GET', '/api/me');
  applyName(me.name);
  pwOwn = [...me.name.split(/\s+/), me.email.split('@')[0], me.no || ''];
  if (me.mustChangePassword) await forcePasswordChange();
  return me;
}
function forcePasswordChange() {
  return new Promise(resolve => {
    const el = document.createElement('div');
    el.className = 'modal-backdrop'; el.id = 'forcePwModal';
    el.innerHTML = `<div class="modal card" role="dialog" aria-modal="true" aria-label="Set a new password">
      <div class="modal-head"><div class="card-title">Set a new password</div></div>
      <div class="modal-body">
        <div class="preview-note" style="margin:0 0 12px;">Your account still uses its temporary password. Choose a new one to continue.</div>
        ${pwField('fpCur', 'Temporary password')}
        ${pwField('fpNew', 'New password (8+ characters)', { fresh: true, meter: true })}
        ${pwField('fpCon', 'Confirm new password', { fresh: true })}
        <div id="fpMsg"></div>
      </div>
      <div class="modal-foot"><a class="btn" href="/logout">Log Out</a><button class="btn btn-primary" id="fpSave">Save password</button></div>
    </div>`;
    document.body.appendChild(el);
    const say = m => { el.querySelector('#fpMsg').innerHTML = m ? `<div class="preview-error">${esc(m)}</div>` : ''; };
    el.querySelector('#fpSave').addEventListener('click', async () => {
      const cur = el.querySelector('#fpCur').value, nw = el.querySelector('#fpNew').value, con = el.querySelector('#fpCon').value;
      if (nw.length < 8) return say('New password must be at least 8 characters.');
      if (nw !== con) return say('The two new passwords do not match.');
      try { await api('POST', '/api/change-password', { currentPassword: cur, newPassword: nw }); }
      catch (err) { return say(err.message); }
      el.remove(); toast('Password updated.'); resolve();
    });
  });
}
function fmtDateTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return fmtDate(d) + ', ' + d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
}
// Tier code (predTier 0/1/2) -> CSS key used by the badges and dots.
const TIER_KEY = ['at-risk', 'monitor', 'on-track'];
const tierKey = t => (t === null || t === undefined ? 'pending' : TIER_KEY[t]);

/* ---------- PROFILE (shared by all three roles) ---------- */
function initialsOf(name) {
  const t = name.trim().split(/\s+/);
  return (((t[0] || '')[0] || '') + ((t[1] || '')[0] || '')).toUpperCase();
}
function applyName(name) {
  document.querySelectorAll('.user-name').forEach(e => { e.textContent = name; });
  document.querySelectorAll('.avatar').forEach(e => { e.textContent = initialsOf(name); });
  const w = document.querySelector('.welcome-text strong');
  // First name, keeping a leading title with it ("Dr. Aiman", not "Dr.").
  const parts = name.trim().split(/\s+/);
  if (w) w.textContent = /\.$/.test(parts[0]) && parts[1] ? parts[0] + ' ' + parts[1] : parts[0];
}
// p: { name, email, roleLabel, noLabel, no }. Email and numbers are identity fields: read-only here.
function initProfile(mountId, p) {
  const m = document.getElementById(mountId);
  const ro = (label, val) => `<div class="form-row"><label class="form-label">${esc(label)}</label><input class="text-input" value="${esc(val)}" disabled></div>`;
  m.innerHTML = `<div class="profile-grid">
    <div class="card">
      <div class="card-header"><div class="card-title">Personal information</div></div>
      <div class="form-row"><label class="form-label" for="pfName">Full name</label><input class="text-input" id="pfName" maxlength="100" value="${esc(p.name)}"></div>
      ${ro('Email (login)', p.email)}${p.no ? ro(p.noLabel, p.no) : ''}${ro('Role', p.roleLabel)}
      <div class="preview-note">Email and ID numbers are managed by an administrator.</div>
      <div id="pfNameMsg"></div>
      <div class="preview-actions"><button class="btn btn-primary" id="pfSave">Save changes</button></div>
    </div>
    <div class="card">
      <div class="card-header"><div class="card-title">Change password</div></div>
      ${pwField('pfCur', 'Current password')}
      ${pwField('pfNew', 'New password (8+ characters)', { fresh: true, meter: true })}
      ${pwField('pfCon', 'Confirm new password', { fresh: true })}
      <div id="pfPwMsg"></div>
      <div class="preview-actions"><button class="btn btn-primary" id="pfPw">Update password</button></div>
    </div></div>`;
  const say = (id, msg) => { document.getElementById(id).innerHTML = msg ? `<div class="preview-error">${esc(msg)}</div>` : ''; };
  document.getElementById('pfSave').addEventListener('click', async () => {
    const name = document.getElementById('pfName').value.trim();
    if (!name) return say('pfNameMsg', 'Full name cannot be blank.');
    if (name.length > 100) return say('pfNameMsg', 'Full name must be 100 characters or fewer.');
    try { await api('PATCH', '/api/profile', { name }); } catch (err) { return say('pfNameMsg', err.message); }
    say('pfNameMsg', ''); p.name = name; applyName(name); toast('Profile updated.');
  });
  document.getElementById('pfPw').addEventListener('click', async () => {
    const cur = document.getElementById('pfCur').value, nw = document.getElementById('pfNew').value, con = document.getElementById('pfCon').value;
    if (!cur) return say('pfPwMsg', 'Enter your current password.');
    if (nw.length < 8) return say('pfPwMsg', 'New password must be at least 8 characters.');
    if (nw === cur) return say('pfPwMsg', 'New password must differ from the current one.');
    if (nw !== con) return say('pfPwMsg', 'The two new passwords do not match.');
    try { await api('POST', '/api/change-password', { currentPassword: cur, newPassword: nw }); }
    catch (err) { return say('pfPwMsg', err.message); }
    say('pfPwMsg', ''); ['pfCur', 'pfNew', 'pfCon'].forEach(i => clearPassword(document.getElementById(i)));
    toast('Password updated.');
  });
}
/* ---------- WHY A TIER WAS PREDICTED (student My Results, lecturer My Classes and Reports) ----------
   Turns the SHAP values stored with a prediction (XGBoost TreeSHAP, log-odds) into one signed score per
   factor. POSITIVE always means it helps the student move up, negative that it holds them back:
     - below On Track, the score is what the factor adds to the next tier minus what it adds to the
       current one, i.e. how far it tips the model from this tier to the one above;
     - at On Track (or a prediction stored before the next tier was kept), toward On Track = helps,
       and away from At Risk / Monitor = helps.
   Carry marks that were not entered yet at that checkpoint are left out. */
const STUDY_LABEL = { 1: '< 2 h', 2: '2–5 h', 3: '5–10 h', 4: '> 10 h' };
const FACTOR_LABEL = { absences: 'Absences', study_time: 'Study time', past_failures: 'Past failures', activities: 'Activities' };
const factorLabel = f => FACTOR_LABEL[f] || f;
function helpScores(shap) {
  if (!shap) return null;
  const masked = new Set(shap.masked_features || []), next = shap.next_class;
  const score = (v, i) => (next ? next.values[i] - v : shap.class_index === 2 ? v : -v);
  return shap.feature_names.map((f, i) => ({ f, v: score(shap.values[i], i) }))
    .filter(x => !(masked.has(x.f) && /^CM\d$/.test(x.f)))
    .sort((a, b) => Math.abs(b.v) - Math.abs(a.v));
}
// The student's own value for one factor, in plain words. s: { cm, max, absences, study, fail, act }
function factorValue(s, f) {
  const m = /^CM(\d)$/.exec(f);
  if (m) { const k = +m[1] - 1, v = s.cm[k]; return v == null ? 'not entered' : `${v} / ${s.max[k]} (${Math.round(v / s.max[k] * 100)}%)`; }
  if (f === 'absences') return s.absences == null ? 'not recorded' : `${s.absences} absence${s.absences === 1 ? '' : 's'}`;
  if (f === 'study_time') return s.study ? `${STUDY_LABEL[s.study]} a week` : 'not recorded';
  if (f === 'past_failures') return s.fail == null ? 'not recorded' : `${s.fail} past failure${s.fail === 1 ? '' : 's'}`;
  if (f === 'activities') return s.act == null ? 'not recorded' : s.act ? 'takes part in activities' : 'no extra activities';
  return '';
}
function impactWord(v, max) { const r = Math.abs(v) / (max || 1); return r >= 0.6 ? 'strong' : r >= 0.25 ? 'moderate' : 'slight'; }

/* ---------- NUMBER FIELDS: up/down arrows for every number-only input ----------
   Covers type="number" and inputmode="decimal". Limits come from the input's min / max / step.
   Holding an arrow repeats; "change" fires once, on release. */
(() => {
  const NUMERIC = 'input[type="number"], input[inputmode="decimal"]:not(.tune-input)';   // tuning values have a slider instead
  const chevron = d => `<svg viewBox="0 0 12 12" aria-hidden="true"><path d="${d}"/></svg>`;

  function step(input, dir) {
    if (input.disabled || input.readOnly) return false;
    const size = Number(input.step) || 1, min = input.min === '' ? 0 : Number(input.min), max = input.max === '' ? Infinity : Number(input.max);
    const cur = input.value.trim() === '' ? NaN : Number(input.value);
    const next = String(Math.min(max, Math.max(min, Math.round((Number.isFinite(cur) ? cur + dir * size : min) * 100) / 100)));
    if (next === input.value) return false;
    input.value = next;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  }
  const commit = input => input.dispatchEvent(new Event('change', { bubbles: true }));

  function arrow(input, dir, label, path) {
    const b = document.createElement('button');
    b.type = 'button'; b.tabIndex = -1; b.setAttribute('aria-label', label); b.innerHTML = chevron(path);
    let wait = 0, repeat = 0, changed = false;
    const stop = () => { clearTimeout(wait); clearInterval(repeat); if (changed) { changed = false; commit(input); } };
    b.addEventListener('pointerdown', e => {
      if (e.button !== 0) return;
      e.preventDefault();
      changed = step(input, dir);
      wait = setTimeout(() => { repeat = setInterval(() => { changed = step(input, dir) || changed; }, 80); }, 400);
    });
    ['pointerup', 'pointerleave', 'pointercancel'].forEach(t => b.addEventListener(t, stop));
    return b;
  }

  function enhance(input) {
    if (input.parentElement.classList.contains('num-field')) return;
    const box = document.createElement('span'), arrows = document.createElement('span');
    box.className = 'num-field'; arrows.className = 'num-arrows';
    input.before(box);
    arrows.append(arrow(input, 1, 'Increase', 'M2.5 7.5 6 4l3.5 3.5'), arrow(input, -1, 'Decrease', 'M2.5 4.5 6 8l3.5-3.5'));
    box.append(input, arrows);
    if (input.type !== 'number') input.addEventListener('keydown', e => { // type="number" already does this
      const dir = e.key === 'ArrowUp' ? 1 : e.key === 'ArrowDown' ? -1 : 0;
      if (!dir) return;
      e.preventDefault();
      if (step(input, dir)) commit(input);
    });
  }

  const scan = () => document.querySelectorAll(NUMERIC).forEach(enhance);
  document.addEventListener('DOMContentLoaded', () => {
    scan();
    new MutationObserver(scan).observe(document.body, { childList: true, subtree: true }); // tables and popups drawn later
  });
})();

/* ---------- CHART TOOLTIPS: same look as the ones in tooltip.js, following the theme ---------- */
function styleChartTooltips() {
  if (!window.Chart) return;
  Object.assign(Chart.defaults.plugins.tooltip, {
    backgroundColor: cssVar('--bg-card-hover'), titleColor: cssVar('--text-primary'), bodyColor: cssVar('--text-primary'),
    borderColor: cssVar('--accent-blue'), borderWidth: 1, cornerRadius: 8, padding: 10, boxPadding: 4,
  });
}
document.addEventListener('DOMContentLoaded', styleChartTooltips);

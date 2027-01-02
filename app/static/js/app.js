/* Switch between the pages of a dashboard */

// Show one page and mark its sidebar tab
function switchView(viewId, navEl) {
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  const target = document.getElementById('view-' + viewId);
  if (target) {
    target.classList.add('active');
    // Start the loading placeholders in this tab
    if (window.triggerSkeletonsIn) window.triggerSkeletonsIn(target);
  }

  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
  if (navEl) navEl.classList.add('active');
}

// Enter or Space opens a menu item
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.nav-item[tabindex]').forEach(el => {
    // Let Enter and Space open a tab, like a click
    el.addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); el.click(); }
    });
  });
});

/* Sidebar */
const isPhoneLayout = () => window.matchMedia('(max-width: 980px)').matches;
// Close the sidebar drawer on phones
function closeDrawer() {
  document.querySelector('.sidebar').classList.remove('mobile-open');
  const backdrop = document.querySelector('.sidebar-backdrop');
  if (backdrop) backdrop.classList.remove('visible');
}
// Open or close the sidebar
function toggleSidebar() {
  const sidebar = document.querySelector('.sidebar');
  if (!sidebar) return;
  if (!isPhoneLayout()) { sidebar.classList.toggle('collapsed'); sidebar.classList.remove('peek'); return; }
  if (sidebar.classList.contains('mobile-open')) return closeDrawer();
  sidebar.classList.add('mobile-open');
  document.querySelector('.sidebar-backdrop').classList.add('visible');
}

// Open the collapsed sidebar while the mouse or keyboard is on it
document.addEventListener('DOMContentLoaded', () => {
  const sidebar = document.querySelector('.sidebar');
  if (!sidebar) return;
  let timer = 0;
  const peek = (on, delay) => { clearTimeout(timer); timer = setTimeout(() => sidebar.classList.toggle('peek', on), delay); };
  // Short delay before opening on hover
  sidebar.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse') peek(true, 120); });
  sidebar.addEventListener('pointerleave', () => peek(false, 150));
  sidebar.addEventListener('focusin', e => { if (e.target.matches(':focus-visible')) peek(true, 0); });
  sidebar.addEventListener('focusout', e => { if (!sidebar.contains(e.relatedTarget) && !sidebar.matches(':hover')) peek(false, 0); });
  sidebar.addEventListener('click', e => {
    if (!e.target.closest('.nav-item[tabindex]')) return;   // Not Log Out
    if (isPhoneLayout()) closeDrawer();
    else sidebar.classList.remove('collapsed');
  });
  const backdrop = document.querySelector('.sidebar-backdrop');
  // Tapping outside the drawer closes it
  if (backdrop) backdrop.addEventListener('click', closeDrawer);
  // Clear the dimmed page when leaving the phone layout
  window.addEventListener('resize', () => { if (!isPhoneLayout()) closeDrawer(); });
});

/* Shared helpers */
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
// Date as day, month and year
function fmtDate(d) {
  return (d || new Date()).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
}
// Compare headings without case, spaces or symbols
const normKey = h => String(h).toLowerCase().replace(/[^a-z0-9]/g, '');

// Read CSV text, separated by ',' or ';'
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

// SHA-256 of the text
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

// Spinner shown while a file is being checked
const checkingFile = (name, what) => `<div class="checking" role="status"><span class="spinner spinner-sm" aria-hidden="true"></span>Checking ${esc(name)}: ${esc(what)}…</div>`;
// Read a file as text, up to a size limit
function readFileText(file, maxBytes) {
  return new Promise((resolve, reject) => {
    if (file.size > maxBytes) return reject(new Error('File is larger than ' + Math.round(maxBytes / 1048576) + ' MB.'));
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => reject(new Error('Could not read the file.'));
    r.readAsText(file);
  });
}

/* Example CSV table and template download */
function csvExample({ title, file, cols, required, rows }) {
  return `<div class="csv-example">
    <div class="csv-example-head"><span>${esc(title)}</span>
      <button type="button" class="link-btn" data-template="${esc(cols.join(','))}" data-file="${esc(file)}">Download template</button></div>
    <div class="table-wrap"><table>
      <thead><tr>${cols.map(c => `<th>${esc(c)}${required.includes(c) ? '<span class="req" title="required">*</span>' : ''}</th>`).join('')}</tr></thead>
      <tbody>${rows.map(r => `<tr>${r.map(v => `<td>${esc(String(v))}</td>`).join('')}</tr>`).join('')}</tbody>
    </table></div></div>`;
}
// CSV rules shown above the file picker
const CSV_FORMAT_NOTE = `<div class="preview-note csv-format-note">Columns can be separated by commas <strong>,</strong> or semicolons <strong>;</strong> (one kind per file). Write decimals with a dot: 14.5, not 14,5. <strong>Excel workbooks (.xlsx) are not accepted</strong>: in Excel, use File → Save As → CSV UTF-8.</div>`;
// Download the template of the clicked button
document.addEventListener('click', e => {
  const b = e.target.closest('[data-template]'); if (!b) return;
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([b.dataset.template + '\r\n'], { type: 'text/csv' }));
  a.download = b.dataset.file;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
});

// Small count labels above a file preview
function statPills(items) {
  return '<div class="preview-stats">' + items.map(i =>
    `<div class="stat-pill tone-${i.tone || 'neutral'}"><b>${i.value}</b><span>${esc(i.label)}</span></div>`).join('') + '</div>';
}
// List why rows were rejected, six at most
function rejectList(reasons) {
  if (!reasons.length) return '';
  const shown = reasons.slice(0, 6).map(r => `<li>${esc(r)}</li>`).join('');
  const more = reasons.length > 6 ? `<li>…and ${reasons.length - 6} more</li>` : '';
  return `<ul class="reject-list">${shown}${more}</ul>`;
}

// Round close button that turns red, the same as on the login card
const closeX = attrs => `<button type="button" ${attrs}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M18 6L6 18M6 6l12 12"/></svg></button>`;
// Open a popup; wide makes it 680px
function openModal({ title, body, buttons, wide }) {
  closeModal();
  const el = document.createElement('div');
  el.className = 'modal-backdrop'; el.id = 'appModal';
  el.innerHTML = `<div class="modal card${wide ? ' modal-wide' : ''}" role="dialog" aria-modal="true" aria-label="${esc(title)}">
    <div class="modal-head"><div class="card-title">${esc(title)}</div>${closeX('class="close-x" data-close aria-label="Close"')}</div>
    <div class="modal-body">${body}</div>
    <div class="modal-foot">${(buttons || []).map(b => `<button class="btn ${b.cls || ''}" id="${b.id}" ${b.disabled ? 'disabled' : ''}>${esc(b.label)}</button>`).join('')}</div>
  </div>`;
  // Close when the X or the area outside is clicked
  el.addEventListener('click', e => { if (e.target === el || e.target.closest('[data-close]')) closeModal(); });
  // Connect each popup button to its action
  (buttons || []).forEach(b => { const n = el.querySelector('#' + b.id); if (n && b.onClick) n.addEventListener('click', b.onClick); });
  document.body.appendChild(el);
  return el;
}
// Close the open popup
function closeModal() { const m = document.getElementById('appModal'); if (m) m.remove(); }
// Escape closes the popup, unless work is still running
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !document.getElementById('busyModal')) closeModal(); });

/* Process log behind "Show more" */
const newStepsKey = () => 'run-' + [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, '0')).join('');
// Live list of the steps the server is working on
function processLog(key, { open = false, live = true, toggle = true, onPct } = {}) {
  const el = document.createElement('div');
  el.className = 'steps';
  el.innerHTML = `${toggle ? '<button type="button" class="steps-toggle"></button>' : ''}
    <div class="steps-fold"><div class="steps-clip"><div class="steps-box" role="log" tabindex="0" aria-label="Process log"></div></div></div>`;
  const btn = el.querySelector('.steps-toggle'), fold = el.querySelector('.steps-fold'), box = el.querySelector('.steps-box');
  let next = 0, timer = 0, stopped = false, busy = null, atEnd = true;
  const toEnd = () => { if (atEnd) box.scrollTop = box.scrollHeight; };
  // Show or hide the list
  function setOpen(v) {
    open = v; fold.classList.toggle('open', v); fold.inert = !v;
    if (btn) { btn.textContent = v ? '▾ Show less' : '▸ Show more'; btn.setAttribute('aria-expanded', v); }
    toEnd();
  }
  // Follow new lines unless scrolled up
  box.addEventListener('scroll', () => { atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 24; });
  // The Show more button
  if (btn) btn.addEventListener('click', () => setOpen(!open));
  // Get only the lines added since last time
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
  // One request at a time
  const refresh = () => (busy = busy || fetchNew().catch(() => false).finally(() => { busy = null; }));
  // Ask again one second after each answer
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
/* Latest log of each subject */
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

/* Waiting screen for slow work (the bar is an estimate) */
const waitText = sec => sec < 55 ? `about ${Math.max(5, Math.ceil(sec / 5) * 5)} seconds`
  : `about ${Math.round(sec / 60) || 1} minute${Math.round(sec / 60) > 1 ? 's' : ''}`;
// Popup that blocks the page while long work runs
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
  // Warn before the page is closed during the work
  window.addEventListener('beforeunload', warn);
  return async function done(error) {
    const early = 600 - (Date.now() - start);   // Show for a short minimum time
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
        // Wait until the person closes the finished popup
        close.addEventListener('click', r);
        el.addEventListener('keydown', e => { if (e.key === 'Escape') r(); });
      });
    }
    locked.forEach(n => { n.inert = false; });
    el.remove();
    if (back && document.body.contains(back)) back.focus();
  };
}
/* Remember how long training took */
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
  } catch (err) { failed = err; throw err; }   // Mark the log as seen
  finally { await done(failed); }
}

// Short message in the corner
function toast(msg, tone) {
  const t = document.createElement('div');
  t.className = 'toast' + (tone ? ' toast-' + tone : '');
  t.setAttribute('role', 'status');
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 3600);
}


/* Chart colours */
function cssVar(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }
// Chart colours of the current theme
function chartTheme() {
  return { grid: cssVar('--border-subtle'), tick: cssVar('--text-muted'), label: cssVar('--text-secondary'),
           atRisk: cssVar('--tier-at-risk'), monitor: cssVar('--tier-monitor'), onTrack: cssVar('--tier-on-track'), accent: cssVar('--accent-blue') };
}
/* Chart entry animation */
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

// Charts on the page, so a theme change can recolour them
const _charts = [];
// Restyle a chart when the theme changes
function registerChart(chart, colorsFn, extraFn) { _charts.push({ chart, colorsFn, extraFn }); return chart; }
// Recolour every chart when the theme changes
document.addEventListener('themechange', () => {
  const t = chartTheme();
  styleChartTooltips();
  _charts.forEach(({ chart, colorsFn, extraFn }) => {
    if (!chart.canvas || !document.body.contains(chart.canvas)) return;
    // Set colours in place to avoid endless recursion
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

/* Log out and block the Back button */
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
// Check the login again when the page comes back with the Back button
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

/* Call the server; a 401 returns to the landing page */
window.pendingGets = 0;   // Number of requests still loading
async function api(method, url, body) {
  if (method !== 'GET') return request(method, url, body);
  window.pendingGets++;
  try { return await request(method, url, body); } finally { window.pendingGets--; }
}
// Send one request and turn failures into readable errors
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

/* Password fields */
const PW_EYES = `<svg class="pw-eye" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg><svg class="pw-eye-off" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.9 4.24A9.1 9.1 0 0 1 12 4c6.5 0 10 8 10 8a17.6 17.6 0 0 1-2.16 3.19M6.6 6.6A17.4 17.4 0 0 0 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/><path d="M14.1 14.1a3 3 0 0 1-4.2-4.2"/><line x1="2" y1="2" x2="22" y2="22"/></svg>`;
// Password box with a show button and optional strength meter
function pwField(id, label, { fresh = false, meter = false } = {}) {
  return `<div class="form-row"><label class="form-label" for="${id}">${esc(label)}</label>
    <div class="pw-wrap"><input class="text-input" id="${id}" type="password" autocomplete="${fresh ? 'new' : 'current'}-password"${meter ? ` data-meter aria-describedby="${id}-meter"` : ''}>
      <button type="button" class="pw-toggle" aria-label="Show password" aria-pressed="false" title="Show password">${PW_EYES}</button></div>
    ${meter ? `<div class="pw-meter" data-level="0"><div class="pw-bars" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
      <div class="pw-meter-text" id="${id}-meter" aria-live="polite"></div></div>` : ''}</div>`;
}
// Show or hide what was typed
function showPassword(input, show) {
  const b = input.parentElement.querySelector('.pw-toggle'), text = show ? 'Hide password' : 'Show password';
  input.type = show ? 'text' : 'password';
  b.classList.toggle('on', show); b.setAttribute('aria-pressed', show); b.setAttribute('aria-label', text); b.title = text;
}
// Empty the box and hide it again
function clearPassword(input) {
  input.value = ''; showPassword(input, false);
  if ('meter' in input.dataset) paintMeter(input);
}
/* Password strength from 0 to 4 (advice only) */
const PW_COMMON = ['password', 'qwerty', 'asdf', 'zxcv', 'letmein', 'welcome', 'iloveyou', 'monkey', 'dragon', 'football',
  'admin', 'student', 'lecturer', 'emse', 'login', 'master', 'secret', 'abc123'];
let pwOwn = [];   // The user's own details, which make a password weaker
function passwordStrength(pw) {
  if (!pw) return { level: 0, tip: '' };
  if (pw.length < 8) return { level: 1, tip: `${8 - pw.length} more character${pw.length === 7 ? '' : 's'} needed` };
  const plain = s => s.toLowerCase().replace(/[@4]/g, 'a').replace(/0/g, 'o').replace(/3/g, 'e').replace(/[$5]/g, 's').replace(/[1!]/g, 'i');
  let left = plain(pw), known = false, own = false;
  const strip = (words, found) => words.map(plain).filter(w => w.length >= 3).sort((a, b) => b.length - a.length)
    .forEach(w => { if (left.includes(w)) { left = left.split(w).join('*'); found(); } });
  strip(pwOwn, () => { own = true; });
  strip(PW_COMMON, () => { known = true; });
  // Look for runs such as 1234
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
// Draw the strength meter
function paintMeter(input) {
  const { level, tip } = passwordStrength(input.value), m = input.closest('.form-row').querySelector('.pw-meter');
  m.dataset.level = level;
  m.querySelector('.pw-meter-text').innerHTML = level ? `<strong>${['', 'Weak', 'Fair', 'Good', 'Strong'][level]}</strong>${tip ? ': ' + esc(tip) : ''}` : '';
}
// The show password button
document.addEventListener('click', e => {
  const b = e.target.closest('.pw-toggle'); if (!b) return;
  const input = b.parentElement.querySelector('input');
  showPassword(input, input.type === 'password'); input.focus({ preventScroll: true });
});
// Update the meter while typing
document.addEventListener('input', e => { if (e.target.dataset && 'meter' in e.target.dataset) paintMeter(e.target); });

/* Load the user and force a password change if needed */
async function loadSession() {
  const me = await api('GET', '/api/me');
  applyName(me.name);
  pwOwn = [...me.name.split(/\s+/), me.email.split('@')[0], me.no || ''];
  if (me.mustChangePassword) await forcePasswordChange();
  return me;
}
// Popup that stays until a new password is set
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
    // Check and save the new password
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
// Date with the time
function fmtDateTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return fmtDate(d) + ', ' + d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
}
// Tier code to CSS name
const TIER_KEY = ['at-risk', 'monitor', 'on-track'];
// Turn a tier number into its name
const tierKey = t => (t === null || t === undefined ? 'pending' : TIER_KEY[t]);

/* Profile page */
function initialsOf(name) {
  const t = name.trim().split(/\s+/);
  return (((t[0] || '')[0] || '') + ((t[1] || '')[0] || '')).toUpperCase();
}
// Show the new name everywhere on the page
function applyName(name) {
  document.querySelectorAll('.user-name').forEach(e => { e.textContent = name; });
  document.querySelectorAll('.avatar').forEach(e => { e.textContent = initialsOf(name); });
  const w = document.querySelector('.welcome-text strong');
  // First name, with any title
  const parts = name.trim().split(/\s+/);
  if (w) w.textContent = /\.$/.test(parts[0]) && parts[1] ? parts[0] + ' ' + parts[1] : parts[0];
}
// Email and ID are read-only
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
  // Save the name
  document.getElementById('pfSave').addEventListener('click', async () => {
    const name = document.getElementById('pfName').value.trim();
    if (!name) return say('pfNameMsg', 'Full name cannot be blank.');
    if (name.length > 100) return say('pfNameMsg', 'Full name must be 100 characters or fewer.');
    try { await api('PATCH', '/api/profile', { name }); } catch (err) { return say('pfNameMsg', err.message); }
    say('pfNameMsg', ''); p.name = name; applyName(name); toast('Profile updated.');
  });
  // Save the new password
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
/* Turn SHAP values into scores: positive helps, negative holds back */
const STUDY_LABEL = { 1: '< 2 h', 2: '2–5 h', 3: '5–10 h', 4: '> 10 h' };
// Factor names as shown to people
const FACTOR_LABEL = { absences: 'Absences', study_time: 'Study time', past_failures: 'Past failures', activities: 'Activities' };
const factorLabel = f => FACTOR_LABEL[f] || f;
// Score each factor: above zero helps, below zero holds back
function helpScores(shap) {
  if (!shap) return null;
  const masked = new Set(shap.masked_features || []), next = shap.next_class;
  const score = (v, i) => (next ? next.values[i] - v : shap.class_index === 2 ? v : -v);
  return shap.feature_names.map((f, i) => ({ f, v: score(shap.values[i], i) }))
    .filter(x => !(masked.has(x.f) && /^CM\d$/.test(x.f)))
    .sort((a, b) => Math.abs(b.v) - Math.abs(a.v));
}
// The student's value for one factor
function factorValue(s, f) {
  const m = /^CM(\d)$/.exec(f);
  if (m) { const k = +m[1] - 1, v = s.cm[k]; return v == null ? 'not entered' : `${v} / ${s.max[k]} (${Math.round(v / s.max[k] * 100)}%)`; }
  if (f === 'absences') return s.absences == null ? 'not recorded' : `${s.absences} absence${s.absences === 1 ? '' : 's'}`;
  if (f === 'study_time') return s.study ? `${STUDY_LABEL[s.study]} a week` : 'not recorded';
  if (f === 'past_failures') return s.fail == null ? 'not recorded' : `${s.fail} past failure${s.fail === 1 ? '' : 's'}`;
  if (f === 'activities') return s.act == null ? 'not recorded' : s.act ? 'takes part in activities' : 'no extra activities';
  return '';
}
// Put the size of an effect into a word
function impactWord(v, max) { const r = Math.abs(v) / (max || 1); return r >= 0.6 ? 'strong' : r >= 0.25 ? 'moderate' : 'slight'; }

/* Up and down arrows for number fields */
(() => {
  const NUMERIC = 'input[type="number"], input[inputmode="decimal"]:not(.tune-input)';   // tuning values have a slider instead
  const chevron = d => `<svg viewBox="0 0 12 12" aria-hidden="true"><path d="${d}"/></svg>`;

  // Move the number one step up or down within its limits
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

  // One arrow button; holding it keeps counting
  function arrow(input, dir, label, path) {
    const b = document.createElement('button');
    b.type = 'button'; b.tabIndex = -1; b.setAttribute('aria-label', label); b.innerHTML = chevron(path);
    let wait = 0, repeat = 0, changed = false;
    const stop = () => { clearTimeout(wait); clearInterval(repeat); if (changed) { changed = false; commit(input); } };
    // Count once, then repeat while held
    b.addEventListener('pointerdown', e => {
      if (e.button !== 0) return;
      e.preventDefault();
      changed = step(input, dir);
      wait = setTimeout(() => { repeat = setInterval(() => { changed = step(input, dir) || changed; }, 80); }, 400);
    });
    // Stop counting when let go
    ['pointerup', 'pointerleave', 'pointercancel'].forEach(t => b.addEventListener(t, stop));
    return b;
  }

  // Add the two arrows to a number field
  function enhance(input) {
    if (input.parentElement.classList.contains('num-field')) return;
    const box = document.createElement('span'), arrows = document.createElement('span');
    box.className = 'num-field'; arrows.className = 'num-arrows';
    input.before(box);
    arrows.append(arrow(input, 1, 'Increase', 'M2.5 7.5 6 4l3.5 3.5'), arrow(input, -1, 'Decrease', 'M2.5 4.5 6 8l3.5-3.5'));
    box.append(input, arrows);
    if (input.type !== 'number') input.addEventListener('keydown', e => { // Already built in
      const dir = e.key === 'ArrowUp' ? 1 : e.key === 'ArrowDown' ? -1 : 0;
      if (!dir) return;
      e.preventDefault();
      if (step(input, dir)) commit(input);
    });
  }

  const scan = () => document.querySelectorAll(NUMERIC).forEach(enhance);
  // Add arrows to the fields already there and to later ones
  document.addEventListener('DOMContentLoaded', () => {
    scan();
    new MutationObserver(scan).observe(document.body, { childList: true, subtree: true }); // tables and popups drawn later
  });
})();

/* Chart tooltips */
function styleChartTooltips() {
  if (!window.Chart) return;
  Object.assign(Chart.defaults.plugins.tooltip, {
    backgroundColor: cssVar('--bg-card-hover'), titleColor: cssVar('--text-primary'), bodyColor: cssVar('--text-primary'),
    borderColor: cssVar('--accent-blue'), borderWidth: 1, cornerRadius: 8, padding: 10, boxPadding: 4,
  });
}
// Style the chart tooltips once the page is ready
document.addEventListener('DOMContentLoaded', styleChartTooltips);

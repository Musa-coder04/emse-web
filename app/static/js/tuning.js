/* Auto-tune panel */
(function () {
  // The values of each model, with their labels
  const FIELDS = {
    xgb: [['balanced', 'Class balancing'], ['learning_rate', 'Learning rate'], ['max_depth', 'Tree depth'], ['min_child_weight', 'Min child weight']],
    rf: [['balanced', 'Class balancing'], ['min_samples_leaf', 'Min samples per leaf'], ['max_depth', 'Tree depth']],
  };
  // Words shown to people
  const LEVEL = { quick: 'Quick', standard: 'Standard', thorough: 'Thorough' };
  const MODEL = { xgb: 'XGBoost', rf: 'Random Forest' };
  const CONFIRM = 'Auto-tune picked these values. Changing one discards its results. Change anyway?';
  const OTHER_SPLIT = 'The new model was tested on a different share of students than the current one, so their scores are not directly comparable';
  const DIFFERENT = 'Current model was trained on earlier data; scores are not directly comparable';
  // One part of the Learn more text
  const help = (name, who, what, tips) => `<section class="tune-help"><h4>${name} <span>${who}</span></h4>
    <p>${what}</p><ul>${tips.map(([k, v]) => `<li><strong>${k}:</strong> ${v}</li>`).join('')}</ul></section>`;
  // Full Learn more text
  const LEARN_MORE = `<p>These values control how the model learns from past students. Not sure what to pick? Use Auto-tune.</p>`
    + help('Train/test split', 'both models', 'Past students are divided in two. The model learns from the first part, then is tested on the rest, which it has never seen.', [
      ['80/20', 'recommended, especially with fewer records, because more are left to learn from.'],
      ['70/30', 'for when you have plenty of records. More students are tested, so the scores are steadier, but the model learns from fewer.'],
      ['Choose it first', 'pick one before training and keep it. Auto-tune never changes it, because switching to whichever split scores higher only makes the model look better than it is.']])
    + help('Class balancing', 'both models', 'Decides how much attention each tier gets while the model learns.', [
      ['On', 'tiers with few students count more, so the model gets better at spotting them. It may make a few more mistakes on the biggest tier.'],
      ['Off', 'every student counts the same, so the biggest tier has the most influence.']])
    + help('Learning rate', 'XGBoost', 'How big a step the model takes each time it corrects its mistakes.', [
      ['Lower', 'learns slowly and carefully. Too low and it learns too little.'],
      ['Higher', 'learns quickly, but can jump to wrong conclusions.']])
    + help('Tree depth', 'both models', 'How many questions in a row the model may ask about a student before deciding, such as "Is CM1 below 10?"', [
      ['Lower', 'keeps to simple, general patterns.'],
      ['Higher', 'finds finer patterns, but may memorise past students instead of learning from them.']])
    + help('Min child weight / Min samples per leaf', 'XGBoost / Random Forest', 'Roughly how many similar students are needed before the model makes a rule about them.', [
      ['Lower', 'can make rules for very small groups, even ones that happened by chance.'],
      ['Higher', 'only trusts patterns shared by more students.']])
    + `<p>To try your own values, change them, click <strong>Train with these values</strong>, and compare the scores. Nothing changes for lecturers until you click <strong>Apply Model</strong>.</p>`;
  // Number as a percentage
  const pct = v => (v == null ? '—' : (v * 100).toFixed(1) + '%');
  // Does this person prefer less motion?
  const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  // Number as text, blank if missing
  const fmt = v => (v == null ? '' : String(v));
  /* Slider and number field (learning rate uses a log scale) */
  function scale(kind, field, [lo, hi, integer]) {
    if (field === 'learning_rate') {
      const span = Math.log(hi / lo);
      return { min: 0, max: 100, step: 1, toPos: v => 100 * Math.log(v / lo) / span,
               toVal: p => String(Number((lo * Math.exp(span * p / 100)).toPrecision(2))) };
    }
    const noLimit = kind === 'rf' && field === 'max_depth';
    return { min: lo, max: noLimit ? hi + 1 : hi, step: integer ? 1 : 0.5,
             toPos: v => (v === null ? hi + 1 : v), toVal: p => (noLimit && p > hi ? '' : String(p)) };
  }

  // Set up the panel; returns what the page needs to control it
  window.initTuning = function ({ getSubject, onApplied }) {
    const root = document.getElementById('tunePanel');
    const autoBtn = document.getElementById('autoTuneBtn');
    const testSize = () => Number(document.getElementById('splitSel').value);
    let sub = null, st = null, open = false, timer = null, confirmed = false, showingResults = false, log = null, logJob = 0;
    const lastLogBtn = document.getElementById('lastLogBtn');

    // Values to show: the new ones or the current ones
    function values() { return st.pending && showingResults ? st.pending.settings : st.current; }
    // Models this subject trains
    function kinds() { return st.withRf ? ['xgb', 'rf'] : ['xgb']; }
    // Allowed range, as text
    function rangeText(kind, field) {
      const [lo, hi] = st.ranges[kind][field];
      return kind === 'rf' && field === 'max_depth' ? `${lo} – ${hi} · blank or far right = no limit` : `${lo} – ${hi}`;
    }

    // One value: label, slider and number box
    function fieldHtml(kind, field, label, v) {
      const id = `tune-${kind}-${field}`;
      if (field === 'balanced') {
        return `<div class="tune-field"><span class="tune-label" id="${id}-l">${label}</span>
          <button type="button" class="toggle${v ? ' on' : ''}" role="switch" aria-checked="${!!v}" aria-labelledby="${id}-l"
            data-kind="${kind}" data-field="${field}"></button><span class="tune-range">${v ? 'On' : 'Off'}</span></div>`;
      }
      const sc = scale(kind, field, st.ranges[kind][field]);
      const opts = st.suggestions[kind][field].filter(x => x != null).map(x => `<option value="${x}">`).join('');
      return `<div class="tune-field"><label class="tune-label" for="${id}">${label}</label>
        <div class="tune-row-input"><input class="tune-slider" type="range" id="${id}-s" min="${sc.min}" max="${sc.max}" step="${sc.step}"
          value="${sc.toPos(v == null ? null : Number(v))}" aria-label="${label} slider" aria-valuetext="${v == null ? 'No limit' : esc(fmt(v))}">
        <input class="tune-input" id="${id}" type="text" ${v == null || (kind === 'rf' && field === 'max_depth') ? 'placeholder="No limit" ' : ''}inputmode="decimal" list="${id}-dl" value="${esc(fmt(v))}"
          data-kind="${kind}" data-field="${field}" autocomplete="off"><datalist id="${id}-dl">${opts}</datalist></div>
        <span class="tune-range">${rangeText(kind, field)}</span><span class="tune-err" role="alert"></span></div>`;
    }

    // Table comparing current and new scores
    function scoresHtml() {
      const p = st.pending, cols = [['current', 'xgb', 'Current XGBoost'], ['new', 'xgb', 'New XGBoost']];
      if (st.withRf) cols.push(['current', 'rf', 'Current RF'], ['new', 'rf', 'New RF']);
      const cps = [...new Set([...Object.keys(p.new.xgb), ...Object.keys(p.new.rf || {})])].sort();
      const rows = cps.map(cp => `<tr class="tune-row"><td class="cell-name">${cp}</td>${cols.map(([w, k]) => {
        const r = (p[w][k] || {})[cp];
        return `<td class="cell-muted"><strong>${pct(r && r.macro_f1)}</strong> F1<br><span>${pct(r && r.accuracy)} acc.</span><br><span>${pct(r && r.at_risk_recall)} At Risk found</span></td>`;
      }).join('')}</tr>`).join('');
      return `<div class="table-wrap"><table class="tune-scores"><thead><tr><th>Checkpoint</th>${cols.map(c => `<th>${c[2]}</th>`).join('')}</tr></thead>
        <tbody>${rows}</tbody></table></div>${p.differentData ? `<div class="cell-muted tune-note">${DIFFERENT}</div>` : ''}${p.differentSplit ? `<div class="cell-muted tune-note">${OTHER_SPLIT}</div>` : ''}`;
    }

    // Redraw the whole panel
    function paint() {
      if (!sub || !st) { root.innerHTML = ''; return; }
      const v = values(), running = st.running && st.running.subID === sub.subID;
      const groups = kinds().map(k => `<div class="tune-group"><div class="tune-group-title">${MODEL[k]}</div>
        <div class="tune-grid">${FIELDS[k].map(([f, l]) => fieldHtml(k, f, l, (v[k] || {})[f])).join('')}</div></div>`).join('');
      const apply = st.pending && showingResults;
      root.innerHTML = `
        <button type="button" class="tune-toggle" aria-expanded="${open}" aria-controls="tuneBody">${open ? '▾' : '▸'} Tuning values</button>
        <div id="tuneBody" ${open ? '' : 'hidden'}>
          <fieldset class="tune-fields" ${running ? 'disabled' : ''}>${groups}</fieldset>
          <div class="tune-actions"><button type="button" class="btn" id="tuneLearn">Learn More</button>
            <button type="button" class="btn btn-primary tune-action" id="tuneAction" ${running ? 'disabled' : ''}>${apply ? 'Apply Model' : 'Train with these values'}</button></div>
          <div id="tuneFoot">${running ? progressHtml() : apply ? scoresHtml() : st.lastNote ? noteHtml() : ''}</div>
        </div>`;
      if (running) {
        if (logJob !== st.running.jobID) {
          if (log) log.stop();
          logJob = st.running.jobID; log = processLog('tune-' + logJob); lastLog.set(sub.subID, 'tune-' + logJob);
        }
        document.getElementById('tuneFoot').append(log.el);
      } else if (log) { log.stop(); log = null; logJob = 0; }
      lastLogBtn.hidden = !!running || !lastLog.get(sub.subID);
      const busyElsewhere = st.running && st.running.subID !== sub.subID;
      autoBtn.disabled = !!st.running || !st.autoAllowed;
      autoBtn.title = busyElsewhere ? `Auto-tune is already running for ${st.running.subCode}. Try again when it finishes.`
        : !st.autoAllowed ? (st.autoBlockedReason || '') : '';
    }

    // Update the bar without redrawing the log
    function paintProgress() {
      const foot = document.getElementById('tuneFoot');
      if (!open || !log || logJob !== st.running.jobID || !foot || !foot.contains(log.el)) return paint();
      const fresh = document.createElement('div'); fresh.innerHTML = progressHtml();
      const bar = foot.querySelector('.tune-progress'), now = fresh.querySelector('.tune-progress');
      bar.setAttribute('aria-valuenow', now.getAttribute('aria-valuenow'));
      bar.firstElementChild.style.width = now.firstElementChild.style.width;
      foot.querySelector('.tune-progress-text').innerHTML = fresh.querySelector('.tune-progress-text').innerHTML;
    }
    // Progress bar while Auto-tune runs
    function progressHtml() {
      const r = st.running, w = r.total ? Math.round(100 * r.done / r.total) : 0;
      return `<div class="tune-progress" role="progressbar" aria-valuemin="0" aria-valuemax="${r.total}" aria-valuenow="${r.done}">
        <div class="tune-bar" style="width:${w}%"></div></div><div class="cell-muted tune-progress-text">Trying combination ${Math.min(r.done + 1, r.total)} of ${r.total}${r.leftSec ? ` · <strong>${waitText(r.leftSec)} left</strong>` : ''}. You can leave this page; it keeps running.</div>
        <button type="button" class="btn btn-danger tune-stop" id="tuneStop">Stop Auto-tune</button>`;
    }
    // Why the last run stopped, with a way to try again
    function noteHtml() {
      const retry = /interrupted|stopped|too long|failed/i.test(st.lastNote) && st.autoAllowed;
      return `<div class="preview-error">${esc(st.lastNote)}${retry ? ' <a href="#" id="tuneRetry">Try again</a>' : ''}</div>`;
    }

    // Fade the button and block double-clicks
    function morphAction() {
      const b = document.getElementById('tuneAction');
      if (!b || reduced()) return;
      b.disabled = true; b.classList.add('tune-fade-in');
      setTimeout(() => { b.disabled = false; b.classList.remove('tune-fade-in'); }, 300);
    }
    // Show the score rows one after another
    function revealRows() {
      if (reduced()) return;
      document.querySelectorAll('.tune-row').forEach((r, i) => {
        r.style.opacity = '0';
        setTimeout(() => { r.style.transition = 'opacity .12s'; r.style.opacity = '1'; }, 120 * (i + 1));
      });
    }

    // Open the panel on the new results
    function showResults() {
      showingResults = true; confirmed = false; open = true;
      paint(); morphAction(); revealRows();
    }
    // Warning when the new model misses more At Risk students
    function riskHtml(w) {
      const p0 = v => Math.round(v * 100) + '%';
      return `<div class="risk-note"><p>On average, the new model found <strong>${p0(w.new)}</strong> of the At Risk students in the test records${
        w.why === 'drop' ? `. The current model found <strong>${p0(w.current)}</strong>` : ', so it missed more than half of them'}. Missed students are not flagged for early help.</p>
        ${w.balanced ? '' : '<p>Class balancing is off for XGBoost. Turning it on and clicking Train with these values usually finds more At Risk students, but may lower the other scores a little.</p>'}
        ${st.pending.differentData || st.pending.differentSplit ? '<p>The two models were tested on different students, so compare these numbers with care.</p>' : ''}</div>`;
    }
    // Ask before stopping Auto-tune
    function askStop() {
      const { jobID, done, total } = st.running, asked = sub;
      openModal({ title: `Stop Auto-tune for ${asked.code}?`,
        body: `<p>${done} of ${total} combinations are done. Stopping loses this progress, and a new run starts from the beginning. The current model stays as it is.</p>`,
        buttons: [
          { id: 'stopKeep', label: 'Keep running', onClick: closeModal },
          { id: 'stopYes', label: 'Stop', cls: 'btn-danger', onClick: async e => {
            e.currentTarget.disabled = true;
            try { await api('POST', `/admin/api/subjects/${asked.subID}/auto-tune/stop`, { jobID }); toast('Auto-tune stopped.'); }
            catch (err) { toast(err.message, 'bad'); }
            closeModal(); poll();
          } }] });
      document.getElementById('stopKeep').focus();
    }
    // Start using the new model
    async function applyPending(btn) {
      btn.disabled = true;
      try {
        const r = await api('POST', `/admin/api/subjects/${sub.subID}/apply`, { jobID: st.pending.jobID });
        open = false; toast(`${sub.code} model version ${r.version} is now active.`);
        await load(); showingResults = false; paint(); onApplied();
      } catch (err) { toast(err.message, 'bad'); await load(); paint(); }
    }
    // Keep typed values
    function snapshot() {
      return [...root.querySelectorAll('[data-kind]')].map(el => [el.dataset.kind, el.dataset.field,
        el.classList.contains('toggle') ? el.classList.contains('on') : el.value]);
    }
    // Put typed values back after a redraw
    function restore(snap) {
      snap.forEach(([k, f, v]) => {
        const el = root.querySelector(`[data-kind="${k}"][data-field="${f}"]`); if (!el) return;
        if (el.classList.contains('toggle')) {
          el.classList.toggle('on', v); el.setAttribute('aria-checked', v); el.nextElementSibling.textContent = v ? 'On' : 'Off';
        } else { el.value = v; syncSlider(el); }
      });
    }
    // Drop the results but keep what was typed
    function clearResults() { const snap = snapshot(); showingResults = false; paint(); restore(snap); morphAction(); }

    // Load this subject's tuning state
    async function load() {
      st = await api('GET', `/admin/api/subjects/${sub.subID}/tuning`);
      showingResults = !!st.pending;
    }
    // Check on a running Auto-tune
    async function poll() {
      clearTimeout(timer);
      if (!sub) return;
      const was = st && st.running && st.running.subID === sub.subID;
      try { await load(); } catch (err) { return toast(err.message, 'bad'); }
      const now = st.running && st.running.subID === sub.subID;
      if (now) { if (!was) open = true; paintProgress(); timer = setTimeout(poll, 2000); return; }
      if (was && st.pending) {
        const bar = document.querySelector('.tune-progress');
        if (bar && !reduced()) { bar.classList.add('tune-fade-out'); await new Promise(r => setTimeout(r, 200)); }
        showResults();
        return;
      }
      paint();
      if (st.running) timer = setTimeout(poll, 5000);  // Check again until the other run ends
    }

    // Check a typed value
    function check(el) {
      const { kind: k, field: f } = el.dataset, raw = el.value.trim(), [lo, hi, integer] = st.ranges[k][f];
      if (raw === '' && k === 'rf' && f === 'max_depth') return { value: null };
      const n = Number(raw);
      if (raw === '' || !Number.isFinite(n) || n < lo || n > hi || (integer && !Number.isInteger(n))) {
        return { error: `${integer ? 'Whole number' : 'Number'} from ${lo} to ${hi}.` };
      }
      return { value: n };
    }
    const showErr = (el, msg) => { el.closest('.tune-field').querySelector('.tune-err').textContent = msg || ''; };
    // Move the slider to the typed number
    function syncSlider(el) {
      const { kind, field } = el.dataset, r = check(el), s = document.getElementById(el.id + '-s');
      if (r.error) return;
      s.value = scale(kind, field, st.ranges[kind][field]).toPos(r.value);
      s.setAttribute('aria-valuetext', r.value === null ? 'No limit' : r.value);
    }
    // Read every box, or nothing if one is wrong
    function readValues() {
      const out = {}; let bad = false;
      kinds().forEach(k => {
        out[k] = {};
        FIELDS[k].forEach(([f]) => {
          const el = root.querySelector(`[data-kind="${k}"][data-field="${f}"]`);
          if (f === 'balanced') { out[k][f] = el.classList.contains('on'); return; }
          const r = check(el);
          showErr(el, r.error);
          if (r.error) bad = true; else out[k][f] = r.value;
        });
      });
      return bad ? null : out;
    }

    // Ask before changing a tuned value
    function onEdit(el, revert) {
      if (!showingResults || !st.pending) return;
      if (st.pending.kind === 'M' || confirmed) { clearResults(); return; }
      let decided = false;
      const modal = openModal({ title: 'Change a tuned value?', body: `<p>${CONFIRM}</p>`, buttons: [
        { id: 'tuneSure', label: "I'm sure", onClick: () => { decided = true; confirmed = true; closeModal(); clearResults(); } },
        { id: 'tuneCancel', label: 'Cancel', cls: 'btn-primary', onClick: () => { decided = true; closeModal(); revert(); } }] });
      document.getElementById('tuneCancel').focus();
      const obs = new MutationObserver(() => {
        if (!document.body.contains(modal)) { obs.disconnect(); if (!decided) revert(); }
      });
      obs.observe(document.body, { childList: true });
    }

    // Every button in the panel
    root.addEventListener('click', async e => {
      const t = e.target;
      if (t.closest('.tune-toggle')) { open = !open; paint(); return; }
      if (t.id === 'tuneLearn') { openModal({ title: 'Tuning values', body: LEARN_MORE, buttons: [{ id: 'tuneLmOk', label: 'Close', cls: 'btn-primary', onClick: closeModal }] }); return; }
      if (t.id === 'tuneStop') { askStop(); return; }
      if (t.id === 'tuneRetry') { e.preventDefault(); autoBtn.click(); return; }
      if (t.classList.contains('toggle') && t.dataset.field === 'balanced' && !t.closest('fieldset').disabled) {
        const flip = () => { t.classList.toggle('on'); const on = t.classList.contains('on');
          t.setAttribute('aria-checked', on); t.nextElementSibling.textContent = on ? 'On' : 'Off'; };
        flip(); onEdit(t, flip); return;
      }
      if (t.id !== 'tuneAction') return;
      if (showingResults && st.pending) {
        if (!st.pending.riskWarning) { applyPending(t); return; }
        openModal({ title: 'This model may miss At Risk students', body: riskHtml(st.pending.riskWarning), buttons: [
          { id: 'riskApply', label: 'Apply anyway', onClick: () => { closeModal(); applyPending(t); } },
          { id: 'riskCancel', label: 'Go back', cls: 'btn-primary', onClick: closeModal }] });
        document.getElementById('riskCancel').focus();
        return;
      }
      const settings = readValues(); if (!settings) return;
      t.disabled = true;
      try {
        const r = await withTrainingScreen(sub, `Training ${sub.code} with your values…`,
          steps => api('POST', `/admin/api/subjects/${sub.subID}/train-manual`, { settings, steps, testSize: testSize() }));
        st.pending = r.pending; st.lastNote = null; showResults();
      } catch (err) { const snap = snapshot(); if (!err.shown) toast(err.message, 'bad'); paint(); restore(snap); }
    });
    const inputOf = slider => document.getElementById(slider.id.slice(0, -2));
    root.addEventListener('input', e => {   // slider and number follow each other
      const t = e.target;
      if (t.classList.contains('tune-slider')) {
        const el = inputOf(t), { kind, field } = el.dataset;
        el.value = scale(kind, field, st.ranges[kind][field]).toVal(Number(t.value));
        t.setAttribute('aria-valuetext', el.value || 'No limit');
        showErr(el, '');
      } else if (t.classList.contains('tune-input')) { showErr(t, check(t).error); syncSlider(t); }
    });
    // Check a value once it is changed
    root.addEventListener('change', e => {
      const el = e.target.classList.contains('tune-slider') ? inputOf(e.target) : e.target;
      if (!el.classList.contains('tune-input')) return;
      // Cancel restores the tuned value
      onEdit(el, () => { el.value = fmt(st.pending.settings[el.dataset.kind][el.dataset.field]); showErr(el, ''); syncSlider(el); });
    });
    // Text of the start alert
    function alertHtml(p) {
      const r = p.records, row = (k, v) => `<div class="tune-alert-row"><dt>${k}</dt><dd>${v}</dd></div>`;
      const search = kinds().map(k => `${p.combinations[k]} ${MODEL[k]}`).join(' + ');
      return `<dl class="tune-alert">
          ${row('Records', `<strong>${r.total}</strong><span>${r.tuning} for tuning, ${r.test} kept for the final test${r.skipped ? `. ${r.skipped} left out without both CM1 and CM2` : ''}</span>`)}
          ${row('<label for="autoLevel">Search</label>', `<select class="select-input" id="autoLevel" aria-describedby="autoSize autoTime">${Object.entries(LEVEL).map(([k, name]) => `<option value="${k}"${k === p.level ? ' selected' : ''}>${name}</option>`).join('')}</select>
            <span id="autoSize">${p.total} combinations${kinds().length > 1 ? ` (${search})` : ''}. A more thorough search takes longer and may find better values.</span>`)}
          ${row('Estimated time', `<strong id="autoTime" role="status">${esc(waitText(p.estimateSec).replace(/^a/, 'A'))}</strong><span>Depends on how busy this computer is.</span>`)}
        </dl><p>You can leave the page while it runs. Nothing changes for lecturers until you click Apply Model.</p>
        ${st.pending ? '<p>The results waiting on this page have not been applied. Starting a new run discards them.</p>' : ''}`;
    }
    // Show what the run will use, then start it
    autoBtn.addEventListener('click', async () => {
      if (!sub) return;
      const asked = sub, size = testSize();
      autoBtn.disabled = true;
      // Ask for the numbers of one level, or of the saved level
      const ask = level => api('GET', `/admin/api/subjects/${asked.subID}/auto-tune-preview?testSize=${size}${level ? '&level=' + level : ''}`);
      let p;
      try { p = await ask(); }
      catch (err) { toast(err.message, 'bad'); return poll(); }
      if (sub !== asked) return;
      autoBtn.disabled = false;
      const modal = openModal({ title: `Start Auto-tune for ${asked.code}?`, body: alertHtml(p), buttons: [
        { id: 'autoCancel', label: 'Cancel', onClick: closeModal },
        { id: 'autoStart', label: 'Start', cls: 'btn-primary', onClick: () => { closeModal(); startAuto(size, p.level); } }] });
      const start = modal.querySelector('#autoStart');
      start.focus();
      // Show the numbers of the chosen level; Start saves it
      modal.addEventListener('change', async e => {
        if (e.target.id !== 'autoLevel') return;
        const level = e.target.value;
        start.disabled = e.target.disabled = true;
        try { p = await ask(level); }
        catch (err) { toast(err.message, 'bad'); }
        modal.querySelector('.modal-body').innerHTML = alertHtml(p);
        start.disabled = false;
        modal.querySelector('#autoLevel').focus();
      });
    });
    // Start Auto-tune with the chosen level
    async function startAuto(size, level) {
      autoBtn.disabled = true;
      try { await api('POST', `/admin/api/subjects/${sub.subID}/auto-tune`, { testSize: size, level }); open = true; poll(); }
      catch (err) { toast(err.message, 'bad'); poll(); }
    }

    return {
      async render() {
        clearTimeout(timer);
        sub = getSubject(); st = null; confirmed = false;
        if (log) { log.stop(); log = null; logJob = 0; }
        if (!sub) { root.innerHTML = ''; autoBtn.disabled = true; lastLogBtn.hidden = true; return; }
        await poll();
      },
    };
  };
})();

/* Auto-tune panel on the admin Model Configuration page.
   initTuning({ getSubject, onApplied }) -> { render() }.
   Uses the globals api, esc, openModal, closeModal and toast from app.js. */
(function () {
  const FIELDS = {
    xgb: [['balanced', 'Class balancing'], ['learning_rate', 'Learning rate'], ['max_depth', 'Tree depth'], ['min_child_weight', 'Min child weight']],
    rf: [['balanced', 'Class balancing'], ['min_samples_leaf', 'Min samples per leaf'], ['max_depth', 'Tree depth']],
  };
  const MODEL = { xgb: 'XGBoost', rf: 'Random Forest' };
  const CONFIRM = 'Auto-tune picked these values. Changing one discards its results. Change anyway?';
  const DIFFERENT = 'Current model was trained on earlier data; scores are not directly comparable';
  const help = (name, who, what, tips) => `<section class="tune-help"><h4>${name} <span>${who}</span></h4>
    <p>${what}</p><ul>${tips.map(([k, v]) => `<li><strong>${k}:</strong> ${v}</li>`).join('')}</ul></section>`;
  const LEARN_MORE = `<p>These values control how the model learns from past students. Not sure what to pick? Use Auto-tune.</p>`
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
  const pct = v => (v == null ? '—' : (v * 100).toFixed(1) + '%');
  const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const fmt = v => (v == null ? '' : String(v));

  window.initTuning = function ({ getSubject, onApplied }) {
    const root = document.getElementById('tunePanel');
    const autoBtn = document.getElementById('autoTuneBtn');
    let sub = null, st = null, open = false, timer = null, confirmed = false, showingResults = false;

    function values() { return st.pending && showingResults ? st.pending.settings : st.current; }
    function kinds() { return st.withRf ? ['xgb', 'rf'] : ['xgb']; }
    function rangeText(kind, field) {
      const [lo, hi] = st.ranges[kind][field];
      return kind === 'rf' && field === 'max_depth' ? `${lo} – ${hi} · blank = no limit` : `${lo} – ${hi}`;
    }

    function fieldHtml(kind, field, label, v) {
      const id = `tune-${kind}-${field}`;
      if (field === 'balanced') {
        return `<div class="tune-field"><span class="tune-label" id="${id}-l">${label}</span>
          <button type="button" class="toggle${v ? ' on' : ''}" role="switch" aria-checked="${!!v}" aria-labelledby="${id}-l"
            data-kind="${kind}" data-field="${field}"></button><span class="tune-range">${v ? 'On' : 'Off'}</span></div>`;
      }
      const opts = st.suggestions[kind][field].filter(x => x != null).map(x => `<option value="${x}">`).join('');
      return `<div class="tune-field"><label class="tune-label" for="${id}">${label}</label>
        <input class="tune-input" id="${id}" type="text" inputmode="decimal" list="${id}-dl" value="${esc(fmt(v))}"
          data-kind="${kind}" data-field="${field}" autocomplete="off"><datalist id="${id}-dl">${opts}</datalist>
        <span class="tune-range">${rangeText(kind, field)}</span><span class="tune-err" role="alert"></span></div>`;
    }

    function scoresHtml() {
      const p = st.pending, cols = [['current', 'xgb', 'Current XGBoost'], ['new', 'xgb', 'New XGBoost']];
      if (st.withRf) cols.push(['current', 'rf', 'Current RF'], ['new', 'rf', 'New RF']);
      const cps = [...new Set([...Object.keys(p.new.xgb), ...Object.keys(p.new.rf || {})])].sort();
      const rows = cps.map(cp => `<tr class="tune-row"><td class="cell-name">${cp}</td>${cols.map(([w, k]) => {
        const r = (p[w][k] || {})[cp];
        return `<td class="cell-muted"><strong>${pct(r && r.macro_f1)}</strong> F1<br><span>${pct(r && r.accuracy)} acc.</span></td>`;
      }).join('')}</tr>`).join('');
      return `<div class="table-wrap"><table class="tune-scores"><thead><tr><th>Checkpoint</th>${cols.map(c => `<th>${c[2]}</th>`).join('')}</tr></thead>
        <tbody>${rows}</tbody></table></div>${p.differentData ? `<div class="cell-muted tune-note">${DIFFERENT}</div>` : ''}`;
    }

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
      const busyElsewhere = st.running && st.running.subID !== sub.subID;
      autoBtn.disabled = !!st.running || !st.autoAllowed;
      autoBtn.title = busyElsewhere ? `Auto-tune is already running for ${st.running.subCode}. Try again when it finishes.`
        : !st.autoAllowed ? (st.autoBlockedReason || '') : '';
    }

    function progressHtml() {
      const r = st.running, w = r.total ? Math.round(100 * r.done / r.total) : 0;
      return `<div class="tune-progress" role="progressbar" aria-valuemin="0" aria-valuemax="${r.total}" aria-valuenow="${r.done}">
        <div class="tune-bar" style="width:${w}%"></div></div><div class="cell-muted tune-progress-text">Trying ${Math.min(r.done + 1, r.total)} of ${r.total}…</div>`;
    }
    function noteHtml() {
      const retry = /interrupted|too long|failed/i.test(st.lastNote) && st.autoAllowed;
      return `<div class="preview-error">${esc(st.lastNote)}${retry ? ' <a href="#" id="tuneRetry">Try again</a>' : ''}</div>`;
    }

    // Cross-fade the action button; it stays disabled for the fade so a double-click cannot apply.
    function morphAction() {
      const b = document.getElementById('tuneAction');
      if (!b || reduced()) return;
      b.disabled = true; b.classList.add('tune-fade-in');
      setTimeout(() => { b.disabled = false; b.classList.remove('tune-fade-in'); }, 300);
    }
    function revealRows() {
      if (reduced()) return;
      document.querySelectorAll('.tune-row').forEach((r, i) => {
        r.style.opacity = '0';
        setTimeout(() => { r.style.transition = 'opacity .12s'; r.style.opacity = '1'; }, 120 * (i + 1));
      });
    }

    function showResults() {
      showingResults = true; confirmed = false; open = true;
      paint(); morphAction(); revealRows();
    }
    // Keep what the admin typed when the panel is redrawn.
    function snapshot() {
      return [...root.querySelectorAll('[data-kind]')].map(el => [el.dataset.kind, el.dataset.field,
        el.classList.contains('toggle') ? el.classList.contains('on') : el.value]);
    }
    function restore(snap) {
      snap.forEach(([k, f, v]) => {
        const el = root.querySelector(`[data-kind="${k}"][data-field="${f}"]`); if (!el) return;
        if (el.classList.contains('toggle')) {
          el.classList.toggle('on', v); el.setAttribute('aria-checked', v); el.nextElementSibling.textContent = v ? 'On' : 'Off';
        } else { el.value = v; }
      });
    }
    function clearResults() { const snap = snapshot(); showingResults = false; paint(); restore(snap); morphAction(); }

    async function load() {
      st = await api('GET', `/admin/api/subjects/${sub.subID}/tuning`);
      showingResults = !!st.pending;
    }
    async function poll() {
      clearTimeout(timer);
      if (!sub) return;
      const was = st && st.running && st.running.subID === sub.subID;
      try { await load(); } catch (err) { return toast(err.message, 'bad'); }
      const now = st.running && st.running.subID === sub.subID;
      if (now) { open = true; paint(); timer = setTimeout(poll, 2000); return; }
      if (was && st.pending) {
        const bar = document.querySelector('.tune-progress');
        if (bar && !reduced()) { bar.classList.add('tune-fade-out'); await new Promise(r => setTimeout(r, 200)); }
        showResults();
        return;
      }
      paint();
      if (st.running) timer = setTimeout(poll, 5000);  // another subject is tuning: re-check until it ends
    }

    function readValues() {
      const out = {}; let bad = false;
      kinds().forEach(k => {
        out[k] = {};
        FIELDS[k].forEach(([f]) => {
          const el = root.querySelector(`[data-kind="${k}"][data-field="${f}"]`);
          if (f === 'balanced') { out[k][f] = el.classList.contains('on'); return; }
          const raw = el.value.trim(), err = el.closest('.tune-field').querySelector('.tune-err');
          const [lo, hi, integer] = st.ranges[k][f], blankOk = k === 'rf' && f === 'max_depth';
          err.textContent = '';
          if (raw === '' && blankOk) { out[k][f] = null; return; }
          const n = Number(raw);
          if (raw === '' || !Number.isFinite(n) || n < lo || n > hi || (integer && !Number.isInteger(n))) {
            err.textContent = `${integer ? 'Whole number' : 'Number'} from ${lo} to ${hi}.`; bad = true; return;
          }
          out[k][f] = n;
        });
      });
      return bad ? null : out;
    }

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

    root.addEventListener('click', async e => {
      const t = e.target;
      if (t.closest('.tune-toggle')) { open = !open; paint(); return; }
      if (t.id === 'tuneLearn') { openModal({ title: 'Tuning values', body: LEARN_MORE, buttons: [{ id: 'tuneLmOk', label: 'Close', cls: 'btn-primary', onClick: closeModal }] }); return; }
      if (t.id === 'tuneRetry') { e.preventDefault(); autoBtn.click(); return; }
      if (t.classList.contains('toggle') && t.dataset.field === 'balanced' && !t.closest('fieldset').disabled) {
        const flip = () => { t.classList.toggle('on'); const on = t.classList.contains('on');
          t.setAttribute('aria-checked', on); t.nextElementSibling.textContent = on ? 'On' : 'Off'; };
        flip(); onEdit(t, flip); return;
      }
      if (t.id !== 'tuneAction') return;
      if (showingResults && st.pending) {
        t.disabled = true;
        try {
          const r = await api('POST', `/admin/api/subjects/${sub.subID}/apply`, { jobID: st.pending.jobID });
          open = false; toast(`${sub.code} model version ${r.version} is now active.`);
          await load(); showingResults = false; paint(); onApplied();
        } catch (err) { toast(err.message, 'bad'); await load(); paint(); }
        return;
      }
      const settings = readValues(); if (!settings) return;
      t.disabled = true; t.textContent = 'Training…';
      try {
        const r = await api('POST', `/admin/api/subjects/${sub.subID}/train-manual`, { settings });
        st.pending = r.pending; st.lastNote = null; showResults();
      } catch (err) { const snap = snapshot(); toast(err.message, 'bad'); paint(); restore(snap); }
    });
    root.addEventListener('change', e => {
      const el = e.target; if (!el.classList.contains('tune-input')) return;
      // Cancel puts back the value of the result on screen (the tuned value).
      onEdit(el, () => { el.value = fmt(st.pending.settings[el.dataset.kind][el.dataset.field]); });
    });
    autoBtn.addEventListener('click', async () => {
      if (!sub) return;
      autoBtn.disabled = true;
      try { await api('POST', `/admin/api/subjects/${sub.subID}/auto-tune`); open = true; poll(); }
      catch (err) { toast(err.message, 'bad'); poll(); }
    });

    return {
      async render() {
        clearTimeout(timer);
        sub = getSubject(); st = null; confirmed = false;
        if (!sub) { root.innerHTML = ''; autoBtn.disabled = true; return; }
        await poll();
      },
    };
  };
})();

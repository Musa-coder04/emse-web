/* Light / System / Dark switch */
(function () {
  const pill = document.getElementById('themePill');
  if (!pill) return;   // page without the pill
  const root = document.documentElement;
  const mq = matchMedia('(prefers-color-scheme: dark)');
  const stops = [...pill.querySelectorAll('button')], MODES = ['light', 'system', 'dark'];
  let pref = root.getAttribute('data-theme-mode') || 'system';

  function setMode(m) {
    pref = m;
    const theme = m === 'system' ? (mq.matches ? 'dark' : 'light') : m;
    const changed = root.getAttribute('data-theme') !== theme;
    root.setAttribute('data-theme', theme);
    root.setAttribute('data-theme-mode', m);
    try { localStorage.setItem('emse-theme-mode', m); localStorage.setItem('emse-theme', theme); } catch (e) { /* storage unavailable */ }
    pill.style.setProperty('--i', MODES.indexOf(m));
    stops.forEach((b, i) => { const on = MODES[i] === m; b.setAttribute('aria-checked', on); b.tabIndex = on ? 0 : -1; });
    // Tell the charts to restyle
    if (changed) document.dispatchEvent(new CustomEvent('themechange', { detail: { theme } }));
  }

  const canHover = matchMedia('(hover:hover)').matches;
  let closeTimer;
  const setOpen = v => { clearTimeout(closeTimer); pill.classList.toggle('open', v); };
  // Expand on hover, focus or tap
  stops.forEach(b => {
    b.onclick = () => {
      if (!pill.classList.contains('open')) { setOpen(true); return; }
      setMode(b.dataset.mode);
      if (!canHover) closeTimer = setTimeout(() => setOpen(false), 350);
    };
  });
  if (canHover) {
    pill.addEventListener('mouseenter', () => setOpen(true));
    pill.addEventListener('mouseleave', () => { closeTimer = setTimeout(() => setOpen(false), 250); });
  }
  pill.addEventListener('focusin', e => { if (e.target.matches(':focus-visible')) setOpen(true); });
  pill.addEventListener('focusout', e => { if (!pill.contains(e.relatedTarget)) setOpen(false); });
  document.addEventListener('pointerdown', e => { if (!pill.contains(e.target)) setOpen(false); });
  pill.addEventListener('keydown', e => {
    const i = MODES.indexOf(pref);
    let n = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: 2 }[e.key];
    if (n === undefined) return;
    e.preventDefault(); e.stopPropagation(); // Arrow keys move between options
    n = (n + 3) % 3; setOpen(true); setMode(MODES[n]); stops[n].focus();
  });
  mq.addEventListener('change', () => { if (pref === 'system') setMode('system'); });
  setMode(pref);
})();

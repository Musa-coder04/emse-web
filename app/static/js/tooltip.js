/* ---------- TOOLTIPS: anything with a title gets our own tooltip ----------
   The title is set aside while ours shows (so the browser's does not) and put back afterwards. */
(() => {
  let owner = null, tip = null, timer = 0;

  // A title rewritten while ours shows (Show/Hide password) becomes our new text
  const watch = new MutationObserver(() => {
    const text = owner && owner.getAttribute('title');
    if (text === null) return;
    owner.dataset.tip = text; owner.removeAttribute('title');
    if (tip) tip.textContent = text;
  });

  function hide() {
    clearTimeout(timer);
    watch.disconnect();
    if (tip) tip.remove();
    if (owner) { owner.setAttribute('title', owner.dataset.tip); delete owner.dataset.tip; }
    owner = tip = null;
  }
  function show(el, delay) {
    if (el === owner) return;
    hide();
    const text = el.getAttribute('title');
    if (!text) return;
    owner = el; el.dataset.tip = text; el.removeAttribute('title');
    watch.observe(el, { attributes: true, attributeFilter: ['title'] });
    timer = setTimeout(() => {
      if (!el.isConnected) return hide();
      tip = document.createElement('div');
      tip.className = 'tip'; tip.setAttribute('role', 'tooltip'); tip.textContent = el.dataset.tip;
      document.body.appendChild(tip);
      const r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
      tip.style.left = Math.max(8, Math.min(document.documentElement.clientWidth - w - 8, r.left + r.width / 2 - w / 2)) + 'px';
      tip.style.top = (r.top - h - 8 >= 8 ? r.top - h - 8 : r.bottom + 8) + 'px';
    }, delay);
  }
  const find = node => node instanceof Element ? node.closest('[title], [data-tip]') : null;

  document.addEventListener('pointerover', e => {
    const el = find(e.target);
    // A tap on a working button just does its job; a tooltip would only be left hanging there
    if (!el || (e.pointerType !== 'mouse' && el.matches('button:not(:disabled)'))) return hide();
    show(el, e.pointerType === 'mouse' ? 250 : 0);
  });
  document.addEventListener('pointerdown', e => { if (e.pointerType === 'mouse') { clearTimeout(timer); if (tip) tip.remove(); tip = null; } });
  document.addEventListener('focusin', e => { const el = find(e.target); if (el && e.target.matches(':focus-visible')) show(el, 0); });
  document.addEventListener('focusout', hide);
  document.addEventListener('keydown', e => { if (e.key === 'Escape' || e.key === 'Home') hide(); });
  addEventListener('wheel', hide, { passive: true, capture: true });
  addEventListener('scroll', hide, true);
})();

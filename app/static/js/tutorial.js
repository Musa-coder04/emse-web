/* Tutorial page and guided tour; the steps are in tutorial-steps.js */
(function () {
  // Where the pictures are
  const PICTURES = '/static/img/tutorial/';
  const BAR = 52, GAP = 14;   // Height of the progress bar, and space around the explanation
  const MOVE_MS = 750;        // How long the highlight takes to reach the next element
  let role = '', boxes = {};
  // Small helpers for the theme, pictures and sidebar
  const theme = () => document.documentElement.getAttribute('data-theme');
  const picture = view => `${PICTURES}${role}/${view}-${theme() === 'light' ? 'light' : 'dark'}.webp`;
  const navItem = view => document.querySelector(`.nav-item[onclick*="'${view}'"]`);
  const shell = () => document.querySelector('.app-shell');
  const modalOpen = () => !!document.getElementById('appModal');

  /* Tutorial page */
  let page = null;
  // One sidebar tab, with its numbered picture
  function sectionHtml(p, first) {
    return `<details class="tut-section" data-view="${p.view}"${first ? ' open' : ''}><summary>${esc(p.label)}</summary>
      <div class="tut-body"><div class="tut-picture"><div class="tut-marks-area"><img alt="Example of the ${esc(p.label)} page"><div class="tut-marks"></div></div></div>
      <ol class="tut-list">${p.steps.map(s => `<li><strong>${esc(s.title)}</strong><span>${esc(s.text)}</span></li>`).join('')}</ol></div></details>`;
  }
  // Load the picture of an open section, in the current theme
  function showPicture(section) {
    if (!section.open) return;
    const view = section.dataset.view, b = (boxes[role] || {})[view], img = section.querySelector('img');
    if (b) { img.width = b.width; img.height = b.height; }
    img.src = picture(view);
    section.querySelector('.tut-marks').innerHTML = !b ? '' : b.boxes.map(([x, y], i) =>
      `<i style="left:${100 * x / b.width}%;top:${100 * y / b.height}%" aria-hidden="true">${i + 1}</i>`).join('');
  }
  // Reload the open pictures after a theme change
  const refreshPictures = () => page && page.querySelectorAll('.tut-section').forEach(showPicture);

  // Open the tutorial page
  async function openPage() {
    if (page) return;
    // Label positions; the page still works without them
    try { if (!boxes[role]) boxes = await (await fetch(PICTURES + 'boxes.json')).json(); } catch (e) { boxes = {}; }
    if (page) return;
    const pages = TUTORIAL[role], pill = document.getElementById('themePill');
    page = document.createElement('div');
    page.className = 'tut-page';
    page.setAttribute('role', 'dialog'); page.setAttribute('aria-modal', 'true'); page.setAttribute('aria-labelledby', 'tutTitle');
    page.innerHTML = `<div class="tut-wrap"><div class="tut-head">
        <div><div class="page-title" id="tutTitle" tabindex="-1">Tutorial</div><div class="page-sub">What every page and button does. The pictures use example data.</div></div>
        <div class="tut-tools">${closeX('class="close-x tut-close" aria-label="Close the tutorial"')}</div></div>
      ${pages.map((p, i) => sectionHtml(p, !i)).join('')}
      <div class="tut-foot"><button type="button" class="btn btn-primary" id="tutStart">Show Me How</button></div></div>`;
    document.body.appendChild(page);
    // Borrow the theme switch while this page is open
    page.themeHome = pill.parentElement; page.themeNext = pill.nextSibling;
    page.querySelector('.tut-tools').prepend(pill);
    shell().inert = true;
    // Connect the sections and buttons
    page.querySelectorAll('.tut-section').forEach(s => s.addEventListener('toggle', () => showPicture(s)));
    page.querySelector('.tut-close').addEventListener('click', closePage);
    page.querySelector('#tutStart').addEventListener('click', askStart);
    refreshPictures();
    page.querySelector('#tutTitle').focus({ preventScroll: true });
  }
  // Close the page and give the theme switch back
  function closePage() {
    if (!page) return;
    page.themeHome.insertBefore(document.getElementById('themePill'), page.themeNext);
    page.remove(); page = null;
    shell().inert = false;
    document.getElementById('showTutorial').focus();
  }
  document.addEventListener('themechange', refreshPictures);

  /* Guided tour */
  let tour = null;
  // Every step of this role in one list
  const allSteps = () => TUTORIAL[role].flatMap(p => p.steps.map((s, i) => ({ ...s, view: p.view, label: p.label, at: i })));

  // Ask before the tour starts
  function askStart() {
    const n = allSteps().length;
    openModal({ title: 'Start the tutorial?',
      body: `<p>You'll walk through every page you can access, one step at a time (${n} steps). Nothing you do here changes any data. You can exit at any time.</p>`,
      buttons: [{ id: 'tourCancel', label: 'Cancel', onClick: closeModal },
                { id: 'tourStart', label: 'Start', cls: 'btn-primary', onClick: () => { closeModal(); closePage(); startTour(); } }] });
    document.getElementById('tourStart').focus();
  }
  // Ask before the tour ends early
  function askExit() {
    openModal({ title: 'Exit the tutorial?', body: '<p>You can start it again from Profile.</p>',
      buttons: [{ id: 'tourStay', label: 'Keep going', cls: 'btn-primary', onClick: () => { closeModal(); focusNow(); } },
                { id: 'tourLeave', label: 'Exit', onClick: () => { closeModal(); endTour(); } }] });
    document.getElementById('tourStay').focus();
  }

  // Lock the page and start at the first tab
  function startTour() {
    const layer = document.createElement('div');
    layer.className = 'tour';
    // The layer takes every click; the page under it is switched off
    layer.innerHTML = `<div class="tour-block"></div><div class="tour-cover"></div><div class="tour-spot"></div>
      <button type="button" class="tour-tab"></button>
      <div class="tour-bar"><div class="tour-progress" role="progressbar" aria-label="Tutorial progress" aria-valuemin="0"><i></i></div>
        <span class="tour-count"></span><button type="button" class="btn btn-compact" id="tourExit">Exit</button></div>
      <div class="tour-card card" role="group" tabindex="-1" aria-labelledby="tourTitle" aria-describedby="tourText"></div>`;
    document.body.appendChild(layer);
    document.body.classList.add('tour-on');
    document.querySelector('.sidebar').classList.remove('collapsed', 'peek');
    shell().inert = true;
    const $ = s => layer.querySelector(s);
    tour = { layer, steps: allSteps(), i: 0, waiting: true, busy: false, target: [], drawn: null, move: null, cover: $('.tour-cover'), spot: $('.tour-spot'),
             tab: $('.tour-tab'), card: $('.tour-card'), count: $('.tour-count'), bar: $('.tour-progress') };
    // Exit, the highlighted area, Back and Next; the second half of a double-click is ignored
    $('#tourExit').addEventListener('click', askExit);
    tour.tab.addEventListener('click', e => { if (e.detail < 2) next(); });
    tour.card.addEventListener('click', e => {
      if (e.target.id === 'tourNext' || e.target.closest('.tour-example')) next();
      if (e.target.id === 'tourBack') back();
    });
    waitForTab(0);
    tour.frame = requestAnimationFrame(follow);
  }
  // Unlock everything and return to Profile
  function endTour(finished) {
    if (!tour) return;
    cancelAnimationFrame(tour.frame);
    tour.layer.remove(); tour = null;
    document.body.classList.remove('tour-on');
    shell().inert = false;
    navItem('profile').click();
    if (isPhoneLayout()) closeDrawer();
    window.scrollTo(0, 0);
    document.getElementById('showTutorial').focus();
    if (finished) openModal({ title: 'Tutorial complete', body: '<p>You have seen every page. Open the tutorial again any time from Profile.</p>',
      buttons: [{ id: 'tourDone', label: 'Done', cls: 'btn-primary', onClick: closeModal }] });
  }

  // Blank the page until the next tab is clicked
  function waitForTab(i) {
    const s = tour.steps[i];
    Object.assign(tour, { i, waiting: true, target: [navItem(s.view)] });
    tour.tab.setAttribute('aria-label', `Open ${s.label}`); tour.tab.tabIndex = 0;
    tour.card.classList.remove('with-example');
    tour.card.innerHTML = `<div class="tour-title" id="tourTitle">${i ? 'Next' : 'First'}: ${esc(s.label)}</div>
      <p id="tourText">Click <strong>${esc(s.label)}</strong> in the sidebar, or click Next.</p>
      <div class="tour-buttons"><button type="button" class="btn" id="tourBack"${i ? '' : ' disabled'}>Back</button>
        <button type="button" class="btn btn-primary" id="tourNext">Next</button></div>`;
    startMove(); paintProgress(); focusNow();
  }
  // Open a tab, wait for its content, then explain step i
  async function openTab(i) {
    if (tour.busy) return;
    const me = tour, s = me.steps[i], view = document.getElementById('view-' + s.view);
    me.busy = true;
    // The highlight stays on the tab while the page loads
    if (!me.waiting) { me.target = [navItem(s.view)]; startMove(); }
    navItem(s.view).click();
    me.card.innerHTML = '<p id="tourText">Loading…</p>';
    const box = view.querySelector('.loading-container'), start = Date.now();
    while (box && !box.classList.contains('is-loaded') && Date.now() - start < 11000) await new Promise(r => setTimeout(r, 60));
    if (tour !== me) return;   // The user left meanwhile
    me.busy = false;
    explain(i);
  }
  // Is the element on the page?
  const visible = el => el.getClientRects().length > 0 && el.offsetWidth > 0;
  // The elements of a step, or none if it has nothing to show
  function targetsOf(s) {
    const has = s.filled ? [...document.querySelectorAll(s.filled)].some(e => !e.closest('[hidden]')) : true;
    return has ? [...document.querySelectorAll(s.el)].filter(visible) : [];
  }
  // Explain step i beside its element
  function explain(i) {
    const s = tour.steps[i], last = i === tour.steps.length - 1;
    Object.assign(tour, { i, waiting: false, target: targetsOf(s) });
    const example = !tour.target.length;
    tour.card.classList.toggle('with-example', example);
    // The highlighted area also works as the Next button; the keyboard already has Next
    tour.tab.setAttribute('aria-label', last ? 'Finish' : 'Next step'); tour.tab.tabIndex = -1;
    tour.card.innerHTML = `<div class="tour-title" id="tourTitle">${esc(s.title)}</div>
      ${example ? exampleHtml(s) : ''}<p id="tourText">${esc(s.text)}</p>
      <p class="tour-hint">Click the ${example ? 'picture' : 'highlighted area'} or ${last ? 'Finish' : 'Next'}.</p>
      <div class="tour-buttons"><button type="button" class="btn" id="tourBack"${i ? '' : ' disabled'}>Back</button>
        <button type="button" class="btn btn-primary" id="tourNext">${last ? 'Finish' : 'Next'}</button></div>`;
    if (example) cropExample(s);
    startMove(); paintProgress(); focusNow();
  }
  // One step forward
  function next() {
    if (tour.busy) return;
    if (tour.waiting) return openTab(tour.i);
    const i = tour.i + 1;
    if (i >= tour.steps.length) return endTour(true);
    if (tour.steps[i].view === tour.steps[tour.i].view) explain(i); else waitForTab(i);
  }
  // One step back
  function back() {
    if (tour.busy || (!tour.i)) return;
    const i = tour.i - 1;
    if (!tour.waiting && tour.steps[i].view === tour.steps[tour.i].view) explain(i); else openTab(i);
  }

  /* Example picture for an empty page */
  const exampleHtml = s => `<div class="tour-example" role="img" aria-label="Example picture of ${esc(s.title)}"></div><div class="tour-note">Example, not your data</div>`;
  // Show only the part of the picture this step is about
  function cropExample(s) {
    const b = (boxes[role] || {})[s.view], el = tour.card.querySelector('.tour-example');
    if (!b) { el.remove(); return; }
    const [x, y, w, h] = b.boxes[s.at], width = el.clientWidth, scale = Math.min(1, width / w);
    const height = Math.min(220, Math.max(90, h * scale + 24)), keep = (v, size, room) => Math.min(0, Math.max(room - size, v));
    const left = keep(width / 2 - (x + w / 2) * scale, b.width * scale, width);
    const top = keep(h * scale > height ? 8 - y * scale : height / 2 - (y + h / 2) * scale, b.height * scale, height);
    el.style.cssText = `height:${height}px;background:url("${picture(s.view)}") ${left}px ${top}px / ${b.width * scale}px auto no-repeat`;
  }
  // Swap the example picture with the theme
  document.addEventListener('themechange', () => { if (tour && !tour.waiting && !tour.target.length && !tour.busy) cropExample(tour.steps[tour.i]); });

  /* Position everything */
  // The smallest box around the elements, cut to what fits on screen; down moves it with a planned scroll
  function boxAround(list, down = 0) {
    const r = list.filter(visible).map(e => e.getBoundingClientRect());
    if (!r.length) return null;
    const left = Math.max(4, Math.min(...r.map(b => b.left)) - 6), top = Math.max(BAR + 4, Math.min(...r.map(b => b.top)) + down - 6);
    const right = Math.min(innerWidth - 4, Math.max(...r.map(b => b.right)) + 6), bottom = Math.min(innerHeight - 4, Math.max(...r.map(b => b.bottom)) + down + 6);
    return { left, top, width: Math.max(0, right - left), height: Math.max(0, bottom - top), right, bottom };
  }
  // The scroll position that brings the element into view
  function scrollGoal() {
    const r = tour.target.map(e => e.getBoundingClientRect());
    const top = Math.min(...r.map(b => b.top)), height = Math.max(...r.map(b => b.bottom)) - top, room = innerHeight - BAR;
    // Centre it, or start at its top if it is tall or the explanation sits below
    const from = isPhoneLayout() || height > room * 0.55 ? 24 : (room - height) / 2;
    return Math.max(0, Math.min(scrollY + top - BAR - from, document.documentElement.scrollHeight - innerHeight));
  }
  // Move a box to a position
  const put = (el, b) => { for (const k of ['left', 'top', 'width', 'height']) el.style[k] = b[k] + 'px'; };
  // Where the explanation goes: below, above or beside the element; otherwise in the corner
  function cardPlace(b, edge) {
    const c = tour.card, w = c.offsetWidth, h = c.offsetHeight, keep = (v, size, room) => Math.max(GAP, Math.min(v, room - size - GAP));
    let left, top;
    if (!b) { left = (innerWidth - w) / 2; top = (innerHeight + BAR - h) / 2; }
    else if (tour.waiting || tour.busy) { left = edge + GAP; top = b.top; }   // Right beside the sidebar tab
    else if (innerHeight - b.bottom >= h + 2 * GAP) { left = b.left; top = b.bottom + GAP; }
    else if (b.top - BAR >= h + 2 * GAP) { left = b.left; top = b.top - h - GAP; }
    else if (innerWidth - b.right >= w + 2 * GAP) { left = b.right + GAP; top = b.top; }
    else if (b.left >= w + 2 * GAP) { left = b.left - w - GAP; top = b.top; }
    else { left = innerWidth; top = innerHeight; }
    return { left: keep(left, w, innerWidth), top: keep(top, h, innerHeight) };
  }
  // Glide from where everything is now to the next element; no movement if the computer asks for less
  function startMove() {
    const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    tour.move = { start: null, ms: still ? 0 : MOVE_MS, scroll: scrollY, from: tour.drawn };
    tour.spot.classList.remove('arrived');
    // Fade the new explanation in
    if (!still) for (const el of tour.card.children) el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 400, easing: 'ease-out' });
  }
  // Start and stop gently
  const ease = t => t < 0.5 ? 4 * t * t * t : 1 - Math.pow(2 - 2 * t, 3) / 2;
  const between = (a, b, k) => Object.fromEntries(Object.keys(b).map(n => [n, a[n] + (b[n] - a[n]) * k]));
  // Keep up with the movement, scrolling, resizing and content that changes size
  function follow(now) {
    const t = tour, side = document.querySelector('.sidebar'), phone = isPhoneLayout();
    if (!t) return;
    t.layer.inert = modalOpen();
    if (t.waiting && !t.busy && phone && !side.classList.contains('mobile-open')) toggleSidebar();
    const blank = t.waiting || t.busy, edge = phone ? Math.max(0, side.getBoundingClientRect().right) : document.querySelector('.main').getBoundingClientRect().left;
    // Progress of the current movement, 1 when it is done
    const m = t.move;
    if (m && m.start === null) m.start = now || performance.now();
    const k = !m ? 1 : m.ms ? ease(Math.min(1, Math.max(0, (now - m.start) / m.ms))) : 1;
    // Scroll with the highlight, so both arrive together
    let down = 0;
    if (m && !blank && t.target.length) {
      const goal = scrollGoal();
      window.scrollTo({ top: m.scroll + (goal - m.scroll) * k, behavior: 'instant' });
      down = scrollY - goal;
    }
    // On a phone the tab slides away while its page loads
    const b = t.busy && phone ? null : boxAround(t.target, down);
    const spot = b || { left: innerWidth / 2, top: (innerHeight + BAR) / 2, width: 0, height: 0 };
    const goalBox = { left: spot.left, top: spot.top, width: spot.width, height: spot.height }, goalCard = cardPlace(b, edge);
    const box = m && m.from ? between(m.from.box, goalBox, k) : goalBox, card = m && m.from ? between(m.from.card, goalCard, k) : goalCard;
    t.drawn = { box, card };
    if (k === 1 && m) { t.move = null; t.spot.classList.toggle('arrived', !!b); }
    // Draw it all
    t.cover.classList.toggle('off', !blank); t.tab.hidden = t.busy || !b; t.spot.classList.toggle('no-target', !b);
    if (blank) t.cover.style.left = edge + 'px';
    put(t.spot, box); put(t.tab, box);
    t.card.style.left = phone ? '' : card.left + 'px'; t.card.style.top = phone ? '' : card.top + 'px';
    t.frame = requestAnimationFrame(follow);
  }
  // Update the bar and the step number
  function paintProgress() {
    const n = tour.steps.length, at = tour.i + 1;
    tour.count.textContent = `Step ${at} of ${n}`;
    tour.bar.setAttribute('aria-valuemax', n); tour.bar.setAttribute('aria-valuenow', at);
    tour.bar.firstElementChild.style.width = 100 * (tour.waiting ? tour.i : at) / n + '%';
  }
  // Move the keyboard to what the user should do next
  function focusNow() {
    if (!tour) return;
    tour.layer.inert = false; if (tour.waiting) tour.tab.hidden = false;
    (tour.waiting ? tour.tab : tour.card).focus({ preventScroll: true });
  }

  /* Keyboard: Escape leaves, arrows move; runs before the popup's own Escape */
  window.addEventListener('keydown', e => {
    if ((!tour && !page) || modalOpen()) return;
    if (e.key === 'Escape') { e.stopImmediatePropagation(); e.preventDefault(); if (tour) askExit(); else closePage(); return; }
    if (!tour || tour.busy) return;
    if (e.key === 'ArrowRight') { e.preventDefault(); next(); }
    if (e.key === 'ArrowLeft') { e.preventDefault(); back(); }
  }, true);

  // Called by each page with its role
  window.initTutorial = function (r) {
    role = r;
    document.getElementById('showTutorial').addEventListener('click', openPage);
  };
})();

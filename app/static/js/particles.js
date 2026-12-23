/* The landing page's script: the interactive particle background and the full-screen paging
   (a particle network that splits into scattered dots, then gathers into a spinning brain). */
(() => {
  const cv = document.getElementById('bgCanvas'), ctx = cv.getContext('2d');
  const root = document.documentElement, mainContent = document.getElementById('mainContent');
  const TAU = 6.2832, MAXN = 1500;
  const rm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const dark = () => root.getAttribute('data-theme') !== 'light';
  // The login overlay is open or animating exactly while the landing content is in its exit state.
  const loginActive = () => mainContent.classList.contains('content-exit');

  /* ---------- particles and brain geometry ---------- */
  let sd = 7;
  const R = () => { sd = sd + 0x6D2B79F5 | 0; let t = Math.imul(sd ^ sd >>> 15, 1 | sd); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
  const f32 = () => new Float32Array(MAXN);
  const nx = f32(), ny = f32(), vx = f32(), vy = f32(), R0 = f32(), ST = f32(), SP = f32(), px = f32(), py = f32(), pp = f32(), ac = f32(), md = f32(), AL = f32(), RD = f32();
  const B = new Float32Array(MAXN * 3);
  const ox = f32(), oy = f32(); // how far the cursor holds each brain dot off its spot
  const PUSH = 30, DRIFT_SPEED = 12; // px, and px per second: the same speed however close the cursor is
  let W = 0, H = 0, D = 1, N = MAXN, n0 = 60;

  /* Originals: one dot per 6000 px² (45 to 180), bouncing like the dashboard network.
     Children split off them later and scatter across the screen. Dots are seeded once;
     a resize only rescales them, so the picture does not jump. */
  function size() {
    const oldW = W, oldH = H;
    D = Math.min(devicePixelRatio || 1, 2); W = innerWidth; H = innerHeight;
    cv.width = W * D; cv.height = H * D; cv.style.width = W + 'px'; cv.style.height = H + 'px';
    N = W <= 800 ? 800 : MAXN;
    n0 = Math.max(45, Math.min(180, Math.floor(W * H / 6000)));
    if (oldW && oldH) {
      for (let i = 0; i < MAXN; i++) { nx[i] *= W / oldW; ny[i] *= H / oldH; }
    } else {
      for (let i = 0; i < MAXN; i++) {
        const v = i < n0 ? .25 : .3;
        nx[i] = R() * W; ny[i] = R() * H; vx[i] = (R() - .5) * v; vy[i] = (R() - .5) * v; R0[i] = R() * 1.6 + .8; SP[i] = R();
      }
    }
  }
  for (let i = 0; i < MAXN; i++) {
    const u = R() * 2 - 1, th = R() * TAU, s = Math.sqrt(1 - u * u), dx = s * Math.cos(th), dy = u, dz = s * Math.sin(th);
    let x, y, z;
    if (R() < .14) { x = -.78 + dx * .36; y = -.52 + dy * .24; z = dz * .4; }
    else {
      const k = R() < .8 ? 1 : .5 + R() * .4, f = 1 + .07 * Math.sin(7 * dx + 3 * dy) * Math.sin(6 * dy + 2 * dz) * Math.sin(7 * dz + 1);
      x = 1.15 * dx * k * f; y = .78 * dy * k * f; z = .9 * dz * k * f;
      if (y < -.45) y = -.45 + (y + .45) * .35;
      z += Math.sign(z) * .05;
    }
    B.set([x, y, z], i * 3); ST[i] = R();
  }
  addEventListener('resize', size);
  size();

  const E = [], M = 700;
  for (let i = 0; i < M; i++) {
    let b1 = -1, b2 = -1, d1 = .04, d2 = .04;
    for (let j = 0; j < M; j++) {
      if (j === i) continue;
      const a = B[i * 3] - B[j * 3], b = B[i * 3 + 1] - B[j * 3 + 1], c = B[i * 3 + 2] - B[j * 3 + 2], d = a * a + b * b + c * c;
      if (d < d1) { d2 = d1; b2 = b1; d1 = d; b1 = j; } else if (d < d2) { d2 = d; b2 = j; }
    }
    if (b1 >= 0) E.push(i, b1);
    if (b2 >= 0) E.push(i, b2);
  }

  const ss = (a, b, x) => { x = Math.min(1, Math.max(0, (x - a) / (b - a))); return x * x * (3 - 2 * x); };
  const lm = (a, b, t) => a + (b - a) * t;
  // Per page: yaw, pitch, zoom, horizontal / vertical centre (and vertical on narrow screens), lit region, callout label.
  const YW = [1, 1.3, 1.571, -.23, -1.571, -.1, .5], PX = [.2, .2, .15, .15, .15, .9, .25], ZX = [1, 1, 1.15, 1.15, 1.15, 1.15, .8];
  const BX = [.66, .34, .66, .34, .66, .34, .5], BY = [.5, .5, .42, .6, .6, .42, .36], BYm = [.5, .5, .32, .68, .68, .32, .3];
  const RC = [[-.95, .05, 0], [-.95, .05, 0], [-.95, .05, 0], [.2, -.2, .85], [1, .2, 0], [.1, .75, 0], [.1, .75, 0]];
  const RL = ['', '', 'OCCIPITAL / INPUT', 'TEMPORAL / PATTERNS', 'FRONTAL / REASONING', 'MOTOR / ACTION', ''];
  const MONO = '500 11px "JetBrains Mono",ui-monospace,Menlo,monospace';

  let tg = 0, sf = 0, mxn = .5, myn = .5, mxp = 0, myp = 0, mm = false, t = 0, th = 0, snap = null, fr = 0;
  const PN = 40, pe = new Int32Array(PN), pu = new Float32Array(PN), ps = new Float32Array(PN);
  for (let i = 0; i < PN; i++) { pe[i] = Math.floor(R() * E.length / 2); pu[i] = R(); ps[i] = .012 + R() * .02; }

  /* ---------- paging: one page per swipe, wheel tick or key ---------- */
  const secs = [...document.querySelectorAll('.lp-page')], NP = secs.length;
  const bar = document.getElementById('pageBar'), barFill = bar.firstElementChild;
  const hint = document.getElementById('pageHint'), hud = document.getElementById('pageHud');
  let pg = 0, lock = 0;

  // Pages that are not showing cannot be clicked or tabbed to.
  secs.forEach((s, i) => { s.inert = i !== 0; });

  function go(n) {
    n = Math.max(0, Math.min(NP - 1, n));
    if (n === pg || loginActive() || performance.now() < lock) return;
    pg = n; tg = n; lock = performance.now() + 900; hint.style.opacity = 0;
    secs.forEach((s, i) => { s.classList.toggle('on', i === n); s.inert = i !== n; });
    secs[n].scrollTop = 0;
    markScrolling();
    bar.setAttribute('aria-valuenow', n + 1);
    toTopBtn?.classList.toggle('show', n > 0);
    if (!rm) { let s = Math.ceil(th / TAU) * TAU; if (s - th < 1) s += TAU; snap = s; }
  }

  /* Back to top: glide up through the pages at a steady 0.65 s each. The cards travel with the scroll, and
     the brain takes one direct path instead of visiting every page's pose (which made it jump about). */
  const PER_PAGE_MS = 650;
  const stage = document.querySelector('.lp-stage'), cards = secs.map(s => s.querySelector('.lp-card'));
  const toTopBtn = document.getElementById('toTopBtn'); // missing on a cached older page
  let tour = null;
  function toTop() {
    const now = performance.now();
    if (pg === 0 || loginActive() || now < lock) return;
    if (rm) { go(0); return; }
    tour = { from: sf, t0: now, ms: sf * PER_PAGE_MS };
    pg = 0; tg = 0; lock = now + tour.ms + 100; snap = null; hint.style.opacity = 0;
    stage.classList.add('touring');
    secs.forEach(s => { s.classList.remove('on'); s.inert = true; s.scrollTop = 0; });
    bar.setAttribute('aria-valuenow', 1);
    toTopBtn?.classList.remove('show');
  }
  function placeCards() {
    cards.forEach((c, i) => {
      const d = i - sf;
      c.style.opacity = Math.max(0, 1 - Math.abs(d) * 1.6);
      c.style.transform = `translateY(${d * 60}px)`;
    });
  }
  function endTour() {
    tour = null;
    secs[0].classList.add('on'); secs[0].inert = false;
    cards.forEach(c => { c.style.opacity = ''; c.style.transform = ''; });
    void stage.offsetWidth; // settle the final state before transitions come back
    stage.classList.remove('touring');
    markScrolling();
  }

  /* On very short screens a card can be taller than the page. That page then scrolls first,
     and paging takes over once it is at its end. */
  const overflows = p => p.scrollHeight > p.clientHeight + 1;
  function canScroll(dir) {
    const p = secs[pg];
    if (!overflows(p)) return false;
    return dir > 0 ? p.scrollTop + p.clientHeight < p.scrollHeight - 1 : p.scrollTop > 0;
  }
  function markScrolling() { secs.forEach(p => p.classList.toggle('scrolls', overflows(p))); }
  addEventListener('resize', markScrolling);
  document.fonts.ready.then(markScrolling);
  markScrolling();

  document.querySelectorAll('[data-go]').forEach(b => { b.onclick = () => go(+b.dataset.go); });
  toTopBtn?.addEventListener('click', toTop);

  addEventListener('wheel', e => {
    if (loginActive() || e.ctrlKey) return; // ctrl+wheel stays browser zoom
    const dir = Math.sign(e.deltaY), n = performance.now();
    if (dir && canScroll(dir)) { lock = Math.max(lock, n + 200); return; }
    e.preventDefault();
    if (n < lock) { lock = Math.max(lock, n + 120); return; }
    if (Math.abs(e.deltaY) > 12) go(pg + dir);
  }, { passive: false });

  addEventListener('keydown', e => {
    if (loginActive() || e.ctrlKey || e.metaKey || e.altKey) return;
    const k = e.key, el = e.target;
    if (el.closest && el.closest('input, textarea, select, [contenteditable]')) return;
    if (k === ' ' && el.closest && el.closest('button, a')) return; // Space presses the focused control
    let dir = 0;
    if (['ArrowDown', 'ArrowRight', 'PageDown', ' '].includes(k)) dir = e.shiftKey && k === ' ' ? -1 : 1;
    else if (['ArrowUp', 'ArrowLeft', 'PageUp'].includes(k)) dir = -1;
    else if (k === 'Home') { e.preventDefault(); toTop(); return; }
    else if (k === 'End') { e.preventDefault(); go(NP - 1); return; }
    else return;
    e.preventDefault();
    if (canScroll(dir)) secs[pg].scrollBy({ top: dir * secs[pg].clientHeight * .8, behavior: rm ? 'auto' : 'smooth' });
    else go(pg + dir);
  });

  let touch = null;
  addEventListener('touchstart', e => {
    touch = e.touches.length === 1 && !loginActive() && !e.target.closest('.theme-pill')
      ? { y: e.touches[0].clientY, down: canScroll(1), up: canScroll(-1) } : null;
  }, { passive: true });
  addEventListener('touchend', e => {
    if (!touch) return;
    const d = touch.y - e.changedTouches[0].clientY;
    if (Math.abs(d) > 40 && !(d > 0 ? touch.down : touch.up)) go(pg + Math.sign(d));
    touch = null;
  }, { passive: true });

  addEventListener('pointermove', e => {
    mxn = e.clientX / W; myn = e.clientY / H;
    if (e.pointerType === 'mouse') { mxp = e.clientX; myp = e.clientY; mm = true; }
  }, { passive: true });
  document.addEventListener('mouseleave', () => { mm = false; });

  /* ---------- drawing ---------- */
  const submitBtn = document.getElementById('loginSubmitBtn');
  // The brain forms as fast as the page moves, but never breaks up faster than this: at paging speed
  // the dots shot across the screen.
  const SCATTER_MS = 1800;
  let brain = 0, lastFrame = performance.now();
  function frame() {
    // Freeze the picture while a sign-in is in flight: drawing it starves the server's password
    // check when both run on the same machine (the demo setup).
    if (submitBtn.disabled) { requestAnimationFrame(frame); return; }
    if (tour) {
      const p = Math.min(1, (performance.now() - tour.t0) / tour.ms);
      sf = tour.from * (1 - p);
    } else sf = rm ? tg : sf + (tg - sf) * .07;
    if (!rm) {
      t += .016;
      if (snap !== null) { th += Math.max((snap - th) * .05, .004); if (snap - th < .01) { th = snap; snap = null; } }
      else th += .006;
    }
    const now = performance.now(), dt = Math.min(100, now - lastFrame); lastFrame = now;
    brain = rm ? ss(1.05, 1.95, sf) : Math.max(ss(1.05, 1.95, sf), brain - dt / SCATTER_MS);
    // The brain's pose never goes below page 3's, so it forms and breaks up in place.
    const at = Math.max(2, sf), i0 = Math.min(5, Math.floor(at)), dk = dark(), mo = brain, sp = Math.min(1, Math.max(0, sf));
    const en = ss(5.4, 6, sf), e2 = ss(.2, .8, at - i0), mob = W <= 800;
    // Per-page value at the current position. Gliding back from beyond page 3, go straight from the
    // starting pose to page 3's.
    let lp = a => lm(a[i0], a[i0 + 1], e2);
    if (tour && tour.from > 2) {
      const f = Math.min(5, Math.floor(tour.from)), k = ss(0, 1, (tour.from - sf) / (tour.from - 2));
      lp = a => lm(lm(a[f], a[f + 1], ss(.2, .8, tour.from - f)), a[2], k);
    }
    root.style.setProperty('--gy', (-sf * 56) + 'px'); barFill.style.transform = `scaleX(${(sf + 1) / NP})`;
    const base = Math.min(W * .42, H * .34) * lp(ZX), cx = W * (mob ? .5 : lp(BX)), cy = H * lp(mob ? BYm : BY);
    /* constant spin that lingers: slows near each full turn, where the page's region faces the camera */
    const ry = lp(YW) + th - .8 * Math.sin(th) + (mxn - .5) * .3, rx = lp(PX) + (myn - .5) * .2;
    const cY = Math.cos(ry), sY = Math.sin(ry), cX = Math.cos(rx), sX = Math.sin(rx);
    const rc = [0, 1, 2].map(a => lp(RC.map(r => r[a]))), fa = mo * (1 - en);
    const pj = (x, y, z) => { const x1 = x * cY + z * sY, z1 = -x * sY + z * cY, y2 = y * cX - z1 * sX, z2 = y * sX + z1 * cX, p = 3.4 / Math.max(.4, 3.4 - z2); return [cx + x1 * base * p, cy - y2 * base * p, z2]; };

    if (!rm) for (let i = 0; i < N; i++) {
      nx[i] += vx[i]; ny[i] += vy[i];
      if (i < n0) { if (nx[i] < 0 || nx[i] > W) vx[i] *= -1; if (ny[i] < 0 || ny[i] > H) vy[i] *= -1; nx[i] = Math.max(0, Math.min(W, nx[i])); ny[i] = Math.max(0, Math.min(H, ny[i])); }
      else { nx[i] = (nx[i] + W) % W; ny[i] = (ny[i] + H) % H; }
    }
    const step = DRIFT_SPEED * dt / 1000;
    const free = mo === 0; // no brain on screen (pages 1-2): a pushed dot stays where it ends up
    for (let i = 0; i < N; i++) {
      const k = i * 3, isO = i < n0, par = isO ? i : i % n0, m = Math.min(1, Math.max(0, mo * 1.5 - ST[i] * .5)), e = m * m * (3 - 2 * m);
      let ax = nx[i], ay = ny[i], le = 1;
      if (!isO) { const s = Math.min(1, Math.max(0, sp * 1.5 - SP[i] * .5)); le = 1 - (1 - s) ** 3; ax = lm(nx[par], nx[i], le); ay = lm(ny[par], ny[i], le); }
      const x = B[k], y = B[k + 1], z = B[k + 2];
      ac[i] = Math.exp(-((x - rc[0]) ** 2 + (y - rc[1]) ** 2 + (z - rc[2]) ** 2) / .2) * fa;
      const x1 = x * cY + z * sY, z1 = -x * sY + z * cY, y2 = y * cX - z1 * sX, z2 = y * sX + z1 * cX, p = 3.4 / Math.max(.4, 3.4 - z2);
      let sx = lm(ax, cx + x1 * base * p, e), sy = lm(ay, cy - y2 * base * p, e);
      let tx = 0, ty = 0;
      if (mm) { const dx = sx - mxp, dy = sy - myp, d = Math.hypot(dx, dy), rr = 150; md[i] = d; if (d < rr && d > .01) {
        const ux = dx / d, uy = dy / d;
        if (free) { nx[i] += ux * step; ny[i] += uy * step; } else { tx = ux * PUSH; ty = uy * PUSH; }
      } }
      const gx = tx - ox[i], gy = ty - oy[i], g = Math.hypot(gx, gy), slow = g > step ? step / g : 1;
      sx += ox[i] += gx * slow; sy += oy[i] += gy * slow;
      px[i] = sx; py[i] = sy; pp[i] = p;
      const ba = Math.min(1, Math.max(.12, .3 + .55 * (p - .7)));
      AL[i] = isO ? lm(dk ? .85 : .75, ba, e) : lm((dk ? .85 : .75) * .6, ba, e) * ss(0, .3, le);
      RD[i] = lm(isO ? R0[i] : R0[i] * .75, .95 * p, e);
    }

    ctx.setTransform(D, 0, 0, D, 0, 0); ctx.clearRect(0, 0, W, H);
    ctx.globalCompositeOperation = dk ? 'lighter' : 'source-over';
    const C = dk ? { l: '59,130,246', m: '96,165,250', a: '125,211,252', d: '#93c5fd' } : { l: '37,99,235', m: '29,78,216', a: '3,105,161', d: '#1d4ed8' };

    /* 1. flat network links (dashboard look), fading out as the brain forms */
    const ln = 1 - ss(.2, .8, mo);
    if (ln > .01) {
      ctx.strokeStyle = `rgb(${C.l})`; ctx.lineWidth = 1;
      for (let i = 0; i < n0; i++) for (let j = i + 1; j < n0; j++) {
        const d = Math.hypot(px[i] - px[j], py[i] - py[j]);
        if (d < 130) { ctx.globalAlpha = (1 - d / 130) * .35 * ln; ctx.beginPath(); ctx.moveTo(px[i], py[i]); ctx.lineTo(px[j], py[j]); ctx.stroke(); }
      }
    }
    /* 2. neural links and signal pulses on the brain */
    const lv = ss(.6, .95, mo);
    if (lv > 0) {
      ctx.lineWidth = .6; ctx.strokeStyle = `rgb(${C.l})`; ctx.globalAlpha = .2 * lv * (dk ? 1 : .85); ctx.beginPath();
      for (let j = 0; j < E.length; j += 2) { const a = E[j], b = E[j + 1]; ctx.moveTo(px[a], py[a]); ctx.lineTo(px[b], py[b]); }
      ctx.stroke(); ctx.globalAlpha = .6 * lv * (dk ? 1 : .85); ctx.beginPath();
      for (let j = 0; j < E.length; j += 2) { const a = E[j], b = E[j + 1]; if (ac[a] + ac[b] > .9) { ctx.moveTo(px[a], py[a]); ctx.lineTo(px[b], py[b]); } }
      ctx.stroke();
      ctx.fillStyle = `rgb(${C.a})`; ctx.globalAlpha = lv;
      for (let i = 0; i < PN; i++) {
        if (!rm) pu[i] += ps[i];
        if (pu[i] >= 1) { pu[i] = 0; let q = 0; for (let n = 0; n < 8; n++) { q = Math.floor(R() * E.length / 2); if (ac[E[q * 2]] + ac[E[q * 2 + 1]] > .35) break; } pe[i] = q; }
        const a = E[pe[i] * 2], b = E[pe[i] * 2 + 1];
        ctx.beginPath(); ctx.arc(lm(px[a], px[b], pu[i]), lm(py[a], py[b], pu[i]), 2.2 * pp[a], 0, TAU); ctx.fill();
      }
    }
    /* 3. cursor links as on the dashboard: pages 1-2 only, faded out as the brain forms (repel stays on every page) */
    const cl = 1 - ss(.1, .7, mo);
    if (mm && cl > .02) {
      ctx.strokeStyle = `rgb(${C.m})`; ctx.lineWidth = 1;
      for (let i = 0; i < N; i++) {
        if (i >= n0 && i % 4) continue;
        const d = md[i];
        if (d < 150 && AL[i] > .25) { ctx.globalAlpha = (1 - d / 150) * .55 * cl * Math.min(1, AL[i] * 1.5); ctx.beginPath(); ctx.moveTo(px[i], py[i]); ctx.lineTo(mxp, myp); ctx.stroke(); }
      }
    }
    /* 4. dots, then the lit region on top */
    ctx.fillStyle = C.d;
    for (let i = 0; i < N; i++) {
      const a = AL[i], x = px[i], y = py[i];
      if (a < .02 || x < -9 || x > W + 9 || y < -9 || y > H + 9) continue;
      ctx.globalAlpha = a; ctx.beginPath(); ctx.arc(x, y, RD[i], 0, TAU); ctx.fill();
    }
    ctx.fillStyle = `rgb(${C.a})`;
    for (let i = 0; i < N; i++) {
      const a = ac[i] * AL[i];
      if (a < .12) continue;
      ctx.globalAlpha = Math.min(1, a * 1.4); ctx.beginPath(); ctx.arc(px[i], py[i], RD[i] * (1 + 1.6 * ac[i]), 0, TAU); ctx.fill();
    }
    /* 5. callout on this page's region (hidden while logging in) */
    const pgi = Math.round(sf), la = pgi >= 2 && pgi <= 5 && !tour && !loginActive() ? 1 - ss(0, .35, Math.abs(sf - pgi)) : 0;
    if (la > 0) {
      const q = pj(RC[pgi][0], RC[pgi][1], RC[pgi][2]);
      let dr = q[0] > cx ? 1 : -1;
      if (q[0] + dr * 200 > W - 10 || q[0] + dr * 200 < 10) dr = -dr;
      ctx.globalCompositeOperation = 'source-over'; ctx.strokeStyle = ctx.fillStyle = `rgb(${C.a})`; ctx.globalAlpha = la * (.3 + .7 * ss(-.1, .55, q[2])); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(q[0], q[1], 16, 0, TAU); ctx.stroke();
      ctx.setLineDash([4, 5]); ctx.lineDashOffset = -t * 20; ctx.beginPath(); ctx.arc(q[0], q[1], 26, 0, TAU); ctx.stroke(); ctx.setLineDash([]);
      ctx.beginPath(); ctx.moveTo(q[0] + dr * 18, q[1] - 12); ctx.lineTo(q[0] + dr * 60, q[1] - 60); ctx.lineTo(q[0] + dr * 190, q[1] - 60); ctx.stroke();
      ctx.font = MONO; ctx.textAlign = dr > 0 ? 'left' : 'right'; ctx.fillText(RL[pgi], q[0] + dr * 66, q[1] - 67);
    }
    ctx.globalAlpha = 1;
    if (++fr % 6 === 0) hud.textContent = `PG ${String((tour ? Math.round(sf) : pg) + 1).padStart(2, '0')}/${String(NP).padStart(2, '0')}  YAW ${(((ry * 57.3) % 360 + 360) % 360) | 0}°  PTS ${Math.round(n0 + (N - n0) * sp)}`;
    if (tour) { placeCards(); if (sf === 0) endTour(); }
    requestAnimationFrame(frame);
  }
  frame();
})();

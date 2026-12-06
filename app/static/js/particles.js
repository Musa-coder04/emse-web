/* Shared interactive particle network background. Requires a
   <canvas id="bgCanvas" class="bg-canvas"></canvas> element (and
   optionally a sibling <div class="bg-glow"></div>) present on the page.

   Theme-aware: colors are hardcoded rgba() values drawn via Canvas 2D,
   which do NOT automatically respond to a CSS variable/data-theme change
   the way the rest of the UI does. getColors() re-reads the current
   theme on every frame (cheap — one DOM attribute read) and picks a
   darker, higher-opacity blue for the light theme so particles stay
   visible against a light background instead of washing out. */
(function () {
  const canvas = document.getElementById('bgCanvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  let particles = [];
  let mouse = { x: null, y: null, active: false };
  let width, height;

  const MAX_DIST = 130;
  const MOUSE_RADIUS = 170;
  const MOUSE_REPEL = 0.55;

  function getColors() {
    const isLight = document.documentElement.getAttribute('data-theme') === 'light';
    return isLight
      ? { line: '37, 99, 235', dot: 'rgba(29, 78, 216, 0.75)', mouseLine: '29, 78, 216' }
      : { line: '59, 130, 246', dot: 'rgba(147, 197, 253, 0.85)', mouseLine: '96, 165, 250' };
  }

  function resize() {
    width = canvas.width = window.innerWidth;
    height = canvas.height = window.innerHeight;
    const density = 9000;
    const count = Math.max(45, Math.min(110, Math.floor((width * height) / density)));
    particles = Array.from({ length: count }, () => ({
      x: Math.random() * width,
      y: Math.random() * height,
      vx: (Math.random() - 0.5) * 0.25,
      vy: (Math.random() - 0.5) * 0.25,
      r: Math.random() * 1.6 + 0.8
    }));
  }

  function step() {
    ctx.clearRect(0, 0, width, height);
    const colors = getColors();

    for (const p of particles) {
      p.x += p.vx;
      p.y += p.vy;
      if (p.x < 0 || p.x > width) p.vx *= -1;
      if (p.y < 0 || p.y > height) p.vy *= -1;
      p.x = Math.max(0, Math.min(width, p.x));
      p.y = Math.max(0, Math.min(height, p.y));

      if (mouse.active) {
        const dx = p.x - mouse.x, dy = p.y - mouse.y;
        const dist = Math.hypot(dx, dy);
        if (dist < MOUSE_RADIUS && dist > 0.01) {
          const force = (1 - dist / MOUSE_RADIUS) * MOUSE_REPEL;
          p.x += (dx / dist) * force;
          p.y += (dy / dist) * force;
        }
      }
    }

    for (let i = 0; i < particles.length; i++) {
      for (let j = i + 1; j < particles.length; j++) {
        const a = particles[i], b = particles[j];
        const dist = Math.hypot(a.x - b.x, a.y - b.y);
        if (dist < MAX_DIST) {
          ctx.strokeStyle = `rgba(${colors.line}, ${(1 - dist / MAX_DIST) * 0.35})`;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(b.x, b.y);
          ctx.stroke();
        }
      }
    }

    if (mouse.active) {
      for (const p of particles) {
        const dist = Math.hypot(p.x - mouse.x, p.y - mouse.y);
        if (dist < MOUSE_RADIUS) {
          ctx.strokeStyle = `rgba(${colors.mouseLine}, ${(1 - dist / MOUSE_RADIUS) * 0.55})`;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(p.x, p.y);
          ctx.lineTo(mouse.x, mouse.y);
          ctx.stroke();
        }
      }
    }

    for (const p of particles) {
      ctx.fillStyle = colors.dot;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fill();
    }

    if (!prefersReduced) requestAnimationFrame(step);
  }

  document.addEventListener('mousemove', e => {
    mouse.x = e.clientX;
    mouse.y = e.clientY;
    mouse.active = true;
  });
  document.addEventListener('mouseleave', () => { mouse.active = false; });

  window.addEventListener('resize', resize);
  resize();
  step();
})();
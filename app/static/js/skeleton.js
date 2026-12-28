/* Loading placeholder: the page's own layout with its text and controls greyed out (see SKELETON
   LOADING in styles.css). There is no separate skeleton markup, so it always matches the page, at any
   width and with however many classes or rows the user has.

     <div class="loading-container" data-auto-skeleton="1000">
       <div class="real-content"> ...actual content... </div>
     </div>

   data-auto-skeleton is the shortest time it shows, in ms. It also waits for data still being fetched
   (window.pendingGets, counted by api() in app.js), so half-filled content is never revealed.
   Containers in a hidden tab start when switchView() in app.js opens it.

   On reveal the container gets a "skeleton:loaded" event. Build charts then, not before. */

const MAX_SKELETON_MS = 10000;   // a request that never ends must not keep the page covered

function maskContent(el, on) {
  el.setAttribute('aria-busy', on);
  el.querySelectorAll(':scope > .real-content').forEach(c => { c.inert = on; });
}

function revealLoadingContainer(el) {
  el.classList.add('is-loaded');
  maskContent(el, false);
  el.dispatchEvent(new CustomEvent('skeleton:loaded'));
}

function revealWhenReady(el, delay) {
  const start = Date.now();
  setTimeout(function check() {
    if (window.pendingGets > 0 && Date.now() - start < MAX_SKELETON_MS) return setTimeout(check, 100);
    revealLoadingContainer(el);
  }, delay);
}

function startSkeletonTimer(el, index) {
  if (el.dataset.skeletonInit) return; // already started or already loaded
  el.dataset.skeletonInit = '1';
  const raw = el.getAttribute('data-auto-skeleton');
  const delay = raw && !isNaN(parseInt(raw, 10)) ? parseInt(raw, 10) : (900 + (index || 0) * 150);
  revealWhenReady(el, delay);
}

// Runs once at page load: only starts timers for loading-containers that
// are already visible (inside an active .view, or not inside any .view
// at all — landing/login-style pages, or a page with no tab system).
function initAutoSkeletons() {
  document.querySelectorAll('.loading-container').forEach(el => maskContent(el, true));
  document.querySelectorAll('[data-auto-skeleton]').forEach((el, i) => {
    const view = el.closest('.view');
    if (view && !view.classList.contains('active')) return; // hidden — wait for switchView
    startSkeletonTimer(el, i);
  });
}

// Called by app.js's switchView() whenever a tab becomes visible, so that
// tab's skeletons play the first time it's actually opened. Contains its
// own "already done" guard (via dataset.skeletonInit), so revisiting a
// tab you've already loaded does nothing — no repeat skeleton on every click.
function triggerSkeletonsIn(container) {
  container.querySelectorAll('[data-auto-skeleton]').forEach((el, i) => startSkeletonTimer(el, i));
}

document.addEventListener('DOMContentLoaded', initAutoSkeletons);

/* Skeleton loading helper — reusable across any page.
   Usage: wrap a section like this —

     <div class="loading-container" data-auto-skeleton="1200">
       <div class="skeleton-block"> ...skeleton placeholder markup... </div>
       <div class="real-content"> ...actual content... </div>
     </div>

   Any element with [data-auto-skeleton] that's already VISIBLE on page
   load auto-reveals after that many ms. Elements inside a hidden SPA tab
   (a .view without the .active class) do NOT start their timer at page
   load — they'd be burning a loading delay nobody can see. Instead they
   wait until app.js's switchView() actually reveals that tab, then start
   their timer at that point (see triggerSkeletonsIn below).

   When a container reveals, it dispatches a "skeleton:loaded" event on
   itself. If it wraps a Chart.js chart, listen for that event to build
   the chart — building a chart into a still-hidden container renders it
   at zero size, so chart creation must wait for this event rather than
   running immediately on page load or on tab-click. */

function revealLoadingContainer(el) {
  el.classList.add('is-loaded');
  el.dispatchEvent(new CustomEvent('skeleton:loaded'));
}

function startSkeletonTimer(el, index) {
  if (el.dataset.skeletonInit) return; // already started or already loaded
  el.dataset.skeletonInit = '1';
  const raw = el.getAttribute('data-auto-skeleton');
  const delay = raw && !isNaN(parseInt(raw, 10)) ? parseInt(raw, 10) : (900 + (index || 0) * 150);
  setTimeout(() => revealLoadingContainer(el), delay);
}

// Runs once at page load: only starts timers for loading-containers that
// are already visible (inside an active .view, or not inside any .view
// at all — landing/login-style pages, or a page with no tab system).
function initAutoSkeletons() {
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

// Resets one container back to skeleton state, then reveals it again —
// useful for a "Replay" demo button, or when a real action (re-running a
// prediction, re-uploading a CSV) should show loading again.
function replayLoadingContainer(el, delayMs) {
  el.classList.remove('is-loaded');
  delete el.dataset.skeletonInit;
  const delay = delayMs || parseInt(el.getAttribute('data-auto-skeleton'), 10) || 1200;
  setTimeout(() => revealLoadingContainer(el), delay);
}

document.addEventListener('DOMContentLoaded', initAutoSkeletons);
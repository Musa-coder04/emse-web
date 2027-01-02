/* Loading placeholders; sends "skeleton:loaded" when the content appears */

const MAX_SKELETON_MS = 10000;   // Stop waiting after this long

// Block the real content while it loads
function maskContent(el, on) {
  el.setAttribute('aria-busy', on);
  el.querySelectorAll(':scope > .real-content').forEach(c => { c.inert = on; });
}

// Show the real content and tell the page
function revealLoadingContainer(el) {
  el.classList.add('is-loaded');
  maskContent(el, false);
  el.dispatchEvent(new CustomEvent('skeleton:loaded'));
}

// Wait for the delay and for every request to finish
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

// Start placeholders that are already visible
function initAutoSkeletons() {
  document.querySelectorAll('.loading-container').forEach(el => maskContent(el, true));
  document.querySelectorAll('[data-auto-skeleton]').forEach((el, i) => {
    const view = el.closest('.view');
    if (view && !view.classList.contains('active')) return; // Hidden: wait for switchView
    startSkeletonTimer(el, i);
  });
}

// Start a tab's placeholders the first time it opens
function triggerSkeletonsIn(container) {
  container.querySelectorAll('[data-auto-skeleton]').forEach((el, i) => startSkeletonTimer(el, i));
}

// Start when the page is ready
document.addEventListener('DOMContentLoaded', initAutoSkeletons);

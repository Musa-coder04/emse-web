/* Theme toggle — shared across every page.

   IMPORTANT: the actual *initial* theme must be set by a tiny INLINE
   script in each page's <head>, BEFORE this file loads, so the correct
   theme applies before first paint (avoids a flash of the wrong theme).
   That inline snippet is just:

     <script>
       document.documentElement.setAttribute(
         'data-theme', localStorage.getItem('emse-theme') || 'dark'
       );
     </script>

   This file only handles the toggle button's click behavior afterward. */

function toggleTheme() {
  const html = document.documentElement;
  const current = html.getAttribute('data-theme') || 'dark';
  const next = current === 'dark' ? 'light' : 'dark';
  html.setAttribute('data-theme', next);
  localStorage.setItem('emse-theme', next);
  localStorage.setItem('emse-theme-mode', next); // an explicit pick, so the landing page stops following the system
  // Charts listen for this to restyle themselves.
  document.dispatchEvent(new CustomEvent('themechange', { detail: { theme: next } }));
}
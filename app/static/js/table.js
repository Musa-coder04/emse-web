/* Search, filters, sorting and paging for a table whose rows are all in the browser.
   The page still draws its own rows: create the controls once, then every render calls
   view(allRows) and draws what comes back.

     thead       its cells are clicked to sort (the thead may be re-rendered)
     columns     one entry per cell: row => text or number to sort by, null = not sortable
                 (or a function returning that list, when the columns can change)
     search      the search box, matched against searchText(row)
     filters     [{ el: <select>, value: row => string }]; an empty selection keeps every row
     size        rows-per-page <select>; "all" shows everything
     footer      element that receives "Showing x–y of n" and the page buttons
     onChange    called when the page needs to render again */
function tableControls({ thead, columns, search, searchText, filters = [], size, footer, onChange }) {
  let page = 1, sortCol = null, dir = 1;
  const cols = () => typeof columns === 'function' ? columns() : columns;
  const fromStart = () => { page = 1; onChange(); };
  search.addEventListener('input', fromStart);
  [...filters.map(f => f.el), size].forEach(el => el.addEventListener('change', fromStart));

  /* a second click on the same heading reverses the order */
  function sortBy(th) {
    if (!th || !cols()[th.cellIndex]) return;
    const i = th.cellIndex;
    dir = i === sortCol ? -dir : 1;
    sortCol = i;
    fromStart();
    thead.rows[0].cells[i].focus({ preventScroll: true });   // the page may have redrawn the headings
  }
  thead.addEventListener('click', e => sortBy(e.target.closest('th')));
  thead.addEventListener('keydown', e => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    e.preventDefault(); sortBy(e.target.closest('th'));
  });
  footer.addEventListener('click', e => {
    const b = e.target.closest('button[data-page]');
    if (!b) return;
    page = Number(b.dataset.page);
    onChange();
    const current = footer.querySelector('[aria-current]');   // the buttons were redrawn
    if (current) current.focus({ preventScroll: true });
  });

  /* empty values stay last in both directions */
  function compare(a, b) {
    const value = cols()[sortCol], x = value(a), y = value(b);
    const noX = x === null || x === undefined || x === '', noY = y === null || y === undefined || y === '';
    if (noX || noY) return noX - noY;
    return dir * (typeof x === 'number' && typeof y === 'number' ? x - y
      : String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: 'base' }));
  }

  function markHeadings() {
    const list = cols();
    [...thead.rows[0].cells].forEach((th, i) => {
      if (!list[i]) return;
      th.classList.add('sortable');
      th.tabIndex = 0;
      if (i === sortCol) th.setAttribute('aria-sort', dir > 0 ? 'ascending' : 'descending');
      else th.removeAttribute('aria-sort');
    });
  }

  function drawFooter(found, total, from, to, pages) {
    const info = (found ? `Showing ${from + 1}–${to} of ${found}` : 'Showing 0 entries')
      + (found < total ? ` (filtered from ${total})` : '');
    const button = (label, target, attrs) => `<button type="button" class="pager-btn" data-page="${target}" ${attrs}>${label}</button>`;
    let numbers = '', last = 0;
    for (let n = 1; n <= pages; n++) {
      if (n !== 1 && n !== pages && Math.abs(n - page) > 1) continue;
      if (n - last > 1) numbers += '<span class="pager-gap">…</span>';
      numbers += button(n, n, `data-num${n === page ? ' aria-current="page"' : ''}`);
      last = n;
    }
    footer.innerHTML = `<span class="table-info">${info}</span>` + (pages < 2 ? '' : `<nav class="pager" aria-label="Pages">
      ${button('‹', page - 1, `aria-label="Previous page"${page === 1 ? ' disabled' : ''}`)}${numbers}
      <span class="pager-compact">Page ${page} of ${pages}</span>
      ${button('›', page + 1, `aria-label="Next page"${page === pages ? ' disabled' : ''}`)}</nav>`);
  }

  function view(rows) {
    const q = search.value.trim().toLowerCase();
    let found = rows.filter(r => (!q || searchText(r).toLowerCase().includes(q))
      && filters.every(f => !f.el.value || f.value(r) === f.el.value));
    if (sortCol !== null) found = found.slice().sort(compare);
    const per = Number(size.value) || found.length || 1;
    const pages = Math.max(1, Math.ceil(found.length / per));
    page = Math.min(page, pages);
    const from = (page - 1) * per;
    markHeadings();
    drawFooter(found.length, rows.length, from, Math.min(from + per, found.length), pages);
    return found.slice(from, from + per);
  }
  /* for showing a different set of rows: first page, no sorting, search and filters cleared */
  function reset() {
    page = 1; sortCol = null; dir = 1; search.value = '';
    filters.forEach(f => { f.el.value = ''; });
  }
  /* go to the page holding this row; search and filters are cleared so it can't be hidden */
  function reveal(rows, row) {
    search.value = '';
    filters.forEach(f => { f.el.value = ''; });
    const list = sortCol === null ? rows : rows.slice().sort(compare);
    const per = Number(size.value) || list.length || 1;
    page = Math.floor(Math.max(0, list.indexOf(row)) / per) + 1;
    onChange();
  }
  return { view, reset, reveal };
}

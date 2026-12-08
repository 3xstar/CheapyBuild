const storageKey = 'pcforge_catalog_filters';

function readFilters() {
  try {
    return JSON.parse(sessionStorage.getItem(storageKey));
  } catch {
    return null;
  }
}

function saveFilters() {
  try {
    sessionStorage.setItem(storageKey, JSON.stringify({
      path: location.pathname,
      search: location.search,
    }));
  } catch {
    // Navigation still works when storage is unavailable.
  }
}

const filters = document.querySelector('#catalog-filters');
if (filters) {
  initializeCatalog(filters);
} else {
  const saved = readFilters();
  for (const link of document.querySelectorAll('[data-catalog-return]')) {
    const url = new URL(link.href);
    if (saved?.path === url.pathname && typeof saved.search === 'string') {
      url.search = saved.search;
      link.href = url.href;
    }
  }
}

function initializeCatalog(filters) {
  const query = filters.elements.q;
  const category = filters.elements.category;
  const reset = document.querySelector('#catalog-reset');
  const grid = document.querySelector('#catalog-grid');
  const empty = document.querySelector('#catalog-empty');
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const cards = Array.from(grid.querySelectorAll('.component-card'), card => ({
    card,
    title: card.dataset.title.toLowerCase(),
    brand: card.dataset.brand.toLowerCase(),
    category: card.dataset.category,
    visible: !card.hidden,
    animation: null,
  }));
  const hiddenFrame = { opacity: 0, transform: 'scale(0.98)' };
  const visibleFrame = { opacity: 1, transform: 'scale(1)' };

  function setCardVisibility(entry, visible) {
    if (entry.visible === visible) return entry.animation?.finished;
    entry.visible = visible;
    const { card } = entry;
    card.inert = !visible;

    if (reducedMotion.matches) {
      entry.animation?.cancel();
      entry.animation = null;
      card.hidden = !visible;
      return;
    }

    if (entry.animation) {
      entry.animation.reverse();
      return entry.animation.finished;
    }

    card.hidden = false;
    const animation = card.animate(
      visible ? [hiddenFrame, visibleFrame] : [visibleFrame, hiddenFrame],
      { duration: 180, easing: 'cubic-bezier(0.22, 1, 0.36, 1)', fill: 'both' },
    );
    entry.animation = animation;
    animation.onfinish = () => {
      card.hidden = !entry.visible;
      entry.animation = null;
      animation.cancel();
    };
    return animation.finished;
  }

  let filterVersion = 0;

  async function filterCatalog() {
    const version = ++filterVersion;
    const text = query.value.trim().toLowerCase();
    const matches = new Set(cards.filter(entry =>
      (!category.value || entry.category === category.value)
      && (entry.title.includes(text) || entry.brand.includes(text))
    ));
    reset.hidden = !text && !category.value;
    if (matches.size) empty.hidden = true;

    const exits = [];
    for (const entry of cards) {
      if (!matches.has(entry)) {
        const exit = setCardVisibility(entry, false);
        if (exit) exits.push(exit);
      } else if (!entry.card.hidden) {
        setCardVisibility(entry, true);
      }
    }
    if (exits.length) await Promise.allSettled(exits);
    if (version !== filterVersion) return;
    for (const entry of matches) setCardVisibility(entry, true);
    empty.hidden = matches.size > 0;
  }

  function updateCatalog() {
    filterCatalog();
    const url = new URL(location.href);
    for (const field of [query, category]) {
      const value = field.value.trim();
      if (value) url.searchParams.set(field.name, value);
      else url.searchParams.delete(field.name);
    }
    if (url.href !== location.href) history.replaceState(history.state, '', url);
    saveFilters();
  }

  query.addEventListener('input', updateCatalog);
  category.addEventListener('change', updateCatalog);
  filters.addEventListener('submit', event => {
    event.preventDefault();
    updateCatalog();
  });
  reset.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    query.value = '';
    category.value = '';
    updateCatalog();
    query.focus({ preventScroll: true });
  });
  grid.addEventListener('click', event => {
    if (event.target.closest('[data-catalog-detail]')) saveFilters();
  });
}

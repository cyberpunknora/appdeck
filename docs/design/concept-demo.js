(() => {
  const root = document.documentElement;
  const main = document.getElementById('appWindow');
  const inMain = (sel) => (main ? [...main.querySelectorAll(sel)] : []);
  const one = (sel) => (main ? main.querySelector(sel) : null);

  const themeButtons = [...document.querySelectorAll('[data-theme-pref]')];
  function applyTheme(theme) {
    root.dataset.theme = theme;
    themeButtons.forEach((b) =>
      b.classList.toggle('is-active', b.dataset.themePref === theme)
    );
  }
  themeButtons.forEach((b) =>
    b.addEventListener('click', () => applyTheme(b.dataset.themePref))
  );
  applyTheme(root.dataset.theme || 'dark');

  const accentButtons = [...document.querySelectorAll('[data-accent-pref]')];
  function applyAccent(accent) {
    root.dataset.accent = accent;
    accentButtons.forEach((b) =>
      b.classList.toggle('is-active', b.dataset.accentPref === accent)
    );
  }
  accentButtons.forEach((b) =>
    b.addEventListener('click', () => applyAccent(b.dataset.accentPref))
  );
  if (accentButtons.length) applyAccent(root.dataset.accent || 'mono');

  const depthButtons = [...document.querySelectorAll('[data-depth-pref]')];
  function applyDepth(depth) {
    root.dataset.depth = depth;
    depthButtons.forEach((b) =>
      b.classList.toggle('is-active', b.dataset.depthPref === depth)
    );
  }
  depthButtons.forEach((b) =>
    b.addEventListener('click', () => applyDepth(b.dataset.depthPref))
  );
  if (depthButtons.length) applyDepth(root.dataset.depth || 'black');

  function fitWindow() {
    if (!main) return;
    const scale = Math.min(1, (window.innerWidth - 32) / 1280);
    main.style.zoom = scale;
  }
  window.addEventListener('resize', fitWindow);
  fitWindow();

  const rows = inMain('.rows .row');
  const filterChips = inMain('.filter-bar .filter-chip');
  const filterBar = one('#filterBar');
  const filterClear = one('#filterClear');
  const filtersToggle = one('#filtersToggle');
  const selectedCount = one('#selectedCount');
  const foundCount = one('#foundCount');
  const runningCount = one('#runningCount');
  const startButton = one('#startButton');
  const stopButton = one('#stopButton');
  let activeFilter = 'all';

  function matches(row, filter) {
    const hidden = row.dataset.hidden === 'true';
    switch (filter) {
      case 'hidden': return hidden;
      case 'all': return !hidden;
      case 'running': return !hidden && row.dataset.running === 'true';
      case 'favorite': return !hidden && row.dataset.favorite === 'true';
      case 'system': return !hidden && row.dataset.system === 'true';
      case 'protected': return !hidden && row.dataset.protected === 'true';
      case 'admin': return !hidden && row.dataset.admin === 'true';
      default: return true;
    }
  }

  function updateCounts() {
    filterChips.forEach((chip) => {
      const count = chip.querySelector('.count');
      if (count) {
        count.textContent = rows.filter((r) => matches(r, chip.dataset.filter)).length;
      }
    });
    if (foundCount) foundCount.textContent = rows.filter((r) => matches(r, activeFilter)).length;
    if (runningCount) {
      runningCount.textContent = rows.filter(
        (r) => !r.hidden && r.dataset.running === 'true'
      ).length;
    }
  }

  function applyFilter() {
    rows.forEach((row) => { row.hidden = !matches(row, activeFilter); });
    updateCounts();
  }

  function updateSelected() {
    const selected = rows.filter((r) => r.classList.contains('is-selected'));
    if (selectedCount) selectedCount.textContent = selected.length;
    if (startButton) {
      const disabled = selected.length === 0;
      startButton.disabled = disabled;
      startButton.classList.toggle('is-disabled', disabled);
      startButton.setAttribute('aria-disabled', String(disabled));
    }
    if (stopButton) {
      const canStop = selected.some((r) => r.dataset.running === 'true');
      stopButton.disabled = !canStop;
      stopButton.classList.toggle('is-idle', !canStop);
      stopButton.title = canStop
        ? 'Закрыть выбранные запущенные'
        : 'Среди выбранных нет запущенных';
    }
  }

  rows.forEach((row) => {
    const checkCell = row.querySelector('.cell.check');
    if (checkCell) {
      checkCell.addEventListener('click', () => {
        row.classList.toggle('is-selected');
        updateSelected();
      });
    }
  });

  const clearBtn = one('#clearSelection');
  if (clearBtn) {
    clearBtn.addEventListener('click', () => {
      rows.forEach((r) => r.classList.remove('is-selected'));
      updateSelected();
    });
  }

  if (filtersToggle && filterBar) {
    filtersToggle.addEventListener('click', () => {
      const open = filterBar.hidden;
      filterBar.hidden = !open;
      filtersToggle.setAttribute('aria-pressed', String(open));
      filtersToggle.classList.toggle('is-active', open);
    });
  }
  if (filterClear) {
    filterClear.addEventListener('click', () => {
      activeFilter = 'all';
      filterChips.forEach((c) => c.classList.toggle('is-active', c.dataset.filter === 'all'));
      applyFilter();
      if (filterBar) filterBar.hidden = true;
      if (filtersToggle) {
        filtersToggle.setAttribute('aria-pressed', 'false');
        filtersToggle.classList.remove('is-active');
      }
    });
  }
  filterChips.forEach((chip) => {
    chip.addEventListener('click', () => {
      activeFilter = chip.dataset.filter;
      filterChips.forEach((c) => c.classList.toggle('is-active', c === chip));
      applyFilter();
    });
  });

  const detailsPanel = one('#detailsPanel');
  const panelToggle = one('#panelToggle');
  if (panelToggle && detailsPanel) {
    panelToggle.addEventListener('click', () => {
      const open = detailsPanel.classList.toggle('is-open');
      panelToggle.setAttribute('aria-expanded', String(open));
    });
  }
  const tabs = inMain('.details-tab');
  const panes = inMain('.details-pane');
  tabs.forEach((tab) => {
    tab.addEventListener('click', () => {
      tabs.forEach((t) => t.classList.toggle('is-active', t === tab));
      panes.forEach((p) => p.classList.toggle('is-active', p.dataset.pane === tab.dataset.pane));
    });
  });

  const profileButtons = [...document.querySelectorAll('[data-profile-demo]')];
  profileButtons.forEach((b) => {
    b.addEventListener('click', () => {
      const empty = b.dataset.profileDemo === 'empty';
      const filled = document.getElementById('profilesFilled');
      const emptyEl = document.getElementById('profilesEmpty');
      if (filled) filled.hidden = empty;
      if (emptyEl) emptyEl.hidden = !empty;
      profileButtons.forEach((x) => x.classList.toggle('is-active', x === b));
    });
  });

  const pathToggle = document.getElementById('demoPathToggle');
  if (pathToggle && main) {
    pathToggle.addEventListener('click', () => {
      const shown = main.classList.toggle('show-path');
      pathToggle.setAttribute('aria-pressed', String(shown));
      pathToggle.classList.toggle('is-active', shown);
    });
  }

  applyFilter();
  updateSelected();
  if (filterBar) filterBar.hidden = false;
  if (filtersToggle) {
    filtersToggle.setAttribute('aria-pressed', 'true');
    filtersToggle.classList.add('is-active');
  }
})();

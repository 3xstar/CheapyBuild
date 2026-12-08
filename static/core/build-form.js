(() => {
  const items = document.querySelector('#build-items');
  const form = items.closest('form');
  const identityToggle = document.querySelector('#build-identity-toggle');
  const identityFields = document.querySelector('#build-identity-fields');
  const name = document.querySelector('#build-name');
  const descriptionPreview = document.querySelector('#build-description-preview');
  const titleInput = form.elements.title;
  const descriptionInput = form.elements.description;

  function setIdentityExpanded(expanded) {
    identityToggle.setAttribute('aria-expanded', String(expanded));
    identityFields.inert = !expanded;
  }

  function updateIdentityPreview() {
    name.textContent = titleInput.value.trim() || 'Новая сборка';
    const description = descriptionInput.value.trim();
    descriptionPreview.textContent = description.length > 160
      ? description.slice(0, 159) + '…'
      : description;
    descriptionPreview.hidden = !description;
  }

  setIdentityExpanded(identityFields.hasAttribute('data-has-errors'));
  identityToggle.hidden = false;
  identityToggle.addEventListener('click', () => setIdentityExpanded(identityFields.inert));
  titleInput.addEventListener('input', updateIdentityPreview);
  descriptionInput.addEventListener('input', updateIdentityPreview);
  form.addEventListener('invalid', event => {
    if (identityFields.contains(event.target)) setIdentityExpanded(true);
  }, true);

  const totalForms = document.getElementById(items.dataset.totalFormsId);
  const maxForms = Number(form.querySelector('[name$="-MAX_NUM_FORMS"]').value) || Infinity;
  const pool = document.querySelector('#formset-rows');
  const prototype = document.querySelector('#new-item-template').content;
  const addButton = document.querySelector('#slot-add-template').content.firstElementChild;
  const slots = document.querySelector('#build-slots');
  const parts = JSON.parse(document.querySelector('#configurator-parts').textContent);
  const byId = new Map(parts.map(part => [part.id, part]));
  const categories = [
    ['case', 'Корпус'],
    ['motherboard', 'Материнская плата'],
    ['cpu', 'Процессор'],
    ['cooler', 'Кулер'],
    ['ram', 'Оперативная память (ОЗУ)', true],
    ['gpu', 'Видеокарта'],
    ['psu', 'Блок питания'],
    ['ssd', 'Накопители (SSD)', true],
  ];
  const groups = new Map();
  const rows = [];
  const spareRows = [];
  const stand = document.querySelector('#workbench');
  const standList = document.querySelector('#workbench-parts');
  const standEmpty = document.querySelector('#workbench-empty');
  const total = document.querySelector('#build-total');
  const status = document.querySelector('#build-compatibility');
  const power = document.querySelector('#build-power');
  const missingList = document.querySelector('#build-missing ul');
  const ready = document.querySelector('#build-missing p');
  const layers = Array.from(stand.querySelectorAll('[data-layer]'));
  const money = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB' });

  function priceSpan(cents) {
    const price = document.createElement('span');
    price.className = 'price-nowrap';
    price.textContent = money.format(cents / 100);
    return price;
  }
  const normalize = value => value.trim().toLowerCase();
  const memoryStandards = value => normalize(value).match(/ddr\s*\d+/g)?.map(type => type.replace(/\s/g, ''))
    ?? (value.trim() ? [normalize(value)] : []);
  const selectPart = element => element.querySelector('select[name$="-component"]');

  function incompatibility(a, b) {
    const pair = [a.category, b.category];
    const boardPair = pair.includes('motherboard');
    if (boardPair && (pair.includes('cpu') || pair.includes('cooler'))
        && a.socket && b.socket && normalize(a.socket) !== normalize(b.socket)) return 'сокет';
    const compareMemory = (pair.includes('ram') && pair.every(kind => ['ram', 'cpu', 'motherboard'].includes(kind)))
      || (boardPair && pair.includes('cpu'));
    if (compareMemory) {
      const first = memoryStandards(a.memory);
      const second = memoryStandards(b.memory);
      if (first.length && second.length && !first.some(type => second.includes(type))) return 'DDR4-DDR5';
    }
    if (boardPair && pair.includes('case')) {
      const [board, enclosure] = a.category === 'motherboard' ? [a, b] : [b, a];
      const size = normalize(enclosure.factor);
      const supported = {
        atx: ['atx', 'matx', 'mini-itx'],
        matx: ['matx', 'mini-itx'],
        'e-atx': ['e-atx', 'atx', 'matx', 'mini-itx'],
      }[size] ?? [size];
      if (size && board.factor && !supported.includes(normalize(board.factor))) return 'форм-фактор корпуса';
    }
    return '';
  }

  function makeGroup(key, label, multiple) {
    const section = document.createElement('div');
    section.className = 'card build-slot';
    section.setAttribute('role', 'group');
    const heading = document.createElement('h3');
    heading.className = 'slot-heading';
    heading.id = `slot-heading-${key}`;
    section.setAttribute('aria-labelledby', heading.id);
    heading.textContent = label;
    const preview = document.createElement('img');
    preview.className = 'slot-preview';
    preview.src = `${slots.dataset.categoryIcons}${key === 'other' ? 'default' : key}.svg`;
    preview.alt = '';
    preview.width = 140;
    preview.height = 88;
    const category = document.createElement('div');
    category.append(heading, preview);
    const controls = document.createElement('div');
    controls.className = 'slot-rows';
    const fields = document.createElement('div');
    fields.className = 'slot-fields';
    fields.append(controls);
    section.append(category, fields);
    const group = { key, section, controls, multiple };
    if (multiple && key !== 'other') {
      group.add = addButton.cloneNode(true);
      group.add.setAttribute('aria-label', `Добавить ещё: ${label}`);
      group.add.addEventListener('click', () => {
        const row = addRow(group);
        refresh();
        if (row) {
          row.wrapper.classList.add('slot-row-entering');
          row.component.focus({ preventScroll: true });
        }
      });
      fields.append(group.add);
    }
    groups.set(key, group);
    slots.append(section);
    return group;
  }

  function setOptions(row, value) {
    const available = row.group.key === 'other'
      ? parts : parts.filter(part => part.category === row.group.key);
    row.component.replaceChildren(new Option('Выберите комплектующее', ''));
    for (const part of available) row.component.add(new Option(part.name, part.id));
    row.component.value = value;
  }

  function placeRow(row, group, value) {
    row.group = group;
    row.wrapper.classList.remove('slot-row-entering');
    row.wrapper.append(row.element);
    group.controls.append(row.wrapper);
    setOptions(row, value);
  }

  function setupRow(element) {
    const component = selectPart(element);
    const source = element.querySelector('select[name$="-source"]');
    const removeField = element.querySelector('input[name$="-DELETE"]');
    const identity = element.querySelector('input[name$="-id"]');
    const wrapper = document.createElement('div');
    wrapper.className = 'slot-row';
    const row = { element, wrapper, component, source, removeField, identity };
    removeField.parentElement.hidden = true;
    const sourceField = source.parentElement;
    component.parentElement.classList.add('slot-component');
    sourceField.classList.add('slot-source');
    const price = document.createElement('p');
    price.className = 'slot-price numeric';
    price.id = `${source.id}-price`;
    source.setAttribute('aria-describedby', [source.getAttribute('aria-describedby'), price.id].filter(Boolean).join(' '));
    const note = document.createElement('p');
    note.className = 'slot-note';
    note.id = `${component.id}-note`;
    component.setAttribute('aria-describedby', [component.getAttribute('aria-describedby'), note.id].filter(Boolean).join(' '));
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'button slot-remove';
    remove.textContent = 'Убрать';
    remove.addEventListener('click', () => {
      const group = row.group;
      removeField.checked = true;
      pool.append(element);
      wrapper.remove();
      if (!identity.value) {
        spareRows.push(row);
        component.value = '';
        source.value = '';
        element.querySelectorAll('.errorlist').forEach(error => error.remove());
      }
      fillGroup(group);
      refresh();
      (group.controls.querySelector('select') || group.add || form.querySelector('[name="title"]')).focus();
    });
    row.remove = remove;
    row.note = note;
    row.price = price;
    row.sourceField = sourceField;
    element.append(price, remove, note);
    component.addEventListener('change', () => {
      const part = byId.get(component.value);
      if (!part && identity.value) {
        // Clearing a persisted selection must carry Django's DELETE flag.
        remove.click();
        return;
      }
      if (part && !source.value) source.value = part.retail === null && part.avito !== null ? 'avito' : 'retail';
      if (!part) source.value = '';
      refresh(part ? row : undefined);
    });
    source.addEventListener('change', () => refresh());
    rows.push(row);
    return row;
  }

  function addRow(group) {
    let row = spareRows.pop();
    if (!row) {
      const index = Number(totalForms.value);
      if (index >= maxForms) return null;
      const fragment = prototype.cloneNode(true);
      for (const element of fragment.querySelectorAll('*')) {
        for (const name of ['id', 'name', 'for', 'aria-describedby', 'aria-labelledby']) {
          if (element.hasAttribute(name)) {
            element.setAttribute(name, element.getAttribute(name).replaceAll('__prefix__', index));
          }
        }
      }
      row = setupRow(fragment.firstElementChild);
      totalForms.value = index + 1;
    }
    row.removeField.checked = false;
    placeRow(row, group, '');
    return row;
  }

  function fillGroup(group) {
    if (!group.controls.children.length && group.key !== 'other') addRow(group);
    group.section.hidden = group.key === 'other' && !group.controls.children.length;
  }

  function refresh(installedRow) {
    const active = rows.filter(row => row.group && !row.removeField.checked);
    const selected = active.map(row => ({ row, part: byId.get(row.component.value) })).filter(entry => entry.part);
    const knownWatts = selected.filter(({ part }) => part.category !== 'psu' && part.watts !== null);
    const minimum = knownWatts.reduce((sum, { part }) => sum + part.watts, 150);
    const lowPower = knownWatts.length > 0 && selected.some(({ part }) => (
      part.category === 'psu' && part.watts !== null && part.watts < minimum
    ));
    let blockingRow;
    let blockingMessage = '';

    for (const row of active) {
      const part = byId.get(row.component.value);
      const compare = selected.filter(entry => entry.row !== row).map(entry => entry.part);
      const reasonFor = candidate => compare.map(other => incompatibility(candidate, other)).find(Boolean);
      let selectedReason = '';
      for (const option of row.component.options) {
        const candidate = byId.get(option.value);
        if (!candidate) continue;
        const reason = reasonFor(candidate);
        const warning = reason ? `Несовместимо: ${reason}` : '';
        const rating = knownWatts.length && candidate.category === 'psu' && candidate.watts !== null
          ? (candidate.watts < minimum ? `ниже ${minimum} Вт` : 'подходит по мощности') : '';
        option.disabled = Boolean(warning);
        option.textContent = [candidate.name, warning || rating].filter(Boolean).join(' — ');
        if (option.selected) selectedReason = warning;
      }
      const duplicate = part && groups.has(part.category) && !groups.get(part.category).multiple
        && compare.some(other => other.category === part.category);
      const issue = selectedReason || (duplicate ? 'В этой категории можно оставить только одну деталь.' : '');
      if (issue && !blockingRow) {
        blockingRow = row;
        blockingMessage = issue;
      }

      row.component.classList.toggle('slot-invalid', Boolean(issue));
      row.sourceField.hidden = !part && !row.source.value && !row.sourceField.querySelector('.errorlist');
      row.remove.hidden = !part && !row.identity.value && row.group.key !== 'other'
        && row.group.controls.children.length === 1;
      const price = part?.[row.source.value];
      row.note.textContent = issue;
      row.note.hidden = !issue;
      if (part) {
        row.price.replaceChildren(price == null ? 'Нет цены' : priceSpan(price));
      }
      row.price.hidden = !part;
    }

    for (const group of groups.values()) {
      if (group.add) {
        group.add.disabled = (!spareRows.length && Number(totalForms.value) >= maxForms)
          || active.some(row => row.group === group && !row.component.value);
      }
    }

    const counts = new Map();
    for (const { part } of selected) counts.set(part.category, (counts.get(part.category) || 0) + 1);
    const absent = categories.filter(([key]) => !counts.has(key)).map(([, label]) => label);
    if (missingList.textContent !== absent.join('')) {
      missingList.replaceChildren(...absent.map(label => {
        const entry = document.createElement('li');
        entry.textContent = label;
        return entry;
      }));
    }
    missingList.hidden = !absent.length;
    ready.hidden = Boolean(absent.length);
    const installedPart = byId.get(installedRow?.component.value);
    for (const layer of layers) {
      const count = counts.get(layer.dataset.layer) || 0;
      layer.classList.toggle('installed', count > 0);
      if (layer.dataset.layer === installedPart?.category) {
        layer.animate(
          [{ strokeWidth: 1.5 }, { strokeWidth: 3, offset: 0.35 }, { strokeWidth: 1.5 }],
          { duration: 320, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' },
        );
      }
      layer.querySelectorAll('.extra-part').forEach((piece, index) => {
        piece.classList.toggle('installed-extra', index + 1 < count);
      });
    }
    standEmpty.hidden = Boolean(selected.length);
    standList.hidden = !selected.length;
    let priceSum = 0;
    let unpriced = 0;
    const lines = document.createDocumentFragment();
    for (const { row, part } of selected.sort((a, b) => (
      categories.findIndex(([key]) => key === a.part.category)
      - categories.findIndex(([key]) => key === b.part.category)
    ))) {
      const price = part[row.source.value];
      if (price == null) unpriced++;
      else priceSum += price;
      const line = document.createElement('li');
      if (row === installedRow) line.classList.add('part-installing');
      const link = document.createElement('a');
      link.href = `#${row.component.id}`;
      link.textContent = part.name;
      link.addEventListener('click', event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        row.component.focus();
      });
      const market = document.createElement('span');
      market.className = 'muted';
      const source = row.source.selectedOptions[0]?.textContent;
      if (source) market.append(source, ' · ');
      market.append(price == null ? 'нет цены' : priceSpan(price));
      line.append(link, market);
      lines.append(line);
    }
    standList.replaceChildren(lines);
    total.replaceChildren(priceSpan(priceSum));
    if (unpriced) total.append(` · без цены: ${unpriced}`);
    status.textContent = blockingMessage || (lowPower ? 'Выбранному БП не хватает мощности' : selected.length
      ? 'По указанным характеристикам конфликтов нет' : 'Комплектующие ещё не выбраны');
    status.classList.toggle('build-warning', Boolean(blockingRow || lowPower));
    power.textContent = knownWatts.length ? `Рекомендуемый БП: от ${minimum} Вт (известный TDP + 150 Вт)` : '';
    power.hidden = !knownWatts.length;
    return blockingRow;
  }

  for (const [key, label, multiple] of categories) makeGroup(key, label, multiple);
  const other = makeGroup('other', 'Другие позиции', true);
  const blankOption = new Option('Выберите комплектующее', '');
  selectPart(prototype).replaceChildren(blankOption);

  for (const element of Array.from(pool.children)) {
    const row = setupRow(element);
    if (row.removeField.checked) continue;
    const value = row.component.value;
    if (!value && !row.source.value && !row.identity.value && !element.querySelector('.errorlist')) {
      spareRows.push(row);
      continue;
    }
    placeRow(row, groups.get(byId.get(value)?.category) || other, value);
  }
  for (const group of groups.values()) fillGroup(group);
  pool.hidden = true;
  slots.hidden = false;
  stand.hidden = false;
  refresh();

  if (items.hasAttribute('data-prefill-component')) {
    const part = byId.get(new URLSearchParams(location.search).get('component'));
    if (part) {
      const group = groups.get(part.category);
      const row = group ? rows.find(entry => entry.group === group && !entry.component.value) : addRow(other);
      if (row) {
        row.group.section.hidden = false;
        row.component.value = part.id;
        row.component.dispatchEvent(new Event('change'));
      }
    }
  }

  form.addEventListener('submit', event => {
    const invalid = refresh();
    if (invalid) {
      event.preventDefault();
      invalid.component.focus();
    }
  });
  window.addEventListener('pageshow', event => {
    if (event.persisted) refresh();
  });
})();

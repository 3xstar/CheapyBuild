const buildItems = document.querySelector('#build-items');
const addBuildItem = document.querySelector('#add-build-item');
const itemTemplate = document.querySelector('#new-item-template');
const totalForms = buildItems && document.getElementById(buildItems.dataset.totalFormsId);

if (buildItems && addBuildItem && itemTemplate && totalForms) {
  const maxForms = totalForms.form.querySelector('input[name$="-MAX_NUM_FORMS"]');
  const canAdd = () => !maxForms?.value || Number(totalForms.value) < Number(maxForms.value);

  function appendItem() {
    if (!canAdd()) return null;

    const index = Number(totalForms.value);
    const fragment = itemTemplate.content.cloneNode(true);
    for (const element of fragment.querySelectorAll('[id], [name], [for], [aria-describedby], [aria-labelledby]')) {
      for (const attribute of ['id', 'name', 'for', 'aria-describedby', 'aria-labelledby']) {
        if (element.hasAttribute(attribute)) {
          element.setAttribute(attribute, element.getAttribute(attribute).replaceAll('__prefix__', index));
        }
      }
    }
    const fieldset = fragment.querySelector('fieldset');
    fieldset.querySelector('legend').textContent = `Позиция ${index + 1}`;
    buildItems.append(fragment);
    totalForms.value = index + 1;
    addBuildItem.hidden = !canAdd();
    return fieldset.querySelector('select[name$="-component"]');
  }

  addBuildItem.hidden = !canAdd();
  addBuildItem.addEventListener('click', () => appendItem()?.focus());

  if (buildItems.hasAttribute('data-prefill-component')) {
    const component = new URLSearchParams(window.location.search).get('component');
    const prototypeSelect = itemTemplate.content.querySelector('select[name$="-component"]');
    if (component && prototypeSelect && Array.from(prototypeSelect.options).some(option => option.value === component)) {
      const emptySelect = Array.from(buildItems.querySelectorAll('select[name$="-component"]'))
        .find(select => !select.value);
      const select = emptySelect || appendItem();
      if (select) select.value = component;
    }
  }
}

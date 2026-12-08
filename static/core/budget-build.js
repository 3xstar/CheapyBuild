const minimums = JSON.parse(document.getElementById('budget-minimums').textContent);
const form = document.getElementById('budget-form');
const hint = document.getElementById('budget-hint');
const price = document.createElement('span');
price.className = 'price-nowrap';
const format = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });

function updateMinimum() {
  const minimum = minimums[form.elements.priority.value];
  if (minimum == null) {
    form.elements.budget.placeholder = '';
    hint.textContent = 'Для выбранного источника пока нет полного совместимого комплекта.';
    return;
  }

  const amount = format.format(Number(minimum));
  form.elements.budget.placeholder = `от ${amount}\u00a0₽`;
  price.textContent = `${amount} ₽`;
  hint.replaceChildren('Минимальный бюджет для полной сборки из каталога: от ', price, '.');
}

form.elements.priority.addEventListener('change', updateMinimum);
window.addEventListener('pageshow', updateMinimum);
updateMinimum();

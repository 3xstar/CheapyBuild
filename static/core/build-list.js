(() => {
  const dialog = document.querySelector('#build-delete-dialog');
  if (typeof dialog?.showModal !== 'function') return;

  const form = dialog.querySelector('form');
  const title = dialog.querySelector('#build-delete-title');

  form.querySelector('[type="button"]').addEventListener('click', () => dialog.close());
  document.addEventListener('click', (event) => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey
        || event.shiftKey || event.altKey) return;

    const link = event.target.closest('[data-build-delete]');
    if (!link) return;

    event.preventDefault();
    form.action = link.href;
    title.textContent = `Удалить сборку «${link.dataset.buildDelete}»?`;
    dialog.showModal();
  });
})();

(function () {
  'use strict';

  var root = document.documentElement;
  var storageKey = 'pcforge-theme';

  function readTheme() {
    try {
      return window.localStorage.getItem(storageKey) === 'dark' ? 'dark' : 'light';
    } catch (error) {
      return 'light';
    }
  }

  function saveTheme(theme) {
    try {
      window.localStorage.setItem(storageKey, theme);
    } catch (error) {
      // Private browsing or disabled storage must not break the switcher.
    }
  }

  function setTheme(theme) {
    var selected = theme === 'dark' ? 'dark' : 'light';
    root.setAttribute('data-theme', selected);
    var toggle = document.getElementById('theme-toggle');
    if (!toggle) return;
    toggle.setAttribute('aria-pressed', String(selected === 'dark'));
    toggle.textContent = selected === 'dark' ? 'Светлая тема' : 'Тёмная тема';
    toggle.hidden = false;
  }

  // This runs from the head so the saved theme is selected before the page paints.
  setTheme(readTheme());

  function initialiseToggle() {
    var toggle = document.getElementById('theme-toggle');
    if (!toggle || toggle.dataset.themeReady === 'true') return;
    toggle.dataset.themeReady = 'true';
    toggle.addEventListener('click', function () {
      var nextTheme = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      setTheme(nextTheme);
      saveTheme(nextTheme);
    });
    setTheme(root.getAttribute('data-theme'));
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initialiseToggle);
  } else {
    initialiseToggle();
  }
}());

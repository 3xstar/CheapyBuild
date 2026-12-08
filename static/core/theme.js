(function () {
  'use strict';

  var root = document.documentElement;
  var storageKey = 'cheapybuild-theme';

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
    toggle.hidden = false;
  }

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

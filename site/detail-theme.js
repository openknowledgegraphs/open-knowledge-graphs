// Shares the homepage preference; category accents do not change that preference.
(() => {
  const button = document.querySelector('.theme-toggle');
  if (!button) return;
  function showTheme() {
    const light = document.documentElement.dataset.theme === 'light';
    button.textContent = light ? 'Dark mode' : 'Light mode';
    button.setAttribute('aria-pressed', String(light));
  }
  button.addEventListener('click', () => {
    const theme = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem('okg-theme', theme); } catch (_) { /* Session only. */ }
    showTheme();
    window.dispatchEvent(new Event('okg-theme-change'));
  });
  showTheme();
})();

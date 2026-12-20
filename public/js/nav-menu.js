// Loaded with defer. Keep the native disclosure usable without JavaScript.
for (const menu of document.querySelectorAll('.nav-menu')) {
  const toggle = menu.querySelector('summary');
  const close = () => {
    menu.open = false;
    toggle.focus({ preventScroll: true });
  };
  menu.dataset.dismissable = '';
  menu.addEventListener('click', (event) => {
    if (!menu.open) return;
    if (event.target === menu || (
      event.target.closest('.nav-drawer a') && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey
    )) close(); // Dismiss on backdrop or navigation; leave the link's default action intact.
  });
  menu.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && menu.open) {
      event.preventDefault();
      event.stopPropagation();
      close();
    }
  });
  menu.addEventListener('focusout', (event) => {
    if (event.relatedTarget && !menu.contains(event.relatedTarget)) menu.open = false;
  });
}

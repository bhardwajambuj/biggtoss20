// Enhance the native disclosure without making the navigation depend on JS.
export function setupNavMenu(menu) {
  if (!menu) return;
  const toggle = menu.querySelector('summary');
  const close = () => {
    menu.open = false;
    toggle.focus({ preventScroll: true });
  };
  menu.dataset.dismissable = '';
  menu.addEventListener('click', (event) => {
    if (event.target === menu && menu.open) close(); // Click on the backdrop.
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

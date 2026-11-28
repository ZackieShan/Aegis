// "Other apps" in the tools list opens the shared app drawer (static/drawer.js — the same one other apps load).
const button = document.getElementById('tool-apps-btn');
if (button) {
  const open = (event) => { event.preventDefault(); if (window.AegisDrawer) window.AegisDrawer.toggle(); };
  button.addEventListener('click', open);
  button.addEventListener('keydown', (event) => { if (event.key === 'Enter' || event.key === ' ') open(event); });
}

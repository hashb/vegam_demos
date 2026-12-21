// Injected by record.mjs: the 3D viewport fills the window, with its overlays hidden.
(() => {
  const s = document.createElement('style');
  s.textContent = `
    #viewport { position: fixed !important; inset: 0 !important; width: 100vw !important; height: 100vh !important;
      max-width: none !important; max-height: none !important; z-index: 2147483000 !important; margin: 0 !important;
      border: 0 !important; border-radius: 0 !important; }
    #viewport > :not(canvas):not(:has(canvas)) { display: none !important; }
    #viewport .scene-info, #viewport .views, #viewport [class*="legend"], #viewport [class*="label"], #viewport button { display: none !important; }
  `;
  document.head.appendChild(s);
  window.dispatchEvent(new Event('resize'));
})();

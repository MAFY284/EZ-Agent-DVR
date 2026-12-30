"""CSS y JavaScript que convierten la interfaz web nativa de Agent DVR en un
visor limpio a pantalla completa.

No se modifica ningún archivo de Agent DVR: todo se inyecta en la página que
carga Qt WebEngine (modo kiosco).  El truco principal es usar el objeto global
`window.agent` que expone la propia web de Agent DVR para:
  - cerrar los avisos iniciales de idioma / bienvenida,
  - sustituir en memoria la vista 0 por todas las cámaras activadas,
  - ocultar los controles de administración de Agent DVR.
"""
from __future__ import annotations

import json

# Script que se inyecta en DocumentCreation (antes del JavaScript de Agent DVR)
# para que el reproductor nazca con audio activado incluso si la página se
# recarga (p. ej. al cerrar el diálogo inicial de idioma).
AUTOPLAY_BOOTSTRAP_JS = r"""
(function () {
  try {
    localStorage.setItem('autoplayAudio', 'true');
    localStorage.setItem('muted', 'false');
  } catch (e) {}
})();
"""

KIOSK_CSS = """
#mainControls, #mainControls2, #tabControls, #navSystem, #navScrim,
#sidebar, #alertcontainer, #playerClose, #toast, #context-menu,
#navTop, #menuControls, #navBottom {
    display: none !important;
}
html, body {
    background: #000 !important;
    overflow: hidden !important;
    margin: 0 !important;
    padding: 0 !important;
    cursor: default;
}
#content, #mainApp, #frmMain {
    background: #000 !important;
}
#navWrapper {
    background: transparent !important;
    pointer-events: none !important;
}
"""

KIOSK_JS = r"""
(function () {
  if (window.__cctvKioskInstalled) return 'installed';
  window.__cctvKioskInstalled = true;

  window.__cctvEnsureStyle = function () {
    if (!document.getElementById('cctv-kiosk-style')) {
      var s = document.createElement('style');
      s.id = 'cctv-kiosk-style';
      s.type = 'text/css';
      s.textContent = __CCTV_CSS__;
      (document.head || document.documentElement).appendChild(s);
    }
  };

  window.__cctvCloseModals = function () {
    var root = document.getElementById('vue-modal-root');
    if (!root) return 'none';
    var txt = (root.innerText || '').trim();
    if (!txt) return 'none';
    var btns = Array.prototype.slice.call(root.querySelectorAll('button'));
    var low = txt.toLowerCase();
    // Selector de idioma inicial de Agent DVR
    if (low.indexOf('language') === 0 || low.indexOf('idioma') === 0) {
      var ok = btns.find(function (b) { return /^ok$/i.test((b.innerText || '').trim()); });
      if (ok) { ok.click(); return 'language'; }
    }
    // Asistente de bienvenida / configuración inicial de Agent DVR
    if (low.indexOf('welcome to agent dvr') >= 0 || low.indexOf('bienvenido a agent dvr') >= 0 ||
        low.indexOf("let's configure a few things") >= 0) {
      var cancel = btns.find(function (b) { return /cancel|cancelar/i.test((b.innerText || '').trim()); });
      if (cancel) { cancel.click(); return 'welcome'; }
      var close = root.querySelector('button.btn-close, [data-bs-dismiss="modal"]');
      if (close) { close.click(); return 'welcome-close'; }
    }
    return 'other';
  };

  window.__cctvApplyView = function (ids) {
    try {
      var a = window.agent;
      if (!a || !a.server || !a.screens || !a.screens.live) return 'notready';
      var live = a.screens.live;
      var views = a.server.views;
      if (!views || !views.length) return 'noviews';
      var want = ids.map(function (id) { return { oid: id, ot: 2, position: 1 }; });
      var wantS = JSON.stringify(want);
      var curS = JSON.stringify(views[0].objects || []);
      var changed = false;
      if (curS !== wantS) {
        views[0].objects = want;
        // Asegurar que la vista 0 usa el layout de cuadrícula 1 Grid si está vacío
        changed = true;
      }
      var onLive = false;
      try { onLive = (a.screen === live) || (a.screen && a.screen.name === 'Live'); } catch (e) { onLive = false; }
      if (!onLive) {
        if (typeof a.changeScreen === 'function') {
          try { a.changeScreen('live', false, true); } catch (e) {}
        } else {
          location.hash = '#Live';
        }
      }
      if (changed || a.viewIndex !== 0 || !live.inited || !onLive) {
        if (typeof live.startView === 'function') {
          live.startView(0);
        }
      }
      return changed ? 'updated' : 'ok';
    } catch (e) {
      return 'err:' + (e && e.message ? e.message : e);
    }
  };

  window.__cctvEnsureAudio = function () {
    try {
      var a = window.agent;
      if (!a) return 'noagent';
      a.autoplayAudio = true;
      var v = a.videoPlayer;
      if (v && v.muted) v.muted = false;
      var au = a.audioPlayer;
      if (au) {
        if (au.muted) au.muted = false;
        if (au.srcObject && au.paused && v && !v.paused) {
          var p = au.play();
          if (p && typeof p.catch === 'function') p.catch(function () {});
        }
      }
      return 'ok';
    } catch (e) { return 'err'; }
  };

  window.__cctvTick = function (ids) {
    try { window.__cctvEnsureStyle(); } catch (e) {}
    try { window.__cctvEnsureAudio(); } catch (e) {}
    var m = 'none';
    try { m = window.__cctvCloseModals(); } catch (e) { m = 'none'; }
    var r = 'none';
    try { r = window.__cctvApplyView(ids); } catch (e) { r = 'err'; }
    return JSON.stringify({ modal: m, view: r });
  };

  return 'ok';
})();
"""


def autoplay_bootstrap_js() -> str:
    """Script temprano para que el audio arranque activado desde el primer momento."""
    return AUTOPLAY_BOOTSTRAP_JS


def kiosk_js() -> str:
    """Script de instalación de las funciones de kiosco en la página."""
    return KIOSK_JS.replace("__CCTV_CSS__", json.dumps(KIOSK_CSS))


def tick_js(camera_ids: list[int]) -> str:
    """Llamada periódica: cierra modales y aplica la vista con esas cámaras."""
    ids = json.dumps([int(i) for i in camera_ids])
    return f"(function(){{ if(typeof window.__cctvTick==='function'){{ return window.__cctvTick({ids}); }} return 'notinstalled'; }})()"


def install_and_tick_js(camera_ids: list[int]) -> str:
    """Instala (si hace falta) y ejecuta un tick; útil tras cada carga de página."""
    ids = json.dumps([int(i) for i in camera_ids])
    installer = kiosk_js()
    return (
        "(function(){ try { if (typeof window.__cctvTick !== 'function') { "
        + installer
        + " } return window.__cctvTick("
        + ids
        + "); } catch(e) { return 'err:' + e; } })()"
    )

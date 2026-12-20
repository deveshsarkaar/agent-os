/* ==========================================================================
   Propvance IT Solutions - mobile layer enhancement for the office dashboard
   File: web/it-company-mobile.js  (optional progressive enhancement)
   Works alongside web/it-company-mobile.css on web/it-company.html.
   - mobile menu: backdrop, outside/scroll lock, Escape, closes on any item
   - drawer: scroll lock, focus to close button, focus returns to the trigger
   - aria-expanded on the burger; closes overlays when the viewport grows
   No data is fetched, stored or invented here. Safe to omit: layout works from CSS alone.
   ========================================================================== */
(function () {
  'use strict';

  var MENU_MAX = 860; // the burger / mobile menu exist up to this width in it-company.css
  var mq = window.matchMedia ? window.matchMedia('(max-width: ' + MENU_MAX + 'px)') : null;
  var lastDrawerOpen = null;
  var focusReturn = null;

  function byId(id) { return document.getElementById(id); }
  function isMenuOpen() {
    var m = byId('pvMobileMenu');
    return !!(m && !m.classList.contains('hidden'));
  }
  function ensureScrim() {
    var scrim = byId('pvMenuScrim');
    if (!scrim) {
      scrim = document.createElement('div');
      scrim.id = 'pvMenuScrim';
      scrim.className = 'pv-menu-scrim hidden';
      scrim.setAttribute('aria-hidden', 'true');
      scrim.addEventListener('click', hideMenu);
      document.body.appendChild(scrim);
    }
    return scrim;
  }
  function hideMenu() {
    var menu = byId('pvMobileMenu');
    if (menu && !menu.classList.contains('hidden')) menu.classList.add('hidden');
  }

  function syncOverlays() {
    var drawer = byId('pcDrawer');
    var menu = byId('pvMobileMenu');
    var burger = byId('pvBurger');
    var drawerOpen = !!(drawer && !drawer.classList.contains('hidden'));

    // A drawer is the stronger modal: close the dropdown if both would be visible.
    if (drawerOpen && isMenuOpen()) hideMenu();

    var mOpen = isMenuOpen();
    var scrim = ensureScrim();
    if (scrim) scrim.classList.toggle('hidden', !mOpen);
    if (burger) burger.setAttribute('aria-expanded', mOpen ? 'true' : 'false');
    document.documentElement.classList.toggle('pcm-scroll-lock', drawerOpen || mOpen);

    if (drawerOpen !== lastDrawerOpen) {
      if (drawerOpen) {
        focusReturn = document.activeElement;
        var close = byId('pcDrawerClose');
        if (close) {
          window.setTimeout(function () {
            try { close.focus({ preventScroll: true }); }
            catch (e) { try { close.focus(); } catch (e2) {} }
          }, 40);
        }
      } else if (focusReturn && typeof focusReturn.focus === 'function' && document.contains(focusReturn)) {
        try { focusReturn.focus({ preventScroll: true }); } catch (e) {}
        focusReturn = null;
      }
      lastDrawerOpen = drawerOpen;
    }
  }

  function observeOverlays() {
    if (!window.MutationObserver) return;
    var mo = new MutationObserver(syncOverlays);
    ['pvMobileMenu', 'pcDrawer', 'pcDrawerBackdrop'].forEach(function (id) {
      var el = byId(id);
      if (el) mo.observe(el, { attributes: true, attributeFilter: ['class'] });
    });
  }

  function onViewportChange() {
    if (mq && !mq.matches) hideMenu();
    syncOverlays();
  }

  function wireMenu() {
    var menu = byId('pvMobileMenu');
    var burger = byId('pvBurger');
    if (burger) {
      burger.setAttribute('aria-controls', 'pvMobileMenu');
      burger.setAttribute('aria-haspopup', 'true');
      burger.setAttribute('aria-expanded', 'false');
    }
    if (menu) {
      // base script closes the menu for data-pv / data-action buttons only;
      // this also closes it for plain anchor links (Home, About Us, ...).
      menu.addEventListener('click', function (ev) {
        var item = ev.target && ev.target.closest ? ev.target.closest('a, button') : null;
        if (item) hideMenu();
      });
    }
    // Click anywhere outside the menu / burger closes it (nav logo, hero, etc.).
    document.addEventListener('click', function (ev) {
      if (!isMenuOpen()) return;
      var t = ev.target;
      if (t && t.closest && (t.closest('#pvMobileMenu') || t.closest('#pvBurger') || t.closest('#pvMenuScrim'))) return;
      hideMenu();
    });
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && isMenuOpen()) {
        hideMenu();
        var b = byId('pvBurger');
        if (b) { try { b.focus(); } catch (e) {} }
      }
    });
  }

  function init() {
    var drawer = byId('pcDrawer');
    if (drawer) {
      drawer.setAttribute('role', 'dialog');
      drawer.setAttribute('aria-modal', 'true');
    }
    wireMenu();
    ensureScrim();
    observeOverlays();
    syncOverlays();
    if (mq) {
      if (mq.addEventListener) mq.addEventListener('change', onViewportChange);
      else if (mq.addListener) mq.addListener(onViewportChange);
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();

/* Real-estate office hub — hotspots + live Muse API status */
(function () {
  'use strict';
  var R = window.RES;
  R.$$('.res-hotspot').forEach(function (dot) {
    dot.addEventListener('click', function () {
      R.$$('.res-hotspot').forEach(function (d) { d.classList.remove('on'); });
      dot.classList.add('on');
      var target = document.querySelector(dot.getAttribute('data-target'));
      if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  });
  (async function () {
    var healthy = false;
    var count = null;
    try { await R.api('/api/health'); healthy = true; } catch (e) {}
    try {
      var data = await R.api('/api/properties?limit=1&status=active');
      if (data && Array.isArray(data.properties)) count = R.num(data.total != null ? data.total : data.properties.length);
      healthy = true;
    } catch (e) {}
    var badge = R.$('#officeSource');
    var countEl = R.$('#officeLiveCount');
    if (healthy && count !== null) {
      R.setSource(badge, true, 'Live Muse API · ' + count + ' active listing' + (count === 1 ? '' : 's'));
      countEl.textContent = String(count);
    } else if (healthy) {
      R.setSource(badge, true, 'Muse API reachable');
      countEl.textContent = 'Live';
    } else {
      R.setSource(badge, false, 'Muse API unreachable · showing the office scene');
      countEl.textContent = 'Preview';
    }
  })();
})();

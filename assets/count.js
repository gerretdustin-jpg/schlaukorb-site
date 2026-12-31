/* Anonymer Klickzähler: Seitenaufruf und Klicks auf die Store-Knöpfe. Keine Cookies,
   keine Kennung; gesendet werden nur Seite und Art. Fällt der Zähler aus, passiert nichts. */
(function () {
  var url = 'https://korbly-production.up.railway.app/web/count';
  function send(what) {
    try {
      var body = JSON.stringify({ page: location.pathname.replace(/index\.html$/, ''), what: what });
      if (navigator.sendBeacon) navigator.sendBeacon(url, body);
      else fetch(url, { method: 'POST', body: body, mode: 'no-cors', keepalive: true }).catch(function () {});
    } catch (e) {}
  }
  send('view');
  document.addEventListener('click', function (e) {
    var a = e.target && e.target.closest && e.target.closest('a[href]');
    if (!a) return;
    if (a.href.indexOf('https://apps.apple.com/') === 0 && a.href.indexOf('id6763761390') > 0) send('apple');
    else if (a.href.indexOf('https://play.google.com/') === 0 && a.href.indexOf('com.gert31.korbly') > 0) send('google');
  }, true);
})();

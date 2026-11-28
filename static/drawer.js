/* The app drawer: one list of links between the household's apps (Aegis, OmniDex, whatever comes next).
 *
 * Any app shows it by loading this one file from Aegis:
 *     <script src="https://<aegis>/static/drawer.js" defer></script>
 * It adds a small round button in a corner; a tap opens the list. Options, as attributes on the tag:
 *     data-corner="bottom-right" | "bottom-left" | "top-right" | "top-left"
 *     data-button="none"      no button: open it yourself with  window.AegisDrawer.toggle()
 *     data-offset="56"        how far the list sits from that edge, in pixels (to clear a header)
 * Plain script, no dependencies, its own shadow root (the host page's styles cannot reach in, nor its out).
 * Inside Aegis an administrator can add and remove links here; other apps only read the list. */
(function () {
  'use strict';
  if (window.AegisDrawer) return;
  var tag = document.currentScript;
  var base = tag && tag.src ? new URL(tag.src).origin : location.origin;
  var inside = base === location.origin && !!document.querySelector('meta[name="aegis-app"], #tool-apps-btn');
  var corner = (tag && tag.dataset.corner) || 'bottom-right';
  var wantButton = !(tag && tag.dataset.button === 'none');
  var offset = Math.max(0, Math.min(400, parseInt((tag && tag.dataset.offset) || '', 10) || (wantButton ? 68 : 16)));
  var state = { links: [], canEdit: false, open: false, loaded: false, problem: '' };

  var host = document.createElement('div');
  host.setAttribute('data-aegis-drawer', '');
  var root = host.attachShadow({ mode: 'open' });
  var side = corner.indexOf('left') >= 0 ? 'left' : 'right';
  var edge = corner.indexOf('top') >= 0 ? 'top' : 'bottom';
  root.innerHTML = '<style>' +
    ':host{all:initial}' +
    '*{box-sizing:border-box;font-family:system-ui,-apple-system,"Segoe UI",sans-serif}' +
    '.fab{position:fixed;' + side + ':16px;' + edge + ':16px;z-index:2147483000;width:44px;height:44px;border-radius:50%;border:1px solid rgba(128,128,128,.4);' +
      'background:#1d2330;color:#e9edf5;cursor:pointer;display:flex;align-items:center;justify-content:center;box-shadow:0 2px 10px rgba(0,0,0,.35)}' +
    '.fab:focus-visible,.row:focus-visible,button:focus-visible,input:focus-visible{outline:2px solid #7aa2ff;outline-offset:2px}' +
    '.panel{position:fixed;' + side + ':12px;' + edge + ':' + offset + 'px;z-index:2147483001;width:min(320px,calc(100vw - 24px));max-height:min(70vh,560px);' +
      'overflow:auto;background:#1d2330;color:#e9edf5;border:1px solid rgba(128,128,128,.4);border-radius:12px;box-shadow:0 8px 30px rgba(0,0,0,.45);padding:10px}' +
    '.panel[hidden]{display:none}' +
    'h2{font-size:13px;font-weight:600;margin:4px 6px 8px;opacity:.75;letter-spacing:.02em}' +
    '.row{display:flex;gap:10px;align-items:center;padding:9px 8px;border-radius:8px;color:inherit;text-decoration:none}' +
    '.row:hover{background:rgba(255,255,255,.08)}' +
    '.row.here{opacity:.55}' +
    '.dot{flex:0 0 32px;height:32px;border-radius:8px;background:#32405c;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:14px}' +
    '.name{font-size:15px;font-weight:600;line-height:1.2}.about{font-size:12px;opacity:.7;line-height:1.3;margin-top:2px}' +
    '.grow{flex:1;min-width:0}.note{font-size:12px;opacity:.7;margin:6px 8px}' +
    '.x{border:0;background:transparent;color:inherit;opacity:.5;cursor:pointer;font-size:16px;padding:4px 6px;border-radius:6px}.x:hover{opacity:1}' +
    'form{display:grid;gap:6px;margin:8px 4px 2px;padding-top:8px;border-top:1px solid rgba(128,128,128,.3)}' +
    'input{font-size:14px;padding:7px 8px;border-radius:7px;border:1px solid rgba(128,128,128,.45);background:#141924;color:inherit;width:100%}' +
    '.add{font-size:14px;padding:7px 10px;border-radius:7px;border:1px solid rgba(128,128,128,.45);background:#2b3a5c;color:inherit;cursor:pointer}' +
    '</style>' +
    (wantButton ? '<button class="fab" type="button" aria-label="Other apps" aria-expanded="false" title="Other apps">' +
      '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="5" r="2"/><circle cx="12" cy="5" r="2"/><circle cx="19" cy="5" r="2"/>' +
      '<circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/><circle cx="5" cy="19" r="2"/><circle cx="12" cy="19" r="2"/><circle cx="19" cy="19" r="2"/></svg></button>' : '') +
    '<div class="panel" role="dialog" aria-label="Other apps" hidden></div>';
  var fab = root.querySelector('.fab');
  var panel = root.querySelector('.panel');

  function el(name, attrs, text) {
    var node = document.createElement(name);
    Object.keys(attrs || {}).forEach(function (key) { node.setAttribute(key, attrs[key]); });
    if (text != null) node.textContent = text;
    return node;
  }

  // "You are here" is one row: of the links at this address, the one whose path reaches furthest into the page
  // being shown. (Aegis at "/" and a page of it that is listed as an app of its own are two rows.)
  function pathHere(url) {
    try { var u = new URL(url, location.href); return u.origin === location.origin ? u.pathname.replace(/\/+$/, '') + '/' : null; } catch (_) { return null; }
  }
  function whereWeAre() {
    var at = location.pathname.replace(/\/+$/, '') + '/', best = null, reach = -1;
    state.links.forEach(function (link) {
      var path = pathHere(link.url);
      if (path !== null && at.indexOf(path) === 0 && path.length > reach) { best = link; reach = path.length; }
    });
    return best;
  }

  function draw() {
    panel.textContent = '';
    panel.appendChild(el('h2', {}, 'Apps in this house'));
    if (state.problem) panel.appendChild(el('div', { class: 'note' }, state.problem));
    var current = whereWeAre();
    state.links.forEach(function (link) {
      var here = link === current;
      var row = el('a', { class: 'row' + (here ? ' here' : ''), href: link.url, rel: 'noopener' });
      if (!here) row.setAttribute('target', '_blank');
      row.appendChild(el('span', { class: 'dot', 'aria-hidden': 'true' }, (link.name || '?').charAt(0).toUpperCase()));
      var words = el('span', { class: 'grow' });
      words.appendChild(el('div', { class: 'name' }, link.name + (here ? ' (you are here)' : '')));
      if (link.about) words.appendChild(el('div', { class: 'about' }, link.about));
      row.appendChild(words);
      if (state.canEdit && link.source === 'added') {
        var gone = el('button', { class: 'x', type: 'button', title: 'Remove ' + link.name, 'aria-label': 'Remove ' + link.name }, '×');
        gone.addEventListener('click', function (event) {
          event.preventDefault(); event.stopPropagation();
          change('DELETE', '/api/drawer/' + encodeURIComponent(link.id));
        });
        row.appendChild(gone);
      }
      panel.appendChild(row);
    });
    if (state.loaded && state.links.length <= 1 && !state.problem) {
      panel.appendChild(el('div', { class: 'note' }, state.canEdit ? 'No other apps yet. Add one below, or host one on this server.' : 'No other apps yet.'));
    }
    if (state.canEdit) {
      var form = el('form', {});
      var name = el('input', { type: 'text', placeholder: 'Name (e.g. OmniDex)', maxlength: '40', 'aria-label': 'Name' });
      var url = el('input', { type: 'url', placeholder: 'https://…', 'aria-label': 'Address' });
      var about = el('input', { type: 'text', placeholder: 'What it is (optional)', maxlength: '140', 'aria-label': 'What it is' });
      form.appendChild(name); form.appendChild(url); form.appendChild(about);
      form.appendChild(el('button', { class: 'add', type: 'submit' }, 'Add a link'));
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        change('POST', '/api/drawer', { name: name.value, url: url.value, about: about.value });
      });
      panel.appendChild(form);
    }
  }

  function take(found) {
    state.links = (found && found.links) || [];
    state.canEdit = !!(found && found.can_edit);
    state.loaded = true; state.problem = '';
    draw();
  }

  function load() {
    var address = inside ? '/api/drawer' : base + '/api/drawer/public';
    return fetch(address, inside ? { credentials: 'same-origin' } : { mode: 'cors' })
      .then(function (answer) { if (!answer.ok) throw new Error(String(answer.status)); return answer.json(); })
      .then(take)
      .catch(function () { state.loaded = true; state.problem = 'The list could not be fetched just now.'; draw(); });
  }

  function change(method, path, body) {
    fetch(path, { method: method, credentials: 'same-origin', headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined })
      .then(function (answer) { return answer.json().then(function (found) { return { ok: answer.ok, found: found }; }); })
      .then(function (result) {
        if (result.ok) { take(result.found); return; }
        state.problem = (result.found && (result.found.detail || result.found.error)) || 'That did not work.';
        draw();
      })
      .catch(function () { state.problem = 'That did not work.'; draw(); });
  }

  function setOpen(open) {
    state.open = open;
    panel.hidden = !open;
    if (fab) fab.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) { draw(); load(); }
  }

  if (fab) fab.addEventListener('click', function () { setOpen(!state.open); });
  document.addEventListener('keydown', function (event) { if (event.key === 'Escape' && state.open) setOpen(false); });
  document.addEventListener('click', function (event) {
    if (state.open && !event.composedPath().includes(host) && !(event.target.closest && event.target.closest('[data-aegis-drawer-open]'))) setOpen(false);
  });

  window.AegisDrawer = { open: function () { setOpen(true); }, close: function () { setOpen(false); }, toggle: function () { setOpen(!state.open); },
                         links: function () { return load().then(function () { return state.links.slice(); }); } };
  (document.body ? Promise.resolve() : new Promise(function (done) { document.addEventListener('DOMContentLoaded', done); })).then(function () {
    document.body.appendChild(host);
  });
})();

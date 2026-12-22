(async () => {
const C = __CANVAS__, V = __ID__, D = document;
// One line of text at the foot of the page. It needs no click to go away.
const say = (t) => {
  let b = D.getElementById('easel-note');
  if (!b) {
    b = D.createElement('div');
    b.id = 'easel-note';
    b.setAttribute('role', 'status');
    b.style.cssText = 'position:fixed;z-index:2147483647;left:16px;right:16px;bottom:16px;max-width:620px;margin:0 auto;padding:12px 16px;border-radius:8px;background:#16202b;color:#fff;font:15px/1.45 system-ui,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35)';
    (D.body || D.documentElement).appendChild(b);
  }
  b.textContent = 'easel: ' + t;
};
// The document viewer, where the marked feedback is: the second click of a run.
if (/canvadocs/.test(location.host)) {
  const r = String(__VIEWER__);
  if (r.startsWith('NOT_READY')) {
    say(location.hash.startsWith('#easel=') ? 'the document viewer is still loading. Click the bookmark again in a few seconds.' : 'this page did not come from an easel run. Nothing was read.');
    return;
  }
  const show = () => {
    const S = window.__easelViewer || {};
    if (S.state === 'saved') { say('finished. Chrome saved one file for easel, and easel deletes it. You can close this tab.'); return true; }
    say('collecting your marked feedback, ' + (S.done || 0) + ' of ' + (S.total || 0) + ' documents. Keep this tab open.');
    return false;
  };
  if (!show()) { const t = setInterval(() => { if (show()) clearInterval(t); }, 1000); }
  return;
}
if (location.origin !== C) { say('open ' + C + ' in this tab, then click the bookmark again. Nothing was read.'); return; }
if (window.__easel) { say('easel is already reading Canvas in this tab.'); return; }
// Chrome lets a site reach apps on this computer only with the student's permission (Q1).
let perm = 'unknown';
for (const n of ['loopback-network', 'local-network-access']) { try { perm = (await navigator.permissions.query({name: n})).state; break; } catch (e) { /* another name */ } }
if (perm === 'denied') { say('Chrome blocks this site from reaching apps on this device. In the site settings for Canvas, allow it, then click the bookmark again.'); return; }
say('looking for your easel run. If Chrome asks whether this site may use apps on this device, click Allow.');
// Each waiting easel run answers on its own port. The click goes to the one run that waits for it, or to none.
// A port that never answers is given up after 5 s, or after 2 minutes while Chrome may still be asking.
const limit = (ms) => (typeof AbortSignal !== 'undefined' && AbortSignal.timeout) ? AbortSignal.timeout(ms) : undefined;
const found = [];
await Promise.all(Array.from({length: __PORTS__}, (_, i) => __FIRST__ + i).map(p =>
  fetch('http://127.0.0.1:' + p + '/bookmark', {cache: 'no-store', signal: limit(perm === 'granted' ? 5000 : 120000)}).then(r => r.ok ? r.json() : null)
    .then(j => { if (j && j.easel === 'bookmark') found.push(Object.assign(j, {port: p})); }, () => {})));
const w = found.filter(j => j.waiting);
if (!w.length) {
  say(found.length ? 'easel is already reading Canvas in another tab.' : 'no easel run is waiting. Type easel and your unit codes in a terminal, then click the bookmark again.');
  return;
}
if (w.length > 1) {
  say(w.length + ' easel runs wait for this click (' + w.map(j => j.units.join(' ')).join('; ') + '). Nothing was read. Stop all but one with Ctrl-C, then click the bookmark again.');
  return;
}
const j = w[0], H = 'http://127.0.0.1:' + j.port;
say('reading ' + j.units.join(', ') + ' from Canvas. Keep this tab open until the terminal says easel has finished.');
// While Canvas is read: Chrome asks before the tab leaves the page, and easel hears from the tab every 15 s.
const keep = (e) => { e.preventDefault(); e.returnValue = ''; };
addEventListener('beforeunload', keep);
const alive = setInterval(() => fetch(H + '/health', {mode: 'no-cors', cache: 'no-store'}).catch(() => {}), 15000);
const end = () => { removeEventListener('beforeunload', keep); clearInterval(alive); };
window.__easel = fetch(H + '/scrape.js?run=' + encodeURIComponent(j.run) + '&bookmark=' + V, {cache: 'no-store'})
  .then(r => { if (!r.ok) throw new Error('easel answered HTTP ' + r.status); return r.text(); })
  .then(t => { (0, eval)(t); return window.__EASEL_RUN; })
  .then(r => {
    end();
    if (r === 'not signed in to Canvas') { window.__easel = null; say('Canvas says this browser is not signed in. Sign in to Canvas, then click the bookmark again.'); return; }
    say('finished reading Canvas. The terminal shows the rest.');
  }, e => { end(); window.__easel = null; say('stopped: ' + ((e && e.message) || e) + '. The terminal says what to do.'); });
})()

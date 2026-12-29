// easel browser script. The helper serves this file and replaces __CFG__.
// It runs in a signed-in Canvas tab. It reads the Canvas API with the student's session,
// converts HTML to Markdown with the browser's own parser, and posts the results and the
// file bytes to the helper on 127.0.0.1. It sends Canvas read requests only.
(() => {
const CFG = __CFG__;
const SRV = CFG.server;
const ORIGIN = location.origin;

// A short break in the network fails every request of that moment. The helper then gets the same message again.
const post = async (path, body, type) => {
  for (let i = 0; ; i++) {
    try { return await fetch(SRV + path, {method: 'POST', body, headers: type ? {'Content-Type': type} : {}}); }
    catch (e) { if (i >= 3 || !SRV.startsWith('http')) throw e; await sleep(1000 * (i + 1)); }
  }
};
const log = (msg) => post('/log?run=' + CFG.run, String(msg)).catch(() => {});
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

// At most eight Canvas requests run at once, across all units.
let inFlight = 0;
const waiting = [];
async function slot(fn) {
  while (inFlight >= 8) await new Promise(r => waiting.push(r));
  inFlight++;
  try { return await fn(); } finally { inFlight--; const next = waiting.shift(); if (next) next(); }
}

// One Canvas read. The result says what happened, so the helper can tell a real answer from a failure:
//   {status, data}                    a complete answer (status 200) or Canvas's refusal (401, 403, 404)
//   {status: 0, data: null}           the network failed
//   {status, data, malformed: true}   status 200 but the body was not JSON
//   {status, data, partial: true}     a later page of a list failed; data holds the pages that arrived
// Throttling (HTTP 429, or 403 with "rate limit") and server errors are retried with bounded waits: the
// Retry-After header when Canvas sends one, else 1.5 s, 3 s, 4.5 s and 6 s, at most five tries.
const RETRY_MAX_MS = 10000;
async function retryWait(res, i) {
  const ra = parseFloat(res.headers.get('Retry-After') || '');
  return Math.min(RETRY_MAX_MS, Number.isFinite(ra) && ra > 0 ? ra * 1000 : 1500 * (i + 1));
}
async function api(url, {all = false, tries = 5} = {}) {
  let out = [], next = url.startsWith('http') ? url : ORIGIN + url, status = 0;
  while (next) {
    const r = await slot(async () => {
      let res = null;
      for (let i = 0; i < tries; i++) {
        try { res = await fetch(next, {headers: {Accept: 'application/json'}, credentials: 'include'}); }
        catch (e) { res = null; await sleep(1000 * (i + 1)); continue; }
        if (res.status === 429 || (res.status === 403 && /rate limit/i.test(await res.clone().text()))) { await sleep(await retryWait(res, i)); continue; }
        if (res.status >= 500) { await sleep(await retryWait(res, i)); continue; }
        break;
      }
      return res;
    });
    if (!r) return all && out.length ? {status: 0, data: out, partial: true} : {status: 0, data: null};
    status = r.status;
    const txt = (await r.text()).replace(/^while\(1\);/, '');
    let data, malformed = false; try { data = JSON.parse(txt); } catch { data = null; malformed = r.ok; }
    if (!r.ok) return all && out.length ? {status, data: out, partial: true} : {status, data};
    if (malformed) return all && out.length ? {status, data: out, partial: true} : {status, data, malformed: true};
    if (!all) return {status, data};
    if (!Array.isArray(data)) return out.length ? {status, data: out, partial: true} : {status, data, malformed: true};
    out = out.concat(data);
    const m = (r.headers.get('Link') || '').match(/<([^>]+)>;\s*rel="next"/);
    next = m ? m[1] : null;
  }
  return {status, data: out};
}
// What the bundle records for a list read: 200, Canvas's refusal, 0 for a network failure, or a word.
const st = (r) => r.partial ? 'incomplete' : (r.malformed || (r.status === 200 && !Array.isArray(r.data) && r.data !== null && typeof r.data !== 'object')) ? 'malformed' : r.status;

// GraphQL is a POST, but these queries only read.
async function graphql(query, variables) {
  const csrf = decodeURIComponent((document.cookie.match(/(?:^|;\s*)_csrf_token=([^;]+)/) || [])[1] || '');
  try {
    const r = await slot(() => fetch(ORIGIN + '/api/graphql', {method: 'POST', credentials: 'include',
      headers: {'Content-Type': 'application/json', Accept: 'application/json', 'X-CSRF-Token': csrf},
      body: JSON.stringify({query, variables})}));
    const d = await r.json().catch(() => null);
    return {status: r.status, data: d && d.data, errors: d && d.errors};
  } catch (e) { return {status: 0, data: null, errors: [String(e)]}; }
}

// Canvas's REST times look like 2026-09-04T03:12:45Z. GraphQL gives the same time with an offset.
const restTime = (t) => { const d = new Date(t); return isNaN(d) ? t : d.toISOString().replace(/\.\d{3}Z$/, 'Z'); };

// The last-changed time of every page and quiz in the units' modules, keyed by course id and then
// module item id. One GraphQL read for all units. A course that the read did not cover is missing.
async function changeTimes(cids) {
  const out = {};
  if (!cids.length) return out;
  const q = '{ ' + cids.map(c => `c${c}: course(id: "${c}") { modulesConnection(first: 100) { pageInfo { hasNextPage } ` +
    'nodes { moduleItems { _id content { ... on Page { updatedAt } ... on Quiz { updatedAt } } } } } }').join(' ') + ' }';
  const r = await graphql(q, {});
  if (r.status !== 200 || !r.data) return out;
  const failed = new Set((r.errors || []).map(e => (e.path || [])[0]));
  for (const c of cids) {
    const d = r.data['c' + c];
    if (failed.has('c' + c) || failed.has(undefined) || !d || !d.modulesConnection || d.modulesConnection.pageInfo.hasNextPage) continue;
    const t = {};
    for (const m of d.modulesConnection.nodes || []) for (const it of m.moduleItems || []) if (it.content && it.content.updatedAt) t[it._id] = it.content.updatedAt;
    out[c] = t;
  }
  return out;
}

async function pool(items, n, fn) {
  const res = new Array(items.length); let i = 0;
  await Promise.all(Array.from({length: Math.min(n, items.length)}, async () => {
    while (i < items.length) { const k = i++; try { res[k] = await fn(items[k], k); } catch (e) { res[k] = {error: String(e)}; } }
  }));
  return res;
}

// ---------- HTML to Markdown (recursive, no ordering traps) ----------
const FILE_RE = /\/files\/(\d+)|[?&]preview=(\d+)/;
const isCanvas = (u) => { try { return new URL(u).origin === ORIGIN; } catch { return false; } };
const enc = (u) => u.replace(/ /g, '%20').replace(/\(/g, '%28').replace(/\)/g, '%29');
const DECOR = /\b(logo|icon|banner|sub-?banner|divider|spacer|bullet|decorative)\b/i;
const IMG_NAME = /\.(png|jpe?g|gif|svg|webp|bmp|tiff?)$/i;
const BLOCK = new Set(['p','div','section','article','header','footer','main','aside','figure','figcaption','details','summary','dl','dt','dd','address','center','nav','form','fieldset']);
const SKIP = new Set(['script','style','noscript','template','button','input','select','textarea','svg','canvas','object','head','title','meta','link']);

function MD(html, base) {
  if (!html) return {md: '', files: [], media: [], refs: [], expected: 0, missing: []};
  const doc = new DOMParser().parseFromString('<div id="__r">' + html + '</div>', 'text/html');
  const root = doc.getElementById('__r');
  const files = new Set();
  const media = new Map();   // key -> title, for Canvas-hosted video and audio
  // Every object this text points at, for the coverage ledger. The helper decides what each one becomes.
  const refs = [], seen = new Set();
  const ref = (kind, id, title, extra) => { const k = kind + '\0' + id; if (seen.has(k)) return; seen.add(k); refs.push({kind, id: String(id), title: (title || '').trim(), ...(extra || {})}); };
  const LTI_RE = /\/external_tools\/(retrieve|\d+)/;
  const abs = (h) => { try { return new URL(h, base || ORIGIN + '/').href; } catch { return h; } };
  const inline = (s) => s.replace(/\s*\n\s*/g, ' ').replace(/ {2,}/g, ' ').trim();
  const wrap = (s, mark) => { if (!s.trim() || s.includes('\n')) return s; const m = s.match(/^(\s*)([\s\S]*?)(\s*)$/); return m[1] + mark + m[2] + mark + m[3]; };
  const block = (s) => { s = s.trim(); return s ? '\n\n' + s + '\n\n' : ''; };

  // text of a <pre>, keeping line breaks that editors store as <br> or <div>/<p>
  function preText(n) {
    let s = '';
    for (const k of n.childNodes) {
      if (k.nodeType === 3) s += k.nodeValue;
      else if (k.nodeType === 1) {
        const t = k.tagName.toLowerCase();
        if (t === 'br') s += '\n';
        else if (t === 'div' || t === 'p') { const x = preText(k); s += (s && !s.endsWith('\n') ? '\n' : '') + x + (x.endsWith('\n') ? '' : '\n'); }
        else s += preText(k);
      }
    }
    return s;
  }

  function kids(n, c) { let s = ''; for (const k of n.childNodes) s += conv(k, c); return s; }

  function conv(n, c) {
    if (n.nodeType === 3) return c.pre ? n.nodeValue : n.nodeValue.replace(/[ \t\r\n\f]+/g, ' ');
    if (n.nodeType !== 1) return '';
    const tag = n.tagName.toLowerCase();
    if (SKIP.has(tag)) return '';
    const cls = n.getAttribute('class') || '';
    if (/\bscreenreader-only\b/.test(cls)) return '';
    if (/^h[1-6]$/.test(tag)) {
      const t = inline(kids(n, {...c, heading: true}));
      return t ? '\n\n' + '#'.repeat(+tag[1]) + ' ' + t + '\n\n' : '';
    }
    switch (tag) {
      case 'br': return c.cell ? '<br>' : '\n';
      case 'hr': return '\n\n---\n\n';
      case 'a': {
        const h = n.getAttribute('href') || '';
        let t = inline(kids(n, {...c, link: true}));
        if (!t) { const im = n.querySelector('img[alt]'); t = im ? im.getAttribute('alt').trim() : ''; }
        if (!h || h.startsWith('javascript:')) return t;
        const u = abs(h);
        const f = isCanvas(u) && u.match(FILE_RE);
        if (f && !/\/users\/\d+\/files/.test(u)) { const id = f[1] || f[2]; files.add(id); ref('file', id, t); return '[' + t + '](FILE:' + id + ')'; }
        if (u.startsWith(ORIGIN) && h.startsWith('#')) return t;
        if (isCanvas(u) && LTI_RE.test(u)) ref('lti', u, t); else if (!isCanvas(u) && /^https?:/.test(u)) ref('external', u, t);
        return '[' + (t || u) + '](' + enc(u) + ')';
      }
      case 'img': {
        const isrc = abs(n.getAttribute('src') || '');
        if (/\bequation_image\b/.test(cls)) { const tex = n.getAttribute('data-equation-content') || n.getAttribute('alt') || ''; ref('image', isrc, tex, {image: 'equation'}); return tex ? '$' + tex.trim() + '$' : ''; }
        const alt = (n.getAttribute('alt') || '').trim();
        const fm = isCanvas(isrc) && isrc.match(FILE_RE);
        const decorative = !alt || IMG_NAME.test(alt) || /^image$/i.test(alt) || DECOR.test(alt);
        ref('image', fm ? (fm[1] || fm[2]) : isrc, alt, {image: decorative ? (alt ? 'decorative' : 'no alt text') : 'alt text', host: isCanvas(isrc) ? '' : isrc});
        if (c.link || decorative) return '';
        return '[image: ' + alt + ']';
      }
      case 'iframe': case 'video': case 'audio': case 'embed': {
        let src = n.getAttribute('src') || (n.querySelector && n.querySelector('source[src]') ? n.querySelector('source[src]').getAttribute('src') : '') || '';
        if (src) src = abs(src);
        const title = (n.getAttribute('title') || '').trim();
        if (!src) return '';
        // Canvas hosts the video itself: ask Canvas for its subtitle track later, and leave a place for the transcript link.
        const mm = isCanvas(src) && (src.match(/\/media_attachments_iframe\/(\d+)/) || src.match(/\/media_objects(?:_iframe)?\/([\w-]+)/));
        if (mm) {
          const key = (mm[0].includes('media_attachments') ? 'att:' : 'obj:') + mm[1];
          if (!media.has(key)) media.set(key, title || 'Video');
          ref('media', key, title || 'Video');
          return '\n\n[' + (title || 'Video on Canvas') + '](' + enc(src) + ')\n\nTRANSCRIPT:' + key + '\n\n';
        }
        ref(isCanvas(src) && LTI_RE.test(src) ? 'lti' : 'external', src, title || 'Embedded ' + tag);
        return '\n\n[' + (title || 'Embedded ' + tag) + '](' + enc(src) + ')\n\n';
      }
      case 'pre': {
        const t = preText(n).replace(/^\n+|\s+$/g, '');
        return '\n\n```\n' + t + '\n```\n\n';
      }
      case 'code': case 'kbd': case 'samp': case 'tt': {
        if (c.pre) return n.textContent;
        if (n.querySelector('br')) { const b = preText(n).replace(/^\n+|\s+$/g, ''); return b.trim() ? '\n\n```\n' + b + '\n```\n\n' : ''; }
        const t = n.textContent; if (!t.trim()) return t;
        const tick = t.includes('`') ? '``' : '`';
        return tick + t.replace(/\s+/g, ' ') + tick;
      }
      case 'strong': case 'b': {
        const t = kids(n, {...c, strong: true});
        return c.heading || c.strong ? t : wrap(t, '**');
      }
      case 'em': case 'i': case 'cite': {
        const t = kids(n, {...c, em: true});
        return c.heading || c.em ? t : wrap(t, '*');
      }
      case 's': case 'strike': case 'del': return wrap(kids(n, c), '~~');
      case 'ul': case 'ol': {
        let num = parseInt(n.getAttribute('start') || '1', 10) || 1;
        const lines = [];
        for (const li of n.children) {
          if (li.tagName.toLowerCase() !== 'li') { const t = conv(li, c).trim(); if (t) lines.push(t); continue; }
          const mark = tag === 'ol' ? (num++) + '. ' : '- ';
          let t = kids(li, {...c, cell: false}).replace(/[ \t]+\n/g, '\n').replace(/\n{2,}/g, '\n').trim();
          const pad = ' '.repeat(mark.length);
          t = t.split('\n').map((l, i) => i ? (l.trim() ? pad + l : l) : l).join('\n');
          lines.push(mark + t);
        }
        return lines.length ? '\n\n' + lines.join('\n') + '\n\n' : '';
      }
      case 'li': return '\n- ' + kids(n, c).trim() + '\n';
      case 'table': {
        const rows = [...n.querySelectorAll(':scope > tr, :scope > thead > tr, :scope > tbody > tr, :scope > tfoot > tr')];
        const capEl = n.querySelector(':scope > caption');
        const capT = capEl ? inline(kids(capEl, c)) : '';
        const lead = capT ? '\n\n' + capT + '\n\n' : '';
        // Markdown tables cannot hold code blocks, headings or nested tables: lay the cells out as blocks
        if (n.querySelector('pre, h1, h2, h3, h4, h5, h6, table')) {
          const out = [];
          for (const r of rows) for (const cell of r.children) {
            if (!/^t[hd]$/i.test(cell.tagName)) continue;
            const t = kids(cell, c).trim();
            if (t) out.push(cell.tagName.toLowerCase() === 'th' && !t.includes('\n') && !/^(#|\*\*)/.test(t) ? '**' + t.replace(/^\*\*|\*\*$/g, '') + '**' : t);
          }
          return lead + block(out.join('\n\n'));
        }
        const grid = rows.map(r => {
          const cells = [];
          for (const cell of r.children) {
            if (!/^t[hd]$/i.test(cell.tagName)) continue;
            const t = kids(cell, {...c, cell: true}).replace(/\n{2,}/g, '\n').trim().replace(/\n/g, '<br>').replace(/\|/g, '\\|').replace(/[ \t]{2,}/g, ' ');
            cells.push(t);
            for (let k = 1; k < (+cell.getAttribute('colspan') || 1); k++) cells.push('');
          }
          return cells;
        }).filter(r => r.length);
        if (!grid.length) return lead;
        const ncol = Math.max(...grid.map(r => r.length));
        if (ncol === 1 && grid.length === 1) return lead + block(kids(rows[0].children[0], c));
        const line = (r) => '| ' + Array.from({length: ncol}, (_, k) => r[k] || '').join(' | ') + ' |';
        const out = [line(grid[0]), '| ' + Array(ncol).fill('---').join(' | ') + ' |', ...grid.slice(1).map(line)];
        return lead + '\n\n' + out.join('\n') + '\n\n';
      }
      case 'caption': return '';
      case 'blockquote': {
        const t = kids(n, c).replace(/\n{3,}/g, '\n\n').trim();
        return t ? '\n\n' + t.split('\n').map(l => '> ' + l).join('\n') + '\n\n' : '';
      }
    }
    if (tag === 'span' && !c.pre && /font-family:[^;"]*(courier|monospace|consolas|menlo)/i.test(n.getAttribute('style') || '')) {
      const t = n.textContent;
      if (t.trim() && !t.includes('\n') && !n.querySelector('a,img,br')) { const tick = t.includes('`') ? '``' : '`'; return tick + t.replace(/\s+/g, ' ') + tick; }
    }
    if (BLOCK.has(tag)) return c.cell ? kids(n, c) + '\n' : block(kids(n, c));
    return kids(n, c);
  }

  // words the browser itself would show, for the coverage check
  const words = (t) => (t.toLowerCase().match(/[\p{L}\p{N}]+/gu) || []);
  const shown = root.cloneNode(true);
  shown.querySelectorAll([...SKIP].join(',') + ',.screenreader-only').forEach(x => x.remove());
  shown.querySelectorAll('br,p,div,li,td,th,tr,h1,h2,h3,h4,h5,h6,pre,table,caption,blockquote,section,article,ul,ol,dt,dd,a,hr,figure,figcaption,summary,details').forEach(x => { x.before(' '); x.after(' '); });
  const expected = words(shown.textContent.replace(/[\u200b\u200c\u200d\ufeff\u00ad]/g, ''));

  let md = conv(root, {});
  md = md.replace(/\u00a0/g, ' ').replace(/[\u200b\u200c\u200d\ufeff\u00ad]/g, '').replace(/\r\n?/g, '\n');
  md = md.split(/(\n```\n[\s\S]*?\n```\n)/).map((part, i) => i % 2 ? part :
    part.replace(/[ \t]+$/gm, '').replace(/^ (?=\S)/gm, '').replace(/\n{3,}/g, '\n\n')).join('');
  md = md.replace(/\n{3,}/g, '\n\n').trim();
  const have = new Map();
  for (const w of words(md.replace(/[*`~]/g, ''))) have.set(w, (have.get(w) || 0) + 1);
  const missing = [];
  for (const w of expected) { const k = have.get(w) || 0; if (k) have.set(w, k - 1); else missing.push(w); }
  return {md, files: [...files], media: [...media], refs, expected: expected.length, missing};
}

window.__EASEL_MD = MD;   // for checking a single page in the console

// ---------- one unit ----------
const unitRe = (unit) => new RegExp('(^|[^A-Za-z0-9])' + unit.replace(/[^A-Za-z0-9]/g, '') + '(?![0-9])', 'i');

async function findCourse(unit, knownId) {
  if (knownId) {
    const r = await api(`/api/v1/courses/${knownId}`);
    if (r.status === 200 && r.data) return r.data;
  }
  const re = unitRe(unit);
  for (const q of ['enrollment_state=active&', '']) {
    const r = await api(`/api/v1/courses?${q}per_page=100`, {all: true});
    const hits = (r.data || []).filter(c => re.test((c.course_code || '') + ' ' + (c.name || '')));
    if (hits.length) return hits.sort((a, b) => b.id - a.id)[0];
  }
  return null;
}

let groupsOnce = null;
const myGroups = () => groupsOnce || (groupsOnce = api('/api/v1/users/self/groups?per_page=100', {all: true}));

const viewerDocs = [];   // filled as units finish: {key, unit, url}

// A file host that refused a download without cookies once in this run gets cookies first after that.
const omitRefused = new Set();

async function scrapeUnit(U, course, timesP, t0) {
  if (course && course.error) throw course.error;
  if (!course) { await post(`/error?unit=${U.unit}&run=${CFG.run}`, 'No Canvas course matches ' + U.unit + '. Check the unit code.'); return U.unit + ': not found'; }
  const cid = course.id, B = `/api/v1/courses/${cid}`;
  const page = (slug) => `${ORIGIN}/courses/${cid}/pages/${slug}`;
  await log(`${U.unit}: course ${cid}`);

  const [mods, asg, ann, crs, tabs, disc, groupsR, subs, pagesAll, filesAll, front, staffR, inboxA, inboxB, scheme, eventsR] = await Promise.all([
    api(`${B}/modules?include[]=items&include[]=content_details&per_page=100`, {all: true}),
    api(`${B}/assignments?per_page=100&order_by=due_at&include[]=score_statistics`, {all: true}),
    api(`${B}/discussion_topics?only_announcements=true&per_page=100`, {all: true}),
    api(`${B}?include[]=syllabus_body&include[]=term&include[]=teachers`),
    api(`${B}/tabs`),
    api(`${B}/discussion_topics?per_page=100`, {all: true}),
    api(`${B}/assignment_groups?per_page=100`, {all: true}),
    api(`${B}/students/submissions?student_ids[]=self&include[]=submission_comments&include[]=rubric_assessment&include[]=submission_history&per_page=100`, {all: true}),
    api(`${B}/pages?per_page=100`, {all: true}),
    api(`${B}/files?per_page=100`, {all: true}),
    api(`${B}/front_page`),
    api(`${B}/users?enrollment_type[]=teacher&enrollment_type[]=ta&enrollment_type[]=designer&include[]=enrollments&per_page=100`, {all: true}),
    api(`/api/v1/conversations?scope=inbox&filter[]=course_${cid}&per_page=100`, {all: true}),
    api(`/api/v1/conversations?scope=archived&filter[]=course_${cid}&per_page=100`, {all: true}),
    graphql('query($id: ID!) { course(id: $id) { gradingStandard { title data { letterGrade baseValue } } } }', {id: String(cid)}),
    api(`/api/v1/calendar_events?context_codes[]=course_${cid}&all_events=true&per_page=100`, {all: true}),
  ]);
  const ok = (r) => r.status === 200 && !r.partial && Array.isArray(r.data) ? r.data : [];

  const allFiles = new Set();
  const allMedia = new Map();
  const fileMeta = {};
  const coverage = {words: 0, missing: 0, pages: [], by: {}};   // by: Canvas address of a text -> [words, missing]
  const refs = {};   // Canvas address of a text -> the objects it points at
  const md = (html, base) => {
    const r = MD(html, base); r.files.forEach(f => allFiles.add(f)); (r.media || []).forEach(([k, title]) => { if (!allMedia.has(k)) allMedia.set(k, title); });
    if (r.refs && r.refs.length) refs[base || ORIGIN] = (refs[base || ORIGIN] || []).concat(r.refs);
    coverage.words += r.expected || 0;
    const by = coverage.by[base || ORIGIN] || (coverage.by[base || ORIGIN] = [0, 0]);
    by[0] += r.expected || 0; by[1] += (r.missing || []).length;
    if (r.missing && r.missing.length) { coverage.missing += r.missing.length; coverage.pages.push({url: base, missing: r.missing.slice(0, 12), n: r.missing.length}); }
    return r.md;
  };

  // Q23: a text whose last-changed time has not moved since the last run is not read again. The helper sends
  // the last run's times (U.prev). This run records its own times in `stamps` for the next run. The texts
  // that are not read are marked `reused`, and the helper fills them in from the last run's data. A full read
  // happens when the student asks, once a day, or when Canvas gives no times. Then nothing is skipped.
  const times = (await timesP)[cid] || null;
  const full = !!U.full || !times || (U.last_course != null && String(U.last_course) !== String(cid));
  const check = {mode: full ? 'full' : 'changed', reason: full ? (U.full || (!times ? 'no change times' : 'another course')) : null};
  const prev = full ? {} : (U.prev || {});
  const stamps = {}, reusedTools = new Set();
  const same = (key, s, bases, lockedNow) => {
    if (!s) return false;
    stamps[key] = {s, b: bases};
    const p = prev[key];
    if (full || lockedNow || !p || p.s !== s) return false;
    (p.f || []).forEach(f => allFiles.add(String(f)));
    (p.m || []).forEach(([k, title]) => { if (!allMedia.has(k)) allMedia.set(k, title); });
    (p.t || []).forEach(u => reusedTools.add(u));
    return true;
  };
  // Files that are not course files: the student's submission, feedback files and Inbox attachments.
  const ownFile = (a, extra) => {
    const id = String(a.id);
    fileMeta[id] = {id, display_name: a.display_name, filename: a.filename, size: a.size, content_type: a['content-type'] || a.content_type,
      updated_at: a.updated_at, url: a.url, ...extra};
    return id;
  };

  // ---- teaching staff, groups, Inbox
  const staff = ok(staffR).map(u => {
    const roles = [...new Set((u.enrollments || []).filter(e => e.course_id === cid || !e.course_id).map(e => e.role || e.type))];
    return {id: u.id, name: u.name, sortable_name: u.sortable_name, roles: roles.length ? roles : ['Teaching staff']};
  });
  const staffIds = new Set(staff.map(s => s.id));
  const groups = [];
  const groupsList = await myGroups();
  for (const g of ok(groupsList)) {
    if (String(g.course_id) !== String(cid)) continue;
    const m = await api(`/api/v1/groups/${g.id}/users?per_page=100`, {all: true});
    groups.push({id: g.id, name: g.name, members: ok(m).map(u => u.name), members_status: st(m)});
  }
  const convs = new Map();
  for (const c of [...ok(inboxA), ...ok(inboxB)]) convs.set(c.id, c);
  const inbox = [], inbox_skipped = [];
  await pool([...convs.values()], 4, async (c) => {
    const r = await api(`/api/v1/conversations/${c.id}?auto_mark_as_read=false`);
    if (r.status !== 200 || !r.data) { inbox_skipped.push({id: c.id, subject: c.subject || '(no subject)', reason: 'HTTP ' + r.status, status: r.status}); return; }
    const who = {};
    for (const p of (r.data.participants || [])) who[p.id] = p.name || p.full_name;
    const msgs = (r.data.messages || []).map(m => ({author: who[m.author_id] || null, author_id: m.author_id, staff: staffIds.has(m.author_id),
      created_at: m.created_at, body: (m.body || '').replace(/\r\n?/g, '\n'),
      attachments: (m.attachments || []).map(a => ownFile(a, {role: 'inbox'}))}));
    if (!msgs.some(m => m.staff)) { inbox_skipped.push({id: c.id, subject: r.data.subject || '(no subject)', reason: 'no message from teaching staff'}); return; }
    inbox.push({id: c.id, subject: r.data.subject || '(no subject)', last_at: r.data.last_message_at || c.last_message_at, messages: msgs.reverse()});
  });

  // ---- assignments, rubrics, submissions
  // Rubric text is plain text in some rubrics and HTML in others. Keep its line breaks either way.
  const mdText = (s, base) => md(/<[a-z][\s\S]*>/i.test(s || '') ? s : String(s || '').replace(/\r?\n/g, '<br>'), base);
  const rubricOf = (a) => (a.rubric || []).map(c => ({id: c.id, description: c.description, long_description: mdText(c.long_description, a.html_url),
    points: c.points, use_range: !!c.criterion_use_range, ignore: !!c.ignore_for_scoring,
    ratings: (c.ratings || []).map(r => ({id: r.id, description: r.description, long_description: mdText(r.long_description, a.html_url), points: r.points}))}));
  const rubricSettings = (a) => a.rubric_settings ? {title: a.rubric_settings.title, points_possible: a.rubric_settings.points_possible,
    free_form: !!a.rubric_settings.free_form_criterion_comments, hide_score_total: !!a.rubric_settings.hide_score_total, hide_points: !!a.rubric_settings.hide_points} : null;
  const subByAsg = {};
  for (const s of ok(subs)) subByAsg[s.assignment_id] = s;
  const feedbackCandidates = [];
  const previewUrl = {};
  const submissionOf = (aid, base) => {
    const s = subByAsg[aid];
    if (!s) return null;
    const files = (s.attachments || []).map(a => {
      const id = ownFile(a, {role: 'submission', assignment_id: aid});
      if (a.preview_url) { const key = `${s.id}-${a.id}`; previewUrl[key] = ORIGIN + a.preview_url; feedbackCandidates.push({key, assignment_id: aid, file_id: id, graded_at: s.graded_at, posted_at: s.posted_at}); }
      return id;
    });
    const comments = (s.submission_comments || []).map(c => ({id: c.id, author: c.author_name, author_id: c.author_id, staff: staffIds.has(c.author_id),
      created_at: c.created_at, attempt: c.attempt || null, comment: (c.comment || '').replace(/\r\n?/g, '\n'),
      attachments: (c.attachments || []).map(a => ownFile(a, {role: 'feedback', assignment_id: aid})),
      media: c.media_comment ? {type: c.media_comment.media_type, url: c.media_comment.url || null} : null}));
    if (!s.submitted_at && s.score == null && !comments.length && !s.excused && !s.missing && !files.length) return null;
    return {id: s.id, workflow_state: s.workflow_state, attempt: s.attempt, submitted_at: s.submitted_at, graded_at: s.graded_at, posted_at: s.posted_at,
      score: s.score, grade: s.grade, late: !!s.late, missing: !!s.missing, excused: !!s.excused, seconds_late: s.seconds_late || 0,
      submission_type: s.submission_type, url: s.url || null, body_md: s.body ? md(s.body, base) : '', files, comments,
      rubric_assessment: s.rubric_assessment || null,
      history: (s.submission_history || []).filter(h => h.attempt && h.attempt !== s.attempt).map(h => ({attempt: h.attempt, submitted_at: h.submitted_at,
        files: (h.attachments || []).map(a => a.display_name)}))};
  };
  const asgObj = (a) => ({id: a.id, name: a.name, due_at: a.due_at, unlock_at: a.unlock_at, lock_at: a.lock_at, points_possible: a.points_possible,
    grading_type: a.grading_type, omit_from_final_grade: !!a.omit_from_final_grade, submission_types: a.submission_types,
    allowed_attempts: a.allowed_attempts, html_url: a.html_url, updated_at: a.updated_at, position: a.position,
    quiz_id: a.quiz_id || null, is_quiz_lti: !!a.is_quiz_lti_assignment, discussion_id: a.discussion_topic ? a.discussion_topic.id : null,
    group_category_id: a.group_category_id || null, published: a.published !== false,
    locked: !!a.locked_for_user, lock_explanation: a.lock_explanation || null,
    assignment_group_id: a.assignment_group_id || null, rubric: rubricOf(a), rubric_settings: rubricSettings(a),
    score_statistics: a.score_statistics || null,
    submission: submissionOf(a.id, a.html_url), description_md: md(a.description, a.html_url)});
  const asgById = {};
  const assignments = ok(asg).map(a => (asgById[a.id] = asgObj(a)));

  const discById = {};
  for (const d of ok(disc)) discById[d.id] = d;
  const modules = ok(mods);
  for (const m of modules) if (!m.items && m.items_url) { const r = await api(m.items_url + '?per_page=100', {all: true}); m.items = ok(r); m.items_status = st(r); }

  // A new or deleted reply moves the topic's last reply time or its reply count. A topic closed to new replies
  // still shows its replies, so the lock does not stop reuse.
  const repliesOf = async (d) => {
    const tid = d.id;
    const s = d.last_reply_at !== undefined || d.discussion_subentry_count !== undefined ? `${d.last_reply_at || ''}|${d.discussion_subentry_count ?? ''}` : null;
    if (same('disc:' + tid, s, [`${ORIGIN}/courses/${cid}/discussion_topics/${tid}`], false)) return {reused: true};
    const r = await api(`${B}/discussion_topics/${tid}/view`);
    if (r.status !== 200 || !r.data) return {status: r.status, entries: []};
    const who = {};
    for (const p of (r.data.participants || [])) who[p.id] = p.display_name;
    const entries = [];
    const walk = (list, depth) => { for (const e of (list || [])) {
      if (!e.deleted) entries.push({depth, author: who[e.user_id] || e.user_name || null, created_at: e.created_at, message_md: md(e.message, `${ORIGIN}/courses/${cid}/discussion_topics/${tid}`)});
      walk(e.replies, depth + 1); } };
    walk(r.data.view, 0);
    return {status: 200, entries};
  };

  // the student's own attempts at a classic quiz: score per attempt, each question, and whether the answer was right
  const quizAttempts = async (qid, base, pre) => {
    const r = pre || await api(`${B}/quizzes/${qid}/submissions`);
    const subsQ = r.status === 200 && r.data && Array.isArray(r.data.quiz_submissions) ? r.data.quiz_submissions : [];
    const out = {status: r.status === 200 && !(r.data && Array.isArray(r.data.quiz_submissions)) ? 'malformed' : r.status, attempts: []};
    for (const s of subsQ) {
      if (s.workflow_state !== 'complete' && s.workflow_state !== 'pending_review') continue;
      const q = await api(`/api/v1/quiz_submissions/${s.id}/questions`);
      const qs = q.status === 200 && q.data && Array.isArray(q.data.quiz_submission_questions) ? q.data.quiz_submission_questions : [];
      out.attempts.push({id: s.id, attempt: s.attempt, score: s.score, kept_score: s.kept_score, points_possible: s.quiz_points_possible, finished_at: s.finished_at,
        questions_status: q.status, questions: qs.map(x => ({name: x.question_name, type: x.question_type, text_md: md(x.question_text, base), points: x.points_possible,
          answers: (x.answers || []).map(a => (a.text || a.html || '').replace(/<[^>]+>/g, '').trim()).filter(Boolean), correct: typeof x.correct === 'boolean' ? x.correct : (x.correct === 'partial' ? 'partial' : null)}))});
    }
    return out;
  };

  // every module item body, in parallel
  const items = modules.flatMap(m => (m.items || []).map(it => ({m, it})));
  // A student's attempt may leave the quiz's last-changed time as it was, so the attempt list is read every run (owner, 2026-10-19).
  const attemptsSeen = (r) => r.status === 200 && r.data && Array.isArray(r.data.quiz_submissions)
    ? r.data.quiz_submissions.filter(s => s.workflow_state === 'complete' || s.workflow_state === 'pending_review')
        .map(s => [s.id, s.attempt, s.workflow_state, s.finished_at, s.score, s.kept_score].join(':')).join(',') : null;
  await pool(items, 6, async ({it}) => {
    const out = {};
    const lockedNow = !!(it.content_details && it.content_details.locked_for_user);
    if (it.type === 'Page' && it.page_url && same('page:' + it.page_url, times && times[it.id], [page(it.page_url)], lockedNow)) {
      out.reused = true;
    } else if (it.type === 'Page' && it.page_url) {
      const r = await api(`${B}/pages/${encodeURIComponent(it.page_url)}`);
      if (r.status === 200) Object.assign(out, {title: r.data.title, updated_at: r.data.updated_at, body_md: md(r.data.body, page(it.page_url)),
        locked: !!r.data.locked_for_user, lock_explanation: r.data.lock_explanation || null});
      else Object.assign(out, {status: r.status, locked: true, lock_explanation: (r.data && (r.data.lock_explanation || r.data.message)) || null});
    } else if (it.type === 'Assignment') {
      if (!asgById[it.content_id]) {
        const r = await api(`${B}/assignments/${it.content_id}`);
        if (r.status === 200) assignments.push(asgById[r.data.id] = asgObj(r.data)); else out.status = r.status;
      }
      out.assignment_id = it.content_id;
    } else if (it.type === 'Quiz') {
      const subsR = await api(`${B}/quizzes/${it.content_id}/submissions`);
      const seen = attemptsSeen(subsR), t = times && times[it.id];
      if (same('quiz:' + it.content_id, t && seen !== null ? t + '|' + seen : null, [it.html_url], lockedNow)) out.reused = true;
      else {
        const r = await api(`${B}/quizzes/${it.content_id}`);
        if (r.status === 200) { const q = r.data; Object.assign(out, {updated_at: q.updated_at || null, quiz: {question_count: q.question_count, points_possible: q.points_possible, due_at: q.due_at, unlock_at: q.unlock_at, lock_at: q.lock_at, allowed_attempts: q.allowed_attempts, time_limit: q.time_limit, assignment_id: q.assignment_id, quiz_type: q.quiz_type, show_correct_answers: q.show_correct_answers !== false}, body_md: md(q.description, it.html_url), locked: !!q.locked_for_user, lock_explanation: q.lock_explanation || null});
          out.attempts = await quizAttempts(it.content_id, it.html_url, subsR); }
        else out.status = r.status;
      }
    } else if (it.type === 'Discussion') {
      const r = discById[it.content_id] ? {status: 200, data: discById[it.content_id]} : await api(`${B}/discussion_topics/${it.content_id}`);
      if (r.status === 200) { const d = r.data; Object.assign(out, {updated_at: d.updated_at || d.last_reply_at || null, posted_at: d.posted_at, author: d.author && d.author.display_name, body_md: md(d.message, it.html_url), assignment_id: d.assignment_id || null, locked: !!d.locked_for_user, lock_explanation: d.lock_explanation || null});
        (d.attachments || []).forEach(x => allFiles.add(String(x.id))); out.attachments = (d.attachments || []).map(x => String(x.id));
        out.replies = await repliesOf(d); }
      else out.status = r.status;
    } else if (it.type === 'File') {
      allFiles.add(String(it.content_id)); out.file_id = String(it.content_id);
    }
    it.x = out;
  });

  const announcements = ok(ann).map(a => {
    (a.attachments || []).forEach(x => allFiles.add(String(x.id)));
    return {id: a.id, title: a.title, posted_at: a.posted_at || a.delayed_post_at || a.created_at, author: a.author && a.author.display_name,
      html_url: a.html_url, message_md: md(a.message, a.html_url), attachments: (a.attachments || []).map(x => String(x.id))};
  });
  const cs = (crs.status === 200 && crs.data) || {};
  // A failed course read reads no syllabus. Then the helper keeps the last syllabus with its links (Q24).
  const syllabus_md = crs.status === 200 ? md(cs.syllabus_body, `${ORIGIN}/courses/${cid}/assignments/syllabus`) : '';

  // content that no module links to: pages (the home page too), discussions and course files
  const modSlugs = new Set(items.filter(x => x.it.page_url).map(x => x.it.page_url));
  const modDisc = new Set(items.filter(x => x.it.type === 'Discussion').map(x => x.it.content_id));
  // Both lists keep Canvas's order, so a run that skips some texts gives the same order as a full read.
  const pageList = ok(pagesAll).filter(p => !modSlugs.has(p.url) && p.published !== false);
  if (front.status === 200 && front.data && front.data.url && !modSlugs.has(front.data.url) && !pageList.some(p => p.url === front.data.url)) pageList.unshift(front.data);
  const extra_pages = (await pool(pageList, 6, async (p) => {
    if (p.body === undefined && same('page:' + p.url, p.updated_at, [page(p.url)], !!p.locked_for_user)) return {page_url: p.url, reused: true};
    const r = p.body !== undefined ? {status: 200, data: p} : await api(`${B}/pages/${encodeURIComponent(p.url)}`);
    return r.status === 200
      ? {page_url: p.url, title: r.data.title, updated_at: r.data.updated_at, front_page: !!r.data.front_page, body_md: md(r.data.body, page(p.url)),
         locked: !!r.data.locked_for_user, lock_explanation: r.data.lock_explanation || null}
      : {page_url: p.url, title: p.title, updated_at: p.updated_at, status: r.status, locked: true};
  })).filter(x => x && !x.error);
  const extra_discussions = (await pool(ok(disc).filter(d => !modDisc.has(d.id)), 4, async (d) => {
    (d.attachments || []).forEach(x => allFiles.add(String(x.id)));
    return {id: d.id, title: d.title, html_url: d.html_url, posted_at: d.posted_at, author: d.author && d.author.display_name, assignment_id: d.assignment_id || null,
      updated_at: d.updated_at || d.last_reply_at || null, body_md: md(d.message, d.html_url), locked: !!d.locked_for_user,
      lock_explanation: d.lock_explanation || null, attachments: (d.attachments || []).map(x => String(x.id)), replies: await repliesOf(d)};
  })).filter(x => x && !x.error);
  const extra_files = [];
  for (const f of ok(filesAll)) {
    const id = String(f.id);
    if (!allFiles.has(id)) { allFiles.add(id); extra_files.push(id); }
  }
  // Canvas tool links (LTI 1.3) carry only a lookup id. The link's own Canvas page holds the launch form, and its action names the tool's host.
  // This reads the Canvas page only. Nothing is sent to the tool (owner, 2026-10-18).
  const toolUrls = new Set();
  for (const rs of Object.values(refs)) for (const r of rs) if (r.kind === 'lti' && /lookup_uuid=/.test(r.id)) toolUrls.add(r.id);
  for (const m of modules) for (const it of (m.items || [])) if (it.type === 'ExternalTool' && it.external_url && /lookup_uuid=/.test(it.external_url)) toolUrls.add(it.external_url);
  reusedTools.forEach(u => toolUrls.add(u));
  // A tool link or a video whose last read gave a complete answer is not read again, unless this is a full read.
  const toolsDone = new Set(full ? [] : (U.tools_done || [])), mediaDone = new Set(full ? [] : (U.media_done || []));
  const tools = {};
  await pool([...toolUrls], 4, async (u) => {
    if (toolsDone.has(u)) { tools[u] = {reused: true}; return; }
    try {
      const r = await slot(() => fetch(u, {credentials: 'include'}));
      const html = r.ok ? await r.text() : '';
      const m = html.match(/<form[^>]*\saction="([^"]+)"/i);
      tools[u] = m ? {status: r.status, host: new URL(m[1].replace(/&amp;/g, '&')).hostname} : {status: r.status, host: null};
    } catch (e) { tools[u] = {status: 0, host: null}; }
  });

  // subtitle tracks of Canvas-hosted media: one read per video, text included
  const media = {};
  await pool([...allMedia.entries()], 6, async ([key, title]) => {
    if (mediaDone.has(key)) { media[key] = {reused: true, title}; return; }
    const [kind, id] = key.split(':');
    const path = kind === 'att' ? `/api/v1/media_attachments/${id}/media_tracks` : `/api/v1/media_objects/${id}/media_tracks`;
    const r = await api(path + '?include[]=content');
    const tracks = r.status === 200 && Array.isArray(r.data)
      ? r.data.map(x => ({id: x.id, kind: x.kind, locale: x.locale, content: x.content || ''})) : [];
    media[key] = {kind: kind === 'att' ? 'attachment' : 'object', id, title, status: r.status, tracks};
  });

  const assignment_groups = ok(groupsR).map(g => ({id: g.id, name: g.name, position: g.position, group_weight: g.group_weight, rules: g.rules || {}}));

  // metadata for linked course files, every run: a file replaced at the same link shows only here.
  // GraphQL gives 20 files in one read. A file it does not return with a download link (refused or
  // locked for the student) goes through the REST read, which says why.
  const batches = [], ask = [...allFiles].filter(fid => !fileMeta[fid] && /^\d+$/.test(fid));
  for (let i = 0; i < ask.length; i += 20) batches.push(ask.slice(i, i + 20));
  await pool(batches, 4, async (ids) => {
    const r = await graphql('{ ' + ids.map((fid, k) => `f${k}: legacyNode(type: File, _id: "${fid}") { ... on File { displayName contentType sizeBytes updatedAt url } }`).join(' ') + ' }', {});
    if (r.status !== 200 || !r.data) return;
    ids.forEach((fid, k) => {
      const f = r.data['f' + k];
      if (f && f.url && f.displayName && typeof f.sizeBytes === 'number' && f.updatedAt)
        fileMeta[fid] = {id: fid, display_name: f.displayName, size: f.sizeBytes, content_type: f.contentType, updated_at: restTime(f.updatedAt), url: f.url, locked: false};
    });
  });
  await pool([...allFiles].filter(fid => !fileMeta[fid]), 6, async (fid) => {
    let r = await api(`${B}/files/${fid}`);
    if (r.status !== 200) r = await api(`/api/v1/files/${fid}`);
    // A locked file comes with no download link. The helper links it to Canvas with the reason and the unlock time.
    if (r.status === 200) { const f = r.data; fileMeta[fid] = {id: String(f.id), display_name: f.display_name, filename: f.filename, size: f.size, content_type: f['content-type'], updated_at: f.updated_at, url: f.url, locked: !!f.locked_for_user,
      ...(f.locked_for_user ? {lock_explanation: f.lock_explanation || null, unlock_at: (f.lock_info && f.lock_info.unlock_at) || f.unlock_at || null} : {})}; }
    else fileMeta[fid] = {id: fid, status: r.status};
  });

  const std = scheme.data && scheme.data.course && scheme.data.course.gradingStandard;
  const bundle = {
    easel: CFG.version, format: 4, unit: U.unit, origin: ORIGIN, scraped_at: new Date().toISOString(),
    course: {id: cid, name: course.name, course_code: course.course_code, term: cs.term ? cs.term.name : null, start_at: cs.start_at, end_at: cs.end_at,
             time_zone: cs.time_zone || null, teachers: (cs.teachers || []).map(t => t.display_name), syllabus_public: cs.public_syllabus,
             hide_final_grades: !!cs.hide_final_grades, apply_group_weights: !!cs.apply_assignment_group_weights,
             grading_scheme: std && Array.isArray(std.data) ? {title: std.title, data: std.data.map(d => [d.letterGrade, d.baseValue])} : null,
             tabs: ok(tabs).filter(t => t.hidden !== true).map(t => ({label: t.label, type: t.type, html_url: t.full_url || (t.html_url ? ORIGIN + t.html_url : null)}))},
    staff, groups, inbox, inbox_skipped, media, refs, tools, student_locale: CFG.locale || null,
    events: ok(eventsR).map(e => ({id: e.id, title: e.title, start_at: e.start_at, end_at: e.end_at, all_day: !!e.all_day, location: e.location_name || null,
      description_md: md(e.description, e.html_url), html_url: e.html_url})),
    modules: modules.map(m => ({id: m.id, name: m.name, position: m.position, unlock_at: m.unlock_at, state: m.state, items_count: m.items_count, items_status: m.items_status || 200,
      items: (m.items || []).map(it => ({id: it.id, type: it.type, title: it.title, indent: it.indent, content_id: it.content_id, page_url: it.page_url,
        html_url: it.html_url, external_url: it.external_url, published: it.published, ...it.x}))})),
    assignments, announcements, syllabus_md,
    assignment_groups, group_weights: !!cs.apply_assignment_group_weights, extra_pages, extra_discussions, extra_files,
    files: Object.fromEntries(Object.entries(fileMeta).map(([k, v]) => { const {url, ...rest} = v; return [k, rest]; })),
    feedback_candidates: feedbackCandidates,
    api_status: {modules: st(mods), assignments: st(asg), announcements: st(ann), course: crs.status === 200 && !crs.data ? 'malformed' : crs.status,
                 assignment_groups: st(groupsR), submissions: st(subs), pages: st(pagesAll), front_page: front.status, files: st(filesAll), discussions: st(disc), staff: st(staffR),
                 inbox: st(inboxA) === 200 ? st(inboxB) : st(inboxA), grading_scheme: scheme.status, events: st(eventsR), groups: st(groupsList)},
    fetch_ms: Math.round(performance.now() - t0),
    coverage, stamps, check,
  };
  const r = await post(`/bundle?unit=${U.unit}&run=${CFG.run}`, JSON.stringify(bundle), 'application/json');
  const plan = await r.json();
  if (plan.error) { await log(U.unit + ': helper refused the data: ' + plan.error); return U.unit + ': ' + plan.error; }

  // download only what the helper asked for, straight to the helper (no Downloads folder)
  let got = 0; const failed = [];
  await pool(plan.need || [], 3, async (fid) => {
    const meta = fileMeta[fid];
    // Without a download link, a fetch would bring back Canvas's own page (Q24).
    if (!meta || !meta.url) { failed.push(fid); await post(`/file_failed?unit=${U.unit}&id=${fid}&status=no%20link&run=${CFG.run}`, '').catch(() => {}); return; }
    try {
      // Canvas download links carry a verifier, and the file host refuses cookies from another site. Try without cookies
      // first. A host that refused that once in this run gets cookies first, and without cookies only if that fails.
      const host = new URL(meta.url, ORIGIN).host;
      let fr = null, blob = null;
      for (let i = 0; i < 3 && !blob; i++) {
        if (i) await sleep(1000 * (i + 1));
        for (const mode of omitRefused.has(host) ? ['include', 'omit'] : ['omit', 'include']) {
          fr = await fetch(meta.url, {credentials: mode}).catch(() => null);
          if (fr && fr.ok) break;
          if (mode === 'omit') omitRefused.add(host);
        }
        if (fr && !fr.ok) break;                                  // the host answered, and it said no
        if (fr) blob = await fr.blob().catch(() => null);         // null: the network failed, so easel tries again
      }
      if (!blob) { failed.push(fid); await post(`/file_failed?unit=${U.unit}&id=${fid}&status=${fr && !fr.ok ? fr.status : 0}&run=${CFG.run}`, ''); return; }
      const pr = await post(`/file?unit=${U.unit}&id=${fid}&run=${CFG.run}`, blob, 'application/octet-stream');
      if (pr.ok) got++; else failed.push(fid);
    } catch (e) { failed.push(fid); await post(`/file_failed?unit=${U.unit}&id=${fid}&status=0&run=${CFG.run}`, String(e)).catch(() => {}); }
  });
  for (const key of (plan.feedback || [])) if (previewUrl[key]) viewerDocs.push({key, unit: U.unit, url: previewUrl[key]});
  await post(`/done?unit=${U.unit}&run=${CFG.run}`, JSON.stringify({got, failed: failed.length}), 'application/json');
  return `${U.unit}: ${items.length} items, ${got}/${(plan.need || []).length} files`;
}

window.__EASEL_RUN = (async () => {
  const me = await api('/api/v1/users/self');
  if (me.status === 200 && me.data) CFG.locale = me.data.locale || me.data.effective_locale || null;
  if (me.status !== 200) {
    await post('/login?run=' + CFG.run, String(me.status)).catch(() => {});
    return 'not signed in to Canvas';
  }
  const t0 = performance.now();
  // Find every course first, so one GraphQL read can ask for the change times of all of them.
  const found = await Promise.all(CFG.units.map(U => findCourse(U.unit, U.course_id).catch(e => ({error: e}))));
  const timesP = changeTimes(found.filter(c => c && !c.error).map(c => c.id)).catch(() => ({}));
  const out = await Promise.all(CFG.units.map(async (U, i) => {
    try { return await scrapeUnit(U, found[i], timesP, t0); }
    catch (e) { await post(`/error?unit=${U.unit}&run=${CFG.run}`, String(e && e.stack || e)).catch(() => {}); return U.unit + ': error ' + e; }
  }));
  await post('/all_done?run=' + CFG.run, JSON.stringify({lines: out, viewer: viewerDocs.map(d => ({key: d.key, unit: d.unit}))}), 'application/json').catch(() => {});
  // Annotated feedback lives in Canvas's document viewer, on another host. Go there with the list in the address fragment.
  if (viewerDocs.length) setTimeout(() => { location.href = viewerDocs[0].url + '#easel=' + encodeURIComponent(JSON.stringify({run: CFG.run, docs: viewerDocs.map(d => ({key: d.key, url: d.url}))})); }, 300);
  return out.join('\n');
})();
return 'easel started: ' + CFG.units.map(u => u.unit).join(', ');
})();

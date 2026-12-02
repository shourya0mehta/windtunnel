/* Wind Tunnel studio. One file, no build step, no libraries: it runs from `wt studio` (live mode, with a local
   API) and inside saved reports (static mode, read-only, data embedded). */
(() => {
'use strict';

// ------------------------------------------------------------------ helpers
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
function h(tag, attrs = {}, kids = []) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (k === 'html') el.innerHTML = v;
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (k === 'style' && typeof v === 'object') { for (const [sk, sv] of Object.entries(v)) sk.startsWith('--') ? el.style.setProperty(sk, sv) : (el.style[sk] = sv); }
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of [].concat(kids)) if (c !== null && c !== undefined && c !== false) el.append(c.nodeType ? c : document.createTextNode(String(c)));
  return el;
}
const clone = (x) => JSON.parse(JSON.stringify(x));
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const fmtUSD = (v, sign = true) => v === null || v === undefined || isNaN(v) ? 'n/a' :
  (v < 0 ? '−' : (sign && v > 0 ? '+' : '')) + '$' + Math.abs(v).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const sgn = (v, d = 3) => v === null || v === undefined || isNaN(v) ? 'n/a' : (v < 0 ? '−' : v > 0 ? '+' : '') + Math.abs(v).toFixed(d);
const pct = (v, d = 1) => v === null || v === undefined || isNaN(v) ? 'n/a' : (v * 100).toFixed(d) + '%';
const human = (s) => String(s).replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
const WIRE = {markets: 'var(--c-markets)', evidence: 'var(--c-evidence)', belief: 'var(--c-belief)', orders: 'var(--c-orders)'};
const FAMILY_ONE = {source: 'Source', transform: 'Transform', model: 'Model', reasoner: 'Reasoner', calibrate: 'Calibrator', combine: 'Combiner', gate: 'Gate', decide: 'Entry', exit: 'Exit', size: 'Sizing', risk: 'Risk'};
const WIRE_WORD = {markets: 'markets (prices as of each decision)', evidence: 'evidence (public by then)', belief: 'belief (a probability)', orders: 'orders'};

const ICON = {
  source: '<circle cx="12" cy="12" r="2.2"/><path d="M8.2 15.8a5.4 5.4 0 0 1 0-7.6M15.8 8.2a5.4 5.4 0 0 1 0 7.6M5.4 18.6a9.4 9.4 0 0 1 0-13.2M18.6 5.4a9.4 9.4 0 0 1 0 13.2"/>',
  transform: '<path d="M4 7h9M17 7h3M4 12h3M11 12h9M4 17h11M19 17h1"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="17" r="2"/>',
  model: '<path d="M4 19V5M4 19h16"/><path d="M7 15l4-5 3 3 5-7"/>',
  reasoner: '<path d="M5 5.5h14v10H10l-4.5 3.5V15.5H5z"/><path d="M9 10.5h.01M12 10.5h.01M15 10.5h.01"/>',
  calibrate: '<path d="M4.5 16.5a7.5 7.5 0 1 1 15 0"/><path d="M12 16.5l3.6-4.6"/><path d="M12 9v1.4M7.4 11l1 1M16.6 11"/>',
  combine: '<path d="M6 4v4.5c0 3.2 6 3.2 6 6.5v5M18 4v4.5c0 3.2-6 3.2-6 6.5"/>',
  gate: '<path d="M4 5h16l-6 7.2V18l-4 2v-7.8z"/>',
  decide: '<path d="M4 12h12M12 7l5 5-5 5"/><path d="M20 5v14"/>',
  exit: '<path d="M14 7l5 5-5 5M19 12H9"/><path d="M11 4H5v16h6"/>',
  size: '<path d="M12 4v16M5 8h14M7 8l-3 6.5h6zM17 8l-3 6.5h6z"/><path d="M8 20h8"/>',
  risk: '<path d="M12 3.5l7 3v5.3c0 4.2-2.9 7.3-7 8.7-4.1-1.4-7-4.5-7-8.7V6.5z"/><path d="M9 12l2 2 4-4"/>',
};
const icon = (fam, cls = '') => h('div', {class: `ic f-${fam} ${cls}`, html: `<svg viewBox="0 0 24 24">${ICON[fam] || ICON.model}</svg>`});
const svgIcon = (d) => `<svg viewBox="0 0 24 24">${d}</svg>`;
const I = {
  play: '<path d="M7 5l12 7-12 7z"/>', down: '<path d="M12 4v12M7 11l5 5 5-5M5 20h14"/>', undo: '<path d="M9 7L4 12l5 5"/><path d="M4 12h10a6 6 0 0 1 0 12"/>',
  redo: '<path d="M15 7l5 5-5 5"/><path d="M20 12H10a6 6 0 0 0 0 12"/>', plus: '<path d="M12 5v14M5 12h14"/>', minus: '<path d="M5 12h14"/>',
  fit: '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>', search: '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.3-4.3"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>', check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>', trash: '<path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13"/>',
  doc: '<path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4"/>',
};

// ------------------------------------------------------------------ state
const BOOT = window.__WT__ || {mode: 'live'};
const S = {
  mode: BOOT.mode || 'live', cat: [], K: {}, doc: null, g: null, sel: null, view: {x: 40, y: 40, k: 1},
  run: null, undo: [], redo: [], dirty: false, saving: false, status: null, job: null, tab: 'overview',
  recipes: [], graphs: [], categories: {}, clockKinds: {}, hint: null, showResults: false,
};
const live = () => S.mode === 'live';

// ------------------------------------------------------------------ api
async function api(path, body) {
  const opt = body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({error: `HTTP ${r.status}`}));
  if (!r.ok || j.error) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}
function toast(msg, ms = 2600) {
  const t = $('#toast'); t.textContent = msg; t.classList.add('show');
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove('show'), ms);
}

// ------------------------------------------------------------------ graph model
const spec = (kind) => S.K[kind] || {kind, label: kind, family: 'model', inputs: {}, outputs: {out: 'belief'}, params: {}, summary: 'Unknown block', notes: ''};
const portWire = (w) => [String(w).replace('?', ''), String(w).endsWith('?')];
const parseRef = (ref) => { const [n, p] = String(ref).split('.'); return [n, p || 'out']; };
const refOf = (n, p) => (p === 'out' ? n : `${n}.${p}`);
function edges(g = S.g) {
  const out = [];
  for (const [id, n] of Object.entries(g.nodes || {})) {
    const sp = spec(n.block);
    for (const [port, ref] of Object.entries(n.in || {})) {
      const [src, sport] = parseRef(ref);
      const w = portWire(sp.inputs[port] || 'belief')[0];
      out.push({from: src, fromPort: sport, to: id, toPort: port, wire: w, key: `${src}.${sport}>${id}.${port}`});
    }
  }
  return out;
}
const outWire = (nid, port = 'out') => { const n = S.g.nodes[nid]; return n ? portWire(spec(n.block).outputs[port] || 'belief')[0] : null; };
const beliefNodes = () => Object.entries(S.g.nodes).filter(([, n]) => portWire(spec(n.block).outputs.out || '')[0] === 'belief').map(([id]) => id);
function reaches(from, to) {
  // true if `to` is downstream of `from`
  const kids = {};
  for (const e of edges()) (kids[e.from] = kids[e.from] || []).push(e.to);
  const seen = new Set(); const stack = [from];
  while (stack.length) { const x = stack.pop(); if (x === to) return true; if (seen.has(x)) continue; seen.add(x); stack.push(...(kids[x] || [])); }
  return false;
}
function newId(kind) {
  const base = {'market.feed': 'markets', 'model.market': 'market', 'calibrate.market': 'bar', 'decide.take': 'buy',
    'decide.make': 'rest', 'exit.rules': 'exit', 'risk.caps': 'caps', 'reason.analyst': 'analyst', 'combine.logit_blend': 'blend',
    'transform.market_features': 'features', 'model.logistic': 'learned', 'calibrate.table': 'history', 'data.csv': 'mydata',
    'model.normal_brackets': 'forecast', 'size.fixed': 'size', 'size.kelly': 'size'}[kind] || kind.split('.')[1].split('_')[0];
  let id = base, i = 2;
  while (S.g.nodes[id]) id = `${base}${i++}`;
  return id;
}
function autoLayout(g) {
  // layered left to right by longest path from a source. A long strategy wraps like a line of text:
  // what it believes on the first line, how it trades on the second, so it stays readable without zooming out
  g.layout = g.layout || {};
  const ids = Object.keys(g.nodes);
  if (ids.every((id) => g.layout[id])) return;
  const deps = Object.fromEntries(ids.map((id) => [id, Object.values(g.nodes[id].in || {}).map((r) => parseRef(r)[0]).filter((x) => g.nodes[x])]));
  const depth = {};
  const d = (id, seen = new Set()) => { if (depth[id] !== undefined) return depth[id]; if (seen.has(id)) return 0; seen.add(id); depth[id] = deps[id].length ? 1 + Math.max(...deps[id].map((x) => d(x, seen))) : 0; return depth[id]; };
  ids.forEach((id) => d(id));
  // exits act on what the entries bought, so they sit after the last entry, sizing or risk block
  const fam = (id) => S.K[g.nodes[id].block]?.family;
  const exits = ids.filter((id) => fam(id) === 'exit'), rest = ids.filter((id) => TRADE_FAMILIES.has(fam(id)) && fam(id) !== 'exit');
  if (exits.length && rest.length) { const last = Math.max(...rest.map((id) => depth[id])); exits.forEach((id) => { depth[id] = Math.max(depth[id], last + 1); }); }
  const trades = (id) => TRADE_FAMILIES.has(fam(id));
  // blocks stack by their own height (header, one row per jack, footer), not on a fixed grid
  const tall = (id) => { const c = S.K[g.nodes[id].block] || {}; return 104 + 26 * Math.max(1, Object.keys(c.inputs || {}).length, Object.keys(c.outputs || {}).length); };
  const place = (list, colOf, y0) => {
    const cols = {};
    list.forEach((id) => (cols[colOf(id)] = cols[colOf(id)] || []).push(id));
    let bottom = y0;
    for (const [c, l] of Object.entries(cols)) {
      let y = y0;
      l.forEach((id) => { if (!g.layout[id]) g.layout[id] = [40 + c * PITCH_X, y]; y += tall(id) + ROW_GAP; });
      bottom = Math.max(bottom, y - ROW_GAP);
    }
    return bottom;
  };
  const levels = 1 + Math.max(...ids.map((id) => depth[id]));
  if (levels <= LINE_COLS) { place(ids, (id) => depth[id], 40); return; }
  // where to wrap: between believing and trading when both halves fit on a line, else into even lines
  const trade = ids.filter(trades), t0 = trade.length ? Math.min(...trade.map((id) => depth[id])) : 0;
  const clean = trade.length && t0 > 0 && ids.every((id) => trades(id) || depth[id] < t0);
  let starts;
  if (clean && t0 <= LINE_COLS && levels - t0 <= LINE_COLS) starts = [0, t0];
  else { const n = Math.ceil(levels / LINE_COLS), per = Math.ceil(levels / n); starts = Array.from({length: n}, (_, i) => i * per); }
  let y = 40;
  starts.forEach((s0, i) => {
    const s1 = starts[i + 1] ?? Infinity;
    const line = ids.filter((id) => depth[id] >= s0 && depth[id] < s1);
    if (line.length) y = place(line, (id) => depth[id] - s0, y) + BAND_GAP;
  });
}

// ------------------------------------------------------------------ edits: undo, save, validate
function snapshot() { return JSON.stringify(S.g); }
function edit(fn, opts = {}) {
  if (!live()) return;
  const before = snapshot();
  fn(S.g);
  if (snapshot() === before) return;
  S.undo.push(before); if (S.undo.length > 120) S.undo.shift();
  S.redo = [];
  S.dirty = true;
  renderAll(opts);
  scheduleSave();
}
function undo() { if (!S.undo.length) return; S.redo.push(snapshot()); S.g = JSON.parse(S.undo.pop()); S.dirty = true; renderAll(); scheduleSave(); }
function redo() { if (!S.redo.length) return; S.undo.push(snapshot()); S.g = JSON.parse(S.redo.pop()); S.dirty = true; renderAll(); scheduleSave(); }
const scheduleSave = debounce(save, 700);
async function save() {
  if (!live() || !S.doc || !S.dirty) return;
  S.saving = true; renderSaveState();
  try {
    const r = await api('/api/save', {path: S.doc.path, graph: S.g});
    Object.assign(S.doc, {errors: r.errors, warnings: r.warnings, hash: r.hash, clock: r.clock, markets_text: r.markets_text, mtime: r.mtime});
    S.dirty = false;
  } catch (e) { toast('Could not save: ' + e.message, 5000); }
  S.saving = false;
  renderSaveState(); renderNodes(); renderChips(); if (!S.sel) renderInspector();
  refreshStatus();
}
function renderSaveState() {
  const el = $('#saveState'); if (!el) return;
  if (!live()) { el.textContent = S.run ? 'Report' : ''; return; }
  const n = (S.doc?.errors || []).length;
  el.textContent = S.saving ? 'Saving…' : S.dirty ? 'Unsaved changes' : n ? `Saved · ${n} problem${n > 1 ? 's' : ''}` : 'Saved';
  el.style.color = n && !S.dirty ? 'var(--fail)' : '';
}
function errorsFor(id) {
  return (S.doc?.errors || []).filter((e) => new RegExp(`^node ${id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}[ .:(]`).test(e));
}

// ------------------------------------------------------------------ canvas: drawing
const NODE_W = 208, PITCH_X = 256, ROW_GAP = 30, BAND_GAP = 70, LINE_COLS = 4;
const TRADE_FAMILIES = new Set(['gate', 'decide', 'exit', 'size', 'risk']);
function applyView() {
  const {x, y, k} = S.view;
  $('#world').style.transform = `translate(${x}px, ${y}px) scale(${k})`;
  const c = $('#canvas');
  c.style.backgroundSize = `${24 * k}px ${24 * k}px`;
  c.style.backgroundPosition = `${x}px ${y}px`;
}
function footerFor(id, n, sp) {
  const st = S.run?.meta?.node_stats?.[id] || {};
  const card = S.run?.card;
  const probe = card?.probes?.[id];
  if (probe) {
    if (card.baseline === id) return `<span class="stat">The bar</span> · log score ${probe.logloss ?? 'n/a'}`;
    const v = probe.vs_baseline;
    if (v?.logloss) {
      const cls = v.verdict?.startsWith('better') ? 'good' : v.verdict?.startsWith('worse') ? 'bad' : 'stat';
      return `<span class="${cls}">${sgn(v.logloss.diff)} vs the bar</span> · ${esc(v.verdict === 'no clear difference' ? 'no clear difference' : v.verdict.replace(' than the bar', ''))}`;
    }
  }
  if (S.run) {
    if (sp.kind === 'market.feed' && st.events) return `<span class="stat">${st.events.toLocaleString()} events</span> · ${(st.decision_times || 0).toLocaleString()} decision times`;
    if (st.orders !== undefined) return `<span class="stat">${st.orders.toLocaleString()} orders</span>`;
    if (st.kept !== undefined) return `<span class="stat">kept ${st.kept.toLocaleString()}</span>${st.dropped ? ` · dropped ${st.dropped.toLocaleString()}` : ''}`;
    if (st.passed !== undefined) {
      const seen = Object.entries(st).reduce((a, [k, v]) => a + (k === 'passed' || k.startsWith('failed') ? Number(v) || 0 : 0), 0);
      return `<span class="stat">passed ${st.passed.toLocaleString()}</span>${seen > st.passed ? ` of ${seen.toLocaleString()}` : ''}`;
    }
    if (st.sells !== undefined) return `<span class="stat">${st.sells.toLocaleString()} sells</span>`;
    if (st.sized !== undefined) return `<span class="stat">${st.sized.toLocaleString()} sized</span>`;
    if (st.answered !== undefined || st.pending !== undefined) return `<span class="stat">${st.answered || 0} answered</span>${st.pending ? ` · ${st.pending} waiting` : ''}`;
    if (st.rows !== undefined) return `<span class="stat">${st.rows.toLocaleString()} rows</span>`;
  }
  if (sp.kind === 'market.feed') return esc(S.doc?.markets_text || 'Choose markets');
  const p = n.params || {};
  const keys = Object.keys(p).slice(0, 2);
  if (keys.length) return keys.map((k) => `${esc(human(k))} <span class="stat">${esc(fmtParam(p[k]))}</span>`).join(' · ');
  // the first clause of the summary: short enough to read at a glance, the full text is in the inspector
  const cut = sp.summary.search(/[:.;]/);
  return `<span class="gist">${esc(cut >= 12 ? sp.summary.slice(0, cut).trim() : sp.summary)}</span>`;
}
const fmtParam = (v) => Array.isArray(v) ? v.join(', ') || 'none' : typeof v === 'boolean' ? (v ? 'on' : 'off') : String(v);

function renderStack() {
  // narrow screens: the strategy as a list of blocks in the order they run, each saying what feeds it
  let st = $('#stack');
  if (!st) { st = h('div', {id: 'stack', class: 'stack-view'}); $('#canvas').append(st); }
  st.innerHTML = '';
  const order = topo();
  for (const id of order) {
    const n = S.g.nodes[id], sp = spec(n.block);
    const feeds = Object.entries(n.in || {}).map(([p, r]) => { const w = portWire(sp.inputs[p] || 'belief')[0]; return h('span', {class: 'feed', style: {'--w': WIRE[w]}, text: parseRef(r)[0]}); });
    const ow = portWire(sp.outputs.out || 'belief')[0];
    st.append(h('div', {class: 'snode' + (S.sel?.type === 'node' && S.sel.id === id ? ' sel' : ''), onclick: () => select({type: 'node', id})}, [
      h('header', {}, [icon(sp.family), h('div', {}, [h('div', {class: 't', text: id}), h('div', {class: 'k', text: sp.label})]), h('span', {class: 'out', style: {'--w': WIRE[ow]}, text: ow})]),
      feeds.length ? h('div', {class: 'feeds'}, ['from ', ...feeds]) : null,
      h('footer', {html: footerFor(id, n, sp)}),
    ]));
  }
}
function topo() {
  const ids = Object.keys(S.g.nodes), seen = new Set(), out = [];
  const visit = (id) => { if (seen.has(id)) return; seen.add(id); for (const r of Object.values(S.g.nodes[id].in || {})) { const d = parseRef(r)[0]; if (S.g.nodes[d]) visit(d); } out.push(id); };
  ids.forEach(visit);
  return out;
}
const narrow = () => window.matchMedia('(max-width: 600px)').matches;
function renderNodes() {
  const world = $('#world');
  if (S.g && narrow()) { renderStack(); } else { $('#stack')?.remove(); }
  $$('.node', world).forEach((el) => el.remove());
  const g = S.g;
  if (!g) return;
  const used = new Set(edges().flatMap((e) => [`${e.from}.${e.fromPort}`, `${e.to}.${e.toPort}`]));
  for (const [id, n] of Object.entries(g.nodes)) {
    const sp = spec(n.block);
    const [x, y] = g.layout?.[id] || [40, 40];
    const errs = errorsFor(id);
    const ins = Object.entries(sp.inputs).map(([p, w]) => {
      const [wire, opt] = portWire(w);
      return h('div', {class: 'port in'}, [h('span', {class: 'jack' + (used.has(`${id}.${p}`) ? ' on' : ''), 'data-node': id, 'data-port': p, 'data-dir': 'in', 'data-wire': wire, style: {'--w': WIRE[wire]}, title: `${p}: ${WIRE_WORD[wire]}${opt ? ' (optional)' : ''}`}), p, opt ? h('i', {text: 'optional'}) : null]);
    });
    const outs = Object.entries(sp.outputs).map(([p, w]) => {
      const [wire] = portWire(w);
      return h('div', {class: 'port out'}, [p === 'out' ? wire : p, h('span', {class: 'jack' + (used.has(`${id}.${p}`) ? ' on' : ''), 'data-node': id, 'data-port': p, 'data-dir': 'out', 'data-wire': wire, style: {'--w': WIRE[wire]}, title: `${WIRE_WORD[wire]}`})]);
    });
    const el = h('div', {class: 'node' + (S.sel?.type === 'node' && S.sel.id === id ? ' sel' : '') + (errs.length ? ' err' : ''), 'data-id': id, style: {left: x + 'px', top: y + 'px'}, title: errs.join('\n')}, [
      h('header', {}, [icon(sp.family), h('div', {}, [h('div', {class: 't', text: id}), h('div', {class: 'k', text: sp.label + (sp.pack ? ` · ${sp.pack}` : '')})])]),
      h('div', {class: 'ports'}, [h('div', {class: 'col'}, ins), h('div', {class: 'col'}, outs)]),
      h('footer', {html: footerFor(id, n, sp)}),
      errs.length ? h('span', {class: 'badge', text: errs.length}) : null,
    ]);
    world.append(el);
  }
  renderCables();
}
function jackPos(id, dir, port) {
  const el = $(`.jack[data-node="${CSS.escape(id)}"][data-dir="${dir}"][data-port="${CSS.escape(port)}"]`);
  const [x, y] = S.g.layout?.[id] || [0, 0];
  if (!el) return [x + (dir === 'out' ? NODE_W : 0), y + 60];
  const p = el.parentElement;
  return [x + p.offsetLeft + el.offsetLeft + el.offsetWidth / 2, y + p.offsetTop + el.offsetTop + el.offsetHeight / 2];
}
function cablePath(a, b) {
  const [x1, y1] = a, [x2, y2] = b;
  const dx = Math.max(36, Math.abs(x2 - x1) * 0.5);
  const sag = Math.min(46, Math.hypot(x2 - x1, y2 - y1) * 0.1);
  return `M${x1},${y1} C${x1 + dx},${y1 + sag} ${x2 - dx},${y2 + sag} ${x2},${y2}`;
}
function channelPath(a, b, gy) {
  // a cable laid along the gap above its target: out of the jack, down, along, down, in. Used when the target sits
  // behind the source (the second line of a wrapped strategy) or far below it, where a free curve would cross blocks
  const [x1, y1] = a, [x2, y2] = b, r = 16;
  const xa = x1 + 24, xb = x2 - 24;
  if (Math.abs(xb - xa) < 2 * r) {
    const xm = (x1 + x2) / 2, v = Math.sign(y2 - y1) || 1, rr = Math.min(r, (x2 - x1) / 2);
    return `M${x1},${y1} H${xm - rr} Q${xm},${y1} ${xm},${y1 + rr * v} V${y2 - rr * v} Q${xm},${y2} ${xm + rr},${y2} H${x2}`;
  }
  const v1 = Math.sign(gy - y1) || 1, v2 = Math.sign(y2 - gy) || 1, hd = Math.sign(xb - xa);
  return `M${x1},${y1} H${xa - r} Q${xa},${y1} ${xa},${y1 + r * v1} V${gy - r * v1} Q${xa},${gy} ${xa + r * hd},${gy}`
    + ` H${xb - r * hd} Q${xb},${gy} ${xb},${gy + r * v2} V${y2 - r * v2} Q${xb},${y2} ${xb + r},${y2} H${x2}`;
}
const LANE = {markets: 0, evidence: 10, belief: 20, orders: 30};
function nodeBox(id) {
  const [x, y] = S.g.layout?.[id] || [0, 0];
  const el = $(`.node[data-id="${CSS.escape(id)}"]`);
  return [x, y, x + NODE_W, y + (el ? el.offsetHeight : 140)];
}
function routeCable(e) {
  const a = jackPos(e.from, 'out', e.fromPort), b = jackPos(e.to, 'in', e.toPort);
  const sb = nodeBox(e.from), tb = nodeBox(e.to);
  const back = b[0] < a[0] - 4, below = tb[1] - sb[3] > 96;
  if (!back && !below) return cablePath(a, b);
  const lane = LANE[e.wire] || 0;
  const gy = tb[1] > sb[3] + 40 ? tb[1] - 22 - lane : Math.max(sb[3], tb[3]) + 26 + lane;
  return channelPath(a, b, gy);
}
function renderCables() {
  const svg = $('#cables');
  svg.innerHTML = '';
  for (const e of edges()) {
    if (!S.g.nodes[e.from]) continue;
    const d = routeCable(e);
    const g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
    g.setAttribute('class', 'cable' + (e.wire === 'markets' ? ' ctx' : '') + (S.sel?.type === 'edge' && S.sel.key === e.key ? ' sel' : ''));
    g.dataset.key = e.key;
    g.innerHTML = `<path class="hit" d="${d}"/><path class="case" d="${d}"/><path class="wire" d="${d}" stroke="${WIRE[e.wire]}"/><path class="pulse" d="${d}" stroke="#fff"/>`;
    svg.append(g);
  }
  if (S.drag?.type === 'connect') {
    const t = S.drag;
    const d = t.dir === 'out' ? cablePath(t.a, t.b) : cablePath(t.b, t.a);
    const g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
    g.setAttribute('class', 'cable ghost');
    g.innerHTML = `<path class="case" d="${d}"/><path class="wire" d="${d}" stroke="${WIRE[t.wire]}"/>`;
    svg.append(g);
  }
}

// ------------------------------------------------------------------ canvas: interaction
const toWorld = (cx, cy) => { const r = $('#canvas').getBoundingClientRect(); return [(cx - r.left - S.view.x) / S.view.k, (cy - r.top - S.view.y) / S.view.k]; };
function fit(full = false) {
  if (!S.g || !Object.keys(S.g.nodes).length) return;
  const c = $('#canvas').getBoundingClientRect();
  if (!c.width) return;
  const pts = Object.keys(S.g.nodes).map((id) => {
    const el = $(`.node[data-id="${CSS.escape(id)}"]`);
    const [x, y] = S.g.layout[id];
    return [x, y, x + NODE_W, y + (el ? el.offsetHeight : 140)];
  });
  const minx = Math.min(...pts.map((p) => p[0])), miny = Math.min(...pts.map((p) => p[1]));
  const maxx = Math.max(...pts.map((p) => p[2])), maxy = Math.max(...pts.map((p) => p[3]));
  const pad = c.width < 600 ? 16 : 32, bottom = c.width < 600 ? 16 : 60;
  // readable first: below about 70% the text gets too small, so a wide strategy starts at the left and the rest pans
  const want = Math.min((c.width - pad * 2) / (maxx - minx), (c.height - pad - bottom) / (maxy - miny));
  const k = Math.max(full || c.width < 600 ? 0.3 : 0.72, Math.min(1.05, want));
  const w = (maxx - minx) * k, hh = (maxy - miny) * k;
  S.view = {k, x: w <= c.width - pad * 2 ? (c.width - w) / 2 - minx * k : pad - minx * k,
            y: Math.max(pad, (c.height - bottom + pad - hh) / 2) - miny * k};
  S.userMoved = false;
  applyView();
}
function zoomAt(cx, cy, f) {
  const r = $('#canvas').getBoundingClientRect();
  const k = Math.max(0.3, Math.min(1.8, S.view.k * f));
  const px = cx - r.left, py = cy - r.top;
  S.view.x = px - (px - S.view.x) * (k / S.view.k);
  S.view.y = py - (py - S.view.y) * (k / S.view.k);
  S.view.k = k;
  applyView();
}
function select(sel) {
  S.sel = sel;
  $$('.node').forEach((el) => el.classList.toggle('sel', sel?.type === 'node' && el.dataset.id === sel.id));
  if ($('#stack')) renderStack();
  $$('.cable').forEach((el) => el.classList.toggle('sel', sel?.type === 'edge' && el.dataset.key === sel.key));
  renderInspector();
}
function setHint(text) {
  let el = $('.hint', $('#canvas'));
  if (!text) { el?.remove(); return; }
  if (!el) { el = h('div', {class: 'hint'}); $('#canvas').append(el); }
  el.textContent = text;
}
function bindCanvas() {
  const canvas = $('#canvas');
  new ResizeObserver(debounce(() => { if (!S.userMoved) fit(); }, 120)).observe(canvas);
  canvas.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0) return;
    $('.quick')?.remove();
    const jack = ev.target.closest('.jack');
    const node = ev.target.closest('.node');
    const cable = ev.target.closest('.cable');
    if (jack && live()) {
      ev.preventDefault();
      const id = jack.dataset.node, port = jack.dataset.port, dir = jack.dataset.dir, wire = jack.dataset.wire;
      if (dir === 'in' && S.g.nodes[id].in?.[port]) {
        // pick up the plugged end of the cable, like a patch cable
        const [src, sport] = parseRef(S.g.nodes[id].in[port]);
        const before = snapshot();
        delete S.g.nodes[id].in[port];
        S.drag = {type: 'connect', dir: 'out', node: src, port: sport, wire, a: jackPos(src, 'out', sport), b: toWorld(ev.clientX, ev.clientY), before};
      } else {
        S.drag = {type: 'connect', dir, node: id, port, wire, a: jackPos(id, dir, port), b: toWorld(ev.clientX, ev.clientY), before: snapshot()};
      }
      markJacks();
      canvas.setPointerCapture(ev.pointerId);
      renderCables();
      setHint(S.drag.dir === 'out' ? 'Drop on a matching input' : 'Drop on a matching output');
      return;
    }
    if (cable) { select({type: 'edge', key: cable.dataset.key}); return; }
    if (node) {
      const id = node.dataset.id;
      if (S.sel?.type !== 'node' || S.sel.id !== id) select({type: 'node', id});
      if (!live()) return;
      const [wx, wy] = toWorld(ev.clientX, ev.clientY);
      const [x, y] = S.g.layout[id];
      S.drag = {type: 'node', id, dx: wx - x, dy: wy - y, before: snapshot(), moved: false};
      node.classList.add('drag');
      canvas.setPointerCapture(ev.pointerId);
      return;
    }
    if (S.sel) select(null);
    S.drag = {type: 'pan', sx: ev.clientX, sy: ev.clientY, vx: S.view.x, vy: S.view.y};
    canvas.classList.add('panning');
    canvas.setPointerCapture(ev.pointerId);
  });
  canvas.addEventListener('pointermove', (ev) => {
    const d = S.drag;
    if (!d) return;
    if (d.type === 'pan') { S.view.x = d.vx + ev.clientX - d.sx; S.view.y = d.vy + ev.clientY - d.sy; S.userMoved = true; applyView(); return; }
    if (d.type === 'node') {
      const [wx, wy] = toWorld(ev.clientX, ev.clientY);
      const x = Math.round((wx - d.dx) / 8) * 8, y = Math.round((wy - d.dy) / 8) * 8;
      S.g.layout[d.id] = [x, y];
      const el = $(`.node[data-id="${CSS.escape(d.id)}"]`);
      el.style.left = x + 'px'; el.style.top = y + 'px';
      d.moved = true;
      renderCables();
      return;
    }
    if (d.type === 'connect') { d.b = toWorld(ev.clientX, ev.clientY); renderCables(); }
  });
  const end = (ev) => {
    const d = S.drag;
    if (!d) return;
    S.drag = null;
    canvas.classList.remove('panning', 'connecting');
    setHint(null);
    if (d.type === 'node') {
      $(`.node[data-id="${CSS.escape(d.id)}"]`)?.classList.remove('drag');
      if (d.moved) { S.undo.push(d.before); S.redo = []; S.dirty = true; scheduleSave(); }
      return;
    }
    if (d.type === 'connect') {
      $$('.jack').forEach((j) => j.classList.remove('hot', 'dim'));
      const t = document.elementFromPoint(ev.clientX, ev.clientY)?.closest?.('.jack');
      let ok = false;
      if (t && t.classList.contains('hot')) {
        const [src, sport, dst, dport] = d.dir === 'out' ? [d.node, d.port, t.dataset.node, t.dataset.port] : [t.dataset.node, t.dataset.port, d.node, d.port];
        S.g.nodes[dst].in = S.g.nodes[dst].in || {};
        S.g.nodes[dst].in[dport] = refOf(src, sport);
        ok = true;
      }
      if (snapshot() !== d.before) { S.undo.push(d.before); S.redo = []; S.dirty = true; scheduleSave(); if (!ok) toast('Cable removed'); }
      renderNodes();
    }
  };
  canvas.addEventListener('pointerup', end);
  canvas.addEventListener('pointercancel', end);
  canvas.addEventListener('wheel', (ev) => {
    ev.preventDefault();
    S.userMoved = true;
    if (ev.ctrlKey || ev.metaKey) zoomAt(ev.clientX, ev.clientY, Math.exp(-ev.deltaY * 0.01));
    else { S.view.x -= ev.deltaX; S.view.y -= ev.deltaY; applyView(); }
  }, {passive: false});
  canvas.addEventListener('dblclick', (ev) => { if (live() && !ev.target.closest('.node')) quickAdd(ev.clientX, ev.clientY); });
  canvas.addEventListener('dragover', (ev) => { if (live()) ev.preventDefault(); });
  canvas.addEventListener('drop', (ev) => {
    const kind = ev.dataTransfer.getData('text/windtunnel-block');
    if (!kind || !live()) return;
    ev.preventDefault();
    const [x, y] = toWorld(ev.clientX, ev.clientY);
    addBlock(kind, [x - NODE_W / 2, y - 30]);
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape' && !$('#modal').hidden) { closeModal(); return; }
    const typing = /input|textarea|select/i.test(document.activeElement?.tagName || '');
    if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 'z' && !typing) { ev.preventDefault(); ev.shiftKey ? redo() : undo(); return; }
    if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 's') { ev.preventDefault(); save(); return; }
    if (typing) return;
    if ((ev.key === 'Delete' || ev.key === 'Backspace') && S.sel) { ev.preventDefault(); removeSelected(); }
    if (ev.key === 'Escape') { $('.quick')?.remove(); select(null); }
    if (ev.key === 'f' && !ev.metaKey && !ev.ctrlKey) fit(true);
  });
}
function markJacks() {
  const d = S.drag;
  $('#canvas').classList.add('connecting');
  for (const j of $$('.jack')) {
    const fits = j.dataset.dir !== d.dir && j.dataset.wire === d.wire && j.dataset.node !== d.node &&
      (d.dir === 'out' ? !reaches(j.dataset.node, d.node) : !reaches(d.node, j.dataset.node));
    j.classList.toggle('hot', fits);
    j.classList.toggle('dim', !fits && !(j.dataset.node === d.node && j.dataset.port === d.port));
  }
}
function removeSelected() {
  if (!live() || !S.sel) return;
  if (S.sel.type === 'node') {
    const id = S.sel.id;
    edit((g) => {
      delete g.nodes[id];
      delete g.layout[id];
      for (const n of Object.values(g.nodes)) for (const [p, r] of Object.entries(n.in || {})) if (parseRef(r)[0] === id) delete n.in[p];
      if (g.score) { if (g.score.baseline === id) delete g.score.baseline; g.score.probes = (g.score.probes || []).filter((x) => x !== id); }
      if (g.bar?.probe === id) delete g.bar.probe;
    });
    toast(`Removed ${id}`);
  } else {
    const e = edges().find((x) => x.key === S.sel.key);
    if (e) edit((g) => { delete g.nodes[e.to].in[e.toPort]; });
  }
  select(null);
}
function addBlock(kind, at) {
  const sp = spec(kind);
  const id = newId(kind);
  const prev = S.sel?.type === 'node' ? S.sel.id : null;
  edit((g) => {
    g.nodes[id] = {block: kind, in: {}, params: {}};
    if (!at) {
      const c = $('#canvas').getBoundingClientRect();
      const base = prev ? g.layout[prev] : null;
      at = base ? [base[0] + PITCH_X, base[1]] : toWorld(c.left + c.width / 2 - NODE_W / 2, c.top + c.height / 2 - 60);
    }
    g.layout[id] = [Math.round(at[0] / 8) * 8, Math.round(at[1] / 8) * 8];
    // plug the obvious cables: the market feed into a markets input, the selected block into the first matching input
    const feed = Object.keys(g.nodes).find((x) => g.nodes[x].block === 'market.feed' && x !== id);
    for (const [p, w] of Object.entries(sp.inputs)) {
      const [wire] = portWire(w);
      if (wire === 'markets' && feed) g.nodes[id].in[p] = feed;
    }
    if (prev && g.nodes[prev]) {
      const ow = portWire(spec(g.nodes[prev].block).outputs.out || '')[0];
      const slot = Object.entries(sp.inputs).find(([p, w]) => portWire(w)[0] === ow && !g.nodes[id].in[p]);
      if (slot) g.nodes[id].in[slot[0]] = prev;
    }
  });
  select({type: 'node', id});
  reveal(id);
  toast(`Added ${sp.label}`);
}
function reveal(id) {
  // pan so a block is on screen (new blocks land to the right of the selected one)
  const c = $('#canvas').getBoundingClientRect();
  const [x, y] = S.g.layout[id];
  const sx = S.view.x + x * S.view.k, sy = S.view.y + y * S.view.k, w = NODE_W * S.view.k, hgt = 160 * S.view.k;
  if (sx < 20 || sy < 20 || sx + w > c.width - 20 || sy + hgt > c.height - 60) {
    S.view.x += Math.min(0, c.width - 40 - (sx + w)) + Math.max(0, 20 - sx);
    S.view.y += Math.min(0, c.height - 80 - (sy + hgt)) + Math.max(0, 20 - sy);
    applyView();
  }
}
function quickAdd(cx, cy) {
  $('.quick')?.remove();
  const r = $('#canvas').getBoundingClientRect();
  const box = h('div', {class: 'quick', style: {left: Math.min(cx - r.left, r.width - 310) + 'px', top: Math.min(cy - r.top, r.height - 360) + 'px'}});
  const inp = h('input', {type: 'search', placeholder: 'Add a block…', 'aria-label': 'Search blocks'});
  const opts = h('div', {class: 'opts'});
  const draw = () => {
    const q = inp.value.toLowerCase();
    opts.innerHTML = '';
    S.cat.filter((b) => !q || (b.label + ' ' + b.kind + ' ' + b.summary).toLowerCase().includes(q)).slice(0, 12).forEach((b) => {
      opts.append(h('button', {class: 'pal-item', onclick: () => { box.remove(); addBlock(b.kind, toWorld(cx, cy)); }}, [icon(b.family), h('div', {}, [h('b', {text: b.label}), h('span', {text: b.summary})])]));
    });
  };
  inp.addEventListener('input', draw);
  inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') opts.querySelector('button')?.click(); if (e.key === 'Escape') box.remove(); });
  box.append(inp, opts);
  $('#canvas').append(box);
  draw();
  inp.focus();
}

// ------------------------------------------------------------------ palette
function renderPalette() {
  const el = $('#palette');
  el.innerHTML = '';
  const inp = h('input', {type: 'search', placeholder: 'Find a block', 'aria-label': 'Find a block'});
  el.append(h('div', {class: 'pal-head'}, [h('div', {class: 'search', html: svgIcon(I.search)}, [inp]),
    h('button', {class: 'tool', title: 'Hide the blocks (more room for the canvas)', 'aria-label': 'Hide blocks', onclick: () => togglePalette(false), html: svgIcon('<path d="M15 6l-6 6 6 6"/>')})]));
  const list = h('div');
  el.append(list);
  const draw = () => {
    const q = inp.value.toLowerCase();
    list.innerHTML = '';
    const fams = {};
    for (const b of S.cat) {
      if (q && !(b.label + ' ' + b.kind + ' ' + b.summary + ' ' + b.family_label).toLowerCase().includes(q)) continue;
      (fams[b.family_label] = fams[b.family_label] || []).push(b);
    }
    const rank = (b) => (b.pack ? 2 : b.kind === 'market.feed' ? 0 : 1);
    for (const [label, blocks] of Object.entries(fams)) {
      blocks.sort((a, b) => rank(a) - rank(b));
      const sec = h('div', {class: 'fam'}, [h('h3', {text: label})]);
      for (const b of blocks) {
        const it = h('button', {class: 'pal-item', draggable: 'true', title: `${b.kind}: drag onto the canvas, or click to add`,
          onclick: () => addBlock(b.kind)}, [icon(b.family), h('div', {}, [h('b', {}, [b.label, b.pack ? h('span', {class: 'pack', text: b.pack}) : null]), h('span', {text: b.summary})])]);
        it.addEventListener('dragstart', (e) => { e.dataTransfer.setData('text/windtunnel-block', b.kind); e.dataTransfer.effectAllowed = 'copy'; });
        sec.append(it);
      }
      list.append(sec);
    }
    if (!list.children.length) list.append(h('p', {class: 'help', text: 'No block matches. Try "price", "AI" or "exit".'}));
  };
  inp.addEventListener('input', draw);
  draw();
}

// ------------------------------------------------------------------ top bar
function renderChips() {
  const c = $('#chips');
  c.innerHTML = '';
  if (!S.g) return;
  const w = S.g.window || {};
  const goStrategy = (field) => () => { select(null); setTimeout(() => $(`[data-field="${field}"]`)?.focus(), 30); };
  c.append(
    h('button', {class: 'chip', title: `Markets: ${S.doc?.markets_text || 'none yet'}`, onclick: live() ? openPicker : goStrategy('name')}, [h('small', {text: 'Markets'}), h('b', {text: S.doc?.markets_text || 'Choose markets'})]),
    h('button', {class: 'chip', title: `Tested ${fmtSpan(w.start, w.end)}${w.warmup_days ? `, after ${w.warmup_days} warm-up days that train models but are never scored` : ''}`, onclick: goStrategy('start')}, [h('small', {text: 'Test window'}), h('b', {text: fmtSpan(w.start, w.end)})]),
    h('button', {class: 'chip', title: `Decides ${S.doc?.clock || ''}`, onclick: goStrategy('clock')}, [h('small', {text: 'Decides'}), h('b', {text: S.doc?.clock || ''})]),
  );
  if (live() && S.status) {
    const st = S.status;
    c.append(h('button', {class: 'chip' + (st.ready ? '' : ' warn'), title: st.ready ? 'Market data in the local cache' : `Not cached yet: ${st.estimate}`, onclick: st.ready ? null : fetchData},
      [h('small', {text: 'Data'}), h('b', {text: st.ready ? `${st.priced.toLocaleString()} events ready` : 'Not fetched yet'})]));
  }
}
const fmtSpan = (a, b) => {
  const A = new Date(String(a) + 'T12:00:00Z'), B = new Date(String(b) + 'T12:00:00Z');
  if (isNaN(A) || isNaN(B)) return `${a} to ${b}`;
  const md = (d) => d.toLocaleDateString('en-US', {month: 'short', day: 'numeric', timeZone: 'UTC'});
  return A.getUTCFullYear() === B.getUTCFullYear() ? `${md(A)} to ${md(B)}, ${B.getUTCFullYear()}` : `${fmtDate(a)} to ${fmtDate(b)}`;
};
const fmtDate = (s) => { if (!s) return '?'; const d = new Date(String(s) + 'T12:00:00Z'); return isNaN(d) ? String(s) : d.toLocaleDateString('en-US', {month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC'}); };
function renderActions() {
  const a = $('#topActions');
  a.innerHTML = '';
  if (!live()) {
    if (S.run) a.append(h('span', {class: 'save-state', text: `Run ${S.run.meta?.run_id || ''}`}));
    return;
  }
  const busy = S.job && S.job.state === 'running';
  a.append(
    h('button', {class: 'btn quiet', title: 'Undo (Ctrl+Z)', 'aria-label': 'Undo', disabled: !S.undo.length || null, onclick: undo, html: svgIcon(I.undo)}),
    h('button', {class: 'btn', onclick: openGallery, html: svgIcon(I.doc) + 'New'}),
  );
  if (S.status && !S.status.ready) a.append(h('button', {class: 'btn', disabled: busy || null, onclick: fetchData, html: svgIcon(I.down) + 'Fetch data'}));
  a.append(h('button', {class: 'btn primary', disabled: busy || !S.doc || null, onclick: runTest, html: svgIcon(I.play) + (busy && S.job.kind === 'run' ? 'Running…' : 'Run test')}));
}

// ------------------------------------------------------------------ inspector
function renderInspector() {
  const el = $('#inspector');
  // a new selection starts at the top of the panel; an edit to the same one keeps your place
  const key = S.sel ? `${S.sel.type}:${S.sel.id || S.sel.key}` : 'strategy';
  if (key !== S.inspected) { el.scrollTop = 0; S.inspected = key; }
  el.innerHTML = '';
  if (!S.g) return;
  if (S.sel?.type === 'node' && S.g.nodes[S.sel.id]) return nodeInspector(el, S.sel.id);
  if (S.sel?.type === 'edge') return edgeInspector(el);
  strategyInspector(el);
}
function field(label, control, help, extra) {
  return h('div', {class: 'field'}, [h('div', {class: 'row'}, [h('label', {text: label}), extra || null]), control, help ? h('div', {class: 'help', text: help}) : null]);
}
function paramControl(id, name, ps, value) {
  const set = (v) => edit((g) => {
    const n = g.nodes[id];
    n.params = n.params || {};
    if (JSON.stringify(v) === JSON.stringify(ps.default)) delete n.params[name]; else n.params[name] = v;
  }, {keepInspector: true});
  const changed = JSON.stringify(value) !== JSON.stringify(ps.default);
  const ro = !live();
  let c;
  if (ps.type === 'bool') {
    c = h('label', {class: 'toggle'}, [h('input', {type: 'checkbox', checked: value || null, disabled: ro || null, onchange: (e) => set(e.target.checked)}), value ? 'On' : 'Off']);
  } else if (ps.choices) {
    c = h('select', {class: changed ? 'changed' : '', disabled: ro || null, onchange: (e) => set(e.target.value)}, ps.choices.map((x) => h('option', {value: x, selected: x === value || null, text: String(x)})));
  } else if (ps.type === 'list') {
    c = h('input', {type: 'text', class: changed ? 'changed' : '', value: (value || []).join(', '), readonly: ro || null, placeholder: 'comma separated',
      onchange: (e) => set(e.target.value.split(',').map((s) => s.trim()).filter(Boolean))});
  } else if (ps.type === 'int' || ps.type === 'float') {
    c = h('input', {type: 'number', class: changed ? 'changed' : '', value: value ?? '', step: ps.type === 'int' ? '1' : 'any', readonly: ro || null,
      onchange: (e) => { const v = e.target.value === '' ? ps.default : Number(e.target.value); set(ps.type === 'int' && Number.isInteger(v) ? v : v); }});
  } else {
    c = h('input', {type: 'text', class: changed ? 'changed' : '', value: value ?? '', readonly: ro || null, onchange: (e) => set(e.target.value)});
  }
  const reset = changed && live() ? h('button', {class: 'reset', text: 'reset', onclick: () => set(ps.default)}) : null;
  return field(human(name), c, ps.help, reset);
}
function nodeInspector(el, id) {
  const n = S.g.nodes[id];
  const sp = spec(n.block);
  const errs = errorsFor(id);
  const rename = h('input', {type: 'text', value: id, 'aria-label': 'Block name', readonly: !live() || null, style: {fontWeight: 600, fontSize: '16px', height: '34px', border: '1px solid transparent', padding: '0 6px', marginLeft: '-6px', borderRadius: '6px', width: '100%'},
    onchange: (e) => renameNode(id, e.target.value.trim())});
  el.append(h('div', {class: 'insp-head'}, [icon(sp.family), h('div', {style: {flex: 1}}, [rename, h('div', {class: 'k', text: `${sp.label} · ${sp.kind}`})])]));
  el.append(h('p', {class: 'lede', text: sp.summary}));
  if (errs.length) el.append(h('div', {class: 'errs'}, [h('b', {text: 'Fix before running'}), h('ul', {}, errs.map((e) => h('li', {text: e.replace(/^node \S+ /, '')})))]));
  const probe = S.run?.card?.probes?.[id];
  if (probe) el.append(probeSection(id, probe));
  const st = S.run?.meta?.node_stats?.[id];
  if (st && Object.keys(st).length) el.append(statsSection(st));
  const ins = Object.entries(sp.inputs);
  const outs = Object.entries(sp.outputs);
  el.append(h('div', {class: 'sect'}, [h('h3', {text: 'Cables'}), h('div', {class: 'wires'}, [
    ...ins.map(([p, w]) => {
      const [wire, opt] = portWire(w); const ref = n.in?.[p];
      return h('div', {class: 'wire-row'}, [h('span', {class: 'dot' + (ref ? ' on' : ''), style: {'--w': WIRE[wire]}}), h('div', {}, [h('b', {text: p}), ' ', h('small', {text: ref ? `from ${ref}` : (opt ? 'optional, not plugged' : 'needs a cable')})])]);
    }),
    ...outs.map(([p, w]) => {
      const [wire] = portWire(w);
      const to = edges().filter((e) => e.from === id && e.fromPort === p).map((e) => e.to);
      return h('div', {class: 'wire-row'}, [h('span', {class: 'dot on', style: {'--w': WIRE[wire]}}), h('div', {}, [h('b', {text: `makes ${wire}`}), ' ', h('small', {text: to.length ? `to ${to.join(', ')}` : 'feeds nothing yet'})])]);
    }),
  ])]));
  const params = Object.entries(sp.params || {});
  if (params.length) {
    const sec = h('div', {class: 'sect'}, [h('h3', {}, ['Settings ', h('span', {text: live() ? '(changes save as you go)' : ''})])]);
    for (const [name, ps] of params) sec.append(paramControl(id, name, ps, (n.params || {})[name] ?? ps.default));
    el.append(sec);
  }
  if (sp.notes) el.append(h('div', {class: 'sect'}, [h('details', {}, [h('summary', {text: 'How it works'}), h('div', {class: 'notes', text: sp.notes})])]));
  if (live()) el.append(h('div', {class: 'sect'}, [h('button', {class: 'btn small', onclick: removeSelected, html: svgIcon(I.trash) + 'Remove block'})]));
}
function probeSection(id, p) {
  // how this block's odds scored, in the same words as the results drawer
  const card = S.run?.card || {}, n = (p.events || 0).toLocaleString();
  const sec = h('div', {class: 'sect'}, [h('h3', {text: 'How it scored'})]);
  if (card.baseline === id) {
    sec.append(h('p', {class: 'help', style: {margin: 0}, html: `This is the bar: every other forecast is judged against it. Log score <span class="mono">${p.logloss ?? 'n/a'}</span> over ${n} outcome sets (lower is better).`}));
    return sec;
  }
  const v = p.vs_baseline;
  if (!v?.logloss) {
    sec.append(h('p', {class: 'help', style: {margin: 0}, text: `Log score ${p.logloss ?? 'n/a'} over ${n} outcome sets. Pick a bar under Scoring to compare it.`}));
    return sec;
  }
  const l = v.logloss, cls = v.verdict?.startsWith('better') ? 'pass' : v.verdict?.startsWith('worse') ? 'fail' : 'none';
  sec.append(h('span', {class: `stamp ${cls}`, text: human(v.verdict || 'no result')}));
  sec.append(h('p', {class: 'help', html: `Log score <span class="mono">${sgn(l.diff, 4)}</span> per outcome against the bar, 95% interval <span class="mono">${sgn(l.lo, 4)}</span> to <span class="mono">${sgn(l.hi, 4)}</span> (below zero is better), over ${n} outcome sets.`}));
  const by = v.by_decision || [];
  if (by.length > 1) {
    const tb = h('table', {class: 't'}, [h('tr', {}, ['Decided', 'Vs the bar', '95% interval'].map((x, i) => h('th', {class: i ? 'num' : '', text: x})))]);
    for (const r of by) tb.append(h('tr', {}, [h('td', {text: r.decision}), h('td', {class: 'num mono', text: sgn(r.diff, 4)}), h('td', {class: 'num mono', text: `${sgn(r.lo, 4)} to ${sgn(r.hi, 4)}`})]));
    sec.append(h('div', {class: 'tscroll', style: {marginTop: '10px'}}, [tb]));
  }
  return sec;
}
const STAT_LABELS = {markets: 'Markets', events: 'Events', decision_times: 'Decision times', rows: 'Rows made', venue: 'Venue',
  orders: 'Orders', sized: 'Orders sized', dropped: 'Dropped', kept: 'Kept', trimmed: 'Trimmed', sells: 'Sells', passed: 'Passed',
  fits: 'Model fits', learned_from: 'Settled markets learned from', answered: 'Answered', pending: 'Waiting for answers'};
function statsSection(st) {
  // what the block reported during the run: counts, and for fitted blocks the newest weights
  const sec = h('div', {class: 'sect'}, [h('h3', {text: 'What it found'})]);
  const kv = h('dl', {class: 'kv'});
  for (const [k, v] of Object.entries(st)) {
    if (v === null || typeof v === 'object') continue;
    kv.append(h('dt', {text: STAT_LABELS[k] || human(k)}), h('dd', {class: typeof v === 'number' ? 'mono' : '', text: typeof v === 'number' ? v.toLocaleString() : human(v)}));
  }
  if (kv.children.length) sec.append(kv);
  if (Array.isArray(st.weights) && st.weights.length) sec.append(weightsTable(st.weights));
  return sec;
}
function weightsTable(ws) {
  const latest = {};
  for (const w of ws) latest[w.decision] = w;                 // fits come in time order; keep the newest per decision time
  const rows = Object.values(latest).filter((w, _, all) => all.length === 1 || w.decision !== 'all').slice(0, 8);
  const shape = rows[0]?.shape;
  const keys = shape === 'binary' ? ['a', 'b', 'c', 'd'] : ['alpha', 'beta', 'theta', 'kappa', 'tau'];
  const sym = {alpha: 'α', beta: 'β', theta: 'θ', kappa: 'κ', tau: 'τ'};
  const used = keys.filter((k) => rows.some((r) => r[k] !== undefined && r[k] !== null));
  const tb = h('table', {class: 't'}, [h('tr', {}, ['Decided', ...used.map((k) => sym[k] || k), 'Fit on'].map((x, i) => h('th', {class: i ? 'num' : '', text: x})))]);
  for (const r of rows) tb.append(h('tr', {}, [h('td', {text: r.decision}), ...used.map((k) => h('td', {class: 'num mono', text: r[k] === undefined || r[k] === null ? '' : Number(r[k]).toFixed(3)})),
    h('td', {class: 'num mono', text: (r.n ?? r.groups ?? '').toLocaleString()})]));
  const when = (rows[0]?.t || '').slice(0, 10);
  const say = shape === 'binary'
    ? 'b above 1 means prices were too timid (outcomes came true more decisively than priced); below 1, too confident. c is how that changes with time left.'
    : 'α below 1 means the market was too confident; β is the weight on the forecast; θ, κ and τ correct where in the range the outcome lands.';
  return h('div', {style: {marginTop: '12px'}}, [h('p', {class: 'help', style: {margin: '0 0 8px'}, text: `Newest fit${when ? ` (${fmtDate(when)})` : ''}, learned from settled markets only:`}),
    h('div', {class: 'tscroll'}, [tb]), h('p', {class: 'help', style: {margin: '8px 0 0'}, text: say})]);
}
function renameNode(oldId, newId_) {
  if (!newId_ || newId_ === oldId) return;
  if (!/^[A-Za-z][\w-]*$/.test(newId_)) { toast('Names start with a letter and use letters, digits, - or _'); renderInspector(); return; }
  if (S.g.nodes[newId_]) { toast(`There is already a block called ${newId_}`); renderInspector(); return; }
  edit((g) => {
    g.nodes[newId_] = g.nodes[oldId]; delete g.nodes[oldId];
    g.layout[newId_] = g.layout[oldId]; delete g.layout[oldId];
    for (const n of Object.values(g.nodes)) for (const [p, r] of Object.entries(n.in || {})) { const [s, sp] = parseRef(r); if (s === oldId) n.in[p] = refOf(newId_, sp); }
    if (g.score) { if (g.score.baseline === oldId) g.score.baseline = newId_; g.score.probes = (g.score.probes || []).map((x) => (x === oldId ? newId_ : x)); }
    if (g.bar?.probe === oldId) g.bar.probe = newId_;
  });
  S.sel = {type: 'node', id: newId_};
  renderInspector();
}
function edgeInspector(el) {
  const e = edges().find((x) => x.key === S.sel.key);
  if (!e) { strategyInspector(el); return; }
  el.append(h('div', {class: 'insp-head'}, [h('div', {class: 'ic', style: {background: 'var(--panel-2)'}, html: `<svg viewBox="0 0 24 24"><path d="M4 16c4 0 4-8 8-8s4 8 8 8" stroke="${WIRE[e.wire]}" stroke-width="2.4"/></svg>`}),
    h('div', {}, [h('h2', {text: `A ${e.wire} cable`}), h('div', {class: 'k', text: `${e.from}.${e.fromPort} → ${e.to}.${e.toPort}`})])]));
  el.append(h('p', {class: 'lede', text: S.wires?.[e.wire] || ''}));
  if (live()) el.append(h('button', {class: 'btn small', onclick: removeSelected, html: svgIcon(I.trash) + 'Unplug'}));
}
function strategySummary(el) {
  const g = S.g, w = g.window || {}, sc = g.score || {}, bar = g.bar || {};
  el.append(h('div', {class: 'insp-head'}, [h('div', {class: 'ic f-source', html: svgIcon(I.doc)}), h('div', {}, [h('h2', {text: g.name || 'Strategy'}), h('div', {class: 'k', text: S.doc?.path || ''})])]));
  if (g.description) el.append(h('p', {class: 'lede', text: g.description}));
  const kv = h('dl', {class: 'kv'});
  const add = (k, v) => kv.append(h('dt', {text: k}), h('dd', {text: v}));
  const named = (id) => (g.nodes[id] ? `${id} (${S.K[g.nodes[id].block]?.label || g.nodes[id].block})` : id);
  add('Markets', S.doc?.markets_text || ''); add('Test', fmtSpan(w.start, w.end)); add('Warm-up', `${w.warmup_days || 0} days of settled markets first`);
  add('Decides', S.doc?.clock || ''); add('Bankroll', fmtUSD(g.bankroll || 500, false)); add('The bar', sc.baseline ? named(sc.baseline) : 'none');
  add('Scored', (sc.probes || []).map(named).join(', ') || 'none');
  el.append(h('div', {class: 'sect'}, [kv]));
  if (bar.text) el.append(h('div', {class: 'sect'}, [h('h3', {text: 'What counts as success'}), h('p', {class: 'lede', style: {margin: 0}, text: bar.text})]));
  el.append(h('div', {class: 'sect'}, [h('p', {class: 'help', style: {margin: 0}, text: 'Select a block to see its settings and what it found. Built and run with Wind Tunnel.'})]));
}
function strategyInspector(el) {
  const g = S.g;
  const ro = !live();
  if (ro) { strategySummary(el); return; }
  const errs = S.doc?.errors || [];
  el.append(h('div', {class: 'insp-head'}, [h('div', {class: 'ic f-source', html: svgIcon(I.doc)}), h('div', {}, [h('h2', {text: 'Strategy'}), h('div', {class: 'k', text: S.doc?.path || ''})])]));
  if (errs.length) el.append(h('div', {class: 'errs'}, [h('b', {text: `${errs.length} thing${errs.length > 1 ? 's' : ''} to fix before running`}), h('ul', {}, errs.map((e) => h('li', {text: e})))]));
  const up = (fn) => edit(fn, {keepInspector: true});
  el.append(field('Name', h('input', {type: 'text', 'data-field': 'name', value: g.name || '', readonly: ro || null, onchange: (e) => up((x) => { x.name = e.target.value; })})));
  el.append(field('What it tries', h('textarea', {'data-field': 'description', readonly: ro || null, onchange: (e) => up((x) => { x.description = e.target.value; })}, [g.description || ''])));

  const m = h('div', {class: 'sect'}, [h('h3', {text: 'Markets'}), h('p', {class: 'help', style: {margin: '0 0 8px'}, text: S.doc?.markets_text || ''})]);
  if (live()) m.append(h('button', {class: 'btn small', onclick: openPicker, text: 'Choose markets'}));
  el.append(m);

  const w = g.window || {};
  const t = h('div', {class: 'sect'}, [h('h3', {text: 'Test'})]);
  const dateIn = (k) => h('input', {type: 'date', 'data-field': k, value: w[k] || '', readonly: ro || null, onchange: (e) => up((x) => { x.window[k] = e.target.value; })});
  t.append(h('div', {style: {display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px'}}, [field('From', dateIn('start')), field('To', dateIn('end'))]));
  t.append(field('Warm-up days', h('input', {type: 'number', min: '0', value: w.warmup_days ?? 0, readonly: ro || null, onchange: (e) => up((x) => { x.window.warmup_days = Number(e.target.value) || 0; })}),
    'Models learn from these days first. Nothing in them is scored or traded.'));
  const ck = Object.keys(g.clock || {})[0] || 'daily';
  const cv = (g.clock || {})[ck];
  const kindSel = h('select', {'data-field': 'clock', disabled: ro || null, onchange: (e) => up((x) => { const k = e.target.value; x.clock = {[k]: {event_day: ['D-1 21:00'], daily: ['15:00'], every_hours: 6, before_close: [24]}[k]}; })},
    Object.entries(S.clockKinds).map(([k, v]) => h('option', {value: k, selected: k === ck || null, text: {event_day: 'Times on the event day', daily: 'Every day at', every_hours: 'Every few hours', before_close: 'Hours before close'}[k] || k, title: v})));
  const valIn = h('input', {type: 'text', value: Array.isArray(cv) ? cv.join(', ') : cv ?? '', readonly: ro || null,
    onchange: (e) => up((x) => { const raw = e.target.value.split(',').map((s) => s.trim()).filter(Boolean); x.clock = {[ck]: ck === 'every_hours' ? Number(raw[0]) : ck === 'before_close' ? raw.map(Number) : raw}; })});
  t.append(field('Decides', h('div', {style: {display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px'}}, [kindSel, valIn]),
    {event_day: 'UTC, relative to the event day, like D-1 21:00, D 15:00.', daily: 'UTC times, like 15:00, 21:00.', every_hours: 'A number of hours, like 6.', before_close: 'Hours before each event closes, like 168, 24, 2.'}[ck]));
  t.append(field('Bankroll ($)', h('input', {type: 'number', min: '0', value: g.bankroll ?? 500, readonly: ro || null, onchange: (e) => up((x) => { x.bankroll = Number(e.target.value) || 500; })})));
  el.append(t);

  const bars = beliefNodes();
  const sc = g.score || {};
  const s = h('div', {class: 'sect'}, [h('h3', {text: 'Scoring'})]);
  s.append(field('The bar', h('select', {disabled: ro || null, onchange: (e) => up((x) => { x.score = x.score || {}; x.score.baseline = e.target.value; })},
    [h('option', {value: '', text: 'none'}), ...bars.map((b) => h('option', {value: b, selected: b === sc.baseline || null, text: b}))]), 'Every forecast is judged against this one. Use the corrected market.'));
  const probes = new Set(sc.probes || []);
  s.append(field('Score these forecasts', h('div', {class: 'tagrow'}, bars.filter((b) => b !== sc.baseline).map((b) => h('label', {class: 'tag'}, [
    h('input', {type: 'checkbox', checked: probes.has(b) || null, disabled: ro || null, onchange: (e) => up((x) => { x.score = x.score || {}; const set = new Set(x.score.probes || []); e.target.checked ? set.add(b) : set.delete(b); x.score.probes = [...set]; })}), b])))));
  el.append(s);

  const bar = g.bar || {};
  const b = h('div', {class: 'sect'}, [h('h3', {text: 'What counts as success'})]);
  b.append(h('p', {class: 'help', style: {margin: '0 0 10px'}, text: 'Write it before you run. A bar written after seeing results does not count.'}));
  b.append(field('In words', h('textarea', {readonly: ro || null, onchange: (e) => up((x) => { x.bar = {...(x.bar || {}), text: e.target.value}; })}, [bar.text || ''])));
  const metric = h('select', {disabled: ro || null, onchange: (e) => up((x) => { x.bar = {...(x.bar || {}), metric: e.target.value}; })},
    [['log_score', 'log score (forecast quality)'], ['brier', 'Brier score'], ['pnl', 'daily profit'], ['clv', 'vs the closing price']].map(([v, l]) => h('option', {value: v, selected: v === (bar.metric || 'log_score') || null, text: l})));
  const rule = h('select', {disabled: ro || null, onchange: (e) => up((x) => { x.bar = {...(x.bar || {}), rule: e.target.value}; })},
    [['interval_below_zero', 'whole interval below zero'], ['interval_above_zero', 'whole interval above zero'], ['mean_below', 'average below threshold'], ['mean_above', 'average above threshold']].map(([v, l]) => h('option', {value: v, selected: v === (bar.rule || 'interval_below_zero') || null, text: l})));
  b.append(h('div', {style: {display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px'}}, [field('Measure', metric), field('Passes when', rule)]));
  if (!['pnl', 'clv'].includes(bar.metric)) b.append(field('Forecast it judges', h('select', {disabled: ro || null, onchange: (e) => up((x) => { x.bar = {...(x.bar || {}), probe: e.target.value}; })},
    [h('option', {value: '', text: 'choose'}), ...bars.map((x) => h('option', {value: x, selected: x === bar.probe || null, text: x}))])));
  if (live()) b.append(h('button', {class: 'btn small', disabled: !bar.text || null, onclick: registerBar, text: 'Write it down (register)'}));
  el.append(b);

  if (live() && S.doc?.runs?.length) {
    const r = h('div', {class: 'sect'}, [h('h3', {text: 'Runs of this strategy'})]);
    for (const run of S.doc.runs.slice(0, 8)) {
      r.append(h('button', {class: 'mrow', style: {width: '100%', textAlign: 'left', background: 'none'}, onclick: () => loadRun(run.dir)}, [
        h('div', {}, [h('b', {text: (run.started || '').slice(0, 16).replace('T', ' ')}), h('small', {text: `${run.hash} · ${run.pnl === null || run.pnl === undefined ? 'no money result' : fmtUSD(run.pnl)}${run.pending ? ` · ${run.pending} AI tasks waiting` : ''}`})]),
        h('span', {class: 'stamp ' + (run.bar === true ? 'pass' : run.bar === false ? 'fail' : 'none'), text: run.bar === true ? 'Passed' : run.bar === false ? 'Failed' : 'No bar'}),
      ]));
    }
    el.append(r);
  }
}
async function registerBar() {
  try {
    await save();
    const r = await api('/api/register', {path: S.doc.path});
    toast(`${r.id} written down on ${r.date}. Run it now; editing the graph makes it a new experiment.`, 4500);
  } catch (e) { toast(e.message, 5000); }
}

// ------------------------------------------------------------------ market picker
function closeModal() {
  const modal = $('#modal');
  modal.hidden = true; modal.innerHTML = '';
  S.modalFrom?.focus?.(); S.modalFrom = null;
}
function modalOpened() {
  // Escape or a press on the dimmed backdrop closes it; focus goes back to whatever opened it
  const modal = $('#modal');
  S.modalFrom = document.activeElement;
  modal.onmousedown = (e) => { if (e.target === modal) closeModal(); };
}
function openPicker() {
  if (!live()) return;
  const cur = clone(S.g.markets || {venue: 'kalshi'});
  let venue = cur.venue || 'kalshi';
  const chosen = {kalshi: new Set(venue === 'kalshi' ? cur.series || [] : []), polymarket: new Set(venue === 'polymarket' ? cur.events || [] : [])};
  const modal = $('#modal');
  modalOpened();
  modal.hidden = false;
  modal.innerHTML = '';
  const q = h('input', {type: 'search', placeholder: 'Search: fed rate, inflation, election, nba, bitcoin…', 'aria-label': 'Search markets'});
  const cat = h('select', {'aria-label': 'Category'});
  const list = h('div', {class: 'list'});
  const side = h('div', {class: 'chosen'});
  const seg = h('div', {class: 'seg'});
  const close = closeModal;
  const extra = {tag: cur.tag || '', market_type: cur.market_type || '', history_days: cur.history_days || '', match: cur.match || '',
    markets: cur.markets || '', prices: cur.prices || '', half_spread: cur.half_spread || ''};
  const drawSeg = () => {
    seg.innerHTML = '';
    for (const [v, l] of [['kalshi', 'Kalshi'], ['polymarket', 'Polymarket'], ['csv', 'Your CSV']]) seg.append(h('button', {class: v === venue ? 'on' : '', text: l, onclick: () => { venue = v; drawSeg(); drawCats(); search(); drawSide(); }}));
  };
  const drawCats = () => {
    cat.innerHTML = '';
    cat.append(h('option', {value: '', text: venue === 'polymarket' ? 'Top resolved events' : 'All categories'}));
    for (const c of (S.categories[venue] || [])) cat.append(h('option', {value: c, text: c}));
    cat.hidden = venue === 'csv'; q.hidden = venue === 'csv';
  };
  const drawSide = () => {
    side.innerHTML = '';
    if (venue === 'csv') {
      side.append(h('h3', {text: 'Your files'}), h('p', {class: 'help', text: 'Two CSVs next to the graph: markets (ticker, event, title, open_time, close_time, result) and prices (ticker, time, price or bid and ask).'}));
      side.append(field('Markets file', h('input', {type: 'text', value: extra.markets, oninput: (e) => (extra.markets = e.target.value), placeholder: 'my_markets.csv'})));
      side.append(field('Prices file', h('input', {type: 'text', value: extra.prices, oninput: (e) => (extra.prices = e.target.value), placeholder: 'my_prices.csv'})));
      return;
    }
    const set = chosen[venue];
    side.append(h('h3', {text: venue === 'kalshi' ? 'Chosen series' : 'Chosen events'}));
    if (!set.size) side.append(h('p', {class: 'help', text: venue === 'kalshi' ? 'Pick one or more series. Every settled market in them inside your test window is used.' : 'Pick resolved events, or use a tag below.'}));
    side.append(h('div', {class: 'tagrow'}, [...set].map((id) => h('span', {class: 'tag'}, [h('span', {class: 'mono', text: id}), h('button', {'aria-label': `Remove ${id}`, text: '×', onclick: () => { set.delete(id); drawSide(); search(true); }})]))));
    if (venue === 'polymarket') {
      side.append(h('div', {class: 'sect'}, [
        field('Or every resolved event with tag', h('input', {type: 'text', value: extra.tag, placeholder: 'mlb, politics, economy', oninput: (e) => (extra.tag = e.target.value.trim())})),
        field('Only markets of type', h('input', {type: 'text', value: extra.market_type, placeholder: 'moneyline (for games)', oninput: (e) => (extra.market_type = e.target.value.trim())}), 'Games list props under the same event. "moneyline" keeps the winner market.'),
        field('History per market (days)', h('input', {type: 'number', value: extra.history_days, placeholder: '30', oninput: (e) => (extra.history_days = e.target.value)})),
      ]));
    }
  };
  const search = debounce(async (keep) => {
    if (venue === 'csv') { list.innerHTML = ''; return; }
    if (!keep) list.innerHTML = '<p class="help" style="padding:10px">Searching…</p>';
    try {
      const r = await api(`/api/search?venue=${venue}&q=${encodeURIComponent(q.value)}&category=${encodeURIComponent(cat.value)}`);
      list.innerHTML = '';
      if (!r.results.length) list.append(h('p', {class: 'help', style: {padding: '10px'}, text: 'Nothing found. Try a broader word or another category.'}));
      for (const it of r.results) {
        const on = chosen[venue].has(it.id);
        list.append(h('div', {class: 'mrow' + (on ? ' on' : '')}, [
          h('div', {}, [h('b', {text: it.title || it.id}), h('small', {}, [h('span', {class: 'id', text: it.id}), ` · ${it.category || ''}${it.detail ? ' · ' + it.detail : ''}${it.cached ? ' · cached' : ''}`])]),
          h('button', {class: 'btn small' + (on ? ' primary' : ''), text: on ? 'Added' : 'Add', onclick: () => { on ? chosen[venue].delete(it.id) : chosen[venue].add(it.id); drawSide(); search(true); }}),
        ]));
      }
    } catch (e) { list.innerHTML = ''; list.append(h('p', {class: 'errs', text: `Search failed: ${e.message}`})); }
  }, 250);
  q.addEventListener('input', () => search());
  cat.addEventListener('change', () => search());
  const apply = () => {
    let m;
    if (venue === 'kalshi') m = {venue, series: [...chosen.kalshi]};
    else if (venue === 'polymarket') {
      m = {venue, events: [...chosen.polymarket]};
      if (extra.tag) m.tag = extra.tag;
      if (extra.market_type) m.market_type = extra.market_type;
      if (extra.history_days) m.history_days = Number(extra.history_days);
      if (extra.match) m.match = extra.match;
    } else m = {venue, markets: extra.markets, prices: extra.prices};
    edit((g) => { g.markets = m; });
    close();
    toast('Markets set. Fetch data, then run.');
  };
  modal.append(h('div', {class: 'sheet', role: 'dialog', 'aria-label': 'Choose markets'}, [
    h('header', {}, [h('h2', {text: 'Choose markets'}), h('button', {class: 'btn quiet', 'aria-label': 'Close', onclick: close, html: svgIcon(I.x)})]),
    h('div', {class: 'controls'}, [seg, q, cat]),
    h('div', {class: 'picker'}, [list, side]),
    h('footer', {}, [h('button', {class: 'btn', text: 'Cancel', onclick: close}), h('button', {class: 'btn primary', text: 'Use these markets', onclick: apply})]),
  ]));
  modal.onclick = (e) => { if (e.target === modal) close(); };
  drawSeg(); drawCats(); drawSide(); search();
  q.focus();
}

// ------------------------------------------------------------------ new strategy
function openGallery() {
  const modal = $('#modal');
  modalOpened();
  modal.hidden = false;
  modal.innerHTML = '';
  const close = closeModal;
  const name = h('input', {type: 'text', placeholder: 'my-strategy', 'aria-label': 'File name', style: {height: '36px', border: '1px solid var(--line-2)', borderRadius: '8px', padding: '0 10px', width: '260px'}});
  const cards = h('div', {class: 'cards', style: {padding: '14px 20px 20px', overflow: 'auto'}});
  for (const r of S.recipes) {
    cards.append(h('button', {class: 'tcard', onclick: async () => {
      try {
        const doc = await api('/api/new', {recipe: r.id, name: name.value || r.id});
        close(); openDoc(doc); toast(`Started ${doc.path} from "${r.name}"`);
      } catch (e) { toast(e.message, 5000); }
    }}, [h('b', {}, [r.name, r.pack ? h('span', {class: 'pack', text: r.pack}) : null]), h('span', {text: r.description}), h('small', {text: `${r.nodes} blocks · starts on ${r.venue === 'kalshi' ? 'Kalshi' : r.venue}`})]));
  }
  const files = S.graphs.length ? h('div', {style: {padding: '0 20px 16px'}}, [h('h3', {style: {fontSize: '13px', margin: '0 0 8px'}, text: 'Or open one in this folder'}),
    h('div', {class: 'tagrow'}, S.graphs.map((f) => h('button', {class: 'tag', onclick: async () => { close(); openDoc(await api(`/api/graph?path=${encodeURIComponent(f.path)}`)); }}, [h('span', {class: 'mono', text: f.path}), ` ${f.name}`])))]) : null;
  modal.append(h('div', {class: 'sheet', role: 'dialog', 'aria-label': 'New strategy', style: {gridTemplateRows: 'auto auto 1fr auto'}}, [
    h('header', {}, [h('h2', {text: 'Start a strategy'}), h('button', {class: 'btn quiet', 'aria-label': 'Close', onclick: close, html: svgIcon(I.x)})]),
    h('div', {class: 'controls'}, [h('span', {class: 'help', text: 'Save as'}), name, h('span', {class: 'help', text: 'Pick a starting point. You can change the markets and every block after.'})]),
    cards, files || h('div'),
  ]));
  modal.onclick = (e) => { if (e.target === modal) close(); };
}

// ------------------------------------------------------------------ jobs: fetch and run
async function refreshStatus() {
  if (!live() || !S.doc) return;
  try { S.status = await api(`/api/status?path=${encodeURIComponent(S.doc.path)}`); } catch (e) { S.status = null; }
  renderChips(); renderActions();
}
async function fetchData() {
  if (!S.doc) return;
  await save();
  try { watch(await api('/api/fetch', {path: S.doc.path})); } catch (e) { toast(e.message, 5000); }
}
async function runTest() {
  if (!S.doc) return;
  if (S.dirty) await save();
  if ((S.doc.errors || []).length) { select(null); toast('Fix the problems listed on the right first', 4000); return; }
  if (S.status && !S.status.ready) { toast('No market data yet: fetching first'); await fetchData(); return; }
  try { watch(await api('/api/runjob', {path: S.doc.path})); } catch (e) { toast(e.message, 5000); }
}
function watch(job) {
  S.job = job;
  renderActions();
  const canvas = $('#canvas');
  let line = $('.jobline', canvas), bar = $('.progress', canvas);
  if (!line) { line = h('div', {class: 'jobline'}, [h('div', {class: 'spin'}), h('span')]); canvas.append(line); }
  if (!bar) { bar = h('div', {class: 'progress'}, [h('i')]); canvas.append(bar); }
  if (job.kind === 'run') canvas.classList.add('running');
  const tick = async () => {
    let j;
    try { j = await api(`/api/job?id=${job.id}`); } catch (e) { j = {...job, state: 'failed', error: e.message}; }
    S.job = j;
    const p = j.progress;
    $('span', line).textContent = j.kind === 'run'
      ? (p ? `Running: ${p.i.toLocaleString()} of ${p.n.toLocaleString()} decision times (${p.t})` : (j.lines.slice(-1)[0] || 'Starting').replace(/^\S+\s+/, ''))
      : (j.lines.slice(-1)[0] || 'Fetching').replace(/^\S+\s+/, '');
    $('i', bar).style.width = p ? `${Math.round((100 * p.i) / p.n)}%` : j.kind === 'fetch' ? '30%' : '6%';
    if (j.state === 'running') { setTimeout(tick, 900); return; }
    line.remove(); bar.remove(); canvas.classList.remove('running');
    renderActions();
    if (j.state === 'failed') { toast(`${j.kind === 'run' ? 'Run' : 'Fetch'} failed: ${j.error}`, 8000); return; }
    if (j.kind === 'fetch') { toast(j.result?.skipped?.length ? `Data ready (${j.result.skipped.length} blind windows skipped)` : 'Data ready'); refreshStatus(); }
    if (j.kind === 'run') {
      await loadRun(j.result.dir);
      try { const d = await api(`/api/graph?path=${encodeURIComponent(S.doc.path)}`); S.doc.runs = d.runs; } catch (e) { /* keep going */ }
      if (!S.sel) renderInspector();
    }
  };
  setTimeout(tick, 600);
}
async function loadRun(dir) {
  try {
    S.run = await api(`/api/run?dir=${encodeURIComponent(dir)}`);
    S.showResults = true; S.tab = 'overview';
    renderNodes(); renderResults(); renderInspector(); renderSaveState();
  } catch (e) { toast('Could not open that run: ' + e.message, 5000); }
}

// ------------------------------------------------------------------ results
function verdictWords(v) {
  if (!v) return 'not enough data';
  return v === 'better than the bar' ? 'better than the bar' : v === 'worse than the bar' ? 'worse than the bar' : v;
}
function renderResults() {
  const el = $('#results');
  const stage = $('#stage');
  if (!S.run || !S.showResults) { el.hidden = true; stage.classList.remove('with-results'); return; }
  el.hidden = false;
  stage.classList.add('with-results');
  el.innerHTML = '';
  const card = S.run.card || {}, meta = S.run.meta || {};
  const tabs = [['overview', 'Overview'], ['money', 'Money'], ['calibration', 'Calibration'], ['fills', 'Fills'], ['notes', 'Notes']];
  const bar = h('div', {class: 'res-bar'}, [
    ...tabs.map(([k, l]) => h('button', {class: 'tab' + (S.tab === k ? ' on' : ''), text: l, onclick: () => { S.tab = k; renderResults(); }})),
    h('div', {class: 'spacer'}),
    h('span', {class: 'res-meta', text: `${(meta.events_scored || 0).toLocaleString()} events scored · ${(meta.decision_times || 0).toLocaleString()} decision times · run ${meta.run_id || ''}`}),
    live() ? h('button', {class: 'btn quiet small', 'aria-label': 'Hide results', onclick: () => { S.showResults = false; renderResults(); }, html: svgIcon(I.x)}) : null,
  ]);
  const body = h('div', {class: 'res-body'});
  el.append(bar, body);
  if (meta.pending_tasks) body.append(h('div', {class: 'banner', html: `<b>${meta.pending_tasks} AI reasoning tasks are waiting for answers.</b>&nbsp;Ask Claude to answer them (the windtunnel skill knows how), then run again. Until then the AI analyst's rows are empty.`}));
  ({overview: overviewTab, money: moneyTab, calibration: calibrationTab, fills: fillsTab, notes: notesTab})[S.tab](body, card, meta);
}
function barBox(card) {
  const b = card.bar || {};
  const box = h('div', {class: 'box'}, [h('h4', {text: 'The bar'})]);
  if (!b.text) { box.append(h('p', {class: 'sub', style: {marginTop: 0}, text: 'No success bar was written for this strategy.'})); return box; }
  const cls = b.passed === true ? 'pass' : b.passed === false ? 'fail' : 'none';
  box.append(h('span', {class: `stamp ${cls}`, text: b.passed === true ? 'Passed' : b.passed === false ? 'Failed' : 'No result'}));
  box.append(h('p', {class: 'verdict', text: b.text}));
  if (b.value !== undefined && b.value !== null) {
    const f = b.metric === 'pnl' ? (v) => fmtUSD(v) : b.metric === 'clv' ? (v) => sgn(v, 1) + '¢' : (v) => sgn(v, 4);
    const per = b.metric === 'pnl' ? ' a trading day' : b.metric === 'clv' ? ' a contract' : '';
    box.append(h('p', {class: 'sub', html: `Measured <span class="mono">${f(b.value)}</span>${per}, 95% interval <span class="mono">${f(b.lo)}</span> to <span class="mono">${f(b.hi)}</span>.`}));
  }
  else if (b.why) box.append(h('p', {class: 'sub', text: b.why}));
  box.append(h('p', {class: 'sub', text: b.registered ? `Written down before this run${b.experiment ? ` (experiment ${b.experiment})` : ''}.` : 'Not registered before the run, so it is graded for reference only.'}));
  return box;
}
function probesBox(card) {
  const box = h('div', {class: 'box'}, [h('h4', {text: 'Each forecast against the bar'})]);
  const rows = Object.entries(card.probes || {}).filter(([k, p]) => k !== card.baseline && p.vs_baseline?.logloss);
  if (!rows.length) { box.append(h('p', {class: 'sub', style: {marginTop: 0}, text: card.baseline ? 'No forecasts to compare yet.' : 'Pick a bar under Scoring to compare forecasts.'})); return box; }
  const fig = h('div', {class: 'fig'});
  box.append(fig, h('p', {class: 'sub', text: 'Log score per outcome minus the bar’s: left of the line is better. Bars are 95% intervals from resampled weeks; a forecast beats the bar only when its whole bar sits left of the line.'}));
  const draw = () => {
    const W = fig.clientWidth || 520, rowH = 44, top = 26, H = top + rows.length * rowH + 8;
    const labW = Math.min(150, W * 0.28), valW = W < 520 ? 0 : 190, x0 = labW + 10, x1 = W - valW - 10;
    const ext = Math.max(...rows.flatMap(([, p]) => [Math.abs(p.vs_baseline.logloss.lo ?? 0), Math.abs(p.vs_baseline.logloss.hi ?? 0), Math.abs(p.vs_baseline.logloss.diff ?? 0)]), 1e-3) * 1.15;
    const X = (v) => x0 + ((v + ext) / (2 * ext)) * (x1 - x0);
    let s = `<svg viewBox="0 0 ${W} ${H}" height="${H}"><line class="axis" x1="${X(0)}" x2="${X(0)}" y1="${top - 8}" y2="${H - 4}" stroke-dasharray="3 3"/>`;
    s += `<text x="${X(0)}" y="12" text-anchor="middle" font-weight="600">the bar</text><text x="${x0}" y="12">← better</text><text x="${x1}" y="12" text-anchor="end">worse →</text>`;
    rows.forEach(([name, p], i) => {
      const v = p.vs_baseline.logloss, y = top + i * rowH + rowH / 2;
      const col = p.vs_baseline.verdict?.startsWith('better') ? 'var(--pass)' : p.vs_baseline.verdict?.startsWith('worse') ? 'var(--fail)' : 'var(--ink-2)';
      s += `<text x="${labW}" y="${y + 4}" text-anchor="end" font-weight="500" fill="var(--ink)">${esc(name)}</text>`;
      s += `<line x1="${X(Math.max(-ext, v.lo ?? v.diff))}" x2="${X(Math.min(ext, v.hi ?? v.diff))}" y1="${y}" y2="${y}" stroke="${col}" stroke-width="6" stroke-linecap="round" opacity=".28"/>`;
      s += `<circle cx="${X(v.diff)}" cy="${y}" r="6" fill="${col}"/>`;
      if (valW) s += `<text x="${W - valW + 4}" y="${y - 2}" fill="var(--ink)">${sgn(v.diff)}  <tspan fill="var(--ink-3)">(${sgn(v.lo)} to ${sgn(v.hi)})</tspan></text><text x="${W - valW + 4}" y="${y + 14}" fill="${col}" font-size="11.5">${esc(verdictWords(p.vs_baseline.verdict))}</text>`;
    });
    fig.innerHTML = s + '</svg>';
  };
  new ResizeObserver(draw).observe(fig);
  return box;
}
function moneyBox(card, full) {
  const t = card.trading || {};
  const box = h('div', {class: 'box'}, [h('h4', {text: 'Money'})]);
  if (t.counts_only) { box.append(h('p', {class: 'money', text: `${(t.filled_orders || 0).toLocaleString()} orders filled. Money is hidden until this practice window's scoring date.`})); return box; }
  if (!t.filled_orders) {
    const entries = Object.values(S.g?.nodes || {}).some((n) => /^(decide|exit)\./.test(n.block));
    box.append(h('p', {class: 'sub', style: {marginTop: 0}, text: t.orders ? `${t.orders} orders, none filled.` : entries ? 'No orders: the entry rules never fired in this window. Loosen them (a smaller margin, a wider price band) or check the gates in front.' : 'This strategy only scores forecasts. Add an entry block (Buy at the ask, Rest a bid) to trade.'}));
    return box;
  }
  const cls = t.pnl >= 0 ? 'pos' : 'neg';
  box.append(h('p', {class: 'money', html: `<span class="pnl ${cls}">${fmtUSD(t.pnl)}</span> on ${fmtUSD(t.spent, false)} spent <span class="sub">(${pct(t.roi)})</span><br>${t.filled_orders.toLocaleString()} filled orders${t.sells ? `, ${t.sells} sells` : ''}, ${fmtUSD(t.fees, false)} in fees. Worst day ${fmtUSD(t.worst_day)}, deepest drop ${fmtUSD(-Math.abs(t.max_drawdown || 0))}.`}));
  if (t.clv_cents) box.append(h('p', {class: 'sub', html: `Against the closing price: <b class="mono">${sgn(t.clv_cents.mean, 1)}¢</b> a contract (interval ${sgn(t.clv_cents.lo, 1)} to ${sgn(t.clv_cents.hi, 1)}¢). Positive means you paid less than where the market closed.`}));
  if (t.daily_pnl) box.append(h('p', {class: 'sub', html: `Per trading day ${fmtUSD(t.daily_pnl.mean)} (interval ${fmtUSD(t.daily_pnl.lo)} to ${fmtUSD(t.daily_pnl.hi)}). Fills are cut to ${Math.round((t.discount || 0.69) * 100)}% of what the replay counted; treat replay dollars as good to about ±20% (${fmtUSD(t.replay_band, false)} here).`}));
  const fig = h('div', {class: 'fig', style: {marginTop: '10px'}});
  box.append(fig);
  const daily = t.daily || [];
  const draw = () => {
    if (!daily.length) return;
    const W = fig.clientWidth || 480, H = full ? 240 : 150, l = 58, r = 8, tp = 10, b = 22;
    let eq = 0; const pts = daily.map((d) => (eq += d.pnl));
    const lo = Math.min(0, ...pts), hi = Math.max(0, ...pts), span = hi - lo || 1;
    const X = (i) => l + (i / Math.max(daily.length - 1, 1)) * (W - l - r), Y = (v) => tp + (1 - (v - lo) / span) * (H - tp - b);
    let peak = -Infinity, dd = '';
    pts.forEach((v, i) => { peak = Math.max(peak, v); if (peak > v) dd += `<line x1="${X(i)}" x2="${X(i)}" y1="${Y(peak)}" y2="${Y(v)}" stroke="var(--fail)" stroke-opacity=".14" stroke-width="${Math.max(1.5, (W - l - r) / daily.length)}"/>`; });
    const path = pts.map((v, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join('');
    const last = pts[pts.length - 1];
    fig.innerHTML = `<svg viewBox="0 0 ${W} ${H}" height="${H}">${dd}<line class="grid" x1="${l}" x2="${W - r}" y1="${Y(0)}" y2="${Y(0)}"/>` +
      `<text x="${l - 6}" y="${Y(hi) + 4}" text-anchor="end">${fmtUSD(hi)}</text><text x="${l - 6}" y="${Y(0) + 4}" text-anchor="end">$0</text>` + (lo < 0 ? `<text x="${l - 6}" y="${Y(lo) + 4}" text-anchor="end">${fmtUSD(lo)}</text>` : '') +
      `<path d="${path}" fill="none" stroke="${last >= 0 ? 'var(--pass)' : 'var(--fail)'}" stroke-width="2"/>` +
      `<text x="${l}" y="${H - 4}">${fmtDate(daily[0].date)}</text><text x="${W - r}" y="${H - 4}" text-anchor="end">${fmtDate(daily[daily.length - 1].date)}</text></svg>`;
  };
  new ResizeObserver(draw).observe(fig);
  return box;
}
function byDecisionTable(card) {
  const rows = [];
  for (const [name, p] of Object.entries(card.probes || {})) for (const r of p.vs_baseline?.by_decision || []) rows.push([name, r]);
  if (rows.length < 2) return null;
  const tb = h('table', {class: 't'}, [h('tr', {}, ['Forecast', 'Decides', 'Verdict', 'Difference', '95% interval', 'Outcomes'].map((x, i) => h('th', {class: i >= 3 ? 'num' : '', text: x})))]);
  for (const [name, r] of rows) {
    const col = r.verdict?.startsWith('better') ? 'pos' : r.verdict?.startsWith('worse') ? 'neg' : '';
    tb.append(h('tr', {}, [h('td', {text: name}), h('td', {class: 'mono', text: r.decision}), h('td', {class: col, text: verdictWords(r.verdict)}), h('td', {class: 'num mono', text: sgn(r.diff)}), h('td', {class: 'num mono', text: `${sgn(r.lo)} to ${sgn(r.hi)}`}), h('td', {class: 'num', text: r.events})]));
  }
  return h('div', {class: 'box', style: {marginTop: '18px'}}, [h('h4', {text: 'By decision time'}), h('div', {class: 'tscroll'}, [tb]), h('p', {class: 'sub', text: 'The bar is fit per decision time, so each one is judged on its own.'})]);
}
function overviewTab(body, card) {
  body.append(h('div', {class: 'res-grid'}, [h('div', {style: {display: 'grid', gap: '18px', alignContent: 'start'}}, [barBox(card), probesBox(card)]), moneyBox(card, false)]));
  const t = byDecisionTable(card);
  if (t) body.append(t);
}
function moneyTab(body, card) {
  body.append(moneyBox(card, true));
  const by = (card.trading || {}).by_style_money || [];
  if (by.length) {
    const tb = h('table', {class: 't'}, [h('tr', {}, ['Action', 'How', 'Side', 'Fills', 'Spent', 'Profit'].map((x, i) => h('th', {class: i >= 3 ? 'num' : '', text: x})))]);
    for (const r of by) tb.append(h('tr', {}, [h('td', {text: r.action || 'buy'}), h('td', {text: r.style === 'make' ? 'resting bid' : 'at the price'}), h('td', {text: r.side}), h('td', {class: 'num', text: r.fills}), h('td', {class: 'num', text: fmtUSD(r.spent, false)}), h('td', {class: 'num ' + (r.pnl >= 0 ? 'pos' : 'neg'), text: fmtUSD(r.pnl)})]));
    body.append(h('div', {class: 'box', style: {marginTop: '18px'}}, [h('h4', {text: 'By kind of order'}), tb]));
  }
}
function calibrationTab(body, card) {
  const grid = h('div', {class: 'calgrid'});
  for (const [name, p] of Object.entries(card.probes || {})) {
    if (!p.calibration?.length) continue;
    const S_ = 172, pad = 24;
    const X = (v) => pad + v * (S_ - pad - 6), Y = (v) => S_ - pad - v * (S_ - pad - 6);
    const maxn = Math.max(...p.calibration.map((c) => c.n));
    let s = `<svg viewBox="0 0 ${S_} ${S_}"><rect x="${pad}" y="6" width="${S_ - pad - 6}" height="${S_ - pad - 6}" fill="var(--panel-2)"/><line x1="${X(0)}" y1="${Y(0)}" x2="${X(1)}" y2="${Y(1)}" stroke="var(--line-2)" stroke-dasharray="3 3"/>`;
    s += `<path d="${p.calibration.map((c, i) => `${i ? 'L' : 'M'}${X(c.p)},${Y(c.freq)}`).join('')}" fill="none" stroke="var(--c-belief)" stroke-width="1.6"/>`;
    for (const c of p.calibration) s += `<circle cx="${X(c.p)}" cy="${Y(c.freq)}" r="${2 + 4 * Math.sqrt(c.n / maxn)}" fill="var(--c-belief)"><title>said ${pct(c.p)}, happened ${pct(c.freq)} (${c.n})</title></circle>`;
    s += `<text x="${pad}" y="${S_ - 8}">0</text><text x="${S_ - 6}" y="${S_ - 8}" text-anchor="end">100%</text><text x="${pad - 4}" y="14" text-anchor="end">1</text></svg>`;
    grid.append(h('figure', {}, [h('div', {class: 'fig', html: s}), h('figcaption', {text: name})]));
  }
  body.append(h('div', {class: 'box'}, [h('h4', {text: 'Does "70%" mean 70%?'}), h('p', {class: 'sub', style: {marginTop: 0}, text: 'Each dot: outcomes given about that chance (across), and how often they happened (up). On the dashed line is honest. Dot size is how many.'}), grid]));
}
function fillsTab(body) {
  const f = S.run.fills || [];
  if (!f.length) { body.append(h('p', {class: 'sub', text: 'No fills.'})); return; }
  const money = f[0].pnl !== undefined;
  const tb = h('table', {class: 't'}, [h('tr', {}, ['Decided (UTC)', 'Market', 'Action', 'Price', 'Filled', 'Fair', 'Vs close', ...(money ? ['Profit'] : []), 'Why'].map((x, i) => h('th', {class: i >= 3 && i <= 7 ? 'num' : '', text: x})))]);
  for (const r of f) tb.append(h('tr', {}, [h('td', {class: 'mono', text: r.t}), h('td', {class: 'mono', text: r.ticker}), h('td', {text: `${r.action || 'buy'} ${r.side}${r.style === 'make' ? ' (bid)' : ''}`}),
    h('td', {class: 'num mono', text: r.price?.toFixed(2)}), h('td', {class: 'num mono', text: r.filled?.toFixed(1)}), h('td', {class: 'num mono', text: r.fair === null || r.fair === undefined ? '' : r.fair.toFixed(2)}),
    h('td', {class: 'num mono', text: r.clv === null || r.clv === undefined ? '' : sgn(r.clv * 100, 1) + '¢'}), ...(money ? [h('td', {class: 'num mono ' + ((r.pnl || 0) >= 0 ? 'pos' : 'neg'), text: fmtUSD(r.pnl)})] : []), h('td', {style: {color: 'var(--ink-2)'}, text: r.reason || ''})]));
  body.append(h('div', {class: 'box'}, [h('h4', {text: `The latest ${f.length} fills`}), h('div', {class: 'tscroll'}, [tb])]));
}
function notesTab(body, card, meta) {
  const kv = h('dl', {class: 'kv'});
  const add = (k, v) => kv.append(h('dt', {text: k}), h('dd', {text: v ?? ''}));
  add('Markets', meta.markets); add('Decides', meta.clock); add('Window', meta.window ? `${meta.window.start} to ${meta.window.end} (${meta.window.warmup_days} warm-up days)` : '');
  add('Variants tried on this window', card.variants_tried); add('Graph', meta.graph_hash); add('Seconds', meta.seconds); add('Wind Tunnel', meta.windtunnel);
  body.append(h('div', {class: 'res-grid'}, [h('div', {class: 'box'}, [h('h4', {text: 'This run'}), kv]),
    h('div', {class: 'box'}, [h('h4', {text: 'Notes'}), (meta.warnings || []).length ? h('ul', {style: {margin: 0, paddingLeft: '18px'}}, meta.warnings.map((w) => h('li', {class: 'sub', style: {marginTop: '4px'}, text: w}))) : h('p', {class: 'sub', style: {marginTop: 0}, text: 'Nothing unusual.'}),
      h('p', {class: 'sub', text: 'Outcomes reach blocks only after settlement, evidence is refused if it was not public at decision time, and warm-up days train models but are never scored or traded.'})])]));
}

// ------------------------------------------------------------------ empty state and boot
function renderEmpty() {
  const el = $('#empty');
  const has = S.g && Object.keys(S.g.nodes || {}).length;
  el.hidden = !!has;
  if (has) return;
  el.innerHTML = '';
  const g = h('div', {class: 'gallery'}, [h('h1', {text: 'Build a strategy, then test it before it flies'}),
    h('p', {text: 'Start from one of these. Each works on any Kalshi or Polymarket market; change the markets and the blocks after.'})]);
  const cards = h('div', {class: 'cards'});
  for (const r of S.recipes.filter((x) => !x.pack)) cards.append(h('button', {class: 'tcard', onclick: async () => { try { openDoc(await api('/api/new', {recipe: r.id, name: r.id})); } catch (e) { toast(e.message); } }}, [h('b', {text: r.name}), h('span', {text: r.description}), h('small', {text: `${r.nodes} blocks`})]));
  g.append(cards);
  el.append(g);
}
function togglePalette(show) {
  $('#app').classList.toggle('no-palette', !show);
  renderTools();
}
function renderTools() {
  const t = $('#canvasTools');
  t.innerHTML = '';
  let pb = $('.pal-open', $('#canvas'));
  if (live() && $('#app').classList.contains('no-palette')) {
    if (!pb) { pb = h('button', {class: 'btn small pal-open', onclick: () => togglePalette(true), html: svgIcon(I.plus) + 'Blocks'}); $('#canvas').append(pb); }
  } else pb?.remove();
  t.append(
    h('button', {class: 'tool', title: 'Zoom out', 'aria-label': 'Zoom out', onclick: () => { const r = $('#canvas').getBoundingClientRect(); zoomAt(r.left + r.width / 2, r.top + r.height / 2, 1 / 1.2); }, html: svgIcon(I.minus)}),
    h('button', {class: 'tool', title: 'Zoom in', 'aria-label': 'Zoom in', onclick: () => { const r = $('#canvas').getBoundingClientRect(); zoomAt(r.left + r.width / 2, r.top + r.height / 2, 1.2); }, html: svgIcon(I.plus)}),
    h('button', {class: 'tool', title: 'Show everything (F)', 'aria-label': 'Fit to screen', onclick: () => fit(true), html: svgIcon(I.fit)}),
  );
  if (S.run && !S.showResults) t.prepend(h('button', {class: 'btn small', onclick: () => { S.showResults = true; renderResults(); renderTools(); }, text: 'Show results'}));
  let lg = $('.legend', $('#canvas'));
  if (!lg) { lg = h('div', {class: 'legend'}); $('#canvas').append(lg); }
  lg.innerHTML = '';
  for (const [w, txt] of [['markets', 'markets'], ['evidence', 'evidence'], ['belief', 'belief'], ['orders', 'orders']]) lg.append(h('span', {style: {'--w': WIRE[w]}, text: txt}));
}
function renderAll(opts = {}) {
  if (S.g) autoLayout(S.g);
  const name = $('#docName');
  name.value = S.g?.name || '';
  name.readOnly = !live();
  renderNodes(); renderChips(); renderActions(); renderSaveState(); renderEmpty(); renderTools();
  if (!opts.keepInspector) renderInspector();
}
function openDoc(doc) {
  S.doc = doc; S.g = doc.graph; S.sel = null; S.undo = []; S.redo = []; S.dirty = false; S.run = null; S.showResults = false;
  if (live()) history.replaceState(null, '', `?path=${encodeURIComponent(doc.path)}`);
  renderAll(); renderResults();
  requestAnimationFrame(() => { fit(); });
  refreshStatus();
}
async function boot() {
  const app = $('#app');
  if (!live()) {
    app.classList.add('static');
    const b = BOOT;
    S.cat = b.catalog || []; S.K = Object.fromEntries(S.cat.map((c) => [c.kind, c]));
    S.doc = b.doc; S.g = b.doc?.graph; S.run = b.run; S.showResults = !!b.run;
    bindCanvas(); renderAll(); renderResults();
    requestAnimationFrame(fit);
    window.addEventListener('resize', debounce(fit, 200));
    return;
  }
  try {
    const p = new URLSearchParams(location.search).get('path');
    const b = await api('/api/boot' + (p ? `?path=${encodeURIComponent(p)}` : ''));
    S.cat = b.catalog; S.K = Object.fromEntries(S.cat.map((c) => [c.kind, c]));
    S.recipes = b.recipes; S.graphs = b.graphs; S.categories = b.categories; S.clockKinds = b.clock_kinds; S.wires = b.wires;
    renderPalette(); bindCanvas();
    $('#docName').addEventListener('change', (e) => edit((g) => { g.name = e.target.value; }, {keepInspector: true}));
    if (b.doc) openDoc(b.doc);
    else if (b.graphs.length) openDoc(await api(`/api/graph?path=${encodeURIComponent(b.graphs[0].path)}`));
    else { S.g = null; renderAll(); renderEmpty(); $('#empty').hidden = false; }
  } catch (e) {
    $('#canvas').append(h('div', {class: 'empty'}, [h('div', {class: 'gallery'}, [h('h1', {text: 'The studio could not start'}), h('p', {text: e.message})])]));
  }
  window.addEventListener('beforeunload', (e) => { if (S.dirty) { save(); e.preventDefault(); } });
  setInterval(watchFile, 2500);
}
async function watchFile() {
  // the graph is a plain file: when Claude (or an editor) changes it, show the change here
  if (!live() || !S.doc || S.dirty || S.saving || S.drag || document.hidden) return;
  try {
    const d = await api(`/api/graph?path=${encodeURIComponent(S.doc.path)}`);
    if (d.mtime && S.doc.mtime && d.mtime > S.doc.mtime + 0.01) {
      const sel = S.sel, view = {...S.view}, run = S.run, show = S.showResults;
      S.doc = d; S.g = d.graph; S.run = run; S.showResults = show;
      S.sel = sel?.type === 'node' && S.g.nodes[sel.id] ? sel : null;
      renderAll(); renderResults(); S.view = view; applyView();
      toast('Updated from the file');
      refreshStatus();
    }
  } catch (e) { /* the server may be restarting */ }
}
boot();
})();

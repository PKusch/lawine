/* Lawine front end: reads data/forecast.json and data/regions.geojson. */
const COLORS = { 1: '#ccff66', 2: '#ffff00', 3: '#ff9900', 4: '#ff0000', 5: '#7a0014' };
const PROBLEM = {
  new_snow: 'new snow', wind_slab: 'wind slab', wet_snow: 'wet snow', old_snow: 'weak old snow',
  persistent_weak_layers: 'weak old snow', gliding_snow: 'gliding snow', cornices: 'cornices',
  no_distinct_avalanche_problem: 'no single problem', favourable_situation: 'favourable',
};
/* What each level means, in our own words after the European Avalanche Danger Scale (avalanches.org). */
const MEANING = {
  1: 'The snow holds together well on most slopes. Setting off an avalanche usually takes a heavy load, such as a group close together, in a few very steep places.',
  2: 'On some steep slopes the snow holds together only moderately well. It mostly takes a heavy load, such as a group close together, to set off an avalanche.',
  3: 'On many steep slopes the snow is weakly bonded. One careful skier can be enough to set off an avalanche.',
  4: 'On most steep slopes the snow is weakly bonded. One careful skier is likely to set off an avalanche, and large ones can come down by themselves.',
  5: 'The snow is unstable almost everywhere. Very large avalanches come down by themselves and can reach gentler ground.',
};
const state = { day: 0, tab: 'pistes', hour: -1, province: '', q: '', routes: true, sel: null, shown: 150, me: null };
let TODAY = Lib.todayInAustria();
const CALM = matchMedia('(prefers-reduced-motion: reduce)');          // no map flights for readers who asked for less motion
let D, map, regionLayer, markerLayer, regionById = {};

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const hh = (h) => String(h).padStart(2, '0') + ':00';
const win = (w) => (w ? `${hh(w[0])} to ${hh(w[1] % 24 === 0 ? 24 : w[1])}` : 'all day');
const chip = (l) => `<span class="chip l${l}" title="danger level ${l} of 5: ${esc(D.level_names[l])}">${l}</span>`;

function dayLabel(iso) {
  const d = new Date(iso + 'T12:00:00');
  const dm = d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
  return Lib.dayName(iso, TODAY) + ', ' + dm;
}

function daySource(i) {
  const n = D.regions.filter((r) => r.days[i].source === 'official').length;
  if (n === D.regions.length) return 'official level';
  if (n === 0) return 'model outlook';
  return `official in ${n} of ${D.regions.length}`;
}

function renderDays() {
  $('#days').innerHTML = D.dates.map((d, i) =>
    `<button data-day="${i}" class="${i === state.day ? 'on' : ''}" aria-pressed="${i === state.day}">${dayLabel(d)}<small>${daySource(i)}</small></button>`).join('');
}

/* The region's level the day before the one shown. */
function levelBefore(r) { return state.day ? r.days[state.day - 1].level : r.yesterday; }

function regionStyle(f) {
  const r = regionById[f.properties.id];
  if (!r) return { fillColor: '#8a949e', fillOpacity: 0.35, color: '#55606b', weight: 0.6 };
  const d = r.days[state.day];
  let op = 0.62;
  if (state.hour >= 0) {
    const top = Math.max(...d.curve, 0.01);
    op = 0.12 + 0.72 * (d.curve[state.hour] / top);
  }
  const sel = state.sel && state.sel.r === r.id;
  return { fillColor: COLORS[d.level], fillOpacity: op, color: sel ? '#16202a' : '#55606b', weight: sel ? 2.5 : 0.6,
    dashArray: d.source === 'model' ? '4 3' : null };
}

function renderMap() {
  regionLayer.setStyle(regionStyle);
  markerLayer.clearLayers();
  if (state.tab === 'pistes' || state.tab === 'peaks') {
    items().slice(0, 40).forEach((it, i) => {
      const m = L.circleMarker([it.lat, it.lon], { radius: 4 + it.d[state.day].i / 14, color: '#16202a', weight: 1.5,
        fillColor: '#fff', fillOpacity: 0.95 });
      m.bindTooltip(`${i + 1}. ${esc(it.n)}: exposure ${it.d[state.day].i} of 100`);
      m.on('click', () => select(it));
      markerLayer.addLayer(m);
    });
  }
  if (state.me) {
    markerLayer.addLayer(L.circleMarker([state.me.lat, state.me.lon], { radius: 7, color: '#fff', weight: 2, fillColor: '#0b5cab', fillOpacity: 1 }).bindTooltip('You are here'));
  }
  if (map.getZoom() >= 8.5) {                                         // numbers, for readers who cannot tell the colours apart
    D.regions.forEach((r) => markerLayer.addLayer(L.marker([r.lat, r.lon], { interactive: false, keyboard: false, zIndexOffset: -1000,
      icon: L.divIcon({ className: 'lv', html: String(r.days[state.day].level), iconSize: [22, 22] }) })));
  }
  if (state.sel && state.sel.lat) {
    markerLayer.addLayer(L.circleMarker([state.sel.lat, state.sel.lon], { radius: 9, color: '#0b5cab', weight: 3, fillOpacity: 0 }));
  }
}

function items() {
  const src = state.tab === 'peaks' ? D.peaks : D.pistes;
  return src.filter((it) => {
    const r = regionById[it.r];
    if (state.province && r.province !== state.province) return false;
    if (state.tab === 'pistes' && !state.routes && it.route) return false;
    if (state.me && Lib.km(state.me, it) > 15) return false;
    return Lib.matches(state.q, it.n, it.a, r.name);
  }).sort((a, b) => b.d[state.day].i - a.d[state.day].i || b.ha - a.ha);
}

/* An empty list says which filters are on and offers to clear them. */
function nothing() {
  const places = state.tab !== 'regions';
  const text = Lib.nothingText({ q: state.q, province: state.province, near: places && state.me, noRoutes: state.tab === 'pistes' && !state.routes });
  return `<li class="empty">${esc(text)}<br><button class="copy clear">Show everything again</button></li>`;
}

/* Remember the chosen province in this browser only. Some browsers forbid it; then nothing is kept. */
function keepProvince(name) { try { localStorage.setItem('province', name); } catch { /* not allowed */ } }
function keptProvince() { try { return localStorage.getItem('province') || ''; } catch { return ''; } }

function clearFilters() {
  state.q = $('#search').value = '';
  state.province = $('#province').value = '';
  keepProvince('');
  state.routes = $('#routes').checked = true;
  if (state.me) nearMe(); else renderAll();
  showProvince();
}

function renderList() {
  const list = $('#list');
  $('#about').hidden = state.tab !== 'about';
  list.hidden = state.tab === 'about';
  $('#filters').hidden = state.tab === 'about';
  $('#routes-wrap').hidden = state.tab !== 'pistes';
  $('#near-wrap').hidden = state.tab !== 'pistes' && state.tab !== 'peaks';
  const pistes = state.tab === 'pistes';                             // only pistes belong to a ski area
  $('#search').placeholder = pistes ? 'Run or ski area' : state.tab === 'peaks' ? 'Summit or region' : 'Region';
  if (pistes) $('#search').setAttribute('list', 'areas'); else $('#search').removeAttribute('list');
  $('#count').hidden = state.tab === 'about';
  if (state.tab === 'about') return renderAbout();
  if (state.tab === 'regions') {
    const rs = D.regions.filter((r) => (!state.province || r.province === state.province) && Lib.matches(state.q, r.name))
      .sort((a, b) => b.days[state.day].level - a.days[state.day].level || Math.max(...b.days[state.day].curve) - Math.max(...a.days[state.day].curve));
    $('#count').textContent = Lib.countText(rs.length, 'regions') + (rs.length > 1 ? `. Level ${Lib.mixText(rs.map((r) => r.days[state.day].level))}.` : '');
    list.innerHTML = rs.map((r, i) => {
      const d = r.days[state.day];
      return `<li tabindex="0" data-region="${esc(r.id)}" class="${state.sel === r ? 'sel' : ''}"><span class="rank">${i + 1}</span><div><div class="nm">${esc(r.name)}</div>
        <div class="sub">${esc(r.province)} · ${esc(PROBLEM[d.main] || d.main)}</div>
        ${Lib.byHeight(d.ratings).length ? `<div class="when">Level ${esc(Lib.levelText(d))}</div>` : ''}
        <div class="when">${[Lib.changeText(levelBefore(r), d.level)].filter(Boolean).map((t) => `<b>${t}</b> · `).join('')}Most critical ${win(d.window)}${d.window ? ' (estimate)' : ''}${d.halves ? ` · ${chip(d.halves[0])} morning, ${chip(d.halves[1])} afternoon` : ''}</div></div>
        <div class="idx">${chip(d.level)}${d.source === 'model' ? '<span class="tag">model</span>' : ''}</div></li>`;
    }).join('') || nothing();
    return;
  }
  const all = items(), its = all.slice(0, state.shown);
  $('#count').textContent = Lib.countText(all.length, state.tab);
  list.innerHTML = its.map((it, i) => {
    const d = it.d[state.day], r = regionById[it.r], rd = r.days[state.day];
    const level = (state.tab === 'peaks' && Lib.levelAt(rd.ratings, it.ele)) || rd.level;
    const where = state.tab === 'peaks' ? `${it.ele} m · ${esc(r.name)}` : `${esc(it.a || r.name)} · ${it.top} to ${it.bot} m`;
    return `<li tabindex="0" data-i="${i}" class="${state.sel === it ? 'sel' : ''}"><span class="rank">${i + 1}</span><div>
      <div class="nm">${esc(it.n)}${it.route ? '<span class="tag">ski route</span>' : ''}</div>
      <div class="sub">${where}${state.me ? ` · ${Lib.awayText(state.me, it)}` : ''}</div>
      <div class="when">${chip(level)} ${d.i ? `most exposed ${win(d.w)}${d.w ? ' (estimate)' : ''}` : it.ha ? 'little loaded steep ground' : 'no steep ground on the height map'}</div></div>
      <div class="idx"><div class="num">${d.i}</div><div class="bar"><i style="width:${d.i}%"></i></div></div></li>`;
  }).join('') || nothing();
  if (all.length > its.length) list.innerHTML += `<li tabindex="0" class="more">Showing ${its.length} of ${all.length.toLocaleString('en')}. Show 150 more</li>`;
  list._items = its;
}

function curveSvg(curve, w) {
  const W = 250, H = 70, top = Math.max(...curve, 0.01);
  const x = (h) => 4 + (h / 23) * (W - 8), y = (v) => H - 14 - (v / top) * (H - 22);
  const pts = curve.map((v, h) => `${x(h).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const band = w ? `<rect x="${x(w[0])}" y="4" width="${Math.max(3, x(Math.min(23, w[1])) - x(w[0]))}" height="${H - 18}" fill="#ffe3b0"/>` : '';
  const ticks = [0, 6, 12, 18, 23].map((h) => `<text x="${x(h)}" y="${H - 2}" font-size="9" text-anchor="${h === 0 ? 'start' : h === 23 ? 'end' : 'middle'}" fill="#5b6875">${h}</text>`).join('');
  const now = state.hour >= 0 ? `<line x1="${x(state.hour)}" x2="${x(state.hour)}" y1="4" y2="${H - 14}" stroke="#0b5cab"/>` : '';
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Exposure through the day">${band}
    <polyline points="${pts}" fill="none" stroke="#16202a" stroke-width="2"/>${now}${ticks}</svg>`;
}

function roseSvg(vals) {
  const c = 50, R = 36, names = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
  const wedge = (i, v) => {
    const a0 = ((i * 45 - 22.5 - 90) * Math.PI) / 180, a1 = ((i * 45 + 22.5 - 90) * Math.PI) / 180;
    const p = (a) => `${(c + R * Math.cos(a)).toFixed(1)},${(c + R * Math.sin(a)).toFixed(1)}`;
    return `<path d="M${c},${c} L${p(a0)} A${R},${R} 0 0 1 ${p(a1)} Z" fill="#16202a" fill-opacity="${(0.06 + 0.85 * v).toFixed(2)}" stroke="#fff"/>`;
  };
  const lab = [0, 2, 4, 6].map((i) => {
    const a = ((i * 45 - 90) * Math.PI) / 180;
    return `<text x="${c + 45 * Math.cos(a)}" y="${c + 45 * Math.sin(a) + 3}" font-size="9" text-anchor="middle" fill="#5b6875">${names[i]}</text>`;
  }).join('');
  return `<svg viewBox="0 0 100 100" width="100" role="img" aria-label="Slope directions most affected">${vals.map((v, i) => wedge(i, v)).join('')}${lab}</svg>`;
}

/* The five most exposed runs or summits of a region on the day shown. */
function topFive(r, tab) {
  const list = tab === 'peaks' ? D.peaks : D.pistes;
  const top = list.filter((p) => p.r === r.id && p.d[state.day].i).sort((a, b) => b.d[state.day].i - a.d[state.day].i).slice(0, 5);
  if (!top.length) return '';
  return `<p>Most exposed ${tab === 'peaks' ? 'summits' : 'runs'} here:</p><ul class="problems">${top.map((p) => `<li><button class="text" data-tab="${tab}" data-item="${list.indexOf(p)}">${esc(p.n)}</button> ${p.a ? `(${esc(p.a)}) ` : p.ele ? `(${p.ele} m) ` : ''}${p.d[state.day].i}</li>`).join('')}</ul>`;
}

function renderDetail() {
  const box = $('#detail');
  document.title = (state.sel ? state.sel.n || state.sel.name : 'Lawine') + (state.sel ? ' · Lawine' : ': avalanche outlook for Austria');
  if (!state.sel) { box.hidden = true; return; }
  const it = state.sel, r = regionById[it.r || it.id], d = r.days[state.day];
  const isRegion = !it.d;
  const own = isRegion ? null : it.d[state.day];
  const title = isRegion ? r.name : it.n;
  const sub = isRegion ? `${r.province} · warning region up to ${r.max_m} m`
    : it.ele ? `${it.ele} m · ${r.name}, ${r.province}`
      : `${it.a ? it.a + ' · ' : ''}${r.name} · ${it.top} to ${it.bot} m · ${(it.len / 1000).toFixed(1)} km`;
  const week = r.days.map((x, i) => `<button data-day="${i}" class="${x.source}${i === state.day ? ' on' : ''}" aria-pressed="${i === state.day}">${chip(x.level)}${dayLabel(D.dates[i]).split(',')[0]}${own ? `<br><b>${it.d[i].i}</b>` : ''}</button>`).join('');
  const official = d.source === 'official', last = r.days[state.day - 1];
  const expected = !official && last && last.source === 'official' ? Lib.expectedText(last.trend) : '';
  let text = '';
  if (!isRegion) {
    text = own.i
      ? `<p><b>Exposure ${own.i} of 100</b>, most exposed ${win(own.w)}${own.w ? ' (estimate)' : ''}. ${Lib.rankText(own.i, (it.ele ? D.peaks : D.pistes).map((x) => x.d[state.day].i), it.ele ? 'summits' : 'runs')} ${Lib.steepText(it.ha, own.i, !!it.ele)}</p>`
      : `<p><b>Exposure 0 of 100.</b> ${Lib.steepText(it.ha, 0, !!it.ele)}</p>`;
  }
  let scope = '';
  if (!isRegion && !it.ele) {
    scope = it.route
      ? '<div class="scope"><b>On this ski route:</b> it is marked but not groomed. The lift company protects it from avalanches or closes it. Only ski it when it is open, and stay on the marked line: a few metres to the side you are in open terrain, where the danger level applies in full.</div>'
      : '<div class="scope"><b>On this piste:</b> while it is open you are not in the danger shown here. The lift company has checked the slopes above it and made them safe. If it is closed, or you leave the marked edge, the danger level applies in full.</div>';
  } else if (it.ele) {
    scope = '<div class="scope"><b>On this mountain:</b> this is open terrain. The danger level applies in full.</div>';
    const here = Lib.levelAt(d.ratings, it.ele);
    if (here && here !== d.level) text += `<p>At the height of this summit the bulletin gives ${chip(here)}, not ${chip(d.level)}.</p>`;
  }
  box.hidden = false;
  box.innerHTML = `<button class="close" aria-label="Close">×</button><h2>${esc(title)}</h2><div class="sub">${esc(sub)}</div>
    <div class="week">${week}</div>${scope}${text}
    <p>${chip(d.level)} <b>${esc(D.level_names[d.level])}</b> in ${esc(r.name)} ${official ? `(official bulletin${d.published ? ', ' + Lib.publishedText(d.published) : ''})` : '(model outlook, no official bulletin for this day yet)'}${Lib.changeText(levelBefore(r), d.level) ? `, ${Lib.changeText(levelBefore(r), d.level).slice(2)} the day before` : ''}.
      Main problem: <b>${esc(PROBLEM[d.main] || d.main)}</b>. Weather that day: ${esc(d.why)}.</p>
    ${Lib.byHeight(d.ratings).length ? `<p>By height: ${Lib.heightLine(d.ratings, chip, esc)}.</p>` : ''}
    <p class="sub">Level ${d.level} means: ${MEANING[d.level]}</p>
    ${d.problems.length ? `<p>The bulletin warns of:</p><ul class="problems">${d.problems.map((p) => `<li><b>${esc(PROBLEM[p.type] || p.type)}</b> on ${esc(Lib.facingText(p.aspects))}, ${esc(Lib.heightText(p.lower, p.upper) + Lib.partOfDay(p.period))}</li>`).join('')}</ul>` : ''}
    ${d.halves ? `<p>The bulletin splits the day: ${chip(d.halves[0])} in the morning, ${chip(d.halves[1])} in the afternoon.</p>` : ''}
    ${Lib.trendText(d.trend) ? `<p>${Lib.trendText(d.trend)}</p>` : ''}
    ${expected ? `<p>${expected}</p>` : ''}
    ${d.highlights ? `<p class="sub">Official note: ${esc(d.highlights)}</p>` : ''}
    ${d.sim ? `<p class="sub">Snow layers (simulated): ${esc(d.sim)}</p>` : ''}
    <div class="charts"><figure><figcaption>Region through the day (hours). ${d.window ? `Shaded: most critical ${win(d.window)}` : 'About the same all day'}</figcaption>${curveSvg(d.curve, d.window)}<figcaption>Hours are worked out from the weather. Against real accidents they were no better than a coin toss.</figcaption></figure>
      <figure><figcaption>Slopes facing</figcaption>${roseSvg(d.aspects)}</figure></div>
    <p class="sub">Heights most affected: ${Lib.bandText(D.bands, d.bands)}. ${official && !isRegion && d.model_level !== d.level ? `The model alone would have said ${d.model_level}.` : ''}
      ${r.website ? `<a href="${esc(r.website)}" target="_blank" rel="noopener">Official bulletin, ${esc(r.provider)}</a>` : ''}</p>
    ${isRegion ? topFive(r, 'pistes') + topFive(r, 'peaks') : `<p><button class="copy to-region">See all of ${esc(r.name)}</button> <a class="sub" href="${Lib.osmLink(it)}" target="_blank" rel="noopener">Show on OpenStreetMap</a></p>`}
    <button class="copy link">Copy a link to this view</button> <button class="copy to-map">Show on the map</button>`;
}

/* Close the details. A keyboard reader goes back to the entry they came from. */
function closeDetail() {
  const inside = $('#detail').contains(document.activeElement), was = state.sel;
  state.sel = null; renderAll();
  if (!inside) return;
  const i = state.tab === 'regions' ? -1 : ($('#list')._items || []).indexOf(was);
  const li = i >= 0 ? $('#list').children[i] : $(`#list [data-region="${was.id}"]`);
  if (li) li.focus({ preventScroll: true });
}

function pct(v) { return (v * 100).toFixed(0) + '%'; }

/* How the outlooks shown on this page really turned out. */
function recordText(rec) {
  const rows = rec ? Object.entries(rec.by_lead_day) : [];
  if (!rows.length) return '';
  const days = Math.max(...rows.map(([, v]) => v.days));
  return `<h2>How this winter's outlooks turned out</h2>
    <p>One outlook a day is saved as published, never changed afterwards, and compared with the official level later. Started on ${Lib.longDate(rec.first)}.
      ${days < 20 ? `<b>Only ${days} day${days === 1 ? '' : 's'} so far: too few to judge.</b>` : ''} ${Lib.verdictText(rec.by_lead_day)}</p>
    <table><tr><th>Looking ahead</th><th>Model</th><th>Stays as last known</th><th>Model too low</th><th>Days</th></tr>
      ${rows.map(([k, v]) => `<tr><td>${k} day${k === '1' ? '' : 's'}</td><td>${pct(v.model)}</td><td>${pct(v.stays_the_same)}</td><td>${pct(v.too_low)}</td><td>${v.days}</td></tr>`).join('')}</table>`;
}

function accidentText(a) {
  if (!a) return '';
  const row = (name, s) => `<tr><td>${name}</td><td>${pct(s.score)}</td><td>${pct(s.low)} to ${pct(s.high)}</td><td>${s.n}</td></tr>`;
  return `<h2>Does it match real accidents?</h2>
    <p>Checked on accidents recorded at lawis.at from ${Lib.longDate(a.from)} to ${Lib.longDate(a.to)}. 50% is a coin toss, 100% is perfect.</p>
    <table><tr><th>Did Lawine mark it as worse than for other accidents?</th><th>Score</th><th>Range</th><th>Accidents</th></tr>
      ${row('The slope that slid', a.slope.app)}${row('The hour it happened', a.hour.app)}</table>
    <p>The slope picture is a little better than chance. <b>The time of day is not. Do not plan around the hours shown here.</b></p>`;
}

function renderAbout() {
  const m = D.metrics, nd = m.next_day;
  const row = (name, s) => `<tr><td>${name}</td><td>${pct(s.exact)}</td><td>${pct(s.within_one)}</td><td>${pct(s.too_low)}</td></tr>`;
  const lead = Object.entries(m.by_lead_day).map(([k, v]) =>
    `<tr><td>${k} day${k === '1' ? '' : 's'} ahead</td><td>${pct(v.model.exact)}</td><td>${pct(v.stays_the_same.exact)}</td><td>${pct(v.model.too_low)}</td></tr>`).join('');
  $('#about').innerHTML = `
    <h2>What you are looking at</h2>
    <ul>
      <li><b>Today and tomorrow:</b> the danger level is the official one from the seven Austrian avalanche warning services. Lawine never changes it. The page reads it live from the services when you open it. Where a bulletin gives two levels by height, the map is coloured by the higher one. The Regions list and the details give both, and the Mountains list uses the level at the summit's height.</li>
      <li><b>The days after:</b> no official bulletin exists yet, so the level comes from a model. It starts from the last official level and only moves it up or down when the weather makes a change likely. It learned from ${m.final_model_rows.toLocaleString('en')} past official ratings. Regions drawn with a dashed outline use the model.</li>
      <li><b>Snow layers:</b> a simple simulation replays the winter's weather day by day and looks for weak layers that later snowfalls have buried.</li>
      <li><b>Time of day:</b> worked out hour by hour from the forecast: fresh snow, wind moving snow onto sheltered slopes, rain, thaw and sun on each slope direction.</li>
      <li><b>Pistes and mountains:</b> a height map gives the steep ground (30° or more) above each run and around each summit. The exposure number (0 to 100) is high when a lot of that ground faces the directions and heights that are loaded that day.</li>
    </ul>
    <h2>What the danger levels mean</h2>
    <ul>${[1, 2, 3, 4, 5].map((l) => `<li>${chip(l)} <b>${esc(D.level_names[l])}:</b> ${MEANING[l]}</li>`).join('')}</ul>
    <p class="sub">In short, after the <a href="https://www.avalanches.org/education/avalanche-danger-scale-2/" target="_blank" rel="noopener">European Avalanche Danger Scale</a>. Steep means about 30° or more.</p>
    <h2>Does the danger apply on marked pistes?</h2>
    <ul>
      <li><b>Open, marked piste:</b> no. The danger levels describe ground outside marked and open pistes. The lift company checks the slopes above every piste each morning, sets off unstable snow on purpose, and closes the run if it cannot make it safe.</li>
      <li><b>Closed piste:</b> yes. A closed run has not been made safe. Treat it like off-piste.</li>
      <li><b>Ski route:</b> marked but not groomed. It is protected from avalanches or closed, but only on the marked line.</li>
      <li><b>Off-piste, even a few metres from the edge, and every summit:</b> yes, in full.</li>
    </ul>
    <p>So the exposure number for a piste does not mean "you may be buried here". It means: a lot of loaded steep ground sits above this run today, so expect closures and blasting, and do not leave it. No safety work is perfect: avalanches have reached open pistes, but it is rare.</p>
    <h2>How often the model is right</h2>
    <p>Checked on ${esc(m.tested_on)}, a winter the model had not seen (${m.test_rows.toLocaleString('en')} region-days). "Right" means it matched the official level.</p>
    <table><tr><th>Next-day level</th><th>Same level</th><th>Within one</th><th>Too low</th></tr>
      ${row('Lawine model', nd.model)}${row('Model on weather alone, no bulletin known', nd.weather_only_model)}
      ${row('Guess: same as yesterday', nd.stays_the_same)}${row('Guess: always the usual level', nd.always_most_common)}</table>
    <p>The official level changed on ${pct(m.days_when_level_changed.share)} of days. The model is careful: it caught the new level on ${pct(m.days_when_level_changed.model.exact)} of those days and otherwise kept yesterday's level. So for the next day it is barely better than "same as yesterday". Its gain is further ahead:</p>
    <table><tr><th>Looking ahead</th><th>Model</th><th>Same as today</th><th>Model too low</th></tr>${lead}</table>
    <p class="sub">The look-ahead test used the weather forecast issued close to each day, so real four-day forecasts will do somewhat worse than this table.</p>
    <p class="sub">Measured snow depth from ${'GeoSphere Austria'} stations, the weather model's snow depth and the snow-layer simulation were each tested by leaving them out. None of them changed the score by more than a fraction of a point. Wind and temperature measured at high stations were tried too and made no difference (${pct(m.tried_and_left_out['station wind and temperature'].with.exact)} with, ${pct(m.tried_and_left_out['station wind and temperature'].without.exact)} without), so the model does not use them.</p>
    ${recordText(D.record)}
    ${accidentText(D.accidents)}
    <h2>What it cannot do</h2>
    <ul>
      <li>It cannot see inside the snow. Weak layers buried weeks ago are only known from the official bulletin; the outlook carries them forward.</li>
      <li>It does not know which pistes are open, closed or already blasted. The lift company decides that every morning.</li>
      <li>The height map has 26 m squares. Small steep steps and gullies are missed, and forest is not taken into account.</li>
      <li>An exposure number is a ranking, not the chance of an avalanche.</li>
    </ul>
    <h2>Sources</h2>
    <p class="sub">Bulletins: Austrian avalanche warning services through avalanche.report (EAWS format). Accidents: lawis.at. Weather: Open-Meteo, including GeoSphere Austria models. Station measurements: GeoSphere Austria, data.hub.geosphere.at. Pistes and peaks: © OpenStreetMap contributors. Heights: Mapzen terrain tiles on AWS. Updated ${Lib.longDate(D.generated)}, ${esc(D.generated.slice(11, 16))}.</p>`;
}

/* Filter by the reader's own position. It stays in the browser and is never sent or put in a link. */
function nearMe() {
  const done = (me, note) => {
    state.me = me; state.shown = 150;
    $('#near').textContent = me ? 'Show all of Austria again' : 'Show what is within 15 km of me';
    $('#near-note').textContent = note;
    renderAll();
    if (me) map.flyTo([me.lat, me.lon], 10.5, { duration: 0.6, animate: !CALM.matches });
  };
  if (state.me) { done(null, ''); return; }
  if (!navigator.geolocation) { done(null, 'This browser cannot tell where you are.'); return; }
  $('#near-note').textContent = 'Looking…';
  navigator.geolocation.getCurrentPosition(
    (p) => done({ lat: p.coords.latitude, lon: p.coords.longitude }, 'Your position stays on this device.'),
    () => done(null, 'Your position is not available.'), { timeout: 15000, maximumAge: 300000 });
}

/* A grey area: say why there is no level instead of doing nothing. */
function unrated(layer) {
  layer.unbindPopup().bindPopup('No warning service rates this area, so there is no danger level. That does not mean it is safe.').openPopup();
}

/* Move the map to the chosen province, or back to the whole country. */
function showProvince() {
  const box = L.latLngBounds([]);
  regionLayer.eachLayer((l) => {
    const r = regionById[l.feature.properties.id];
    if (!state.province || (r && r.province === state.province)) box.extend(l.getBounds());
  });
  if (box.isValid()) map.flyToBounds(box, { padding: [10, 10], duration: 0.6, animate: !CALM.matches });
}

function select(it) {
  state.sel = it;
  if (it && it.lat) map.flyTo([it.lat, it.lon], Math.max(map.getZoom(), it.d ? 12 : 10), { duration: 0.6, animate: !CALM.matches });
  renderAll();
  const box = $('#detail').getBoundingClientRect();                 // on a phone the panel can open off screen
  if (it && (box.top < 0 || box.top > innerHeight - 120)) $('#detail').scrollIntoView({ block: 'start' });
}

function writeAddress(date = D.dates[state.day]) {
  const s = state.sel;
  history.replaceState(null, '', Lib.toHash({ date, tab: state.tab, region: s && s.r, name: s && s.d ? s.n : null, at: s && s.d ? Lib.spot(s) : null }));
}

function readAddress() {
  const want = Lib.fromHash(location.hash);
  if (want.tab) state.tab = want.tab;
  if (D.dates.includes(want.date)) state.day = D.dates.indexOf(want.date);
  if (!want.region) { state.sel = null; return; }
  const from = state.tab === 'peaks' ? D.peaks : D.pistes;
  state.sel = want.name ? Lib.findSpot(from, want) : regionById[want.region] || null;
}

function renderStale() {
  const k = D.dates.indexOf(TODAY);
  const official = k >= 0 && D.regions.every((r) => r.days[k].source === 'official');
  const note = Lib.staleNote(D.dates, TODAY, official);
  $('#stale').hidden = !note;
  $('#stale').textContent = note;
  $('#stale').classList.toggle('mild', official);
}

/* Official levels straight from the warning services, so they do not wait for the next build of this page.
   If that fails, the page keeps what it was built with. */
async function readOfficial() {
  const ask = Lib.officialDays();
  const provinces = [...new Set(D.regions.map((r) => r.id.slice(0, 5)))];
  let touched = false, failed = 0;
  await Promise.all(D.dates.flatMap((date, k) => (!ask.includes(date) ? [] : provinces.map(async (p) => {
    try {
      const res = await fetch(`https://static.avalanche.report/eaws_bulletins/${date}/${date}-${p}.json`, { signal: AbortSignal.timeout(20000) });
      if (res.status === 404) return;                                // not published yet
      if (!res.ok) throw new Error(res.status);
      const recs = Lib.readBulletin(await res.json());
      const moved = {};
      D.regions.filter((r) => r.id.startsWith(p) && recs[r.id]).forEach((r) => {
        const before = Lib.putOfficial(r.days[k], recs[r.id]);
        if (before !== r.days[k].level) moved[r.id] = [before, r.days[k].level];
        touched = true;
      });
      [[D.pistes, 400], [D.peaks, 800]].forEach(([list, scale]) => list.forEach((x) => {
        if (moved[x.r]) x.d[k].i = Lib.rescale(x.d[k].i, ...moved[x.r], scale);
      }));
    } catch { failed += 1; }
  }))));
  const at = new Date().toLocaleTimeString('en-GB', { timeZone: 'Europe/Vienna', hour: '2-digit', minute: '2-digit' });
  $('#checked').textContent = failed ? `· the official levels could not all be checked at ${at}, they may be older` : `· official levels checked at ${at}`;
  if (touched) { renderStale(); renderAll(); }
}

/* A tab left open overnight must not go on calling yesterday "Today": start afresh on a new day. */
let lastRead = Date.now();
function refresh() {
  if (Lib.todayInAustria() !== TODAY) { writeAddress(null); location.reload(); return; }     // same view, new day
  if (Date.now() - lastRead > 20 * 60000) { lastRead = Date.now(); readOfficial(); }
}

/* Drawing a list again throws away its buttons. Put the keyboard back where it was. */
function keepFocus(box, draw) {
  const at = [...box.children].indexOf(document.activeElement);
  draw();
  if (at >= 0 && box.children[at]) box.children[at].focus({ preventScroll: true });
}

function renderAll() {
  document.querySelectorAll('.tabs button').forEach((b) => {
    b.classList.toggle('on', b.dataset.tab === state.tab);
    b.setAttribute('aria-selected', b.dataset.tab === state.tab);
  });
  keepFocus($('#days'), renderDays); renderMap(); keepFocus($('#list'), renderList); renderDetail(); writeAddress();
}

async function start() {
  const get = (url) => fetch(url).then((r) => { if (!r.ok) throw new Error(`${url}: ${r.status}`); return r.json(); });
  const [fc, geo] = await Promise.all([get('data/forecast.json'), get('data/regions.geojson')]);
  D = fc;
  state.day = Lib.startDay(D.dates, TODAY);
  renderStale();
  $('#updated').textContent = `· updated ${new Date(D.generated).toLocaleString('en-GB', { timeZone: 'Europe/Vienna', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })} (Austrian time)${Lib.oldWeather(D.generated, D.weather_made)}`;
  D.regions.forEach((r) => { regionById[r.id] = r; r.r = r.id; });
  readAddress();
  map = L.map('map', { zoomSnap: 0.5 }).setView([47.3, 12.6], 7.5);
  L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', { maxZoom: 16, opacity: 0.75,
    attribution: 'Map: © OpenStreetMap contributors, SRTM | Style: © OpenTopoMap (CC-BY-SA)' }).addTo(map);
  regionLayer = L.geoJSON(geo, { style: regionStyle, onEachFeature: (f, layer) => {
    layer.on('click', () => { const r = regionById[f.properties.id]; if (r) select(r); else unrated(layer); });
    layer.bindTooltip(() => { const r = regionById[f.properties.id]; return r ? `${esc(r.name)}: ${esc(Lib.levelText(r.days[state.day]))}` : 'Not rated by the warning service'; }, { sticky: true });
  } }).addTo(map);
  L.control.scale({ imperial: false, position: 'topleft' }).addTo(map);
  map.fitBounds(regionLayer.getBounds(), { padding: [10, 10] });
  markerLayer = L.layerGroup().addTo(map);
  map.on('zoomend', renderMap);
  $('#legend-box').open = innerWidth > 900;                          // folded on a phone, where it hides the map
  $('#legend').innerHTML = [1, 2, 3, 4, 5].map((l) => `<div><span class="sw" style="background:${COLORS[l]}"></span>${l} ${esc(D.level_names[l])}</div>`).join('')
    + '<div><span class="sw" style="background:#fff;border-style:dashed"></span>dashed: model</div><div><span class="sw" style="background:#c3c9ce"></span>not rated</div><div><span class="sw" style="background:#fff;border:1.5px solid #16202a;border-radius:50%"></span>top 40 of the list</div>';
  [...new Set(D.regions.map((r) => r.province))].sort().forEach((p) => $('#province').add(new Option(p, p)));
  [...new Set(D.pistes.map((p) => p.a).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'de')).forEach((a) => $('#areas').append(new Option(a, a)));

  $('#days').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) { state.day = +b.dataset.day; renderAll(); } });
  document.querySelector('.tabs').addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    state.tab = b.dataset.tab; state.sel = null; state.shown = 150;
    renderAll(); $('#list').scrollTop = 0;
  });
  document.querySelector('.tabs').addEventListener('keydown', (e) => {   // left and right arrow, as in other tab bars
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!step) return;
    const all = [...e.currentTarget.children], next = all[(all.indexOf(e.target) + step + all.length) % all.length];
    next.focus(); next.click();
  });
  $('#province').addEventListener('change', (e) => { state.province = e.target.value; keepProvince(state.province); state.shown = 150; renderAll(); $('#list').scrollTop = 0; showProvince(); });
  $('#search').addEventListener('input', (e) => { state.q = e.target.value; state.shown = 150; renderMap(); renderList(); $('#list').scrollTop = 0; });
  $('#near').addEventListener('click', nearMe);
  $('#routes').addEventListener('change', (e) => { state.routes = e.target.checked; renderAll(); });
  $('#hour').addEventListener('input', (e) => {
    state.hour = +e.target.value; $('#hourlabel').textContent = state.hour < 0 ? 'whole day' : hh(state.hour);
    e.target.setAttribute('aria-valuetext', $('#hourlabel').textContent);
    renderMap(); renderDetail();
  });
  $('#list').addEventListener('click', (e) => {
    if (e.target.closest('.clear')) { clearFilters(); return; }
    const li = e.target.closest('li'); if (!li) return;
    if (li.classList.contains('more')) { state.shown += 150; keepFocus($('#list'), renderList); } else if (li.dataset.region) select(regionById[li.dataset.region]);
    else if (li.dataset.i) select($('#list')._items[+li.dataset.i]);
  });
  $('#list').addEventListener('keydown', (e) => {
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('li')) { e.preventDefault(); e.target.click(); }
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && state.sel) closeDetail(); });
  $('#detail').addEventListener('click', (e) => {
    const day = e.target.closest('.week button');
    if (day) { state.day = +day.dataset.day; renderAll(); $(`.week [data-day="${state.day}"]`).focus({ preventScroll: true }); return; }
    const one = e.target.closest('[data-item]');
    if (one) { state.tab = one.dataset.tab; select((state.tab === 'peaks' ? D.peaks : D.pistes)[+one.dataset.item]); return; }
    if (e.target.closest('.to-region')) { state.tab = 'regions'; select(regionById[state.sel.r]); return; }
    if (e.target.closest('.to-map')) { $('#map').scrollIntoView({ block: 'center' }); return; }
    const copy = e.target.closest('.link');
    if (copy) {
      navigator.clipboard.writeText(location.href).then(() => { copy.textContent = 'Link copied'; },
        () => { copy.textContent = 'Could not copy. The link is in the address bar.'; });
      return;
    } if (e.target.closest('.close')) closeDetail(); });
  if (!state.sel && D.regions.some((r) => r.province === keptProvince())) {
    state.province = $('#province').value = keptProvince();
    showProvince();
  }
  if (state.sel && state.sel.lat) map.setView([state.sel.lat, state.sel.lon], state.sel.d ? 12 : 10);
  renderAll();
  window.addEventListener('hashchange', () => { readAddress(); select(state.sel); });   // a link opened in this same tab
  readOfficial();
  setInterval(refresh, 30 * 60000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
}

start().catch((err) => {
  console.error(err);
  $('#list').innerHTML = `<li class="empty">The forecast could not be loaded. Check your connection and reload the page.
    The official bulletins are at <a href="https://www.lawinen.at">lawinen.at</a>.</li>`;
});

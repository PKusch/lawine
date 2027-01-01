/* Small helpers with no page access, so they can be tested on their own (tests/web.test.mjs). */
const Lib = {
  /* Today's date in Austria, as YYYY-MM-DD, wherever the reader is. */
  todayInAustria(now = new Date()) {
    return new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Vienna', year: 'numeric', month: '2-digit', day: '2-digit' }).format(now);
  },

  daysBetween(fromIso, toIso) {
    return Math.round((Date.parse(toIso + 'T00:00:00Z') - Date.parse(fromIso + 'T00:00:00Z')) / 86400000);
  },

  /* "Today", "Tomorrow", "Yesterday" or the weekday, judged by the real date and not by position in the list. */
  dayName(iso, todayIso) {
    const k = Lib.daysBetween(todayIso, iso);
    if (k === 0) return 'Today';
    if (k === 1) return 'Tomorrow';
    if (k === -1) return 'Yesterday';
    return new Date(iso + 'T12:00:00Z').toLocaleDateString('en-GB', { weekday: 'short', timeZone: 'UTC' });
  },

  /* Which day to open on: today if the forecast covers it, else the last day it has. */
  startDay(dates, todayIso) {
    const i = dates.indexOf(todayIso);
    if (i >= 0) return i;
    return todayIso > dates[dates.length - 1] ? dates.length - 1 : 0;
  },

  /* A warning when the forecast was not made today. Empty when it is fresh. */
  staleNote(dates, todayIso, officialToday = false) {
    const age = Lib.daysBetween(dates[0], todayIso);
    if (age <= 0) return '';
    const made = age === 1 ? 'yesterday' : `${age} days ago`;
    if (todayIso > dates[dates.length - 1]) return `This forecast was made ${made} and has run out. Do not use it. Read the official bulletin.`;
    if (officialToday) return `The danger levels for today are the current official ones. The weather, the outlook and the exposure numbers were made ${made}.`;
    return `This forecast was made ${made}. Newer official levels may differ from what you see here.`;
  },

  /* Lower case without accents, so "otztal" and "oetztal" both find "Ötztal". */
  plain(s) {
    return String(s ?? '').toLowerCase().replace(/ß/g, 'ss').normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  },

  matches(query, ...texts) {
    const words = Lib.plain(query).split(/\s+/).filter(Boolean);       // each word may be in a different text
    const spelled = (t) => Lib.plain(String(t ?? '').toLowerCase().replace(/ä/g, 'ae').replace(/ö/g, 'oe').replace(/ü/g, 'ue'));
    return words.every((w) => texts.some((t) => Lib.plain(t).includes(w) || spelled(t).includes(w)));
  },

  /* The part of the address after #, so a view can be bookmarked or sent to someone. */
  toHash({ date, tab, region, name, at }) {
    const p = new URLSearchParams();
    if (date) p.set('day', date);
    if (tab) p.set('tab', tab);
    if (region) p.set('region', region);
    if (name) p.set('name', name);
    if (at) p.set('at', at);
    return '#' + p.toString();
  },

  fromHash(hash) {
    const p = new URLSearchParams(String(hash || '').replace(/^#/, ''));
    const tab = p.get('tab');
    return { date: p.get('day'), tab: ['pistes', 'peaks', 'regions', 'about'].includes(tab) ? tab : null,
      region: p.get('region'), name: p.get('name'), at: p.get('at') };
  },

  /* Where a run or summit is, short enough for a link. */
  spot(it) { return `${it.lat.toFixed(3)},${it.lon.toFixed(3)}`; },

  /* The run or summit a link means. Many share a name in one region, so the place decides. */
  findSpot(list, want) {
    const same = list.filter((x) => x.r === want.region && x.n === want.name);
    return same.find((x) => Lib.spot(x) === want.at) || same[0] || null;
  },

  /* One sentence on the steep ground near a run or summit. */
  steepText(ha, index, isPeak) {
    const where = isPeak ? 'around the summit' : 'above this run and facing it';
    if (!ha) return `No steep ground ${isPeak ? 'around the summit' : 'above this run'} on the height map.`;
    const size = ha < 1 ? 'Less than 1 hectare' : `${Math.round(ha)} hectare${Math.round(ha) === 1 ? '' : 's'}`;
    return `${size} of steep ground (30° or more) ${where}.${index ? '' : ' Little of it is loaded on this day.'}`;
  },

  /* Height limits as the bulletin gives them: metres, "treeline" or nothing. */
  heightText(lower, upper) {
    const m = (v) => (v === 'treeline' ? 'the treeline' : `${v} m`);
    if (lower && upper) return `from ${m(lower)} to ${m(upper)}`;
    if (lower) return `above ${m(lower)}`;
    if (upper) return `below ${m(upper)}`;
    return 'at all heights';
  },

  /* Slope directions in compass order. */
  facingText(aspects) {
    const order = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
    const have = order.filter((a) => (aspects || []).includes(a));
    return !have.length || have.length === 8 ? 'slopes facing any direction' : `slopes facing ${have.join(', ')}`;
  },

  /* Join neighbouring height bands (each 500 m tall) into ranges. */
  bandText(centres, strengths) {
    const out = [];
    centres.forEach((c, i) => {
      if (strengths[i] < 0.6) return;
      const last = out[out.length - 1];
      if (last && last[1] === c - 250) last[1] = c + 250;
      else out.push([c - 250, c + 250]);
    });
    return out.map(([a, b]) => `${a} to ${b} m`).join(', ') || 'no clear band';
  },

  /* Did the danger level go up or down against the day before? Empty when it stayed or is not known. */
  changeText(before, now) {
    if (!before || before === now) return '';
    return now > before ? `▲ up from ${before}` : `▼ down from ${before}`;
  },

  /* A note when the weather behind the outlook is clearly older than the page. */
  oldWeather(generated, weatherMade) {
    const h = (Date.parse(generated) - Date.parse(weatherMade)) / 3600000;
    return h >= 3 ? `, weather from ${Math.round(h)} hours earlier` : '';
  },

  /* Straight-line distance in km, good enough within Austria. */
  km(a, b) {
    const x = (b.lon - a.lon) * 111.3 * Math.cos(((a.lat + b.lat) / 2) * Math.PI / 180), y = (b.lat - a.lat) * 111.3;
    return Math.hypot(x, y);
  },

  /* Read one official bulletin file: { region id: { level, halves, problems, highlights, published } }.
     Must agree with parse_bulletin in lawine/sources.py; both are tested on the same example. */
  readBulletin(doc) {
    const LEVELS = { low: 1, moderate: 2, considerable: 3, high: 4, very_high: 5 }, out = {};
    for (const b of doc.bulletins || []) {
      const ratings = (b.dangerRatings || []).filter((r) => LEVELS[r.mainValue])
        .map((r) => ({ level: LEVELS[r.mainValue], lower: (r.elevation || {}).lowerBound ?? null,
          upper: (r.elevation || {}).upperBound ?? null, period: r.validTimePeriod || 'all_day' }));
      if (!ratings.length) continue;
      const half = (h) => Math.max(0, ...ratings.filter((r) => r.period === 'all_day' || r.period === h).map((r) => r.level));
      const am = half('earlier'), pm = half('later');
      const problems = (b.avalancheProblems || []).map((p) => ({ type: p.problemType, aspects: p.aspects || [], period: p.validTimePeriod || 'all_day',
        lower: (p.elevation || {}).lowerBound ?? null, upper: (p.elevation || {}).upperBound ?? null }));
      const rec = { level: Math.max(...ratings.map((r) => r.level)), halves: am && pm && am !== pm ? [am, pm] : null, ratings, problems,
        highlights: b.highlights || (b.avalancheActivity || {}).highlights || '', published: b.publicationTime || null,
        trend: ([].concat(b.tendency || [])[0] || {}).tendencyType || null };
      for (const r of b.regions || []) if (String(r.regionID).startsWith('AT-')) out[r.regionID] = rec;
    }
    return out;
  },

  /* The exposure number was worked out for the old level. Scale it to the new one: the same weights and
     the same 0 to 100 curve as in lawine/build.py. Close, not exact; the next build does it in full. */
  rescale(index, before, now, scale) {
    const W = { 1: 0.25, 2: 0.5, 3: 1, 4: 2, 5: 4 }, top = Math.log1p(scale);
    const e = Math.expm1((index / 100) * top) * (W[now] / W[before]);
    return Math.round(Math.min(100, (100 * Math.log1p(e)) / top));
  },

  /* Put a live official rating in place of what the page was built with. Returns the level it had before. */
  putOfficial(day, rec) {
    const before = day.level;
    Object.assign(day, { level: rec.level, source: 'official', halves: rec.halves, ratings: rec.ratings, problems: rec.problems,
      highlights: rec.highlights, published: rec.published, trend: rec.trend });
    if (rec.problems.length) day.main = rec.problems[0].type;
    return before;
  },

  /* "published 28 Dec, 17:00", in Austrian time. */
  publishedText(iso) {
    if (!iso || Number.isNaN(Date.parse(iso))) return '';
    return 'published ' + new Date(iso).toLocaleString('en-GB', { timeZone: 'Europe/Vienna', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  },

  /* The days worth asking the warning services about: today, and tomorrow from 15:00 (it comes out around 17:00). */
  officialDays(now = new Date()) {
    const today = Lib.todayInAustria(now);
    const hour = +new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Vienna', hour: '2-digit', hourCycle: 'h23' }).format(now);
    const tomorrow = new Date(Date.parse(today + 'T12:00:00Z') + 86400000).toISOString().slice(0, 10);
    return hour >= 15 ? [today, tomorrow] : [today];
  },

  /* The bulletin's levels by height: [[3, 'above 2400 m', ''], [2, 'below 2400 m', '']]. The last part is
     ' in the morning' or ' in the afternoon' when the bulletin splits the day; the morning comes first and
     the higher level before the lower. Empty when one level holds at all heights. */
  byHeight(ratings) {
    const rs = ratings || [], order = { earlier: 1, later: 2 };
    if (!rs.some((r) => r.lower || r.upper) || new Set(rs.map((r) => r.level)).size < 2) return [];
    return [...rs].sort((a, b) => (order[a.period] || 0) - (order[b.period] || 0) || b.level - a.level)
      .map((r) => [r.level, Lib.heightText(r.lower, r.upper), Lib.partOfDay(r.period)]);
  },

  /* The same as one line: "3 above 2400 m, 2 below 2400 m", with the part of the day named once.
     `mark` and `safe` let the page draw the level as a coloured label and make the text safe. */
  heightLine(ratings, mark = String, safe = String) {
    let before = null;
    return Lib.byHeight(ratings).map(([level, where, part]) => {
      const start = before === null ? '' : part === before ? ', ' : '; ';
      const label = part && part !== before ? `${part.trim()} ` : '';
      before = part;
      return `${start}${label}${mark(level)} ${safe(where)}`;
    }).join('');
  },

  partOfDay(period) { return { earlier: ' in the morning', later: ' in the afternoon' }[period] || ''; },

  /* The bulletin's level at one height, or null if it does not say (limits such as "treeline" have no number). */
  levelAt(ratings, metres) {
    const rs = ratings || [];
    if (rs.some((r) => [r.lower, r.upper].some((v) => v && Number.isNaN(+v)))) return null;
    const here = rs.filter((r) => metres >= +(r.lower || 0) && metres < +(r.upper || 9999));
    return here.length ? Math.max(...here.map((r) => r.level)) : null;
  },

  /* What the warning service expects after this day. */
  trendText(trend) {
    return { increasing: 'After this day the warning service expects the danger to rise.', steady: 'After this day the warning service expects little change.',
      decreasing: 'After this day the warning service expects the danger to fall.' }[trend] || '';
  },

  /* Why a list is empty, in words: every filter that is on. */
  nothingText({ q, province, near, noRoutes }) {
    const on = [q && q.trim() ? `for "${q.trim()}"` : '', province ? `in ${province}` : '', near ? 'within 15 km of you' : '', noRoutes ? 'without ski routes' : ''].filter(Boolean);
    return on.length ? `Nothing found ${on.join(', ')}.` : 'Nothing to show.';
  },

  /* "3 above 2400 m, 2 below 2400 m", or just the level when one holds everywhere. */
  levelText(day) {
    return Lib.heightLine(day.ratings) || String(day.level);
  },

  /* How far something is from the reader, for the "near me" lists. */
  awayText(me, it) {
    if (!me) return '';
    const d = Lib.km(me, it);
    return d < 1 ? 'less than 1 km away' : `${Math.round(d)} km away`;
  },

  /* "27 December 2026" */
  longDate(iso) {
    return new Date(String(iso).slice(0, 10) + 'T12:00:00Z').toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
  },

  /* "1 run", "4,649 runs" */
  countText(n, tab) {
    const word = { pistes: 'run', peaks: 'summit', regions: 'region' }[tab];
    return `${n.toLocaleString('en')} ${word}${n === 1 ? '' : 's'}`;
  },

  /* "Higher than 97% of all runs in Austria that day." Empty when there is nothing to compare. */
  rankText(index, all, word) {
    if (!index || all.length < 2) return '';
    const share = Math.floor((100 * all.filter((v) => v < index).length) / all.length);
    return `Higher than ${share}% of all ${word} in Austria that day.`;
  },

  /* The same place on OpenStreetMap, with a pin. */
  osmLink(it) {
    const [lat, lon] = [it.lat.toFixed(5), it.lon.toFixed(5)];
    return `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=15/${lat}/${lon}`;
  },

  /* "3 in 26 regions, 2 in 93, 1 in 19" */
  mixText(levels) {
    const n = {};
    levels.forEach((l) => { n[l] = (n[l] || 0) + 1; });
    return Object.keys(n).sort((a, b) => b - a).map((l, i) => `${l} in ${n[l]}${i ? '' : n[l] === 1 ? ' region' : ' regions'}`).join(', ');
  },

  /* For the first day without a bulletin: what the last bulletin expected. */
  expectedText(trend) {
    const what = { increasing: 'the danger to rise', steady: 'little change', decreasing: 'the danger to fall' }[trend];
    return what ? `The last official bulletin expected ${what} by this day.` : '';
  },

  /* Who is ahead so far, the model or the guess "stays as last known"? Less than one point counts as level. */
  verdictText(byLead) {
    const groups = { better: [], worse: [], 'the same': [] };
    Object.entries(byLead).forEach(([k, v]) => {
      const gap = v.model - v.stays_the_same;
      groups[gap >= 0.01 ? 'better' : gap <= -0.01 ? 'worse' : 'the same'].push(k);
    });
    const days = (ks) => `${ks.join(' and ')} day${ks.join() === '1' ? '' : 's'} ahead`;
    const parts = Object.entries(groups).filter(([, ks]) => ks.length).map(([how, ks]) => `${how} ${days(ks)}`);
    return parts.length ? `Against the simple guess that the level stays as it is, the model is so far ${parts.join(', ')}.` : '';
  },
};
if (typeof module !== 'undefined') module.exports = Lib;

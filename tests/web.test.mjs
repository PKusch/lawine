/* Run with: node --test tests/web.test.mjs */
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const Lib = createRequire(import.meta.url)('../web/lib.js');
const dates = ['2026-12-25', '2026-12-26', '2026-12-27', '2026-12-28', '2026-12-29'];

test('day names follow the real date, not the position in the list', () => {
  assert.equal(Lib.dayName('2026-12-25', '2026-12-25'), 'Today');
  assert.equal(Lib.dayName('2026-12-25', '2026-12-26'), 'Yesterday');
  assert.equal(Lib.dayName('2026-12-26', '2026-12-26'), 'Today');
  assert.equal(Lib.dayName('2026-12-27', '2026-12-26'), 'Tomorrow');
  assert.equal(Lib.dayName('2026-12-29', '2026-12-26'), 'Tue');
});

test('the date is the one in Austria', () => {
  assert.equal(Lib.todayInAustria(new Date('2026-12-25T23:30:00Z')), '2026-12-26');
  assert.equal(Lib.todayInAustria(new Date('2026-12-25T22:30:00Z')), '2026-12-25');
});

test('the page opens on today, or on the last day it has', () => {
  assert.equal(Lib.startDay(dates, '2026-12-26'), 1);
  assert.equal(Lib.startDay(dates, '2027-01-10'), 4);
  assert.equal(Lib.startDay(dates, '2026-12-24'), 0);
});

test('an old forecast says so, a run-out one says not to use it', () => {
  assert.equal(Lib.staleNote(dates, '2026-12-25'), '');
  assert.match(Lib.staleNote(dates, '2026-12-26'), /made yesterday/);
  assert.match(Lib.staleNote(dates, '2026-12-30'), /made 5 days ago and has run out/);
});

test('search finds names typed without umlauts', () => {
  for (const q of ['Ötztal', 'otztal', 'oetztal', ' ÖTZ ']) assert.ok(Lib.matches(q, null, 'Ötztal'), q);
  assert.ok(Lib.matches('grosser', 'Großer Pyhrgas'));
  assert.ok(!Lib.matches('zillertal', 'Ötztal', undefined));
  assert.ok(Lib.matches('', 'anything'));
});

test('a view survives being turned into a link and back', () => {
  const view = { date: '2026-12-27', tab: 'peaks', region: 'AT-07-20', name: 'Großer & Kleiner Löffler', at: '47.034,11.921' };
  assert.deepEqual(Lib.fromHash(Lib.toHash(view)), view);
  assert.equal(Lib.fromHash('#tab=nonsense').tab, null);
  assert.equal(Lib.fromHash('').region, null);
});

test('steep ground is never denied when there is some', () => {
  assert.match(Lib.steepText(0, 0, false), /^No steep ground above this run/);
  assert.match(Lib.steepText(0.4, 0, false), /^Less than 1 hectare .* Little of it is loaded/);
  assert.match(Lib.steepText(575.55, 99, false), /^576 hectares of steep ground .* facing it\.$/);
  assert.match(Lib.steepText(1.2, 5, true), /^1 hectare of .* around the summit\.$/);
});

test('a link opens the right one of two runs with the same name', () => {
  const runs = [{ r: 'A', n: 'Piste 30', lat: 47.1, lon: 10.1 }, { r: 'A', n: 'Piste 30', lat: 47.2, lon: 10.2 }];
  assert.equal(Lib.findSpot(runs, { region: 'A', name: 'Piste 30', at: Lib.spot(runs[1]) }), runs[1]);
  assert.equal(Lib.findSpot(runs, { region: 'A', name: 'Piste 30', at: null }), runs[0]);
  assert.equal(Lib.findSpot(runs, { region: 'B', name: 'Piste 30', at: null }), null);
});

test('a warning reads as a height and a slope direction', () => {
  assert.equal(Lib.heightText('2200', null), 'above 2200 m');
  assert.equal(Lib.heightText(null, '2400'), 'below 2400 m');
  assert.equal(Lib.heightText('treeline', '2600'), 'from the treeline to 2600 m');
  assert.equal(Lib.heightText(null, null), 'at all heights');
  assert.equal(Lib.facingText(['W', 'E', 'NW', 'NE', 'N']), 'slopes facing N, NE, E, W, NW');
  assert.equal(Lib.facingText([]), 'slopes facing any direction');
});

test('neighbouring height bands read as one range', () => {
  const centres = [1250, 1750, 2250, 2750, 3250];
  assert.equal(Lib.bandText(centres, [0.37, 0.38, 1, 0.96, 0.98]), '2000 to 3500 m');
  assert.equal(Lib.bandText(centres, [1, 0.1, 0.1, 0.8, 0.1]), '1000 to 1500 m, 2500 to 3000 m');
  assert.equal(Lib.bandText(centres, [0, 0, 0, 0, 0]), 'no clear band');
});

test('a change of level is named, no change is silent', () => {
  assert.equal(Lib.changeText(4, 3), '▼ down from 4');
  assert.equal(Lib.changeText(2, 3), '▲ up from 2');
  assert.equal(Lib.changeText(3, 3), '');
  assert.equal(Lib.changeText(null, 3), '');
  assert.equal(Lib.changeText(undefined, 3), '');
});

test('old weather is named, fresh weather is not', () => {
  assert.equal(Lib.oldWeather('2026-12-27T18:00+01:00', '2026-12-27T17:30+01:00'), '');
  assert.equal(Lib.oldWeather('2026-12-27T18:00+01:00', '2026-12-27T08:00+01:00'), ', weather from 10 hours earlier');
  assert.equal(Lib.oldWeather('2026-12-27T18:00+01:00', undefined), '');
});

test('distances within Austria are right to about one percent', () => {
  const innsbruck = { lat: 47.2692, lon: 11.4041 }, salzburg = { lat: 47.8095, lon: 13.0550 };
  assert.ok(Math.abs(Lib.km(innsbruck, salzburg) - 137.8) < 1.5);
  assert.equal(Lib.km(innsbruck, innsbruck), 0);
});

import { readFileSync } from 'node:fs';
const example = JSON.parse(readFileSync(new URL('./fixtures/bulletin.json', import.meta.url)));

test('the page reads an official bulletin', () => {
  const got = Lib.readBulletin(example);
  assert.deepEqual(Object.keys(got), ['AT-07-01', 'AT-07-02']);
  assert.equal(got['AT-07-01'].level, 3);
  assert.deepEqual(got['AT-07-01'].halves, [1, 3]);
  assert.deepEqual(got['AT-07-01'].problems, [{ type: 'wet_snow', aspects: ['S', 'SE'], period: 'later', lower: null, upper: '2600' }]);
  assert.equal(got['AT-07-02'].level, 4);
  assert.equal(got['AT-07-02'].halves, null);
  assert.deepEqual(Lib.readBulletin({}), {});
});

test('a live official level replaces the outlook and scales the exposure', () => {
  const day = { level: 2, source: 'model', main: 'wind_slab', halves: null, problems: [], highlights: '', why: 'x' };
  const rec = Lib.readBulletin(example)['AT-07-01'];
  assert.equal(Lib.putOfficial(day, rec), 2);
  assert.equal(day.level, 3);
  assert.equal(day.source, 'official');
  assert.equal(day.main, 'wet_snow');
  assert.equal(day.why, 'x');
  assert.equal(Lib.rescale(50, 3, 3, 400), 50);
  assert.ok(Lib.rescale(50, 2, 3, 400) > 50 && Lib.rescale(50, 3, 2, 400) < 50);
  assert.equal(Lib.rescale(100, 1, 5, 400), 100);
  assert.equal(Lib.rescale(0, 1, 5, 400), 0);
});

test('an old page with live official levels says exactly what is old', () => {
  assert.match(Lib.staleNote(dates, '2026-12-26', true), /today are the current official ones.*made yesterday/);
  assert.match(Lib.staleNote(dates, '2027-01-05', true), /has run out/);
  assert.equal(Lib.staleNote(dates, '2026-12-25', true), '');
});

test('the time a bulletin came out is given in Austrian time', () => {
  assert.equal(Lib.publishedText('2026-12-28T16:00:00+00:00'), 'published 28 Dec, 17:00');
  assert.equal(Lib.publishedText(null), '');
  assert.equal(Lib.publishedText('soon'), '');
});

test('tomorrow is only asked for once it can be out', () => {
  assert.deepEqual(Lib.officialDays(new Date('2026-12-28T11:00:00Z')), ['2026-12-28']);
  assert.deepEqual(Lib.officialDays(new Date('2026-12-28T14:30:00Z')), ['2026-12-28', '2026-12-29']);
  assert.deepEqual(Lib.officialDays(new Date('2026-12-31T20:00:00Z')), ['2026-12-31', '2027-01-01']);
});

test('levels by height are listed highest first', () => {
  const two = [{ level: 2, lower: null, upper: '2400', period: 'all_day' }, { level: 3, lower: '2400', upper: null, period: 'all_day' }];
  assert.deepEqual(Lib.byHeight(two), [[3, 'above 2400 m', ''], [2, 'below 2400 m', '']]);
  assert.deepEqual(Lib.byHeight([{ level: 2, lower: null, upper: null, period: 'all_day' }]), []);
  assert.deepEqual(Lib.byHeight(undefined), []);
  assert.deepEqual(Lib.byHeight(Lib.readBulletin(example)['AT-07-01'].ratings),
    [[1, 'at all heights', ' in the morning'], [3, 'above 2000 m', ' in the afternoon']]);
  assert.deepEqual(Lib.byHeight(Lib.readBulletin(example)['AT-07-02'].ratings), [[4, 'above the treeline', ''], [2, 'below the treeline', '']]);
});

test('the level at the height of a summit', () => {
  const two = [{ level: 2, lower: null, upper: '2400' }, { level: 3, lower: '2400', upper: null }];
  assert.equal(Lib.levelAt(two, 1900), 2);
  assert.equal(Lib.levelAt(two, 2400), 3);
  assert.equal(Lib.levelAt([{ level: 4, lower: 'treeline', upper: null }, { level: 2, lower: null, upper: 'treeline' }], 2500), null);
  assert.equal(Lib.levelAt([], 2500), null);
});

test('a warning for half the day says which half', () => {
  assert.equal(Lib.partOfDay('later'), ' in the afternoon');
  assert.equal(Lib.partOfDay('earlier'), ' in the morning');
  assert.equal(Lib.partOfDay('all_day'), '');
  assert.equal(Lib.partOfDay(undefined), '');
});

test('the trend from the bulletin is read in both forms the files use', () => {
  assert.equal(Lib.readBulletin(example)['AT-07-01'].trend, 'steady');
  assert.equal(Lib.readBulletin(example)['AT-07-02'].trend, null);
  const one = { bulletins: [{ ...example.bulletins[0], tendency: { tendencyType: 'increasing' } }] };
  assert.match(Lib.trendText(Lib.readBulletin(one)['AT-07-01'].trend), /to rise/);
  assert.equal(Lib.trendText(null), '');
});

test('an empty list names the filters that are on', () => {
  assert.equal(Lib.nothingText({ q: ' xyz ', province: 'Tirol', near: { lat: 47 }, noRoutes: true }),
    'Nothing found for "xyz", in Tirol, within 15 km of you, without ski routes.');
  assert.equal(Lib.nothingText({ q: '', province: '', near: null, noRoutes: false }), 'Nothing to show.');
});

test('the level in one line, with heights when there are two', () => {
  assert.equal(Lib.levelText({ level: 3, ratings: [{ level: 2, lower: null, upper: '2400' }, { level: 3, lower: '2400', upper: null }] }),
    '3 above 2400 m, 2 below 2400 m');
  assert.equal(Lib.levelText({ level: 2, ratings: [] }), '2');
  assert.equal(Lib.levelText({ level: 2 }), '2');
});

test('the distance is given only when the reader shared a position', () => {
  const me = { lat: 47, lon: 11 };
  assert.equal(Lib.awayText(null, me), '');
  assert.equal(Lib.awayText(me, { lat: 47.004, lon: 11 }), 'less than 1 km away');
  assert.equal(Lib.awayText(me, { lat: 47.09, lon: 11 }), '10 km away');
});

test('words of a search may be spread over name and ski area', () => {
  assert.ok(Lib.matches('sölden 30', 'Piste 30', 'Sölden', 'Ötztal Alps'));
  assert.ok(Lib.matches(' 30  soelden ', 'Piste 30', 'Sölden'));
  assert.ok(!Lib.matches('sölden 31', 'Piste 30', 'Sölden'));
  assert.ok(Lib.matches('  ', 'Piste 30'));
});

test('dates in the text are written out', () => {
  assert.equal(Lib.longDate('2026-12-27'), '27 December 2026');
  assert.equal(Lib.longDate('2027-01-01T01:11+01:00'), '1 January 2027');
});

test('day names across new year', () => {
  assert.equal(Lib.dayName('2027-01-01', '2026-12-31'), 'Tomorrow');
  assert.equal(Lib.dayName('2026-12-31', '2027-01-01'), 'Yesterday');
  const dates = ['2026-12-31', '2027-01-01', '2027-01-02'];
  assert.equal(Lib.startDay(dates, '2027-01-01'), 1);
  assert.match(Lib.staleNote(dates, '2027-01-01', true), /made yesterday/);
});

test('how many entries a list has', () => {
  assert.equal(Lib.countText(1, 'pistes'), '1 run');
  assert.equal(Lib.countText(5672, 'peaks'), '5,672 summits');
  assert.equal(Lib.countText(0, 'regions'), '0 regions');
});

test('an exposure number is put next to all the others', () => {
  assert.equal(Lib.rankText(50, [0, 10, 50, 90], 'runs'), 'Higher than 50% of all runs in Austria that day.');
  assert.equal(Lib.rankText(0, [0, 10], 'runs'), '');
  assert.equal(Lib.rankText(90, [0, 90], 'summits'), 'Higher than 50% of all summits in Austria that day.');
});

test('a link to the same place on OpenStreetMap', () => {
  assert.equal(Lib.osmLink({ lat: 47.1, lon: 10.27 }), 'https://www.openstreetmap.org/?mlat=47.10000&mlon=10.27000#map=15/47.10000/10.27000');
});

test('a day split in two names each half once', () => {
  const r = (level, lower, upper, period) => ({ level, lower, upper, period });
  const split = [r(3, '2200', null, 'later'), r(2, null, '2400', 'earlier'), r(3, '2400', null, 'earlier'), r(2, null, '2200', 'later')];
  assert.equal(Lib.heightLine(split), 'in the morning 3 above 2400 m, 2 below 2400 m; in the afternoon 3 above 2200 m, 2 below 2200 m');
  assert.equal(Lib.heightLine(split.slice(0, 1)), '');
});

test('how many regions have which level', () => {
  assert.equal(Lib.mixText([2, 3, 2, 1]), '3 in 1 region, 2 in 2, 1 in 1');
  assert.equal(Lib.mixText([2, 2]), '2 in 2 regions');
});

test('what the last bulletin expected for the first day without one', () => {
  assert.equal(Lib.expectedText('increasing'), 'The last official bulletin expected the danger to rise by this day.');
  assert.equal(Lib.expectedText(null), '');
});

test('the record says plainly whether the model is ahead or behind', () => {
  const row = (model, stays_the_same) => ({ model, stays_the_same });
  assert.equal(Lib.verdictText({ 1: row(0.787, 0.778), 2: row(0.676, 0.708), 3: row(0.685, 0.696) }),
    'Against the simple guess that the level stays as it is, the model is so far worse 2 and 3 days ahead, the same 1 day ahead.');
  assert.match(Lib.verdictText({ 4: row(0.7, 0.6) }), /so far better 4 days ahead/);
  assert.equal(Lib.verdictText({}), '');
});

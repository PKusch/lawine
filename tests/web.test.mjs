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

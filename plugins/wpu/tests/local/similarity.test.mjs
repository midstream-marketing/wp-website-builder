// lib/similarity.mjs - how alike two location pages are.   node --test tests/local/
import test from 'node:test';
import assert from 'node:assert/strict';
import { words, shingles, jaccard, pairs, verdict, WARN, BLOCK } from '../../lib/similarity.mjs';

const body = (city) =>
	`Our roofers in ${city} repair storm damage, replace worn shingles and fix leaking flashing. ` +
	`Every job in ${city} starts with a free inspection, a written quote and photos of what we found. ` +
	`We have served homeowners across ${city} for years and stand behind every repair with a written warranty. ` +
	`Call our team today to book a visit at a time that suits you, including early mornings and Saturdays. `;

test('words: lower case, punctuation gone, accents kept', () => {
	assert.deepEqual(words('Roof-Repair in Montréal, QC!'), ['roof', 'repair', 'in', 'montréal', 'qc']);
});

test('identical text scores 1, unrelated text scores 0', () => {
	const a = shingles(body('Austin'));
	assert.equal(jaccard(a, shingles(body('Austin'))), 1);
	assert.equal(jaccard(a, shingles('completely different words about gardening tools and soil and seeds')), 0);
	assert.equal(jaccard(new Set(), a), 0);
});

test('swapping only the city name is caught once place names are blanked out', () => {
	const raw = jaccard(shingles(body('Austin')), shingles(body('Dallas')));
	const blanked = jaccard(shingles(body('Austin'), 5, ['Austin', 'Dallas']), shingles(body('Dallas'), 5, ['Austin', 'Dallas']));
	assert.ok(raw < blanked, `raw ${raw} should be below blanked ${blanked}`);
	assert.equal(blanked, 1);
	assert.equal(verdict(blanked), 'block');
});

test('multi-word place names are blanked word by word', () => {
	const s = jaccard(shingles(body('Round Rock'), 5, ['Round Rock', 'Austin']), shingles(body('Austin'), 5, ['Round Rock', 'Austin']));
	// "Round Rock" is two words and "Austin" one, so phrases around the name differ a little - still far over the limit
	assert.ok(s >= BLOCK, `got ${s}`);
});

test('a dense template is caught when one city name is longer than the other', () => {
	const dense = (city) => Array.from({ length: 30 }, (_, i) => `Roofers in ${city} fix leak ${i} fast.`).join(' ');
	const places = ['Austin', 'College Station', 'Round Rock'];
	const s1 = jaccard(shingles(dense('Austin'), 5, places), shingles(dense('College Station'), 5, places));
	const s2 = jaccard(shingles(dense('Round Rock'), 5, places), shingles(dense('Austin'), 5, places));
	assert.equal(verdict(s1), 'block', `Austin vs College Station scored ${s1}`);
	assert.equal(verdict(s2), 'block', `Round Rock vs Austin scored ${s2}`);
});

test('pairs: sorted highest first, short pages skipped', () => {
	const long = (t) => Array.from({ length: 12 }, () => t).join(' ');
	const res = pairs([
		{ id: '/a/', text: long(body('Austin')) },
		{ id: '/b/', text: long(body('Dallas')) },
		{ id: '/c/', text: Array.from({ length: 200 }, (_, i) => `unique${i}`).join(' ') },
		{ id: '/short/', text: 'too short' },
	], { ignore: ['Austin', 'Dallas'] });
	assert.equal(res.length, 3);
	assert.deepEqual([res[0].a, res[0].b], ['/a/', '/b/']);
	assert.ok(res.every((p) => p.a !== '/short/' && p.b !== '/short/'));
	assert.equal(res[2].score, 0);
});

test('verdict thresholds', () => {
	assert.equal(verdict(WARN - 0.001), 'ok');
	assert.equal(verdict(WARN), 'warn');
	assert.equal(verdict(BLOCK), 'block');
});

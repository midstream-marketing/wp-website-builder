// How much two pages say the same thing, in the same words: overlap of their five-word phrases.
//
// Location pages that differ only by the city name score high; pages written from real local facts score low.
// The copy handbook (knowledge/handbook/02-COPY-AND-SEO.md, "Location pages are the standing trap") records
// rewritten area pages at about 5-7% on 5-word shingles. Used by audit/local.mjs (live pages) and, in phase 2,
// by the draft check before anything is published.
//
// Score = Jaccard index of the two sets of 5-word shingles: shared phrases / all distinct phrases, 0..1.

export const SHINGLE = 5;
export const WARN = 0.15;   // proposed limits - tune them on real pages before relying on them
export const BLOCK = 0.25;

/** Lower-case words, letters and digits only (keeps accented letters). */
export function words(text) {
	return String(text || '')
		.toLowerCase()
		.replace(/[^\p{L}\p{N}]+/gu, ' ')
		.trim()
		.split(' ')
		.filter(Boolean);
}

/**
 * Set of k-word phrases. `ignore` lists words to blank out first (the city and state names), so that two pages
 * that only swap "Austin" for "Dallas" are measured as the copies they are.
 */
export function shingles(text, k = SHINGLE, ignore = []) {
	const skip = new Set(ignore.flatMap((w) => words(w)));
	// One token per place, however many words its name has: "Austin" and "College Station" must blank out the same,
	// or a template that only swaps them would look different around every mention.
	const w = [];
	for (const x of words(text)) {
		const t = skip.has(x) ? '#place' : x;
		if (!(t === '#place' && w[w.length - 1] === '#place')) w.push(t);
	}
	const out = new Set();
	for (let i = 0; i + k <= w.length; i++) out.add(w.slice(i, i + k).join(' '));
	return out;
}

export function jaccard(a, b) {
	if (!a.size || !b.size) return 0;
	let shared = 0;
	const [small, large] = a.size <= b.size ? [a, b] : [b, a];
	for (const s of small) if (large.has(s)) shared++;
	return shared / (a.size + b.size - shared);
}

/**
 * Every pair of pages scored, highest first. pages = [{ id, text }]. Pages under minWords are skipped
 * (a page with almost no text is a different problem, reported elsewhere).
 */
export function pairs(pages, { ignore = [], minWords = 80 } = {}) {
	const sets = pages
		.filter((p) => words(p.text).length >= minWords)
		.map((p) => ({ id: p.id, set: shingles(p.text, SHINGLE, ignore) }));
	const out = [];
	for (let i = 0; i < sets.length; i++) {
		for (let j = i + 1; j < sets.length; j++) {
			const score = jaccard(sets[i].set, sets[j].set);
			out.push({ a: sets[i].id, b: sets[j].id, score: Math.round(score * 1000) / 1000 });
		}
	}
	return out.sort((x, y) => y.score - x.score);
}

export function verdict(score) {
	return score >= BLOCK ? 'block' : score >= WARN ? 'warn' : 'ok';
}

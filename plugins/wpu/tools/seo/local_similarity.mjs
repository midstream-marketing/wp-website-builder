#!/usr/bin/env node
// The uniqueness gate for location page drafts: how much each pair of pages repeats the other.
//
//   node tools/seo/local_similarity.mjs < input.json
//
// input:  { "pages": [ { "id": "roof-repair-austin", "text": "..." } ], "ignore": ["Austin", "Round Rock", "TX"] }
// output: { "warn": 0.15, "block": 0.25, "pairs": [ { "a", "b", "score", "verdict": "ok" | "warn" | "block" } ],
//           "skipped": ["<id of a page under 80 words>"] }
//
// Same measure as audit/local.mjs uses on the live site (lib/similarity.mjs), so a draft that passes here scores the
// same once it is published. Called by tools/seo/local_pages.py check; exits 1 only on bad input.
import { pairs, verdict, words, WARN, BLOCK } from '../../lib/similarity.mjs';

const MIN_WORDS = 80;

let raw = '';
process.stdin.setEncoding('utf8');
for await (const chunk of process.stdin) raw += chunk;

let input;
try {
	input = JSON.parse(raw);
} catch (e) {
	console.error(`local_similarity: input is not JSON (${e.message})`);
	process.exit(1);
}
const pages = Array.isArray(input.pages) ? input.pages.filter((p) => p && typeof p.id === 'string') : null;
if (!pages) {
	console.error('local_similarity: input needs "pages": [ { "id", "text" } ]');
	process.exit(1);
}

const ignore = Array.isArray(input.ignore) ? input.ignore.map(String) : [];
const out = pairs(pages.map((p) => ({ id: p.id, text: String(p.text || '') })), { ignore, minWords: MIN_WORDS })
	.map((p) => ({ ...p, verdict: verdict(p.score) }));
const skipped = pages.filter((p) => words(p.text).length < MIN_WORDS).map((p) => p.id);

process.stdout.write(JSON.stringify({ warn: WARN, block: BLOCK, pairs: out, skipped }));

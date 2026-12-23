// audit/local.mjs against a small fake site served on this machine.   node --test tests/local/
//
// Needs a browser (Chrome, or Playwright's Chromium). Skips with a message when neither can start.
import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const PLUGIN = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');

/* Text that is different on every page: real local facts would do this; here, numbered words. */
const unique = (seed, n = 340) => Array.from({ length: n }, (_, i) => `w${seed}x${(i * 7919 + seed * 104729) % 100003}`).join(' ');
const swapped = (city) => Array.from({ length: 40 }, (_, i) =>
	`Our ${city} roofers fixed leak number ${i} for neighbours across ${city} with care and a warranty.`).join(' ');

const ld = (o) => `<script type="application/ld+json">${JSON.stringify(o)}</script>`;
const biz = (phone) => ({
	'@context': 'https://schema.org', '@type': 'RoofingContractor', name: 'Austin Roofing Pros', telephone: phone,
	address: { '@type': 'PostalAddress', streetAddress: '100 Congress Avenue', addressLocality: 'Austin', addressRegion: 'TX', postalCode: '78701' },
	geo: { '@type': 'GeoCoordinates', latitude: 30.2672, longitude: -97.7431 }, areaServed: ['Austin'],
	openingHoursSpecification: [{ '@type': 'OpeningHoursSpecification', dayOfWeek: 'Monday', opens: '08:00', closes: '17:00' }],
});
const page = (title, body, extra = '') => `<!doctype html><html><head><title>${title}</title>${extra}</head><body>
<header><nav><a href="/">Home</a> <a href="/areas/">Areas</a> <a href="tel:+15125550100">Call</a></nav></header>
<main><h1>${title}</h1>${body}</main><footer>Austin Roofing Pros, 100 Congress Ave, Austin</footer></body></html>`;

const PAGES = {
	'/': page('Austin Roofing Pros', `<p>${unique(1, 120)}</p><a href="/areas/">Where we work</a> <a href="/about/">About</a>`),
	'/about/': page('About Austin Roofing Pros', `<p>${unique(4, 200)}</p>`),
	'/blog/storm-tips/': page('5 storm tips for Austin homeowners', `<p>${unique(5, 400)}</p>`),
	'/areas/': page('Areas we serve', `<p>${unique(2, 80)}</p><ul>
		<li><a href="/roof-repair-austin/">Austin</a></li><li><a href="/roof-repair-round-rock/">Round Rock</a></li>
		<li><a href="/roof-repair-georgetown">Georgetown</a></li></ul>`),
	'/roof-repair-austin/': page('Roof repair in Austin', `<p>${unique(3)}</p><a href="tel:+1-512-555-0100">Call</a>
		<iframe src="https://www.google.com/maps/embed?pb=1"></iframe>`, ld(biz('+1 512-555-0100'))),
	'/roof-repair-round-rock/': page('Roof repair in Round Rock', `<p>${swapped('Round Rock')}</p><a href="tel:5125550999">Call</a>
		<a href="https://maps.app.goo.gl/abc">Directions</a>`, ld(biz('512-555-0999'))),
	'/roof-repair-georgetown/': page('Roof repair in Georgetown', `<p>${swapped('Georgetown')}</p>`),
	'/roof-repair-pflugerville/': page('Roof repair in Pflugerville', `<p>Short page.</p><a href="tel:+15125550100">Call</a>`,
		ld({ '@context': 'https://schema.org', '@type': 'Service', name: 'Roof repair',
			provider: { ...biz('+1 512 555 0100'), '@type': 'HomeAndConstructionBusiness' } })),
};

async function browserWorks() {
	for (const opts of [{ channel: 'chrome' }, {}]) {
		try { const b = await chromium.launch({ ...opts, headless: true }); await b.close(); return true; } catch { /* next */ }
	}
	return false;
}

test('audit/local.mjs finds the planted problems and passes the good page', async (t) => {
	if (!(await browserWorks())) { t.skip('no browser available (install Google Chrome)'); return; }

	const srv = http.createServer((req, res) => {
		const p = new URL(req.url, 'http://x').pathname;
		if (PAGES[p]) { res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }); res.end(PAGES[p]); }
		else { res.writeHead(404); res.end('nope'); }
	});
	await new Promise((r) => srv.listen(0, '127.0.0.1', r));
	const base = `http://127.0.0.1:${srv.address().port}`;

	const ws = fs.mkdtempSync(path.join(os.tmpdir(), 'wpu-local-audit-'));
	const site = path.join(ws, 'sites', 'acme');
	fs.mkdirSync(site, { recursive: true });
	fs.writeFileSync(path.join(site, 'site.json'), JSON.stringify({
		baseUrl: base,
		local: {
			business_name: 'Austin Roofing Pros',
			offices: [{ name: 'Austin HQ', address: '100 Congress Ave, Austin, TX 78701', phone: '+1 512-555-0100',
				cities: ['Austin,Texas,United States', 'Round Rock,Texas,United States', 'Georgetown,Texas,United States', 'Pflugerville,Texas,United States'] }],
		},
	}));

	fs.mkdirSync(path.join(site, 'shots'), { recursive: true });
	const pageUrls = Object.keys(PAGES).filter((p) => p !== '/' && !p.startsWith('/blog/')).map((p) => ({ url: base + p }));
	fs.writeFileSync(path.join(site, 'shots', 'url-inventory.json'), JSON.stringify({
		types: { page: pageUrls, post: [{ url: `${base}/blog/storm-tips/` }] },
	}));
	const runAudit = (args) => new Promise((resolve) => {
		const c = spawn(process.execPath, [path.join(PLUGIN, 'audit', 'local.mjs'), ...args], {
			env: { ...process.env, WPU_WORKSPACE: ws, WPU_SITE: 'acme' },
		});
		let stdout = '', stderr = '';
		c.stdout.on('data', (d) => (stdout += d));
		c.stderr.on('data', (d) => (stderr += d));
		const timer = setTimeout(() => c.kill(), 240000);
		c.on('close', (status) => { clearTimeout(timer); resolve({ status, stdout, stderr }); });
	});

	try {
		// async inside runAudit: the fake site is served from this same process, so a blocking spawn would never get an answer
		const r = await runAudit([]);
		assert.equal(r.status, 0, `audit failed:\n${r.stdout}\n${r.stderr}`);
		const out = JSON.parse(fs.readFileSync(path.join(site, 'shots', 'local.json'), 'utf8'));
		const F = out.findings;
		const has = (sev, area, p, re) => F.some((f) => f.sev === sev && f.area === area && f.path === p && (!re || re.test(f.msg)));
		const list = F.map((f) => `${f.sev} ${f.area} ${f.path} ${f.msg}`).join('\n');
		t.diagnostic(`findings:\n${list}`);

		assert.deepEqual(out.site.location_pages.sort(),
			['/roof-repair-austin/', '/roof-repair-georgetown/', '/roof-repair-pflugerville/', '/roof-repair-round-rock/']);
		assert.ok(F.some((f) => f.sev === 'high' && f.area === 'duplicate' && /roof-repair-(round-rock|georgetown)/.test(f.path)), `no duplicate found:\n${list}`);
		assert.ok(has('high', 'nap', '/roof-repair-round-rock/', /5125550999|555-0999/), `wrong markup phone not caught:\n${list}`);
		assert.ok(F.some((f) => f.area === 'nap' && /5125550999/.test(f.msg) && f.sev === 'med'), `stray phone not caught:\n${list}`);
		assert.ok(has('med', 'schema', '/roof-repair-georgetown/'), `missing LocalBusiness not caught:\n${list}`);
		assert.ok(has('low', 'conversion', '/roof-repair-georgetown/', /map/), `missing map not caught:\n${list}`);
		assert.ok(has('med', 'links', '/roof-repair-pflugerville/'), `orphan not caught:\n${list}`);
		assert.ok(has('low', 'content', '/roof-repair-pflugerville/'), `thin page not caught:\n${list}`);
		assert.ok(!F.some((f) => f.area === 'links' && f.path === '(site)'), `hub page exists but was reported missing:\n${list}`);
		assert.ok(!F.some((f) => f.path === '/roof-repair-austin/'), `the good page got findings:\n${list}`);
		assert.ok(!has('med', 'links', '/roof-repair-georgetown/'), `a link without the trailing slash was not counted:\n${list}`);
		assert.ok(!has('med', 'schema', '/roof-repair-pflugerville/'), `nested provider markup was missed:\n${list}`);

		// Only some pages named: links cannot be judged, so no hub or orphan findings.
		const named = await runAudit(['/roof-repair-austin/', '/roof-repair-round-rock/', '/roof-repair-pflugerville/']);
		assert.equal(named.status, 0, named.stderr);
		const F2 = JSON.parse(fs.readFileSync(path.join(site, 'shots', 'local.json'), 'utf8')).findings;
		assert.ok(!F2.some((f) => f.area === 'links'), `link findings on a partial run:\n${F2.map((f) => f.msg).join('\n')}`);
	} finally {
		srv.close();
		fs.rmSync(ws, { recursive: true, force: true });
	}
});

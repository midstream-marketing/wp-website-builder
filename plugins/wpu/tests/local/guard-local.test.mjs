// hooks/guard.mjs on location page commands: a plain dry run passes, anything that can change the live site asks.
//   node --test tests/local/guard-local.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const GUARD = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'hooks', 'guard.mjs');

function decision(command, tool = 'Bash') {
	const r = spawnSync(process.execPath, [GUARD], { input: JSON.stringify({ tool_name: tool, tool_input: { command } }), encoding: 'utf8' });
	return r.stdout ? JSON.parse(r.stdout).hookSpecificOutput.permissionDecision : 'allow';
}

const SPACED = '"C:/Users/Some One/.claude/plugins/wpu/scripts/rlocal.ps1"';

test('a plain dry run of push passes, also from a folder with a space in its name', () => {
	assert.equal(decision('powershell -File C:/wpu/scripts/rlocal.ps1 push sites/acme/local/build/r1/manifest.json'), 'allow');
	assert.equal(decision(`powershell -File ${SPACED} push sites/acme/local/build/r1/manifest.json`), 'allow');
	assert.equal(decision(`$env:WPU_SITE = "acme"; powershell -File ${SPACED} push m.json`, 'PowerShell'), 'allow');
});

test('apply, publish, undo and anything chained ask', () => {
	for (const c of [
		`powershell -File ${SPACED} push m.json apply`,
		`powershell -File ${SPACED} push m.json APPLY`,
		`powershell -File ${SPACED} publish m.json`,
		`powershell -File ${SPACED} undo m.json apply`,
		`powershell -File ${SPACED} push m.json; echo done`,
		`powershell -File ${SPACED} push m.json | Out-Null`,
	]) assert.equal(decision(c), 'ask', c);
});

test('escaped or encoded commands ask', () => {
	assert.equal(decision('cmd //c "powershell -File scripts\\rl^ocal.ps1 publish m.json ap^ply"'), 'ask');
	assert.equal(decision('powershell -EncodedCommand cABvAHcAZQByAHMAaABlAGwAbAA='), 'ask');
	assert.equal(decision('powershell -enc abc'), 'ask');
});

test('unrelated commands are not touched', () => {
	assert.equal(decision('git log --oneline -3'), 'allow');
	assert.equal(decision('python tools/seo/local_pages.py check'), 'allow');
});

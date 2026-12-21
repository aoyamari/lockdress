import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { runCrew, runDirectory } from '../orchestrator/closed-loop.mjs';

const handoff = {pr: 42, sha: 'a'.repeat(40), replay: 'abcd1234abcd1234', verified: true};
function setup({badPr = false, pass = true, refuse = false} = {}) {
  const calls = [], requests = [], events = [];
  const provider = { id: 'test-only', supports: ['text'], async generate(req) {
    const first = requests.length === 0;
    assert.equal(req.toolChoice, 'required');
    assert.deepEqual(req.tools.map(t => t.name), [first ? 'rehearse_publish' : 'watch_gate']);
    requests.push(req.messages);
    if (refuse) return {content: 'Hold for review'};
    return {content: '', toolCalls: [{id: first ? 'call_a' : 'call_b',
      name: first ? 'rehearse_publish' : 'watch_gate',
      arguments: first ? {} : {pr: badPr ? 8 : 42}}]};
  }};
  const work = async (role, pr) => {
    calls.push([role, pr]);
    return role === 'publisher' ? handoff : {state: pass ? 'pass' : 'needs-human', pr};
  };
  const dir = mkdtempSync(join(tmpdir(), 'crew-'));
  return {calls,requests,events,run: () => runCrew({provider,dir,work,record: e => events.push(e)})};
}

test('Omega delivers the verified PR and its exact SHA to a different agent', async () => {
  const s = setup();
  await s.run();
  assert.deepEqual(s.calls, [['publisher', undefined], ['watcher',42]]);
  assert.equal(s.requests.length,2);
  assert.deepEqual(s.events.filter(e => e.modelTurn).map(e => e.actions), [['rehearse_publish'], ['watch_gate']]);
  assert.ok(JSON.stringify(s.requests[1]).includes(handoff.sha));
  assert.ok(s.events.some(e => e.status === 'succeeded'));
});
test('wrong PR, missing action or non-passing gate cannot finish green', async () => {
  for (const opts of [{badPr:true},{refuse:true},{pass:false}]) {
    const s = setup(opts);
    await assert.rejects(s.run);
    if (!('pass' in opts)) assert.ok(!s.calls.some(c => c[0] === 'watcher'));
  }
});
test('only new closed-loop run names are accepted', () => {
  for (const name of ['2026-12-20', '../escape', '2026-12-21-closed-loop/../x']) assert.throws(() => runDirectory(name));
  assert.ok(runDirectory('2026-12-21-closed-loop').endsWith('/runs/2026-12-21-closed-loop'));
});

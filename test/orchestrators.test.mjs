import assert from 'node:assert/strict';
import cp from 'node:child_process';
import { EventEmitter } from 'node:events';
import fs, { appendFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { syncBuiltinESMExports } from 'node:module';
import { basename, join } from 'node:path';
import { test } from 'node:test';
import url from 'node:url';

const repo = join(import.meta.dirname, '..');
const slugs = ['c01_alpha', 'c02_beta'];
const json = path => JSON.parse(readFileSync(path, 'utf8'));
const lines = path => readFileSync(path, 'utf8').trim().split('\n').map(line => JSON.parse(line));

function run(t, script, args, { fail = '', error = false } = {}) {
  const root = mkdtempSync(join(repo, 'runs/ci-omega-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const name = `2099-01-01-${basename(root)}`;
  const out = join(root, script === 'night' ? 'runs' : 'runs/plug', name);
  for (const slug of slugs) {
    const dir = join(root, 'corpus', slug);
    mkdirSync(dir, { recursive: true });
    writeFileSync(join(dir, 'meta.json'), '{}');
    writeFileSync(join(dir, 'tirion_rewrite.py'), `# ${slug}\n`);
  }
  mkdirSync(join(root, 'corpus/ignored'));
  const entry = join(repo, 'orchestrator', `${script}.mjs`);
  const work = join(repo, 'runs/.test-work', basename(root));
  mkdirSync(work, { recursive: true });
  t.after(() => rmSync(work, { recursive: true, force: true }));
  const env = {
    HOME: work, TMPDIR: work, XDG_CACHE_HOME: work, PATH: root, OMEGA_STORE_ENCRYPTION: 'off',
    LOCKDRESS_NIGHT_DEADLINE_EPOCH: '1', FAIL_STEP: fail,
  };
  if (process.env.NODE_V8_COVERAGE) env.NODE_V8_COVERAGE = process.env.NODE_V8_COVERAGE;
  const child = cp.spawnSync(process.execPath, [
    '--import', `${import.meta.url}?preload`, entry, '--name', name,
    ...args.map(arg => arg === 'night/{name}' ? `night/${name}` : arg),
  ], { cwd: root, env, encoding: 'utf8', timeout: 30000 });
  assert.ifError(child.error);
  assert.equal(child.status, error ? 1 : 0, child.stderr || child.stdout);
  return { ...child, name, root, out };
}

if (import.meta.url.endsWith('?preload')) {
  // Keep the real module URLs for V8 coverage. Only relocate the CLI's ROOT
  // calculation. Node 22's --permission suppresses subprocess V8 coverage,
  // so guard the CLI output directory before its first write instead.
  const root = process.cwd();
  const mkdir = fs.mkdirSync;
  fs.mkdirSync = (path, ...args) => {
    assert.ok(path.startsWith(join(root, 'runs') + '/'), `unexpected output path ${path}`);
    return mkdir(path, ...args);
  };
  const original = url.fileURLToPath;
  url.fileURLToPath = (...args) => {
    const path = original(...args);
    return path === process.argv[1] ? join(root, 'orchestrator', basename(path)) : path;
  };
  function record(command, args, options) {
    assert.equal(command, join(root, '.venv/bin/python'));
    assert.equal(options.cwd, root);
    assert.equal(options.env.LOCKDRESS_PLUG, '1');
    assert.equal(options.env.PYTHONPATH, root);
    assert.equal(args[0], '-m');
    appendFileSync('calls.jsonl', JSON.stringify(args) + '\n');
  }
  cp.spawnSync = (command, args, options) => {
    if (command === '/usr/bin/git') {
      assert.deepEqual(args.slice(0, 2), ['-C', root]);
      assert.ok(['rev-parse', 'status'].includes(args[2]));
      return { status: 0, stdout: args[2] === 'rev-parse' ? 'fixture-head\n' : '' };
    }
    record(command, args, options);
    assert.equal(args[2], 'sweep');
    if (process.env.FAIL_STEP === 'sweep') return { status: 2, stderr: 'fixture sweep error' };
    return { status: 0, stdout: '{"dropped":[]}' };
  };
  cp.spawn = (command, args, options) => {
    record(command, args, options);
    const proc = Object.assign(new EventEmitter(), { stdout: new EventEmitter(), stderr: new EventEmitter() });
    const flag = key => args.includes(key) ? args[args.indexOf(key) + 1] : undefined;
    const action = args[1] === 'lockdress_py.verify_run' ? 'verify' : args[2];
    const step = action === 'step' ? flag('--step') : action;
    const label = flag('--label');
    queueMicrotask(() => {
      if (step === process.env.FAIL_STEP || (action === 'heartbeat' && label === 'i1')) {
        proc.stderr.emit('data', 'fixture failure');
        proc.emit('close', 7);
        return;
      }
      const result = { ran: true };
      if (action === 'step') result.key = `${basename(flag('--migration'))}|${step}`;
      if (action === 'entry') Object.assign(result, { skipped: 'deadline', ran: false });
      if (action === 'tirion') result.tirion = 'tirion_unavailable';
      if (action === 'verify') result.verify_ok = true;
      if (action === 'heartbeat') Object.assign(result, { ran: label !== 'i2', pushed: label === 'final' });
      proc.stdout.emit('data', `diagnostic\n${JSON.stringify(result)}\n`);
      proc.emit('close', 0);
    });
    return proc;
  };
  syncBuiltinESMExports();
} else {
  test('pipeline runs all stages in order per migration', t => {
    const { out, root, name, stdout } = run(t, 'pipeline', ['--scale', '10k', '--profile', 'idle', ...slugs.map(s => `corpus/${s}`)]);
    assert.equal(stdout.trim(), `pipeline ${name}: succeeded`);
    const [record] = json(join(out, 'omega-store.json'));
    assert.equal(record.status, 'succeeded');
    assert.ok(record.run.checkpoints.length > 1);
    assert.ok(record.run.steps.length >= 8);
    assert.deepEqual(json(join(out, 'pipeline.json')), { status: 'succeeded', steps: record.run.steps.length });
    const events = lines(join(out, 'events.jsonl'));
    assert.deepEqual(events[0].sweep, { dropped: [] });
    assert.equal(events.at(-1).status, 'succeeded');
    const stages = ['lint', 'load', 'correct', 'report'];
    assert.deepEqual(events.slice(1, -1).map(e => e.key), slugs.flatMap(s => stages.map(step => `${s}|${step}`)));
    const calls = lines(join(root, 'calls.jsonl'));
    assert.deepEqual(calls.shift(), ['-m', 'lockdress_py.trial', 'sweep']);
    assert.deepEqual(calls, slugs.flatMap(s => stages.map(step => [
      '-m', 'lockdress_py.trial', 'step', '--ledger', join(out, 'ledger.jsonl'), '--out', out,
      '--migration', join(root, 'corpus', s), '--scale', '10k', '--profile', 'idle', '--step', step,
    ])));
  });

  test('night rotates rewrites and tolerates failed and replayed heartbeats', t => {
    const { out, root, name, stdout } = run(t, 'night', [
      '--iterations', '2', '--crash', slugs[0], '--heartbeat-branch', 'night/{name}',
    ]);
    const expected = [
      'i1__c01_alpha', 'i1__c02_beta', 'crash__c01_alpha', 'i1__tirion__c01_alpha', 'heartbeat__i1',
      'i2__c01_alpha', 'i2__c02_beta', 'i2__tirion__c02_beta', 'heartbeat__i2', 'morning_report', 'verify_run',
    ];
    assert.equal(stdout.trim(), `night ${name}: succeeded (${expected.length} steps)`);
    assert.deepEqual(json(join(out, 'night.json')), { status: 'succeeded', steps: expected.length, name });
    const [record] = json(join(out, 'omega-store.json'));
    assert.equal(record.status, 'succeeded');
    assert.ok(record.run.checkpoints.length > 1);
    assert.ok(record.run.steps.length >= expected.length);
    const events = lines(join(out, 'events.jsonl'));
    const start = events[0];
    assert.equal(start.git_head, 'fixture-head');
    assert.equal(start.git_dirty, false);
    assert.equal(start.deadline_epoch, 1);
    assert.deepEqual(Object.keys(start.corpus_sha256), slugs.map(s => `corpus/${s}/tirion_rewrite.py`));
    assert.deepEqual(start.tirion_rewrite_sha256, start.corpus_sha256);
    const steps = events.filter(e => e.event === 'step');
    assert.deepEqual(steps.map(e => e.step), expected);
    assert.equal(steps[0].skipped, 'deadline');
    assert.equal(steps[2].injected_crash, true);
    assert.equal(steps[8].ran, false);
    assert.equal(steps.at(-1).verify_ok, true);
    assert.deepEqual(events.filter(e => e.event === 'tirion_unavailable').map(e => e.key), [expected[3], expected[7]]);
    const beats = events.filter(e => e.event === 'heartbeat');
    assert.deepEqual(beats.map(e => e.label), ['i1', 'final']);
    assert.equal(beats[0].error, 'rc=7: fixture failure');
    assert.equal(beats[1].pushed, true);
    assert.equal(events.at(-2).status, 'succeeded');
    const calls = lines(join(root, 'calls.jsonl'));
    assert.deepEqual(calls[0], ['-m', 'lockdress_py.night', 'sweep']);
    assert.deepEqual(calls.slice(-3, -1), Array(2).fill(['-m', 'lockdress_py.verify_run', out]));
    assert.deepEqual(calls.at(-1), ['-m', 'lockdress_py.night', 'heartbeat', '--branch', `night/${name}`,
      '--name', name, '--run-dir', out, '--label', 'final', '--ledger', join(out, 'ledger.jsonl')]);
  });

  for (const [script, args, fail] of [
    ['pipeline', ['corpus/c01_alpha'], 'load'],
    ['night', ['--slugs', slugs[0], '--crash', '', '--tirion', 'off'], 'entry'],
  ]) {
    test(`${script} persists a failed workflow and stops on ${fail} error`, t => {
      const { root, out, stderr } = run(t, script, args, { fail, error: true });
      assert.match(stderr, /rc=7: fixture failure/);
      assert.equal(json(join(out, `${script}.json`)).status, 'failed');
      assert.equal(json(join(out, 'omega-store.json'))[0].status, 'failed');
      const events = lines(join(out, 'events.jsonl'));
      assert.equal(events.at(-1).status, 'failed');
      const calls = lines(join(root, 'calls.jsonl'));
      if (script === 'night') {
        assert.deepEqual(calls.map(a => a[2]), ['sweep', 'entry']);
        assert.equal(events[1].event, 'step_failed');
        assert.equal(events[1].key, 'i1__c01_alpha');
        assert.equal(events[1].rc, 7);
      } else {
        assert.deepEqual(calls.slice(1).map(a => a.at(-1)), ['lint', 'load']);
        assert.equal(events[1].key, 'c01_alpha|lint');
      }
    });
    test(`${script} aborts before starting Omega on sweep failure`, t => {
      const { root, out, stderr } = run(t, script, args, { fail: 'sweep', error: true });
      assert.match(stderr, /sweep failed: fixture sweep error/);
      assert.equal(lines(join(root, 'calls.jsonl')).length, 1);
      assert.ok(!existsSync(join(out, 'events.jsonl')));
      assert.ok(!existsSync(join(out, 'omega-store.json')));
    });
  }

  for (const [script, args, message] of [
    ['pipeline', [], /usage: pipeline.mjs/],
    ['night', ['--unknown', 'x'], /unknown option --unknown/],
    ['night', ['--name', 'invalid'], /usage: night.mjs/],
    ['night', ['--heartbeat-branch', 'invalid'], /--heartbeat-branch must look like/],
  ]) {
    test(`${script} rejects ${args.join(' ') || 'missing migrations'} before sweep`, t => {
      const { root, stderr } = run(t, script, args, { error: true });
      assert.match(stderr, message);
      assert.ok(!existsSync(join(root, 'calls.jsonl')));
      assert.ok(!existsSync(join(root, 'runs')));
    });
  }
}

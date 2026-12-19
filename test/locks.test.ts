import { test } from 'node:test';
import assert from 'node:assert/strict';
import { LOCK_MODES, blocksTraffic, conflicts, isLockMode } from '../src/locks.ts';

test('conflict matrix is symmetric', () => {
  for (const a of LOCK_MODES) {
    for (const b of LOCK_MODES) {
      assert.equal(conflicts(a, b), conflicts(b, a), `${a} vs ${b}`);
    }
  }
});

test('plain CREATE INDEX (ShareLock) blocks writes but not reads', () => {
  assert.deepEqual(blocksTraffic('ShareLock'), { reads: false, writes: true });
});

test('CREATE INDEX CONCURRENTLY (ShareUpdateExclusiveLock) blocks neither', () => {
  assert.deepEqual(blocksTraffic('ShareUpdateExclusiveLock'), { reads: false, writes: false });
});

test('AccessExclusiveLock blocks everything', () => {
  assert.deepEqual(blocksTraffic('AccessExclusiveLock'), { reads: true, writes: true });
});

test('isLockMode', () => {
  assert.equal(isLockMode('ShareLock'), true);
  assert.equal(isLockMode('NopeLock'), false);
});

test('strongest', async () => {
  const { strongest } = await import('../src/locks.ts');
  assert.equal(strongest(['RowShareLock', 'ShareLock', 'AccessShareLock']), 'ShareLock');
  assert.equal(strongest([]), undefined);
});

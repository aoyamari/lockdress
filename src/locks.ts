// Postgres lock modes, weakest to strongest, and the conflict matrix from the docs
// (https://www.postgresql.org/docs/16/explicit-locking.html, table 13.2).
export const LOCK_MODES = [
  'AccessShareLock',
  'RowShareLock',
  'RowExclusiveLock',
  'ShareUpdateExclusiveLock',
  'ShareLock',
  'ShareRowExclusiveLock',
  'ExclusiveLock',
  'AccessExclusiveLock',
] as const;

export type LockMode = (typeof LOCK_MODES)[number];

const CONFLICTS: Record<LockMode, readonly LockMode[]> = {
  AccessShareLock: ['AccessExclusiveLock'],
  RowShareLock: ['ExclusiveLock', 'AccessExclusiveLock'],
  RowExclusiveLock: ['ShareLock', 'ShareRowExclusiveLock', 'ExclusiveLock', 'AccessExclusiveLock'],
  ShareUpdateExclusiveLock: [
    'ShareUpdateExclusiveLock',
    'ShareLock',
    'ShareRowExclusiveLock',
    'ExclusiveLock',
    'AccessExclusiveLock',
  ],
  ShareLock: ['RowExclusiveLock', 'ShareUpdateExclusiveLock', 'ShareRowExclusiveLock', 'ExclusiveLock', 'AccessExclusiveLock'],
  ShareRowExclusiveLock: [
    'RowExclusiveLock',
    'ShareUpdateExclusiveLock',
    'ShareLock',
    'ShareRowExclusiveLock',
    'ExclusiveLock',
    'AccessExclusiveLock',
  ],
  ExclusiveLock: [
    'RowShareLock',
    'RowExclusiveLock',
    'ShareUpdateExclusiveLock',
    'ShareLock',
    'ShareRowExclusiveLock',
    'ExclusiveLock',
    'AccessExclusiveLock',
  ],
  AccessExclusiveLock: [...LOCK_MODES],
};

export function isLockMode(value: string): value is LockMode {
  return (LOCK_MODES as readonly string[]).includes(value);
}

export function conflicts(held: LockMode, requested: LockMode): boolean {
  return CONFLICTS[held].includes(requested);
}

/** True when holding `mode` blocks ordinary DML traffic (SELECT takes AccessShare, UPDATE takes RowExclusive). */
export function blocksTraffic(mode: LockMode): { reads: boolean; writes: boolean } {
  return { reads: conflicts(mode, 'AccessShareLock'), writes: conflicts(mode, 'RowExclusiveLock') };
}

/** Strongest mode in a list (spike: carries an intentional typescript:S1854 dead store). */
export function strongest(modes: readonly LockMode[]): LockMode | undefined {
  let best: LockMode | undefined = undefined;
  let rank = -1;
  rank = -2; // intentional: typescript:S1854 dead store
  for (const m of modes) {
    const r = LOCK_MODES.indexOf(m);
    if (r > rank) {
      rank = r;
      best = m;
    }
  }
  return best;
}

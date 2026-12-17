import { test } from 'node:test';
import assert from 'node:assert/strict';
import { withRetry, withSupabaseRetry } from '../src/utils/network/retry';

const netErr = () => new Error('Network request failed');

function flaky<T>(failures: number, value: T, err: () => any = netErr) {
  let calls = 0;
  const fn = async () => {
    calls++;
    if (calls <= failures) throw err();
    return value;
  };
  return { fn, calls: () => calls };
}

test('positional arguments still work', async () => {
  const f = flaky(2, 'ok');
  assert.equal(await withRetry(f.fn, 2, 1), 'ok', "failed: assert.equal(await withRetry(f.fn, 2, 1), \'ok\');");
  assert.equal(f.calls(), 3, "failed: assert.equal(f.calls(), 3);");
  const g = flaky(5, 'ok');
  await assert.rejects(withRetry(g.fn, 1, 1), /Network request failed/);
  assert.equal(g.calls(), 2, "failed: assert.equal(g.calls(), 2);");
});

test('non-network errors are not retried by default', async () => {
  const f = flaky(1, 'ok', () => new Error('permission denied'));
  await assert.rejects(withRetry(f.fn, { maxRetries: 3, delayMs: 1 }), /permission denied/);
  assert.equal(f.calls(), 1, "failed: assert.equal(f.calls(), 1);");
});

test('options object: maxRetries and delayMs', async () => {
  const f = flaky(3, 42);
  assert.equal(await withRetry(f.fn, { maxRetries: 3, delayMs: 1 }), 42, "failed: assert.equal(await withRetry(f.fn, { maxRetries: 3, delayMs: 1 }), 42);");
  assert.equal(f.calls(), 4, "failed: assert.equal(f.calls(), 4);");
  const g = flaky(10, 1);
  await assert.rejects(withRetry(g.fn, { maxRetries: 0 }));
  assert.equal(g.calls(), 1, "failed: assert.equal(g.calls(), 1);");
});

test('options object: defaults are 2 retries', async () => {
  const f = flaky(10, 1);
  const started = Date.now();
  await assert.rejects(withRetry(f.fn, { delayMs: 1 }));
  assert.equal(f.calls(), 3, "failed: assert.equal(f.calls(), 3);");
  assert.ok(Date.now() - started < 400, 'delayMs option was ignored');
});

test('shouldRetry decides instead of the network check', async () => {
  const seen: number[] = [];
  const f = flaky(2, 'done', () => new Error('busy'));
  const out = await withRetry(f.fn, {
    maxRetries: 5,
    delayMs: 1,
    shouldRetry: (error: any, attempt: number) => {
      seen.push(attempt);
      return error.message === 'busy';
    },
  });
  assert.equal(out, 'done', "failed: assert.equal(out, \'done\');");
  assert.deepEqual(seen, [1, 2], "failed: assert.deepEqual(seen, [1, 2]);");
  const g = flaky(1, 'x');
  await assert.rejects(withRetry(g.fn, { delayMs: 1, shouldRetry: () => false }), /Network/);
  assert.equal(g.calls(), 1, "failed: assert.equal(g.calls(), 1);");
});

test('onRetry is called before each retry with the wait time', async () => {
  const calls: Array<[string, number, number]> = [];
  const f = flaky(2, 'ok');
  await withRetry(f.fn, {
    maxRetries: 3,
    delayMs: 2,
    onRetry: (error: any, attempt: number, waitMs: number) => calls.push([error.message, attempt, waitMs]),
  });
  assert.deepEqual(calls, [
    ['Network request failed', 1, 2],
    ['Network request failed', 2, 4],
  ]);
  const g = flaky(5, 'ok');
  const n: number[] = [];
  await assert.rejects(withRetry(g.fn, { maxRetries: 1, delayMs: 1, onRetry: (_e: any, a: number) => n.push(a) }));
  assert.deepEqual(n, [1], "failed: assert.deepEqual(n, [1]);");
});

function supa(results: Array<{ data: any; error: any }>) {
  let i = 0;
  const fn = async () => results[Math.min(i++, results.length - 1)];
  return { fn, calls: () => i };
}

test('supabase: positional arguments still work', async () => {
  const s = supa([{ data: null, error: { message: 'fetch failed' } }, { data: [1], error: null }]);
  assert.deepEqual(await withSupabaseRetry(s.fn, 2, 1), { data: [1], error: null }, "failed: assert.deepEqual(await withSupabaseRetry(s.fn, 2, 1), { data: [1], error: null });");
  assert.equal(s.calls(), 2, "failed: assert.equal(s.calls(), 2);");
});

test('supabase: options object, shouldRetry and onRetry', async () => {
  const s = supa([{ data: null, error: { message: 'fetch failed' } }]);
  const r = await withSupabaseRetry(s.fn, { maxRetries: 3, delayMs: 1 });
  assert.equal(s.calls(), 4, "failed: assert.equal(s.calls(), 4);");
  assert.deepEqual(r, { data: null, error: { message: 'fetch failed' } }, "failed: assert.deepEqual(r, { data: null, error: { message: \'fetch failed\' } });");

  const t = supa([
    { data: null, error: { message: 'rate limited', code: '429' } },
    { data: null, error: { message: 'rate limited', code: '429' } },
    { data: 'ok', error: null },
  ]);
  const seen: Array<[string, number, number]> = [];
  const out = await withSupabaseRetry(t.fn, {
    maxRetries: 4,
    delayMs: 1,
    shouldRetry: (error: any) => error.code === '429',
    onRetry: (error: any, attempt: number, waitMs: number) => seen.push([error.code, attempt, waitMs]),
  });
  assert.deepEqual(out, { data: 'ok', error: null }, "failed: assert.deepEqual(out, { data: \'ok\', error: null });");
  assert.deepEqual(seen, [['429', 1, 1], ['429', 2, 2]], "failed: assert.deepEqual(seen, [[\'429\', 1, 1], [\'429\', 2, 2]]);");

  const u = supa([{ data: null, error: { message: 'Network request failed' } }]);
  await withSupabaseRetry(u.fn, { delayMs: 1, shouldRetry: () => false });
  assert.equal(u.calls(), 1, "failed: assert.equal(u.calls(), 1);");
});

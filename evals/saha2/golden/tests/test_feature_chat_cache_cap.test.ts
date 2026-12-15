import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as cache from '../src/utils/chat/chatCache';

const msgs = (n: number, room = 'r'): any[] => Array.from({ length: n }, (_, i) => ({ id: `${room}-${i}`, text: String(i) }));
const fill = (prefix: string, n: number) => {
  for (let i = 0; i < n; i++) cache.setCachedMessages(`${prefix}${i}`, msgs(1, `${prefix}${i}`));
};

test('constants are exported', () => {
  assert.equal((cache as any).MAX_CACHED_MESSAGES, 200, "failed: assert.equal((cache as any).MAX_CACHED_MESSAGES, 200);");
  assert.equal((cache as any).MAX_CACHED_ROOMS, 20, "failed: assert.equal((cache as any).MAX_CACHED_ROOMS, 20);");
});

test('keeps only the most recent 200 messages', () => {
  cache.setCachedMessages('big', msgs(250, 'big'));
  const got = cache.getCachedMessages('big');
  assert.equal(got.length, 200, "failed: assert.equal(got.length, 200);");
  assert.equal(got[0].id, 'big-50', "failed: assert.equal(got[0].id, 'big-50');");
  assert.equal(got[199].id, 'big-249', "failed: assert.equal(got[199].id, 'big-249');");
});

test('copy semantics and unknown room', () => {
  const input = msgs(3, 'c');
  cache.setCachedMessages('copy', input);
  input.push({ id: 'x' });
  const out = cache.getCachedMessages('copy');
  assert.equal(out.length, 3, "failed: assert.equal(out.length, 3);");
  out.pop();
  assert.equal(cache.getCachedMessages('copy').length, 3, "failed: assert.equal(cache.getCachedMessages('copy').length, 3);");
  assert.equal(cache.getCachedMessages('nope-room').length, 0, "failed: assert.equal(cache.getCachedMessages('nope-room').length, 0);");
});

test('evicts the least recently used room; a get counts as use', () => {
  fill('a', 20);
  cache.getCachedMessages('a0');
  cache.setCachedMessages('a20', msgs(1, 'a20'));
  assert.equal(cache.getCachedMessages('a1').length, 0, "failed: assert.equal(cache.getCachedMessages('a1').length, 0);");
  assert.equal(cache.getCachedMessages('a0').length, 1, "failed: assert.equal(cache.getCachedMessages('a0').length, 1);");
  assert.equal(cache.getCachedMessages('a20').length, 1, "failed: assert.equal(cache.getCachedMessages('a20').length, 1);");
});

test('a set on an existing room counts as use', () => {
  fill('b', 20);
  cache.setCachedMessages('b0', msgs(2, 'b0'));
  cache.setCachedMessages('b20', msgs(1, 'b20'));
  assert.equal(cache.getCachedMessages('b1').length, 0, "failed: assert.equal(cache.getCachedMessages('b1').length, 0);");
  assert.equal(cache.getCachedMessages('b0').length, 2, "failed: assert.equal(cache.getCachedMessages('b0').length, 2);");
});

test('clear still removes a room', () => {
  cache.setCachedMessages('gone', msgs(2, 'gone'));
  cache.clearCachedMessages('gone');
  assert.equal(cache.getCachedMessages('gone').length, 0, "failed: assert.equal(cache.getCachedMessages('gone').length, 0);");
});

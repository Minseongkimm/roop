import { test, beforeEach, afterEach, mock } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import * as expert from '../src/utils/expert/expertListCache';
import * as partner from '../src/utils/partner/partnerListCache';
import * as chat from '../src/utils/chat/chatListCache';

const T0 = 1_700_000_000_000;

beforeEach(() => {
  mock.timers.enable({ apis: ['Date'], now: T0 });
  expert.invalidateExpertListCache();
  partner.invalidatePartnerListCache();
  chat.invalidateChatListCache();
  chat.consumeChatListNeedsRefresh();
});
afterEach(() => mock.timers.reset());

const e = (id: string) => ({ id, name: 'n' + id }) as any;

test('expert cache: empty, set, copy semantics', () => {
  assert.equal(expert.getExpertListCache(), null, "failed: assert.equal(expert.getExpertListCache(), null);");
  assert.equal(expert.isExpertListFresh(1000), false, "failed: assert.equal(expert.isExpertListFresh(1000), false);");
  const items = [e('a'), e('b')];
  expert.setExpertListCache(items);
  items.push(e('c'));
  const got = expert.getExpertListCache()!;
  assert.deepEqual(got.map((x: any) => x.id), ['a', 'b'], "failed: assert.deepEqual(got.map((x: any) => x.id), [\'a\', \'b\']);");
  got.pop();
  assert.equal(expert.getExpertListCache()!.length, 2, "failed: assert.equal(expert.getExpertListCache()!.length, 2);");
});

test('expert cache: freshness and invalidate', () => {
  expert.setExpertListCache([e('a')]);
  mock.timers.tick(999);
  assert.equal(expert.isExpertListFresh(1000), true, "failed: assert.equal(expert.isExpertListFresh(1000), true);");
  mock.timers.tick(1);
  assert.equal(expert.isExpertListFresh(1000), false, "failed: assert.equal(expert.isExpertListFresh(1000), false);");
  expert.invalidateExpertListCache();
  assert.equal(expert.getExpertListCache(), null, "failed: assert.equal(expert.getExpertListCache(), null);");
  assert.equal(expert.isExpertListFresh(10_000_000), false, "failed: assert.equal(expert.isExpertListFresh(10_000_000), false);");
});

test('empty list is cached and fresh', () => {
  expert.setExpertListCache([]);
  assert.deepEqual(expert.getExpertListCache(), [], "failed: assert.deepEqual(expert.getExpertListCache(), []);");
  assert.equal(expert.isExpertListFresh(1000), true, "failed: assert.equal(expert.isExpertListFresh(1000), true);");
});

test('caches are independent of each other', () => {
  expert.setExpertListCache([e('x')]);
  assert.equal(partner.getPartnerListCache(), null, "failed: assert.equal(partner.getPartnerListCache(), null);");
  assert.equal(chat.getChatListCache(), null, "failed: assert.equal(chat.getChatListCache(), null);");
  assert.equal(partner.isPartnerListFresh(), false, "failed: assert.equal(partner.isPartnerListFresh(), false);");
  partner.setPartnerListCache([e('p')]);
  chat.setChatListCache([e('c')]);
  partner.invalidatePartnerListCache();
  assert.deepEqual(expert.getExpertListCache()!.map((x: any) => x.id), ['x'], "failed: assert.deepEqual(expert.getExpertListCache()!.map((x: any) => x.id), [\'x\']);");
  assert.deepEqual(chat.getChatListCache()!.map((x: any) => x.id), ['c'], "failed: assert.deepEqual(chat.getChatListCache()!.map((x: any) => x.id), [\'c\']);");
});

test('partner cache: default max age is 5 minutes', () => {
  partner.setPartnerListCache([e('a')]);
  mock.timers.tick(5 * 60 * 1000 - 1);
  assert.equal(partner.isPartnerListFresh(), true, "failed: assert.equal(partner.isPartnerListFresh(), true);");
  mock.timers.tick(1);
  assert.equal(partner.isPartnerListFresh(), false, "failed: assert.equal(partner.isPartnerListFresh(), false);");
  assert.equal(partner.isPartnerListFresh(10 * 60 * 1000), true, "failed: assert.equal(partner.isPartnerListFresh(10 * 60 * 1000), true);");
});

test('partner cache: add/update/remove', () => {
  partner.addPartnerToCache(e('z'));
  assert.equal(partner.getPartnerListCache(), null, "failed: assert.equal(partner.getPartnerListCache(), null);");
  partner.setPartnerListCache([e('a'), e('b')]);
  mock.timers.tick(4 * 60 * 1000);
  partner.addPartnerToCache(e('c'));
  assert.deepEqual(partner.getPartnerListCache()!.map((x: any) => x.id), ['c', 'a', 'b'], "failed: assert.deepEqual(partner.getPartnerListCache()!.map((x: any) => x.id), [\'c\', \'a\', \'b\']);");
  partner.updatePartnerInCache('a', { id: 'a', name: 'new' } as any);
  partner.updatePartnerInCache('missing', e('m'));
  assert.deepEqual(partner.getPartnerListCache()!.map((x: any) => x.name), ['nc', 'new', 'nb'], "failed: assert.deepEqual(partner.getPartnerListCache()!.map((x: any) => x.name), [\'nc\', \'new\', \'nb\']);");
  partner.removePartnerFromCache('b');
  partner.removePartnerFromCache('missing');
  assert.deepEqual(partner.getPartnerListCache()!.map((x: any) => x.id), ['c', 'a'], "failed: assert.deepEqual(partner.getPartnerListCache()!.map((x: any) => x.id), [\'c\', \'a\']);");
  // add/update/remove do not refresh the timestamp
  mock.timers.tick(60 * 1000);
  assert.equal(partner.isPartnerListFresh(), false, "failed: assert.equal(partner.isPartnerListFresh(), false);");
  partner.removePartnerFromCache('a');
  partner.invalidatePartnerListCache();
  partner.updatePartnerInCache('c', e('c'));
  partner.removePartnerFromCache('c');
  assert.equal(partner.getPartnerListCache(), null, "failed: assert.equal(partner.getPartnerListCache(), null);");
});

test('chat cache: needs-refresh flag', () => {
  assert.equal(chat.consumeChatListNeedsRefresh(), false, "failed: assert.equal(chat.consumeChatListNeedsRefresh(), false);");
  chat.markChatListNeedsRefresh();
  chat.markChatListNeedsRefresh();
  chat.invalidateChatListCache();
  assert.equal(chat.consumeChatListNeedsRefresh(), true, "failed: assert.equal(chat.consumeChatListNeedsRefresh(), true);");
  assert.equal(chat.consumeChatListNeedsRefresh(), false, "failed: assert.equal(chat.consumeChatListNeedsRefresh(), false);");
});

test('chat cache: preview moves room to top and refreshes timestamp', () => {
  chat.updateChatListPreview('r1', 'hi', 'now');
  assert.equal(chat.getChatListCache(), null, "failed: assert.equal(chat.getChatListCache(), null);");
  chat.setChatListCache([
    { id: 'r1', lastMessage: 'a', timestamp: 't1', other: 1 },
    { id: 'r2', lastMessage: 'b', timestamp: 't2' },
    { id: 'r3', lastMessage: 'c', timestamp: 't3' },
  ]);
  mock.timers.tick(900);
  chat.updateChatListPreview('r3', 'new msg', '방금');
  assert.deepEqual(chat.getChatListCache(), [
    { id: 'r3', lastMessage: 'new msg', timestamp: '방금' },
    { id: 'r1', lastMessage: 'a', timestamp: 't1', other: 1 },
    { id: 'r2', lastMessage: 'b', timestamp: 't2' },
  ]);
  mock.timers.tick(900);
  assert.equal(chat.isChatListFresh(1000), true, "failed: assert.equal(chat.isChatListFresh(1000), true);");
  chat.updateChatListPreview('nope', 'x', 'y');
  mock.timers.tick(200);
  assert.equal(chat.isChatListFresh(1000), false, "failed: assert.equal(chat.isChatListFresh(1000), false);");
  assert.equal(chat.getChatListCache()!.length, 3, "failed: assert.equal(chat.getChatListCache()!.length, 3);");
});

test('chat preview does not mutate arrays handed out earlier', () => {
  chat.setChatListCache([{ id: 'r1' }, { id: 'r2' }]);
  const before = chat.getChatListCache()!;
  chat.updateChatListPreview('r2', 'm', 't');
  assert.deepEqual(before.map((x: any) => x.id), ['r1', 'r2'], "failed: assert.deepEqual(before.map((x: any) => x.id), [\'r1\', \'r2\']);");
});

const read = (p: string) => readFileSync(new URL('../' + p, import.meta.url), 'utf8');

test('structure: one shared list-cache module used by all three caches', () => {
  assert.ok(existsSync(new URL('../src/utils/cache/listCache.ts', import.meta.url)), 'src/utils/cache/listCache.ts missing');
  const shared = read('src/utils/cache/listCache.ts');
  assert.match(shared, /export\s+(function|const)\s+createListCache\b/);
  for (const f of ['src/utils/expert/expertListCache.ts', 'src/utils/partner/partnerListCache.ts', 'src/utils/chat/chatListCache.ts']) {
    const src = read(f);
    assert.match(src, /from\s+['"]\.\.\/cache\/listCache['"]/, f + ' must import ../cache/listCache');
    assert.match(src, /createListCache/, f + ' must use createListCache');
    assert.doesNotMatch(src, /cachedAtMs|Date\.now\(/, f + ' still keeps its own timestamp');
    assert.doesNotMatch(src, /^let\s+cached/m, f + ' still keeps its own list variable');
  }
});

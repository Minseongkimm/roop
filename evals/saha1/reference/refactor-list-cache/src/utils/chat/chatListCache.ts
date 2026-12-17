import { createListCache } from '../cache/listCache';

const cache = createListCache<any>();
let needsRefresh: boolean = false;

export const getChatListCache = (): any[] | null => cache.get();
export const setChatListCache = (items: any[]): void => cache.set(items);
export const isChatListFresh = (maxAgeMs: number): boolean => cache.isFresh(maxAgeMs);
export const invalidateChatListCache = (): void => cache.invalidate();

export const markChatListNeedsRefresh = (): void => {
  needsRefresh = true;
};

export const consumeChatListNeedsRefresh = (): boolean => {
  if (needsRefresh) {
    needsRefresh = false;
    return true;
  }
  return false;
};

export const updateChatListPreview = (roomId: string, lastMessage: string, timestampLabel: string): void => {
  const current = cache.get();
  if (!current || !current.some((it: any) => it.id === roomId)) return;
  cache.touch(next => {
    const idx = next.findIndex((it: any) => it.id === roomId);
    const [item] = next.splice(idx, 1);
    // 최상단으로 이동 (최근 대화)
    return [{ ...item, lastMessage, timestamp: timestampLabel }, ...next];
  });
};

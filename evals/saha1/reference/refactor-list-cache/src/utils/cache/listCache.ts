export interface ListCache<T> {
  get: () => T[] | null;
  set: (items: T[]) => void;
  isFresh: (maxAgeMs: number) => boolean;
  invalidate: () => void;
  /** Replace the cached list without touching the timestamp (no-op when empty). */
  update: (fn: (items: T[]) => T[]) => void;
  /** Replace the cached list and mark it fresh (no-op when empty). */
  touch: (fn: (items: T[]) => T[]) => void;
}

export function createListCache<T>(): ListCache<T> {
  let items: T[] | null = null;
  let cachedAtMs: number | null = null;
  return {
    get: () => (items ? [...items] : null),
    set: next => {
      items = [...next];
      cachedAtMs = Date.now();
    },
    isFresh: maxAgeMs => {
      if (!cachedAtMs) return false;
      return Date.now() - cachedAtMs < maxAgeMs;
    },
    invalidate: () => {
      items = null;
      cachedAtMs = null;
    },
    update: fn => {
      if (items) items = fn([...items]);
    },
    touch: fn => {
      if (!items) return;
      items = fn([...items]);
      cachedAtMs = Date.now();
    },
  };
}

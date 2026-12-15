import { Expert } from '../../types/expert';
import { createListCache } from '../cache/listCache';

const cache = createListCache<Expert>();

export const getExpertListCache = (): Expert[] | null => cache.get();
export const setExpertListCache = (items: Expert[]): void => cache.set(items);
export const isExpertListFresh = (maxAgeMs: number): boolean => cache.isFresh(maxAgeMs);
export const invalidateExpertListCache = (): void => cache.invalidate();

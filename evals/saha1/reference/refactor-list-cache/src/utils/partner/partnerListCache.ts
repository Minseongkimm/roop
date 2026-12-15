import { PartnerSaju } from '../../types/partner';
import { createListCache } from '../cache/listCache';

const cache = createListCache<PartnerSaju>();

export const getPartnerListCache = (): PartnerSaju[] | null => cache.get();
export const setPartnerListCache = (items: PartnerSaju[]): void => cache.set(items);
export const isPartnerListFresh = (maxAgeMs: number = 5 * 60 * 1000): boolean => cache.isFresh(maxAgeMs);
export const invalidatePartnerListCache = (): void => cache.invalidate();

export const addPartnerToCache = (partner: PartnerSaju): void => {
  cache.update(items => [partner, ...items]);
};

export const updatePartnerInCache = (partnerId: string, updatedPartner: PartnerSaju): void => {
  cache.update(items => items.map(p => (p.id === partnerId ? updatedPartner : p)));
};

export const removePartnerFromCache = (partnerId: string): void => {
  cache.update(items => items.filter(p => p.id !== partnerId));
};

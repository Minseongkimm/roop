import { ChatMessage } from '../../types/chat';

export const MAX_CACHED_MESSAGES = 200;
export const MAX_CACHED_ROOMS = 20;

// Map keeps insertion order: the first key is the least recently used room.
const roomIdToMessages: Map<string, ChatMessage[]> = new Map();

export const getCachedMessages = (roomId: string): ChatMessage[] => {
  const cached: ChatMessage[] | undefined = roomIdToMessages.get(roomId);
  if (!cached) return [];
  roomIdToMessages.delete(roomId);
  roomIdToMessages.set(roomId, cached);
  return [...cached];
};

export const setCachedMessages = (roomId: string, messages: ChatMessage[]): void => {
  roomIdToMessages.delete(roomId);
  roomIdToMessages.set(roomId, messages.slice(-MAX_CACHED_MESSAGES));
  while (roomIdToMessages.size > MAX_CACHED_ROOMS) {
    const oldest: string = roomIdToMessages.keys().next().value as string;
    roomIdToMessages.delete(oldest);
  }
};

export const clearCachedMessages = (roomId: string): void => {
  roomIdToMessages.delete(roomId);
};

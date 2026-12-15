/**
 * 네트워크 에러 재시도 유틸리티
 */

/**
 * 네트워크 에러인지 확인
 */
function isNetworkError(error: any): boolean {
  if (!error) {
    return false;
  }

  const message =
    error?.message ||
    error?.error_description ||
    error?.error ||
    error?.details ||
    '';

  if (typeof message !== 'string') {
    return false;
  }

  const hasNetworkKeyword =
    message.includes('Network request failed') ||
    message.includes('Failed to fetch') ||
    message.includes('fetch failed') ||
    message.includes('NetworkError') ||
    message.includes('TypeError: Network') ||
    message.toLowerCase().includes('network');

  const hasNetworkCode =
    error?.code === 'ECONNREFUSED' ||
    error?.code === '' ||
    error?.code === 'NETWORK_ERROR';

  return hasNetworkKeyword || hasNetworkCode;
}

export interface RetryOptions {
  /** 최대 재시도 횟수 (기본값: 2) */
  maxRetries?: number;
  /** 재시도 간 기본 지연 (밀리초, 기본값: 500). n번째 재시도 전에는 delayMs * n 만큼 기다린다. */
  delayMs?: number;
  /** 재시도 여부 판단. 주어지면 네트워크 에러 검사 대신 사용한다. attempt는 1부터. */
  shouldRetry?: (error: any, attempt: number) => boolean;
  /** 재시도 직전에 호출 (attempt는 1부터, waitMs는 이번 대기 시간) */
  onRetry?: (error: any, attempt: number, waitMs: number) => void;
}

function resolveOptions(optionsOrMaxRetries: RetryOptions | number | undefined, delayMs: number | undefined) {
  const options: RetryOptions =
    typeof optionsOrMaxRetries === 'object' && optionsOrMaxRetries !== null
      ? optionsOrMaxRetries
      : { maxRetries: optionsOrMaxRetries, delayMs };
  return {
    maxRetries: options.maxRetries ?? 2,
    delayMs: options.delayMs ?? 500,
    shouldRetry: options.shouldRetry ?? ((error: any) => isNetworkError(error)),
    onRetry: options.onRetry,
  };
}

const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));

/**
 * 일반 Promise 함수에 대한 재시도 헬퍼
 */
export async function withRetry<T>(
  fn: () => Promise<T>,
  optionsOrMaxRetries?: RetryOptions | number,
  delayMs?: number
): Promise<T> {
  const opts = resolveOptions(optionsOrMaxRetries, delayMs);
  let lastError: any;
  for (let i = 0; i <= opts.maxRetries; i++) {
    try {
      return await fn();
    } catch (error: any) {
      lastError = error;
      if (i < opts.maxRetries && opts.shouldRetry(error, i + 1)) {
        const wait = opts.delayMs * (i + 1);
        opts.onRetry?.(error, i + 1, wait);
        await sleep(wait);
        continue;
      }
      throw error;
    }
  }
  throw lastError;
}

/**
 * Supabase 쿼리에 대한 재시도 헬퍼
 */
export async function withSupabaseRetry<TData>(
  fn: () => Promise<{ data: TData | null; error: any }>,
  optionsOrMaxRetries?: RetryOptions | number,
  delayMs?: number
): Promise<{ data: TData | null; error: any }> {
  const opts = resolveOptions(optionsOrMaxRetries, delayMs);
  let lastResult: { data: TData | null; error: any } | null = null;
  for (let i = 0; i <= opts.maxRetries; i++) {
    const result = await fn();
    lastResult = result;
    if (!result.error) {
      return result;
    }
    if (i < opts.maxRetries && opts.shouldRetry(result.error, i + 1)) {
      const wait = opts.delayMs * (i + 1);
      opts.onRetry?.(result.error, i + 1, wait);
      await sleep(wait);
      continue;
    }
    return result;
  }
  return lastResult!;
}

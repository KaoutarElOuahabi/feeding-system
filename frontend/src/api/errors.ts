import { isAxiosError } from 'axios';

/**
 * Pull the most useful human message out of an API error.
 *
 * FastAPI returns `{ detail: string }` for our raised HTTPExceptions and
 * `{ detail: [{ msg, loc, ... }] }` for request-validation (422) errors.
 * Falls back to the provided default for anything unexpected.
 */
export function apiErrorMessage(error: unknown, fallback = 'Something went wrong.'): string {
  if (isAxiosError(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string') {
      return detail;
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0];
      if (first && typeof first.msg === 'string') {
        return first.msg;
      }
    }
    if (error.message) {
      return error.message;
    }
  }
  return fallback;
}

import { ApiError } from "../api/client.ts";
import { hasTranslationKey, type TranslateFn, type TranslationKey } from "./index.ts";

const GENERIC_HTTP_DETAIL_MESSAGES = new Set([
  "Not Found",
  "Method Not Allowed",
  "Internal Server Error",
  "Bad Gateway",
  "Service Unavailable",
  "Gateway Timeout",
]);

export function translateApiError(
  err: unknown,
  t: TranslateFn,
  fallbackKey?: TranslationKey,
): string {
  if (err instanceof ApiError) {
    if (err.code) {
      if (err.code === "validation.failed" && err.validationDetails) {
        return t("errors.validation.with_details", { details: err.validationDetails });
      }
      const errorKey = `errors.${err.code}`;
      if (hasTranslationKey(errorKey)) {
        const params: Record<string, string | number | boolean> = {
          ...(err.params ?? {}),
        };
        if (err.retryAfterSeconds !== undefined && !Object.hasOwn(params, "seconds")) {
          params.seconds = err.retryAfterSeconds;
        }
        return t(errorKey, params);
      }
    }

    const isGenericStarletteDetail = GENERIC_HTTP_DETAIL_MESSAGES.has(err.message.trim());
    if (!err.hasJsonDetail || isGenericStarletteDetail) {
      const statusKey = `errors.http.${err.status}`;
      if (hasTranslationKey(statusKey)) {
        return t(statusKey);
      }
      return t("errors.http.generic", { status: err.status });
    }

    if (err.message.trim()) {
      return err.message;
    }
    return t("errors.http.generic", { status: err.status });
  }

  if (err instanceof TypeError) {
    return t("errors.network");
  }

  if (err instanceof Error && err.message.trim() && !fallbackKey) {
    return err.message;
  }

  return t(fallbackKey ?? "errors.unknown");
}

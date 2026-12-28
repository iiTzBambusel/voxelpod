let inMemoryCsrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  inMemoryCsrfToken = token;
}

export function getCsrfToken(): string | null {
  return inMemoryCsrfToken;
}

export type ErrorParams = Record<string, string | number | boolean>;

export interface ApiErrorOptions {
  code?: string;
  params?: ErrorParams;
  hasJsonDetail?: boolean;
  validationDetails?: string;
}

export class ApiError extends Error {
  status: number;
  retryAfterSeconds?: number;
  code?: string;
  params?: ErrorParams;
  hasJsonDetail: boolean;
  validationDetails?: string;

  constructor(
    status: number,
    message: string,
    retryAfterSeconds?: number,
    options?: ApiErrorOptions,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfterSeconds = retryAfterSeconds;
    this.code = options?.code;
    this.params = options?.params;
    this.hasJsonDetail = options?.hasJsonDetail ?? true;
    this.validationDetails = options?.validationDetails;
  }
}

interface ValidationErrorItem {
  msg?: string;
  loc?: Array<string | number>;
}

interface ErrorPayload {
  detail?: unknown;
  error_code?: unknown;
  error_params?: unknown;
}

function parseErrorParams(raw: unknown): ErrorParams | undefined {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return undefined;
  }
  const result: ErrorParams = {};
  let hasAny = false;
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (
      typeof value === "string" ||
      (typeof value === "number" && Number.isFinite(value)) ||
      typeof value === "boolean"
    ) {
      result[key] = value;
      hasAny = true;
    }
  }
  return hasAny ? result : undefined;
}

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");

  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  if (MUTATING_METHODS.has(method) && inMemoryCsrfToken) {
    headers.set("X-CSRF-Token", inMemoryCsrfToken);
  }

  const response = await fetch(path, {
    ...init,
    method,
    headers,
    credentials: "same-origin",
  });

  if (!response.ok) {
    let message = `Request failed with HTTP ${response.status}`;
    let code: string | undefined;
    let params: ErrorParams | undefined;
    let hasJsonDetail = false;
    let validationDetails: string | undefined;

    try {
      const payload = (await response.json()) as ErrorPayload;
      if (typeof payload.error_code === "string" && payload.error_code.trim()) {
        code = payload.error_code.trim();
      }
      params = parseErrorParams(payload.error_params);

      if (typeof payload.detail === "string" && payload.detail.trim()) {
        message = payload.detail;
        hasJsonDetail = true;
      } else if (Array.isArray(payload.detail) && payload.detail.length > 0) {
        const formatted = (payload.detail as ValidationErrorItem[])
          .map((item) => {
            if (!item || typeof item !== "object") {
              return String(item);
            }
            const loc = Array.isArray(item.loc)
              ? item.loc.filter((part) => part !== "body").join(".")
              : "";
            const msg = typeof item.msg === "string" ? item.msg : "Invalid value";
            return loc ? `${loc}: ${msg}` : msg;
          })
          .join("; ");
        if (formatted) {
          message = formatted;
          validationDetails = formatted;
          hasJsonDetail = true;
        }
      }
    } catch {
      // Keep default HTTP message when body is not JSON.
    }

    const retryHeader = response.headers.get("Retry-After");
    const retryAfterSeconds = retryHeader ? Number.parseInt(retryHeader, 10) : undefined;
    throw new ApiError(
      response.status,
      message,
      Number.isFinite(retryAfterSeconds) ? retryAfterSeconds : undefined,
      {
        code,
        params,
        hasJsonDetail,
        validationDetails,
      },
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

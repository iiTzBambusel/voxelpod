let inMemoryCsrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  inMemoryCsrfToken = token;
}

export function getCsrfToken(): string | null {
  return inMemoryCsrfToken;
}

export class ApiError extends Error {
  status: number;
  retryAfterSeconds?: number;

  constructor(status: number, message: string, retryAfterSeconds?: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

interface ValidationErrorItem {
  msg?: string;
  loc?: Array<string | number>;
}

interface ErrorPayload {
  detail?: unknown;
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
    try {
      const payload = (await response.json()) as ErrorPayload;
      if (typeof payload.detail === "string" && payload.detail.trim()) {
        message = payload.detail;
      } else if (Array.isArray(payload.detail) && payload.detail.length > 0) {
        const formatted = (payload.detail as ValidationErrorItem[])
          .map((item) => {
            const loc = Array.isArray(item.loc)
              ? item.loc.filter((part) => part !== "body").join(".")
              : "";
            const msg = typeof item.msg === "string" ? item.msg : "Invalid value";
            return loc ? `${loc}: ${msg}` : msg;
          })
          .join("; ");
        if (formatted) {
          message = formatted;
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
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

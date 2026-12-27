import { ApiError, apiRequest } from "./client";
import type { AuditCategory, AuditLogListResponse, AuditOutcome } from "../types/audit";
import { buildAuditExportUrl, type AuditExportFormat } from "../utils/auditExport";

export { buildAuditExportUrl, type AuditExportFormat };

export interface AuditLogQuery {
  category?: AuditCategory | "";
  outcome?: AuditOutcome | "";
  serverId?: string;
  search?: string;
  fromDate?: string;
  toDate?: string;
  page?: number;
  pageSize?: number;
}

export async function listAuditLogs(query: AuditLogQuery = {}): Promise<AuditLogListResponse> {
  const params = new URLSearchParams();
  if (query.category) {
    params.set("category", query.category);
  }
  if (query.outcome) {
    params.set("outcome", query.outcome);
  }
  if (query.serverId) {
    params.set("server_id", query.serverId);
  }
  if (query.search) {
    params.set("search", query.search);
  }
  if (query.fromDate) {
    params.set("from_date", query.fromDate);
  }
  if (query.toDate) {
    params.set("to_date", query.toDate);
  }
  if (query.page) {
    params.set("page", String(query.page));
  }
  if (query.pageSize) {
    params.set("page_size", String(query.pageSize));
  }
  const qs = params.toString();
  return apiRequest<AuditLogListResponse>(qs ? `/api/audit?${qs}` : "/api/audit");
}

function extractFilename(contentDisposition: string | null, format: AuditExportFormat): string {
  if (contentDisposition) {
    const match = /filename="?([a-zA-Z0-9_.-]+)"?/.exec(contentDisposition);
    if (match?.[1]) {
      return match[1];
    }
  }
  return `voxelpod-audit.${format}`;
}

export async function downloadAuditExport(
  query: Omit<AuditLogQuery, "page" | "pageSize">,
  format: AuditExportFormat,
): Promise<void> {
  const url = buildAuditExportUrl(query, format);
  const response = await fetch(url, {
    method: "GET",
    credentials: "same-origin",
  });
  if (!response.ok) {
    let message = `Export failed with HTTP ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      if (typeof payload.detail === "string" && payload.detail.trim()) {
        message = payload.detail;
      }
    } catch {
      // Keep fallback message
    }
    throw new ApiError(response.status, message);
  }

  const blob = await response.blob();
  const filename = extractFilename(response.headers.get("Content-Disposition"), format);
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    document.body.removeChild(link);
    URL.revokeObjectURL(objectUrl);
  }
}

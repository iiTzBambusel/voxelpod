export type AuditExportFormat = "json" | "csv";

export interface AuditExportFilterParams {
  category?: string;
  outcome?: string;
  serverId?: string;
  search?: string;
  fromDate?: string;
  toDate?: string;
}

export function buildAuditExportUrl(
  query: AuditExportFilterParams,
  format: AuditExportFormat,
): string {
  const params = new URLSearchParams();
  params.set("format", format);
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
  return `/api/audit/export?${params.toString()}`;
}

import { apiRequest } from "./client";
import type { AuditCategory, AuditLogListResponse, AuditOutcome } from "../types/audit";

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

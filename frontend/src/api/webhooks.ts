import type {
  Webhook,
  WebhookCreateRequest,
  WebhookListResponse,
  WebhookScope,
  WebhookTestResponse,
  WebhookUpdateRequest,
} from "../types/webhook";
import { apiRequest } from "./client";

function baseUrl(scope: WebhookScope, serverId?: string): string {
  if (scope === "server") {
    if (!serverId) {
      throw new Error("serverId is required for server webhooks.");
    }
    return `/api/servers/${encodeURIComponent(serverId)}/webhooks`;
  }
  return "/api/system/webhooks";
}

export function listWebhooks(
  scope: WebhookScope,
  serverId?: string,
): Promise<WebhookListResponse> {
  return apiRequest<WebhookListResponse>(baseUrl(scope, serverId));
}

export function createWebhook(
  scope: WebhookScope,
  payload: WebhookCreateRequest,
  serverId?: string,
): Promise<Webhook> {
  return apiRequest<Webhook>(baseUrl(scope, serverId), {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateWebhook(
  scope: WebhookScope,
  webhookId: string,
  payload: WebhookUpdateRequest,
  serverId?: string,
): Promise<Webhook> {
  return apiRequest<Webhook>(`${baseUrl(scope, serverId)}/${encodeURIComponent(webhookId)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteWebhook(
  scope: WebhookScope,
  webhookId: string,
  serverId?: string,
): Promise<void> {
  return apiRequest<void>(`${baseUrl(scope, serverId)}/${encodeURIComponent(webhookId)}`, {
    method: "DELETE",
  });
}

export function testWebhook(
  scope: WebhookScope,
  webhookId: string,
  serverId?: string,
): Promise<WebhookTestResponse> {
  return apiRequest<WebhookTestResponse>(
    `${baseUrl(scope, serverId)}/${encodeURIComponent(webhookId)}/test`,
    { method: "POST" },
  );
}

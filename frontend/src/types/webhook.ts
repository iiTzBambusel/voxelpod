export type WebhookScope = "server" | "system";
export type WebhookDeliveryStatus = "success" | "failed" | "rate_limited";

export interface WebhookEventOption {
  key: string;
  label: string;
  description: string;
}

export interface Webhook {
  id: string;
  scope: WebhookScope;
  server_id: string | null;
  name: string;
  url_masked: string;
  events: string[];
  cooldown_seconds: number;
  enabled: boolean;
  last_triggered_at: string | null;
  last_status: WebhookDeliveryStatus | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface WebhookListResponse {
  items: Webhook[];
  available_events: WebhookEventOption[];
  max_webhooks: number;
  default_cooldown_seconds: number;
}

export interface WebhookCreateRequest {
  name: string;
  url: string;
  events: string[];
  cooldown_seconds: number;
  enabled: boolean;
}

export interface WebhookUpdateRequest {
  name?: string;
  url?: string;
  events?: string[];
  cooldown_seconds?: number;
  enabled?: boolean;
}

export interface WebhookTestResponse {
  ok: boolean;
  status: WebhookDeliveryStatus;
  http_status: number | null;
  detail: string;
  triggered_at: string;
}

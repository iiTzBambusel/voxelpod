export interface DatabaseHealth {
  ok: boolean;
  journal_mode: string;
  foreign_keys: boolean;
  busy_timeout_ms: number;
}

export interface HealthResponse {
  status: string;
  version: string;
  database: DatabaseHealth;
  docker_proxy_ok: boolean;
}

export interface UpdateCheckResponse {
  enabled: boolean;
  current_version: string;
  deployment_mode: "docker" | "native";
  running_image_tag?: string | null;
  latest_version: string | null;
  update_available: boolean;
  release_name: string | null;
  release_url: string | null;
  release_notes: string | null;
  published_at: string | null;
  checked_at: string | null;
  check_failed: boolean;
}

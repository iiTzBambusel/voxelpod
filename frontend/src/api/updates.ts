import type { UpdateCheckResponse } from "../types/updates";
import { apiRequest } from "./client";

export async function fetchUpdateStatus(
  refresh = false,
  signal?: AbortSignal,
): Promise<UpdateCheckResponse> {
  const path = refresh ? "/api/system/updates?refresh=true" : "/api/system/updates";
  return apiRequest<UpdateCheckResponse>(path, {
    method: "GET",
    signal,
  });
}

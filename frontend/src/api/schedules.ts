import { apiRequest } from "./client";
import type { ServerSchedule, ServerSchedulePayload } from "../types/backup";

export function listSchedules(serverId: string): Promise<ServerSchedule[]> {
  return apiRequest<ServerSchedule[]>(`/api/servers/${encodeURIComponent(serverId)}/schedules`);
}

export function createSchedule(
  serverId: string,
  payload: ServerSchedulePayload,
): Promise<ServerSchedule> {
  return apiRequest<ServerSchedule>(`/api/servers/${encodeURIComponent(serverId)}/schedules`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateSchedule(
  serverId: string,
  scheduleId: string,
  payload: Partial<ServerSchedulePayload>,
): Promise<ServerSchedule> {
  return apiRequest<ServerSchedule>(
    `/api/servers/${encodeURIComponent(serverId)}/schedules/${encodeURIComponent(scheduleId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export function deleteSchedule(serverId: string, scheduleId: string): Promise<void> {
  return apiRequest<void>(
    `/api/servers/${encodeURIComponent(serverId)}/schedules/${encodeURIComponent(scheduleId)}`,
    { method: "DELETE" },
  );
}

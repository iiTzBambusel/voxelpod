import type {
  AuthResponse,
  LoginPayload,
  MessageResponse,
  SetupPayload,
  SetupStatusResponse,
} from "../types/auth";
import { apiRequest, setCsrfToken } from "./client";

export async function fetchSetupStatus(signal?: AbortSignal): Promise<SetupStatusResponse> {
  return apiRequest<SetupStatusResponse>("/api/setup/status", {
    method: "GET",
    signal,
  });
}

export async function completeSetup(payload: SetupPayload): Promise<AuthResponse> {
  const response = await apiRequest<AuthResponse>("/api/setup", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  setCsrfToken(response.csrf_token);
  return response;
}

export async function login(payload: LoginPayload): Promise<AuthResponse> {
  const response = await apiRequest<AuthResponse>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  setCsrfToken(response.csrf_token);
  return response;
}

export async function fetchMe(signal?: AbortSignal): Promise<AuthResponse> {
  const response = await apiRequest<AuthResponse>("/api/auth/me", {
    method: "GET",
    signal,
  });
  setCsrfToken(response.csrf_token);
  return response;
}

export async function logout(): Promise<MessageResponse> {
  const response = await apiRequest<MessageResponse>("/api/auth/logout", {
    method: "POST",
  });
  setCsrfToken(null);
  return response;
}

export async function logoutAll(): Promise<MessageResponse> {
  const response = await apiRequest<MessageResponse>("/api/auth/logout-all", {
    method: "POST",
  });
  setCsrfToken(null);
  return response;
}

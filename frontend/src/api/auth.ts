import type {
  AuthResponse,
  LoginPayload,
  LoginResponse,
  MessageResponse,
  MfaRecoveryCodesResponse,
  MfaSetupStartResponse,
  MfaStatusResponse,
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

export async function login(payload: LoginPayload): Promise<LoginResponse> {
  const response = await apiRequest<LoginResponse>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  if (!response.mfa_required) {
    setCsrfToken(response.csrf_token);
  }
  return response;
}

export async function verifyMfaLogin(mfaToken: string, code: string): Promise<AuthResponse> {
  const response = await apiRequest<AuthResponse>("/api/auth/login/mfa", {
    method: "POST",
    body: JSON.stringify({ mfa_token: mfaToken, code }),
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

export async function getMfaStatus(signal?: AbortSignal): Promise<MfaStatusResponse> {
  return apiRequest<MfaStatusResponse>("/api/auth/mfa/status", {
    method: "GET",
    signal,
  });
}

export async function startMfaSetup(currentPassword: string): Promise<MfaSetupStartResponse> {
  return apiRequest<MfaSetupStartResponse>("/api/auth/mfa/setup", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword }),
  });
}

export async function verifyMfaSetup(code: string): Promise<MfaRecoveryCodesResponse> {
  return apiRequest<MfaRecoveryCodesResponse>("/api/auth/mfa/verify-setup", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export async function regenerateRecoveryCodes(
  currentPassword: string,
  code: string,
): Promise<MfaRecoveryCodesResponse> {
  return apiRequest<MfaRecoveryCodesResponse>("/api/auth/mfa/recovery-codes/regenerate", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword, code }),
  });
}

export async function disableMfa(
  currentPassword: string,
  code: string,
): Promise<MessageResponse> {
  return apiRequest<MessageResponse>("/api/auth/mfa/disable", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword, code }),
  });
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

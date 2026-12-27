export interface User {
  id: number;
  username: string;
  role: string;
  mfa_enabled: boolean;
}

export interface AuthResponse {
  mfa_required?: false;
  user: User;
  csrf_token: string;
}

export interface MfaChallengeResponse {
  mfa_required: true;
  mfa_token: string;
  expires_in_seconds: number;
}

export type LoginResponse = AuthResponse | MfaChallengeResponse;

export interface SetupStatusResponse {
  setup_required: boolean;
}

export interface SetupPayload {
  setup_token: string;
  username: string;
  password: string;
}

export interface LoginPayload {
  username: string;
  password: string;
}

export interface MfaStatusResponse {
  enabled: boolean;
  enabled_at: string | null;
  recovery_codes_remaining: number;
}

export interface MfaSetupStartResponse {
  secret: string;
  otpauth_uri: string;
  qr_matrix: string[];
  expires_in_seconds: number;
}

export interface MfaRecoveryCodesResponse {
  enabled: boolean;
  recovery_codes: string[];
}

export interface MessageResponse {
  detail: string;
}

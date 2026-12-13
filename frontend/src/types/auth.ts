export interface User {
  id: number;
  username: string;
  role: string;
}

export interface AuthResponse {
  user: User;
  csrf_token: string;
}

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

export interface MessageResponse {
  detail: string;
}

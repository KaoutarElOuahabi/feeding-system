export type Role = 'team_leader' | 'logistics' | 'admin';

export interface User {
  id: number;
  personnel_id: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

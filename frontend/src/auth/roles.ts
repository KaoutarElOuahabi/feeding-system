import type { Role } from '../api/types';

/** Display labels for roles. 'logistics' is the stored value for Warehouse. */
export const ROLE_LABELS: Record<Role, string> = {
  team_leader: 'Team Leader',
  logistics: 'Warehouse',
  procurement: 'Procurement',
  planner: 'Planner',
  manager: 'Manager',
  admin: 'Admin',
};

/** Every role, in display order. */
export const ALL_ROLES: Role[] = [
  'team_leader',
  'logistics',
  'procurement',
  'planner',
  'manager',
  'admin',
];

/** Roles a person may request when signing up (admin is created by an admin). */
export const SELF_SIGNUP_ROLES: Role[] = ALL_ROLES.filter((role) => role !== 'admin');

export function roleLabel(role: Role): string {
  return ROLE_LABELS[role] ?? role;
}

/** Where to send a user after login / from the index route. */
export function homePathForRole(role: Role): string {
  switch (role) {
    case 'team_leader':
      return '/production/new';
    case 'logistics':
      return '/warehouse';
    case 'procurement':
      return '/procurement/approvals';
    case 'admin':
      return '/admin/users';
    case 'planner':
      return '/import';
    default:
      return '/'; // manager: no dedicated screen yet
  }
}

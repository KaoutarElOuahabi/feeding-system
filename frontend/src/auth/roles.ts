import type { Role } from '../api/types';

/** Display labels for roles. 'logistics' is the stored value for Warehouse. */
export const ROLE_LABELS: Record<Role, string> = {
  team_leader: 'Team Leader',
  preparer: 'Preparation',
  logistics: 'Warehouse',
  procurement: 'Procurement',
  planner: 'Planner',
  manager: 'Manager',
  admin: 'Admin',
};

/** Every role, in display order. */
export const ALL_ROLES: Role[] = [
  'team_leader',
  'preparer',
  'logistics',
  'procurement',
  'planner',
  'manager',
  'admin',
];

/** Roles that admins can assign in the current UI workflow. */
export const ASSIGNABLE_ROLES: Role[] = ['team_leader', 'preparer', 'logistics', 'procurement', 'admin'];

export function roleLabel(role: Role): string {
  return ROLE_LABELS[role] ?? role;
}

/** Where to send a user after login / from the index route. */
export function homePathForRole(role: Role): string {
  switch (role) {
    case 'team_leader':
      return '/app/production/new';
    case 'preparer':
      return '/app/preparation/demand';
    case 'logistics':
      return '/app/warehouse';
    case 'procurement':
      return '/app/unplanned-approvals';
    case 'admin':
      return '/app/admin/dashboard';
    default:
      // planner / manager have no dedicated screens in V1.
      return '/';
  }
}

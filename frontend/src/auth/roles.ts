import type { Role } from '../api/types';

/** Where to send a user after login / from the index route. */
export function homePathForRole(role: Role): string {
  switch (role) {
    case 'team_leader':
      return '/production/new';
    case 'logistics':
      return '/warehouse';
    default:
      return '/'; // admin (no dedicated screen yet) lands on the index page
  }
}

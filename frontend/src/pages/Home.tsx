import { Navigate } from 'react-router-dom';
import { Paper, Typography } from '@mui/material';

import { useAuth } from '../auth/AuthContext';
import { homePathForRole } from '../auth/roles';

export function Home() {
  const { user } = useAuth();

  // Roles with a dedicated landing screen go straight there. procurement / planner /
  // manager have no UI pages in V1, so they see the welcome card below.
  if (user && homePathForRole(user.role) !== '/') {
    return <Navigate to={homePathForRole(user.role)} replace />;
  }

  return (
    <Paper sx={{ p: 4 }}>
      <Typography variant="h5" gutterBottom>
        Welcome{user ? `, ${user.full_name}` : ''}
      </Typography>
      <Typography color="text.secondary">
        There are no screens for your role yet. Please contact an administrator.
      </Typography>
    </Paper>
  );
}

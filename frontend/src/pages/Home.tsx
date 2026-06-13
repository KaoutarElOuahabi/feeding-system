import { Navigate } from 'react-router-dom';
import { Paper, Typography } from '@mui/material';

import { useAuth } from '../auth/AuthContext';

export function Home() {
  const { user } = useAuth();

  if (user?.role === 'team_leader') {
    return <Navigate to="/production/new" replace />;
  }
  if (user?.role === 'logistics') {
    return <Navigate to="/warehouse" replace />;
  }
  if (user?.role === 'procurement') {
    return <Navigate to="/procurement/approvals" replace />;
  }
  if (user?.role === 'admin') {
    return <Navigate to="/admin/users" replace />;
  }
  if (user?.role === 'planner') {
    return <Navigate to="/import" replace />;
  }

  return (
    <Paper sx={{ p: 4 }}>
      <Typography variant="h5" gutterBottom>
        Welcome{user ? `, ${user.full_name}` : ''}
      </Typography>
      <Typography color="text.secondary">Admin screens are coming in a later phase.</Typography>
    </Paper>
  );
}

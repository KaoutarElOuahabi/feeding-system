import { useEffect } from 'react';
import { Box, Container } from '@mui/material';
import { Outlet } from 'react-router-dom';

import { apiClient } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { NavBar } from './NavBar';

export function AppLayout() {
  const { isAuthenticated } = useAuth();

  useEffect(() => {
    if (!isAuthenticated) {
      return;
    }

    const ping = () => {
      apiClient.post('/me/presence').catch(() => undefined);
    };

    // Mark presence immediately, then keep it warm while the tab is active.
    ping();
    const intervalId = window.setInterval(() => {
      if (document.visibilityState === 'visible') {
        ping();
      }
    }, 30000);

    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        ping();
      }
    };

    document.addEventListener('visibilitychange', onVisibilityChange);
    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, [isAuthenticated]);

  return (
    <Box sx={{ minHeight: '100vh', bgcolor: 'background.default', overflowX: 'hidden' }}>
      <NavBar />
      <Container
        maxWidth={false}
        sx={{
          width: '100%',
          maxWidth: '100%',
          py: { xs: 1.5, sm: 3 },
          px: { xs: 1, sm: 2, md: 3 },
          minWidth: 0,
          overflowX: 'hidden',
        }}
      >
        <Outlet />
      </Container>
    </Box>
  );
}

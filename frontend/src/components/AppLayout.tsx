import { Container } from '@mui/material';
import { Outlet } from 'react-router-dom';

import { NavBar } from './NavBar';

export function AppLayout() {
  return (
    <>
      <NavBar />
      <Container maxWidth="lg" sx={{ py: { xs: 2, md: 4 }, px: { xs: 1.5, sm: 3 } }}>
        <Outlet />
      </Container>
    </>
  );
}

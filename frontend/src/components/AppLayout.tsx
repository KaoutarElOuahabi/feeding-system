import { Container } from '@mui/material';
import { Outlet } from 'react-router-dom';

import { NavBar } from './NavBar';

export function AppLayout() {
  return (
    <>
      <NavBar />
      <Container maxWidth="lg" sx={{ py: 4 }}>
        <Outlet />
      </Container>
    </>
  );
}

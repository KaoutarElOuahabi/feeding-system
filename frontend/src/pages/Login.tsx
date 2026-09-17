import { useState } from 'react';
import type { FormEvent } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { isAxiosError } from 'axios';
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Container,
  Paper,
  TextField,
  Typography,
} from '@mui/material';
import LockOutlinedIcon from '@mui/icons-material/LockOutlined';

import { useAuth } from '../auth/AuthContext';
import { homePathForRole } from '../auth/roles';

export function Login() {
  const { login, isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const [personnelId, setPersonnelId] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (isAuthenticated) {
    return <Navigate to="/" replace />;
  }

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const user = await login(personnelId.trim(), password);
      navigate(homePathForRole(user.role), { replace: true });
    } catch (err) {
      const detail = isAxiosError(err) ? err.response?.data?.detail : null;
      setError(detail ?? 'Login failed. Please check your credentials and try again.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Container
      maxWidth="xs"
      sx={{
        display: 'flex',
        minHeight: '100vh',
        alignItems: 'center',
        justifyContent: 'center',
        px: { xs: 1.25, sm: 2 },
        py: { xs: 2, sm: 3 },
      }}
    >
      <Paper sx={{ width: '100%', maxWidth: { xs: '100%', sm: 420 }, overflow: 'hidden', borderRadius: 2 }}>
        <Box sx={{ height: 8, bgcolor: 'primary.main' }} />
        <Box sx={{ p: { xs: 2, sm: 3 } }}>
          <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', mb: 2 }}>
            <LockOutlinedIcon color="primary" sx={{ fontSize: { xs: 28, sm: 32 } }} />
            <Typography variant="h1" sx={{ mt: 1, fontSize: { xs: '1.7rem', sm: '2.2rem' }, textAlign: 'center' }}>
              Feeding System
            </Typography>
          </Box>

          <Box component="form" onSubmit={onSubmit} noValidate>
            {error && (
              <Alert severity="error" onClose={() => setError(null)} sx={{ mb: 2 }}>
                {error}
              </Alert>
            )}
            <TextField
              label="Name or Personnel ID"
              fullWidth
              required
              autoFocus
              margin="normal"
              value={personnelId}
              onChange={(event) => setPersonnelId(event.target.value)}
              size="small"
              sx={{ '& .MuiInputBase-root': { minHeight: { xs: 52, sm: 56 } } }}
            />
            <TextField
              label="Password"
              type="password"
              fullWidth
              required
              margin="normal"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              size="small"
              sx={{ '& .MuiInputBase-root': { minHeight: { xs: 52, sm: 56 } } }}
            />
            <Button
              type="submit"
              variant="contained"
              fullWidth
              size="large"
              sx={{ mt: 2, minHeight: { xs: 48, sm: 52 } }}
              disabled={submitting || personnelId.trim() === '' || password === ''}
            >
              {submitting ? <CircularProgress size={24} color="inherit" /> : 'Login'}
            </Button>
          </Box>
        </Box>
      </Paper>
    </Container>
  );
}

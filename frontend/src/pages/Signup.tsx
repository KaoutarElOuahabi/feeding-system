import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link as RouterLink, Navigate } from 'react-router-dom';
import {
  Alert,
  Avatar,
  Box,
  Button,
  CircularProgress,
  Container,
  Link,
  MenuItem,
  Paper,
  TextField,
  Typography,
} from '@mui/material';
import PersonAddAlt1Icon from '@mui/icons-material/PersonAddAlt1';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import { useAuth } from '../auth/AuthContext';
import { SELF_SIGNUP_ROLES, roleLabel } from '../auth/roles';
import type { Role } from '../api/types';

export function Signup() {
  const { isAuthenticated } = useAuth();
  const [personnelId, setPersonnelId] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<Role>('team_leader');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);

  if (isAuthenticated) {
    return <Navigate to="/" replace />;
  }

  const passwordError = password !== '' && password.length < 8 ? 'At least 8 characters' : null;
  const canSubmit =
    personnelId.trim() !== '' && fullName.trim() !== '' && password.length >= 8 && !submitting;

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await apiClient.post('/auth/signup', {
        personnel_id: personnelId.trim(),
        full_name: fullName.trim(),
        password,
        role,
      });
      setDone(true);
    } catch (err) {
      setError(apiErrorMessage(err, 'Sign up failed. Please try again.'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Container maxWidth="xs" sx={{ display: 'flex', minHeight: '100vh', alignItems: 'center' }}>
      <Paper elevation={3} sx={{ p: 4, width: '100%' }}>
        <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', mb: 2 }}>
          <Avatar sx={{ bgcolor: 'primary.main', mb: 1 }}>
            <PersonAddAlt1Icon />
          </Avatar>
          <Typography variant="h5" fontWeight={700}>
            Create an account
          </Typography>
          <Typography variant="body2" color="text.secondary">
            An administrator approves new accounts
          </Typography>
        </Box>

        {done ? (
          <>
            <Alert severity="success" sx={{ mb: 2 }}>
              Account created. An administrator must approve it before you can sign in.
            </Alert>
            <Button component={RouterLink} to="/login" variant="contained" fullWidth>
              Back to sign in
            </Button>
          </>
        ) : (
          <Box component="form" onSubmit={onSubmit} noValidate>
            {error && (
              <Alert severity="error" sx={{ mb: 2 }}>
                {error}
              </Alert>
            )}
            <TextField
              label="Full name"
              fullWidth
              required
              autoFocus
              margin="normal"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
            />
            <TextField
              label="Personnel ID"
              fullWidth
              required
              margin="normal"
              value={personnelId}
              onChange={(e) => setPersonnelId(e.target.value)}
            />
            <TextField
              label="Password"
              type="password"
              fullWidth
              required
              margin="normal"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              error={passwordError !== null}
              helperText={passwordError ?? 'At least 8 characters'}
            />
            <TextField
              label="Requested role"
              select
              fullWidth
              required
              margin="normal"
              value={role}
              onChange={(e) => setRole(e.target.value as Role)}
            >
              {SELF_SIGNUP_ROLES.map((r) => (
                <MenuItem key={r} value={r}>
                  {roleLabel(r)}
                </MenuItem>
              ))}
            </TextField>
            <Button
              type="submit"
              variant="contained"
              fullWidth
              size="large"
              sx={{ mt: 2 }}
              disabled={!canSubmit}
            >
              {submitting ? <CircularProgress size={24} color="inherit" /> : 'Sign up'}
            </Button>
            <Typography variant="body2" align="center" sx={{ mt: 2 }}>
              Already have an account?{' '}
              <Link component={RouterLink} to="/login">
                Sign in
              </Link>
            </Typography>
          </Box>
        )}
      </Paper>
    </Container>
  );
}

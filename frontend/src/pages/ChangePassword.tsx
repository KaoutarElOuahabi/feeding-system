import { useState } from 'react';
import type { FormEvent } from 'react';
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Container,
  Link,
  Paper,
  Stack,
  Typography,
  TextField,
} from '@mui/material';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import { useAuth } from '../auth/AuthContext';

export function ChangePassword() {
  const { user, logout } = useAuth();
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const valid =
    currentPassword.length > 0 &&
    newPassword.length >= 8 &&
    confirmPassword === newPassword &&
    !submitting;

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    if (newPassword !== confirmPassword) {
      setError('New password and confirmation do not match.');
      return;
    }

    setSubmitting(true);
    try {
      await apiClient.post('/me/change-password', {
        current_password: currentPassword,
        new_password: newPassword,
      });
      // Reload app state from /me with the current token.
      window.location.assign('/');
    } catch (err) {
      setError(apiErrorMessage(err, 'Could not change password.'));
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
        px: 2,
        py: 3,
      }}
    >
      <Paper sx={{ width: '100%', maxWidth: 420, p: 3 }}>
        <Stack spacing={2}>
          <Box>
            <Typography variant="h5">Change Password</Typography>
            <Typography color="text.secondary" sx={{ mt: 0.5 }}>
              For security, set your own password before continuing.
            </Typography>
            {user && (
              <Typography color="text.secondary" sx={{ mt: 1 }}>
                Signed in as <strong>{user.full_name}</strong> ({user.personnel_id}).{' '}
                <Link component="button" type="button" onClick={logout} underline="hover">
                  Not you? Log out
                </Link>
              </Typography>
            )}
          </Box>

          {error && <Alert severity="error">{error}</Alert>}

          <Box component="form" onSubmit={onSubmit}>
            <TextField
              label="Current password"
              type="password"
              fullWidth
              required
              margin="normal"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
            <TextField
              label="New password"
              type="password"
              fullWidth
              required
              margin="normal"
              helperText="At least 8 characters"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              error={newPassword !== '' && newPassword.length < 8}
            />
            <TextField
              label="Confirm new password"
              type="password"
              fullWidth
              required
              margin="normal"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              error={confirmPassword !== '' && confirmPassword !== newPassword}
            />
            <Button type="submit" variant="contained" fullWidth sx={{ mt: 2 }} disabled={!valid}>
              {submitting ? <CircularProgress size={22} color="inherit" /> : 'Save password'}
            </Button>
          </Box>
        </Stack>
      </Paper>
    </Container>
  );
}

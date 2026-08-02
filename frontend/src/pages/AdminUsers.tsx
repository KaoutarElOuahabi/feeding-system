import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  Drawer,
  FormControl,
  InputLabel,
  ListItemText,
  MenuItem,
  OutlinedInput,
  Paper,
  Select,
  Snackbar,
  Stack,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material';
import type { ChipProps, SelectChangeEvent } from '@mui/material';
import CheckIcon from '@mui/icons-material/Check';
import CloseIcon from '@mui/icons-material/Close';
import PersonAddAlt1Icon from '@mui/icons-material/PersonAddAlt1';
import EditIcon from '@mui/icons-material/Edit';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import { useAuth } from '../auth/AuthContext';
import { ASSIGNABLE_ROLES, roleLabel } from '../auth/roles';
import type {
  AdminUser,
  AdminUserUpdate,
  ProductionLine,
  Role,
  UserStatus,
} from '../api/types';

const STATUS_COLOR: Record<UserStatus, ChipProps['color']> = {
  pending: 'warning',
  active: 'success',
  rejected: 'default',
};

function formatDate(iso: string): string {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const d = new Date(normalized);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString();
}

function formatDuration(totalSeconds: number | null): string {
  if (totalSeconds === null || totalSeconds < 0) {
    return '—';
  }
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  if (hours > 0) {
    return `${hours}h ${minutes}m`;
  }
  return `${minutes}m`;
}

export function AdminUsers() {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'));
  const { user: me } = useAuth();
  const queryClient = useQueryClient();
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);

  // Create-account dialog state.
  const [createOpen, setCreateOpen] = useState(false);
  const [cPersonnel, setCPersonnel] = useState('');
  const [cName, setCName] = useState('');
  const [cPassword, setCPassword] = useState('');
  const [cRole, setCRole] = useState<Role>('team_leader');

  // Assign-lines dialog state.
  const [linesTarget, setLinesTarget] = useState<AdminUser | null>(null);
  const [selectedLineIds, setSelectedLineIds] = useState<number[]>([]);
  const [newLineName, setNewLineName] = useState('');
  const [editTarget, setEditTarget] = useState<AdminUser | null>(null);
  const [editName, setEditName] = useState('');
  const [editPersonnel, setEditPersonnel] = useState('');
  const [editRole, setEditRole] = useState<Role>('team_leader');
  const [resetTarget, setResetTarget] = useState<AdminUser | null>(null);
  const [resetPassword, setResetPassword] = useState('');
  const [resetConfirm, setResetConfirm] = useState('');
  const [deleteTarget, setDeleteTarget] = useState<AdminUser | null>(null);
  const [deletePassword, setDeletePassword] = useState('');
  const [deleteConfirmId, setDeleteConfirmId] = useState('');

  const usersQuery = useQuery({
    queryKey: ['admin-users'],
    queryFn: async () => {
      const { data } = await apiClient.get<AdminUser[]>('/admin/users');
      return data;
    },
  });

  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  // Real production lines come only from master-data import (LT10 / weekly
  // plan) and are used for team leaders. Zones are manually managed here and
  // used to group preparers so their demand history is shared.
  const productionLines = useMemo(
    () => (linesQuery.data ?? []).filter((l) => !l.is_zone),
    [linesQuery.data],
  );
  const zoneLines = useMemo(
    () => (linesQuery.data ?? []).filter((l) => l.is_zone),
    [linesQuery.data],
  );

  function invalidate() {
    queryClient.invalidateQueries({ queryKey: ['admin-users'] });
  }

  const updateMutation = useMutation({
    mutationFn: async (vars: { id: number; patch: AdminUserUpdate }) => {
      const { data } = await apiClient.patch<AdminUser>(`/admin/users/${vars.id}`, vars.patch);
      return data;
    },
    onSuccess: () => invalidate(),
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to update user.'), severity: 'error' }),
  });

  const createMutation = useMutation({
    mutationFn: async () => {
      const { data } = await apiClient.post<AdminUser>('/admin/users', {
        personnel_id: cPersonnel.trim(),
        full_name: cName.trim(),
        password: cPassword,
        role: cRole,
      });
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Account created.', severity: 'success' });
      setCreateOpen(false);
      setCPersonnel('');
      setCName('');
      setCPassword('');
      setCRole('team_leader');
      invalidate();
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to create account.'), severity: 'error' }),
  });

  const linesMutation = useMutation({
    mutationFn: async (vars: { id: number; line_ids: number[] }) => {
      const { data } = await apiClient.put<ProductionLine[]>(`/admin/users/${vars.id}/lines`, {
        line_ids: vars.line_ids,
      });
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Lines updated.', severity: 'success' });
      setLinesTarget(null);
      invalidate();
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to update lines.'), severity: 'error' }),
  });

  const createZoneMutation = useMutation({
    mutationFn: async (name: string) => {
      const { data } = await apiClient.post<ProductionLine>('/admin/production-lines', {
        name,
        is_active: true,
        is_zone: true,
      });
      return data;
    },
    onSuccess: (line) => {
      setToast({ msg: `Zone saved: ${line.name}`, severity: 'success' });
      setNewLineName('');
      queryClient.invalidateQueries({ queryKey: ['production-lines'] });
      setSelectedLineIds([line.id]);
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to create zone.'), severity: 'error' }),
  });

  const resetPasswordMutation = useMutation({
    mutationFn: async (vars: { id: number; new_password: string }) => {
      const { data } = await apiClient.post<AdminUser>(`/admin/users/${vars.id}/reset-password`, {
        new_password: vars.new_password,
      });
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Password reset. User must change it on next login.', severity: 'success' });
      setResetTarget(null);
      setResetPassword('');
      setResetConfirm('');
      invalidate();
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to reset password.'), severity: 'error' }),
  });

  const deleteUserMutation = useMutation({
    mutationFn: async (vars: { id: number; admin_password: string; confirm_personnel_id: string }) => {
      await apiClient.post(`/admin/users/${vars.id}/delete`, {
        admin_password: vars.admin_password,
        confirm_personnel_id: vars.confirm_personnel_id,
      });
    },
    onSuccess: () => {
      setToast({ msg: 'User deleted.', severity: 'success' });
      setDeleteTarget(null);
      setDeletePassword('');
      setDeleteConfirmId('');
      invalidate();
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to delete user.'), severity: 'error' }),
  });

  const allUsers = useMemo(() => usersQuery.data ?? [], [usersQuery.data]);
  const pending = useMemo(() => allUsers.filter((u) => u.status === 'pending'), [allUsers]);
  const others = useMemo(() => allUsers.filter((u) => u.status !== 'pending'), [allUsers]);

  function openLines(user: AdminUser) {
    setLinesTarget(user);
    setSelectedLineIds(user.lines.map((l) => l.id));
  }

  function openEdit(user: AdminUser) {
    setEditTarget(user);
    setEditName(user.full_name);
    setEditPersonnel(user.personnel_id);
    setEditRole(user.role);
  }

  function handleLinesChange(event: SelectChangeEvent<number[]>) {
    const value = event.target.value;
    setSelectedLineIds(typeof value === 'string' ? [] : (value as number[]));
  }

  function handleZoneChange(event: SelectChangeEvent<number | ''>) {
    const value = event.target.value;
    setSelectedLineIds(value === '' ? [] : [Number(value)]);
  }

  const createValid =
    cPersonnel.trim() !== '' && cName.trim() !== '' && cPassword.length >= 8 && !createMutation.isPending;

  return (
    <Stack spacing={3}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <Box>
          <Typography variant="h5" gutterBottom>
            Users
          </Typography>
          <Typography color="text.secondary">
                 Approve new signups, manage roles and access, and assign production lines to team
                 leaders and preparers.
          </Typography>
        </Box>
        <Button
          variant="contained"
          startIcon={<PersonAddAlt1Icon />}
          onClick={() => setCreateOpen(true)}
        >
          Create account
        </Button>
      </Box>

      {usersQuery.isError && (
        <Alert severity="error">{apiErrorMessage(usersQuery.error, 'Failed to load users.')}</Alert>
      )}

      {usersQuery.isLoading ? (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
          <CircularProgress />
        </Box>
      ) : (
        <>
          {/* Pending signups — focused call to action */}
          {pending.length > 0 && (
            <Paper sx={{ p: 2 }}>
              <Typography variant="subtitle1" fontWeight={600} gutterBottom>
                Pending approvals ({pending.length})
              </Typography>
              <TableContainer>
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Name</TableCell>
                      <TableCell>Personnel ID</TableCell>
                      <TableCell>Requested role</TableCell>
                      <TableCell>Requested</TableCell>
                      <TableCell align="right">Decision</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {pending.map((u) => (
                      <TableRow key={u.id} hover>
                        <TableCell>{u.full_name}</TableCell>
                        <TableCell>{u.personnel_id}</TableCell>
                        <TableCell>{roleLabel(u.role)}</TableCell>
                        <TableCell>{formatDate(u.created_at)}</TableCell>
                        <TableCell align="right">
                          <Stack direction="row" spacing={1} justifyContent="flex-end">
                            <Button
                              size="small"
                              variant="contained"
                              color="success"
                              startIcon={<CheckIcon />}
                              disabled={updateMutation.isPending}
                              onClick={() =>
                                updateMutation.mutate({ id: u.id, patch: { status: 'active' } })
                              }
                            >
                              Approve
                            </Button>
                            <Button
                              size="small"
                              variant="outlined"
                              color="error"
                              startIcon={<CloseIcon />}
                              disabled={updateMutation.isPending}
                              onClick={() =>
                                updateMutation.mutate({ id: u.id, patch: { status: 'rejected' } })
                              }
                            >
                              Reject
                            </Button>
                          </Stack>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
            </Paper>
          )}

          {/* All accounts */}
          <Paper>
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>User</TableCell>
                    <TableCell>Role</TableCell>
                    <TableCell>Status</TableCell>
                    <TableCell>Presence</TableCell>
                    <TableCell align="center">Active</TableCell>
                    <TableCell>Lines</TableCell>
                    <TableCell align="right">Actions</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {others.map((u) => {
                    const isSelf = u.id === me?.id;
                    return (
                      <TableRow key={u.id} hover>
                        <TableCell>
                          <Typography variant="body2" fontWeight={600}>
                            {u.full_name}
                            {isSelf && (
                              <Typography component="span" variant="caption" color="text.secondary">
                                {' '}
                                (you)
                              </Typography>
                            )}
                          </Typography>
                          <Typography variant="caption" color="text.secondary">
                            ID {u.personnel_id}
                          </Typography>
                        </TableCell>
                        <TableCell>
                          <Chip size="small" label={roleLabel(u.role)} variant="outlined" />
                        </TableCell>
                        <TableCell>
                          <Chip
                            size="small"
                            color={STATUS_COLOR[u.status]}
                            label={u.status}
                            variant={u.status === 'rejected' ? 'outlined' : 'filled'}
                          />
                        </TableCell>
                        <TableCell>
                          {u.online ? (
                            <Stack spacing={0.25}>
                              <Chip size="small" color="success" label="Online" sx={{ width: 'fit-content' }} />
                              <Typography variant="caption" color="text.secondary">
                                Active: {formatDuration(u.active_seconds)}
                              </Typography>
                            </Stack>
                          ) : (
                            <Stack spacing={0.25}>
                              <Chip size="small" variant="outlined" label="Offline" sx={{ width: 'fit-content' }} />
                              <Typography variant="caption" color="text.secondary">
                                Last login: {u.last_login_at ? formatDate(u.last_login_at) : '—'}
                              </Typography>
                            </Stack>
                          )}
                        </TableCell>
                        <TableCell align="center">
                          <Switch
                            checked={u.is_active}
                            disabled={isSelf || updateMutation.isPending}
                            onChange={(e) =>
                              updateMutation.mutate({
                                id: u.id,
                                patch: { is_active: e.target.checked },
                              })
                            }
                          />
                        </TableCell>
                        <TableCell sx={{ maxWidth: 260 }}>
                          {(u.role === 'team_leader' || u.role === 'preparer') ? (
                            u.lines.length > 0 ? (
                              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                                {u.lines.map((l) => (
                                  <Chip key={l.id} size="small" variant="outlined" label={l.name} />
                                ))}
                              </Box>
                            ) : (
                              <Typography variant="caption" color="text.secondary">
                                No lines assigned
                              </Typography>
                            )
                          ) : (
                            <Typography variant="caption" color="text.secondary">
                              —
                            </Typography>
                          )}
                        </TableCell>
                        <TableCell align="right">
                          <Stack direction="row" spacing={1} justifyContent="flex-end">
                            {u.status === 'rejected' && (
                              <Button
                                size="small"
                                color="success"
                                startIcon={<CheckIcon />}
                                disabled={updateMutation.isPending}
                                onClick={() =>
                                  updateMutation.mutate({ id: u.id, patch: { status: 'active' } })
                                }
                              >
                                Approve
                              </Button>
                            )}
                            {(u.role === 'team_leader' || u.role === 'preparer') && (
                              <Button
                                size="small"
                                variant="outlined"
                                startIcon={<EditIcon />}
                                onClick={() => openLines(u)}
                              >
                                {u.role === 'preparer' ? 'Edit zone' : 'Edit lines'}
                              </Button>
                            )}
                            <Button
                              size="small"
                              variant="outlined"
                              onClick={() => openEdit(u)}
                            >
                              Edit profile
                            </Button>
                            {!isSelf && (
                              <Button
                                size="small"
                                variant="outlined"
                                color="warning"
                                onClick={() => setResetTarget(u)}
                              >
                                Reset password
                              </Button>
                            )}
                            {!isSelf && (
                              <Button
                                size="small"
                                variant="outlined"
                                color="error"
                                onClick={() => setDeleteTarget(u)}
                              >
                                Delete
                              </Button>
                            )}
                          </Stack>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </TableContainer>
          </Paper>
        </>
      )}

      <Drawer
        anchor={isMobile ? 'bottom' : 'right'}
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        PaperProps={{
          sx: {
            width: { xs: '100%', sm: 420 },
            height: { xs: '100%', sm: '100%' },
            p: 2,
          },
        }}
      >
        <Typography variant="h2" sx={{ mb: 1 }}>
          Create account
        </Typography>
        <Stack spacing={1} sx={{ flexGrow: 1 }}>
          <TextField
            label="Full name"
            fullWidth
            value={cName}
            onChange={(e) => setCName(e.target.value)}
          />
          <TextField
            label="Personnel ID"
            fullWidth
            value={cPersonnel}
            onChange={(e) => setCPersonnel(e.target.value)}
          />
          <TextField
            label="Password"
            type="password"
            fullWidth
            value={cPassword}
            onChange={(e) => setCPassword(e.target.value)}
            error={cPassword !== '' && cPassword.length < 8}
            helperText="At least 8 characters"
          />
          <TextField
            label="Role"
            select
            fullWidth
            value={cRole}
            onChange={(e) => setCRole(e.target.value as Role)}
          >
            {/* Admin can create any role directly, including admin. */}
            {ASSIGNABLE_ROLES.map((r) => (
              <MenuItem key={r} value={r}>
                {roleLabel(r)}
              </MenuItem>
            ))}
          </TextField>
        </Stack>
        <Stack direction="row" spacing={1} sx={{ mt: 2 }}>
          <Button onClick={() => setCreateOpen(false)} sx={{ width: { xs: '50%', sm: 'auto' } }}>
            Cancel
          </Button>
          <Button variant="contained" disabled={!createValid} onClick={() => createMutation.mutate()} sx={{ width: { xs: '50%', sm: 'auto' } }}>
            Create
          </Button>
        </Stack>
      </Drawer>

      <Drawer
        anchor={isMobile ? 'bottom' : 'right'}
        open={editTarget !== null}
        onClose={() => {
          setEditTarget(null);
          setEditName('');
          setEditPersonnel('');
          setEditRole('team_leader');
        }}
        PaperProps={{
          sx: {
            width: { xs: '100%', sm: 420 },
            height: { xs: '100%', sm: '100%' },
            p: 2,
          },
        }}
      >
        <Typography variant="h2" sx={{ mb: 1 }}>
          Edit profile — {editTarget?.full_name}
        </Typography>
        <Stack spacing={1} sx={{ flexGrow: 1 }}>
          <TextField
            label="Full name"
            fullWidth
            value={editName}
            onChange={(e) => setEditName(e.target.value)}
          />
          <TextField
            label="Personnel ID"
            fullWidth
            value={editPersonnel}
            onChange={(e) => setEditPersonnel(e.target.value)}
          />
          <TextField
            label="Role"
            select
            fullWidth
            value={editRole}
            onChange={(e) => setEditRole(e.target.value as Role)}
            disabled={editTarget?.id === me?.id}
            helperText={editTarget?.id === me?.id ? 'Your own admin role cannot be changed here.' : undefined}
          >
            {ASSIGNABLE_ROLES.map((r) => (
              <MenuItem key={r} value={r}>
                {roleLabel(r)}
              </MenuItem>
            ))}
          </TextField>
        </Stack>
        <Stack direction="row" spacing={1} sx={{ mt: 2 }}>
          <Button
            onClick={() => {
              setEditTarget(null);
              setEditName('');
              setEditPersonnel('');
              setEditRole('team_leader');
            }}
            sx={{ width: { xs: '50%', sm: 'auto' } }}
          >
            Cancel
          </Button>
          <Button
            variant="contained"
            disabled={
              updateMutation.isPending ||
              editTarget === null ||
              editName.trim() === '' ||
              editPersonnel.trim() === ''
            }
            onClick={() =>
              editTarget &&
              updateMutation.mutate({
                id: editTarget.id,
                patch: {
                  full_name: editName,
                  personnel_id: editPersonnel,
                  role: editRole,
                },
              })
            }
            sx={{ width: { xs: '50%', sm: 'auto' } }}
          >
            Save
          </Button>
        </Stack>
      </Drawer>

      <Drawer
        anchor={isMobile ? 'bottom' : 'right'}
        open={resetTarget !== null}
        onClose={() => {
          setResetTarget(null);
          setResetPassword('');
          setResetConfirm('');
        }}
        PaperProps={{
          sx: {
            width: { xs: '100%', sm: 420 },
            height: { xs: '100%', sm: '100%' },
            p: 2,
          },
        }}
      >
        <Typography variant="h2" sx={{ mb: 1 }}>
          Reset password — {resetTarget?.full_name}
        </Typography>
        <Stack spacing={1} sx={{ flexGrow: 1 }}>
          <Typography variant="body2" color="text.secondary">
            Set a temporary password. User will be forced to change it after next login.
          </Typography>
          <TextField
            label="Temporary password"
            type="password"
            fullWidth
            value={resetPassword}
            onChange={(e) => setResetPassword(e.target.value)}
            error={resetPassword !== '' && resetPassword.length < 8}
            helperText="At least 8 characters"
          />
          <TextField
            label="Confirm temporary password"
            type="password"
            fullWidth
            value={resetConfirm}
            onChange={(e) => setResetConfirm(e.target.value)}
            error={resetConfirm !== '' && resetConfirm !== resetPassword}
          />
        </Stack>
        <Stack direction="row" spacing={1} sx={{ mt: 2 }}>
          <Button
            onClick={() => {
              setResetTarget(null);
              setResetPassword('');
              setResetConfirm('');
            }}
            sx={{ width: { xs: '50%', sm: 'auto' } }}
          >
            Cancel
          </Button>
          <Button
            variant="contained"
            color="warning"
            disabled={
              resetPasswordMutation.isPending ||
              resetPassword.length < 8 ||
              resetConfirm !== resetPassword ||
              resetTarget === null
            }
            onClick={() =>
              resetTarget &&
              resetPasswordMutation.mutate({ id: resetTarget.id, new_password: resetPassword })
            }
            sx={{ width: { xs: '50%', sm: 'auto' } }}
          >
            Reset
          </Button>
        </Stack>
      </Drawer>

      <Drawer
        anchor={isMobile ? 'bottom' : 'right'}
        open={deleteTarget !== null}
        onClose={() => {
          setDeleteTarget(null);
          setDeletePassword('');
          setDeleteConfirmId('');
        }}
        PaperProps={{
          sx: {
            width: { xs: '100%', sm: 420 },
            height: { xs: '100%', sm: '100%' },
            p: 2,
          },
        }}
      >
        <Typography variant="h2" sx={{ mb: 1 }}>
          Delete user — {deleteTarget?.full_name}
        </Typography>
        <Stack spacing={1} sx={{ flexGrow: 1 }}>
          <Typography variant="body2" color="text.secondary">
            This action is permanent. Type the user's Personnel ID and your admin password to confirm.
          </Typography>
          <TextField
            label="Confirm Personnel ID"
            fullWidth
            value={deleteConfirmId}
            onChange={(e) => setDeleteConfirmId(e.target.value)}
            error={
              deleteTarget !== null &&
              deleteConfirmId !== '' &&
              deleteConfirmId.trim().toLowerCase() !== deleteTarget.personnel_id.toLowerCase()
            }
          />
          <TextField
            label="Your admin password"
            type="password"
            fullWidth
            value={deletePassword}
            onChange={(e) => setDeletePassword(e.target.value)}
          />
        </Stack>
        <Stack direction="row" spacing={1} sx={{ mt: 2 }}>
          <Button
            onClick={() => {
              setDeleteTarget(null);
              setDeletePassword('');
              setDeleteConfirmId('');
            }}
            sx={{ width: { xs: '50%', sm: 'auto' } }}
          >
            Cancel
          </Button>
          <Button
            variant="contained"
            color="error"
            disabled={
              deleteUserMutation.isPending ||
              deleteTarget === null ||
              deletePassword.trim() === '' ||
              deleteConfirmId.trim().toLowerCase() !== deleteTarget?.personnel_id.toLowerCase()
            }
            onClick={() =>
              deleteTarget &&
              deleteUserMutation.mutate({
                id: deleteTarget.id,
                admin_password: deletePassword,
                confirm_personnel_id: deleteConfirmId,
              })
            }
            sx={{ width: { xs: '50%', sm: 'auto' } }}
          >
            Delete
          </Button>
        </Stack>
      </Drawer>

      <Drawer
        anchor={isMobile ? 'bottom' : 'right'}
        open={linesTarget !== null}
        onClose={() => setLinesTarget(null)}
        PaperProps={{
          sx: {
            width: { xs: '100%', sm: 420 },
            height: { xs: '100%', sm: '100%' },
            p: 2,
          },
        }}
      >
        <Typography variant="h2" sx={{ mb: 1 }}>
          {linesTarget?.role === 'preparer' ? 'Assign zone' : 'Assign lines'} — {linesTarget?.full_name}
        </Typography>
        <Stack spacing={1}>
          {linesTarget?.role === 'preparer' ? (
            <>
              <Typography variant="body2" color="text.secondary">
                Preparers don't work a production line — they share a "zone" (shared
                id) with other preparers so their requests show up in each other's
                Shared Preparation History.
              </Typography>
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1}>
                <TextField
                  size="small"
                  label="New zone name"
                  placeholder="Preparation - Zone A"
                  value={newLineName}
                  onChange={(e) => setNewLineName(e.target.value)}
                  fullWidth
                />
                <Button
                  variant="outlined"
                  disabled={createZoneMutation.isPending || newLineName.trim() === ''}
                  onClick={() => createZoneMutation.mutate(newLineName.trim())}
                >
                  Add zone
                </Button>
              </Stack>
              <FormControl fullWidth sx={{ mt: 1 }}>
                <InputLabel id="zone-label">Zone</InputLabel>
                <Select<number | ''>
                  labelId="zone-label"
                  value={selectedLineIds[0] ?? ''}
                  onChange={handleZoneChange}
                  input={<OutlinedInput label="Zone" />}
                >
                  <MenuItem value="">
                    <em>No zone</em>
                  </MenuItem>
                  {zoneLines.map((zone) => (
                    <MenuItem key={zone.id} value={zone.id}>
                      {zone.name}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
            </>
          ) : (
            <FormControl fullWidth sx={{ mt: 1 }}>
              <InputLabel id="lines-label">Production lines</InputLabel>
              <Select<number[]>
                labelId="lines-label"
                multiple
                value={selectedLineIds}
                onChange={handleLinesChange}
                input={<OutlinedInput label="Production lines" />}
                renderValue={(selected) =>
                  productionLines
                    .filter((l) => selected.includes(l.id))
                    .map((l) => l.name)
                    .join(', ')
                }
              >
                {productionLines.map((line) => (
                  <MenuItem key={line.id} value={line.id}>
                    <Checkbox checked={selectedLineIds.includes(line.id)} />
                    <ListItemText primary={line.name} />
                  </MenuItem>
                ))}
              </Select>
              <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
                Production lines come from master-data import (LT10 / weekly plan) only.
              </Typography>
            </FormControl>
          )}
        </Stack>
        <Stack direction="row" spacing={1} sx={{ mt: 2 }}>
          <Button onClick={() => setLinesTarget(null)} sx={{ width: { xs: '50%', sm: 'auto' } }}>
            Cancel
          </Button>
          <Button
            variant="contained"
            disabled={linesMutation.isPending}
            onClick={() =>
              linesTarget && linesMutation.mutate({ id: linesTarget.id, line_ids: selectedLineIds })
            }
            sx={{ width: { xs: '50%', sm: 'auto' } }}
          >
            Save
          </Button>
        </Stack>
      </Drawer>

      <Snackbar
        open={toast !== null}
        autoHideDuration={5000}
        onClose={() => setToast(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        {toast ? (
          <Alert severity={toast.severity} onClose={() => setToast(null)} sx={{ width: '100%' }}>
            {toast.msg}
          </Alert>
        ) : undefined}
      </Snackbar>
    </Stack>
  );
}

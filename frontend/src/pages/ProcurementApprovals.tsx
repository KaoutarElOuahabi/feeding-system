import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  InputAdornment,
  Paper,
  Snackbar,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
} from '@mui/material';
import type { ChipProps } from '@mui/material';
import SearchIcon from '@mui/icons-material/Search';
import CheckIcon from '@mui/icons-material/Check';
import CloseIcon from '@mui/icons-material/Close';
import PanToolAltIcon from '@mui/icons-material/PanToolAlt';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import { useAuth } from '../auth/AuthContext';
import type { ProcurementRequest, ProcurementStatus } from '../api/types';

type StatusFilter = 'PENDING' | 'APPROVED' | 'REJECTED' | 'ALL';

const STATUS_FILTERS: { value: StatusFilter; label: string }[] = [
  { value: 'PENDING', label: 'Pending' },
  { value: 'APPROVED', label: 'Approved' },
  { value: 'REJECTED', label: 'Rejected' },
  { value: 'ALL', label: 'All' },
];

const STATUS_COLOR: Record<ProcurementStatus, ChipProps['color']> = {
  PENDING: 'warning',
  APPROVED: 'success',
  REJECTED: 'default',
};

function formatTimestamp(iso: string | null): string {
  if (!iso) return '—';
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

export function ProcurementApprovals() {
  const { user } = useAuth();
  const queryClient = useQueryClient();

  const [statusFilter, setStatusFilter] = useState<StatusFilter>('PENDING');
  const [search, setSearch] = useState('');
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' | 'warning' } | null>(
    null,
  );
  // The request being approved / rejected (drives the dialogs).
  const [approveTarget, setApproveTarget] = useState<ProcurementRequest | null>(null);
  const [approveQty, setApproveQty] = useState('');
  const [approveComment, setApproveComment] = useState('');
  const [rejectTarget, setRejectTarget] = useState<ProcurementRequest | null>(null);
  const [rejectReason, setRejectReason] = useState('');

  const requestsQuery = useQuery({
    queryKey: ['procurement-requests', statusFilter],
    refetchInterval: 5000, // keep the queue live so a claim by a colleague shows up
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (statusFilter !== 'ALL') params.status_filter = statusFilter;
      const { data } = await apiClient.get<ProcurementRequest[]>('/procurement-requests', {
        params,
      });
      return data;
    },
  });

  function invalidate() {
    queryClient.invalidateQueries({ queryKey: ['procurement-requests'] });
  }

  const acceptMutation = useMutation({
    mutationFn: async (id: number) => {
      const { data } = await apiClient.post<ProcurementRequest>(
        `/procurement-requests/${id}/accept`,
      );
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Request claimed — you can now approve or reject it.', severity: 'success' });
      invalidate();
    },
    onError: (error) => setToast({ msg: apiErrorMessage(error, 'Failed to accept.'), severity: 'error' }),
  });

  const approveMutation = useMutation({
    mutationFn: async (vars: { id: number; qty: number; comment: string }) => {
      const { data } = await apiClient.post<ProcurementRequest>(
        `/procurement-requests/${vars.id}/approve`,
        { qty_approved: vars.qty, procurement_comment: vars.comment || null },
      );
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Approved — added to the weekly remaining.', severity: 'success' });
      setApproveTarget(null);
      invalidate();
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to approve.'), severity: 'error' }),
  });

  const rejectMutation = useMutation({
    mutationFn: async (vars: { id: number; reason: string }) => {
      const { data } = await apiClient.post<ProcurementRequest>(
        `/procurement-requests/${vars.id}/reject`,
        { procurement_comment: vars.reason },
      );
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Request rejected.', severity: 'success' });
      setRejectTarget(null);
      invalidate();
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to reject.'), severity: 'error' }),
  });

  const rows = useMemo(() => {
    const all = requestsQuery.data ?? [];
    const term = search.trim().toLowerCase();
    if (term === '') return all;
    return all.filter((r) =>
      `${r.material_code} ${r.material_desc ?? ''} ${r.part_number} ${r.requested_by_name}`
        .toLowerCase()
        .includes(term),
    );
  }, [requestsQuery.data, search]);

  const pendingCount = useMemo(
    () => (requestsQuery.data ?? []).filter((r) => r.status === 'PENDING').length,
    [requestsQuery.data],
  );

  const isAdmin = user?.role === 'admin';

  function openApprove(req: ProcurementRequest) {
    setApproveTarget(req);
    setApproveQty(String(req.qty_requested));
    setApproveComment('');
  }
  function openReject(req: ProcurementRequest) {
    setRejectTarget(req);
    setRejectReason('');
  }

  const approveQtyNum = Number(approveQty);
  const approveValid = approveQty.trim() !== '' && !Number.isNaN(approveQtyNum) && approveQtyNum > 0;

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5" gutterBottom>
          Procurement Approvals
        </Typography>
        <Typography color="text.secondary">
          Requests to exceed the weekly quantity. Accept to claim one, then approve a quantity
          (added back to the team leader's weekly remaining) or reject it with a reason.
        </Typography>
      </Box>

      <Paper sx={{ p: 2 }}>
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }}>
          <ToggleButtonGroup
            size="small"
            exclusive
            value={statusFilter}
            onChange={(_e, value: StatusFilter | null) => value && setStatusFilter(value)}
          >
            {STATUS_FILTERS.map((f) => (
              <ToggleButton key={f.value} value={f.value}>
                {f.label}
              </ToggleButton>
            ))}
          </ToggleButtonGroup>
          <Chip color="warning" variant="outlined" label={`${pendingCount} pending`} />
          <TextField
            placeholder="Search material, part number, requester…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            autoComplete="off"
            size="small"
            sx={{ flexGrow: 1, minWidth: 240 }}
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon />
                </InputAdornment>
              ),
            }}
          />
        </Stack>
      </Paper>

      {requestsQuery.isError && (
        <Alert severity="error">
          {apiErrorMessage(requestsQuery.error, 'Failed to load procurement requests.')}
        </Alert>
      )}

      <Paper>
        {requestsQuery.isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
            <CircularProgress />
          </Box>
        ) : rows.length === 0 ? (
          <Box sx={{ py: 6, textAlign: 'center' }}>
            <Typography color="text.secondary">No requests match this filter.</Typography>
          </Box>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Material</TableCell>
                  <TableCell>Line / PN</TableCell>
                  <TableCell align="right">Requested</TableCell>
                  <TableCell align="right">Approved</TableCell>
                  <TableCell>Requested By</TableCell>
                  <TableCell>Comment</TableCell>
                  <TableCell>Status</TableCell>
                  <TableCell align="right">Actions</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((req) => {
                  const uom = req.uom ?? '';
                  const claimedByMe = req.accepted_by != null && req.accepted_by === user?.id;
                  const claimedByOther =
                    req.accepted_by != null && req.accepted_by !== user?.id && !isAdmin;
                  const canDecide = req.status === 'PENDING' && (isAdmin || claimedByMe);
                  return (
                    <TableRow key={req.id} hover>
                      <TableCell>
                        <Typography variant="body2" fontWeight={600}>
                          {req.material_code}
                        </Typography>
                        {req.material_desc && (
                          <Typography variant="caption" color="text.secondary">
                            {req.material_desc}
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell>
                        <Typography variant="body2">{req.production_line}</Typography>
                        <Typography variant="caption" color="text.secondary">
                          {req.part_number}
                        </Typography>
                      </TableCell>
                      <TableCell align="right">
                        {req.qty_requested} {uom}
                      </TableCell>
                      <TableCell align="right">
                        {req.qty_approved != null ? `${req.qty_approved} ${uom}` : '—'}
                      </TableCell>
                      <TableCell>
                        <Typography variant="body2">{req.requested_by_name}</Typography>
                        <Typography variant="caption" color="text.secondary">
                          ID {req.requested_by_personnel_id}
                        </Typography>
                      </TableCell>
                      <TableCell sx={{ maxWidth: 220 }}>
                        {req.requester_comment && (
                          <Typography variant="caption" display="block">
                            “{req.requester_comment}”
                          </Typography>
                        )}
                        {req.procurement_comment && (
                          <Typography variant="caption" color="text.secondary" display="block">
                            Procurement: {req.procurement_comment}
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell>
                        <Stack spacing={0.5} alignItems="flex-start">
                          <Chip
                            size="small"
                            color={STATUS_COLOR[req.status]}
                            label={req.status}
                            variant={req.status === 'REJECTED' ? 'outlined' : 'filled'}
                          />
                          {req.accepted_by_name && req.status === 'PENDING' && (
                            <Typography variant="caption" color="text.secondary">
                              Claimed by {claimedByMe ? 'you' : req.accepted_by_name}
                            </Typography>
                          )}
                        </Stack>
                      </TableCell>
                      <TableCell align="right">
                        {req.status === 'PENDING' ? (
                          <Stack direction="row" spacing={1} justifyContent="flex-end">
                            {req.accepted_by == null && !isAdmin && (
                              <Button
                                size="small"
                                variant="outlined"
                                startIcon={<PanToolAltIcon />}
                                onClick={() => acceptMutation.mutate(req.id)}
                                disabled={acceptMutation.isPending}
                              >
                                Accept
                              </Button>
                            )}
                            {canDecide && (
                              <>
                                <Button
                                  size="small"
                                  variant="contained"
                                  color="success"
                                  startIcon={<CheckIcon />}
                                  onClick={() => openApprove(req)}
                                >
                                  Approve
                                </Button>
                                <Button
                                  size="small"
                                  variant="outlined"
                                  color="error"
                                  startIcon={<CloseIcon />}
                                  onClick={() => openReject(req)}
                                >
                                  Reject
                                </Button>
                              </>
                            )}
                            {claimedByOther && (
                              <Typography variant="caption" color="text.secondary">
                                Claimed by {req.accepted_by_name}
                              </Typography>
                            )}
                          </Stack>
                        ) : (
                          <Typography variant="caption" color="text.secondary">
                            {req.decided_at ? formatTimestamp(req.decided_at) : '—'}
                          </Typography>
                        )}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </Paper>

      {/* Approve dialog */}
      <Dialog open={approveTarget !== null} onClose={() => setApproveTarget(null)} fullWidth maxWidth="xs">
        <DialogTitle>Approve procurement request</DialogTitle>
        <DialogContent>
          <DialogContentText sx={{ mb: 2 }}>
            {approveTarget && (
              <>
                {approveTarget.material_code} on {approveTarget.part_number}. The approved quantity
                is added to this week's remaining so it becomes requestable again.
              </>
            )}
          </DialogContentText>
          <TextField
            label="Approved quantity"
            type="number"
            fullWidth
            value={approveQty}
            onChange={(e) => setApproveQty(e.target.value)}
            error={approveQty.trim() !== '' && !approveValid}
            helperText={approveQty.trim() !== '' && !approveValid ? 'Must be > 0' : ' '}
            inputProps={{ min: 0, step: 'any' }}
            sx={{ mb: 2 }}
          />
          <TextField
            label="Comment (optional)"
            fullWidth
            multiline
            minRows={2}
            value={approveComment}
            onChange={(e) => setApproveComment(e.target.value)}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setApproveTarget(null)}>Cancel</Button>
          <Button
            variant="contained"
            color="success"
            disabled={!approveValid || approveMutation.isPending}
            onClick={() =>
              approveTarget &&
              approveMutation.mutate({
                id: approveTarget.id,
                qty: approveQtyNum,
                comment: approveComment,
              })
            }
          >
            Approve
          </Button>
        </DialogActions>
      </Dialog>

      {/* Reject dialog */}
      <Dialog open={rejectTarget !== null} onClose={() => setRejectTarget(null)} fullWidth maxWidth="xs">
        <DialogTitle>Reject procurement request</DialogTitle>
        <DialogContent>
          <DialogContentText sx={{ mb: 2 }}>
            {rejectTarget && (
              <>
                {rejectTarget.material_code} on {rejectTarget.part_number}. Give a reason — it's
                shown to the requester.
              </>
            )}
          </DialogContentText>
          <TextField
            label="Reason"
            fullWidth
            multiline
            minRows={2}
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            autoFocus
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setRejectTarget(null)}>Cancel</Button>
          <Button
            variant="contained"
            color="error"
            disabled={rejectReason.trim() === '' || rejectMutation.isPending}
            onClick={() =>
              rejectTarget &&
              rejectMutation.mutate({ id: rejectTarget.id, reason: rejectReason.trim() })
            }
          >
            Reject
          </Button>
        </DialogActions>
      </Dialog>

      <Snackbar
        open={toast !== null}
        autoHideDuration={6000}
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

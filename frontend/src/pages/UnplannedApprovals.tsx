import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  MenuItem,
  Paper,
  Snackbar,
  Stack,
  TextField,
  Typography,
} from '@mui/material';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import CancelIcon from '@mui/icons-material/Cancel';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { UnplannedApprovalItem, UnplannedApprovalLine } from '../api/types';
import type { UnplannedApproveRequest } from '../api/types';

const REFRESH_INTERVAL_MS = 10_000;

// Must match the backend UNPLANNED_REJECT_REASONS list.
const REJECT_REASONS = ['Not needed', 'No stock', 'Wrong request', 'Other'];

function formatTimestamp(iso: string): string {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const d = new Date(normalized);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export function UnplannedApprovals() {
  const queryClient = useQueryClient();
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);
  // Editable procurement quantities per request_line_id: request_id -> line_id -> value.
  const [qtyDrafts, setQtyDrafts] = useState<Record<number, Record<number, string>>>({});
  // The request being rejected (drives the reason dialog) and the chosen reason.
  const [rejecting, setRejecting] = useState<UnplannedApprovalItem | null>(null);
  const [reason, setReason] = useState<string>(REJECT_REASONS[0]);

  const pendingQuery = useQuery({
    queryKey: ['unplanned-approvals'],
    queryFn: async () => {
      const { data } = await apiClient.get<UnplannedApprovalItem[]>('/warehouse/requests/pending');
      return data;
    },
    refetchInterval: REFRESH_INTERVAL_MS,
    refetchIntervalInBackground: true,
  });

  const rows = pendingQuery.data ?? [];

  function invalidate() {
    queryClient.invalidateQueries({ queryKey: ['unplanned-approvals'] });
  }

  const approveMutation = useMutation({
    mutationFn: async ({ requestId, payload }: { requestId: number; payload: UnplannedApproveRequest }) => {
      await apiClient.post(`/warehouse/requests/${requestId}/approve`, payload);
    },
    onSuccess: () => {
      setToast({ msg: 'Request approved — the warehouse can now feed it.', severity: 'success' });
      invalidate();
    },
    onError: (error) => setToast({ msg: apiErrorMessage(error, 'Failed to approve.'), severity: 'error' }),
  });

  const rejectMutation = useMutation({
    mutationFn: async ({ requestId, reason }: { requestId: number; reason: string }) => {
      await apiClient.post(`/warehouse/requests/${requestId}/reject`, null, {
        params: { reason },
      });
    },
    onSuccess: () => {
      setToast({ msg: 'Request rejected — the team leader will see the reason.', severity: 'success' });
      setRejecting(null);
      invalidate();
    },
    onError: (error) => setToast({ msg: apiErrorMessage(error, 'Failed to reject.'), severity: 'error' }),
  });

  const pendingId =
    approveMutation.isPending ? approveMutation.variables?.requestId : null;

  function qtyDraftFor(requestId: number, line: UnplannedApprovalLine): string {
    return qtyDrafts[requestId]?.[line.request_line_id] ?? String(line.quantity);
  }

  function setQtyDraft(requestId: number, lineId: number, value: string) {
    setQtyDrafts((prev) => ({
      ...prev,
      [requestId]: {
        ...(prev[requestId] ?? {}),
        [lineId]: value,
      },
    }));
  }

  function approveWithQuantities(item: UnplannedApprovalItem) {
    const lines = item.lines.map((ln) => {
      const raw = qtyDraftFor(item.request_id, ln).trim();
      const parsed = Number(raw);
      return { ln, raw, parsed };
    });

    const invalid = lines.find(({ raw, parsed }) => raw === '' || Number.isNaN(parsed) || parsed <= 0);
    if (invalid) {
      setToast({
        msg: `Invalid quantity for ${invalid.ln.material_code}. Enter a number > 0.`,
        severity: 'error',
      });
      return;
    }

    approveMutation.mutate({
      requestId: item.request_id,
      payload: {
        lines: lines.map(({ ln, parsed }) => ({
          request_line_id: ln.request_line_id,
          quantity: parsed,
        })),
      },
    });
  }

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h1" gutterBottom>
          Unplanned Approvals
        </Typography>
        <Typography variant="body2">
          Unplanned requests (a part number not in this week's plan) wait here for your decision.
          Approve to release them to the warehouse, or reject with a reason. Refreshes every 10s.
        </Typography>
      </Box>

      {pendingQuery.isError && (
        <Alert severity="error">
          {apiErrorMessage(pendingQuery.error, 'Failed to load pending requests.')}
        </Alert>
      )}

      <Paper sx={{ p: 2 }}>
        {pendingQuery.isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
            <CircularProgress />
          </Box>
        ) : rows.length === 0 ? (
          <Box sx={{ py: 6, textAlign: 'center' }}>
            <Typography color="text.secondary">No unplanned requests waiting for approval.</Typography>
          </Box>
        ) : (
          <Stack spacing={1.5}>
            {rows.map((item) => {
              const isRowPending =
                pendingId === item.request_id ||
                (rejectMutation.isPending && rejectMutation.variables?.requestId === item.request_id);
              return (
                <Paper key={item.request_id} sx={{ p: 2 }}>
                  <Stack spacing={1}>
                    <Typography variant="body1" sx={{ fontWeight: 600 }}>
                      {item.production_line} · {item.part_number ?? '—'}
                    </Typography>
                    <Typography variant="body2" color="text.secondary">
                      {item.requested_by_name} (ID {item.requested_by_personnel_id}) · {formatTimestamp(item.created_at)}
                    </Typography>
                    <Typography variant="body2" color="text.secondary">
                      Reason: {item.reason?.trim() ? item.reason : '—'}
                    </Typography>
                    <Stack spacing={0.5}>
                      {item.lines.map((ln: UnplannedApprovalLine) => (
                        <Stack key={ln.request_line_id} direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems={{ sm: 'center' }}>
                          <Typography variant="body2" sx={{ minWidth: 280 }}>
                            {ln.material_code}
                            {ln.description ? ` · ${ln.description}` : ''}
                          </Typography>
                          <TextField
                            size="small"
                            type="number"
                            label={`Qty (${ln.uom ?? 'pc'})`}
                            value={qtyDraftFor(item.request_id, ln)}
                            onChange={(e) => setQtyDraft(item.request_id, ln.request_line_id, e.target.value)}
                            inputProps={{ min: 0.001, step: 'any' }}
                            sx={{ width: 170 }}
                          />
                        </Stack>
                      ))}
                    </Stack>
                    <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1}>
                      <Button
                        color="success"
                        variant="contained"
                        startIcon={<CheckCircleIcon />}
                        disabled={isRowPending}
                        onClick={() => approveWithQuantities(item)}
                      >
                        Approve
                      </Button>
                      <Button
                        color="error"
                        variant="outlined"
                        startIcon={<CancelIcon />}
                        disabled={isRowPending}
                        onClick={() => {
                          setReason(REJECT_REASONS[0]);
                          setRejecting(item);
                        }}
                      >
                        Reject
                      </Button>
                    </Stack>
                    {rejecting?.request_id === item.request_id && (
                      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1}>
                        <TextField
                          select
                          label="Reject reason"
                          value={reason}
                          onChange={(e) => setReason(e.target.value)}
                          sx={{ minWidth: 200 }}
                        >
                          {REJECT_REASONS.map((r) => (
                            <MenuItem key={r} value={r}>
                              {r}
                            </MenuItem>
                          ))}
                        </TextField>
                        <Button
                          color="error"
                          variant="contained"
                          onClick={() => rejectMutation.mutate({ requestId: item.request_id, reason })}
                          disabled={rejectMutation.isPending}
                        >
                          Submit rejection
                        </Button>
                      </Stack>
                    )}
                  </Stack>
                </Paper>
              );
            })}
          </Stack>
        )}
      </Paper>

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

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Paper,
  Snackbar,
  Stack,
  Tab,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Tabs,
  TextField,
  Typography,
} from '@mui/material';
import UndoIcon from '@mui/icons-material/Undo';
import CancelIcon from '@mui/icons-material/Cancel';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { WarehouseQueueItem } from '../api/types';

const REFRESH_INTERVAL_MS = 10_000;

const STICKY_TABLE_CONTAINER_SX = {
  maxHeight: '58vh',
  overflowY: 'auto',
};

const STICKY_HEADER_CELL_SX = {
  bgcolor: '#CFD8DC',
  fontWeight: 700,
  zIndex: 2,
  color: '#263238',
};

function formatTimestamp(iso: string): string {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

function extractReturnCause(note: string | null): string {
  if (!note) return 'Return';
  if (note.startsWith('Return: ')) {
    const withoutPrefix = note.slice('Return: '.length);
    const sepIndex = withoutPrefix.indexOf(' - ');
    return sepIndex >= 0 ? withoutPrefix.slice(0, sepIndex) : withoutPrefix;
  }
  return note;
}

function extractReturnHu(note: string | null): string {
  if (!note) return '—';
  const marker = 'VDA HU:';
  const index = note.indexOf(marker);
  if (index === -1) return '—';

  const remaining = note.slice(index + marker.length).trim();
  const sepIndex = remaining.indexOf(' - ');
  return (sepIndex >= 0 ? remaining.slice(0, sepIndex) : remaining).trim() || '—';
}

function formatElapsed(iso: string): string {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const start = new Date(normalized);
  if (Number.isNaN(start.getTime())) return '—';
  const deltaMs = Date.now() - start.getTime();
  if (deltaMs < 0) return '0m';
  const mins = Math.floor(deltaMs / 60000);
  if (mins < 60) return `${mins}m`;
  const hours = Math.floor(mins / 60);
  const remMins = mins % 60;
  return `${hours}h ${remMins}m`;
}

function formatQty(qty: number, uom: string | null): string {
  return `${qty} ${uom ?? 'pc'}`;
}

export function WarehouseReturns() {
  const queryClient = useQueryClient();
  const [returnsTab, setReturnsTab] = useState<'pending' | 'history'>('pending');
  const [rejectingId, setRejectingId] = useState<number | null>(null);
  const [rejectReason, setRejectReason] = useState('');
  const [toast, setToast] = useState<{
    msg: string;
    severity: 'success' | 'error' | 'warning';
  } | null>(null);

  const returnsQuery = useQuery({
    queryKey: ['warehouse-returns', 'pending'],
    refetchInterval: REFRESH_INTERVAL_MS,
    queryFn: async () => {
      const { data } = await apiClient.get<WarehouseQueueItem[]>('/warehouse/returns', {
        params: { status: 'PENDING' },
      });
      return data;
    },
  });

  const returnsHistoryQuery = useQuery({
    queryKey: ['warehouse-returns', 'history'],
    refetchInterval: REFRESH_INTERVAL_MS,
    queryFn: async () => {
      const { data } = await apiClient.get<WarehouseQueueItem[]>('/warehouse/returns', {
        params: { status: 'HISTORY' },
      });
      return data;
    },
  });

  const confirmReturnMutation = useMutation({
    mutationFn: async (requestLineId: number) => {
      const { data } = await apiClient.post(`/warehouse/return-lines/${requestLineId}/confirm`);
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Return confirmed and stock restored.', severity: 'success' });
      queryClient.invalidateQueries({ queryKey: ['warehouse-returns'] });
      queryClient.invalidateQueries({ queryKey: ['warehouse-queue'] });
      queryClient.invalidateQueries({ queryKey: ['line-scans'] });
      queryClient.invalidateQueries({ queryKey: ['line-boxes'] });
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to confirm return.'), severity: 'error' });
    },
  });

  const rejectReturnMutation = useMutation({
    mutationFn: async ({ requestLineId, reason }: { requestLineId: number; reason: string }) => {
      const { data } = await apiClient.post(`/warehouse/return-lines/${requestLineId}/reject`, {
        reason,
      });
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Return rejected. Stock unchanged.', severity: 'success' });
      setRejectingId(null);
      setRejectReason('');
      queryClient.invalidateQueries({ queryKey: ['warehouse-returns'] });
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to reject return.'), severity: 'error' });
    },
  });

  return (
    <Stack spacing={3}>
      <Box>
        <Typography component="h1" variant="h1">
          Returns
        </Typography>
        <Typography variant="body2">
          Logistics view · {new Date().toLocaleDateString()} · Dedicated return handling
        </Typography>
      </Box>

      <Paper sx={{ px: 2, pt: 1 }}>
        <Tabs value={returnsTab} onChange={(_, v) => setReturnsTab(v)}>
          <Tab value="pending" label="Pending returns" />
          <Tab value="history" label="Return history" />
        </Tabs>
      </Paper>

      {(returnsQuery.isError || returnsHistoryQuery.isError) && (
        <Alert severity="error">
          {apiErrorMessage(returnsQuery.error ?? returnsHistoryQuery.error, 'Failed to load return lines.')}
        </Alert>
      )}

      {returnsTab === 'pending' && (
        <Paper>
          {returnsQuery.isLoading ? (
            <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
              <CircularProgress />
            </Box>
          ) : (returnsQuery.data ?? []).length === 0 ? (
            <Box sx={{ py: 6, textAlign: 'center' }}>
              <Typography color="text.secondary">No pending return lines.</Typography>
            </Box>
          ) : (
            <TableContainer sx={STICKY_TABLE_CONTAINER_SX}>
              <Table stickyHeader>
                <TableHead>
                  <TableRow sx={{ bgcolor: '#CFD8DC' }}>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>HU</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Material</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Line</TableCell>
                    <TableCell sx={{ ...STICKY_HEADER_CELL_SX }} align="right">Qty to return</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Cause</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Requested by</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Time waiting</TableCell>
                    <TableCell sx={{ ...STICKY_HEADER_CELL_SX }} align="right">Actions</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {(returnsQuery.data ?? []).map((item) => (
                    <TableRow key={item.request_line_id} hover>
                      <TableCell>
                        <Typography variant="body2" fontWeight={600}>
                          {extractReturnHu(item.note)}
                        </Typography>
                      </TableCell>
                      <TableCell>
                        <Typography variant="body2" fontWeight={600}>
                          {item.material_code}
                        </Typography>
                        {item.material_desc && (
                          <Typography variant="caption" color="text.secondary">
                            {item.material_desc}
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell>{item.production_line}</TableCell>
                      <TableCell align="right">{formatQty(item.qty_requested, item.uom)}</TableCell>
                      <TableCell>{extractReturnCause(item.note)}</TableCell>
                      <TableCell>
                        <Typography variant="body2">{item.requested_by_name}</Typography>
                        <Typography variant="caption" color="text.secondary">
                          ID {item.requested_by_personnel_id}
                        </Typography>
                      </TableCell>
                      <TableCell>{formatElapsed(item.requested_at)}</TableCell>
                      <TableCell align="right">
                        <Stack direction="column" spacing={1} alignItems="flex-end">
                          <Stack direction="row" spacing={1}>
                            <Button
                              size="small"
                              variant="contained"
                              color="warning"
                              startIcon={<UndoIcon />}
                              disabled={
                                confirmReturnMutation.isPending &&
                                confirmReturnMutation.variables === item.request_line_id
                              }
                              onClick={() => confirmReturnMutation.mutate(item.request_line_id)}
                            >
                              Confirm received
                            </Button>
                            <Button
                              size="small"
                              variant="outlined"
                              color="error"
                              startIcon={<CancelIcon />}
                              onClick={() => {
                                setRejectingId(item.request_line_id);
                                setRejectReason('');
                              }}
                            >
                              Reject
                            </Button>
                          </Stack>
                          {rejectingId === item.request_line_id && (
                            <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1}>
                              <TextField
                                size="small"
                                label="Reject reason"
                                value={rejectReason}
                                onChange={(e) => setRejectReason(e.target.value)}
                              />
                              <Button
                                size="small"
                                color="error"
                                variant="contained"
                                disabled={rejectReason.trim() === '' || rejectReturnMutation.isPending}
                                onClick={() =>
                                  rejectReturnMutation.mutate({
                                    requestLineId: item.request_line_id,
                                    reason: rejectReason.trim(),
                                  })
                                }
                              >
                                Submit
                              </Button>
                            </Stack>
                          )}
                        </Stack>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </Paper>
      )}

      {returnsTab === 'history' && (
        <Paper>
          {returnsHistoryQuery.isLoading ? (
            <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
              <CircularProgress />
            </Box>
          ) : (returnsHistoryQuery.data ?? []).length === 0 ? (
            <Box sx={{ py: 6, textAlign: 'center' }}>
              <Typography color="text.secondary">No return history yet.</Typography>
            </Box>
          ) : (
            <TableContainer sx={STICKY_TABLE_CONTAINER_SX}>
              <Table stickyHeader>
                <TableHead>
                  <TableRow sx={{ bgcolor: '#CFD8DC' }}>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>HU</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Material</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Line</TableCell>
                    <TableCell sx={{ ...STICKY_HEADER_CELL_SX }} align="right">Qty</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Cause</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Requested by</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Result</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Actioned by</TableCell>
                    <TableCell sx={STICKY_HEADER_CELL_SX}>Date</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {(returnsHistoryQuery.data ?? []).map((item) => (
                    <TableRow key={item.request_line_id} hover>
                      <TableCell>
                        <Typography variant="body2" fontWeight={600}>
                          {extractReturnHu(item.note)}
                        </Typography>
                      </TableCell>
                      <TableCell>
                        <Typography variant="body2" fontWeight={600}>
                          {item.material_code}
                        </Typography>
                        {item.material_desc && (
                          <Typography variant="caption" color="text.secondary">
                            {item.material_desc}
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell>{item.production_line}</TableCell>
                      <TableCell align="right">{formatQty(item.qty_requested, item.uom)}</TableCell>
                      <TableCell>{extractReturnCause(item.note)}</TableCell>
                      <TableCell>
                        <Typography variant="body2">{item.requested_by_name}</Typography>
                        <Typography variant="caption" color="text.secondary">
                          ID {item.requested_by_personnel_id}
                        </Typography>
                      </TableCell>
                      <TableCell>
                        {item.status === 'DONE' ? (
                          <Chip size="small" color="success" label="Received" />
                        ) : (
                          <Stack spacing={0.25}>
                            <Chip size="small" color="error" label="Rejected" />
                            {item.rejected_reason && (
                              <Typography variant="caption" color="text.secondary">
                                {item.rejected_reason}
                              </Typography>
                            )}
                          </Stack>
                        )}
                      </TableCell>
                      <TableCell>{item.actioned_by_name ?? '—'}</TableCell>
                      <TableCell>{item.actioned_at ? formatTimestamp(item.actioned_at) : '—'}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </Paper>
      )}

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

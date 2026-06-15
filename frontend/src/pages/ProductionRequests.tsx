import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Snackbar,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import type { ChipProps, SelectChangeEvent } from '@mui/material';
import CancelIcon from '@mui/icons-material/Cancel';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { ProductionRequest, RequestLine, RequestLineStatus } from '../api/types';

const REFRESH_INTERVAL_MS = 10_000;

type StatusFilter = 'ALL' | RequestLineStatus;

const STATUS_FILTERS: { value: StatusFilter; label: string }[] = [
  { value: 'ALL', label: 'All' },
  { value: 'SENT', label: 'Sent' },
  { value: 'IN_PROGRESS', label: 'In Progress' },
  { value: 'DONE', label: 'Done' },
  { value: 'CANCELLED', label: 'Cancelled' },
];

const STATUS_CHIP: Record<RequestLineStatus, { label: string; color: ChipProps['color'] }> = {
  SENT: { label: 'Sent', color: 'info' },
  IN_PROGRESS: { label: 'In Progress', color: 'warning' },
  DONE: { label: 'Done', color: 'success' },
  CANCELLED: { label: 'Cancelled', color: 'default' },
};

interface Row {
  line: RequestLine;
  requestedAt: string;
  isPlanned: boolean;
}

function formatTimestamp(iso: string): string {
  // Backend stores naive UTC; treat the string as UTC so local time is correct.
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

export function ProductionRequests() {
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<StatusFilter>('ALL');
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);

  const requestsQuery = useQuery({
    queryKey: ['my-requests', filter],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionRequest[]>('/requests/mine', {
        params: filter === 'ALL' ? undefined : { status: filter },
      });
      return data;
    },
    refetchInterval: REFRESH_INTERVAL_MS,
    // Keep polling even when this tab is in the background, so a warehouse scan
    // (SENT -> IN_PROGRESS) shows up here without the team leader refocusing.
    refetchIntervalInBackground: true,
  });

  // Flatten requests into per-line rows. When a status filter is active the
  // backend returns whole requests that *contain* a matching line, so we also
  // narrow the displayed lines to that status for an accurate table.
  const rows = useMemo<Row[]>(() => {
    const data = requestsQuery.data ?? [];
    const result: Row[] = [];
    for (const request of data) {
      for (const line of request.lines) {
        if (filter !== 'ALL' && line.status !== filter) continue;
        result.push({
          line,
          requestedAt: request.created_at,
          isPlanned: request.is_planned,
        });
      }
    }
    return result;
  }, [requestsQuery.data, filter]);

  const cancelMutation = useMutation({
    mutationFn: async (lineId: number) => {
      const { data } = await apiClient.patch<RequestLine>(`/request-lines/${lineId}/cancel`);
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Request line cancelled.', severity: 'success' });
      queryClient.invalidateQueries({ queryKey: ['my-requests'] });
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to cancel.'), severity: 'error' });
    },
  });

  const receiveMutation = useMutation({
    mutationFn: async (lineId: number) => {
      const { data } = await apiClient.patch<RequestLine>(`/request-lines/${lineId}/receive`);
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Receipt confirmed.', severity: 'success' });
      queryClient.invalidateQueries({ queryKey: ['my-requests'] });
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to confirm receipt.'), severity: 'error' });
    },
  });

  function handleFilterChange(event: SelectChangeEvent<StatusFilter>) {
    setFilter(event.target.value as StatusFilter);
  }

  const pendingLineId =
    cancelMutation.isPending
      ? cancelMutation.variables
      : receiveMutation.isPending
        ? receiveMutation.variables
        : null;

  return (
    <Stack spacing={3}>
      <Box
        sx={{
          display: 'flex',
          alignItems: { xs: 'flex-start', sm: 'flex-end' },
          justifyContent: 'space-between',
          gap: 2,
          flexDirection: { xs: 'column', sm: 'row' },
        }}
      >
        <Box>
          <Typography variant="h5" gutterBottom>
            My Requests
          </Typography>
          <Typography color="text.secondary">
            Track your requested materials. Updates automatically every 10 seconds.
          </Typography>
        </Box>
        <FormControl size="small" sx={{ minWidth: { xs: '100%', sm: 160 }, width: { xs: '100%', sm: 'auto' } }}>
          <InputLabel id="status-filter-label">Status</InputLabel>
          <Select<StatusFilter>
            labelId="status-filter-label"
            label="Status"
            value={filter}
            onChange={handleFilterChange}
          >
            {STATUS_FILTERS.map((option) => (
              <MenuItem key={option.value} value={option.value}>
                {option.label}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
      </Box>

      {requestsQuery.isError && (
        <Alert severity="error">
          {apiErrorMessage(requestsQuery.error, 'Failed to load your requests.')}
        </Alert>
      )}

      <Paper>
        {requestsQuery.isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
            <CircularProgress />
          </Box>
        ) : rows.length === 0 ? (
          <Box sx={{ py: 6, textAlign: 'center' }}>
            <Typography color="text.secondary">
              {filter === 'ALL'
                ? 'You have no requests yet.'
                : 'No request lines match this filter.'}
            </Typography>
          </Box>
        ) : (
          <TableContainer sx={{ overflowX: 'auto' }}>
            <Table>
              <TableHead>
                <TableRow>
                  <TableCell>Material</TableCell>
                  <TableCell align="right">Quantity</TableCell>
                  <TableCell align="right">Fed</TableCell>
                  <TableCell>Status</TableCell>
                  <TableCell>Requested At</TableCell>
                  <TableCell align="right">Actions</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map(({ line, requestedAt, isPlanned }) => {
                  const chip = STATUS_CHIP[line.status];
                  const isRowPending = pendingLineId === line.id;
                  return (
                    <TableRow key={line.id} hover>
                      <TableCell>{line.material_code}</TableCell>
                      <TableCell align="right">{line.quantity}</TableCell>
                      <TableCell align="right">{line.qty_fed}</TableCell>
                      <TableCell>
                        <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
                          <Chip size="small" label={chip.label} color={chip.color} />
                          {!isPlanned && (
                            <Chip size="small" variant="outlined" label="Unplanned" />
                          )}
                        </Stack>
                      </TableCell>
                      <TableCell>{formatTimestamp(requestedAt)}</TableCell>
                      <TableCell align="right">
                        {line.status === 'SENT' && (
                          <Button
                            size="small"
                            color="error"
                            startIcon={<CancelIcon />}
                            disabled={isRowPending}
                            onClick={() => cancelMutation.mutate(line.id)}
                          >
                            Cancel
                          </Button>
                        )}
                        {/* Optional acknowledgement — the warehouse scan is the proof of
                            feeding, so this only stamps the team leader's own receipt. */}
                        {(line.status === 'IN_PROGRESS' || line.status === 'DONE') &&
                          (line.received_at ? (
                            <Chip size="small" variant="outlined" color="success" label="Received" />
                          ) : (
                            <Button
                              size="small"
                              color="success"
                              variant="outlined"
                              startIcon={<CheckCircleIcon />}
                              disabled={isRowPending}
                              onClick={() => receiveMutation.mutate(line.id)}
                            >
                              Receive
                            </Button>
                          ))}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </Paper>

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

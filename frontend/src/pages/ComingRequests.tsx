import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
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
  DialogTitle,
  FormControl,
  InputAdornment,
  InputLabel,
  MenuItem,
  OutlinedInput,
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
  TextField,
  Typography,
} from '@mui/material';
import type { SelectChangeEvent } from '@mui/material';
import SearchIcon from '@mui/icons-material/Search';
import CheckIcon from '@mui/icons-material/Check';
import CloseIcon from '@mui/icons-material/Close';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import { useAuth } from '../auth/AuthContext';
import type { ProductionLine, RequestLineStatus, WarehouseQueueItem } from '../api/types';

// Reasons procurement can give when rejecting an unplanned request (matches backend).
const REJECT_REASONS = ['Not needed', 'No stock', 'Wrong request', 'Other'] as const;

// Refresh the data every few seconds (no Submit) — the TV board is always live.
const REFRESH_INTERVAL_MS = 5_000;
// How long a request "should" take before it's late. Fixed to start (refine later).
const LIMIT_MS = 2 * 60 * 60 * 1000; // 2 hours
const WARN_MS = 30 * 60 * 1000; // under 30 min left -> orange

type BoardStatus = 'OPEN' | 'SENT' | 'IN_PROGRESS';

const STATUS_FILTERS: { value: BoardStatus; label: string }[] = [
  { value: 'OPEN', label: 'Open (all)' },
  { value: 'SENT', label: 'Sent' },
  { value: 'IN_PROGRESS', label: 'Preparing' },
];

const STATUS_LABEL: Record<RequestLineStatus, string> = {
  SENT: 'Sent',
  IN_PROGRESS: 'Preparing',
  DONE: 'Done',
  CANCELLED: 'Cancelled',
};

function deadlineMs(requestedAtIso: string): number {
  // Backend stores naive UTC; treat the string as UTC so the clock is correct.
  const normalized =
    requestedAtIso.endsWith('Z') || requestedAtIso.includes('+')
      ? requestedAtIso
      : `${requestedAtIso}Z`;
  return new Date(normalized).getTime() + LIMIT_MS;
}

function formatClock(iso: string): string {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const d = new Date(normalized);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/** Remaining time as a compact string; "LATE …" when overdue. */
function formatRemaining(remainingMs: number): string {
  const overdue = remainingMs < 0;
  const totalSec = Math.floor(Math.abs(remainingMs) / 1000);
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  const core =
    h > 0 ? `${h}h ${String(m).padStart(2, '0')}m` : `${m}m ${String(s).padStart(2, '0')}s`;
  return overdue ? `LATE ${core}` : core;
}

function timerColor(remainingMs: number): 'success' | 'warning' | 'error' {
  if (remainingMs <= 0) return 'error';
  if (remainingMs <= WARN_MS) return 'warning';
  return 'success';
}

interface ComingRequestsProps {
  // true = the planned board (default); false = the separate Unplanned view.
  planned?: boolean;
}

export function ComingRequests({ planned = true }: ComingRequestsProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  // Procurement (and admin) approve/reject unplanned requests right on this tab.
  const canDecide = user?.role === 'procurement' || user?.role === 'admin';

  const [search, setSearch] = useState('');
  const [lineId, setLineId] = useState<number | ''>('');
  const [status, setStatus] = useState<BoardStatus>('OPEN');
  // Reject flow: which request is being rejected + the chosen reason.
  const [rejecting, setRejecting] = useState<WarehouseQueueItem | null>(null);
  const [rejectReason, setRejectReason] = useState<string>(REJECT_REASONS[0]);
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);

  // A 1-second ticker so the countdowns move smoothly between data refreshes.
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  // Always pull every open line (SENT + IN_PROGRESS); line/status/search filter live.
  // `planned` splits the planned board from the separate Unplanned view server-side.
  const boardQuery = useQuery({
    queryKey: ['coming-requests', planned],
    queryFn: async () => {
      const { data } = await apiClient.get<WarehouseQueueItem[]>('/warehouse/queue', {
        params: { status: 'OPEN', planned },
      });
      return data;
    },
    refetchInterval: REFRESH_INTERVAL_MS,
    refetchIntervalInBackground: true, // keep ticking even when the TV tab is in the back
  });

  const allRows = useMemo(() => boardQuery.data ?? [], [boardQuery.data]);

  const rows = useMemo(() => {
    const term = search.trim().toLowerCase();
    const filtered = allRows.filter((item) => {
      if (lineId !== '' && item.production_line_id !== lineId) return false;
      if (status !== 'OPEN' && item.status !== status) return false;
      if (term !== '') {
        const haystack = `${item.material_code} ${item.material_desc ?? ''}`.toLowerCase();
        if (!haystack.includes(term)) return false;
      }
      return true;
    });
    // Most-urgent first: earliest deadline (most overdue) at the top. An approved
    // unplanned request's timer starts at approval, not when it was raised (the
    // warehouse couldn't act on it before then). Pending/rejected have no timer.
    return filtered
      .map((item) => ({ item, deadline: deadlineMs(item.approved_at ?? item.requested_at) }))
      .sort((a, b) => a.deadline - b.deadline);
  }, [allRows, search, lineId, status]);

  // Only running timers (approved/planned, open) count toward "late".
  const lateCount = rows.filter(
    ({ item, deadline }) =>
      (item.is_planned || item.unplanned_status === 'APPROVED') && deadline - now <= 0,
  ).length;

  const decideMutation = useMutation({
    mutationFn: async (vars: { id: number; action: 'approve' | 'reject'; reason?: string }) => {
      const url = `/unplanned-requests/${vars.id}/${vars.action}`;
      const { data } = await apiClient.patch(
        url,
        vars.action === 'reject' ? { reason: vars.reason } : undefined,
      );
      return data;
    },
    onSuccess: (_data, vars) => {
      setToast({
        msg: vars.action === 'approve' ? 'Request approved.' : 'Request rejected.',
        severity: 'success',
      });
      setRejecting(null);
      queryClient.invalidateQueries({ queryKey: ['coming-requests'] });
      queryClient.invalidateQueries({ queryKey: ['unplanned-open-count'] });
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Action failed.'), severity: 'error' });
    },
  });

  function handleLineChange(event: SelectChangeEvent<number>) {
    const value = event.target.value;
    setLineId(value === ('' as unknown as number) ? '' : (value as number));
  }

  // A row is feedable when planned, or unplanned-and-approved. Procurement doesn't
  // feed, so its clicks never open the scan view.
  function feedable(item: WarehouseQueueItem): boolean {
    return item.is_planned || item.unplanned_status === 'APPROVED';
  }

  function openScan(item: WarehouseQueueItem) {
    if (canDecide || !feedable(item)) return; // locked/rejected rows aren't scannable
    // Open the existing scan-to-feed view, pre-loaded on this request's line.
    navigate(
      `/warehouse?line_id=${item.production_line_id}&status=OPEN&focus=${item.request_line_id}`,
    );
  }

  return (
    <Stack spacing={2} sx={{ p: { xs: 1, md: 2 } }}>
      <Box sx={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 2 }}>
        <Typography variant="h3" fontWeight={800}>
          {planned ? 'Coming Requests' : 'Unplanned Requests'}
        </Typography>
        <Stack direction="row" spacing={1.5} alignItems="center">
          <Chip
            label={`${rows.length} waiting`}
            color="info"
            sx={{ fontSize: '1.4rem', fontWeight: 700, height: 44, px: 1 }}
          />
          <Chip
            label={`${lateCount} late`}
            color={lateCount > 0 ? 'error' : 'default'}
            sx={{ fontSize: '1.4rem', fontWeight: 700, height: 44, px: 1 }}
          />
        </Stack>
      </Box>

      {/* Live filters — no Submit; everything updates as you type/select. */}
      <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }}>
        <TextField
          placeholder="Search material code or description…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          autoComplete="off"
          sx={{ flexGrow: 1, '& input': { fontSize: '1.3rem', py: 1.5 } }}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon fontSize="large" />
              </InputAdornment>
            ),
          }}
        />
        <FormControl sx={{ minWidth: 220 }}>
          <InputLabel id="board-line-label" shrink>
            Line
          </InputLabel>
          <Select<number>
            labelId="board-line-label"
            input={<OutlinedInput notched label="Line" />}
            value={lineId === '' ? ('' as unknown as number) : lineId}
            onChange={handleLineChange}
            displayEmpty
            renderValue={(value) =>
              value === ('' as unknown as number) || value === undefined
                ? 'All lines'
                : (linesQuery.data?.find((l) => l.id === value)?.name ?? String(value))
            }
            sx={{ fontSize: '1.2rem' }}
          >
            <MenuItem value={'' as unknown as number}>All lines</MenuItem>
            {linesQuery.data?.map((line) => (
              <MenuItem key={line.id} value={line.id}>
                {line.name}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
        <FormControl sx={{ minWidth: 200 }}>
          <InputLabel id="board-status-label">Status</InputLabel>
          <Select<BoardStatus>
            labelId="board-status-label"
            label="Status"
            value={status}
            onChange={(e) => setStatus(e.target.value as BoardStatus)}
            sx={{ fontSize: '1.2rem' }}
          >
            {STATUS_FILTERS.map((option) => (
              <MenuItem key={option.value} value={option.value}>
                {option.label}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
      </Stack>

      {boardQuery.isError && (
        <Alert severity="error" sx={{ fontSize: '1.1rem' }}>
          {apiErrorMessage(boardQuery.error, 'Failed to load the board.')}
        </Alert>
      )}

      <Paper>
        {boardQuery.isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 8 }}>
            <CircularProgress />
          </Box>
        ) : rows.length === 0 ? (
          <Box sx={{ py: 8, textAlign: 'center' }}>
            <Typography variant="h5" color="text.secondary">
              {allRows.length === 0
                ? planned
                  ? 'No open requests — all caught up.'
                  : 'No unplanned requests.'
                : 'No requests match the current filters.'}
            </Typography>
          </Box>
        ) : (
          <TableContainer>
            <Table>
              <TableHead>
                <TableRow sx={{ '& th': { fontSize: '1.1rem', fontWeight: 700 } }}>
                  <TableCell sx={{ width: 200 }}>Timer</TableCell>
                  <TableCell>Material</TableCell>
                  <TableCell>Line / PN</TableCell>
                  <TableCell align="right">Qty</TableCell>
                  <TableCell>Requested By</TableCell>
                  <TableCell>At</TableCell>
                  <TableCell>Status</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map(({ item, deadline }) => {
                  const remaining = deadline - now;
                  const color = timerColor(remaining);
                  const isPending = !item.is_planned && item.unplanned_status === 'PENDING';
                  const isRejected = !item.is_planned && item.unplanned_status === 'REJECTED';
                  // Pending/rejected rows have no running timer (and rejected is greyed).
                  const showTimer = !isPending && !isRejected;
                  const canScan = feedable(item) && !canDecide;
                  return (
                    <TableRow
                      key={item.request_line_id}
                      hover={canScan}
                      onClick={() => openScan(item)}
                      sx={{
                        cursor: canScan ? 'pointer' : 'default',
                        '& td': { fontSize: '1.25rem', py: 1.75 },
                        ...(isRejected && { bgcolor: 'action.disabledBackground', opacity: 0.6 }),
                        ...(showTimer && color === 'error' && { bgcolor: 'error.light' }),
                      }}
                    >
                      <TableCell>
                        {showTimer ? (
                          <Chip
                            label={formatRemaining(remaining)}
                            color={color}
                            sx={{ fontSize: '1.3rem', fontWeight: 800, height: 48, px: 1.5 }}
                          />
                        ) : (
                          <Chip
                            label={isPending ? 'Waiting procurement' : 'Rejected'}
                            color={isPending ? 'warning' : 'default'}
                            variant={isPending ? 'filled' : 'outlined'}
                            sx={{ fontSize: '1rem', fontWeight: 700, height: 40 }}
                          />
                        )}
                      </TableCell>
                      <TableCell>
                        <Typography sx={{ fontSize: '1.3rem', fontWeight: 700 }}>
                          {item.material_code}
                        </Typography>
                        {item.material_desc && (
                          <Typography sx={{ fontSize: '1rem' }} color="text.secondary">
                            {item.material_desc}
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell>
                        <Typography sx={{ fontSize: '1.2rem' }}>{item.production_line}</Typography>
                        <Typography sx={{ fontSize: '1rem' }} color="text.secondary">
                          {item.part_number ?? '—'}
                        </Typography>
                      </TableCell>
                      <TableCell align="right">
                        {(() => {
                          // Unplanned rows show only the qty + an orange "Unplanned" badge —
                          // never a plan-today/week number (it doesn't apply). Planned rows
                          // show the plan line only when there's a real plan-today figure;
                          // when it's null/zero (e.g. Sunday) we show nothing but the qty.
                          const isUnplanned = !item.is_planned;
                          const hasPlanToday =
                            item.qty_planned_today != null && item.qty_planned_today > 0;
                          const overPlan =
                            !isUnplanned &&
                            item.qty_weekly_total != null &&
                            item.qty_requested > item.qty_weekly_total;
                          return (
                            <>
                              <Typography
                                sx={{ fontSize: '1.35rem', fontWeight: 700 }}
                                color={overPlan ? 'error.main' : 'text.primary'}
                              >
                                {item.qty_requested}
                              </Typography>
                              {isUnplanned ? (
                                <Box sx={{ mt: 0.5 }}>
                                  <Chip
                                    size="small"
                                    color="warning"
                                    variant="outlined"
                                    label="Unplanned"
                                  />
                                </Box>
                              ) : (
                                hasPlanToday && (
                                  <Typography
                                    sx={{ fontSize: '0.95rem' }}
                                    color={overPlan ? 'error.main' : 'text.secondary'}
                                  >
                                    plan today {item.qty_planned_today}
                                    {item.qty_weekly_total != null
                                      ? ` · week ${item.qty_weekly_total}`
                                      : ''}
                                    {overPlan ? ' ⚠' : ''}
                                  </Typography>
                                )
                              )}
                            </>
                          );
                        })()}
                      </TableCell>
                      <TableCell>
                        <Typography sx={{ fontSize: '1.15rem' }}>
                          {item.requested_by_name}
                        </Typography>
                        <Typography sx={{ fontSize: '0.95rem' }} color="text.secondary">
                          ID {item.requested_by_personnel_id}
                        </Typography>
                      </TableCell>
                      <TableCell>
                        <Typography sx={{ fontSize: '1.15rem' }}>
                          {formatClock(item.requested_at)}
                        </Typography>
                      </TableCell>
                      <TableCell onClick={(e) => e.stopPropagation()}>
                        {canDecide && isPending ? (
                          <Stack direction="row" spacing={1}>
                            <Button
                              size="small"
                              variant="contained"
                              color="success"
                              startIcon={<CheckIcon />}
                              disabled={decideMutation.isPending}
                              onClick={() =>
                                decideMutation.mutate({ id: item.request_id, action: 'approve' })
                              }
                            >
                              Approve
                            </Button>
                            <Button
                              size="small"
                              variant="outlined"
                              color="error"
                              startIcon={<CloseIcon />}
                              disabled={decideMutation.isPending}
                              onClick={() => {
                                setRejectReason(REJECT_REASONS[0]);
                                setRejecting(item);
                              }}
                            >
                              Reject
                            </Button>
                          </Stack>
                        ) : isPending ? (
                          <Chip
                            label="Waiting procurement"
                            color="warning"
                            sx={{ fontSize: '1rem', fontWeight: 700, height: 40 }}
                          />
                        ) : isRejected ? (
                          <Chip
                            label={`Rejected${item.rejected_reason ? ` · ${item.rejected_reason}` : ''}`}
                            variant="outlined"
                            sx={{ fontSize: '1rem', fontWeight: 700, height: 40 }}
                          />
                        ) : (
                          <Chip
                            label={STATUS_LABEL[item.status]}
                            color={item.status === 'IN_PROGRESS' ? 'warning' : 'info'}
                            sx={{ fontSize: '1.1rem', fontWeight: 700, height: 40 }}
                          />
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

      {/* Reject reason picker (procurement). */}
      <Dialog open={rejecting !== null} onClose={() => setRejecting(null)} fullWidth maxWidth="xs">
        <DialogTitle>Reject unplanned request</DialogTitle>
        <DialogContent>
          <Typography sx={{ mb: 2 }} color="text.secondary">
            {rejecting?.material_code} — {rejecting?.qty_requested} requested by{' '}
            {rejecting?.requested_by_name}
          </Typography>
          <FormControl fullWidth>
            <InputLabel id="reject-reason-label">Reason</InputLabel>
            <Select
              labelId="reject-reason-label"
              label="Reason"
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
            >
              {REJECT_REASONS.map((reason) => (
                <MenuItem key={reason} value={reason}>
                  {reason}
                </MenuItem>
              ))}
            </Select>
          </FormControl>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setRejecting(null)}>Cancel</Button>
          <Button
            variant="contained"
            color="error"
            disabled={decideMutation.isPending}
            onClick={() =>
              rejecting &&
              decideMutation.mutate({
                id: rejecting.request_id,
                action: 'reject',
                reason: rejectReason,
              })
            }
          >
            Reject
          </Button>
        </DialogActions>
      </Dialog>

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

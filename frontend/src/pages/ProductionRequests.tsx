import { useEffect, useMemo, useState } from 'react';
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
  TablePagination,
  TableRow,
  TextField,
  Tooltip,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material';
import type { ChipProps, SelectChangeEvent } from '@mui/material';
import CancelIcon from '@mui/icons-material/Cancel';
import UndoIcon from '@mui/icons-material/Undo';
import ArrowBackIcon from '@mui/icons-material/ArrowBack';
import CheckCircleOutlineIcon from '@mui/icons-material/CheckCircleOutline';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import { useAuth } from '../auth/AuthContext';
import {
  buildRowUpdateKeys,
  loadSeenTeamLeaderUpdateKeys,
  saveSeenTeamLeaderUpdateKeys,
} from '../notifications/teamLeaderUpdates';
import type {
  ProductionLine,
  ProductionRequest,
  RequestLine,
  RequestLineStatus,
  ReturnRequestCreate,
} from '../api/types';

const REFRESH_INTERVAL_MS = 10_000;

const STATUS_FILTERS: { value: RequestLineStatus; label: string }[] = [
  { value: 'SENT', label: 'Sent' },
  { value: 'IN_PROGRESS', label: 'In progress' },
  { value: 'DONE', label: 'Done' },
  { value: 'NO_STOCK', label: 'No stock' },
  { value: 'CANCELLED', label: 'Cancelled' },
];

const STATUS_CHIP: Record<RequestLineStatus, { label: string; color: ChipProps['color'] }> = {
  SENT: { label: 'Sent', color: 'info' },
  IN_PROGRESS: { label: 'In progress', color: 'info' },
  DONE: { label: 'Done', color: 'success' },
  NO_STOCK: { label: 'No stock', color: 'warning' },
  CANCELLED: { label: 'Cancelled', color: 'default' },
};

const TABLE_HEAD_CELL_SX = {
  color: '#35546B',
  fontWeight: 800,
  fontSize: '0.78rem',
  letterSpacing: '0.04em',
  textTransform: 'uppercase',
  py: 1.25,
  borderBottom: '1px solid #D8E0E8',
  bgcolor: '#EEF3F7',
};

type ReturnFilter = 'ALL' | 'NO_RETURN' | 'PENDING' | 'CONFIRMED' | 'REJECTED';

const RETURN_FILTERS: { value: ReturnFilter; label: string }[] = [
  { value: 'ALL', label: 'All' },
  { value: 'NO_RETURN', label: 'No return' },
  { value: 'PENDING', label: 'Return pending' },
  { value: 'CONFIRMED', label: 'Return confirmed' },
  { value: 'REJECTED', label: 'Return rejected' },
];


interface Row {
  requestId: number;
  requestLineId: number;
  line: RequestLine;
  requestedAt: string;
  whDoneAt: string | null;
  receivedAt: string | null;
  receivedQty: number;
  productionLineId: number;
  productionLineName: string;
  isPlanned: boolean;
  unplannedStatus: ProductionRequest['unplanned_status'];
  rejectedReason: ProductionRequest['rejected_reason'];
  returnStrip: ReturnStrip | null;
  hasAnyReturn: boolean;
  updateKeys: string[];
}

interface ReturnStrip {
  status: RequestLineStatus;
  qty: number;
  cause: string;
  rejectedReason: string | null;
  createdAt: string;
}

const RETURN_CAUSES = [
  'Machine downtime',
  'Damaged',
  'Wrong material delivered',
  'Excess material',
] as const;

function parseReturnNote(note: string | null): {
  cause: string;
} {
  if (!note) {
    return { cause: 'Return' };
  }
  if (!note.startsWith('Return: ')) {
    return { cause: note };
  }

  const withoutPrefix = note.slice('Return: '.length);
  const tokens = withoutPrefix
    .split(' - ')
    .map((t) => t.trim())
    .filter((t) => t.length > 0);

  if (tokens.length === 0) {
    return { cause: 'Return' };
  }

  const cause = tokens[0];
  return { cause };
}

function formatTimestamp(iso: string): string {
  // Backend stores naive UTC; treat the string as UTC so local time is correct.
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

function formatTimestampShort(iso: string): string {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return iso;
  const datePart = date.toLocaleDateString();
  const timePart = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  return `${datePart} ${timePart}`;
}

function formatTimestampParts(iso: string): { date: string; time: string } {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) {
    return { date: iso, time: '' };
  }
  return {
    date: date.toLocaleDateString(),
    time: date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
  };
}

function formatQty(qty: number, uom: string | null): string {
  return `${qty} ${uom ?? 'pc'}`;
}

function returnStatusChipMeta(status: RequestLineStatus): {
  label: string;
  shortLabel: string;
  color: ChipProps['color'];
} {
  if (status === 'DONE') return { label: 'Return confirmed', shortLabel: 'Ret ok', color: 'success' };
  if (status === 'CANCELLED') return { label: 'Return rejected', shortLabel: 'Ret no', color: 'error' };
  return { label: 'Return pending', shortLabel: 'Ret wait', color: 'warning' };
}

function returnDisplayQty(strip: ReturnStrip, uom: string | null): string {
  const qty = strip.status === 'CANCELLED' ? 0 : strip.qty;
  return formatQty(qty, uom);
}

function durationMinutes(startIso: string, endIso: string): number | null {
  const startNorm = startIso.endsWith('Z') || startIso.includes('+') ? startIso : `${startIso}Z`;
  const endNorm = endIso.endsWith('Z') || endIso.includes('+') ? endIso : `${endIso}Z`;
  const start = new Date(startNorm);
  const end = new Date(endNorm);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return null;
  const deltaMs = end.getTime() - start.getTime();
  if (deltaMs < 0) return null;
  return Math.round(deltaMs / 60000);
}

function formatDuration(mins: number | null): string {
  if (mins == null) return '-';
  if (mins < 60) return `${mins}m`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m === 0 ? `${h}h` : `${h}h ${m}m`;
}

function todayLocalISO(): string {
  const d = new Date();
  const local = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

function toLocalDateISO(iso: string): string {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const d = new Date(normalized);
  if (Number.isNaN(d.getTime())) return '';
  const local = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

function lineDisplayName(lineId: number, lineNameById: Map<number, string>): string {
  const known = lineNameById.get(lineId);
  if (known) return known;
  return `Line ${lineId}`;
}

export function ProductionRequests() {
  const { user } = useAuth();
  const isPreparer = user?.role === 'preparer';
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'));
  const queryClient = useQueryClient();
  const [lineFilter, setLineFilter] = useState<number[]>([]);
  const [statusFilter, setStatusFilter] = useState<RequestLineStatus[]>([]);
  const [returnFilter, setReturnFilter] = useState<ReturnFilter>('ALL');
  const [fromDate, setFromDate] = useState('');
  const [toDate, setToDate] = useState(() => todayLocalISO());
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(10);
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);
  const [returnDialog, setReturnDialog] = useState<{
    lineId: number;
    maxQty: number;
    uom: string | null;
  } | null>(null);
  const [seenVersion, setSeenVersion] = useState(0);
  const [returnQty, setReturnQty] = useState('');
  const [returnCause, setReturnCause] = useState<string>(RETURN_CAUSES[0]);
  const [returnVdaHuObject, setReturnVdaHuObject] = useState('');
  const [returnNote, setReturnNote] = useState('');

  const hasActiveFilters =
    search.trim() !== '' ||
    lineFilter.length > 0 ||
    statusFilter.length > 0 ||
    returnFilter !== 'ALL' ||
    fromDate !== '' ||
    toDate !== todayLocalISO();

  const requestsQuery = useQuery({
    queryKey: ['my-requests'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionRequest[]>('/requests/mine');
      return data;
    },
    refetchInterval: REFRESH_INTERVAL_MS,
    // Keep polling even when this tab is in the background, so a warehouse scan
    // (SENT -> IN_PROGRESS) shows up here without the team leader refocusing.
    refetchIntervalInBackground: true,
  });

  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  const lineNameById = useMemo(() => {
    const map = new Map<number, string>();
    for (const line of linesQuery.data ?? []) map.set(line.id, line.name);
    return map;
  }, [linesQuery.data]);

  const returnBySourceLineId = useMemo(() => {
    const bySource = new Map<number, ReturnStrip>();
    for (const request of requestsQuery.data ?? []) {
      if (!request.is_return || request.source_request_line_id == null || request.lines.length === 0) continue;
      const returnLine = request.lines[0];
      const parsedNote = parseReturnNote(request.note);
      const current: ReturnStrip = {
        status: returnLine.status,
        qty: returnLine.quantity,
        cause: parsedNote.cause,
        rejectedReason: request.rejected_reason,
        createdAt: request.created_at,
      };
      const existing = bySource.get(request.source_request_line_id);
      if (!existing || new Date(current.createdAt).getTime() > new Date(existing.createdAt).getTime()) {
        bySource.set(request.source_request_line_id, current);
      }
    }
    return bySource;
  }, [requestsQuery.data]);

  const lineOptions = useMemo(() => {
    const seen = new Set<number>();
    const opts: { id: number; name: string }[] = [];
    for (const request of requestsQuery.data ?? []) {
      if (request.is_return || seen.has(request.production_line_id)) continue;
      seen.add(request.production_line_id);
      opts.push({
        id: request.production_line_id,
        name: lineDisplayName(request.production_line_id, lineNameById),
      });
    }
    return opts.sort((a, b) => a.name.localeCompare(b.name));
  }, [requestsQuery.data, lineNameById]);

  const missingLineIds = useMemo(() => {
    const ids = new Set<number>();
    for (const request of requestsQuery.data ?? []) {
      if (request.is_return) continue;
      if (!lineNameById.has(request.production_line_id)) ids.add(request.production_line_id);
    }
    return Array.from(ids).sort((a, b) => a - b);
  }, [requestsQuery.data, lineNameById]);

  const rows = useMemo<Row[]>(() => {
    const term = search.trim().toLowerCase();
    const result: Row[] = [];
    for (const request of requestsQuery.data ?? []) {
      if (request.is_return) continue;
      for (const line of request.lines) {
        result.push({
          requestId: request.id,
          requestLineId: line.id,
          line,
          requestedAt: request.created_at,
          whDoneAt: line.prepared_at,
          receivedAt: line.received_at,
          receivedQty: line.received_at ? line.qty_fed : 0,
          productionLineId: request.production_line_id,
          productionLineName: lineDisplayName(request.production_line_id, lineNameById),
          isPlanned: request.is_planned,
          unplannedStatus: request.unplanned_status,
          rejectedReason: request.rejected_reason,
          returnStrip: returnBySourceLineId.get(line.id) ?? null,
          hasAnyReturn: returnBySourceLineId.has(line.id),
          updateKeys: buildRowUpdateKeys(request, line),
        });
      }
    }
    return result.filter((row) => {
      if (lineFilter.length > 0 && !lineFilter.includes(row.productionLineId)) return false;
      if (statusFilter.length > 0 && !statusFilter.includes(row.line.status)) return false;

      if (returnFilter === 'NO_RETURN' && row.returnStrip != null) return false;
      if (returnFilter === 'PENDING' && row.returnStrip?.status !== 'SENT') return false;
      if (returnFilter === 'CONFIRMED' && row.returnStrip?.status !== 'DONE') return false;
      if (returnFilter === 'REJECTED' && row.returnStrip?.status !== 'CANCELLED') return false;

      const reqDate = toLocalDateISO(row.requestedAt);
      if (fromDate && reqDate < fromDate) return false;
      if (toDate && reqDate > toDate) return false;
      if (term) {
        const haystack = `${row.line.material_code} ${row.productionLineName} ${row.line.status}`.toLowerCase();
        if (!haystack.includes(term)) return false;
      }
      return true;
    }).sort((a, b) => {
      const timeDelta = new Date(b.requestedAt).getTime() - new Date(a.requestedAt).getTime();
      if (timeDelta !== 0) return timeDelta;
      return b.line.id - a.line.id;
    });
  }, [
    requestsQuery.data,
    lineNameById,
    returnBySourceLineId,
    lineFilter,
    statusFilter,
    returnFilter,
    fromDate,
    toDate,
    search,
  ]);

  useEffect(() => {
    setPage(0);
  }, [lineFilter, statusFilter, returnFilter, fromDate, toDate, search]);

  const pagedRows = useMemo(() => {
    const start = page * rowsPerPage;
    return rows.slice(start, start + rowsPerPage);
  }, [rows, page, rowsPerPage]);

  const receivedSummary = useMemo(() => {
    const receivedRows = rows.filter((row) => row.receivedAt != null);
    return {
      qty: receivedRows.reduce((sum, row) => sum + row.receivedQty, 0),
      count: receivedRows.length,
    };
  }, [rows]);

  const seenKeys = useMemo(() => {
    if (!user?.personnel_id) return new Set<string>();
    return loadSeenTeamLeaderUpdateKeys(user.personnel_id);
  }, [user?.personnel_id, seenVersion]);

  const unseenKeys = useMemo(() => {
    const out = new Set<string>();
    for (const row of rows) {
      for (const key of row.updateKeys) {
        if (!seenKeys.has(key)) out.add(key);
      }
    }
    return out;
  }, [rows, seenKeys]);

  function markRowSeen(updateKeys: string[]) {
    if (!user?.personnel_id || updateKeys.length === 0) return;
    const fresh = updateKeys.filter((k) => unseenKeys.has(k));
    if (fresh.length === 0) return;
    saveSeenTeamLeaderUpdateKeys(user.personnel_id, fresh);
    setSeenVersion((v) => v + 1);
  }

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

  const returnMutation = useMutation({
    mutationFn: async ({ lineId, payload }: { lineId: number; payload: ReturnRequestCreate }) => {
      const { data } = await apiClient.post<ProductionRequest>(`/requests/${lineId}/return`, payload);
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Return request submitted.', severity: 'success' });
      setReturnDialog(null);
      setReturnQty('');
      setReturnCause(RETURN_CAUSES[0]);
      setReturnVdaHuObject('');
      setReturnNote('');
      queryClient.invalidateQueries({ queryKey: ['my-requests'] });
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to submit return request.'), severity: 'error' });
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

  function handleStatusFilterChange(event: SelectChangeEvent<RequestLineStatus[]>) {
    const value = event.target.value;
    setStatusFilter(typeof value === 'string' ? (value.split(',') as RequestLineStatus[]) : value);
  }

  function handleLineFilterChange(event: SelectChangeEvent<number[]>) {
    const value = event.target.value;
    const parsed = typeof value === 'string'
      ? value.split(',').map((v) => Number(v)).filter((v) => Number.isFinite(v))
      : value;
    setLineFilter(parsed as number[]);
  }

  const pendingLineId = cancelMutation.isPending ? cancelMutation.variables : null;

  const parsedReturnQty = Number(returnQty);
  const returnQtyInvalid =
    returnDialog !== null &&
    (!Number.isFinite(parsedReturnQty) || parsedReturnQty <= 0 || parsedReturnQty > returnDialog.maxQty);
  const returnVdaHuInvalid = returnVdaHuObject.trim() === '';

  function openReturnDialog(lineId: number, maxQty: number, uom: string | null) {
    setReturnDialog({ lineId, maxQty, uom });
    setReturnQty(String(maxQty));
    setReturnCause(RETURN_CAUSES[0]);
    setReturnVdaHuObject('');
    setReturnNote('');
  }

  function submitReturn() {
    if (returnDialog === null || returnQtyInvalid || returnVdaHuInvalid || returnMutation.isPending) return;
    returnMutation.mutate({
      lineId: returnDialog.lineId,
      payload: {
        qty_to_return: parsedReturnQty,
        cause: returnCause,
        vda_hu_object: returnVdaHuObject.trim(),
        note: returnNote.trim() === '' ? null : returnNote.trim(),
      },
    });
  }

  function clearFilters() {
    setSearch('');
    setLineFilter([]);
    setStatusFilter([]);
    setReturnFilter('ALL');
    setFromDate('');
    setToDate(todayLocalISO());
    setPage(0);
  }

  return (
    <Stack spacing={3}>
      <Box
        sx={{
          display: 'flex',
          flexDirection: 'column',
          gap: 2,
        }}
      >
        <Box>
          <Typography component="h1" variant="h4" sx={{ fontWeight: 700 }}>
            My Requests
          </Typography>
          <Typography color="text.secondary" sx={{ fontSize: 13, mt: 0.25 }}>
            Requester dashboard • {new Date().toLocaleDateString()}
          </Typography>
          <Typography color="text.secondary" sx={{ fontSize: 12, mt: 0.5 }}>
            Track request status and return progress.
          </Typography>
          {unseenKeys.size > 0 && (
            <Chip sx={{ mt: 1 }} color="warning" size="small" label={`${unseenKeys.size} new update${unseenKeys.size > 1 ? 's' : ''}`} />
          )}
        </Box>

        <Paper sx={{ p: 2 }}>
          <Stack
            direction={{ xs: 'column', md: 'row' }}
            spacing={1.5}
            sx={{
              alignItems: { xs: 'stretch', md: 'center' },
              flexWrap: 'wrap',
            }}
          >
            <TextField
              size="small"
              label="Search"
              placeholder={isPreparer ? 'Material, status' : 'Material, line, status'}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              sx={{ width: { xs: '100%', md: 240 } }}
            />
            {!isPreparer && (
              <FormControl size="small" sx={{ width: { xs: '100%', md: 200 } }}>
                <InputLabel id="line-filter-label" shrink>
                  Line
                </InputLabel>
                <Select<number[]>
                  labelId="line-filter-label"
                  multiple
                  input={<OutlinedInput notched label="Line" />}
                  value={lineFilter}
                  onChange={handleLineFilterChange}
                  renderValue={(selected) => {
                    if (selected.length === 0) return 'All lines';
                    return selected
                      .map((id) => lineOptions.find((l) => l.id === id)?.name ?? String(id))
                      .join(', ');
                  }}
                >
                  {lineOptions.map((line) => (
                    <MenuItem key={line.id} value={line.id}>
                      {line.name}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
            )}
            <FormControl size="small" sx={{ width: { xs: '100%', md: 180 } }}>
              <InputLabel id="status-filter-label" shrink>
                Status
              </InputLabel>
              <Select<RequestLineStatus[]>
                labelId="status-filter-label"
                multiple
                input={<OutlinedInput notched label="Status" />}
                value={statusFilter}
                onChange={handleStatusFilterChange}
                renderValue={(selected) => {
                  if (selected.length === 0) return 'All status';
                  return selected
                    .map((st) => STATUS_FILTERS.find((f) => f.value === st)?.label ?? st)
                    .join(', ');
                }}
              >
                {STATUS_FILTERS.map((option) => (
                  <MenuItem key={option.value} value={option.value}>
                    {option.label}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            <FormControl size="small" sx={{ width: { xs: '100%', md: 200 } }}>
              <InputLabel id="return-filter-label">Return</InputLabel>
              <Select<ReturnFilter>
                labelId="return-filter-label"
                label="Return"
                value={returnFilter}
                onChange={(e) => setReturnFilter(e.target.value as ReturnFilter)}
              >
                {RETURN_FILTERS.map((option) => (
                  <MenuItem key={option.value} value={option.value}>
                    {option.label}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            <TextField
              size="small"
              label="From"
              type="date"
              value={fromDate}
              onChange={(e) => setFromDate(e.target.value)}
              InputLabelProps={{ shrink: true }}
              sx={{ width: { xs: '100%', md: 160 } }}
            />
            <TextField
              size="small"
              label="To"
              type="date"
              value={toDate}
              onChange={(e) => setToDate(e.target.value)}
              InputLabelProps={{ shrink: true }}
              sx={{ width: { xs: '100%', md: 160 } }}
            />
            {hasActiveFilters && (
              <Button
                variant="outlined"
                color="primary"
                onClick={clearFilters}
                sx={{ width: { xs: '100%', md: 'auto' } }}
              >
                Clear filters
              </Button>
            )}
          </Stack>
        </Paper>

        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.25} sx={{ mt: 1 }}>
          <Chip color="primary" variant="outlined" label={`Results: ${rows.length}`} />
          {isPreparer && (
            <>
              <Chip color="success" label={`Received qty: ${receivedSummary.qty}`} size="small" variant="outlined" />
              <Chip color="info" label={`Received items: ${receivedSummary.count}`} size="small" variant="outlined" />
            </>
          )}
        </Stack>
      </Box>

      {requestsQuery.isError && (
        <Alert severity="error">
          {apiErrorMessage(requestsQuery.error, 'Failed to load your requests.')}
        </Alert>
      )}

      {!isPreparer && missingLineIds.length > 0 && (
        <Alert severity="warning">
          Some requests belong to lines that are currently inactive or not assigned to your user:
          {' '}
          <Tooltip title="These rows are historical and still valid; only the line catalog visibility changed.">
            <span>{missingLineIds.map((id) => `Line ${id}`).join(', ')}</span>
          </Tooltip>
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
              {lineFilter.length === 0 && statusFilter.length === 0 && !fromDate && !toDate && !search
                ? 'You have no requests yet.'
                : 'No request lines match this filter.'}
            </Typography>
          </Box>
        ) : isMobile ? (
          <Stack spacing={1.5} sx={{ p: 1.5 }}>
            {pagedRows.map(({ line, requestedAt, whDoneAt, receivedAt, productionLineName, isPlanned, unplannedStatus, rejectedReason, returnStrip, hasAnyReturn, updateKeys }) => {
              const chip = STATUS_CHIP[line.status];
              const isRowPending = pendingLineId === line.id;
              const canReturn = line.qty_fed > 0 && !hasAnyReturn;
              const canConfirmReceipt = line.status === 'DONE' && line.received_at == null;
              const isRowNew = updateKeys.some((k) => unseenKeys.has(k));
              const leadEnd = whDoneAt;
              const leadMins = leadEnd ? durationMinutes(requestedAt, leadEnd) : null;

              let planBText = '';
              if (!isPlanned) {
                if (unplannedStatus === 'PENDING') planBText = '· Waiting for approval';
                else if (unplannedStatus === 'APPROVED') planBText = '· Approved';
                else if (unplannedStatus === 'REJECTED') {
                  planBText = rejectedReason ? `· Rejected - ${rejectedReason}` : '· Rejected';
                }
              }

              return (
                <Paper
                  key={line.id}
                  onClick={() => markRowSeen(updateKeys)}
                  sx={
                    isRowNew
                      ? {
                          p: 1.5,
                          bgcolor: '#FFF8E1',
                          '&:hover': { bgcolor: '#FFECB3' },
                        }
                      : { p: 1.5 }
                  }
                >
                  <Stack spacing={0.75}>
                    <Typography variant="body1" sx={{ fontWeight: 600 }}>
                      {line.material_code}
                    </Typography>
                    {isPreparer && (
                      <Typography variant="body2">Line: {productionLineName}</Typography>
                    )}
                    {!isPreparer && <Typography variant="body2">Line: {productionLineName}</Typography>}
                    <Stack direction="row" spacing={1.5}>
                      <Typography variant="body2">Qty {formatQty(line.quantity, line.uom)}</Typography>
                      <Typography variant="body2">Fed {formatQty(line.qty_fed, line.uom)}</Typography>
                    </Stack>
                    <Stack direction="row" spacing={1} alignItems="center">
                      <Chip size="small" label={chip.label} color={chip.color} sx={{ width: 'fit-content' }} />
                      {isRowNew && <Chip size="small" color="warning" variant="outlined" label="New" />}
                    </Stack>
                    {!isPlanned && (
                      <Typography variant="body2" color="text.secondary">
                        Plan B {planBText}
                      </Typography>
                    )}
                    <Typography variant="body2" color="text.secondary">
                      {formatTimestamp(requestedAt)}
                    </Typography>
                    {isPreparer && (
                      <Typography variant="body2" color="text.secondary">
                        WH done: {whDoneAt ? formatTimestamp(whDoneAt) : '-'}
                      </Typography>
                    )}
                    {isPreparer && (
                      <Typography variant="body2" color="text.secondary">
                        Received: {receivedAt ? formatTimestamp(receivedAt) : '-'}
                      </Typography>
                    )}
                    <Typography variant="body2" color="text.secondary">
                      {formatDuration(leadMins)}
                    </Typography>
                    {isPreparer && returnStrip && (
                      <Stack spacing={0.4} alignItems="flex-start">
                        <Chip
                          size="small"
                          color={returnStatusChipMeta(returnStrip.status).color}
                          label={returnStatusChipMeta(returnStrip.status).label}
                        />
                        <Typography variant="caption" color="text.secondary">
                          {`Qty: ${returnDisplayQty(returnStrip, line.uom)}`}
                        </Typography>
                        {returnStrip.status === 'CANCELLED' && returnStrip.rejectedReason && (
                          <Typography variant="caption" color="error.main">
                            {returnStrip.rejectedReason}
                          </Typography>
                        )}
                        <Typography variant="caption" color="text.secondary">
                          {`Cause: ${returnStrip.cause}`}
                        </Typography>
                        <Typography variant="caption" color="text.secondary">
                          See My Returns for full history
                        </Typography>
                      </Stack>
                    )}
                    {isPreparer && !returnStrip && (
                      <Typography variant="caption" color="text.secondary">
                        -
                      </Typography>
                    )}
                    <Stack direction="row" spacing={1} justifyContent="flex-end">
                      {line.status === 'SENT' && (
                        <Button
                          size="small"
                          color="error"
                          startIcon={<CancelIcon />}
                          disabled={isRowPending}
                          onClick={(e) => {
                            e.stopPropagation();
                            cancelMutation.mutate(line.id);
                          }}
                        >
                          Cancel
                        </Button>
                      )}
                      {canReturn && (
                        <Button
                          size="small"
                          color="warning"
                          variant="outlined"
                          disabled={returnMutation.isPending}
                          onClick={(e) => {
                            e.stopPropagation();
                            openReturnDialog(line.id, line.qty_fed, line.uom);
                          }}
                          sx={{ minWidth: 44, px: 1 }}
                        >
                          <ArrowBackIcon fontSize="small" />
                        </Button>
                      )}
                      {canConfirmReceipt && (
                        <Button
                          size="small"
                          color="success"
                          variant="contained"
                          disabled={receiveMutation.isPending}
                          onClick={(e) => {
                            e.stopPropagation();
                            receiveMutation.mutate(line.id);
                          }}
                          sx={{ minWidth: 44, px: 1 }}
                        >
                          <CheckCircleOutlineIcon fontSize="small" />
                        </Button>
                      )}
                    </Stack>
                  </Stack>
                </Paper>
              );
            })}
          </Stack>
        ) : (
          <TableContainer sx={{ width: '100%', maxHeight: '64vh', overflowX: 'auto', overflowY: 'auto' }}>
            <Table
              stickyHeader
              size="small"
              sx={{
                width: '100%',
                minWidth: 1020,
                '& .MuiTableCell-stickyHeader': {
                  bgcolor: '#EEF3F7',
                  borderBottom: '1px solid #D8E0E8',
                },
              }}
            >
              <TableHead>
                <TableRow>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Material</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX} align="right">Quantity</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX} align="right">Fed</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Status</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Requested At</TableCell>
                  {isPreparer && <TableCell sx={TABLE_HEAD_CELL_SX}>WH Done At</TableCell>}
                  {isPreparer && <TableCell sx={TABLE_HEAD_CELL_SX}>Received At</TableCell>}
                  {isPreparer && <TableCell sx={TABLE_HEAD_CELL_SX}>Return Qty</TableCell>}
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Time Taken</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX} align="right">Actions</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {pagedRows.map(({ line, requestedAt, whDoneAt, receivedAt, isPlanned, unplannedStatus, rejectedReason, returnStrip, hasAnyReturn, updateKeys }) => {
                  const chip = STATUS_CHIP[line.status];
                  const isRowPending = pendingLineId === line.id;
                  const canReturn = line.qty_fed > 0 && !hasAnyReturn;
                  const canConfirmReceipt = line.status === 'DONE' && line.received_at == null;
                  const isRowNew = updateKeys.some((k) => unseenKeys.has(k));
                  const leadEnd = whDoneAt;
                  const leadMins = leadEnd ? durationMinutes(requestedAt, leadEnd) : null;

                  let planBText = '';
                  if (!isPlanned) {
                    if (unplannedStatus === 'PENDING') planBText = '· Waiting for approval';
                    else if (unplannedStatus === 'APPROVED') planBText = '· Approved';
                    else if (unplannedStatus === 'REJECTED') {
                      planBText = rejectedReason
                        ? `· Rejected - ${rejectedReason}`
                        : '· Rejected';
                    }
                  }

                  return (
                    <TableRow
                      key={line.id}
                      hover
                      onClick={() => markRowSeen(updateKeys)}
                      sx={{
                        '&:nth-of-type(even)': {
                          bgcolor: '#FAFCFF',
                        },
                        '&:hover': {
                          bgcolor: isRowNew ? '#FFECB3' : '#F3F8FC',
                        },
                        ...(isRowNew
                          ? {
                              bgcolor: '#FFF8E1',
                            }
                          : {}),
                      }}
                    >
                      <TableCell sx={{ whiteSpace: 'normal', wordBreak: 'break-word' }}>
                        <Typography>{line.material_code}</Typography>
                        {!isPlanned && (
                          <Typography variant="caption" sx={{ color: '#6a1b9a' }}>
                            Plan B {planBText}
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell align="right">{formatQty(line.quantity, line.uom)}</TableCell>
                      <TableCell align="right">{formatQty(line.qty_fed, line.uom)}</TableCell>
                      <TableCell>
                        <Stack direction="row" spacing={0.75} alignItems="center" sx={{ flexWrap: 'wrap', rowGap: 0.5 }}>
                          <Chip size="small" label={chip.label} color={chip.color} />
                          {isRowNew && <Chip size="small" color="warning" variant="outlined" label="New" />}
                          {line.received_at && <Chip size="small" color="success" variant="outlined" label="Received" />}
                          {returnStrip && (
                            <Chip
                              size="small"
                              color={returnStatusChipMeta(returnStrip.status).color}
                              variant="outlined"
                              label={returnStatusChipMeta(returnStrip.status).shortLabel}
                            />
                          )}
                        </Stack>
                      </TableCell>
                      <TableCell sx={{ whiteSpace: 'normal', wordBreak: 'break-word' }}>{formatTimestampShort(requestedAt)}</TableCell>
                      {isPreparer && <TableCell sx={{ whiteSpace: 'normal', wordBreak: 'break-word' }}>{whDoneAt ? formatTimestampShort(whDoneAt) : '-'}</TableCell>}
                      {isPreparer && (
                        <TableCell sx={{ whiteSpace: 'normal', wordBreak: 'break-word' }}>
                          {receivedAt ? (
                            <Stack spacing={0}>
                              <Typography variant="caption" sx={{ fontSize: '0.74rem', lineHeight: 1.1 }}>
                                {formatTimestampParts(receivedAt).date}
                              </Typography>
                              <Typography variant="caption" sx={{ fontSize: '0.74rem', lineHeight: 1.1 }}>
                                {formatTimestampParts(receivedAt).time}
                              </Typography>
                            </Stack>
                          ) : (
                            '-'
                          )}
                        </TableCell>
                      )}
                      {isPreparer && (
                        <TableCell>
                          {returnStrip ? (
                            <Stack spacing={0.4} alignItems="flex-start">
                              <Typography variant="body2" color="text.secondary" sx={{ fontWeight: 600 }}>
                                {returnDisplayQty(returnStrip, line.uom)}
                              </Typography>
                              {returnStrip.status === 'CANCELLED' && returnStrip.rejectedReason && (
                                <Typography variant="caption" color="error.main">
                                  {returnStrip.rejectedReason}
                                </Typography>
                              )}
                            </Stack>
                          ) : (
                            '-'
                          )}
                        </TableCell>
                      )}
                      <TableCell sx={{ whiteSpace: 'normal', wordBreak: 'break-word' }}>
                        {formatDuration(leadMins)}
                      </TableCell>
                      <TableCell align="right">
                        <Stack direction="row" spacing={1} justifyContent="flex-end">
                          {line.status === 'SENT' && (
                            <Button
                              size="small"
                              color="error"
                              startIcon={<CancelIcon />}
                              disabled={isRowPending}
                              onClick={(e) => {
                                e.stopPropagation();
                                cancelMutation.mutate(line.id);
                              }}
                            >
                              Cancel
                            </Button>
                          )}
                          {canReturn && (
                            <Button
                              size="small"
                              color="warning"
                              variant="outlined"
                              startIcon={<UndoIcon />}
                              sx={{ minWidth: 0, px: 1, py: 0.5, whiteSpace: 'nowrap' }}
                              disabled={returnMutation.isPending}
                              onClick={(e) => {
                                e.stopPropagation();
                                openReturnDialog(line.id, line.qty_fed, line.uom);
                              }}
                            >
                              Return
                            </Button>
                          )}
                          {canConfirmReceipt && (
                            <Button
                              size="small"
                              color="success"
                              variant="contained"
                              startIcon={<CheckCircleOutlineIcon />}
                              sx={{ minWidth: 0, px: 1, py: 0.5, whiteSpace: 'nowrap' }}
                              disabled={receiveMutation.isPending}
                              onClick={(e) => {
                                e.stopPropagation();
                                receiveMutation.mutate(line.id);
                              }}
                            >
                              Confirm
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
        )}

        {rows.length > 0 && (
          <TablePagination
            component="div"
            count={rows.length}
            page={page}
            onPageChange={(_, newPage) => setPage(newPage)}
            rowsPerPage={rowsPerPage}
            onRowsPerPageChange={(event) => {
              const next = Number(event.target.value);
              setRowsPerPage(next);
              setPage(0);
            }}
            rowsPerPageOptions={[10, 25, 50]}
          />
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

      <Dialog
        open={returnDialog !== null}
        onClose={() => (returnMutation.isPending ? undefined : setReturnDialog(null))}
        fullWidth
        fullScreen={isMobile}
        maxWidth="sm"
        PaperProps={{
          sx: isMobile
            ? { borderRadius: 0 }
            : undefined,
        }}
      >
        <DialogTitle>Create Return Request</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            <Typography variant="body2" color="text.secondary">
              Enter the quantity to return. Maximum allowed is {formatQty(returnDialog?.maxQty ?? 0, returnDialog?.uom ?? null)}.
            </Typography>
              <TextField
              label="Quantity to return"
              type="number"
              value={returnQty}
              onChange={(e) => setReturnQty(e.target.value)}
              inputProps={{ min: 0, step: 'any', max: returnDialog?.maxQty ?? undefined }}
              error={returnQtyInvalid}
              helperText={
                returnQtyInvalid
                  ? `Enter a value greater than 0 and up to ${formatQty(returnDialog?.maxQty ?? 0, returnDialog?.uom ?? null)} (qty fed).`
                  : ' '
              }
              disabled={returnMutation.isPending}
            />
            <FormControl fullWidth>
              <InputLabel id="return-cause-label">Cause</InputLabel>
              <Select
                labelId="return-cause-label"
                label="Cause"
                value={returnCause}
                onChange={(e) => setReturnCause(e.target.value)}
                disabled={returnMutation.isPending}
              >
                {RETURN_CAUSES.map((cause) => (
                  <MenuItem key={cause} value={cause}>
                    {cause}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            <TextField
              label="VDA HU object"
              value={returnVdaHuObject}
              onChange={(e) => setReturnVdaHuObject(e.target.value)}
              required
              error={returnVdaHuInvalid}
              helperText={returnVdaHuInvalid ? 'VDA HU object is required.' : ' '}
              disabled={returnMutation.isPending}
            />
            <TextField
              label="Note (optional)"
              value={returnNote}
              onChange={(e) => setReturnNote(e.target.value)}
              multiline
              minRows={2}
              disabled={returnMutation.isPending}
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setReturnDialog(null)} disabled={returnMutation.isPending}>
            Cancel
          </Button>
          <Button
            variant="contained"
            color="warning"
            onClick={submitReturn}
            disabled={returnQtyInvalid || returnVdaHuInvalid || returnMutation.isPending}
          >
            Submit return
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  );
}

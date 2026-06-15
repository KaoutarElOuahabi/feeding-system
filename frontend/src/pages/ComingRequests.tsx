import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Chip,
  CircularProgress,
  FormControl,
  InputAdornment,
  InputLabel,
  MenuItem,
  OutlinedInput,
  Paper,
  Select,
  Stack,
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
import type { SelectChangeEvent } from '@mui/material';
import SearchIcon from '@mui/icons-material/Search';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { ProductionLine, RequestLineStatus, WarehouseQueueItem } from '../api/types';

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

function statusChipColor(status: RequestLineStatus): 'info' | 'warning' {
  return status === 'IN_PROGRESS' ? 'warning' : 'info';
}

interface ComingRequestsProps {
  // true = the planned TV board (default); false = the Unplanned view.
  planned?: boolean;
}

export function ComingRequests({ planned = true }: ComingRequestsProps) {
  const navigate = useNavigate();
  const theme = useTheme();
  // The planned board is the TV (always a table). The Unplanned view is used on the
  // floor / phones, so it switches to cards on small screens.
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'));
  const useCards = !planned && isMobile;

  const [search, setSearch] = useState('');
  const [lineId, setLineId] = useState<number | ''>('');
  const [status, setStatus] = useState<BoardStatus>('OPEN');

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
    // Most-urgent first by deadline (planned board); the Unplanned view has no timer
    // so it's ordered by time sent (earliest first) — same sort works for both.
    return filtered
      .map((item) => ({ item, deadline: deadlineMs(item.requested_at) }))
      .sort((a, b) => a.deadline - b.deadline);
  }, [allRows, search, lineId, status]);

  // Late count only applies to the timed planned board.
  const lateCount = planned ? rows.filter(({ deadline }) => deadline - now <= 0).length : 0;

  function handleLineChange(event: SelectChangeEvent<number>) {
    const value = event.target.value;
    setLineId(value === ('' as unknown as number) ? '' : (value as number));
  }

  function openScan(item: WarehouseQueueItem) {
    // Open the existing scan-to-feed view, pre-loaded on this request's line.
    navigate(
      `/warehouse?line_id=${item.production_line_id}&status=OPEN&focus=${item.request_line_id}`,
    );
  }

  const emptyText =
    allRows.length === 0
      ? planned
        ? 'No open requests — all caught up.'
        : 'No unplanned requests.'
      : 'No requests match the current filters.';

  return (
    <Stack spacing={2} sx={{ p: { xs: 1, md: 2 } }}>
      <Box sx={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 2 }}>
        <Typography variant="h3" fontWeight={800} sx={{ fontSize: { xs: '1.6rem', md: '3rem' } }}>
          {planned ? 'Coming Requests' : 'Unplanned Requests'}
        </Typography>
        <Stack direction="row" spacing={1.5} alignItems="center">
          <Chip
            label={`${rows.length} waiting`}
            color="info"
            sx={{ fontSize: { xs: '1rem', md: '1.4rem' }, fontWeight: 700, height: { xs: 32, md: 44 }, px: 1 }}
          />
          {planned && (
            <Chip
              label={`${lateCount} late`}
              color={lateCount > 0 ? 'error' : 'default'}
              sx={{ fontSize: { xs: '1rem', md: '1.4rem' }, fontWeight: 700, height: { xs: 32, md: 44 }, px: 1 }}
            />
          )}
        </Stack>
      </Box>

      {/* Live filters — no Submit; everything updates as you type/select. */}
      <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }}>
        <TextField
          placeholder="Search material code or description…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          autoComplete="off"
          sx={{ flexGrow: 1, '& input': { fontSize: { xs: '1rem', md: '1.3rem' }, py: 1.5 } }}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon fontSize="large" />
              </InputAdornment>
            ),
          }}
        />
        <FormControl sx={{ minWidth: { xs: '100%', md: 220 } }}>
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
            sx={{ fontSize: { xs: '1rem', md: '1.2rem' } }}
          >
            <MenuItem value={'' as unknown as number}>All lines</MenuItem>
            {linesQuery.data?.map((line) => (
              <MenuItem key={line.id} value={line.id}>
                {line.name}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
        <FormControl sx={{ minWidth: { xs: '100%', md: 200 } }}>
          <InputLabel id="board-status-label">Status</InputLabel>
          <Select<BoardStatus>
            labelId="board-status-label"
            label="Status"
            value={status}
            onChange={(e) => setStatus(e.target.value as BoardStatus)}
            sx={{ fontSize: { xs: '1rem', md: '1.2rem' } }}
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

      {boardQuery.isLoading ? (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 8 }}>
          <CircularProgress />
        </Box>
      ) : rows.length === 0 ? (
        <Paper>
          <Box sx={{ py: 8, textAlign: 'center' }}>
            <Typography variant="h5" color="text.secondary">
              {emptyText}
            </Typography>
          </Box>
        </Paper>
      ) : useCards ? (
        // Mobile card layout for the Unplanned view (floor / phones).
        <Stack spacing={1.5}>
          {rows.map(({ item }) => (
            <Paper key={item.request_line_id} sx={{ p: 2 }} onClick={() => openScan(item)}>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 1 }}>
                <Box sx={{ minWidth: 0 }}>
                  <Typography variant="subtitle1" fontWeight={700} noWrap>
                    {item.material_code}
                  </Typography>
                  {item.material_desc && (
                    <Typography variant="body2" color="text.secondary" noWrap>
                      {item.material_desc}
                    </Typography>
                  )}
                </Box>
                <Chip
                  label={STATUS_LABEL[item.status]}
                  color={statusChipColor(item.status)}
                  sx={{ fontWeight: 700 }}
                />
              </Box>
              <Stack direction="row" spacing={2} sx={{ mt: 1, flexWrap: 'wrap' }}>
                <Typography variant="body2">
                  <strong>{item.production_line}</strong> · {item.part_number ?? '—'}
                </Typography>
                <Typography variant="body2">Qty {item.qty_requested}</Typography>
              </Stack>
              <Stack direction="row" spacing={2} sx={{ mt: 0.5, flexWrap: 'wrap' }}>
                <Typography variant="caption" color="text.secondary">
                  {item.requested_by_name} (ID {item.requested_by_personnel_id})
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  Sent {formatClock(item.requested_at)}
                </Typography>
              </Stack>
            </Paper>
          ))}
        </Stack>
      ) : (
        <Paper>
          <TableContainer>
            <Table>
              <TableHead>
                <TableRow sx={{ '& th': { fontSize: { xs: '0.95rem', md: '1.1rem' }, fontWeight: 700 } }}>
                  {planned && <TableCell sx={{ width: 200 }}>Timer</TableCell>}
                  <TableCell>Material</TableCell>
                  <TableCell>Line / PN</TableCell>
                  <TableCell align="right">Qty</TableCell>
                  <TableCell>Requested By</TableCell>
                  <TableCell>{planned ? 'At' : 'Sent'}</TableCell>
                  <TableCell>Status</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map(({ item, deadline }) => {
                  const remaining = deadline - now;
                  const color = timerColor(remaining);
                  return (
                    <TableRow
                      key={item.request_line_id}
                      hover
                      onClick={() => openScan(item)}
                      sx={{
                        cursor: 'pointer',
                        '& td': { fontSize: { xs: '1rem', md: '1.25rem' }, py: { xs: 1, md: 1.75 } },
                        ...(planned && color === 'error' && { bgcolor: 'error.light' }),
                      }}
                    >
                      {planned && (
                        <TableCell>
                          <Chip
                            label={formatRemaining(remaining)}
                            color={color}
                            sx={{ fontSize: '1.3rem', fontWeight: 800, height: 48, px: 1.5 }}
                          />
                        </TableCell>
                      )}
                      <TableCell>
                        <Typography sx={{ fontSize: { xs: '1.1rem', md: '1.3rem' }, fontWeight: 700 }}>
                          {item.material_code}
                        </Typography>
                        {item.material_desc && (
                          <Typography sx={{ fontSize: '1rem' }} color="text.secondary">
                            {item.material_desc}
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell>
                        <Typography sx={{ fontSize: { xs: '1rem', md: '1.2rem' } }}>
                          {item.production_line}
                        </Typography>
                        <Typography sx={{ fontSize: '1rem' }} color="text.secondary">
                          {item.part_number ?? '—'}
                        </Typography>
                      </TableCell>
                      <TableCell align="right">
                        <Typography sx={{ fontSize: { xs: '1.1rem', md: '1.35rem' }, fontWeight: 700 }}>
                          {item.qty_requested}
                        </Typography>
                        {!planned && (
                          <Box sx={{ mt: 0.5 }}>
                            <Chip size="small" color="warning" variant="outlined" label="Unplanned" />
                          </Box>
                        )}
                      </TableCell>
                      <TableCell>
                        <Typography sx={{ fontSize: { xs: '1rem', md: '1.15rem' } }}>
                          {item.requested_by_name}
                        </Typography>
                        <Typography sx={{ fontSize: '0.95rem' }} color="text.secondary">
                          ID {item.requested_by_personnel_id}
                        </Typography>
                      </TableCell>
                      <TableCell>
                        <Typography sx={{ fontSize: { xs: '1rem', md: '1.15rem' } }}>
                          {formatClock(item.requested_at)}
                        </Typography>
                      </TableCell>
                      <TableCell>
                        <Chip
                          label={STATUS_LABEL[item.status]}
                          color={statusChipColor(item.status)}
                          sx={{ fontSize: { xs: '0.95rem', md: '1.1rem' }, fontWeight: 700, height: 40 }}
                        />
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </TableContainer>
        </Paper>
      )}
    </Stack>
  );
}

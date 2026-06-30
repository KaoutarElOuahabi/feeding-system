import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  FormControl,
  IconButton,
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
  Tooltip,
  Typography,
} from '@mui/material';
import type { ChipProps, SelectChangeEvent } from '@mui/material';
import SearchIcon from '@mui/icons-material/Search';
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft';
import ChevronRightIcon from '@mui/icons-material/ChevronRight';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { HistoryItem, ProductionLine, RequestLineStatus } from '../api/types';

type ResultFilter = 'ALL' | 'ON_TIME' | 'LATE';

const RESULT_FILTERS: { value: ResultFilter; label: string }[] = [
  { value: 'ALL', label: 'All' },
  { value: 'ON_TIME', label: 'On time' },
  { value: 'LATE', label: 'Late' },
];

const STATUS_LABEL: Record<RequestLineStatus, string> = {
  SENT: 'Sent',
  IN_PROGRESS: 'Preparing',
  DONE: 'Done',
  CANCELLED: 'Cancelled',
};

const STATUS_COLOR: Record<RequestLineStatus, ChipProps['color']> = {
  SENT: 'info',
  IN_PROGRESS: 'warning',
  DONE: 'success',
  CANCELLED: 'default',
};

/** Local date as YYYY-MM-DD for the date input's default and value. */
function todayLocalISO(): string {
  const d = new Date();
  const local = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

function formatTimestamp(iso: string | null): string {
  if (!iso) return '—';
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

function formatDuration(seconds: number | null): string {
  if (seconds === null) return '—';
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = s % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m`;
  if (m > 0) return `${m}m ${String(ss).padStart(2, '0')}s`;
  return `${ss}s`;
}

function formatQty(qty: number, uom: string | null): string {
  return `${qty} ${uom ?? 'pc'}`;
}

function shiftLocalISODate(iso: string, days: number): string {
  const [y, m, d] = iso.split('-').map(Number);
  const date = new Date(y, m - 1, d);
  date.setDate(date.getDate() + days);
  const yy = date.getFullYear();
  const mm = String(date.getMonth() + 1).padStart(2, '0');
  const dd = String(date.getDate()).padStart(2, '0');
  return `${yy}-${mm}-${dd}`;
}

export function History() {
  const [day, setDay] = useState(() => todayLocalISO());
  const [lineId, setLineId] = useState<number | ''>('');
  const [result, setResult] = useState<ResultFilter>('ALL');
  const [search, setSearch] = useState('');

  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  const historyQuery = useQuery({
    queryKey: ['history', day, lineId, result],
    queryFn: async () => {
      const params: Record<string, string | number> = { day };
      if (lineId !== '') params.line_id = lineId;
      if (result !== 'ALL') params.result = result;
      const { data } = await apiClient.get<HistoryItem[]>('/warehouse/history', { params });
      return data;
    },
  });

  const allRows = useMemo(() => historyQuery.data ?? [], [historyQuery.data]);

  // Backend already sorts most-recent-first and applies day/line/result; the search
  // box narrows live by material code or description.
  const rows = useMemo(() => {
    const term = search.trim().toLowerCase();
    if (term === '') return allRows;
    return allRows.filter((item) =>
      `${item.material_code} ${item.material_desc ?? ''}`.toLowerCase().includes(term),
    );
  }, [allRows, search]);

  function handleLineChange(event: SelectChangeEvent<number>) {
    const value = event.target.value;
    setLineId(value === ('' as unknown as number) ? '' : (value as number));
  }

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5" gutterBottom>
          Feeding History
        </Typography>
        <Typography color="text.secondary">
          The record of who requested what, who fed it, when, and whether it was on time
          (within 2h of the request). Read-only.
        </Typography>
      </Box>

      {/* Filters */}
      <Paper sx={{ p: 3 }}>
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }}>
          <Stack direction="row" spacing={0.5} alignItems="center">
            <Tooltip title="Previous day">
              <IconButton
                size="small"
                onClick={() => setDay((current) => shiftLocalISODate(current, -1))}
              >
                <ChevronLeftIcon fontSize="small" />
              </IconButton>
            </Tooltip>
            <TextField
              label="Date"
              type="date"
              value={day}
              onChange={(e) => setDay(e.target.value)}
              InputLabelProps={{ shrink: true }}
              sx={{ minWidth: 180 }}
            />
            <Tooltip title="Next day">
              <span>
                <IconButton
                  size="small"
                  onClick={() => setDay((current) => shiftLocalISODate(current, 1))}
                  disabled={day >= todayLocalISO()}
                >
                  <ChevronRightIcon fontSize="small" />
                </IconButton>
              </span>
            </Tooltip>
            <Button
              size="small"
              variant="outlined"
              onClick={() => setDay(todayLocalISO())}
              disabled={day === todayLocalISO()}
              sx={{ whiteSpace: 'nowrap' }}
            >
              Today
            </Button>
          </Stack>
          <FormControl sx={{ minWidth: 200 }}>
            <InputLabel id="hist-line-label" shrink>
              Line
            </InputLabel>
            <Select<number>
              labelId="hist-line-label"
              input={<OutlinedInput notched label="Line" />}
              value={lineId === '' ? ('' as unknown as number) : lineId}
              onChange={handleLineChange}
              displayEmpty
              renderValue={(value) =>
                value === ('' as unknown as number) || value === undefined
                  ? 'All lines'
                  : (linesQuery.data?.find((l) => l.id === value)?.name ?? String(value))
              }
            >
              <MenuItem value={'' as unknown as number}>All lines</MenuItem>
              {linesQuery.data?.map((line) => (
                <MenuItem key={line.id} value={line.id}>
                  {line.name}
                </MenuItem>
              ))}
            </Select>
          </FormControl>
          <FormControl sx={{ minWidth: 160 }}>
            <InputLabel id="hist-result-label">Result</InputLabel>
            <Select<ResultFilter>
              labelId="hist-result-label"
              label="Result"
              value={result}
              onChange={(e) => setResult(e.target.value as ResultFilter)}
            >
              {RESULT_FILTERS.map((option) => (
                <MenuItem key={option.value} value={option.value}>
                  {option.label}
                </MenuItem>
              ))}
            </Select>
          </FormControl>
          <TextField
            placeholder="Search material code or description…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            autoComplete="off"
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

      {historyQuery.isError && (
        <Alert severity="error">
          {apiErrorMessage(historyQuery.error, 'Failed to load the history.')}
        </Alert>
      )}

      <Paper>
        {historyQuery.isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
            <CircularProgress />
          </Box>
        ) : rows.length === 0 ? (
          <Box sx={{ py: 6, textAlign: 'center' }}>
            <Typography color="text.secondary">
              {allRows.length === 0
                ? 'No feeding history for this day and filters.'
                : 'No rows match your search.'}
            </Typography>
          </Box>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow
                  sx={{
                    bgcolor: '#E8F5E9',
                    '& th': {
                      fontWeight: 700,
                      color: '#2E4A3F',
                    },
                  }}
                >
                  <TableCell>Material</TableCell>
                  <TableCell>Line / PN</TableCell>
                  <TableCell align="right">Req</TableCell>
                  <TableCell align="right">Fed</TableCell>
                  <TableCell>Requested By</TableCell>
                  <TableCell>Fed By</TableCell>
                  <TableCell>Batches</TableCell>
                  <TableCell>Requested At</TableCell>
                  <TableCell>Fed At</TableCell>
                  <TableCell>Confirmed At</TableCell>
                  <TableCell>Time Taken</TableCell>
                  <TableCell>Result</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((item) => (
                  <TableRow key={item.request_line_id} hover>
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
                    <TableCell>
                      <Typography variant="body2">{item.production_line}</Typography>
                      <Typography variant="caption" color="text.secondary">
                        {item.part_number ?? '—'}
                      </Typography>
                      {!item.is_planned && (
                        <Box sx={{ mt: 0.5 }}>
                          <Chip size="small" color="warning" variant="outlined" label="Unplanned" />
                        </Box>
                      )}
                    </TableCell>
                    <TableCell align="right">{formatQty(item.qty_requested, item.uom)}</TableCell>
                    <TableCell align="right">{formatQty(item.qty_fed, item.uom)}</TableCell>
                    <TableCell>
                      <Typography variant="body2">{item.requested_by_name}</Typography>
                      <Typography variant="caption" color="text.secondary">
                        ID {item.requested_by_personnel_id}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      {item.fed_by.length > 0 ? (
                        item.fed_by.join(', ')
                      ) : (
                        <Typography variant="body2" color="text.secondary">
                          —
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell sx={{ maxWidth: 200 }}>
                      {item.batches.length > 0 ? (
                        <Typography variant="caption">{item.batches.join(', ')}</Typography>
                      ) : (
                        <Typography variant="body2" color="text.secondary">
                          —
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell>{formatTimestamp(item.requested_at)}</TableCell>
                    <TableCell>{formatTimestamp(item.fed_at)}</TableCell>
                    <TableCell>{formatTimestamp(item.received_at)}</TableCell>
                    <TableCell>{formatDuration(item.time_taken_seconds)}</TableCell>
                    <TableCell>
                      <Stack spacing={0.5} alignItems="flex-start">
                        {item.result === 'ON_TIME' && (
                          <Chip size="small" color="success" label="On time" />
                        )}
                        {item.result === 'LATE' && (
                          <Chip
                            size="small"
                            color="error"
                            label={`Late · ${formatDuration(item.time_taken_seconds)}`}
                          />
                        )}
                        {item.result === null && (
                          <Chip size="small" variant="outlined" label="Not fed" />
                        )}
                        <Chip
                          size="small"
                          variant="outlined"
                          color={STATUS_COLOR[item.status]}
                          label={STATUS_LABEL[item.status]}
                        />
                      </Stack>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </Paper>
    </Stack>
  );
}

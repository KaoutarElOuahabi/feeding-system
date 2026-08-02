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
  useMediaQuery,
  useTheme,
} from '@mui/material';
import type { ChipProps, SelectChangeEvent } from '@mui/material';
import SearchIcon from '@mui/icons-material/Search';
import DownloadIcon from '@mui/icons-material/Download';
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft';
import ChevronRightIcon from '@mui/icons-material/ChevronRight';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { HistoryItem, ProductionLine, RequestLineStatus } from '../api/types';

type ResultFilter = 'ALL' | 'ON_TIME' | 'LATE' | 'NO_STOCK';
type TimeThresholdFilter = 'ALL' | 'LT_30M' | 'LT_1H' | 'B_1_2H' | 'B_2_3H' | 'GT_4H';

const RESULT_FILTERS: { value: ResultFilter; label: string }[] = [
  { value: 'ALL', label: 'All' },
  { value: 'ON_TIME', label: 'On time' },
  { value: 'LATE', label: 'Late' },
  { value: 'NO_STOCK', label: 'No stock' },
];

// Each preset is a [min, max] hours range (either bound may be null = unbounded).
const TIME_FILTERS: { value: TimeThresholdFilter; label: string; minHours: number | null; maxHours: number | null }[] = [
  { value: 'ALL', label: 'All time-taken', minHours: null, maxHours: null },
  { value: 'LT_30M', label: '< 30 min', minHours: null, maxHours: 0.5 },
  { value: 'LT_1H', label: '< 1h', minHours: null, maxHours: 1 },
  { value: 'B_1_2H', label: '1h – 2h', minHours: 1, maxHours: 2 },
  { value: 'B_2_3H', label: '2h – 3h', minHours: 2, maxHours: 3 },
  { value: 'GT_4H', label: '> 4h', minHours: 4, maxHours: null },
];

const STATUS_LABEL: Record<RequestLineStatus, string> = {
  SENT: 'Sent',
  IN_PROGRESS: 'Preparing',
  DONE: 'Done',
  NO_STOCK: 'No stock',
  CANCELLED: 'Cancelled',
};

const STATUS_COLOR: Record<RequestLineStatus, ChipProps['color']> = {
  SENT: 'info',
  IN_PROGRESS: 'warning',
  DONE: 'success',
  NO_STOCK: 'error',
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

function compactList(values: string[], maxItems = 3): string {
  if (values.length <= maxItems) return values.join(', ');
  const shown = values.slice(0, maxItems).join(', ');
  return `${shown} +${values.length - maxItems} more`;
}

function shiftLocalISODate(iso: string, days: number): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso;
  const [y, m, d] = iso.split('-').map(Number);
  const date = new Date(y, m - 1, d);
  if (Number.isNaN(date.getTime())) return iso;
  date.setDate(date.getDate() + days);
  const yy = date.getFullYear();
  const mm = String(date.getMonth() + 1).padStart(2, '0');
  const dd = String(date.getDate()).padStart(2, '0');
  return `${yy}-${mm}-${dd}`;
}

export function History() {
  const theme = useTheme();
  const isPhone = useMediaQuery(theme.breakpoints.down('md'));
  const [dateFrom, setDateFrom] = useState(() => todayLocalISO());
  const [dateTo, setDateTo] = useState(() => todayLocalISO());
  const [lineId, setLineId] = useState<number | ''>('');
  const [result, setResult] = useState<ResultFilter>('ALL');
  const [timeFilter, setTimeFilter] = useState<TimeThresholdFilter>('ALL');
  const [search, setSearch] = useState('');
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const compact = isPhone;

  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  // Preset entries map to a fixed [min, max] hours range.
  function effectiveHoursRange(): { min: number | null; max: number | null } {
    const preset = TIME_FILTERS.find((f) => f.value === timeFilter);
    return { min: preset?.minHours ?? null, max: preset?.maxHours ?? null };
  }

  const historyQuery = useQuery({
    queryKey: ['history', dateFrom, dateTo, lineId, result, timeFilter],
    queryFn: async () => {
      const params: Record<string, string | number> = {};
      if (dateFrom !== '') params.day_from = dateFrom;
      if (dateTo !== '') params.day_to = dateTo;
      if (lineId !== '') params.line_id = lineId;
      if (result !== 'ALL') params.result = result;
      const { min, max } = effectiveHoursRange();
      if (min !== null) params.min_time_taken_hours = min;
      if (max !== null) params.max_time_taken_hours = max;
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
      `${item.material_code} ${item.material_desc ?? ''} ${item.production_line} ${item.part_number ?? ''}`
        .toLowerCase()
        .includes(term),
    );
  }, [allRows, search]);

  const totalRows = rows.length;

  function currentFilterParams(): Record<string, string | number> {
    const params: Record<string, string | number> = {};
    if (dateFrom !== '') params.day_from = dateFrom;
    if (dateTo !== '') params.day_to = dateTo;
    if (lineId !== '') params.line_id = lineId;
    if (result !== 'ALL') params.result = result;
    const { min, max } = effectiveHoursRange();
    if (min !== null) params.min_time_taken_hours = min;
    if (max !== null) params.max_time_taken_hours = max;
    return params;
  }

  async function handleExport() {
    setExportError(null);
    setExporting(true);
    try {
      const response = await apiClient.get('/warehouse/history/export', {
        params: currentFilterParams(),
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', 'feeding_history.xlsx');
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(apiErrorMessage(err, 'Could not export the history.'));
    } finally {
      setExporting(false);
    }
  }

  function clearDateFilter() {
    setDateFrom('');
    setDateTo('');
  }

  function clearAllFilters() {
    setDateFrom('');
    setDateTo('');
    setLineId('');
    setResult('ALL');
    setTimeFilter('ALL');
    setSearch('');
  }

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
      <Paper sx={{ p: 2 }}>
        <Stack spacing={1.25}>
          <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
            <Tooltip title="Shift range one day back">
              <IconButton
                size="small"
                onClick={() => {
                  if (!dateFrom || !dateTo) return;
                  setDateFrom((current) => shiftLocalISODate(current, -1));
                  setDateTo((current) => shiftLocalISODate(current, -1));
                }}
                disabled={!dateFrom || !dateTo}
              >
                <ChevronLeftIcon fontSize="small" />
              </IconButton>
            </Tooltip>
            <TextField
              label="Date from"
              type="date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              InputLabelProps={{ shrink: true }}
              size="small"
              sx={{ width: { xs: '100%', sm: 170 } }}
            />
            <TextField
              label="Date to"
              type="date"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              InputLabelProps={{ shrink: true }}
              size="small"
              sx={{ width: { xs: '100%', sm: 170 } }}
            />
            <Tooltip title="Next day">
              <span>
                <IconButton
                  size="small"
                  onClick={() => {
                    if (!dateFrom || !dateTo) return;
                    setDateFrom((current) => shiftLocalISODate(current, 1));
                    setDateTo((current) => shiftLocalISODate(current, 1));
                  }}
                  disabled={!dateFrom || !dateTo || dateTo >= todayLocalISO()}
                >
                  <ChevronRightIcon fontSize="small" />
                </IconButton>
              </span>
            </Tooltip>
            <Button
              size="small"
              variant="outlined"
              onClick={() => {
                setDateFrom(todayLocalISO());
                setDateTo(todayLocalISO());
              }}
              disabled={dateFrom === todayLocalISO() && dateTo === todayLocalISO()}
              sx={{ whiteSpace: 'nowrap' }}
            >
              Today
            </Button>
            <Button
              size="small"
              variant="outlined"
              onClick={clearDateFilter}
              disabled={dateFrom === '' && dateTo === ''}
              sx={{ whiteSpace: 'nowrap' }}
            >
              Clear date
            </Button>
          </Stack>

          <Stack direction="row" spacing={1.5} alignItems="center" useFlexGap flexWrap="wrap">
            <FormControl size="small" sx={{ minWidth: 160 }}>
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
            <FormControl size="small" sx={{ minWidth: 140 }}>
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
            <FormControl size="small" sx={{ minWidth: 170 }}>
            <InputLabel id="hist-time-label">Time taken</InputLabel>
            <Select<TimeThresholdFilter>
              labelId="hist-time-label"
              label="Time taken"
              value={timeFilter}
              onChange={(e) => setTimeFilter(e.target.value as TimeThresholdFilter)}
            >
              {TIME_FILTERS.map((option) => (
                <MenuItem key={option.value} value={option.value}>
                  {option.label}
                </MenuItem>
              ))}
            </Select>
            </FormControl>
            <TextField
              size="small"
              placeholder="Search material, description, line or part number…"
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
            <Chip variant="outlined" label={`Rows: ${totalRows}`} />
            <Button size="small" variant="outlined" onClick={clearAllFilters}>
              Clear all
            </Button>
            <Button
              size="small"
              variant="contained"
              startIcon={exporting ? <CircularProgress size={16} color="inherit" /> : <DownloadIcon />}
              onClick={handleExport}
              disabled={exporting || totalRows === 0}
              sx={{ whiteSpace: 'nowrap' }}
            >
              Export to Excel
            </Button>
          </Stack>
        </Stack>
      </Paper>

      {exportError && <Alert severity="error">{exportError}</Alert>}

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
                ? 'No feeding history for selected filters.'
                : 'No rows match your search.'}
            </Typography>
          </Box>
        ) : (
          <TableContainer sx={{ maxHeight: '62vh', overflowY: 'auto' }}>
            <Table
              stickyHeader
              size="small"
              sx={{
                '& th, & td': {
                  py: compact ? 0.6 : 0.9,
                  px: compact ? 0.9 : 1.25,
                  verticalAlign: 'top',
                },
              }}
            >
              <TableHead>
                <TableRow
                  sx={{
                    bgcolor: '#DCE6EE',
                    '& th': {
                      fontWeight: 800,
                      color: '#1F3A4D',
                      fontSize: '0.78rem',
                      letterSpacing: '0.03em',
                      borderBottom: '1px solid #C7D3DE',
                      backgroundColor: '#DCE6EE',
                    },
                  }}
                >
                  <TableCell>Material</TableCell>
                  {!compact && <TableCell>Line / PN</TableCell>}
                  <TableCell align="right">Req</TableCell>
                  <TableCell align="right">Fed</TableCell>
                  {!compact && <TableCell>Requested By</TableCell>}
                  {!compact && <TableCell>Fed By</TableCell>}
                  <TableCell>HUs / Batches</TableCell>
                  <TableCell>Requested At</TableCell>
                  <TableCell>Fed At</TableCell>
                  {!compact && <TableCell>Confirmed At</TableCell>}
                  <TableCell>Time Taken</TableCell>
                  <TableCell>Result</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((item) => (
                  <TableRow
                    key={item.request_line_id}
                    hover
                    sx={
                      item.status === 'NO_STOCK'
                        ? {
                            bgcolor: '#FFF3E0',
                            '&:hover': { bgcolor: '#FFE0B2' },
                          }
                        : undefined
                    }
                  >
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
                    {!compact && (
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
                    )}
                    <TableCell align="right">{formatQty(item.qty_requested, item.uom)}</TableCell>
                    <TableCell align="right">{formatQty(item.qty_fed, item.uom)}</TableCell>
                    {!compact && (
                      <TableCell>
                        <Typography variant="body2">{item.requested_by_name}</Typography>
                        <Typography variant="caption" color="text.secondary">
                          ID {item.requested_by_personnel_id}
                        </Typography>
                      </TableCell>
                    )}
                    {!compact && (
                      <TableCell>
                        {item.fed_by.length > 0 ? (
                          item.fed_by.join(', ')
                        ) : (
                          <Typography variant="body2" color="text.secondary">
                            —
                          </Typography>
                        )}
                      </TableCell>
                    )}
                    <TableCell sx={{ maxWidth: 220 }}>
                      {item.hus.length > 0 || item.batches.length > 0 ? (
                        <Stack spacing={0.25}>
                          {item.hus.length > 0 && (
                            <Tooltip title={item.hus.join(', ')}>
                              <Typography variant="caption">HU: {compactList(item.hus)}</Typography>
                            </Tooltip>
                          )}
                          {item.batches.length > 0 && (
                            <Tooltip title={item.batches.join(', ')}>
                              <Typography variant="caption" color="text.secondary">
                                Batch: {compactList(item.batches)}
                              </Typography>
                            </Tooltip>
                          )}
                        </Stack>
                      ) : (
                        <Typography variant="body2" color="text.secondary">
                          —
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell>{formatTimestamp(item.requested_at)}</TableCell>
                    <TableCell>{formatTimestamp(item.fed_at)}</TableCell>
                    {!compact && <TableCell>{formatTimestamp(item.received_at)}</TableCell>}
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
                          <Chip
                            size="small"
                            variant="outlined"
                            label={item.status === 'NO_STOCK' ? 'No stock' : 'Not fed'}
                          />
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

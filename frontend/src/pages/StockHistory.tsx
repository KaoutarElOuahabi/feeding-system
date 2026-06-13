import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Chip,
  CircularProgress,
  InputAdornment,
  Paper,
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
import SearchIcon from '@mui/icons-material/Search';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { StockHistory as StockHistoryData } from '../api/types';

/** Local date as YYYY-MM-DD for the date input. */
function todayLocalISO(): string {
  const d = new Date();
  const local = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

/** Pretty week label, e.g. "Jun 8 – Jun 13" from the Monday the backend returns. */
function weekLabel(mondayISO: string): string {
  const monday = new Date(`${mondayISO}T00:00:00`);
  if (Number.isNaN(monday.getTime())) return mondayISO;
  const saturday = new Date(monday.getTime() + 5 * 86400000);
  const fmt = (d: Date) => d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  return `${fmt(monday)} – ${fmt(saturday)}`;
}

export function StockHistory() {
  const [day, setDay] = useState(() => todayLocalISO());
  const [search, setSearch] = useState('');

  const historyQuery = useQuery({
    queryKey: ['stock-history', day],
    queryFn: async () => {
      const { data } = await apiClient.get<StockHistoryData>('/stock/history', {
        params: { week: day },
      });
      return data;
    },
  });

  const allRows = useMemo(() => historyQuery.data?.rows ?? [], [historyQuery.data]);

  const rows = useMemo(() => {
    const term = search.trim().toLowerCase();
    if (term === '') return allRows;
    return allRows.filter((r) =>
      `${r.material_code} ${r.description ?? ''}`.toLowerCase().includes(term),
    );
  }, [allRows, search]);

  const overCount = useMemo(() => allRows.filter((r) => r.flag === 'OVER').length, [allRows]);

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5" gutterBottom>
          Stock History
        </Typography>
        <Typography color="text.secondary">
          Per material, per week: starting stock − fed = remaining. Consumption within the weekly
          plan is saved; over the plan is flagged. Calculated from the data already captured —
          nothing extra to upload.
        </Typography>
      </Box>

      <Paper sx={{ p: 3 }}>
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }}>
          <TextField
            label="Week of"
            type="date"
            value={day}
            onChange={(e) => setDay(e.target.value)}
            InputLabelProps={{ shrink: true }}
            sx={{ minWidth: 180 }}
          />
          {historyQuery.data && (
            <Chip variant="outlined" label={`Week ${weekLabel(historyQuery.data.week_start)}`} />
          )}
          {overCount > 0 && (
            <Chip color="error" variant="outlined" label={`${overCount} over plan`} />
          )}
          <TextField
            placeholder="Search material code or description…"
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

      {historyQuery.isError && (
        <Alert severity="error">
          {apiErrorMessage(historyQuery.error, 'Failed to load the stock history.')}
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
                ? 'No stock or consumption recorded for this week.'
                : 'No rows match your search.'}
            </Typography>
          </Box>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Material</TableCell>
                  <TableCell align="right">Weekly Plan</TableCell>
                  <TableCell align="right">Starting</TableCell>
                  <TableCell align="right">Fed</TableCell>
                  <TableCell align="right">Remaining</TableCell>
                  <TableCell>Vs Plan</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((row) => {
                  const uom = row.uom ?? '';
                  return (
                    <TableRow key={row.material_code} hover>
                      <TableCell>
                        <Typography variant="body2" fontWeight={600}>
                          {row.material_code}
                        </Typography>
                        {row.description && (
                          <Typography variant="caption" color="text.secondary">
                            {row.description}
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell align="right">
                        {row.qty_planned > 0 ? `${row.qty_planned} ${uom}` : '—'}
                      </TableCell>
                      <TableCell align="right">
                        {row.qty_starting} {uom}
                      </TableCell>
                      <TableCell align="right">
                        {row.qty_fed} {uom}
                      </TableCell>
                      <TableCell align="right">
                        {row.qty_remaining} {uom}
                      </TableCell>
                      <TableCell>
                        {row.flag === 'OVER' && (
                          <Chip size="small" color="error" label="Over plan" />
                        )}
                        {row.flag === 'UNDER' && (
                          <Chip size="small" color="success" label="Within plan" />
                        )}
                        {row.flag === null && (
                          <Chip size="small" variant="outlined" label="No plan" />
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
    </Stack>
  );
}

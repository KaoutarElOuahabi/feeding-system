import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Alert,
  Box,
  CircularProgress,
  FormControl,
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
} from '@mui/material';
import type { SelectChangeEvent } from '@mui/material';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { NoStockHistoryItem, ProductionLine } from '../api/types';

function todayLocalISO(): string {
  const d = new Date();
  const local = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

function formatTimestamp(iso: string): string {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

function formatQty(qty: number, uom: string | null): string {
  return `${qty} ${uom ?? 'pc'}`;
}

export function WarehouseNoStockHistory() {
  const [day, setDay] = useState(() => todayLocalISO());
  const [lineId, setLineId] = useState<number | ''>('');
  const [search, setSearch] = useState('');

  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  const historyQuery = useQuery({
    queryKey: ['warehouse-no-stock-history', day, lineId],
    queryFn: async () => {
      const params: Record<string, string | number> = { day };
      if (lineId !== '') params.line_id = lineId;
      const { data } = await apiClient.get<NoStockHistoryItem[]>('/warehouse/no-stock-history', {
        params,
      });
      return data;
    },
  });

  const allRows = historyQuery.data ?? [];
  const rows = useMemo(() => {
    const term = search.trim().toLowerCase();
    if (term === '') return allRows;
    return allRows.filter((item) =>
      `${item.material_code} ${item.material_desc ?? ''} ${item.no_stock_reason}`
        .toLowerCase()
        .includes(term),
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
          No Stock History
        </Typography>
        <Typography color="text.secondary">
          Lines confirmed by warehouse as no stock. Use this to track repeated shortages.
        </Typography>
      </Box>

      <Paper sx={{ p: 3 }}>
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={2}>
          <TextField
            label="Date"
            type="date"
            value={day}
            onChange={(e) => setDay(e.target.value)}
            InputLabelProps={{ shrink: true }}
            sx={{ minWidth: 180 }}
          />
          <FormControl sx={{ minWidth: 220 }}>
            <InputLabel id="no-stock-line-label" shrink>
              Line
            </InputLabel>
            <Select<number>
              labelId="no-stock-line-label"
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
          <TextField
            placeholder="Search material or reason"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            autoComplete="off"
            sx={{ flexGrow: 1, minWidth: 220 }}
          />
        </Stack>
      </Paper>

      {historyQuery.isError && (
        <Alert severity="error">
          {apiErrorMessage(historyQuery.error, 'Failed to load no-stock history.')}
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
              {allRows.length === 0 ? 'No no-stock records for this date.' : 'No rows match your search.'}
            </Typography>
          </Box>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow
                  sx={{
                    bgcolor: '#FFF3E0',
                    '& th': {
                      fontWeight: 700,
                      color: '#5D4037',
                    },
                  }}
                >
                  <TableCell>Material</TableCell>
                  <TableCell>Line / PN</TableCell>
                  <TableCell align="right">Requested</TableCell>
                  <TableCell align="right">Fed Before No Stock</TableCell>
                  <TableCell>Requested By</TableCell>
                  <TableCell>No Stock Reason</TableCell>
                  <TableCell>Marked By</TableCell>
                  <TableCell>Marked At</TableCell>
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
                    </TableCell>
                    <TableCell align="right">{formatQty(item.qty_requested, item.uom)}</TableCell>
                    <TableCell align="right">{formatQty(item.qty_fed, item.uom)}</TableCell>
                    <TableCell>
                      <Typography variant="body2">{item.requested_by_name}</Typography>
                      <Typography variant="caption" color="text.secondary">
                        ID {item.requested_by_personnel_id}
                      </Typography>
                    </TableCell>
                    <TableCell>{item.no_stock_reason}</TableCell>
                    <TableCell>{item.no_stock_by_name ?? '—'}</TableCell>
                    <TableCell>{formatTimestamp(item.no_stock_at)}</TableCell>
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

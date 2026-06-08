import { useMemo, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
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
  TextField,
  Typography,
} from '@mui/material';
import type { ChipProps, SelectChangeEvent } from '@mui/material';
import QrCodeScannerIcon from '@mui/icons-material/QrCodeScanner';
import SearchIcon from '@mui/icons-material/Search';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type {
  ProductionLine,
  RequestLineStatus,
  ScanResult,
  WarehouseQueueItem,
} from '../api/types';

const REFRESH_INTERVAL_MS = 10_000;

type StatusFilter = RequestLineStatus;

const STATUS_FILTERS: { value: StatusFilter; label: string }[] = [
  { value: 'SENT', label: 'Sent' },
  { value: 'IN_PROGRESS', label: 'In Progress' },
  { value: 'CONFIRMED', label: 'Confirmed' },
  { value: 'CANCELLED', label: 'Cancelled' },
];

const STATUS_CHIP: Record<RequestLineStatus, { label: string; color: ChipProps['color'] }> = {
  SENT: { label: 'Sent', color: 'info' },
  IN_PROGRESS: { label: 'In Progress', color: 'warning' },
  CONFIRMED: { label: 'Confirmed', color: 'success' },
  CANCELLED: { label: 'Cancelled', color: 'default' },
};

function formatTimestamp(iso: string): string {
  // Backend stores naive UTC; treat the string as UTC so local time is correct.
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

export function WarehousePrep() {
  const queryClient = useQueryClient();

  // Filter row (editable) vs. the committed values the query actually uses.
  const [lineId, setLineId] = useState<number | ''>('');
  const [status, setStatus] = useState<StatusFilter>('SENT');
  const [committedLineId, setCommittedLineId] = useState<number | ''>('');
  const [committedStatus, setCommittedStatus] = useState<StatusFilter>('SENT');
  const [submitted, setSubmitted] = useState(false);

  // Scan fields
  const [materialCode, setMaterialCode] = useState('');
  const [storageUnit, setStorageUnit] = useState('');
  const materialRef = useRef<HTMLInputElement>(null);
  const storageRef = useRef<HTMLInputElement>(null);

  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);

  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  const queueQuery = useQuery({
    queryKey: ['warehouse-queue', committedLineId],
    enabled: submitted,
    refetchInterval: REFRESH_INTERVAL_MS,
    queryFn: async () => {
      const { data } = await apiClient.get<WarehouseQueueItem[]>('/warehouse/queue', {
        params: committedLineId === '' ? undefined : { line_id: committedLineId },
      });
      return data;
    },
  });

  // The queue endpoint returns only open (SENT) lines; the status dropdown
  // narrows the displayed rows accordingly.
  const rows = useMemo(
    () => (queueQuery.data ?? []).filter((item) => item.status === committedStatus),
    [queueQuery.data, committedStatus],
  );

  const scanMutation = useMutation({
    mutationFn: async (payload: { material_code: string; storage_unit: string }) => {
      const { data } = await apiClient.post<ScanResult>('/warehouse/scan', payload);
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Parts has been completed', severity: 'success' });
      resetScanFields();
      queryClient.invalidateQueries({ queryKey: ['warehouse-queue'] });
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Scan failed.'), severity: 'error' });
      // Ready the operator for the next scan attempt.
      resetScanFields();
    },
  });

  function resetScanFields() {
    setMaterialCode('');
    setStorageUnit('');
    // Defer focus until after the controlled inputs clear.
    setTimeout(() => materialRef.current?.focus(), 0);
  }

  function handleSubmit() {
    setCommittedLineId(lineId);
    setCommittedStatus(status);
    setSubmitted(true);
    queryClient.invalidateQueries({ queryKey: ['warehouse-queue'] });
  }

  function handleLineChange(event: SelectChangeEvent<number>) {
    const value = event.target.value;
    setLineId(value === ('' as unknown as number) ? '' : (value as number));
  }

  function handleMaterialKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    if (materialCode.trim() === '') return;
    storageRef.current?.focus();
  }

  function handleStorageKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    if (materialCode.trim() === '') {
      materialRef.current?.focus();
      return;
    }
    if (storageUnit.trim() === '' || scanMutation.isPending) return;
    scanMutation.mutate({
      material_code: materialCode.trim(),
      storage_unit: storageUnit.trim(),
    });
  }

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5" gutterBottom>
          Warehouse Preparation
        </Typography>
        <Typography color="text.secondary">
          Filter the open queue, then scan the part material and its storage unit to prepare each
          request.
        </Typography>
      </Box>

      {/* Filter row */}
      <Paper sx={{ p: 3 }}>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ sm: 'center' }}>
          <FormControl sx={{ minWidth: 220 }} error={linesQuery.isError}>
            <InputLabel id="line-label">Production line</InputLabel>
            <Select<number>
              labelId="line-label"
              label="Production line"
              value={lineId === '' ? ('' as unknown as number) : lineId}
              onChange={handleLineChange}
              disabled={linesQuery.isLoading}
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

          <FormControl sx={{ minWidth: 180 }}>
            <InputLabel id="status-label">Status</InputLabel>
            <Select<StatusFilter>
              labelId="status-label"
              label="Status"
              value={status}
              onChange={(event) => setStatus(event.target.value as StatusFilter)}
            >
              {STATUS_FILTERS.map((option) => (
                <MenuItem key={option.value} value={option.value}>
                  {option.label}
                </MenuItem>
              ))}
            </Select>
          </FormControl>

          <Button
            variant="contained"
            startIcon={<SearchIcon />}
            onClick={handleSubmit}
            disabled={linesQuery.isLoading}
          >
            Submit
          </Button>
        </Stack>

        {linesQuery.isError && (
          <Alert severity="error" sx={{ mt: 2 }}>
            {apiErrorMessage(linesQuery.error, 'Failed to load production lines.')}
          </Alert>
        )}
      </Paper>

      {/* Scan row */}
      <Paper sx={{ p: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
          <QrCodeScannerIcon color="primary" />
          <Typography variant="subtitle1" fontWeight={600}>
            Scan
          </Typography>
        </Box>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
          <TextField
            label="Scan parts material"
            placeholder="Scan or type, then Enter"
            fullWidth
            value={materialCode}
            inputRef={materialRef}
            onChange={(e) => setMaterialCode(e.target.value)}
            onKeyDown={handleMaterialKeyDown}
            autoFocus
            autoComplete="off"
          />
          <TextField
            label="Scan storage unit"
            placeholder="Scan or type, then Enter"
            fullWidth
            value={storageUnit}
            inputRef={storageRef}
            onChange={(e) => setStorageUnit(e.target.value)}
            onKeyDown={handleStorageKeyDown}
            autoComplete="off"
            disabled={scanMutation.isPending}
          />
        </Stack>
        <Typography variant="caption" color="text.secondary" sx={{ mt: 1, display: 'block' }}>
          Scan the material (focus jumps to storage unit), then scan the storage unit to complete.
        </Typography>
      </Paper>

      {/* Queue / confirmation table */}
      {queueQuery.isError && (
        <Alert severity="error">
          {apiErrorMessage(queueQuery.error, 'Failed to load the queue.')}
        </Alert>
      )}

      <Paper>
        {!submitted ? (
          <Box sx={{ py: 6, textAlign: 'center' }}>
            <Typography color="text.secondary">
              Choose a line and status, then press Submit to load the queue.
            </Typography>
          </Box>
        ) : queueQuery.isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
            <CircularProgress />
          </Box>
        ) : rows.length === 0 ? (
          <Box sx={{ py: 6, textAlign: 'center' }}>
            <Typography color="text.secondary">No request lines match this filter.</Typography>
          </Box>
        ) : (
          <TableContainer>
            <Table>
              <TableHead>
                <TableRow>
                  <TableCell>Material</TableCell>
                  <TableCell align="right">Quantity</TableCell>
                  <TableCell>Status</TableCell>
                  <TableCell>Requested At</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((item) => {
                  const chip = STATUS_CHIP[item.status];
                  return (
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
                      <TableCell align="right">{item.qty_requested}</TableCell>
                      <TableCell>
                        <Chip size="small" label={chip.label} color={chip.color} />
                      </TableCell>
                      <TableCell>{formatTimestamp(item.requested_at)}</TableCell>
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

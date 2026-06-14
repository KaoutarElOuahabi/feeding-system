import { Fragment, useEffect, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Collapse,
  FormControl,
  IconButton,
  InputLabel,
  LinearProgress,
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
  Tooltip,
  Typography,
} from '@mui/material';
import type { ChipProps, SelectChangeEvent } from '@mui/material';
import QrCodeScannerIcon from '@mui/icons-material/QrCodeScanner';
import AddBoxIcon from '@mui/icons-material/AddBox';
import SearchIcon from '@mui/icons-material/Search';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import KeyboardArrowDownIcon from '@mui/icons-material/KeyboardArrowDown';
import KeyboardArrowUpIcon from '@mui/icons-material/KeyboardArrowUp';
import EditIcon from '@mui/icons-material/Edit';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import CheckIcon from '@mui/icons-material/Check';
import CloseIcon from '@mui/icons-material/Close';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type {
  ManualBoxRequest,
  ProductionLine,
  RequestLineStatus,
  ScanEditRequest,
  ScanRecord,
  ScanRequest,
  ScanResult,
  StockBox,
  UndoResult,
  WarehouseQueueItem,
} from '../api/types';

const REFRESH_INTERVAL_MS = 10_000;

// "OPEN" = SENT + IN_PROGRESS (backend filter): a line stays on the board, with
// its qty_fed updating live, while it's being prepared.
type StatusFilter = 'OPEN' | RequestLineStatus;

const STATUS_FILTERS: { value: StatusFilter; label: string }[] = [
  { value: 'OPEN', label: 'Open (preparing)' },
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

// Open lines can still be fed/closed; DONE/CANCELLED are read-only history.
const OPEN_STATUSES: RequestLineStatus[] = ['SENT', 'IN_PROGRESS'];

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
  const [status, setStatus] = useState<StatusFilter>('OPEN');
  const [committedLineId, setCommittedLineId] = useState<number | ''>('');
  const [committedStatus, setCommittedStatus] = useState<StatusFilter>('OPEN');
  const [submitted, setSubmitted] = useState(false);

  // Scan fields: scan an HU box; quantity is optional (defaults to the whole box).
  const [hu, setHu] = useState('');
  const [qty, setQty] = useState('');
  const huRef = useRef<HTMLInputElement>(null);

  // Which queue rows are expanded to show their scans.
  const [expanded, setExpanded] = useState<Set<number>>(new Set());

  const [toast, setToast] = useState<{
    msg: string;
    severity: 'success' | 'error' | 'warning';
  } | null>(null);

  // Deep link from the Coming Requests board: ?line_id=&status=&focus= pre-loads
  // the queue on that line and expands the clicked request line, ready to scan.
  const [searchParams] = useSearchParams();
  useEffect(() => {
    const lineParam = searchParams.get('line_id');
    const statusParam = searchParams.get('status');
    const focusParam = searchParams.get('focus');
    if (lineParam !== null) {
      const lid = Number(lineParam);
      if (Number.isFinite(lid)) {
        setLineId(lid);
        setCommittedLineId(lid);
      }
    }
    if (statusParam) {
      setStatus(statusParam as StatusFilter);
      setCommittedStatus(statusParam as StatusFilter);
    }
    if (lineParam !== null || statusParam) {
      setSubmitted(true);
    }
    if (focusParam !== null) {
      const fid = Number(focusParam);
      if (Number.isFinite(fid)) setExpanded(new Set([fid]));
    }
    // Run when the deep-link params change (e.g. clicking another board row).
  }, [searchParams]);

  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  const queueQuery = useQuery({
    queryKey: ['warehouse-queue', committedLineId, committedStatus],
    enabled: submitted,
    refetchInterval: REFRESH_INTERVAL_MS,
    queryFn: async () => {
      const params: Record<string, string | number> = { status: committedStatus };
      if (committedLineId !== '') params.line_id = committedLineId;
      const { data } = await apiClient.get<WarehouseQueueItem[]>('/warehouse/queue', { params });
      return data;
    },
  });

  // The backend already filters by the committed status; show what it returns.
  const rows = queueQuery.data ?? [];

  function refreshQueue() {
    queryClient.invalidateQueries({ queryKey: ['warehouse-queue'] });
    queryClient.invalidateQueries({ queryKey: ['line-scans'] });
    queryClient.invalidateQueries({ queryKey: ['line-boxes'] });
  }

  // Shared toast for any feed outcome (scan or manual box). The over-feed guard
  // caps the fed qty to what the line still needed; surface that as a warning.
  function showScanOutcome(result: ScanResult) {
    if (result.over_fed_capped) {
      setToast({
        msg: `Only ${result.qty_scanned} more needed — fed ${result.qty_scanned}, ${result.qty_left_in_box} remains in the box. (${result.qty_fed} of ${result.qty_requested})`,
        severity: 'warning',
      });
    } else {
      setToast({
        msg: `Fed ${result.qty_scanned} from HU ${result.hu} → ${result.material_code} (${result.qty_fed} of ${result.qty_requested})`,
        severity: 'success',
      });
    }
  }

  const scanMutation = useMutation({
    mutationFn: async (payload: ScanRequest) => {
      const { data } = await apiClient.post<ScanResult>('/warehouse/scan', payload);
      return data;
    },
    onSuccess: (result) => {
      showScanOutcome(result);
      resetScanFields();
      refreshQueue();
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Scan failed.'), severity: 'error' });
      resetScanFields();
    },
  });

  const markDoneMutation = useMutation({
    mutationFn: async (requestLineId: number) => {
      const { data } = await apiClient.patch(
        `/warehouse/request-lines/${requestLineId}/done`,
      );
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Request line marked done.', severity: 'success' });
      refreshQueue();
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to mark done.'), severity: 'error' });
    },
  });

  const undoMutation = useMutation({
    mutationFn: async (scanId: number) => {
      const { data } = await apiClient.post<UndoResult>(`/warehouse/scans/${scanId}/undo`);
      return data;
    },
    onSuccess: (result) => {
      setToast({
        msg: `Scan removed — stock restored (now ${result.qty_fed} of ${result.qty_requested}).`,
        severity: 'success',
      });
      refreshQueue();
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to remove scan.'), severity: 'error' });
    },
  });

  const editMutation = useMutation({
    mutationFn: async ({ scanId, qty }: { scanId: number; qty: number }) => {
      const payload: ScanEditRequest = { qty };
      const { data } = await apiClient.patch<ScanResult>(`/warehouse/scans/${scanId}`, payload);
      return data;
    },
    onSuccess: (result) => {
      setToast({
        msg: `Scan corrected — HU ${result.hu} now ${result.qty_scanned} (${result.qty_fed} of ${result.qty_requested}).`,
        severity: 'success',
      });
      refreshQueue();
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to edit scan.'), severity: 'error' });
    },
  });

  function resetScanFields() {
    setHu('');
    setQty('');
    // Defer focus until after the controlled inputs clear.
    setTimeout(() => huRef.current?.focus(), 0);
  }

  function submitScan() {
    const box = hu.trim();
    if (box === '' || scanMutation.isPending) return;
    const parsedQty = qty.trim() === '' ? undefined : Number(qty);
    if (parsedQty !== undefined && (!Number.isFinite(parsedQty) || parsedQty <= 0)) {
      setToast({ msg: 'Quantity must be a positive number.', severity: 'error' });
      return;
    }
    scanMutation.mutate({
      hu: box,
      qty: parsedQty,
      line_id: committedLineId === '' ? undefined : committedLineId,
    });
  }

  function handleSubmit() {
    setCommittedLineId(lineId);
    setCommittedStatus(status);
    setSubmitted(true);
    setExpanded(new Set());
    queryClient.invalidateQueries({ queryKey: ['warehouse-queue'] });
  }

  function handleLineChange(event: SelectChangeEvent<number>) {
    const value = event.target.value;
    setLineId(value === ('' as unknown as number) ? '' : (value as number));
  }

  function handleHuKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    submitScan();
  }

  // Click a FIFO box to drop its HU into the scan field, ready to feed.
  function pickBox(boxHu: string) {
    if (boxHu === '') return;
    setHu(boxHu);
    setTimeout(() => huRef.current?.focus(), 0);
  }

  function toggleExpanded(requestLineId: number) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(requestLineId)) next.delete(requestLineId);
      else next.add(requestLineId);
      return next;
    });
  }

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5" gutterBottom>
          Warehouse Preparation
        </Typography>
        <Typography color="text.secondary">
          Filter the queue, then scan each HU box to feed it. The box's material, quantity and bin
          are read from stock — the scan is the proof of feeding. Close a line with Mark done.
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
            Scan HU box
          </Typography>
        </Box>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ sm: 'flex-start' }}>
          <TextField
            label="Scan HU barcode"
            placeholder="Scan or type, then Enter"
            fullWidth
            value={hu}
            inputRef={huRef}
            onChange={(e) => setHu(e.target.value)}
            onKeyDown={handleHuKeyDown}
            autoFocus
            autoComplete="off"
            disabled={scanMutation.isPending}
          />
          <TextField
            label="Qty (optional)"
            placeholder="Whole box"
            type="number"
            sx={{ minWidth: 160 }}
            value={qty}
            onChange={(e) => setQty(e.target.value)}
            onKeyDown={handleHuKeyDown}
            autoComplete="off"
            disabled={scanMutation.isPending}
          />
          <Button
            variant="contained"
            onClick={submitScan}
            disabled={scanMutation.isPending || hu.trim() === ''}
            sx={{ height: 56, px: 4 }}
          >
            Feed
          </Button>
        </Stack>
        <Typography variant="caption" color="text.secondary" sx={{ mt: 1, display: 'block' }}>
          Leave quantity blank to feed the whole box. The box is matched to the oldest open request
          line for its material. One line can take many boxes.
        </Typography>
      </Paper>

      {/* Queue table */}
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
                  <TableCell sx={{ width: 48 }} />
                  <TableCell>Material</TableCell>
                  <TableCell>Line / PN</TableCell>
                  <TableCell align="right">Requested</TableCell>
                  <TableCell>Fed</TableCell>
                  <TableCell align="right">Stock</TableCell>
                  <TableCell>Status</TableCell>
                  <TableCell>Requested By</TableCell>
                  <TableCell>Requested At</TableCell>
                  <TableCell align="right">Actions</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((item) => {
                  const chip = STATUS_CHIP[item.status];
                  const isOpen = expanded.has(item.request_line_id);
                  // An unplanned request is locked to the warehouse until procurement
                  // approves it: PENDING shows "Waiting procurement", REJECTED is greyed.
                  // Either way it can't be fed (canEdit gates every feed action below).
                  const pending = !item.is_planned && item.unplanned_status === 'PENDING';
                  const rejected = !item.is_planned && item.unplanned_status === 'REJECTED';
                  const locked = pending || rejected;
                  const canEdit = OPEN_STATUSES.includes(item.status) && !locked;
                  const pct =
                    item.qty_requested > 0
                      ? Math.min(100, (item.qty_fed / item.qty_requested) * 100)
                      : 0;
                  return (
                    <Fragment key={item.request_line_id}>
                      <TableRow
                        hover
                        sx={rejected ? { opacity: 0.55 } : undefined}
                      >
                        <TableCell>
                          <IconButton
                            size="small"
                            onClick={() => toggleExpanded(item.request_line_id)}
                            aria-label="show scans"
                          >
                            {isOpen ? <KeyboardArrowUpIcon /> : <KeyboardArrowDownIcon />}
                          </IconButton>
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
                        <TableCell>
                          <Typography variant="body2">{item.production_line}</Typography>
                          <Typography variant="caption" color="text.secondary">
                            {item.part_number ?? '—'}
                          </Typography>
                        </TableCell>
                        <TableCell align="right">
                          {(() => {
                            // Unplanned requests have no plan-today/week figures — show an
                            // "Unplanned" badge instead of a misleading "—". Planned rows
                            // show only the figures that exist, never a bare dash.
                            const isUnplanned = !item.is_planned;
                            const overPlan =
                              !isUnplanned &&
                              item.qty_weekly_total != null &&
                              item.qty_requested > item.qty_weekly_total;
                            const planParts: string[] = [];
                            if (item.qty_planned_today != null) {
                              planParts.push(`plan today ${item.qty_planned_today}`);
                            }
                            if (item.qty_weekly_total != null) {
                              planParts.push(`week ${item.qty_weekly_total}`);
                            }
                            return (
                              <>
                                <Typography
                                  variant="body2"
                                  fontWeight={600}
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
                                  planParts.length > 0 && (
                                    <Typography
                                      variant="caption"
                                      display="block"
                                      color={overPlan ? 'error.main' : 'text.secondary'}
                                    >
                                      {planParts.join(' · ')}
                                      {overPlan ? ' ⚠' : ''}
                                    </Typography>
                                  )
                                )}
                              </>
                            );
                          })()}
                        </TableCell>
                        <TableCell sx={{ minWidth: 140 }}>
                          <Typography variant="body2">
                            {item.qty_fed} / {item.qty_requested}
                          </Typography>
                          <LinearProgress
                            variant="determinate"
                            value={pct}
                            color={item.qty_fed >= item.qty_requested ? 'success' : 'warning'}
                            sx={{ mt: 0.5, borderRadius: 1 }}
                          />
                        </TableCell>
                        <TableCell align="right">{item.qty_in_stock}</TableCell>
                        <TableCell>
                          {pending ? (
                            <Chip size="small" color="warning" label="Waiting procurement" />
                          ) : rejected ? (
                            <Chip
                              size="small"
                              variant="outlined"
                              label={`Rejected${item.rejected_reason ? ` · ${item.rejected_reason}` : ''}`}
                            />
                          ) : (
                            <Chip size="small" label={chip.label} color={chip.color} />
                          )}
                        </TableCell>
                        <TableCell>
                          <Typography variant="body2">{item.requested_by_name}</Typography>
                          <Typography variant="caption" color="text.secondary">
                            ID {item.requested_by_personnel_id}
                          </Typography>
                        </TableCell>
                        <TableCell>{formatTimestamp(item.requested_at)}</TableCell>
                        <TableCell align="right">
                          {canEdit && (
                            <Button
                              size="small"
                              color="success"
                              variant="contained"
                              startIcon={<CheckCircleIcon />}
                              disabled={
                                markDoneMutation.isPending &&
                                markDoneMutation.variables === item.request_line_id
                              }
                              onClick={() => markDoneMutation.mutate(item.request_line_id)}
                            >
                              Mark done
                            </Button>
                          )}
                        </TableCell>
                      </TableRow>
                      <TableRow>
                        <TableCell sx={{ py: 0, border: 0 }} colSpan={10}>
                          <Collapse in={isOpen} timeout="auto" unmountOnExit>
                            <BoxesToFeed
                              requestLineId={item.request_line_id}
                              canPick={canEdit}
                              onPick={pickBox}
                            />
                            {canEdit && (
                              <ManualBoxAdd
                                requestLineId={item.request_line_id}
                                onResult={(result) => {
                                  showScanOutcome(result);
                                  refreshQueue();
                                }}
                                onError={(error) =>
                                  setToast({
                                    msg: apiErrorMessage(error, 'Failed to add box.'),
                                    severity: 'error',
                                  })
                                }
                              />
                            )}
                            <ScansSubTable
                              requestLineId={item.request_line_id}
                              canEdit={canEdit}
                              onRemove={(scanId) => undoMutation.mutate(scanId)}
                              onEdit={(scanId, qty) => editMutation.mutate({ scanId, qty })}
                              removePendingId={
                                undoMutation.isPending ? (undoMutation.variables ?? null) : null
                              }
                              editPendingId={
                                editMutation.isPending
                                  ? (editMutation.variables?.scanId ?? null)
                                  : null
                              }
                            />
                          </Collapse>
                        </TableCell>
                      </TableRow>
                    </Fragment>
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

interface BoxesToFeedProps {
  requestLineId: number;
  canPick: boolean;
  onPick: (hu: string) => void;
}

// FIFO pick list: the material's available boxes, oldest batch first. The first box
// is flagged "Take this first"; the batch shows on every row for traceability.
function BoxesToFeed({ requestLineId, canPick, onPick }: BoxesToFeedProps) {
  const boxesQuery = useQuery({
    queryKey: ['line-boxes', requestLineId],
    queryFn: async () => {
      const { data } = await apiClient.get<StockBox[]>(
        `/warehouse/request-lines/${requestLineId}/boxes`,
      );
      return data;
    },
  });

  const boxes = boxesQuery.data ?? [];

  return (
    <Box sx={{ m: 2 }}>
      <Typography variant="subtitle2" gutterBottom>
        Boxes to feed — FIFO (oldest batch first)
      </Typography>
      {boxesQuery.isLoading ? (
        <CircularProgress size={20} />
      ) : boxesQuery.isError ? (
        <Alert severity="error">
          {apiErrorMessage(boxesQuery.error, 'Failed to load boxes.')}
        </Alert>
      ) : boxes.length === 0 ? (
        <Typography variant="body2" color="text.secondary">
          No stock available for this material.
        </Typography>
      ) : (
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>Batch</TableCell>
              <TableCell>HU</TableCell>
              <TableCell>Bin</TableCell>
              <TableCell align="right">Qty</TableCell>
              <TableCell />
            </TableRow>
          </TableHead>
          <TableBody>
            {boxes.map((box) => (
              <TableRow
                key={`${box.hu}-${box.batch ?? ''}-${box.storage_bin ?? ''}`}
                hover
                selected={box.take_first}
              >
                <TableCell>
                  <Stack direction="row" spacing={1} alignItems="center">
                    <Typography variant="body2" fontWeight={box.take_first ? 700 : 400}>
                      {box.batch ?? '—'}
                    </Typography>
                    {box.take_first && (
                      <Chip size="small" color="primary" label="Take this first" />
                    )}
                  </Stack>
                </TableCell>
                <TableCell>{box.hu === '' ? '(no HU)' : box.hu}</TableCell>
                <TableCell>{box.storage_bin ?? '—'}</TableCell>
                <TableCell align="right">{box.quantity}</TableCell>
                <TableCell align="right">
                  {canPick && box.hu !== '' && (
                    <Button
                      size="small"
                      variant={box.take_first ? 'contained' : 'text'}
                      startIcon={<QrCodeScannerIcon />}
                      onClick={() => onPick(box.hu)}
                    >
                      Scan
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </Box>
  );
}

interface ManualBoxAddProps {
  requestLineId: number;
  onResult: (result: ScanResult) => void;
  onError: (error: unknown) => void;
}

// Add a box that isn't in the FIFO list — for old/leftover stock not captured in
// the latest LT10 import. Enter HU + qty; the server applies the same over-feed
// guard (capped to the line's remaining need) as a normal scan.
function ManualBoxAdd({ requestLineId, onResult, onError }: ManualBoxAddProps) {
  const queryClient = useQueryClient();
  const [hu, setHu] = useState('');
  const [qty, setQty] = useState('');

  const mutation = useMutation({
    mutationFn: async (payload: ManualBoxRequest) => {
      const { data } = await apiClient.post<ScanResult>(
        `/warehouse/request-lines/${requestLineId}/manual-box`,
        payload,
      );
      return data;
    },
    onSuccess: (result) => {
      onResult(result);
      setHu('');
      setQty('');
      queryClient.invalidateQueries({ queryKey: ['line-scans', requestLineId] });
      queryClient.invalidateQueries({ queryKey: ['line-boxes', requestLineId] });
    },
    onError,
  });

  const parsedQty = qty.trim() === '' ? NaN : Number(qty);
  const canAdd =
    hu.trim() !== '' && Number.isFinite(parsedQty) && parsedQty > 0 && !mutation.isPending;

  function submit() {
    if (!canAdd) return;
    mutation.mutate({ hu: hu.trim(), qty: parsedQty });
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    submit();
  }

  return (
    <Box sx={{ mx: 2, mb: 2 }}>
      <Typography variant="subtitle2" gutterBottom>
        Add a box manually (not in the list)
      </Typography>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ sm: 'flex-start' }}>
        <TextField
          label="HU"
          size="small"
          placeholder="HU / box number"
          value={hu}
          onChange={(e) => setHu(e.target.value)}
          onKeyDown={handleKeyDown}
          autoComplete="off"
          disabled={mutation.isPending}
          sx={{ minWidth: 220 }}
        />
        <TextField
          label="Qty"
          size="small"
          type="number"
          value={qty}
          onChange={(e) => setQty(e.target.value)}
          onKeyDown={handleKeyDown}
          inputProps={{ min: 0, step: 'any' }}
          autoComplete="off"
          disabled={mutation.isPending}
          sx={{ width: 140 }}
        />
        <Button
          variant="outlined"
          startIcon={<AddBoxIcon />}
          onClick={submit}
          disabled={!canAdd}
          sx={{ height: 40 }}
        >
          Add box
        </Button>
      </Stack>
      <Typography variant="caption" color="text.secondary" sx={{ mt: 1, display: 'block' }}>
        For old/leftover stock not in the latest import. Capped to the remaining needed
        amount, same as a scan.
      </Typography>
    </Box>
  );
}

interface ScansSubTableProps {
  requestLineId: number;
  canEdit: boolean;
  onRemove: (scanId: number) => void;
  onEdit: (scanId: number, qty: number) => void;
  removePendingId: number | null;
  editPendingId: number | null;
}

function ScansSubTable({
  requestLineId,
  canEdit,
  onRemove,
  onEdit,
  removePendingId,
  editPendingId,
}: ScansSubTableProps) {
  const scansQuery = useQuery({
    queryKey: ['line-scans', requestLineId],
    queryFn: async () => {
      const { data } = await apiClient.get<ScanRecord[]>(
        `/warehouse/request-lines/${requestLineId}/scans`,
      );
      return data;
    },
  });

  // Inline edit: the scan being corrected and its draft qty. Cleared on save/cancel.
  const [editingId, setEditingId] = useState<number | null>(null);
  const [draftQty, setDraftQty] = useState('');

  const scans = scansQuery.data ?? [];

  function startEdit(scan: ScanRecord) {
    setEditingId(scan.scan_id);
    setDraftQty(String(scan.qty_scanned));
  }

  function cancelEdit() {
    setEditingId(null);
    setDraftQty('');
  }

  function saveEdit(scanId: number) {
    const parsed = Number(draftQty);
    if (!Number.isFinite(parsed) || parsed <= 0) return;
    onEdit(scanId, parsed);
    cancelEdit();
  }

  function handleEditKeyDown(event: KeyboardEvent<HTMLDivElement>, scanId: number) {
    if (event.key === 'Enter') {
      event.preventDefault();
      saveEdit(scanId);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      cancelEdit();
    }
  }

  return (
    <Box sx={{ m: 2 }}>
      <Typography variant="subtitle2" gutterBottom>
        Scans
      </Typography>
      {scansQuery.isLoading ? (
        <CircularProgress size={20} />
      ) : scansQuery.isError ? (
        <Alert severity="error">
          {apiErrorMessage(scansQuery.error, 'Failed to load scans.')}
        </Alert>
      ) : scans.length === 0 ? (
        <Typography variant="body2" color="text.secondary">
          No boxes scanned into this line yet.
        </Typography>
      ) : (
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>HU</TableCell>
              <TableCell align="right">Qty</TableCell>
              <TableCell>Bin</TableCell>
              <TableCell>Scanned At</TableCell>
              <TableCell align="right">Actions</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {scans.map((scan) => {
              const isEditing = editingId === scan.scan_id;
              const isBusy = editPendingId === scan.scan_id || removePendingId === scan.scan_id;
              return (
                <TableRow key={scan.scan_id}>
                  <TableCell>{scan.hu === '' ? '(no HU)' : scan.hu}</TableCell>
                  <TableCell align="right">
                    {isEditing ? (
                      <TextField
                        size="small"
                        type="number"
                        value={draftQty}
                        autoFocus
                        onChange={(e) => setDraftQty(e.target.value)}
                        onKeyDown={(e) => handleEditKeyDown(e, scan.scan_id)}
                        inputProps={{ min: 0, step: 'any', style: { textAlign: 'right' } }}
                        sx={{ width: 110 }}
                      />
                    ) : (
                      <Stack direction="row" spacing={0.5} alignItems="center" justifyContent="flex-end">
                        <span>{scan.qty_scanned}</span>
                        {scan.edited_at && (
                          <Tooltip title={`Corrected ${formatTimestamp(scan.edited_at)}`}>
                            <Chip size="small" variant="outlined" color="info" label="edited" />
                          </Tooltip>
                        )}
                      </Stack>
                    )}
                  </TableCell>
                  <TableCell>{scan.storage_bin ?? '—'}</TableCell>
                  <TableCell>{formatTimestamp(scan.scanned_at)}</TableCell>
                  <TableCell align="right">
                    {!canEdit ? null : isEditing ? (
                      <Stack direction="row" spacing={0.5} justifyContent="flex-end">
                        <Tooltip title="Save">
                          <span>
                            <IconButton
                              size="small"
                              color="success"
                              disabled={isBusy || Number(draftQty) <= 0 || draftQty.trim() === ''}
                              onClick={() => saveEdit(scan.scan_id)}
                              aria-label="save edit"
                            >
                              <CheckIcon fontSize="small" />
                            </IconButton>
                          </span>
                        </Tooltip>
                        <Tooltip title="Cancel">
                          <IconButton
                            size="small"
                            onClick={cancelEdit}
                            aria-label="cancel edit"
                          >
                            <CloseIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      </Stack>
                    ) : (
                      <Stack direction="row" spacing={0.5} justifyContent="flex-end">
                        <Tooltip title="Edit quantity">
                          <span>
                            <IconButton
                              size="small"
                              color="primary"
                              disabled={isBusy || editingId !== null}
                              onClick={() => startEdit(scan)}
                              aria-label="edit scan"
                            >
                              <EditIcon fontSize="small" />
                            </IconButton>
                          </span>
                        </Tooltip>
                        <Tooltip title="Remove — restores stock">
                          <span>
                            <IconButton
                              size="small"
                              color="error"
                              disabled={isBusy || editingId !== null}
                              onClick={() => onRemove(scan.scan_id)}
                              aria-label="remove scan"
                            >
                              <DeleteOutlineIcon fontSize="small" />
                            </IconButton>
                          </span>
                        </Tooltip>
                      </Stack>
                    )}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      )}
    </Box>
  );
}

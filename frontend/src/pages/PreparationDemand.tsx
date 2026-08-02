import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Autocomplete,
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  Divider,
  Paper,
  Stack,
  TextField,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import { useDebounce } from '../lib/useDebounce';
import type {
  MaterialReference,
  PreparationRequestCreate,
  ProductionRequest,
} from '../api/types';

const DRAFT_KEY = 'preparation-demand-draft';
const INITIAL_REF_LIMIT = 500;
const SEARCH_REF_LIMIT = 200;

type DraftState = {
  search: string;
  quantity: string;
  note: string;
};

type PendingReceiptItem = {
  lineId: number;
  materialCode: string;
  qtyFed: number;
  uom: string | null;
  whDoneAt: string | null;
};

function normalizeSearchTerm(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return '';
  const fromDash = trimmed.split('—')[0]?.trim();
  return fromDash || trimmed;
}

function optionLabel(item: MaterialReference): string {
  if (item.description && item.description.trim() !== '') {
    return `${item.material_code} — ${item.description}`;
  }
  return item.material_code;
}

function formatQty(qty: number, uom: string | null): string {
  return `${qty} ${uom ?? 'pc'}`;
}

function formatTimestampShort(iso: string | null): string {
  if (!iso) return '-';
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return iso;
  const datePart = date.toLocaleDateString();
  const timePart = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  return `${datePart} ${timePart}`;
}

function loadDraft(): DraftState {
  if (typeof window === 'undefined') {
    return { search: '', quantity: '', note: '' };
  }
  try {
    const raw = window.sessionStorage.getItem(DRAFT_KEY);
    if (!raw) return { search: '', quantity: '', note: '' };
    const parsed = JSON.parse(raw) as Partial<DraftState>;
    return {
      search: typeof parsed.search === 'string' ? parsed.search : '',
      quantity: typeof parsed.quantity === 'string' ? parsed.quantity : '',
      note: typeof parsed.note === 'string' ? parsed.note : '',
    };
  } catch {
    return { search: '', quantity: '', note: '' };
  }
}

export function PreparationDemand() {
  const queryClient = useQueryClient();
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'));

  const [search, setSearch] = useState(() => loadDraft().search);
  const [selectedRef, setSelectedRef] = useState<MaterialReference | null>(null);
  const [quantity, setQuantity] = useState(() => loadDraft().quantity);
  const [note, setNote] = useState(() => loadDraft().note);
  const [toast, setToast] = useState<{ type: 'success' | 'error'; message: string } | null>(null);
  const [pendingReceiptOpen, setPendingReceiptOpen] = useState(false);
  const [queuedPayload, setQueuedPayload] = useState<PreparationRequestCreate | null>(null);

  const debouncedSearch = useDebounce(search, 300);
  const normalizedTerm = useMemo(() => normalizeSearchTerm(debouncedSearch), [debouncedSearch]);

  const initialReferencesQuery = useQuery({
    queryKey: ['preparation-material-search', 'initial'],
    queryFn: async () => {
      const { data } = await apiClient.get<MaterialReference[]>('/requests/material-search', {
        params: { q: '', limit: INITIAL_REF_LIMIT },
      });
      return data;
    },
    staleTime: 5 * 60 * 1000,
  });

  const referencesQuery = useQuery({
    queryKey: ['preparation-material-search', normalizedTerm],
    queryFn: async () => {
      const { data } = await apiClient.get<MaterialReference[]>('/requests/material-search', {
        params: { q: normalizedTerm, limit: SEARCH_REF_LIMIT },
      });
      return data;
    },
    enabled: normalizedTerm.length >= 2,
    staleTime: 60 * 1000,
  });

  const myRequestsQuery = useQuery({
    queryKey: ['my-requests'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionRequest[]>('/requests/mine');
      return data;
    },
  });

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const payload: DraftState = { search, quantity, note };
    try {
      window.sessionStorage.setItem(DRAFT_KEY, JSON.stringify(payload));
    } catch {
      // Ignore storage failures (privacy mode / quota) so the page stays usable.
    }
  }, [search, quantity, note]);

  const options = useMemo(() => {
    const base = initialReferencesQuery.data ?? [];
    if (normalizedTerm === '') return base;

    const remote = referencesQuery.data ?? [];
    if (remote.length > 0) return remote;

    const t = normalizedTerm.toLowerCase();
    return base.filter((item) => {
      const code = item.material_code.toLowerCase();
      const desc = (item.description ?? '').toLowerCase();
      return code.includes(t) || desc.includes(t);
    });
  }, [initialReferencesQuery.data, normalizedTerm, referencesQuery.data]);

  const shownOptions = useMemo(() => options.slice(0, 300), [options]);
  const selectedUom = selectedRef?.uom?.trim() ? selectedRef.uom : null;
  const typedReference = search.trim();
  const normalizedReference = useMemo(() => normalizeSearchTerm(typedReference), [typedReference]);
  const exactMatch = useMemo(
    () => options.find((item) => item.material_code.toLowerCase() === normalizedReference.toLowerCase()) ?? null,
    [options, normalizedReference],
  );
  const resolvedRef = selectedRef ?? exactMatch;
  const isLoading = initialReferencesQuery.isLoading || referencesQuery.isLoading;
  const isError = initialReferencesQuery.isError || referencesQuery.isError;
  const combinedError = referencesQuery.error ?? initialReferencesQuery.error;

  const requestMutation = useMutation({
    mutationFn: async (payload: PreparationRequestCreate) => {
      const { data } = await apiClient.post<ProductionRequest>('/requests/preparation', payload);
      return data;
    },
    onSuccess: () => {
      setToast({ type: 'success', message: 'Request sent to planned warehouse queue.' });
      setSearch('');
      setSelectedRef(null);
      setQuantity('');
      setNote('');
      if (typeof window !== 'undefined') {
        try {
          window.sessionStorage.removeItem(DRAFT_KEY);
        } catch {
          // Ignore storage failures and keep success flow intact.
        }
      }
      queryClient.invalidateQueries({ queryKey: ['my-requests'] });
      queryClient.invalidateQueries({ queryKey: ['coming-requests'] });
      queryClient.invalidateQueries({ queryKey: ['warehouse-queue'] });
    },
    onError: (error) => {
      const msg = apiErrorMessage(error, 'Failed to send request.');
      const normalized = msg.toLowerCase();
      if (normalized.includes('frozen')) {
        setToast({
          type: 'error',
          message: msg,
        });
        return;
      }
      if (normalized.includes('production line') || normalized.includes('routing')) {
        setToast({
          type: 'error',
          message: 'Failed to send demand right now. Please retry in a moment.',
        });
        return;
      }
      setToast({ type: 'error', message: msg });
    },
  });

  const receiveMutation = useMutation({
    mutationFn: async (lineId: number) => {
      const { data } = await apiClient.patch(`/request-lines/${lineId}/receive`);
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['my-requests'] });
      setToast({ type: 'success', message: 'Receipt confirmed.' });
    },
    onError: (error) => {
      setToast({ type: 'error', message: apiErrorMessage(error, 'Failed to confirm receipt.') });
    },
  });

  const bulkReceiveMutation = useMutation({
    mutationFn: async (lineIds: number[]) => {
      const results = await Promise.allSettled(
        lineIds.map((lineId) => apiClient.patch(`/request-lines/${lineId}/receive`)),
      );
      const failed = results.filter((r) => r.status === 'rejected').length;
      return { total: lineIds.length, failed };
    },
    onSuccess: ({ total, failed }) => {
      queryClient.invalidateQueries({ queryKey: ['my-requests'] });
      if (failed > 0) {
        setToast({
          type: 'error',
          message: `Confirmed ${total - failed} of ${total} receipts - ${failed} failed, please retry those.`,
        });
      } else {
        setToast({ type: 'success', message: `Confirmed ${total} receipt${total === 1 ? '' : 's'}.` });
      }
    },
    onError: (error) => {
      setToast({ type: 'error', message: apiErrorMessage(error, 'Failed to confirm receipts.') });
    },
  });

  const pendingReceiptItems = useMemo<PendingReceiptItem[]>(() => {
    const out: PendingReceiptItem[] = [];
    for (const request of myRequestsQuery.data ?? []) {
      if (request.is_return) continue;
      for (const line of request.lines) {
        if (line.status !== 'DONE' || line.received_at != null) continue;
        out.push({
          lineId: line.id,
          materialCode: line.material_code,
          qtyFed: line.qty_fed,
          uom: line.uom,
          whDoneAt: line.prepared_at,
        });
      }
    }
    return out.sort((a, b) => {
      const aTs = a.whDoneAt ? new Date(a.whDoneAt).getTime() : 0;
      const bTs = b.whDoneAt ? new Date(b.whDoneAt).getTime() : 0;
      return bTs - aTs;
    });
  }, [myRequestsQuery.data]);

  const [selectedLineIds, setSelectedLineIds] = useState<Set<number>>(new Set());

  // Default to "all selected" whenever the pending list changes while the dialog is open
  // (first opened, or shrunk after a partial/bulk confirm) so bulk-confirm is one click.
  useEffect(() => {
    if (!pendingReceiptOpen) return;
    setSelectedLineIds(new Set(pendingReceiptItems.map((item) => item.lineId)));
  }, [pendingReceiptOpen, pendingReceiptItems]);

  function toggleLineSelected(lineId: number) {
    setSelectedLineIds((prev) => {
      const next = new Set(prev);
      if (next.has(lineId)) next.delete(lineId);
      else next.add(lineId);
      return next;
    });
  }

  function toggleSelectAll() {
    setSelectedLineIds((prev) =>
      prev.size === pendingReceiptItems.length
        ? new Set()
        : new Set(pendingReceiptItems.map((item) => item.lineId)),
    );
  }

  function send() {
    if (!typedReference) {
      setToast({ type: 'error', message: 'Please enter a material reference.' });
      return;
    }
    if (!resolvedRef) {
      return;
    }

    const code = resolvedRef.material_code;

    const parsed = Number(quantity);
    if (!Number.isFinite(parsed) || parsed <= 0) {
      setToast({ type: 'error', message: `Enter a valid quantity for ${code}.` });
      return;
    }

    const payload: PreparationRequestCreate = {
      material_code: code,
      quantity: parsed,
      note: note.trim() === '' ? null : note.trim(),
    };

    if (pendingReceiptItems.length > 0) {
      setQueuedPayload(payload);
      setPendingReceiptOpen(true);
      return;
    }

    requestMutation.mutate(payload);
  }

  function continueSendIgnoringPending() {
    if (!queuedPayload) return;
    setPendingReceiptOpen(false);
    requestMutation.mutate(queuedPayload);
    setQueuedPayload(null);
  }

  return (
    <Stack spacing={3}>
      <Box>
        <Typography component="h1" variant="h4" sx={{ fontWeight: 700 }}>
          Preparation Demand
        </Typography>
      </Box>

      {toast && (
        <Alert severity={toast.type} onClose={() => setToast(null)}>
          {toast.message}
        </Alert>
      )}

      <Paper sx={{ p: 2 }}>
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={1.5} alignItems={{ md: 'center' }}>
          <Autocomplete
            sx={{ width: { xs: '100%', md: 720 } }}
            options={shownOptions}
            value={selectedRef}
            loading={isLoading}
            clearOnBlur={false}
            filterOptions={(x) => x}
            getOptionLabel={optionLabel}
            isOptionEqualToValue={(a, b) => a.material_code === b.material_code}
            onChange={(_, value) => {
              setSelectedRef(value);
              if (value) {
                setSearch(value.material_code);
              }
            }}
            inputValue={search}
            onInputChange={(_, value, reason) => {
              if (reason === 'reset' && selectedRef) {
                setSearch(selectedRef.material_code);
                return;
              }
              if (reason === 'reset' && !selectedRef && value === '' && search.trim() !== '') {
                return;
              }
              setSearch(value);
              if (selectedRef && value.trim() !== selectedRef.material_code) {
                setSelectedRef(null);
              }
            }}
            noOptionsText={
              search.trim() === ''
                ? 'No options'
                : 'No options'
            }
            renderOption={(props, option) => (
              <li {...props}>
                <Stack direction="row" spacing={1} alignItems="center" sx={{ width: '100%' }}>
                  <Typography variant="body2" sx={{ fontWeight: 600 }}>
                    {option.material_code}
                  </Typography>
                  {option.uom && option.uom.trim() !== '' && (
                    <Chip size="small" label={option.uom} variant="outlined" />
                  )}
                  {option.description && option.description.trim() !== '' && (
                    <Typography variant="caption" color="text.secondary" sx={{ ml: 'auto' }}>
                      {option.description}
                    </Typography>
                  )}
                </Stack>
              </li>
            )}
            renderInput={(params) => (
              <TextField
                {...params}
                size="small"
                label="Reference"
                placeholder="Start typing code or description"
                onBlur={() => {
                  const typed = search.trim();
                  if (typed === '') return;
                  const normalized = normalizeSearchTerm(typed);
                  const match = options.find(
                    (item) => item.material_code.toLowerCase() === normalized.toLowerCase(),
                  );
                  if (match) {
                    setSelectedRef(match);
                    setSearch(match.material_code);
                    return;
                  }
                  setSelectedRef(null);
                  setSearch('');
                }}
                InputProps={{
                  ...params.InputProps,
                  endAdornment: (
                    <>
                      {isLoading ? <CircularProgress color="inherit" size={18} /> : null}
                      {params.InputProps.endAdornment}
                    </>
                  ),
                }}
              />
            )}
          />

          <TextField
            size="small"
            type="number"
            label={selectedUom ? `Quantity (${selectedUom})` : 'Quantity'}
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
            inputProps={{ min: 0, step: 'any' }}
            sx={{ width: { xs: '100%', md: 180 } }}
          />

          <TextField
            size="small"
            label="Note (optional)"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            sx={{ width: { xs: '100%', md: 320 } }}
          />

          <Button
            variant="contained"
            onClick={send}
            disabled={requestMutation.isPending || !resolvedRef}
            sx={{ width: { xs: '100%', md: 'auto' }, minHeight: 40 }}
          >
            Send Demand
          </Button>
        </Stack>
      </Paper>

      <Paper>
        {isLoading ? (
          <Box sx={{ py: 5, textAlign: 'center' }}>
            <Typography color="text.secondary">Loading references...</Typography>
          </Box>
        ) : isError ? (
          <Box sx={{ p: 2 }}>
            <Alert severity="error">{apiErrorMessage(combinedError, 'Failed to load references.')}</Alert>
          </Box>
        ) : options.length === 0 ? (
          <Box sx={{ py: 5, textAlign: 'center' }}>
            <Typography color="text.secondary">No references to display.</Typography>
          </Box>
        ) : (
          <Stack spacing={1.2} sx={{ p: 2 }}>
            <Typography variant="body2" color="text.secondary">
              Quick references: showing first {Math.min(options.length, 24)} of {options.length}
            </Typography>
            <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
              {options.slice(0, 24).map((material) => (
                <Chip
                  key={material.material_code}
                  label={material.material_code}
                  onClick={() => {
                    setSelectedRef(material);
                    setSearch(material.material_code);
                  }}
                  color={selectedRef?.material_code === material.material_code ? 'primary' : 'default'}
                  variant={selectedRef?.material_code === material.material_code ? 'filled' : 'outlined'}
                />
              ))}
            </Stack>
          </Stack>
        )}
      </Paper>

      <Dialog
        open={pendingReceiptOpen}
        onClose={() => setPendingReceiptOpen(false)}
        fullWidth
        maxWidth="md"
        fullScreen={isMobile}
      >
        <DialogTitle>Pending receipts need attention</DialogTitle>
        <DialogContent>
          <DialogContentText sx={{ mb: 1.5 }}>
            Warehouse already completed some items, but they are not received yet. Please confirm receipt
            first, or ignore and continue.
          </DialogContentText>
          <Box sx={{ display: 'flex', alignItems: 'center', mb: 0.5 }}>
            <Checkbox
              size="small"
              checked={pendingReceiptItems.length > 0 && selectedLineIds.size === pendingReceiptItems.length}
              indeterminate={selectedLineIds.size > 0 && selectedLineIds.size < pendingReceiptItems.length}
              onChange={toggleSelectAll}
            />
            <Typography variant="body2">
              Select all ({selectedLineIds.size}/{pendingReceiptItems.length})
            </Typography>
          </Box>
          <Paper variant="outlined" sx={{ maxHeight: 320, overflowY: 'auto' }}>
            <Stack divider={<Divider flexItem />}>
              {pendingReceiptItems.map((item) => (
                <Box
                  key={item.lineId}
                  sx={{
                    px: 1.5,
                    py: 1,
                    display: 'flex',
                    alignItems: { xs: 'flex-start', sm: 'center' },
                    justifyContent: 'space-between',
                    gap: 1,
                    flexDirection: { xs: 'column', sm: 'row' },
                  }}
                >
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <Checkbox
                      size="small"
                      checked={selectedLineIds.has(item.lineId)}
                      onChange={() => toggleLineSelected(item.lineId)}
                    />
                    <Box>
                      <Typography variant="body2" fontWeight={600}>
                        {item.materialCode}
                      </Typography>
                      <Typography variant="caption" color="text.secondary" display="block">
                        Qty fed: {formatQty(item.qtyFed, item.uom)}
                      </Typography>
                      <Typography variant="caption" color="text.secondary" display="block">
                        WH done: {formatTimestampShort(item.whDoneAt)}
                      </Typography>
                    </Box>
                  </Box>
                  <Button
                    size="small"
                    variant="outlined"
                    color="success"
                    disabled={receiveMutation.isPending || bulkReceiveMutation.isPending}
                    onClick={() => receiveMutation.mutate(item.lineId)}
                  >
                    Confirm received
                  </Button>
                </Box>
              ))}
            </Stack>
          </Paper>
        </DialogContent>
        <DialogActions sx={{ flexWrap: 'wrap', gap: 1, flexDirection: { xs: 'column-reverse', sm: 'row' } }}>
          <Button onClick={() => setPendingReceiptOpen(false)} fullWidth={isMobile}>
            Cancel
          </Button>
          <Button
            variant="outlined"
            color="success"
            fullWidth={isMobile}
            disabled={selectedLineIds.size === 0 || bulkReceiveMutation.isPending}
            onClick={() => bulkReceiveMutation.mutate(Array.from(selectedLineIds))}
          >
            Confirm selected ({selectedLineIds.size})
          </Button>
          <Button
            variant="contained"
            fullWidth={isMobile}
            onClick={continueSendIgnoringPending}
            disabled={!queuedPayload}
          >
            Ignore and send
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  );
}

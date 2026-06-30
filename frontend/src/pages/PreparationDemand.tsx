import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Autocomplete,
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Paper,
  Stack,
  TextField,
  Typography,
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

  const [search, setSearch] = useState(() => loadDraft().search);
  const [selectedRef, setSelectedRef] = useState<MaterialReference | null>(null);
  const [quantity, setQuantity] = useState(() => loadDraft().quantity);
  const [note, setNote] = useState(() => loadDraft().note);
  const [toast, setToast] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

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

    requestMutation.mutate({
      material_code: code,
      quantity: parsed,
      note: note.trim() === '' ? null : note.trim(),
    });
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
    </Stack>
  );
}

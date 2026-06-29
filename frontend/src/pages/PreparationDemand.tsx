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
import type {
  MaterialReference,
  PreparationRequestCreate,
  ProductionRequest,
} from '../api/types';

function optionLabel(item: MaterialReference): string {
  if (item.description && item.description.trim() !== '') {
    return `${item.material_code} — ${item.description}`;
  }
  return item.material_code;
}

export function PreparationDemand() {
  const queryClient = useQueryClient();

  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [selectedRef, setSelectedRef] = useState<MaterialReference | null>(null);
  const [quantity, setQuantity] = useState('');
  const [note, setNote] = useState('');
  const [toast, setToast] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

  useEffect(() => {
    const id = window.setTimeout(() => setDebouncedSearch(search.trim()), 200);
    return () => window.clearTimeout(id);
  }, [search]);

  const referencesQuery = useQuery({
    queryKey: ['preparation-material-search', debouncedSearch],
    queryFn: async () => {
      const { data } = await apiClient.get<MaterialReference[]>('/requests/material-search', {
        params: {
          q: debouncedSearch,
          limit: debouncedSearch === '' ? 3000 : 600,
        },
      });
      return data;
    },
  });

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

  const options = useMemo(() => referencesQuery.data ?? [], [referencesQuery.data]);
  const shownOptions = useMemo(() => options.slice(0, 300), [options]);
  const selectedUom = selectedRef?.uom?.trim() ? selectedRef.uom : null;
  const typedReference = search.trim();

  function send() {
    const materialCode = selectedRef?.material_code ?? typedReference;
    if (!materialCode) {
      setToast({ type: 'error', message: 'Please select or type a material reference.' });
      return;
    }

    const parsed = Number(quantity);
    if (!Number.isFinite(parsed) || parsed <= 0) {
      setToast({ type: 'error', message: `Enter a valid quantity for ${materialCode}.` });
      return;
    }

    requestMutation.mutate({
      material_code: materialCode,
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
        <Typography color="text.secondary" sx={{ fontSize: 13, mt: 0.25 }}>
          Type a reference and pick from live suggestions to send demand in seconds.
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
            loading={referencesQuery.isLoading}
            clearOnBlur={false}
            filterOptions={(x) => x}
            getOptionLabel={optionLabel}
            isOptionEqualToValue={(a, b) => a.material_code === b.material_code}
            onChange={(_, value) => setSelectedRef(value)}
            inputValue={search}
            onInputChange={(_, value, reason) => {
              if (reason === 'reset' && !selectedRef && value === '' && search.trim() !== '') {
                return;
              }
              setSearch(value);
              if (selectedRef && value.trim() !== selectedRef.material_code) {
                setSelectedRef(null);
              }
            }}
            noOptionsText={search.trim() === '' ? 'No references available' : 'No matching references (you can still send typed code)'}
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
                InputProps={{
                  ...params.InputProps,
                  endAdornment: (
                    <>
                      {referencesQuery.isLoading ? <CircularProgress color="inherit" size={18} /> : null}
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
            disabled={requestMutation.isPending}
            sx={{ width: { xs: '100%', md: 'auto' }, minHeight: 40 }}
          >
            Send Demand
          </Button>
        </Stack>
      </Paper>

      <Paper>
        {referencesQuery.isLoading ? (
          <Box sx={{ py: 5, textAlign: 'center' }}>
            <Typography color="text.secondary">Searching references...</Typography>
          </Box>
        ) : referencesQuery.isError ? (
          <Box sx={{ p: 2 }}>
            <Alert severity="error">{apiErrorMessage(referencesQuery.error, 'Failed to search references.')}</Alert>
          </Box>
        ) : options.length === 0 ? (
          <Box sx={{ py: 5, textAlign: 'center' }}>
            <Typography color="text.secondary">No references found yet.</Typography>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.8 }}>
              References are loaded from materials, stock, plan, BOM, request history and feed history.
            </Typography>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
              If this is a fresh environment, upload at least one LT10 or weekly plan file first.
            </Typography>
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

            {selectedRef && (
              <Box sx={{ mt: 1 }}>
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  Selected: {selectedRef.material_code}
                </Typography>
                {selectedRef.description && selectedRef.description.trim() !== '' && (
                  <Typography variant="caption" color="text.secondary">
                    {selectedRef.description}
                  </Typography>
                )}
              </Box>
            )}
            {!selectedRef && typedReference !== '' && (
              <Box sx={{ mt: 1 }}>
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  Typed reference: {typedReference}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  This code will be sent even if suggestions are empty.
                </Typography>
              </Box>
            )}
          </Stack>
        )}
      </Paper>
    </Stack>
  );
}

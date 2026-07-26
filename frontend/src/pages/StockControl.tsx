import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Chip,
  CircularProgress,
  Divider,
  FormControl,
  FormControlLabel,
  InputLabel,
  MenuItem,
  Paper,
  Radio,
  RadioGroup,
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
import BlockIcon from '@mui/icons-material/Block';
import SpeedIcon from '@mui/icons-material/Speed';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import { useDebounce } from '../lib/useDebounce';
import type {
  MaterialSearchRow,
  RestrictionCreate,
  RestrictionTarget,
  RestrictionType,
  StockRestriction,
} from '../api/types';

const ALL_PNS = '__all__';

export function StockControl() {
  const queryClient = useQueryClient();
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);

  // Add-restriction form state.
  const [selected, setSelected] = useState<MaterialSearchRow | null>(null);
  const [searchInput, setSearchInput] = useState('');
  const debouncedSearchInput = useDebounce(searchInput, 300);
  const [pnChoice, setPnChoice] = useState<string>(ALL_PNS); // ALL_PNS or a PN id
  const [type, setType] = useState<RestrictionType>('BLOCK');
  const [capQty, setCapQty] = useState('');
  const [note, setNote] = useState('');

  const materialCode = selected?.material_code ?? null;

  const restrictionsQuery = useQuery({
    queryKey: ['stock-restrictions'],
    queryFn: async () => {
      const { data } = await apiClient.get<StockRestriction[]>('/stock-control/restrictions');
      return data;
    },
  });

  const searchQuery = useQuery({
    queryKey: ['stock-material-search', debouncedSearchInput],
    enabled: debouncedSearchInput.trim().length >= 1,
    queryFn: async () => {
      const { data } = await apiClient.get<MaterialSearchRow[]>('/stock-control/material-search', {
        params: { q: debouncedSearchInput.trim() },
      });
      return data;
    },
  });

  const targetsQuery = useQuery({
    queryKey: ['stock-material-targets', materialCode],
    enabled: materialCode !== null,
    queryFn: async () => {
      const { data } = await apiClient.get<RestrictionTarget>('/stock-control/material-targets', {
        params: { material_code: materialCode },
      });
      return data;
    },
  });

  const addMutation = useMutation({
    mutationFn: async (payload: RestrictionCreate) => {
      const { data } = await apiClient.post<StockRestriction[]>(
        '/stock-control/restrictions',
        payload,
      );
      return data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(['stock-restrictions'], data);
      setToast({ msg: 'Restriction saved.', severity: 'success' });
      setSelected(null);
      setSearchInput('');
      setPnChoice(ALL_PNS);
      setType('BLOCK');
      setCapQty('');
      setNote('');
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to save restriction.'), severity: 'error' }),
  });

  const removeMutation = useMutation({
    mutationFn: async (vars: { material_code: string; part_number_id: number | null }) => {
      const { data } = await apiClient.post<StockRestriction[]>(
        '/stock-control/restrictions/remove',
        vars,
      );
      return data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(['stock-restrictions'], data);
      setToast({ msg: 'Restriction lifted.', severity: 'success' });
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to lift restriction.'), severity: 'error' }),
  });

  const restrictions = restrictionsQuery.data ?? [];

  const capError = useMemo(() => {
    if (type !== 'CAP') return null;
    if (capQty.trim() === '') return 'Required';
    const n = Number(capQty);
    if (Number.isNaN(n) || n < 0) return 'Must be ≥ 0';
    return null;
  }, [type, capQty]);

  const canSave =
    materialCode !== null && (type === 'BLOCK' || capError === null) && !addMutation.isPending;

  function handleSave() {
    if (materialCode === null) return;
    addMutation.mutate({
      material_code: materialCode,
      part_number_id: pnChoice === ALL_PNS ? null : Number(pnChoice),
      restriction_type: type,
      cap_qty: type === 'CAP' ? Number(capQty) : null,
      comment: note.trim() === '' ? null : note.trim(),
    });
  }

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5" gutterBottom>
          Stock Control
        </Typography>
        <Typography color="text.secondary">
          Block a material so users can't request it, or cap weekly consumption. CAP uses fed
          quantity as the hard limiter and also shows pending requested quantity.
        </Typography>
      </Box>

      {/* Add restriction */}
      <Paper sx={{ p: { xs: 2, sm: 3 } }}>
        <Typography variant="subtitle1" fontWeight={600} gutterBottom>
          Add a restriction
        </Typography>
        <Stack spacing={2}>
          <Autocomplete<MaterialSearchRow>
            options={searchQuery.data ?? []}
            value={selected}
            onChange={(_e, value) => {
              setSelected(value);
              setPnChoice(ALL_PNS);
            }}
            onInputChange={(_e, value) => setSearchInput(value)}
            loading={searchQuery.isLoading}
            isOptionEqualToValue={(o, v) => o.material_code === v.material_code}
            getOptionLabel={(o) =>
              o.description ? `${o.material_code} — ${o.description}` : o.material_code
            }
            filterOptions={(x) => x}
            noOptionsText={
              searchInput.trim().length < 1 ? 'Type to search materials…' : 'No materials found'
            }
            renderInput={(params) => (
              <TextField {...params} label="Material" placeholder="Code or description" />
            )}
          />

          <FormControl fullWidth disabled={materialCode === null || targetsQuery.isLoading}>
            <InputLabel id="pn-label">Applies to</InputLabel>
            <Select
              labelId="pn-label"
              label="Applies to"
              value={pnChoice}
              onChange={(e) => setPnChoice(e.target.value)}
            >
              <MenuItem value={ALL_PNS}>All PNs that use this material</MenuItem>
              {(targetsQuery.data?.part_numbers ?? []).map((pn) => (
                <MenuItem key={pn.part_number_id} value={String(pn.part_number_id)}>
                  {pn.part_number} — {pn.production_line}
                </MenuItem>
              ))}
            </Select>
          </FormControl>

          <FormControl>
            <RadioGroup
              row
              value={type}
              onChange={(e) => setType(e.target.value as RestrictionType)}
            >
              <FormControlLabel value="BLOCK" control={<Radio />} label="Block completely" />
              <FormControlLabel value="CAP" control={<Radio />} label="Max qty / week" />
            </RadioGroup>
          </FormControl>

          {type === 'CAP' && (
            <TextField
              label="Max quantity per week"
              type="number"
              value={capQty}
              onChange={(e) => setCapQty(e.target.value)}
              error={capError !== null}
              helperText={capError ?? ' '}
              inputProps={{ min: 0, step: 'any' }}
              sx={{ maxWidth: { sm: 260 } }}
            />
          )}

          <TextField
            label="Procurement note (shown to requester)"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            multiline
            minRows={2}
            placeholder="Example: Over in WIP, please consume existing stock first. New stock expected on 14/08/2026."
          />

          <Box>
            <Button
              variant="contained"
              startIcon={type === 'BLOCK' ? <BlockIcon /> : <SpeedIcon />}
              disabled={!canSave}
              onClick={handleSave}
              fullWidth={false}
              sx={{ width: { xs: '100%', sm: 'auto' } }}
            >
              Save restriction
            </Button>
          </Box>
        </Stack>
      </Paper>

      {/* Active restrictions */}
      <Paper>
        <Box sx={{ p: 2 }}>
          <Typography variant="subtitle1" fontWeight={600}>
            Active restrictions
          </Typography>
        </Box>
        <Divider />
        {restrictionsQuery.isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
            <CircularProgress />
          </Box>
        ) : restrictionsQuery.isError ? (
          <Alert severity="error" sx={{ m: 2 }}>
            {apiErrorMessage(restrictionsQuery.error, 'Failed to load restrictions.')}
          </Alert>
        ) : restrictions.length === 0 ? (
          <Box sx={{ py: 5, textAlign: 'center' }}>
            <Typography color="text.secondary">No restrictions — everything is requestable.</Typography>
          </Box>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Material</TableCell>
                  <TableCell>Applies to</TableCell>
                  <TableCell>Type</TableCell>
                  <TableCell align="right">Action</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {restrictions.map((r) => (
                  <TableRow
                    key={`${r.material_code}-${r.part_number_id ?? 'all'}-${r.restriction_type}`}
                    hover
                    sx={{
                      bgcolor:
                        r.restriction_type === 'BLOCK' ? 'error.light' : 'warning.light',
                    }}
                  >
                    <TableCell>
                      <Typography variant="body2" fontWeight={600}>
                        {r.material_code}
                      </Typography>
                      {r.material_desc && (
                        <Typography variant="caption" color="text.secondary">
                          {r.material_desc}
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell>{r.scope_label}</TableCell>
                    <TableCell>
                      {r.restriction_type === 'BLOCK' ? (
                        <Stack spacing={0.5} alignItems="flex-start">
                          <Chip size="small" color="error" icon={<BlockIcon />} label="Blocked" />
                          {r.comment && (
                            <Typography variant="caption" color="text.secondary">
                              {r.comment}
                            </Typography>
                          )}
                        </Stack>
                      ) : (
                        <Stack spacing={0.5} alignItems="flex-start">
                          <Chip
                            size="small"
                            color="warning"
                            icon={<SpeedIcon />}
                            label={`Max ${r.cap_qty ?? 0}/week · fed ${r.qty_weekly_fed} · pending ${r.qty_weekly_pending}`}
                          />
                          {r.comment && (
                            <Typography variant="caption" color="text.secondary">
                              {r.comment}
                            </Typography>
                          )}
                        </Stack>
                      )}
                    </TableCell>
                    <TableCell align="right">
                      <Button
                        size="small"
                        color="inherit"
                        startIcon={<DeleteOutlineIcon />}
                        disabled={removeMutation.isPending}
                        onClick={() =>
                          removeMutation.mutate({
                            material_code: r.material_code,
                            part_number_id: r.part_number_id,
                          })
                        }
                      >
                        Remove
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </Paper>

      <Snackbar
        open={toast !== null}
        autoHideDuration={5000}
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

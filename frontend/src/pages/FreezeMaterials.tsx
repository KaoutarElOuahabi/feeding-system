import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Chip,
  CircularProgress,
  Paper,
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
import AcUnitIcon from '@mui/icons-material/AcUnit';
import LockOpenIcon from '@mui/icons-material/LockOpen';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { MaterialFreezeSet, MaterialSearchRow, MaterialUsage } from '../api/types';

export function FreezeMaterials() {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<MaterialSearchRow | null>(null);
  const [searchInput, setSearchInput] = useState('');
  const [comment, setComment] = useState('');
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);

  const materialCode = selected?.material_code ?? null;

  // Server-side search over RM materials (those used in some BOM).
  const searchQuery = useQuery({
    queryKey: ['material-search', searchInput],
    enabled: searchInput.trim().length >= 1,
    queryFn: async () => {
      const { data } = await apiClient.get<MaterialSearchRow[]>('/control/material-search', {
        params: { q: searchInput.trim() },
      });
      return data;
    },
  });

  const usageQuery = useQuery({
    queryKey: ['material-usage', materialCode],
    enabled: materialCode !== null,
    queryFn: async () => {
      const { data } = await apiClient.get<MaterialUsage>('/control/material-usage', {
        params: { material_code: materialCode },
      });
      return data;
    },
  });

  const freezeMutation = useMutation({
    mutationFn: async (vars: MaterialFreezeSet) => {
      const { data } = await apiClient.post<MaterialUsage>('/control/material-freeze', vars);
      return data;
    },
    onSuccess: (data, vars) => {
      // The response IS the refreshed usage — drop it straight into the cache.
      queryClient.setQueryData(['material-usage', data.material_code], data);
      const scope = vars.part_number_id == null ? 'everywhere' : 'on that part number';
      setToast({
        msg: vars.frozen
          ? `${data.material_code} frozen ${scope} — blocked from team leaders.`
          : `${data.material_code} unfrozen ${scope} — requestable again.`,
        severity: 'success',
      });
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to update freeze.'), severity: 'error' }),
  });

  const usage = useMemo(() => usageQuery.data?.usage ?? [], [usageQuery.data]);
  const frozenCount = useMemo(() => usage.filter((u) => u.frozen).length, [usage]);
  const anyUnfrozen = usage.some((u) => !u.frozen);

  function applyFreeze(frozen: boolean, partNumberId?: number) {
    if (materialCode === null) return;
    freezeMutation.mutate({
      material_code: materialCode,
      frozen,
      part_number_id: partNumberId ?? null,
      comment: comment.trim() || null,
    });
  }

  const everywhereBusy = freezeMutation.isPending && freezeMutation.variables?.part_number_id == null;

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5" gutterBottom>
          Freeze Materials
        </Typography>
        <Typography color="text.secondary">
          Pick a raw material to see every line and part number that uses it. Freeze it everywhere,
          or on a single part number — a frozen material can't be requested by team leaders. Applies
          to the current week.
        </Typography>
      </Box>

      <Paper sx={{ p: 3 }}>
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }}>
          <Autocomplete<MaterialSearchRow>
            sx={{ flexGrow: 1, minWidth: 280 }}
            options={searchQuery.data ?? []}
            value={selected}
            onChange={(_e, value) => setSelected(value)}
            onInputChange={(_e, value) => setSearchInput(value)}
            loading={searchQuery.isLoading}
            isOptionEqualToValue={(o, v) => o.material_code === v.material_code}
            getOptionLabel={(o) =>
              o.description ? `${o.material_code} — ${o.description}` : o.material_code
            }
            filterOptions={(x) => x} // server already filtered
            noOptionsText={
              searchInput.trim().length < 1 ? 'Type to search materials…' : 'No materials found'
            }
            renderInput={(params) => (
              <TextField {...params} label="Material (raw material)" placeholder="Code or description" />
            )}
          />
          <TextField
            label="Comment (optional)"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            size="small"
            sx={{ minWidth: 220 }}
          />
        </Stack>
      </Paper>

      {usageQuery.isError && (
        <Alert severity="error">
          {apiErrorMessage(usageQuery.error, 'Failed to load material usage.')}
        </Alert>
      )}

      {materialCode !== null && (
        <Paper>
          <Box
            sx={{
              p: 2,
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              gap: 2,
              justifyContent: 'space-between',
            }}
          >
            <Stack direction="row" spacing={1.5} alignItems="center">
              <Typography variant="subtitle1" fontWeight={700}>
                {usageQuery.data?.material_code}
              </Typography>
              {usageQuery.data?.description && (
                <Typography variant="body2" color="text.secondary">
                  {usageQuery.data.description}
                </Typography>
              )}
              <Chip
                size="small"
                color="primary"
                variant="outlined"
                icon={<AcUnitIcon />}
                label={`${frozenCount} / ${usage.length} frozen`}
              />
            </Stack>
            <Stack direction="row" spacing={1}>
              <Button
                variant="contained"
                color="primary"
                startIcon={<AcUnitIcon />}
                disabled={!anyUnfrozen || everywhereBusy}
                onClick={() => applyFreeze(true)}
              >
                Freeze everywhere
              </Button>
              <Button
                variant="outlined"
                startIcon={<LockOpenIcon />}
                disabled={frozenCount === 0 || everywhereBusy}
                onClick={() => applyFreeze(false)}
              >
                Unfreeze everywhere
              </Button>
            </Stack>
          </Box>

          {usageQuery.isLoading ? (
            <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
              <CircularProgress />
            </Box>
          ) : usage.length === 0 ? (
            <Box sx={{ py: 6, textAlign: 'center' }}>
              <Typography color="text.secondary">
                No part numbers use this material.
              </Typography>
            </Box>
          ) : (
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Line</TableCell>
                    <TableCell>Part number</TableCell>
                    <TableCell align="right">Qty / unit</TableCell>
                    <TableCell>Status</TableCell>
                    <TableCell align="right">Action</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {usage.map((row) => {
                    const busy =
                      freezeMutation.isPending &&
                      freezeMutation.variables?.part_number_id === row.part_number_id;
                    return (
                      <TableRow
                        key={`${row.part_number_id}`}
                        hover
                        sx={row.frozen ? { bgcolor: 'action.hover' } : undefined}
                      >
                        <TableCell>{row.production_line}</TableCell>
                        <TableCell>{row.part_number}</TableCell>
                        <TableCell align="right">{row.qty_per_unit ?? '—'}</TableCell>
                        <TableCell>
                          {row.frozen ? (
                            <Chip size="small" color="primary" icon={<AcUnitIcon />} label="Frozen" />
                          ) : (
                            <Chip size="small" variant="outlined" label="Requestable" />
                          )}
                        </TableCell>
                        <TableCell align="right">
                          {row.frozen ? (
                            <Tooltip title="Make requestable again on this PN">
                              <Button
                                size="small"
                                variant="outlined"
                                startIcon={<LockOpenIcon />}
                                disabled={busy}
                                onClick={() => applyFreeze(false, row.part_number_id)}
                              >
                                Unfreeze
                              </Button>
                            </Tooltip>
                          ) : (
                            <Tooltip title="Block from team leaders on this PN">
                              <Button
                                size="small"
                                variant="contained"
                                color="primary"
                                startIcon={<AcUnitIcon />}
                                disabled={busy}
                                onClick={() => applyFreeze(true, row.part_number_id)}
                              >
                                Freeze
                              </Button>
                            </Tooltip>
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
      )}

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

import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  InputAdornment,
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
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
} from '@mui/material';
import type { ChipProps } from '@mui/material';
import SearchIcon from '@mui/icons-material/Search';
import BlockIcon from '@mui/icons-material/Block';
import LockOpenIcon from '@mui/icons-material/LockOpen';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { ControlFlag, ControlMaterialRow } from '../api/types';

type FlagFilter = 'ALL' | ControlFlag;

const FLAG_FILTERS: { value: FlagFilter; label: string }[] = [
  { value: 'ALL', label: 'All' },
  { value: 'OVER', label: 'Over plan' },
  { value: 'AT_LIMIT', label: 'At limit' },
  { value: 'NEAR', label: 'Near limit' },
];

const FLAG_LABEL: Record<ControlFlag, string> = {
  OVER: 'Over plan',
  AT_LIMIT: 'At limit',
  NEAR: 'Near limit',
};

const FLAG_COLOR: Record<ControlFlag, ChipProps['color']> = {
  OVER: 'error',
  AT_LIMIT: 'warning',
  NEAR: 'info',
};

export function ControlList() {
  const queryClient = useQueryClient();
  const [flagFilter, setFlagFilter] = useState<FlagFilter>('ALL');
  const [search, setSearch] = useState('');
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);

  const controlQuery = useQuery({
    queryKey: ['control-materials'],
    refetchInterval: 10000,
    queryFn: async () => {
      const { data } = await apiClient.get<ControlMaterialRow[]>('/control/materials');
      return data;
    },
  });

  const freezeMutation = useMutation({
    mutationFn: async (vars: { part_number_id: number; material_code: string; frozen: boolean }) => {
      const { data } = await apiClient.post<ControlMaterialRow>('/control/freeze', vars);
      return data;
    },
    onSuccess: (row) => {
      setToast({
        msg: row.frozen
          ? `${row.material_code} restricted — blocked for team leaders.`
          : `${row.material_code} released — requestable again.`,
        severity: 'success',
      });
      queryClient.invalidateQueries({ queryKey: ['control-materials'] });
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to update restriction.'), severity: 'error' }),
  });

  const rows = useMemo(() => {
    let all = controlQuery.data ?? [];
    if (flagFilter !== 'ALL') all = all.filter((r) => r.flag === flagFilter);
    const term = search.trim().toLowerCase();
    if (term !== '') {
      all = all.filter((r) =>
        `${r.material_code} ${r.material_desc ?? ''} ${r.part_number} ${r.production_line}`
          .toLowerCase()
          .includes(term),
      );
    }
    return all;
  }, [controlQuery.data, flagFilter, search]);

  const counts = useMemo(() => {
    const all = controlQuery.data ?? [];
    return {
      over: all.filter((r) => r.flag === 'OVER').length,
      frozen: all.filter((r) => r.frozen).length,
    };
  }, [controlQuery.data]);

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h1" gutterBottom>
          Control / Restriction List
        </Typography>
        <Typography color="text.secondary">
          Materials at, near, or over their weekly plan. An over-plan material stays requestable but
          is flagged here (the consumption KPI). Restrict to block it from team leaders entirely;
          release to make it requestable again.
        </Typography>
      </Box>

      <Paper sx={{ p: 2 }}>
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }}>
          <ToggleButtonGroup
            size="small"
            exclusive
            value={flagFilter}
            onChange={(_e, value: FlagFilter | null) => value && setFlagFilter(value)}
          >
            {FLAG_FILTERS.map((f) => (
              <ToggleButton key={f.value} value={f.value}>
                {f.label}
              </ToggleButton>
            ))}
          </ToggleButtonGroup>
          <Chip color="error" variant="outlined" label={`${counts.over} over plan`} />
          <Chip
            color="primary"
            variant="outlined"
            icon={<BlockIcon />}
            label={`${counts.frozen} restricted`}
          />
          <TextField
            placeholder="Search material, part number, line…"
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

      {controlQuery.isError && (
        <Alert severity="error">
          {apiErrorMessage(controlQuery.error, 'Failed to load the control list.')}
        </Alert>
      )}

      <Paper>
        {controlQuery.isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
            <CircularProgress />
          </Box>
        ) : rows.length === 0 ? (
          <Box sx={{ py: 6, textAlign: 'center' }}>
            <Typography color="text.secondary">
              Nothing at, near, or over the weekly plan right now.
            </Typography>
          </Box>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Material</TableCell>
                  <TableCell>Line / PN</TableCell>
                  <TableCell align="right">Weekly Plan</TableCell>
                  <TableCell align="right">Used</TableCell>
                  <TableCell align="right">Fed</TableCell>
                  <TableCell align="right">Remaining</TableCell>
                  <TableCell>Status</TableCell>
                  <TableCell align="right">Action</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((row) => {
                  const uom = row.uom ?? '';
                  const key = `${row.part_number_id}-${row.material_code}`;
                  const busy =
                    freezeMutation.isPending &&
                    freezeMutation.variables?.part_number_id === row.part_number_id &&
                    freezeMutation.variables?.material_code === row.material_code;
                  return (
                    <TableRow key={key} hover sx={row.frozen ? { bgcolor: 'action.hover' } : undefined}>
                      <TableCell>
                        <Typography variant="body2" fontWeight={600}>
                          {row.material_code}
                        </Typography>
                        {row.material_desc && (
                          <Typography variant="caption" color="text.secondary">
                            {row.material_desc}
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell>
                        <Typography variant="body2">{row.production_line}</Typography>
                        <Typography variant="caption" color="text.secondary">
                          {row.part_number}
                        </Typography>
                      </TableCell>
                      <TableCell align="right">
                        {row.qty_weekly_total} {uom}
                        {row.manual_adjustment !== 0 && (
                          <Typography variant="caption" color="text.secondary" display="block">
                            adj {row.manual_adjustment > 0 ? '+' : ''}
                            {row.manual_adjustment}
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell align="right">
                        {row.qty_weekly_used} {uom}
                      </TableCell>
                      <TableCell align="right">
                        {row.qty_weekly_fed} {uom}
                      </TableCell>
                      <TableCell align="right">
                        {row.qty_weekly_remaining} {uom}
                      </TableCell>
                      <TableCell>
                        <Stack spacing={0.5} alignItems="flex-start">
                          <Chip size="small" color={FLAG_COLOR[row.flag]} label={FLAG_LABEL[row.flag]} />
                          {row.frozen && (
                            <Chip
                              size="small"
                              color="primary"
                              icon={<BlockIcon />}
                              label="Restricted"
                            />
                          )}
                        </Stack>
                      </TableCell>
                      <TableCell align="right">
                        {row.frozen ? (
                          <Tooltip title="Release for requests">
                            <Button
                              size="small"
                              variant="outlined"
                              startIcon={<LockOpenIcon />}
                              disabled={busy}
                              onClick={() =>
                                freezeMutation.mutate({
                                  part_number_id: row.part_number_id,
                                  material_code: row.material_code,
                                  frozen: false,
                                })
                              }
                            >
                              Release
                            </Button>
                          </Tooltip>
                        ) : (
                          <Tooltip title="Restrict for team leaders">
                            <Button
                              size="small"
                              variant="contained"
                              color="primary"
                              startIcon={<BlockIcon />}
                              disabled={busy}
                              onClick={() =>
                                freezeMutation.mutate({
                                  part_number_id: row.part_number_id,
                                  material_code: row.material_code,
                                  frozen: true,
                                })
                              }
                            >
                              Restrict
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

import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Divider,
  FormControl,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Snackbar,
  Stack,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material';
import type { SelectChangeEvent } from '@mui/material';
import AddCircleOutlineIcon from '@mui/icons-material/AddCircleOutline';
import BlockIcon from '@mui/icons-material/Block';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import PlaylistAddIcon from '@mui/icons-material/PlaylistAdd';
import SendIcon from '@mui/icons-material/Send';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type {
  DailyPlanItem,
  MaterialStock,
  PartNumber,
  ProductionLine,
  ProductionRequest,
  RequestCreate,
} from '../api/types';

// Stock below this (but above zero) is flagged "low" (amber).
const LOW_STOCK_THRESHOLD = 10;

type StockLevel = 'zero' | 'low' | 'ok';

function stockLevel(qty: number): StockLevel {
  if (qty <= 0) return 'zero';
  if (qty < LOW_STOCK_THRESHOLD) return 'low';
  return 'ok';
}

const STOCK_COLOR: Record<StockLevel, string> = {
  zero: '#D32F2F', // red
  low: '#ED6C02', // amber
  ok: '#1D9E75', // green
};

const STOCK_LABEL: Record<StockLevel, string> = {
  zero: 'Out of stock',
  low: 'Low stock',
  ok: 'In stock',
};

interface SelectedMaterial {
  material_code: string;
  description: string | null;
  qty_in_stock: number;
  quantity: string; // kept as string so the input can be edited freely
}

function StockDot({ level }: { level: StockLevel }) {
  return (
    <Tooltip title={STOCK_LABEL[level]}>
      <Box
        component="span"
        sx={{
          display: 'inline-block',
          width: 12,
          height: 12,
          borderRadius: '50%',
          flexShrink: 0,
          bgcolor: STOCK_COLOR[level],
        }}
      />
    </Tooltip>
  );
}

/** A material row in the left (available) panel — added via the Add button. */
function AvailableMaterialCard({
  material,
  plan,
  limitReached,
  added,
  onAdd,
}: {
  material: MaterialStock;
  plan: DailyPlanItem | undefined;
  limitReached: boolean;
  added: boolean;
  onAdd: () => void;
}) {
  const disabled = added || limitReached;
  const level = stockLevel(material.qty_in_stock);

  return (
    <Paper
      variant="outlined"
      sx={{
        p: 1.5,
        display: 'flex',
        alignItems: 'center',
        gap: 1.5,
        opacity: disabled ? 0.6 : 1,
        bgcolor: disabled ? 'action.hover' : 'background.paper',
      }}
    >
      {limitReached ? (
        <Chip
          icon={<BlockIcon />}
          label="Daily limit reached"
          size="small"
          color="error"
          variant="outlined"
        />
      ) : (
        <StockDot level={level} />
      )}
      <Box sx={{ flexGrow: 1, minWidth: 0 }}>
        <Typography variant="body2" fontWeight={600} noWrap>
          {material.material_code}
        </Typography>
        <Typography variant="caption" color="text.secondary" noWrap display="block">
          {material.description ?? '—'}
        </Typography>
        <Typography variant="caption" sx={{ color: STOCK_COLOR[level] }}>
          Stock: {material.qty_in_stock}
        </Typography>
        {plan ? (
          <Typography variant="caption" color="text.secondary" display="block">
            Today — needed {plan.qty_needed_today} · requested {plan.qty_requested_today} ·{' '}
            <Box
              component="span"
              sx={{ fontWeight: 600, color: limitReached ? 'error.main' : 'text.primary' }}
            >
              remaining {plan.qty_remaining}
            </Box>
          </Typography>
        ) : (
          <Typography variant="caption" color="text.disabled" display="block">
            Not in today&apos;s plan
          </Typography>
        )}
      </Box>
      <Button
        variant={added ? 'outlined' : 'contained'}
        size="small"
        startIcon={<AddCircleOutlineIcon />}
        onClick={onAdd}
        disabled={disabled}
        sx={{ flexShrink: 0, minWidth: 96 }}
      >
        {added ? 'Added' : 'Add'}
      </Button>
    </Paper>
  );
}

export function ProductionNew() {
  const queryClient = useQueryClient();

  const [lineId, setLineId] = useState<number | ''>('');
  const [partId, setPartId] = useState<number | ''>('');
  const [selected, setSelected] = useState<SelectedMaterial[]>([]);
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);

  // ---- Queries ----
  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  const partsQuery = useQuery({
    queryKey: ['part-numbers', lineId],
    enabled: lineId !== '',
    queryFn: async () => {
      const { data } = await apiClient.get<PartNumber[]>('/part-numbers', {
        params: { line_id: lineId },
      });
      return data;
    },
  });

  const materialsQuery = useQuery({
    queryKey: ['materials', partId],
    enabled: partId !== '',
    queryFn: async () => {
      const { data } = await apiClient.get<MaterialStock[]>('/materials', {
        params: { part_number_id: partId },
      });
      return data;
    },
  });

  // Today's plan is per line+material, so it keys off the line (not the part).
  const dailyPlanQuery = useQuery({
    queryKey: ['daily-plan', lineId],
    enabled: lineId !== '',
    queryFn: async () => {
      const { data } = await apiClient.get<DailyPlanItem[]>('/daily-plan/today', {
        params: { line_id: lineId },
      });
      return data;
    },
  });

  const planByCode = useMemo(() => {
    const map = new Map<string, DailyPlanItem>();
    for (const item of dailyPlanQuery.data ?? []) {
      map.set(item.material_code, item);
    }
    return map;
  }, [dailyPlanQuery.data]);

  // A material is capped only if it is in today's plan AND has nothing left.
  const limitReachedCodes = useMemo(() => {
    const set = new Set<string>();
    for (const item of dailyPlanQuery.data ?? []) {
      if (item.qty_remaining <= 0) set.add(item.material_code);
    }
    return set;
  }, [dailyPlanQuery.data]);

  // ---- Mutation ----
  const createMutation = useMutation({
    mutationFn: async (payload: RequestCreate) => {
      const { data } = await apiClient.post<ProductionRequest>('/requests', payload);
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Request sent to the warehouse.', severity: 'success' });
      resetForm();
      queryClient.invalidateQueries({ queryKey: ['my-requests'] });
      // Requested-so-far / remaining changed for this line's plan.
      queryClient.invalidateQueries({ queryKey: ['daily-plan'] });
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to send request.'), severity: 'error' });
    },
  });

  const selectedCodes = useMemo(
    () => new Set(selected.map((s) => s.material_code)),
    [selected],
  );

  // ---- Handlers ----
  function resetForm() {
    setLineId('');
    setPartId('');
    setSelected([]);
  }

  function handleLineChange(event: SelectChangeEvent<number>) {
    setLineId(event.target.value as number);
    setPartId('');
    setSelected([]);
  }

  function handlePartChange(event: SelectChangeEvent<number>) {
    setPartId(event.target.value as number);
    setSelected([]);
  }

  /** Add a single material with a sensible default quantity. */
  function addMaterial(material: MaterialStock) {
    // Never add a material that has hit its daily limit.
    if (limitReachedCodes.has(material.material_code)) return;
    setSelected((prev) =>
      prev.some((s) => s.material_code === material.material_code)
        ? prev
        : [
            ...prev,
            {
              material_code: material.material_code,
              description: material.description,
              qty_in_stock: material.qty_in_stock,
              quantity: '1',
            },
          ],
    );
  }

  /**
   * Add every material for the selected part number at once, with empty
   * quantity fields ready to fill. Skips materials already added and any that
   * have hit their daily limit. Existing rows keep their entered quantity.
   */
  function feedAll() {
    const materials = materialsQuery.data ?? [];
    setSelected((prev) => {
      const existing = new Set(prev.map((s) => s.material_code));
      const additions = materials
        .filter(
          (m) => !existing.has(m.material_code) && !limitReachedCodes.has(m.material_code),
        )
        .map((m) => ({
          material_code: m.material_code,
          description: m.description,
          qty_in_stock: m.qty_in_stock,
          quantity: '', // ready to fill
        }));
      return [...prev, ...additions];
    });
  }

  function removeMaterial(code: string) {
    setSelected((prev) => prev.filter((s) => s.material_code !== code));
  }

  function updateQuantity(code: string, quantity: string) {
    setSelected((prev) =>
      prev.map((s) => (s.material_code === code ? { ...s, quantity } : s)),
    );
  }

  // How many materials Feed all would still add (not yet added, not capped).
  const feedableCount = useMemo(() => {
    const materials = materialsQuery.data ?? [];
    return materials.filter(
      (m) => !selectedCodes.has(m.material_code) && !limitReachedCodes.has(m.material_code),
    ).length;
  }, [materialsQuery.data, selectedCodes, limitReachedCodes]);

  // ---- Validation ----
  function quantityError(value: string): string | null {
    if (value.trim() === '') return 'Required';
    const num = Number(value);
    if (Number.isNaN(num)) return 'Not a number';
    if (num <= 0) return 'Must be > 0';
    return null;
  }

  const hasInvalidQuantity = selected.some((s) => quantityError(s.quantity) !== null);
  const canSend =
    lineId !== '' &&
    partId !== '' &&
    selected.length > 0 &&
    !hasInvalidQuantity &&
    !createMutation.isPending;

  function handleSend() {
    if (lineId === '' || partId === '') return;
    createMutation.mutate({
      production_line_id: lineId,
      part_number_id: partId,
      lines: selected.map((s) => ({
        material_code: s.material_code,
        quantity: Number(s.quantity),
      })),
    });
  }

  return (
    <>
      <Stack spacing={3}>
        <Box>
          <Typography variant="h5" gutterBottom>
            New Request
          </Typography>
          <Typography color="text.secondary">
            Pick a production line and part number, add the materials you need, set quantities, and
            send.
          </Typography>
        </Box>

        {/* Selectors */}
        <Paper sx={{ p: 3 }}>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
            <FormControl fullWidth error={linesQuery.isError}>
              <InputLabel id="line-label">Production line</InputLabel>
              <Select<number>
                labelId="line-label"
                label="Production line"
                value={lineId === '' ? ('' as unknown as number) : lineId}
                onChange={handleLineChange}
                disabled={linesQuery.isLoading}
              >
                {linesQuery.data?.map((line) => (
                  <MenuItem key={line.id} value={line.id}>
                    {line.name}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            <FormControl fullWidth disabled={lineId === '' || partsQuery.isLoading}>
              <InputLabel id="part-label">Part number</InputLabel>
              <Select<number>
                labelId="part-label"
                label="Part number"
                value={partId === '' ? ('' as unknown as number) : partId}
                onChange={handlePartChange}
              >
                {partsQuery.data?.map((part) => (
                  <MenuItem key={part.id} value={part.id}>
                    {part.part_number}
                    {part.description ? ` — ${part.description}` : ''}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          </Stack>

          {linesQuery.isError && (
            <Alert severity="error" sx={{ mt: 2 }}>
              {apiErrorMessage(linesQuery.error, 'Failed to load production lines.')}
            </Alert>
          )}
          {partsQuery.isError && (
            <Alert severity="error" sx={{ mt: 2 }}>
              {apiErrorMessage(partsQuery.error, 'Failed to load part numbers.')}
            </Alert>
          )}
        </Paper>

        {/* Two-panel material picker */}
        <Box
          sx={{
            display: 'grid',
            gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
            gap: 3,
            alignItems: 'start',
          }}
        >
          {/* Left: available BOM materials */}
          <Paper sx={{ p: 2 }}>
            <Box
              sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}
            >
              <Typography variant="subtitle1" fontWeight={600}>
                Materials
              </Typography>
              <Button
                size="small"
                variant="outlined"
                startIcon={<PlaylistAddIcon />}
                onClick={feedAll}
                disabled={partId === '' || feedableCount === 0}
              >
                Feed all
              </Button>
            </Box>
            <Divider sx={{ mb: 2 }} />

            {dailyPlanQuery.isError && (
              <Alert severity="warning" sx={{ mb: 2 }}>
                {apiErrorMessage(
                  dailyPlanQuery.error,
                  "Could not load today's plan; daily limits are not shown.",
                )}
              </Alert>
            )}

            {partId === '' ? (
              <Typography color="text.secondary" variant="body2">
                Select a part number to see its materials.
              </Typography>
            ) : materialsQuery.isLoading ? (
              <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
                <CircularProgress />
              </Box>
            ) : materialsQuery.isError ? (
              <Alert severity="error">
                {apiErrorMessage(materialsQuery.error, 'Failed to load materials.')}
              </Alert>
            ) : materialsQuery.data && materialsQuery.data.length > 0 ? (
              <Stack spacing={1}>
                {materialsQuery.data.map((material) => (
                  <AvailableMaterialCard
                    key={material.material_code}
                    material={material}
                    plan={planByCode.get(material.material_code)}
                    limitReached={limitReachedCodes.has(material.material_code)}
                    added={selectedCodes.has(material.material_code)}
                    onAdd={() => addMaterial(material)}
                  />
                ))}
              </Stack>
            ) : (
              <Typography color="text.secondary" variant="body2">
                No materials found for this part number.
              </Typography>
            )}
          </Paper>

          {/* Right: request materials */}
          <Paper sx={{ p: 2, minHeight: 240 }}>
            <Box
              sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}
            >
              <Typography variant="subtitle1" fontWeight={600}>
                Request Materials
              </Typography>
              <Chip label={`${selected.length} selected`} size="small" />
            </Box>
            <Divider sx={{ mb: 2 }} />

            {selected.length === 0 ? (
              <Typography color="text.secondary" variant="body2" sx={{ py: 4, textAlign: 'center' }}>
                Use the Add button on a material, or “Feed all” to add everything for this part
                number.
              </Typography>
            ) : (
              <Stack spacing={1.5}>
                {selected.map((item) => {
                  const error = quantityError(item.quantity);
                  return (
                    <Paper key={item.material_code} variant="outlined" sx={{ p: 1.5 }}>
                      <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1 }}>
                        <Box sx={{ flexGrow: 1, minWidth: 0 }}>
                          <Typography variant="body2" fontWeight={600} noWrap>
                            {item.material_code}
                          </Typography>
                          <Typography variant="caption" color="text.secondary" noWrap display="block">
                            {item.description ?? '—'}
                          </Typography>
                        </Box>
                        <TextField
                          label="Qty"
                          size="small"
                          type="number"
                          value={item.quantity}
                          onChange={(e) => updateQuantity(item.material_code, e.target.value)}
                          error={error !== null}
                          helperText={error ?? ' '}
                          inputProps={{ min: 0, step: 'any' }}
                          sx={{ width: 110 }}
                        />
                        <Tooltip title="Remove">
                          <IconButton
                            size="small"
                            color="error"
                            onClick={() => removeMaterial(item.material_code)}
                          >
                            <DeleteOutlineIcon />
                          </IconButton>
                        </Tooltip>
                      </Box>
                    </Paper>
                  );
                })}
              </Stack>
            )}
          </Paper>
        </Box>

        {/* Actions */}
        <Box sx={{ display: 'flex', justifyContent: 'flex-end', gap: 2 }}>
          <Button
            variant="outlined"
            onClick={resetForm}
            disabled={createMutation.isPending || (lineId === '' && selected.length === 0)}
          >
            Reset
          </Button>
          <Button
            variant="contained"
            startIcon={
              createMutation.isPending ? (
                <CircularProgress size={18} color="inherit" />
              ) : (
                <SendIcon />
              )
            }
            onClick={handleSend}
            disabled={!canSend}
          >
            Send
          </Button>
        </Box>
      </Stack>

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
    </>
  );
}

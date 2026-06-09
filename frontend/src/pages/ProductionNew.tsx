import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Divider,
  FormControl,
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
import BlockIcon from '@mui/icons-material/Block';
import SendIcon from '@mui/icons-material/Send';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { DailyPlanItem, ProductionLine, ProductionRequest, RequestCreate } from '../api/types';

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

function quantityError(value: string): string | null {
  if (value.trim() === '') return null; // blank = skip this material (not sent)
  const num = Number(value);
  if (Number.isNaN(num)) return 'Not a number';
  if (num < 0) return 'Must be ≥ 0';
  return null;
}

/** One planned material with an editable request quantity. */
function PlannedMaterialRow({
  item,
  value,
  onChange,
}: {
  item: DailyPlanItem;
  value: string;
  onChange: (value: string) => void;
}) {
  const limitReached = item.qty_weekly_remaining <= 0;
  const level = stockLevel(item.qty_in_stock);
  const error = quantityError(value);
  const uom = item.uom ?? '';

  // Requesting more than today's plan is allowed (the weekly total is the real
  // cap) — we just flag it so the team leader knows they're pulling ahead.
  const exceedsToday =
    error === null && value.trim() !== '' && Number(value) > item.qty_planned_today;
  const helperText = error ?? (exceedsToday ? "Exceeding today's plan" : ' ');

  return (
    <Paper
      variant="outlined"
      sx={{
        p: 1.5,
        display: 'flex',
        alignItems: 'center',
        gap: 1.5,
        opacity: limitReached ? 0.6 : 1,
        bgcolor: limitReached ? 'action.hover' : 'background.paper',
      }}
    >
      {limitReached ? (
        <Chip
          icon={<BlockIcon />}
          label="Weekly limit reached"
          size="small"
          color="error"
          variant="outlined"
        />
      ) : (
        <StockDot level={level} />
      )}
      <Box sx={{ flexGrow: 1, minWidth: 0 }}>
        <Typography variant="body2" fontWeight={600} noWrap>
          {item.material_code}
        </Typography>
        <Typography variant="caption" color="text.secondary" noWrap display="block">
          {item.description ?? '—'}
        </Typography>
        <Typography variant="caption" color="text.secondary" display="block">
          Planned today: {item.qty_planned_today} {uom} · Week remaining:{' '}
          {item.qty_weekly_remaining} {uom}
        </Typography>
        <Typography variant="caption" sx={{ color: STOCK_COLOR[level] }}>
          In stock: {item.qty_in_stock} {uom}
        </Typography>
      </Box>
      <TextField
        label="Request qty"
        size="small"
        type="number"
        value={limitReached ? '' : value}
        onChange={(e) => onChange(e.target.value)}
        disabled={limitReached}
        error={error !== null}
        helperText={helperText}
        FormHelperTextProps={exceedsToday && error === null ? { sx: { color: 'warning.main' } } : undefined}
        inputProps={{ min: 0, step: 'any' }}
        sx={{ width: 130, flexShrink: 0 }}
      />
    </Paper>
  );
}

export function ProductionNew() {
  const queryClient = useQueryClient();

  const [lineId, setLineId] = useState<number | ''>('');
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);

  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  // Selecting a line immediately loads that line's materials planned for today.
  const planQuery = useQuery({
    queryKey: ['daily-plan', lineId],
    enabled: lineId !== '',
    queryFn: async () => {
      const { data } = await apiClient.get<DailyPlanItem[]>('/daily-plan/today', {
        params: { line_id: lineId },
      });
      return data;
    },
  });

  // Seed each material's request qty with its remaining amount whenever the plan
  // (re)loads — e.g. on line change or after a send invalidates it.
  useEffect(() => {
    if (!planQuery.data) return;
    setQuantities(seedQuantities(planQuery.data));
  }, [planQuery.data]);

  const createMutation = useMutation({
    mutationFn: async (payload: RequestCreate) => {
      const { data } = await apiClient.post<ProductionRequest>('/requests', payload);
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Request sent to the warehouse.', severity: 'success' });
      // Keep the line selected; refetching the plan reseeds quantities to the
      // new remaining amounts.
      queryClient.invalidateQueries({ queryKey: ['my-requests'] });
      queryClient.invalidateQueries({ queryKey: ['daily-plan'] });
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to send request.'), severity: 'error' });
    },
  });

  function handleLineChange(event: SelectChangeEvent<number>) {
    setLineId(event.target.value as number);
    setQuantities({});
  }

  function resetQuantities() {
    if (planQuery.data) setQuantities(seedQuantities(planQuery.data));
  }

  // Build the request lines: planned materials with a positive, valid quantity
  // (blank or 0 means "not requested"; capped materials are excluded).
  const requestLines = useMemo(() => {
    const items = planQuery.data ?? [];
    const lines: { material_code: string; quantity: number }[] = [];
    for (const item of items) {
      if (item.qty_weekly_remaining <= 0) continue; // weekly limit reached
      const raw = quantities[item.material_code] ?? '';
      if (quantityError(raw) !== null) continue;
      const num = Number(raw);
      if (raw.trim() !== '' && num > 0) {
        lines.push({ material_code: item.material_code, quantity: num });
      }
    }
    return lines;
  }, [planQuery.data, quantities]);

  const hasInvalidQuantity = (planQuery.data ?? []).some(
    (item) => quantityError(quantities[item.material_code] ?? '') !== null,
  );
  const canSend =
    lineId !== '' && requestLines.length > 0 && !hasInvalidQuantity && !createMutation.isPending;

  function handleSend() {
    if (lineId === '' || requestLines.length === 0) return;
    createMutation.mutate({ production_line_id: lineId, lines: requestLines });
  }

  const plan = planQuery.data ?? [];

  return (
    <>
      <Stack spacing={3}>
        <Box>
          <Typography variant="h5" gutterBottom>
            New Request
          </Typography>
          <Typography color="text.secondary">
            Pick a production line to see the materials planned for it today, adjust quantities if
            needed, and send.
          </Typography>
        </Box>

        {/* Line selector */}
        <Paper sx={{ p: 3 }}>
          <FormControl sx={{ minWidth: 280 }} error={linesQuery.isError}>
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

          {linesQuery.isError && (
            <Alert severity="error" sx={{ mt: 2 }}>
              {apiErrorMessage(linesQuery.error, 'Failed to load production lines.')}
            </Alert>
          )}
        </Paper>

        {/* Planned materials */}
        <Paper sx={{ p: 2 }}>
          <Box
            sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}
          >
            <Typography variant="subtitle1" fontWeight={600}>
              Today&apos;s materials
            </Typography>
            {plan.length > 0 && <Chip label={`${plan.length} planned`} size="small" />}
          </Box>
          <Divider sx={{ mb: 2 }} />

          {lineId === '' ? (
            <Typography color="text.secondary" variant="body2">
              Select a production line to see today&apos;s planned materials.
            </Typography>
          ) : planQuery.isLoading ? (
            <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
              <CircularProgress />
            </Box>
          ) : planQuery.isError ? (
            <Alert severity="error">
              {apiErrorMessage(planQuery.error, "Failed to load today's plan.")}
            </Alert>
          ) : plan.length > 0 ? (
            <Stack spacing={1}>
              {plan.map((item) => (
                <PlannedMaterialRow
                  key={item.material_code}
                  item={item}
                  value={quantities[item.material_code] ?? ''}
                  onChange={(value) =>
                    setQuantities((prev) => ({ ...prev, [item.material_code]: value }))
                  }
                />
              ))}
            </Stack>
          ) : (
            <Typography color="text.secondary" variant="body2">
              No materials planned for this line today.
            </Typography>
          )}
        </Paper>

        {/* Actions */}
        <Box sx={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: 2 }}>
          {requestLines.length > 0 && (
            <Typography variant="body2" color="text.secondary">
              {requestLines.length} material{requestLines.length === 1 ? '' : 's'} to request
            </Typography>
          )}
          <Button
            variant="outlined"
            onClick={resetQuantities}
            disabled={createMutation.isPending || plan.length === 0}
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

/** Initial request quantity for each material = today's plan (blank if the week
 * is fully used or nothing is planned today). */
function seedQuantities(items: DailyPlanItem[]): Record<string, string> {
  const seed: Record<string, string> = {};
  for (const item of items) {
    const usable = item.qty_weekly_remaining > 0 && item.qty_planned_today > 0;
    seed[item.material_code] = usable ? String(item.qty_planned_today) : '';
  }
  return seed;
}

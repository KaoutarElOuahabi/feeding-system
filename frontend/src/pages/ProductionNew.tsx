import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  DndContext,
  DragOverlay,
  PointerSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
} from '@dnd-kit/core';
import type { DragEndEvent, DragStartEvent } from '@dnd-kit/core';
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
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import DragIndicatorIcon from '@mui/icons-material/DragIndicator';
import SendIcon from '@mui/icons-material/Send';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type {
  MaterialStock,
  PartNumber,
  ProductionLine,
  ProductionRequest,
  RequestCreate,
} from '../api/types';

// Stock below this (but above zero) is flagged "low" (amber).
const LOW_STOCK_THRESHOLD = 10;

const DROPPABLE_ID = 'request-materials';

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

/** A draggable + clickable material row in the left (available) panel. */
function AvailableMaterialCard({
  material,
  added,
  onAdd,
}: {
  material: MaterialStock;
  added: boolean;
  onAdd: () => void;
}) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: `mat-${material.material_code}`,
    data: { material },
    disabled: added,
  });
  const level = stockLevel(material.qty_in_stock);

  return (
    <Paper
      ref={setNodeRef}
      variant="outlined"
      sx={{
        p: 1.5,
        display: 'flex',
        alignItems: 'center',
        gap: 1,
        opacity: isDragging ? 0.4 : added ? 0.5 : 1,
        bgcolor: added ? 'action.hover' : 'background.paper',
      }}
    >
      <Box
        {...listeners}
        {...attributes}
        sx={{
          display: 'flex',
          alignItems: 'center',
          cursor: added ? 'default' : 'grab',
          color: 'text.disabled',
          touchAction: 'none',
        }}
      >
        <DragIndicatorIcon fontSize="small" />
      </Box>
      <StockDot level={level} />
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
      </Box>
      <Tooltip title={added ? 'Already added' : 'Add to request'}>
        <span>
          <IconButton color="primary" size="small" onClick={onAdd} disabled={added}>
            <AddCircleOutlineIcon />
          </IconButton>
        </span>
      </Tooltip>
    </Paper>
  );
}

export function ProductionNew() {
  const queryClient = useQueryClient();

  const [lineId, setLineId] = useState<number | ''>('');
  const [partId, setPartId] = useState<number | ''>('');
  const [selected, setSelected] = useState<SelectedMaterial[]>([]);
  const [activeMaterial, setActiveMaterial] = useState<MaterialStock | null>(null);
  const [toast, setToast] = useState<{ msg: string; severity: 'success' | 'error' } | null>(null);

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));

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

  function addMaterial(material: MaterialStock) {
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

  function removeMaterial(code: string) {
    setSelected((prev) => prev.filter((s) => s.material_code !== code));
  }

  function updateQuantity(code: string, quantity: string) {
    setSelected((prev) =>
      prev.map((s) => (s.material_code === code ? { ...s, quantity } : s)),
    );
  }

  function handleDragStart(event: DragStartEvent) {
    setActiveMaterial((event.active.data.current?.material as MaterialStock) ?? null);
  }

  function handleDragEnd(event: DragEndEvent) {
    setActiveMaterial(null);
    const material = event.active.data.current?.material as MaterialStock | undefined;
    if (material && event.over?.id === DROPPABLE_ID) {
      addMaterial(material);
    }
  }

  const { setNodeRef: setDropRef, isOver } = useDroppable({ id: DROPPABLE_ID });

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
    <DndContext
      sensors={sensors}
      onDragStart={handleDragStart}
      onDragEnd={handleDragEnd}
      onDragCancel={() => setActiveMaterial(null)}
    >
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
            <Typography variant="subtitle1" fontWeight={600} gutterBottom>
              Materials
            </Typography>
            <Divider sx={{ mb: 2 }} />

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

          {/* Right: request materials (drop target) */}
          <Paper
            ref={setDropRef}
            sx={{
              p: 2,
              minHeight: 240,
              border: '2px dashed',
              borderColor: isOver ? 'primary.main' : 'divider',
              bgcolor: isOver ? 'action.hover' : 'background.paper',
              transition: 'border-color 120ms, background-color 120ms',
            }}
          >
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
                Drag materials here, or use the + button to add them.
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

      {/* Drag preview */}
      <DragOverlay>
        {activeMaterial ? (
          <Paper variant="outlined" sx={{ p: 1.5, display: 'flex', alignItems: 'center', gap: 1 }}>
            <DragIndicatorIcon fontSize="small" color="disabled" />
            <StockDot level={stockLevel(activeMaterial.qty_in_stock)} />
            <Typography variant="body2" fontWeight={600}>
              {activeMaterial.material_code}
            </Typography>
          </Paper>
        ) : null}
      </DragOverlay>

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
    </DndContext>
  );
}

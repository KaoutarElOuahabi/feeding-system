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
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  Divider,
  FormControl,
  IconButton,
  InputLabel,
  ListSubheader,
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
import PlaylistAddCheckIcon from '@mui/icons-material/PlaylistAddCheck';
import SendIcon from '@mui/icons-material/Send';
import BlockIcon from '@mui/icons-material/Block';
import AddShoppingCartIcon from '@mui/icons-material/AddShoppingCart';
import HourglassEmptyIcon from '@mui/icons-material/HourglassEmpty';
import axios from 'axios';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type {
  BomMaterial,
  PartMaterialPlan,
  PartNumber,
  ProcurementRequest,
  ProcurementRequestCreate,
  ProductionLine,
  ProductionRequest,
  RequestCreate,
} from '../api/types';

// An unplanned PN has no weekly plan, so the team leader picks straight from the
// BOM with no quantity limit. We adapt each BOM material to the PartMaterialPlan
// shape the material cards already render, with an effectively-unlimited weekly
// remaining (the over-feed guard still applies later, on the warehouse side).
const UNPLANNED_REMAINING = Number.MAX_SAFE_INTEGER;

function bomAsPlan(m: BomMaterial): PartMaterialPlan {
  return {
    material_code: m.material_code,
    description: m.description,
    uom: m.uom,
    qty_planned_today: 0,
    qty_weekly_total: 0,
    qty_weekly_used: 0,
    qty_weekly_fed: 0,
    qty_weekly_remaining: UNPLANNED_REMAINING,
  };
}

const DROPPABLE_ID = 'request-materials';

type ToastSeverity = 'success' | 'error' | 'warning';

interface SelectedMaterial {
  material_code: string;
  description: string | null;
  uom: string | null;
  quantity: string; // kept as string so the input can be edited freely
}

/** True if an ISO timestamp (naive UTC from the backend) falls on today. */
function isToday(iso: string): boolean {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const d = new Date(normalized);
  const now = new Date();
  return (
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
  );
}

function quantityError(value: string): string | null {
  if (value.trim() === '') return 'Required';
  const num = Number(value);
  if (Number.isNaN(num)) return 'Not a number';
  if (num <= 0) return 'Must be > 0';
  return null;
}

/** A draggable + clickable material row in the left (available) panel. */
function AvailableMaterialCard({
  material,
  added,
  procurementPending,
  onAdd,
  onRequestMore,
}: {
  material: PartMaterialPlan;
  added: boolean;
  procurementPending: boolean;
  onAdd: () => void;
  onRequestMore: () => void;
}) {
  const limitReached = material.qty_weekly_remaining <= 0;
  const disabled = added || limitReached;
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: `mat-${material.material_code}`,
    data: { material },
    disabled,
  });

  return (
    <Paper
      ref={setNodeRef}
      variant="outlined"
      sx={{
        p: 1.5,
        display: 'flex',
        alignItems: 'center',
        gap: 1,
        opacity: isDragging ? 0.4 : disabled ? 0.55 : 1,
        bgcolor: disabled ? 'action.hover' : 'background.paper',
      }}
    >
      <Box
        {...listeners}
        {...attributes}
        sx={{
          display: 'flex',
          alignItems: 'center',
          cursor: disabled ? 'default' : 'grab',
          color: 'text.disabled',
          touchAction: 'none',
        }}
      >
        <DragIndicatorIcon fontSize="small" />
      </Box>
      <Box sx={{ flexGrow: 1, minWidth: 0 }}>
        <Typography variant="body2" fontWeight={600} noWrap>
          {material.material_code}
        </Typography>
        <Typography variant="caption" color="text.secondary" noWrap display="block">
          {material.description ?? '—'}
        </Typography>
        {/* V1: the team leader does NOT see weekly/stock/planned quantities — they
            type the exact qty they need. Only the warehouse sees quantities. */}
      </Box>
      {limitReached ? (
        <Stack spacing={0.5} alignItems="flex-end">
          <Chip
            icon={<BlockIcon />}
            label="Weekly limit reached"
            size="small"
            color="error"
            variant="outlined"
          />
          {procurementPending ? (
            <Chip
              icon={<HourglassEmptyIcon />}
              label="Procurement pending"
              size="small"
              color="warning"
              variant="outlined"
            />
          ) : (
            <Button
              size="small"
              startIcon={<AddShoppingCartIcon />}
              onClick={onRequestMore}
              sx={{ whiteSpace: 'nowrap' }}
            >
              Request more
            </Button>
          )}
        </Stack>
      ) : (
        <Tooltip title={added ? 'Already added' : 'Add to request'}>
          <span>
            <IconButton color="primary" size="small" onClick={onAdd} disabled={added}>
              <AddCircleOutlineIcon />
            </IconButton>
          </span>
        </Tooltip>
      )}
    </Paper>
  );
}

export function ProductionNew() {
  const queryClient = useQueryClient();

  const [lineId, setLineId] = useState<number | ''>('');
  const [partId, setPartId] = useState<number | ''>('');
  const [selected, setSelected] = useState<SelectedMaterial[]>([]);
  const [activeMaterial, setActiveMaterial] = useState<PartMaterialPlan | null>(null);
  const [toast, setToast] = useState<{ msg: string; severity: ToastSeverity } | null>(null);
  // Soft double-send confirm: re-requesting the same PN today is allowed.
  const [confirmOpen, setConfirmOpen] = useState(false);
  // "Request more from procurement" dialog (opened when a material's week is exhausted).
  const [procureTarget, setProcureTarget] = useState<PartMaterialPlan | null>(null);
  const [procureQty, setProcureQty] = useState('');
  const [procureComment, setProcureComment] = useState('');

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

  // The selected PN, and whether it's unplanned (not in today's plan). Unplanned
  // PNs load their materials from the BOM instead of the weekly-plan endpoint.
  const selectedPart = useMemo(
    () => (partsQuery.data ?? []).find((p) => p.id === partId),
    [partsQuery.data, partId],
  );
  const isUnplanned = selectedPart ? !selectedPart.planned_today : false;

  const materialsQuery = useQuery({
    queryKey: ['pn-materials', partId],
    enabled: partId !== '' && selectedPart !== undefined && !isUnplanned,
    queryFn: async () => {
      const { data } = await apiClient.get<PartMaterialPlan[]>(
        `/part-numbers/${partId}/materials`,
      );
      return data;
    },
  });

  const bomMaterialsQuery = useQuery({
    queryKey: ['pn-bom-materials', partId],
    enabled: partId !== '' && isUnplanned,
    queryFn: async () => {
      const { data } = await apiClient.get<BomMaterial[]>(
        `/part-numbers/${partId}/bom-materials`,
      );
      return data;
    },
  });

  // The active source for the materials panel — same PartMaterialPlan shape either way.
  const activeMaterialsQuery = isUnplanned ? bomMaterialsQuery : materialsQuery;
  const displayMaterials: PartMaterialPlan[] = useMemo(
    () =>
      isUnplanned
        ? (bomMaterialsQuery.data ?? []).map(bomAsPlan)
        : (materialsQuery.data ?? []),
    [isUnplanned, bomMaterialsQuery.data, materialsQuery.data],
  );

  // The team leader's own requests — used only to warn (softly) when re-sending the
  // same part number on the same day. Re-sending is allowed (new separate request).
  const myRequestsQuery = useQuery({
    queryKey: ['my-requests'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionRequest[]>('/requests/mine');
      return data;
    },
  });

  // My pending procurement requests — to show "Procurement pending" on a material
  // whose weekly limit is reached (so the team leader doesn't re-ask).
  const myProcurementQuery = useQuery({
    queryKey: ['my-procurement-requests'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProcurementRequest[]>('/procurement-requests/mine');
      return data;
    },
  });

  const pendingProcurementCodes = useMemo(() => {
    if (partId === '') return new Set<string>();
    return new Set(
      (myProcurementQuery.data ?? [])
        .filter((r) => r.part_number_id === partId && r.status === 'PENDING')
        .map((r) => r.material_code),
    );
  }, [myProcurementQuery.data, partId]);

  // ---- Mutation ----
  const createMutation = useMutation({
    mutationFn: async (payload: RequestCreate) => {
      const { data } = await apiClient.post<ProductionRequest>('/requests', payload);
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Request sent to the warehouse.', severity: 'success' });
      setSelected([]);
      queryClient.invalidateQueries({ queryKey: ['my-requests'] });
      queryClient.invalidateQueries({ queryKey: ['pn-materials', partId] });
    },
    onError: (error) => {
      // A 409 (e.g. a state conflict) is shown as a soft warning, not a hard error.
      const isConflict = axios.isAxiosError(error) && error.response?.status === 409;
      setToast({
        msg: apiErrorMessage(error, 'Failed to send request.'),
        severity: isConflict ? 'warning' : 'error',
      });
    },
  });

  // Ask procurement for more of a material whose weekly quantity is exhausted.
  const procurementMutation = useMutation({
    mutationFn: async (payload: ProcurementRequestCreate) => {
      const { data } = await apiClient.post<ProcurementRequest>('/procurement-requests', payload);
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Request sent to procurement for approval.', severity: 'success' });
      setProcureTarget(null);
      queryClient.invalidateQueries({ queryKey: ['my-procurement-requests'] });
    },
    onError: (error) =>
      setToast({ msg: apiErrorMessage(error, 'Failed to request from procurement.'), severity: 'error' }),
  });

  function openProcure(material: PartMaterialPlan) {
    setProcureTarget(material);
    setProcureQty('');
    setProcureComment('');
  }

  const selectedCodes = useMemo(() => new Set(selected.map((s) => s.material_code)), [selected]);

  // Has this part number already been requested (non-cancelled) today?
  const alreadyRequestedToday = useMemo(() => {
    if (partId === '') return false;
    return (myRequestsQuery.data ?? []).some(
      (r) =>
        r.part_number_id === partId &&
        isToday(r.created_at) &&
        r.lines.some((l) => l.status !== 'CANCELLED'),
    );
  }, [myRequestsQuery.data, partId]);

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

  function addMaterial(material: PartMaterialPlan) {
    if (material.qty_weekly_remaining <= 0) return; // weekly limit reached
    setSelected((prev) =>
      prev.some((s) => s.material_code === material.material_code)
        ? prev
        : [
            ...prev,
            {
              material_code: material.material_code,
              description: material.description,
              uom: material.uom,
              quantity: '', // team leader types the exact qty they need
            },
          ],
    );
  }

  function feedAll() {
    for (const material of displayMaterials) {
      if (material.qty_weekly_remaining > 0) addMaterial(material);
    }
  }

  function removeMaterial(code: string) {
    setSelected((prev) => prev.filter((s) => s.material_code !== code));
  }

  function updateQuantity(code: string, quantity: string) {
    setSelected((prev) => prev.map((s) => (s.material_code === code ? { ...s, quantity } : s)));
  }

  function handleDragStart(event: DragStartEvent) {
    setActiveMaterial((event.active.data.current?.material as PartMaterialPlan) ?? null);
  }

  function handleDragEnd(event: DragEndEvent) {
    setActiveMaterial(null);
    const material = event.active.data.current?.material as PartMaterialPlan | undefined;
    if (material && event.over?.id === DROPPABLE_ID) {
      addMaterial(material);
    }
  }

  const { setNodeRef: setDropRef, isOver } = useDroppable({ id: DROPPABLE_ID });

  const feedableCount = useMemo(
    () =>
      displayMaterials.filter(
        (m) => m.qty_weekly_remaining > 0 && !selectedCodes.has(m.material_code),
      ).length,
    [displayMaterials, selectedCodes],
  );

  const hasInvalidQuantity = selected.some((s) => quantityError(s.quantity) !== null);
  const canSend =
    lineId !== '' &&
    partId !== '' &&
    selected.length > 0 &&
    !hasInvalidQuantity &&
    !createMutation.isPending;

  function doSend() {
    if (lineId === '' || partId === '') return;
    setConfirmOpen(false);
    createMutation.mutate({
      production_line_id: lineId,
      part_number_id: partId,
      lines: selected.map((s) => ({
        material_code: s.material_code,
        quantity: Number(s.quantity),
      })),
    });
  }

  function handleSend() {
    if (lineId === '' || partId === '') return;
    // Re-requesting the same PN today is allowed — just confirm first.
    if (alreadyRequestedToday) {
      setConfirmOpen(true);
      return;
    }
    doSend();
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
            Pick a line and a running part number, add the materials you need (drag, “+”, or “Feed
            all”), type the quantity you need for each, and send.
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
                {/* Planned PNs first (green), then unplanned from the BOM (grey). */}
                {(partsQuery.data ?? []).filter((p) => p.planned_today).length > 0 && (
                  <ListSubheader>Planned today</ListSubheader>
                )}
                {(partsQuery.data ?? [])
                  .filter((p) => p.planned_today)
                  .map((part) => (
                    <MenuItem key={part.id} value={part.id}>
                      <Chip
                        size="small"
                        color="success"
                        label="Planned"
                        sx={{ mr: 1, height: 20 }}
                      />
                      {part.part_number}
                      {part.description ? ` — ${part.description}` : ''}
                    </MenuItem>
                  ))}
                {(partsQuery.data ?? []).filter((p) => !p.planned_today).length > 0 && (
                  <ListSubheader>Not in today's plan</ListSubheader>
                )}
                {(partsQuery.data ?? [])
                  .filter((p) => !p.planned_today)
                  .map((part) => (
                    <MenuItem key={part.id} value={part.id}>
                      <Chip
                        size="small"
                        variant="outlined"
                        label="Unplanned"
                        sx={{ mr: 1, height: 20 }}
                      />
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
          {/* Left: the part number's materials */}
          <Paper sx={{ p: 2 }}>
            <Box
              sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}
            >
              <Typography variant="subtitle1" fontWeight={600}>
                Materials
              </Typography>
              <Button
                size="small"
                startIcon={<PlaylistAddCheckIcon />}
                onClick={feedAll}
                disabled={partId === '' || feedableCount === 0}
              >
                Feed all
              </Button>
            </Box>
            <Divider sx={{ mb: 2 }} />

            {isUnplanned && partId !== '' && (
              <Alert severity="info" sx={{ mb: 2 }}>
                This part number isn't in today's plan. Pick the materials you need from its
                BOM and send — it goes to the warehouse's <strong>Unplanned</strong> queue.
              </Alert>
            )}

            {partId === '' ? (
              <Typography color="text.secondary" variant="body2">
                Select a part number to see its materials.
              </Typography>
            ) : activeMaterialsQuery.isLoading ? (
              <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
                <CircularProgress />
              </Box>
            ) : activeMaterialsQuery.isError ? (
              <Alert severity="error">
                {apiErrorMessage(activeMaterialsQuery.error, 'Failed to load materials.')}
              </Alert>
            ) : displayMaterials.length > 0 ? (
              <Stack spacing={1}>
                {displayMaterials.map((material) => (
                  <AvailableMaterialCard
                    key={material.material_code}
                    material={material}
                    added={selectedCodes.has(material.material_code)}
                    procurementPending={pendingProcurementCodes.has(material.material_code)}
                    onAdd={() => addMaterial(material)}
                    onRequestMore={() => openProcure(material)}
                  />
                ))}
              </Stack>
            ) : (
              <Typography color="text.secondary" variant="body2">
                {isUnplanned
                  ? 'This part number has no materials in its BOM.'
                  : 'No materials planned for this part number this week.'}
              </Typography>
            )}
          </Paper>

          {/* Right: request basket (drop target) */}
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
              <Typography
                color="text.secondary"
                variant="body2"
                sx={{ py: 4, textAlign: 'center' }}
              >
                Drag materials here, use the + button, or “Feed all”.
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
                          <Typography
                            variant="caption"
                            color="text.secondary"
                            noWrap
                            display="block"
                          >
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
                          sx={{ width: 120 }}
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
            <Typography variant="body2" fontWeight={600}>
              {activeMaterial.material_code}
            </Typography>
          </Paper>
        ) : null}
      </DragOverlay>

      {/* Soft double-send confirm — re-requesting creates a NEW separate request. */}
      <Dialog open={confirmOpen} onClose={() => setConfirmOpen(false)}>
        <DialogTitle>Already requested today</DialogTitle>
        <DialogContent>
          <DialogContentText>
            You already requested this part number today. Sending again creates a new,
            separate request that goes to the warehouse queue on its own — it is not added
            to the earlier one. Send anyway?
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirmOpen(false)}>Cancel</Button>
          <Button variant="contained" startIcon={<SendIcon />} onClick={doSend}>
            Send anyway
          </Button>
        </DialogActions>
      </Dialog>

      {/* Request more from procurement — when a material's weekly quantity is reached. */}
      <Dialog
        open={procureTarget !== null}
        onClose={() => setProcureTarget(null)}
        fullWidth
        maxWidth="xs"
      >
        <DialogTitle>Request more from procurement</DialogTitle>
        <DialogContent>
          <DialogContentText sx={{ mb: 2 }}>
            {procureTarget && (
              <>
                The weekly quantity for <strong>{procureTarget.material_code}</strong>
                {procureTarget.description ? ` (${procureTarget.description})` : ''} is used up.
                Ask procurement to approve more — once approved, it's added back to this week's
                remaining and becomes requestable again.
              </>
            )}
          </DialogContentText>
          <TextField
            label="Extra quantity needed"
            type="number"
            fullWidth
            value={procureQty}
            onChange={(e) => setProcureQty(e.target.value)}
            error={procureQty.trim() !== '' && !(Number(procureQty) > 0)}
            helperText={
              procureQty.trim() !== '' && !(Number(procureQty) > 0) ? 'Must be > 0' : ' '
            }
            inputProps={{ min: 0, step: 'any' }}
            sx={{ mb: 2 }}
          />
          <TextField
            label="Reason / comment (optional)"
            fullWidth
            multiline
            minRows={2}
            value={procureComment}
            onChange={(e) => setProcureComment(e.target.value)}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setProcureTarget(null)}>Cancel</Button>
          <Button
            variant="contained"
            startIcon={<AddShoppingCartIcon />}
            disabled={
              lineId === '' ||
              partId === '' ||
              !(Number(procureQty) > 0) ||
              procurementMutation.isPending
            }
            onClick={() => {
              if (lineId === '' || partId === '' || procureTarget === null) return;
              procurementMutation.mutate({
                production_line_id: lineId,
                part_number_id: partId,
                material_code: procureTarget.material_code,
                qty_requested: Number(procureQty),
                requester_comment: procureComment.trim() || null,
              });
            }}
          >
            Send to procurement
          </Button>
        </DialogActions>
      </Dialog>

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

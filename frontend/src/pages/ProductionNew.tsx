import { useEffect, useMemo, useState } from 'react';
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
  Checkbox,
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
  Step,
  StepLabel,
  Stepper,
  TextField,
  Tooltip,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material';
import type { SelectChangeEvent } from '@mui/material';
import AddCircleOutlineIcon from '@mui/icons-material/AddCircleOutline';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import DragIndicatorIcon from '@mui/icons-material/DragIndicator';
import PlaylistAddCheckIcon from '@mui/icons-material/PlaylistAddCheck';
import SendIcon from '@mui/icons-material/Send';
import BlockIcon from '@mui/icons-material/Block';
import ContentCopyIcon from '@mui/icons-material/ContentCopy';
import axios from 'axios';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type {
  BomMaterial,
  PartMaterialPlan,
  PartMaterialStock,
  PartNumber,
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
    qty_weekly_used: m.qty_weekly_used ?? 0,
    qty_weekly_fed: 0,
    // An unplanned PN has no weekly plan, so no weekly limit applies — remaining is
    // effectively unlimited and the team leader may request any quantity. (The BOM
    // endpoint reports 0 remaining for an unplanned PN, which must NOT be read as
    // "limit reached".) A frozen material is the one exception: it has no remaining
    // and the card renders it as restricted by admin.
    qty_weekly_remaining: m.frozen ? 0 : UNPLANNED_REMAINING,
    frozen: m.frozen ?? false,
    cap_qty: m.cap_qty ?? null,
  };
}

const DROPPABLE_ID = 'request-materials';

type ToastSeverity = 'success' | 'error' | 'warning';

interface SelectedMaterial {
  material_code: string;
  description: string | null;
  uom: string | null;
  quantity: string; // kept as string so the input can be edited freely
  qtyPlannedToday: number;
  weeklyRemaining: number;
  unlimited: boolean;
}

interface ProcurementDraft {
  materialCode: string;
  qtyRequested: string;
  comment: string;
}

interface PendingReceiptItem {
  lineId: number;
  materialCode: string;
  qtyFed: number;
  uom: string | null;
  whDoneAt: string | null;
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

function quantityError(value: string, maxQty: number | null, uom: string | null = null): string | null {
  if (value.trim() === '') return 'Required';
  const num = Number(value);
  if (Number.isNaN(num)) return 'Not a number';
  if (num <= 0) return 'Must be > 0';
  if (maxQty != null && num > maxQty) return `Cannot exceed ${formatQty(maxQty, uom)}`;
  return null;
}

/** A draggable + clickable material row in the left (available) panel. */
function AvailableMaterialCard({
  material,
  inHandQty,
  added,
  onAdd,
  onRequestMore,
}: {
  material: PartMaterialPlan;
  inHandQty?: number;
  added: boolean;
  onAdd: () => void;
  onRequestMore: () => void;
}) {
  // Stock Control states: blocked (admin freeze, never addable), capped (amber,
  // addable up to what's left), or normal. A capped material with nothing left
  // behaves like the weekly limit being reached.
  const blocked = material.frozen === true;
  const capped = !blocked && material.cap_qty != null;
  const limitReached = !blocked && material.qty_weekly_remaining <= 0;
  const disabled = added || blocked || limitReached;
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: `mat-${material.material_code}`,
    data: { material },
    disabled,
  });

  const bgcolor = blocked
    ? 'error.light'
    : capped
      ? 'warning.light'
      : disabled
        ? 'action.hover'
        : 'background.paper';

  return (
    <Paper
      ref={setNodeRef}
      variant="outlined"
      sx={{
        p: 1.5,
        display: 'flex',
        alignItems: 'center',
        gap: 1,
        opacity: isDragging ? 0.4 : added || limitReached ? 0.7 : 1,
        bgcolor,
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
        <Stack direction="row" spacing={1} alignItems="center" sx={{ minWidth: 0 }}>
          <Typography variant="body2" fontWeight={600} noWrap>
            {material.material_code}
          </Typography>
          {inHandQty !== undefined && (
            <Chip
              size="small"
              color="warning"
              variant="outlined"
              label={`WIP 325: ${formatQty(inHandQty, material.uom)}`}
              sx={{ height: 20, fontWeight: 600 }}
            />
          )}
        </Stack>
        <Typography variant="caption" color="text.secondary" noWrap display="block">
          {material.description ?? '—'}
        </Typography>
        {blocked && (
          <Typography variant="caption" color="error.main" display="block">
            Not available — frozen by procurement team
          </Typography>
        )}
        {capped && (
          <Typography variant="caption" color="warning.dark" display="block">
            Weekly limit reached
          </Typography>
        )}
        {inHandQty !== undefined && (
          <Typography variant="caption" color="text.secondary" display="block">
            In hand before request: {formatQty(inHandQty, material.uom)}
          </Typography>
        )}
      </Box>
      {blocked ? (
        <Tooltip title="Not available — frozen by procurement team">
          <span>
            <IconButton size="small" disabled aria-label="restricted">
              <BlockIcon />
            </IconButton>
          </span>
        </Tooltip>
      ) : limitReached ? (
        <Stack direction="row" spacing={1} alignItems="center">
          <Chip
            icon={<BlockIcon />}
            label="Weekly limit reached"
            size="small"
            color="error"
            variant="outlined"
          />
          <Button size="small" variant="text" onClick={onRequestMore}>
            Request more from procurement
          </Button>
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
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'));
  const queryClient = useQueryClient();

  const [lineId, setLineId] = useState<number | ''>('');
  const [partId, setPartId] = useState<number | ''>('');
  const [selected, setSelected] = useState<SelectedMaterial[]>([]);
  const [activeMaterial, setActiveMaterial] = useState<PartMaterialPlan | null>(null);
  const [toast, setToast] = useState<{ msg: string; severity: ToastSeverity } | null>(null);
  // Soft double-send confirm: re-requesting the same PN today is allowed.
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [pendingReceiptOpen, setPendingReceiptOpen] = useState(false);
  const [procurementDraft, setProcurementDraft] = useState<ProcurementDraft | null>(null);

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

  // The selected PN, and whether it's unplanned (not in the active week's plan).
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

  const materialStockQuery = useQuery({
    queryKey: ['pn-materials-stock', partId],
    enabled: partId !== '',
    queryFn: async () => {
      const { data } = await apiClient.get<PartMaterialStock[]>(
        `/part-numbers/${partId}/materials-stock`,
      );
      return data;
    },
  });

  const stockByCode = useMemo(() => {
    const map = new Map<string, PartMaterialStock>();
    for (const row of materialStockQuery.data ?? []) map.set(row.material_code, row);
    return map;
  }, [materialStockQuery.data]);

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
      const msg = apiErrorMessage(error, 'Failed to send request.');
      if (msg.toLowerCase().includes('frozen')) {
        setToast({
          msg,
          severity: 'warning',
        });
        return;
      }
      setToast({
        msg,
        severity: isConflict ? 'warning' : 'error',
      });
    },
  });

  const receiveMutation = useMutation({
    mutationFn: async (lineId: number) => {
      const { data } = await apiClient.patch(`/request-lines/${lineId}/receive`);
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['my-requests'] });
      setToast({ msg: 'Receipt confirmed.', severity: 'success' });
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to confirm receipt.'), severity: 'error' });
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
          msg: `Confirmed ${total - failed} of ${total} receipts - ${failed} failed, please retry those.`,
          severity: 'error',
        });
      } else {
        setToast({ msg: `Confirmed ${total} receipt${total === 1 ? '' : 's'}.`, severity: 'success' });
      }
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to confirm receipts.'), severity: 'error' });
    },
  });

  const procurementMutation = useMutation({
    mutationFn: async (payload: {
      production_line_id: number;
      part_number_id: number;
      material_code: string;
      qty_requested: number;
      requester_comment: string | null;
    }) => {
      const { data } = await apiClient.post('/procurement-requests', payload);
      return data;
    },
    onSuccess: () => {
      setToast({ msg: 'Procurement request sent.', severity: 'success' });
      setProcurementDraft(null);
    },
    onError: (error) => {
      setToast({ msg: apiErrorMessage(error, 'Failed to create procurement request.'), severity: 'error' });
    },
  });

  const selectedCodes = useMemo(() => new Set(selected.map((s) => s.material_code)), [selected]);
  const frozenMaterials = useMemo(
    () => displayMaterials.filter((m) => m.frozen === true).map((m) => m.material_code),
    [displayMaterials],
  );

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

  async function copyPartNumber(partNumber: string) {
    try {
      await navigator.clipboard.writeText(partNumber);
      setToast({ msg: `Copied PN: ${partNumber}`, severity: 'success' });
    } catch {
      setToast({ msg: 'Copy failed. Please copy manually.', severity: 'warning' });
    }
  }

  function addMaterial(material: PartMaterialPlan) {
    if (material.frozen) {
      setToast({
        msg: `${material.material_code} is frozen by procurement team and cannot be requested.`,
        severity: 'warning',
      });
      return;
    }
    if (material.qty_weekly_remaining <= 0) return; // weekly limit reached
    const unlimited = material.qty_weekly_remaining >= UNPLANNED_REMAINING;
    const prefillQty = unlimited
      ? '1'
      : String(material.qty_weekly_remaining);
    setSelected((prev) =>
      prev.some((s) => s.material_code === material.material_code)
        ? prev
        : [
            ...prev,
            {
              material_code: material.material_code,
              description: material.description,
              uom: material.uom,
              quantity: prefillQty,
              qtyPlannedToday: material.qty_planned_today,
              weeklyRemaining: material.qty_weekly_remaining,
              unlimited,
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
    setSelected((prev) =>
      prev.map((s) => {
        if (s.material_code !== code) return s;
        if (quantity.trim() === '') return { ...s, quantity };
        const parsed = Number(quantity);
        if (Number.isNaN(parsed)) return { ...s, quantity };
        if (s.unlimited) return { ...s, quantity };
        const clamped = Math.min(Math.max(parsed, 1), s.weeklyRemaining);
        return { ...s, quantity: String(clamped) };
      }),
    );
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

  const hasInvalidQuantity = selected.some((s) =>
    quantityError(s.quantity, s.unlimited ? null : s.weeklyRemaining, s.uom) !== null,
  );

  const flowSteps = ['Line', 'Part Number', 'Materials', 'Review', 'Send'];
  const activeStep = useMemo(() => {
    if (lineId === '') return 0;
    if (partId === '') return 1;
    if (selected.length === 0) return 2;
    if (hasInvalidQuantity) return 3;
    return 4;
  }, [lineId, partId, selected.length, hasInvalidQuantity]);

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
    if (pendingReceiptItems.length > 0) {
      setPendingReceiptOpen(true);
      return;
    }
    // Re-requesting the same PN today is allowed — just confirm first.
    if (alreadyRequestedToday) {
      setConfirmOpen(true);
      return;
    }
    doSend();
  }

  function continueSendAfterPendingCheck() {
    setPendingReceiptOpen(false);
    if (alreadyRequestedToday) {
      setConfirmOpen(true);
      return;
    }
    doSend();
  }

  const procurementQtyError =
    procurementDraft === null
      ? null
      : quantityError(procurementDraft.qtyRequested, null, null);

  const procurementUom = useMemo(() => {
    if (!procurementDraft) return null;
    return displayMaterials.find((m) => m.material_code === procurementDraft.materialCode)?.uom ?? null;
  }, [displayMaterials, procurementDraft]);

  function submitProcurementRequest() {
    if (lineId === '' || partId === '' || procurementDraft === null || procurementQtyError !== null) {
      return;
    }
    procurementMutation.mutate({
      production_line_id: lineId,
      part_number_id: partId,
      material_code: procurementDraft.materialCode,
      qty_requested: Number(procurementDraft.qtyRequested),
      requester_comment:
        procurementDraft.comment.trim() === '' ? null : procurementDraft.comment.trim(),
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
          <Typography component="h1" variant="h1">
            New Request
          </Typography>
          <Typography variant="body2">
            Team Leader view · {new Date().toLocaleDateString()} · Select line and PN, then request materials
          </Typography>
          <Box sx={{ mt: 1.25, overflowX: 'auto', pb: 0.25 }}>
            <Stepper activeStep={activeStep} alternativeLabel sx={{ minWidth: 560 }}>
              {flowSteps.map((label, index) => (
                <Step key={label} completed={index < activeStep}>
                  <StepLabel>{`${index + 1}. ${label}`}</StepLabel>
                </Step>
              ))}
            </Stepper>
          </Box>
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
                  <ListSubheader>Planned this week</ListSubheader>
                )}
                {(partsQuery.data ?? [])
                  .filter((p) => p.planned_today)
                  .map((part) => (
                    <MenuItem key={part.id} value={part.id}>
                      <Box sx={{ width: '100%', display: 'flex', alignItems: 'center', gap: 1 }}>
                        <Chip
                          size="small"
                          color="success"
                          label="Planned"
                          sx={{ height: 20 }}
                        />
                        <Typography
                          variant="body2"
                          sx={{ flexGrow: 1, userSelect: 'text' }}
                        >
                          {part.part_number}
                          {part.description ? ` — ${part.description}` : ''}
                        </Typography>
                        <Tooltip title={`Copy ${part.part_number}`}>
                          <IconButton
                            size="small"
                            onMouseDown={(e) => e.stopPropagation()}
                            onClick={(e) => {
                              e.stopPropagation();
                              void copyPartNumber(part.part_number);
                            }}
                            aria-label={`copy ${part.part_number}`}
                          >
                            <ContentCopyIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      </Box>
                    </MenuItem>
                  ))}
                {(partsQuery.data ?? []).filter((p) => !p.planned_today).length > 0 && (
                  <ListSubheader>Not in this week's plan</ListSubheader>
                )}
                {(partsQuery.data ?? [])
                  .filter((p) => !p.planned_today)
                  .map((part) => (
                    <MenuItem key={part.id} value={part.id}>
                      <Box sx={{ width: '100%', display: 'flex', alignItems: 'center', gap: 1 }}>
                        <Chip
                          size="small"
                          variant="outlined"
                          label="Unplanned"
                          sx={{ height: 20 }}
                        />
                        <Typography
                          variant="body2"
                          sx={{ flexGrow: 1, userSelect: 'text' }}
                        >
                          {part.part_number}
                          {part.description ? ` — ${part.description}` : ''}
                        </Typography>
                        <Tooltip title={`Copy ${part.part_number}`}>
                          <IconButton
                            size="small"
                            onMouseDown={(e) => e.stopPropagation()}
                            onClick={(e) => {
                              e.stopPropagation();
                              void copyPartNumber(part.part_number);
                            }}
                            aria-label={`copy ${part.part_number}`}
                          >
                            <ContentCopyIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      </Box>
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
                This part number isn't in this week's plan. Pick the materials you need from its
                BOM and send — it goes first to <strong>Procurement</strong> for approval, then
                appears in the warehouse <strong>Unplanned</strong> queue.
              </Alert>
            )}

            {frozenMaterials.length > 0 && (
              <Alert severity="warning" sx={{ mb: 2 }}>
                Some materials are frozen by procurement team and cannot be requested:{' '}
                <strong>{frozenMaterials.join(', ')}</strong>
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
                    inHandQty={stockByCode.get(material.material_code)?.qty_in_wip}
                    added={selectedCodes.has(material.material_code)}
                    onAdd={() => addMaterial(material)}
                    onRequestMore={() => {
                      if (lineId === '') return;
                      setProcurementDraft({
                        materialCode: material.material_code,
                        qtyRequested: '',
                        comment: '',
                      });
                    }}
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
                  const maxQty = item.unlimited ? null : item.weeklyRemaining;
                  const error = quantityError(item.quantity, maxQty, item.uom);
                  const numericQty = Number(item.quantity);
                  const showOverTodayWarning =
                    error === null &&
                    Number.isFinite(numericQty) &&
                    !item.unlimited &&
                    numericQty > item.qtyPlannedToday &&
                    (item.unlimited || numericQty <= item.weeklyRemaining);
                  const showUnplannedNote =
                    error === null && Number.isFinite(numericQty) && item.unlimited;
                  const helper =
                    error ??
                    (showUnplannedNote
                      ? 'Unplanned PN: no weekly cap for this part number. Procurement approval may still be required.'
                      :
                    (showOverTodayWarning
                      ? `Above today's plan (${formatQty(item.qtyPlannedToday, item.uom)}) but within weekly limit`
                      : ' '));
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
                          label={`Qty (${item.uom ?? 'pc'})`}
                          size="small"
                          type="number"
                          value={item.quantity}
                          onChange={(e) => updateQuantity(item.material_code, e.target.value)}
                          error={error !== null}
                          color={showOverTodayWarning ? 'warning' : 'primary'}
                          helperText={helper}
                          FormHelperTextProps={{
                            sx: showOverTodayWarning ? { color: 'warning.main' } : undefined,
                          }}
                          inputProps={{
                            min: 1,
                            max: item.unlimited ? undefined : item.weeklyRemaining,
                            step: 'any',
                          }}
                          sx={{ width: 120, '& .MuiInputBase-root': { minHeight: 48 } }}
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
        <Box
          sx={{
            display: 'flex',
            justifyContent: 'flex-end',
            gap: 2,
            position: { xs: 'sticky', sm: 'static' },
            bottom: { xs: 0, sm: 'auto' },
            p: { xs: 1.5, sm: 0 },
            bgcolor: { xs: 'background.paper', sm: 'transparent' },
            borderTop: { xs: '1px solid #E0E0E0', sm: 'none' },
            zIndex: 10,
          }}
        >
          <Button
            variant="outlined"
            onClick={resetForm}
            disabled={createMutation.isPending || (lineId === '' && selected.length === 0)}
            sx={{ width: { xs: '50%', sm: 'auto' } }}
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
            sx={{ width: { xs: '50%', sm: 'auto' } }}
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
      <Dialog open={confirmOpen} onClose={() => setConfirmOpen(false)} fullScreen={isMobile}>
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

      <Dialog
        open={pendingReceiptOpen}
        onClose={() => setPendingReceiptOpen(false)}
        fullWidth
        fullScreen={isMobile}
        maxWidth="md"
      >
        <DialogTitle>Pending receipts need attention</DialogTitle>
        <DialogContent>
          <DialogContentText sx={{ mb: 1.5 }}>
            Warehouse already completed some items, but they are not received yet. Please confirm receipt
            to keep stock and tracking accurate.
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
          <Button variant="contained" fullWidth={isMobile} onClick={continueSendAfterPendingCheck}>
            Ignore and send
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog
        open={procurementDraft !== null}
        onClose={() => {
          if (!procurementMutation.isPending) setProcurementDraft(null);
        }}
        fullWidth
        fullScreen={isMobile}
        maxWidth="sm"
      >
        <DialogTitle>Request More From Procurement</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 0.5 }}>
            <DialogContentText>
              Weekly limit is reached for <strong>{procurementDraft?.materialCode}</strong>. Request an
              additional quantity from procurement.
            </DialogContentText>
            <TextField
              label="Material"
              value={procurementDraft?.materialCode ?? ''}
              disabled
              fullWidth
            />
            <TextField
              label={`Extra Qty Needed (${procurementUom ?? 'pc'})`}
              type="number"
              value={procurementDraft?.qtyRequested ?? ''}
              onChange={(e) =>
                setProcurementDraft((prev) =>
                  prev ? { ...prev, qtyRequested: e.target.value } : prev,
                )
              }
              error={procurementQtyError !== null}
              helperText={procurementQtyError ?? ' '}
              inputProps={{ min: 1, step: 'any' }}
              fullWidth
            />
            <TextField
              label="Comment"
              multiline
              minRows={3}
              value={procurementDraft?.comment ?? ''}
              onChange={(e) =>
                setProcurementDraft((prev) =>
                  prev ? { ...prev, comment: e.target.value } : prev,
                )
              }
              placeholder="Why is more quantity needed?"
              fullWidth
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button
            onClick={() => setProcurementDraft(null)}
            disabled={procurementMutation.isPending}
          >
            Cancel
          </Button>
          <Button
            variant="contained"
            onClick={submitProcurementRequest}
            disabled={procurementMutation.isPending || procurementQtyError !== null}
          >
            Send Request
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

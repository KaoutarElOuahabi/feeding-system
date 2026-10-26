import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Stack,
  Tab,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Tabs,
  TextField,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material';
import UploadFileIcon from '@mui/icons-material/UploadFile';
import EventNoteIcon from '@mui/icons-material/EventNote';
import Inventory2Icon from '@mui/icons-material/Inventory2';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import EditIcon from '@mui/icons-material/Edit';
import SaveIcon from '@mui/icons-material/Save';
import CloseIcon from '@mui/icons-material/Close';
import ArrowBackIcon from '@mui/icons-material/ArrowBack';
import ArrowForwardIcon from '@mui/icons-material/ArrowForward';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import { useAuth } from '../auth/AuthContext';
import { useDebounce } from '../lib/useDebounce';
import type {
  BomMaterial,
  ImportLogRow,
  ImportResult,
  ImportType,
  MaterialCatalogHealth,
  MaterialCatalogRebuildResult,
  MaterialManageList,
  MaterialManageRow,
  MaterialManageUpdate,
  MaterialSearchRow,
  MaterialType,
  PartNumber,
  PlanManageCreate,
  PlanManageList,
  PlanManageRow,
  PlanManageUpdate,
  PlanImportJob,
  PlanImportStatus,
  ProductionLine,
  RequestScope,
  StockManageCreate,
  StockManageList,
  StockManageRow,
  StockManageUpdate,
} from '../api/types';

const TYPE_LABEL: Record<ImportType, string> = {
  plan: 'Weekly plan',
  lt10: 'LT10 stock',
  materials: 'Materials master',
};

const MATERIAL_TYPE_OPTIONS: { value: MaterialType | ''; label: string }[] = [
  { value: '', label: '—' },
  { value: 'FERT', label: 'FERT (finished good)' },
  { value: 'HALB', label: 'HALB (semi-finished)' },
  { value: 'ROH', label: 'ROH (raw material)' },
];

// Which request screen should offer this material: preparation area only (it
// needs to be prepped into a HALB before it can go to the line), team leader
// only (ready-to-use, feeds straight to assembly), or both. Unclassified (—)
// stays visible in BOTH pickers until someone sets it.
const REQUEST_SCOPE_OPTIONS: { value: RequestScope | ''; label: string }[] = [
  { value: '', label: 'Unclassified (shown to both)' },
  { value: 'PREP', label: 'Preparation only' },
  { value: 'TL', label: 'Team leader only' },
  { value: 'BOTH', label: 'Both' },
];

const DAY_LABELS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

type Outcome = { severity: 'success' | 'error'; message: string };
type ImportTabValue = 'import' | 'stock' | 'materials' | 'plan';

interface PlanGridRow {
  key: string;
  lineName: string;
  partNumber: string;
  materialCode: string;
  description: string | null;
  dayCells: Array<PlanManageRow | null>;
}

function formatTimestamp(iso: string): string {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

function isImportOk(status: string | null | undefined): boolean {
  return status === 'OK';
}

function startOfWeekMonday(date: Date): Date {
  const d = new Date(date);
  d.setHours(0, 0, 0, 0);
  const day = d.getDay();
  const delta = (day + 6) % 7;
  d.setDate(d.getDate() - delta);
  return d;
}

function addDaysSafe(date: Date, days: number): Date {
  const d = new Date(date);
  d.setDate(d.getDate() + days);
  return d;
}

function isoWeekNumber(date: Date): number {
  const d = new Date(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()));
  // ISO week: Thursday determines the year of the week.
  d.setUTCDate(d.getUTCDate() + 4 - (d.getUTCDay() || 7));
  const yearStart = new Date(Date.UTC(d.getUTCFullYear(), 0, 1));
  return Math.ceil((((d.getTime() - yearStart.getTime()) / 86400000) + 1) / 7);
}

function parsePlanWeekStartFromMessage(message: string | null | undefined, importedAt: string): Date | null {
  if (!message) return null;
  // Example: "2109 rows, week Jun 22–Jun 28, 72 lines, 1126 materials"
  const match = message.match(/week\s+([A-Za-z]{3})\s+(\d{1,2})/i);
  if (!match) return null;

  const monthAbbr = match[1].toLowerCase();
  const day = Number(match[2]);
  if (!Number.isFinite(day)) return null;

  const months: Record<string, number> = {
    jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5,
    jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11,
  };
  const month = months[monthAbbr];
  if (month === undefined) return null;

  const imported = new Date(importedAt);
  const importedYear = Number.isNaN(imported.getTime()) ? new Date().getFullYear() : imported.getFullYear();

  let candidate = new Date(importedYear, month, day);
  const diffDays = (candidate.getTime() - imported.getTime()) / 86400000;
  if (diffDays > 200) {
    candidate = new Date(importedYear - 1, month, day);
  } else if (diffDays < -200) {
    candidate = new Date(importedYear + 1, month, day);
  }
  return startOfWeekMonday(candidate);
}

function expectedOperationalWeekStart(now: Date): Date {
  // Sunday imports are usually preparing Monday go-live, so target next week.
  if (now.getDay() === 0) {
    return startOfWeekMonday(addDaysSafe(now, 1));
  }
  return startOfWeekMonday(now);
}

function weekStart(date: Date): Date {
  const d = new Date(date);
  d.setHours(0, 0, 0, 0);
  const delta = (d.getDay() + 6) % 7;
  d.setDate(d.getDate() - delta);
  return d;
}

function addDays(date: Date, days: number): Date {
  const d = new Date(date);
  d.setDate(d.getDate() + days);
  return d;
}

function toYmd(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function dayIndexFromYmd(ymd: string): number {
  const d = new Date(`${ymd}T00:00:00`);
  const js = d.getDay();
  return js === 0 ? 6 : js - 1;
}

function UploadCard({
  endpoint,
  type,
  title,
  description,
  icon,
  background = false,
}: {
  endpoint: string;
  type: ImportType;
  title: string;
  description: string;
  icon: React.ReactNode;
  background?: boolean;
}) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [jobId, setJobId] = useState<number | null>(null);
  const [progress, setProgress] = useState(0);
  const [outcome, setOutcome] = useState<Outcome | null>(null);

  const mutation = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append('file', file);
      const { data } = await apiClient.post<ImportResult | PlanImportJob>(endpoint, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      return data;
    },
    onSuccess: (data) => {
      if (background) {
        setJobId((data as PlanImportJob).job_id);
      } else {
        setOutcome({ severity: 'success', message: (data as ImportResult).message });
        queryClient.invalidateQueries({ queryKey: ['import-history'] });
      }
    },
    onError: (error) => {
      setOutcome({ severity: 'error', message: apiErrorMessage(error, 'Import failed.') });
      queryClient.invalidateQueries({ queryKey: ['import-history'] });
    },
  });

  const statusQuery = useQuery({
    queryKey: ['plan-import-status', jobId],
    enabled: background && jobId !== null && outcome === null,
    queryFn: async () => {
      const { data } = await apiClient.get<PlanImportStatus>(`/imports/plan/status/${jobId}`);
      return data;
    },
    refetchInterval: (query) => {
      const s = query.state.data?.status;
      return s === 'OK' || s === 'FAILED' ? false : 2000;
    },
  });

  useEffect(() => {
    const s = statusQuery.data?.status;
    if (s !== 'OK' && s !== 'FAILED') return;
    setProgress(100);
    setOutcome({
      severity: s === 'OK' ? 'success' : 'error',
      message: statusQuery.data?.message ?? (s === 'OK' ? 'Import complete.' : 'Import failed.'),
    });
    setJobId(null);
    queryClient.invalidateQueries({ queryKey: ['import-history'] });
  }, [statusQuery.data?.status, statusQuery.data?.message, queryClient]);

  const importing = mutation.isPending || (background && jobId !== null && outcome === null);
  useEffect(() => {
    if (!importing) return;
    const timer = setInterval(() => setProgress((p) => Math.min(p + 7, 95)), 600);
    return () => clearInterval(timer);
  }, [importing]);

  function pick(file: File | undefined) {
    if (!file) return;
    setFileName(file.name);
    setOutcome(null);
    setJobId(null);
    setProgress(background ? 5 : 0);
    mutation.mutate(file);
  }

  const buttonLabel = importing
    ? background
      ? `Importing... ${progress}%`
      : 'Importing...'
    : `Choose ${TYPE_LABEL[type]} Excel`;

  return (
    <Paper
      sx={{
        p: 3,
        flex: 1,
        minWidth: 300,
        borderStyle: 'dashed',
        borderWidth: 2,
        borderColor: 'primary.light',
      }}
    >
      <Stack spacing={2}>
        <Stack spacing={1} alignItems="center" textAlign="center">
          <Box sx={{ color: 'primary.main', fontSize: 42, lineHeight: 1 }}>{icon}</Box>
          <Box>
            <Typography variant="h2">{title}</Typography>
            <Typography variant="body2" color="text.secondary">
              {description}
            </Typography>
          </Box>
        </Stack>

        <input
          ref={inputRef}
          type="file"
          accept=".xlsx,.xls"
          hidden
          onChange={(e) => {
            pick(e.target.files?.[0]);
            e.target.value = '';
          }}
        />

        <Button
          variant="contained"
          startIcon={importing ? <CircularProgress size={18} color="inherit" /> : <UploadFileIcon />}
          disabled={importing}
          onClick={() => inputRef.current?.click()}
          fullWidth
        >
          {buttonLabel}
        </Button>

        {fileName && !importing && (
          <Typography variant="caption" color="text.secondary">
            Last file: {fileName}
          </Typography>
        )}

        {outcome && (
          <Alert severity={outcome.severity} onClose={() => setOutcome(null)}>
            {outcome.message}
          </Alert>
        )}
      </Stack>
    </Paper>
  );
}

function WarehouseStockImportPage() {
  const queryClient = useQueryClient();
  const historyQuery = useQuery({
    queryKey: ['import-history'],
    queryFn: async () => {
      const { data } = await apiClient.get<ImportLogRow[]>('/imports/history');
      return data;
    },
  });
  const rows = historyQuery.data ?? [];
  const [triggerJobId, setTriggerJobId] = useState<number | null>(null);
  const [triggerMessage, setTriggerMessage] = useState<string | null>(null);

  const triggerMutation = useMutation({
    mutationFn: async () => {
      const { data } = await apiClient.post<PlanImportJob>('/imports/lt10/trigger');
      return data;
    },
    onSuccess: (data) => {
      setTriggerJobId(data.job_id);
      setTriggerMessage('LT10 refresh queued. Waiting for the automation job to finish…');
    },
    onError: (error) => {
      setTriggerMessage(apiErrorMessage(error, 'LT10 refresh could not be triggered.'));
    },
  });

  const triggerStatusQuery = useQuery({
    queryKey: ['lt10-trigger-status', triggerJobId],
    enabled: triggerJobId !== null,
    queryFn: async () => {
      const { data } = await apiClient.get<PlanImportStatus>(`/imports/lt10/status/${triggerJobId}`);
      return data;
    },
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === 'OK' || status === 'FAILED' ? false : 2000;
    },
  });

  useEffect(() => {
    const status = triggerStatusQuery.data?.status;
    if (status === 'OK' || status === 'FAILED') {
      setTriggerMessage(
        triggerStatusQuery.data?.message ??
          (status === 'OK' ? 'LT10 refresh completed.' : 'LT10 refresh failed.'),
      );
      setTriggerJobId(null);
      queryClient.invalidateQueries({ queryKey: ['import-history'] });
    }
  }, [triggerStatusQuery.data?.status, triggerStatusQuery.data?.message, queryClient]);

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5" gutterBottom>Update LT10 stock</Typography>
        <Typography color="text.secondary">
          Upload the latest SAP LT10 export when a box cannot be found. This replaces the live stock snapshot for everyone.
        </Typography>
      </Box>

      <Paper sx={{ p: 3 }}>
        <Stack spacing={2}>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ xs: 'stretch', sm: 'center' }}>
            <Button
              variant="contained"
              color="primary"
              size="large"
              disabled={triggerMutation.isPending || triggerStatusQuery.isFetching}
              onClick={() => triggerMutation.mutate()}
            >
              {triggerMutation.isPending || triggerStatusQuery.isFetching
                ? 'Refreshing LT10…'
                : 'Refresh LT10 now'}
            </Button>
            <Typography variant="body2" color="text.secondary">
              One-click trigger for the SAP LT10 automation worker.
            </Typography>
          </Stack>

          {triggerMessage && (
            <Alert severity={triggerStatusQuery.data?.status === 'FAILED' || triggerMutation.isError ? 'error' : 'success'}>
              {triggerMessage}
            </Alert>
          )}
        </Stack>
      </Paper>

      <UploadCard
        endpoint="/imports/lt10"
        type="lt10"
        title="Upload LT10 stock"
        description="Replaces the current stock snapshot used for HU scanning."
        icon={<Inventory2Icon color="primary" sx={{ fontSize: 36 }} />}
      />
      <Box>
        <Typography variant="h6" gutterBottom>LT10 upload history</Typography>
        {historyQuery.isError && (
          <Alert severity="error">{apiErrorMessage(historyQuery.error, 'Failed to load LT10 history.')}</Alert>
        )}
        <Paper>
          {historyQuery.isLoading ? <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}><CircularProgress /></Box> : (
            <TableContainer>
              <Table size="small">
                <TableHead><TableRow>
                  <TableCell>When</TableCell><TableCell>File</TableCell><TableCell>By</TableCell>
                  <TableCell align="right">Rows</TableCell><TableCell>Status</TableCell><TableCell>Detail</TableCell>
                </TableRow></TableHead>
                <TableBody>
                  {rows.filter((row) => row.import_type === 'lt10').map((row) => (
                    <TableRow key={row.id} hover>
                      <TableCell>{formatTimestamp(row.imported_at)}</TableCell>
                      <TableCell>{row.source_file ?? '-'}</TableCell>
                      <TableCell>{row.imported_by_name ?? '-'}</TableCell>
                      <TableCell align="right">{row.rows_loaded ?? '-'}</TableCell>
                      <TableCell>{row.status ?? '-'}</TableCell>
                      <TableCell>{row.message ?? '-'}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </Paper>
      </Box>
    </Stack>
  );
}

function FullImportPage() {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'));
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<ImportTabValue>('import');

  const historyQuery = useQuery({
    queryKey: ['import-history'],
    queryFn: async () => {
      const { data } = await apiClient.get<ImportLogRow[]>('/imports/history');
      return data;
    },
  });

  const rows = historyQuery.data ?? [];

  const latestPlan = useMemo(
    () => rows.find((r) => r.import_type === 'plan') ?? null,
    [rows],
  );
  const latestLt10 = useMemo(
    () => rows.find((r) => r.import_type === 'lt10') ?? null,
    [rows],
  );

  const planWeekStart = useMemo(
    () => (latestPlan ? parsePlanWeekStartFromMessage(latestPlan.message, latestPlan.imported_at) : null),
    [latestPlan],
  );
  const expectedWeekStart = useMemo(() => expectedOperationalWeekStart(new Date()), []);

  const planWeekNo = planWeekStart ? isoWeekNumber(planWeekStart) : null;
  const expectedWeekNo = isoWeekNumber(expectedWeekStart);
  const planMatchesExpectedWeek =
    planWeekStart !== null &&
    toYmd(planWeekStart) === toYmd(expectedWeekStart);

  const importReady =
    isImportOk(latestPlan?.status) &&
    isImportOk(latestLt10?.status) &&
    planMatchesExpectedWeek;

  const goLiveIssues: string[] = [];
  if (!latestPlan) goLiveIssues.push('Weekly plan import is missing.');
  else if (!isImportOk(latestPlan.status)) goLiveIssues.push('Weekly plan import is not OK.');
  if (!latestLt10) goLiveIssues.push('LT10 stock import is missing.');
  else if (!isImportOk(latestLt10.status)) goLiveIssues.push('LT10 stock import is not OK.');
  if (latestPlan && !planMatchesExpectedWeek) {
    goLiveIssues.push(`Plan week does not match expected production week (expected week ${expectedWeekNo}).`);
  }

  const [stockSearch, setStockSearch] = useState('');
  const debouncedStockSearch = useDebounce(stockSearch, 300);
  const [editingStockId, setEditingStockId] = useState<number | null>(null);
  const [stockDraft, setStockDraft] = useState<{ quantity: string; storage_bin: string; batch: string } | null>(null);
  const [deleteStockId, setDeleteStockId] = useState<number | null>(null);
  const [addStockOpen, setAddStockOpen] = useState(false);
  const [newStock, setNewStock] = useState({
    material_code: '',
    hu: '',
    storage_bin: '',
    storage_type: '',
    batch: '',
    quantity: '',
  });
  const debouncedMaterialCode = useDebounce(newStock.material_code, 300);

  const stockQuery = useQuery({
    queryKey: ['stock-manage', debouncedStockSearch],
    queryFn: async () => {
      const q = debouncedStockSearch.trim();
      const { data } = await apiClient.get<StockManageList>('/stock/manage', {
        params: {
          page: 1,
          page_size: q ? 50 : 100,
          ...(q ? { q } : {}),
        },
      });
      return data;
    },
  });

  const filteredStockRows = stockQuery.data?.items ?? [];

  const materialHintsQuery = useQuery({
    queryKey: ['stock-material-hints', debouncedMaterialCode],
    enabled: debouncedMaterialCode.trim().length >= 1,
    queryFn: async () => {
      const { data } = await apiClient.get<MaterialSearchRow[]>('/stock-control/material-search', {
        params: { q: debouncedMaterialCode.trim() },
      });
      return data;
    },
  });

  // Show the material's real unit (PC, M, KG, ...) while creating a stock row, so
  // quantity is never entered blind — matched by exact code from the search hints.
  const matchedMaterial = (materialHintsQuery.data ?? []).find(
    (m) => m.material_code.trim().toUpperCase() === newStock.material_code.trim().toUpperCase(),
  ) ?? null;
  const selectedMaterialUom = matchedMaterial?.uom ?? null;

  const createStockMutation = useMutation({
    mutationFn: async (payload: StockManageCreate) => {
      const { data } = await apiClient.post<StockManageRow>('/stock/manage', payload);
      return data;
    },
    onSuccess: () => {
      setAddStockOpen(false);
      setNewStock({ material_code: '', hu: '', storage_bin: '', storage_type: '', batch: '', quantity: '' });
      queryClient.invalidateQueries({ queryKey: ['stock-manage'] });
    },
  });

  const updateStockMutation = useMutation({
    mutationFn: async ({ id, payload }: { id: number; payload: StockManageUpdate }) => {
      const { data } = await apiClient.patch<StockManageRow>(`/stock/manage/${id}`, payload);
      return data;
    },
    onSuccess: () => {
      setEditingStockId(null);
      setStockDraft(null);
      queryClient.invalidateQueries({ queryKey: ['stock-manage'] });
    },
  });

  const deleteStockMutation = useMutation({
    mutationFn: async (id: number) => {
      await apiClient.delete(`/stock/manage/${id}`);
    },
    onSuccess: () => {
      setDeleteStockId(null);
      queryClient.invalidateQueries({ queryKey: ['stock-manage'] });
    },
  });

  const [materialSearch, setMaterialSearch] = useState('');
  const debouncedMaterialSearch = useDebounce(materialSearch, 300);
  const [editingMaterialCode, setEditingMaterialCode] = useState<string | null>(null);
  const [materialDraft, setMaterialDraft] = useState<{ description: string; uom: string; material_type: MaterialType | ''; request_scope: RequestScope | '' } | null>(null);

  const materialsQuery = useQuery({
    queryKey: ['materials-manage', debouncedMaterialSearch],
    queryFn: async () => {
      const q = debouncedMaterialSearch.trim();
      const { data } = await apiClient.get<MaterialManageList>('/materials/manage', {
        params: {
          page: 1,
          page_size: q ? 50 : 100,
          ...(q ? { q } : {}),
        },
      });
      return data;
    },
  });

  const filteredMaterialRows = materialsQuery.data?.items ?? [];

  const updateMaterialMutation = useMutation({
    mutationFn: async ({ materialCode, payload }: { materialCode: string; payload: MaterialManageUpdate }) => {
      const { data } = await apiClient.patch<MaterialManageRow>(`/materials/manage/${materialCode}`, payload);
      return data;
    },
    onSuccess: () => {
      setEditingMaterialCode(null);
      setMaterialDraft(null);
      queryClient.invalidateQueries({ queryKey: ['materials-manage'] });
      queryClient.invalidateQueries({ queryKey: ['stock-material-hints'] });
    },
  });

  const [rebuildOutcome, setRebuildOutcome] = useState<string | null>(null);

  const catalogHealthQuery = useQuery({
    queryKey: ['material-catalog-health'],
    queryFn: async () => {
      const { data } = await apiClient.get<MaterialCatalogHealth>('/imports/material-catalog/health');
      return data;
    },
  });

  const rebuildCatalogMutation = useMutation({
    mutationFn: async () => {
      const { data } = await apiClient.post<MaterialCatalogRebuildResult>('/imports/material-catalog/rebuild');
      return data;
    },
    onSuccess: (data) => {
      setRebuildOutcome(
        `${data.created} material(s) added, ${data.updated_from_history} updated from feed history (${data.total_references_seen} references checked).`,
      );
      queryClient.invalidateQueries({ queryKey: ['material-catalog-health'] });
      queryClient.invalidateQueries({ queryKey: ['materials-manage'] });
    },
  });

  const [weekAnchor, setWeekAnchor] = useState<Date>(() => weekStart(new Date()));
  const [planDeleteKey, setPlanDeleteKey] = useState<string | null>(null);
  const [editingPlanId, setEditingPlanId] = useState<number | null>(null);
  const [editingPlanQty, setEditingPlanQty] = useState('');
  const [addPlanOpen, setAddPlanOpen] = useState(false);
  const [newPlan, setNewPlan] = useState<{ line_id: number | ''; part_number_id: number | ''; material_code: string; dayQty: string[] }>({
    line_id: '',
    part_number_id: '',
    material_code: '',
    dayQty: ['0', '0', '0', '0', '0', '0'],
  });

  const weekStartYmd = toYmd(weekAnchor);
  const weekEndYmd = toYmd(addDays(weekAnchor, 5));

  const planQuery = useQuery({
    queryKey: ['plan-manage', weekStartYmd],
    queryFn: async () => {
      const { data } = await apiClient.get<PlanManageList>('/plan/manage', {
        params: { week: weekStartYmd },
      });
      return data;
    },
  });

  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  const partNumbersQuery = useQuery({
    queryKey: ['part-numbers', newPlan.line_id],
    enabled: newPlan.line_id !== '',
    queryFn: async () => {
      const { data } = await apiClient.get<PartNumber[]>('/part-numbers', {
        params: { line_id: newPlan.line_id },
      });
      return data;
    },
  });

  const planMaterialsQuery = useQuery({
    queryKey: ['pn-bom-materials', newPlan.part_number_id],
    enabled: newPlan.part_number_id !== '',
    queryFn: async () => {
      const { data } = await apiClient.get<BomMaterial[]>(`/part-numbers/${newPlan.part_number_id}/bom-materials`);
      return data;
    },
  });

  const updatePlanMutation = useMutation({
    mutationFn: async ({ id, payload }: { id: number; payload: PlanManageUpdate }) => {
      const { data } = await apiClient.patch<PlanManageRow>(`/plan/manage/${id}`, payload);
      return data;
    },
    onSuccess: () => {
      setEditingPlanId(null);
      setEditingPlanQty('');
      queryClient.invalidateQueries({ queryKey: ['plan-manage'] });
    },
  });

  const createPlanMutation = useMutation({
    mutationFn: async (payload: PlanManageCreate) => {
      const { data } = await apiClient.post<PlanManageRow>('/plan/manage', payload);
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['plan-manage'] });
    },
  });

  const deletePlanMutation = useMutation({
    mutationFn: async (id: number) => {
      await apiClient.delete(`/plan/manage/${id}`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['plan-manage'] });
    },
  });

  const groupedPlanRows: PlanGridRow[] = (() => {
    const items = planQuery.data?.items ?? [];
    const map = new Map<string, PlanGridRow>();
    for (const row of items) {
      const key = `${row.line_id}|${row.part_number_id ?? 'none'}|${row.material_code}`;
      if (!map.has(key)) {
        map.set(key, {
          key,
          lineName: row.line_name,
          partNumber: row.part_number ?? '—',
          materialCode: row.material_code,
          description: row.description,
          dayCells: [null, null, null, null, null, null],
        });
      }
      const idx = dayIndexFromYmd(row.plan_date);
      if (idx >= 0 && idx < 6) map.get(key)!.dayCells[idx] = row;
    }
    return Array.from(map.values()).sort((a, b) => a.key.localeCompare(b.key));
  })();

  async function submitNewPlanLine() {
    if (newPlan.line_id === '' || newPlan.part_number_id === '' || newPlan.material_code.trim() === '') return;
    const jobs: Promise<unknown>[] = [];
    for (let idx = 0; idx < 6; idx++) {
      const qty = Number(newPlan.dayQty[idx]);
      if (!Number.isFinite(qty) || qty <= 0) continue;
      jobs.push(
        createPlanMutation.mutateAsync({
          plan_date: toYmd(addDays(weekAnchor, idx)),
          line_id: newPlan.line_id,
          part_number_id: newPlan.part_number_id,
          material_code: newPlan.material_code,
          qty_needed_today: qty,
        }),
      );
    }
    if (jobs.length === 0) return;
    await Promise.all(jobs);
    setAddPlanOpen(false);
    setNewPlan({ line_id: '', part_number_id: '', material_code: '', dayQty: ['0', '0', '0', '0', '0', '0'] });
  }

  async function deletePlanGroup(row: PlanGridRow) {
    const ids = row.dayCells.filter(Boolean).map((c) => c!.id);
    for (const id of ids) {
      await deletePlanMutation.mutateAsync(id);
    }
    setPlanDeleteKey(null);
  }

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5" gutterBottom>
          Import
        </Typography>
        <Typography color="text.secondary">
          Upload the weekly plan and LT10 stock, and manage live stock/plan data.
        </Typography>
      </Box>

      <Paper sx={{ px: 2, pt: 1 }}>
        <Tabs value={tab} onChange={(_, v) => setTab(v)}>
          <Tab value="import" label="Import" />
          <Tab value="stock" label="Stock editor" />
          <Tab value="materials" label="Materials" />
          <Tab value="plan" label="Plan editor" />
        </Tabs>
      </Paper>

      {tab === 'import' && (
        <>
          <Paper sx={{ p: 2.5, border: '1px solid', borderColor: importReady ? 'success.light' : 'warning.light' }}>
            <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }}>
              <Box sx={{ flexGrow: 1 }}>
                <Typography variant="h6">Go-live checklist</Typography>
                <Typography variant="body2" color="text.secondary">
                  Confirm both imports are OK before starting production requests.
                </Typography>
              </Box>
              <Chip
                color={importReady ? 'success' : 'warning'}
                label={importReady ? `Ready for week ${expectedWeekNo}` : 'Action needed'}
              />
            </Stack>

            <Stack spacing={1.25} sx={{ mt: 2 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
                <Typography variant="body2">
                  Expected production week: Week {expectedWeekNo}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {toYmd(expectedWeekStart)} to {toYmd(addDaysSafe(expectedWeekStart, 6))}
                </Typography>
              </Box>

              <Alert severity={planMatchesExpectedWeek ? 'success' : 'warning'} sx={{ py: 0.5 }}>
                Plan week detected: {planWeekNo ? `Week ${planWeekNo}` : 'Unknown'}
                {' · '}
                Expected: Week {expectedWeekNo}
                {!planMatchesExpectedWeek && planWeekNo ? ' · Mismatch, please import the expected week plan.' : ''}
                {!latestPlan ? ' · No plan import found yet.' : ''}
              </Alert>

              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
                <Typography variant="body2">
                  Weekly plan import: {latestPlan ? (isImportOk(latestPlan.status) ? 'OK' : latestPlan.status) : 'Missing'}
                  {planWeekNo ? ` (Week ${planWeekNo})` : ''}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {latestPlan ? formatTimestamp(latestPlan.imported_at) : 'No plan import yet'}
                </Typography>
              </Box>

              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
                <Typography variant="body2">
                  LT10 stock import: {latestLt10 ? (isImportOk(latestLt10.status) ? 'OK' : latestLt10.status) : 'Missing'}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {latestLt10 ? formatTimestamp(latestLt10.imported_at) : 'No LT10 import yet'}
                </Typography>
              </Box>
            </Stack>

            {!planMatchesExpectedWeek && latestPlan && (
              <Alert severity="warning" sx={{ mt: 2 }}>
                Latest plan appears to target a different week than the expected production week.
                Please import the weekly plan for Week {expectedWeekNo} before go-live.
              </Alert>
            )}

            {planWeekStart === null && latestPlan && (
              <Alert severity="info" sx={{ mt: 2 }}>
                Could not detect week from the plan import message. Verify the imported file dates manually.
              </Alert>
            )}

            {!importReady && (
              <Alert severity="error" sx={{ mt: 2 }}>
                <Typography variant="body2" sx={{ fontWeight: 700, mb: 0.5 }}>
                  Go-live blocked
                </Typography>
                {goLiveIssues.map((issue) => (
                  <Typography key={issue} variant="body2">
                    • {issue}
                  </Typography>
                ))}
              </Alert>
            )}
          </Paper>

          <Stack direction={{ xs: 'column', md: 'row' }} spacing={3}>
            <UploadCard
              endpoint="/imports/plan"
              type="plan"
              background
              title="Upload weekly plan"
              description="Loads lines, part numbers, materials, BOM, and weekly plan."
              icon={<EventNoteIcon color="primary" sx={{ fontSize: 36 }} />}
            />
            <UploadCard
              endpoint="/imports/lt10"
              type="lt10"
              title="Upload LT10 stock"
              description="Replaces the current stock snapshot."
              icon={<Inventory2Icon color="primary" sx={{ fontSize: 36 }} />}
            />
            <UploadCard
              endpoint="/imports/materials"
              type="materials"
              title="Upload Materials master"
              description="Bulk-fixes description/unit/type (FERT/HALB/ROH). Upserts only — never deletes."
              icon={<Inventory2Icon color="primary" sx={{ fontSize: 36 }} />}
            />
          </Stack>

          <Box>
            <Typography variant="h6" gutterBottom>
              Import history
            </Typography>
            {historyQuery.isError && (
              <Alert severity="error">{apiErrorMessage(historyQuery.error, 'Failed to load import history.')}</Alert>
            )}
            <Paper>
              {historyQuery.isLoading ? (
                <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
                  <CircularProgress />
                </Box>
              ) : rows.length === 0 ? (
                <Box sx={{ py: 6, textAlign: 'center' }}>
                  <Typography color="text.secondary">No imports yet.</Typography>
                </Box>
              ) : (
                <TableContainer>
                  <Table size="small">
                    <TableHead>
                      <TableRow>
                        <TableCell>When</TableCell>
                        <TableCell>Type</TableCell>
                        <TableCell>File</TableCell>
                        <TableCell>By</TableCell>
                        <TableCell align="right">Rows</TableCell>
                        <TableCell>Status</TableCell>
                        <TableCell>Detail</TableCell>
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {rows.map((row) => (
                        <TableRow key={row.id} hover>
                          <TableCell>{formatTimestamp(row.imported_at)}</TableCell>
                          <TableCell>{row.import_type ? TYPE_LABEL[row.import_type] : '—'}</TableCell>
                          <TableCell>{row.source_file ?? '—'}</TableCell>
                          <TableCell>{row.imported_by_name ?? '—'}</TableCell>
                          <TableCell align="right">{row.rows_loaded ?? '—'}</TableCell>
                          <TableCell>
                            <Chip size="small" color={row.status === 'OK' ? 'success' : 'error'} label={row.status ?? '—'} />
                          </TableCell>
                          <TableCell><Typography variant="caption">{row.message ?? '—'}</Typography></TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </TableContainer>
              )}
            </Paper>
          </Box>
        </>
      )}

      {tab === 'stock' && (
        <>
          <Alert severity="warning">Changes take effect immediately and affect live operations</Alert>
          <Paper sx={{ p: 2 }}>
            <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }}>
              <TextField label="Search material code or HU" value={stockSearch} onChange={(e) => setStockSearch(e.target.value)} sx={{ flexGrow: 1 }} />
              <Button variant="contained" onClick={() => setAddStockOpen(true)}>Add stock row</Button>
            </Stack>
          </Paper>

          <Paper>
            {stockQuery.isLoading ? (
              <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}><CircularProgress /></Box>
            ) : stockQuery.isError ? (
              <Alert severity="error">{apiErrorMessage(stockQuery.error, 'Failed to load stock rows.')}</Alert>
            ) : (
              <TableContainer>
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>HU</TableCell>
                      <TableCell>Material code</TableCell>
                      <TableCell>Description</TableCell>
                      <TableCell>Bin</TableCell>
                      <TableCell>Batch</TableCell>
                      <TableCell align="right">Qty</TableCell>
                      <TableCell>Last updated</TableCell>
                      <TableCell align="right">Actions</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {filteredStockRows.map((row) => {
                      const editing = editingStockId === row.id;
                      return (
                        <TableRow key={row.id} hover>
                          <TableCell>{row.hu}</TableCell>
                          <TableCell>{row.material_code}</TableCell>
                          <TableCell>{row.description ?? '—'}</TableCell>
                          <TableCell>{editing ? (
                            <TextField size="small" value={stockDraft?.storage_bin ?? ''} onChange={(e) => setStockDraft((p) => p ? { ...p, storage_bin: e.target.value } : p)} />
                          ) : (row.storage_bin ?? '—')}</TableCell>
                          <TableCell>{editing ? (
                            <TextField size="small" value={stockDraft?.batch ?? ''} onChange={(e) => setStockDraft((p) => p ? { ...p, batch: e.target.value } : p)} />
                          ) : (row.batch || '—')}</TableCell>
                          <TableCell align="right">{editing ? (
                            <TextField size="small" type="number" value={stockDraft?.quantity ?? ''} onChange={(e) => setStockDraft((p) => p ? { ...p, quantity: e.target.value } : p)} sx={{ width: 100 }} />
                          ) : row.quantity}</TableCell>
                          <TableCell>{formatTimestamp(row.last_updated)}</TableCell>
                          <TableCell align="right">
                            {editing ? (
                              <Stack direction="row" spacing={1} justifyContent="flex-end">
                                <IconButton color="primary" onClick={() => {
                                  const qty = Number(stockDraft?.quantity ?? '');
                                  if (!Number.isFinite(qty) || qty < 0) return;
                                  updateStockMutation.mutate({ id: row.id, payload: { quantity: qty, storage_bin: stockDraft?.storage_bin ?? '', batch: stockDraft?.batch ?? '' } });
                                }}><SaveIcon fontSize="small" /></IconButton>
                                <IconButton onClick={() => { setEditingStockId(null); setStockDraft(null); }}><CloseIcon fontSize="small" /></IconButton>
                              </Stack>
                            ) : (
                              <Stack direction="row" spacing={1} justifyContent="flex-end">
                                <IconButton onClick={() => { setEditingStockId(row.id); setStockDraft({ quantity: String(row.quantity), storage_bin: row.storage_bin ?? '', batch: row.batch ?? '' }); }}><EditIcon fontSize="small" /></IconButton>
                                <IconButton color="error" onClick={() => setDeleteStockId(row.id)}><DeleteOutlineIcon fontSize="small" /></IconButton>
                              </Stack>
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
        </>
      )}

      {tab === 'materials' && (
        <>
          <Alert severity="info">
            Description, unit of measure, type, and "requested by" are normally set automatically by the weekly plan / LT10 imports.
            Use the inline edit below for one-off fixes, or upload a Materials master Excel (Import tab) to bulk-correct many rows at once.
          </Alert>

          <Paper sx={{ p: 2 }}>
            <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }}>
              <Box sx={{ flexGrow: 1 }}>
                <Typography variant="subtitle2">Material catalog health</Typography>
                {catalogHealthQuery.isLoading ? (
                  <Typography variant="body2" color="text.secondary">Checking…</Typography>
                ) : catalogHealthQuery.data ? (
                  <Typography variant="body2" color="text.secondary">
                    {catalogHealthQuery.data.total_materials} materials in catalog · {catalogHealthQuery.data.references_in_operations} referenced by feeding data
                    {catalogHealthQuery.data.missing_in_catalog > 0
                      ? ` · ${catalogHealthQuery.data.missing_in_catalog} seen in feeding data but missing from the catalog`
                      : ' · none missing'}
                  </Typography>
                ) : null}
              </Box>
              {catalogHealthQuery.data && catalogHealthQuery.data.missing_in_catalog > 0 && (
                <Chip color="warning" label={`${catalogHealthQuery.data.missing_in_catalog} missing`} />
              )}
              <Button
                variant="outlined"
                disabled={rebuildCatalogMutation.isPending || !catalogHealthQuery.data || catalogHealthQuery.data.missing_in_catalog === 0}
                onClick={() => rebuildCatalogMutation.mutate()}
              >
                {rebuildCatalogMutation.isPending ? 'Adding…' : 'Add missing materials to catalog'}
              </Button>
            </Stack>
            {rebuildOutcome && (
              <Alert severity="success" sx={{ mt: 2 }} onClose={() => setRebuildOutcome(null)}>
                {rebuildOutcome}
              </Alert>
            )}
          </Paper>

          <Paper sx={{ p: 2 }}>
            <TextField
              label="Search material code or description"
              value={materialSearch}
              onChange={(e) => setMaterialSearch(e.target.value)}
              fullWidth
            />
          </Paper>

          <Paper>
            {materialsQuery.isLoading ? (
              <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}><CircularProgress /></Box>
            ) : materialsQuery.isError ? (
              <Alert severity="error">{apiErrorMessage(materialsQuery.error, 'Failed to load materials.')}</Alert>
            ) : (
              <TableContainer>
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Material code</TableCell>
                      <TableCell>Description</TableCell>
                      <TableCell>Unit</TableCell>
                      <TableCell>Type</TableCell>
                      <TableCell>Requested by</TableCell>
                      <TableCell align="right">Actions</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {filteredMaterialRows.map((row) => {
                      const editing = editingMaterialCode === row.material_code;
                      return (
                        <TableRow key={row.material_code} hover>
                          <TableCell>{row.material_code}</TableCell>
                          <TableCell>{editing ? (
                            <TextField size="small" value={materialDraft?.description ?? ''} onChange={(e) => setMaterialDraft((p) => p ? { ...p, description: e.target.value } : p)} sx={{ width: 260 }} />
                          ) : (row.description ?? '—')}</TableCell>
                          <TableCell>{editing ? (
                            <TextField size="small" value={materialDraft?.uom ?? ''} onChange={(e) => setMaterialDraft((p) => p ? { ...p, uom: e.target.value } : p)} sx={{ width: 100 }} />
                          ) : (row.uom ?? (
                            <Chip size="small" color="warning" label="No unit set" />
                          ))}</TableCell>
                          <TableCell>{editing ? (
                            <FormControl size="small" sx={{ width: 190 }}>
                              <Select
                                value={materialDraft?.material_type ?? ''}
                                onChange={(e) => setMaterialDraft((p) => p ? { ...p, material_type: e.target.value as MaterialType | '' } : p)}
                              >
                                {MATERIAL_TYPE_OPTIONS.map((opt) => (
                                  <MenuItem key={opt.value || 'none'} value={opt.value}>{opt.label}</MenuItem>
                                ))}
                              </Select>
                            </FormControl>
                          ) : (row.material_type ?? (
                            <Chip size="small" variant="outlined" label="Not set" />
                          ))}</TableCell>
                          <TableCell>{editing ? (
                            <FormControl size="small" sx={{ width: 220 }}>
                              <Select
                                value={materialDraft?.request_scope ?? ''}
                                onChange={(e) => setMaterialDraft((p) => p ? { ...p, request_scope: e.target.value as RequestScope | '' } : p)}
                              >
                                {REQUEST_SCOPE_OPTIONS.map((opt) => (
                                  <MenuItem key={opt.value || 'none'} value={opt.value}>{opt.label}</MenuItem>
                                ))}
                              </Select>
                            </FormControl>
                          ) : row.request_scope === 'PREP' ? (
                            <Chip size="small" color="info" label="Preparation only" />
                          ) : row.request_scope === 'TL' ? (
                            <Chip size="small" color="secondary" label="Team leader only" />
                          ) : row.request_scope === 'BOTH' ? (
                            <Chip size="small" label="Both" />
                          ) : (
                            <Chip size="small" variant="outlined" label="Unclassified (both)" />
                          )}</TableCell>
                          <TableCell align="right">
                            {editing ? (
                              <Stack direction="row" spacing={1} justifyContent="flex-end">
                                <IconButton color="primary" onClick={() => {
                                  updateMaterialMutation.mutate({
                                    materialCode: row.material_code,
                                    payload: {
                                      description: (materialDraft?.description ?? '').trim() || null,
                                      uom: (materialDraft?.uom ?? '').trim() || null,
                                      material_type: (materialDraft?.material_type || null) as MaterialType | null,
                                      request_scope: (materialDraft?.request_scope || null) as RequestScope | null,
                                    },
                                  });
                                }}><SaveIcon fontSize="small" /></IconButton>
                                <IconButton onClick={() => { setEditingMaterialCode(null); setMaterialDraft(null); }}><CloseIcon fontSize="small" /></IconButton>
                              </Stack>
                            ) : (
                              <IconButton onClick={() => { setEditingMaterialCode(row.material_code); setMaterialDraft({ description: row.description ?? '', uom: row.uom ?? '', material_type: row.material_type ?? '', request_scope: row.request_scope ?? '' }); }}><EditIcon fontSize="small" /></IconButton>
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
        </>
      )}

      {tab === 'plan' && (
        <>
          <Alert severity="warning">Changes take effect immediately and affect live operations</Alert>
          <Paper sx={{ p: 2 }}>
            <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }}>
              <Stack direction="row" spacing={1} alignItems="center">
                <IconButton onClick={() => setWeekAnchor((w) => addDays(w, -7))}><ArrowBackIcon /></IconButton>
                <Typography>Week of {weekStartYmd} - {weekEndYmd}</Typography>
                <IconButton onClick={() => setWeekAnchor((w) => addDays(w, 7))}><ArrowForwardIcon /></IconButton>
              </Stack>
              <Typography variant="body2" color="text.secondary">
                Click a quantity cell to edit, then press Enter to save.
              </Typography>
              <Box sx={{ flexGrow: 1 }} />
              <Button variant="contained" onClick={() => setAddPlanOpen(true)}>Add plan line</Button>
            </Stack>
          </Paper>

          <Paper>
            {planQuery.isLoading ? (
              <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}><CircularProgress /></Box>
            ) : planQuery.isError ? (
              <Alert severity="error">{apiErrorMessage(planQuery.error, 'Failed to load plan rows.')}</Alert>
            ) : (
              <TableContainer>
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Line</TableCell>
                      <TableCell>Part number</TableCell>
                      <TableCell>Material</TableCell>
                      <TableCell>Description</TableCell>
                      {DAY_LABELS.map((d) => <TableCell key={d} align="right">{d}</TableCell>)}
                      <TableCell align="right">Actions</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {groupedPlanRows.map((row) => (
                      <TableRow key={row.key} hover>
                        <TableCell>{row.lineName}</TableCell>
                        <TableCell>{row.partNumber}</TableCell>
                        <TableCell>{row.materialCode}</TableCell>
                        <TableCell>{row.description ?? '—'}</TableCell>
                        {row.dayCells.map((cell, idx) => (
                          <TableCell key={`${row.key}-${idx}`} align="right">
                            {cell && editingPlanId === cell.id ? (
                              <TextField
                                size="small"
                                type="number"
                                value={editingPlanQty}
                                onChange={(e) => setEditingPlanQty(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key !== 'Enter') return;
                                  const qty = Number(editingPlanQty);
                                  if (!Number.isFinite(qty) || qty < 0) return;
                                  updatePlanMutation.mutate({ id: cell.id, payload: { qty_needed_today: qty } });
                                }}
                                sx={{ width: 88 }}
                              />
                            ) : cell ? (
                              <Button
                                size="small"
                                variant="outlined"
                                startIcon={<EditIcon fontSize="small" />}
                                onClick={() => {
                                  setEditingPlanId(cell.id);
                                  setEditingPlanQty(String(cell.qty_needed_today));
                                }}
                                sx={{ minHeight: 36 }}
                              >
                                {cell.qty_needed_today}
                              </Button>
                            ) : '-'}
                          </TableCell>
                        ))}
                        <TableCell align="right">
                          <IconButton color="error" onClick={() => setPlanDeleteKey(row.key)}><DeleteOutlineIcon fontSize="small" /></IconButton>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
            )}
          </Paper>
        </>
      )}

      <Dialog open={addStockOpen} onClose={() => setAddStockOpen(false)} fullWidth fullScreen={isMobile} maxWidth="sm">
        <DialogTitle>Add stock row</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 0.5 }}>
            <TextField label="Material code" value={newStock.material_code} onChange={(e) => setNewStock((p) => ({ ...p, material_code: e.target.value }))} />
            {(materialHintsQuery.data ?? []).slice(0, 6).map((m) => (
              <Button key={m.material_code} size="small" onClick={() => setNewStock((p) => ({ ...p, material_code: m.material_code }))}>
                {m.material_code}{m.description ? ` - ${m.description}` : ''}{m.uom ? ` (${m.uom})` : ''}
              </Button>
            ))}
            <TextField
              label="Unit (from material master)"
              value={
                !newStock.material_code.trim()
                  ? '—'
                  : materialHintsQuery.isFetching
                    ? 'Looking up...'
                    : matchedMaterial
                      ? (selectedMaterialUom ?? 'No unit set for this material')
                      : 'Material code not found'
              }
              disabled
              helperText={
                matchedMaterial && !selectedMaterialUom
                  ? 'This material exists but has no unit recorded in the material master. Ask procurement/admin to set it on import, or proceed without it.'
                  : 'Auto-filled from the material code above; not editable here.'
              }
            />
            <TextField label="HU" value={newStock.hu} onChange={(e) => setNewStock((p) => ({ ...p, hu: e.target.value }))} />
            <TextField label="Bin" value={newStock.storage_bin} onChange={(e) => setNewStock((p) => ({ ...p, storage_bin: e.target.value }))} />
            <TextField label="Storage type" value={newStock.storage_type} onChange={(e) => setNewStock((p) => ({ ...p, storage_type: e.target.value }))} />
            <TextField label="Batch" value={newStock.batch} onChange={(e) => setNewStock((p) => ({ ...p, batch: e.target.value }))} />
            <TextField
              label={selectedMaterialUom ? `Qty (${selectedMaterialUom})` : 'Qty'}
              type="number"
              value={newStock.quantity}
              onChange={(e) => setNewStock((p) => ({ ...p, quantity: e.target.value }))}
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setAddStockOpen(false)}>Cancel</Button>
          <Button
            variant="contained"
            onClick={() => {
              const qty = Number(newStock.quantity);
              if (!Number.isFinite(qty) || qty <= 0) return;
              createStockMutation.mutate({
                material_code: newStock.material_code.trim(),
                hu: newStock.hu.trim(),
                storage_bin: newStock.storage_bin.trim() || null,
                storage_type: newStock.storage_type.trim() || null,
                batch: newStock.batch.trim(),
                quantity: qty,
              });
            }}
          >
            Add
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={deleteStockId !== null} onClose={() => setDeleteStockId(null)} fullScreen={isMobile}>
        <DialogTitle>Delete stock row?</DialogTitle>
        <DialogActions>
          <Button onClick={() => setDeleteStockId(null)}>Cancel</Button>
          <Button color="error" variant="contained" onClick={() => { if (deleteStockId !== null) deleteStockMutation.mutate(deleteStockId); }}>
            Delete
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={addPlanOpen} onClose={() => setAddPlanOpen(false)} fullWidth fullScreen={isMobile} maxWidth="sm">
        <DialogTitle>Add plan line</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 0.5 }}>
            <FormControl fullWidth>
              <InputLabel id="line-select-label">Line</InputLabel>
              <Select
                labelId="line-select-label"
                label="Line"
                value={newPlan.line_id === '' ? '' : newPlan.line_id}
                onChange={(e) => setNewPlan((p) => ({ ...p, line_id: e.target.value === '' ? '' : Number(e.target.value), part_number_id: '', material_code: '' }))}
              >
                {(linesQuery.data ?? []).map((line) => (
                  <MenuItem key={line.id} value={line.id}>{line.name}</MenuItem>
                ))}
              </Select>
            </FormControl>

            <FormControl fullWidth disabled={newPlan.line_id === ''}>
              <InputLabel id="pn-select-label">Part number</InputLabel>
              <Select
                labelId="pn-select-label"
                label="Part number"
                value={newPlan.part_number_id === '' ? '' : newPlan.part_number_id}
                onChange={(e) => setNewPlan((p) => ({ ...p, part_number_id: e.target.value === '' ? '' : Number(e.target.value), material_code: '' }))}
              >
                {(partNumbersQuery.data ?? []).map((pn) => (
                  <MenuItem key={pn.id} value={pn.id}>{pn.part_number}</MenuItem>
                ))}
              </Select>
            </FormControl>

            <FormControl fullWidth disabled={newPlan.part_number_id === ''}>
              <InputLabel id="material-select-label">Material</InputLabel>
              <Select
                labelId="material-select-label"
                label="Material"
                value={newPlan.material_code}
                onChange={(e) => setNewPlan((p) => ({ ...p, material_code: e.target.value }))}
              >
                {(planMaterialsQuery.data ?? []).map((m) => (
                  <MenuItem key={m.material_code} value={m.material_code}>{m.material_code}</MenuItem>
                ))}
              </Select>
            </FormControl>

            <Stack direction="row" spacing={1}>
              {DAY_LABELS.map((label, idx) => (
                <TextField
                  key={label}
                  size="small"
                  label={label}
                  type="number"
                  value={newPlan.dayQty[idx]}
                  onChange={(e) => setNewPlan((p) => {
                    const next = [...p.dayQty];
                    next[idx] = e.target.value;
                    return { ...p, dayQty: next };
                  })}
                />
              ))}
            </Stack>
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setAddPlanOpen(false)}>Cancel</Button>
          <Button variant="contained" onClick={() => { void submitNewPlanLine(); }}>Create</Button>
        </DialogActions>
      </Dialog>

      <Dialog open={planDeleteKey !== null} onClose={() => setPlanDeleteKey(null)} fullScreen={isMobile}>
        <DialogTitle>Delete plan line?</DialogTitle>
        <DialogActions>
          <Button onClick={() => setPlanDeleteKey(null)}>Cancel</Button>
          <Button
            color="error"
            variant="contained"
            onClick={() => {
              const row = groupedPlanRows.find((r) => r.key === planDeleteKey);
              if (row) void deletePlanGroup(row);
            }}
          >
            Delete
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  );
}

export function ImportPage() {
  const { user } = useAuth();
  return user?.role === 'logistics' ? <WarehouseStockImportPage /> : <FullImportPage />;
}

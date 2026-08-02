import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Badge,
  Box,
  Button,
  Chip,
  Fade,
  FormControl,
  IconButton,
  InputAdornment,
  InputLabel,
  MenuItem,
  OutlinedInput,
  Paper,
  Skeleton,
  Select,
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
  useMediaQuery,
  useTheme,
} from '@mui/material';
import type { SelectChangeEvent } from '@mui/material';
import {
  Search as SearchIcon,
  Timer as TimerIcon,
  CheckCircle as CheckCircleIcon,
  Warning as WarningIcon,
  Error as ErrorIcon,
  LocalShipping as LocalShippingIcon,
  Schedule as ScheduleIcon,
  Assessment as AssessmentIcon,
  FilterList as FilterListIcon,
  Clear as ClearIcon,
} from '@mui/icons-material';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type {
  MaterialKpi,
  ProductionLine,
  RequestLineStatus,
  WarehouseQueueItem,
} from '../api/types';
import { useDebounce } from '../lib/useDebounce';

// Configuration
const REFRESH_INTERVAL_MS = 5_000;
const KPI_REFRESH_MS = 30_000;
const LIMIT_MS = 2 * 60 * 60 * 1000;
const WARN_MS = 30 * 60 * 1000;

type BoardStatus = 'OPEN' | 'SENT' | 'IN_PROGRESS';

const STATUS_FILTERS: { value: BoardStatus; label: string; icon: React.ReactNode }[] = [
  { value: 'OPEN', label: 'All Requests', icon: <FilterListIcon fontSize="small" /> },
  { value: 'SENT', label: 'Sent', icon: <LocalShippingIcon fontSize="small" /> },
  { value: 'IN_PROGRESS', label: 'In Progress', icon: <ScheduleIcon fontSize="small" /> },
];

function sourceMeta(role: WarehouseQueueItem['requested_by_role']): {
  label: string;
  chipColor: 'secondary' | 'info' | 'default';
  rowBg: string;
  rowHover: string;
  border: string;
} {
  if (role === 'preparer') {
    return {
      label: 'Preparation',
      chipColor: 'secondary',
      rowBg: '#FAF5FF',
      rowHover: '#F3E8FF',
      border: '#A855F7',
    };
  }
  if (role === 'team_leader') {
    return {
      label: 'Team Leader',
      chipColor: 'info',
      rowBg: '#EFF6FF',
      rowHover: '#DBEAFE',
      border: '#3B82F6',
    };
  }
  return {
    label: 'Other',
    chipColor: 'default',
    rowBg: 'transparent',
    rowHover: 'action.hover',
    border: '#CBD5E1',
  };
}

function lineRoleLabel(item: WarehouseQueueItem): string {
  if (item.requested_by_role === 'preparer') return `Prep: ${item.production_line}`;
  if (item.requested_by_role === 'team_leader') return `TL: ${item.production_line}`;
  return item.production_line;
}

function lineRoleChipSx(role: WarehouseQueueItem['requested_by_role']) {
  if (role === 'preparer') {
    return {
      color: '#7E22CE',
      borderColor: '#C4B5FD',
      bgcolor: '#F5F3FF',
    };
  }
  if (role === 'team_leader') {
    return {
      color: '#1D4ED8',
      borderColor: '#93C5FD',
      bgcolor: '#EFF6FF',
    };
  }
  return {
    color: 'text.secondary',
    borderColor: 'divider',
    bgcolor: 'background.paper',
  };
}

const STATUS_LABEL: Record<RequestLineStatus, { label: string; color: 'info' | 'success' | 'default' | 'warning' }> = {
  SENT: { label: 'Sent', color: 'info' },
  IN_PROGRESS: { label: 'In Progress', color: 'warning' },
  DONE: { label: 'Done', color: 'success' },
  NO_STOCK: { label: 'No Stock', color: 'default' },
  CANCELLED: { label: 'Cancelled', color: 'default' },
};

function formatClock(iso: string): string {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const d = new Date(normalized);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function deadlineMs(requestedAtIso: string): number {
  const normalized = requestedAtIso.endsWith('Z') || requestedAtIso.includes('+')
    ? requestedAtIso
    : `${requestedAtIso}Z`;
  return new Date(normalized).getTime() + LIMIT_MS;
}

function formatRemaining(remainingMs: number): string {
  const totalSec = Math.floor(Math.abs(remainingMs) / 1000);
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  const core = h > 0 ? `${h}h ${String(m).padStart(2, '0')}m` : `${m}m ${String(s).padStart(2, '0')}s`;
  return core;
}

function getTimerStatus(remainingMs: number): 'critical' | 'warning' | 'normal' {
  if (remainingMs <= 0) return 'critical';
  if (remainingMs <= WARN_MS) return 'warning';
  return 'normal';
}

function formatQty(qty: number, uom: string | null): string {
  return `${qty} ${uom ?? 'pc'}`;
}

function StatusChip({ status }: { status: RequestLineStatus }) {
  const config = STATUS_LABEL[status];
  return (
    <Chip
      label={config.label}
      color={config.color}
      size="small"
      sx={{
        fontWeight: 600,
        height: 28,
        '& .MuiChip-label': { px: 1.5 },
      }}
    />
  );
}

function TimerDisplay({ remaining, planned }: { remaining: number; planned: boolean }) {
  if (!planned) return null;
  
  const status = getTimerStatus(remaining);
  const colors = {
    critical: { bg: '#FEE2E2', text: '#991B1B', border: '#FCA5A5' },
    warning: { bg: '#FEF3C7', text: '#92400E', border: '#FCD34D' },
    normal: { bg: '#D1FAE5', text: '#065F46', border: '#6EE7B7' },
  };
  
  const color = colors[status];
  const icon = status === 'critical' ? <ErrorIcon sx={{ fontSize: 18 }} /> :
               status === 'warning' ? <WarningIcon sx={{ fontSize: 18 }} /> :
               <TimerIcon sx={{ fontSize: 18 }} />;

  return (
    <Box
      sx={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 0.7,
        px: 1.2,
        py: 0.45,
        borderRadius: 999,
        bgcolor: color.bg,
        color: color.text,
        border: `1px solid ${color.border}`,
        minWidth: 96,
        justifyContent: 'center',
        whiteSpace: 'nowrap',
      }}
    >
      {icon}
      <Typography
        sx={{
          fontFamily: 'monospace',
          fontSize: '0.82rem',
          fontWeight: 700,
          letterSpacing: '0.2px',
          lineHeight: 1,
          whiteSpace: 'nowrap',
        }}
      >
        {formatRemaining(remaining)}
      </Typography>
    </Box>
  );
}

function KpiDisplay({ item }: { item: WarehouseQueueItem }) {
  const kpiQuery = useQuery({
    queryKey: ['material-kpi', item.material_code, item.production_line_id, item.part_number_id],
    queryFn: async () => {
      const { data } = await apiClient.get<MaterialKpi>('/warehouse/material-kpi', {
        params: {
          material_code: item.material_code,
          line_id: item.production_line_id,
          ...(item.part_number_id != null
            ? { part_number_id: item.part_number_id }
            : {}),
        },
      });
      return data;
    },
    staleTime: KPI_REFRESH_MS,
    refetchInterval: KPI_REFRESH_MS,
    refetchIntervalInBackground: true,
  });

  const kpi = kpiQuery.data;
  const stock = kpi?.stock_qty;
  const fed = kpi?.fed_this_week;
  const still = kpi?.still_to_feed;

  const stockStatus = stock == null ? 'unknown' :
                     stock === 0 ? 'empty' :
                     stock < item.qty_requested ? 'low' : 'ok';

  const statusColors = {
    empty: { color: '#DC2626', bg: '#FEE2E2', label: 'Out of Stock' },
    low: { color: '#D97706', bg: '#FEF3C7', label: 'Low Stock' },
    ok: { color: '#059669', bg: '#D1FAE5', label: 'In Stock' },
    unknown: { color: '#6B7280', bg: '#F3F4F6', label: '—' },
  };

  const currentStatus = statusColors[stockStatus];

  return (
    <Stack spacing={0.4} sx={{ minWidth: 210 }}>
      <Box sx={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 1 }}>
        <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 600 }}>
          Requested
        </Typography>
        <Typography sx={{ fontWeight: 700 }}>
          {formatQty(item.qty_requested, item.uom)}
        </Typography>
      </Box>

      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1 }}>
        <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 600 }}>
          Available
        </Typography>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.8 }}>
          <Badge
            variant="dot"
            color={stockStatus === 'ok' ? 'success' : stockStatus === 'low' ? 'warning' : 'error'}
            sx={{ '& .MuiBadge-dot': { width: 8, height: 8 } }}
          >
            <Typography sx={{ fontWeight: 700 }}>
              {stock == null ? '—' : formatQty(stock, item.uom)}
            </Typography>
          </Badge>
          {stockStatus !== 'unknown' && stockStatus !== 'ok' && (
            <Chip
              label={currentStatus.label}
              size="small"
              sx={{
                bgcolor: currentStatus.bg,
                color: currentStatus.color,
                fontWeight: 600,
                height: 20,
                fontSize: '0.65rem',
              }}
            />
          )}
        </Box>
      </Box>

      {fed != null && (
        <Box sx={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 1 }}>
          <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 600 }}>
            Fed So Far
          </Typography>
          <Typography sx={{ fontWeight: 700, color: '#0F766E' }}>
            {formatQty(fed, item.uom)}
          </Typography>
        </Box>
      )}

      {still != null && (
        <Box sx={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 1 }}>
          <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 600 }}>
            Still to Feed
          </Typography>
          <Typography sx={{ fontWeight: 700, color: still > 0 ? '#DC2626' : '#059669' }}>
            {formatQty(still, item.uom)}
          </Typography>
        </Box>
      )}
    </Stack>
  );
}

interface ComingRequestsProps {
  planned?: boolean;
}

export function ComingRequests({ planned = true }: ComingRequestsProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));

  const [materialSearch, setMaterialSearch] = useState('');
  const [descriptionSearch, setDescriptionSearch] = useState('');
  const [lineId, setLineId] = useState<number | ''>('');
  const [status, setStatus] = useState<BoardStatus>('OPEN');
  const [showFilters, setShowFilters] = useState(!isMobile);

  const debouncedMaterialSearch = useDebounce(materialSearch, 250);
  const debouncedDescriptionSearch = useDebounce(descriptionSearch, 250);

  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  const linesQuery = useQuery({
    queryKey: ['production-lines'],
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionLine[]>('/production-lines');
      return data;
    },
  });

  const boardQuery = useQuery({
    queryKey: ['coming-requests', planned],
    queryFn: async () => {
      const { data } = await apiClient.get<WarehouseQueueItem[]>('/warehouse/queue', {
        params: { status: 'OPEN', planned },
      });
      return data;
    },
    refetchInterval: REFRESH_INTERVAL_MS,
    refetchIntervalInBackground: true,
  });

  const allRows = useMemo(() => boardQuery.data ?? [], [boardQuery.data]);

  const rows = useMemo(() => {
    const materialTerm = debouncedMaterialSearch.trim().toLowerCase();
    const descriptionTerm = debouncedDescriptionSearch.trim().toLowerCase();
    const filtered = allRows.filter((item) => {
      if (lineId !== '' && item.production_line_id !== lineId) return false;
      if (status !== 'OPEN' && item.status !== status) return false;
      if (materialTerm !== '' && !item.material_code.toLowerCase().includes(materialTerm)) {
        return false;
      }
      if (descriptionTerm !== '') {
        const desc = (item.material_desc ?? '').toLowerCase();
        if (!desc.includes(descriptionTerm)) return false;
      }
      return true;
    });
    return filtered
      .map((item) => ({ item, deadline: deadlineMs(item.requested_at) }))
      .sort((a, b) => a.deadline - b.deadline);
  }, [allRows, debouncedMaterialSearch, debouncedDescriptionSearch, lineId, status]);

  const lateCount = planned ? rows.filter(({ deadline }) => deadline - now <= 0).length : 0;
  const prepCount = rows.filter(({ item }) => item.requested_by_role === 'preparer').length;
  const tlCount = rows.filter(({ item }) => item.requested_by_role === 'team_leader').length;

  const markDoneMutation = useMutation({
    mutationFn: async (requestLineId: number) => {
      const { data } = await apiClient.patch(`/warehouse/request-lines/${requestLineId}/done`);
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['coming-requests'] });
      queryClient.invalidateQueries({ queryKey: ['warehouse-queue'] });
    },
  });

  function handleLineChange(event: SelectChangeEvent<number>) {
    const value = event.target.value;
    setLineId(value === ('' as unknown as number) ? '' : (value as number));
  }

  function openScan(item: WarehouseQueueItem) {
    navigate(`/app/warehouse?line_id=${item.production_line_id}&status=OPEN&focus=${item.request_line_id}`);
  }

  const emptyText = allRows.length === 0
    ? planned ? 'No open requests — all caught up.' : 'No unplanned requests.'
    : 'No requests match the current filters.';

  const activeFilters =
    lineId !== '' ||
    materialSearch.trim() !== '' ||
    descriptionSearch.trim() !== '' ||
    status !== 'OPEN';

  return (
    <Box sx={{ 
      maxWidth: '100%', 
      px: { xs: 1, sm: 2, md: 3 },
      py: { xs: 1, sm: 2 },
    }}>
      {/* Header */}
      <Box sx={{ 
        display: 'flex', 
        flexDirection: { xs: 'column', sm: 'row' },
        alignItems: { xs: 'flex-start', sm: 'center' },
        justifyContent: 'space-between',
        gap: 2,
        mb: 3,
      }}>
        <Box>
          <Typography 
            variant="h4" 
            component="h1" 
            sx={{ 
              fontWeight: 700, 
              letterSpacing: '-0.02em',
              fontSize: { xs: '1.5rem', sm: '1.75rem', md: '2rem' },
            }}
          >
            {planned ? 'Planned Queue' : 'Unplanned Queue'}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
            {new Date().toLocaleDateString('en-US', {
              year: 'numeric',
              month: 'short',
              day: 'numeric',
              hour: '2-digit',
              minute: '2-digit',
            })} · {planned ? 'Open planned requests' : 'Open unplanned requests'}
          </Typography>
        </Box>
        
        <Stack direction="row" spacing={1.5} alignItems="center" sx={{ flexWrap: 'wrap', gap: 1 }}>
          <Tooltip title="Total waiting requests">
            <Chip
              icon={<AssessmentIcon />}
              label={`${rows.length} waiting`}
              color="primary"
              variant="filled"
              sx={{ 
                fontWeight: 600, 
                height: 34,
                '& .MuiChip-label': { px: 1.5 },
              }}
            />
          </Tooltip>
          <Tooltip title="Requests from preparation users">
            <Chip
              label={`Prep ${prepCount}`}
              color="secondary"
              variant="outlined"
              sx={{ fontWeight: 600, height: 34, '& .MuiChip-label': { px: 1.5 } }}
            />
          </Tooltip>
          <Tooltip title="Requests from team leaders">
            <Chip
              label={`TL ${tlCount}`}
              color="info"
              variant="outlined"
              sx={{ fontWeight: 600, height: 34, '& .MuiChip-label': { px: 1.5 } }}
            />
          </Tooltip>
          {planned && (
            <Tooltip title="Late requests">
              <Chip
                icon={<ErrorIcon />}
                label={`${lateCount} late`}
                color={lateCount > 0 ? 'error' : 'default'}
                variant={lateCount > 0 ? 'filled' : 'outlined'}
                sx={{ 
                  fontWeight: 600, 
                  height: 34,
                  '& .MuiChip-label': { px: 1.5 },
                }}
              />
            </Tooltip>
          )}
          <IconButton
            onClick={() => setShowFilters(!showFilters)}
            color={activeFilters ? 'primary' : 'default'}
            sx={{ 
              border: '1px solid',
              borderColor: 'divider',
              borderRadius: 2,
            }}
          >
            <FilterListIcon />
          </IconButton>
        </Stack>
      </Box>

      {/* Filters */}
      <Fade in={showFilters}>
        <Paper
          elevation={0}
          sx={{
            p: 2,
            mb: 3,
            bgcolor: 'background.default',
            border: '1px solid',
            borderColor: 'divider',
            borderRadius: 2,
          }}
        >
          <Stack direction={{ xs: 'column', md: 'row' }} spacing={2}>
            <TextField
              placeholder="Filter by material code..."
              value={materialSearch}
              onChange={(e) => setMaterialSearch(e.target.value)}
              autoComplete="off"
              size="small"
              sx={{ flexGrow: 1, minWidth: { xs: '100%', md: 240 } }}
              InputProps={{
                startAdornment: (
                  <InputAdornment position="start">
                    <SearchIcon fontSize="small" />
                  </InputAdornment>
                ),
                endAdornment: materialSearch && (
                  <InputAdornment position="end">
                    <IconButton size="small" onClick={() => setMaterialSearch('')}>
                      <ClearIcon fontSize="small" />
                    </IconButton>
                  </InputAdornment>
                ),
              }}
            />

            <TextField
              placeholder="Filter by description..."
              value={descriptionSearch}
              onChange={(e) => setDescriptionSearch(e.target.value)}
              autoComplete="off"
              size="small"
              sx={{ flexGrow: 1, minWidth: { xs: '100%', md: 260 } }}
              InputProps={{
                startAdornment: (
                  <InputAdornment position="start">
                    <SearchIcon fontSize="small" />
                  </InputAdornment>
                ),
                endAdornment: descriptionSearch && (
                  <InputAdornment position="end">
                    <IconButton size="small" onClick={() => setDescriptionSearch('')}>
                      <ClearIcon fontSize="small" />
                    </IconButton>
                  </InputAdornment>
                ),
              }}
            />
            
            <FormControl size="small" sx={{ minWidth: { xs: '100%', md: 200 } }}>
              <InputLabel id="board-line-label" shrink>
                Production Line
              </InputLabel>
              <Select<number>
                labelId="board-line-label"
                input={<OutlinedInput notched label="Production Line" />}
                value={lineId === '' ? ('' as unknown as number) : lineId}
                onChange={handleLineChange}
                displayEmpty
                renderValue={(value) =>
                  value === ('' as unknown as number) || value === undefined
                    ? 'All Lines'
                    : (linesQuery.data?.find((l) => l.id === value)?.name ?? String(value))
                }
              >
                <MenuItem value={'' as unknown as number}>All Lines</MenuItem>
                {linesQuery.data?.map((line) => (
                  <MenuItem key={line.id} value={line.id}>
                    {line.name}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            <FormControl size="small" sx={{ minWidth: { xs: '100%', md: 160 } }}>
              <InputLabel id="board-status-label">Status</InputLabel>
              <Select<BoardStatus>
                labelId="board-status-label"
                label="Status"
                value={status}
                onChange={(e) => setStatus(e.target.value as BoardStatus)}
              >
                {STATUS_FILTERS.map((option) => (
                  <MenuItem key={option.value} value={option.value}>
                    <Stack direction="row" spacing={1} alignItems="center">
                      {option.icon}
                      <span>{option.label}</span>
                    </Stack>
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            {activeFilters && (
              <Button
                variant="text"
                color="primary"
                onClick={() => {
                  setMaterialSearch('');
                  setDescriptionSearch('');
                  setLineId('');
                  setStatus('OPEN');
                }}
                startIcon={<ClearIcon />}
                sx={{ alignSelf: 'center' }}
              >
                Clear Filters
              </Button>
            )}
          </Stack>
        </Paper>
      </Fade>

      {/* Content */}
      {boardQuery.isError && (
        <Alert 
          severity="error" 
          onClose={() => void 0}
          sx={{ mb: 2, borderRadius: 2 }}
        >
          {apiErrorMessage(boardQuery.error, 'Failed to load the board.')}
        </Alert>
      )}

      {boardQuery.isLoading ? (
        <Stack spacing={1.5}>
          {[1, 2, 3, 4].map((i) => (
            <Paper key={i} sx={{ p: 2 }}>
              <Skeleton variant="rectangular" height={40} />
            </Paper>
          ))}
        </Stack>
      ) : rows.length === 0 ? (
        <Paper
          sx={{
            py: 8,
            textAlign: 'center',
            borderRadius: 2,
            border: '2px dashed',
            borderColor: 'divider',
            bgcolor: 'background.default',
          }}
        >
          <Typography variant="h6" color="text.secondary" gutterBottom>
            {emptyText}
          </Typography>
          {allRows.length > 0 && activeFilters && (
            <Button
              variant="outlined"
              onClick={() => {
                setMaterialSearch('');
                setDescriptionSearch('');
                setLineId('');
                setStatus('OPEN');
              }}
              sx={{ mt: 2 }}
            >
              Clear Filters
            </Button>
          )}
        </Paper>
      ) : isMobile ? (
        // Mobile card view
        <Stack spacing={2}>
          {rows.map(({ item, deadline }) => {
            const remaining = deadline - now;
            const canMarkDone = item.status === 'SENT' || item.status === 'IN_PROGRESS';
            const isOverdue = planned && getTimerStatus(remaining) === 'critical';
            const src = sourceMeta(item.requested_by_role);

            return (
              <Paper
                key={item.request_line_id}
                sx={{
                  p: 2,
                  borderRadius: 2,
                  borderLeft: `4px solid ${isOverdue ? '#DC2626' : src.border}`,
                  bgcolor: isOverdue ? '#FEE2E2' : src.rowBg,
                  cursor: 'pointer',
                  transition: 'all 0.2s',
                  '&:hover': {
                    bgcolor: isOverdue ? '#FECACA' : src.rowHover,
                    transform: 'translateY(-2px)',
                    boxShadow: 2,
                  },
                }}
                onClick={() => openScan(item)}
              >
                <Stack spacing={1.5}>
                  <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
                    <Box>
                      <Typography variant="subtitle1" fontWeight={700}>
                        {item.material_code}
                      </Typography>
                      {item.material_desc && (
                        <Typography variant="body2" color="text.secondary">
                          {item.material_desc}
                        </Typography>
                      )}
                    </Box>
                    <StatusChip status={item.status} />
                  </Box>

                  {planned && (
                    <Box>
                      <TimerDisplay remaining={remaining} planned={planned} />
                    </Box>
                  )}

                  <KpiDisplay item={item} />

                  <Box sx={{ 
                    display: 'flex', 
                    justifyContent: 'space-between', 
                    alignItems: 'center',
                    flexWrap: 'wrap',
                    gap: 1,
                  }}>
                    <Box>
                      <Typography variant="caption" color="text.secondary" display="block">
                        Line
                      </Typography>
                      <Typography variant="body2" fontWeight={500}>
                        {lineRoleLabel(item)}
                      </Typography>
                    </Box>
                    <Box>
                      <Typography variant="caption" color="text.secondary" display="block">
                        Part #
                      </Typography>
                      <Typography variant="body2" fontWeight={500}>
                        {item.part_number || '—'}
                      </Typography>
                    </Box>
                    <Box>
                      <Typography variant="caption" color="text.secondary" display="block">
                        Time
                      </Typography>
                      <Typography variant="body2" fontWeight={500}>
                        {formatClock(item.requested_at)}
                      </Typography>
                    </Box>
                  </Box>

                  <Box sx={{ 
                    display: 'flex', 
                    justifyContent: 'space-between', 
                    alignItems: 'center',
                    pt: 0.5,
                  }}>
                    <Typography variant="caption" color="text.secondary">
                      {item.requested_by_name} (ID {item.requested_by_personnel_id})
                    </Typography>
                    {canMarkDone && (
                      <Button
                        size="small"
                        variant="contained"
                        color="success"
                        onClick={(e) => {
                          e.stopPropagation();
                          markDoneMutation.mutate(item.request_line_id);
                        }}
                        disabled={markDoneMutation.isPending && markDoneMutation.variables === item.request_line_id}
                        startIcon={<CheckCircleIcon />}
                      >
                        Done
                      </Button>
                    )}
                  </Box>
                </Stack>
              </Paper>
            );
          })}
        </Stack>
      ) : (
        // Desktop table view
        <Paper sx={{ borderRadius: 2, overflow: 'hidden', border: '1px solid', borderColor: 'divider' }}>
          <TableContainer>
            <Table sx={{ tableLayout: 'fixed' }}>
              <TableHead>
                <TableRow sx={{ 
                  bgcolor: '#F8FAFC',
                  '& th': { 
                    fontWeight: 600, 
                    color: 'text.secondary',
                    fontSize: '0.78rem',
                    textTransform: 'none',
                    letterSpacing: '0.2px',
                    whiteSpace: 'nowrap',
                    borderBottom: '2px solid',
                    borderColor: 'divider',
                    py: 1.5,
                  },
                }}>
                  {planned && <TableCell sx={{ width: '11%' }}>Timer</TableCell>}
                  <TableCell sx={{ width: '15%' }}>Material</TableCell>
                  <TableCell sx={{ width: '15%' }}>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                      <Typography component="span" sx={{ fontSize: '0.78rem', fontWeight: 700, color: 'text.secondary' }}>
                        Line
                      </Typography>
                      <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5 }}>
                        <Box component="span" sx={{ width: 8, height: 8, borderRadius: '50%', bgcolor: '#A855F7' }} />
                        <Box component="span" sx={{ width: 8, height: 8, borderRadius: '50%', bgcolor: '#3B82F6' }} />
                      </Box>
                    </Box>
                  </TableCell>
                  <TableCell sx={{ width: '9%' }}>Part No. (TL)</TableCell>
                  <TableCell sx={{ width: '22%' }}>Stock Snapshot</TableCell>
                  <TableCell sx={{ width: '10%' }}>Status</TableCell>
                  <TableCell sx={{ width: '11%' }}>Requester</TableCell>
                  <TableCell sx={{ width: '8%' }}>Requested At</TableCell>
                  <TableCell sx={{ width: '9%', textAlign: 'right' }}>Action</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map(({ item, deadline }) => {
                  const remaining = deadline - now;
                  const canMarkDone = item.status === 'SENT' || item.status === 'IN_PROGRESS';
                  const timerStatus = getTimerStatus(remaining);
                  const src = sourceMeta(item.requested_by_role);
                  const isOverdue = planned && timerStatus === 'critical';

                  const rowColor = planned ? {
                    critical: { bg: '#FEE2E2', hover: '#FECACA' },
                    warning: { bg: '#FFFBEB', hover: '#FEF3C7' },
                    normal: { bg: 'transparent', hover: 'action.hover' },
                  }[timerStatus] : { bg: 'transparent', hover: 'action.hover' };

                  return (
                    <TableRow
                      key={item.request_line_id}
                      hover
                      onClick={() => openScan(item)}
                      sx={{
                        cursor: 'pointer',
                        // Overdue (passed the 2h target) always shows red, even over a role tint.
                        bgcolor: isOverdue ? rowColor.bg : (src.rowBg !== 'transparent' ? src.rowBg : rowColor.bg),
                        '&:hover': { bgcolor: isOverdue ? rowColor.hover : (src.rowBg !== 'transparent' ? src.rowHover : rowColor.hover) },
                        borderLeft: `4px solid ${isOverdue ? '#DC2626' : src.border}`,
                        '& td': { 
                          py: 1.5,
                          borderBottom: '1px solid',
                          borderColor: 'divider',
                        },
                      }}
                    >
                      {planned && (
                        <TableCell>
                          <TimerDisplay remaining={remaining} planned={planned} />
                        </TableCell>
                      )}
                      <TableCell>
                        <Box>
                          <Typography sx={{ fontWeight: 700, fontSize: '0.95rem' }}>
                            {item.material_code}
                          </Typography>
                          {item.material_desc && (
                            <Typography variant="caption" color="text.secondary" noWrap>
                              {item.material_desc}
                            </Typography>
                          )}
                        </Box>
                      </TableCell>
                      <TableCell>
                        <Chip
                          label={lineRoleLabel(item)}
                          size="small"
                          variant="outlined"
                          sx={{
                            ...lineRoleChipSx(item.requested_by_role),
                            fontWeight: 700,
                            maxWidth: '100%',
                            '& .MuiChip-label': {
                              px: 1,
                              whiteSpace: 'nowrap',
                              overflow: 'visible',
                            },
                          }}
                        />
                      </TableCell>
                      <TableCell>
                        <Typography variant="body2" fontFamily="monospace">
                          {item.part_number || '—'}
                        </Typography>
                      </TableCell>
                      <TableCell>
                        <KpiDisplay item={item} />
                      </TableCell>
                      <TableCell>
                        <StatusChip status={item.status} />
                      </TableCell>
                      <TableCell>
                        <Typography variant="body2" fontWeight={600} noWrap>
                          {item.requested_by_name}
                        </Typography>
                        <Typography variant="caption" color="text.secondary" noWrap>
                          ID {item.requested_by_personnel_id}
                        </Typography>
                      </TableCell>
                      <TableCell>
                        <Typography variant="body2" color="text.secondary">
                          {formatClock(item.requested_at)}
                        </Typography>
                      </TableCell>
                      <TableCell align="right">
                        {canMarkDone ? (
                          <Button
                            size="small"
                            variant="contained"
                            color="success"
                            onClick={(e) => {
                              e.stopPropagation();
                              markDoneMutation.mutate(item.request_line_id);
                            }}
                            disabled={markDoneMutation.isPending && markDoneMutation.variables === item.request_line_id}
                            startIcon={<CheckCircleIcon />}
                            sx={{
                              borderRadius: 2,
                              textTransform: 'none',
                              fontWeight: 600,
                            }}
                          >
                            Done
                          </Button>
                        ) : (
                          <Typography variant="caption" color="text.secondary">
                            {item.status === 'DONE' ? '✓ Completed' : '—'}
                          </Typography>
                        )}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </TableContainer>
        </Paper>
      )}
    </Box>
  );
}
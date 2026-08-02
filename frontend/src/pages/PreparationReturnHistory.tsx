import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Alert,
  Avatar,
  AvatarGroup,
  Box,
  Chip,
  CircularProgress,
  Paper,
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
  Tooltip,
  Typography,
} from '@mui/material';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { ProductionLine, ProductionRequest, RequestLineStatus } from '../api/types';

const REFRESH_INTERVAL_MS = 10_000;
const TABLE_HEAD_CELL_SX = {
  color: '#35546B',
  fontWeight: 800,
  fontSize: '0.78rem',
  letterSpacing: '0.04em',
  textTransform: 'uppercase',
  py: 1.2,
  borderBottom: '1px solid #D8E0E8',
  bgcolor: '#EEF3F7',
};

type ActivityFilter = 'ALL' | 'REQUESTS' | 'RETURNS';

interface SharedHistoryRow {
  id: number;
  kind: 'REQUEST' | 'RETURN';
  sourceLineId: number | null;
  sourceRequestId: number | null;
  sourceRequestLineId: number | null;
  requestedByName: string;
  requestedByPersonnelId: string;
  lineName: string;
  materialCode: string;
  uom: string | null;
  quantity: number;
  displayQty: number;
  status: RequestLineStatus;
  createdAt: string;
  actionedAt: string | null;
  cause: string;
  vdaHuObject: string | null;
  detailsNote: string | null;
  rejectedReason: string | null;
}

function parseReturnNote(note: string | null): {
  cause: string;
  vdaHuObject: string | null;
  detailsNote: string | null;
} {
  if (!note) {
    return { cause: 'Return', vdaHuObject: null, detailsNote: null };
  }
  if (!note.startsWith('Return: ')) {
    return { cause: note, vdaHuObject: null, detailsNote: null };
  }

  const withoutPrefix = note.slice('Return: '.length);
  const tokens = withoutPrefix
    .split(' - ')
    .map((t) => t.trim())
    .filter((t) => t.length > 0);

  if (tokens.length === 0) {
    return { cause: 'Return', vdaHuObject: null, detailsNote: null };
  }

  const cause = tokens[0];
  let vdaHuObject: string | null = null;
  const details: string[] = [];

  for (const token of tokens.slice(1)) {
    if (token.startsWith('VDA HU:')) {
      const hu = token.slice('VDA HU:'.length).trim();
      vdaHuObject = hu === '' ? null : hu;
      continue;
    }
    details.push(token);
  }

  return {
    cause,
    vdaHuObject,
    detailsNote: details.length > 0 ? details.join(' - ') : null,
  };
}

function formatTimestamp(iso: string | null): string {
  if (!iso) return '-';
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const d = new Date(normalized);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

function formatQty(qty: number, uom: string | null): string {
  return `${qty} ${uom ?? 'pc'}`;
}

const AVATAR_PALETTE = ['#7E22CE', '#1D4ED8', '#059669', '#D97706', '#DC2626', '#0891B2', '#BE185D', '#4D7C0F'];

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function avatarColor(seed: number): string {
  return AVATAR_PALETTE[Math.abs(seed) % AVATAR_PALETTE.length];
}

function statusChip(kind: 'REQUEST' | 'RETURN', status: RequestLineStatus): {
  label: string;
  color: 'warning' | 'success' | 'error' | 'info' | 'default';
} {
  if (kind === 'RETURN') {
    if (status === 'DONE') return { label: 'Return confirmed', color: 'success' };
    if (status === 'CANCELLED') return { label: 'Return rejected', color: 'error' };
    return { label: 'Return pending', color: 'warning' };
  }

  if (status === 'DONE') return { label: 'Request done', color: 'success' };
  if (status === 'IN_PROGRESS') return { label: 'Request in progress', color: 'info' };
  if (status === 'NO_STOCK') return { label: 'No stock', color: 'warning' };
  if (status === 'CANCELLED') return { label: 'Request cancelled', color: 'default' };
  return { label: 'Request sent', color: 'info' };
}

export function PreparationReturnHistory() {
  const [filter, setFilter] = useState<ActivityFilter>('ALL');
  const [search, setSearch] = useState('');
  const [materialSearch, setMaterialSearch] = useState('');
  const [requestedBySearch, setRequestedBySearch] = useState('');

  const requestsQuery = useQuery({
    queryKey: ['preparation-shared-history'],
    refetchInterval: REFRESH_INTERVAL_MS,
    refetchIntervalInBackground: true,
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionRequest[]>('/requests/preparation-shared');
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

  const lineNameById = useMemo(() => {
    const map = new Map<number, string>();
    for (const line of linesQuery.data ?? []) map.set(line.id, line.name);
    return map;
  }, [linesQuery.data]);

  const rows = useMemo<SharedHistoryRow[]>(() => {
    const bySourceLine = new Map<number, { requestId: number; requestLineId: number; materialCode: string; uom: string | null }>();

    for (const req of requestsQuery.data ?? []) {
      if (req.is_return) continue;
      for (const line of req.lines) {
        bySourceLine.set(line.id, {
          requestId: req.id,
          requestLineId: line.id,
          materialCode: line.material_code,
          uom: line.uom,
        });
      }
    }

    const out: SharedHistoryRow[] = [];
    for (const req of requestsQuery.data ?? []) {
      if (req.lines.length === 0) continue;
      const line = req.lines[0];
      const requestedByName = req.requested_by_name?.trim() || `User #${req.requested_by}`;
      const requestedByPersonnelId = req.requested_by_personnel_id?.trim() || '-';

      if (req.is_return) {
        const parsed = parseReturnNote(req.note);
        const source = req.source_request_line_id != null ? bySourceLine.get(req.source_request_line_id) : undefined;
        const displayQty = line.status === 'CANCELLED' ? 0 : line.quantity;
        out.push({
          id: req.id,
          kind: 'RETURN',
          sourceLineId: req.source_request_line_id,
          sourceRequestId: source?.requestId ?? null,
          sourceRequestLineId: source?.requestLineId ?? null,
          requestedByName,
          requestedByPersonnelId,
          lineName: lineNameById.get(req.production_line_id) ?? `Line ${req.production_line_id}`,
          materialCode: source?.materialCode ?? line.material_code,
          uom: source?.uom ?? line.uom,
          quantity: line.quantity,
          displayQty,
          status: line.status,
          createdAt: req.created_at,
          actionedAt: line.prepared_at,
          cause: parsed.cause,
          vdaHuObject: parsed.vdaHuObject,
          detailsNote: parsed.detailsNote,
          rejectedReason: req.rejected_reason,
        });
        continue;
      }

      out.push({
        id: req.id * 10_000 + line.id,
        kind: 'REQUEST',
        sourceLineId: line.id,
        sourceRequestId: req.id,
        sourceRequestLineId: line.id,
        requestedByName,
        requestedByPersonnelId,
        lineName: lineNameById.get(req.production_line_id) ?? `Line ${req.production_line_id}`,
        materialCode: line.material_code,
        uom: line.uom,
        quantity: line.quantity,
        displayQty: line.status === 'DONE' ? line.qty_fed : line.quantity,
        status: line.status,
        createdAt: req.created_at,
        actionedAt: line.prepared_at,
        cause: req.note ?? '-',
        vdaHuObject: null,
        detailsNote: null,
        rejectedReason: req.rejected_reason,
      });
    }

    return out.sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime());
  }, [requestsQuery.data, lineNameById]);

  const filteredRows = useMemo(() => {
    const term = search.trim().toLowerCase();
    const materialTerm = materialSearch.trim().toLowerCase();
    const userTerm = requestedBySearch.trim().toLowerCase();

    return rows.filter((row) => {
      if (filter === 'REQUESTS' && row.kind !== 'REQUEST') return false;
      if (filter === 'RETURNS' && row.kind !== 'RETURN') return false;

      if (materialTerm && !row.materialCode.toLowerCase().includes(materialTerm)) return false;

      if (userTerm) {
        const requestedBy = `${row.requestedByName} ${row.requestedByPersonnelId}`.toLowerCase();
        if (!requestedBy.includes(userTerm)) return false;
      }

      if (!term) return true;
      const haystack = `${row.lineName} ${row.cause} ${row.vdaHuObject ?? ''} ${row.rejectedReason ?? ''} ${row.detailsNote ?? ''}`.toLowerCase();
      return haystack.includes(term);
    });
  }, [rows, filter, search, materialSearch, requestedBySearch]);

  const sharedUsers = useMemo(() => {
    const byId = new Map<number, { name: string; personnelId: string }>();
    for (const req of requestsQuery.data ?? []) {
      if (!byId.has(req.requested_by)) {
        byId.set(req.requested_by, {
          name: req.requested_by_name?.trim() || `User #${req.requested_by}`,
          personnelId: req.requested_by_personnel_id?.trim() || '-',
        });
      }
    }
    return Array.from(byId.entries())
      .map(([id, u]) => ({ id, ...u }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [requestsQuery.data]);

  return (
    <Stack spacing={3}>
      <Stack direction="row" justifyContent="space-between" alignItems="flex-start" flexWrap="wrap" gap={1.5}>
        <Box>
          <Typography component="h1" variant="h4" sx={{ fontWeight: 700 }}>
            Shared Preparation History
          </Typography>
          <Typography color="text.secondary" sx={{ fontSize: 13, mt: 0.25 }}>
            Requests and returns from users sharing your preparation area
          </Typography>
        </Box>
        {sharedUsers.length > 0 && (
          <Stack alignItems="flex-end" spacing={0.5}>
            <Typography variant="caption" color="text.secondary">
              Sharing this zone ({sharedUsers.length})
            </Typography>
            <AvatarGroup max={8} sx={{ '& .MuiAvatar-root': { width: 34, height: 34, fontSize: 13, fontWeight: 700 } }}>
              {sharedUsers.map((u) => (
                <Tooltip key={u.id} title={`${u.name} (ID ${u.personnelId})`}>
                  <Avatar sx={{ bgcolor: avatarColor(u.id) }}>{initials(u.name)}</Avatar>
                </Tooltip>
              ))}
            </AvatarGroup>
          </Stack>
        )}
      </Stack>

      <Paper sx={{ px: 2, pt: 1 }}>
        <Tabs value={filter} onChange={(_, v: ActivityFilter) => setFilter(v)}>
          <Tab value="ALL" label="All" />
          <Tab value="REQUESTS" label="Requests" />
          <Tab value="RETURNS" label="Returns" />
        </Tabs>
      </Paper>

      <Paper sx={{ p: 2 }}>
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={1.25}>
          <TextField
            size="small"
            label="Material"
            placeholder="Material code"
            value={materialSearch}
            onChange={(e) => setMaterialSearch(e.target.value)}
            sx={{ width: { xs: '100%', md: 220 } }}
          />
          <TextField
            size="small"
            label="Requested by"
            placeholder="Name or personnel ID"
            value={requestedBySearch}
            onChange={(e) => setRequestedBySearch(e.target.value)}
            sx={{ width: { xs: '100%', md: 260 } }}
          />
          <TextField
            size="small"
            fullWidth
            label="Search"
            placeholder="Line, cause, VDA HU, details"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </Stack>
      </Paper>

      {(requestsQuery.isError || linesQuery.isError) && (
        <Alert severity="error">
          {apiErrorMessage(requestsQuery.error ?? linesQuery.error, 'Failed to load shared history.')}
        </Alert>
      )}

      <Paper>
        {requestsQuery.isLoading || linesQuery.isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
            <CircularProgress />
          </Box>
        ) : filteredRows.length === 0 ? (
          <Box sx={{ py: 6, textAlign: 'center' }}>
            <Typography color="text.secondary">No shared history records for this filter.</Typography>
          </Box>
        ) : (
          <TableContainer sx={{ maxHeight: '64vh', overflowX: 'auto', overflowY: 'auto' }}>
            <Table
              stickyHeader
              size="small"
              sx={{
                minWidth: 1100,
                '& .MuiTableCell-stickyHeader': {
                  bgcolor: '#EEF3F7',
                  borderBottom: '1px solid #D8E0E8',
                },
              }}
            >
              <TableHead>
                <TableRow>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Type</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Requested by</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Material</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Qty</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Status</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Why / Note</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>VDA HU</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Requested On</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Warehouse Action On</TableCell>
                  <TableCell sx={TABLE_HEAD_CELL_SX}>Details</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {filteredRows.map((row) => {
                  const chip = statusChip(row.kind, row.status);
                  return (
                    <TableRow
                      key={row.id}
                      hover
                      sx={{
                        '&:nth-of-type(even)': {
                          bgcolor: '#FAFCFF',
                        },
                        '&:hover': {
                          bgcolor: '#F3F8FC',
                        },
                      }}
                    >
                      <TableCell>
                        <Chip
                          size="small"
                          color={row.kind === 'RETURN' ? 'warning' : 'info'}
                          label={row.kind}
                        />
                      </TableCell>
                      <TableCell>
                        <Typography variant="body2">{row.requestedByName}</Typography>
                        <Typography variant="caption" color="text.secondary">
                          {row.requestedByPersonnelId}
                        </Typography>
                      </TableCell>
                      <TableCell>{row.materialCode}</TableCell>
                      <TableCell>{formatQty(row.displayQty, row.uom)}</TableCell>
                      <TableCell>
                        <Stack spacing={0.5} alignItems="flex-start">
                          <Chip size="small" color={chip.color} label={chip.label} />
                          {row.status === 'CANCELLED' && row.rejectedReason && (
                            <Typography variant="caption" color="error.main">
                              {row.rejectedReason}
                            </Typography>
                          )}
                        </Stack>
                      </TableCell>
                      <TableCell>{row.kind === 'RETURN' ? row.cause : '-'}</TableCell>
                      <TableCell>{row.kind === 'RETURN' ? row.vdaHuObject ?? '-' : '-'}</TableCell>
                      <TableCell>{formatTimestamp(row.createdAt)}</TableCell>
                      <TableCell>{formatTimestamp(row.actionedAt)}</TableCell>
                      <TableCell>{row.kind === 'RETURN' ? row.detailsNote ?? '-' : row.cause}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </Paper>
    </Stack>
  );
}

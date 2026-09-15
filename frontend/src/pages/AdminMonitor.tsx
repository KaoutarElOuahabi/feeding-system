import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Box,
  Chip,
  CircularProgress,
  Paper,
  Stack,
  Tab,
  Tabs,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from '@mui/material';
import SearchIcon from '@mui/icons-material/Search';

import { apiClient } from '../api/client';
import type { HistoryItem, ProductionRequest, WarehouseQueueItem } from '../api/types';

type MonitorTab = 'requests' | 'queue' | 'returns' | 'history';

function formatTimestamp(iso: string | null): string {
  if (!iso) return '—';
  const value = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString();
}

function statusColor(status: string): 'default' | 'info' | 'warning' | 'success' | 'error' {
  if (status === 'DONE') return 'success';
  if (status === 'NO_STOCK') return 'error';
  if (status === 'IN_PROGRESS') return 'warning';
  if (status === 'SENT') return 'info';
  return 'default';
}

function RequestRows({ rows, search }: { rows: ProductionRequest[]; search: string }) {
  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase();
    if (!term) return rows;
    return rows.filter((request) =>
      [request.requested_by_name, request.requested_by_personnel_id, request.note]
        .filter(Boolean)
        .some((value) => String(value).toLowerCase().includes(term)) ||
      request.lines.some((line) => line.material_code.toLowerCase().includes(term)),
    );
  }, [rows, search]);

  return <TableBody>{filtered.map((request) => request.lines.map((line) => <TableRow key={line.id}>
    <TableCell>{request.id}</TableCell>
    <TableCell><strong>{line.material_code}</strong><br /><Typography variant="body2">{request.is_planned ? 'Planned' : 'Unplanned'}</Typography></TableCell>
    <TableCell>{request.requested_by_name ?? `User #${request.requested_by}`}<br /><Typography variant="body2">{request.requested_by_personnel_id ?? '—'}</Typography></TableCell>
    <TableCell>{line.quantity.toLocaleString()} {line.uom ?? ''}<br /><Typography variant="body2">fed {line.qty_fed.toLocaleString()}</Typography></TableCell>
    <TableCell><Chip size="small" label={line.status} color={statusColor(line.status)} /></TableCell>
    <TableCell>{formatTimestamp(request.created_at)}</TableCell>
  </TableRow>))}{filtered.length === 0 && <TableRow><TableCell colSpan={6}>No requests match this search.</TableCell></TableRow>}</TableBody>;
}

function QueueRows({ rows }: { rows: WarehouseQueueItem[] }) {
  return <TableBody>{rows.map((row) => <TableRow key={row.request_line_id}>
    <TableCell>{row.production_line}</TableCell><TableCell><strong>{row.material_code}</strong><br /><Typography variant="body2">{row.material_desc ?? '—'}</Typography></TableCell>
    <TableCell>{row.qty_requested.toLocaleString()} / {row.qty_fed.toLocaleString()} {row.uom ?? ''}</TableCell><TableCell>{row.requested_by_name}<br /><Typography variant="body2">{formatTimestamp(row.requested_at)}</Typography></TableCell><TableCell><Chip size="small" label={row.status} color={statusColor(row.status)} /></TableCell>
  </TableRow>)}{rows.length === 0 && <TableRow><TableCell colSpan={5}>The warehouse queue is empty.</TableCell></TableRow>}</TableBody>;
}

function ReturnsRows({ rows }: { rows: WarehouseQueueItem[] }) {
  return <TableBody>{rows.map((row) => <TableRow key={row.request_line_id}>
    <TableCell>{row.production_line}</TableCell><TableCell>{row.material_code}</TableCell><TableCell>{row.qty_requested.toLocaleString()} {row.uom ?? ''}</TableCell><TableCell>{row.requested_by_name}</TableCell><TableCell><Chip size="small" label={row.status} color={statusColor(row.status)} /></TableCell><TableCell>{formatTimestamp(row.requested_at)}</TableCell>
  </TableRow>)}{rows.length === 0 && <TableRow><TableCell colSpan={6}>No returns found.</TableCell></TableRow>}</TableBody>;
}

function HistoryRows({ rows }: { rows: HistoryItem[] }) {
  return <TableBody>{rows.slice(0, 100).map((row) => <TableRow key={row.request_line_id}>
    <TableCell>{row.production_line}</TableCell><TableCell><strong>{row.material_code}</strong><br /><Typography variant="body2">{row.material_desc ?? '—'}</Typography></TableCell><TableCell>{row.requested_by_name}</TableCell><TableCell>{row.fed_by.join(', ') || '—'}</TableCell><TableCell>{row.qty_fed.toLocaleString()} / {row.qty_requested.toLocaleString()} {row.uom ?? ''}</TableCell><TableCell><Chip size="small" label={row.result ?? row.status} color={row.result === 'ON_TIME' ? 'success' : statusColor(row.status)} /></TableCell><TableCell>{formatTimestamp(row.fed_at)}</TableCell>
  </TableRow>)}{rows.length === 0 && <TableRow><TableCell colSpan={7}>No feeding history found.</TableCell></TableRow>}</TableBody>;
}

export function AdminMonitor() {
  const [tab, setTab] = useState<MonitorTab>('requests');
  const [search, setSearch] = useState('');
  const requests = useQuery({ queryKey: ['admin-all-requests'], refetchInterval: 30_000, queryFn: async () => (await apiClient.get<ProductionRequest[]>('/requests/all')).data });
  const queue = useQuery({ queryKey: ['admin-queue'], refetchInterval: 10_000, queryFn: async () => (await apiClient.get<WarehouseQueueItem[]>('/warehouse/queue', { params: { status: 'OPEN' } })).data });
  const returns = useQuery({ queryKey: ['admin-returns'], refetchInterval: 30_000, queryFn: async () => (await apiClient.get<WarehouseQueueItem[]>('/warehouse/returns', { params: { status: 'ALL' } })).data });
  const history = useQuery({ queryKey: ['admin-history'], refetchInterval: 30_000, queryFn: async () => (await apiClient.get<HistoryItem[]>('/warehouse/history')).data });
  const loading = requests.isLoading || queue.isLoading || returns.isLoading || history.isLoading;

  return <Box sx={{ maxWidth: 1440, mx: 'auto' }}>
    <Stack direction={{ xs: 'column', md: 'row' }} justifyContent="space-between" alignItems={{ md: 'center' }} sx={{ mb: 2 }}>
      <Box><Typography variant="h1">Operations monitor</Typography><Typography color="text.secondary">Shared read-only view across production, preparation, warehouse, and returns.</Typography></Box>
      <Chip label="Admin read-only" variant="outlined" color="info" />
    </Stack>
    <Paper sx={{ mb: 2 }}><Tabs value={tab} onChange={(_, value: MonitorTab) => { setTab(value); setSearch(''); }} variant="scrollable" scrollButtons="auto"><Tab value="requests" label={`All requests (${requests.data?.length ?? 0})`} /><Tab value="queue" label={`Warehouse queue (${queue.data?.length ?? 0})`} /><Tab value="returns" label={`Returns (${returns.data?.length ?? 0})`} /><Tab value="history" label={`Feed history (${history.data?.length ?? 0})`} /></Tabs></Paper>
    {tab === 'requests' && <Paper sx={{ p: 2 }}><TextField size="small" fullWidth value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search material, requester, or personnel ID" InputProps={{ startAdornment: <SearchIcon sx={{ mr: 1, color: 'text.secondary' }} /> }} /><TableContainer sx={{ mt: 2, maxHeight: '65vh', overflowX: 'auto' }}><Table stickyHeader size="small" sx={{ minWidth: 760 }}><TableHead><TableRow><TableCell>Request</TableCell><TableCell>Material</TableCell><TableCell>Requested by</TableCell><TableCell>Quantity</TableCell><TableCell>Status</TableCell><TableCell>Requested at</TableCell></TableRow></TableHead>{loading ? <TableBody><TableRow><TableCell colSpan={6}><CircularProgress size={20} /></TableCell></TableRow></TableBody> : <RequestRows rows={requests.data ?? []} search={search} />}</Table></TableContainer></Paper>}
    {tab === 'queue' && <Paper sx={{ p: 2 }}><Typography variant="h2" gutterBottom>Live warehouse queue</Typography><TableContainer sx={{ maxHeight: '70vh', overflowX: 'auto' }}><Table stickyHeader size="small" sx={{ minWidth: 680 }}><TableHead><TableRow><TableCell>Production line</TableCell><TableCell>Material</TableCell><TableCell>Requested / fed</TableCell><TableCell>Requester</TableCell><TableCell>Status</TableCell></TableRow></TableHead><QueueRows rows={queue.data ?? []} /></Table></TableContainer></Paper>}
    {tab === 'returns' && <Paper sx={{ p: 2 }}><Typography variant="h2" gutterBottom>All return requests</Typography><TableContainer sx={{ maxHeight: '70vh', overflowX: 'auto' }}><Table stickyHeader size="small" sx={{ minWidth: 760 }}><TableHead><TableRow><TableCell>Production line</TableCell><TableCell>Material</TableCell><TableCell>Quantity</TableCell><TableCell>Requester</TableCell><TableCell>Status</TableCell><TableCell>Created</TableCell></TableRow></TableHead><ReturnsRows rows={returns.data ?? []} /></Table></TableContainer></Paper>}
    {tab === 'history' && <Paper sx={{ p: 2 }}><Typography variant="h2" gutterBottom>Feeding traceability</Typography><TableContainer sx={{ maxHeight: '70vh', overflowX: 'auto' }}><Table stickyHeader size="small" sx={{ minWidth: 900 }}><TableHead><TableRow><TableCell>Production line</TableCell><TableCell>Material</TableCell><TableCell>Requested by</TableCell><TableCell>Fed by</TableCell><TableCell>Fed / requested</TableCell><TableCell>Result</TableCell><TableCell>Fed at</TableCell></TableRow></TableHead><HistoryRows rows={history.data ?? []} /></Table></TableContainer></Paper>}
  </Box>;
}
import type { ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Box,
  Chip,
  CircularProgress,
  LinearProgress,
  Paper,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import CheckCircleOutlineIcon from '@mui/icons-material/CheckCircleOutline';
import GroupsOutlinedIcon from '@mui/icons-material/GroupsOutlined';
import Inventory2OutlinedIcon from '@mui/icons-material/Inventory2Outlined';
import ScheduleOutlinedIcon from '@mui/icons-material/ScheduleOutlined';

import { apiClient } from '../api/client';

interface Dashboard {
  as_of: string;
  planned_quantity: number;
  fed_quantity: number;
  progress_percent: number;
  planned_rows: number;
  active_request_lines: number;
  completed_request_lines: number;
  completed_today: number;
  no_stock_request_lines: number;
  user_stats: { role: string; total: number; active: number; online: number }[];
  latest_feeds: {
    material_code: string;
    material_desc: string | null;
    quantity: number;
    uom: string | null;
    production_line: string | null;
    fed_by_name: string | null;
    fed_at: string;
  }[];
}

function timeAgo(iso: string): string {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(`${iso}Z`).getTime()) / 60000));
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours}h ago` : `${Math.floor(hours / 24)}d ago`;
}

function roleLabel(role: string): string {
  return role.replace('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function Metric({ icon, label, value, detail }: { icon: ReactNode; label: string; value: string; detail: string }) {
  return (
    <Paper sx={{ p: 2, minHeight: 126 }}>
      <Stack direction="row" spacing={1} alignItems="center" color="primary.main">
        {icon}<Typography variant="body2">{label}</Typography>
      </Stack>
      <Typography variant="h4" sx={{ mt: 1, fontWeight: 600 }}>{value}</Typography>
      <Typography variant="body2">{detail}</Typography>
    </Paper>
  );
}

export function AdminDashboard() {
  const query = useQuery({
    queryKey: ['admin-dashboard'],
    refetchInterval: 30_000,
    queryFn: async () => (await apiClient.get<Dashboard>('/admin/dashboard')).data,
  });

  if (query.isLoading) return <Box sx={{ display: 'grid', placeItems: 'center', minHeight: 300 }}><CircularProgress /></Box>;
  if (query.isError || !query.data) return <Paper sx={{ p: 3 }}><Typography color="error">Dashboard data could not be loaded.</Typography></Paper>;
  const data = query.data;
  const onlineCount = data.user_stats.reduce((sum, stat) => sum + stat.online, 0);
  const activeCount = data.user_stats.reduce((sum, stat) => sum + stat.active, 0);

  return (
    <Box sx={{ maxWidth: 1280, mx: 'auto' }}>
      <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" alignItems={{ sm: 'center' }} sx={{ mb: 2 }}>
        <Box><Typography variant="h1">Operations dashboard</Typography><Typography color="text.secondary">A live proof of today&apos;s planned and completed feeding.</Typography></Box>
        <Chip label={`Updated ${timeAgo(data.as_of)}`} color="success" variant="outlined" />
      </Stack>
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: 'repeat(2, 1fr)', lg: 'repeat(4, 1fr)' }, gap: 2 }}>
        <Metric icon={<Inventory2OutlinedIcon />} label="Fed today" value={`${data.fed_quantity.toLocaleString()} / ${data.planned_quantity.toLocaleString()}`} detail={`${data.progress_percent}% of ${data.planned_rows} planned rows`} />
        <Metric icon={<ScheduleOutlinedIcon />} label="Still in queue" value={String(data.active_request_lines)} detail="request lines waiting or in progress" />
        <Metric icon={<CheckCircleOutlineIcon />} label="Completed today" value={String(data.completed_today)} detail={`${data.completed_request_lines} completed request lines total`} />
        <Metric icon={<GroupsOutlinedIcon />} label="People online" value={String(onlineCount)} detail={`${activeCount} active accounts`} />
      </Box>
      <Paper sx={{ p: 2, mt: 2 }}>
        <Typography variant="h2">Today&apos;s feeding progress</Typography>
        <LinearProgress variant="determinate" value={data.progress_percent} sx={{ mt: 1.5, height: 10, borderRadius: 5 }} />
        <Stack direction="row" justifyContent="space-between" sx={{ mt: 1 }}><Typography variant="body2">Fed quantity</Typography><Typography variant="body2" fontWeight={600}>{data.progress_percent}%</Typography></Stack>
      </Paper>
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', lg: 'minmax(0, 2fr) minmax(280px, 1fr)' }, gap: 2, mt: 2 }}>
        <Paper sx={{ p: 2 }}>
          <Typography variant="h2" gutterBottom>Latest feed activity</Typography>
          <TableContainer sx={{ overflowX: 'auto' }}><Table size="small" sx={{ minWidth: 620 }}><TableHead><TableRow><TableCell>Material</TableCell><TableCell>Line</TableCell><TableCell>Quantity</TableCell><TableCell>Fed by</TableCell><TableCell>When</TableCell></TableRow></TableHead><TableBody>
            {data.latest_feeds.map((feed) => <TableRow key={`${feed.fed_at}-${feed.material_code}-${feed.quantity}`}><TableCell><strong>{feed.material_code}</strong><br /><Typography variant="body2">{feed.material_desc ?? 'No description'}</Typography></TableCell><TableCell>{feed.production_line ?? '—'}</TableCell><TableCell>{feed.quantity.toLocaleString()} {feed.uom ?? ''}</TableCell><TableCell>{feed.fed_by_name ?? '—'}</TableCell><TableCell>{timeAgo(feed.fed_at)}</TableCell></TableRow>)}
            {!data.latest_feeds.length && <TableRow><TableCell colSpan={5}>No completed feed activity yet.</TableCell></TableRow>}
          </TableBody></Table></TableContainer>
        </Paper>
        <Paper sx={{ p: 2 }}><Typography variant="h2" gutterBottom>Users and activity</Typography><Table size="small"><TableHead><TableRow><TableCell>Role</TableCell><TableCell>Total</TableCell><TableCell>Online</TableCell></TableRow></TableHead><TableBody>{data.user_stats.map((stat) => <TableRow key={stat.role}><TableCell>{roleLabel(stat.role)}</TableCell><TableCell>{stat.total}</TableCell><TableCell><Chip size="small" label={stat.online} color={stat.online ? 'success' : 'default'} /></TableCell></TableRow>)}</TableBody></Table></Paper>
      </Box>
    </Box>
  );
}
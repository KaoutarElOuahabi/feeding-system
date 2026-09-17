import { useEffect, useMemo, useRef, useState } from 'react';
import type { MouseEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  AppBar,
  Avatar,
  Badge,
  Box,
  Chip,
  Drawer,
  Divider,
  List,
  ListItemButton,
  ListItemText,
  IconButton,
  Menu,
  MenuItem,
  Tab,
  Tabs,
  Toolbar,
  Tooltip,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material';
import MenuIcon from '@mui/icons-material/Menu';

import { apiClient } from '../api/client';
import type { ProductionRequest, Role, UnplannedApprovalItem, WarehouseQueueItem } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { roleLabel } from '../auth/roles';
import { buildTeamLeaderUpdateKeys, loadSeenTeamLeaderUpdateKeys } from '../notifications/teamLeaderUpdates';

// Keep the Unplanned badge in step with the live board (same cadence).
const UNPLANNED_REFRESH_MS = 5_000;
const HEADER_BG = 'linear-gradient(90deg, #1B8A5A 0%, #17764D 55%, #146B45 100%)';
const HEADER_TEXT = '#FFFFFF';
const TAB_ACTIVE_BG = 'rgba(255, 255, 255, 0.16)';
const TAB_HOVER_BG = 'rgba(255, 255, 255, 0.12)';

// Only roles with real screens have nav items.
// planner / manager keep their DB role but have no UI pages in V1.
const NAV_ITEMS: Record<Role, { label: string; path: string }[]> = {
  team_leader: [
    { label: 'New Request', path: '/app/production/new' },
    { label: 'My Requests', path: '/app/production/requests' },
  ],
  preparer: [
    { label: 'Demand', path: '/app/preparation/demand' },
    { label: 'My Requests', path: '/app/production/requests' },
    { label: 'Shared History', path: '/app/preparation/returns' },
  ],
  logistics: [
    { label: 'Queue', path: '/app/board' },
    { label: 'Returns', path: '/app/warehouse-returns' },
    { label: 'Needs Approval', path: '/app/unplanned' },
    { label: 'Feed', path: '/app/warehouse' },
    { label: 'Feed History', path: '/app/history' },
    { label: 'Update LT10', path: '/app/import' },
  ],
  procurement: [
    { label: 'Unplanned Approvals', path: '/app/unplanned-approvals' },
    { label: 'Control List', path: '/app/control' },
    { label: 'Stock Control', path: '/app/stock-control' },
    { label: 'Import', path: '/app/import' },
    { label: 'Stock History', path: '/app/stock-history' },
  ],
  planner: [],
  manager: [],
  admin: [
    { label: 'Dashboard', path: '/app/admin/dashboard' },
    { label: 'Monitor', path: '/app/admin/monitor' },
    { label: 'Users', path: '/app/admin/users' },
  ],
};

function initials(name: string): string {
  return name
    .split(' ')
    .filter(Boolean)
    .map((part) => part[0])
    .slice(0, 2)
    .join('')
    .toUpperCase();
}

export function NavBar() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const theme = useTheme();
  // Collapse the nav into a hamburger on phones; full tabs from md up.
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const [anchorEl, setAnchorEl] = useState<HTMLElement | null>(null);
  const [navAnchorEl, setNavAnchorEl] = useState<HTMLElement | null>(null);
  const prevAlertCountRef = useRef(0);

  // Live count of OPEN unplanned requests, so the warehouse sees "Unplanned (2)"
  // on the nav even while watching the Planned board. Polls in the background.
  const unplannedQuery = useQuery({
    queryKey: ['unplanned-open-count'],
    enabled: user?.role === 'logistics',
    refetchInterval: UNPLANNED_REFRESH_MS,
    refetchIntervalInBackground: true,
    queryFn: async () => {
      const { data } = await apiClient.get<WarehouseQueueItem[]>('/warehouse/queue', {
        params: { status: 'OPEN', planned: false },
      });
      return data.length;
    },
  });
  const unplannedCount = unplannedQuery.data ?? 0;

  const queueCountQuery = useQuery({
    queryKey: ['warehouse-open-queue-count'],
    enabled: user?.role === 'logistics',
    refetchInterval: UNPLANNED_REFRESH_MS,
    refetchIntervalInBackground: true,
    queryFn: async () => {
      const { data } = await apiClient.get<WarehouseQueueItem[]>('/warehouse/queue', {
        params: { status: 'OPEN', planned: true },
      });
      return data.length;
    },
  });
  const queueCount = queueCountQuery.data ?? 0;

  const pendingReturnsQuery = useQuery({
    queryKey: ['warehouse-pending-returns-count'],
    enabled: user?.role === 'logistics',
    refetchInterval: UNPLANNED_REFRESH_MS,
    refetchIntervalInBackground: true,
    queryFn: async () => {
      const { data } = await apiClient.get<WarehouseQueueItem[]>('/warehouse/returns', {
        params: { status: 'PENDING' },
      });
      return data.length;
    },
  });
  const pendingReturnsCount = pendingReturnsQuery.data ?? 0;

  // Procurement/admin: count of unplanned requests waiting approval.
  const pendingApprovalsQuery = useQuery({
    queryKey: ['pending-approvals-count'],
    enabled: user?.role === 'procurement' || user?.role === 'admin',
    refetchInterval: UNPLANNED_REFRESH_MS,
    refetchIntervalInBackground: true,
    queryFn: async () => {
      const { data } = await apiClient.get<UnplannedApprovalItem[]>('/warehouse/requests/pending');
      return data.length;
    },
  });
  const pendingApprovalsCount = pendingApprovalsQuery.data ?? 0;

  // Team leader: interactions posted today on their requests:
  // - procurement decisions on unplanned requests (approved/rejected)
  // - warehouse progress on lines (IN_PROGRESS / DONE)
  const tlUpdatesQuery = useQuery({
    queryKey: ['team-leader-interactions-count'],
    enabled: user?.role === 'team_leader' || user?.role === 'preparer',
    refetchInterval: UNPLANNED_REFRESH_MS,
    refetchIntervalInBackground: true,
    queryFn: async () => {
      const { data } = await apiClient.get<ProductionRequest[]>('/requests/mine');
      return buildTeamLeaderUpdateKeys(data);
    },
  });
  const teamLeaderUpdateKeys = tlUpdatesQuery.data ?? [];
  const teamLeaderUpdatesCount = useMemo(() => {
    if ((user?.role !== 'team_leader' && user?.role !== 'preparer') || !user.personnel_id) return 0;
    const seen = loadSeenTeamLeaderUpdateKeys(user.personnel_id);
    return teamLeaderUpdateKeys.filter((k) => !seen.has(k)).length;
  }, [teamLeaderUpdateKeys, user?.role, user?.personnel_id]);

  const alertCount =
    user?.role === 'logistics'
      ? unplannedCount
      : user?.role === 'procurement' || user?.role === 'admin'
        ? pendingApprovalsCount
        : user?.role === 'team_leader' || user?.role === 'preparer'
          ? teamLeaderUpdatesCount
          : 0;

  const alertLabel =
    user?.role === 'logistics'
      ? 'unplanned requests need attention'
      : user?.role === 'procurement' || user?.role === 'admin'
        ? 'unplanned requests waiting approval'
        : user?.role === 'team_leader' || user?.role === 'preparer'
            ? 'request interactions updated today'
          : 'updates available';

  function navLabel(item: { label: string; path: string }): string {
    const role = user?.role;
    if (role === 'logistics' && item.path === '/app/board' && queueCount > 0) {
      return `${item.label} (${queueCount})`;
    }
    if (role === 'logistics' && item.path === '/app/warehouse-returns' && pendingReturnsCount > 0) {
      return `${item.label} (${pendingReturnsCount})`;
    }
    if (role === 'logistics' && item.path === '/app/unplanned' && unplannedCount > 0) {
      return `${item.label} (${unplannedCount})`;
    }
    if ((role === 'procurement' || role === 'admin') && item.path === '/app/unplanned-approvals' && pendingApprovalsCount > 0) {
      return `${item.label} (${pendingApprovalsCount})`;
    }
    return item.label;
  }

  useEffect(() => {
    const baseTitle = 'Feeding System';
    const hasAlert = alertCount > 0;
    document.title = hasAlert ? `(${alertCount}) ${baseTitle}` : baseTitle;

    return () => {
      document.title = baseTitle;
    };
  }, [alertCount]);

  useEffect(() => {
    if (!user?.role) {
      prevAlertCountRef.current = 0;
      return;
    }

    const previous = prevAlertCountRef.current;
    prevAlertCountRef.current = alertCount;
    const increased = alertCount > previous;

    if (!increased || !document.hidden || typeof window === 'undefined') {
      return;
    }
    if (!('Notification' in window) || Notification.permission !== 'granted') {
      return;
    }

    const notification = new Notification('Feeding System update', {
      body: `${alertCount} ${alertLabel}.`,
      icon: '/favicon.svg',
      tag: 'feeding-system-alerts',
    });
    setTimeout(() => notification.close(), 7000);
  }, [alertCount, alertLabel, user?.role]);

  useEffect(() => {
    if (!user?.role || typeof window === 'undefined') {
      return;
    }
    if (!('Notification' in window) || Notification.permission !== 'default') {
      return;
    }

    // Best effort permission request; browsers may ignore this without a user gesture.
    void Notification.requestPermission();
  }, [user?.role]);

  if (!user) {
    return null;
  }

  const items = NAV_ITEMS[user.role] ?? [];
  const current: string | false =
    [...items]
      .sort((a, b) => b.path.length - a.path.length)
      .find((item) => location.pathname === item.path || location.pathname.startsWith(`${item.path}/`))?.path ?? false;

  function go(path: string) {
    setNavAnchorEl(null);
    navigate(path);
  }

  return (
    <AppBar
      position="sticky"
      color="primary"
      sx={{
        top: 0,
        background: HEADER_BG,
        boxShadow: '0 6px 20px rgba(20, 107, 69, 0.35)',
      }}
    >
      <Toolbar sx={{ gap: { xs: 0.5, md: 2 }, px: { xs: 1, sm: 2 }, minHeight: { xs: 56, sm: 64 } }}>
        {/* Hamburger on mobile (only when there are items to show). */}
        {isMobile && items.length > 0 && (
          <>
            <IconButton
              color="inherit"
              edge="start"
              aria-label="menu"
              onClick={(e) => setNavAnchorEl(e.currentTarget)}
              sx={{ p: { xs: 0.75, sm: 1 } }}
            >
              <Badge color="error" badgeContent={alertCount} max={99} invisible={alertCount === 0}>
                <MenuIcon />
              </Badge>
            </IconButton>
            <Drawer
              anchor="left"
              open={navAnchorEl !== null}
              onClose={() => setNavAnchorEl(null)}
              PaperProps={{ sx: { width: 280, p: 1.5 } }}
            >
              <Typography variant="h2" sx={{ px: 1, py: 1, color: 'primary.main' }}>
                Feeding System
              </Typography>
              <List>
                {items.map((item) => (
                  <ListItemButton
                    key={item.path}
                    selected={item.path === current}
                    onClick={() => go(item.path)}
                  >
                    <ListItemText
                      primary={navLabel(item)}
                    />
                  </ListItemButton>
                ))}
              </List>
            </Drawer>
          </>
        )}

        <Typography
          variant="h2"
          sx={{
            cursor: 'pointer',
            whiteSpace: 'nowrap',
            color: HEADER_TEXT,
            fontWeight: 700,
            letterSpacing: '0.02em',
            fontSize: { xs: '0.95rem', sm: '1.25rem' },
            lineHeight: 1.2,
          }}
          onClick={() => navigate('/')}
        >
          Feeding System
        </Typography>

        <Box sx={{ flexGrow: 1, display: 'flex', justifyContent: 'center' }}>
          {!isMobile && items.length > 0 && (
            <Tabs
              value={current}
              onChange={(_event, value: string) => navigate(value)}
              textColor="inherit"
              variant="scrollable"
              scrollButtons="auto"
              TabIndicatorProps={{ style: { backgroundColor: HEADER_TEXT, height: 3 } }}
              sx={{
                '& .MuiTab-root': {
                  minHeight: 44,
                  color: HEADER_TEXT,
                  opacity: 0.9,
                  borderRadius: 1,
                  mx: 0.25,
                  textTransform: 'none',
                  fontWeight: 600,
                },
                '& .MuiTab-root:hover': {
                  bgcolor: TAB_HOVER_BG,
                },
                '& .Mui-selected': {
                  opacity: 1,
                  bgcolor: TAB_ACTIVE_BG,
                },
              }}
            >
              {items.map((item) => (
                <Tab
                  key={item.path}
                  value={item.path}
                  label={navLabel(item)}
                />
              ))}
            </Tabs>
          )}
        </Box>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: { xs: 0, sm: 1 } }}>
          <Box sx={{ display: { xs: 'none', sm: 'flex' }, alignItems: 'center', gap: 1 }}>
            <Typography variant="body1" sx={{ color: HEADER_TEXT, fontWeight: 500 }}>
              {user.full_name}
            </Typography>
            <Chip
              size="small"
              label={roleLabel(user.role)}
              sx={{
                color: HEADER_TEXT,
                borderColor: 'rgba(255, 255, 255, 0.55)',
                bgcolor: 'rgba(255, 255, 255, 0.12)',
              }}
              variant="outlined"
            />
          </Box>
          <Tooltip title="Account">
            <IconButton
              onClick={(event: MouseEvent<HTMLElement>) => setAnchorEl(event.currentTarget)}
              size="small"
              sx={{ color: HEADER_TEXT }}
            >
              <Avatar
                sx={{
                  bgcolor: 'rgba(255, 255, 255, 0.22)',
                  color: HEADER_TEXT,
                  width: 36,
                  height: 36,
                  fontWeight: 700,
                }}
              >
                {initials(user.full_name)}
              </Avatar>
            </IconButton>
          </Tooltip>
          <Menu anchorEl={anchorEl} open={anchorEl !== null} onClose={() => setAnchorEl(null)}>
            <MenuItem disabled>{roleLabel(user.role)}</MenuItem>
            <Divider />
            <MenuItem
              onClick={() => {
                setAnchorEl(null);
                logout();
              }}
            >
              Logout
            </MenuItem>
          </Menu>
        </Box>
      </Toolbar>
    </AppBar>
  );
}

import { useState } from 'react';
import type { MouseEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  AppBar,
  Avatar,
  Badge,
  Box,
  Divider,
  IconButton,
  ListItemText,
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
import type { Role, WarehouseQueueItem } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { roleLabel } from '../auth/roles';

// Keep the Unplanned badge in step with the live board (same cadence).
const UNPLANNED_REFRESH_MS = 5_000;

// Only roles with real screens have nav items. procurement / planner / manager
// keep their DB role but have no UI pages in V1.
const NAV_ITEMS: Record<Role, { label: string; path: string }[]> = {
  team_leader: [
    { label: 'New Request', path: '/production/new' },
    { label: 'My Requests', path: '/production/requests' },
  ],
  logistics: [
    { label: 'Planned', path: '/board' },
    { label: 'Unplanned', path: '/unplanned' },
    { label: 'Warehouse', path: '/warehouse' },
    { label: 'History', path: '/history' },
  ],
  procurement: [],
  planner: [],
  manager: [],
  admin: [
    { label: 'Users', path: '/admin/users' },
    { label: 'Control List', path: '/control' },
    { label: 'Stock Control', path: '/stock-control' },
    { label: 'Import', path: '/import' },
    { label: 'Stock History', path: '/stock-history' },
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

  if (!user) {
    return null;
  }

  const items = NAV_ITEMS[user.role] ?? [];
  const current: string | false =
    items.find((item) => location.pathname.startsWith(item.path))?.path ?? false;

  function go(path: string) {
    setNavAnchorEl(null);
    navigate(path);
  }

  return (
    <AppBar position="static" color="primary">
      <Toolbar sx={{ gap: { xs: 1, md: 2 } }}>
        {/* Hamburger on mobile (only when there are items to show). */}
        {isMobile && items.length > 0 && (
          <>
            <IconButton
              color="inherit"
              edge="start"
              aria-label="menu"
              onClick={(e) => setNavAnchorEl(e.currentTarget)}
            >
              <Badge color="error" badgeContent={unplannedCount} max={99} invisible={unplannedCount === 0}>
                <MenuIcon />
              </Badge>
            </IconButton>
            <Menu
              anchorEl={navAnchorEl}
              open={navAnchorEl !== null}
              onClose={() => setNavAnchorEl(null)}
            >
              {items.map((item) => (
                <MenuItem
                  key={item.path}
                  selected={item.path === current}
                  onClick={() => go(item.path)}
                >
                  <ListItemText>{item.label}</ListItemText>
                  {item.path === '/unplanned' && unplannedCount > 0 && (
                    <Badge color="error" badgeContent={unplannedCount} max={99} sx={{ ml: 2 }} />
                  )}
                </MenuItem>
              ))}
            </Menu>
          </>
        )}

        <Typography
          variant="h6"
          sx={{
            fontWeight: 700,
            cursor: 'pointer',
            whiteSpace: 'nowrap',
            fontSize: { xs: '1rem', md: '1.25rem' },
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
              TabIndicatorProps={{ style: { backgroundColor: '#ffffff' } }}
            >
              {items.map((item) => (
                <Tab
                  key={item.path}
                  value={item.path}
                  label={
                    item.path === '/unplanned' ? (
                      <Badge
                        color="error"
                        badgeContent={unplannedCount}
                        max={99}
                        sx={{ '& .MuiBadge-badge': { right: -6, top: 2 } }}
                      >
                        {item.label}
                      </Badge>
                    ) : (
                      item.label
                    )
                  }
                />
              ))}
            </Tabs>
          )}
        </Box>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Typography variant="body2" sx={{ display: { xs: 'none', sm: 'block' } }}>
            {user.full_name}
          </Typography>
          <Tooltip title="Account">
            <IconButton
              onClick={(event: MouseEvent<HTMLElement>) => setAnchorEl(event.currentTarget)}
              size="small"
            >
              <Avatar sx={{ bgcolor: 'secondary.main', width: 36, height: 36 }}>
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

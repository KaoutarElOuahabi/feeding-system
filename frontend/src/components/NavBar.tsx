import { useState } from 'react';
import type { MouseEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  AppBar,
  Avatar,
  Box,
  IconButton,
  Menu,
  MenuItem,
  Tab,
  Tabs,
  Toolbar,
  Tooltip,
  Typography,
} from '@mui/material';

import type { Role } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { roleLabel } from '../auth/roles';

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
  procurement: [
    { label: 'Approvals', path: '/procurement/approvals' },
    { label: 'Control List', path: '/control' },
    { label: 'Stock History', path: '/stock-history' },
  ],
  planner: [
    { label: 'Import', path: '/import' },
    { label: 'Stock History', path: '/stock-history' },
  ],
  manager: [],
  admin: [
    { label: 'Users', path: '/admin/users' },
    { label: 'Control List', path: '/control' },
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
  const [anchorEl, setAnchorEl] = useState<HTMLElement | null>(null);

  if (!user) {
    return null;
  }

  const items = NAV_ITEMS[user.role] ?? [];
  const current: string | false =
    items.find((item) => location.pathname.startsWith(item.path))?.path ?? false;

  return (
    <AppBar position="static" color="primary">
      <Toolbar sx={{ gap: 2 }}>
        <Typography
          variant="h6"
          sx={{ fontWeight: 700, cursor: 'pointer', whiteSpace: 'nowrap' }}
          onClick={() => navigate('/')}
        >
          Feeding System
        </Typography>

        <Box sx={{ flexGrow: 1, display: 'flex', justifyContent: 'center' }}>
          {items.length > 0 && (
            <Tabs
              value={current}
              onChange={(_event, value: string) => navigate(value)}
              textColor="inherit"
              TabIndicatorProps={{ style: { backgroundColor: '#ffffff' } }}
            >
              {items.map((item) => (
                <Tab key={item.path} label={item.label} value={item.path} />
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

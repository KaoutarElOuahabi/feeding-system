import { createTheme } from '@mui/material/styles';

// Clean, professional look with a teal primary (Suprajit/PRETTL-style).
export const theme = createTheme({
  palette: {
    primary: { main: '#1D9E75', contrastText: '#ffffff' },
    secondary: { main: '#0F6E50' },
    background: { default: '#F5F7FA', paper: '#ffffff' },
    success: { main: '#1D9E75' },
  },
  shape: { borderRadius: 8 },
  typography: {
    fontFamily: 'Roboto, Helvetica, Arial, sans-serif',
    h5: { fontWeight: 600 },
    h6: { fontWeight: 600 },
  },
  components: {
    MuiButton: { defaultProps: { disableElevation: true } },
    MuiPaper: { styleOverrides: { root: { backgroundImage: 'none' } } },
  },
});

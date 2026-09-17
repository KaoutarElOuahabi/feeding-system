import { createTheme } from '@mui/material/styles';

export const theme = createTheme({
  palette: {
    primary: {
      main: '#1B8A5A',
      dark: '#146B45',
      light: '#E8F5EE',
      contrastText: '#ffffff',
    },
    success: { main: '#1B8A5A' },
    warning: { main: '#E67E22' },
    error: { main: '#C0392B' },
    info: { main: '#2980B9' },
    secondary: { main: '#7F8C8D' },
    background: { default: '#F5F5F5', paper: '#FFFFFF' },
  },
  shape: { borderRadius: 8 },
  typography: {
    fontFamily: 'Roboto, Helvetica, Arial, sans-serif',
    h1: { fontSize: '22px', fontWeight: 500, lineHeight: 1.2 },
    h2: { fontSize: '16px', fontWeight: 500 },
    body1: { fontSize: '14px' },
    body2: { fontSize: '12px', color: '#7F8C8D' },
  },
  components: {
    MuiCssBaseline: {
      styleOverrides: {
        body: {
          overscrollBehavior: 'none',
        },
      },
    },
    MuiButton: {
      defaultProps: { disableElevation: true },
      styleOverrides: {
        root: {
          borderRadius: 6,
          minHeight: 44,
          textTransform: 'none',
          '@media (max-width:600px)': {
            minHeight: 46,
          },
        },
      },
    },
    MuiCard: {
      styleOverrides: {
        root: {
          borderRadius: 8,
          boxShadow: 'none',
          border: '1px solid #E0E0E0',
        },
      },
    },
    MuiPaper: {
      styleOverrides: {
        root: {
          backgroundImage: 'none',
          boxShadow: 'none',
          border: '1px solid #E0E0E0',
        },
      },
    },
    MuiChip: {
      styleOverrides: {
        root: {
          borderRadius: 20,
          fontWeight: 500,
        },
      },
    },
    MuiTableCell: {
      styleOverrides: {
        root: {
          padding: '10px 14px',
          '@media (min-width:900px)': {
            padding: '12px 16px',
          },
          '@media (max-width:600px)': {
            padding: '9px 10px',
          },
        },
        head: {
          fontSize: '11px',
          textTransform: 'uppercase',
          letterSpacing: '0.05em',
          color: '#7F8C8D',
          fontWeight: 600,
        },
      },
    },
    MuiTableRow: {
      styleOverrides: {
        root: {
          '&:hover': {
            backgroundColor: '#E8F5EE',
          },
        },
      },
    },
    MuiIconButton: {
      styleOverrides: {
        root: {
          width: 36,
          height: 36,
          color: '#7F8C8D',
        },
      },
    },
    MuiDialog: {
      styleOverrides: {
        paper: {
          '@media (max-width:600px)': {
            margin: 8,
            width: 'calc(100% - 16px)',
            maxWidth: 'none',
          },
        },
      },
    },
    MuiDialogActions: {
      styleOverrides: {
        root: {
          '@media (max-width:600px)': {
            flexDirection: 'column-reverse',
            alignItems: 'stretch',
            gap: 8,
            padding: '8px 16px 16px',
            '& > :not(:first-of-type)': { marginLeft: 0 },
          },
        },
      },
    },
  },
});

import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { CssBaseline, GlobalStyles, ThemeProvider } from '@mui/material';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import App from './App';
import { AuthProvider } from './auth/AuthContext';
import { theme } from './theme';

const queryClient = new QueryClient();

ReactDOM.createRoot(document.getElementById('root') as HTMLElement).render(
  <React.StrictMode>
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <GlobalStyles
        styles={{
          '*': { boxSizing: 'border-box' },
          html: { WebkitTextSizeAdjust: '100%', overflowX: 'hidden' },
          body: {
            margin: 0,
            minWidth: 0,
            width: '100%',
            minHeight: '100vh',
            backgroundColor: '#F5F5F5',
            overflowX: 'hidden',
          },
          '#root': {
            width: '100%',
            minHeight: '100vh',
          },
          img: { maxWidth: '100%', display: 'block' },
          a: { textDecoration: 'none' },
        }}
      />
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <AuthProvider>
            <App />
          </AuthProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </ThemeProvider>
  </React.StrictMode>,
);

import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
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
import UploadFileIcon from '@mui/icons-material/UploadFile';
import EventNoteIcon from '@mui/icons-material/EventNote';
import Inventory2Icon from '@mui/icons-material/Inventory2';

import { apiClient } from '../api/client';
import { apiErrorMessage } from '../api/errors';
import type { ImportLogRow, ImportResult, ImportType } from '../api/types';

const TYPE_LABEL: Record<ImportType, string> = {
  plan: 'Weekly plan',
  lt10: 'LT10 stock',
};

function formatTimestamp(iso: string): string {
  const normalized = iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

/** One upload card: pick an .xlsx, POST it, show the result or error. */
function UploadCard({
  endpoint,
  type,
  title,
  description,
  icon,
}: {
  endpoint: string;
  type: ImportType;
  title: string;
  description: string;
  icon: React.ReactNode;
}) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [fileName, setFileName] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append('file', file);
      const { data } = await apiClient.post<ImportResult>(endpoint, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      return data;
    },
    onSettled: () => {
      // Refresh the history whether it succeeded or failed (a FAILED row is logged too).
      queryClient.invalidateQueries({ queryKey: ['import-history'] });
    },
  });

  function pick(file: File | undefined) {
    if (!file) return;
    setFileName(file.name);
    mutation.mutate(file);
  }

  return (
    <Paper sx={{ p: 3, flex: 1, minWidth: 300 }}>
      <Stack spacing={2}>
        <Stack direction="row" spacing={1.5} alignItems="center">
          {icon}
          <Box>
            <Typography variant="h6">{title}</Typography>
            <Typography variant="body2" color="text.secondary">
              {description}
            </Typography>
          </Box>
        </Stack>

        <input
          ref={inputRef}
          type="file"
          accept=".xlsx,.xls"
          hidden
          onChange={(e) => {
            pick(e.target.files?.[0]);
            e.target.value = ''; // allow re-picking the same file
          }}
        />
        <Button
          variant="contained"
          startIcon={mutation.isPending ? <CircularProgress size={18} color="inherit" /> : <UploadFileIcon />}
          disabled={mutation.isPending}
          onClick={() => inputRef.current?.click()}
        >
          {mutation.isPending ? 'Importing…' : `Choose ${TYPE_LABEL[type]} Excel`}
        </Button>

        {fileName && !mutation.isPending && (
          <Typography variant="caption" color="text.secondary">
            Last file: {fileName}
          </Typography>
        )}

        {mutation.isSuccess && (
          <Alert severity="success" onClose={() => mutation.reset()}>
            {mutation.data.message}
          </Alert>
        )}
        {mutation.isError && (
          <Alert severity="error" onClose={() => mutation.reset()}>
            {apiErrorMessage(mutation.error, 'Import failed.')}
          </Alert>
        )}
      </Stack>
    </Paper>
  );
}

export function ImportPage() {
  const historyQuery = useQuery({
    queryKey: ['import-history'],
    queryFn: async () => {
      const { data } = await apiClient.get<ImportLogRow[]>('/imports/history');
      return data;
    },
  });

  const rows = historyQuery.data ?? [];

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5" gutterBottom>
          Import
        </Typography>
        <Typography color="text.secondary">
          Upload the weekly plan and the LT10 stock export straight from the browser — no terminal.
          A bad file imports nothing and shows why. Re-uploading replaces that data.
        </Typography>
      </Box>

      <Stack direction={{ xs: 'column', md: 'row' }} spacing={3}>
        <UploadCard
          endpoint="/imports/plan"
          type="plan"
          title="Upload weekly plan"
          description="The ROH Planning Excel — loads lines, part numbers, materials, BOM and the daily plan for the week."
          icon={<EventNoteIcon color="primary" sx={{ fontSize: 36 }} />}
        />
        <UploadCard
          endpoint="/imports/lt10"
          type="lt10"
          title="Upload LT10 stock"
          description="The LT10 export — replaces the current stock snapshot (SAP is always the truth)."
          icon={<Inventory2Icon color="primary" sx={{ fontSize: 36 }} />}
        />
      </Stack>

      <Box>
        <Typography variant="h6" gutterBottom>
          Import history
        </Typography>
        {historyQuery.isError && (
          <Alert severity="error">
            {apiErrorMessage(historyQuery.error, 'Failed to load the import history.')}
          </Alert>
        )}
        <Paper>
          {historyQuery.isLoading ? (
            <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
              <CircularProgress />
            </Box>
          ) : rows.length === 0 ? (
            <Box sx={{ py: 6, textAlign: 'center' }}>
              <Typography color="text.secondary">No imports yet.</Typography>
            </Box>
          ) : (
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>When</TableCell>
                    <TableCell>Type</TableCell>
                    <TableCell>File</TableCell>
                    <TableCell>By</TableCell>
                    <TableCell align="right">Rows</TableCell>
                    <TableCell>Status</TableCell>
                    <TableCell>Detail</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {rows.map((row) => (
                    <TableRow key={row.id} hover>
                      <TableCell>{formatTimestamp(row.imported_at)}</TableCell>
                      <TableCell>{row.import_type ? TYPE_LABEL[row.import_type] : '—'}</TableCell>
                      <TableCell sx={{ maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {row.source_file ?? '—'}
                      </TableCell>
                      <TableCell>{row.imported_by_name ?? '—'}</TableCell>
                      <TableCell align="right">{row.rows_loaded ?? '—'}</TableCell>
                      <TableCell>
                        <Chip
                          size="small"
                          color={row.status === 'OK' ? 'success' : 'error'}
                          label={row.status ?? '—'}
                        />
                      </TableCell>
                      <TableCell sx={{ maxWidth: 320 }}>
                        <Typography variant="caption">{row.message ?? '—'}</Typography>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </Paper>
      </Box>
    </Stack>
  );
}

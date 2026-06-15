import { useEffect, useRef, useState } from 'react';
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
import type {
  ImportLogRow,
  ImportResult,
  ImportType,
  PlanImportJob,
  PlanImportStatus,
} from '../api/types';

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

type Outcome = { severity: 'success' | 'error'; message: string };

/** One upload card: pick an .xlsx, POST it, show the result or error.
 *
 * Two flows, by ``background``:
 *  - sync (LT10): POST returns the ImportResult directly.
 *  - background (weekly plan): POST returns 202 + job_id; we then poll
 *    ``/imports/plan/status/{job_id}`` every 2s, showing "Importing… X%" until
 *    the job finishes, so the browser never waits on the long request.
 */
function UploadCard({
  endpoint,
  type,
  title,
  description,
  icon,
  background = false,
}: {
  endpoint: string;
  type: ImportType;
  title: string;
  description: string;
  icon: React.ReactNode;
  background?: boolean;
}) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [jobId, setJobId] = useState<number | null>(null);
  const [progress, setProgress] = useState(0);
  const [outcome, setOutcome] = useState<Outcome | null>(null);

  const mutation = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append('file', file);
      const { data } = await apiClient.post<ImportResult | PlanImportJob>(endpoint, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      return data;
    },
    onSuccess: (data) => {
      if (background) {
        // 202 accepted — start polling for the job's result.
        setJobId((data as PlanImportJob).job_id);
      } else {
        setOutcome({ severity: 'success', message: (data as ImportResult).message });
        queryClient.invalidateQueries({ queryKey: ['import-history'] });
      }
    },
    onError: (error) => {
      // A synchronous upload (or the 202 request itself) failed outright.
      setOutcome({ severity: 'error', message: apiErrorMessage(error, 'Import failed.') });
      queryClient.invalidateQueries({ queryKey: ['import-history'] });
    },
  });

  // Poll the background job until it reaches a terminal state.
  const statusQuery = useQuery({
    queryKey: ['plan-import-status', jobId],
    enabled: background && jobId !== null && outcome === null,
    queryFn: async () => {
      const { data } = await apiClient.get<PlanImportStatus>(
        `/imports/plan/status/${jobId}`,
      );
      return data;
    },
    refetchInterval: (query) => {
      const s = query.state.data?.status;
      return s === 'OK' || s === 'FAILED' ? false : 2000;
    },
  });

  // Resolve the card when the job finishes.
  useEffect(() => {
    const s = statusQuery.data?.status;
    if (s !== 'OK' && s !== 'FAILED') return;
    setProgress(100);
    setOutcome({
      severity: s === 'OK' ? 'success' : 'error',
      message: statusQuery.data?.message ?? (s === 'OK' ? 'Import complete.' : 'Import failed.'),
    });
    setJobId(null);
    queryClient.invalidateQueries({ queryKey: ['import-history'] });
  }, [statusQuery.data?.status, statusQuery.data?.message, queryClient]);

  // While importing (uploading, or waiting on the background job), creep a
  // simulated progress bar toward 95% — the backend reports no real percentage.
  const importing = mutation.isPending || (background && jobId !== null && outcome === null);
  useEffect(() => {
    if (!importing) return;
    const timer = setInterval(() => setProgress((p) => Math.min(p + 7, 95)), 600);
    return () => clearInterval(timer);
  }, [importing]);

  function pick(file: File | undefined) {
    if (!file) return;
    setFileName(file.name);
    setOutcome(null);
    setJobId(null);
    setProgress(background ? 5 : 0);
    mutation.mutate(file);
  }

  const buttonLabel = importing
    ? background
      ? `Importing… ${progress}%`
      : 'Importing…'
    : `Choose ${TYPE_LABEL[type]} Excel`;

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
          startIcon={importing ? <CircularProgress size={18} color="inherit" /> : <UploadFileIcon />}
          disabled={importing}
          onClick={() => inputRef.current?.click()}
        >
          {buttonLabel}
        </Button>

        {fileName && !importing && (
          <Typography variant="caption" color="text.secondary">
            Last file: {fileName}
          </Typography>
        )}

        {outcome && (
          <Alert severity={outcome.severity} onClose={() => setOutcome(null)}>
            {outcome.message}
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
          background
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

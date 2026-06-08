import { Paper, Typography } from '@mui/material';

export function ProductionRequests() {
  return (
    <Paper sx={{ p: 4 }}>
      <Typography variant="h5" gutterBottom>
        My Requests
      </Typography>
      <Typography color="text.secondary">
        List your requests, cancel SENT lines, and confirm receipt. (Built in a later phase.)
      </Typography>
    </Paper>
  );
}

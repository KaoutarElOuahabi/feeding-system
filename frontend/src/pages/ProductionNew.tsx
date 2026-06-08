import { Paper, Typography } from '@mui/material';

export function ProductionNew() {
  return (
    <Paper sx={{ p: 4 }}>
      <Typography variant="h5" gutterBottom>
        New Request
      </Typography>
      <Typography color="text.secondary">
        Select a line and part number, drag materials, set quantities, and send. (Built in a later
        phase.)
      </Typography>
    </Paper>
  );
}

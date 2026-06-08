import { Paper, Typography } from '@mui/material';

export function WarehousePrep() {
  return (
    <Paper sx={{ p: 4 }}>
      <Typography variant="h5" gutterBottom>
        Warehouse Preparation
      </Typography>
      <Typography color="text.secondary">
        Filter the open queue by line, then scan material + storage unit to prepare. (Built in a
        later phase.)
      </Typography>
    </Paper>
  );
}

import { Navigate, Route, Routes } from 'react-router-dom';

import { AppLayout } from './components/AppLayout';
import { ProtectedRoute } from './auth/ProtectedRoute';
import { AdminUsers } from './pages/AdminUsers';
import { ChangePassword } from './pages/ChangePassword';
import { ComingRequests } from './pages/ComingRequests';
import { ControlList } from './pages/ControlList';
import { History } from './pages/History';
import { Home } from './pages/Home';
import { ImportPage } from './pages/ImportPage';
import { Login } from './pages/Login';
import { ProductionNew } from './pages/ProductionNew';
import { ProductionRequests } from './pages/ProductionRequests';
import { StockControl } from './pages/StockControl';
import { StockHistory } from './pages/StockHistory';
import { UnplannedApprovals } from './pages/UnplannedApprovals';
import { WarehousePrep } from './pages/WarehousePrep';

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route
        path="/change-password"
        element={
          <ProtectedRoute>
            <ChangePassword />
          </ProtectedRoute>
        }
      />

      <Route element={<AppLayout />}>
        <Route
          path="/"
          element={
            <ProtectedRoute>
              <Home />
            </ProtectedRoute>
          }
        />
        <Route
          path="/production/new"
          element={
            <ProtectedRoute allowedRoles={['team_leader']}>
              <ProductionNew />
            </ProtectedRoute>
          }
        />
        <Route
          path="/production/requests"
          element={
            <ProtectedRoute allowedRoles={['team_leader']}>
              <ProductionRequests />
            </ProtectedRoute>
          }
        />
        <Route
          path="/board"
          element={
            <ProtectedRoute allowedRoles={['logistics']}>
              <ComingRequests planned />
            </ProtectedRoute>
          }
        />
        <Route
          path="/unplanned"
          element={
            <ProtectedRoute allowedRoles={['logistics', 'admin']}>
              <ComingRequests planned={false} />
            </ProtectedRoute>
          }
        />
        <Route
          path="/warehouse"
          element={
            <ProtectedRoute allowedRoles={['logistics']}>
              <WarehousePrep />
            </ProtectedRoute>
          }
        />
        <Route
          path="/history"
          element={
            <ProtectedRoute allowedRoles={['logistics']}>
              <History />
            </ProtectedRoute>
          }
        />
        <Route
          path="/control"
          element={
            <ProtectedRoute allowedRoles={['procurement', 'admin']}>
              <ControlList />
            </ProtectedRoute>
          }
        />
        <Route
          path="/stock-control"
          element={
            <ProtectedRoute allowedRoles={['procurement', 'admin']}>
              <StockControl />
            </ProtectedRoute>
          }
        />
        <Route
          path="/import"
          element={
            <ProtectedRoute allowedRoles={['procurement', 'admin']}>
              <ImportPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/stock-history"
          element={
            <ProtectedRoute allowedRoles={['procurement', 'admin']}>
              <StockHistory />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/users"
          element={
            <ProtectedRoute allowedRoles={['admin']}>
              <AdminUsers />
            </ProtectedRoute>
          }
        />
        <Route
          path="/unplanned-approvals"
          element={
            <ProtectedRoute allowedRoles={['procurement', 'admin']}>
              <UnplannedApprovals />
            </ProtectedRoute>
          }
        />
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

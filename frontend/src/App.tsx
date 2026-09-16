import { Navigate, Route, Routes } from 'react-router-dom';

import { AppLayout } from './components/AppLayout';
import { ProtectedRoute } from './auth/ProtectedRoute';
import { AdminUsers } from './pages/AdminUsers';
import { AdminDashboard } from './pages/AdminDashboard';
import { AdminMonitor } from './pages/AdminMonitor';
import { ChangePassword } from './pages/ChangePassword';
import { ComingRequests } from './pages/ComingRequests';
import { ControlList } from './pages/ControlList';
import { History } from './pages/History';
import { Home } from './pages/Home';
import { ImportPage } from './pages/ImportPage';
import { Login } from './pages/Login';
import { PreparationDemand } from './pages/PreparationDemand';
import { PreparationReturnHistory } from './pages/PreparationReturnHistory';
import { ProductionNew } from './pages/ProductionNew';
import { ProductionRequests } from './pages/ProductionRequests';
import { StockControl } from './pages/StockControl';
import { StockHistory } from './pages/StockHistory';
import { UnplannedApprovals } from './pages/UnplannedApprovals';
import { WarehousePrep } from './pages/WarehousePrep';
import { WarehouseReturns } from './pages/WarehouseReturns';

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
          path="/app/production/new"
          element={
            <ProtectedRoute allowedRoles={['team_leader']}>
              <ProductionNew />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/production/requests"
          element={
            <ProtectedRoute allowedRoles={['team_leader', 'preparer']}>
              <ProductionRequests />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/preparation/demand"
          element={
            <ProtectedRoute allowedRoles={['preparer']}>
              <PreparationDemand />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/preparation/returns"
          element={
            <ProtectedRoute allowedRoles={['preparer']}>
              <PreparationReturnHistory />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/preparation/returns-history"
          element={<Navigate to="/app/preparation/returns" replace />}
        />
        <Route
          path="/app/board"
          element={
            <ProtectedRoute allowedRoles={['logistics']}>
              <ComingRequests planned />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/unplanned"
          element={
            <ProtectedRoute allowedRoles={['logistics', 'admin']}>
              <ComingRequests planned={false} />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/warehouse"
          element={
            <ProtectedRoute allowedRoles={['logistics']}>
              <WarehousePrep />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/warehouse-returns"
          element={
            <ProtectedRoute allowedRoles={['logistics']}>
              <WarehouseReturns />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/history"
          element={
            <ProtectedRoute allowedRoles={['logistics']}>
              <History />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/control"
          element={
            <ProtectedRoute allowedRoles={['procurement', 'admin']}>
              <ControlList />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/stock-control"
          element={
            <ProtectedRoute allowedRoles={['procurement', 'admin']}>
              <StockControl />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/import"
          element={
            <ProtectedRoute allowedRoles={['procurement', 'admin', 'logistics']}>
              <ImportPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/stock-history"
          element={
            <ProtectedRoute allowedRoles={['procurement', 'admin']}>
              <StockHistory />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/admin/monitor"
          element={<ProtectedRoute allowedRoles={['admin']}><AdminMonitor /></ProtectedRoute>}
        />
        <Route
          path="/app/admin/dashboard"
          element={<ProtectedRoute allowedRoles={['admin']}><AdminDashboard /></ProtectedRoute>}
        />
        <Route
          path="/app/admin/users"
          element={
            <ProtectedRoute allowedRoles={['admin']}>
              <AdminUsers />
            </ProtectedRoute>
          }
        />
        <Route
          path="/app/unplanned-approvals"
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

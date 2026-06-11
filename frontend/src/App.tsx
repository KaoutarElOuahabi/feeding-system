import { Navigate, Route, Routes } from 'react-router-dom';

import { AppLayout } from './components/AppLayout';
import { ProtectedRoute } from './auth/ProtectedRoute';
import { ComingRequests } from './pages/ComingRequests';
import { History } from './pages/History';
import { Home } from './pages/Home';
import { Login } from './pages/Login';
import { ProductionNew } from './pages/ProductionNew';
import { ProductionRequests } from './pages/ProductionRequests';
import { WarehousePrep } from './pages/WarehousePrep';

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />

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
              <ComingRequests />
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
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

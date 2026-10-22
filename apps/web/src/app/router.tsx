import { createBrowserRouter } from 'react-router-dom'
import { RequireAnonymous, RequireAuth } from './guards'
import { LoginPage } from '../features/auth/LoginPage'
import { SignupPage } from '../features/auth/SignupPage'
import { DatasetListPage } from '../features/datasets/DatasetListPage'
import { DatasetDetailPage } from '../features/datasets/DatasetDetailPage'
import { DashboardListPage } from '../features/dashboards/DashboardListPage'
import { DashboardEditorPage } from '../features/dashboards/DashboardEditorPage'
import { NotFoundPage } from '../features/NotFoundPage'

export const router = createBrowserRouter([
  {
    element: <RequireAnonymous />,
    children: [
      { path: '/login', element: <LoginPage /> },
      { path: '/signup', element: <SignupPage /> },
    ],
  },
  {
    element: <RequireAuth />,
    children: [
      { path: '/', element: <DatasetListPage /> },
      { path: '/datasets', element: <DatasetListPage /> },
      { path: '/datasets/:datasetId', element: <DatasetDetailPage /> },
      { path: '/dashboards', element: <DashboardListPage /> },
      { path: '/dashboards/:dashboardId', element: <DashboardEditorPage /> },
    ],
  },
  { path: '*', element: <NotFoundPage /> },
])

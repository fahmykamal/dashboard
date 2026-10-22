import { api } from './client'
import type {
  DashboardConfig,
  DashboardDocument,
  DashboardSummary,
  Dataset,
  DatasetCapabilities,
  DatasetColumn,
  PreviewResponse,
  QueryResponse,
  QuerySpec,
  UploadResponse,
  User,
} from '../types'

// --- Auth -----------------------------------------------------------------

export const authApi = {
  register: (body: { email: string; password: string; name: string; workspace_name?: string }) =>
    api.post<{ user: User }>('/auth/register', body),
  login: (body: { email: string; password: string }) => api.post<{ user: User }>('/auth/login', body),
  logout: () => api.post<{ message: string }>('/auth/logout'),
  me: (signal?: AbortSignal) => api.get<User>('/auth/me', signal),
}

// --- Datasets -------------------------------------------------------------

export const datasetsApi = {
  list: (signal?: AbortSignal) => api.get<Dataset[]>('/datasets', signal),
  get: (id: string, signal?: AbortSignal) => api.get<Dataset>(`/datasets/${id}`, signal),
  upload: (file: File, name?: string) => {
    const form = new FormData()
    form.append('file', file)
    if (name) form.append('name', name)
    return api.upload<UploadResponse>('/datasets/upload', form)
  },
  ingest: (id: string, sheets: { sheet_name: string; header_row: number }[]) =>
    api.post<Dataset>(`/datasets/${id}/ingest`, { sheets }),
  preview: (id: string, sheetId: string, limit = 50, signal?: AbortSignal) =>
    api.get<PreviewResponse>(`/datasets/${id}/sheets/${sheetId}/preview?limit=${limit}`, signal),
  capabilities: (id: string, sheetId: string, signal?: AbortSignal) =>
    api.get<DatasetCapabilities>(`/datasets/${id}/sheets/${sheetId}/capabilities`, signal),
  updateColumn: (id: string, sheetId: string, key: string, body: Partial<DatasetColumn>) =>
    api.patch<DatasetColumn>(`/datasets/${id}/sheets/${sheetId}/columns/${key}`, body),
  remove: (id: string) => api.delete<void>(`/datasets/${id}`),
}

// --- Query ----------------------------------------------------------------

export const queryApi = {
  run: (spec: QuerySpec, signal?: AbortSignal) =>
    api.post<QueryResponse>('/query', spec, signal),
}

// --- Dashboards -----------------------------------------------------------

export const dashboardsApi = {
  list: (signal?: AbortSignal) => api.get<DashboardSummary[]>('/dashboards', signal),
  get: (id: string, signal?: AbortSignal) => api.get<DashboardDocument>(`/dashboards/${id}`, signal),
  create: (config: DashboardConfig) => api.post<DashboardDocument>('/dashboards', config),
  update: (id: string, config: DashboardConfig) => api.put<DashboardDocument>(`/dashboards/${id}`, config),
  duplicate: (id: string) => api.post<DashboardDocument>(`/dashboards/${id}/duplicate`),
  remove: (id: string) => api.delete<void>(`/dashboards/${id}`),
}

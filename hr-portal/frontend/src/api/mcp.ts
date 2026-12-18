import { api } from './client'

export interface McpGrant {
  grant_id: string
  client_name: string
  scope: string
  status: 'active' | 'revoked' | 'expired' | 'disabled'
  confirmed_at: string
  expires_at: string
  last_used_at: string | null
}

interface Consent {
  display_name: string
  client_name: string
  resource: string
  scope: string
  csrf: string
}

const config = { suppressErrorToast: true }
const root = '/me/mcp'
export const mcpApi = {
  grants: () => api.get<{ eligible: boolean; address: string | null; grants: McpGrant[] }>(`${root}/grants`, config).then(r => r.data),
  revoke: (id: string) => api.delete(`${root}/grants/${encodeURIComponent(id)}`, config),
  request: (id: string) => api.get<Consent>(`${root}/requests/${encodeURIComponent(id)}`, config).then(r => r.data),
  decide: (id: string, approve: boolean, csrf: string) => api.post<{ redirect_uri: string }>(`${root}/requests/${encodeURIComponent(id)}`, { approve, csrf }, config).then(r => r.data),
}

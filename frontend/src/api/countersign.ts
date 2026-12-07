/** 跨境联防会签域接口封装：会议、凭据、授权、签领请求、回执与收件聚合。 */
import { fetchJson, request } from './client'

/** 会签域实体字段较松散，统一用可索引的记录类型承载，视图层再按需收窄。 */
export type CsEntity = Record<string, any>

export interface CsUnitView extends CsEntity {
  unit_name: string
  alias: string
  seat_name: string
  seat_status: string
  paper_signed: boolean
  paper_ref: string
  paper_holder: string
  current_agent_name: string | null
  current_agent_label: string | null
  current_auth_kind: string | null
  current_auth_status: string | null
  current_authorization_id: number | null
  authorizations: CsEntity[]
  receipt: CsEntity | null
  actual_signer: string | null
  signer_qualification?: string
  signed_at: string | null
  receipt_code?: string
  can_sign: boolean
  can_handle: boolean
  materials: CsEntity[]
  pending_materials: CsEntity[]
}

export interface CsMeetingBundle extends CsEntity {
  id: number
  code: string
  title: string
  region?: string
  leader: string
  round_label?: string
  meeting_date?: string
  status: string
  cross_border_id?: number | null
  units: CsUnitView[]
  credentials: CsEntity[]
  sign_requests: CsEntity[]
  receipts: CsEntity[]
  signed_unit_count?: number
  pending_unit_count?: number
}

export interface CsState {
  ok: boolean
  meetings: CsMeetingBundle[]
  credentials: CsEntity[]
  authorizations: CsEntity[]
  sign_requests: CsEntity[]
  receipts: CsEntity[]
  materials: CsEntity[]
  events: CsEntity[]
}

export interface CsBundle {
  ok: boolean
  reporting_id: number
  reporting: CsEntity | null
  credential: CsEntity | null
  meeting: CsEntity
  units: CsUnitView[]
  credentials: CsEntity[]
  sign_requests: CsEntity[]
  receipts: CsEntity[]
  materials: CsEntity[]
}

export interface CsEnvelope extends CsEntity {
  ok: boolean
  message: string
  code?: string
}

async function postJson<T = CsEnvelope>(path: string, body?: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body ?? {}),
  })
  return (await response.json()) as T
}

export const csApi = {
  state(): Promise<CsState> {
    return fetchJson<CsState>('/api/countersign/state')
  },
  reportingBundle(reportingId: number | string): Promise<CsBundle> {
    return fetchJson<CsBundle>(`/api/data_reporting/${reportingId}/countersign`)
  },
  createMeeting(body: Record<string, unknown>): Promise<CsEnvelope> {
    return postJson('/api/countersign/meetings', body)
  },
  issueCredential(body: Record<string, unknown>): Promise<CsEnvelope> {
    return postJson('/api/countersign/credentials', body)
  },
  registerAuthorization(body: Record<string, unknown>): Promise<CsEnvelope> {
    return postJson('/api/countersign/authorizations', body)
  },
  switchAgent(body: Record<string, unknown>): Promise<CsEnvelope> {
    return postJson('/api/countersign/agent-switch', body)
  },
  sendSignRequest(body: Record<string, unknown>): Promise<CsEnvelope> {
    return postJson('/api/countersign/sign-requests', body)
  },
  callbackByRequestRef(requestRef: string | number, body: Record<string, unknown> = {}): Promise<CsEnvelope> {
    return postJson(`/api/countersign/sign-requests/${encodeURIComponent(String(requestRef))}/callback`, body)
  },
  callbackByBody(body: Record<string, unknown>): Promise<CsEnvelope> {
    return postJson('/api/countersign/sign-requests/callback', body)
  },
  sign(body: Record<string, unknown>): Promise<CsEnvelope> {
    return postJson('/api/countersign/sign', body)
  },
  acceptMaterial(materialId: number | string, body: Record<string, unknown> = {}): Promise<CsEnvelope> {
    return postJson(`/api/countersign/materials/${materialId}/accept`, body)
  },
  receiveReporting(reportingId: number | string, body: Record<string, unknown>): Promise<CsEnvelope> {
    return postJson(`/api/data_reporting/${reportingId}/countersign/receive`, body)
  },
  resetDemo(): Promise<CsEnvelope> {
    return postJson('/api/countersign/reset-demo', {})
  },
}

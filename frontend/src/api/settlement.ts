/** 合約月結 API */
import apiClient from './client'

const BASE = '/contract'

export interface SettlementLineInput {
  item_id: number
  included: boolean
  quantity?: number | null
  amount_tax_excluded?: number | null
}

export interface SettlementShare {
  company_name: string | null
  percent: number
  amount: number
}

export interface SettlementLine extends SettlementLineInput {
  item_name: string
  item_category: string
  is_usage: boolean
  unit?: string | null
  unit_price_tax_excluded?: number | null
  tax_rate: number
  amount_tax_included: number | null
  shares: SettlementShare[]
  problem: string | null
}

export interface SettlementData {
  period: string
  saved: boolean
  locked: boolean
  lines: SettlementLine[]
  summary: { company_name: string | null; payable: number; receivable: number }[]
  claims: { id: number; status: string; amount: number; cost_company: string | null; remarks: string | null }[]
}

const url = (contractId: string, period: string) =>
  `${BASE}/${encodeURIComponent(contractId)}/settlements/${period}`

export const fetchSettlement = async (contractId: string, period: string): Promise<SettlementData> =>
  (await apiClient.get(url(contractId, period))).data

export const previewSettlement = async (contractId: string, period: string, lines: SettlementLineInput[]): Promise<SettlementData> =>
  (await apiClient.post(`${url(contractId, period)}/preview`, { lines })).data

export const saveSettlement = async (contractId: string, period: string, lines: SettlementLineInput[]): Promise<SettlementData> =>
  (await apiClient.put(url(contractId, period), { lines })).data

export const createSettlementClaims = async (
  contractId: string, period: string, lines: SettlementLineInput[], claimDate: string,
): Promise<SettlementData> =>
  (await apiClient.post(`${url(contractId, period)}/claims`, { lines, claim_date: claimDate })).data

export const revokeSettlementClaims = async (contractId: string, period: string): Promise<SettlementData> =>
  (await apiClient.delete(`${url(contractId, period)}/claims`)).data

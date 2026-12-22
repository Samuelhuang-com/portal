/**
 * 權限類 GET 專用：後端忙碌時逾時、斷線或 5xx 會重試，不把「等不到回應」當成「沒有權限」。
 * 後端明確回 4xx（未登入、無權限）則立即拋出，不重試。
 */
import axios, { type AxiosResponse } from 'axios'
import apiClient from './client'

const TRIES = 3
const TIMEOUT_MS = 60_000

export async function getWithRetry<T>(url: string): Promise<AxiosResponse<T>> {
  for (let i = 1; ; i++) {
    try {
      return await apiClient.get<T>(url, { timeout: TIMEOUT_MS })
    } catch (e) {
      const status = axios.isAxiosError(e) ? e.response?.status : undefined
      if (i >= TRIES || (status !== undefined && status < 500)) throw e
      await new Promise((r) => setTimeout(r, 1000 * i))
    }
  }
}

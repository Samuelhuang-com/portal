/**
 * 台電帳單驗算（純函式，不含 React，可單元測試）
 *
 * 規則：各項儲存值已含正負號（扣減、調整為負數），帳單金額 = 各項直接相加。
 * 流動電費 = Σ(各時段度數 × 單價)，即「依金額計算」，不是依度數。
 */

/** 帳單金額與計算值的容許差額（元，四捨五入容差）；差額超過此值才標示 */
export const BILL_AMOUNT_TOLERANCE = 1

export interface PowerBillAmountInput {
  basic_fee?: number | null
  flow_fee?: number | null // 流動電費 = Σ(度數 × 單價)
  pf_adjust?: number | null
  price_adjust?: number | null
  outage_deduct?: number | null
  ebill_deduct?: number | null
  total_amount?: number | null // 人工輸入的帳單金額（可編輯）
}

export interface BillAmountComponent {
  key: string
  label: string
  value: number
}

export interface PowerBillAmountCheck {
  components: BillAmountComponent[]
  computed: number
  entered: number | null
  /** entered − computed；尚未輸入帳單金額時為 null */
  diff: number | null
  mismatch: boolean
}

export interface BilledKwhCheck {
  billed: number
  mof: number
  diff: number
  mismatch: boolean
}

const isNum = (v: unknown): v is number => typeof v === 'number' && !Number.isNaN(v)
const num0 = (v: number | null | undefined) => (isNum(v) ? v : 0)

export function checkPowerBillAmount(i: PowerBillAmountInput): PowerBillAmountCheck {
  const components: BillAmountComponent[] = [
    { key: 'basic_fee', label: '基本電費（含稅）', value: num0(i.basic_fee) },
    { key: 'flow_fee', label: '流動電費', value: num0(i.flow_fee) },
    { key: 'pf_adjust', label: '功率因數調整費', value: num0(i.pf_adjust) },
    { key: 'price_adjust', label: '電價調整金額', value: num0(i.price_adjust) },
    { key: 'outage_deduct', label: '停電扣減', value: num0(i.outage_deduct) },
    { key: 'ebill_deduct', label: '電子帳單扣減', value: num0(i.ebill_deduct) },
  ]
  const computed = components.reduce((acc, c) => acc + c.value, 0)
  const entered = isNum(i.total_amount) ? i.total_amount : null
  const diff = entered === null ? null : entered - computed
  return {
    components,
    computed,
    entered,
    diff,
    mismatch: diff !== null && Math.abs(diff) > BILL_AMOUNT_TOLERANCE,
  }
}

/** 計費度數（時段度數合計）與 MOF 度數（台電）比對；MOF 未填時回傳 null */
export function checkBilledKwh(billed: number, mof: number | null | undefined): BilledKwhCheck | null {
  if (!isNum(mof)) return null
  const diff = billed - mof
  return { billed, mof, diff, mismatch: Math.abs(diff) > 1e-9 }
}

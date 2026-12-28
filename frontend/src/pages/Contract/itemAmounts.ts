/**
 * 合約項目金額自動計算：未稅＝數量 × 單價，含稅＝未稅 ×（1＋稅率）。
 * 只在使用者改到相關欄位時重算，開啟舊資料不會覆蓋手動填過的金額。
 */
interface AmountFields {
  quantity?: number | null
  unit_price_tax_excluded?: number | null
  tax_rate?: number | null
  amount_tax_excluded?: number | null
  amount_tax_included?: number | null
}

/** 四捨五入到小數 2 位，正負數對稱 */
const round2 = (v: number) => (Math.sign(v) * Math.round((Math.abs(v) + Number.EPSILON) * 100)) / 100

const filled = (v: unknown): boolean => v !== undefined && v !== null && v !== ''

export function autoItemAmounts(changed: AmountFields, all: AmountFields): AmountFields {
  const next: AmountFields = {}
  let excluded = all.amount_tax_excluded

  const basisChanged = 'quantity' in changed || 'unit_price_tax_excluded' in changed
  if (basisChanged && filled(all.quantity) && filled(all.unit_price_tax_excluded)) {
    excluded = round2(Number(all.quantity) * Number(all.unit_price_tax_excluded))
    next.amount_tax_excluded = excluded
  }

  const needIncluded =
    'amount_tax_excluded' in next || 'amount_tax_excluded' in changed || 'tax_rate' in changed
  if (needIncluded && filled(excluded)) {
    next.amount_tax_included = round2(Number(excluded) * (1 + Number(all.tax_rate ?? 5) / 100))
  }
  return next
}

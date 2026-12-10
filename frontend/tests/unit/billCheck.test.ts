// 執行：node --test tests/unit/billCheck.test.ts（於 frontend 目錄）
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { checkBilledKwh, checkPowerBillAmount } from '../../src/pages/Utility/Bills/billCheck.ts'

// 2026-10 截圖：基本 341687.5、流動 3195734、功率因數 −44175.3、電價調整 −382041.5、停電 0、電子帳單 −10；帳單金額 3111195
const oct = {
  basic_fee: 341687.5,
  flow_fee: 3195734,
  pf_adjust: -44175.3,
  price_adjust: -382041.5,
  outage_deduct: 0,
  ebill_deduct: -10,
}

// 2026-11 截圖：基本 292075、流動 2330724、功率因數 −35093、電價調整 −283262.2、停電 0、電子帳單 −10；帳單金額 2304434
const nov = {
  basic_fee: 292075,
  flow_fee: 2330724,
  pf_adjust: -35093,
  price_adjust: -283262.2,
  outage_deduct: 0,
  ebill_deduct: -10,
}

test('2026-10 截圖：計算值與帳單金額相符，不標示', () => {
  const r = checkPowerBillAmount({ ...oct, total_amount: 3111195 })
  assert.ok(Math.abs(r.computed - 3111194.7) < 1e-6)
  assert.ok(Math.abs((r.diff ?? 99) - 0.3) < 1e-6)
  assert.equal(r.mismatch, false)
  assert.equal(r.components.length, 6)
})

test('2026-11 截圖：計算值與帳單金額相符，不標示', () => {
  const r = checkPowerBillAmount({ ...nov, total_amount: 2304434 })
  assert.ok(Math.abs(r.computed - 2304433.8) < 1e-6)
  assert.equal(r.mismatch, false)
})

test('刻意填錯的帳單金額會被標示', () => {
  const r = checkPowerBillAmount({ ...oct, total_amount: 3111000 })
  assert.equal(r.mismatch, true)
  assert.ok(Math.abs((r.diff ?? 0) - -194.7) < 1e-6)
})

test('差額超過 1 元即標示，1 元以內不標示', () => {
  assert.equal(checkPowerBillAmount({ ...oct, total_amount: 3111196 }).mismatch, true) // 差 1.3
  assert.equal(checkPowerBillAmount({ ...oct, total_amount: 3111195.6 }).mismatch, false) // 差 0.9
})

test('符號依儲存值：調整費若誤填成正數，會被標示', () => {
  const r = checkPowerBillAmount({ ...oct, pf_adjust: 44175.3, total_amount: 3111195 })
  assert.equal(r.mismatch, true)
})

test('帳單金額未輸入時不比對、不標示', () => {
  const r = checkPowerBillAmount({ ...oct, total_amount: null })
  assert.equal(r.entered, null)
  assert.equal(r.diff, null)
  assert.equal(r.mismatch, false)
})

test('空欄位視為 0', () => {
  const r = checkPowerBillAmount({ flow_fee: 1000, total_amount: 1000 })
  assert.equal(r.computed, 1000)
  assert.equal(r.mismatch, false)
})

test('計費度數與 MOF 度數：2026-10 差 8600 需標示', () => {
  const r = checkBilledKwh(705400, 696800)
  assert.equal(r?.diff, 8600)
  assert.equal(r?.mismatch, true)
})

test('計費度數與 MOF 度數相等不標示；MOF 未填回傳 null', () => {
  assert.equal(checkBilledKwh(1000, 1000)?.mismatch, false)
  assert.equal(checkBilledKwh(1000, null), null)
})

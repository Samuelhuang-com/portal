/**
 * 電錶記錄及費用計算：依現行 Excel 的儲存格位置排版兩張工作表
 * （202610抄錶ACB123、202610分攤計價表）。數值與公式由後端 /utility/meter-sheet 提供；
 * 無法對應到 Portal 資料的格顯示「未對應」。
 */
import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Space, Spin, Tooltip, Typography, message } from 'antd'
import { DownloadOutlined } from '@ant-design/icons'
import { errMsg, fetchMeterSheet, fetchMeterSheetExport, type MeterSheetCell, type MeterSheetResp } from '@/api/utility'
import { BRAND, fmtAuto } from '../common'

const { Text } = Typography

const SHEET_A = '202610抄錶ACB123'
const SHEET_B = '202610分攤計價表'
const colName = (n: number) => { let s = ''; while (n > 0) { const m = (n - 1) % 26; s = String.fromCharCode(65 + m) + s; n = Math.floor((n - 1) / 26) } return s }
const colNum = (col: string) => [...col].reduce((n, ch) => n * 26 + (ch.charCodeAt(0) - 64), 0)

const cellBase = { border: '1px solid #e5e7eb', padding: '2px 6px', whiteSpace: 'nowrap' as const, fontSize: 12, verticalAlign: 'top' as const, minWidth: 40 }
const headBase = { ...cellBase, background: '#f5f7fa', fontWeight: 600 }

function CellView({ c }: { c: MeterSheetCell | undefined }) {
  if (!c) return null
  if (c.err) {
    // 依賴缺讀值（或其他無法計算）的公式：留空並標示原因，不顯示 #VALUE!
    return <Tooltip title={c.err === '缺讀值' ? '這一格依賴的抄表值缺少，請補上該抄表日的讀值' : c.err}><Text type="warning" style={{ fontSize: 12 }}>{c.err === '缺讀值' ? '缺讀值' : '計算錯誤'}</Text></Tooltip>
  }
  if (c.missing) {
    return <Tooltip title="Portal 尚無對應資料，需補上"><Text type="secondary" style={{ fontSize: 12 }}>未對應</Text></Tooltip>
  }
  if (c.f) {
    const text = typeof c.v === 'number' ? fmtAuto(c.v) : (c.v ?? '')
    return <Tooltip title={<div><div>Excel 公式：{c.f}</div></div>}><span style={{ fontWeight: 600, color: BRAND }}>{text}</span></Tooltip>
  }
  if (c.v !== null && c.v !== undefined) {
    return <span>{typeof c.v === 'number' ? fmtAuto(c.v) : c.v}</span>
  }
  return c.t ? <span>{c.t}</span> : null
}

function SheetGrid({ cells, firstCol, lastCol, lastRow, hiddenRows = [] }: { cells: Record<string, MeterSheetCell>; firstCol: number; lastCol: number; lastRow: number; hiddenRows?: number[] }) {
  const cols = Array.from({ length: lastCol - firstCol + 1 }, (_, i) => firstCol + i)
  const rows: JSX.Element[] = []
  for (let r = 1; r <= lastRow; r++) {
    if (hiddenRows.includes(r)) continue  // 不呈現的列（與匯出檔一致，隱藏而非刪除）
    const has = cols.some(c => cells[`${colName(c)}${r}`] !== undefined)
    if (!has) continue
    rows.push(
      <tr key={r}>
        <td style={{ ...headBase, textAlign: 'right' }}>{r}</td>
        {cols.map(c => <td key={c} style={cellBase}><CellView c={cells[`${colName(c)}${r}`]} /></td>)}
      </tr>,
    )
  }
  return (
    <div style={{ overflowX: 'auto', marginBottom: 16 }}>
      <table style={{ borderCollapse: 'collapse' }}>
        <thead><tr><th style={headBase} />{cols.map(c => <th key={c} style={headBase}>{colName(c)}</th>)}</tr></thead>
        <tbody>{rows}</tbody>
      </table>
    </div>
  )
}

export default function MeterFeeSheet({ period }: { period: string }) {
  const [data, setData] = useState<MeterSheetResp | null>(null)
  const [loading, setLoading] = useState(false)
  const [exporting, setExporting] = useState(false)
  useEffect(() => {
    if (!period) return
    setLoading(true)
    fetchMeterSheet(period)
      .then(setData)
      .catch(e => message.error(errMsg(e, '讀取電錶資料失敗')))
      .finally(() => setLoading(false))
  }, [period])

  const missingCount = useMemo(() => data ? Object.values(data.missing).reduce((s, a) => s + a.length, 0) : 0, [data])

  const doExport = async () => {
    setExporting(true)
    try {
      const blob = await fetchMeterSheetExport(period)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `utility_meter_fee_${period}.xlsx`
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      message.error(errMsg(e, '匯出失敗'))
    } finally {
      setExporting(false)
    }
  }

  if (loading && !data) return <Spin />
  if (!data) return <Alert type="info" showIcon message="尚無資料" />
  return (
    <div>
      <Space style={{ marginBottom: 12 }} wrap>
        <Button icon={<DownloadOutlined />} loading={exporting} onClick={doExport}>匯出 .xlsx（抄錶 ACB123＋分攤計價表）</Button>
        {missingCount > 0 && <Text type="secondary" style={{ fontSize: 12 }}>尚有 {missingCount} 格未對應，請補 Portal 資料</Text>}
      </Space>
      <Text strong style={{ color: BRAND }}>一、抄錶 ACB123（Sheet：{period.replace('-', '')}抄錶ACB123）</Text>
      <div style={{ marginTop: 8 }}>
        <SheetGrid cells={data.sheets[SHEET_A] ?? {}} firstCol={1} lastCol={60} lastRow={49} hiddenRows={[17, 18, 19, 20, 21, 22]} />
      </div>
      <Text type="secondary" style={{ fontSize: 12 }}>
        抄表數值來自 Portal 抄表工作台（全棟）。Excel 的 #REF! 已改為正確參照；水錶欄（BA～BH）已接入 Portal 水錶抄表。
      </Text>
      <Text strong style={{ color: BRAND, display: 'block', marginTop: 24 }}>二、分攤計價表（Sheet：{period.replace('-', '')}分攤計價表）</Text>
      <div style={{ marginTop: 8 }}>
        <SheetGrid cells={data.sheets[SHEET_B] ?? {}} firstCol={2} lastCol={25} lastRow={57} />
      </div>
    </div>
  )
}

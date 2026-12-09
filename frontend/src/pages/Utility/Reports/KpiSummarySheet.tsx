/**
 * 飯店商場電費指標總表：版型、儲存格顏色與框線與 Excel 原檔「飯店商場電費指標總表-Fion更新」相同。
 * 2019–2025 為 Excel 匯入值；2026 由計算引擎（月結者為快照）即時算出。下方為年度合計。
 */
import { useEffect, useMemo, useState } from 'react'
import type { CSSProperties } from 'react'
import { Alert, Button, Space, Spin, Table, Tooltip, Typography, message } from 'antd'
import { DownloadOutlined } from '@ant-design/icons'
import { errMsg, fetchKpi, fetchKpiExport, type KpiResp, type KpiStyleSpec } from '@/api/utility'
import { BRAND, fmtAuto } from '../common'

const { Text } = Typography

const colName = (n: number) => { let s = ''; while (n > 0) { const m = (n - 1) % 26; s = String.fromCharCode(65 + m) + s; n = Math.floor((n - 1) / 26) } return s }
const COLS = Array.from({ length: 29 }, (_, i) => colName(i + 2)) // B..AD
const DATA_ROWS = [1, 2, 3, 4, 5]

function fmtValue(v: unknown, nf?: string): string {
  if (v === null || v === undefined || v === '') return ''
  if (typeof v !== 'number') return String(v)
  if (nf && nf.includes('%')) return (v * 100).toFixed(1) + '%'
  const dec = nf?.match(/0\.(0+)/)?.[1]?.length
  if (dec !== undefined) return v.toLocaleString('en-US', { minimumFractionDigits: dec, maximumFractionDigits: dec })
  if (nf?.includes('#,##0')) return Math.round(v).toLocaleString('en-US')
  return fmtAuto(v)
}

function cellStyle(spec: KpiStyleSpec, coord: string): CSSProperties {
  const idx = spec.cells[coord]
  const st = idx === undefined ? undefined : spec.styles[idx]
  if (!st) return {}
  const css: CSSProperties = {}
  if (st.fill?.fg?.rgb) css.background = '#' + st.fill.fg.rgb
  if (st.font?.color?.rgb) css.color = '#' + st.font.color.rgb
  if (st.font?.b) css.fontWeight = 700
  if (st.font?.i) css.fontStyle = 'italic'
  if (st.font?.sz) css.fontSize = Math.max(10, Math.round(st.font.sz * 1.1))
  if (st.align?.h) css.textAlign = st.align.h as CSSProperties['textAlign']
  if (st.align?.wrap) css.whiteSpace = 'pre-wrap'
  return css
}

export default function KpiSummarySheet() {
  const [data, setData] = useState<KpiResp | null>(null)
  const [exporting, setExporting] = useState(false)
  useEffect(() => {
    fetchKpi().then(setData).catch(e => message.error(errMsg(e, '讀取指標總表失敗')))
  }, [])

  const byRow = useMemo(() => {
    const m = new Map<number, KpiResp['rows'][number]>()
    data?.rows.forEach(r => m.set(r.row, r))
    return m
  }, [data])
  const flagMap = useMemo(() => {
    const m = new Map<string, string>()
    data?.flags.forEach(f => {
      const row = (f.year * 12 + f.month - 1) - (2019 * 12 + 8) + 6
      m.set(`${f.col}${row}`, f.reason)
    })
    return m
  }, [data])

  const doExport = async () => {
    setExporting(true)
    try {
      const blob = await fetchKpiExport()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = '飯店商場電費指標總表.xlsx'
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      message.error(errMsg(e, '匯出失敗'))
    } finally {
      setExporting(false)
    }
  }

  if (!data) return <Spin />
  const spec = data.style
  const rowsToRender = Array.from({ length: 91 }, (_, i) => i + 1)

  const cellNode = (coord: string, col: string, row: number) => {
    const d = byRow.get(row)
    const raw = DATA_ROWS.includes(row) ? data.header[coord] : d?.values[col]
    const nf = spec.styles[spec.cells[coord]]?.nf
    const text = (col === 'B' || col === 'C') && typeof raw === 'number' ? String(raw) : fmtValue(raw, nf)
    const flag = flagMap.get(coord)
    const node = <span>{text}</span>
    const css = cellStyle(spec, coord)
    const isMissing = d && col === 'J' && (raw === null || raw === undefined)
    return (
      <td key={coord} style={{ ...css, border: '1px solid #d9d9d9', padding: '2px 4px', whiteSpace: css.whiteSpace ?? 'nowrap', fontSize: 12, minWidth: 40, outline: flag ? '2px solid #fa8c16' : undefined }}>
        {flag ? <Tooltip title={flag}>{node}</Tooltip> : isMissing ? <Tooltip title="Portal 尚無來源，待確認"><Text type="secondary" style={{ fontSize: 12 }}>未對應</Text></Tooltip> : node}
      </td>
    )
  }

  const annualCols: { key: string; title: string; fmt: (v: unknown) => string }[] = [
    { key: 'year', title: '年', fmt: v => String(v) },
    { key: 'months', title: '月數', fmt: v => String(v) },
    { key: 'R', title: '年總電費(R)', fmt: v => fmtValue(v) },
    { key: 'M', title: '年總度數(M)', fmt: v => fmtValue(v) },
    { key: 'S', title: '每單位度數電費(R÷M)', fmt: v => fmtValue(v, '0.00') },
    { key: 'N', title: '飯店度數(N)', fmt: v => fmtValue(v) },
    { key: 'O', title: '商場度數(O)', fmt: v => fmtValue(v) },
    { key: 'W', title: '飯店電費(U＋V)', fmt: v => fmtValue(v) },
    { key: 'AA', title: '商場電費(Y＋Z)', fmt: v => fmtValue(v) },
    { key: 'T', title: '全棟DUI(W/m²)', fmt: v => fmtValue(v, '0.0') },
    { key: 'X', title: '飯店EUI', fmt: v => fmtValue(v, '0.0') },
    { key: 'AB', title: '商場EUI', fmt: v => fmtValue(v, '0.0') },
  ]

  return (
    <div>
      <Space style={{ marginBottom: 8 }} wrap>
        <Button icon={<DownloadOutlined />} loading={exporting} onClick={doExport}>匯出 .xlsx（版型同原檔＋年度合計）</Button>
        <Text type="secondary" style={{ fontSize: 12 }}>2019–2025 為 Excel 匯入值；2026 由計算引擎即時算出（已月結者用月結快照）</Text>
      </Space>
      {data.flags.length > 0 && (
        <Alert type="warning" showIcon style={{ marginBottom: 8 }}
          message={`Excel 原檔有 ${data.flags.length} 處待確認（橘框）：照原樣顯示，滑鼠移上去可看原因`} />
      )}
      <div style={{ overflow: 'auto', maxHeight: '70vh', border: '1px solid #d9d9d9' }}>
        <table style={{ borderCollapse: 'collapse', fontFamily: 'inherit' }}>
          <tbody>
            {rowsToRender.map(r => (
              <tr key={r} style={{ height: spec.row_heights[String(r)] ?? undefined }}>
                {COLS.map(col => {
                  const coord = `${col}${r}`
                  if (!spec.cells[coord] && !data.header[coord] && !(byRow.get(r) && byRow.get(r)!.values[col] !== undefined)) {
                    return <td key={coord} style={{ border: '1px solid #f0f0f0', minWidth: 40 }} />
                  }
                  return cellNode(coord, col, r)
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div style={{ marginTop: 16 }}>
        <Text strong style={{ color: BRAND }}>年度合計（不改動 Excel 版型，供年度加總參考）</Text>
        <Table
          size="small" pagination={false} rowKey="year" style={{ marginTop: 8 }}
          dataSource={data.annual}
          columns={annualCols.map(c => ({
            title: c.title, dataIndex: c.key, key: c.key,
            render: (v: unknown, rec: KpiResp['annual'][number]) => c.key === 'year' ? (rec.last_month < 12 ? `${v}（至 ${rec.last_month} 月）` : String(v)) : c.fmt(v),
          }))}
        />
        <Text type="secondary" style={{ fontSize: 12 }}>
          年度每單位電費＝年總電費÷年總度數；全棟 DUI＝年內最大需量÷總面積×1000；EUI＝年度度數÷面積。
        </Text>
      </div>
    </div>
  )
}

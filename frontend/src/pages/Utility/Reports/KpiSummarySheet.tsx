/**
 * 飯店商場電費指標總表：版型、儲存格顏色與框線與 Excel 原檔「飯店商場電費指標總表-Fion更新」相同。
 * 2019–2025 為匯入值；2026 為計算值，編輯後寫入資料庫（之後以資料庫為準）。匯出一律依資料庫。
 */
import { useEffect, useMemo, useState } from 'react'
import type { CSSProperties } from 'react'
import { Alert, Button, Space, Spin, Table, Tooltip, Typography, message } from 'antd'
import { DownloadOutlined } from '@ant-design/icons'
import { errMsg, fetchKpi, fetchKpiExport, saveKpiRow, type KpiResp, type KpiStyleSpec } from '@/api/utility'
import { BRAND, fmtAuto } from '../common'

const { Text } = Typography

const colName = (n: number) => { let s = ''; while (n > 0) { const m = (n - 1) % 26; s = String.fromCharCode(65 + m) + s; n = Math.floor((n - 1) / 26) } return s }
const COLS = Array.from({ length: 29 }, (_, i) => colName(i + 2)) // B..AD
const HEADER_ROWS = [1, 2, 3, 4, 5]
const EDITABLE = new Set(['D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P', 'Q', 'R', 'S', 'U', 'V', 'Y', 'Z', 'AC', 'AD'])
const TEXT_COLS = new Set(['L', 'AC', 'AD'])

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
  if (st.align?.h) css.textAlign = st.align.h as CSSProperties['textAlign']
  if (st.align?.wrap) css.whiteSpace = 'pre-wrap'
  return css
}

export default function KpiSummarySheet() {
  const [data, setData] = useState<KpiResp | null>(null)
  const [exporting, setExporting] = useState(false)

  const load = () => fetchKpi().then(setData).catch(e => message.error(errMsg(e, '讀取指標總表失敗')))
  useEffect(() => { load() }, [])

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

  const saveCell = async (year: number, month: number, col: string, raw: string) => {
    let value: unknown = raw.trim() === '' ? null : raw.trim()
    if (!TEXT_COLS.has(col) && value !== null) {
      const n = Number(value)
      if (Number.isNaN(n)) { message.error('請輸入數字'); await load(); return }
      value = n
    }
    try {
      await saveKpiRow(year, month, { [col]: value })
      message.success(`已儲存 ${year}/${String(month).padStart(2, '0')} ${col}`)
      await load()
    } catch (e) {
      message.error(errMsg(e, '儲存失敗'))
      await load()
    }
  }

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
    const raw = HEADER_ROWS.includes(row) ? data.header[coord] : d?.values[col]
    const nf = spec.styles[spec.cells[coord]]?.nf
    const css = cellStyle(spec, coord)
    const flag = flagMap.get(coord)
    const base: CSSProperties = {
      ...css, border: '1px solid #d9d9d9', padding: '2px 4px', whiteSpace: css.whiteSpace ?? 'nowrap',
      fontSize: 12, minWidth: 40, outline: flag ? '2px solid #fa8c16' : undefined,
    }

    if (d && EDITABLE.has(col)) {
      const shown = raw === null || raw === undefined ? '' : String(raw)
      return (
        <td key={coord} style={base}>
          <Tooltip title={flag ?? (raw === null || raw === undefined ? '未對應：可直接輸入' : '點擊編輯，離開格子即儲存')}>
            <input
              key={`${coord}-${shown}`}
              defaultValue={shown}
              onBlur={e => { if (e.target.value !== shown) saveCell(d.year, d.month, col, e.target.value) }}
              onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }}
              style={{ width: '100%', minWidth: 48, border: 'none', background: 'transparent', font: 'inherit',
                color: 'inherit', textAlign: (css.textAlign as CSSProperties['textAlign']) ?? (TEXT_COLS.has(col) ? 'left' : 'right'),
                fontWeight: css.fontWeight, outline: 'none' }}
            />
          </Tooltip>
        </td>
      )
    }

    const text = fmtValue(raw, nf)
    const node = <span>{d && (col === 'B' || col === 'C') && typeof raw === 'number' ? String(raw) : text}</span>
    return (
      <td key={coord} style={base}>
        {flag ? <Tooltip title={flag}>{node}</Tooltip> : node}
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
        <Button icon={<DownloadOutlined />} loading={exporting} onClick={doExport}>匯出 .xlsx（依資料庫，版型同原檔＋年度合計）</Button>
        <Text type="secondary" style={{ fontSize: 12 }}>
          可直接點格子編輯數字與備註欄，離開格子即寫入資料庫；年、月與公式算出的欄位不可編輯。
        </Text>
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
                  const hasData = byRow.get(r)?.values[col] !== undefined
                  if (!spec.cells[coord] && !data.header[coord] && !hasData) {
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
        <Text strong style={{ color: BRAND }}>年度合計（依資料庫即時加總）</Text>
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

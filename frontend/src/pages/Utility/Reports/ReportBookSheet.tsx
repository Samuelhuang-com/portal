/**
 * 水電統計及請款附件：依附件版型（欄寬、合併、顏色、格式）逐格顯示，資料來自資料庫 utility_report_cells。
 * 2026 年起的值由後端在抄表、帳單等存檔後寫入；沒有 Portal 來源的格（計費期間、備註等）可點選輸入。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { Alert, Button, Collapse, Input, Modal, Segmented, Space, Spin, Switch, Tooltip, Typography, message } from 'antd'
import { DownloadOutlined, ReloadOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import {
  errMsg, fetchReportBook, fetchReportBookExport, saveReportCell,
  type ReportBookResp, type ReportCell, type ReportCellStyle, type ReportSheetId,
} from '@/api/utility'

const { Text } = Typography

const colName = (n: number) => { let s = ''; while (n > 0) { const m = (n - 1) % 26; s = String.fromCharCode(65 + m) + s; n = Math.floor((n - 1) / 26) } return s }

/** 常用的 Excel 數字格式：百分比、千分位、小數位、負數括號、前後綴文字。 */
function fmtCell(v: number | string | null, nf?: string): string {
  if (v === null) return ''
  if (typeof v === 'string') return v
  const parts = (nf ?? '').split(';')
  const f = (v < 0 && parts[1] ? parts[1] : parts[0]).replace(/\[[^\]]*\]/g, '').replace(/_./g, '').replace(/\*./g, '')
  if (!nf || !/[0#]/.test(f)) return v.toLocaleString('en-US', { maximumFractionDigits: 6, useGrouping: false })
  const pct = f.includes('%')
  const dec = f.match(/\.([0#]+)/)?.[1] ?? ''
  const x = (v < 0 && parts[1] ? Math.abs(v) : v) * (pct ? 100 : 1)
  const num = x.toLocaleString('en-US', {
    minimumFractionDigits: (dec.match(/0/g) ?? []).length, maximumFractionDigits: dec.length, useGrouping: f.includes(','),
  })
  const [pre, post] = f.split(/[#0][#0,.]*/, 2)
  const clean = (s = '') => s.replace(/["\\]/g, '')
  return clean(pre) + num + clean(post)
}

function toCss(st: ReportCellStyle | undefined, numeric: boolean): CSSProperties {
  const line = (w?: number) => (w ? `${w}px solid #595959` : '1px solid #f0f0f0')
  const h = st?.h === 'centerContinuous' ? 'center' : st?.h
  return {
    background: st?.bg ?? '#fff', color: st?.color ?? '#000', fontWeight: st?.b ? 700 : 400, fontSize: Math.min(st?.sz ?? 12, 16),
    textAlign: (h && h !== 'general' ? h : numeric ? 'right' : 'left') as CSSProperties['textAlign'],
    verticalAlign: st?.va === 'top' ? 'top' : st?.va === 'center' ? 'middle' : 'bottom',
    whiteSpace: st?.wrap ? 'pre-wrap' : 'nowrap', overflow: numeric ? 'hidden' : undefined, padding: '1px 4px',
    borderTop: line(st?.t), borderRight: line(st?.r), borderBottom: line(st?.bb), borderLeft: line(st?.l),
  }
}

function tip(coord: string, c: ReportCell | undefined, editable: boolean) {
  const lines = [
    c?.s === 'portal' ? 'Portal 寫入' : c?.s === 'manual' ? '手動輸入' : null,
    c?.f ? `公式：${c.f}` : null, c?.n ?? null, editable ? '點選可輸入' : null,
  ].filter(Boolean)
  return lines.length ? <div><div>{coord}</div>{lines.map(l => <div key={l}>{l}</div>)}</div> : null
}

interface Props {
  sheet: ReportSheetId
  year: number                          // 開啟時捲到這一年的區段
  years?: number[]                      // 每年一張的報表才傳：可切換的年度
  onYear?: (year: number) => void
}

export default function ReportBookSheet({ sheet, year, years, onYear }: Props) {
  const [data, setData] = useState<ReportBookResp | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [showHidden, setShowHidden] = useState(false)
  const [edit, setEdit] = useState<{ cell: string; value: string } | null>(null)
  const [saving, setSaving] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const jumped = useRef(false)

  const load = useCallback(() => {
    setLoading(true)
    fetchReportBook(sheet).then(d => { setData(d); setError('') })
      .catch(e => setError(errMsg(e, '讀取報表失敗')))
      .finally(() => setLoading(false))
  }, [sheet])
  useEffect(() => { load() }, [load])

  const jump = (row: number) => {
    const el = box.current?.querySelector<HTMLElement>(`tr[data-row="${row}"]`)
    if (el && box.current) box.current.scrollTop = el.offsetTop
  }
  useEffect(() => {   // 第一次載入捲到目前年度的區段
    if (!data || jumped.current) return
    jumped.current = true
    const s = data.sections.find(x => x.label.startsWith(String(year)))
    if (s) jump(s.row)
  }, [data, year])

  const grid = useMemo(() => {
    if (!data) return null
    const { layout: L, cells } = data
    const hideR = new Set(showHidden ? [] : L.hidden_rows)
    const hideC = new Set(showHidden ? [] : L.hidden_cols)
    const cols = Array.from({ length: L.max_col }, (_, i) => i + 1).filter(c => !hideC.has(c))
    const rows = Array.from({ length: L.max_row }, (_, i) => i + 1).filter(r => !hideR.has(r))
    const editable = new Set(data.editable)
    const span = new Map<string, { rs: number; cs: number; src: string }>()
    const covered = new Set<string>()
    for (const [r1, c1, r2, c2] of L.merges) {
      const rr = rows.filter(r => r >= r1 && r <= r2)
      const cc = cols.filter(c => c >= c1 && c <= c2)
      if (!rr.length || !cc.length) continue
      rr.forEach(r => cc.forEach(c => covered.add(`${colName(c)}${r}`)))
      const head = `${colName(cc[0])}${rr[0]}`
      covered.delete(head)
      span.set(head, { rs: rr.length, cs: cc.length, src: `${colName(c1)}${r1}` })
    }
    return (
      <table style={{ borderCollapse: 'collapse', tableLayout: 'fixed', width: cols.reduce((s, c) => s + L.widths[c - 1], 0) }}>
        <colgroup>{cols.map(c => <col key={c} style={{ width: L.widths[c - 1] }} />)}</colgroup>
        <tbody>
          {rows.map(r => (
            <tr key={r} data-row={r} style={{ height: L.heights[r] ?? 20 }}>
              {cols.map(col => {
                const at = `${colName(col)}${r}`
                if (covered.has(at)) return null
                const sp = span.get(at)
                const coord = sp?.src ?? at
                const c = cells[coord]
                const st = L.styles[L.cells[coord]]
                const numeric = typeof c?.v === 'number'
                const bad = typeof c?.v === 'string' && c.v.startsWith('#') && !!c.f
                const canEdit = editable.has(coord)
                const css = toCss(st, numeric)
                if (canEdit) css.cursor = 'pointer'
                const text = bad ? '—' : fmtCell(c?.v ?? null, st?.nf)
                const t = tip(coord, c, canEdit)
                return (
                  <td key={col} rowSpan={sp?.rs} colSpan={sp?.cs} style={css}
                    onClick={canEdit ? () => setEdit({ cell: coord, value: c?.v === null || c?.v === undefined ? '' : String(c.v) }) : undefined}>
                    {t ? <Tooltip title={t} mouseEnterDelay={0.4}><span style={{ display: 'block', minHeight: 14 }}>{text}</span></Tooltip> : text}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    )
  }, [data, showHidden])

  const doExport = async () => {
    setExporting(true)
    try {
      const url = URL.createObjectURL(await fetchReportBookExport(sheet))
      const a = document.createElement('a')
      a.href = url
      a.download = `${data?.title ?? sheet}.xlsx`
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      message.error(errMsg(e, '匯出失敗'))
    } finally {
      setExporting(false)
    }
  }

  const save = async () => {
    if (!edit || saving) return
    setSaving(true)
    try {
      setData(await saveReportCell(sheet, edit.cell, edit.value.trim() || null))
      setEdit(null)
      message.success('已儲存')
    } catch (e) {
      message.error(errMsg(e, '儲存失敗'))
    } finally {
      setSaving(false)
    }
  }

  if (error) return <Alert type="error" showIcon message={error} action={<Button size="small" onClick={load}>重試</Button>} />
  if (!data) return <Spin />
  const kept = Object.entries(data.cells).filter(([, c]) => c.n && !c.f && (!c.s || c.n.startsWith('Portal 專櫃讀數異常')))
  return (
    <div>
      <Space wrap style={{ marginBottom: 8 }}>
        {years && years.length > 1 && <Segmented value={year} options={years} onChange={v => onYear?.(Number(v))} />}
        <Button icon={<DownloadOutlined />} loading={exporting} onClick={doExport}>匯出 Excel</Button>
        <Button icon={<ReloadOutlined />} loading={loading} onClick={load}>重新讀取</Button>
        {data.sections.filter(s => showHidden || !data.layout.hidden_rows.includes(s.row)).map(s => (
          <Button key={s.row} size="small" type="link" onClick={() => jump(s.row)}>{s.label}</Button>
        ))}
        {(data.layout.hidden_rows.length > 0 || data.layout.hidden_cols.length > 0) && (
          <Space size={4}><Switch size="small" checked={showHidden} onChange={setShowHidden} /><Text style={{ fontSize: 12 }}>顯示附件中隱藏的列與欄</Text></Space>
        )}
        {data.updated_at && <Text type="secondary" style={{ fontSize: 12 }}>Portal 資料最後寫入：{dayjs(data.updated_at).format('YYYY-MM-DD HH:mm')}</Text>}
      </Space>
      {(kept.length > 0 || data.fixes.length > 0) && (
        <Collapse size="small" style={{ marginBottom: 8 }} items={[
          ...(kept.length ? [{
            key: 'kept', label: `仍用附件值或待確認的格（${kept.length}）`,
            children: kept.map(([a, c]) => <div key={a} style={{ fontSize: 12 }}>{a}：{c.n}</div>),
          }] : []),
          ...(data.fixes.length ? [{
            key: 'fixes', label: `已修正的附件公式（${data.fixes.length}）`,
            children: data.fixes.map(f => <div key={f.cell} style={{ fontSize: 12 }}>{f.cell}：{f.formula}（{f.why}）</div>),
          }] : []),
        ]} />
      )}
      <div ref={box} style={{ position: 'relative', overflow: 'auto', maxHeight: '70vh', border: '1px solid #d9d9d9' }}>{grid}</div>
      <Modal title={`輸入 ${edit?.cell ?? ''}`} open={!!edit} onOk={save} confirmLoading={saving} onCancel={() => setEdit(null)} okText="儲存" cancelText="取消" destroyOnHidden>
        <Input autoFocus maxLength={200} value={edit?.value} onChange={e => setEdit(p => p && { ...p, value: e.target.value })} onPressEnter={save} />
      </Modal>
    </div>
  )
}

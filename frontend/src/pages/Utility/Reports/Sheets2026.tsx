/**
 * 2026 水電分析（utility/reports，2026-12-09 改版：一表一 TAB）：依「2026水電費用統計及請款單.xlsx」2026 工作表建立。
 * 格子標示：資料庫值為一般字；手動輸入為品牌色斜體；資料庫與手動皆無值顯示「未在資料庫、以手動欄位輸入」並可直接填入；
 * 計算欄（比率、差額）為粗體，缺依賴值時顯示 —。月結月份唯讀。
 */
import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Input, InputNumber, Space, Spin, Table, Tag, Typography, message } from 'antd'
import { DownloadOutlined, SaveOutlined } from '@ant-design/icons'
import { errMsg, fetchS2026, fetchS2026Export, saveS2026, type S26Cell, type S26Col, type S26Resp, type S26Item } from '@/api/utility'
import { BRAND, thousandsProps } from '../common'

const { Text } = Typography

interface Edit { period: string; k: string; isText: boolean; value: number | string | null }

function fmtVal(v: number | string | null | undefined, fmt: S26Col['fmt']): string {
  if (v === null || v === undefined || v === '') return ''
  if (typeof v !== 'number') return String(v)
  if (fmt === 'pct') return (v * 100).toFixed(1) + '%'
  if (fmt === 'pct3') return (v * 100).toFixed(3) + '%'
  if (fmt === 'dec2') return v.toFixed(2)
  return Math.round(v).toLocaleString('en-US')
}

export default function Sheets2026({ tab, year = 2026 }: { tab: string; year?: number }) {
  const [data, setData] = useState<S26Resp | null>(null)
  const [loading, setLoading] = useState(false)
  const [edits, setEdits] = useState<Record<string, Edit>>({})
  const [saving, setSaving] = useState(false)
  const [exporting, setExporting] = useState(false)
  const dirty = Object.keys(edits).length > 0

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    fetchS2026(tab, year)
      .then(r => { if (!cancelled) setData(r) })
      .catch(e => { if (!cancelled) message.error(errMsg(e, '讀取 2026 水電分析失敗')) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [tab, year])

  const setEdit = (period: string, col: S26Col, value: number | string | null) => {
    const key = `${period}|${col.k}`
    setEdits(prev => ({ ...prev, [key]: { period, k: col.k, isText: col.text, value } }))
  }

  const doSave = async () => {
    const items: S26Item[] = Object.values(edits).map(e =>
      e.isText ? { period: e.period, k: e.k, text: (e.value as string) ?? null }
               : { period: e.period, k: e.k, value: (e.value as number | null) ?? null })
    setSaving(true)
    try {
      const r = await saveS2026(tab, items, year)
      setData(r)
      setEdits({})
      message.success(`已儲存 ${items.length} 格手動欄位`)
    } catch (e) {
      message.error(errMsg(e, '儲存失敗'))
    } finally {
      setSaving(false)
    }
  }

  const doExport = async () => {
    setExporting(true)
    try {
      const blob = await fetchS2026Export(tab, year)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `utility_${year}_${tab}.xlsx`
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      message.error(errMsg(e, '匯出失敗'))
    } finally {
      setExporting(false)
    }
  }

  const missingCount = useMemo(() => {
    if (!data) return 0
    return data.rows.reduce((n, r) => n + Object.values(r.cells).filter(c => c.s === 'missing').length, 0)
  }, [data])

  const renderCell = (row: S26Resp['rows'][number], col: S26Col, cell: S26Cell | undefined, missingText: string) => {
    if (!cell) return null
    const edit = edits[`${row.period}|${col.k}`]
    const editable = col.manual && !row.closed && (cell.s === 'manual' || cell.s === 'missing')
    if (editable) {
      if (col.text) {
        const cur = edit ? ((edit.value as string) ?? '') : ((cell.v as string | null) ?? '')
        return <Input size="small" value={cur} placeholder={cell.s === 'missing' ? missingText : undefined}
          onChange={e => setEdit(row.period, col, e.target.value)} style={{ minWidth: 140 }} />
      }
      const cur = edit ? (edit.value as number | null) : (typeof cell.v === 'number' ? cell.v : null)
      return <InputNumber {...thousandsProps} size="small" value={cur} controls={false} style={{ width: 160 }}
        placeholder={cell.s === 'missing' ? missingText : undefined}
        onChange={v => setEdit(row.period, col, v === undefined ? null : v)} />
    }
    if (cell.s === 'missing') return <Text type="secondary" style={{ fontSize: 12 }}>{missingText}</Text>
    if (cell.s === 'calc') {
      return cell.v === null || cell.v === undefined
        ? <Text type="secondary">—</Text>
        : <Text strong>{fmtVal(cell.v, col.fmt)}</Text>
    }
    if (cell.s === 'manual') return <Text style={{ color: BRAND, fontStyle: 'italic' }}>{fmtVal(cell.v, col.fmt)}</Text>
    return <span>{fmtVal(cell.v, col.fmt)}</span>
  }

  const tableColumns = useMemo(() => {
    if (!data) return []
    const head = {
      title: '月份', dataIndex: 'period', key: '__period', fixed: 'left' as const, width: 110,
      render: (p: string, row: S26Resp['rows'][number]) => (
        <Space size={4}>{p}{row.closed && <Tag>已月結</Tag>}</Space>
      ),
    }
    const cols = data.columns.map(col => ({
      title: <span style={{ whiteSpace: 'pre-line', fontSize: 12 }}>{col.h}</span>,
      key: col.k,
      width: col.text ? 160 : 170,
      render: (_: unknown, row: S26Resp['rows'][number]) => renderCell(row, col, row.cells[col.k], data.missing_text),
    }))
    return [head, ...cols]
    // renderCell 依 edits 變動，edits 改變時需重建欄位
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, edits])

  if (!data && loading) return <Spin />
  return (
    <div>
      <Space style={{ marginBottom: 12 }} wrap>
        <Button icon={<SaveOutlined />} type="primary" disabled={!dirty} loading={saving} onClick={doSave}>
          儲存手動欄位{dirty ? `（${Object.keys(edits).length} 格）` : ''}
        </Button>
        <Button icon={<DownloadOutlined />} loading={exporting} onClick={doExport}>匯出 .xlsx</Button>
      </Space>
      {data && data.consts.length > 0 && (
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message={'常數（utility_params）：' + data.consts.map(c => `${c.label} ${c.value ?? '未設定'}`).join('｜')} />
      )}
      {data && missingCount > 0 && (
        <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>
          尚有 {missingCount} 格「{data.missing_text}」；可直接填入，儲存後以手動值顯示。
        </Text>
      )}
      <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>
        一般字＝資料庫值；<Text style={{ color: BRAND, fontStyle: 'italic', fontSize: 12 }}>品牌色斜體＝手動輸入</Text>；粗體＝計算欄（— 為依賴缺值）。
      </Text>
      {data && (
        <Table
          size="small" bordered pagination={false} scroll={{ x: 'max-content' }}
          rowKey="period" dataSource={data.rows} columns={tableColumns as any} loading={loading}
        />
      )}
    </div>
  )
}

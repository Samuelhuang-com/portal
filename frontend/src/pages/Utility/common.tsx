/**
 * 商場與飯店水電管理 — 共用元件（docs/SPEC_utility_billing.md §4）
 * - useUtilityPeriod：月份放在網址 ?period=YYYY-MM，各頁互相切換時保留
 * - ExcelRefTag：任何數字旁的「?」圖示（2026-11-29 20:56 由文字標籤改為圖示以節省版面）→ 滑過或點擊顯示現行 Excel 的檔名與儲存格、可複製路徑、可下載原檔
 * - UtilityHeader：頁首（標題、月份、月結狀態、現行 Excel 檔清單）
 */
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Button, DatePicker, Popover, Space, Tag, Tooltip, Typography, message } from 'antd'
import dayjs from 'dayjs'
import { CopyOutlined, DownloadOutlined, FileExcelOutlined, LockOutlined, QuestionCircleOutlined } from '@ant-design/icons'
import { downloadFile } from '@/api/downloadFile'
import {
  excelDownloadUrl, fetchExcelFiles, fetchPeriods, type ExcelFile, type ExcelLink, type PeriodRow, type ReadStatus,
} from '@/api/utility'

const { Text, Title } = Typography

export const BRAND = '#1B3A5C'
export const ACCENT = '#4BA8E8'
export const EXCEL_GREEN = '#389e0d'

export const fmt = (v: number | null | undefined, digits = 0) =>
  v === null || v === undefined || Number.isNaN(v) ? '—' : Number(v).toLocaleString('zh-TW', { minimumFractionDigits: digits, maximumFractionDigits: digits })

export const fmtAuto = (v: number | null | undefined) => {
  if (v === null || v === undefined) return '—'
  const a = Math.abs(v)
  return fmt(v, a !== 0 && a < 1 ? 6 : Number.isInteger(v) ? 0 : 2)
}

// ── 月份 ────────────────────────────────────────────────────────────────────
export function useUtilityPeriod() {
  const [sp, setSp] = useSearchParams()
  const [periods, setPeriods] = useState<PeriodRow[]>([])
  const period = sp.get('period') || ''
  useEffect(() => {
    fetchPeriods().then(ps => {
      setPeriods(ps)
      if (!sp.get('period') && ps.length) {
        const next = new URLSearchParams(sp)
        next.set('period', ps[0].period)
        setSp(next, { replace: true })
      }
    }).catch(() => setPeriods([]))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  const setPeriod = useCallback((p: string) => {
    const next = new URLSearchParams(sp)
    next.set('period', p)
    setSp(next)
  }, [sp, setSp])
  const options = useMemo(() => {
    const set = new Set(periods.map(p => p.period))
    // 允許往後開新月份（下個月）
    const base = periods[0]?.period
    if (base) {
      const [y, m] = base.split('-').map(Number)
      const n = m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, '0')}`
      set.add(n)
    }
    if (period) set.add(period)
    return [...set].sort().reverse()
  }, [periods, period])
  const closed = periods.find(p => p.period === period)?.status === 'closed'
  return { period, setPeriod, options, closed, periods }
}

// ── Excel 來源 ──────────────────────────────────────────────────────────────
let filesCache: Promise<ExcelFile[]> | null = null
export const loadExcelFiles = () => (filesCache ??= fetchExcelFiles().then(r => r.files).catch(() => [] as ExcelFile[]))
export const resetExcelFilesCache = () => { filesCache = null }

export function useExcelFiles() {
  const [files, setFiles] = useState<ExcelFile[]>([])
  useEffect(() => { loadExcelFiles().then(setFiles) }, [])
  return files
}

const copy = (t: string) => navigator.clipboard?.writeText(t).then(() => message.success('已複製'), () => message.info(t))

export function ExcelRefTag({ link, withText }: { link: ExcelLink | null | undefined; compact?: boolean; withText?: boolean }) {
  const files = useExcelFiles()
  if (!link) return <Text type="secondary">—</Text>
  if (!link.file_key) {
    // 沒有對應到可下載檔案時（只記錄檔名或 Portal 輸入）：一律顯示「?」，點開說明，不再顯示檔名標籤
    const portal = link.text.startsWith('Portal')
    const note = (
      <div style={{ maxWidth: 460 }}>
        <div><Text strong>{portal ? 'Portal 輸入' : '來源檔名（僅記錄）'}</Text></div>
        {!portal && <div><Text>{link.text}</Text></div>}
        <Text type="secondary" style={{ fontSize: 12 }}>
          {portal ? '此數值由 Portal 人工輸入，不是直接來自 Excel 檔案。' : '此來源目前沒有對應到伺服器上可下載的檔案，只記錄檔名與來源說明。'}
        </Text>
      </div>
    )
    return (
      <Popover content={note} title="來源說明" trigger={['hover', 'click']}>
        <span style={{ cursor: 'pointer', whiteSpace: 'nowrap' }} aria-label={portal ? '來源說明：Portal 輸入' : `來源說明：${link.text}`}>
          <QuestionCircleOutlined style={{ color: portal ? '#1677ff' : EXCEL_GREEN }} />
        </span>
      </Popover>
    )
  }
  const f = files.find(x => x.key === link.file_key)
  const content = (
    <div style={{ maxWidth: 460 }}>
      <div><Text strong>{link.file}</Text></div>
      {link.cell && <div>儲存格：<Text code style={{ color: EXCEL_GREEN }}>{link.cell}</Text></div>}
      {f && <div style={{ marginTop: 4 }}><Text type="secondary" style={{ fontSize: 12, wordBreak: 'break-all' }}>{link.relative ?? f.relative}</Text></div>}
      <Space style={{ marginTop: 8 }}>
        <Button size="small" icon={<CopyOutlined />} onClick={() => copy(`${link.file}  ${link.cell ?? ''}`.trim())}>複製檔名與儲存格</Button>
        {link.downloadable
          ? <Button size="small" icon={<DownloadOutlined />} onClick={() => downloadFile(excelDownloadUrl(link.file_key!, { eff: link.eff ?? null }), link.file)}>下載原檔</Button>
          : <Text type="secondary" style={{ fontSize: 12 }}>伺服器上尚無此檔，無法下載</Text>}
      </Space>
    </div>
  )
  return (
    <Popover content={content} title="現行 Excel 來源" trigger={['hover', 'click']}>
      <span style={{ cursor: 'pointer', whiteSpace: 'nowrap' }} aria-label={`現行 Excel 來源：${shortName(link.file)} ${link.cell ?? ''}`}>
        <QuestionCircleOutlined style={{ color: EXCEL_GREEN }} />
        {withText && <Text style={{ color: EXCEL_GREEN, fontSize: 12, marginLeft: 4 }}>{shortName(link.file)}{link.cell ? `｜${link.cell}` : ''}</Text>}
      </span>
    </Popover>
  )
}

const shortName = (f: string) => {
  if (f.includes('請款單')) return '3.1 統計及請款單'
  if (f.includes('費用計算')) return '3.2 費用計算'
  if (f.includes('核算用')) return '3.3 抄表檔'
  if (f.includes('專櫃')) return '3.4 專櫃計收表'
  if (f.includes('自來水')) return '台水帳單'
  if (f.includes('中華電信')) return '中華電信'
  if (f.includes('台灣大哥大')) return '台灣大哥大'
  if (f.includes('營收')) return '充電樁營收'
  if (f.includes('充電樁')) return '充電樁電量'
  return f
}

export function ExcelFilesButton() {
  const files = useExcelFiles()
  return (
    <Popover
      trigger="click"
      title="現行 Excel／Word（本模組的資料來源）"
      content={
        <div style={{ maxWidth: 560 }}>
          {files.map(f => (
            <div key={f.key} style={{ padding: '6px 0', borderBottom: '1px solid #f0f0f0' }}>
              <Space align="start">
                <FileExcelOutlined style={{ color: '#52c41a', marginTop: 4 }} />
                <div>
                  <div><Text strong>{f.desc}</Text></div>
                  <Text type="secondary" style={{ fontSize: 12, wordBreak: 'break-all' }}>{f.relative}</Text>
                  <div>
                    {f.downloadable
                      ? <Button type="link" size="small" icon={<DownloadOutlined />} onClick={() => downloadFile(excelDownloadUrl(f.key), f.name)}>下載</Button>
                      : <Text type="secondary" style={{ fontSize: 12 }}>（伺服器上尚無此檔；請到主檔設定 › 現行 Excel 檔設定路徑）</Text>}
                  </div>
                </div>
              </Space>
            </div>
          ))}
        </div>
      }
    >
      <Button icon={<FileExcelOutlined />}>現行 Excel</Button>
    </Popover>
  )
}

export function UtilityHeader({ title, sub, extra, periodState }: {
  title: string; sub?: ReactNode; extra?: ReactNode; periodState: ReturnType<typeof useUtilityPeriod>
}) {
  const { period, setPeriod, closed } = periodState
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12, marginBottom: 16 }}>
      <div>
        <Title level={4} style={{ margin: 0, color: BRAND }}>{title}</Title>
        {sub && <Text type="secondary">{sub}</Text>}
      </div>
      <Space wrap>
        {/* 月份選擇器（2026-11-30 10:14）：可選任何月份（補登歷史月份用）；有資料的月份打點，已月結為灰點 */}
        <DatePicker picker="month" allowClear={false} format="YYYY-MM" style={{ width: 130 }}
          value={period ? dayjs(`${period}-01`) : null} onChange={d => d && setPeriod(d.format('YYYY-MM'))}
          cellRender={(cur, info) => {
            if (info.type !== 'month') return info.originNode
            const key = dayjs(cur as dayjs.Dayjs).format('YYYY-MM')
            const p = periodState.periods.find(x => x.period === key)
            return (
              <div className="ant-picker-cell-inner" style={{ position: 'relative' }}>
                {dayjs(cur as dayjs.Dayjs).month() + 1}月
                {p && <span style={{ position: 'absolute', top: -2, right: -6, width: 6, height: 6, borderRadius: 3,
                  background: p.status === 'closed' ? '#bfbfbf' : '#52c41a' }} />}
              </div>
            )
          }} />
        {closed && <Tag icon={<LockOutlined />} color="default">已月結</Tag>}
        {extra}
        <ExcelFilesButton />
      </Space>
    </div>
  )
}

// ── 狀態 ────────────────────────────────────────────────────────────────────
export const STATUS_META: Record<ReadStatus, { color: string; text: string; bg: string; border: string }> = {
  empty: { color: 'default', text: '未填', bg: '#fafafa', border: '#d9d9d9' },
  ok: { color: 'success', text: '正常', bg: '#f6ffed', border: '#b7eb8f' },
  warn: { color: 'warning', text: '警示', bg: '#fffbe6', border: '#ffe58f' },
  error: { color: 'error', text: '錯誤', bg: '#fff1f0', border: '#ffa39e' },
  unreadable: { color: 'purple', text: '無法抄讀', bg: '#f9f0ff', border: '#d3adf7' },
}
export const StatusTag = ({ s, tip }: { s: ReadStatus; tip?: string }) => (
  <Tooltip title={tip || undefined}><Tag color={STATUS_META[s].color} style={{ marginInlineEnd: 0 }}>{STATUS_META[s].text}</Tag></Tooltip>
)
export const CHECK_META = {
  ok: { color: 'success', text: '通過' }, warn: { color: 'warning', text: '警示' }, error: { color: 'error', text: '錯誤' },
  match: { color: 'success', text: '一致' }, known: { color: 'orange', text: '已知差異' },
  mismatch: { color: 'error', text: '不一致' }, missing: { color: 'default', text: 'Portal 無值' },
} as const
export const CheckTag = ({ s }: { s: keyof typeof CHECK_META }) => <Tag color={CHECK_META[s].color} style={{ marginInlineEnd: 0 }}>{CHECK_META[s].text}</Tag>

/** 千分位顯示（整數部分）；輸入時允許不含逗號。供所有 utility 模組的數字輸入框共用 */
export const thousandsProps = {
  formatter: (v: string | number | null | undefined) => {
    if (v === null || v === undefined || v === '') return ''
    const [i, dec] = String(v).split('.')
    const int = i.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
    return dec !== undefined ? `${int}.${dec}` : int
  },
  // antd 要求 parser 回傳 T（數字）；實際仍傳字串，由 InputNumber 內部處理，這裡只修正型別
  parser: (v: string | undefined) => (v ?? '').replace(/,/g, '') as never,
}

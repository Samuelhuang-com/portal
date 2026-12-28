/**
 * 度數校正表（唯讀）：版型依 Excel 202610抄錶ACB123，欄位在上，列為 使用度數／使用度數比／度數差／度數校正。
 * 標示：資料（原值，灰底）、計算（比例與差異，藍字）、結果（校正後，綠底粗體）；每列前有文字標籤。
 * 對應：同一個數字在各表格出現時，用同一種顏色；點任一格，同組格子一起閃動並顯示說明（再點一次關閉）。
 * 數字全部來自後端 /utility/calib-table（計算節點），本畫面不提供輸入或修改。
 */
import { useEffect, useState, type ReactNode } from 'react'
import { Alert, Card, Empty, Popover, Spin, Table, Tag, Typography } from 'antd'
import { errMsg, fetchCalibTable, type CalibCol, type CalibRow, type CalibSection, type CalibTableResp } from '@/api/utility'
import { fmt, fmtAuto } from '../common'

const { Text } = Typography

type RowType = '資料' | '計算' | '結果'

const TYPE_META: Record<RowType, { color: string; bg?: string; fg?: string; weight?: number }> = {
  資料: { color: 'default', bg: '#fafafa', fg: '#595959' },
  計算: { color: 'blue', fg: '#1677ff' },
  結果: { color: 'green', bg: '#f6ffed', fg: '#389e0d', weight: 700 },
}

// 依列名判斷類型：原值／使用度數 = 資料；比例、差異 = 計算；校正後／度數校正 = 結果
const rowType = (label: string): RowType => {
  if (label === '原值' || label === '使用度數' || label.includes('經常契約')) return '資料'
  if (label.includes('差異') || label.includes('比') || label === '度數差') return '計算'
  return '結果'
}

const cell = (kind: CalibRow['kind'], v: number | null | undefined) => {
  if (v === null || v === undefined) return '—'
  if (kind === 'pct') return `${(v * 100).toFixed(2)}%`
  if (kind === 'price') return fmtAuto(v)
  return fmt(v, 1)
}

const monthDays = (period: string) => {
  const [y, m] = period.split('-').map(Number)
  return y && m ? new Date(y, m, 0).getDate() : null
}

// 當月區間，例如 2026-10 → 10/1~10/31
const monthRange = (period: string) => {
  const [, m] = period.split('-').map(Number)
  const days = monthDays(period)
  return m && days ? `${m}/1~${m}/${days}` : '列'
}

// 對應群組：同一個數字在各表出現的格子。s＝表格標題包含的字，t＝區塊標題（可省略），c＝欄位鍵
type Member = { s: string; t?: string; c: string; name: string }
type Group = { color: string; label: string; members: Member[] }

const GROUPS: Group[] = [
  { color: '#fa8c16', label: '飯店錶 ACB3', members: [
    { s: '全棟電錶', c: 'ACB3', name: '① 飯店錶 ACB3（校正後）' },
    { s: '第一段', c: 'ACB3', name: '② 飯店錶 ACB3（第一段校正）' },
    { s: '第二段', c: 'ACB3', name: '③ 飯店大表 ACB3' },
    { s: '第二段', c: 'ACB3度數', name: '③ ACB3 度數' },
    { s: '商場與飯店', c: 'ACB3_h', name: '⑤ 飯店錶 ACB3 度數' }] },
  { color: '#722ed1', label: '泰市場使用度數', members: [
    { s: '第二段', c: 'N', name: '③ 泰市場使用度數（六錶小計）' },
    { s: '商場與飯店', c: 'thai', name: '⑤ 商場：泰市場使用度數' },
    { s: '商場與飯店', c: 'thai_h', name: '⑤ 飯店：泰市場度數扣除' }] },
  { color: '#1677ff', label: '商場錶 ACB1', members: [
    { s: '全棟電錶', c: 'ACB1', name: '① 商場錶 ACB1（校正後）' },
    { s: '第一段', c: 'ACB1', name: '② 商場錶 ACB1（第一段校正）' },
    { s: '商場與飯店', c: 'ACB1', name: '⑤ ACB1 度數' }] },
  { color: '#eb2f96', label: '總空調 CAM', members: [
    { s: '全棟電錶', c: 'CAM', name: '① 總空調 CAM（校正後）' },
    { s: '第一段', c: 'CAM', name: '② 總空調 CAM（第一段校正）' },
    { s: '第三段', c: 'CAM', name: '④ CAM 度數' }] },
  { color: '#13c2c2', label: 'MOF 台電帳單', members: [
    { s: '全棟電錶', c: 'mof', name: '① MOF 台電帳單' },
    { s: '商場與飯店', c: 'bill', name: '⑤ 電費單度數' }] },
  { color: '#52c41a', label: '商場空調 ACMP1', members: [
    { s: '第三段', c: 'ACMP1', name: '④ 商場空調 ACMP1' },
    { s: '商場與飯店', c: 'ACMP1', name: '⑤ ACMP1' }] },
  { color: '#a0d911', label: '商場 1F 水洗機 01L01', members: [
    { s: '第三段', c: '01L01', name: '④ 商場 1F 水洗機 01L01' },
    { s: '商場與飯店', c: '01L01', name: '⑤ 01L01' }] },
  { color: '#faad14', label: '商場 3F 靜電機 03L01', members: [
    { s: '第三段', c: '03L01', name: '④ 商場 3F 靜電機 03L01' },
    { s: '商場與飯店', c: '03L01', name: '⑤ 03L01' }] },
  { color: '#2f54eb', label: '泰市場空調 ×10%', members: [
    { s: '第三段', c: 'T10', name: '④ 泰市場 ×10%' },
    { s: '商場與飯店', c: 'T10', name: '⑤ 泰市場空調 ACMP2×10%' }] },
  { color: '#fa541c', label: '飯店空調 ×90%', members: [
    { s: '第三段', c: 'H90', name: '④ 飯店 ×90%' },
    { s: '商場與飯店', c: 'H90', name: '⑤ 飯店空調 ACMP2×90%' }] },
  { color: '#8c8c8c', label: '公共用電（飯店 65%）', members: [
    { s: '商場與飯店', c: 'pub', name: '⑤ 商場：公共用電扣除' },
    { s: '商場與飯店', c: 'pub_h', name: '⑤ 飯店：公共用電' }] },
]

// 回傳此格所屬群組（沒有則 -1）；只有「度數校正」「校正後」列參與對應
const groupOf = (screenTitle: string, sectionTitle: string, key: string): number =>
  GROUPS.findIndex(g => g.members.some(m => screenTitle.includes(m.s) && m.c === key && (!m.t || m.t === sectionTitle)))

const FLASH_CSS = `@keyframes calibFlash { 0%,100% { opacity: 1; } 50% { opacity: 0.25; } }
.calib-flash { animation: calibFlash 0.6s ease-in-out 4; }`

function SectionTable({ sec, period, screenTitle, active, setActive }: {
  sec: CalibSection; period: string; screenTitle: string
  active: number | null; setActive: (i: number | null) => void
}) {
  const hitFor = (label: string, key: string): number => {
    if (label !== '度數校正' && label !== '校正後') return -1
    return groupOf(screenTitle, sec.title, key)
  }

  const popContent = (g: number): ReactNode => (
    <div style={{ maxWidth: 320 }}>
      <Text strong>同色對應：{GROUPS[g].label}</Text>
      <ul style={{ paddingLeft: 18, margin: '4px 0 0' }}>
        {GROUPS[g].members.map(m => <li key={`${m.s}-${m.c}`}>{m.name}</li>)}
      </ul>
    </div>
  )

  const columns = [
    {
      title: monthRange(period),
      dataIndex: 'label',
      width: screenTitle.includes('基本電費') ? 230 : 150,
      render: (label: string) => {
        const t = rowType(label)
        const days = monthDays(period)
        const text = label === '使用度數' && days ? `${label}（${days}天）` : label
        return (
          <span>
            <Tag color={TYPE_META[t].color} style={{ marginRight: 6 }}>{t}</Tag>
            {text}
          </span>
        )
      },
    },
    ...(sec.columns ?? []).map((c: CalibCol) => ({
      title: c.label,
      key: c.key,
      align: 'right' as const,
      onCell: (r: CalibRow) => {
        const m = TYPE_META[rowType(r.label)]
        const g = hitFor(r.label, c.key)
        if (g >= 0) {
          const color = GROUPS[g].color
          return { style: { background: `${color}26`, color: '#1f1f1f', fontWeight: 700, fontSize: 12, padding: '4px 6px', boxShadow: `inset 3px 0 0 ${color}` } }
        }
        return { style: { background: m.bg, color: m.fg, fontWeight: m.weight, fontSize: 12, padding: '4px 6px' } }
      },
      render: (_: unknown, r: CalibRow) => {
        // 運算子欄（+、=）只在「度數校正」列顯示，對應 Excel 的版型
        if (c.key.startsWith('op')) return r.label === '度數校正' ? <Text strong style={{ fontSize: 16 }}>{c.label}</Text> : null
        const text = cell(r.kind, r.values[c.key])
        const g = hitFor(r.label, c.key)
        if (g < 0) return text
        const isActive = active === g
        return (
          <Popover open={isActive} trigger={[]} title="度數對應（同色格子一起閃動）" content={popContent(g)}>
            <span
              className={isActive ? 'calib-flash' : undefined}
              onClick={() => setActive(isActive ? null : g)}
              style={{
                cursor: 'pointer',
                textDecoration: 'underline dotted',
                padding: '0 4px',
                borderRadius: 3,
                background: isActive ? GROUPS[g].color : undefined,
                color: isActive ? '#fff' : undefined,
              }}
            >
              {text}
            </span>
          </Popover>
        )
      },
    })),
  ]

  return (
    <div style={{ marginBottom: 12 }}>
      <Text strong>{sec.title}</Text>
      {sec.note && <Text type={sec.note.startsWith('⚠') ? 'danger' : 'secondary'} style={{ marginLeft: 8, fontSize: 12 }}>{sec.note}</Text>}
      <Table<CalibRow>
        size="small"
        pagination={false}
        rowKey={r => r.label}
        dataSource={sec.rows ?? []}
        columns={columns}
        tableLayout="fixed"
        style={{ width: '100%', marginTop: 6 }}
      />
    </div>
  )
}

export default function CalibTable({ period }: { period: string }) {
  const [data, setData] = useState<CalibTableResp | null>(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [active, setActive] = useState<number | null>(null)

  useEffect(() => {
    if (!period) return
    setLoading(true)
    setErr(null)
    setActive(null)
    fetchCalibTable(period)
      .then(setData)
      .catch(e => setErr(errMsg(e, '讀取失敗')))
      .finally(() => setLoading(false))
  }, [period])

  return (
    <Spin spinning={loading}>
      <style>{FLASH_CSS}</style>
      {err && <Alert type="error" message={err} style={{ marginBottom: 12 }} />}
      {(data?.screens ?? []).map(s => (
        <Card key={s.title} size="small" title={s.title} style={{ marginBottom: 12 }}>
          {(s.sections ?? []).map((sec, i) => (
            <SectionTable key={`${s.title}-${i}`} sec={sec} period={period} screenTitle={s.title}
              active={active} setActive={setActive} />
          ))}
        </Card>
      ))}
      {!data && !loading && <Empty />}
    </Spin>
  )
}

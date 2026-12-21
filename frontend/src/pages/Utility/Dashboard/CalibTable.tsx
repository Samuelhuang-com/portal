/**
 * 度數校正表（唯讀）：版型依 Excel 202610抄錶ACB123，欄位在上，列為 使用度數／使用度數比／度數差／度數校正。
 * 標示：資料（原值，灰底）、計算（比例與差異，藍字）、結果（校正後，綠底粗體）；每列前有文字標籤。
 * 對應：來源數字與引用它的格子同色；點任一格，同組格子一起閃動並顯示說明（再點一次關閉）。
 * 數字全部來自後端 /utility/calib-table（計算節點），本畫面不提供輸入或修改。
 */
import { useEffect, useState, type ReactNode } from 'react'
import { Alert, Card, Empty, Popover, Spin, Table, Tag, Typography } from 'antd'
import { errMsg, fetchCalibTable, type CalibCol, type CalibRow, type CalibSection, type CalibTableResp } from '@/api/utility'
import { fmt } from '../common'

const { Text } = Typography

type RowType = '資料' | '計算' | '結果'

const TYPE_META: Record<RowType, { color: string; bg?: string; fg?: string; weight?: number }> = {
  資料: { color: 'default', bg: '#fafafa', fg: '#595959' },
  計算: { color: 'blue', fg: '#1677ff' },
  結果: { color: 'green', bg: '#f6ffed', fg: '#389e0d', weight: 700 },
}

// 依列名判斷類型：原值／使用度數 = 資料；比例、差異 = 計算；校正後／度數校正 = 結果
const rowType = (label: string): RowType => {
  if (label === '原值' || label === '使用度數') return '資料'
  if (label.includes('差異') || label.includes('比') || label === '度數差') return '計算'
  return '結果'
}

const cell = (kind: CalibRow['kind'], v: number | null | undefined) => {
  if (v === null || v === undefined) return '—'
  if (kind === 'pct') return `${(v * 100).toFixed(2)}%`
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

// 對應關係：來源格子（fromScreen 的「度數校正」列）→ 引用它的格子（targets）；同一組用同色
const LINKS: { color: string; fromScreen: string; fromCol: string; fromLabel: string; targets: [string, string][] }[] = [
  { color: '#fa8c16', fromScreen: '第一段', fromCol: 'ACB3', fromLabel: '飯店錶 ACB3（第一段校正）',
    targets: [['飯店使用度數（第二段校正）', 'ACB3'], ['商場與飯店總度數（分攤）', 'ACB3_h']] },
  { color: '#722ed1', fromScreen: '第二段', fromCol: 'N', fromLabel: '泰市場使用度數（六錶小計）',
    targets: [['商場與飯店總度數（分攤）', 'thai'], ['商場與飯店總度數（分攤）', 'thai_h']] },
  { color: '#1677ff', fromScreen: '第一段', fromCol: 'ACB1', fromLabel: '商場錶 ACB1（第一段校正）',
    targets: [['商場與飯店總度數（分攤）', 'ACB1']] },
  { color: '#eb2f96', fromScreen: '第一段', fromCol: 'CAM', fromLabel: '總空調 CAM（第一段校正）',
    targets: [['總空調 CAM（第三段校正）', 'CAM']] },
]

type LinkRole = 'src' | 'tgt'
type Hit = { idx: number; role: LinkRole }

const linkIdxOfSource = (screenTitle: string, col: string) =>
  LINKS.findIndex(l => screenTitle.includes(l.fromScreen) && l.fromCol === col)
const linkIdxOfTarget = (sectionTitle: string, col: string) =>
  LINKS.findIndex(l => l.targets.some(([t, c]) => t === sectionTitle && c === col))

function srcValue(data: CalibTableResp | null, link: (typeof LINKS)[number]): number | null | undefined {
  const scr = data?.screens.find(s => s.title.includes(link.fromScreen))
  const row = scr?.sections?.[0]?.rows?.find(r => r.label === '度數校正')
  return row?.values[link.fromCol]
}

const FLASH_CSS = `@keyframes calibFlash { 0%,100% { opacity: 1; } 50% { opacity: 0.25; } }
.calib-flash { animation: calibFlash 0.6s ease-in-out 4; }`

function SectionTable({ sec, period, data, screenTitle, active, setActive }: {
  sec: CalibSection; period: string; data: CalibTableResp | null; screenTitle: string
  active: number | null; setActive: (i: number | null) => void
}) {
  // 回傳此格的對應（來源或用途）；只有「度數校正」「校正後」列參與對應
  const hitFor = (label: string, key: string): Hit | null => {
    if (label !== '度數校正' && label !== '校正後') return null
    if (label === '度數校正') {
      const s = linkIdxOfSource(screenTitle, key)
      if (s >= 0) return { idx: s, role: 'src' }
    }
    const t = linkIdxOfTarget(sec.title, key)
    return t >= 0 ? { idx: t, role: 'tgt' } : null
  }

  const popContent = (hit: Hit): ReactNode => {
    const link = LINKS[hit.idx]
    return hit.role === 'src' ? (
      <div style={{ maxWidth: 300 }}>
        <Text strong>此值（{link.fromLabel}）用於：</Text>
        <ul style={{ paddingLeft: 18, margin: '4px 0 0' }}>
          {link.targets.map(([t, c]) => <li key={`${t}-${c}`}>{t}</li>)}
        </ul>
      </div>
    ) : (
      <div style={{ maxWidth: 300 }}>
        <Text strong>來源：{link.fromLabel}</Text>
        <div>度數校正 = {fmt(srcValue(data, link), 1)} 度</div>
      </div>
    )
  }

  const columns = [
    {
      title: monthRange(period),
      dataIndex: 'label',
      width: 150,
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
        const hit = hitFor(r.label, c.key)
        if (hit) {
          const color = LINKS[hit.idx].color
          return { style: { background: `${color}26`, color: '#1f1f1f', fontWeight: 700, fontSize: 12, padding: '4px 6px', boxShadow: `inset 3px 0 0 ${color}` } }
        }
        return { style: { background: m.bg, color: m.fg, fontWeight: m.weight, fontSize: 12, padding: '4px 6px' } }
      },
      render: (_: unknown, r: CalibRow) => {
        // 運算子欄（+、=）只在「度數校正」列顯示，對應 Excel 圖二的版型
        if (c.key.startsWith('op')) return r.label === '度數校正' ? <Text strong style={{ fontSize: 16 }}>{c.label}</Text> : null
        const text = cell(r.kind, r.values[c.key])
        const hit = hitFor(r.label, c.key)
        if (!hit) return text
        const link = LINKS[hit.idx]
        const isActive = active === hit.idx
        return (
          <Popover
            open={isActive}
            trigger={[]}
            title="度數對應（同色格子一起閃動）"
            content={popContent(hit)}
          >
            <span
              className={isActive ? 'calib-flash' : undefined}
              onClick={() => setActive(isActive ? null : hit.idx)}
              style={{
                cursor: 'pointer',
                textDecoration: 'underline dotted',
                padding: '0 4px',
                borderRadius: 3,
                background: isActive ? link.color : undefined,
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
      {sec.note && <Text type="secondary" style={{ marginLeft: 8, fontSize: 12 }}>{sec.note}</Text>}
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
            <SectionTable key={`${s.title}-${i}`} sec={sec} period={period} data={data} screenTitle={s.title}
              active={active} setActive={setActive} />
          ))}
        </Card>
      ))}
      {!data && !loading && <Empty />}
    </Spin>
  )
}

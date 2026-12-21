import sys
def patch(p, pairs):
    s = open(p, encoding='utf-8', newline='').read()
    n0 = len(s)
    for old, new in pairs:
        if '\r\n' in s:
            old, new = old.replace('\n', '\r\n'), new.replace('\n', '\r\n')
        assert s.count(old) == 1, (p, old[:60])
        s = s.replace(old, new)
    open(p, 'w', encoding='utf-8', newline='').write(s)
    print(p, n0, len(s))

patch('frontend/src/api/warRoom.ts', [(
'''export interface WtGroup {
  key: string; venue: string; label: string
  rows: number; done: number; open: number; overdue: number
  not_this_month?: number
}
''', '''/** 模組整月小計：巡檢以「次」計，其餘以子項／案件計；planned／mismatch 為 null＝該模組沒有排定欄 */
export interface WtGroup {
  key: string; venue: string; label: string; category: string; unit: string
  rows: number; items: number; done: number; open: number; overdue: number
  planned: number | null; mismatch: number | null; unscheduled: number
  rate: number; work_min: number
  not_this_month?: number
}
''')])

T = 'frontend/src/pages/WarRoom/WorkTableTab.tsx'
patch(T, [
("import { Alert, Button, Card, ConfigProvider, DatePicker, Empty, Input, Segmented, Select, Space, Spin, Table, Tag, Tooltip, Typography, message } from 'antd'",
 "import { Alert, Button, Card, ConfigProvider, DatePicker, Empty, Input, Progress, Segmented, Select, Space, Spin, Table, Tag, Tooltip, Typography, message } from 'antd'"),
("  type WtCell, type WtPerson, type WtRow, type WtStatus, type WtWorkTable,\n",
 "  type WtCell, type WtGroup, type WtPerson, type WtRow, type WtStatus, type WtWorkTable,\n"),
('''function CategoryIcon({ category }: { category: string }) {''',
'''const fmt = (n: number) => n.toLocaleString('en-US')

/** 模組整月小計卡（口徑參考 mall/overview 工作類別卡）；點卡片＝只看該模組 */
function GroupSummaryCard({ g, active, onClick }: { g: WtGroup; active: boolean; onClick?: () => void }) {
  const color = CATEGORY_COLOR[g.category as keyof typeof CATEGORY_COLOR] ?? '#1B3A5C'
  const rateColor = g.rate >= 80 ? '#10b981' : g.rate >= 50 ? '#f59e0b' : '#ef4444'
  return (
    <div onClick={onClick}
         style={{
           border: `1px solid ${active ? color : '#e5e7eb'}`, borderTop: `3px solid ${color}`, borderRadius: 8,
           padding: '8px 10px', background: active ? '#f8fafc' : '#fff', cursor: onClick ? 'pointer' : undefined,
           boxShadow: active ? `0 0 0 2px ${color}33` : undefined,
         }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 4, marginBottom: 4, minHeight: 22 }}>
        {g.category && <CategoryIcon category={g.category} />}
        {g.venue && <Tag color={g.venue === '飯店' ? 'blue' : 'orange'} style={{ marginInlineEnd: 4, fontSize: 11, lineHeight: '16px', padding: '0 4px' }}>{g.venue.slice(0, 1)}</Tag>}
        <Text strong ellipsis style={{ fontSize: 13 }}>{g.label}</Text>
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
        <span>工項/案件數 <b style={{ fontSize: 15 }}>{fmt(g.items)}</b> {g.unit}</span>
        <span>已完成 <b style={{ fontSize: 15, color: '#10b981' }}>{fmt(g.done)}</b></span>
      </div>
      <Progress percent={g.rate} size="small" strokeColor={rateColor} format={p => `${(p ?? 0).toFixed(0)}%`} style={{ margin: '2px 0' }} />
      <div style={{ display: 'flex', flexWrap: 'wrap', columnGap: 10, fontSize: 11, color: '#6b7280' }}>
        <Tooltip title={g.planned === null ? '此模組沒有排定人員欄位' : '有主管排定人員的工項數'}>
          <span>預排 <b style={{ color: '#374151' }}>{g.planned === null ? '—' : fmt(g.planned)}</b></span>
        </Tooltip>
        {g.overdue > 0 && <span style={{ color: '#dc2626' }}>逾期 <b>{fmt(g.overdue)}</b></span>}
        {!!g.mismatch && (
          <Tooltip title="有排定人員，但實際執行人員裡沒有任何一位排定的人">
            <span style={{ color: '#b45309' }}>排≠執 <b>{fmt(g.mismatch)}</b></span>
          </Tooltip>
        )}
        <Tooltip title="工作日誌工時加總（分鐘）"><span>工時 <b style={{ color: '#374151' }}>{fmt(g.work_min)}</b> 分</span></Tooltip>
      </div>
    </div>
  )
}

function CategoryIcon({ category }: { category: string }) {'''),
('''    { title: '完成', key: 'done', fixed: 'right' as const, width: 56, align: 'right' as const,
      render: (_: unknown, r: WtRow) => Object.values(r.cells).filter(c => c.status === 'done').length },
    { title: '未完成', key: 'open', fixed: 'right' as const, width: 64, align: 'right' as const,
      render: (_: unknown, r: WtRow) => {
        const cells = Object.values(r.cells)
        const over = cells.filter(c => c.status === 'overdue').length
        const open = cells.filter(c => c.status === 'open').length
        return <>{open}{over > 0 && <Text type="danger">（逾{over}）</Text>}</>
      } },
''', ''),
("  const itemWidth = 552 + days.length * DAY_W_ITEM + 120\n",
 "  const itemWidth = 552 + days.length * DAY_W_ITEM\n"),
('''        <Card size="small" title={`工作子項 × 日（${rows.length} 列）`}
              extra={<Space wrap size={4}>{(data?.groups ?? []).filter(g => g.rows && (venue === '全部' || g.venue === venue)).map(g => (
                <Tag key={g.key} color={g.overdue ? 'red' : undefined} style={{ cursor: 'pointer', fontSize: 11 }}
                     onClick={() => setGroups(groups.includes(g.key) ? groups.filter(k => k !== g.key) : [...groups, g.key])}>
                  {g.venue.slice(0, 1)}｜{g.label} {g.done}/{g.done + g.open + g.overdue}{g.overdue ? `・逾${g.overdue}` : ''}
                </Tag>
              ))}</Space>}>''',
'''        {summaryGroups.length > 0 && (
          <Card size="small" style={{ marginBottom: 12 }}
                title={`模組小計（${month.format('YYYY 年 M 月')}整月）`}
                extra={<Text type="secondary" style={{ fontSize: 12 }}>完成率＝已完成÷工項/案件數；巡檢以「次」計；點卡片只看該模組{groups.length ? '' : ''}</Text>}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(230px, 1fr))', gap: 8 }}>
              <GroupSummaryCard g={summaryTotal} active={!groups.length} onClick={() => setGroups([])} />
              {summaryGroups.map(g => (
                <GroupSummaryCard key={g.key} g={g} active={groups.includes(g.key)}
                  onClick={() => setGroups(groups.includes(g.key) ? groups.filter(k => k !== g.key) : [...groups, g.key])} />
              ))}
            </div>
          </Card>
        )}

        <Card size="small" title={`工作子項 × 日（${rows.length} 列）`}>'''),
('''  const days = data?.days ?? []
''', '''  const days = data?.days ?? []

  // 模組小計：依場域篩選，只列本月有工作的模組；第一張為合計
  const summaryGroups = useMemo(() => (data?.groups ?? []).filter(g =>
    g.items > 0 && (venue === '全部' || g.venue === venue)), [data, venue])
  const summaryTotal = useMemo<WtGroup>(() => {
    const sum = (f: (g: WtGroup) => number) => summaryGroups.reduce((a, g) => a + f(g), 0)
    const items = sum(g => g.items)
    const done = sum(g => g.done)
    const withPlan = summaryGroups.filter(g => g.planned !== null)
    return {
      key: '__total', venue: venue === '全部' ? '' : venue, label: '合計（全部模組）', category: '', unit: '',
      rows: sum(g => g.rows), items, done, open: sum(g => g.open), overdue: sum(g => g.overdue),
      planned: withPlan.length ? withPlan.reduce((a, g) => a + (g.planned ?? 0), 0) : null,
      mismatch: withPlan.reduce((a, g) => a + (g.mismatch ?? 0), 0),
      unscheduled: sum(g => g.unscheduled),
      rate: items ? Math.round(done / items * 1000) / 10 : 0, work_min: sum(g => g.work_min),
    }
  }, [summaryGroups, venue])
'''),
])

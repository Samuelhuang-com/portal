/**
 * 商場與飯店水電管理 › 分析報表（SPEC §4.5）
 * 上：請款與彙總；下：所有計算節點依群組（用量／校正／分攤／水費／專櫃…）逐項列出，與現行 Excel 儲存格對照。
 */
import { useEffect, useState } from 'react'
import { Alert, Card, Segmented, Space, Tabs, Typography, message } from 'antd'
import { errMsg, fetchCalc, fetchReportBookYears, fetchReports, type CalcResp, type ReportsResp } from '@/api/utility'
import { UtilityHeader, useUtilityPeriod } from '../common'
import NodeTable from '../NodeTable'
import TraceDrawer from '../TraceDrawer'
import MeterFeeSheet from './MeterFeeSheet'
import KpiSummarySheet from './KpiSummarySheet'
import Sheets2026 from './Sheets2026'
import ReportBookSheet from './ReportBookSheet'

const { Text } = Typography

/** 2026-12-31 起隱藏（已由請款附件五張表取代）；要恢復時從這裡移除 key */
const HIDDEN_TABS = new Set(['s26_water', 's26_power', 's26_usage', 's26_ac', 's26_note', 's26_rate', 's26_summary'])

export default function UtilityReportsPage() {
  const ps = useUtilityPeriod()
  const summaryYear = Number((ps.period || '2026').slice(0, 4))
  const [rep, setRep] = useState<ReportsResp | null>(null)
  const [calc, setCalc] = useState<CalcResp | null>(null)
  const [group, setGroup] = useState<string>('')
  const [trace, setTrace] = useState<string | null>(null)
  const [bookYears, setBookYears] = useState<number[]>([2026])
  const [bookYear, setBookYear] = useState(2026)   // 請款附件的年度；分頁名稱跟著變
  useEffect(() => {
    fetchReportBookYears().then(r => { setBookYears(r.years); setBookYear(r.current) }).catch(e => message.error(errMsg(e, '讀取報表年度失敗')))
  }, [])
  useEffect(() => {
    if (!ps.period) return
    Promise.all([fetchReports(ps.period), fetchCalc(ps.period)]).then(([a, b]) => { setRep(a); setCalc(b); setGroup(g => g || b.groups[0] || '') })
      .catch(e => message.error(errMsg(e, '讀取失敗')))
  }, [ps.period])
  return (
    <div>
      <UtilityHeader title="分析報表" sub="請款彙總與完整計算過程；點列可追溯" periodState={ps} />
      <Tabs defaultActiveKey="analysis" items={[
        { key: 'analysis', label: '分析報表', children: (
      <div>
      {calc?.snapshot && <Alert type="info" showIcon style={{ marginBottom: 12 }} message="本月已月結：計算明細為月結當下的快照" />}
      {rep?.sections.filter(s => s.title !== 'ESG').map(s => (
        <Card key={s.title} size="small" title={s.title} style={{ marginBottom: 12 }}><NodeTable nodes={s.items} onTrace={setTrace} /></Card>
      ))}
      {calc && (
        <Card size="small" title={<Space>計算明細<Text type="secondary" style={{ fontSize: 12 }}>共 {calc.nodes.length} 個節點</Text></Space>}>
          <Segmented value={group} onChange={v => setGroup(String(v))} options={calc.groups} style={{ marginBottom: 8, flexWrap: 'wrap' }} />
          <NodeTable nodes={calc.nodes.filter(n => n.group === group)} onTrace={setTrace} showKey />
        </Card>
      )}
      <TraceDrawer period={ps.period} nodeKey={trace} onClose={() => setTrace(null)} />
      </div>) },
        { key: 'meter', label: '電錶記錄及費用計算', children: ps.period ? <MeterFeeSheet period={ps.period} /> : null },
        { key: 'kpi', label: '飯店商場電費指標總表', children: <KpiSummarySheet /> },
        { key: 'book_water', label: '水費分析-請款附件', children: <ReportBookSheet key={bookYear} sheet="water" year={bookYear} /> },
        { key: 'book_power', label: '電費分析-請款附件', children: <ReportBookSheet key={bookYear} sheet="power" year={bookYear} /> },
        { key: 'book_ac', label: '商場空調度數記錄', children: <ReportBookSheet key={bookYear} sheet="ac" year={bookYear} /> },
        { key: 'book_rate', label: `${bookYear}水電代扣率`, children: <ReportBookSheet key={bookYear} sheet={bookYear > 2026 ? `rate_${bookYear}` : 'rate'} year={bookYear} years={bookYears} onYear={setBookYear} /> },
        { key: 'book_summary', label: `${bookYear}水電費`, children: <ReportBookSheet key={bookYear} sheet={bookYear > 2026 ? `summary_${bookYear}` : 'summary'} year={bookYear} years={bookYears} onYear={setBookYear} /> },
        { key: 's26_water', label: '水費分析', children: <Sheets2026 tab="water" /> },
        { key: 's26_power', label: '電費分析', children: <Sheets2026 tab="power" /> },
        { key: 's26_usage', label: '電量分析', children: <Sheets2026 tab="usage" /> },
        { key: 's26_ac', label: '空調度數', children: <Sheets2026 tab="ac" /> },
        { key: 's26_note', label: '電費說明', children: <Sheets2026 tab="note" /> },
        { key: 's26_rate', label: '代扣率', children: <Sheets2026 tab="rate" /> },
        { key: 's26_summary', label: '水電費', children: <Sheets2026 tab="summary" year={summaryYear} /> },
      ].filter(t => !HIDDEN_TABS.has(t.key))} />
    </div>
  )
}

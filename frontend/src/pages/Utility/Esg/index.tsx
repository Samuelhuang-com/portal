/**
 * 商場與飯店水電管理 › ESG 指標（SPEC §4.6）
 * ESG 口徑：4F（泰市場等）歸飯店、尾差歸飯店（與請款口徑不同，見規格書 §5.7）。
 */
import { useEffect, useState } from 'react'
import { Alert, Card, Col, Row, Statistic, message } from 'antd'
import { errMsg, fetchCalc, type CalcResp } from '@/api/utility'
import { BRAND, UtilityHeader, useUtilityPeriod } from '../common'
import NodeTable from '../NodeTable'
import TraceDrawer from '../TraceDrawer'

export default function UtilityEsgPage() {
  const ps = useUtilityPeriod()
  const [calc, setCalc] = useState<CalcResp | null>(null)
  const [trace, setTrace] = useState<string | null>(null)
  useEffect(() => { if (ps.period) fetchCalc(ps.period).then(setCalc).catch(e => message.error(errMsg(e, '讀取失敗'))) }, [ps.period])
  const nodes = (calc?.nodes ?? []).filter(n => n.key.startsWith('esg.'))
  const v = (k: string) => nodes.find(n => n.key === k)?.value ?? null
  const cards = [
    { k: 'esg.carbon', t: '碳排量', u: 'kg', d: 0 }, { k: 'esg.dui', t: '全棟 DUI', u: '度/m²', d: 3 },
    { k: 'esg.eui_hotel', t: '飯店 EUI', u: '度/m²', d: 3 }, { k: 'esg.eui_mall', t: '商場 EUI', u: '度/m²', d: 3 },
  ]
  return (
    <div>
      <UtilityHeader title="ESG／KPO" sub="ESG 口徑：4F 歸飯店、尾差歸飯店" periodState={ps} />
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="ESG 口徑與請款口徑不同（泰市場、宴會廳、花園算飯店），兩者的度數合計相同。" />
      <Row gutter={[12, 12]}>
        {cards.map(c => (
          <Col xs={12} md={6} key={c.k}><Card size="small" hoverable onClick={() => setTrace(c.k)}>
            <Statistic title={c.t} value={v(c.k) ?? '—'} precision={c.d} suffix={c.u} valueStyle={{ color: BRAND }} /></Card></Col>
        ))}
      </Row>
      <Card size="small" title="ESG 明細" style={{ marginTop: 12 }}><NodeTable nodes={nodes} onTrace={setTrace} /></Card>
      <TraceDrawer period={ps.period} nodeKey={trace} onClose={() => setTrace(null)} />
    </div>
  )
}

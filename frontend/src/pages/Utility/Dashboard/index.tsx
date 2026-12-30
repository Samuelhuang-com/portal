/**
 * 商場與飯店水電管理 › 電錶架構 Dashboard（大西瓜 Dashboard，SPEC §4.1）
 *
 * 一張圖看當月：每支錶的用量與抄表狀態（顏色）、上下層加總驗證（V-S），點錶直接跳到抄表工作台該場次。
 * 樹狀結構依錶的 parent_code／group_key（主檔可改），不寫死在畫面上。
 */
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { Alert, Card, Col, Empty, Progress, Row, Space, Spin, Statistic, Table, Tabs, Tag, Tooltip, Typography } from 'antd'
import { errMsg, fetchCalibTable, fetchDashboard, type CalibTableResp, type DashMeter, type DashboardResp } from '@/api/utility'
import { BRAND, CheckTag, ExcelRefTag, STATUS_META, UtilityHeader, fmt, useUtilityPeriod } from '../common'
import TraceDrawer from '../TraceDrawer'
import MeterDiagram from './MeterDiagram'
import CalibTable from './CalibTable'

const { Text } = Typography

const SIDE_LABEL: Record<string, string> = { mall: '商場', hotel: '飯店', shared: '共用', external: '外部' }

export default function UtilityDashboardPage() {
  const ps = useUtilityPeriod()
  const nav = useNavigate()
  const [data, setData] = useState<DashboardResp | null>(null)
  const [calib, setCalib] = useState<CalibTableResp | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [trace, setTrace] = useState<string | null>(null)

  useEffect(() => {
    if (!ps.period) return
    setLoading(true); setErr(null)
    fetchDashboard(ps.period).then(setData).catch(e => setErr(errMsg(e, '讀取失敗'))).finally(() => setLoading(false))
    // 電表架構圖與度數校正表同源（calib-table），讀取失敗時圖上顯示缺讀值
    fetchCalibTable(ps.period).then(setCalib).catch(() => setCalib(null))
  }, [ps.period])

  const byCode = useMemo(() => Object.fromEntries((data?.meters ?? []).map(m => [m.code, m])), [data])
  const kids = useCallback((parent: string, group?: string) =>
    (data?.meters ?? []).filter(m => m.parent_code === parent && (group === undefined || m.group_key === group)), [data])

  const go = (m: DashMeter) => {
    // 2026-11-30：抄表工作台改為月表，依電錶種類帶到對應類別並標示該錶
    const task = m.kind === 'external' ? 'external' : 'building'
    nav(`/utility/readings?${new URLSearchParams({ period: ps.period, task, meter: m.code })}`)
  }

  const k = data?.kpi ?? {}
  const kpis: { title: string; key: string; v: number | null | undefined; unit: string; d?: number; sub?: ReactNode }[] = [
    { title: '台電計費度數', key: 'bill.kwh', v: k['bill.kwh'], unit: '度', sub: <>帳單 {fmt(k['bill.total_amount'])} 元</> },
    { title: '商場請款', key: 'fee.mall', v: k['fee.mall'], unit: '元', sub: <>{fmt(k['b.mall_kwh'])} 度</> },
    { title: '向飯店請款電費', key: 'fee.hotel', v: k['fee.hotel'], unit: '元', sub: <>{fmt(k['b.hotel_kwh'])} 度</> },
    { title: '平均單價', key: 'bill.avg_price', v: k['bill.avg_price'], unit: '元/度', d: 4, sub: <>碳排 {fmt(k['esg.carbon'])} kg</> },
  ]

  return (
    <div>
      <UtilityHeader title="電錶架構 Dashboard" sub="大西瓜：每支錶的當月用量與抄表狀態；點錶可前往抄表工作台" periodState={ps} />
      {err && <Alert type="error" message={err} style={{ marginBottom: 12 }} />}
      <Tabs items={[
        { key: 'diagram', label: '電表架構圖', children: data ? (
          <MeterDiagram byCode={byCode} kpi={data.kpi} calib={calib} tenant={data.tenant} kids={kids} onMeter={go}
            onTenant={() => nav(`/utility/readings?period=${ps.period}&task=tenant`)} />
        ) : <Spin spinning={loading}><Empty /></Spin> },
        { key: 'data', label: '電錶架構資料', children: (
      <Spin spinning={loading}>
        <Row gutter={[12, 12]}>
          {kpis.map(x => (
            <Col xs={12} md={6} key={x.key}>
              <Card size="small" hoverable onClick={() => setTrace(x.key)}>
                <Statistic title={x.title} value={x.v ?? '—'} precision={x.d ?? 0} suffix={x.unit} valueStyle={{ color: BRAND, fontSize: 22 }} />
                <Text type="secondary" style={{ fontSize: 12 }}>{x.sub}</Text>
              </Card>
            </Col>
          ))}
        </Row>

        {data && (
          <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
            <Col xs={24} xl={17}>
              <Card size="small" title="電 — 台電 MOF 以下" extra={<Legend />}>
                <Tree root={byCode['MOF'] && { ...byCode['MOF'], usage: k['bill.kwh'] ?? byCode['MOF'].usage }} onClick={go}>
                  <Branch m={byCode['ACB1']} onClick={go} title="商場大錶">
                    <Group title="公共電盤 6 盤（商場 35%・飯店 65%）" items={kids('ACB1', 'public')} onClick={go} />
                    <Group title="基地台" items={kids('ACB1', 'ext')} onClick={go} />
                    <Virtual title="充電樁（源點每日電量）" value={k['ev.kwh']} unit="度" onClick={() => nav(`/utility/bills?period=${ps.period}&tab=ev`)} />
                    <Virtual title={`專櫃 ${data.tenant.meters} 支錶`} value={data.tenant.power_kwh} unit="度"
                      sub={`電費 ${fmt(data.tenant.power_fee, 0)} 元`} onClick={() => nav(`/utility/readings?period=${ps.period}&task=tenant`)} />
                  </Branch>
                  <Branch m={byCode['CAM']} onClick={go} title="總空調錶" note={byCode['ACB2'] && <MeterBox m={byCode['ACB2']} onClick={go} small showRaw />}>
                    {byCode['ACMP1'] && (
                      <div>
                        <MeterBox m={byCode['ACMP1']} onClick={go} />
                        <Group title="空調箱" items={kids('ACMP1', 'acbox')} onClick={go} dense />
                      </div>
                    )}
                    {['01L01', '03L01', 'ACMP2'].map(c => byCode[c] && <MeterBox key={c} m={byCode[c]} onClick={go} />)}
                    {byCode['ACMP2'] && (
                      <div style={{ width: '100%' }}>
                        <Text style={{ fontSize: 12 }}>飯店空調 ACMP2 拆分</Text>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                          <Virtual title="泰市場空調（ACMP2×10%）" value={k['cal3.ACMP2_THAI']} unit="度" onClick={() => undefined} />
                          <Virtual title="飯店空調（ACMP2×90%）" value={k['cal3.ACMP2_HOTEL']} unit="度" onClick={() => undefined} />
                        </div>
                      </div>
                    )}
                  </Branch>
                  <Branch m={byCode['ACB3']} onClick={go} title="飯店大錶">
                    <Group title={`泰市場 6 分錶（各錶原值；校正後合計 ${fmt(k['cal2.thai'], 1)}）`} items={kids('ACB3', 'thai6')} onClick={go} />
                    <Virtual title="飯店大錶度數（客房・酒吧宴會廳・大廳・行政辦公室）＝ACB3－泰市場6錶" value={k['hotel.residual']} unit="度" onClick={() => undefined} />
                    <Group title="飯店四樓（4AHR 宴會廳・4HARF 戶外花園）" items={kids('ACB3', 'hotel_sub')} onClick={go} />
                  </Branch>
                </Tree>
                <Row gutter={12} style={{ marginTop: 8 }}>
                  <Col span={8}><Virtual title="商場總度數（ACB1－公共65%＋ACMP1＋01L01＋03L01＋泰市場＋ACMP2×10%）" value={k['f3.mall']} unit="度" onClick={() => undefined} /></Col>
                  <Col span={8}><Virtual title="飯店總度數（ACB3－泰市場＋公共65%＋ACMP2×90%）" value={k['f3.hotel']} unit="度" onClick={() => undefined} /></Col>
                  <Col span={8}><Virtual title="商場＋飯店（應＝台電 MOF 度數）" value={k['f3.total']} unit="度" sub={`MOF ${fmt(k['bill.kwh'], 1)}`} onClick={() => undefined} /></Col>
                </Row>
              </Card>
              <Card size="small" title="水 — 總水錶以下" style={{ marginTop: 12 }}>
                <Tree root={byCode['W-TOTAL']} onClick={go}>
                  <Branch m={byCode['W-MALL']} onClick={go} title="商場">
                    <Virtual title="專櫃水錶" value={data.tenant.water_kwh} unit="度" sub={`水費 ${fmt(data.tenant.water_fee, 0)} 元`}
                      onClick={() => nav(`/utility/readings?period=${ps.period}&task=tenant`)} />
                  </Branch>
                  <Branch m={byCode['W-HOTEL']} onClick={go} title="飯店">
                    {byCode['W-THAI'] && <MeterBox m={byCode['W-THAI']} onClick={go} />}
                  </Branch>
                </Tree>
              </Card>
            </Col>
            <Col xs={24} xl={7}>
              <Card size="small" title="加總驗證（V-S）">
                <Table size="small" pagination={false} rowKey="code" dataSource={data.sum_checks}
                  columns={[
                    { title: '規則', dataIndex: 'code', width: 64 },
                    { title: '項目', dataIndex: 'label', render: (t, r) => <Tooltip title={`${fmt(r.left, 1)} vs ${fmt(r.right, 1)}；${r.detail}`}>{t}</Tooltip> },
                    { title: '差異', dataIndex: 'pct', width: 70, align: 'right', render: v => v === null ? '—' : `${(v * 100).toFixed(1)}%` },
                    { title: '', dataIndex: 'status', width: 60, render: s => <CheckTag s={s} /> },
                  ]} />
              </Card>
              <Card size="small" title="本月抄表進度" style={{ marginTop: 12 }}>
                {data.tasks.length === 0 ? <Empty /> : data.tasks.map(t => (
                  <div key={t.id} style={{ cursor: 'pointer', padding: '4px 0' }} onClick={() => nav(`/utility/readings?period=${ps.period}&task=${t.task_type === 'tenant_mid' ? 'tenant_mid' : t.task_type}`)}>
                    <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                      <Text>{t.read_date.slice(5)} {t.task_label}{t.is_month_end && <Tag style={{ marginLeft: 4 }}>月底</Tag>}</Text>
                      <Text type="secondary">{t.filled}/{t.total}{t.warn > 0 && <Tag color="warning" style={{ marginLeft: 4 }}>警示 {t.warn}</Tag>}</Text>
                    </Space>
                    <Progress percent={t.total ? Math.round(t.filled / t.total * 100) : 0} size="small" showInfo={false}
                      status={t.status === 'submitted' || t.status === 'locked' ? 'success' : 'active'} />
                  </div>
                ))}
              </Card>
            </Col>
          </Row>
        )}
      </Spin>
        ) },
        { key: 'calib', label: '度數校正表', children: <CalibTable period={ps.period} /> },
      ]} />
      <TraceDrawer period={ps.period} nodeKey={trace} onClose={() => setTrace(null)} />
    </div>
  )
}

function Legend() {
  return <Space size={4}>{(['ok', 'warn', 'error', 'empty'] as const).map(s => (
    <Tag key={s} style={{ background: STATUS_META[s].bg, borderColor: STATUS_META[s].border, color: '#333', marginInlineEnd: 0 }}>{STATUS_META[s].text}</Tag>
  ))}</Space>
}

function MeterBox({ m, onClick, small, showRaw }: { m: DashMeter; onClick: (m: DashMeter) => void; small?: boolean; showRaw?: boolean }) {
  const st = STATUS_META[m.status] ?? STATUS_META.empty
  return (
    <Tooltip title={<div>
      <div>{m.name}（{SIDE_LABEL[m.side] ?? m.side}{m.floor ? `・${m.floor}` : ''}）</div>
      <div>本月用量：{fmt(m.usage, 1)}{m.calibrated !== null ? `；校正後 ${fmt(m.calibrated, 1)}` : ''}</div>
      {m.read_date && <div>最後抄表：{m.read_date}</div>}
      {m.codes.length > 0 && <div>警示：{m.codes.join(', ')}</div>}
    </div>}>
      <div onClick={() => onClick(m)} style={{
        background: st.bg, border: `1px solid ${st.border}`, borderRadius: 6, padding: small ? '2px 6px' : '4px 8px',
        cursor: 'pointer', minWidth: small ? 80 : 110, marginBottom: 6,
      }}>
        <div style={{ fontWeight: 600, fontSize: small ? 12 : 13, color: BRAND }}>{m.code}</div>
        {!small && <div style={{ fontSize: 11, color: '#666', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', maxWidth: 150 }}>{m.name}</div>}
        {/* 2026-12-11：顯示校正後度數（有校正值時）；原值見提示 */}
        <div style={{ fontSize: 12 }}>{fmt(m.calibrated ?? m.usage, 1)}{m.calibrated !== null && m.calibrated !== undefined && <span style={{ fontSize: 10, color: '#888' }}>　校正後{showRaw && `（抄表原值 ${fmt(m.usage, 1)}）`}</span>}</div>
      </div>
    </Tooltip>
  )
}

function Tree({ root, children, onClick }: { root?: DashMeter; children: ReactNode; onClick: (m: DashMeter) => void }) {
  if (!root) return <Empty description="尚未建立電錶主檔" />
  return (
    <div style={{ overflowX: 'auto' }}>
      <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 8 }}>
        <div style={{ width: 180 }}><MeterBox m={root} onClick={onClick} /></div>
        <div style={{ marginLeft: 8, alignSelf: 'center' }}><ExcelRefTag link={root.excel_ref} compact /></div>
      </div>
      <div style={{ display: 'flex', gap: 12, borderTop: '2px solid #d9d9d9', paddingTop: 10, minWidth: 720 }}>{children}</div>
    </div>
  )
}

function Branch({ m, title, children, onClick, note }: { m?: DashMeter; title: string; children: ReactNode; onClick: (m: DashMeter) => void; note?: ReactNode }) {
  return (
    <div style={{ flex: 1, background: '#fafbfc', border: '1px dashed #d9d9d9', borderRadius: 8, padding: 8 }}>
      <Text type="secondary" style={{ fontSize: 12 }}>{title}</Text>
      {m ? <MeterBox m={m} onClick={onClick} /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />}
      {note && <div style={{ marginBottom: 6 }}><Text type="secondary" style={{ fontSize: 11 }}>對照：</Text>{note}</div>}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, paddingLeft: 10, borderLeft: '2px solid #e8e8e8' }}>{children}</div>
    </div>
  )
}

function Group({ title, items, onClick, dense }: { title: string; items: DashMeter[]; onClick: (m: DashMeter) => void; dense?: boolean }) {
  if (!items.length) return null
  const sum = items.reduce((a, b) => a + (b.usage ?? 0), 0)
  const bad = items.filter(i => i.status === 'warn' || i.status === 'error').length
  return (
    <div style={{ width: '100%' }}>
      <Text style={{ fontSize: 12 }}>{title}　<Text type="secondary">{fmt(sum, 1)}</Text>{bad > 0 && <Tag color="warning" style={{ marginLeft: 4 }}>{bad}</Tag>}</Text>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>{items.map(i => <MeterBox key={i.code} m={i} onClick={onClick} small={dense} />)}</div>
    </div>
  )
}

function Virtual({ title, value, unit, sub, onClick }: { title: string; value: number | null | undefined; unit: string; sub?: string; onClick: () => void }) {
  return (
    <div onClick={onClick} style={{ border: '1px solid #e8e8e8', borderRadius: 6, padding: '4px 8px', cursor: 'pointer', background: '#fff', marginBottom: 6 }}>
      <div style={{ fontSize: 12, color: '#666' }}>{title}</div>
      <div style={{ fontSize: 12 }}>{fmt(value, 1)} {unit}</div>
      {sub && <div style={{ fontSize: 11, color: '#999' }}>{sub}</div>}
    </div>
  )
}

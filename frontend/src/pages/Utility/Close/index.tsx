/**
 * 商場與飯店水電管理 › 月結與請款（SPEC §4.4）
 * 月結前先跑三層驗證；加總驗證有「錯誤」就不能月結。月結會把當下計算結果存成快照並鎖定讀數，解鎖必須填原因。
 * 歷次月結版本（2026-11-29 21:36）：每次月結存一版，可比較任兩版（或解鎖後的即時計算）請款金額與所有變動數字。
 */
import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, Card, Col, Empty, Input, Modal, Row, Select, Space, Statistic, Table, Tabs, Tag, Typography, message } from 'antd'
import { LockOutlined, UnlockOutlined } from '@ant-design/icons'
import {
  closePeriod, compareCloseVersions, errMsg, fetchCloseVersions, fetchReports, fetchVerify, reopenPeriod,
  type CloseVersionsResp, type CompareResp, type CompareRow, type ReportsResp, type VerifyResp,
} from '@/api/utility'
import { CheckTag, UtilityHeader, fmt, useUtilityPeriod } from '../common'
import NodeTable from '../NodeTable'
import TraceDrawer from '../TraceDrawer'
import ClaimMeterTab from './ClaimMeterTab'
import ClaimWaterTab from './ClaimWaterTab'

const { Text } = Typography

export default function UtilityClosePage() {
  const ps = useUtilityPeriod()
  const [v, setV] = useState<VerifyResp | null>(null)
  const [rep, setRep] = useState<ReportsResp | null>(null)
  const [trace, setTrace] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const load = useCallback(() => {
    if (!ps.period) return
    setLoading(true)
    Promise.all([fetchVerify(ps.period), fetchReports(ps.period)]).then(([a, b]) => { setV(a); setRep(b) })
      .catch(e => message.error(errMsg(e, '讀取失敗'))).finally(() => setLoading(false))
  }, [ps.period])
  useEffect(() => { load() }, [load])

  const errs = v?.sum_checks.filter(x => x.status === 'error') ?? []
  const closed = rep?.closed
  const doClose = () => {
    let note = ''
    Modal.confirm({
      title: `月結 ${ps.period}？`,
      content: <div>
        <div style={{ marginBottom: 8 }}>月結後讀數、帳單與每月資料鎖定，計算結果存成新的月結版本。</div>
        <Input.TextArea rows={2} placeholder="月結說明（選填，例如：修正 ACMP1 讀數後重新月結）" onChange={e => { note = e.target.value }} />
      </div>,
      onOk: async () => { try { const r = await closePeriod(ps.period, note || undefined); message.success(`已月結（第 ${r.version_no} 版）${r.warnings.length ? `，有 ${r.warnings.length} 項警示` : ''}`); window.location.reload() } catch (e) { message.error(errMsg(e, '月結失敗')) } },
    })
  }
  const doReopen = () => {
    let reason = ''
    Modal.confirm({
      title: `解鎖 ${ps.period}`, content: <Input.TextArea rows={3} placeholder="解鎖原因（必填，寫入稽核紀錄）" onChange={e => { reason = e.target.value }} />,
      onOk: async () => { try { await reopenPeriod(ps.period, reason); message.success('已解鎖'); window.location.reload() } catch (e) { message.error(errMsg(e, '解鎖失敗')); throw e } },
    })
  }
  const sm = v?.excel.summary
  const closeView = (
    <div>
      <UtilityHeader title="月結與請款" sub="驗證 → 月結鎖定 → 請款金額；點任一金額可追溯到抄表讀數與 Excel 儲存格" periodState={ps}
        extra={closed ? <Button icon={<UnlockOutlined />} onClick={doReopen}>解鎖</Button>
          : <Button type="primary" icon={<LockOutlined />} disabled={!v || errs.length > 0} onClick={doClose}>月結</Button>} />
      {errs.length > 0 && <Alert type="error" showIcon style={{ marginBottom: 12 }} message="加總驗證有錯誤，無法月結" description={errs.map(e => `${e.code} ${e.label}`).join('；')} />}
      <Row gutter={[12, 12]}>
        <Col xs={12} md={6}><Card size="small" loading={loading}><Statistic title="讀數警示" value={v?.readings.length ?? 0} suffix="筆" /></Card></Col>
        <Col xs={12} md={6}><Card size="small" loading={loading}><Statistic title="加總驗證未通過" value={v?.sum_checks.filter(x => x.status !== 'ok').length ?? 0} suffix="項" /></Card></Col>
        <Col xs={12} md={6}><Card size="small" loading={loading}><Statistic title="Excel 對數一致" value={sm ? sm.match : 0} suffix={`/ ${v?.excel.total ?? 0}`} /></Card></Col>
        <Col xs={12} md={6}><Card size="small" loading={loading}><Statistic title="不一致且無說明" value={sm ? sm.mismatch + sm.missing : 0} valueStyle={{ color: sm && sm.mismatch + sm.missing > 0 ? '#cf1322' : undefined }} suffix="項" /></Card></Col>
      </Row>
      <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
        <Col xs={24} xl={15}>
          {rep?.sections.filter(s => s.title !== 'ESG').map(s => (
            <Card key={s.title} size="small" title={s.title} style={{ marginBottom: 12 }}><NodeTable nodes={s.items} onTrace={setTrace} /></Card>
          ))}
        </Col>
        <Col xs={24} xl={9}>
          <Card size="small" title="加總驗證（V-S）" loading={loading}>
            <Table size="small" pagination={false} rowKey="code" dataSource={v?.sum_checks ?? []} columns={[
              { title: '規則', dataIndex: 'code', width: 64 },
              { title: '項目', dataIndex: 'label', render: (t, r) => <div>{t}<div><Text type="secondary" style={{ fontSize: 11 }}>{fmt(r.left, 1)} vs {fmt(r.right, 1)}</Text></div></div> },
              { title: '', dataIndex: 'status', width: 60, render: s => <CheckTag s={s} /> },
            ]} />
          </Card>
          <Card size="small" title="讀數警示（V-R）" style={{ marginTop: 12 }} loading={loading}>
            <Table size="small" pagination={false} rowKey={r => `${r.meter}-${r.read_date}`} dataSource={v?.readings ?? []} columns={[
              { title: '錶', dataIndex: 'meter', render: (t, r) => <div>{t}<div><Text type="secondary" style={{ fontSize: 11 }}>{r.read_date}</Text></div></div> },
              { title: '讀數', dataIndex: 'face_value', align: 'right', render: x => fmt(x) },
              { title: '說明', dataIndex: 'text', render: t => <Text style={{ fontSize: 12 }}>{t}</Text> },
            ]} />
          </Card>
        </Col>
      </Row>
      <CloseVersions period={ps.period} closed={!!closed} />
      <TraceDrawer period={ps.period} nodeKey={trace} onClose={() => setTrace(null)} />
    </div>
  )
  return (
    <Tabs items={[
      { key: 'close', label: '月結與請款', children: closeView },
      { key: 'meter', label: '電表請款', children: <ClaimMeterTab year={2026} /> },
      { key: 'water', label: '水費請款', children: <ClaimWaterTab year={2026} /> },
    ]} />
  )
}

// ── 歷次月結版本與差異 ─────────────────────────────────────────────────────────
const dt = (t: string | null) => (t ? String(t).replace('T', ' ').slice(0, 16) : '')

function CloseVersions({ period, closed }: { period: string; closed: boolean }) {
  const [v, setV] = useState<CloseVersionsResp | null>(null)
  const [a, setA] = useState<string>()
  const [b, setB] = useState<string>()
  const [cmp, setCmp] = useState<CompareResp | null>(null)
  const [loading, setLoading] = useState(false)
  useEffect(() => {
    if (!period) return
    setCmp(null)
    fetchCloseVersions(period).then(r => {
      setV(r)
      const ids = r.versions.map(x => String(x.version_no))
      // 預設：已月結 → 上一版 vs 最新版；未月結（解鎖中）→ 最新版 vs 即時計算
      if (!r.closed && ids.length) { setA(ids[0]); setB('live') }
      else if (ids.length >= 2) { setA(ids[1]); setB(ids[0]) }
      else { setA(ids[0]); setB(undefined) }
    }).catch(e => message.error(errMsg(e, '讀取月結版本失敗')))
  }, [period, closed])
  useEffect(() => {
    if (!period || !a || !b || a === b) { setCmp(null); return }
    setLoading(true)
    compareCloseVersions(period, a, b).then(setCmp).catch(e => message.error(errMsg(e, '比較失敗'))).finally(() => setLoading(false))
  }, [period, a, b])
  if (!v) return null
  const opts = [
    ...v.versions.map(x => ({ value: String(x.version_no), label: `第 ${x.version_no} 版（${dt(x.closed_at)}）` })),
    ...(v.closed ? [] : [{ value: 'live', label: '目前即時計算（解鎖中）' }]),
    ...(v.legacy_snapshot ? [{ value: 'legacy', label: '月結快照（版本功能上線前）' }] : []),
  ]
  const num = (x: number | null, unit: string) => x === null ? '—' : `${x.toLocaleString('zh-TW', { maximumFractionDigits: unit === '元' ? 2 : 4 })}`
  const diffCell = (d: number | null, r: CompareRow) => d === null ? (r.changed ? <Tag color="orange">新增／移除</Tag> : '') :
    Math.abs(d) < 1e-6 ? <Text type="secondary">—</Text> : <Text strong style={{ color: d > 0 ? '#cf1322' : '#389e0d' }}>{d > 0 ? '+' : ''}{num(d, r.unit)}</Text>
  const cols = (aLabel: string, bLabel: string) => [
    { title: '項目', dataIndex: 'label', render: (t: string, r: CompareRow) => <div>{t}<div><Text type="secondary" style={{ fontSize: 11 }}>{r.group ? `${r.group}・` : ''}{r.key}</Text></div></div> },
    { title: aLabel, dataIndex: 'a', width: 150, align: 'right' as const, render: (x: number | null, r: CompareRow) => num(x, r.unit) },
    { title: bLabel, dataIndex: 'b', width: 150, align: 'right' as const, render: (x: number | null, r: CompareRow) => num(x, r.unit) },
    { title: '差異', dataIndex: 'diff', width: 140, align: 'right' as const, render: diffCell },
  ]
  return (
    <Card size="small" title={`歷次月結版本（${v.versions.length}）`} style={{ marginTop: 12 }}>
      {v.versions.length === 0 && !v.legacy_snapshot ? <Empty description="尚未月結" /> : (
        <>
          <Table size="small" rowKey="version_no" pagination={false} dataSource={v.versions} style={{ marginBottom: 12 }} columns={[
            { title: '版本', dataIndex: 'version_no', width: 70, render: (n: number) => <Space>第 {n} 版{n === v.versions[0]?.version_no && v.closed && <Tag color="green">生效中</Tag>}</Space> },
            { title: '月結', key: 'c', width: 170, render: (_, x) => <div>{x.closed_by}<div><Text type="secondary" style={{ fontSize: 11 }}>{dt(x.closed_at)}</Text></div></div> },
            { title: '月結說明', dataIndex: 'close_note', render: (t: string | null) => <Text style={{ fontSize: 12 }}>{t ?? ''}</Text> },
            { title: '解鎖', key: 'r', width: 240, render: (_, x) => x.reopened_at
                ? <div><Text style={{ fontSize: 12 }}>{x.reopened_by}・{dt(x.reopened_at)}</Text><div><Text type="secondary" style={{ fontSize: 12 }}>原因：{x.reopen_reason}</Text></div></div>
                : <Text type="secondary">—</Text> },
            { title: '向飯店請款電費', key: 's1', width: 130, align: 'right' as const, render: (_, x) => num(x.summary['claim.power_hotel'] ?? null, '元') },
            { title: '春大直電費', key: 's2', width: 130, align: 'right' as const, render: (_, x) => num(x.summary['claim.power_mall'] ?? null, '元') },
            { title: '專櫃＋泰市場電費', key: 's3', width: 140, align: 'right' as const, render: (_, x) => num(x.summary['tenant.fee_total'] ?? null, '元') },
          ]} />
          <Space wrap style={{ marginBottom: 8 }}>
            <Text>比較</Text>
            <Select style={{ width: 260 }} value={a} onChange={setA} options={opts} placeholder="基準（舊）" />
            <Text>→</Text>
            <Select style={{ width: 260 }} value={b} onChange={setB} options={opts} placeholder="比較（新）" />
            {cmp && <Tag color={cmp.changed_count ? 'orange' : 'green'}>{cmp.changed_count ? `${cmp.changed_count} 個數字有變動（共 ${cmp.node_count}）` : '完全相同'}</Tag>}
          </Space>
          {!b && <Alert type="info" showIcon message="只有一個版本。解鎖後可與「目前即時計算」比較；重新月結後可比較兩版。" />}
          {cmp && (
            <Row gutter={12}>
              <Col xs={24} xl={12}>
                {cmp.claims.map(c => (
                  <Table key={c.title} size="small" rowKey="key" pagination={false} style={{ marginBottom: 12 }} title={() => <Text strong>{c.title}</Text>}
                    loading={loading} dataSource={c.items} columns={cols(cmp.a.label, cmp.b.label)}
                    rowClassName={r => (r.changed ? 'ant-table-row-selected' : '')} />
                ))}
              </Col>
              <Col xs={24} xl={12}>
                <Table size="small" rowKey="key" loading={loading} dataSource={cmp.changes} pagination={{ pageSize: 30 }}
                  title={() => <Text strong>所有變動的計算數字（{cmp.changes.length}）</Text>}
                  locale={{ emptyText: '兩版所有數字相同' }} columns={cols(cmp.a.label, cmp.b.label)} />
              </Col>
            </Row>
          )}
        </>
      )}
    </Card>
  )
}

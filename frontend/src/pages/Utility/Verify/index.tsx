/**
 * 商場與飯店水電管理 › Excel 對數（SPEC §6.5）
 * Portal 從輸入值重算 → 與現行 Excel 的每個關鍵儲存格比對。
 *   一致：差異在容差內；已知差異：Excel 本身的誤植／手改（附說明）；不一致：需要查。
 * 另列讀數驗證（V-R）與加總驗證（V-S）。同一份報告可用 scripts/utility_verify.py 輸出成 Excel。
 */
import { useEffect, useMemo, useState } from 'react'
import { Alert, Card, Col, Row, Segmented, Space, Statistic, Table, Typography, message } from 'antd'
import { errMsg, fetchVerify, type CheckRow, type VerifyResp } from '@/api/utility'
import { CheckTag, ExcelRefTag, UtilityHeader, fmtAuto, useUtilityPeriod } from '../common'
import TraceDrawer from '../TraceDrawer'

const { Text } = Typography

export default function UtilityVerifyPage() {
  const ps = useUtilityPeriod()
  const [v, setV] = useState<VerifyResp | null>(null)
  const [loading, setLoading] = useState(false)
  const [f, setF] = useState<string>('issues')
  const [trace, setTrace] = useState<string | null>(null)
  useEffect(() => {
    if (!ps.period) return
    setLoading(true)
    fetchVerify(ps.period).then(setV).catch(e => message.error(errMsg(e, '讀取失敗'))).finally(() => setLoading(false))
  }, [ps.period])
  const rows = useMemo(() => (v?.excel.rows ?? []).filter(r => f === 'all' || (f === 'issues' ? r.status !== 'match' : r.status === f)), [v, f])
  const sm = v?.excel.summary
  return (
    <div>
      <UtilityHeader title="Excel 對數" sub="Portal 重算結果 vs 現行 Excel 儲存格" periodState={ps} />
      {v && v.excel.total === 0 && <Alert type="info" showIcon style={{ marginBottom: 12 }} message="本月沒有 Excel 檢查點（檢查點由 scripts/utility_import_excel.py 從現行 Excel 讀入）" />}
      {sm && v!.excel.total > 0 && (
        <Alert style={{ marginBottom: 12 }} showIcon type={sm.mismatch + sm.missing === 0 ? 'success' : 'error'}
          message={sm.mismatch + sm.missing === 0 ? `通過：${v!.excel.total} 個檢查點中 ${sm.match} 個完全一致，其餘 ${sm.known} 個是 Excel 本身的已知差異（皆附說明）`
            : `有 ${sm.mismatch + sm.missing} 個檢查點不一致且無說明，請檢查`} />
      )}
      <Row gutter={[12, 12]}>
        {(['match', 'known', 'mismatch', 'missing'] as const).map(k => (
          <Col xs={12} md={6} key={k}><Card size="small" loading={loading} hoverable onClick={() => setF(k)}>
            <Statistic title={<CheckTag s={k} />} value={sm?.[k] ?? 0} suffix="項" /></Card></Col>
        ))}
      </Row>
      <Card size="small" style={{ marginTop: 12 }} loading={loading}
        title={<Space>檢查點<Segmented size="small" value={f} onChange={x => setF(String(x))} options={[
          { label: '需注意', value: 'issues' }, { label: '全部', value: 'all' }, { label: '一致', value: 'match' }, { label: '已知差異', value: 'known' }, { label: '不一致', value: 'mismatch' }]} /></Space>}>
        <Table<CheckRow> size="small" rowKey={(r, i) => `${r.node_key}-${r.excel_cell}-${i}`} dataSource={rows} pagination={{ pageSize: 50 }}
          onRow={r => ({ onClick: () => setTrace(r.node_key), style: { cursor: 'pointer' } })}
          columns={[
            { title: '狀態', dataIndex: 'status', width: 90, render: s => <CheckTag s={s} /> },
            { title: '項目', dataIndex: 'label', render: (t, r) => <div>{t}<div><Text type="secondary" style={{ fontSize: 11 }}>{r.node_key}</Text></div></div> },
            { title: 'Excel 儲存格', key: 'x', width: 260, render: (_, r) => <span onClick={e => e.stopPropagation()}><ExcelRefTag link={r.excel_link} withText /></span> },
            { title: 'Excel 值', dataIndex: 'excel_value', width: 130, align: 'right', render: fmtAuto },
            { title: 'Portal 值', dataIndex: 'portal_value', width: 130, align: 'right', render: x => <Text strong>{fmtAuto(x)}</Text> },
            { title: '差異', dataIndex: 'diff', width: 110, align: 'right', render: (x, r) => <Text type={r.status === 'match' ? 'secondary' : 'danger'}>{fmtAuto(x)}</Text> },
            { title: '說明', dataIndex: 'known_diff', render: t => <Text style={{ fontSize: 12 }}>{t ?? ''}</Text> },
          ]} />
      </Card>
      <Row gutter={12} style={{ marginTop: 12 }}>
        <Col xs={24} lg={12}><Card size="small" title="加總驗證（V-S）" loading={loading}>
          <Table size="small" pagination={false} rowKey="code" dataSource={v?.sum_checks ?? []} columns={[
            { title: '規則', dataIndex: 'code', width: 64 }, { title: '項目', dataIndex: 'label' },
            { title: '左', dataIndex: 'left', align: 'right', render: fmtAuto }, { title: '右', dataIndex: 'right', align: 'right', render: fmtAuto },
            { title: '差異%', dataIndex: 'pct', align: 'right', render: x => x === null ? '—' : `${(x * 100).toFixed(2)}%` },
            { title: '', dataIndex: 'status', render: s => <CheckTag s={s} /> }]} />
        </Card></Col>
        <Col xs={24} lg={12}><Card size="small" title="讀數驗證（V-R）" loading={loading}>
          <Table size="small" pagination={false} rowKey={r => `${r.meter}-${r.read_date}`} dataSource={v?.readings ?? []} columns={[
            { title: '錶', dataIndex: 'meter' }, { title: '日期', dataIndex: 'read_date' },
            { title: '讀數', dataIndex: 'face_value', align: 'right', render: fmtAuto }, { title: '規則', dataIndex: 'codes', render: c => c.join(', ') },
            { title: '說明', dataIndex: 'text', render: t => <Text style={{ fontSize: 12 }}>{t}</Text> },
            { title: '來源', dataIndex: 'source', render: s => <ExcelRefTag link={s} compact /> }]} />
        </Card></Col>
      </Row>
      <TraceDrawer period={ps.period} nodeKey={trace} onClose={() => setTrace(null)} />
    </div>
  )
}

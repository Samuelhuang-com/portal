/**
 * 匯入抄錶 Sheet（2026-11-30）：上傳該月 Excel → 選 Sheet → 預覽（新增／覆寫／相同、上月起算值比對、
 * Excel Total 列 vs 匯入後月用量）→ 確認才寫入。每格記錄來源儲存格；覆寫留異動紀錄。
 * 支援「費用計算」檔與「核算用」檔的 XXXXXX抄錶ACB123 Sheet；核算用檔另含「空調箱電表」一併匯入。
 */
import { useEffect, useMemo, useState } from 'react'
import { Alert, Checkbox, Empty, Modal, Segmented, Select, Space, Spin, Table, Tag, Typography, Upload, message } from 'antd'
import { InboxOutlined } from '@ant-design/icons'
import { commitSheetImport, errMsg, previewSheetImport, type ImportPreview, type MatrixMeter } from '@/api/utility'
import { fmt } from '../common'

const { Text } = Typography

export default function ImportSheetModal({ open, period, getContainer, meters, onClose, onDone }: {
  open: boolean; period: string; getContainer: () => HTMLElement; meters: MatrixMeter[]; onClose: () => void; onDone: () => void
}) {
  const [file, setFile] = useState<File | null>(null)
  const [sheet, setSheet] = useState<string>()
  const [pv, setPv] = useState<ImportPreview | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [includeStart, setIncludeStart] = useState(false)
  const [view, setView] = useState<'dates' | 'totals' | 'overwrite' | 'start'>('dates')
  const code = useMemo(() => Object.fromEntries(meters.map(m => [String(m.id), m.code])), [meters])

  useEffect(() => { if (!open) { setFile(null); setPv(null); setSheet(undefined) } }, [open])
  const run = (f: File, sh?: string) => {
    setLoading(true)
    previewSheetImport(period, f, sh).then(r => {
      setPv(r); setSheet(r.sheet)
      setIncludeStart(!r.prev_month_has_data && r.start.length > 0)
      setView(r.summary.total_mismatch ? 'totals' : r.summary.overwrite ? 'overwrite' : 'dates')
    }).catch(e => { message.error(errMsg(e, '預覽失敗')); setPv(null) }).finally(() => setLoading(false))
  }
  const commit = async () => {
    if (!file || !pv) return
    setSaving(true)
    try {
      const r = await commitSheetImport(period, file, pv.sheet, includeStart)
      message.success(`已匯入 ${r.set} 格`)
      onDone()
    } catch (e) { message.error(errMsg(e, '匯入失敗')) } finally { setSaving(false) }
  }
  const overwrites = useMemo(() => (pv?.rows ?? []).flatMap(r => Object.entries(r.cells).filter(([, c]) => c.kind === 'overwrite')
    .map(([mid, c]) => ({ key: `${r.date}-${mid}`, date: r.date, code: code[mid] ?? mid, old: c.old, face: c.face, src: c.source_ref }))), [pv, code])
  const sm = pv?.summary

  return (
    <Modal open={open} onCancel={onClose} getContainer={getContainer} width={860} title={`匯入抄錶 Sheet（${period}）`}
      okText={pv ? `確認匯入（新增 ${sm!.new}、覆寫 ${sm!.overwrite}${includeStart ? '、含上月起算值' : ''}）` : '確認匯入'}
      okButtonProps={{ disabled: !pv || (sm!.new + sm!.overwrite === 0 && !includeStart), loading: saving }} onOk={commit}>
      <Upload.Dragger accept=".xlsx,.xlsm" maxCount={1} showUploadList={!!file}
        beforeUpload={f => { setFile(f); run(f); return false }} onRemove={() => { setFile(null); setPv(null) }}
        fileList={file ? [{ uid: '1', name: file.name, status: 'done' }] : []}>
        <p className="ant-upload-drag-icon"><InboxOutlined /></p>
        <p>拖曳或點選該月的 Excel（例：0_2026年7月電錶記錄-加入飯店表照抄for 核算用.xlsx）</p>
        <p style={{ color: '#999', fontSize: 12 }}>讀「XXXXXX抄錶ACB123」Sheet（核算用檔另含「空調箱電表」）；先預覽，確認後才寫入</p>
      </Upload.Dragger>
      <Spin spinning={loading}>
        {pv && (
          <div style={{ marginTop: 12 }}>
            <Space wrap style={{ marginBottom: 8 }}>
              <Text>Sheet</Text>
              <Select style={{ width: 220 }} value={sheet} options={pv.sheets.map(s => ({ value: s, label: s }))} onChange={s => { setSheet(s); file && run(file, s) }} />
              {pv.acbox_sheet && <Tag color="blue">含空調箱電表</Tag>}
              <Tag>{sm!.dates} 個抄表日</Tag>
              <Tag color="green">新增 {sm!.new}</Tag>
              <Tag color={sm!.overwrite ? 'orange' : 'default'}>覆寫 {sm!.overwrite}</Tag>
              <Tag>相同 {sm!.same}</Tag>
            </Space>
            {sm!.total_mismatch === 0
              ? <Alert type="success" showIcon style={{ marginBottom: 8 }} message={`匯入後 ${pv.totals.length} 支錶的月用量都等於 Excel「Total／小計」列`} />
              : <Alert type="warning" showIcon style={{ marginBottom: 8 }} message={`${sm!.total_mismatch} 支錶的月用量與 Excel Total 不同，請看「Total 對照」`} />}
            {pv.start.length > 0 && (
              <Alert style={{ marginBottom: 8 }} showIcon type={!pv.prev_month_has_data ? 'info' : sm!.start_mismatch ? 'warning' : 'success'}
                message={!pv.prev_month_has_data
                  ? `Portal 沒有上月資料；Sheet 的 ${pv.start_date} 列可寫入當作起算值（月用量需要它）`
                  : sm!.start_mismatch ? `Sheet 的 ${pv.start_date} 起算值有 ${sm!.start_mismatch} 支與 Portal 上月最後一筆不同`
                    : `Sheet 的 ${pv.start_date} 起算值與 Portal 上月最後一筆一致`}
                description={<Checkbox checked={includeStart} onChange={e => setIncludeStart(e.target.checked)}>
                  寫入上月月底起算值（{pv.start_date}；只寫入與 Portal 不同的格子{pv.prev_month_has_data ? '，會覆寫上月資料' : ''}）</Checkbox>} />
            )}
            <Segmented value={view} onChange={v => setView(v as typeof view)} style={{ marginBottom: 8 }} options={[
              { label: '抄表日', value: 'dates' }, { label: `Total 對照（${pv.totals.length}）`, value: 'totals' },
              { label: `覆寫明細（${overwrites.length}）`, value: 'overwrite' }, { label: `起算值（${pv.start.length}）`, value: 'start' }]} />
            {view === 'dates' && (
              <Table size="small" rowKey="date" pagination={false} dataSource={pv.rows} columns={[
                { title: '日期', dataIndex: 'date' }, { title: '新增', dataIndex: 'new', align: 'right' },
                { title: '覆寫', dataIndex: 'overwrite', align: 'right', render: v => v ? <Text type="warning">{v}</Text> : 0 },
                { title: '相同', dataIndex: 'same', align: 'right' }]} />
            )}
            {view === 'totals' && (
              <Table size="small" rowKey="code" pagination={false} scroll={{ y: 300 }} dataSource={[...pv.totals].sort((a, b) => Number(a.match) - Number(b.match))} columns={[
                { title: '錶', dataIndex: 'code' },
                { title: 'Excel Total', dataIndex: 'excel_total', align: 'right', render: v => fmt(v, 1) },
                { title: '匯入後月用量', dataIndex: 'computed', align: 'right', render: v => fmt(v, 1) },
                { title: '', dataIndex: 'match', render: m => m ? <Tag color="success">相同</Tag> : <Tag color="warning">不同</Tag> }]} />
            )}
            {view === 'overwrite' && (overwrites.length === 0 ? <Empty description="沒有覆寫" /> : (
              <Table size="small" rowKey="key" pagination={false} scroll={{ y: 300 }} dataSource={overwrites} columns={[
                { title: '日期', dataIndex: 'date', width: 110 }, { title: '錶', dataIndex: 'code', width: 110 },
                { title: 'Portal 現值', dataIndex: 'old', align: 'right', render: v => fmt(v, 1) },
                { title: 'Excel', dataIndex: 'face', align: 'right', render: v => <Text strong>{fmt(v, 1)}</Text> },
                { title: '儲存格', dataIndex: 'src', render: t => <Text type="secondary" style={{ fontSize: 11 }}>{String(t).split('｜')[1]}</Text> }]} />
            ))}
            {view === 'start' && (
              <Table size="small" rowKey="code" pagination={false} scroll={{ y: 300 }} dataSource={pv.start} columns={[
                { title: '錶', dataIndex: 'code' },
                { title: `Sheet ${pv.start_date ?? ''}`, dataIndex: 'excel', align: 'right', render: v => fmt(v, 1) },
                { title: 'Portal 上月最後', dataIndex: 'portal', align: 'right', render: (v, r) => v === null ? <Text type="secondary">無</Text> : `${fmt(v, 1)}（${r.portal_date}）` },
                { title: '', dataIndex: 'match', render: (m, r) => r.portal === null ? '' : m ? <Tag color="success">相同</Tag> : <Tag color="warning">不同</Tag> }]} />
            )}
          </div>
        )}
      </Spin>
    </Modal>
  )
}

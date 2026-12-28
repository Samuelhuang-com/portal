/**
 * 同步料號 to Ragic（春大直零件耗材表）— 2026-12-28
 *
 * 開啟時先做唯讀比對預覽；按「寫入 Ragic」並二次確認後才寫入。
 * 只新增缺少的料號、補 Ragic 的空白欄位，不覆蓋既有值、不刪除。
 * 後端寫入開關（RAGIC_CP_ITEMS_PUSH_ENABLED）未開啟時，寫入按鈕停用。
 */
import { useEffect, useState } from 'react'
import { Alert, Button, Modal, Popconfirm, Space, Spin, Table, Tabs, Typography, message } from 'antd'
import { LinkOutlined, ReloadOutlined } from '@ant-design/icons'
import { applyItemRagicPush, previewItemRagicPush, type CpRagicPushResult } from '@/api/cyclePurchase'

const { Text, Link } = Typography

const CODE_COLS = [
  { title: '集團料號', dataIndex: 'item_code', width: 140 },
  { title: '品名', dataIndex: 'item_name', width: 260 },
]

function errorText(e: unknown): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' ? detail : '連線失敗或逾時'
}

export default function RagicPushModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [data, setData] = useState<CpRagicPushResult | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [writing, setWriting] = useState(false)

  const preview = async () => {
    setLoading(true)
    setError('')
    setData(null)
    try {
      setData((await previewItemRagicPush()).data)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { if (open) preview() }, [open])

  const apply = async () => {
    setWriting(true)
    try {
      const r = (await applyItemRagicPush()).data
      const summary = `新增 ${r.created} 筆、補空白 ${r.filled} 筆`
      if (r.errors.length) {
        Modal.warning({ title: `部分失敗（${summary}）`, content: r.errors.slice(0, 10).map((x) => <div key={x}>{x}</div>) })
      } else {
        message.success(`已寫入 Ragic：${summary}`)
      }
      await preview()
    } catch (e) {
      message.error(errorText(e))
    } finally {
      setWriting(false)
    }
  }

  const pending = data ? data.create.length + data.fill.length : 0

  const table = <T extends { item_code: string }>(rows: T[], columns: object[]) => (
    <Table<T>
      size="small"
      rowKey={(r, i) => `${r.item_code}-${i}`}
      dataSource={rows}
      columns={columns}
      pagination={{ pageSize: 10, showSizeChanger: false, showTotal: (t) => `共 ${t} 筆` }}
      scroll={{ x: 'max-content' }}
    />
  )

  return (
    <Modal
      title="同步料號 to Ragic — 春大直零件耗材表"
      open={open}
      onCancel={writing ? undefined : onClose}
      maskClosable={false}
      width={960}
      footer={
        <Space>
          <Button icon={<ReloadOutlined />} onClick={preview} loading={loading} disabled={writing}>重新比對</Button>
          <Button onClick={onClose} disabled={writing}>關閉</Button>
          <Popconfirm
            title={`新增 ${data?.create.length ?? 0} 筆、補空白 ${data?.fill.length ?? 0} 筆到 Ragic？`}
            onConfirm={apply}
            disabled={!data?.enabled || !pending}
          >
            <Button type="primary" loading={writing} disabled={loading || !data?.enabled || !pending}>寫入 Ragic</Button>
          </Popconfirm>
        </Space>
      }
    >
      {loading && <div style={{ textAlign: 'center', padding: 48 }}><Spin tip="比對中…"><div style={{ padding: 24 }} /></Spin></div>}
      {error && <Alert type="error" showIcon message={error} />}
      {data && (
        <>
          {!data.enabled && (
            <Alert
              type="info" showIcon style={{ marginBottom: 12 }}
              message="目前只能預覽：後端寫入開關 RAGIC_CP_ITEMS_PUSH_ENABLED 尚未開啟，不會寫入 Ragic。"
            />
          )}
          <Space wrap style={{ marginBottom: 8 }}>
            <Text>Portal 啟用料號 {data.portal_count} 筆（大分類 {data.major_codes.join('、') || '全部'}，另排除 {data.excluded_count} 筆）</Text>
            <Text type="secondary">Ragic 現有 {data.ragic_count} 筆，完全相同 {data.same_count} 筆</Text>
            <Link href={data.sheet_url} target="_blank"><LinkOutlined style={{ color: '#4BA8E8' }} /> 在 Ragic 查看</Link>
          </Space>
          <Tabs
            items={[
              {
                key: 'create', label: `新增 (${data.create.length})`,
                children: table(data.create, [
                  ...CODE_COLS,
                  { title: '規格', dataIndex: ['values', 'spec'] },
                  { title: '分類', dataIndex: ['values', 'category'] },
                  { title: '製造商', dataIndex: ['values', 'maker'] },
                  { title: '參考單價', dataIndex: ['values', 'price'], align: 'right' },
                ]),
              },
              {
                key: 'fill', label: `補空白 (${data.fill.length})`,
                children: table(data.fill, [
                  ...CODE_COLS,
                  {
                    title: '要補的欄位',
                    render: (_: unknown, r: CpRagicPushResult['fill'][number]) =>
                      r.fields.map((f) => <div key={f.field}>{f.field}：{f.value}</div>),
                  },
                ]),
              },
              {
                key: 'diff', label: `值不同，不覆蓋 (${data.diff.length})`,
                children: table(data.diff, [
                  ...CODE_COLS,
                  {
                    title: '差異',
                    render: (_: unknown, r: CpRagicPushResult['diff'][number]) =>
                      r.fields.map((f) => <div key={f.field}>{f.field}：Ragic「{f.ragic}」／Portal「{f.portal}」</div>),
                  },
                ]),
              },
              {
                key: 'suspect', label: `疑似重複，不寫入 (${data.suspect.length})`,
                children: table(data.suspect, [...CODE_COLS, { title: '原因', dataIndex: 'reason' }]),
              },
              { key: 'only', label: `只在 Ragic (${data.ragic_only.length})`, children: table(data.ragic_only, CODE_COLS) },
            ]}
          />
        </>
      )}
    </Modal>
  )
}

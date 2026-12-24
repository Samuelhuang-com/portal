/** 線上需求單：清單＋明細 Drawer（路由 /requirement-requests） */
import { useCallback, useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  Button, Card, Descriptions, Drawer, Input, Space, Spin, Table, Tag, Typography, message,
} from 'antd'
import { CopyOutlined, EditOutlined, PaperClipOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons'
import type { ColumnsType } from 'antd/es/table'
import {
  requirementRequestsApi, type RequestDetail, type RequestSummary,
} from '@/api/requirementRequests'
import { NAV_GROUP } from '@/constants/navLabels'
import { STATUS_COLOR, ServerFiles, chartLabel, errorText } from './shared'

const { Title, Text, Paragraph } = Typography

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    // 內網 http 連線沒有 clipboard API，退回舊做法
    const el = document.createElement('textarea')
    el.value = text
    document.body.appendChild(el)
    el.select()
    const ok = document.execCommand('copy')
    el.remove()
    if (!ok) { message.error('複製失敗'); return }
  }
  message.success('已複製全文')
}

const kindTag = (kind: string) =>
  <Tag color={kind === 'new' ? 'purple' : 'cyan'}>{kind === 'new' ? '新增功能' : '修改模組'}</Tag>

const statusTag = (s: string | null) => (s ? <Tag color={STATUS_COLOR[s]}>{s}</Tag> : '—')

function Block({ title, children }: { title: string; children?: React.ReactNode }) {
  if (!children) return null
  return (
    <div style={{ marginTop: 16 }}>
      <Text strong style={{ color: '#1B3A5C' }}>{title}</Text>
      <div style={{ whiteSpace: 'pre-wrap', marginTop: 4 }}>{children}</div>
    </div>
  )
}

export default function RequirementRequestsPage() {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const openId = Number(params.get('open')) || null
  const [rows, setRows] = useState<RequestSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [detail, setDetail] = useState<RequestDetail | null>(null)
  const [reply, setReply] = useState('')
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setRows(await requirementRequestsApi.list())
    } catch (e) {
      message.error(errorText(e, '讀取需求單失敗'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  useEffect(() => {
    if (!openId) { setDetail(null); return }
    let alive = true
    requirementRequestsApi.get(openId)
      .then((d) => { if (alive) { setDetail(d); setReply(d.it_reply) } })
      .catch((e) => {
        if (!alive) return
        message.error(errorText(e, '讀取需求單失敗'))
        setParams({}, { replace: true })
      })
    return () => { alive = false }
  }, [openId, setParams])

  const saveReply = async () => {
    if (!detail) return
    setSaving(true)
    try {
      setDetail(await requirementRequestsApi.reply(detail.id, reply))
      message.success('回覆已儲存')
      load()
    } catch (e) {
      message.error(errorText(e, '儲存失敗'))
    } finally {
      setSaving(false)
    }
  }

  const columns: ColumnsType<RequestSummary> = [
    { title: '編號', dataIndex: 'req_no', width: 100, render: (v) => v ?? '—' },
    { title: '狀態', dataIndex: 'status', width: 90, render: statusTag },
    {
      title: '標題', dataIndex: 'title',
      render: (v, r) => (
        <Space size={4} wrap>
          <Text strong>{v}</Text>
          {r.file_count > 0 && <Text type="secondary"><PaperClipOutlined /> {r.file_count}</Text>}
          {r.has_reply && <Tag color="orange">資訊部有回覆</Tag>}
        </Space>
      ),
    },
    { title: '模組', dataIndex: 'module_name', width: 200 },
    { title: '公司／部門', width: 180, render: (_, r) => `${r.company_name}／${r.department_name}` },
    { title: '姓名', dataIndex: 'requester_name', width: 100 },
    { title: '急迫度', dataIndex: 'urgency', width: 80 },
    { title: '送出時間', dataIndex: 'created_at', width: 150, render: (v: string) => v.replace('T', ' ') },
  ]

  const c = detail?.content

  return (
    <div style={{ padding: 24 }}>
      <Space style={{ width: '100%', justifyContent: 'space-between', marginBottom: 16 }}>
        <Title level={4} style={{ margin: 0 }}>{NAV_GROUP.requirementRequests}</Title>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={load}>重新整理</Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => navigate('/requirement-requests/new')}>
            填寫需求單
          </Button>
        </Space>
      </Space>
      <Card size="small">
        <Table
          rowKey="id"
          size="small"
          loading={loading}
          columns={columns}
          dataSource={rows}
          scroll={{ x: 1100 }}
          pagination={{ pageSize: 20, hideOnSinglePage: true }}
          onRow={(r) => ({ onClick: () => setParams({ open: String(r.id) }), style: { cursor: 'pointer' } })}
          locale={{ emptyText: '還沒有需求單，按右上角「填寫需求單」開始' }}
        />
      </Card>

      <Drawer
        width={Math.min(680, window.innerWidth)}
        open={!!openId}
        onClose={() => setParams({})}
        title={detail && (
          <Space wrap>{kindTag(detail.kind)}<span>需求單：{detail.req_no ?? detail.id}</span></Space>
        )}
        extra={detail && (
          <Space>
            <Button icon={<CopyOutlined />} onClick={() => copyText(detail.full_text)}>複製全文</Button>
            {detail.can_edit && (
              <Button type="primary" icon={<EditOutlined />}
                onClick={() => navigate(`/requirement-requests/${detail.id}/edit`)}>修改</Button>
            )}
          </Space>
        )}
      >
        {!detail || !c ? <Spin /> : (
          <>
            <Title level={5} style={{ marginTop: 0 }}>{detail.title}</Title>
            <Descriptions size="small" column={2} bordered>
              <Descriptions.Item label="狀態">{statusTag(detail.status)}</Descriptions.Item>
              <Descriptions.Item label="急迫度">{c.urgency}</Descriptions.Item>
              <Descriptions.Item label="公司別">{detail.company_name}</Descriptions.Item>
              <Descriptions.Item label="部門">{detail.department_name}</Descriptions.Item>
              <Descriptions.Item label="姓名">{detail.requester_name}</Descriptions.Item>
              <Descriptions.Item label="希望上線日">{c.due_date || '—'}</Descriptions.Item>
              <Descriptions.Item label="模組" span={2}>{detail.module_name}</Descriptions.Item>
            </Descriptions>

            <Block title="現在的問題">{c.problem}</Block>
            <Block title="希望變成">{c.expected}</Block>
            <Block title="做到什麼算完成">{c.acceptance}</Block>
            <Block title="誰會用、多久用一次">{c.users}</Block>
            <Block title="作業流程">
              {c.flow.length > 0 && c.flow.map((s, i) => `${i + 1}. ${s.who || '（未填誰做）'}：${s.action}`).join('\n')}
            </Block>
            <Block title="圖表">
              {c.charts.length > 0 && c.charts.map((x) => `${chartLabel(x.type)}：${x.question}`).join('\n')}
            </Block>
            {c.has_calc && <Block title="算法">{c.formula}</Block>}
            {c.has_calc && <Block title="驗算範例">{c.example}</Block>}
            <Block title="參考網站">
              {c.urls.length > 0 && c.urls.map((u) => (
                <Paragraph key={u} style={{ marginBottom: 4 }}>
                  <a href={u} target="_blank" rel="noopener noreferrer">{u}</a>
                </Paragraph>
              ))}
            </Block>
            <Block title="附件與貼圖"><ServerFiles requestId={detail.id} files={detail.files} /></Block>

            {detail.can_reply ? (
              <Block title="資訊部回覆／待確認事項">
                <Input.TextArea rows={4} maxLength={4000} value={reply} onChange={(e) => setReply(e.target.value)} />
                <Space style={{ marginTop: 8 }}>
                  <Button type="primary" loading={saving} onClick={saveReply}>儲存回覆</Button>
                  <Text type="secondary">狀態請到「開發統計 → 需求」修改</Text>
                </Space>
              </Block>
            ) : (
              <Block title="資訊部回覆">{detail.it_reply}</Block>
            )}
          </>
        )}
      </Drawer>
    </div>
  )
}

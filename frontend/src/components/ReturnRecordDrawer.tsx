import { useEffect, useState } from 'react'
import { Button, Descriptions, Drawer, Space, Table, Tag, Tooltip, message } from 'antd'
import { FullscreenExitOutlined, FullscreenOutlined, LinkOutlined } from '@ant-design/icons'
import { getReturnStatsDetail, type RRDetail } from '@/api/returnRejectStats'
import RagicRichText from './RagicRichText'

const OUTCOME_COLOR: Record<string, string> = {
  rejected: 'red', withdrawn: 'orange', approved: 'green', agreed: 'cyan', pending: 'gold', unknown: 'default',
}
const FORM_TYPE_LABEL: Record<string, string> = {
  purchase: '請購', claim: '請款', seal: '用印', payable: '應付憑單', memo: '簽呈', advance: '預支證明單', proposal: '行銷提案書',
}

interface Props {
  recordId: number | null
  onClose: () => void
}

/**
 * 退件統計單筆完整明細（與「退件明細」頁的 Drawer 相同內容）。
 * 寬度 480，可切換全畫面；標題列含狀態、表單名稱：識別碼與 Ragic 連結。
 */
export default function ReturnRecordDrawer({ recordId, onClose }: Props) {
  const [detail, setDetail] = useState<RRDetail | null>(null)
  const [full, setFull] = useState(false)

  useEffect(() => {
    if (recordId === null) return
    setDetail(null)
    getReturnStatsDetail(recordId)
      .then(r => setDetail(r.data))
      .catch(() => message.error('讀取明細失敗'))
  }, [recordId])

  const identifier = detail
    ? (detail.detail['行請編號'] || detail.detail['付款編號'] || detail.ragic_record_id)
    : ''

  return (
    <Drawer
      open={recordId !== null}
      width={full ? '100%' : 480}
      zIndex={1100}
      destroyOnClose
      onClose={() => { setFull(false); onClose() }}
      title={detail ? (
        <Space>
          <Tag color={OUTCOME_COLOR[detail.outcome]}>{detail.outcome_label}</Tag>
          <span>{`${detail.form_name}：${identifier}`}</span>
          {detail.ragic_url && (
            <a href={detail.ragic_url} target="_blank" rel="noopener noreferrer" style={{ color: '#4BA8E8' }}>
              <LinkOutlined /> 在 Ragic 查看
            </a>
          )}
          <Tooltip title={full ? '還原寬度' : '全畫面檢視'}>
            <Button size="small" type="text"
              icon={full ? <FullscreenExitOutlined /> : <FullscreenOutlined />}
              onClick={() => setFull(v => !v)} />
          </Tooltip>
        </Space>
      ) : '載入中…'}
    >
      {detail && (
        <>
          <Descriptions size="small" column={1} bordered style={{ marginBottom: 16 }}>
            <Descriptions.Item label="公司">{detail.company}</Descriptions.Item>
            <Descriptions.Item label="部門">{detail.dept}</Descriptions.Item>
            <Descriptions.Item label="表單類型">{FORM_TYPE_LABEL[detail.form_type] ?? detail.form_type}</Descriptions.Item>
            <Descriptions.Item label="申請人">{detail.applicant || '—'}</Descriptions.Item>
            <Descriptions.Item label="申請日期">{detail.apply_date || '—'}</Descriptions.Item>
            <Descriptions.Item label="金額">{detail.amount == null ? '—' : `$${detail.amount.toLocaleString()}`}</Descriptions.Item>
            <Descriptions.Item label="事由"><RagicRichText value={detail.detail['事由'] || detail.detail['說明'] || detail.purpose} /></Descriptions.Item>
            <Descriptions.Item label="送簽人">{detail.submitter || '—'}</Descriptions.Item>
            <Descriptions.Item label="下一位簽核人">{detail.next_approver || '—'}</Descriptions.Item>
            <Descriptions.Item label="Ragic 狀態">{detail.ragic_status || '—'}</Descriptions.Item>
            <Descriptions.Item label="判定依據">{detail.outcome_reason}</Descriptions.Item>
            <Descriptions.Item label="表單啟用狀態">
              {detail.source_active == null ? '—' : (
                <Tag color={detail.source_active ? 'green' : 'default'}>{detail.source_active ? '啟用' : '停用'}</Tag>
              )}
            </Descriptions.Item>
          </Descriptions>

          <div style={{ fontWeight: 600, marginBottom: 6 }}>簽核流程</div>
          <Table
            size="small"
            rowKey={s => `${s.step_no}-${s.role_field}`}
            pagination={false}
            dataSource={detail.steps}
            columns={[
              { title: '步驟', dataIndex: 'step_no', width: 50 },
              { title: '角色', dataIndex: 'role_field', width: 100 },
              { title: '簽核人', dataIndex: 'approver', width: 100,
                render: (v: string, s) => (s.inferred_last ? <span>{v}（推斷）</span> : v || '—') },
              { title: '簽署日期', dataIndex: 'sign_date', width: 100, render: (v: string | null) => v || '—' },
              { title: '回應／備註', dataIndex: 'remark', render: (v: string) => (v ? <RagicRichText value={v} /> : '—') },
            ]}
          />

          <div style={{ fontWeight: 600, margin: '16px 0 6px' }}>原始欄位</div>
          <Descriptions size="small" column={1} bordered>
            {Object.entries(detail.detail).map(([k, v]) => (
              <Descriptions.Item key={k} label={k}>
                {/說明|回應/.test(k) ? <RagicRichText value={v} /> : <span style={{ whiteSpace: 'pre-wrap' }}>{v}</span>}
              </Descriptions.Item>
            ))}
          </Descriptions>
        </>
      )}
    </Drawer>
  )
}

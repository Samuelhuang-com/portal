/**
 * 行動計劃
 * route: /action-plan
 *
 * 中文名稱：行動計劃　英文名稱：Action Plan　後端 router：action_plan.py
 * 對應 Excel：20261216_116年考核kpo 及行動計劃-更新各部門需求.xls，工作表「2027年資訊專案行動計劃」
 *
 * TAB：Dashboard（第 1）→ 行動計劃表（第 2，分部門編輯）→ 版本歷史（第 3）
 * 發布版本會產生新版本快照；有未儲存的修改時，發布前會先提醒。
 */
import { useCallback, useEffect, useState } from 'react'
import { Button, Modal, Segmented, Select, Space, Tag, Typography, message } from 'antd'
import { CloudUploadOutlined, DownloadOutlined } from '@ant-design/icons'
import { actionPlanApi, type ActionPlanVersion } from '@/api/actionPlan'
import ActionPlanDashboard from './Dashboard'
import PlanTable from './PlanTable'
import VersionHistory from './VersionHistory'

const { Title, Text } = Typography

type TabKey = 'dashboard' | 'table' | 'history'

export default function ActionPlanPage() {
  const currentYear = new Date().getFullYear()
  const [year, setYear] = useState<number>(2027)
  const [tab, setTab] = useState<TabKey>('dashboard')
  const [draft, setDraft] = useState<ActionPlanVersion | null>(null)
  const [versions, setVersions] = useState<ActionPlanVersion[]>([])
  const [dirty, setDirty] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)

  const reload = useCallback(() => {
    actionPlanApi.state(year)
      .then(s => { setDraft(s.draft); setVersions(s.published) })
      .catch(() => message.error('讀取行動計劃失敗'))
  }, [year])

  useEffect(() => { reload() }, [reload, refreshKey])

  const onDirtyChange = useCallback((d: boolean) => setDirty(d), [])

  const doPublish = () => {
    Modal.confirm({
      title: '發布新版本',
      content: '發布後會保存目前草稿的快照，成為新的版本。',
      okText: '發布',
      cancelText: '取消',
      onOk: async () => {
        const v = await actionPlanApi.publish(year, null)
        message.success(`已發布 v${v.version_no}`)
        setRefreshKey(k => k + 1)
      },
    })
  }

  const publish = () => {
    if (dirty) {
      Modal.warning({
        title: '有未儲存的修改',
        content: '請先在「行動計劃表」的編輯視窗按「儲存」，再發布版本。',
      })
      return
    }
    doPublish()
  }

  const exportCurrent = async () => {
    const target = versions[0] ?? draft
    if (!target) return
    const blob = await actionPlanApi.exportExcel(target.id)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `行動計劃_${year}_${target.version_no ? `v${target.version_no}` : '草稿'}.xlsx`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div style={{ padding: 24, background: '#f0f4f8', minHeight: '100%' }}>
      <Space style={{ width: '100%', justifyContent: 'space-between', marginBottom: 16 }} wrap>
        <Space align="baseline">
          <Title level={3} style={{ margin: 0, color: '#1B3A5C' }}>行動計劃</Title>
          <Select
            value={year}
            onChange={setYear}
            style={{ width: 110 }}
            options={[currentYear - 1, currentYear, currentYear + 1, 2027]
              .filter((y, i, arr) => arr.indexOf(y) === i)
              .map(y => ({ value: y, label: `${y} 年度` }))}
          />
          {draft && <Tag color="#4BA8E8">草稿 · 基於 {draft.based_on_version_id ? '已發布版本' : '無'}</Tag>}
          {dirty && <Tag color="#e67e22">有未儲存修改</Tag>}
        </Space>
        <Space>
          <Button icon={<DownloadOutlined />} onClick={exportCurrent} disabled={!versions.length && !draft}>匯出 Excel</Button>
          <Button type="primary" icon={<CloudUploadOutlined />} onClick={publish} style={{ background: '#1B3A5C' }}>
            發布版本
          </Button>
        </Space>
      </Space>

      <Segmented<TabKey>
        value={tab}
        onChange={setTab}
        options={[
          { value: 'dashboard', label: 'Dashboard' },
          { value: 'table', label: '行動計劃表' },
          { value: 'history', label: '版本歷史' },
        ]}
        style={{ marginBottom: 16 }}
      />

      {tab === 'dashboard' && (
        <ActionPlanDashboard year={year} key={`dash-${refreshKey}`} />
      )}
      {tab === 'table' && (
        <PlanTable year={year} onDirtyChange={onDirtyChange} key={`table-${year}-${refreshKey}`} />
      )}
      {tab === 'history' && (
        <VersionHistory year={year} versions={versions} onCopied={() => { setTab('table'); setRefreshKey(k => k + 1) }} />
      )}

      <Text type="secondary" style={{ display: 'block', marginTop: 12 }}>
        草稿可反覆儲存；按「發布版本」才會成為版本快照。
      </Text>
    </div>
  )
}

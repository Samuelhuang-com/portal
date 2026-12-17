/**
 * 版本歷史：列出已發布版本，可選取任一版本檢視，或複製為新草稿（再發布即成新版本）。
 */
import { useEffect, useState } from 'react'
import { Button, Card, Popconfirm, Space, Table, Tag, Typography, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { actionPlanApi, type ActionPlanVersion, type ChangeLogRow } from '@/api/actionPlan'

const { Text } = Typography

export default function VersionHistory({
  year,
  versions,
  onCopied,
}: {
  year: number
  versions: ActionPlanVersion[]
  onCopied: () => void
}) {
  const [selected, setSelected] = useState<number | null>(null)
  const [changes, setChanges] = useState<ChangeLogRow[]>([])

  useEffect(() => {
    if (selected == null && versions[0]) setSelected(versions[0].id)
  }, [versions, selected])

  useEffect(() => {
    if (selected == null) return
    actionPlanApi.versionChanges(selected).then(setChanges).catch(() => setChanges([]))
  }, [selected])

  const copy = async (v: ActionPlanVersion) => {
    try {
      await actionPlanApi.copyToDraft(year, v.id)
      message.success(`已將 v${v.version_no} 複製為草稿，請到「行動計劃表」確認後再發布`)
      onCopied()
    } catch (e: any) {
      message.error(e?.response?.data?.detail ?? '複製失敗')
    }
  }

  const exportVersion = async (v: ActionPlanVersion) => {
    const blob = await actionPlanApi.exportExcel(v.id)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `行動計劃_${year}_v${v.version_no}.xlsx`
    a.click()
    URL.revokeObjectURL(url)
  }

  const versionCols: ColumnsType<ActionPlanVersion> = [
    { title: '版本', dataIndex: 'version_no', width: 90, render: (n: number) => <Tag color="#1B3A5C">v{n}</Tag> },
    { title: '發布人', dataIndex: 'published_by', width: 120 },
    { title: '發布時間', dataIndex: 'published_at', width: 180, render: (t: string | null) => (t ? t.replace('T', ' ').slice(0, 16) : '') },
    { title: '備註', dataIndex: 'note', ellipsis: true },
    {
      title: '操作', key: 'op', width: 240,
      render: (_: unknown, v) => (
        <Space>
          <Button size="small" onClick={() => setSelected(v.id)}>檢視修改</Button>
          <Button size="small" onClick={() => exportVersion(v)}>匯出</Button>
          <Popconfirm title={`將 v${v.version_no} 複製為新草稿？（會覆蓋目前草稿）`} onConfirm={() => copy(v)}>
            <Button size="small" type="primary" style={{ background: '#4BA8E8', borderColor: '#4BA8E8' }}>複製成草稿</Button>
          </Popconfirm>
        </Space>
      ),
    },
  ]

  const changeCols: ColumnsType<ChangeLogRow> = [
    { title: '時間', dataIndex: 'at', width: 160, render: (t: string) => t.replace('T', ' ').slice(0, 16) },
    { title: '人員', dataIndex: 'by', width: 110 },
    { title: '部門', dataIndex: 'dept', width: 100 },
    { title: '項目', dataIndex: 'item_key', width: 90 },
    { title: '欄位', dataIndex: 'field', width: 130 },
    { title: '舊值', dataIndex: 'old', ellipsis: true },
    { title: '新值', dataIndex: 'new', ellipsis: true },
  ]

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card style={{ borderRadius: 8 }}>
        <Table<ActionPlanVersion>
          rowKey="id"
          columns={versionCols}
          dataSource={versions}
          pagination={false}
          size="middle"
          rowClassName={(v) => (v.id === selected ? 'ant-table-row-selected' : '')}
        />
      </Card>
      <Card title={<Text strong>修改紀錄（{selected ? `版本 id ${selected}` : '未選取'}）</Text>} style={{ borderRadius: 8 }}>
        <Table<ChangeLogRow>
          rowKey="id"
          columns={changeCols}
          dataSource={changes}
          pagination={{ pageSize: 20 }}
          size="small"
          scroll={{ x: 900 }}
        />
      </Card>
    </Space>
  )
}

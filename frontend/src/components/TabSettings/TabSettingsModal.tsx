/**
 * 「編輯頁簽」對話框（共用，2026-12-22 由戰情 KPI 的 TabSettingsModal 抽出；新增「調整順序」）
 *
 * ★ 共用聲明：戰情 KPI 與集團決策 Dashboard 共用本元件，改一處兩邊同步。
 *
 * 每個頁簽三項設定：① 順序（上移／下移，或「恢復預設順序」）② 頁簽名稱（留空＝預設名稱）③ 顯示／隱藏。
 * 儲存由呼叫端提供 onSave（各模組各自的 API 與權限）。
 */
import React, { useEffect, useState } from 'react'
import { Button, Input, Modal, Space, Switch, Table, Typography, message } from 'antd'
import { ArrowDownOutlined, ArrowUpOutlined } from '@ant-design/icons'

import { orderAll, type TabConfig, type TabConfigBody, type TabDef } from './tabConfig'

const { Text } = Typography
const LABEL_MAX = 30

interface Props {
  open: boolean
  onClose: () => void
  title?: string
  /** 已依權限過濾後的頁簽（預設順序即此陣列順序） */
  defs: TabDef[]
  /** 沒有紀錄時採用的隱藏清單 */
  defaultHidden: string[]
  config: TabConfig | null
  onSave: (body: TabConfigBody) => Promise<TabConfig>
  onSaved: (c: TabConfig) => void
  getContainer?: () => HTMLElement
}

export default function TabSettingsModal({
  open, onClose, title = '編輯頁簽', defs, defaultHidden, config, onSave, onSaved, getContainer,
}: Props) {
  const [labels, setLabels] = useState<Record<string, string>>({})
  const [hidden, setHidden] = useState<string[]>([])
  const [order, setOrder] = useState<string[]>([])
  const [saving, setSaving] = useState(false)

  // 每次開啟時以目前的設定重新載入草稿
  useEffect(() => {
    if (!open) return
    setLabels({ ...(config?.labels ?? {}) })
    setHidden([...(config?.hidden ?? defaultHidden)])
    setOrder(orderAll(defs.map(d => d.key), config))
    // defs 為每次 render 新建的陣列，只在開啟與設定變動時載入
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, config])

  const byKey = new Map(defs.map(d => [d.key, d] as const))
  const rows = order.map(k => byKey.get(k)).filter((d): d is TabDef => !!d)

  const toggle = (key: string, show: boolean) =>
    setHidden(h => (show ? h.filter(k => k !== key) : [...new Set([...h, key])]))

  const move = (key: string, dir: -1 | 1) => setOrder(o => {
    const i = o.indexOf(key)
    const j = i + dir
    if (i < 0 || j < 0 || j >= o.length) return o
    const next = [...o]
    ;[next[i], next[j]] = [next[j], next[i]]
    return next
  })

  const resetOrder = () => setOrder(defs.map(d => d.key))

  const resetDefaults = () => {
    setLabels({})
    setHidden([...defaultHidden])
    resetOrder()
  }

  const save = async () => {
    setSaving(true)
    try {
      const payloadLabels: Record<string, string | null> = {}
      for (const t of defs) payloadLabels[t.key] = (labels[t.key] ?? '').trim() || null
      const saved = await onSave({ labels: payloadLabels, hidden, order: order.filter(k => byKey.has(k)) })
      onSaved(saved)
      message.success('已儲存頁簽設定')
      onClose()
    } catch (e: any) {
      message.error(e?.response?.data?.detail ?? '儲存失敗')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open={open}
      title={title}
      onCancel={onClose}
      width={800}
      getContainer={getContainer}
      destroyOnClose
      footer={
        <Space style={{ width: '100%', justifyContent: 'space-between' }}>
          <Button onClick={resetDefaults}>全部還原預設</Button>
          <Space>
            <Button onClick={onClose}>取消</Button>
            <Button type="primary" loading={saving} onClick={save}>儲存</Button>
          </Space>
        </Space>
      }
    >
      <Space style={{ width: '100%', justifyContent: 'space-between' }}>
        <Text type="secondary" style={{ fontSize: 12 }}>
          順序：用上移／下移調整，儲存後頁籤列依此排列。名稱留空＝使用預設名稱。關閉「顯示」的頁簽會隱藏（不刪除功能，之後可重新開啟）。至少要保留一個頁簽。
        </Text>
        <Button size="small" onClick={resetOrder}>恢復預設順序</Button>
      </Space>
      <Table<TabDef>
        style={{ marginTop: 10 }}
        size="small"
        pagination={false}
        rowKey="key"
        dataSource={rows}
        columns={[
          {
            title: '順序',
            key: 'order',
            width: 96,
            align: 'center' as const,
            render: (_: unknown, t: TabDef) => {
              const i = order.indexOf(t.key)
              return (
                <Space size={4}>
                  <Button size="small" icon={<ArrowUpOutlined />} disabled={i <= 0} onClick={() => move(t.key, -1)} aria-label="上移" />
                  <Button size="small" icon={<ArrowDownOutlined />} disabled={i < 0 || i >= order.length - 1} onClick={() => move(t.key, 1)} aria-label="下移" />
                </Space>
              )
            },
          },
          { title: '預設名稱', dataIndex: 'defaultLabel', width: 150 },
          {
            title: '頁簽名稱',
            key: 'label',
            render: (_: unknown, t: TabDef) => (
              <Input
                size="small"
                maxLength={LABEL_MAX}
                placeholder={t.defaultLabel}
                value={labels[t.key] ?? ''}
                onChange={e => setLabels(l => ({ ...l, [t.key]: e.target.value }))}
              />
            ),
          },
          {
            title: '顯示',
            key: 'show',
            width: 90,
            align: 'center' as const,
            render: (_: unknown, t: TabDef) => (
              <Switch size="small" checked={!hidden.includes(t.key)} onChange={v => toggle(t.key, v)} />
            ),
          },
        ]}
      />
    </Modal>
  )
}

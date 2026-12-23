/**
 * 「編輯頁簽」對話框（共用，2026-12-22 由戰情 KPI 的 TabSettingsModal 抽出；順序以滑鼠拖曳調整）
 *
 * ★ 共用聲明：戰情 KPI 與集團決策 Dashboard 共用本元件，改一處兩邊同步。
 *
 * 每個頁簽三項設定：① 順序（整列拖曳，把手為 HolderOutlined）② 頁簽名稱（留空＝預設名稱）③ 顯示／隱藏。
 * 拖曳使用專案既有的 @dnd-kit（與 Settings/MenuConfig 同一套寫法）。儲存由呼叫端提供 onSave。
 */
import React, { useEffect, useState } from 'react'
import { Button, Input, Modal, Space, Switch, Typography, message } from 'antd'
import { HolderOutlined } from '@ant-design/icons'
import {
  DndContext, closestCenter, PointerSensor, useSensor, useSensors, type DragEndEvent,
} from '@dnd-kit/core'
import { SortableContext, arrayMove, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'

import { orderAll, type TabConfig, type TabConfigBody, type TabDef } from './tabConfig'

const { Text } = Typography
const LABEL_MAX = 30
const GRID = '28px 140px 1fr 70px'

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
  /** 頁簽以外的功能開關（選填；預設關閉） */
  options?: { key: string; label: string }[]
  getContainer?: () => HTMLElement
}

interface RowProps {
  t: TabDef
  label: string
  shown: boolean
  onLabel: (v: string) => void
  onShow: (v: boolean) => void
}

/** 單列：整列可拖曳；名稱輸入與顯示開關攔截指標事件，避免編輯時誤觸拖曳 */
function SortableTabRow({ t, label, shown, onLabel, onShow }: RowProps) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging, isOver } = useSortable({ id: t.key })
  const highlight = isOver && !isDragging
  return (
    <div
      ref={setNodeRef}
      {...attributes}
      {...listeners}
      style={{
        transform: CSS.Transform.toString(transform),
        transition,
        display: 'grid',
        gridTemplateColumns: GRID,
        alignItems: 'center',
        gap: 8,
        padding: '6px 8px',
        marginBottom: 4,
        borderRadius: 6,
        background: highlight ? '#eff6ff' : '#fff',
        border: `1px solid ${highlight ? '#4BA8E8' : '#e5e7eb'}`,
        boxShadow: highlight ? '0 0 0 2px #4BA8E833' : undefined,
        opacity: isDragging ? 0.5 : 1,
        cursor: 'grab',
        touchAction: 'none',
        userSelect: 'none',
      }}
    >
      <HolderOutlined style={{ color: '#9ca3af', fontSize: 16 }} />
      <Text>{t.defaultLabel}</Text>
      <div onPointerDown={e => e.stopPropagation()} style={{ cursor: 'auto' }}>
        <Input
          size="small"
          maxLength={LABEL_MAX}
          placeholder={t.defaultLabel}
          value={label}
          onChange={e => onLabel(e.target.value)}
        />
      </div>
      <div onPointerDown={e => e.stopPropagation()} style={{ textAlign: 'center', cursor: 'auto' }}>
        <Switch size="small" checked={shown} onChange={onShow} />
      </div>
    </div>
  )
}

export default function TabSettingsModal({
  open, onClose, title = '編輯頁簽', defs, defaultHidden, config, onSave, onSaved, getContainer, options,
}: Props) {
  const [labels, setLabels] = useState<Record<string, string>>({})
  const [hidden, setHidden] = useState<string[]>([])
  const [order, setOrder] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const [opts, setOpts] = useState<Record<string, boolean>>({})

  // 滑鼠移動 6px 才開始拖曳，單純點擊不會誤觸
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }))

  // 每次開啟時以目前的設定重新載入草稿
  useEffect(() => {
    if (!open) return
    setLabels({ ...(config?.labels ?? {}) })
    setHidden([...(config?.hidden ?? defaultHidden)])
    setOrder(orderAll(defs.map(d => d.key), config))
    setOpts({ ...(config?.options ?? {}) })
    // defs 為每次 render 新建的陣列，只在開啟與設定變動時載入
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, config])

  const byKey = new Map(defs.map(d => [d.key, d] as const))
  const rows = order.map(k => byKey.get(k)).filter((d): d is TabDef => !!d)

  const toggle = (key: string, show: boolean) =>
    setHidden(h => (show ? h.filter(k => k !== key) : [...new Set([...h, key])]))

  const handleDragEnd = (e: DragEndEvent) => {
    const { active, over } = e
    if (!over || active.id === over.id) return
    setOrder(o => arrayMove(o, o.indexOf(String(active.id)), o.indexOf(String(over.id))))
  }

  const resetOrder = () => setOrder(defs.map(d => d.key))

  const resetDefaults = () => {
    setLabels({})
    setHidden([...defaultHidden])
    resetOrder()
    setOpts({})
  }

  const save = async () => {
    setSaving(true)
    try {
      const payloadLabels: Record<string, string | null> = {}
      for (const t of defs) payloadLabels[t.key] = (labels[t.key] ?? '').trim() || null
      const saved = await onSave({ labels: payloadLabels, hidden, order: order.filter(k => byKey.has(k)), ...(options ? { options: opts } : {}) })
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
          拖曳左側把手調整順序，儲存後頁籤列依此排列。名稱留空＝使用預設名稱。關閉「顯示」的頁簽會隱藏（不刪除功能，之後可重新開啟）。至少要保留一個頁簽。
        </Text>
        <Button size="small" onClick={resetOrder}>恢復預設順序</Button>
      </Space>

      <div style={{ display: 'grid', gridTemplateColumns: GRID, gap: 8, padding: '0 8px', marginTop: 10, fontSize: 12, color: '#6b7280' }}>
        <span />
        <span>預設名稱</span>
        <span>頁簽名稱</span>
        <span style={{ textAlign: 'center' }}>顯示</span>
      </div>
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={handleDragEnd}>
        <SortableContext items={order} strategy={verticalListSortingStrategy}>
          {rows.map(t => (
            <SortableTabRow
              key={t.key}
              t={t}
              label={labels[t.key] ?? ''}
              shown={!hidden.includes(t.key)}
              onLabel={v => setLabels(l => ({ ...l, [t.key]: v }))}
              onShow={v => toggle(t.key, v)}
            />
          ))}
        </SortableContext>
      </DndContext>
      {options && options.length > 0 && (
        <div style={{ marginTop: 14, borderTop: '1px solid #e5e7eb', paddingTop: 10 }}>
          <Text strong>功能開關</Text>
          {options.map(o => (
            <div key={o.key} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '6px 8px' }}>
              <Text>{o.label}</Text>
              <Switch size="small" checked={opts[o.key] === true} onChange={v => setOpts(s => ({ ...s, [o.key]: v }))} />
            </div>
          ))}
        </div>
      )}
    </Modal>
  )
}

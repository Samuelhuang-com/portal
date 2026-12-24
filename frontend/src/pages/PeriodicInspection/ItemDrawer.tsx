/**
 * 週期巡檢 — 子項明細 Drawer（CLAUDE.md §7：寬 480px，有附圖時 640px；Ragic 連結在標題列）
 */
import { useEffect, useState } from 'react'
import { Descriptions, Drawer, Image, Space, Spin, Tag, Typography, message } from 'antd'
import { LinkOutlined } from '@ant-design/icons'
import {
  fetchPeriodicInspImages, fetchPeriodicInspItem,
  type PeriodicInspImage, type PeriodicInspItemDetail, type PeriodicInspSite,
} from '@/api/periodicInspection'
import { RESULT_COLOR, SITE_CONFIG, STATUS_COLOR } from './constants'

const { Text } = Typography
const LABEL_STYLE = { width: 120, background: '#f5f7fa', fontWeight: 500 }

interface Props {
  site:    PeriodicInspSite
  itemId:  string | null
  onClose: () => void
}

export default function ItemDrawer({ site, itemId, onClose }: Props) {
  const [item,   setItem]   = useState<PeriodicInspItemDetail | null>(null)
  const [images, setImages] = useState<PeriodicInspImage[]>([])

  useEffect(() => {
    setItem(null)
    setImages([])
    if (!itemId) return
    let alive = true
    fetchPeriodicInspItem(site, itemId)
      .then((d) => { if (alive) setItem(d) })
      .catch(() => { if (alive) { message.error('載入項目明細失敗'); onClose() } })
    fetchPeriodicInspImages(site, itemId)
      .then((d) => { if (alive) setImages(d) })
      .catch(() => { if (alive) message.warning('附圖載入失敗') })
    return () => { alive = false }
    // onClose 由父層每次 render 重建，不列入相依，避免重複載入
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [site, itemId])

  return (
    <Drawer
      open={!!itemId}
      onClose={onClose}
      width={images.length > 0 ? 640 : 480}
      title={
        <Space size={8} wrap>
          <Tag color="#1B3A5C">{item?.group_label ?? '載入中'}</Tag>
          <span style={{ fontWeight: 600 }}>{SITE_CONFIG[site].title}：{item?.child_item ?? ''}</span>
          {item?.ragic_url && (
            <a href={item.ragic_url} target="_blank" rel="noreferrer" style={{ color: '#4BA8E8', fontSize: 12 }}>
              <LinkOutlined /> 在 Ragic 查看
            </a>
          )}
        </Space>
      }
    >
      {!item ? <Spin /> : (
        <>
          <Descriptions column={1} size="small" bordered labelStyle={LABEL_STYLE} style={{ marginBottom: 16 }}>
            <Descriptions.Item label="狀態"><Tag color={STATUS_COLOR[item.status]}>{item.status_label}</Tag></Descriptions.Item>
            <Descriptions.Item label="巡檢人員">{item.inspector_name || '—'}</Descriptions.Item>
            <Descriptions.Item label="實際工時">{item.actual_minutes > 0 ? `${item.actual_minutes} 分鐘` : '—'}</Descriptions.Item>
          </Descriptions>

          <Text strong style={{ display: 'block', marginBottom: 8 }}>項目明細</Text>
          <Descriptions column={1} size="small" bordered labelStyle={LABEL_STYLE} style={{ marginBottom: 16 }}>
            {Object.entries(item.detail).map(([k, v]) => (
              <Descriptions.Item key={k} label={k}>
                {k === '運轉狀況(結果)' && v
                  ? <Tag color={RESULT_COLOR[item.result_status]}>{v}</Tag>
                  : <span style={{ whiteSpace: 'pre-wrap' }}>{v || '—'}</span>}
              </Descriptions.Item>
            ))}
          </Descriptions>

          <Text strong style={{ display: 'block', marginBottom: 8 }}>巡檢記錄（{item.worklogs.length} 筆）</Text>
          {item.worklogs.length === 0 && <Text type="secondary">尚無巡檢記錄</Text>}
          {item.worklogs.map((w) => (
            <Descriptions key={w.ragic_id} column={1} size="small" bordered labelStyle={LABEL_STYLE} style={{ marginBottom: 8 }}>
              <Descriptions.Item label="時間開始">{w.start_time || '—'}</Descriptions.Item>
              <Descriptions.Item label="時間結束">{w.end_time || '—'}</Descriptions.Item>
              <Descriptions.Item label="巡檢人員">{w.staff_name || '—'}</Descriptions.Item>
              <Descriptions.Item label="巡檢記錄"><span style={{ whiteSpace: 'pre-wrap' }}>{w.record_note || '—'}</span></Descriptions.Item>
            </Descriptions>
          ))}

          {images.length > 0 && (
            <>
              <Text strong style={{ display: 'block', margin: '16px 0 8px' }}>附圖（{images.length} 張）</Text>
              <Image.PreviewGroup>
                <Space wrap>
                  {images.map((img) => (
                    <Image key={img.url} src={img.url} alt={img.filename} width={120} height={120} style={{ objectFit: 'cover' }} />
                  ))}
                </Space>
              </Image.PreviewGroup>
            </>
          )}
        </>
      )}
    </Drawer>
  )
}

/** 線上需求單：清單、明細與表單共用 */
import { useEffect, useState } from 'react'
import { Button, Image, Space, Spin, Typography, message } from 'antd'
import {
  BarChartOutlined, DeleteOutlined, DownloadOutlined, FileOutlined, LineChartOutlined,
  NumberOutlined, PieChartOutlined, TableOutlined, AlignLeftOutlined,
} from '@ant-design/icons'
import { requirementRequestsApi, type ChartType, type RequestFile } from '@/api/requirementRequests'

export const CHART_OPTIONS: { type: ChartType; label: string; hint: string; icon: React.ReactNode }[] = [
  { type: 'number', label: '大數字',     hint: '只要一個數字',       icon: <NumberOutlined /> },
  { type: 'bar',    label: '長條圖',     hint: '比誰多誰少',         icon: <BarChartOutlined /> },
  { type: 'line',   label: '折線圖',     hint: '看隨時間變好或變壞', icon: <LineChartOutlined /> },
  { type: 'pie',    label: '圓餅圖',     hint: '看各占幾成（5 類內）', icon: <PieChartOutlined /> },
  { type: 'stack',  label: '堆疊長條圖', hint: '總量和裡面的組成',   icon: <AlignLeftOutlined /> },
  { type: 'table',  label: '表格',       hint: '要逐筆查、匯出',     icon: <TableOutlined /> },
]

export const chartLabel = (t: ChartType) => CHART_OPTIONS.find((c) => c.type === t)?.label ?? t

export const STATUS_COLOR: Record<string, string> = {
  待評估: 'gold', 進行中: 'blue', 已完成: 'green', 退回: 'red',
}

export const errorText = (e: unknown, fallback: string): string => {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg).replace(/^Value error, /, '')
  return fallback
}

export const fileSize = (n: number) =>
  n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`

/** 附件需帶登入 token 下載，不能直接用網址當 <img src> */
function ServerImage({ requestId, file }: { requestId: number; file: RequestFile }) {
  const [url, setUrl] = useState('')
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let alive = true
    let made = ''
    requirementRequestsApi.fileBlob(requestId, file.id)
      .then((blob) => { if (alive) { made = URL.createObjectURL(blob); setUrl(made) } })
      .catch(() => { if (alive) setFailed(true) })
    return () => { alive = false; if (made) URL.revokeObjectURL(made) }
  }, [requestId, file.id])
  if (failed) return <Typography.Text type="danger">圖片載入失敗</Typography.Text>
  if (!url) return <Spin />
  return <Image src={url} alt={file.name} width={120} height={90} style={{ objectFit: 'cover' }} />
}

async function download(requestId: number, file: RequestFile) {
  try {
    const url = URL.createObjectURL(await requirementRequestsApi.fileBlob(requestId, file.id))
    const a = document.createElement('a')
    a.href = url
    a.download = file.name
    a.click()
    URL.revokeObjectURL(url)
  } catch {
    message.error('下載失敗')
  }
}

export function ServerFiles({ requestId, files, onRemove }: {
  requestId: number
  files: RequestFile[]
  onRemove?: (file: RequestFile) => void
}) {
  if (!files.length) return <Typography.Text type="secondary">沒有附件</Typography.Text>
  return (
    <Image.PreviewGroup>
      <Space wrap align="start">
        {files.map((f) => (
          <div key={f.id} style={{ width: 130, textAlign: 'center' }}>
            {f.is_image
              ? <ServerImage requestId={requestId} file={f} />
              : <FileOutlined style={{ fontSize: 40, color: '#4BA8E8', height: 90, lineHeight: '90px' }} />}
            <Typography.Text ellipsis={{ tooltip: f.name }} style={{ display: 'block', fontSize: 12 }}>
              {f.name}
            </Typography.Text>
            <Button size="small" type="link" icon={<DownloadOutlined />} onClick={() => download(requestId, f)}>
              {fileSize(f.size)}
            </Button>
            {onRemove && (
              <Button size="small" type="link" danger icon={<DeleteOutlined />} onClick={() => onRemove(f)} />
            )}
          </div>
        ))}
      </Space>
    </Image.PreviewGroup>
  )
}

/**
 * 合約 / 請款附件的縮圖與檔名連結。
 * 下載端點需要 JWT，<a href> / <img src> 不會帶 Authorization header，
 * 所以一律先用 fetch 取得 Blob 再顯示或開啟。
 */
import { useEffect, useState } from 'react'
import { Image, Spin } from 'antd'
import { fetchBlob, openFile } from '@/api/downloadFile'

export function AttachmentThumb({ url, size }: { url: string; size: number }) {
  const [src, setSrc] = useState<string>()

  useEffect(() => {
    let objectUrl: string | undefined
    let cancelled = false
    fetchBlob(url)
      .then(({ blob }) => {
        if (cancelled) return
        objectUrl = URL.createObjectURL(blob)
        setSrc(objectUrl)
      })
      .catch(() => { /* 縮圖載入失敗時維持 Spin，點檔名會顯示錯誤訊息 */ })
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [url])

  if (!src) return <Spin size="small" style={{ width: size, flexShrink: 0 }} />
  return (
    <Image
      width={size} height={size} src={src}
      style={{ objectFit: 'cover', borderRadius: 4, flexShrink: 0 }}
      preview={{ src }}
    />
  )
}

export function AttachmentLink({ url, filename }: { url: string; filename: string }) {
  return (
    <a
      onClick={() => openFile(url, filename)}
      style={{ color: '#1B3A5C', fontSize: 13, fontWeight: 500, cursor: 'pointer' }}
      title={filename}
    >
      {filename}
    </a>
  )
}

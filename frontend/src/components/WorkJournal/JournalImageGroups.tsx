/**
 * 工作日誌附圖依人員分組顯示（2026-12-17）。
 * 圖片來源 Ragic 保養記錄子表每列的「照片上傳」，person 為該列保養人員；
 * 無人員的圖（頂層「圖片上傳」）歸到「未分人員」。全部圖片共用一個 PreviewGroup，可左右切換。
 */
import React from 'react'
import { Image } from 'antd'
import type { CaseImageItem } from '../../api/workJournal'

export function groupImagesByPerson(images: CaseImageItem[]): { person: string; items: CaseImageItem[] }[] {
  const order: string[] = []
  const map = new Map<string, CaseImageItem[]>()
  for (const img of images) {
    const key = img.person || ''
    if (!map.has(key)) { map.set(key, []); order.push(key) }
    map.get(key)!.push(img)
  }
  // 有人員的排前面，「未分人員」放最後
  return order
    .sort((a, b) => (a === '' ? 1 : 0) - (b === '' ? 1 : 0))
    .map(person => ({ person, items: map.get(person)! }))
}

interface Props {
  images: CaseImageItem[]
  getContainer?: () => HTMLElement
}

export default function JournalImageGroups({ images, getContainer }: Props) {
  const groups = groupImagesByPerson(images)
  const showHeaders = groups.some(g => g.person !== '')
  return (
    <Image.PreviewGroup preview={getContainer ? { getContainer } : undefined}>
      {groups.map(g => (
        <div key={g.person || '__none'} style={{ marginBottom: 10 }}>
          {showHeaders && (
            <div style={{ fontSize: 13, color: '#555', marginBottom: 6 }}>
              {g.person || '未分人員'}（{g.items.length}）
            </div>
          )}
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
            {g.items.map((img, i) => (
              <Image
                key={`${g.person}-${i}`}
                src={img.url}
                alt={img.filename || `圖片 ${i + 1}`}
                width={120}
                height={90}
                style={{ objectFit: 'cover', borderRadius: 4, border: '1px solid #e8e8e8', cursor: 'pointer' }}
              />
            ))}
          </div>
        </div>
      ))}
    </Image.PreviewGroup>
  )
}

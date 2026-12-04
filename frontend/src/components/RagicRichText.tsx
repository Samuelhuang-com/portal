import { useMemo } from 'react'

/**
 * Ragic 富文字顯示（退件統計 Drawer：說明、回應、事由）
 * - 先把 BBCode（[img]、[table]、[size=…]、[bgcolor=…]、[br] 等）轉成 HTML
 * - 再依白名單清理（只留排版標籤、表格、圖片與 https 連結；移除 script、事件屬性與非 http 網址）
 */

const SAFE_VALUE = /^[#\w\s.,%()-]+$/
const SAFE_CSS_PROPS = [
  'color', 'background-color', 'font-size', 'font-weight', 'font-style', 'text-decoration',
  'text-align', 'vertical-align', 'width', 'border', 'padding',
]

function attr(v: string): string {
  return v.replace(/"/g, '%22').replace(/</g, '%3C').replace(/>/g, '%3E')
}

/** BBCode／HTML 混合 → 近似 HTML（未清理） */
export function ragicToHtml(raw: string | null | undefined): string {
  if (!raw) return ''
  let t = String(raw).replace(/\r\n/g, '\n')

  // 圖片與連結（先處理，避免內容被其他規則切壞）
  t = t.replace(/\[img(?:=(\d+)x(\d+))?\]([\s\S]*?)\[\/img\]/gi, (_m, w, h, url) =>
    `<img src="${attr(String(url).trim())}"${w ? ` width="${w}"` : ''}${h ? ` height="${h}"` : ''}>`)
  t = t.replace(/\[url=([^\]]+)\]([\s\S]*?)\[\/url\]/gi, (_m, href, text) =>
    `<a href="${attr(String(href).trim())}">${text}</a>`)
  t = t.replace(/\[url\]([\s\S]*?)\[\/url\]/gi, (_m, href) =>
    `<a href="${attr(String(href).trim())}">${href}</a>`)

  // 樣式型標籤（值只允許安全字元）
  t = t.replace(/\[size=([\w.%-]+)\]/gi, '<span style="font-size: $1">')
  t = t.replace(/\[color=([#\w]+)\]/gi, '<span style="color: $1">')
  t = t.replace(/\[bgcolor=([#\w]+)\]/gi, '<span style="background-color: $1">')
  t = t.replace(/\[\/(size|color|bgcolor)\]/gi, '</span>')

  // 結構與排版標籤
  t = t.replace(/\[(\/?)(b|i|u|s|strong|em|p|div|center|table|thead|tbody|tfoot|tr|td|th|ul|ol|li|blockquote)((?:\s+[a-zA-Z-]+=[^\]\s]+)*)\]/gi,
    (_m, slash, tag, attrs) => {
      const tg = tag.toLowerCase() === 'center' ? 'div' : tag.toLowerCase()
      if (slash) return `</${tg}>`
      const keep = (attrs || '').replace(/([a-zA-Z-]+)=([^\s]+)/g, (_x: string, k: string, v: string) =>
        /^(colspan|rowspan|style|align|bgcolor|width)$/i.test(k) ? ` ${k}="${attr(v)}"` : '')
      return `<${tg}${keep}>`
    })
  t = t.replace(/\[\*\]/g, '<li>')
  t = t.replace(/\[br\s*\/?\]/gi, '<br>')
  // 其餘未知 BBCode 標籤直接移除
  t = t.replace(/\[\/?[a-zA-Z][^\]\n]{0,40}\]/g, '')

  // 表格／清單結構前後的換行不轉成 <br>，避免表格內出現多餘空行
  t = t.replace(/\s*\n\s*(?=<\/?(table|thead|tbody|tfoot|tr|td|th|ul|ol|li)\b)/gi, '')
  t = t.replace(/(<\/?(table|thead|tbody|tfoot|tr|td|th|ul|ol|li)\b[^>]*>)\s*\n\s*/gi, '$1')
  return t.replace(/\n/g, '<br>')
}

const ALLOWED = new Set(['B', 'STRONG', 'I', 'EM', 'U', 'S', 'STRIKE', 'SPAN', 'FONT', 'BR', 'P', 'DIV',
  'UL', 'OL', 'LI', 'TABLE', 'THEAD', 'TBODY', 'TFOOT', 'TR', 'TD', 'TH', 'IMG', 'A', 'BLOCKQUOTE'])
const DROP = new Set(['SCRIPT', 'STYLE', 'IFRAME', 'OBJECT', 'EMBED', 'LINK', 'META', 'HEAD', 'TITLE',
  'NOSCRIPT', 'FORM', 'INPUT', 'BUTTON', 'TEXTAREA', 'SELECT'])
const ATTRS: Record<string, string[]> = {
  TD: ['colspan', 'rowspan', 'style', 'bgcolor', 'width', 'align'],
  TH: ['colspan', 'rowspan', 'style', 'bgcolor', 'width', 'align'],
  TR: ['style', 'bgcolor', 'align'],
  TABLE: ['style', 'width', 'border', 'cellpadding', 'cellspacing'],
  IMG: ['src', 'alt', 'width', 'height'],
  A: ['href'],
  FONT: ['color', 'size'],
  SPAN: ['style'], P: ['style'], DIV: ['style'], LI: ['style'], UL: ['style'], OL: ['style'],
}

const safeUrl = (v: string) => /^https?:\/\//i.test(v.trim())

function cleanStyle(v: string): string {
  return v.split(';')
    .map(d => d.split(':'))
    .filter(parts => parts.length >= 2)
    .map(([p, ...rest]) => [p.trim().toLowerCase(), rest.join(':').trim()])
    .filter(([p, val]) => SAFE_CSS_PROPS.includes(p) && SAFE_VALUE.test(val) && !/url|expression/i.test(val))
    .map(([p, val]) => `${p}: ${val}`)
    .join('; ')
}

function cleanNode(node: Node, doc: Document): Node | null {
  if (node.nodeType === Node.TEXT_NODE) return doc.createTextNode(node.textContent ?? '')
  if (node.nodeType !== Node.ELEMENT_NODE) return null
  const el = node as Element
  const tag = el.tagName.toUpperCase()
  if (DROP.has(tag)) return null
  const kids = Array.from(el.childNodes).map(c => cleanNode(c, doc)).filter((c): c is Node => !!c)
  if (!ALLOWED.has(tag)) {
    const frag = doc.createDocumentFragment()
    kids.forEach(k => frag.appendChild(k))
    return frag
  }
  const out = doc.createElement(tag.toLowerCase())
  for (const name of ATTRS[tag] ?? []) {
    const v = el.getAttribute(name)
    if (v == null) continue
    if (name === 'style') {
      const s = cleanStyle(v)
      if (s) out.setAttribute('style', s)
    } else if (name === 'src' || name === 'href') {
      if (safeUrl(v)) out.setAttribute(name, v.trim())
    } else if (/^(colspan|rowspan|border|cellpadding|cellspacing)$/.test(name)) {
      if (/^\d{1,3}$/.test(v)) out.setAttribute(name, v)
    } else if (name === 'width' || name === 'height') {
      if (/^\d{1,4}%?$/.test(v)) out.setAttribute(name, v)
    } else if (name === 'alt') {
      out.setAttribute('alt', v.slice(0, 200))
    } else if (SAFE_VALUE.test(v)) {
      out.setAttribute(name, v)
    }
  }
  if (tag === 'A') {
    out.setAttribute('target', '_blank')
    out.setAttribute('rel', 'noopener noreferrer')
  }
  kids.forEach(k => out.appendChild(k))
  return out
}

/** 轉成可安全放入 dangerouslySetInnerHTML 的 HTML */
export function ragicToSafeHtml(raw: string | null | undefined): string {
  const html = ragicToHtml(raw)
  if (!html.trim()) return ''
  const doc = new DOMParser().parseFromString(`<body>${html}</body>`, 'text/html')
  const box = doc.createElement('div')
  Array.from(doc.body.childNodes).forEach(c => {
    const n = cleanNode(c, doc)
    if (n) box.appendChild(n)
  })
  return box.innerHTML
}

const RAGIC_RICH_CSS = `
.ragic-rich img { max-width: 100%; height: auto; }
.ragic-rich table { border-collapse: collapse; max-width: 100%; }
.ragic-rich td, .ragic-rich th { border: 1px solid #d9d9d9; padding: 4px 6px; vertical-align: top; }
.ragic-rich ul, .ragic-rich ol { margin: 4px 0; padding-left: 20px; }
`

interface Props {
  value: string | null | undefined
}

export default function RagicRichText({ value }: Props) {
  const html = useMemo(() => ragicToSafeHtml(value), [value])
  if (!html) return <span>—</span>
  return (
    <div className="ragic-rich" style={{ lineHeight: 1.6, wordBreak: 'break-word' }}>
      <style>{RAGIC_RICH_CSS}</style>
      <div dangerouslySetInnerHTML={{ __html: html }} />
    </div>
  )
}

/**
 * 天氣圖示動畫版（自繪 SVG ＋ CSS，不載外部套件或影片）。
 * code 為中央氣象署天氣代碼（Wx_Icon）；不認得的代碼回傳 fallback（原本的氣象署圖示）。
 * 作業系統開啟「減少動態效果」時圖示靜止。
 */
import type { ReactElement, ReactNode } from 'react'

const range = (a: number, b: number) => Array.from({ length: b - a + 1 }, (_, i) => a + i)

interface Look { sun?: boolean; cloud?: boolean; rain?: boolean; bolt?: boolean; fog?: boolean; snow?: boolean; dark?: boolean }

const LOOKS: [number[], Look][] = [
  [[1], { sun: true }],
  [[2, 3], { sun: true, cloud: true }],
  [[4, 5, 6, 7], { cloud: true, dark: true }],
  [[8, 9, 10, 11, 12, 13, 14, 20, 29, 30, 31, 32, 38, 39], { cloud: true, rain: true, dark: true }],
  [[19], { sun: true, cloud: true, rain: true }],
  [[15, 16, 17, 18, 22, 33, 34, 35, 36, 41], { cloud: true, rain: true, bolt: true, dark: true }],
  [[21], { sun: true, cloud: true, rain: true, bolt: true }],
  [[24], { sun: true, fog: true }],
  [[25, 26], { sun: true, cloud: true, fog: true }],
  [[27, 28], { cloud: true, fog: true, dark: true }],
  [[23, 37, 42], { cloud: true, snow: true }],
]

const CSS = `
.wx-ic .wx-sun{transform-box:fill-box;transform-origin:center;animation:wx-spin 12s linear infinite}
.wx-ic .wx-cloud{animation:wx-drift 3.5s ease-in-out infinite alternate}
.wx-ic .wx-drop{animation:wx-fall 1.1s linear infinite}
.wx-ic .wx-flake{animation:wx-fall 2.4s linear infinite}
.wx-ic .wx-bolt{animation:wx-flash 2.2s linear infinite}
.wx-ic .wx-fog{animation:wx-drift 2.8s ease-in-out infinite alternate}
@keyframes wx-spin{to{transform:rotate(360deg)}}
@keyframes wx-drift{from{transform:translateX(-1.5px)}to{transform:translateX(1.5px)}}
@keyframes wx-fall{0%{transform:translateY(-2px);opacity:0}30%{opacity:1}100%{transform:translateY(5px);opacity:0}}
@keyframes wx-flash{0%,70%,80%,100%{opacity:.25}75%,85%{opacity:1}}
@media (prefers-reduced-motion:reduce){.wx-ic *{animation:none!important}}
`

const sunShape = (small: boolean): ReactNode => (
  <g transform={small ? 'translate(21 10) scale(.7)' : 'translate(16 16)'}>
    <g className="wx-sun">
      <circle r="6" fill="#FFC53D" />
      {range(0, 7).map(i => (
        <line key={i} x1="0" y1="-8.5" x2="0" y2="-12" stroke="#FFA940" strokeWidth="2" strokeLinecap="round" transform={`rotate(${i * 45})`} />
      ))}
    </g>
  </g>
)

interface Props { code: number; size: number; label?: string; fallback: ReactElement }

export default function WeatherIcon({ code, size, label = '', fallback }: Props) {
  const look = LOOKS.find(([codes]) => codes.includes(code))?.[1]
  if (!look) return fallback
  const wet = look.rain || look.snow || look.fog
  return (
    <svg className="wx-ic" width={size} height={size} viewBox="0 0 32 32" role={label ? 'img' : undefined} aria-label={label || undefined} aria-hidden={label ? undefined : true}>
      <style>{CSS}</style>
      {look.sun && sunShape(!!look.cloud || !!look.fog)}
      {look.cloud && (
        <g transform={wet ? 'translate(0 -3)' : undefined}>
          <path className="wx-cloud" fill={look.dark ? '#A6ADB8' : '#D0D7E2'} d="M9 25a6 6 0 0 1-.6-11.97A8 8 0 0 1 23.6 14.6 5.25 5.25 0 0 1 23 25Z" />
        </g>
      )}
      {look.rain && [10, 16, 22].map((x, i) => (
        <line key={x} className="wx-drop" style={{ animationDelay: `${i * 0.35}s` }} x1={x} y1="23" x2={x - 1} y2="26" stroke="#1890FF" strokeWidth="2" strokeLinecap="round" />
      ))}
      {look.snow && [10, 16, 22].map((x, i) => (
        <circle key={x} className="wx-flake" style={{ animationDelay: `${i * 0.8}s` }} cx={x} cy="25" r="1.6" fill="#69C0FF" />
      ))}
      {look.bolt && <path className="wx-bolt" d="M17 17l-4 7h3l-1.5 6 6-8.5h-3.2L19 17Z" fill="#FAAD14" />}
      {look.fog && [25, 29].map((y, i) => (
        <line key={y} className="wx-fog" style={{ animationDelay: `${i * 0.7}s` }} x1="7" y1={y} x2="25" y2={y} stroke="#BFBFBF" strokeWidth="2" strokeLinecap="round" />
      ))}
    </svg>
  )
}

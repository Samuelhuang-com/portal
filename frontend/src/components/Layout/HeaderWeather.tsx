/**
 * 表頭日期與臺北天氣（中央氣象署）：今日天氣 icon、溫度範圍、實測溫度、降雨機率；
 * 「預測」按鈕點擊後以表格顯示未來 5 天（一週預報）。
 * 資料由後端 /weather/taipei-today 提供（預報快取 30 分鐘、實測快取 1 小時）；失敗時只顯示日期。
 */
import { useEffect, useState } from 'react'
import { Button, Popover, Space, Table, Typography } from 'antd'
import { CloudOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import apiClient from '@/api/client'
import { getWeatherAnimation } from '@/config/siteConfig'
import WeatherIcon from './WeatherIcon'

const { Text } = Typography

interface DailyForecast {
  date: string
  weekday: string
  high: number
  low: number
  icon: number | null
}

interface TaipeiToday {
  available: boolean
  low?: number
  high?: number
  icon?: number
  pop?: number
  observed?: { temp: number; observed_at: string | null } | null
  daily?: DailyForecast[]
}

const ICON_URL = (code: number) =>
  `https://www.cwa.gov.tw/V8/assets/img/weather_icons/weathers/svg_icon/day/${String(code).padStart(2, '0')}.svg`

/** 「動畫開關」開啟時用自繪動畫圖示，關閉時用氣象署原圖示。 */
const weatherIcon = (code: number, size: number, label = '') => {
  const img = <img src={ICON_URL(code)} alt={label} width={size} height={size} />
  return getWeatherAnimation() ? <WeatherIcon code={code} size={size} label={label} fallback={img} /> : img
}

const forecastTable = (daily: DailyForecast[]) => (
  <Table<DailyForecast>
    size="small"
    pagination={false}
    rowKey="date"
    dataSource={daily}
    style={{ width: 300 }}
    columns={[
      { title: '日期', key: 'date', render: (_, d) => <Text>{d.date}（{d.weekday}）</Text> },
      {
        title: '天氣', key: 'icon', width: 56, align: 'center',
        render: (_, d) => (d.icon !== null ? weatherIcon(d.icon, 22) : null),
      },
      {
        title: '溫度', key: 'temp', width: 104, align: 'right',
        render: (_, d) => <Text style={{ fontVariantNumeric: 'tabular-nums' }}>{d.low}–{d.high}°C</Text>,
      },
    ]}
  />
)

export default function HeaderWeather() {
  const [w, setW] = useState<TaipeiToday | null>(null)
  const [today, setToday] = useState(dayjs())

  useEffect(() => {
    const load = () => apiClient.get<TaipeiToday>('/weather/taipei-today').then(r => setW(r.data)).catch(() => setW(null))
    load()
    const reload = window.setInterval(load, 30 * 60 * 1000)
    const tick = window.setInterval(() => setToday(dayjs()), 60 * 1000)
    return () => { window.clearInterval(reload); window.clearInterval(tick) }
  }, [])

  return (
    <Space size={14} align="center" style={{ whiteSpace: 'nowrap', marginLeft: 'auto', marginRight: 16 }}>
      <Text strong style={{ fontSize: 15, fontVariantNumeric: 'tabular-nums' }}>{today.format('YYYY/MM/DD')}</Text>
      {w?.available && w.icon !== undefined && (
        <Space size={6} align="center">
          {weatherIcon(w.icon, 24, '臺北今日天氣')}
          <Text style={{ fontSize: 12, fontVariantNumeric: 'tabular-nums' }}>{w.low}–{w.high}°C</Text>
          {w.observed && (
            <Text strong title={w.observed.observed_at ? `實測時間 ${w.observed.observed_at}` : '實測'} style={{ fontSize: 12, fontVariantNumeric: 'tabular-nums' }}>
              實測 {w.observed.temp.toFixed(1)}°C
            </Text>
          )}
          {w.pop !== undefined && <Text type="secondary" style={{ fontSize: 10 }}>降雨 {w.pop}%</Text>}
        </Space>
      )}
      {w?.daily && w.daily.length > 0 && (
        <Popover trigger="click" placement="bottomLeft" title="未來 5 天預測" content={forecastTable(w.daily)}>
          <Button type="text" size="small" icon={<CloudOutlined />}>預測</Button>
        </Popover>
      )}
    </Space>
  )
}

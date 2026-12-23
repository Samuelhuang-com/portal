/**
 * 技術教學（系統設定 → 技術教學）
 * 路由：/settings/tech-tutorial、/settings/tech-tutorial/:lessonId
 * 僅系統管理員。進度只存在這台電腦的瀏覽器（localStorage），不寫資料庫。
 */
import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import {
  Alert, Button, Card, Checkbox, Col, Progress, Row, Space, Tabs, Tag, Typography,
} from 'antd'
import { ArrowLeftOutlined, ArrowRightOutlined, ReadOutlined } from '@ant-design/icons'
import { LESSONS, Lesson, TRACKS } from './lessons'

const { Title, Text, Paragraph } = Typography

const BASE = '/settings/tech-tutorial'
const STORE_KEY = 'tech_tutorial_progress'
const PRIMARY = '#1B3A5C'
const ACCENT = '#4BA8E8'

/** { 課號: 已勾選的步驟序號 } */
type Progressed = Record<string, number[]>

const ORDER = TRACKS.flatMap((t) => t.lessons.map((l) => l.id)).filter((id) => LESSONS[id])
const TOTAL = TRACKS.reduce((n, t) => n + t.lessons.length, 0)

function readProgress(): Progressed {
  try {
    return JSON.parse(localStorage.getItem(STORE_KEY) || '{}') as Progressed
  } catch {
    return {}
  }
}

const isDone = (p: Progressed, id: string) =>
  !!LESSONS[id] && (p[id]?.length ?? 0) >= LESSONS[id].steps.length

function CodeBlock({ code }: { code: string }) {
  return (
    <div style={{ position: 'relative' }}>
      <Paragraph
        copyable={{ text: code }}
        style={{ position: 'absolute', top: 6, right: 10, margin: 0, background: '#fff', borderRadius: 4, padding: '0 4px' }}
      />
      <pre
        style={{
          background: '#111827', color: '#e5e7eb', padding: '14px 44px 14px 16px', borderRadius: 8,
          overflowX: 'auto', fontSize: 13, lineHeight: 1.6, margin: 0,
        }}
      >
        <code>{code}</code>
      </pre>
    </div>
  )
}

function Home({ progress }: { progress: Progressed }) {
  const navigate = useNavigate()
  const done = ORDER.filter((id) => isDone(progress, id)).length
  const next = ORDER.find((id) => !isDone(progress, id)) ?? ORDER[0]

  return (
    <>
      <Row gutter={16} style={{ marginBottom: 24 }}>
        <Col xs={24} md={12}>
          <Card style={{ height: '100%' }}>
            <Text type="secondary">可閱讀的課程</Text>
            <Title level={2} style={{ margin: '4px 0 8px', color: PRIMARY }}>
              {ORDER.length}<Text type="secondary"> / {TOTAL}</Text>
            </Title>
            <Progress percent={Math.round((done / ORDER.length) * 100)} strokeColor={ACCENT} />
            <Text type="secondary">已完成 {done} 課。進度只存在這個瀏覽器。</Text>
          </Card>
        </Col>
        <Col xs={24} md={12}>
          <Card style={{ height: '100%', borderTop: `4px solid ${ACCENT}` }}>
            <Text type="secondary">{done === 0 ? '從這裡開始' : '接著看'}</Text>
            <Title level={4} style={{ margin: '8px 0 4px' }}>{next}　{LESSONS[next].title}</Title>
            <Paragraph type="secondary">{LESSONS[next].goal}</Paragraph>
            <Button type="primary" block onClick={() => navigate(`${BASE}/${next}`)}>
              開啟課程 <ArrowRightOutlined />
            </Button>
          </Card>
        </Col>
      </Row>

      {TRACKS.map((t) => (
        <div key={t.key} style={{ marginBottom: 20 }}>
          <Space align="baseline" style={{ marginBottom: 8 }}>
            <Title level={5} style={{ margin: 0, color: t.color }}>{t.name}</Title>
            <Text type="secondary">{t.desc}</Text>
          </Space>
          <Row gutter={[12, 12]}>
            {t.lessons.map((l) => {
              const ready = !!LESSONS[l.id]
              return (
                <Col key={l.id} xs={12} md={8} lg={6} xl={4}>
                  <Card
                    size="small"
                    hoverable={ready}
                    onClick={ready ? () => navigate(`${BASE}/${l.id}`) : undefined}
                    style={{ height: '100%', opacity: ready ? 1 : 0.5, borderLeft: `3px solid ${t.color}` }}
                  >
                    <Space direction="vertical" size={4}>
                      <Text strong style={{ color: t.color }}>{l.id}</Text>
                      <Text>{l.title}</Text>
                      {!ready && <Tag>計畫中</Tag>}
                      {isDone(progress, l.id) && <Tag color="green">已完成</Tag>}
                    </Space>
                  </Card>
                </Col>
              )
            })}
          </Row>
        </div>
      ))}
    </>
  )
}

function LessonView({ lesson, checked, onToggle }: {
  lesson: Lesson
  checked: number[]
  onToggle: (step: number, on: boolean) => void
}) {
  const navigate = useNavigate()
  const at = ORDER.indexOf(lesson.id)
  const prev = ORDER[at - 1]
  const next = ORDER[at + 1]

  const practice = (
    <>
      <Card size="small" title="步驟" extra={`已勾選 ${checked.length} / ${lesson.steps.length}`} style={{ marginBottom: 16 }}>
        <Space direction="vertical" size={14} style={{ width: '100%' }}>
          {lesson.steps.map((s, i) => (
            <div key={s.text}>
              <Checkbox checked={checked.includes(i)} onChange={(e) => onToggle(i, e.target.checked)}>
                {s.text}
              </Checkbox>
              {s.command && <div style={{ margin: '8px 0 0 24px' }}><CodeBlock code={s.command} /></div>}
            </div>
          ))}
        </Space>
      </Card>
      <Alert type="success" showIcon message="你應該看到" description={lesson.expected} style={{ marginBottom: 16 }} />
      <Alert
        type="warning"
        showIcon
        message="常見錯誤"
        description={<ul style={{ margin: 0, paddingLeft: 18 }}>{lesson.pitfalls.map((p) => <li key={p}>{p}</li>)}</ul>}
      />
    </>
  )

  const reading = (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      {lesson.samples.map((s) => (
        <Card key={s.file} size="small" title={s.file}>
          <CodeBlock code={s.code} />
          <ul style={{ margin: '12px 0 0', paddingLeft: 18 }}>
            {s.notes.map((n) => <li key={n}>{n}</li>)}
          </ul>
        </Card>
      ))}
    </Space>
  )

  return (
    <>
      <Button type="link" icon={<ArrowLeftOutlined />} onClick={() => navigate(BASE)} style={{ padding: 0 }}>
        所有課程
      </Button>
      <Title level={3} style={{ margin: '8px 0 4px', color: PRIMARY }}>{lesson.id}　{lesson.title}</Title>
      <Paragraph>{lesson.goal}</Paragraph>
      <Space wrap style={{ marginBottom: 12 }}>
        <Text type="secondary">你將學到</Text>
        {lesson.learn.map((x) => <Tag key={x} color="blue">{x}</Tag>)}
      </Space>
      <Card size="small" title="資料流向" style={{ marginBottom: 16 }}>
        <Space wrap>
          {lesson.flow.map((f, i) => (
            <Space key={f}>
              {i > 0 && <ArrowRightOutlined style={{ color: ACCENT }} />}
              <Tag style={{ margin: 0, padding: '4px 10px' }}>{f}</Tag>
            </Space>
          ))}
        </Space>
      </Card>
      <Tabs
        items={[
          { key: 'do', label: '動手做', children: practice },
          { key: 'read', label: '讀程式碼', children: reading },
        ]}
      />
      <Row justify="space-between" style={{ marginTop: 20 }}>
        <Button disabled={!prev} onClick={() => navigate(`${BASE}/${prev}`)}>
          <ArrowLeftOutlined /> 上一課
        </Button>
        <Button type="primary" disabled={!next} onClick={() => navigate(`${BASE}/${next}`)}>
          下一課 <ArrowRightOutlined />
        </Button>
      </Row>
    </>
  )
}

export default function TechTutorialPage() {
  const { lessonId } = useParams()
  const [progress, setProgress] = useState<Progressed>(readProgress)
  const lesson = lessonId ? LESSONS[lessonId] : undefined

  const toggle = (id: string, step: number, on: boolean) => {
    const rest = (progress[id] ?? []).filter((n) => n !== step)
    const updated = { ...progress, [id]: on ? [...rest, step] : rest }
    setProgress(updated)
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify(updated))
    } catch { /* 停用儲存時只是不記進度 */ }
  }

  return (
    <div style={{ padding: 24 }}>
      <Space style={{ marginBottom: 16 }}>
        <ReadOutlined style={{ fontSize: 20, color: PRIMARY }} />
        <Title level={4} style={{ margin: 0 }}>技術教學</Title>
        <Tag color="blue">接手工程師用</Tag>
      </Space>
      {lesson ? (
        <LessonView
          key={lesson.id}
          lesson={lesson}
          checked={progress[lesson.id] ?? []}
          onToggle={(step, on) => toggle(lesson.id, step, on)}
        />
      ) : (
        <Home progress={progress} />
      )}
    </div>
  )
}

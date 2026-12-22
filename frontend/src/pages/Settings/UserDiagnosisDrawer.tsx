/**
 * 人員管理 › 權限診斷（唯讀，僅系統管理員）
 * 使用者反映「看不到」時，列出該使用者每個選單是否可見與原因。
 */
import { useEffect, useMemo, useState } from 'react'
import { Alert, Descriptions, Drawer, Input, Segmented, Space, Spin, Table, Tag, Typography } from 'antd'
import { fetchMenuConfig, type MenuConfigItem } from '@/api/menuConfig'
import { fetchUserDiagnosis, type CpScope, type CyclePurchaseScope, type UserDiagnosis } from '@/api/userDiagnosis'
import { ROLE_LABELS } from '@/types'
import { diagnoseMenus, type MenuDiagnosisRow, type MenuStatus } from './menuDiagnosis'

const STATUS: Record<MenuStatus, { text: string; color: string }> = {
  visible: { text: '看得到', color: 'green' },
  blocked: { text: '進不去', color: 'orange' },
  hidden: { text: '看不到', color: 'red' },
}

const SCOPE_TEXT: Record<CpScope, string> = { all: '全部部門', own: '僅自己部門', none: '無權限' }

/** 週採：可見公司與部門範圍（公司由角色勾選決定，部門只決定能看／能改哪些單） */
function CyclePurchaseSection({ cp }: { cp: CyclePurchaseScope }) {
  const visible = cp.companies.filter((c) => c.visible)
  const defaultName = cp.companies.find((c) => c.code === cp.default_code)?.name
  const scopes = [cp.list_scope, cp.edit_scope, cp.create_scope]
  return (
    <>
      {visible.length === 0 && (
        <Alert type="warning" showIcon style={{ marginBottom: 8 }}
          message="看不到任何週採公司：請到「角色管理 → 權限設定」勾選「週採可見公司」" />
      )}
      <Descriptions size="small" column={1} bordered title="週期採購">
        <Descriptions.Item label="公司別">
          {cp.companies.map((c) => (
            <Tag key={c.code} color={c.visible ? 'green' : 'default'}>
              {c.name}：{c.visible ? '看得到' : '看不到'}
            </Tag>
          ))}
        </Descriptions.Item>
        <Descriptions.Item label="進入時預設">{defaultName ?? '—'}</Descriptions.Item>
        <Descriptions.Item label="週採部門">
          {cp.departments.length === 0 ? '未對應到任何週採部門' : cp.departments.map((d) => (
            <Tag key={d.id} color={d.company_visible ? undefined : 'orange'}>
              {d.company_name}／{d.name}（{d.via.join('、')}）{d.company_visible ? '' : '，但看不到此公司'}
            </Tag>
          ))}
        </Descriptions.Item>
        <Descriptions.Item label="請購單">
          清單：{SCOPE_TEXT[scopes[0]]}；編輯：{SCOPE_TEXT[scopes[1]]}；新增：{SCOPE_TEXT[scopes[2]]}
        </Descriptions.Item>
      </Descriptions>
    </>
  )
}

interface Props {
  userId: string | null
  onClose: () => void
}

export default function UserDiagnosisDrawer({ userId, onClose }: Props) {
  const [data, setData] = useState<{ user: UserDiagnosis; configs: MenuConfigItem[] } | null>(null)
  const [failed, setFailed] = useState(false)
  const [view, setView] = useState<'problem' | 'all'>('problem')
  const [keyword, setKeyword] = useState('')

  useEffect(() => {
    if (!userId) return
    let alive = true
    setData(null)
    setFailed(false)
    setView('problem')
    setKeyword('')
    Promise.all([fetchUserDiagnosis(userId), fetchMenuConfig()])
      .then(([user, configs]) => { if (alive) setData({ user, configs }) })
      .catch(() => { if (alive) setFailed(true) })
    return () => { alive = false }
  }, [userId])

  const rows = useMemo(() => (data ? diagnoseMenus(data.user, data.configs) : []), [data])
  const problems = rows.filter((r) => r.status !== 'visible')
  const kw = keyword.trim().toLowerCase()
  const shown = (view === 'problem' ? problems : rows)
    .filter((r) => !kw || r.path.toLowerCase().includes(kw) || r.key.toLowerCase().includes(kw))
  const user = data?.user

  return (
    <Drawer
      title={`權限診斷${user ? `：${user.full_name || user.email}` : ''}`}
      open={!!userId}
      onClose={onClose}
      width={860}
    >
      {failed && <Alert type="error" showIcon message="讀取失敗，請稍後再試" />}
      {!data && !failed && <div style={{ textAlign: 'center', padding: 48 }}><Spin /></div>}
      {user && (
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          {!user.is_active && <Alert type="error" showIcon message="帳號已停用，無法登入" />}
          {user.must_change_password && (
            <Alert type="warning" showIcon message="此帳號必須先修改密碼，改完之前所有頁面都讀不到資料" />
          )}
          <Descriptions size="small" column={1} bordered>
            <Descriptions.Item label="帳號">{user.email}</Descriptions.Item>
            <Descriptions.Item label="角色">
              {user.roles.length ? user.roles.map((r) => <Tag key={r}>{ROLE_LABELS[r] || r}</Tag>) : '未指派'}
            </Descriptions.Item>
            <Descriptions.Item label="部門">
              {user.departments.length
                ? user.departments.map((d) => <Tag key={d.id}>{d.company}／{d.name}</Tag>)
                : '未設定'}
            </Descriptions.Item>
            <Descriptions.Item label="人員動線 TAB">
              {user.staff_path_allowed ? '在白名單內' : '不在白名單（.env STAFF_PATH_ALLOWED_EMAILS），看不到此 TAB'}
            </Descriptions.Item>
          </Descriptions>
          <div><CyclePurchaseSection cp={user.cycle_purchase} /></div>
          <Space wrap>
            <Segmented
              value={view}
              onChange={(v) => setView(v as 'problem' | 'all')}
              options={[
                { label: `看不到／進不去（${problems.length}）`, value: 'problem' },
                { label: `全部選單（${rows.length}）`, value: 'all' },
              ]}
            />
            <Input
              allowClear
              placeholder="搜尋選單名稱或網址"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              style={{ width: 240 }}
            />
          </Space>
          <Table<MenuDiagnosisRow>
            size="small"
            rowKey={(r) => `${r.path}|${r.key}`}
            dataSource={shown}
            pagination={false}
            columns={[
              {
                title: '選單', dataIndex: 'path', width: 300,
                render: (path: string, r) => (
                  <>
                    <div>{path}</div>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>{r.key}</Typography.Text>
                  </>
                ),
              },
              {
                title: '狀態', dataIndex: 'status', width: 90,
                render: (s: MenuStatus) => <Tag color={STATUS[s].color}>{STATUS[s].text}</Tag>,
              },
              { title: '原因', dataIndex: 'reason', render: (v: string) => v || '—' },
            ]}
          />
          <Typography.Text type="secondary">
            若這裡顯示「看得到」但使用者仍看不到，請先請對方重新整理或重新登入；也可能是連線逾時，或頁面內的資料另依部門限制。
          </Typography.Text>
        </Space>
      )}
    </Drawer>
  )
}

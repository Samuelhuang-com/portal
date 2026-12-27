/**
 * Login2 — 新版登入頁（試用，路由 /login2）
 * 欄位與登入行為比照 ./index.tsx（/login），只換畫面：新擬物風格、先帳號後密碼。
 * 改登入邏輯時兩頁要一起改。
 */
import { useEffect, useRef, useState } from 'react'
import { Form, Input, Button, message, Tag, Modal, Alert, Checkbox, ConfigProvider } from 'antd'
import {
  UserOutlined, LockOutlined, QuestionCircleOutlined,
  EyeOutlined, EyeInvisibleOutlined,
} from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import { useAuthStore, type AuthUser } from '@/stores/authStore'
import { authApi } from '@/api/auth'
import { getLoginTitle, getLoginSubtitle } from '@/config/siteConfig'

// 與 /login 共用同一把 key：「記住帳號」兩頁互通（只存帳號，不存密碼）
const REMEMBER_KEY = 'portal_remember_identifier'

// 重點色：想改回品牌色，把這行換成 '#4BA8E8'
const ACCENT = '#ee5533'

const ENV_TAG = import.meta.env.PROD
  ? null
  : import.meta.env.MODE === 'staging'
    ? <Tag color="orange" style={{ fontSize: 11, marginLeft: 6 }}>UAT</Tag>
    : <Tag color="blue"   style={{ fontSize: 11, marginLeft: 6 }}>DEV</Tag>

type Phase = 'input' | 'loading' | 'done'

const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))

export default function Login2Page() {
  const navigate = useNavigate()
  const { setToken, setUser } = useAuthStore()

  const [identifier, setIdentifier] = useState(() => localStorage.getItem(REMEMBER_KEY) || '')
  const [password,   setPassword]   = useState('')
  const [remember,   setRemember]   = useState(() => !!localStorage.getItem(REMEMBER_KEY))
  const [showPwd,    setShowPwd]    = useState(false)
  const [step,       setStep]       = useState<0 | 1>(0)   // 0=帳號 1=密碼
  const [phase,      setPhase]      = useState<Phase>('input')
  const [error,      setError]      = useState('')
  const [shake,      setShake]      = useState(0)

  const idRef  = useRef<HTMLInputElement>(null)
  const pwdRef = useRef<HTMLInputElement>(null)
  const alive  = useRef(true)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  useEffect(() => {
    if (phase === 'input') (step === 0 ? idRef : pwdRef).current?.focus()
  }, [step, phase])

  // ── 忘記密碼 Modal 狀態 ──────────────────────────────────────────────────
  const [forgotOpen,    setForgotOpen]    = useState(false)
  const [forgotLoading, setForgotLoading] = useState(false)
  const [forgotSuccess, setForgotSuccess] = useState(false)
  const [forgotError,   setForgotError]   = useState<string | null>(null)
  const [forgotForm]                      = Form.useForm()

  const fail = (text: string) => {
    setError(text)
    setShake(n => n + 1)
  }

  const login = async (id: string, pwd: string, keep: boolean) => {
    setError('')
    setPhase('loading')
    try {
      const startedAt = Date.now()
      const res = await fetch('/api/v1/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ identifier: id, password: pwd }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || '帳號或密碼錯誤，請確認後重試')
      }
      const data = await res.json()
      const user: AuthUser = {
        id:                   data.user?.id          || '',
        email:                data.user?.email       || id,
        name:                 data.user?.full_name   || id,
        full_name:            data.user?.full_name   || id,
        tenant_id:            data.user?.tenant_id   || '',
        tenant_name:          data.user?.tenant_name || '',
        roles:                data.user?.roles       || [],
        permissions:          data.user?.permissions || [],
        is_active:            data.user?.is_active   ?? true,
        must_change_password: data.must_change_password ?? data.user?.must_change_password ?? false,
      }
      if (keep) localStorage.setItem(REMEMBER_KEY, id)
      else localStorage.removeItem(REMEMBER_KEY)

      // 讓圓環動畫跑完，再顯示打勾
      await sleep(Math.max(0, 700 - (Date.now() - startedAt)))
      if (!alive.current) return
      setPhase('done')
      await sleep(900)
      if (!alive.current) return
      setToken(data.access_token)
      setUser(user)
      navigate('/')
    } catch (err: any) {
      if (!alive.current) return
      setPhase('input')
      fail(err.message || '登入失敗，請稍後再試')
    }
  }

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (phase !== 'input') return
    if (step === 0) {
      if (!identifier.trim()) return fail('請輸入帳號或 Email')
      setError('')
      setStep(1)
      return
    }
    if (!password) return fail('請輸入密碼')
    login(identifier, password, remember)
  }

  const backToAccount = () => {
    setPassword('')
    setShowPwd(false)
    setError('')
    setStep(0)
  }

  // ── 忘記密碼（同 /login）─────────────────────────────────────────────────
  const openForgot = () => {
    setForgotOpen(true)
    setForgotSuccess(false)
    setForgotError(null)
    forgotForm.resetFields()
  }

  const onForgotSubmit = async () => {
    try {
      const { identifier: target } = await forgotForm.validateFields()
      setForgotLoading(true)
      setForgotError(null)
      const normalized = target.toLowerCase().trim()
      const isLocal = !normalized.includes('@') || normalized.endsWith('@portal.local')
      if (isLocal) {
        setForgotError('此帳號未設定真實 Email，無法透過信箱重設密碼。請聯繫管理員重設密碼。')
        return
      }
      await authApi.forgotPassword(target)
      setForgotSuccess(true)
    } catch (err: any) {
      const detail = err?.response?.data?.detail || err?.message
      if (detail) message.error(detail)
    } finally {
      setForgotLoading(false)
    }
  }

  const devLogin = () => {
    if (phase === 'input') login('admin', 'admin1234', false)
  }

  const typing = phase === 'input' && !!(step === 0 ? identifier : password)
  const activeDot = phase === 'input' ? step : 2

  return (
    <ConfigProvider theme={{ token: { colorPrimary: ACCENT } }}>
      <style>{CSS}</style>
      <div className="lg2">
        <main className="lg2-card">
          <div className={`lg2-orb ${typing ? 'typing' : ''} ${phase}`}>
            <div className="lg2-core">
              <svg className="lg2-finger" width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
                <path d="M4.5 9.5C5.3 5.6 8.3 3 12 3c4.4 0 7.5 3.6 7.5 8v3.5" />
                <path d="M4.5 12.5v1.5c0 1.2.2 2.2.6 3.2" />
                <path d="M7.8 19.5c-.8-1.6-1.1-3.3-1.1-5.2V11c0-2.9 2.3-5 5.3-5s5.3 2.3 5.3 5.2v3.3c0 1.5.1 2.6.5 3.7" />
                <path d="M10.5 20.7c-1.1-1.8-1.6-3.8-1.6-6.2v-3.2c0-1.7 1.3-3 3.1-3s3.1 1.3 3.1 3v3.2c0 2.2.3 3.9 1 5.6" />
                <path d="M12 11.2v3.6c0 2.4.5 4.4 1.5 6.2" />
              </svg>
              <svg className="lg2-check" width="36" height="36" viewBox="0 0 24 24" fill="none" stroke={ACCENT} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M5 12.5l4.5 4.5L19 7.5" />
              </svg>
            </div>
            <svg className="lg2-ring" viewBox="0 0 132 132" aria-hidden="true">
              <circle cx="66" cy="66" r="55" pathLength="100" strokeWidth="3" />
            </svg>
          </div>

          <div aria-live="polite">
            <h1>{phase === 'done' ? '登入成功' : <>{getLoginTitle()}{ENV_TAG}</>}</h1>
            <p className="lg2-sub">{phase === 'done' ? '已安全登入' : getLoginSubtitle()}</p>
          </div>

          <form onSubmit={onSubmit} noValidate>
            {/* 兩個欄位都留在畫面結構中，瀏覽器的密碼管理員才能自動帶入 */}
            <div key={shake} className={shake ? 'lg2-shake' : ''}>
              <label className="lg2-field" style={{ display: step === 0 ? 'flex' : 'none' }}>
                <UserOutlined />
                <span>
                  <small>帳號 / Email</small>
                  <input
                    ref={idRef} name="username" autoComplete="username"
                    value={identifier} disabled={phase !== 'input'}
                    onChange={e => setIdentifier(e.target.value)}
                  />
                </span>
              </label>
              <div className="lg2-field" style={{ display: step === 1 ? 'flex' : 'none' }}>
                <LockOutlined />
                <span>
                  <small>密碼</small>
                  <input
                    ref={pwdRef} name="password" autoComplete="current-password" aria-label="密碼"
                    type={showPwd ? 'text' : 'password'}
                    value={password} disabled={phase !== 'input'}
                    onChange={e => setPassword(e.target.value)}
                  />
                </span>
                <button type="button" className="lg2-eye" onClick={() => setShowPwd(v => !v)}
                  aria-label={showPwd ? '隱藏密碼' : '顯示密碼'}>
                  {showPwd ? <EyeOutlined /> : <EyeInvisibleOutlined />}
                </button>
              </div>
            </div>

            <div className="lg2-error" role="alert">{error}</div>

            <div className="lg2-row">
              <Checkbox checked={remember} onChange={e => setRemember(e.target.checked)}>記住帳號</Checkbox>
              {step === 1 && phase === 'input' && (
                <button type="button" className="lg2-link" onClick={backToAccount}>← 換帳號</button>
              )}
            </div>

            <div className="lg2-dots">
              {[0, 1, 2].map(i => (
                <i key={i} className={i === activeDot ? 'now' : i < activeDot ? 'past' : ''} />
              ))}
            </div>

            <button type="submit" className={`lg2-go ${phase}`} disabled={phase !== 'input'}
              aria-label={step === 0 ? '下一步' : '登入'}>
              <svg className="lg2-arrow" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M5 12h14M13 6l6 6-6 6" />
              </svg>
              <svg className="lg2-ring" viewBox="0 0 62 62" aria-hidden="true">
                <circle cx="31" cy="31" r="29.5" pathLength="100" strokeWidth="2.5" />
              </svg>
            </button>
          </form>

          <button type="button" className="lg2-link lg2-forgot" onClick={openForgot}>
            <QuestionCircleOutlined /> 忘記密碼？
          </button>
          <p className="lg2-help">如有登入問題，請聯繫系統管理員</p>

          {import.meta.env.DEV && (
            <div className="lg2-dev">
              <span>開發用捷徑</span>
              <button type="button" onClick={devLogin}>略過認證（Dev only）</button>
            </div>
          )}
        </main>
      </div>

      <Modal
        title="忘記密碼"
        open={forgotOpen}
        onCancel={() => setForgotOpen(false)}
        footer={
          forgotSuccess ? (
            <Button type="primary" onClick={() => setForgotOpen(false)}>關閉</Button>
          ) : [
            <Button key="cancel" onClick={() => setForgotOpen(false)}>取消</Button>,
            <Button key="submit" type="primary" loading={forgotLoading} onClick={onForgotSubmit}>
              發送一次性密碼
            </Button>,
          ]
        }
        width={420}
        destroyOnClose
      >
        {forgotSuccess ? (
          <Alert
            type="success"
            message="一次性密碼已寄出"
            description="請查收信箱，使用信中的 6 位數字密碼登入，登入後系統將要求您設定新密碼。"
            showIcon
            style={{ marginTop: 8 }}
          />
        ) : (
          <>
            <p style={{ marginBottom: 16, fontSize: 13, color: 'rgba(0,0,0,0.45)' }}>
              請輸入您的帳號或 Email，系統將寄出一次性登入密碼。
            </p>
            {forgotError && (
              <Alert type="error" message={forgotError} showIcon style={{ marginBottom: 12 }} />
            )}
            <Form form={forgotForm} layout="vertical" requiredMark={false}>
              <Form.Item
                name="identifier"
                label="帳號 / Email"
                rules={[{ required: true, message: '請輸入帳號或 Email' }]}
                style={{ marginBottom: 0 }}
              >
                <Input prefix={<UserOutlined style={{ color: '#bfbfbf' }} />}
                  placeholder="帳號 / Email" autoComplete="username" />
              </Form.Item>
            </Form>
          </>
        )}
      </Modal>
    </ConfigProvider>
  )
}

// 樣式全部以 .lg2 開頭，不影響其他頁面
const CSS = `
.lg2{--bg:#e7e5e1;--hi:#fff;--lo:#c6c2bb;--ink:#1d1c1b;--muted:#6f6c67;
  --raise:-6px -6px 14px var(--hi),7px 7px 16px var(--lo);
  --raise-sm:-3px -3px 7px var(--hi),3px 3px 8px var(--lo);
  --sink:inset 3px 3px 7px var(--lo),inset -3px -3px 7px var(--hi);
  min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px 16px;background:var(--bg);color:var(--ink)}
.lg2 *{box-sizing:border-box}
.lg2 button{font:inherit;color:inherit;border:0;background:none;cursor:pointer;padding:0}
.lg2 button:focus-visible{outline:2px solid ${ACCENT};outline-offset:3px}
.lg2-card{width:100%;max-width:360px;padding:30px 32px 26px;border-radius:44px;background:var(--bg);
  box-shadow:-14px -14px 30px var(--hi),16px 18px 36px var(--lo);display:flex;flex-direction:column;align-items:center;text-align:center}
.lg2-card form{width:100%;display:flex;flex-direction:column;align-items:center}
.lg2-card form>div:first-child{width:100%}
.lg2 h1{margin:0;font-size:24px;line-height:1.35;color:var(--ink)}
.lg2-sub{margin:4px 0 0;font-size:12px;color:var(--muted)}
.lg2-orb{position:relative;width:132px;height:132px;margin-bottom:20px;border-radius:50%;box-shadow:var(--sink)}
.lg2-core{position:absolute;inset:21px;border-radius:50%;box-shadow:var(--raise-sm);display:grid;place-items:center}
.lg2-core svg{grid-area:1/1;transition:opacity .3s,transform .4s}
.lg2-check{opacity:0;transform:scale(.5)}
.lg2-ring{position:absolute;inset:0;width:100%;height:100%;transform:rotate(-90deg);pointer-events:none}
.lg2-ring circle{fill:none;stroke:${ACCENT};stroke-linecap:round;stroke-dasharray:100;stroke-dashoffset:100;opacity:0}
.lg2-orb.typing .lg2-ring{animation:lg2spin 2.6s linear infinite}
.lg2-orb.typing circle{opacity:1;stroke-dashoffset:78}
.lg2-orb.loading circle,.lg2-orb.done circle,.lg2-go.loading circle{opacity:1;stroke-dashoffset:0;transition:stroke-dashoffset .7s ease-in-out}
.lg2-orb.done .lg2-finger{opacity:0;transform:scale(.6)}
.lg2-orb.done .lg2-check{opacity:1;transform:none}
@keyframes lg2spin{from{transform:rotate(-90deg)}to{transform:rotate(270deg)}}
.lg2-field{align-items:center;gap:12px;width:100%;height:54px;margin-top:24px;padding:0 20px;border-radius:99px;box-shadow:var(--sink);text-align:left;cursor:text;color:var(--muted);font-size:17px}
.lg2-field:focus-within{box-shadow:var(--sink),0 0 0 1.5px ${ACCENT}}
.lg2-field>span:not(.anticon){display:flex;flex-direction:column;flex:1;min-width:0}
.lg2-field small{font-size:10px}
.lg2-field input{width:100%;border:0;outline:0;background:transparent;font:inherit;font-size:16px;line-height:1.4;color:var(--ink);caret-color:${ACCENT}}
.lg2-field input:-webkit-autofill{-webkit-box-shadow:0 0 0 100px var(--bg) inset}
.lg2 .lg2-eye{color:var(--muted)}
.lg2-shake{animation:lg2shake .35s}
@keyframes lg2shake{25%{transform:translateX(-7px)}50%{transform:translateX(6px)}75%{transform:translateX(-3px)}}
.lg2-error{min-height:20px;margin-top:8px;font-size:12px;color:#c0392b}
.lg2-row{width:100%;display:flex;justify-content:space-between;align-items:center;padding:0 8px}
.lg2 .lg2-link{font-size:12px;color:var(--muted)}
.lg2 .lg2-link:hover{color:var(--ink)}
.lg2-dots{display:flex;gap:7px;margin:16px 0 18px}
.lg2-dots i{width:6px;height:6px;border-radius:99px;background:var(--lo);transition:width .3s,background .3s}
.lg2-dots i.past{background:${ACCENT}}
.lg2-dots i.now{width:18px;background:${ACCENT}}
.lg2 .lg2-go{position:relative;width:62px;height:62px;border-radius:50%;box-shadow:var(--raise);display:grid;place-items:center;transition:box-shadow .15s}
.lg2 .lg2-go:active{box-shadow:var(--sink)}
.lg2 .lg2-go:disabled{cursor:default}
.lg2-go.loading .lg2-arrow{opacity:0}
.lg2 .lg2-forgot{margin-top:20px}
.lg2-help{margin:8px 0 0;font-size:11px;color:var(--muted)}
.lg2-dev{width:100%;margin-top:14px;padding-top:12px;border-top:1px dashed var(--lo);display:flex;flex-direction:column;align-items:center;gap:6px;font-size:11px;color:var(--muted)}
.lg2 .lg2-dev button{padding:4px 12px;border-radius:99px;box-shadow:var(--raise-sm)}
@media (prefers-reduced-motion:reduce){.lg2 *{animation:none!important;transition:none!important}}
`

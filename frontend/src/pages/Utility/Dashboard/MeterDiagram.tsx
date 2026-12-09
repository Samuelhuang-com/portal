/**
 * 電表架構圖（2026-12-09 依附圖重繪，保留圓形版型）。
 * 數字全部來自 /utility/dashboard 的 kpi 與 meters；點錶可前往抄表工作台。
 * 配置寫死在這裡只是版面座標，錶的歸屬仍以後端主檔為準。
 */
import type { DashMeter, DashboardResp } from '@/api/utility'
import { fmt } from '../common'

type K = Record<string, number | null | undefined>

interface Props {
  byCode: Record<string, DashMeter>
  kpi: K
  tenant: DashboardResp['tenant']
  kids: (parent: string, group?: string) => DashMeter[]
  onMeter: (m: DashMeter) => void
  onTenant: () => void
}

const RED = '#d4142a', GREEN = '#4f7a2e', BLUE = '#1f3fd1', ORANGE = '#c25b12', BLACK = '#111'

function Node({ x, y, w = 130, h = 50, label, value, color = BLACK, dashed, onClick, fill = '#fff' }: {
  x: number; y: number; w?: number; h?: number; label: string; value: string; color?: string
  dashed?: boolean; onClick?: () => void; fill?: string
}) {
  return (
    <g onClick={onClick} style={{ cursor: onClick ? 'pointer' : 'default' }}>
      <ellipse cx={x} cy={y} rx={w / 2} ry={h / 2} fill={fill} stroke={color} strokeWidth={2.5}
        strokeDasharray={dashed ? '8 5' : undefined} />
      <text x={x} y={y - 3} textAnchor="middle" fontSize={14} fontWeight={600} fill={color}>{label}</text>
      <text x={x} y={y + 15} textAnchor="middle" fontSize={14} fill="#222">{value}</text>
    </g>
  )
}

export default function MeterDiagram({ byCode, kpi, tenant, kids, onMeter, onTenant }: Props) {
  const u = (code: string) => byCode[code]?.usage ?? null
  const s = (items: DashMeter[]) => (items.length ? items.reduce((a, b) => a + (b.usage ?? 0), 0) : null)
  const m = (code: string) => (byCode[code] ? () => onMeter(byCode[code]) : undefined)
  const f = (x?: number | null) => fmt(x ?? null, 1)
  const pub = kpi['pub.total'] ?? null
  const pubMall = pub == null ? null : pub * 0.35
  const ext = s(kids('ACB1', 'ext'))
  const airBox = s(kids('ACMP1', 'acbox'))

  return (
    <svg viewBox="0 0 1000 900" width="100%" style={{ maxWidth: 1000, display: 'block', margin: '0 auto', background: '#fff' }}>
      {/* MOF */}
      <Node x={500} y={45} w={240} h={56} label="MOF 總電錶（台電）" value={f(u('MOF') ?? kpi['bill.kwh'])} color={RED} onClick={m('MOF')} />
      {/* 外圈 */}
      <ellipse cx={500} cy={420} rx={440} ry={320} fill="none" stroke={RED} strokeWidth={4} />
      {/* 總空調 CAM / ACB2 */}
      <ellipse cx={500} cy={215} rx={265} ry={110} fill="none" stroke={RED} strokeWidth={3} />
      <text x={500} y={140} textAnchor="middle" fontSize={20} fontWeight={700} fill={RED}>總空調 CAM ／ ACB2</text>
      <text x={500} y={162} textAnchor="middle" fontSize={14} fill="#222">CAM {f(u('CAM'))}　｜　ACB2 {f(u('ACB2'))}</text>
      {/* 商場 / 飯店 分界線 */}
      <line x1={500} y1={100} x2={500} y2={740} stroke={BLACK} strokeWidth={3} />
      <Node x={320} y={205} w={170} label="商場空調 ACMP1" value={f(u('ACMP1'))} color={BLUE} onClick={m('ACMP1')} />
      <Node x={680} y={205} w={170} label="飯店空調 ACMP2" value={f(u('ACMP2'))} color={BLUE} onClick={m('ACMP2')} />
      <Node x={320} y={278} w={150} h={56} label="商場11個空調箱" value={f(airBox)} color={BLUE} dashed />
      <Node x={680} y={278} w={170} h={56} label="泰市場空調 ACMP2×10%" value={f(kpi['cal3.ACMP2_THAI'])} color={BLUE} dashed />
      <text x={512} y={245} fontSize={13} fill={BLUE}>01L01 {f(u('01L01'))}</text>
      <text x={512} y={290} fontSize={13} fill={BLUE}>03L01 {f(u('03L01'))}</text>
      {/* 商場錶 ACB1 */}
      <text x={240} y={385} textAnchor="middle" fontSize={24} fontWeight={700} fill={GREEN}>商場錶 ACB1</text>
      <text x={240} y={408} textAnchor="middle" fontSize={14} fill="#222">{f(u('ACB1'))}</text>
      <Node x={220} y={456} w={230} label="公區用電（公共電盤 商場35%）" value={f(pubMall)} color={GREEN} />
      <Node x={220} y={516} w={230} label="基地台" value={f(ext)} color={GREEN} />
      <Node x={220} y={576} w={230} label="充電樁" value={f(kpi['ev.kwh'])} color={GREEN} onClick={() => undefined} />
      {/* 專櫃（商場錶下方區域） */}
      <line x1={70} y1={622} x2={500} y2={622} stroke={GREEN} strokeWidth={2.5} strokeDasharray="10 6" />
      <Node x={300} y={668} w={200} h={56} label="各專櫃小電錶＋緊急電錶＋餐車電錶" value={f(tenant.power_kwh)} color={GREEN} onClick={onTenant} />
      {/* 公共電盤 6 盤 */}
      <rect x={20} y={640} width={160} height={150} fill="#fff" stroke="#888" />
      <text x={100} y={658} textAnchor="middle" fontSize={12} fontWeight={600} fill="#333">公共設備用電 6 個錶</text>
      {['B1TEL', 'B4FP', 'B4CW', 'B4CP', 'B4RW', 'B1CS'].map((c, i) => (
        <text key={c} x={28} y={678 + i * 18} fontSize={12} fill="#333" onClick={m(c)} style={{ cursor: byCode[c] ? 'pointer' : 'default' }}>
          {c} {f(u(c))}
        </text>
      ))}
      <text x={100} y={790} textAnchor="middle" fontSize={11} fill={GREEN}>商場35%＋飯店65%</text>
      <line x1={180} y1={760} x2={440} y2={600} stroke={GREEN} strokeWidth={2.5} strokeDasharray="10 6" />
      {/* 飯店錶 ACB3 */}
      <text x={800} y={330} textAnchor="middle" fontSize={24} fontWeight={700} fill={BLACK}>飯店錶 ACB3</text>
      <text x={800} y={352} textAnchor="middle" fontSize={14} fill="#222">{f(u('ACB3'))}</text>
      <Node x={800} y={408} w={250} h={56} label="飯店大錶度數（客房・酒吧宴會廳・大廳・行政辦公室）" value={f(kpi['hotel.residual'])} />
      {/* 泰市場 6 錶 */}
      <Node x={640} y={492} w={112} label="4HEPA 泰市場" value={f(u('4HEPA'))} color={ORANGE} onClick={m('4HEPA')} />
      <Node x={760} y={492} w={112} label="4HERE 泰市場" value={f(u('4HERE'))} color={ORANGE} onClick={m('4HERE')} />
      <Node x={640} y={552} w={112} label="4HEPB 外場" value={f(u('4HEPB'))} color={ORANGE} onClick={m('4HEPB')} />
      <Node x={760} y={552} w={112} label="B1HELD 點心房" value={f(u('B1HELD'))} color={ORANGE} onClick={m('B1HELD')} />
      <Node x={640} y={612} w={112} label="4HERD 廚房內場" value={f(u('4HERD'))} color={ORANGE} onClick={m('4HERD')} />
      <Node x={760} y={612} w={112} label="THAI-EXT 廚房" value={f(u('THAI-EXT'))} color={ORANGE} onClick={m('THAI-EXT')} />
      {/* 飯店四樓 */}
      <Node x={900} y={492} w={112} label="4AHR 宴會廳" value={f(u('4AHR'))} onClick={m('4AHR')} />
      <Node x={900} y={552} w={112} label="4HARF 戶外花園" value={f(u('4HARF'))} onClick={m('4HARF')} />
      {/* 公式與總計 */}
      <text x={20} y={815} fontSize={14} fill="#222">商場總度數 ＝ [ACB1 − 公共65%] ＋ [ACMP1 ＋ 01L01 ＋ 03L01 ＋ 泰市場6錶 ＋ ACMP2×10%] ＝ {f(kpi['f3.mall'])}</text>
      <text x={20} y={840} fontSize={14} fill="#222">飯店總度數 ＝ [ACB3 − 泰市場6錶 ＋ 公共65%] ＋ ACMP2×90% ＝ {f(kpi['f3.hotel'])}</text>
      <text x={20} y={865} fontSize={14} fill="#222">商場＋飯店 ＝ {f(kpi['f3.total'])}　（應等於 MOF {f(u('MOF') ?? kpi['bill.kwh'])}）</text>
    </svg>
  )
}

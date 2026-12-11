/**
 * 電表架構圖（2026-12-09 依附圖重繪，保留圓形版型；2026-12-11 加入待確認標記）。
 * 數字全部來自 /utility/dashboard 的 kpi 與 meters；點錶可前往抄表工作台。
 * 配置寫死在這裡只是版面座標，錶的歸屬仍以後端主檔為準。
 *
 * 紅色「?」＝數字待確認（不影響其他數字）：
 *  1. 公共用電：參考圖數字 10,318.3 與公共電盤 6 錶合計不符時標示。
 *  2. 泰市場空調 ACMP2×10%：與 ACMP2 原值的 10% 不符時標示（校正後的值會與原值不同，屬正常，但需人工確認）。
 *  3. 泰市場 6 錶：分組尚未由使用者確認，一律標示。
 *  4. 商場／飯店總度數、差額：其輸入項目任一待確認即標示。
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

const PUBLIC6 = ['B1TEL', 'B4FP', 'B4CW', 'B4CP', 'B4RW', 'B1CS']
/** 參考圖（Excel）上的公共用電合計，用來比對後端 pub.total；確認後可改為 null 以停用比對。 */
const PUB_REF_TOTAL = 10318.3

function Q() {
  return <tspan fill={RED} fontWeight={700} dx={4}>?</tspan>
}

function Node({ x, y, w = 130, h = 50, label, value, color = BLACK, dashed, onClick, fill = '#fff', uncertain, tip }: {
  x: number; y: number; w?: number; h?: number; label: string; value: string; color?: string
  dashed?: boolean; onClick?: () => void; fill?: string; uncertain?: boolean; tip?: string
}) {
  return (
    <g onClick={onClick} style={{ cursor: onClick ? 'pointer' : 'default' }}>
      {tip && <title>{tip}</title>}
      <ellipse cx={x} cy={y} rx={w / 2} ry={h / 2} fill={fill} stroke={color} strokeWidth={2.5}
        strokeDasharray={dashed ? '8 5' : undefined} />
      <text x={x} y={y - 3} textAnchor="middle" fontSize={14} fontWeight={600} fill={color}>{label}</text>
      <text x={x} y={y + 15} textAnchor="middle" fontSize={14} fill="#222">
        {value}{uncertain && <Q />}
      </text>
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

  // ── 待確認判斷 ──
  const pubMeters = PUBLIC6.map(c => byCode[c]).filter((x): x is DashMeter => Boolean(x))
  const pubSix = pubMeters.length === PUBLIC6.length ? s(pubMeters) : null
  const pubUnsure = pub == null || pubSix == null || Math.abs(pub - pubSix) > 0.05
    || (PUB_REF_TOTAL != null && Math.abs(pub - PUB_REF_TOTAL) > 0.05)
  const pubTip = `公共電盤 6 錶合計 ${f(pubSix)}；參考圖 ${f(PUB_REF_TOTAL)}；系統 pub.total ${f(pub)}`

  const acmp2 = u('ACMP2')
  const thai = kpi['cal3.ACMP2_THAI'] ?? null
  const thaiUnsure = thai == null || acmp2 == null || Math.abs(thai - acmp2 * 0.1) > 0.05
  const thaiTip = `ACMP2 原值 ${f(acmp2)} 的 10% ＝ ${f(acmp2 == null ? null : acmp2 * 0.1)}；系統值（校正後）${f(thai)}`

  const thai6Unsure = true // 泰市場 6 錶分組尚待確認
  const totalsUnsure = pubUnsure || thaiUnsure || thai6Unsure

  const mof = u('MOF') ?? kpi['bill.kwh'] ?? null
  // 商場組成（與後端 f3.mall 相同的校正後數字，逐項列出，確認 01L01／03L01 確實計入）
  const pub65 = pub == null ? null : pub * 0.65
  const acb1 = kpi['cal1.ACB1'] ?? null
  const acb1Net = acb1 == null || pub65 == null ? null : acb1 - pub65
  const mallParts: (number | null)[] = [acb1Net, kpi['cal3.ACMP1'] ?? null, kpi['cal3.01L01'] ?? null,
    kpi['cal3.03L01'] ?? null, kpi['cal2.thai'] ?? null, kpi['cal3.ACMP2_THAI'] ?? null]
  const mallSum = mallParts.every(x => x != null) ? mallParts.reduce<number>((a, b) => a + (b ?? 0), 0) : null
  const mallUnsure = mallSum == null || kpi['f3.mall'] == null || Math.abs(mallSum - (kpi['f3.mall'] ?? 0)) > 0.05
  const f3Total = kpi['f3.total'] ?? null
  const gap = mof == null || f3Total == null ? null : mof - f3Total

  return (
    <svg viewBox="0 0 1000 985" width="100%" style={{ maxWidth: 1000, display: 'block', margin: '0 auto', background: '#fff' }}>
      {/* MOF */}
      <Node x={500} y={45} w={240} h={56} label="MOF 總電錶（台電）" value={f(mof)} color={RED} onClick={m('MOF')} />
      {/* 外圈 */}
      <ellipse cx={500} cy={420} rx={440} ry={320} fill="none" stroke={RED} strokeWidth={4} />
      {/* 總空調 CAM / ACB2 */}
      <ellipse cx={500} cy={215} rx={265} ry={110} fill="none" stroke={RED} strokeWidth={3} />
      <text x={500} y={140} textAnchor="middle" fontSize={20} fontWeight={700} fill={RED}>總空調 CAM ／ ACB2</text>
      <text x={500} y={162} textAnchor="middle" fontSize={14} fill="#222">CAM {f(u('CAM'))}　｜　ACB2 {f(u('ACB2'))}</text>
      {/* 商場 / 飯店 分界線 */}
      <line x1={500} y1={100} x2={500} y2={740} stroke={BLACK} strokeWidth={3} />
      <Node x={320} y={205} w={170} label="商場空調 ACMP1" value={f(u('ACMP1'))} color={BLUE} onClick={m('ACMP1')} />
      <Node x={680} y={205} w={170} label="飯店空調 ACMP2" value={f(acmp2)} color={BLUE} onClick={m('ACMP2')} />
      <Node x={320} y={278} w={150} h={56} label="商場11個空調箱" value={f(airBox)} color={BLUE} dashed />
      <Node x={680} y={278} w={170} h={56} label="泰市場空調 ACMP2×10%" value={f(thai)} color={BLUE} dashed
        uncertain={thaiUnsure} tip={thaiTip} />
      {/* 01L01／03L01：紅箭頭指向商場側，表示計入商場總度數 */}
      <line x1={500} y1={236} x2={418} y2={236} stroke={RED} strokeWidth={2.5} />
      <polygon points="410,236 422,231 422,241" fill={RED} />
      <text x={456} y={228} textAnchor="middle" fontSize={13} fill={BLUE}>01L01 {f(u('01L01'))}</text>
      <line x1={500} y1={300} x2={418} y2={300} stroke={RED} strokeWidth={2.5} />
      <polygon points="410,300 422,295 422,305" fill={RED} />
      <text x={456} y={292} textAnchor="middle" fontSize={13} fill={BLUE}>03L01 {f(u('03L01'))}</text>
      {/* 商場錶 ACB1 */}
      <text x={240} y={385} textAnchor="middle" fontSize={24} fontWeight={700} fill={GREEN}>商場錶 ACB1</text>
      <text x={240} y={408} textAnchor="middle" fontSize={14} fill="#222">{f(u('ACB1'))}</text>
      <Node x={220} y={456} w={230} label="公區用電（公共電盤 商場35%）" value={f(pubMall)} color={GREEN}
        uncertain={pubUnsure} tip={pubTip} />
      <Node x={220} y={516} w={230} label="基地台" value={f(ext)} color={GREEN} />
      <Node x={220} y={576} w={230} label="充電樁" value={f(kpi['ev.kwh'])} color={GREEN} onClick={() => undefined} />
      {/* 專櫃（商場錶下方區域） */}
      <line x1={70} y1={622} x2={500} y2={622} stroke={GREEN} strokeWidth={2.5} strokeDasharray="10 6" />
      <Node x={300} y={668} w={200} h={56} label="各專櫃小電錶＋緊急電錶＋餐車電錶" value={f(tenant.power_kwh)} color={GREEN} onClick={onTenant} />
      {/* 公共電盤 6 盤 */}
      <rect x={20} y={640} width={160} height={150} fill="#fff" stroke="#888" />
      <text x={100} y={658} textAnchor="middle" fontSize={12} fontWeight={600} fill="#333">公共設備用電 6 個錶</text>
      {PUBLIC6.map((c, i) => (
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
      <text x={700} y={456} textAnchor="middle" fontSize={13} fontWeight={600} fill={ORANGE}>
        泰市場 6 錶（分組待確認）<tspan fill={RED} fontWeight={700} dx={4}>?</tspan>
      </text>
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
      <text x={20} y={815} fontSize={14} fill="#222">
        商場總度數 ＝ [ACB1 − 公共65%] ＋ [ACMP1 ＋ 01L01 ＋ 03L01 ＋ 泰市場6錶 ＋ ACMP2×10%] ＝ {f(kpi['f3.mall'])}
        {totalsUnsure && <Q />}
      </text>
      <text x={20} y={840} fontSize={14} fill="#222">
        飯店總度數 ＝ [ACB3 − 泰市場6錶 ＋ 公共65%] ＋ ACMP2×90% ＝ {f(kpi['f3.hotel'])}
        {totalsUnsure && <Q />}
      </text>
      <text x={20} y={865} fontSize={14} fill="#222">
        商場＋飯店 ＝ {f(f3Total)}　（應等於 MOF {f(mof)}）{totalsUnsure && <Q />}
      </text>
      <text x={20} y={890} fontSize={14} fill="#222">
        差額（MOF − 商場 − 飯店）＝ {f(gap)}{totalsUnsure && <Q />}
      </text>
      <text x={20} y={915} fontSize={12} fill={RED}>紅色「?」＝數字待確認；不確定的數字已標示，其餘數字不受影響。</text>
      <text x={20} y={945} fontSize={13} fill="#222">
        商場組成（校正後）：ACB1−公共65% {f(acb1Net)} ＋ ACMP1 {f(kpi['cal3.ACMP1'])} ＋ 01L01 {f(kpi['cal3.01L01'])} ＋ 03L01 {f(kpi['cal3.03L01'])}
      </text>
      <text x={20} y={968} fontSize={13} fill="#222">
        ＋ 泰市場 {f(kpi['cal2.thai'])} ＋ ACMP2×10% {f(kpi['cal3.ACMP2_THAI'])} ＝ {f(mallSum)}{mallUnsure && <Q />}
      </text>
    </svg>
  )
}

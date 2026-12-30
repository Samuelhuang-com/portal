/**
 * 電表架構圖（2026-12-09 依附圖重繪；2026-12-11 依會議紀要與 Samuel 指示修正）。
 * 數字以校正後為準：ACB1／CAM／ACB3 採第一段校正（calibrated），ACB2 取 CAM 校正後（2026-12-30，旁邊附抄表原值），ACMP1／01L01／03L01／ACMP2 採第三段校正，
 * 泰市場 6 錶取度數校正表的校正值，合計採第二段校正（cal2.thai）。公共電盤六表採原值，依 35% 商場／65% 飯店分攤。
 * 數字全部來自 /utility/dashboard 的 kpi 與 meters；點錶可前往抄表工作台。
 *
 * 紅色「?」＝仍待確認的數字：
 *  1. 公共電盤：六表原值合計與系統 pub.total 不一致時。
 *  2. 泰市場空調 ACMP2×10%：校正後值缺漏時。
 *  3. 商場／飯店總度數與差額：其輸入任一待確認時。
 */
import type { CalibTableResp, DashMeter, DashboardResp } from '@/api/utility'
import { fmt } from '../common'

type K = Record<string, number | null | undefined>

interface Props {
  byCode: Record<string, DashMeter>
  kpi: K
  /** 度數校正表（calib-table）：飯店大表與泰市場 6 錶的數字與度數校正表同源 */
  calib?: CalibTableResp | null
  tenant: DashboardResp['tenant']
  kids: (parent: string, group?: string) => DashMeter[]
  onMeter: (m: DashMeter) => void
  onTenant: () => void
}

const RED = '#d4142a', GREEN = '#4f7a2e', BLUE = '#1f3fd1', ORANGE = '#c25b12', BLACK = '#111'

const PUBLIC6 = ['B1TEL', 'B4FP', 'B4CW', 'B4CP', 'B4RW', 'B1CS']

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

/** 無圈的文字標籤（用於不需要圓圈的錶：ACMP1、ACMP2、11 個空調箱、泰市場空調、01L01、03L01）。 */
function Lbl({ x, y, text, value, color = BLUE, uncertain, onClick, tip }: {
  x: number; y: number; text: string; value: string; color?: string
  uncertain?: boolean; onClick?: () => void; tip?: string
}) {
  return (
    <g onClick={onClick} style={{ cursor: onClick ? 'pointer' : 'default' }}>
      {tip && <title>{tip}</title>}
      <text x={x} y={y} textAnchor="middle" fontSize={13} fill={color}>
        <tspan fontWeight={600}>{text}</tspan>{'　'}{value}{uncertain && <Q />}
      </text>
    </g>
  )
}

export default function MeterDiagram({ byCode, kpi, calib, tenant, kids, onMeter, onTenant }: Props) {
  const u = (code: string) => byCode[code]?.usage ?? null
  /** 第 3 段（飯店使用度數）的度數校正值，與度數校正表 欄位＝度數校正 同源；缺值顯示「缺讀值」而非 0 */
  const sec2 = calib?.screens.find(s => s.title.startsWith('③'))?.sections[0]
  const cal = (key: string): number | null => {
    const row = sec2?.rows.find(r => r.label === '度數校正')
    return row?.values[key] ?? null
  }
  const fc = (x: number | null) => (x == null ? '缺讀值' : fmt(x, 1))
  // 檢核：泰市場 6 錶 + 4AHR + 4HARF + 飯店－泰市場 應等於 ACB3（校正後），誤差 0.2 內
  const sixKeys = ['4HEPA', '4HEPB', '4HERD', '4HERE', 'B1HELD', 'THAI-EXT']
  const sixVals = sixKeys.map(k => cal(k))
  const chkParts = [...sixVals, cal('4AHR'), cal('4HARF'), cal('M')]
  const chkSum = chkParts.every(x => x != null) ? chkParts.reduce<number>((a, b) => a + (b ?? 0), 0) : null
  const acb3Cal = cal('ACB3度數')
  const chkDiff = chkSum == null || acb3Cal == null ? null : chkSum - acb3Cal
  const chkTip = chkDiff == null ? '校正檢核：缺讀值，無法檢核' :
    `校正檢核：泰市場 6 錶＋4AHR＋4HARF＋飯店－泰市場 ＝ ${fmt(chkSum, 1)}；ACB3 校正後 ${fmt(acb3Cal, 1)}；差 ${chkDiff.toFixed(2)}（${Math.abs(chkDiff) <= 0.2 ? '通過' : '超過 0.2'}）`
  /** 校正後度數：後端 calibrated（第一段 cal1、第三段 cal3）；沒有校正值時退回原值。 */
  const c = (code: string) => byCode[code]?.calibrated ?? byCode[code]?.usage ?? null
  const s = (items: DashMeter[]) => (items.length ? items.reduce((a, b) => a + (b.usage ?? 0), 0) : null)
  const m = (code: string) => (byCode[code] ? () => onMeter(byCode[code]) : undefined)
  const f = (x?: number | null) => fmt(x ?? null, 1)
  const pub = kpi['pub.total'] ?? null
  const pubMall = pub == null ? null : pub * 0.35
  const pubHotel = pub == null ? null : pub * 0.65
  const ext = s(kids('ACB1', 'ext'))
  const airBox = s(kids('ACMP1', 'acbox'))

  // ── 待確認判斷 ──
  const pubMeters = PUBLIC6.map(code => byCode[code]).filter((x): x is DashMeter => Boolean(x))
  const pubSix = pubMeters.length === PUBLIC6.length ? s(pubMeters) : null
  const pubUnsure = pub == null || pubSix == null || Math.abs(pub - pubSix) > 0.05
  const pubTip = `公共電盤 6 錶原值合計 ${f(pubSix)}；商場 35% ${f(pubMall)}、飯店 65% ${f(pubHotel)}`

  const thaiAc = kpi['cal3.ACMP2_THAI'] ?? null
  const thaiUnsure = thaiAc == null
  const thaiTip = `泰市場空調 ＝ ACMP2 原值的 10% ＋ 第三段校正差 ＝ ${f(thaiAc)}`

  const totalsUnsure = pubUnsure || thaiUnsure

  // MOF 方框統一顯示台電帳單計費度數（2026-12-11 依 Samuel 指示）；無帳單時才退回 MOF 錶抄表用量
  const mof = kpi['bill.kwh'] ?? u('MOF') ?? null
  // 商場組成（與後端 f3.mall 相同的校正後數字，逐項列出）
  const pub65 = pub == null ? null : pub * 0.65
  const acb1 = kpi['cal1.ACB1'] ?? null
  const acb1Net = acb1 == null || pub65 == null ? null : acb1 - pub65
  const mallParts: (number | null)[] = [acb1Net, kpi['cal3.ACMP1'] ?? null, kpi['cal3.01L01'] ?? null,
    kpi['cal3.03L01'] ?? null, kpi['cal2.thai'] ?? null, kpi['cal3.ACMP2_THAI'] ?? null]
  const mallSum = mallParts.every(x => x != null) ? mallParts.reduce<number>((a, b) => a + (b ?? 0), 0) : null
  const mallUnsure = mallSum == null || kpi['f3.mall'] == null || Math.abs(mallSum - (kpi['f3.mall'] ?? 0)) > 0.05
  // 總空調 ACB2 ＝ 四支空調分錶校正後合計（應等於 CAM 校正後；各錶四捨五入到 0.1，容許 0.5 度）
  const acParts = [kpi['cal3.ACMP1'], kpi['cal3.01L01'], kpi['cal3.03L01'], kpi['cal3.ACMP2']]
  const acb2Cal = c('ACB2')
  // 沒有台電帳單時無法校正，不顯示 0
  const acReady = kpi['cal1.CAM'] != null
  const acSum = acReady && acParts.every(x => x != null) ? acParts.reduce<number>((a, b) => a + (b ?? 0), 0) : null
  const acUnsure = acReady && (acSum == null || Math.abs(acSum - (kpi['cal1.CAM'] ?? 0)) > 0.5)
  const f3Total = kpi['f3.total'] ?? null
  const gap = mof == null || f3Total == null ? null : mof - f3Total

  return (
    <svg viewBox="0 0 1000 1012" width="100%" style={{ maxWidth: 1000, display: 'block', margin: '0 auto', background: '#fff' }}>
      {/* MOF */}
      <Node x={500} y={45} w={240} h={56} label="MOF 總電錶（台電）" value={f(mof)} color={RED} onClick={m('MOF')} />
      {/* 外圈 */}
      <ellipse cx={500} cy={420} rx={440} ry={320} fill="none" stroke={RED} strokeWidth={4} />
      {/* 總空調 CAM / ACB2 */}
      <ellipse cx={500} cy={215} rx={265} ry={110} fill="none" stroke={BLUE} strokeWidth={3} />
      <text x={500} y={140} textAnchor="middle" fontSize={20} fontWeight={700} fill={RED}>總空調 CAM ／ ACB2</text>
      <text x={500} y={162} textAnchor="middle" fontSize={14} fill="#222">CAM {f(c('CAM'))}　｜　ACB2 {f(acb2Cal)}</text>
      <text x={520} y={178} fontSize={11} fill="#888">ACB2 抄表原值 {f(u('ACB2'))}</text>
      {/* 商場 / 飯店 分界線 */}
      <line x1={500} y1={100} x2={500} y2={740} stroke={BLACK} strokeWidth={3} />

      {/* 商場側（無圈標籤） */}
      <Lbl x={375} y={196} text="商場空調 ACMP1" value={f(c('ACMP1'))} onClick={m('ACMP1')} />
      <Lbl x={375} y={224} text="商場11個空調箱" value={f(airBox)} />
      <Lbl x={375} y={252} text="01L01" value={f(c('01L01'))} onClick={m('01L01')} />
      <Lbl x={375} y={280} text="03L01" value={f(c('03L01'))} onClick={m('03L01')} />

      {/* 飯店側（無圈標籤） */}
      <Lbl x={625} y={196} text="飯店空調 ACMP2" value={f(c('ACMP2'))} onClick={m('ACMP2')} />
      <Lbl x={625} y={224} text="泰市場空調 ACMP2×10%" value={f(thaiAc)} uncertain={thaiUnsure} tip={thaiTip} />

      {/* 商場錶 ACB1 */}
      <text x={240} y={385} textAnchor="middle" fontSize={24} fontWeight={700} fill={GREEN}>商場錶 ACB1</text>
      <text x={240} y={408} textAnchor="middle" fontSize={14} fill="#222">{f(c('ACB1'))}</text>
      <Node x={250} y={456} w={210} label="公共電盤 6 盤合計" value={f(pub)} color={GREEN}
        uncertain={pubUnsure} tip={pubTip} />
      <Node x={250} y={516} w={210} label="基地台" value={f(ext)} color={GREEN} />
      <Node x={250} y={576} w={210} label="充電樁" value={f(kpi['ev.kwh'])} color={GREEN} onClick={() => undefined} />
      {/* 專櫃：不計入商場總度數（虛線） */}
      <Node x={360} y={640} w={220} h={50} label="各專櫃小電錶＋緊急電錶＋餐車電錶" value={f(tenant.power_kwh)} color={GREEN}
        dashed onClick={onTenant} uncertain tip="專櫃度數為營業輸入的計費資料，未經校正，待營業確認" />
      {/* 公共電盤 6 盤（原值） */}
      <rect x={20} y={640} width={160} height={150} fill="#fff" stroke="#888" />
      <text x={100} y={658} textAnchor="middle" fontSize={12} fontWeight={600} fill="#333">公共裝置用電六個表</text>
      {PUBLIC6.map((code, i) => (
        <text key={code} x={28} y={678 + i * 18} fontSize={12} fill="#333" onClick={m(code)} style={{ cursor: byCode[code] ? 'pointer' : 'default' }}>
          {code} {f(u(code))}
        </text>
      ))}
      <text x={100} y={790} textAnchor="middle" fontSize={11} fill={GREEN}>
        合計 {f(pub)}{pubUnsure && <Q />}
      </text>

      {/* 飯店錶 ACB3 */}
      <text x={800} y={330} textAnchor="middle" fontSize={24} fontWeight={700} fill={BLACK}>飯店錶 ACB3</text>
      <g>
        <title>{chkTip}</title>
        <text x={800} y={352} textAnchor="middle" fontSize={14} fill="#222">{fc(acb3Cal)}</text>
      </g>
      <Node x={760} y={410} w={320} h={56} label="飯店－泰市場 使用度數（校正後）" value={fc(cal('M'))} />
      {/* 泰市場 6 錶（校正後，與度數校正表同源） */}
      <text x={670} y={456} textAnchor="middle" fontSize={13} fontWeight={600} fill={ORANGE}>
        泰市場 6 錶（校正後）　校正後合計 {fc(cal('N'))}
      </text>
      <Node x={610} y={492} w={112} label="4HEPA 泰市場" value={fc(cal('4HEPA'))} color={ORANGE} onClick={m('4HEPA')} />
      <Node x={730} y={492} w={112} label="4HERE 泰市場" value={fc(cal('4HERE'))} color={ORANGE} onClick={m('4HERE')} />
      <Node x={610} y={552} w={112} label="4HEPB 外場" value={fc(cal('4HEPB'))} color={ORANGE} onClick={m('4HEPB')} />
      <Node x={730} y={552} w={112} label="B1HELD 點心房" value={fc(cal('B1HELD'))} color={ORANGE} onClick={m('B1HELD')} />
      <Node x={610} y={612} w={112} label="4HERD 廚房內場" value={fc(cal('4HERD'))} color={ORANGE} onClick={m('4HERD')} />
      <Node x={730} y={612} w={112} label="THAI-EXT 廚房" value={fc(cal('THAI-EXT'))} color={ORANGE} onClick={m('THAI-EXT')} />
      {/* 飯店四樓（校正後） */}
      <Node x={850} y={488} w={100} h={50} label="4AHR 宴會廳" value={fc(cal('4AHR'))} onClick={m('4AHR')} />
      <Node x={850} y={548} w={100} h={50} label="4HARF 戶外花園" value={fc(cal('4HARF'))} onClick={m('4HARF')} />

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
      <text x={20} y={915} fontSize={12} fill={RED}>紅色「?」＝數字待確認。數字以校正後為準；泰市場 6 錶與度數校正表同源。</text>

      {/* 商場組成（校正後） */}
      <text x={20} y={945} fontSize={13} fill="#222">
        商場組成（校正後）：ACB1−公共65% {f(acb1Net)} ＋ ACMP1 {f(kpi['cal3.ACMP1'])} ＋ 01L01 {f(kpi['cal3.01L01'])} ＋ 03L01 {f(kpi['cal3.03L01'])}
      </text>
      <text x={20} y={968} fontSize={13} fill="#222">
        ＋ 泰市場 {f(kpi['cal2.thai'])} ＋ ACMP2×10% {f(kpi['cal3.ACMP2_THAI'])} ＝ {f(mallSum)}{mallUnsure && <Q />}
      </text>
      {/* 總空調組成（校正後） */}
      <text x={20} y={995} fontSize={13} fill="#222">
        {acReady
          ? `總空調 ACB2 ＝ ACMP1 ${f(kpi['cal3.ACMP1'])} ＋ 01L01 ${f(kpi['cal3.01L01'])} ＋ 03L01 ${f(kpi['cal3.03L01'])} ＋ ACMP2 ${f(kpi['cal3.ACMP2'])} ＝ ${f(acSum)}`
          : '總空調 ACB2 ＝ ACMP1 ＋ 01L01 ＋ 03L01 ＋ ACMP2'}
        <tspan fontSize={11} fill="#888">{acReady ? '（校正後，等於 CAM；' : '（尚無台電帳單，無法校正；'}{`抄表原值 ${f(u('ACB2'))}）`}</tspan>{acUnsure && <Q />}
      </text>
    </svg>
  )
}

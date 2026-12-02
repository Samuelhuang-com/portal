"""
報修模組 PPT 匯出 — 獨立 Router
======================================
路由前綴：/repair/ppt-export
  POST /export  → 觸發匯出，回傳 .pptx StreamingResponse

支援模組：
  module="dazhi"  → 大直工務部
  module="luqun"  → 樂群商場工務報修

投影片順序（固定）：
  0. Cover（封面，更新年月）
  1. 3.1 報修統計
  2. 3.2 結案時間
  3. 3.3 報修類型圖：樂群、大直皆為類別每月堆疊長條（原生 PowerPoint 圖表，手動圖例）
  4. 3.3 報修類型各類別（表格）
  5. Dashboard 報修類型分布（matplotlib 圓餅）
  6. 3.4 本月客房報修表（≤20 列/頁）
  7. 報修金額統計
  8. 未完成附表－飯店（≤20 列/頁）
"""

import logging
import os
from datetime import date as _date, datetime
from io import BytesIO
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies import get_current_user
from app.models.user import User

logger = logging.getLogger("repair_ppt_export")

router = APIRouter(prefix="/repair/ppt-export", tags=["報修 PPT 匯出"])

TEMPLATE_PATH = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "static",
        "pptx_templates",
        "hotel_report_template.pptx",
    )
)

# dazhi (hotel) module uses IHG Fion template
IHG_TEMPLATE_PATH = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "static",
        "pptx_templates",
        "hotel_report_template_ihg.pptx",
    )
)

ROWS_PER_SLIDE = 14  # 每頁最多行數（12pt 字 × 26pt 列高，確保不超出頁面）

# ─── 報修類別 MD 內容對照表（靜態參考，對應附圖一）────────────────────────────
# None 表示該列為區隔標題（無 MD 內容），以深藍底色呈現
_REPAIR_CATEGORY_MD: list = [
    ("建築", "連續壁／外觀玻璃／外觀門窗／電梯／手扶梯／招牌／植栽"),
    ("衛廁", "馬桶／洗手槽／烘手機／哺給乳室／衛生紙架／淋浴間／浴簾／吹風機"),
    (
        "消防",
        "偵煙感知器／灑水頭／鐵捲門／安全門／緊急廣播系統／煙霧偵測器／"
        "R型受信總機／消防圖控／緊急消防加壓送水泵",
    ),
    ("空調", "主機／送風機／冷卻水塔／補風機／分離式冷氣／導流風機"),
    ("機電", "機房／緊急發電機／不斷電系統／鍋爐"),
    ("給排水", "漏水／水塔／污水處理／排水系統／截油槽"),
    ("排煙", "靜電機／水洗機／截油槽／排煙管／排風扇"),
    ("監控", "CCTV／監控主機"),
    ("弱電", "交換機／電話／網路／插座"),
    ("照明", "建築外觀／燈具"),
    ("停車", "車牌辨識／自動繳費機／柵欄機"),
    ("其他", "人流計數器／入金機"),
    ("專櫃", None),  # ← 區隔標題列，無 MD 內容
    ("凍&藏類設備", "冰箱（冷凍＆藏）／凍庫／飲料機／製冰機"),
    ("內裝", "天花板／牆壁／地板／門／窗簾／遮光簾／紗簾／家具／櫃子／地毯／保險箱"),
    ("廚房&吧台設備", "蒸烤爐／洗碗機／封口機／洗杯機／層架／插蚊燈／熱水壺／咖啡機"),
    ("會議設備", "宴會顯示器／投影機／電視／影音設備"),
    ("瓦斯類設備", "天然氣緊急遮斷系統／熱盤櫃／單口爐／雙口爐"),
    (
        "公區",
        "電扶梯、商場、停車場／機廳／廚場／飯店、LOBBY／" "4F接待區／4F餐台／各層梯廳",
    ),
    ("後勤空間", "辦公室／儲藏室／員工餐區／更衣室"),
]


# ═══════════════════════════════════════════════════════
# Request schema
# ═══════════════════════════════════════════════════════


class RepairPptBody(BaseModel):
    module: str  # "dazhi" | "luqun"
    year: int
    month: int  # 報表月份（客房報修表 / 未完成附表用）


# ═══════════════════════════════════════════════════════
# Internal helpers — matplotlib charts
# ═══════════════════════════════════════════════════════


def _cjk_font() -> Optional[str]:
    """回傳可用的 CJK 字型名稱，找不到回傳 None。"""
    try:
        import matplotlib.font_manager as fm

        _PRIORITY = [
            "Microsoft JhengHei",
            "Microsoft JhengHei UI",
            "PMingLiU",
            "MingLiU",
            "DFKai-SB",
            "Microsoft YaHei",
            "Microsoft YaHei UI",
            "SimHei",
            "SimSun",
            "PingFang TC",
            "PingFang SC",
            "Heiti TC",
            "Noto Sans CJK TC",
            "Noto Sans CJK SC",
            "WenQuanYi Micro Hei",
        ]
        available = {f.name for f in fm.fontManager.ttflist}
        found = next((fn for fn in _PRIORITY if fn in available), None)
        if found:
            return found
        keywords = (
            "jhenghei",
            "mingliu",
            "dfkai",
            "yahei",
            "simhei",
            "pingfang",
            "heiti",
            "noto",
            "cjk",
            "wenquanyi",
            "chinese",
            "gothic",
            "mincho",
        )
        return next(
            (
                f.name
                for f in fm.fontManager.ttflist
                if any(k in f.name.lower() for k in keywords)
            ),
            None,
        )
    except Exception:
        return None


def _setup_mpl():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    font = _cjk_font()
    if font:
        plt.rcParams["font.family"] = font
    plt.rcParams["axes.unicode_minus"] = False
    return plt


def _make_pareto_chart(type_rows: list) -> Optional[BytesIO]:
    """柏拉圖：Bar（深/淺藍）+ 累計折線 + 80% 虛線，回傳 PNG BytesIO。"""
    try:
        plt = _setup_mpl()
        # 排序、過濾 0 件
        rows = sorted(
            [r for r in type_rows if r.get("row_total", 0) > 0],
            key=lambda r: -r["row_total"],
        )
        if not rows:
            return None
        labels = [r["type"] for r in rows]
        counts = [r["row_total"] for r in rows]
        total = sum(counts)
        running = 0
        cum_pct = []
        for c in counts:
            running += c
            cum_pct.append(round(running / total * 100) if total else 0)

        C_BRAND = "#1B3A5C"
        C_LIGHT = "#4BA8E8"
        C_RED = "#c0392b"

        fig, ax1 = plt.subplots(figsize=(10.5, 3.8), dpi=130)
        fig.patch.set_facecolor("white")

        bar_colors = [C_BRAND if p <= 80 else C_LIGHT for p in cum_pct]
        bars = ax1.bar(range(len(labels)), counts, color=bar_colors, width=0.65)
        ax1.set_xticks(range(len(labels)))
        ax1.set_xticklabels(labels, fontsize=8, rotation=30, ha="right")
        ax1.set_ylabel("件數", fontsize=8, color=C_BRAND)
        ax1.tick_params(axis="y", labelsize=8)
        ax1.set_ylim(0, max(counts) * 1.3)
        # Bar 數字標籤
        for bar, v in zip(bars, counts):
            ax1.text(
                bar.get_x() + bar.get_width() / 2,
                bar.get_height() + max(counts) * 0.02,
                str(v),
                ha="center",
                va="bottom",
                fontsize=7,
                color=C_BRAND,
            )

        ax2 = ax1.twinx()
        ax2.plot(
            range(len(labels)),
            cum_pct,
            color=C_RED,
            marker="o",
            markersize=4,
            linewidth=2,
            zorder=5,
        )
        ax2.set_ylabel("累計 %", fontsize=8, color=C_RED)
        ax2.set_ylim(0, 110)
        ax2.tick_params(axis="y", labelsize=8, colors=C_RED)
        # 折線數字標籤
        for i, p in enumerate(cum_pct):
            ax2.text(
                i,
                p + 3,
                f"{p}%",
                ha="center",
                va="bottom",
                fontsize=7,
                color=C_RED,
                fontweight="bold",
            )
        # 80% 虛線
        ax2.axhline(y=80, color=C_RED, linestyle="--", linewidth=1.2, alpha=0.7)
        ax2.text(len(labels) - 0.5, 82, "80%", color=C_RED, fontsize=8)

        ax1.grid(axis="y", linestyle="--", linewidth=0.4, color="#dddddd", zorder=0)
        ax1.set_title(
            "報修類型柏拉圖分析", fontsize=10, fontweight="bold", color=C_BRAND, pad=6
        )

        # 圖例色塊
        from matplotlib.patches import Patch

        legend_elements = [
            Patch(facecolor=C_BRAND, label="累計 ≤ 80%（重點）"),
            Patch(facecolor=C_LIGHT, label="累計 > 80%（次要）"),
        ]
        ax1.legend(
            handles=legend_elements, fontsize=7, loc="upper right", framealpha=0.7
        )

        fig.tight_layout(pad=0.8)
        buf = BytesIO()
        fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
        buf.seek(0)
        plt.close(fig)
        return buf
    except Exception as e:
        logger.warning("Pareto chart error: %s", e, exc_info=True)
        return None


def _make_pie_chart(type_rows: list) -> Optional[BytesIO]:
    """
    類型分布圓餅圖，回傳 PNG BytesIO。
    百分比標籤直接取 service 計算的 cum_pct（= row_total / len(year_cases) * 100），
    與前端 3.3 報修類型 TAB「年度佔比」欄口徑完全一致。
    """
    try:
        plt = _setup_mpl()
        rows = [r for r in type_rows if r.get("row_total", 0) > 0]
        if not rows:
            return None
        rows.sort(key=lambda r: -r["row_total"])
        labels = [r["type"] for r in rows]
        sizes = [r["row_total"] for r in rows]
        cum_pcts = [r.get("cum_pct", 0) for r in rows]  # 與 3.3 TAB 同口徑
        COLORS = [
            "#1B3A5C",
            "#4BA8E8",
            "#F5A623",
            "#2ECC71",
            "#E74C3C",
            "#9B59B6",
            "#1ABC9C",
            "#E67E22",
            "#3498DB",
            "#34495E",
            "#F39C12",
            "#27AE60",
            "#8E44AD",
            "#D35400",
        ]
        colors = [COLORS[i % len(COLORS)] for i in range(len(labels))]

        LABEL_THRESHOLD = 5.0  # cum_pct >= 5% 才顯示外部標籤

        fig, ax = plt.subplots(figsize=(9, 4.5), dpi=130)
        fig.patch.set_facecolor("white")

        # 外部類別名稱：僅大 slice 顯示
        outer_labels = [
            lb if pct >= LABEL_THRESHOLD else "" for lb, pct in zip(labels, cum_pcts)
        ]
        # autopct=None：改為事後用 cum_pct 手動標注
        wedges, texts = ax.pie(
            sizes,
            labels=outer_labels,
            colors=colors,
            pctdistance=0.72,
            labeldistance=1.13,
            startangle=90,
            textprops={"fontsize": 10.5},
        )
        for txt in texts:
            txt.set_fontsize(10.5)

        # 手動在 slice 內側標注 cum_pct（與 TAB 年度佔比一致）
        import numpy as np

        _start = 90.0
        for wedge, pct in zip(wedges, cum_pcts):
            if pct < LABEL_THRESHOLD:
                continue
            angle = (wedge.theta1 + wedge.theta2) / 2
            x = 0.72 * np.cos(np.radians(angle))
            y = 0.72 * np.sin(np.radians(angle))
            ax.text(
                x,
                y,
                f"{pct}%",
                ha="center",
                va="center",
                fontsize=10,
                color="white",
                fontweight="bold",
            )

        # 圖例：顯示件數 + 年度佔比（與 TAB 欄位對齊）
        ax.legend(
            wedges,
            [f"{lb}（{sz}件，{pct}%）" for lb, sz, pct in zip(labels, sizes, cum_pcts)],
            loc="center left",
            bbox_to_anchor=(1.0, 0.5),
            fontsize=10.5,
            framealpha=0.8,
        )
        ax.set_title(
            "報修類型分布", fontsize=13, fontweight="bold", color="#1B3A5C", pad=6
        )
        ax.axis("equal")
        fig.tight_layout(pad=0.5)
        buf = BytesIO()
        fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
        buf.seek(0)
        plt.close(fig)
        return buf
    except Exception as e:
        logger.warning("Pie chart error: %s", e, exc_info=True)
        return None


# ═══════════════════════════════════════════════════════
# Internal helpers — slide builders
# ═══════════════════════════════════════════════════════


def _sanitize(val) -> str:
    s = str(val) if val is not None else "—"
    return (
        s.replace("_x000D_", " ")
        .replace("\r\n", " ")
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("\t", " ")
    )


def _fmt_rate(v) -> str:
    return f"{v}%" if v is not None else "—"


def _fmt_money(v) -> str:
    if v is None or v == 0:
        return "—"
    return f"${v:,.0f}"


def _cut_type_rows_to_month(type_rows: list, month: int) -> list:
    """樂群 3.3 類別表／分布圓餅：只計 1 月～聚焦月份，不含之後月份。

    monthly 只保留 ≤ month 的件數，row_total 與 monthly_detail 同步截斷，
    cum_pct 改為「該類件數 ÷ 期間總件數」（期間＝1 月～聚焦月份）。
    """
    cut = []
    for r in type_rows:
        monthly = {
            m: ((r.get("monthly", {}).get(m, 0) or 0) if m <= month else 0)
            for m in range(1, 13)
        }
        cut.append({
            **r,
            "monthly": monthly,
            "row_total": sum(monthly.values()),
            "monthly_detail": {
                m: v for m, v in r.get("monthly_detail", {}).items() if m <= month
            },
        })
    grand = sum(r["row_total"] for r in cut)
    for r in cut:
        r["cum_pct"] = round(r["row_total"] / grand * 100, 1) if grand else 0.0
    return cut


def _add_monthly_category_native_chart(
    slide, type_rows: list, focus_month: int, x: float, y: float, w: float, h: float, top_n: int = 6
) -> bool:
    """在投影片上插入原生 PowerPoint 堆疊直條圖（可於 PowerPoint 內直接編輯資料）。

    - X 軸：1 月～聚焦月份；每根長條依類別堆疊；件數前 top_n 名各一色，其餘合併為「其他」。
    - 每一個色塊都標示件數（0 不顯示）。
    - 柱頂合計：加一個隱藏的「合計」系列（值 0、無填色），以自訂文字標示當月總數，
      並從圖例移除；它高度為 0，不影響堆疊。
    回傳 False 表示沒有資料，呼叫端改以文字提示。
    """
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement

    rows = sorted(
        [r for r in type_rows if r.get("row_total", 0) > 0],
        key=lambda r: -r["row_total"],
    )
    if not rows or not focus_month:
        return False

    months = list(range(1, focus_month + 1))
    series = [(r["type"], r.get("monthly", {})) for r in rows[:top_n]]
    rest = rows[top_n:]
    if rest:
        series.append((
            "其他",
            {m: sum((r.get("monthly", {}).get(m, 0) or 0) for r in rest) for m in range(1, 13)},
        ))

    def _v(monthly, m):
        return int(monthly.get(m, 0) or 0)

    totals = [sum(_v(mo, m) for _, mo in series) for m in months]

    cd = CategoryChartData(number_format="0")
    cd.categories = [f"{m}月" for m in months]
    for label, monthly in series:
        cd.add_series(label, [_v(monthly, m) for m in months])
    cd.add_series("合計", [0] * len(months))

    LEG_W = 1.7  # 右側手動圖例寬度（英吋）
    chart_w = w - LEG_W
    gf = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_STACKED, Inches(x), Inches(y), Inches(chart_w), Inches(h), cd
    )
    chart = gf.chart
    chart.has_title = False
    chart.font.size = Pt(9)
    chart.has_legend = False  # 圖例改為下方手動繪製（A 方案），不再用 legendEntry 刪除

    plot = chart.plots[0]
    plot.gap_width = 60
    plot.overlap = 100

    BRAND = "1B3A5C"
    palette = ["E53935", "FB8C00", "FDD835", "43A047", "1E88E5", "9E9E9E", "8E24AA"]
    dark_text = {"FDD835"}

    for idx, s in enumerate(plot.series):
        if idx < len(series):
            is_other = series[idx][0] == "其他"
            hexclr = palette[6] if is_other else palette[idx % len(palette)]
            s.format.fill.solid()
            s.format.fill.fore_color.rgb = RGBColor.from_string(hexclr)
            s.format.line.fill.background()
            dl = s.data_labels
            dl.show_value = True
            dl.number_format = "0;-0;;"          # 0 不顯示
            dl.number_format_is_linked = False
            dl.position = XL_LABEL_POSITION.CENTER
            dl.font.size = Pt(8)
            dl.font.color.rgb = RGBColor.from_string(
                BRAND if hexclr in dark_text else "FFFFFF"
            )
        else:  # 隱藏的「合計」系列
            s.format.fill.background()
            s.format.line.fill.background()
            for i, t in enumerate(totals):
                if t == 0:
                    continue
                pdl = s.points[i].data_label
                pdl.position = XL_LABEL_POSITION.INSIDE_BASE
                tf = pdl.text_frame
                tf.text = str(t)
                f = tf.paragraphs[0].runs[0].font
                f.size = Pt(9)
                f.bold = True
                f.color.rgb = RGBColor.from_string(BRAND)

    # 手動圖例（A 方案）：由上而下依堆疊反向排列（最後一個系列在最上），色塊與柱色一致；
    # 不使用 c:legendEntry，因為不同軟體對其 idx 的解讀不一致，會刪錯系列。
    from pptx.enum.shapes import MSO_SHAPE
    legend_x = x + chart_w + 0.15
    legend_y = y + 0.6
    row_h = 0.26
    head = slide.shapes.add_textbox(Inches(legend_x), Inches(legend_y - 0.3), Inches(LEG_W - 0.2), Inches(0.25))
    head.text_frame.margin_left = 0
    hr = head.text_frame.paragraphs[0].add_run()
    hr.text = "類別"
    hr.font.size = Pt(9)
    hr.font.bold = True
    hr.font.color.rgb = RGBColor.from_string(BRAND)
    for k in range(len(series)):
        idx = len(series) - 1 - k
        label = series[idx][0]
        hexclr = palette[6] if label == "其他" else palette[idx % len(palette)]
        yy = legend_y + k * row_h
        sw = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, Inches(legend_x), Inches(yy + 0.05), Inches(0.14), Inches(0.14)
        )
        sw.fill.solid()
        sw.fill.fore_color.rgb = RGBColor.from_string(hexclr)
        sw.line.fill.background()
        tb = slide.shapes.add_textbox(Inches(legend_x + 0.2), Inches(yy), Inches(LEG_W - 0.3), Inches(row_h))
        tf = tb.text_frame
        tf.word_wrap = False
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        r = tf.paragraphs[0].add_run()
        r.text = label
        r.font.size = Pt(9)
        r.font.color.rgb = RGBColor.from_string("333333")

    va = chart.value_axis
    va.minimum_scale = 0
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = RGBColor.from_string("DDDDDD")
    va.major_gridlines.format.line.width = Pt(0.5)
    va.tick_labels.font.size = Pt(8)
    va.has_title = True
    va.axis_title.text_frame.text = "件數"
    va.axis_title.text_frame.paragraphs[0].runs[0].font.size = Pt(8)
    chart.category_axis.tick_labels.font.size = Pt(9)
    return True


def _add_chart_slide(
    prs,
    template_idx: int,
    title: str,
    subtitle: str,
    chart_buf: Optional[BytesIO],
    now_str: str,
    SW: float,
    SH: float,
    title_fn=None,
    native_chart=None,
):
    """Clone template, set title, embed chart image（或由 native_chart 插入原生圖表）。"""
    from app.routers.hotel_overview import (
        _clone_template_slide,
        _set_slide_title,
        _pptx_txt,
    )
    from pptx.util import Inches
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN

    _fn = title_fn or _set_slide_title

    C_BLACK = RGBColor(0x00, 0x00, 0x00)
    C_GRAY = RGBColor(0x88, 0x88, 0x88)

    slide = _clone_template_slide(prs, template_idx)
    _fn(slide, title, "", now_str, SW, SH)
    if subtitle:
        _chart_sub_y = 0.592 if title_fn is not None else 0.52
        _pptx_txt(
            slide,
            subtitle,
            0.35,
            _chart_sub_y,
            SW - 4.5,
            0.22,
            size=10,
            bold=True,
            color=C_BLACK,
        )

    IMG_W = SW - 1.0
    IMG_H = SH - 1.8
    IMG_X = 0.5
    IMG_Y = 1.05
    if native_chart is not None:
        drawn = native_chart(slide, IMG_X, IMG_Y, IMG_W, IMG_H)
    elif chart_buf:
        slide.shapes.add_picture(
            chart_buf, Inches(IMG_X), Inches(IMG_Y), Inches(IMG_W), Inches(IMG_H)
        )
        drawn = True
    else:
        drawn = False
    if not drawn:
        _pptx_txt(
            slide,
            "（本期暫無圖表資料）",
            2.0,
            3.5,
            9.0,
            1.0,
            size=14,
            color=C_GRAY,
            italic=True,
        )
    return slide


def _set_cell_bottom_border(cell, width_pt: float = 2.5, color_hex: str = "1B3A5C"):
    """在 pptx 表格儲存格底部加粗線（lxml XML 操作）。
    OOXML 規範：a:lnB 必須在 tcPr 內的 fill 元素之前，
    所以用 insert(0, ...) 插到最前面而非 SubElement 追加末尾。
    """
    from lxml import etree
    from pptx.oxml.ns import qn as _qn

    width_emu = int(width_pt * 12700)
    tc = cell._tc

    # 取得或建立 tcPr（必須在 txBody 之後）
    tcPr = tc.find(_qn("a:tcPr"))
    if tcPr is None:
        # 插在 txBody 之後
        txBody = tc.find(_qn("a:txBody"))
        idx = list(tc).index(txBody) + 1 if txBody is not None else len(tc)
        tcPr = etree.Element(_qn("a:tcPr"))
        tc.insert(idx, tcPr)

    # 移除已有 lnB
    for existing in tcPr.findall(_qn("a:lnB")):
        tcPr.remove(existing)

    # 建構 lnB 元素
    lnB = etree.Element(_qn("a:lnB"))
    lnB.set("w", str(width_emu))
    lnB.set("cap", "flat")
    lnB.set("cmpd", "sng")
    solidFill = etree.SubElement(lnB, _qn("a:solidFill"))
    srgbClr = etree.SubElement(solidFill, _qn("a:srgbClr"))
    srgbClr.set("val", color_hex)

    # 插到 tcPr 最前面（border 元素必須先於 fill 元素，符合 OOXML schema 順序）
    tcPr.insert(0, lnB)


def _fee_split_cell_style(st: dict, ci: int, n_cols: int, raw: str):
    """網頁「金額統計」配色：標籤與全年欄用列色粗體；「-」灰色；粗體列的月份數值用深藍。"""
    from pptx.dml.color import RGBColor

    row_c = RGBColor.from_string(st["color"])
    if ci == 0 or ci == n_cols - 1:
        return row_c, True
    if raw == "-":
        return RGBColor(0xDD, 0xDD, 0xDD), False
    if st.get("bold"):
        return RGBColor(0x1B, 0x3A, 0x5C), True
    return row_c, False


def _add_table_slides(
    prs,
    template_idx: int,
    title: str,
    subtitle: str,
    columns: list,
    rows: list,
    now_str: str,
    SW: float,
    SH: float,
    max_rows: int = ROWS_PER_SLIDE,
    sep_after_rows: list = None,
    title_fn=None,
    font_pt: int = 12,
):
    """Clone 1+ slides, build generic table (≤ max_rows per page).
    sep_after_rows: 0-based data row indices (not counting header) that get a thick bottom border.
    """
    from app.routers.hotel_overview import (
        _clone_template_slide,
        _set_slide_title,
        _pptx_cell,
        _pptx_header_row,
        _pptx_txt,
    )
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN

    _fn = title_fn or _set_slide_title

    C_DARK = RGBColor(0x1B, 0x3A, 0x5C)
    C_ROW_ALT = RGBColor(0xEE, 0xF5, 0xFB)
    C_GRAY = RGBColor(0x88, 0x88, 0x88)
    _ALIGN = {"right": PP_ALIGN.RIGHT, "center": PP_ALIGN.CENTER}

    TABLE_Y = 0.95
    TABLE_H = SH - TABLE_Y - 0.45
    TABLE_W = SW - 0.8

    pages = [rows[i : i + max_rows] for i in range(0, max(len(rows), 1), max_rows)]
    total_pages = len(pages)

    for pg_idx, pg_rows in enumerate(pages):
        slide = _clone_template_slide(prs, template_idx)
        pg_sub = (
            subtitle
            if total_pages == 1
            else f"{subtitle}　第 {pg_idx + 1} 頁／共 {total_pages} 頁　（共 {len(rows)} 筆）"
        )
        _fn(slide, title, "", now_str, SW, SH)
        if pg_sub:
            _sub_y = 0.592 if title_fn is not None else 0.52
            _pptx_txt(
                slide,
                pg_sub,
                0.35,
                _sub_y,
                SW - 4.5,
                0.22,
                size=10,
                bold=True,
                color=RGBColor(0x00, 0x00, 0x00),
            )

        if not pg_rows or not columns:
            _pptx_txt(
                slide,
                "（本期暫無資料）",
                2.0,
                3.5,
                9.0,
                1.0,
                size=14,
                color=C_GRAY,
                italic=True,
            )
            continue

        n_cols = len(columns)
        n_rows = len(pg_rows) + 1
        tbl = slide.shapes.add_table(
            n_rows,
            n_cols,
            Inches(0.4),
            Inches(TABLE_Y),
            Inches(TABLE_W),
            Inches(TABLE_H),
        ).table

        used = 0.0
        for ci, col in enumerate(columns):
            w = col.get("width", TABLE_W / n_cols)
            if ci == n_cols - 1:
                w = max(TABLE_W - used, 0.3)
            tbl.columns[ci].width = Inches(w)
            used += w

        for ci, col in enumerate(columns):
            _pptx_cell(tbl, 0, ci, col.get("label", col["key"]), bold=True)
        _pptx_header_row(tbl, n_cols, size=font_pt)

        for ri, row in enumerate(pg_rows, 1):
            # 支援列級別顏色覆寫（_row_bg / _row_fg），不覆寫則用預設交替色
            _override_bg = row.get("_row_bg")
            _override_fg = row.get("_row_fg")
            bg = (
                _override_bg
                if _override_bg is not None
                else (C_ROW_ALT if ri % 2 == 0 else None)
            )
            fg = _override_fg if _override_fg is not None else C_DARK
            for ci, col in enumerate(columns):
                raw = _sanitize(row.get(col["key"], ""))
                align = _ALIGN.get(col.get("align", "left"))
                # 第一欄（統計項目）：使用 bold，其餘正常
                is_first = ci == 0
                _st = row.get("_style")
                fg_c, is_first = (
                    _fee_split_cell_style(_st, ci, n_cols, raw) if _st else (fg, is_first)
                )
                bg_c = None if _st else bg
                _pptx_cell(
                    tbl, ri, ci, raw, fg=fg_c, bg=bg_c, size=font_pt, align=align, bold=is_first
                )

        tbl.rows[0].height = Pt(34)
        for ri in range(1, n_rows):
            tbl.rows[ri].height = Pt(26)

        # 分隔粗線：在指定資料列底部加粗線（0-based，不含 header）
        if sep_after_rows:
            # 換算到本頁的區域索引：pg_rows 是整體 rows 的切片
            page_start = pg_idx * max_rows
            for sep_idx in sep_after_rows:
                local_idx = sep_idx - page_start  # 在本頁中的 0-based 位置
                tbl_row_idx = local_idx + 1  # +1 for header row
                if 1 <= tbl_row_idx < n_rows:
                    for ci in range(n_cols):
                        _set_cell_bottom_border(
                            tbl.cell(tbl_row_idx, ci), width_pt=2.5, color_hex="1B3A5C"
                        )


# 合併頁：明細「標題」欄僅 3.40 吋，過長會換行撐高列高頂破版面 → 截斷字數
_DC_TITLE_MAX = 20


def _add_fee_counter_combo_slide(
    prs,
    template_idx: int,
    title: str,
    subtitle: str,
    fee_cols: list,
    fee_rows: list,
    dc_caption: str,
    dc_cols: list,
    dc_rows: list,
    now_str: str,
    SW: float,
    SH: float,
    title_fn=None,
    sep_after_rows: list = None,
    fee_font_pt: int = 12,
):
    """一頁兩表：上半「報修金額統計」、下半「扣款專櫃明細」。

    刻意不改 `_add_table_slides`（該函式被二十餘處共用，改它風險過大）。
    回傳「本頁放不下的明細列」，由呼叫端自行接續頁；全放得下則回傳 []。
    """
    from app.routers.hotel_overview import (
        _clone_template_slide,
        _set_slide_title,
        _pptx_cell,
        _pptx_header_row,
        _pptx_txt,
    )
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN

    _fn = title_fn or _set_slide_title
    C_DARK = RGBColor(0x1B, 0x3A, 0x5C)
    C_ROW_ALT = RGBColor(0xEE, 0xF5, 0xFB)
    _ALIGN = {"right": PP_ALIGN.RIGHT, "center": PP_ALIGN.CENTER}

    TOP_Y = 0.95  # 與 _add_table_slides 的 TABLE_Y 一致
    BOTTOM_Y = SH - 0.45  # 頁尾保留高度亦同
    TABLE_W = SW - 0.8
    HDR_PT, ROW_PT = 34, 26
    GAP = 0.16  # 兩表之間留白
    CAP_H = 0.28  # 下表小標題高度

    slide = _clone_template_slide(prs, template_idx)
    _fn(slide, title, "", now_str, SW, SH)
    if subtitle:
        _sub_y = 0.592 if title_fn is not None else 0.52
        _pptx_txt(
            slide,
            subtitle,
            0.35,
            _sub_y,
            SW - 4.5,
            0.22,
            size=10,
            bold=True,
            color=RGBColor(0x00, 0x00, 0x00),
        )

    def _draw(
        y: float, columns: list, rows: list, sep_after_rows: list = None, font_pt: int = 12
    ) -> float:
        """在指定 y 座標畫一張表，回傳其高度（吋）。"""
        n_cols, n_rows = len(columns), len(rows) + 1
        h = (HDR_PT + len(rows) * ROW_PT) / 72.0
        tbl = slide.shapes.add_table(
            n_rows, n_cols, Inches(0.4), Inches(y), Inches(TABLE_W), Inches(h)
        ).table
        used = 0.0
        for ci, col in enumerate(columns):
            w = col.get("width", TABLE_W / n_cols)
            if ci == n_cols - 1:
                w = max(TABLE_W - used, 0.3)
            tbl.columns[ci].width = Inches(w)
            used += w
        for ci, col in enumerate(columns):
            _pptx_cell(tbl, 0, ci, col.get("label", col["key"]), bold=True)
        _pptx_header_row(tbl, n_cols, size=font_pt)
        for ri, row in enumerate(rows, 1):
            _st = row.get("_style")
            bg = None if _st else (C_ROW_ALT if ri % 2 == 0 else None)
            for ci, col in enumerate(columns):
                raw = _sanitize(row.get(col["key"], ""))
                fg_c, b = (
                    _fee_split_cell_style(_st, ci, n_cols, raw) if _st else (C_DARK, ci == 0)
                )
                _pptx_cell(
                    tbl,
                    ri,
                    ci,
                    raw,
                    fg=fg_c,
                    bg=bg,
                    size=font_pt,
                    align=_ALIGN.get(col.get("align", "left")),
                    bold=b,
                )
        tbl.rows[0].height = Pt(HDR_PT)
        for ri in range(1, n_rows):
            tbl.rows[ri].height = Pt(ROW_PT)
        # 分隔粗線：在指定資料列底部加粗線（0-based，不含 header）
        if sep_after_rows:
            for sep_idx in sep_after_rows:
                if 0 <= sep_idx < len(rows):
                    for ci in range(n_cols):
                        _set_cell_bottom_border(
                            tbl.cell(sep_idx + 1, ci), width_pt=2.5, color_hex="1B3A5C"
                        )
        return h

    fee_h = _draw(TOP_Y, fee_cols, fee_rows, sep_after_rows, font_pt=fee_font_pt)

    # 下表可容納幾列；連一列都放不下就整批丟到續頁
    dc_y = TOP_Y + fee_h + GAP + CAP_H
    cap = int(((BOTTOM_Y - dc_y) * 72.0 - HDR_PT) // ROW_PT)
    if cap < 1:
        return list(dc_rows)

    shown, rest = dc_rows[:cap], dc_rows[cap:]
    _cap_txt = (
        dc_caption
        if not rest
        else f"{dc_caption}（本頁 {len(shown)} 筆，其餘見次頁）"
    )
    _pptx_txt(
        slide,
        _cap_txt,
        0.40,
        TOP_Y + fee_h + GAP,
        TABLE_W,
        CAP_H,
        size=11,
        bold=True,
        color=C_DARK,
    )
    _draw(dc_y, dc_cols, shown)
    return rest


# ═══════════════════════════════════════════════════════
# Annual matrix helpers — 年度計劃表投影片
# ═══════════════════════════════════════════════════════

# 狀態 → (符號, bg RGBColor, fg RGBColor)
_MATRIX_STATUS_STYLE = None  # 延遲初始化（需 pptx 匯入）


def _matrix_status_style():
    """回傳狀態樣式對照表（lazy init）。"""
    global _MATRIX_STATUS_STYLE
    if _MATRIX_STATUS_STYLE is not None:
        return _MATRIX_STATUS_STYLE
    from pptx.dml.color import RGBColor as _R

    _MATRIX_STATUS_STYLE = {
        "completed": ("✓", _R(0xE8, 0xF5, 0xE9), _R(0x27, 0x7D, 0x27)),  # 綠底綠字
        "in_progress": ("○", _R(0xFF, 0xFB, 0xE6), _R(0xD4, 0x88, 0x06)),  # 黃底橙字
        "scheduled": ("○", _R(0xFF, 0xFB, 0xE6), _R(0xD4, 0x88, 0x06)),  # 同上
        "unscheduled": ("△", _R(0xFF, 0xF4, 0xE6), _R(0xFA, 0x8C, 0x16)),  # 淡橙底橙字
        "overdue": ("✗", _R(0xFF, 0xF2, 0xF0), _R(0xCF, 0x13, 0x22)),  # 紅底紅字
        "no_data": ("?", _R(0xFA, 0xFA, 0xFA), _R(0xAA, 0xAA, 0xAA)),  # 灰底灰字
        "non_month": ("", None, _R(0xDD, 0xDD, 0xDD)),  # 空白
        "no_frequency": ("", None, _R(0xDD, 0xDD, 0xDD)),  # 空白
    }
    return _MATRIX_STATUS_STYLE


# 狀態 → (符號, bg RGBColor, fg RGBColor) — 與 Portal 網頁「年度計劃表」Tab
# （MallPeriodicMaintenance / PeriodicMaintenance / FullBuildingMaintenance 的
#  MATRIX_CELL_CFG / ANNUAL_CELL_STYLE）完全一致的 9 種狀態樣式。
# 2026-08-27：三個保養模組的年度計劃表投影片（含飯店週期保養）一律走這一套；
# _matrix_status_style()（cell_style="legacy"）只剩非年度計劃表的舊投影片在用。
_MATRIX_STATUS_STYLE_PORTAL = None  # 延遲初始化（需 pptx 匯入）


def _matrix_status_style_portal():
    """回傳與 Portal 網頁年度計劃表 Tab 一致的狀態樣式對照表（9 種狀態，lazy init）。"""
    global _MATRIX_STATUS_STYLE_PORTAL
    if _MATRIX_STATUS_STYLE_PORTAL is not None:
        return _MATRIX_STATUS_STYLE_PORTAL
    from pptx.dml.color import RGBColor as _R

    # 2026-08-27 會議裁示：待執行改用同心圓 ◎（U+25CE，文字符號，可自由上紅／綠）。
    # ⭕ 是彩色 emoji、顏色寫死紅色且沒有綠色版本，不能用。逾期維持 🔴 實心圓 ——
    # 實心 vs 同心正好對應「已經逾期」與「還沒到期」。
    # 「未排定」與「應做未排」合併成同一個黃問號（兩個狀態仍分開）。
    _MATRIX_STATUS_STYLE_PORTAL = {
        "completed": ("✅", _R(0xF6, 0xFF, 0xED), _R(0x52, 0xC4, 0x1A)),  # 已完成
        "overdue": ("🔴", _R(0xFF, 0xF1, 0xF0), _R(0xC0, 0x39, 0x2B)),  # 逾期
        "in_progress": ("🔵", _R(0xE6, 0xF4, 0xFF), _R(0x18, 0x90, 0xFF)),  # 進行中
        "scheduled": ("◎", _R(0xFF, 0xF1, 0xF0), _R(0xC0, 0x39, 0x2B)),  # 當月待執行
        "future_due": ("◎", _R(0xF0, 0xFB, 0xE3), _R(0x38, 0x9E, 0x0D)),  # 未來待執行
        "unscheduled": ("?", _R(0xFF, 0xFB, 0xE6), _R(0xFA, 0xAD, 0x14)),  # 應做未排
        "no_data": ("?", _R(0xFF, 0xFB, 0xE6), _R(0xFA, 0xAD, 0x14)),  # 應做未排
        "no_frequency": ("∅", _R(0xF5, 0xF5, 0xF5), _R(0xCC, 0xCC, 0xCC)),  # 頻率未設
        "non_month": ("─", _R(0xFA, 0xFA, 0xFA), _R(0xAA, 0xAA, 0xAA)),  # 非本月
    }
    return _MATRIX_STATUS_STYLE_PORTAL


# 年度計劃表圖例（2026-08-27 會議裁示）：順序固定，「非本月」排最後；
# 「未排定」與「應做未排」共用黃問號，圖例只列一項「應做未排」。
_ANNUAL_LEGEND_ITEMS = [
    ("completed",    "已完成"),
    ("overdue",      "逾期"),
    ("in_progress",  "進行中"),
    ("scheduled",    "當月待執行"),
    ("future_due",   "未來待執行"),
    ("no_data",      "應做未排"),
    ("no_frequency", "頻率未設"),
    ("non_month",    "非本月"),
]


def _pptx_runs_txt(slide, segments, x, y, w, h, size=10, bold=True):
    """同一行文字、多個 run 各自上色（圖例用）。

    segments = [(text, RGBColor 或 None), ...]。_pptx_txt 只能整段一個顏色，
    圖例的符號必須跟格子同色（2026-08-27 會議要求），所以另外開一支。
    """
    from pptx.util import Inches, Pt

    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = False
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    para = tf.paragraphs[0]
    for text, color in segments:
        run = para.add_run()
        run.text = text
        run.font.size = Pt(size)
        run.font.bold = bold
        if color is not None:
            run.font.color.rgb = color
    return box


def _pptx_matrix_cell_portal(tbl, row, col, symbol, date_text, fg, bg, size=12):
    """Portal 年度計劃表儲存格：狀態符號（大字）+ 排定日期（小字，選填）兩行呈現。"""
    from pptx.util import Inches, Pt
    from pptx.enum.text import PP_ALIGN

    cell = tbl.cell(row, col)
    if bg:
        cell.fill.solid()
        cell.fill.fore_color.rgb = bg
    cell.margin_left = Inches(0.02)
    cell.margin_right = Inches(0.02)
    cell.margin_top = Inches(0.02)
    cell.margin_bottom = Inches(0.02)
    tf = cell.text_frame
    tf.word_wrap = False
    tf.clear()

    p0 = tf.paragraphs[0]
    p0.alignment = PP_ALIGN.CENTER
    r0 = p0.add_run()
    r0.text = symbol
    r0.font.name = "微軟正黑體"
    r0.font.size = Pt(size)
    r0.font.bold = True
    if fg:
        r0.font.color.rgb = fg

    if date_text:
        p1 = tf.add_paragraph()
        p1.alignment = PP_ALIGN.CENTER
        r1 = p1.add_run()
        r1.text = date_text
        r1.font.name = "微軟正黑體"
        r1.font.size = Pt(max(size - 4, 6))
        r1.font.bold = False
        if fg:
            r1.font.color.rgb = fg


def _get_annual_matrix_rows(module: str, year: int, db) -> list:
    """
    依模組取得年度計劃表資料，回傳統一格式的 list。
    每筆: {"source": str, "category": str, "task_name": str,
           "frequency": str, "cells": [{month, status}, ...]}
    dazhi   → hotel periodic-maintenance (PMSchedule)
    luqun   → mall periodic-maintenance (MallPMSchedule)
              + full-building-maintenance (FullBldgPMSchedule)
    """
    results = []

    if module == "dazhi":
        # ── 飯店週期保養 ───────────────────────────────────────────────────
        # 2026-07-14 修正：直接重用網頁版 hotel/periodic-maintenance「年度計劃表」
        # Tab 的真實運算邏輯（get_annual_matrix），與 luqun 分支（商場／全棟）
        # 2026-07-13 的修正同一手法，確保 PPT 匯出的狀態判斷（8 種狀態：
        # completed/overdue/in_progress/scheduled/unscheduled/non_month/
        # no_data/no_frequency）與 Portal 頁面 100% 一致，不再另外維護一份
        # 只判得出 4～5 種狀態、且缺少 scheduled_date 的簡化邏輯。
        from app.routers.periodic_maintenance import get_annual_matrix

        hotel_matrix = get_annual_matrix(year=year, category=None, db=db)
        for row in hotel_matrix.rows:
            results.append(
                {
                    "source": "飯店週期保養",
                    "category": row.category,
                    "task_name": row.task_name,
                    "frequency": row.frequency or "",
                    "cells": [
                        {
                            "month": c.month,
                            "status": c.status,
                            "scheduled_date": c.scheduled_date,
                        }
                        for c in row.cells
                    ],
                }
            )

    else:  # luqun — 商場週期保養 + 全棟例行維護
        # 2026-07-13 修正：直接重用網頁版「年度計劃表」Tab 的真實運算邏輯
        # （get_mall_annual_matrix / get_full_bldg_annual_matrix），確保 PPT
        # 匯出的狀態判斷與 Portal 頁面完全一致（8 種狀態：completed/overdue/
        # in_progress/scheduled/unscheduled/non_month/no_data/no_frequency），
        # 不再另外維護一份會漂移的簡化邏輯（原版只判得出 4～5 種狀態，
        # 且缺少 scheduled_date，與網頁顯示不符）。
        from app.routers.mall_periodic_maintenance import get_mall_annual_matrix
        from app.routers.full_building_maintenance import (
            get_full_bldg_annual_matrix,
        )

        mall_matrix = get_mall_annual_matrix(year=year, category=None, db=db)
        for row in mall_matrix.rows:
            results.append(
                {
                    "source": "商場週期保養",
                    "category": row.category,
                    "task_name": row.task_name,
                    "frequency": row.frequency or "",
                    "cells": [
                        {
                            "month": c.month,
                            "status": c.status,
                            "scheduled_date": c.scheduled_date,
                        }
                        for c in row.cells
                    ],
                }
            )

        fb_matrix = get_full_bldg_annual_matrix(year=year, category=None, db=db)
        for row in fb_matrix.rows:
            results.append(
                {
                    "source": "全棟例行維護",
                    "category": row.category,
                    "task_name": row.task_name,
                    "frequency": row.frequency or "",
                    "parent_no": row.parent_no,
                    "parent_name": row.parent_name,
                    "child_no": row.child_no,
                    "cells": [
                        {
                            "month": c.month,
                            "status": c.status,
                            "scheduled_date": c.scheduled_date,
                        }
                        for c in row.cells
                    ],
                }
            )

    return results


_ANNUAL_SEVERITY = {
    "overdue": 0, "scheduled": 1, "no_data": 2, "unscheduled": 3,
    "future_due": 4, "no_frequency": 5, "non_month": 6,
}


def _aggregate_annual_status(statuses: list) -> str:
    """母項彙總規則，與後端 annual-matrix 的 _aggregate_status 相同。"""
    if all(s == "completed" for s in statuses):
        return "completed"
    if any(s in ("completed", "in_progress") for s in statuses):
        return "in_progress"
    return min(statuses, key=lambda s: _ANNUAL_SEVERITY.get(s, 99))


def _annual_natural_key(s: str):
    """母項排序：數字依大小（1、2、10），「待定」固定最後。"""
    import re
    if s == "待定":
        return (2, ())
    return (0, tuple((0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"(\d+)", s) if p))


_ANNUAL_TEXT_KEYS = ("category", "child_text", "task_name", "frequency")


def _annual_row_height_pt(row: dict, columns: list) -> float:
    """依文字換行估算列高（pt），與 renderer 設定的列高一致，供分頁用。"""
    import math
    lines = 1
    for col in columns:
        key = col["key"]
        if key not in _ANNUAL_TEXT_KEYS:
            continue
        text = str(row.get(key, "") or "")
        width = sum(0.1667 if ord(ch) > 0x2E80 else 0.092 for ch in text)
        usable = max(col.get("width", 1.0) - 0.2, 0.2)
        if width:
            lines = max(lines, math.ceil(width / usable))
    if any(c.get("scheduled_date") for c in row.get("cells", [])):
        lines = max(lines, 2)  # 月格有排定日期時，符號下方還有一行小字
    return max(26.0, lines * 14.4 + 6.0)


def _paginate_annual_rows(rows: list, columns: list, avail_in: float) -> list:
    """依列高累計分頁：超過可用高度就轉下一頁（不再固定 ROWS_PER_SLIDE 列）。"""
    avail_pt = avail_in * 72
    pages, cur, used = [], [], 0.0
    for r in rows:
        h = _annual_row_height_pt(r, columns)
        if cur and used + h > avail_pt:
            pages.append(cur)
            cur, used = [], 0.0
        cur.append(r)
        used += h
    if cur or not pages:
        pages.append(cur)
    return pages


def _group_annual_rows_by_parent(rows: list) -> list:
    """
    全棟年度計劃表：依「項目(母)」分組，母項／子項分兩欄顯示。
    每組先輸出母項彙總列（is_parent=True，各月格＝子項該月狀態彙總），其後接子項列。
    所有列都帶 _gid（分組鍵）與 parent_label（母項欄文字），分頁後仍能正確合併儲存格。
    舊資料沒有母項 → 歸入「待定」，並排在最後。
    """
    groups: dict = {}
    for r in rows:
        key = (r.get("parent_no") or "").strip() or "待定"
        g = groups.setdefault(key, {"parent_name": "", "children": []})
        if not g["parent_name"]:
            g["parent_name"] = (r.get("parent_name") or "").strip()
        g["children"].append(r)
    out: list = []
    for parent_no, g in sorted(groups.items(), key=lambda kv: _annual_natural_key(kv[0])):
        children = g["children"]
        head = f"{parent_no}　{g['parent_name']}" if g["parent_name"] else parent_no
        label = f"{head}（{len(children)} 項）"
        cells = []
        for m in range(1, 13):
            sts = [c["status"] for ch in children for c in ch.get("cells", [])
                   if c["month"] == m and c["status"] != "non_month"]
            cells.append({
                "month": m,
                "status": _aggregate_annual_status(sts) if sts else "non_month",
                "scheduled_date": None,
            })
        out.append({
            "is_parent": True, "_gid": parent_no, "parent_label": label,
            "category": "", "child_text": "各月彙總", "frequency": "", "cells": cells,
        })
        for ch in children:
            child_no = (ch.get("child_no") or "").strip()
            name = ch.get("task_name", "")
            out.append(dict(
                ch, _gid=parent_no, parent_label=label,
                child_text=f"{child_no}　{name}" if child_no else name,
            ))
    return out


def _add_annual_matrix_slide(
    prs,
    template_idx: int,
    title: str,
    subtitle: str,
    matrix_rows: list,
    now_str: str,
    SW: float,
    SH: float,
    title_fn=None,
    task_col_label: str = "項目名稱",
    cell_style: str = "legacy",
    matrix_year: int = 0,
    grouped: bool = False,
):
    """
    年度計劃表矩陣投影片。
    每格依狀態顯示符號 + 對應底色，超過 ROWS_PER_SLIDE 自動分頁。

    cell_style:
      - "legacy"    （預設，飯店 dazhi 投影片沿用）：5 種狀態、符號 ✓/○/✗/△/?，
                      維持既有樣式不變（受保護，見 feedback_hotel_ppt_protected）。
      - "portal_v2" （商場 luqun 投影片專用，2026-07-13 新增）：與 Portal 網頁
                      「年度計劃表」Tab 完全一致的 8 種狀態圖示/顏色，並在符號下方
                      附排定日期小字。
    task_col_label 為第二欄標題（dazhi 沿用「項目名稱」；luqun 改為「保養項目」，
    與 Portal 網頁欄位標題一致）。
    """
    from app.routers.hotel_overview import (
        _clone_template_slide,
        _set_slide_title,
        _pptx_cell,
        _pptx_header_row,
        _pptx_txt,
    )
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN

    _fn = title_fn or _set_slide_title  # IHG: _set_ihg_slide_title

    C_DARK = RGBColor(0x1B, 0x3A, 0x5C)
    C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
    C_ROW_ALT = RGBColor(0xF7, 0xF9, 0xFC)
    C_PARENT_BG = RGBColor(0xE8, 0xEE, 0xF5)
    C_GRAY = RGBColor(0x88, 0x88, 0x88)
    STYLE = (
        _matrix_status_style_portal()
        if cell_style == "portal_v2"
        else _matrix_status_style()
    )

    CELL_SIZE = 12  # 字體 pt（與其他內頁一致）
    TABLE_Y = 0.95
    TABLE_H = SH - TABLE_Y - 0.45
    TABLE_W = SW - 0.8

    # 欄位寬度：類別(0.90) + 項目名稱(2.40) + 頻率(0.70) + 12×月份(auto)
    W_CAT = 0.90
    W_PARENT = 1.50 if grouped else 0.0
    W_TASK = 2.00 if grouped else 2.40
    W_FREQ = 0.70
    W_AVAIL = TABLE_W - W_CAT - W_PARENT - W_TASK - W_FREQ
    W_MON = round(W_AVAIL / 12, 3)  # 每月欄寬（最後一欄 auto）

    if grouped:
        columns = [
            {"key": "category", "label": "類別", "width": W_CAT, "align": "left"},
            {"key": "parent_label", "label": "母項", "width": W_PARENT, "align": "left"},
            {"key": "child_text", "label": "子項", "width": W_TASK, "align": "left"},
            {"key": "frequency", "label": "頻率", "width": W_FREQ, "align": "center"},
        ]
    else:
        columns = [
            {"key": "category", "label": "類別", "width": W_CAT, "align": "left"},
            {"key": "task_name", "label": task_col_label, "width": W_TASK, "align": "left"},
            {"key": "frequency", "label": "頻率", "width": W_FREQ, "align": "center"},
        ]
    for m in range(1, 13):
        columns.append(
            {"key": f"m{m}", "label": f"{m}月", "width": W_MON, "align": "center"}
        )

    if grouped:
        matrix_rows = _group_annual_rows_by_parent(matrix_rows)

    if grouped:
        pages = _paginate_annual_rows(matrix_rows, columns, TABLE_H - 34 / 72)
    else:
        pages = [
            matrix_rows[i : i + ROWS_PER_SLIDE]
            for i in range(0, max(len(matrix_rows), 1), ROWS_PER_SLIDE)
        ]
    total_pages = len(pages)

    for pg_idx, pg_rows in enumerate(pages):
        slide = _clone_template_slide(prs, template_idx)
        _page_suffix = (
            "" if total_pages == 1
            else f"　第 {pg_idx + 1} 頁／共 {total_pages} 頁"
        )
        pg_sub = f"{subtitle}{_page_suffix}"
        _fn(slide, title, "", now_str, SW, SH)
        if cell_style == "portal_v2":
            # 2026-08-27：圖例的符號必須跟格子同色（原本整串黑字，使用者反映看不出對應）
            _sub_y2 = 0.592 if title_fn is not None else 0.52
            _BLACK = RGBColor(0x00, 0x00, 0x00)
            _segs = [(f"{subtitle}　狀態：", _BLACK)]
            for _k, _label in _ANNUAL_LEGEND_ITEMS:
                _sym, _sbg, _sfg = STYLE.get(_k, ("", None, C_GRAY))
                _segs.append((_sym, _sfg))
                _segs.append((f"{_label}　", _BLACK))
            if _page_suffix:
                _segs.append((_page_suffix, _BLACK))
            _pptx_runs_txt(slide, _segs, 0.35, _sub_y2, SW - 4.5, 0.22, size=10)
        elif pg_sub:
            _sub_y2 = 0.592 if title_fn is not None else 0.52
            _pptx_txt(
                slide,
                pg_sub,
                0.35,
                _sub_y2,
                SW - 4.5,
                0.22,
                size=10,
                bold=True,
                color=RGBColor(0x00, 0x00, 0x00),
            )

        if not pg_rows:
            _pptx_txt(
                slide,
                "（本期暫無保養排程資料）",
                2.0,
                3.5,
                9.0,
                1.0,
                size=14,
                color=C_GRAY,
                italic=True,
            )
            continue

        n_cols = len(columns)
        n_rows = len(pg_rows) + 1
        tbl = slide.shapes.add_table(
            n_rows,
            n_cols,
            Inches(0.4),
            Inches(TABLE_Y),
            Inches(TABLE_W),
            Inches(TABLE_H),
        ).table

        used = 0.0
        for ci, col in enumerate(columns):
            w = col.get("width", TABLE_W / n_cols)
            if ci == n_cols - 1:
                w = max(TABLE_W - used, 0.3)
            tbl.columns[ci].width = Inches(w)
            used += w

        # Header row
        for ci, col in enumerate(columns):
            _pptx_cell(tbl, 0, ci, col["label"], bold=True)
        _pptx_header_row(tbl, n_cols, size=CELL_SIZE)

        # 母項欄合併：每組在本頁內的列區間（1-based，對應 tbl 的資料列 index）
        _gid_span: dict = {}
        for _i, _r in enumerate(pg_rows, 1):
            _g = _r.get("_gid")
            if _g is None:
                continue
            if _g not in _gid_span:
                _gid_span[_g] = [_i, _i]
            else:
                _gid_span[_g][1] = _i

        # Data rows
        _ALIGN_MAP = {"right": PP_ALIGN.RIGHT, "center": PP_ALIGN.CENTER}
        for ri, row in enumerate(pg_rows, 1):
            row_bg = (
                C_PARENT_BG if row.get("is_parent")
                else (C_ROW_ALT if ri % 2 == 0 else None)
            )
            for ci, col in enumerate(columns):
                key = col["key"]
                align = _ALIGN_MAP.get(col.get("align", "left"))

                if key.startswith("m") and key[1:].isdigit():
                    m = int(key[1:])
                    cell_info = next(
                        (c for c in row.get("cells", []) if c["month"] == m), None
                    )
                    status = cell_info["status"] if cell_info else "non_month"
                    # 2026-08-27：待執行的紅／綠依「格子月份是不是當月」決定 ——
                    # 當月＝紅◎（該做了），非當月＝綠◎（排定日期還沒到）。
                    # 排定日期已過的後端會給 overdue，不會走到這裡。
                    if status == "scheduled" and cell_style == "portal_v2":
                        _tdy = _date.today()
                        _yr = matrix_year or _tdy.year
                        if not (_yr == _tdy.year and m == _tdy.month):
                            status = "future_due"
                    sym, s_bg, s_fg = STYLE.get(status, ("", None, C_GRAY))
                    bg = s_bg if s_bg is not None else row_bg
                    if cell_style == "portal_v2":
                        _pptx_matrix_cell_portal(
                            tbl,
                            ri,
                            ci,
                            sym,
                            cell_info.get("scheduled_date") if cell_info else None,
                            fg=s_fg,
                            bg=bg,
                            size=CELL_SIZE,
                        )
                    else:
                        _pptx_cell(
                            tbl,
                            ri,
                            ci,
                            sym,
                            fg=s_fg,
                            bg=bg,
                            size=CELL_SIZE,
                            align=PP_ALIGN.CENTER,
                            bold=(status == "completed"),
                        )
                else:
                    text = _sanitize(row.get(key, ""))
                    if key == "parent_label":
                        # 只在組內第一列（本頁）寫母項文字，其餘列留空由合併儲存格覆蓋
                        _first = _gid_span.get(row.get("_gid"), [0, 0])[0] == ri
                        text = _sanitize(row.get("parent_label", "")) if _first else ""
                    _pptx_cell(
                        tbl,
                        ri,
                        ci,
                        text,
                        fg=C_DARK,
                        bg=(C_PARENT_BG if key == "parent_label" else row_bg),
                        size=CELL_SIZE,
                        align=align,
                        bold=(ci == 0) or bool(row.get("is_parent")),
                    )

        if grouped:
            _pcol = next(ci for ci, col in enumerate(columns) if col["key"] == "parent_label")
            for _gs, _ge in _gid_span.values():
                if _ge > _gs:
                    tbl.cell(_gs, _pcol).merge(tbl.cell(_ge, _pcol))

        tbl.rows[0].height = Pt(34)
        for ri in range(1, n_rows):
            tbl.rows[ri].height = Pt(_annual_row_height_pt(pg_rows[ri - 1], columns) if grouped else 26)


# ═══════════════════════════════════════════════════════
# 商場週期保養統計 helpers（luqun 專用）
# ═══════════════════════════════════════════════════════


def _make_mall_pm_stats_table(
    db, year: int, freq_type: str
) -> tuple[list[dict], list[dict]]:
    """
    商場週期保養年度統計 — 橫向格式（統計項目為列，月份為欄）。

    - 固定顯示全年 12 個月欄位
    - 無資料的月份（all zeros）欄位填 "—"
    - 回傳 (cols, rows)：直接傳給 _add_table_slides()

    freq_type: "monthly" | "quarterly" | "yearly"
    """
    from app.routers.mall_periodic_maintenance import _calc_year_matrix

    matrix = _calc_year_matrix(db, year, freq_type)
    all_months = matrix.months  # 固定 12 個月，不過濾

    # 若全年完全無資料，回傳空（整張投影片跳過）
    if not any(m.period_total > 0 or m.prev_carry_over > 0 for m in all_months):
        return [], []

    # 判斷每個月是否有意義的資料（有資料 = 顯示實際值；無資料 = 顯示 "—"）
    def _has_data(m) -> bool:
        return (
            m.period_total > 0 or m.prev_carry_over > 0 or m.prev_resolved_in_period > 0
        )

    # ── 欄寬：固定 12 月份，統計項目欄 2.20"，月份欄平均，合計欄自動填滿 ────
    TABLE_W = 12.50
    ITEM_W = 2.20
    month_w = max(0.65, min(0.90, (TABLE_W - ITEM_W - 1.00) / 12))

    cols: list[dict] = [
        {"key": "item", "label": "統計項目", "width": ITEM_W, "align": "left"}
    ]
    for m in all_months:
        cols.append(
            {
                "key": f"m{m.month}",
                "label": f"{m.month}月",
                "width": month_w,
                "align": "center",
            }
        )
    cols.append({"key": "total", "label": "合計", "align": "center"})

    # ── 合計：僅加總有資料的月份 ───────────────────────────────────────────
    active = [m for m in all_months if _has_data(m)]
    sum_total = sum(m.period_total for m in active)
    sum_done = sum(m.period_completed for m in active)
    full_rate = f"{round(sum_done / sum_total * 100, 1):.1f}%" if sum_total else "—"

    def _r(label: str, fn, total_val) -> dict:
        """fn(m) 被呼叫時，無資料月份傳回 '—'。"""
        row: dict = {"item": label}
        for m in all_months:
            row[f"m{m.month}"] = fn(m) if _has_data(m) else "—"
        row["total"] = total_val
        return row

    # ── 2026-09-07 依使用者指示：三種頻率一律不顯示累計未結案三列 ────────────
    # （截至上月底累計未結案數／其中本月已結案數／累計項目完成率）
    # ⚠️ 網頁只有「每月維護」TAB 隱藏，每季／每年仍顯示——PPT 與網頁在這點上
    #    刻意不一致，是使用者裁示，不要「順手對齊」回去。
    rows: list[dict] = [
        _r("本月週期保養項目數", lambda m: str(m.period_total), str(sum_total)),
        _r("本月週期保養完成數", lambda m: str(m.period_completed), str(sum_done)),
        _r(
            "本月週期保養完成率",
            lambda m: (f"{m.period_rate:.1f}%" if m.period_rate is not None else "—"),
            full_rate,
        ),
        # 2026-09-07 新增，對齊網頁的「本期未完成項目」列
        # （PPT 既有列一律以「本月」開頭，故此處用「本月未完成項目」）
        _r(
            "本月未完成項目",
            lambda m: str(m.period_total - m.period_completed),
            str(sum_total - sum_done),
        ),
    ]
    return cols, rows


_MALL_PM_FREQ_LABELS = {
    "monthly": "每月維護",
    "quarterly": "每季維護",
    "yearly": "每年維護",
}


def _make_fb_pm_stats_table(
    db, year: int, freq_type: str
) -> tuple[list[dict], list[dict]]:
    """
    # Full-building-maintenance version of _make_mall_pm_stats_table.
    商場週期保養年度統計 — 橫向格式（統計項目為列，月份為欄）。

    - 固定顯示全年 12 個月欄位
    - 無資料的月份（all zeros）欄位填 "—"
    - 回傳 (cols, rows)：直接傳給 _add_table_slides()

    freq_type: "monthly" | "quarterly" | "yearly"
    """
    from app.routers.full_building_maintenance import _calc_year_matrix

    matrix = _calc_year_matrix(db, year, freq_type)
    all_months = matrix.months  # 固定 12 個月，不過濾

    # 若全年完全無資料，回傳空（整張投影片跳過）
    if not any(m.period_total > 0 or m.prev_carry_over > 0 for m in all_months):
        return [], []

    # 判斷每個月是否有意義的資料（有資料 = 顯示實際值；無資料 = 顯示 "—"）
    def _has_data(m) -> bool:
        return (
            m.period_total > 0 or m.prev_carry_over > 0 or m.prev_resolved_in_period > 0
        )

    # ── 欄寬：固定 12 月份，統計項目欄 2.20"，月份欄平均，合計欄自動填滿 ────
    TABLE_W = 12.50
    ITEM_W = 2.20
    month_w = max(0.65, min(0.90, (TABLE_W - ITEM_W - 1.00) / 12))

    cols: list[dict] = [
        {"key": "item", "label": "統計項目", "width": ITEM_W, "align": "left"}
    ]
    for m in all_months:
        cols.append(
            {
                "key": f"m{m.month}",
                "label": f"{m.month}月",
                "width": month_w,
                "align": "center",
            }
        )
    cols.append({"key": "total", "label": "合計", "align": "center"})

    # ── 合計：僅加總有資料的月份 ───────────────────────────────────────────
    active = [m for m in all_months if _has_data(m)]
    sum_total = sum(m.period_total for m in active)
    sum_done = sum(m.period_completed for m in active)
    full_rate = f"{round(sum_done / sum_total * 100, 1):.1f}%" if sum_total else "—"

    def _r(label: str, fn, total_val) -> dict:
        """fn(m) 被呼叫時，無資料月份傳回 '—'。"""
        row: dict = {"item": label}
        for m in all_months:
            row[f"m{m.month}"] = fn(m) if _has_data(m) else "—"
        row["total"] = total_val
        return row

    # ── 2026-09-07 依使用者指示：三種頻率一律不顯示累計未結案三列 ────────────
    # （截至上月底累計未結案數／其中本月已結案數／累計項目完成率）
    # ⚠️ 網頁只有「每月維護」TAB 隱藏，每季／每年仍顯示——PPT 與網頁在這點上
    #    刻意不一致，是使用者裁示，不要「順手對齊」回去。
    rows: list[dict] = [
        _r("本月週期保養項目數", lambda m: str(m.period_total), str(sum_total)),
        _r("本月週期保養完成數", lambda m: str(m.period_completed), str(sum_done)),
        _r(
            "本月週期保養完成率",
            lambda m: (f"{m.period_rate:.1f}%" if m.period_rate is not None else "—"),
            full_rate,
        ),
        # 2026-09-07 新增，對齊網頁的「本期未完成項目」列
        # （PPT 既有列一律以「本月」開頭，故此處用「本月未完成項目」）
        _r(
            "本月未完成項目",
            lambda m: str(m.period_total - m.period_completed),
            str(sum_total - sum_done),
        ),
    ]
    return cols, rows


# ═══════════════════════════════════════════════════════
# 週期保養「明細」helpers（逾期明細 / 本期未完成項目）
# 2026-08-20 新增：接在各「年度統計」表格投影片之後（luqun）
# 2026-09-14 新增 `_PM_DETAIL_MODES`（標題／metric 對照），供飯店版共用；
#            mall / fb 的行為與呼叫端一行都沒動。飯店版另見
#            `_make_hotel_pm_detail_table()`（多了 incomplete 口徑）。
# ═══════════════════════════════════════════════════════

# source → (投影片標題前綴, router module 路徑)
_PM_OVERDUE_SOURCES = {
    "mall": ("商場週期保養", "app.routers.mall_periodic_maintenance"),
    "fb": ("全棟例行維護", "app.routers.full_building_maintenance"),
    "hotel": ("飯店週期保養", "app.routers.periodic_maintenance"),
}

# mode → (標題後綴, 端點 metric, 無資料時的提示文字)
# overdue    ：2026-08-20 的既有口徑（metric=period_total 再篩 status=="逾期"）
# incomplete ：本期應保養但尚未完成（含逾期／進行中／已排程／待排程），
#              數字與「年度統計」表的「本月未完成項目」那一列對得起來
# ⚠️ 目前只有飯店版在用這張表，而且**只用 incomplete**：
#    飯店的「逾期明細」頁 2026-09-14 已依裁示移除（逾期是未完成的子集、狀態欄已標出）。
#    overdue 這一列留著是為了要回復時改一個字就好，不是還有人在呼叫。
#    mall / fb 走 `_make_pm_overdue_table()`，那支的 metric 是寫死的，不讀這張表。
_PM_DETAIL_MODES = {
    "overdue": ("逾期明細", "period_total", "無逾期項目"),
    "incomplete": ("本期未完成項目", "period_incomplete", "無未完成項目"),
}


def _pm_detail_cols() -> list[dict]:
    """明細表的 8 欄，與三個 PM 模組網頁矩陣格 Drawer 的 columns 一一對應。

    每次回傳新的 list —— `_add_table_slides()` 不會改它，但共用同一個物件遲早出事。
    """
    return [
        {"key": "period_month", "label": "保養月份", "width": 0.95, "align": "center"},
        {"key": "category", "label": "類別", "width": 0.85, "align": "center"},
        {"key": "task_name", "label": "保養項目", "width": 3.60, "align": "left"},
        {"key": "frequency", "label": "頻率", "width": 0.70, "align": "center"},
        {"key": "scheduled_date_full", "label": "排定日期", "width": 1.15, "align": "center"},
        {"key": "status", "label": "狀態", "width": 0.80, "align": "center"},
        {"key": "executor_name", "label": "執行人員", "width": 1.40, "align": "left"},
        {"key": "result_note", "label": "備註", "align": "left"},
    ]


def _make_pm_overdue_table(
    db, year: int, month: int, freq_type: str, source: str
) -> tuple[list[dict], list[dict]]:
    """
    週期保養逾期明細 — 欄位與網頁矩陣格 Drawer 完全一致（8 欄）。

    資料源就是網頁 Drawer 打的那支端點函式 `get_year_matrix_items()`
    （metric="period_total"），篩出 status == "逾期" 的列。狀態判定不在這裡重寫，
    以免與網頁分歧——2026-08-20 才把該端點的狀態統一成模組 STATUS_LABELS 五態。

    ⚠️ 範圍是「報告月份」而非整年（Samuel 2026-08-20 決定），與上方
    「年度統計」表格的 12 個月不同，副標題必須寫明月份。

    無逾期時回傳一列「無逾期項目」而不是空 rows：空 rows 會讓
    `_add_table_slides()` 印出「（本期暫無資料）」，語意是「查不到資料」，
    與「查得到、但沒有逾期」是兩回事。

    ⚠️ **飯店（source="hotel"）走 `_make_hotel_pm_detail_table()`**：這一支固定
       `metric="period_total"`，出不了飯店要的「本期未完成項目」口徑。
    """
    import importlib

    if source not in _PM_OVERDUE_SOURCES:
        raise ValueError(f"未知的 source：{source}")
    _, mod_path = _PM_OVERDUE_SOURCES[source]
    mod = importlib.import_module(mod_path)

    payload = mod.get_year_matrix_items(
        year=year,
        month=month,
        metric="period_total",
        frequency_type=freq_type,
        db=db,
    )
    overdue = [it for it in payload.get("items", []) if it.get("status") == "逾期"]
    overdue.sort(key=lambda it: (it.get("scheduled_date_full") or "", it.get("category") or ""))

    # ── 欄位：與 MatrixDetailModal 的 columns 一一對應 ──────────────────────
    cols: list[dict] = _pm_detail_cols()

    if not overdue:
        return cols, [
            {
                "period_month": f"{year}/{month:02d}" if 1 <= month <= 12 else f"{year} 全年",
                "category": "—",
                "task_name": "無逾期項目",
                "frequency": "—",
                "scheduled_date_full": "—",
                "status": "—",
                "executor_name": "—",
                "result_note": "—",
            }
        ]

    rows: list[dict] = []
    for it in overdue:
        rows.append(
            {
                "period_month": it.get("period_month") or "—",
                "category": it.get("category") or "—",
                "task_name": it.get("task_name") or "—",
                "frequency": it.get("frequency") or "—",
                "scheduled_date_full": it.get("scheduled_date_full") or "—",
                "status": it.get("status") or "—",
                "executor_name": it.get("executor_name") or "—",
                "result_note": it.get("result_note") or "—",
            }
        )
    return cols, rows


def _add_pm_overdue_slides(
    prs,
    template_idx: int,
    db,
    source: str,
    freq_label: str,
    freq_type: str,
    year: int,
    month: int,
    now_str: str,
    SW: float,
    SH: float,
) -> None:
    """
    產生一組「逾期明細」投影片，接在對應的「年度統計」表格之後。

    自帶 try/except：逾期明細掛掉不該連累已經產出的統計表，也不該讓外層
    誤記成「stats slide failed」。
    """
    title_prefix, _ = _PM_OVERDUE_SOURCES[source]
    # month 沒有 Pydantic 驗證，直接打 API 有可能傳 0（兩個前端呼叫端都會補成當月）。
    # 端點對 month=0 的解讀是「全年」，副標題也要跟著改，不能印出「00月」。
    _range_label = f"{month:02d}月" if 1 <= month <= 12 else "全年"
    try:
        od_cols, od_rows = _make_pm_overdue_table(db, year, month, freq_type, source)
        _add_table_slides(
            prs,
            template_idx,
            title=f"{title_prefix} — {freq_label}逾期明細",
            subtitle=f"{year}年{_range_label}　（範圍：{_range_label}；前頁年度統計為全年 12 個月）",
            columns=od_cols,
            rows=od_rows,
            now_str=now_str,
            SW=SW,
            SH=SH,
        )
    except Exception as _od_e:
        logger.warning(
            "PM overdue slide (%s / %s) failed (skipped): %s",
            title_prefix,
            freq_label,
            _od_e,
            exc_info=True,
        )


# ═══════════════════════════════════════════════════════
# 飯店週期保養「明細」helpers（2026-09-14）
#   —— 與上面 mall / fb 那套刻意分開，理由見 docstring
# ═══════════════════════════════════════════════════════

def _make_hotel_pm_detail_table(
    db, year: int, month: int, freq_type: str, mode: str
) -> tuple[list[dict], list[dict]]:
    """
    飯店週期保養明細（**只列報告月份當月**）— 8 欄，與網頁矩陣格 Drawer 一致。

    資料源就是網頁 Drawer 打的那支端點函式
    `periodic_maintenance.get_year_matrix_items()`：
      mode="incomplete" → metric="period_incomplete"（端點自己算，不在這裡篩）
      mode="overdue"    → metric="period_total"，再篩出 status == "逾期" 的列

    ⭐ **2026-09-14 起這支端點已改成與 `_calc_year_matrix()` 同樣的雙來源**
    （該月 `pm_schedule` 有記錄就用它、沒有才退回 `pm_batch_item`），
    所以這裡直接打它就會與前頁「年度統計」表格的數字對得起來 ——
    這也是網頁 Drawer 與 PPT 保證一致的唯一方法：**不要在這裡另外重算一份**。
    （在那之前，2026/09 統計表 3 筆、端點 0 筆，PPT 印出「無未完成項目」。）

    ⚠️ **範圍是報告月份「當月」，不是全年**（Samuel 2026-09-14 最終裁示）。
       例：報告月份 8 月就只列 8 月的未完成，非當月的不出現；每季／每年頻率同理
       —— 頻率只決定要篩哪一群保養項目，不會把範圍放大成整年。
       所以這一頁的筆數只對得起前頁表格**該月那一格**，不是「合計」欄。
       （month 落在 1~12 之外時端點解讀為全年，副標題也會跟著改。）

    ⚠️ 飯店**不要**走商場那支 `_make_pm_overdue_table()`：那支固定
       `metric="period_total"`，出不了 incomplete 這個口徑。
    """
    from app.routers.periodic_maintenance import get_year_matrix_items

    if mode not in _PM_DETAIL_MODES:
        raise ValueError(f"未知的 mode：{mode}")
    _, _metric, _empty_text = _PM_DETAIL_MODES[mode]

    payload = get_year_matrix_items(
        year=year,
        month=month,
        metric=_metric,
        frequency_type=freq_type,
        db=db,
    )
    items = list(payload.get("items", []))
    if mode == "overdue":
        items = [it for it in items if it.get("status") == "逾期"]
    items.sort(
        key=lambda it: (
            it.get("period_month") or "",
            it.get("category") or "",
            it.get("task_name") or "",
        )
    )

    cols = _pm_detail_cols()

    if not items:
        # 空 rows 會被 `_add_table_slides()` 印成「（本期暫無資料）」＝「查不到資料」，
        # 與「查得到、但沒有未完成」是兩回事。
        return cols, [
            {
                "period_month": (
                    f"{year}/{month:02d}" if 1 <= month <= 12 else f"{year} 全年"
                ),
                "category": "\u2014",
                "task_name": _empty_text,
                "frequency": "\u2014",
                "scheduled_date_full": "\u2014",
                "status": "\u2014",
                "executor_name": "\u2014",
                "result_note": "\u2014",
            }
        ]

    rows: list[dict] = []
    for it in items:
        rows.append(
            {
                "period_month": it.get("period_month") or "\u2014",
                "category": it.get("category") or "\u2014",
                "task_name": it.get("task_name") or "\u2014",
                "frequency": it.get("frequency") or "\u2014",
                "scheduled_date_full": it.get("scheduled_date_full") or "\u2014",
                "status": it.get("status") or "\u2014",
                "executor_name": it.get("executor_name") or "\u2014",
                "result_note": it.get("result_note") or "\u2014",
            }
        )
    return cols, rows


def _add_hotel_pm_detail_slides(
    prs,
    template_idx: int,
    db,
    freq_label: str,
    freq_type: str,
    year: int,
    month: int,
    now_str: str,
    SW: float,
    SH: float,
    mode: str,
    prev_note: str,
    title_fn=None,
) -> None:
    """
    產生一組飯店週期保養明細投影片，接在對應的「年度統計」表格之後。

    ⚠️ 只列**報告月份當月**（Samuel 2026-09-14 最終裁示），與前頁全年 12 個月的
       統計表不同，所以副標題必須寫明月份。

    title_fn：dazhi 走 IHG 模板，**一定要傳 `_set_ihg_slide_title`**，
              否則 `_add_table_slides()` 會退回 `_set_slide_title`，
              標題在 IHG 模板上不會被寫上去（只是空白，不會丟例外）。

    自帶 try/except：明細掛掉不該連累已經產出的統計表。
    """
    title_prefix, _ = _PM_OVERDUE_SOURCES["hotel"]
    _title_suffix, _, _ = _PM_DETAIL_MODES[mode]
    _range_label = f"{month:02d}月" if 1 <= month <= 12 else "全年"
    try:
        d_cols, d_rows = _make_hotel_pm_detail_table(db, year, month, freq_type, mode)
        _add_table_slides(
            prs,
            template_idx,
            title=f"{title_prefix} — {freq_label}{_title_suffix}",
            subtitle=f"{year}年{_range_label}　（範圍：{_range_label}；{prev_note}）",
            columns=d_cols,
            rows=d_rows,
            now_str=now_str,
            SW=SW,
            SH=SH,
            title_fn=title_fn,
        )
    except Exception as _hd_e:
        logger.warning(
            "Hotel PM detail slide (%s / %s) failed (skipped): %s",
            freq_label,
            mode,
            _hd_e,
            exc_info=True,
        )


def _move_slides(prs, first_idx: int, count: int, target_idx: int) -> None:
    """把 [first_idx, first_idx+count) 這一組投影片整組搬到 target_idx 的位置，維持組內順序。

    2026-08-25 新增（未完成附表要排到第 3 頁）。python-pptx 沒有搬移 API，直接操作
    `sldIdLst`，與既有的 `hotel_ppt_export._move_slide_to_end()` 是同一種手法。

    ⚠️ 必須在**所有超連結都套用完之後**才呼叫 —— Z1 索引頁是用 `prs.slides[idx]` 取
       目標物件，先搬會取到別張投影片。超連結本身綁在 slide 的 rId 上、與位置無關，
       搬移不會讓它失效。
    """
    if count <= 0 or first_idx < 0 or first_idx >= len(prs.slides):
        return
    sldIdLst = prs.slides._sldIdLst
    group = list(sldIdLst)[first_idx:first_idx + count]
    if not group:
        return
    for sld_id in group:
        sldIdLst.remove(sld_id)
    # 被搬走的元素若原本排在 target 之前，target 的實際位置要往前修正
    shift = sum(1 for i in range(first_idx, first_idx + count) if i < target_idx)
    insert_at = max(0, target_idx - shift)
    for offset, sld_id in enumerate(group):
        sldIdLst.insert(insert_at + offset, sld_id)


def _add_slide_hyperlink(slide, run, target_slide):
    """Add internal PPT hyperlink to run that jumps to target_slide."""
    from lxml import etree
    from pptx.oxml.ns import qn

    rId = slide.part.relate_to(
        target_slide.part,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide",
    )
    r_elem = run._r
    rPr = r_elem.find(qn("a:rPr"))
    if rPr is None:
        rPr = etree.Element(qn("a:rPr"))
        r_elem.insert(0, rPr)
    for old in rPr.findall(qn("a:hlinkClick")):
        rPr.remove(old)
    hlinkClick = etree.SubElement(rPr, qn("a:hlinkClick"))
    hlinkClick.set(qn("r:id"), rId)


def _make_index_slide(prs, template_idx, link_labels, now_str, SW, SH):
    """Create Z1 index slide. Returns (slide, list_of_runs)."""
    from app.routers.hotel_overview import (
        _clone_template_slide,
        _set_slide_title,
    )
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor

    C_LINK = RGBColor(0x4B, 0xA8, 0xE8)
    slide = _clone_template_slide(prs, template_idx)
    _set_slide_title(slide, "\u5404\u9805\u6e05\u55ae\u9023\u7d50", "", now_str, SW, SH)
    tb = slide.shapes.add_textbox(
        Inches(1.5), Inches(1.6), Inches(SW - 3.0), Inches(SH - 2.5)
    )
    tf = tb.text_frame
    tf.word_wrap = False
    runs = []
    for i, label in enumerate(link_labels):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.space_before = Pt(20)
        run = para.add_run()
        run.text = "\u25b6  " + label
        run.font.size = Pt(22)
        run.font.bold = True
        run.font.color.rgb = C_LINK
        run.font.underline = True
        runs.append(run)
    return slide, runs


def _make_end_slide(prs, template_idx, now_str, SW, SH):
    """Create a simple ending slide."""
    from app.routers.hotel_overview import (
        _clone_template_slide,
        _set_slide_title,
        _pptx_txt,
    )
    from pptx.util import Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN

    slide = _clone_template_slide(prs, template_idx)
    _set_slide_title(slide, "\u7c21\u5831\u7d50\u675f", "", now_str, SW, SH)
    _pptx_txt(
        slide,
        "\u4ee5\u4e0a\u8cc7\u6599\u7531\u7cfb\u7d71\u81ea\u52d5\u751f\u6210\uff0c\u4ee5\u7cfb\u7d71\u6578\u64da\u70ba\u6e96",
        2.0,
        SH / 2 - 0.3,
        SW - 4.0,
        0.6,
        size=14,
        italic=True,
        color=RGBColor(0x88, 0x88, 0x88),
        align=PP_ALIGN.CENTER,
    )
    return slide


# ═══════════════════════════════════════════════════════


def _make_hotel_pm_stats_table(db, year: int, freq_type: str):
    """Hotel periodic maintenance annual stats table (months as columns)."""
    from app.routers.periodic_maintenance import _calc_year_matrix

    matrix = _calc_year_matrix(db, year, freq_type)
    months = matrix.months

    if not any(m.period_total > 0 or m.prev_carry_over > 0 for m in months):
        return [], []

    def _has(m):
        return (
            m.period_total > 0 or m.prev_carry_over > 0 or m.prev_resolved_in_period > 0
        )

    TABLE_W = 12.50
    ITEM_W = 2.20
    mw = max(0.65, min(0.90, (TABLE_W - ITEM_W - 1.00) / 12))

    cols = [
        {
            "key": "item",
            "label": "\u7d71\u8a08\u9805\u76ee",
            "width": ITEM_W,
            "align": "left",
        }
    ]
    for m in months:
        cols.append(
            {
                "key": f"m{m.month}",
                "label": f"{m.month}\u6708",
                "width": mw,
                "align": "center",
            }
        )
    cols.append({"key": "total", "label": "\u5408\u8a08", "align": "center"})

    active = [m for m in months if _has(m)]
    sum_total = sum(m.period_total for m in active)
    sum_done = sum(m.period_completed for m in active)
    fr = f"{round(sum_done/sum_total*100,1):.1f}%" if sum_total else "\u2014"

    def _r(label, fn, tv):
        row = {"item": label}
        for m in months:
            row[f"m{m.month}"] = fn(m) if _has(m) else "\u2014"
        row["total"] = tv
        return row

    # ── 2026-09-10 依使用者指示：三種頻率一律不顯示累計未結案三列 ────────────
    # （截至上月底累計未結案數／其中本月已結案數／累計項目完成率）
    # ⚠️ 網頁只有「每月維護」TAB 隱藏，每季／每年仍顯示——PPT 與網頁在這點上
    #    刻意不一致，是使用者裁示，不要「順手對齊」回去。
    #    與 _make_mall_pm_stats_table / _make_fb_pm_stats_table（[1.96.59]）同規則。
    rows = [
        _r(
            "本月週期保養項目數",
            lambda m: str(m.period_total),
            str(sum_total),
        ),
        _r(
            "本月週期保養完成數",
            lambda m: str(m.period_completed),
            str(sum_done),
        ),
        _r(
            "本月週期保養完成率",
            lambda m: (
                f"{m.period_rate:.1f}%" if m.period_rate is not None else "\u2014"
            ),
            fr,
        ),
        # 2026-09-10 新增，對齊網頁的「本期未完成項目」列
        # （PPT 既有列一律以「本月」開頭，故此處用「本月未完成項目」）
        _r(
            "本月未完成項目",
            lambda m: str(m.period_total - m.period_completed),
            str(sum_total - sum_done),
        ),
    ]
    return cols, rows


def _get_ihg_section_matrix(db, year: int, month: int) -> dict:
    """Query IHG section matrix directly from DB (mirrors /section-matrix API)."""
    from app.models.ihg_room_maintenance import (
        IHGRoomMaintenanceMaster,
        IHGRoomMaintenanceSection,
    )
    from app.routers.ihg_room_maintenance import (
        CANONICAL_ROOMS,
        CANONICAL_ROOM_SET,
        CANONICAL_CATEGORIES,
        _derive_floor,
    )

    month_zf = str(month).zfill(2)
    year_str = str(year)
    master_q = (
        db.query(
            IHGRoomMaintenanceMaster.ragic_id,
            IHGRoomMaintenanceMaster.room_no,
            IHGRoomMaintenanceMaster.floor,
            IHGRoomMaintenanceMaster.maint_date,
        )
        .filter(
            IHGRoomMaintenanceMaster.maint_year == year_str,
            IHGRoomMaintenanceMaster.maint_month == month_zf,
            IHGRoomMaintenanceMaster.room_no.in_(CANONICAL_ROOM_SET),
        )
        .all()
    )
    masters_by_room = {r.room_no: r for r in master_q}
    master_ids = [r.ragic_id for r in master_q]
    secs = (
        (
            db.query(IHGRoomMaintenanceSection)
            .filter(IHGRoomMaintenanceSection.master_ragic_id.in_(master_ids))
            .all()
        )
        if master_ids
        else []
    )
    sec_map: dict = {}
    for s in secs:
        sec_map.setdefault(s.master_ragic_id, {})[s.category] = s.value
    rooms_out = []
    for rno in CANONICAL_ROOMS:
        if rno in masters_by_room:
            mrow = masters_by_room[rno]
            rooms_out.append(
                {
                    "room_no": rno,
                    "floor": mrow.floor,
                    "maint_date": mrow.maint_date,
                    "sections": sec_map.get(mrow.ragic_id, {}),
                    "has_data": True,
                }
            )
        else:
            rooms_out.append(
                {
                    "room_no": rno,
                    "floor": _derive_floor(rno),
                    "maint_date": "",
                    "sections": {},
                    "has_data": False,
                }
            )
    active_cats = [
        c
        for c in CANONICAL_CATEGORIES
        if any(r["sections"].get(c) for r in rooms_out if r["has_data"])
    ]
    # 各類別統計（分母含未執行房間，與 Web /section-matrix API 同口徑）
    _TRI = "▲"
    total_rooms = len(rooms_out)
    category_stats: dict = {}
    for cat in CANONICAL_CATEGORIES:
        v_count = sum(1 for r in rooms_out if r["sections"].get(cat) == "V")
        tri_count = sum(1 for r in rooms_out if r["sections"].get(cat) == _TRI)
        x_count = sum(1 for r in rooms_out if r["sections"].get(cat) == "X")
        rate = round(v_count / total_rooms * 100, 1) if total_rooms > 0 else 0.0
        category_stats[cat] = {
            "v_count": v_count,
            "triangle_count": tri_count,
            "x_count": x_count,
            "rate": rate,
        }
    return {
        "rooms": rooms_out,
        "categories": active_cats or list(CANONICAL_CATEGORIES),
        "category_stats": category_stats,
        "total_rooms": total_rooms,
        "year": year_str,
        "month": month_zf,
    }


def _build_ihg_section_matrix_slides(
    prs,
    template_idx: int,
    title: str,
    subtitle: str,
    matrix_data: dict,
    now_str: str,
    SW: float,
    SH: float,
    title_fn=None,
    max_rows: int = 14,
) -> None:
    """Build IHG section matrix slides with per-cell V/tri/X coloring (web parity)."""
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    from app.routers.hotel_overview import (
        _clone_template_slide,
        _set_slide_title,
        _pptx_cell,
        _pptx_header_row,
        _pptx_txt,
    )

    _fn = title_fn or _set_slide_title

    # Colours matching frontend SECTION_VALUE_CFG
    C_V_BG = RGBColor(0xE8, 0xF5, 0xE9)
    C_V_FG = RGBColor(0x2E, 0x7D, 0x32)
    C_T_BG = RGBColor(0xFF, 0xFD, 0xE7)
    C_T_FG = RGBColor(0xF5, 0x7F, 0x17)
    C_X_BG = RGBColor(0xFC, 0xE4, 0xEC)
    C_X_FG = RGBColor(0xC6, 0x28, 0x28)
    C_NO_BG = RGBColor(0xF5, 0xF5, 0xF5)
    C_SKIP = RGBColor(0xFA, 0xFA, 0xFA)
    C_DARK = RGBColor(0x1B, 0x3A, 0x5C)
    C_GRAY = RGBColor(0x88, 0x88, 0x88)
    C_LIGHT = RGBColor(0x4B, 0xA8, 0xE8)
    C_ALT = RGBColor(0xEE, 0xF5, 0xFB)
    # 統計列（完成TOTAL／完成率）色彩，比照 Web SECTION_VALUE_CFG
    C_SUM_TOT_BG = RGBColor(0xF0, 0xF4, 0xF8)  # 完成TOTAL 列底
    C_SUM_RT_BG = RGBColor(0xE6, 0xF4, 0xFF)  # 完成率 列底
    C_RED2 = RGBColor(0xCF, 0x13, 0x22)
    C_ORANGE2 = RGBColor(0xD4, 0x6B, 0x08)
    C_GREEN2 = RGBColor(0x38, 0x9E, 0x0D)

    # 需求3：僅顯示「整月有保養記錄」的房號（has_data=True）；無記錄者隱藏
    # 統計（完成TOTAL／完成率）仍取自 category_stats，其分母含全部標準房間（含被隱藏者）
    rooms = [r for r in matrix_data.get("rooms", []) if r.get("has_data")]
    categories = matrix_data.get("categories", [])
    category_stats = matrix_data.get("category_stats", {})

    if not rooms or not categories:
        sl = _clone_template_slide(prs, template_idx)
        _fn(sl, title, subtitle, now_str, SW, SH)
        _pptx_txt(
            sl,
            "\uff08\u672c\u671f\u66ab\u7121\u8cc7\u6599\uff09",
            2.0,
            3.5,
            9.0,
            1.0,
            size=14,
            color=C_GRAY,
            italic=True,
        )
        return

    n_cats = len(categories)
    pages = [rooms[i : i + max_rows] for i in range(0, max(len(rooms), 1), max_rows)]
    total_p = len(pages)

    TABLE_W = SW - 0.8
    ROOM_W = 0.65
    FLR_W = 0.45
    cat_w = max(0.52, (TABLE_W - ROOM_W - FLR_W) / n_cats)

    for pg_idx, pg_rooms in enumerate(pages):
        sl = _clone_template_slide(prs, template_idx)
        pg_sub = (
            subtitle
            if total_p == 1
            else f"{subtitle}\u3000\u7b2c {pg_idx+1} \u9801\uff0f\u5171 {total_p} \u9801"
            f"\u3000\uff08\u5171 {len(rooms)} \u9593\uff09"
        )
        _fn(sl, title, "", now_str, SW, SH)
        if pg_sub:
            _pptx_txt(sl, pg_sub, 0.45, 0.592, SW - 5.0, 0.22, size=10, color=C_LIGHT)

        n_cols = 2 + n_cats
        n_rows = len(pg_rooms) + 1 + 2  # +表頭 +完成TOTAL +完成率（每頁都附）
        TABLE_Y = 0.85
        TABLE_H = SH - TABLE_Y - 0.65

        tbl = sl.shapes.add_table(
            n_rows,
            n_cols,
            Inches(0.4),
            Inches(TABLE_Y),
            Inches(TABLE_W),
            Inches(TABLE_H),
        ).table

        tbl.columns[0].width = Inches(ROOM_W)
        tbl.columns[1].width = Inches(FLR_W)
        used = ROOM_W + FLR_W
        for ci in range(2, n_cols):
            w = max(TABLE_W - used, 0.3) if ci == n_cols - 1 else cat_w
            tbl.columns[ci].width = Inches(w)
            used += w

        # Header
        _pptx_cell(tbl, 0, 0, "\u623f\u865f", bold=True)
        _pptx_cell(tbl, 0, 1, "\u6a13\u5c64", bold=True)
        for ci, cat in enumerate(categories):
            short = cat.replace("\u5ba2\u623f", "").strip() or cat
            _pptx_cell(tbl, 0, 2 + ci, short, bold=True)
        _pptx_header_row(tbl, n_cols, size=11)
        tbl.rows[0].height = Pt(28)

        # Data rows
        for ri, room in enumerate(pg_rooms, 1):
            row_bg = C_ALT if ri % 2 == 0 else None
            has_data = room.get("has_data", False)
            sections = room.get("sections", {})

            _pptx_cell(
                tbl,
                ri,
                0,
                room.get("room_no", ""),
                fg=C_DARK,
                bg=row_bg,
                size=11,
                bold=True,
                align=PP_ALIGN.CENTER,
            )
            _pptx_cell(
                tbl,
                ri,
                1,
                room.get("floor", ""),
                fg=C_GRAY,
                bg=row_bg,
                size=11,
                align=PP_ALIGN.CENTER,
            )

            for ci, cat in enumerate(categories):
                if not has_data:
                    _pptx_cell(
                        tbl,
                        ri,
                        2 + ci,
                        "\u672a\u57f7",
                        fg=RGBColor(0xBF, 0xBF, 0xBF),
                        bg=C_SKIP,
                        size=11,
                        align=PP_ALIGN.CENTER,
                    )
                else:
                    val = sections.get(cat, "")
                    if val == "V":
                        _pptx_cell(
                            tbl,
                            ri,
                            2 + ci,
                            "V",
                            fg=C_V_FG,
                            bg=C_V_BG,
                            size=11,
                            bold=True,
                            align=PP_ALIGN.CENTER,
                        )
                    elif val == "\u25b2":  # ▲
                        _pptx_cell(
                            tbl,
                            ri,
                            2 + ci,
                            "\u25b2",
                            fg=C_T_FG,
                            bg=C_T_BG,
                            size=11,
                            align=PP_ALIGN.CENTER,
                        )
                    elif val == "X":
                        _pptx_cell(
                            tbl,
                            ri,
                            2 + ci,
                            "X",
                            fg=C_X_FG,
                            bg=C_X_BG,
                            size=11,
                            bold=True,
                            align=PP_ALIGN.CENTER,
                        )
                    else:
                        _pptx_cell(
                            tbl,
                            ri,
                            2 + ci,
                            "\u2014",
                            fg=C_GRAY,
                            bg=C_NO_BG,
                            size=11,
                            align=PP_ALIGN.CENTER,
                        )

            tbl.rows[ri].height = Pt(22)

        # ── 完成TOTAL／完成率 兩列（每頁都附；數值為全體統計，分母含未執行房間）──
        _tot_r = len(pg_rooms) + 1
        _rt_r = len(pg_rooms) + 2
        _pptx_cell(
            tbl,
            _tot_r,
            0,
            "完成TOTAL",
            fg=C_DARK,
            bg=C_SUM_TOT_BG,
            size=11,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _pptx_cell(tbl, _tot_r, 1, "", bg=C_SUM_TOT_BG)
        _pptx_cell(
            tbl,
            _rt_r,
            0,
            "完成率",
            fg=C_LIGHT,
            bg=C_SUM_RT_BG,
            size=11,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _pptx_cell(tbl, _rt_r, 1, "", bg=C_SUM_RT_BG)
        for ci, cat in enumerate(categories):
            _st = category_stats.get(cat, {})
            _v = int(_st.get("v_count", 0))
            _xc = int(_st.get("x_count", 0))
            _tc = int(_st.get("triangle_count", 0))
            _rt = float(_st.get("rate", 0.0))
            _tot_fg = C_RED2 if _xc > 0 else (C_ORANGE2 if _tc > 0 else C_GREEN2)
            _rt_fg = C_GREEN2 if _rt >= 100 else (C_ORANGE2 if _rt >= 80 else C_RED2)
            _pptx_cell(
                tbl,
                _tot_r,
                2 + ci,
                str(_v),
                fg=_tot_fg,
                bg=C_SUM_TOT_BG,
                size=11,
                bold=True,
                align=PP_ALIGN.CENTER,
            )
            _pptx_cell(
                tbl,
                _rt_r,
                2 + ci,
                f"{_rt:.1f}%",
                fg=_rt_fg,
                bg=C_SUM_RT_BG,
                size=11,
                bold=True,
                align=PP_ALIGN.CENTER,
            )
        tbl.rows[_tot_r].height = Pt(20)
        tbl.rows[_rt_r].height = Pt(20)

        # ── 最後一頁：整體統計總結一行（13 級字）──────────────────────────────
        # 總房間數=全部標準房間；施作=有保養記錄(已顯示)房數；總完成率=施作÷總房數
        if pg_idx == total_p - 1:
            _tot_rooms = int(matrix_data.get("total_rooms", 0))
            _done_rooms = len(rooms)
            _undone_rooms = _tot_rooms - _done_rooms
            _overall = round(_done_rooms / _tot_rooms * 100, 1) if _tot_rooms else 0.0
            _table_h_in = (28 + len(pg_rooms) * 22 + 2 * 20) / 72.0
            _sum_y = TABLE_Y + _table_h_in + 0.12
            _pptx_txt(
                sl,
                f"總房間數 {_tot_rooms} ／ 施作房間數 {_done_rooms} ／ "
                f"未施作房間數 {_undone_rooms} ／ 總完成率 {_overall:.1f}%",
                0.4,
                _sum_y,
                TABLE_W,
                0.4,
                size=13,
                bold=True,
                color=C_DARK,
                align=PP_ALIGN.CENTER,
            )


def _add_pie_with_category_table(
    prs,
    template_idx: int,
    title: str,
    subtitle: str,
    pie_buf: Optional[BytesIO],
    now_str: str,
    SW: float,
    SH: float,
    title_fn=None,
):
    """
    Slide E 專用：左半部 = 類別 MD 參考表（_REPAIR_CATEGORY_MD），
    右半部 = 圓餅分布圖圖片。
    不修改其他任何投影片或現有函式。
    """
    from app.routers.hotel_overview import (
        _clone_template_slide,
        _set_slide_title,
        _pptx_txt,
        _pptx_cell,
    )
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN

    _fn = title_fn or _set_slide_title
    C_DARK = RGBColor(0x1B, 0x3A, 0x5C)
    C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
    C_ALT = RGBColor(0xEE, 0xF5, 0xFB)
    C_GRAY = RGBColor(0x88, 0x88, 0x88)

    slide = _clone_template_slide(prs, template_idx)
    _fn(slide, title, "", now_str, SW, SH)
    if subtitle:
        _sub_y = 0.592 if title_fn is not None else 0.52
        _pptx_txt(
            slide,
            subtitle,
            0.35,
            _sub_y,
            SW - 4.5,
            0.22,
            size=10,
            bold=True,
            color=RGBColor(0x00, 0x00, 0x00),
        )

    # ── 版面配置（單位：英吋）─────────────────────────────────────────────
    TABLE_Y = 0.92
    TABLE_H = SH - TABLE_Y - 0.45
    LEFT_W = 14.2 / 2.54  # 表格寬度固定 14.2 公分（≈ 5.59 吋）
    LEFT_X = 0.30
    RIGHT_X = LEFT_X + LEFT_W + 0.12  # gap = 0.12"
    RIGHT_W = SW - RIGHT_X - 0.25

    # ── 左側：類別 MD 參考表 ──────────────────────────────────────────────
    CAT_W = 0.85
    MD_W = LEFT_W - CAT_W
    N = len(_REPAIR_CATEGORY_MD)

    tbl = slide.shapes.add_table(
        N + 1,
        2,
        Inches(LEFT_X),
        Inches(TABLE_Y),
        Inches(LEFT_W),
        Inches(TABLE_H),
    ).table
    tbl.columns[0].width = Inches(CAT_W)
    tbl.columns[1].width = Inches(MD_W)

    # Header 列
    _pptx_cell(
        tbl,
        0,
        0,
        "類別",
        fg=C_WHITE,
        bg=C_DARK,
        size=10.5,
        bold=True,
        align=PP_ALIGN.CENTER,
    )
    _pptx_cell(
        tbl,
        0,
        1,
        "MD內容",
        fg=C_WHITE,
        bg=C_DARK,
        size=10.5,
        bold=True,
        align=PP_ALIGN.LEFT,
    )
    tbl.rows[0].height = Pt(22)

    # 資料列
    for ri, (cat, md_text) in enumerate(_REPAIR_CATEGORY_MD, start=1):
        bg = (
            C_ALT if ri % 2 == 0 else None
        )  # 一律按順序斑馬底色（含「專櫃」列，不再特殊上色）
        _pptx_cell(tbl, ri, 0, cat, fg=C_DARK, bg=bg, size=10.5)
        _pptx_cell(tbl, ri, 1, (md_text or ""), fg=C_DARK, bg=bg, size=10.5)
        tbl.rows[ri].height = Pt(20)

    # ── 右側：圓餅圖圖片（寬度固定 21 公分、高度按比例、右緣對齊版面、送至最底層）──
    if pie_buf:
        from pptx.util import Cm

        _box_h = Inches(TABLE_H)
        # 寬度固定 21 公分；只給 width，height 由 python-pptx 依原圖長寬比自動（不變形）
        _pic = slide.shapes.add_picture(
            pie_buf, Inches(RIGHT_X), Inches(TABLE_Y), width=Cm(21)
        )
        # 水平：圖片右緣對齊版面右邊（留 0.25 吋邊界）；垂直：於右半框置中
        _pic.left = int(Inches(SW - 0.25)) - _pic.width
        _pic.top = int(Inches(TABLE_Y)) + int((_box_h - _pic.height) / 2)
        # 送至圖層最底（z-order 最下層；index 0=nvGrpSpPr,1=grpSpPr，故插在 2）
        _sp = _pic._element
        _spTree = _sp.getparent()
        _spTree.remove(_sp)
        _spTree.insert(2, _sp)
    else:
        _pptx_txt(
            slide,
            "（本期暫無圖表資料）",
            RIGHT_X + 1.5,
            TABLE_Y + 2.0,
            5.0,
            1.0,
            size=14,
            color=C_GRAY,
            italic=True,
        )


# Core PPT builder
# ═══════════════════════════════════════════════════════


def _build_repair_pptx(module: str, year: int, month: int, db: Session) -> BytesIO:
    from pptx import Presentation
    from app.routers.hotel_overview import (
        _update_cover_date,
        _clone_template_slide,
        _delete_slide,
    )

    # ── 載入服務 ──────────────────────────────────────────────────────────────
    if module == "dazhi":
        from app.models.dazhi_repair import DazhiRepairCase as CaseModel
        import app.services.dazhi_repair_service as svc

        module_label = "大直工務部"
    else:
        from app.models.luqun_repair import LuqunRepairCase as CaseModel
        import app.services.luqun_repair_service as svc

        module_label = "樂群商場工務報修"

    from app.services import repair_report_service as rr_svc

    all_cases = db.query(CaseModel).all()
    # 2026-09-16：飯店（dazhi）PPT 排除 Ragic 端已刪除的報修單（同步時只標記、本地保留）。
    # 只影響本匯出；Portal 網頁與商場 PPT 不變（使用者裁示）。
    if module == "dazhi":
        all_cases = [c for c in all_cases if not getattr(c, "is_ragic_deleted", False)]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    period_str = f"{year}年{month:02d}月"

    # ── IHG 模板偵測（dazhi 使用 Hotel Indigo 新版型）──────────────────────────
    is_ihg = module == "dazhi"
    if is_ihg:
        from app.routers.hotel_ppt_export import (
            _update_ihg_cover,
            _set_ihg_slide_title,
            _move_slide_to_end,
        )

        _title_fn = _set_ihg_slide_title
    else:
        _title_fn = None

    # ── 載入 Presentation ─────────────────────────────────────────────────────
    _tpl_path = IHG_TEMPLATE_PATH if is_ihg else TEMPLATE_PATH
    prs = Presentation(_tpl_path)
    SW = prs.slide_width.inches
    SH = prs.slide_height.inches

    # ── Slide 0: Cover ───────────────────────────────────────────────────────
    if is_ihg:
        _update_ihg_cover(prs.slides[0], year, month)
    else:
        _update_cover_date(prs.slides[0], year, month)
        _delete_slide(prs, 1)  # IHG 模板無 TOC，舊版才需刪
    TMPL = 1

    # ══════════════════════════════════════════════════════════════════════════
    # Slide A — 3.1 報修統計（橫向：欄=月份1→12，列=統計項目）
    # ══════════════════════════════════════════════════════════════════════════
    repair_stats = svc.compute_repair_stats(all_cases, year)
    months_data = repair_stats.get("months", {})
    # 每列為一個統計項目，每欄為一個月份（共 9 項，與 portal 完全一致）
    # kind: "count"=直接取值, "rate"=百分比格式, "sum2"=兩欄相加
    from pptx.dml.color import RGBColor as _RGB

    _C_RED_BG = _RGB(0xFF, 0xF5, 0xF5)  # 淡紅底（③ 列）
    _C_RED_FG = _RGB(0xC0, 0x39, 0x2B)  # 深紅字（③⑦ 列）
    _C_RATE_FG = _RGB(0xFA, 0x8C, 0x16)  # 橙色字（④⑧ 完成率列）
    _C_SUM_BG = _RGB(0xE8, 0xF0, 0xFE)  # 淡藍底（⑨ 合計列）
    _C_DARK = _RGB(0x1B, 0x3A, 0x5C)  # 品牌深藍（預設）

    # (label, kind, field, _row_bg, _row_fg)
    _stat31_defs = [
        ("① 上月累計未完成項目數", "count", "prev_uncompleted", None, None),
        ("② 上月累計未完成，於本月結案", "count", "closed_from_prev", None, None),
        (
            "③ 上月累計未完成，於本月仍未完成",
            "count",
            "prev_remaining",
            _C_RED_BG,
            _C_RED_FG,
        ),
        (
            "④ 累計項目完成率",
            "pct_ratio",
            ("closed_from_prev", "prev_uncompleted"),
            None,
            _C_RATE_FG,
        ),
        ("⑤ 本月報修項目數", "count", "this_month_total", None, None),
        ("⑥ 本月報修項目完成數", "count", "this_month_completed", None, None),
        ("⑦ 本月報修項目未完成", "count", "this_month_uncompleted", None, _C_RED_FG),
        (
            "⑧ 本月報修項目完成率",
            "rate",
            "this_month_completion_rate",
            None,
            _C_RATE_FG,
        ),
        (
            "⑨ 項目完成件數（②＋⑥）",
            "sum2",
            ("closed_from_prev", "this_month_completed"),
            _C_SUM_BG,
            _C_DARK,
        ),
    ]
    stats_rows = []
    for label, kind, field, row_bg, row_fg in _stat31_defs:
        row: dict = {"item": label}
        if row_bg is not None:
            row["_row_bg"] = row_bg
        if row_fg is not None:
            row["_row_fg"] = row_fg
        for m in range(1, 13):
            if m > month:  # 未來月份統一顯示 —
                row[f"m{m}"] = "—"
            else:
                md = months_data.get(m, {})
                if kind == "rate":
                    row[f"m{m}"] = _fmt_rate(md.get(field))
                elif kind == "pct_ratio":
                    # ④ 累計項目完成率 = ② ÷ ①（與 web 前端 compute 公式一致）
                    num_f, den_f = field
                    num_v = md.get(num_f) or 0
                    den_v = md.get(den_f) or 0
                    row[f"m{m}"] = (
                        _fmt_rate(round(num_v / den_v * 100, 1)) if den_v else "—"
                    )
                elif kind == "sum2":
                    a, b = field
                    row[f"m{m}"] = _sanitize((md.get(a) or 0) + (md.get(b) or 0))
                else:
                    row[f"m{m}"] = _sanitize(md.get(field, 0))
        stats_rows.append(row)
    stats_cols = [{"key": "item", "label": "統計項目", "width": 2.90, "align": "left"}]
    for m in range(1, 13):
        stats_cols.append(
            {"key": f"m{m}", "label": f"{m}月", "width": 0.80, "align": "center"}
        )
    _add_table_slides(
        prs,
        TMPL,
        title="3.1 報修統計",
        subtitle=f"{period_str}",
        columns=stats_cols,
        rows=stats_rows,
        now_str=now_str,
        SW=SW,
        SH=SH,
        sep_after_rows=[3, 7],  # ④後（累計完成率↔本月報修）、⑧後（本月完成率↔合計件數）
        title_fn=_title_fn,
    )

    # ── 2026-08-25：記下「未完成附表」要插入的位置（3.1 報修統計之後）──────────
    # 附表是整份簡報最後才產生的（`_add_table_slides()` 一律 append 到尾端），所以先記
    # 位置、函式結尾再整組搬過來。**不寫死 index**：3.1 的列數若增加而分成兩頁，寫死的
    # 位置就會插錯地方；`len(prs.slides)` 不管 3.1 佔幾頁都指向它的後面。
    _uf_insert_idx = len(prs.slides)
    _uf_first_idx: Optional[int] = None   # 未完成附表第一張的 index，產生時填入

    # ══════════════════════════════════════════════════════════════════════════
    # Slide B — 3.2 結案時間（橫向：欄=月份1→12，列=統計項目）
    # ══════════════════════════════════════════════════════════════════════════
    closing = svc.compute_closing_time(all_cases, year)
    monthly_closing = closing.get("monthly", {})
    # 6 列：與 portal 完全一致（小型 3 列 + 中大型 3 列）
    # kind: "count"=整數, "days"=小數1位, "avg"=小數2位（None→"—"）
    from pptx.dml.color import RGBColor as _RGB32

    _C_SMALL_BG = _RGB32(0xEE, 0xF5, 0xFB)  # 淡藍（小型組）
    _C_LARGE_BG = _RGB32(0xF0, 0xEB, 0xFF)  # 淡紫（中大型組）
    _C_DARK32 = _RGB32(0x1B, 0x3A, 0x5C)
    _C_PURPLE = _RGB32(0x5B, 0x2D, 0x8E)  # 中大型深紫字

    _stat32_defs = [
        # (label,            size,    field,         kind,    row_bg,       row_fg)
        ("小型 結案件數", "small", "closed_count", "count", _C_SMALL_BG, _C_DARK32),
        ("小型 天數合計", "small", "total_days", "days", _C_SMALL_BG, _C_DARK32),
        ("小型 平均天數", "small", "avg_days", "avg", _C_SMALL_BG, _C_DARK32),
        ("中大型 結案件數", "large", "closed_count", "count", _C_LARGE_BG, _C_PURPLE),
        ("中大型 天數合計", "large", "total_days", "days", _C_LARGE_BG, _C_PURPLE),
        ("中大型 平均天數", "large", "avg_days", "avg", _C_LARGE_BG, _C_PURPLE),
    ]
    closing_rows = []
    for label, size_key, field, kind, row_bg, row_fg in _stat32_defs:
        row: dict = {"item": label, "_row_bg": row_bg, "_row_fg": row_fg}
        for m in range(1, 13):
            if m > month:
                row[f"m{m}"] = "—"
            else:
                mc = monthly_closing.get(m, {})
                obj = mc.get(size_key, {})
                v = obj.get(field)
                if kind == "count":
                    row[f"m{m}"] = _sanitize(v or 0)
                elif kind == "days":
                    row[f"m{m}"] = _sanitize(round(v, 1)) if v else "—"
                else:  # avg
                    row[f"m{m}"] = _sanitize(round(v, 2)) if v else "—"
        closing_rows.append(row)
    closing_cols = [
        {"key": "item", "label": "類別 / 月份", "width": 2.10, "align": "left"}
    ]
    for m in range(1, 13):
        closing_cols.append(
            {"key": f"m{m}", "label": f"{m}月", "width": 0.87, "align": "center"}
        )
    _add_table_slides(
        prs,
        TMPL,
        title="3.2 結案時間統計",
        subtitle=f"{period_str}",
        columns=closing_cols,
        rows=closing_rows,
        now_str=now_str,
        SW=SW,
        SH=SH,
        title_fn=_title_fn,
    )

    # ══════════════════════════════════════════════════════════════════════════
    # Slide C — 3.3 柏拉圖分析（圖）
    # ══════════════════════════════════════════════════════════════════════════
    type_stats = svc.compute_type_stats(all_cases, year)
    type_rows = type_stats.get("rows", [])
    # 2026-11-25：3.3 表格、柏拉圖與分布圓餅只計到聚焦月份（選 10 月不得出現 11 月資料）；
    # 樂群與大直共用此段。
    type_rows = _cut_type_rows_to_month(type_rows, month)
    # 2026-12-02：樂群與大直統一改為「類別 × 月份」堆疊長條圖（原生圖表 + 手動圖例），
    # 原柏拉圖（_make_pareto_chart）不再用於 3.3 投影片。
    type_chart_buf = None
    type_native_chart = lambda s, x, y, w, h: _add_monthly_category_native_chart(
        s, type_rows, month, x, y, w, h
    )
    type_title = "3.3 報修類型 — 類別每月長條圖"
    type_subtitle = f"{period_str}　色塊＝各類別件數；柱頂＝當月合計；其餘合併為「其他」"
    _add_chart_slide(
        prs,
        TMPL,
        title=type_title,
        subtitle=type_subtitle,
        chart_buf=type_chart_buf,
        native_chart=type_native_chart,
        now_str=now_str,
        SW=SW,
        SH=SH,
        title_fn=_title_fn,
    )

    # ══════════════════════════════════════════════════════════════════════════
    # Slide D — 3.3 報修類型各類別（表格）
    # ══════════════════════════════════════════════════════════════════════════
    # 年度佔比：直接取 service 計算好的 cum_pct（= row_total / len(year_cases)），
    # 與前端 3.3 TAB「年度佔比」欄位口徑完全一致。
    # 不再自行用 year_total 重算（year_total 只計 REPAIR_TYPE_ORDER 內且 month 非 None 的案件，
    # 分母不同會造成數字差異）。
    sorted_type_rows = sorted(type_rows, key=lambda r: -r.get("row_total", 0))
    type_table_rows = []
    for r in sorted_type_rows:
        if r.get("row_total", 0) == 0:
            continue
        row_d = {
            "type": r["type"],
            "total": str(r.get("row_total", 0)),
            "pct": f"{r.get('cum_pct', 0)}%",
        }
        for m in range(1, 13):
            v = r.get("monthly", {}).get(m, 0)
            row_d[f"m{m}"] = str(v) if v else "—"
        type_table_rows.append(row_d)

    type_cols = [
        {"key": "type", "label": "類別", "width": 1.30, "align": "left"},
    ]
    for m in range(1, 13):
        type_cols.append(
            {"key": f"m{m}", "label": f"{m}月", "width": 0.72, "align": "center"}
        )
    type_cols += [
        {"key": "total", "label": "合計", "width": 0.80, "align": "center"},
        {"key": "pct", "label": "佔比%", "width": 0.80, "align": "center"},
    ]

    _add_table_slides(
        prs,
        TMPL,
        title="3.3 報修類型各類別",
        subtitle=f"{period_str}　依件數降序",
        columns=type_cols,
        rows=type_table_rows,
        now_str=now_str,
        SW=SW,
        SH=SH,
        max_rows=9999,  # 不分頁，全部類別同一張投影片
        title_fn=_title_fn,
    )

    # ══════════════════════════════════════════════════════════════════════════
    # Slide E — 報修類型分布（左：類別 MD 參考表；右：圓餅圖）
    # ══════════════════════════════════════════════════════════════════════════
    pie_buf = _make_pie_chart(type_rows)
    _add_pie_with_category_table(
        prs,
        TMPL,
        title="報修類型分布",
        subtitle=f"{period_str}",
        pie_buf=pie_buf,
        now_str=now_str,
        SW=SW,
        SH=SH,
        title_fn=_title_fn,
    )

    # ══════════════════════════════════════════════════════════════════════════
    # Slide F — 3.4 本月客房報修表（房號×報修類別矩陣，將飯店模組）
    # ══════════════════════════════════════════════════════════════════════════
    if module == "dazhi":
        from pptx.util import Inches, Pt
        from pptx.dml.color import RGBColor
        from pptx.enum.text import PP_ALIGN
        from app.routers.hotel_overview import (
            _clone_template_slide,
            _pptx_cell,
            _pptx_header_row,
            _set_slide_title,
            _pptx_txt,
        )
        from app.services.dazhi_repair_service import REPAIR_TYPE_ORDER

        _room_data = svc.compute_room_repair_table(all_cases, year, month)
        _room_rows = _room_data.get("rows", [])

        # 收集本月出現的類別
        _cats_used: set = set()
        for _rr in _room_rows:
            for _cat, _cases in _rr.get("categories", {}).items():
                if _cases:
                    _cats_used.add(_cat)
        _ordered_cats = [c for c in REPAIR_TYPE_ORDER if c in _cats_used]
        _ordered_cats += sorted(_cats_used - set(REPAIR_TYPE_ORDER))

        if _room_rows and _ordered_cats:
            _rm_pages = [
                _room_rows[i : i + 14] for i in range(0, max(len(_room_rows), 1), 14)
            ]
            _rm_total_p = len(_rm_pages)
            _n_cats = len(_ordered_cats)
            _TABLE_W = SW - 0.8
            _ROOM_W = 0.65
            _FLR_W = 0.45
            _cat_w = max(0.65, (_TABLE_W - _ROOM_W - _FLR_W) / _n_cats)
            _C_DARK = RGBColor(0x1B, 0x3A, 0x5C)
            _C_GRAY = RGBColor(0x88, 0x88, 0x88)
            _C_ALT = RGBColor(0xEE, 0xF5, 0xFB)
            _C_LIGHT = RGBColor(0x4B, 0xA8, 0xE8)
            _C_HIT_BG = RGBColor(0xFF, 0xF7, 0xE6)
            _C_HIT_FG = RGBColor(0xD4, 0x60, 0x06)

            for _pg_idx, _pg_rooms in enumerate(_rm_pages):
                _slide = _clone_template_slide(prs, TMPL)
                _pg_sub = (
                    f"{period_str}"
                    if _rm_total_p == 1
                    else f"{period_str}　第 {_pg_idx+1} 頁/共 {_rm_total_p} 頁"
                )
                _tfn = _title_fn or _set_slide_title
                _tfn(_slide, "3.4 本月客房報修表  - 已完成", "", now_str, SW, SH)
                _pptx_txt(
                    _slide,
                    _pg_sub,
                    0.45,
                    0.592,
                    SW - 5.0,
                    0.22,
                    size=10,
                    color=_C_LIGHT,
                )

                _nc = 2 + _n_cats
                _nr = len(_pg_rooms) + 1
                _tbl = _slide.shapes.add_table(
                    _nr,
                    _nc,
                    Inches(0.4),
                    Inches(0.85),
                    Inches(_TABLE_W),
                    Inches(SH - 0.85 - 0.65),
                ).table
                _tbl.columns[0].width = Inches(_ROOM_W)
                _tbl.columns[1].width = Inches(_FLR_W)
                _used = _ROOM_W + _FLR_W
                for _ci in range(2, _nc):
                    _w = max(_TABLE_W - _used, 0.3) if _ci == _nc - 1 else _cat_w
                    _tbl.columns[_ci].width = Inches(_w)
                    _used += _w

                _pptx_cell(_tbl, 0, 0, "房號", bold=True)
                _pptx_cell(_tbl, 0, 1, "樓層", bold=True)
                for _ci, _cat in enumerate(_ordered_cats):
                    _pptx_cell(_tbl, 0, 2 + _ci, _cat, bold=True)
                _pptx_header_row(_tbl, _nc, size=9)
                _tbl.rows[0].height = Pt(28)

                for _ri, _room in enumerate(_pg_rooms, 1):
                    _rb = _C_ALT if _ri % 2 == 0 else None
                    _pptx_cell(
                        _tbl,
                        _ri,
                        0,
                        _room.get("room_no", ""),
                        fg=_C_DARK,
                        bg=_rb,
                        size=9,
                        bold=True,
                        align=PP_ALIGN.CENTER,
                    )
                    _pptx_cell(
                        _tbl,
                        _ri,
                        1,
                        _room.get("floor", ""),
                        fg=_C_GRAY,
                        bg=_rb,
                        size=8,
                        align=PP_ALIGN.CENTER,
                    )
                    _cats_d = _room.get("categories", {})
                    for _ci, _cat in enumerate(_ordered_cats):
                        _cs = _cats_d.get(_cat, [])
                        if _cs:
                            _cd = _cs[0]
                            _desc = _sanitize(
                                _cd.get("title", "")
                                if isinstance(_cd, dict)
                                else str(_cd)
                            )
                            _txt = (_desc[:18] + "...") if len(_desc) > 18 else _desc
                            if len(_cs) > 1:
                                _txt = f"{len(_cs)}. {_txt}"
                            _pptx_cell(
                                _tbl,
                                _ri,
                                2 + _ci,
                                _txt,
                                fg=_C_HIT_FG,
                                bg=_C_HIT_BG,
                                size=8,
                                align=PP_ALIGN.LEFT,
                            )
                        else:
                            _pptx_cell(
                                _tbl,
                                _ri,
                                2 + _ci,
                                "",
                                fg=_C_GRAY,
                                bg=_rb,
                                size=8,
                                align=PP_ALIGN.CENTER,
                            )
                    _tbl.rows[_ri].height = Pt(22)
        else:
            _add_table_slides(
                prs,
                TMPL,
                title="3.4 本月客房報修表  - 已完成",
                subtitle=f"{period_str}",
                columns=[
                    {
                        "key": "room_no",
                        "label": "房號",
                        "width": 1.0,
                        "align": "center",
                    },
                    {"key": "floor", "label": "樓層", "width": 0.8, "align": "center"},
                    {
                        "key": "total",
                        "label": "報修件數",
                        "width": 1.0,
                        "align": "center",
                    },
                    {
                        "key": "cats",
                        "label": "涉及類別",
                        "width": 9.35,
                        "align": "left",
                    },
                ],
                rows=[],
                now_str=now_str,
                SW=SW,
                SH=SH,
                max_rows=14,
                title_fn=_title_fn,
            )

    # ══════════════════════════════════════════════════════════════════════════
    # Slide G — 報修金額統計（橫向：欄=月份1→12+全年合計，列=費用項目）
    #   luqun 且本月有扣款專櫃時，同一頁下半部再放一張「扣款專櫃明細」表
    # ══════════════════════════════════════════════════════════════════════════
    fee_stats = svc.compute_fee_stats(all_cases, year)
    monthly_t = fee_stats.get("monthly_totals", {})
    month_t = fee_stats.get("month_totals", {})
    ft = fee_stats.get("fee_totals", {})
    # 動態讀取各費用欄位（dazhi=3項；luqun=4項含扣款專櫃）
    fee_labels = fee_stats.get(
        "fee_labels",
        {
            "outsource_fee": "委外費用",
            "maintenance_fee": "維修費用",
            "deduction_fee": "扣款費用",
        },
    )

    def _fmt_fee_val(fk: str, v) -> str:
        """扣款專櫃為計數（家數），其餘為金額。"""
        if fk == "deduction_counter":
            return str(int(v)) if v else "—"
        return _fmt_money(v)

    fee_rows = []
    for fk, label in fee_labels.items():
        row: dict = {"item": label}
        for m in range(1, 13):
            row[f"m{m}"] = (
                "—" if m > month else _fmt_fee_val(fk, monthly_t.get(m, {}).get(fk, 0))
            )
        row["total"] = _fmt_fee_val(fk, ft.get(fk, 0))
        fee_rows.append(row)
    # 月小計列
    subtotal_row: dict = {"item": "月小計"}
    for m in range(1, 13):
        subtotal_row[f"m{m}"] = "—" if m > month else _fmt_money(month_t.get(m, 0))
    subtotal_row["total"] = _fmt_money(fee_stats.get("grand_total", 0))
    fee_rows.append(subtotal_row)
    # 欄定義：費用項目 + 1~12月 + 全年合計（最後欄自動填滿）
    fee_cols = [{"key": "item", "label": "費用項目", "width": 1.40, "align": "left"}]
    for m in range(1, 13):
        fee_cols.append(
            {"key": f"m{m}", "label": f"{m}月", "width": 0.82, "align": "right"}
        )
    fee_cols.append({"key": "total", "label": "全年合計", "align": "right"})

    # ── 本月扣款專櫃明細（luqun 專用；dazhi 的 Ragic Sheet 無扣款專櫃欄位）──────
    # 網頁「金額統計」版型（luqun）：列序與 LuqunRepair FeeStatsTab 相同；
    # 「專櫃扣款費用」上方加粗線 = 第 8 列（支出比例-自行維修）底線
    fee_sep_rows: list = []
    fee_font_pt = 12
    if module == "luqun":
        fee_font_pt = 10
        fs_m = fee_stats.get("fee_split", {})
        fs_a = fee_stats.get("fee_split_annual", {})

        def _g(s: dict, k: str) -> float:
            return float(s.get(k, 0) or 0)

        def _mall(s: dict) -> float:
            return _g(s, "mall_outsource") + _g(s, "mall_self")

        def _counter(s: dict) -> float:
            return _g(s, "counter_outsource") + _g(s, "counter_self")

        def _fmt_split(kind: str, v) -> str:
            if v is None or v == 0:
                return "-"
            if kind == "ratio":
                return f"{v:.2f}%"
            if kind == "count":
                return f"{int(v)} 家"
            return _fmt_money(v)

        # 與網頁 FeeStatsTab 的列色、粗體一致
        _SPLIT_STYLE = {
            "月份維修費用總計": {"color": "1B3A5C", "bold": True},
            "維修費用-商場委外": {"color": "1890FF", "bold": False},
            "維修費用-商場自行維修": {"color": "1890FF", "bold": False},
            "商場維修費用總計": {"color": "1890FF", "bold": True},
            "專櫃維修費用-委外": {"color": "52C41A", "bold": False},
            "專櫃維修費用-自行維修": {"color": "52C41A", "bold": False},
            "專櫃維修費用總計": {"color": "52C41A", "bold": True},
            "支出比例-委外": {"color": "722ED1", "bold": False},
            "支出比例-自行維修": {"color": "722ED1", "bold": False},
            "專櫃扣款費用": {"color": "FF4D4F", "bold": False},
            "專櫃扣款家數": {"color": "FA8C16", "bold": True},
        }
        _split_spec = [
            ("月份維修費用總計", lambda s: _mall(s) + _counter(s), "money"),
            ("維修費用-商場委外", lambda s: _g(s, "mall_outsource"), "money"),
            ("維修費用-商場自行維修", lambda s: _g(s, "mall_self"), "money"),
            ("商場維修費用總計", _mall, "money"),
            ("專櫃維修費用-委外", lambda s: _g(s, "counter_outsource"), "money"),
            ("專櫃維修費用-自行維修", lambda s: _g(s, "counter_self"), "money"),
            ("專櫃維修費用總計", _counter, "money"),
            ("支出比例-委外", lambda s: s.get("ratio_outsource"), "ratio"),
            ("支出比例-自行維修", lambda s: s.get("ratio_self"), "ratio"),
            ("專櫃扣款費用", lambda s: _g(s, "counter_deduction"), "money"),
            ("專櫃扣款家數", lambda s: _g(s, "counter_deduction_count"), "count"),
        ]
        fee_rows = []
        for _label, _fn, _kind in _split_spec:
            _row: dict = {"item": _label, "_style": _SPLIT_STYLE[_label]}
            for m in range(1, 13):
                _row[f"m{m}"] = _fmt_split(_kind, _fn(fs_m.get(m, {})))
            _row["total"] = _fmt_split(_kind, _fn(fs_a))
            fee_rows.append(_row)
        fee_sep_rows = [8]
        fee_cols = [{"key": "item", "label": "費用項目", "width": 1.95, "align": "left"}]
        for m in range(1, 13):
            fee_cols.append({"key": f"m{m}", "label": f"{m}月", "width": 0.78, "align": "right"})
        fee_cols.append({"key": "total", "label": "全年小計", "align": "right"})

    _dc_rows: list = []
    _dc_stores = 0
    _dc_cols = [
        {"key": "case_no", "label": "報修編號", "width": 1.40, "align": "center"},
        {"key": "title", "label": "標題", "width": 3.40, "align": "left"},
        {"key": "floor", "label": "樓層", "width": 0.90, "align": "center"},
        {"key": "occurred", "label": "日期", "width": 1.50, "align": "center"},
        {"key": "total_fee", "label": "總費用", "width": 1.20, "align": "right"},
        {"key": "counter", "label": "扣款專櫃", "width": 2.10, "align": "left"},
        {"key": "fee", "label": "扣款費用", "align": "right"},
    ]
    if module == "luqun":
        try:
            for _c in fee_stats.get("monthly_detail", {}).get(
                f"{month}_deduction_counter", []
            ):
                # 多櫃案件 deduction_counter_name 為「多櫃」，實際店名在 counter_stores
                _stores = [s for s in (_c.get("counter_stores") or []) if s]
                _counter = "、".join(_stores) or _c.get("deduction_counter_name", "")
                _t = _sanitize(_c.get("title", ""))
                if len(_t) > _DC_TITLE_MAX:
                    _t = _t[:_DC_TITLE_MAX] + "…"
                _dc_rows.append(
                    {
                        "case_no": _sanitize(_c.get("case_no", "")),
                        "title": _t,
                        "floor": _sanitize(
                            _c.get("floor_normalized") or _c.get("floor", "")
                        ),
                        "occurred": (_sanitize(_c.get("occurred_at", "")) or "")[:16],
                        "total_fee": _fmt_money(_c.get("total_fee", 0)),
                        "counter": _sanitize(_counter),
                        "fee": _fmt_money(_c.get("deduction_fee", 0)),
                    }
                )
            # 家數取後端去重結果，不可用 len(_dc_rows)（一張報修單可能扣多家）
            _dc_stores = int(monthly_t.get(month, {}).get("deduction_counter", 0) or 0)
        except Exception as _dc_e:
            logger.warning("扣款專櫃明細組列失敗（略過）: %s", _dc_e, exc_info=True)
            _dc_rows = []

    if _dc_rows:
        # 合併頁：上=報修金額統計、下=扣款專櫃明細；本頁塞不下的明細走續頁
        _dc_rest = _add_fee_counter_combo_slide(
            prs,
            TMPL,
            title="報修金額統計",
            subtitle=f"{period_str}",
            fee_cols=fee_cols,
            fee_rows=fee_rows,
            sep_after_rows=fee_sep_rows,
            fee_font_pt=fee_font_pt,
            dc_caption=f"▌ 扣款專櫃明細　{month}月　共 {len(_dc_rows)} 筆　{_dc_stores} 家",
            dc_cols=_dc_cols,
            dc_rows=_dc_rows,
            now_str=now_str,
            SW=SW,
            SH=SH,
            title_fn=_title_fn,
        )
        if _dc_rest:
            _add_table_slides(
                prs,
                TMPL,
                title="扣款專櫃明細（續）",
                subtitle=(
                    f"{period_str}　共 {len(_dc_rows)} 筆　{_dc_stores} 家"
                    f"（第 {len(_dc_rows) - len(_dc_rest) + 1}~{len(_dc_rows)} 筆）"
                ),
                columns=_dc_cols,
                rows=_dc_rest,
                now_str=now_str,
                SW=SW,
                SH=SH,
                title_fn=_title_fn,
            )
    else:
        _add_table_slides(
            prs,
            TMPL,
            title="報修金額統計",
            subtitle=f"{period_str}",
            columns=fee_cols,
            rows=fee_rows,
            sep_after_rows=fee_sep_rows,
            font_pt=fee_font_pt,
            now_str=now_str,
            SW=SW,
            SH=SH,
            title_fn=_title_fn,
        )
    # ══════════════════════════════════════════════════════════════════════════
    # Slide HPM1~HPM4 — hotel PM stats + annual matrix (dazhi/IHG only)
    if is_ihg:
        _H_FREQ = {
            "monthly": "\u6bcf\u6708\u7dad\u8b77",
            "quarterly": "\u6bcf\u5b63\u7dad\u8b77",
            "yearly": "\u6bcf\u5e74\u7dad\u8b77",
        }
        for _hfreq in ("monthly", "quarterly", "yearly"):
            _hfl = _H_FREQ[_hfreq]
            try:
                _hcols, _hrows = _make_hotel_pm_stats_table(db, year, _hfreq)
                if _hrows:
                    _add_table_slides(
                        prs,
                        TMPL,
                        title=f"\u98ef\u5e97\u9031\u671f\u4fdd\u990a \u2014 {_hfl}\u5e74\u5ea6\u7d71\u8a08",
                        subtitle=f"{year}\u5e74",
                        columns=_hcols,
                        rows=_hrows,
                        now_str=now_str,
                        SW=SW,
                        SH=SH,
                        title_fn=_title_fn,
                    )
                    # ── 2026-09-14 新增：每個頻率的年度統計後接一頁明細 ────────
                    #   本期未完成項目（＝統計表「本月未完成項目」那一列的明細）
                    # ⚠️ 只列報告月份「當月」的未完成，非當月不出現。
                    #    走 `_add_hotel_pm_detail_slides()` 而**不是**商場那支
                    #    `_add_pm_overdue_slides()`——後者固定 metric="period_total"，
                    #    出不了 incomplete 這個口徑。
                    # ⚠️ **飯店刻意不出「逾期明細」**（同日稍早出過、已依裁示移除）：
                    #    逾期只是「本期未完成項目」的子集，狀態欄已經標出來了，
                    #    另開一頁只是把同一批資料再印一次。
                    #    商場／全棟沒有 incomplete 那一頁，所以它們的逾期明細保留。
                    _add_hotel_pm_detail_slides(
                        prs,
                        TMPL,
                        db=db,
                        freq_label=_hfl,
                        freq_type=_hfreq,
                        year=year,
                        month=month,
                        now_str=now_str,
                        SW=SW,
                        SH=SH,
                        mode="incomplete",
                        prev_note="對應前頁年度統計該月的「本月未完成項目」；前頁為全年 12 個月",
                        title_fn=_title_fn,
                    )
            except Exception as _he:
                logger.warning(
                    "Hotel PM stats (%s) failed: %s", _hfl, _he, exc_info=True
                )

    # Slide PM1~PM3 — 商場週期保養年度統計（每月／每季／每年，luqun 專用）
    # 置於「商場週期保養年度計劃表」之前
    # ══════════════════════════════════════════════════════════════════════════
    if module == "luqun":
        for freq_type in ("monthly", "quarterly", "yearly"):
            freq_label = _MALL_PM_FREQ_LABELS[freq_type]
            try:
                pm_cols, pm_rows = _make_mall_pm_stats_table(db, year, freq_type)
                if not pm_rows:
                    continue
                _add_table_slides(
                    prs,
                    TMPL,
                    title=f"商場週期保養 — {freq_label}年度統計",
                    subtitle=f"{year}年",
                    columns=pm_cols,
                    rows=pm_rows,
                    now_str=now_str,
                    SW=SW,
                    SH=SH,
                )
                _add_pm_overdue_slides(
                    prs,
                    TMPL,
                    db=db,
                    source="mall",
                    freq_label=freq_label,
                    freq_type=freq_type,
                    year=year,
                    month=month,
                    now_str=now_str,
                    SW=SW,
                    SH=SH,
                )
            except Exception as _pm_e:
                logger.warning(
                    "PM stats slide (%s) failed (skipped): %s",
                    freq_label,
                    _pm_e,
                    exc_info=True,
                )

        for freq_type in ("monthly", "quarterly", "yearly"):
            freq_label = _MALL_PM_FREQ_LABELS[freq_type]
            if not is_ihg:
                try:
                    fb_cols, fb_rows = _make_fb_pm_stats_table(db, year, freq_type)
                    if not fb_rows:
                        continue
                    _add_table_slides(
                        prs,
                        TMPL,
                        title=f"全棟例行維護 — {freq_label}年度統計",
                        subtitle=f"{year}年",
                        columns=fb_cols,
                        rows=fb_rows,
                        now_str=now_str,
                        SW=SW,
                        SH=SH,
                    )
                    _add_pm_overdue_slides(
                        prs,
                        TMPL,
                        db=db,
                        source="fb",
                        freq_label=freq_label,
                        freq_type=freq_type,
                        year=year,
                        month=month,
                        now_str=now_str,
                        SW=SW,
                        SH=SH,
                    )
                except Exception as _fb_e:
                    logger.warning(
                        "FB stats slide (%s) failed (skipped): %s",
                        freq_label,
                        _fb_e,
                        exc_info=True,
                    )

        logger.info("[CHECKPOINT] Reached before Slide I, module=%s", module)
        # ══════════════════════════════════════════════════════════════════════════
        # Slide I — Annual maintenance plan matrix
        #   dazhi -> hotel periodic maintenance (1 slide)
        #   luqun -> mall periodic maintenance + full building maintenance
        # ══════════════════════════════════════════════════════════════════════════
        # Cross-section variables for hyperlink application in Slide H
        z1_slide = None
        z1_runs = []
        ia_first_slide = None
        ib_first_slide = None

        try:
            all_matrix_rows = _get_annual_matrix_rows(module, year, db)

            if module == "dazhi":
                src_rows = [r for r in all_matrix_rows if r["source"] == "飯店週期保養"]
                _add_annual_matrix_slide(
                    prs,
                    TMPL,
                    title="飯店週期保養年度計劃表",
                    subtitle=f"{year}年",
                    matrix_rows=src_rows,
                    now_str=now_str,
                    SW=SW,
                    SH=SH,
                    task_col_label="保養項目",
                    cell_style="portal_v2",
                    matrix_year=year,
                )

            else:  # luqun
                import traceback as _luqun_tb

                logger.info("[Slide I] luqun: all_matrix_rows=%d", len(all_matrix_rows))
                src_mall = [r for r in all_matrix_rows if r["source"] == "商場週期保養"]
                src_fb = [r for r in all_matrix_rows if r["source"] == "全棟例行維護"]
                logger.info(
                    "[Slide I] luqun: src_mall=%d, src_fb=%d",
                    len(src_mall),
                    len(src_fb),
                )

                # Z1 各項清單連結（索引頁）— 置於兩張年度計劃表之前
                # （超連結在未完成附表建立後再套用，見本區段末端）
                _z1_labels = [
                    "商場週期保養年度計劃表",
                    "全棟例行維護年度計劃表",
                    "未完成附表",
                ]
                z1_slide, z1_runs = _make_index_slide(
                    prs, TMPL, _z1_labels, now_str, SW, SH
                )

                # I-a: 商場週期保養年度計劃表
                ia_first_idx = len(prs.slides)
                try:
                    _add_annual_matrix_slide(
                        prs,
                        TMPL,
                        title="商場週期保養年度計劃表",
                        subtitle=f"{year}年",
                        matrix_rows=src_mall,
                        now_str=now_str,
                        SW=SW,
                        SH=SH,
                        task_col_label="保養項目",
                        cell_style="portal_v2",
                        matrix_year=year,
                    )
                    ia_first_slide = prs.slides[ia_first_idx]
                    logger.info("[Slide I] 商場週期保養年度計劃表 created OK")
                except Exception as _ia_err:
                    from app.routers.hotel_overview import _delete_slide as _ds_ia

                    while len(prs.slides) > ia_first_idx:
                        _ds_ia(prs, len(prs.slides) - 1)
                    logger.error(
                        "[Slide I] 商場週期保養年度計劃表 FAILED: %s\n%s",
                        _ia_err,
                        _luqun_tb.format_exc(),
                    )

                # I-b: 全棟例行維護年度計劃表
                ib_first_idx = len(prs.slides)
                try:
                    _add_annual_matrix_slide(
                        prs,
                        TMPL,
                        title="全棟例行維護年度計劃表",
                        subtitle=f"{year}年",
                        matrix_rows=src_fb,
                        grouped=True,
                        now_str=now_str,
                        SW=SW,
                        SH=SH,
                        task_col_label="保養項目",
                        cell_style="portal_v2",
                        matrix_year=year,
                    )
                    ib_first_slide = prs.slides[ib_first_idx]
                    logger.info("[Slide I] 全棟例行維護年度計劃表 created OK")
                except Exception as _ib_err:
                    from app.routers.hotel_overview import _delete_slide as _ds_ib

                    while len(prs.slides) > ib_first_idx:
                        _ds_ib(prs, len(prs.slides) - 1)
                    logger.error(
                        "[Slide I] 全棟例行維護年度計劃表 FAILED: %s\n%s",
                        _ib_err,
                        _luqun_tb.format_exc(),
                    )

        except Exception as _e:
            import traceback as _tb

            logger.error("Annual matrix slide FAILED: %s\n%s", _e, _tb.format_exc())

        # ══════════════════════════════════════════════════════════════════════════
        # Slide H — Unfinished cases appendix
        # ══════════════════════════════════════════════════════════════════════════
        _is_hotel = module == "dazhi"
        unfinished = rr_svc.get_all_unfinished_cases(
            db=db,
            year=year,
            month=month,
            include_hotel=_is_hotel,
            include_mall=not _is_hotel,
            exclude_ragic_deleted=_is_hotel,
        )
        uf_title = (
            "\u5831\u4fee\u672a\u5b8c\u6210\u9644\u8868\uff08\u98ef\u5e97\uff09"
            if _is_hotel
            else "\u5831\u4fee\u672a\u5b8c\u6210\u9644\u8868\uff08\u5546\u5834\uff09"
        )
        uf_rows = []
        for c in unfinished:
            uf_rows.append(
                {
                    "case_no": _sanitize(c.get("case_no", "")),
                    "occurred": (_sanitize(c.get("occurred_at", "")) or "")[:10],
                    "floor": _sanitize(c.get("floor", "")),
                    "rtype": _sanitize(c.get("repair_type", "")),
                    "title": _sanitize(c.get("title", "")),
                    "status": _sanitize(c.get("status", "")),
                    "days": _sanitize(c.get("pending_days", "")),
                    "unit": _sanitize(c.get("responsible_unit", "")),
                }
            )
        # Z1 各項清單連結索引頁已於兩張年度計劃表之前建立；超連結於下方 UF 投影片建立後再套用
        uf_first_idx = len(prs.slides)
        _uf_first_idx = uf_first_idx
        _add_table_slides(
            prs,
            TMPL,
            title=uf_title,
            subtitle=f"{period_str}",
            columns=[
                {
                    "key": "case_no",
                    "label": "\u6848\u4ef6\u7de8\u865f",
                    "width": 1.40,
                    "align": "center",
                },
                {
                    "key": "occurred",
                    "label": "\u5831\u4fee\u65e5\u671f",
                    "width": 1.05,
                    "align": "center",
                },
                {
                    "key": "floor",
                    "label": "\u767c\u751f\u6a13\u5c64",
                    "width": 1.30,
                    "align": "center",
                },
                {
                    "key": "rtype",
                    "label": "\u5de5\u9805\u985e\u5225",
                    "width": 1.35,
                    "align": "center",
                },
                {
                    "key": "title",
                    "label": "\u5831\u4fee\u5167\u5bb9",
                    "width": 3.20,
                    "align": "left",
                },
                {
                    "key": "status",
                    "label": "\u72c0\u614b",
                    "width": 1.05,
                    "align": "center",
                },
                {
                    "key": "days",
                    "label": "\u7b49\u5f85\u5929\u6578",
                    "width": 1.00,
                    "align": "center",
                },
                {
                    "key": "unit",
                    "label": "\u5de5\u52d9\u8655\u7406\u4eba\u54e1",
                    "width": 1.80,
                    "align": "left",
                },
            ],
            rows=uf_rows,
            now_str=now_str,
            SW=SW,
            SH=SH,
            max_rows=ROWS_PER_SLIDE,
        )

        # Remove the content template placeholder slide
        # Apply hyperlinks to Z1 index slide (luqun only)
        if z1_slide is not None and z1_runs and ia_first_slide and ib_first_slide:
            try:
                uf_first_slide = (
                    prs.slides[uf_first_idx] if len(prs.slides) > uf_first_idx else None
                )
                _add_slide_hyperlink(z1_slide, z1_runs[0], ia_first_slide)
                _add_slide_hyperlink(z1_slide, z1_runs[1], ib_first_slide)
                if uf_first_slide is not None:
                    _add_slide_hyperlink(z1_slide, z1_runs[2], uf_first_slide)
            except Exception as _hl_e:
                logger.warning(
                    "Index slide hyperlinks failed: %s", _hl_e, exc_info=True
                )

    # IHG 客房保養表明細（section matrix）
    if is_ihg:
        try:
            _sm_data = _get_ihg_section_matrix(db, year, month)
            _sm_year = _sm_data.get("year", str(year))
            _sm_month = _sm_data.get("month", str(month).zfill(2))
            _build_ihg_section_matrix_slides(
                prs,
                TMPL,
                title="\u5ba2\u623f\u4fdd\u990a\u8868\u660e\u7d30",
                subtitle=f"{_sm_year}\u5e74{_sm_month}\u6708",
                matrix_data=_sm_data,
                now_str=now_str,
                SW=SW,
                SH=SH,
                title_fn=_title_fn,
                max_rows=14,
            )
        except Exception as _sm_e:
            logger.warning("IHG section matrix slides failed: %s", _sm_e, exc_info=True)

    # ── 飯店 Z1 + 未完成附表（飯店），dazhi/IHG 專用 ─────────────────────────
    if is_ihg:
        # 記錄飯店週期保養年度計劃表的投影片（供 Z1 超連結使用）
        _hpm_matrix_slide = None
        try:
            # 飯店週期保養年度計劃表已在 if is_ihg: block 中建立，取最後建立的矩陣投影片
            _hmat_idx = c2.rfind("_add_annual_matrix_slide")  # 只用來找，不重複建立
        except Exception:
            pass

        # 未完成附表（飯店）
        _h_unfinished = rr_svc.get_all_unfinished_cases(
            db=db,
            year=year,
            month=month,
            include_hotel=True,
            include_mall=False,
            exclude_ragic_deleted=True,
        )
        _huf_rows = []
        for _hc in _h_unfinished:
            _huf_rows.append(
                {
                    "case_no": _sanitize(_hc.get("case_no", "")),
                    "occurred": (_sanitize(_hc.get("occurred_at", "")) or "")[:10],
                    "floor": _sanitize(_hc.get("floor", "")),
                    "rtype": _sanitize(_hc.get("repair_type", "")),
                    "title": _sanitize(_hc.get("title", "")),
                    "status": _sanitize(_hc.get("status", "")),
                    "days": _sanitize(_hc.get("pending_days", "")),
                    "unit": _sanitize(_hc.get("responsible_unit", "")),
                }
            )

        # Z1 各項清單連結（倒數第2頁）
        _h_z1_labels = [
            "\u98ef\u5e97\u9031\u671f\u4fdd\u990a\u5e74\u5ea6\u8a08\u5283\u8868",
            "\u672a\u5b8c\u6210\u9644\u8868\uff08\u98ef\u5e97\uff09",
        ]
        _h_z1_slide, _h_z1_runs = _make_index_slide(
            prs, TMPL, _h_z1_labels, now_str, SW, SH
        )

        # 飯店週期保養年度計劃表（在 Z1 之後、UF 之前）
        _hmat_first_slide = None
        try:
            _hmat_rows2 = _get_annual_matrix_rows("dazhi", year, db)
            _hdazhi2 = [r for r in _hmat_rows2 if r["source"] == "飯店週期保養"]
            if _hdazhi2:
                _n_before2 = len(prs.slides)
                try:
                    _add_annual_matrix_slide(
                        prs,
                        TMPL,
                        title="飯店週期保養年度計劃表",
                        subtitle=f"{year}年",
                        matrix_rows=_hdazhi2,
                        now_str=now_str,
                        SW=SW,
                        SH=SH,
                        title_fn=_title_fn,
                        task_col_label="保養項目",
                        cell_style="portal_v2",
                        matrix_year=year,
                    )
                    _hmat_first_slide = prs.slides[_n_before2]
                except Exception as _inner2:
                    from app.routers.hotel_overview import _delete_slide as _ds2

                    while len(prs.slides) > _n_before2:
                        _ds2(prs, len(prs.slides) - 1)
                    logger.warning(
                        "Hotel annual matrix error: %s", _inner2, exc_info=True
                    )
        except Exception as _hme2:
            logger.warning("Hotel annual matrix failed: %s", _hme2, exc_info=True)

        # 未完成附表（飯店）投影片
        _h_uf_first_idx = len(prs.slides)
        _uf_first_idx = _h_uf_first_idx
        _add_table_slides(
            prs,
            TMPL,
            title="\u5831\u4fee\u672a\u5b8c\u6210\u9644\u8868\uff08\u98ef\u5e97\uff09",
            subtitle=f"{period_str}",
            columns=[
                {
                    "key": "case_no",
                    "label": "\u6848\u4ef6\u7de8\u865f",
                    "width": 1.40,
                    "align": "center",
                },
                {
                    "key": "occurred",
                    "label": "\u5831\u4fee\u65e5\u671f",
                    "width": 1.05,
                    "align": "center",
                },
                {
                    "key": "floor",
                    "label": "\u767c\u751f\u6a13\u5c64",
                    "width": 1.30,
                    "align": "center",
                },
                {
                    "key": "rtype",
                    "label": "\u5de5\u9805\u985e\u5225",
                    "width": 1.35,
                    "align": "center",
                },
                {
                    "key": "title",
                    "label": "\u5831\u4fee\u5167\u5bb9",
                    "width": 3.20,
                    "align": "left",
                },
                {
                    "key": "status",
                    "label": "\u72c0\u614b",
                    "width": 1.05,
                    "align": "center",
                },
                {
                    "key": "days",
                    "label": "\u7b49\u5f85\u5929\u6578",
                    "width": 1.00,
                    "align": "center",
                },
                {
                    "key": "unit",
                    "label": "\u5de5\u52d9\u8655\u7406\u4eba\u54e1",
                    "width": 1.80,
                    "align": "left",
                },
            ],
            rows=_huf_rows,
            now_str=now_str,
            SW=SW,
            SH=SH,
            max_rows=ROWS_PER_SLIDE,
            title_fn=_title_fn,
        )

        # 套用 Z1 超連結（runs[0]=年度計劃表, runs[1]=未完成附表）
        try:
            if _hmat_first_slide is not None:
                _add_slide_hyperlink(_h_z1_slide, _h_z1_runs[0], _hmat_first_slide)
            if len(prs.slides) > _h_uf_first_idx:
                _h_uf_slide = prs.slides[_h_uf_first_idx]
                _add_slide_hyperlink(_h_z1_slide, _h_z1_runs[1], _h_uf_slide)
        except Exception as _hlh:
            logger.warning("Hotel Z1 hyperlinks failed: %s", _hlh, exc_info=True)

    # ── 2026-08-25：未完成附表搬到 3.1 報修統計之後（成品第 3 頁）──────────────
    # 依 2026-08-25 指示調整，商場與飯店同步（兩者共用本函式，各自的附表都會搬）。
    # 搬移前的排列：0=封面、1=ContentTemplate、(IHG 另有封底)、3.1、3.2 …… 附表在最尾端；
    # 搬完再刪掉 ContentTemplate（IHG 另把封底移到最後），成品就是 封面 / 3.1 / 附表 / 3.2 …
    # ⚠️ 附表可能不只一頁（`_add_table_slides()` 每 ROWS_PER_SLIDE 列切一頁），整組一起搬。
    # ⚠️ 這段必須排在所有 Z1 超連結套用之後，理由見 `_move_slides()` 的 docstring。
    # 搬移失敗只記 warning 不中斷 —— 順序不對還能看，簡報產不出來就什麼都沒有。
    if _uf_first_idx is not None and len(prs.slides) > _uf_first_idx:
        try:
            _move_slides(
                prs,
                _uf_first_idx,
                len(prs.slides) - _uf_first_idx,
                _uf_insert_idx,
            )
        except Exception as _mv_e:
            logger.warning(
                "未完成附表搬移失敗，維持原本的最末頁位置：%s", _mv_e, exc_info=True
            )

    # ── IHG 模板：刪除 ContentTemplate，封底移到最末頁 ────────────────────────
    if is_ihg:
        _delete_slide(prs, TMPL)
        _move_slide_to_end(prs, 1)
    else:
        _delete_slide(prs, TMPL)

    buf = BytesIO()
    prs.save(buf)
    buf.seek(0)
    return buf


# ═══════════════════════════════════════════════════════
# Router endpoint
# ═══════════════════════════════════════════════════════


@router.post("/export", summary="trigger repair PPTX export (dazhi / luqun)")
def export_repair_pptx(
    body: RepairPptBody = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if body.module not in ("dazhi", "luqun"):
        raise HTTPException(status_code=400, detail="module must be dazhi or luqun")

    module_prefix = {
        "dazhi": "\u98ef\u5e97\u5de5\u52d9\u5831\u4fee",
        "luqun": "\u5546\u5834\u5de5\u52d9\u5831\u4fee",
    }
    try:
        pptx_buf = _build_repair_pptx(body.module, body.year, body.month, db)
    except Exception as e:
        logger.error("repair pptx build error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"PPTX build failed: {e}")

    filename = f"{module_prefix[body.module]}{body.month}\u6708\u5831\u544a.pptx"
    encoded = quote(filename)
    return StreamingResponse(
        pptx_buf,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
        },
    )


# ═══════════════════════════════════════════════════════
# Diagnostic endpoint
# ═══════════════════════════════════════════════════════


@router.get(
    "/diag/chart", summary="test matplotlib chart generation (no auth required)"
)
def diag_chart():
    import sys, traceback as _tb

    result: dict = {}
    try:
        import matplotlib

        result["matplotlib_version"] = matplotlib.__version__
        result["matplotlib_path"] = matplotlib.__file__
    except Exception as e:
        result["matplotlib_import_error"] = str(e)
        return result
    try:
        font = _cjk_font()
        result["cjk_font"] = font or "not found"
    except Exception as e:
        result["cjk_font_error"] = str(e)
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        result["backend"] = matplotlib.get_backend()
    except Exception as e:
        result["backend_error"] = _tb.format_exc()
        return result
    try:
        from io import BytesIO

        fig, ax = plt.subplots(figsize=(4, 2), dpi=72)
        ax.bar(["A", "B", "C"], [3, 7, 5])
        ax.set_title("test")
        buf = BytesIO()
        fig.savefig(buf, format="png", dpi=72, bbox_inches="tight")
        buf.seek(0)
        size = len(buf.read())
        plt.close(fig)
        result["simple_chart_ok"] = True
        result["simple_chart_bytes"] = size
    except Exception:
        result["simple_chart_ok"] = False
        result["simple_chart_error"] = _tb.format_exc()
        return result
    fake_rows = [
        {"type": "A", "row_total": 40, "cum_pct": 40.0},
        {"type": "B", "row_total": 25, "cum_pct": 25.0},
        {"type": "C", "row_total": 15, "cum_pct": 15.0},
    ]
    try:
        buf = _make_pareto_chart(fake_rows)
        result["pareto_chart_ok"] = buf is not None
        result["pareto_chart_bytes"] = len(buf.read()) if buf else 0
    except Exception:
        result["pareto_chart_ok"] = False
        result["pareto_chart_error"] = _tb.format_exc()
    try:
        buf = _make_pie_chart(fake_rows)
        result["pie_chart_ok"] = buf is not None
        result["pie_chart_bytes"] = len(buf.read()) if buf else 0
    except Exception:
        result["pie_chart_ok"] = False
        result["pie_chart_error"] = _tb.format_exc()
    result["python_version"] = sys.version
    return result

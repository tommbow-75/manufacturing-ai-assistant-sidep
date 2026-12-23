"""Monitoring dashboard (D22): machine status, failure-rate trend, SPC + power Cpk, drift.

    python -m streamlit run dashboard/app.py        # http://localhost:8501

Sections, in the order D22 fixes, and where their numbers come from:
1. Machine status   newest reading of each machine (MySQL) -> one POST /predict (API), cached
2. Failure trend    failure rate per machine and day (MySQL), machine 3 against the rest
3. SPC + Cpk        power [W] per reading (MySQL): +-3 sigma chart, Cp / Cpk vs 3,500-9,000 W
4. Drift            GET /metrics (API): PSI per feature

Settings: API_URL (default http://127.0.0.1:8000), DASHBOARD_RISK_TTL_S (default 300) and
the MYSQL_* settings of .env (common/config.py). A source that is down only empties its own
sections, with the reason (dashboard/data.py); the other sections are drawn as usual.
Only successful fetches are cached, so a source that comes back shows up on the next rerun.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # `streamlit run dashboard/app.py` only puts dashboard/ on the path
    sys.path.insert(0, str(ROOT))

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from common.config import load_dashboard_settings  # noqa: E402
from dashboard import data, spc  # noqa: E402
from ml.features import power_w  # noqa: E402

FOCUS_MACHINE = 3                          # the simulated scenario (ADR-003)
SPEC_LSL, SPEC_USL = 3500.0, 9000.0        # power spec limits [W] (D16; PWF outside them)
BASELINE_END = pd.Timestamp("2026-10-04")  # phase I = the first three days, before the scenario
TREND_BUCKET_HOURS = 24
DB_CACHE_TTL_S = 60
DAILY_TICKS = alt.TickCount(interval="day", step=1)  # one tick per simulated day

LEVELS = {"stable": "穩定", "watch": "注意", "alert": "警示",
          "insufficient_data": "樣本不足", "no_baseline": "無基準"}
LEVEL_COLORS = {"watch": "#fff3cd", "alert": "#f8d7da"}
VERDICTS = {"sufficient": "足夠（≥ 1.33）", "marginal": "勉強（1.0–1.33）", "insufficient": "不足（< 1.0）"}
FOCUS_COLOR, REST_COLOR, OTHER_COLOR = "#257de0", "#444444", "#d0d0d0"
OOC_COLOR, LIMIT_COLOR, SPEC_COLOR = "#d62728", "#d62728", "#f2a600"

st.set_page_config(page_title="製造現場監控儀表板", layout="wide")

try:
    settings = load_dashboard_settings()
except ValueError as exc:  # a malformed setting: nothing sensible to draw
    st.error(f"設定錯誤：{exc}")
    st.stop()


class _Unavailable(Exception):
    """Raised inside a cached function so a failure is never cached."""


# --- cached fetches (successes only) -----------------------------------------------------
# The leading underscore keeps the settings (with the password) out of the cache key.

@st.cache_data(ttl=DB_CACHE_TTL_S, show_spinner=False)
def _latest(_db, key: str):
    return _unwrap(data.latest_readings(_db))


@st.cache_data(ttl=DB_CACHE_TTL_S, show_spinner=False)
def _trend(_db, key: str, bucket_hours: int):
    return _unwrap(data.failure_rate_trend(_db, bucket_hours))


@st.cache_data(ttl=DB_CACHE_TTL_S, show_spinner=False)
def _power(_db, key: str, machine_id: int | None):
    return _unwrap(data.power_series(_db, machine_id))


@st.cache_data(ttl=settings.risk_cache_ttl_s, show_spinner=False)
def _risk(api_url: str, readings: pd.DataFrame):
    return _unwrap(data.predict_risk(api_url, readings)), datetime.now()


def _unwrap(result: data.Fetched):
    if not result.ok:
        raise _Unavailable(result.error)
    return result.data


def fetch(fn, *args) -> data.Fetched:
    try:
        return data.Fetched(data=fn(*args))
    except _Unavailable as exc:
        return data.Fetched(error=str(exc))


DB = settings.db
DB_KEY = f"{DB.host}:{DB.port}/{DB.database}" if DB else "none"

# --- header ------------------------------------------------------------------------------

st.title("製造現場監控儀表板")
st.caption(
    f"預測 API：`{settings.api_url}`　資料庫：`{DB_KEY}`　"
    "資料：AI4I 2020（公開資料集）。機台編號與時間軸（2026-10-01～10-07）是模擬的，"
    "「3 號機後段故障變多」是刻意設計的展示情境（ADR-003），不是資料本身的發現。"
)
if st.button("重新整理（清除快取）"):
    st.cache_data.clear()

# --- 1. machine status -------------------------------------------------------------------

st.header("1. 機台狀態")
latest = fetch(_latest, DB, DB_KEY)
if not latest.ok:
    st.warning(f"**資料庫無法使用**，取不到各機台的最新讀值，所以也無法計算風險分數。\n\n原因：{latest.error}")
else:
    readings = latest.data
    risk = fetch(_risk, settings.api_url, readings)
    table = pd.DataFrame({
        "機台": readings["machine_id"].map(lambda m: f"{m} 號機"),
        "最新讀值時間": readings["reading_ts"],
        "品質等級": readings["quality_type"],
        "環境溫度 K": readings["air_temp_k"],
        "製程溫度 K": readings["process_temp_k"],
        "轉速 rpm": readings["rotational_speed_rpm"],
        "扭力 Nm": readings["torque_nm"],
        "刀具磨耗 min": readings["tool_wear_min"],
        "功率 W": power_w(readings["torque_nm"], readings["rotational_speed_rpm"].astype(float)).round(0),
    })
    if risk.ok:
        scores, scored_at = risk.data
        table["故障機率"] = [p * 100 for p in scores.probabilities]
        table["判定"] = ["警報" if hit else "正常" for hit in scores.predicted]
        cols = st.columns([2, 1, 1, 1])
        cols[0].metric("模型版本", scores.model_version)
        cols[1].metric("門檻（成本法 10:1）", f"{scores.threshold:g}")
        cols[2].metric("警報機台", f"{sum(scores.predicted)} / {len(scores.predicted)}")
        cols[3].metric("分數計算時間", scored_at.strftime("%H:%M:%S"))
    else:
        st.warning(f"**預測 API 無法提供風險分數**，下表只有最新讀值。\n\n原因：{risk.error}")

    styled = table.style.format({"故障機率": "{:.3f}%", "環境溫度 K": "{:.1f}", "製程溫度 K": "{:.1f}",
                                 "扭力 Nm": "{:.1f}", "功率 W": "{:,.0f}"})
    if "判定" in table:
        styled = styled.apply(
            lambda row: ["background-color: #f8d7da" if row["判定"] == "警報" else ""] * len(row), axis=1)
    st.dataframe(styled, hide_index=True)
    if risk.ok:
        st.caption(
            f"故障機率由預測 API 一次批次計算（request_id `{scores.request_id}`），結果快取 "
            f"{settings.risk_cache_ttl_s} 秒（`DASHBOARD_RISK_TTL_S`）。每次重新計算，這 {len(table)} 筆讀值會寫進 "
            "`prediction_logs`，也算進漂移指標的視窗：它們是真實讀值，屬於正常流量（見 docs/setup-guide.md 第 10 步）。"
        )

# --- 2. failure-rate trend ---------------------------------------------------------------

st.header("2. 故障率趨勢")
trend = fetch(_trend, DB, DB_KEY, TREND_BUCKET_HOURS)
if not trend.ok:
    st.warning(f"**資料庫無法使用**，無法顯示故障率趨勢。\n\n原因：{trend.error}")
else:
    per_machine = trend.data
    compared = data.machine_vs_rest(per_machine, focus=FOCUS_MACHINE)
    focus_label, rest_label = f"{FOCUS_MACHINE} 號機", "其他 9 台（合計）"
    compared["series"] = compared["group"].map({"focus": focus_label, "rest": rest_label})
    others = per_machine[per_machine["machine_id"] != FOCUS_MACHINE].assign(
        series=lambda d: d["machine_id"].map(lambda m: f"{m} 號機"))

    x = alt.X("bucket_start:T", title="模擬時間（每天）", axis=alt.Axis(format="%m-%d", tickCount=DAILY_TICKS))
    y = alt.Y("failure_rate:Q", title="故障率", axis=alt.Axis(format="%"))
    tooltip = [alt.Tooltip("series:N", title="機台"), alt.Tooltip("bucket_start:T", title="日期", format="%Y-%m-%d"),
               alt.Tooltip("failure_rate:Q", title="故障率", format=".2%"),
               alt.Tooltip("failures:Q", title="故障"), alt.Tooltip("readings:Q", title="讀值")]
    background = alt.Chart(others).mark_line(color=OTHER_COLOR, strokeWidth=1).encode(
        x=x, y=y, detail="machine_id:N", tooltip=tooltip)
    lines = alt.Chart(compared).mark_line(point=alt.OverlayMarkDef(size=60), strokeWidth=2.5).encode(
        x=x, y=y, tooltip=tooltip,
        color=alt.Color("series:N", title=None, scale=alt.Scale(domain=[focus_label, rest_label],
                                                                range=[FOCUS_COLOR, REST_COLOR]),
                        legend=alt.Legend(orient="top")),
        strokeDash=alt.StrokeDash("series:N", scale=alt.Scale(domain=[focus_label, rest_label],
                                                              range=[[1, 0], [6, 4]]), legend=None),
    )
    st.altair_chart((background + lines).properties(height=320), width="stretch")

    days = compared.pivot(index="bucket_start", columns="group", values="failure_rate")
    last_day = days.index.max()
    focus_rate, rest_rate = days.loc[last_day, "focus"], days.loc[last_day, "rest"]
    cols = st.columns(3)
    cols[0].metric(f"{focus_label}（{last_day:%m-%d}）", f"{focus_rate:.2%}",
                   delta=f"{(focus_rate - rest_rate) * 100:+.2f} 個百分點 vs 其他機台", delta_color="inverse")
    cols[1].metric(f"其他 9 台合計（{last_day:%m-%d}）", f"{rest_rate:.2%}")
    st.caption(
        "藍線：3 號機；黑色虛線：其他 9 台合計（故障數 ÷ 讀值數）；灰色細線：其他各機台。"
        "⚠️ 模擬情境（ADR-003）：從第 4 天起，故障資料以逐漸升高的機率被指派給 3 號機。"
        "AI4I 本身後段的故障就比較少（全廠前段 4.70%、後段 2.08%），所以要看「同一天跨機台比較」："
        "其他機台都在下降，只有 3 號機上升。第 3～4 天全廠一起升高是原始資料的分佈，與模擬無關。"
    )

# --- 3. SPC control chart and power Cpk --------------------------------------------------

st.header("3. SPC 管制圖與功率 Cpk")
ALL_MACHINES = 0  # selectbox value for "all machines" (None would mean "nothing selected")
choices = [FOCUS_MACHINE, ALL_MACHINES, *[m for m in range(1, 11) if m != FOCUS_MACHINE]]
machine = st.selectbox("機台", choices, format_func=lambda m: "全部機台" if m == ALL_MACHINES else f"{m} 號機")
power = fetch(_power, DB, DB_KEY, None if machine == ALL_MACHINES else machine)
if not power.ok:
    st.warning(f"**資料庫無法使用**，無法畫管制圖。\n\n原因：{power.error}")
else:
    series = power.data
    baseline = series[series["reading_ts"] < BASELINE_END]
    monitored = series[series["reading_ts"] >= BASELINE_END]
    if len(baseline) < 2 or len(monitored) < 2:
        st.info("資料太少，無法估計管制界限（基準期與監控期各至少要 2 筆）。")
    else:
        limits = spc.control_limits(baseline["power_w"])
        series = series.assign(
            out=spc.out_of_control(series["power_w"], limits),
            period=["基準期" if ts < BASELINE_END else "監控期" for ts in series["reading_ts"]],
        )
        caps = {name: spc.capability(part["power_w"], SPEC_LSL, SPEC_USL)
                for name, part in (("基準期", baseline), ("監控期", monitored))}

        x = alt.X("reading_ts:T", title="模擬時間", axis=alt.Axis(format="%m-%d", tickCount=DAILY_TICKS))
        y = alt.Y("power_w:Q", title="功率 W", scale=alt.Scale(zero=False))
        point_tooltip = [alt.Tooltip("udi:Q", title="UDI"), alt.Tooltip("machine_id:Q", title="機台"),
                         alt.Tooltip("reading_ts:T", title="時間", format="%m-%d %H:%M"),
                         alt.Tooltip("power_w:Q", title="功率 W", format=",.0f")]
        points = alt.Chart(series[~series["out"]]).mark_circle(size=14, color="#7a9cc6", opacity=0.6).encode(
            x=x, y=y, tooltip=point_tooltip)
        outliers = alt.Chart(series[series["out"]]).mark_circle(size=70, color=OOC_COLOR).encode(
            x=x, y=y, tooltip=point_tooltip)
        lines = pd.DataFrame([
            ("UCL", limits.ucl, "control"), ("中心線", limits.center, "center"), ("LCL", limits.lcl, "control"),
            ("USL 9,000", SPEC_USL, "spec"), ("LSL 3,500", SPEC_LSL, "spec"),
        ], columns=["name", "value", "kind"])
        rules = alt.Chart(lines).mark_rule(strokeWidth=1.5).encode(
            y="value:Q",
            color=alt.Color("kind:N", scale=alt.Scale(domain=["center", "control", "spec"],
                                                      range=[REST_COLOR, LIMIT_COLOR, SPEC_COLOR]), legend=None),
            strokeDash=alt.StrokeDash("kind:N", scale=alt.Scale(domain=["center", "control", "spec"],
                                                                range=[[1, 0], [6, 4], [2, 2]]), legend=None),
            tooltip=[alt.Tooltip("name:N", title="線"), alt.Tooltip("value:Q", title="W", format=",.0f")],
        )
        # control-limit names at the left edge, spec-limit names at the right edge: they never overlap
        labels = alt.Chart(lines[lines["kind"] != "spec"]).mark_text(align="left", dx=4, dy=-6, fontSize=11).encode(
            x=alt.value(0), y="value:Q", text="name:N")
        spec_labels = alt.Chart(lines[lines["kind"] == "spec"].assign(ts=series["reading_ts"].max())).mark_text(
            align="right", dy=-6, fontSize=11).encode(x="ts:T", y="value:Q", text="name:N")
        split = alt.Chart(pd.DataFrame({"ts": [BASELINE_END]})).mark_rule(color="#888888", strokeDash=[3, 3]).encode(
            x="ts:T")
        split_label = alt.Chart(pd.DataFrame({"ts": [BASELINE_END], "text": ["← 基準期｜監控期 →"]})).mark_text(
            dy=-8, fontSize=11, color="#666666").encode(x="ts:T", y=alt.value(0), text="text:N")
        chart = (points + outliers + rules + labels + spec_labels + split + split_label).properties(height=380)
        st.altair_chart(chart, width="stretch")

        counts = series.groupby("period")["out"].agg(["sum", "count"])
        cols = st.columns(4)
        cols[0].metric("中心線（基準期平均）", f"{limits.center:,.1f} W")
        cols[1].metric("管制界限 LCL～UCL（±3σ）", f"{limits.lcl:,.1f}～{limits.ucl:,.1f} W",
                       help=f"σ = 基準期 {limits.n} 筆的樣本標準差 {limits.sigma:,.1f} W")
        cols[2].metric("超出管制界限：基準期", f"{int(counts.loc['基準期', 'sum'])} / {int(counts.loc['基準期', 'count'])} 點")
        cols[3].metric("超出管制界限：監控期", f"{int(counts.loc['監控期', 'sum'])} / {int(counts.loc['監控期', 'count'])} 點")

        cap_table = pd.DataFrame([{
            "期間": name, "讀值": cap.n, "平均 μ (W)": cap.mean, "標準差 σ (W)": cap.sigma,
            "Cp": cap.cp, "Cpk": cap.cpk, "判讀": VERDICTS[spc.capability_verdict(cap.cpk)],
            "規格外（< 3,500 或 > 9,000 W）": int(((part["power_w"] < SPEC_LSL) | (part["power_w"] > SPEC_USL)).sum()),
        } for (name, cap), part in zip(caps.items(), (baseline, monitored))])
        st.dataframe(cap_table.style.format({"平均 μ (W)": "{:,.1f}", "標準差 σ (W)": "{:,.1f}",
                                             "Cp": "{:.3f}", "Cpk": "{:.3f}"}), hide_index=True)
        st.caption(
            "管制界限（紅色虛線）＝基準期（10-01～10-03）平均 ± 3σ，是「製程的聲音」：製程平常會跑多寬。"
            "規格界限（黃色點線）3,500～9,000 W 是「客戶的聲音」：超出就是功率故障（PWF）的條件。"
            "Cpk = min(USL − μ, μ − LSL) ÷ 3σ；≥ 1.33 足夠、1.0～1.33 勉強、< 1.0 不足。"
            "每一點各自判斷，不使用「連續 7 點同側」這類依時間順序的規則（D16）。"
        )

# --- 4. drift ----------------------------------------------------------------------------

st.header("4. 漂移指標")
drift = data.drift_metrics(settings.api_url)
if not drift.ok:
    # The API may be down, or up but without its database (503): the reason says which.
    st.warning(f"**漂移指標無法取得**（預測 API 的 `/metrics`）。\n\n原因：{drift.error}")
else:
    m = drift.data
    cols = st.columns([1, 1, 2])
    cols[0].metric("整體等級", LEVELS.get(m["overall_level"], m["overall_level"]))
    cols[1].metric("比較的預測筆數", f"{m['samples']} / {m.get('window_size', '?')}",
                   help=f"最近 {m.get('window_size')} 筆預測紀錄；少於 {m.get('min_samples')} 筆不計算 PSI")
    cols[2].metric("模型版本", m.get("model_version", "?"))
    if m["overall_level"] == "insufficient_data":
        st.info(f"樣本不足：目前只有 {m['samples']} 筆預測紀錄，至少要 {m.get('min_samples')} 筆才計算 PSI。")
    items = pd.DataFrame([{
        "項目": item["name"], "類型": "特徵" if item["kind"] == "feature" else "預測機率",
        "PSI": item["psi"], "等級": LEVELS.get(item["level"], item["level"]), "_level": item["level"],
    } for item in m["items"]])
    styled = items.style.format({"PSI": lambda v: "—" if pd.isna(v) else f"{v:.4f}"}).apply(
        lambda row: [f"background-color: {LEVEL_COLORS[row['_level']]}" if row["_level"] in LEVEL_COLORS else ""]
        * len(row), axis=1)
    st.dataframe(styled, hide_index=True, column_order=["項目", "類型", "PSI", "等級"],
                 height=35 * (len(items) + 1) + 3)  # every item visible, no inner scrollbar
    thresholds = m.get("thresholds", {})
    st.caption(f"PSI < {thresholds.get('watch_from', 0.1)} 穩定、{thresholds.get('watch_from', 0.1)}～"
               f"{thresholds.get('alert_above', 0.25)} 注意、> {thresholds.get('alert_above', 0.25)} 警示"
               "（經驗值，不是統計檢定；見 docs/setup-guide.md 第 9 步）。")

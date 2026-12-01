"""Dashboard Streamlit phân tích kỹ năng thị trường IT Việt Nam (5 trang, giao diện thân thiện).

Chạy:
    python -m streamlit run dashboard/app_1.py
"""
import re
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import theme as T


st.set_page_config(page_title="Dashboard kỹ năng IT Việt Nam", layout="wide")
T.apply(st)
st.title("Dashboard đặc điểm yêu cầu kỹ năng IT Việt Nam")   # hiện ngay, trước khi đọc dữ liệu

BASE = Path(__file__).parent
LEVELS = ["Entry", "Middle", "Senior", "Lead+"]
ALL_LV = "TẤT CẢ"
SENIOR_PLUS = "Senior+ (gộp 2 bậc trên)"
ALL_ROLES = "TẤT CẢ nhóm nghề"
MIN_TOP_ROLES = 5

# --- cỡ chữ & khoảng cách dùng chung cho mọi biểu đồ
FONT = 15          # chữ chung
FONT_TICK = 14     # nhãn trục
FONT_TITLE = 18    # tiêu đề biểu đồ
FONT_LABEL = 14    # số liệu trên cột

TIER_OPTIONS = {
    "Cốt lõi (Core ≥ 30%)": "Cốt lõi",
    "Phổ biến (Common 15–30%)": "Phổ biến",
    "Mở rộng (< 15%)": "Mở rộng",
}
TIER_VI_MAP = {"core": "Cốt lõi", "common": "Phổ biến"}
TIER_COLORS = {"Cốt lõi": T.DARK, "Phổ biến": T.GREEN, "Mở rộng": T.SAGE}
LANG_MAP = {"English": "Tiếng Anh", "Japanese": "Tiếng Nhật", "Chinese": "Tiếng Trung", "German": "Tiếng Đức"}

# ============================================================================= tìm & đọc dữ liệu
def first_existing(*cands):
    for c in cands:
        if c and Path(c).exists():
            return Path(c)
    return None

def _default_results():
    p = first_existing(BASE / "results", Path.cwd() / "results", BASE.parent / "results")
    return str(p or BASE / "results")

RES = Path(_default_results())
#_ROOTS = [BASE, Path.cwd(), RES.parent]
BASE = Path(__file__).parent          # dashboard/
ROOT = BASE.parent                    # thư mục gốc dự án
DERIVED = ROOT / "data" / "derived"
REFERENCE = ROOT / "data" / "reference"
JD_PATH = str(DERIVED / "jd_skill_binary.csv")
TAX_PATH = str(REFERENCE / "skill_taxonomy.csv")

def rq_path(sub, fname):
    return first_existing(RES / sub / fname, RES / fname)

@st.cache_data(show_spinner=False)
def _read_csv(path, mtime):
    return pd.read_csv(path, encoding="utf-8-sig")

@st.cache_data(show_spinner=False)
def _read_xlsx(path, mtime):
    return pd.read_excel(path, sheet_name=None)

def load_csv(sub, fname):
    p = rq_path(sub, fname)
    return None if p is None else _read_csv(str(p), p.stat().st_mtime)

def load_labels():
    if not TAX_PATH or not Path(TAX_PATH).is_file():
        return {}
    t = _read_csv(TAX_PATH, Path(TAX_PATH).stat().st_mtime)
    if "canonical" not in t.columns:
        return {}

    def slug(c):
        s = str(c).lower().replace("c++", "cpp").replace("c#", "csharp").replace(".net", "dotnet")
        return "skill_" + re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return {slug(c): str(c) for c in t.canonical}

LABELS = load_labels()

def lab(x):
    """Tên cột skill -> nhãn hiển thị."""
    key = x if str(x).startswith("skill_") else f"skill_{x}"
    return LABELS.get(key) or str(x).replace("skill_", "").replace("_", " ")

def lab_combo(s):
    return " + ".join(lab(p.strip()) for p in str(s).split(" + "))


def combo_parts(s):
    return {lab(p.strip()) for p in str(s).split(" + ")}


# ============================================================================= tiện ích chung
def canon_role(s):
    """Gộp các nhãn chỉ khác hoa/thường hoặc khoảng trắng về dạng phổ biến nhất."""
    s = s.astype("string").str.strip()
    key = s.str.casefold()
    canon = s.groupby(key).agg(lambda x: x.value_counts().idxmax())
    return key.map(canon)


def as_bool(s):
    return s.astype(str).str.strip().str.lower().eq("true")


def with_err(d, pct="pct", lo="ci_low_pct", hi="ci_high_pct"):
    return d.assign(err_plus=(d[hi] - d[pct]).clip(lower=0), err_minus=(d[pct] - d[lo]).clip(lower=0))


def top_n(label, available, default, key, lo=3):
    """Thanh trượt chỉ kéo tới số phần tử thật sự có; quá ít thì hiển thị hết."""
    available = int(available)
    if available <= lo:
        return available
    return st.slider(label, lo, available, min(int(default), available), key=f"{key}_{available}")


def bar_h(n, per=30, base=150, lo=300):
    """Chiều cao biểu đồ: gọn hơn trước nhưng vẫn đủ chỗ cho chữ cỡ lớn."""
    return max(lo, base + per * n)


def polish(fig):
    """Định dạng chung: chữ to hơn, nhãn cách xa biểu đồ, legend nằm trên đầu (không dính nhãn trục)."""
    has_title = bool(fig.layout.title.text)
    n_legend = sum(1 for t in fig.data if t.showlegend is not False)
    multi = n_legend > 1 and fig.layout.showlegend is not False

    fig.update_layout(
        font=dict(size=FONT),
        bargap=0.35,
        margin=dict(l=20, r=50, t=(110 if has_title and multi else 70 if has_title else 40 if multi else 20), b=60),
    )
    if has_title:
        fig.update_layout(title=dict(font=dict(size=FONT_TITLE), x=0, xanchor="left", y=0.97, yanchor="top"))
    if multi:
        fig.update_layout(legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="left", x=0,
                                      title_text="", font=dict(size=FONT_TICK), tracegroupgap=4))

    fig.update_xaxes(tickfont=dict(size=FONT_TICK), title_font=dict(size=FONT), title_standoff=16, automargin=True)
    fig.update_yaxes(tickfont=dict(size=FONT_TICK), title_font=dict(size=FONT), title_standoff=16, automargin=True)
    try:   # khoảng cách giữa nhãn và đường trục (cần plotly mới)
        fig.update_yaxes(ticklabelstandoff=12)
        fig.update_xaxes(ticklabelstandoff=6)
    except ValueError:
        pass
    fig.update_traces(textfont_size=FONT_LABEL, selector=dict(type="bar"))
    fig.update_traces(textfont_size=FONT_LABEL, selector=dict(type="heatmap"))
    return fig


def show(fig, target=st):
    target.plotly_chart(polish(fig), theme=None)


def missing(script):
    st.info(f"Chưa có kết quả của {script} trong thư mục {RES}. Chạy `python run_all.py --input jd_skill_binary.csv "
            f"--taxonomy skill_taxonomy.csv` rồi tải lại trang.")


def note(text):
    st.markdown(f'<div class="note">{text}</div>', unsafe_allow_html=True)
    st.write("")


def card(col, label, value, sub="", height=160):
    """Thẻ insight: chiều cao cố định nên các thẻ luôn bằng nhau."""
    try:
        box = col.container(border=True, height=height)
    except TypeError:       # Streamlit cũ không hỗ trợ height
        box = col.container(border=True)
    with box:
        st.caption(label)
        st.markdown(f'<div style="font-size:1.5rem;font-weight:700;line-height:1.25">{value}</div>',
                    unsafe_allow_html=True)
        if sub:
            st.caption(sub)


def methods(md):
    """Khối ghi chú phương pháp đặt cuối mỗi trang."""
    st.write("")
    with st.expander("Ghi chú phương pháp & chỉ số kỹ thuật"):
        st.markdown(md)


def pct_bar_style(fig, xmax=None, labels=True):
    """labels=False: không in số trên cột (dùng ci_labels để in số ở cuối thanh sai số)."""
    if labels:
        fig.update_traces(texttemplate="%{x:.1f}%", textposition="outside", cliponaxis=False)
    else:
        fig.update_traces(cliponaxis=False)
    if xmax:
        fig.update_xaxes(range=[0, xmax])
    return fig


def ci_labels(fig, x_hi, y, pct):
    """In số % ngay sau đầu mút thanh sai số (không đè lên đường kẻ)."""
    fig.add_scatter(x=list(x_hi), y=list(y), mode="text", text=[f"  {p:.1f}%" for p in pct],
                    textposition="middle right", textfont=dict(size=FONT_LABEL), showlegend=False,
                    hoverinfo="skip", cliponaxis=False)


# ============================================================================= Trang 1: Tổng quan
def tab_overview():
    if not JD_PATH or not Path(JD_PATH).is_file():
        st.info("Chưa tìm thấy jd_skill_binary.csv (đặt trong data/derived/) nên chưa có số liệu tổng quan. "
                "Các trang còn lại vẫn dùng được.")
        return
    jd = _read_csv(JD_PATH, Path(JD_PATH).stat().st_mtime)
    if "expertise_category" in jd.columns:
        jd = jd.assign(expertise_category=canon_role(jd.expertise_category))

    c = st.columns(4)
    card(c[0], "Tổng số tin tuyển dụng", f"{len(jd):,}")
    if "expertise_category" in jd.columns:
        card(c[1], "Số nhóm nghề", f"{int(jd.expertise_category.nunique())}")
    if "skills_status" in jd.columns:
        card(c[2], "Tỷ lệ tin có Hard Skill", f"{100 * (jd.skills_status == 'has_hard').mean():.1f}%")
    if "city" in jd.columns:
        card(c[3], "Số tỉnh/thành phố", f"{int(jd.city.nunique())}")

    l, r = st.columns(2)
    if "expertise_category" in jd.columns:
        v = jd.expertise_category.value_counts().rename_axis("role").reset_index(name="n").iloc[::-1]
        fig = px.bar(v, x="n", y="role", orientation="h", text="n", title="Số tin tuyển dụng theo nhóm nghề",
                     labels={"n": "Số tin", "role": "Nhóm nghề"}, height=bar_h(len(v)))
        fig.update_traces(texttemplate="%{x:,}", textposition="outside", cliponaxis=False,
                          marker_color=T.DARK, hovertemplate="<b>%{y}</b><br>%{x:,} tin<extra></extra>")
        fig.update_xaxes(range=[0, v.n.max() * 1.2])
        show(fig, l)
    if "source" in jd.columns:
        v = jd.source.value_counts().rename_axis("source").reset_index(name="n")
        v["label"] = v.apply(lambda x: f"{x.n:,}<br>({100 * x.n / v.n.sum():.1f}%)", axis=1)
        fig = px.bar(v, x="source", y="n", color="source", text="label", title="Số tin tuyển dụng theo nguồn dữ liệu",
                     color_discrete_sequence=[T.DARK, T.TEAL, T.GREEN, T.SAGE],
                     labels={"n": "Số tin", "source": "Nguồn"}, height=bar_h(len(v) * 3))
        fig.update_traces(textposition="outside", cliponaxis=False,
                          hovertemplate="<b>%{x}</b><br>%{y:,} tin<extra></extra>")
        fig.update_layout(showlegend=False)
        fig.update_yaxes(range=[0, v.n.max() * 1.25])
        show(fig, r)

    if {"expertise_category", "source"} <= set(jd.columns):
        x = jd.groupby(["expertise_category", "source"]).size().rename("n").reset_index()
        x["share"] = 100 * x.n / x.groupby("expertise_category").n.transform("sum")
        fig = px.bar(x, x="expertise_category", y="n", color="source", barmode="stack", custom_data=["share"],
                     color_discrete_sequence=[T.DARK, T.TEAL, T.GREEN, T.SAGE],
                     labels={"expertise_category": "Nhóm nghề", "n": "Số tin", "source": "Nguồn"},
                     title="Cơ cấu nguồn dữ liệu trong từng nhóm nghề", height=460)
        fig.update_traces(hovertemplate="<b>%{x}</b><br>Nguồn: %{fullData.name}<br>"
                                        "%{y:,} tin (%{customdata[0]:.1f}% của nhóm nghề)<extra></extra>")
        show(fig)

    methods("- **Tin có Hard Skill**: tin có ít nhất một kỹ năng kỹ thuật được nhận diện (`skills_status = has_hard`).\n"
            "- Tỷ lệ phần trăm ở biểu đồ nguồn tính trên tổng số tin của toàn bộ tập dữ liệu.")


# ============================================================================= Trang 2: Kỹ năng & Tổ hợp (RQ1)
SUB_RED, SUB_GREY, PINK_BG = "#C8102E", "#9E9E9E", "#FDE8EC"


def _rq1_substitutes(cr, role):
    """Tab 1: cặp kỹ năng thay thế nhau (phi < 0), dumbbell thực tế vs kỳ vọng."""
    need = {"skills", "n", "expected_n_both", "phi"}
    if cr is None or cr.empty or not need <= set(cr.columns):
        st.caption("Không có dữ liệu cặp thay thế nào ở nhóm nghề này.")
        return
    s = cr[cr.phi < 0]
    if "loai" in cr.columns:
        s = s[s.loai.fillna("").str.contains("thay_the")]
    s = s.sort_values("phi")
    if s.empty:
        st.caption("Không có cặp thay thế nào ở nhóm nghề này.")
        return

    k = top_n("Số cặp hiển thị", len(s), 8, "rq1_sub_top", lo=3)
    s = s.head(k).copy()
    s["combo"] = s.skills.map(lab_combo)

    # ---- insight nghiệp vụ
    w = s.iloc[0]
    st.info(f"Mạnh nhất ở {role}: **{w.combo}** chỉ có {w.n:,.0f} JD yêu cầu cả hai "
            f"(nếu độc lập sẽ khoảng {w.expected_n_both:,.0f} JD; φ = {w.phi:.2f}). "
            "Các cặp công nghệ này thuộc các hệ sinh thái độc lập, hiếm khi xuất hiện đồng thời trong cùng một JD. "
            "Không nên gộp chung vào một yêu cầu tuyển dụng.")

    # ---- dumbbell
    labels = s.combo.tolist()
    xs, ys = [], []
    for lb, a, b in zip(labels, s.n, s.expected_n_both):
        xs += [a, b, None]
        ys += [lb, lb, None]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color="#D0D0D0", width=3),
                             showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=s.expected_n_both, y=labels, mode="markers", name="Kỳ vọng nếu độc lập",
                             marker=dict(color=SUB_GREY, size=14), customdata=s.phi,
                             hovertemplate="<b>%{y}</b><br>Kỳ vọng: %{x:,.1f} JD<br>φ = %{customdata:.2f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=s.n, y=labels, mode="markers", name="Thực tế cùng có",
                             marker=dict(color=SUB_RED, size=14), customdata=s.phi,
                             hovertemplate="<b>%{y}</b><br>Thực tế: %{x:,.0f} JD<br>φ = %{customdata:.2f}<extra></extra>"))
    fig.update_layout(title="Số JD yêu cầu cả hai kỹ năng: thực tế so với kỳ vọng", height=bar_h(len(s), per=34))
    fig.update_xaxes(title="Số JD", rangemode="tozero")
    fig.update_yaxes(title="Cặp kỹ năng", categoryorder="array", categoryarray=labels[::-1])
    show(fig)

    # ---- bảng chi tiết
    st.dataframe(s[["combo", "n", "expected_n_both", "phi"]].rename(columns={
        "combo": "Cặp kỹ năng", "n": "Số JD cùng có", "expected_n_both": "Số JD kỳ vọng", "phi": "Hệ số φ (tương quan)"}
    ).round({"Số JD kỳ vọng": 1, "Hệ số φ (tương quan)": 3}), hide_index=True)


def _first_col(df, names):
    return next((c for c in names if c in df.columns), None)


def _rq1_implied(role, sub=None):
    """Tab 2: cặp phụ thuộc cao chưa thuộc luật cha-con, bullet bar P(B|A)."""
    hid = None
    for fname in ("skill_implied_pairs.csv", "rq1_hidden_implied_pairs.csv"):
        hid = load_csv("rq1_out", fname)
        if hid is not None:
            break
    if hid is None or hid.empty:
        st.caption("Không có cặp nào.")
        return
    need = {"skill_a", "implies_b", "pct_b_given_a"}
    if not need <= set(hid.columns):
        st.caption("File thiếu cột " + ", ".join(sorted(need - set(hid.columns))) + ".")
        return
    if "role" in hid.columns:
        hid = hid[hid.role == role]
        if hid.empty:
            st.caption(f"Không có cặp nào ở nhóm nghề {role}.")
            return

    d = hid.copy()
    if d.pct_b_given_a.max() <= 1.0:      # nếu lưu dạng tỷ lệ 0-1 thì đổi sang %
        d["pct_b_given_a"] = d.pct_b_given_a * 100
    d = d.sort_values("pct_b_given_a", ascending=False)
    k = top_n("Số cặp hiển thị", len(d), 12, "rq1_imp_top", lo=3)
    d = d.head(k).copy()
    d["pair"] = d.skill_a.map(lab) + " → " + d.implies_b.map(lab)

    # n_a: số JD có A trong phạm vi luật (mẫu số của P(B|A)); n_ab: số JD có cả A và B
    n_a = _first_col(d, ["n_a", "n_jobs_a", "n_has_a", "n_skill_a"])
    n_ab = _first_col(d, ["n_both", "n_ab", "n_a_and_b", "n_jobs_both", "n_a_b"])
    # Tổng JD có kỹ năng A của cả nhóm nghề: ưu tiên cột trong file, nếu không có thì lấy từ bảng core stack
    n_tot_col = _first_col(d, ["n_a_total", "n_total_a", "n_skill_a_total", "n_jobs_a_total"])
    tot_map = {}
    if sub is not None and len(sub):
        if "n_matched" in sub.columns:
            tot_map = dict(zip(sub.skill, sub.n_matched))
        else:
            tot_map = dict(zip(sub.skill, (sub.pct * sub.n_jobs / 100).round()))

    lbls = []
    for i, r in enumerate(d.itertuples(index=False)):
        row = d.iloc[i]
        p = row["pct_b_given_a"]
        a_n = row[n_a] if n_a else None
        ab_n = row[n_ab] if n_ab else (round(p * a_n / 100) if a_n is not None else None)
        tot = row[n_tot_col] if n_tot_col else tot_map.get(row["skill_a"])
        txt = f"  {p:.0f}%"
        if a_n is not None and ab_n is not None:
            txt += f" ({ab_n:,.0f}/{a_n:,.0f} JD)"
        if tot is not None and not pd.isna(tot):
            txt += f" · Tổng {lab(row['skill_a'])}: {tot:,.0f} JD"
        lbls.append(txt)
    d["lbl"] = lbls

    labels = d.pair.tolist()
    fig = go.Figure()
    fig.add_trace(go.Bar(x=[100] * len(d), y=labels, orientation="h", marker_color=PINK_BG, width=0.7,
                         hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Bar(x=d.pct_b_given_a, y=labels, orientation="h", marker_color=SUB_RED, width=0.35,
                         showlegend=False, hovertemplate="<b>%{y}</b><br>P(B|A) = %{x:.1f}%<extra></extra>"))
    fig.add_trace(go.Scatter(x=[100] * len(d), y=labels, mode="text", text=d.lbl, textposition="middle right",
                             textfont=dict(size=FONT_LABEL), cliponaxis=False, showlegend=False, hoverinfo="skip"))
    fig.update_layout(barmode="overlay", title="Khi JD yêu cầu kỹ năng A, bao nhiêu % yêu cầu thêm kỹ năng B?",
                      height=bar_h(len(d), per=34))
    fig.update_xaxes(range=[0, 100], ticksuffix="%", title="% JD có A và cũng có B")
    fig.update_yaxes(title="", categoryorder="array", categoryarray=labels[::-1])
    fig = polish(fig)
    fig.update_layout(margin_r=330)
    st.plotly_chart(fig, theme=None)


def tab_rq1():
    core = load_csv("rq1_out", "rq1_core_stack.csv")
    if core is None:
        return missing("rq1_analysis.py")
    combos = load_csv("rq1_out", "rq1_combos.csv")
    core = core.assign(skill_label=core.skill.map(lab))
    core["tier_vi"] = core.tier.map(lambda t: TIER_VI_MAP.get(str(t).strip().lower(), "Mở rộng"))

    # ---------------- thanh bộ lọc chung (nhóm nghề, tầng kỹ năng, top kỹ năng)
    roles = list(core.role.drop_duplicates())
    default_i = next((i for i, r in enumerate(roles) if str(r).strip().lower() == "backend"), 0)
    f1, f2, f3 = st.columns([1.1, 2, 1])
    role = f1.selectbox("Chọn nhóm nghề", roles, index=default_i, key="rq1_role")
    tier_sel = f2.multiselect("Tầng kỹ năng", ["Tất cả"] + list(TIER_OPTIONS),
                              default=["Cốt lõi (Core ≥ 30%)", "Phổ biến (Common 15–30%)"], key="rq1_tiers")
    top = f3.slider("Số kỹ năng hiển thị (Top)", 5, 30, 10, key="rq1_top")

    sub = core[core.role == role].copy()
    n = int(sub.n_jobs.iloc[0])
    if "role_n_below_small_n" in sub.columns and bool(as_bool(sub.role_n_below_small_n).iloc[0]):
        st.warning(f"{role} chỉ có {n} JD có hard skill: tỷ lệ dao động mạnh, chỉ nên đọc để tham khảo.")
    allowed = set(TIER_OPTIONS.values()) if (not tier_sel or "Tất cả" in tier_sel) else {TIER_OPTIONS[t] for t in tier_sel}
    cr = combos[combos.role == role].copy() if combos is not None and len(combos) else pd.DataFrame()
    pairs = cr[cr["size"] == 2].sort_values("pct", ascending=False) if len(cr) else cr

    # ---------------- Khối 1: tổng quan nhóm nghề
    st.markdown(f"#### 1. Tổng quan nhóm nghề: {role}")
    best = sub.sort_values("pct", ascending=False).iloc[0]
    c = st.columns(3)
    card(c[0], "Số tin có kỹ năng kỹ thuật", f"n = {n:,}")
    card(c[1], "Kỹ năng được yêu cầu nhiều nhất", best.skill_label, f"xuất hiện trong {best.pct:.1f}% JD")
    if len(pairs):
        p0 = pairs.iloc[0]
        card(c[2], "Tổ hợp 2 kỹ năng phổ biến nhất", lab_combo(p0.skills), f"xuất hiện trong {p0.pct:.1f}% JD")
    else:
        card(c[2], "Tổ hợp 2 kỹ năng phổ biến nhất", "Chưa có", "không đủ dữ liệu tổ hợp")

    # ---------------- Khối 2: xếp hạng kỹ năng
    st.markdown("#### 2. Xếp hạng kỹ năng theo mức độ yêu cầu")
    view = sub[sub.tier_vi.isin(allowed)].sort_values("pct", ascending=False).head(top)
    if view.empty:
        st.info("Không có kỹ năng nào ở tầng đã chọn. Hãy chọn thêm tầng ở bộ lọc phía trên.")
    else:
        view = with_err(view)
        view["n_match"] = view["n_matched"] if "n_matched" in view.columns else (view.pct * view.n_jobs / 100).round()
        note_col = next((c_ for c_ in ("rollup_note", "rollup", "children", "child_skills", "includes") if c_ in view.columns), None)
        view["note_html"] = "" if note_col is None else view[note_col].map(
            lambda x: "" if pd.isna(x) or str(x).strip() == "" else f"<br>Gộp kỹ năng con: {x}")
        view = view.iloc[::-1]
        fig = px.bar(view, x="pct", y="skill_label", color="tier_vi", orientation="h",
                     error_x="err_plus", error_x_minus="err_minus", color_discrete_map=TIER_COLORS,
                     category_orders={"skill_label": view.skill_label.tolist()},
                     custom_data=["n_match", "tier_vi", "note_html"],
                     labels={"pct": "% JD yêu cầu kỹ năng", "skill_label": "Kỹ năng", "tier_vi": "Tầng kỹ năng"},
                     title=f"Tỷ lệ tin tuyển dụng yêu cầu từng kỹ năng theo tầng mức độ của nhóm {role} (n = {n:,})", height=bar_h(len(view)))
        pct_bar_style(fig, min(100, float(view.ci_high_pct.max()) * 1.3), labels=False)
        fig.update_traces(error_x=dict(thickness=1, width=3),
                          hovertemplate="<b>%{y}</b><br>%{x:.1f}% JD yêu cầu<br>Số JD yêu cầu: %{customdata[0]:,.0f}"
                                        "<br>Tầng kỹ năng: %{customdata[1]}%{customdata[2]}<extra></extra>")
        ci_labels(fig, view.ci_high_pct, view.skill_label, view.pct)   # số % nằm sau đầu mút đường kẻ
        show(fig)

    # ---------------- Khối 3: tổ hợp (bộ lọc ở trên, biểu đồ ở dưới)
    st.markdown("#### 3. Tổ hợp kỹ năng thường xuất hiện cùng nhau")
    if cr.empty:
        st.info("Chưa có rq1_combos.csv hoặc không đủ kỹ năng ở tầng Cốt lõi/Phổ biến để tính tổ hợp.")
    else:
        # ---- bộ lọc
        g1, g2, g3 = st.columns([2, 1, 2])
        mode = g1.radio("Loại tổ hợp", ["Cặp 2 kỹ năng", "Bộ 3 kỹ năng", "Tổ hợp chứa kỹ năng cụ thể"],
                        horizontal=True, key="rq1_mode")
        topc = g2.slider("Số tổ hợp hiển thị (Top)", 5, 30, 12, key="rq1_topc")
        pick = None
        if mode == "Tổ hợp chứa kỹ năng cụ thể":
            in_combo = set().union(*[combo_parts(s) for s in cr.skills])
            choices = [s for s in sub.sort_values("pct", ascending=False).skill_label if s in in_combo]
            if choices:
                pick = g3.selectbox("Kỹ năng cần tìm (ví dụ: Python, Docker)", choices, key="rq1_pick")

        # ---- chuẩn bị dữ liệu
        series = {"pct": "Tỷ lệ thực tế", "expected_pct": "Kỳ vọng nếu các kỹ năng độc lập"}
        if mode == "Tổ hợp chứa kỹ năng cụ thể":
            pool = cr[cr.skills.map(lambda s: pick in combo_parts(s))] if pick else cr.iloc[0:0]
        else:
            size = 2 if mode.startswith("Cặp") else 3
            pool = cr[cr["size"] == size]
            if size == 3 and "expected_pairwise_pct" in pool.columns:
                series["expected_pairwise_pct"] = "Kỳ vọng nếu chỉ có tương tác theo cặp"
        cs = pool.sort_values("pct", ascending=False).head(topc).copy()

        # ---- biểu đồ
        if mode == "Tổ hợp chứa kỹ năng cụ thể" and not pick:
            st.info("Không có kỹ năng nào xuất hiện trong tổ hợp của nhóm nghề này.")
        elif cs.empty:
            st.info("Không có tổ hợp nào đạt ngưỡng hiển thị.")
        else:
            if pick:
                st.caption(f"Các tổ hợp (cặp và bộ ba) chứa **{pick}** trong {role}, xếp theo mức phổ biến thực tế.")
            cs["combo"] = cs.skills.map(lab_combo)
            long = cs.melt(id_vars=["combo"], value_vars=[k for k in series if k in cs.columns],
                           var_name="loai", value_name="value")
            long["Loại"] = long["loai"].map(series)
            order = cs.combo.tolist()[::-1]
            fig = px.bar(long, x="value", y="combo", color="Loại", barmode="group", orientation="h",
                         category_orders={"combo": order, "Loại": list(series.values())},
                         color_discrete_sequence=[T.DARK, T.SAGE, T.TEAL],
                         labels={"value": "% JD chứa tổ hợp", "combo": "Tổ hợp kỹ năng"},
                         title=f"{role}: các tổ hợp kỹ năng phổ biến nhất (thực tế so với kỳ vọng)",
                         height=bar_h(len(cs) * 2, per=26))
            pct_bar_style(fig, min(100, float(long.value.max()) * 1.2))
            show(fig)
            above = int((cs.pct > cs.expected_pct).sum()) if "expected_pct" in cs.columns else 0
            st.caption(f"Cột 'Tỷ lệ thực tế' cao hơn 'Kỳ vọng' nghĩa là các kỹ năng này đi cùng nhau nhiều hơn mức ngẫu nhiên "
                       f"({above}/{len(cs)} tổ hợp đang hiển thị).")

    # ---------------- Khối 4: chi tiết nâng cao
    with st.expander("Chi tiết nâng cao", expanded=False):
        t1, t2 = st.tabs(["1. Kỹ năng thay thế nhau (hiếm khi đi cùng)",
                          "2. Kỹ năng đi kèm gần như bắt buộc"])
        with t1:
            _rq1_substitutes(cr, role)
        with t2:
            _rq1_implied(role, sub)

    methods("- **Tầng kỹ năng**: Cốt lõi = xuất hiện ở ≥ 30% JD của nhóm nghề; Phổ biến = 15–30%; Mở rộng = dưới 15%.\n"
            "- **Thanh sai số** là khoảng tin cậy Wilson 95% của tỷ lệ JD; số % hiển thị ở cuối thanh sai số.\n"
            "- **Roll-up cha-con**: tỷ lệ của kỹ năng cha (Spring, CI/CD, AWS...) đã gồm cả JD chỉ ghi kỹ năng con.\n"
            "- **Kỳ vọng ngẫu nhiên** = tích các tỷ lệ riêng lẻ nếu các kỹ năng độc lập; với bộ ba còn có mức kỳ vọng nếu chỉ có tương tác theo cặp.\n"
            "- **Hệ số φ** đo mức đi cùng nhau giữa hai kỹ năng (âm = có xu hướng thay thế nhau).\n"
            "- P(B|A) rất cao nghĩa là hầu hết JD có A cũng có B.")


# ============================================================================= Trang 3: Cloud, AI & Ngoại ngữ (RQ2)
def tab_rq2():
    p = rq_path("rq2_out", "rq2_density.xlsx")
    if p is None:
        return missing("rq2_analysis.py")
    try:
        sheets = _read_xlsx(str(p), p.stat().st_mtime)
    except ImportError:
        st.error("Cần thư viện openpyxl để đọc rq2_density.xlsx: chạy `python -m pip install openpyxl`.")
        return

    def norm(d):
        d = d.copy()
        if "n_matched" not in d.columns and "n_jobs_has_skill" in d.columns:
            d["n_matched"] = d["n_jobs_has_skill"]
        if "n_denominator" not in d.columns:
            d["n_denominator"] = d["n_jobs"]
        d["role"] = d["role"].replace({"ALL": ALL_ROLES})
        return d

    parts = []
    d = sheets.get("Cloud_DevOps")
    if d is not None and len(d):
        parts.append(norm(d).assign(metric="Cloud/DevOps", group="Công nghệ"))
    ai = next((sheets[k] for k in ("AI_ML", "AI_LLM", "AI_GenAI") if k in sheets), None)
    has_ai_group = False
    if ai is not None and len(ai):
        ai = norm(ai)
        has_ai_group = "ai_group" in ai.columns
        parts.append(ai.assign(metric=ai["ai_group"] if has_ai_group else "AI/GenAI", group="Công nghệ"))
    else:
        st.warning("Không có dữ liệu nhóm AI trong rq2_density.xlsx nên nhóm này không hiện.")
    d = sheets.get("Ngoai_ngu")
    if d is not None and len(d):
        parts.append(norm(d).assign(metric=d["language"], group="Ngoại ngữ"))
    else:
        for lang in ("English", "Japanese", "Chinese", "German"):
            d = sheets.get(lang)
            if d is not None and len(d):
                parts.append(norm(d).assign(metric=lang, group="Ngoại ngữ"))
    if not parts:
        return missing("rq2_analysis.py")

    dens = pd.concat(parts, ignore_index=True)
    dens["metric"] = dens["metric"].replace(LANG_MAP)
    dens["small"] = as_bool(dens.small_sample) if "small_sample" in dens.columns else dens.n_jobs < 30
    dens = with_err(dens)

    # ---------------- bộ lọc: nhóm nghề + ngoại ngữ
    role_opts = [r for r in dens.role.drop_duplicates() if r != ALL_ROLES]
    is_lang = (dens["group"] == "Ngoại ngữ") & ~dens["metric"].astype(str).str.startswith("Bất kỳ")
    lang_opts = dens[is_lang]["metric"].drop_duplicates().tolist()

    f1, f2 = st.columns(2)
    sel_roles = f1.multiselect("Lọc nhóm nghề", role_opts, default=role_opts, key="rq2_roles")
    sel_langs = f2.multiselect("Lọc ngoại ngữ", lang_opts, default=lang_opts, key="rq2_langs")

    if not sel_roles:
        st.info("Hãy chọn ít nhất một nhóm nghề.")
        return
    view = dens[(dens.role.isin(sel_roles) | (dens.role == ALL_ROLES)) & ~(is_lang & ~dens["metric"].isin(sel_langs))]
    small_roles = sorted(set(view[view.small].role) - {ALL_ROLES})
    if small_roles:
        st.caption("Nhóm nghề có dưới 30 JD, chỉ nên đọc để tham khảo: " + ", ".join(small_roles))

    n_by_role = dens.drop_duplicates("role").set_index("role").n_jobs
    order = [r for r in n_by_role.sort_values(ascending=False).index if r != ALL_ROLES]
    if ALL_ROLES in n_by_role.index:
        order.append(ALL_ROLES)
    order = [r for r in order if r in set(view.role)]

    # ---------------- Khối 1: heatmap 4 cột
    tech = view[(view["group"] == "Công nghệ") & (view["metric"] != "Cloud/DevOps")]["metric"].drop_duplicates().tolist()
    ai_metric = next((m for m in tech if "AI/ML" in str(m) or "rộng" in str(m)), tech[0] if tech else None)
    wanted = [("Cloud/DevOps", "Cloud/DevOps"), ("AI/GenAI", ai_metric), ("Tiếng Anh", "Tiếng Anh"), ("Tiếng Nhật", "Tiếng Nhật")]
    wanted = [(shown, raw) for shown, raw in wanted if raw is not None and raw in set(view["metric"])]
    st.markdown("#### 1. Ma trận tỷ lệ JD yêu cầu Cloud/DevOps, AI/GenAI và ngoại ngữ theo nhóm nghề")
    if wanted:
        m = view.pivot_table(index="role", columns="metric", values="pct")
        m = m[[raw for _, raw in wanted]]
        m.columns = [shown for shown, _ in wanted]
        m = m.reindex(index=order)
        fig = px.imshow(m.round(1), aspect="auto", text_auto=".0f", color_continuous_scale=T.SEQ,
                        labels=dict(color="% JD", x="", y=""), height=bar_h(len(m), per=28))
        fig.update_xaxes(side="top")
        fig.update_traces(hovertemplate="<b>%{y}</b><br>%{x}: %{z:.1f}% JD<extra></extra>")
        show(fig)
    else:
        st.info("Chưa đủ dữ liệu để vẽ heatmap tổng hợp.")

    # ---------------- Khối 2: 4 phần (cột 1 = nhãn nhóm nghề, cột 2-3-4 = 3 biểu đồ bằng nhau)
    st.markdown("#### 2. Biểu đồ phân bố tỷ lệ yêu cầu theo từng nhóm kỹ năng công nghệ và ngoại ngữ giữa các nhóm nghề")
    any_lang = view["metric"].astype(str).str.startswith("Bất kỳ")
    panels = [
        ("Ngoại ngữ", view[(view["group"] == "Ngoại ngữ") & ~any_lang]),
        ("AI/GenAI", view[(view["group"] == "Công nghệ") & (view["metric"] != "Cloud/DevOps")]),
        ("Cloud/DevOps", view[view["metric"] == "Cloud/DevOps"]),
    ]

    roles_plot, n_roles = order[::-1], len(order)
    max_series = max([d["metric"].nunique() for _, d in panels] + [1])
    h = bar_h(n_roles * max_series, per=26, base=170, lo=460)
    palette = [T.DARK, T.SAGE, T.TEAL, T.GREEN]

    from plotly.subplots import make_subplots
    fig = make_subplots(rows=1, cols=3, shared_yaxes=True, horizontal_spacing=0.04,
                        subplot_titles=[t for t, _ in panels])
    fig = polish(fig)
    ax = lambda c: fig.layout["xaxis" if c == 1 else f"xaxis{c}"].domain

    # tiêu đề từng biểu đồ: căn trái theo mép của subplot
   # tiêu đề từng biểu đồ: căn trái theo mép của subplot
    for ann, c in zip(fig.layout.annotations, (1, 2, 3)):
        ann.update(x=ax(c)[0], xanchor="left", y=1.08, yanchor="bottom", font=dict(size=FONT_TITLE))

    for c, (title, d) in enumerate(panels, start=1):
        if d.empty:
            fig.add_annotation(text=f"Chưa có dữ liệu {title}.", x=sum(ax(c)) / 2, y=0.5, xref="paper",
                               yref="paper", showarrow=False, font=dict(size=FONT))
            continue
        metrics = list(d["metric"].drop_duplicates())
        n_m, has_leg = len(metrics), len(metrics) > 1
        leg = "legend" if c == 1 else f"legend{c}"
        max_x = 20.0
        for m_i, m in enumerate(metrics):
            sub_m = d[d["metric"] == m].set_index("role").reindex(roles_plot)
            pcts = pd.to_numeric(sub_m["pct"], errors="coerce").fillna(0.0)
            hi = pd.to_numeric(sub_m["ci_high_pct"], errors="coerce").fillna(pcts) if "ci_high_pct" in sub_m else pcts
            lo = pd.to_numeric(sub_m["ci_low_pct"], errors="coerce").fillna(pcts) if "ci_low_pct" in sub_m else pcts
            err_hi, err_lo = (hi - pcts).clip(lower=0), (pcts - lo).clip(lower=0)
            offset = 0.72 * (0.5 - (m_i + 0.5) / n_m) if n_m > 1 else 0.0
            ys = [i + offset for i in range(n_roles)]
            x_lbl = [max(float(p), float(hv)) for p, hv in zip(pcts, hi)]
            max_x = max(max_x, max(x_lbl) * 1.28)

            fig.add_trace(go.Bar(
                x=pcts, y=ys, name=str(m), orientation="h", width=min(0.65, 0.72 / n_m) * 0.85,
                marker_color=palette[m_i % len(palette)], showlegend=has_leg, legend=leg,
                error_x=dict(type="data", array=err_hi, arrayminus=err_lo, thickness=1.2, width=3),
                customdata=list(zip(roles_plot, sub_m["n_matched"].fillna(0), sub_m["n_denominator"].fillna(0))),
                hovertemplate="<b>%{customdata[0]}</b> (" + str(m) + ")<br>%{x:.1f}% JD<br>"
                              "Số JD: %{customdata[1]:,.0f}/%{customdata[2]:,.0f}<extra></extra>",
            ), row=1, col=c)
            fig.add_trace(go.Scatter(
                x=x_lbl, y=ys, mode="text", text=[f"  {p:.1f}%" for p in pcts],
                textposition="middle right", textfont=dict(size=FONT_LABEL, color="#111111"),
                showlegend=False, hoverinfo="skip", cliponaxis=False,
            ), row=1, col=c)
        fig.update_xaxes(range=[0, max_x], title="% JD", automargin=True, row=1, col=c)
        if has_leg:
            leg_x = ax(1)[0] if c == 1 else ax(c)[0]
            fig.update_layout(**{
                leg: dict(
                    orientation="h",
                    x=leg_x,
                    xref="paper",
                    xanchor="left",
                    y=1.04,
                    yref="paper",
                    yanchor="bottom",
                    title_text="",
                    font=dict(size=FONT_TICK),
                )
            })

    fig.update_layout(height=h, barmode="overlay", showlegend=True, margin=dict(l=10, r=40, t=145, b=60))
    fig.update_yaxes(range=[-0.55, n_roles - 0.45], automargin=True)
    # nhãn nghề chỉ ở cột đầu, cùng một trục Y với thanh nên luôn thẳng hàng
    fig.update_yaxes(tickmode="array", tickvals=list(range(n_roles)), ticktext=roles_plot,
                     tickfont=dict(size=FONT_TICK, color="#111111"), row=1, col=1)
    st.plotly_chart(fig, theme=None)   # không qua show() để giữ nguyên margin đã đặt


# ============================================================================= Trang 4: Kỹ năng theo cấp bậc (RQ3)
def tab_rq3():
    bl = load_csv("rq3_out", "rq3_by_level.csv")
    if bl is None:
        return missing("rq3_analysis.py")
    lvl = load_csv("rq3_out", "rq3_level_skills.csv")
    bl = bl.assign(small=as_bool(bl.cell_n_small))

    # ---------------- Khối 1: số kỹ năng qua các bậc
    st.markdown("#### 1. Độ rộng kỹ năng thay đổi thế nào theo cấp bậc?")
    metric = "n_hard_skills_dedup" if "n_hard_skills_dedup" in set(bl.metric) else bl.metric.iloc[0]
    d = bl[bl.metric == metric].copy()
    totals = d[d.level == ALL_LV].sort_values("n_jobs", ascending=False)
    top_roles = totals.role.head(MIN_TOP_ROLES).tolist() or d.role.drop_duplicates().head(MIN_TOP_ROLES).tolist()
    c1, c2 = st.columns([3, 1])
    sel_roles = c1.multiselect("Chọn nhóm nghề để so sánh", list(d.role.drop_duplicates()), default=top_roles, key="rq3_roles")
    stat_name = c2.radio("Thống kê", ["Trung bình", "Trung vị"], horizontal=True, key="rq3_stat")
    stat = "mean" if stat_name == "Trung bình" else "median"
    lv = d[d.level.isin(LEVELS) & d.role.isin(sel_roles) & ~d.small].copy()
    lv["value"] = lv[stat]
    if lv.empty:
        st.info("Chưa có nhóm nghề nào đủ JD ở các bậc để vẽ. Hãy chọn thêm nhóm nghề.")
    else:
        fig = px.line(lv, x="level", y="value", color="role", markers=True, custom_data=["n_jobs"],
                      category_orders={"level": LEVELS},
                      labels={"level": "Cấp bậc", "value": f"Số kỹ năng ({stat_name.lower()})", "role": "Nhóm nghề"},
                      title=f"Số kỹ năng yêu cầu trong mỗi JD, theo cấp bậc ({stat_name.lower()})", height=460)
        fig.update_traces(hovertemplate="<b>%{fullData.name}</b><br>%{x}: %{y:.1f} kỹ năng<br>n = %{customdata[0]:,} JD<extra></extra>")
        show(fig)
        st.caption("Điểm có quá ít JD được ẩn khỏi biểu đồ để tránh gây hiểu nhầm.")

    # ---------------- Khối 2: kỹ năng nổi trội ở bậc cao
    st.markdown("#### 2. Cấp bậc cao (Senior / Lead+) có thêm những kỹ năng nào?")
    if lvl is None or lvl.empty:
        st.info("Chưa có rq3_level_skills.csv, hoặc không nhóm nghề nào đủ JD ở cả nhóm bậc thấp và bậc cao.")
    else:
        roles = list(lvl.role.drop_duplicates())
        c1, c2, c3 = st.columns([1.3, 1, 1.5])
        role = c1.selectbox("Chọn nhóm nghề", roles, key="rq3_role")
        s = lvl[lvl.role == role].copy()
        s["skill_label"] = s.skill.map(lab)
        s["only_high"] = as_bool(s.only_high)
        with c2:
            top = top_n("Số kỹ năng hiển thị", len(s), 10, "rq3_topskill", lo=5)
        only_sig = c3.checkbox("Chỉ hiện kỹ năng khác biệt có ý nghĩa thống kê", False, key="rq3_sig")
        v = s[s.p_holm_in_role < 0.05] if only_sig else s
        v = v.sort_values("diff_pp", ascending=False).head(top)
        if v.empty:
            st.info("Không có kỹ năng nào thỏa điều kiện.")
        else:
            v = v.assign(nhom=v.only_high.map({True: "Chỉ xuất hiện ở bậc cao", False: "Có ở cả hai nhóm bậc"}))
            l, r = st.columns(2)

            MARGIN_T = 110
            TITLE_CENTER = dict(x=0.5, xanchor="center", y=0.97, yanchor="top")

            fig = px.bar(v.iloc[::-1], x="diff_pp", y="skill_label", orientation="h", color="nhom",
                         color_discrete_map={"Chỉ xuất hiện ở bậc cao": T.DARK, "Có ở cả hai nhóm bậc": T.SAGE},
                         custom_data=["pct_low", "pct_high"],
                         labels={"diff_pp": "Chênh lệch (điểm %) giữa Senior/Lead+ và Entry/Middle",
                                 "skill_label": "Kỹ năng", "nhom": ""},
                         title="Kỹ năng phổ biến hơn ở bậc cao", height=bar_h(len(v)))
            fig.update_traces(texttemplate="+%{x:.1f}", textposition="outside", cliponaxis=False,
                              hovertemplate="<b>%{y}</b><br>Chênh lệch: +%{x:.1f} điểm %<br>"
                                            "Entry/Middle: %{customdata[0]:.1f}% JD<br>Senior/Lead+: %{customdata[1]:.1f}% JD<extra></extra>")
            fig.update_xaxes(range=[0, float(v.diff_pp.max()) * 1.25])
            fig.update_layout(
                title=TITLE_CENTER,
                margin=dict(t=MARGIN_T),
                legend=dict(orientation="h", x=0.5, xanchor="center",
                            y=1.0, yanchor="bottom", title_text=""),
            )
            show(fig, l)

            cols = [c for c in ["pct_Entry", "pct_Middle", "pct_Senior", "pct_Lead+"] if c in v.columns]
            heat = v.set_index("skill_label")[cols]
            heat.columns = [c.replace("pct_", "") for c in cols]
            fig = px.imshow(heat.round(1), aspect="auto", text_auto=".0f", color_continuous_scale=T.SEQ,
                            labels=dict(color="% JD", x="", y=""), title="% JD yêu cầu theo từng bậc", height=bar_h(len(heat)))
            fig.update_xaxes(side="top")
            fig.update_traces(hovertemplate="<b>%{y}</b><br>%{x}: %{z:.1f}% JD<extra></extra>")
            fig.update_layout(title=TITLE_CENTER, margin=dict(t=MARGIN_T))
            show(fig, r)


# ============================================================================= Trang 5: Nhân sự cao cấp theo thành phố (RQ4)
def tab_rq4():
    d = load_csv("rq4_out", "rq4_city_level.csv")
    if d is None:
        return missing("rq4_geography.py")
    d = d.assign(reliable=as_bool(d.city_sample_reliable))
    all_levels = list(d.level.drop_duplicates())
    plus = next((x for x in all_levels if str(x).strip().lower().startswith("senior+")), SENIOR_PLUS)
    singles = [x for x in all_levels if x != plus and str(x).strip().lower().startswith(("senior", "lead"))]
    singles = singles or [x for x in all_levels if x != plus]
    options = ([plus] if plus in all_levels else []) + singles
    if not options:
        st.warning("Không tìm thấy dữ liệu cấp bậc trong rq4_city_level.csv.")
        return

    f1, f2 = st.columns([2, 1])
    level_sel = f1.radio("Chọn cấp bậc", options, horizontal=True, key="rq4_level",
                         format_func=lambda x: "Senior+ (gộp Senior và Lead+)" if x == plus else str(x))
    is_plus = level_sel == plus
    lbl = "Senior+" if is_plus else str(level_sel)

    g = d[d.level == level_sel]
    ok = g[g.reliable]
    if ok.empty:
        st.info("Không có thành phố nào đủ cỡ mẫu ở cấp bậc này.")
        return
    with f2:
        topn = top_n("Số thành phố hiển thị", len(ok), 5, "rq4_top")

    l, r = st.columns(2)
    a = ok.sort_values("n_jobs_in_level", ascending=False).head(topn).sort_values("n_jobs_in_level")
    fig = px.bar(a, x="n_jobs_in_level", y="city", orientation="h", text="n_jobs_in_level",
                 title=f"(a) Số lượng tin {lbl} theo thành phố",
                 labels={"n_jobs_in_level": "Số tin", "city": "Thành phố"}, height=bar_h(len(a)))
    fig.update_traces(texttemplate="%{x:,}", textposition="outside", cliponaxis=False, marker_color=T.DARK)
    fig.update_xaxes(range=[0, a.n_jobs_in_level.max() * 1.2])
    show(fig, l)

    b = with_err(ok.sort_values("pct_of_city_jobs", ascending=False).head(topn).sort_values("pct_of_city_jobs"), "pct_of_city_jobs")
    has_ci = "ci_high_pct" in b.columns
    fig = px.bar(b, x="pct_of_city_jobs", y="city", orientation="h",
                 category_orders={"city": b.city.tolist()},
                 **(dict(error_x="err_plus", error_x_minus="err_minus") if has_ci else {}),
                 hover_data=["n_jobs_city_total"], title=f"(b) Tỷ lệ tin {lbl} trong tổng tin của thành phố",
                 labels={"pct_of_city_jobs": f"% tin {lbl} của thành phố", "city": "Thành phố",
                         "n_jobs_city_total": "Tổng tin của thành phố"},
                 height=bar_h(len(b)))
    fig.update_traces(marker_color=T.TEAL)
    if has_ci:
        pct_bar_style(fig, min(100, float(b.ci_high_pct.max()) * 1.3), labels=False)
        fig.update_traces(error_x=dict(thickness=1, width=3))
        ci_labels(fig, b.ci_high_pct, b.city, b.pct_of_city_jobs)   # số % nằm sau đầu mút đường kẻ
    else:
        pct_bar_style(fig, float(b.pct_of_city_jobs.max()) * 1.3)
    show(fig, r)

    # biểu đồ chia nhỏ Senior / Lead+ chỉ có ý nghĩa khi đang xem nhóm gộp
    if is_plus:
        cities = a.city.tolist()
        lv = d[d.city.isin(cities) & (d.level != plus)]
        if len(lv):
            fig = px.bar(lv, x="city", y="pct_of_city_jobs", color="level", barmode="group",
                         category_orders={"city": cities[::-1]}, color_discrete_sequence=[T.DARK, T.TEAL, T.SAGE, T.GREEN],
                         labels={"pct_of_city_jobs": "% tin của thành phố", "city": "Thành phố", "level": "Bậc"},
                         title="Cơ cấu chi tiết từng bậc cao tại mỗi thành phố", height=460)
            fig.update_traces(texttemplate="%{y:.1f}%", textposition="outside", cliponaxis=False)
            fig.update_yaxes(range=[0, float(lv.pct_of_city_jobs.max()) * 1.25])
            show(fig)

    methods(f"- **Nhóm gộp**: {plus}. Chỉ tính tin có đủ thông tin thành phố và cấp bậc; đã loại 'Không rõ' và 'Remote'.\n"
            "- **Hai cách đọc 'tập trung'**: (a) số tin tuyệt đối, (b) tỷ lệ của cấp bậc đã chọn trong tin của chính thành phố đó.\n"
            "- **Thanh sai số** là khoảng tin cậy Wilson 95%, số % hiển thị ở cuối thanh sai số. "
            "Thành phố có cỡ mẫu quá nhỏ bị loại khỏi hai biểu đồ đầu.")


# ============================================================================= khung chính + điều hướng
PAGES = {
    "Tổng quan thị trường": (tab_overview, "Tổng quan về quy mô dữ liệu tuyển dụng IT theo cơ cấu nguồn và các nhóm nghề"),
    "Tổ hợp kỹ năng cốt lõi theo nhóm nghề": (tab_rq1, "Tổ hợp kỹ năng cốt lõi của các ngành nghề IT"),
    "Mật độ Cloud, AI & Ngoại ngữ": (tab_rq2, "Mật độ phổ biến của Cloud/DevOps, AI/GenAI và ngoại ngữ trong các nhóm nghề."),
    "Kỹ năng theo cấp bậc": (tab_rq3, "Sự khác biệt về độ rộng kinh nghiệm của các nhóm nghề theo cấp bậc."),
    "Nhân sự cấp cao theo thành phố": (tab_rq4, "Thành phố nào tập trung tuyển dụng nhiều nhân sự Senior và Lead+ nhất?"),
}
st.sidebar.title("Danh mục")
page = st.sidebar.radio("Chọn trang", list(PAGES), label_visibility="collapsed")
fn, desc = PAGES[page]
st.header(page)
st.caption(desc)
try:
    fn()
except Exception as e:  # một trang lỗi không làm trắng cả app
    st.error(f"Không vẽ được trang này: {type(e).__name__}: {e}")
    st.exception(e)
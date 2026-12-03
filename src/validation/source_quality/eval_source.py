"""
1. Thống kê số lượng JD và cơ cấu nguồn theo nhóm nghề, cấp bậc,
   kinh nghiệm.
2. Kiểm định sự khác biệt tỷ lệ xuất hiện kỹ năng giữa các nguồn
   bằng Chi-square, Fisher's Exact hoặc Permutation Test.
3. Hiệu chỉnh p-value bằng Benjamini-Hochberg (BH/FDR) và Holm (FWER).
4. Đánh giá mức độ liên hệ bằng Cramér's V.
5. Đánh giá tính nhất quán giữa các nguồn bằng Spearman và Jaccard.
6. Phát hiện kỹ năng vắng mặt ở một hoặc nhiều nguồn và xuất báo cáo Excel.
Output:
- bao_phu: Độ bao phủ và cơ cấu dữ liệu theo nguồn.
- tong_hop_nhom_nghe: Tổng hợp kết quả kiểm định theo nhóm nghề.
- nhat_quan: Mức độ nhất quán kỹ năng giữa các cặp nguồn.
- kiem_dinh_trong_nhom: Kết quả kiểm định chi tiết từng kỹ năng.
- ky_nang_vang: Danh sách kỹ năng không xuất hiện ở một số nguồn.

Chay:
  python src/validation/source_quality/eval_source.py --input data/derived/jd_skill_binary.csv --query "skills_status == 'has_hard'"
"""
import argparse
import itertools
import warnings

import numpy as np
import pandas as pd
from scipy import stats

warnings.filterwarnings("ignore")

# Hieu chinh da kiem dinh: Benjamini-Hochberg (FDR) hoac Holm (FWER)
def adjust(p, method):
    """Hieu chinh da kiem dinh: 'bh' (Benjamini-Hochberg, FDR) hoac 'holm' (FWER)."""
    p = np.asarray(p, float)
    n, o = len(p), np.argsort(p)
    if method == "bh":
        a = np.minimum.accumulate((p[o] * n / (np.arange(n) + 1))[::-1])[::-1]
    else:
        a = np.maximum.accumulate((n - np.arange(n)) * p[o])
    out = np.empty(n)
    out[o] = np.clip(a, 0, 1)
    return out

# Hệ số Cramér's V: 0 -> 1 
def cramers_v(chi2, n, r, c):
    return float(np.sqrt(chi2 / (n * min(r - 1, c - 1))))


def test_skill(y, codes, K, rng, n_perm):
    """Bang 2xK: Chi-square neu o ky vong >= 5; Fisher neu K=2; hoan vi neu K>=3."""
    ns = np.bincount(codes, minlength=K)
    pres = np.bincount(codes, weights=y, minlength=K)
    tab = np.vstack([pres, ns - pres])
    chi2, p, _, e = stats.chi2_contingency(tab, correction=False)
    v = cramers_v(chi2, len(y), 2, K)
    if e.min() >= 5:
        return "Chi-square", p, v
    if K == 2:
        return "Fisher", stats.fisher_exact(tab)[1], v

    def stat(yy):
        pr = np.bincount(codes, weights=yy, minlength=K)
        pa = pr.sum() / len(yy)
        return (((pr - ns * pa) ** 2 / (ns * pa)) + (((ns - pr) - ns * (1 - pa)) ** 2 / (ns * (1 - pa)))).sum()

    obs = stat(y)
    hits = sum(stat(rng.permutation(y)) >= obs - 1e-9 for _ in range(n_perm))
    return f"Permutation({n_perm})", (hits + 1) / (n_perm + 1), v

# Khai báo tham số
def main():
    ap = argparse.ArgumentParser()
    add = ap.add_argument
    add("--input", required=True)
    add("--output", default="results/validation/source_quality/source_bias_report.xlsx")
    add("--query", help="loc JD, vd \"skills_status == 'has_hard'\"")
    add("--source-col", default="source")
    add("--group-col", default="expertise_category")
    add("--level-col", default="level_group")
    add("--exp-col", default="exp_group")
    add("--breadth-col", default="n_hard_skills")
    add("--skill-prefix", default="skill_")
    add("--lang-skills", nargs="*", default=["skill_english", "skill_japanese", "skill_french"],
        help="ngoai ngu: co trong kiem dinh, khong tinh vao Spearman/top 10")
    add("--top-skills", type=int, default=40)
    add("--min-skill-n", type=int, default=30)
    add("--min-source-n", type=int, default=30)
    add("--min-group-n", type=int, default=30)
    add("--flag-rate", type=float, default=10.0, help="nghi artifact: 1 nguon 0 JD, nguon khac >= X%%")
    add("--alpha", type=float, default=0.05)
    add("--min-v", type=float, default=0.1)
    add("--n-perm", type=int, default=5000)
    add("--seed", type=int, default=42)
    a = ap.parse_args()
    S, G = a.source_col, a.group_col
    rng = np.random.default_rng(a.seed)

    df = pd.read_excel(a.input) if a.input.endswith((".xlsx", ".xls")) else pd.read_csv(a.input)
    if a.query:
        n0 = len(df)
        try:
            df = df.query(a.query).copy()
            print(f"Loc '{a.query}': {n0} -> {len(df)} JD")
        except Exception as e:
            print(f"[!] Bo qua --query ({type(e).__name__}); chay tren toan bo {n0} JD")
    for c in (a.level_col, a.exp_col):
        if c in df:
            df[c] = df[c].fillna("unknown").astype(str)
    n = df[S].value_counts()
    if (n < a.min_source_n).any():
        print(f"[!] Loai nguon nho: {n[n < a.min_source_n].to_dict()}")
    df = df[df[S].isin(n[n >= a.min_source_n].index)].copy()
    srcs = sorted(df[S].unique())
    skills = [c for c in df if c.startswith(a.skill_prefix) and set(df[c].dropna().unique()) <= {0, 1}]
    rank_cols = [c for c in skills if c not in a.lang_skills]
    freq = df[skills].sum().sort_values(ascending=False)
    top = list(freq[freq >= a.min_skill_n].head(a.top_skills).index)
    print(f"{len(df)} JD | {df[S].value_counts().to_dict()} | kiem dinh {len(top)} ky nang pho bien nhat")

    # 1) Bao phu
    cov = pd.crosstab(df[G], df[S])[srcs]
    cov["Tong"] = cov.sum(axis=1)
    cov.loc["Tong"] = cov.sum()
    cov = pd.concat([cov, (cov[srcs].div(cov["Tong"], axis=0) * 100).round(1).add_prefix("%_nhom_")], axis=1)
    prof = df.groupby(S).size().rename("n_JD").to_frame()
    if a.breadth_col in df:
        prof["so_ky_nang_TB_moi_JD"] = df.groupby(S)[a.breadth_col].mean().round(2)
    conf = []
    for lab, col in [("Nhom nghe", G), ("Level", a.level_col), ("Kinh nghiem", a.exp_col)]:
        if col in df:
            ct = pd.crosstab(df[S], df[col])
            chi2, p, dof, _ = stats.chi2_contingency(ct)
            conf.append(dict(bien=lab, chi2=round(chi2, 1), dof=dof, p_value=p,
                             cramers_v=round(cramers_v(chi2, ct.values.sum(), *ct.shape), 3)))
    conf = pd.DataFrame(conf)

    # 2) Kiem dinh trong tung nhom nghe
    elig, rows = {}, []
    for g, d in df.groupby(G):
        vc = d[S].value_counts()
        ss = sorted(vc[vc >= a.min_group_n].index)
        if len(ss) < 2:
            continue
        d = d[d[S].isin(ss)]
        elig[g] = (d, ss)
        K = len(ss)
        codes = d[S].map({s: i for i, s in enumerate(ss)}).to_numpy()
        ns = np.bincount(codes, minlength=K)
        for sk in top:
            y = d[sk].to_numpy(float)
            if y.sum() in (0, len(y)):
                continue
            name, p, v = test_skill(y, codes, K, rng, a.n_perm)
            rate = np.bincount(codes, weights=y, minlength=K) / ns * 100
            rows.append(dict(nhom_nghe=g, nguon="/".join(f"{s}({k})" for s, k in zip(ss, ns)), ky_nang=sk,
                             test=name, p_value=p, cramers_v=v,
                             nghi_artifact=bool((rate == 0).any() and rate.max() >= a.flag_rate),
                             **{f"%_{s}": round(r, 1) for s, r in zip(ss, rate)}))
    t = pd.DataFrame(rows)
    t["p_adj_BH"] = adjust(t.p_value.fillna(1), "bh")
    t["p_adj_Holm"] = adjust(t.p_value.fillna(1), "holm")
    t["co_y_nghia"] = t.p_adj_BH < a.alpha
    t["co_y_nghia_Holm"] = t.p_adj_Holm < a.alpha
    t["dang_ke"] = t.co_y_nghia & (t.cramers_v >= a.min_v)
    t["dang_ke_sach"] = t.dang_ke & ~t.nghi_artifact
    t = t.sort_values(["nhom_nghe", "p_adj_BH"])
    gs = t.groupby("nhom_nghe").agg(
        nguon=("nguon", "first"), so_kiem_dinh=("ky_nang", "count"), co_y_nghia_BH=("co_y_nghia", "sum"),
        co_y_nghia_Holm=("co_y_nghia_Holm", "sum"), dang_ke=("dang_ke", "sum"),
        dang_ke_khong_artifact=("dang_ke_sach", "sum"), nghi_artifact=("nghi_artifact", "sum"),
        V_trung_vi=("cramers_v", "median")).reset_index()
    gs["V_trung_vi"] = gs.V_trung_vi.round(3)

    # 3) Nhat quan trong nhom nghe
    cons = []
    for g, (d, ss) in elig.items():
        for s1, s2 in itertools.combinations(ss, 2):
            ra, rb = (d[d[S] == s][rank_cols].mean() for s in (s1, s2))
            sh, un = (ra > 0) & (rb > 0), (ra > 0) | (rb > 0)
            ta, tb = (set(r.sort_values(ascending=False).head(10).index) for r in (ra, rb))
            rho = lambda m: round(float(stats.spearmanr(ra[m], rb[m])[0]), 2)
            cons.append(dict(nhom_nghe=g, cap_nguon=f"{s1}({(d[S] == s1).sum()}) vs {s2}({(d[S] == s2).sum()})",
                             n_ky_nang_chung=int(sh.sum()), spearman_ky_nang_chung=rho(sh),
                             top10_trung=f"{len(ta & tb)}/10",
                             spearman_tat_ca_tham_khao=rho(un),
                             jaccard_top10_tham_khao=round(len(ta & tb) / len(ta | tb), 2)))
    cons = pd.DataFrame(cons)

    # 4) Ky nang bang 0 o mot nguon
    cnt = df.groupby(S)[skills].sum().T[srcs]
    zero = (cnt / df[S].value_counts()[srcs] * 100).round(1).add_prefix("%_")
    zero["n_JD_tong"] = cnt.sum(axis=1)
    zero["nguon_bang_0"] = ["; ".join(s for s in srcs if cnt.loc[k, s] == 0) for k in cnt.index]
    zero = zero[(zero.nguon_bang_0 != "") & (zero.n_JD_tong >= a.min_skill_n)] \
        .sort_values("n_JD_tong", ascending=False).rename_axis("ky_nang").reset_index()

    # 5) Ghi Excel: 5 sheet; dong bat dau bang '# ' la tieu de/ghi chu
    def put(xw, sheet, title, frame, row, index=False):
        frame.to_excel(xw, sheet_name=sheet, startrow=row + 1, index=index)
        xw.sheets[sheet].cell(row=row + 1, column=1, value="# " + title)
        return row + len(frame) + 4

    with pd.ExcelWriter(a.output, engine="openpyxl") as xw:
        r = put(xw, "bao_phu", "Bang 1. So JD nguon x nhom nghe va % trong nhom (thiet ke bo tro)", cov, 0, True)
        r = put(xw, "bao_phu", "Ho so nguon: so JD, so ky nang cung TB/JD", prof, r, True)
        r = put(xw, "bao_phu", "Nguon vs nhom nghe/level/kinh nghiem: ly do khong so sanh gop", conf, r)
        for lab, col in [("Level", a.level_col), ("Kinh nghiem", a.exp_col)]:
            if col in df:
                r = put(xw, "bao_phu", f"Co cau {lab} theo nguon (% theo cot)",
                        (pd.crosstab(df[col], df[S], normalize="columns")[srcs] * 100).round(1), r, True)
        put(xw, "tong_hop_nhom_nghe", f"Bang 2. Ky nang khac biet trong tung nhom nghe (BH chinh, Holm doi chieu; "
            f"dang ke = BH<{a.alpha} va V>={a.min_v})", gs, 0)
        put(xw, "nhat_quan", "Bang 3. Nhat quan giua cac cap nguon: Spearman tren ky nang chung + top10 trung "
            "(cot *_tham_khao chi doi chieu; khong tinh ngoai ngu)", cons, 0)
        put(xw, "kiem_dinh_trong_nhom", "Chi tiet tung ky nang x nhom nghe (p, p_adj_BH, p_adj_Holm, V, % theo nguon)", t, 0)
        put(xw, "ky_nang_vang", "Ky nang 0 JD o it nhat mot nguon: kiem tra loi trich xuat/taxonomy (noi bo)", zero, 0)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                w = max((len(str(c.value)) for c in col if c.value is not None and not str(c.value).startswith("# ")),
                        default=8)
                ws.column_dimensions[col[0].column_letter].width = min(w + 2, 60)

    print("\n", cov.iloc[:, :len(srcs) + 1].to_string(), "\n\n", conf.to_string(index=False), "\n\n", gs.to_string(index=False))
    print(f"\nCo y nghia: BH {t.co_y_nghia.sum()}/{len(t)} | Holm {t.co_y_nghia_Holm.sum()}/{len(t)} | "
          f"nghi artifact {t.nghi_artifact.sum()}")
    print("\n", cons.to_string(index=False))
    print(f"Spearman (ky nang chung): trung vi {cons.spearman_ky_nang_chung.median():.2f} | "
          f"ky nang bang 0 o mot nguon: {len(zero)} | da ghi {a.output}")


if __name__ == "__main__":
    main()

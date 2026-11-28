"""
rq2_bara.py - Câu hỏi nghiên cứu 2

"Mật độ xuất hiện của các yêu cầu về Cloud/DevOps, AI/GenAI và ngoại ngữ trong các bài đăng
 tuyển dụng biến thiên như thế nào giữa các nhóm nghề?"

Mật độ của một nhóm kỹ năng trong một nhóm nghề = % JD của nhóm nghề có ÍT NHẤT MỘT kỹ năng thuộc nhóm.

Định nghĩa nhóm kỹ năng (nguồn duy nhất là taxonomy, không liệt kê tay từng skill):
    Một skill chỉ được khảo sát khi (1) thuộc đúng group/subgroup của chủ đề trong skill_taxonomy.csv
    VÀ (2) có cột skill_* trong jd_skill_binary.csv.
    Skill thuộc subgroup nhưng không có cột trong binary được ghi ở sheet 'skills_used' (not_in_binary).

Mẫu số:
    - Cloud/DevOps, AI/GenAI: chỉ tính JD có trích được hard skill (has_skills == 1),
    - Ngoại ngữ: tính trên TẤT CẢ JD của nhóm nghề.

Tùy chọn:
    --with-total  thêm dòng "ALL" (gộp mọi nhóm nghề) vào mỗi bảng, cùng quy tắc mẫu số.
    --min-n       n_jobs < min-n thì đánh dấu small_sample = True (mặc định 30).

Chạy: python src/rq2_analysis.py --input data/derived/jd_skill_binary.csv --taxonomy data/reference/skill_taxonomy.csv --outdir results/rq2_out --with-total
"""
import argparse
import re
from pathlib import Path

import numpy as np
import pandas as pd

ROLE_COL = "expertise_category"

# ---- Chủ đề = tập (group, subgroup) của taxonomy ------------------------------------------------------------
THEME_SUBGROUPS = {
    "Cloud_DevOps": [
        ("Cloud", "Cloud"),
        ("DevOps & Infra", "CI/CD"),
        ("DevOps & Infra", "Container & Orchestration"),
        ("DevOps & Infra", "IaC"),
        ("DevOps & Infra", "Observability"),
    ],
    "AI_GenAI": [("AI/ML", "GenAI/LLM")],
}
# Ngoại ngữ: mỗi ngôn ngữ trong subgroup này (và có cột trong binary) là một bảng riêng
LANGUAGE_SUBGROUP = ("Soft Skill", "Language")


def slug(canon, prefix="skill_"):
    """Giống hàm slug trong build_skill_taxonomy.py để tên cột khớp binary."""
    s = canon.lower().replace("c++", "cpp").replace("c#", "csharp").replace(".net", "dotnet")
    return prefix + re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def skills_of(tax, subgroups):
    """Các (group, subgroup, canonical, column) thuộc danh sách subgroup."""
    out = []
    for g, sg in subgroups:
        for canon in tax.loc[(tax["group"] == g) & (tax["subgroup"] == sg), "canonical"]:
            out.append((g, sg, canon, slug(canon)))
    return out


def build_groups(tax, df_cols):
    """Trả về (GROUPS, bảng trạng thái skill). GROUPS: tên -> (danh sách cột, cơ sở mẫu số)."""
    groups, status = {}, []

    def register(name, items, basis):
        cols = [c for *_, c in items if c in df_cols]
        for g, sg, canon, col in items:
            status.append({"theme": name, "group": g, "subgroup": sg, "canonical": canon, "column": col,
                           "status": "used" if col in df_cols else "not_in_binary"})
        missing = [canon for _, _, canon, col in items if col not in df_cols]
        if missing:
            print(f"[!] {name}: không có cột trong binary: {missing}")
        if cols:
            groups[name] = (cols, basis)
        else:
            print(f"[!] {name}: không có cột nào, bỏ qua")

    for name, subs in THEME_SUBGROUPS.items():
        register(name, skills_of(tax, subs), "has_skill_only")
    for item in skills_of(tax, [LANGUAGE_SUBGROUP]):
        register(item[2], [item], "all")
    return groups, pd.DataFrame(status)


def wilson_ci(k, n, z=1.96):
    """Khoảng tin cậy Wilson 95% cho tỷ lệ k/n (kết quả 0-1)."""
    if n == 0:
        return np.nan, np.nan
    p = k / n
    d = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / d
    half = z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def density_table(df, roles, cols, with_total=False, min_n=30):
    """Bảng mật độ của một nhóm kỹ năng: mỗi dòng một nhóm nghề (+ dòng ALL nếu with_total)."""
    rows = []
    subsets = [(role, df[df[ROLE_COL] == role]) for role in roles]
    if with_total:
        subsets.append(("ALL", df[df[ROLE_COL].isin(roles)]))
    for role, g in subsets:
        n = len(g)
        k = int(g[cols].any(axis=1).sum()) if n else 0
        lo, hi = wilson_ci(k, n)
        rows.append({
            "role": role,
            "n_jobs": n,
            "n_jobs_has_skill": k,
            "pct": round(100 * k / n, 1) if n else np.nan,
            "ci_low_pct": round(100 * lo, 1) if n else np.nan,
            "ci_high_pct": round(100 * hi, 1) if n else np.nan,
            "small_sample": bool(n < min_n),
        })
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="data/derived/jd_skill_binary.csv")
    ap.add_argument("--taxonomy", default="data/reference/skill_taxonomy.csv")
    ap.add_argument("--outdir", default="results/rq2_out")
    ap.add_argument("--with-total", action="store_true",
                    help="thêm dòng 'ALL' (gộp mọi nhóm nghề) vào mỗi bảng")
    ap.add_argument("--min-n", type=int, default=30,
                    help="n_jobs < min-n thì đánh dấu small_sample = True (mặc định 30)")
    a = ap.parse_args()

    for p in (a.input, a.taxonomy):
        if not Path(p).is_file():
            raise SystemExit(f"Không tìm thấy file: {p}")

    df = pd.read_excel(a.input) if a.input.endswith((".xlsx", ".xls")) else pd.read_csv(a.input)
    tax = pd.read_csv(a.taxonomy)
    if ROLE_COL not in df.columns:
        raise SystemExit(f"Input thiếu cột '{ROLE_COL}'")

    skill_cols = [c for c in df.columns if c.startswith("skill_")]
    df[skill_cols] = df[skill_cols].fillna(0).astype(int)

    groups, status = build_groups(tax, set(df.columns))

    # JD có hard skill: dùng cột has_skills nếu có, không thì suy từ ma trận (loại cột ngoại ngữ)
    if "has_skills" in df.columns:
        has_skill = df["has_skills"].fillna(0).astype(int) == 1
    else:
        lang_cols = [slug(c) for c in tax.loc[(tax["group"] == LANGUAGE_SUBGROUP[0])
                                              & (tax["subgroup"] == LANGUAGE_SUBGROUP[1]), "canonical"]]
        has_skill = df[[c for c in skill_cols if c not in lang_cols]].any(axis=1)

    roles = list(df[ROLE_COL].dropna().value_counts().index)  # sắp theo số JD giảm dần

    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    sheets = {}
    for name, (cols, basis) in groups.items():
        base = df[has_skill] if basis == "has_skill_only" else df
        sheets[name] = density_table(base, roles, cols, with_total=a.with_total, min_n=a.min_n)
        print(f"[{name}] dùng {len(cols)} cột: {cols}")

    with pd.ExcelWriter(out / "rq2_density.xlsx", engine="openpyxl") as xw:
        for name, t in sheets.items():
            t.to_excel(xw, sheet_name=name[:31], index=False)
            ws = xw.sheets[name[:31]]
            ws.column_dimensions["A"].width = 18
            for col in "BCDEFG":
                ws.column_dimensions[col].width = 16
            ws.freeze_panes = "B2"
        status.to_excel(xw, sheet_name="skills_used", index=False)

    for name, t in sheets.items():
        print(f"\n[{name}]")
        print(t.to_string(index=False))
    print(f"\n-> {out / 'rq2_density.xlsx'}")


if __name__ == "__main__":
    main()
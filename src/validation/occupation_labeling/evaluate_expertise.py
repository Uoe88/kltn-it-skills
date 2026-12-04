"""
Đánh giá độ chính xác phân loại nhóm nghề trên mẫu kiểm chứng (rút từ jobs_clean).

Chạy:
      python src/validation/occupation_labeling/evaluate_expertise.py --sample data/validation/occupation_labeling/validation_with_pred.csv --ann1 data/validation/occupation_labeling/annotator_1_filled.xlsx --ann2 data/validation/occupation_labeling/annotator_2_filled.xlsx --adjudication data/validation/occupation_labeling/gold_final.xlsx --out results/validation/occupation_labeling

"""
import argparse, os, sys
import numpy as np, pandas as pd
from sklearn.metrics import precision_recall_fscore_support, f1_score, cohen_kappa_score, confusion_matrix

ap = argparse.ArgumentParser()
ap.add_argument('--sample', required=True, help='validation_set_v2_with_pred.csv (do make_validation_set_v2.py tạo ra)')
ap.add_argument('--ann1', required=True); ap.add_argument('--ann2', required=True)
ap.add_argument('--adjudication', required=True, help='file thống nhất, sheet to_adjudicate, cột gold_final')
ap.add_argument('--adj-sheet', default=None, help='tên sheet chứa gold_final (mặc định: tự tìm)')
ap.add_argument('--out', default='output/eval_final/')
ap.add_argument('--seed', type=int, default=42); ap.add_argument('--boot', type=int, default=2000)
A = ap.parse_args(); A.out = os.path.join(A.out, ''); os.makedirs(A.out, exist_ok=True)
def fail(msg): sys.exit('LỖI: ' + msg)

# ---------- 1. Nạp dữ liệu ----------
s = pd.read_csv(A.sample).drop(columns=['label_1', 'label_2', 'is_adjudicated', 'adjudication_note'], errors='ignore')  # nhãn cũ chỉ giữ gold_final
def read_adj(path, sheet=None):
    """Tìm sheet có cột job_uid và gold_final (ưu tiên sheet 'to_adjudicate'); không phụ thuộc tên sheet."""
    sheets = pd.read_excel(path, sheet_name=None)
    norm = lambda t: t.rename(columns={c: str(c).strip().lower() for c in t.columns})
    if sheet:
        if sheet not in sheets: raise SystemExit(f'LỖI: không có sheet "{sheet}" trong {path}. Các sheet: {list(sheets)}')
        cands = [(sheet, norm(sheets[sheet]))]
    else:
        cands = sorted(((k, norm(v)) for k, v in sheets.items()), key=lambda kv: kv[0] != 'to_adjudicate')
    for name, t in cands:
        if {'job_uid', 'gold_final'} <= set(t.columns):
            print(f'[adjudication] dùng sheet "{name}" ({len(t)} dòng)'); return t[['job_uid', 'gold_final']].rename(columns={'gold_final': 'gold_adj'})
    raise SystemExit('LỖI: không sheet nào trong file thống nhất có đủ cột job_uid và gold_final. '
                     + '; '.join(f'{k}: {[str(c) for c in v.columns]}' for k, v in sheets.items()))

def read_ann(path, tag, ref=None):
    """Đọc file gán nhãn: chuẩn hóa tên cột; tìm sheet có cột label; nếu thiếu job_uid thì khôi phục từ file tham chiếu qua `stt` + `jd_view`."""
    sheets = pd.read_excel(path, sheet_name=None)
    df = next((t for t in sheets.values() if 'label' in [str(c).strip().lower() for c in t.columns]), None)
    if df is None: raise SystemExit(f'LỖI [{tag}]: không sheet nào có cột "label" trong {path}. Sheet: {list(sheets)}')
    df.columns = [str(c).strip().lower() for c in df.columns]
    if 'job_uid' not in df.columns:
        if ref is not None and {'stt', 'jd_view'} <= set(df.columns) & set(ref.columns):
            _orig = list(df.columns); _n = len(df)
            m = ref[['stt', 'jd_view', 'job_uid']].rename(columns={'jd_view': 'jd_ref'})
            df = df.merge(m, on='stt', how='left')
            ok = (df['jd_view'].astype(str).str.strip() == df['jd_ref'].astype(str).str.strip()).all() and df['job_uid'].notna().all()
            if not ok: raise SystemExit(f'LỖI [{tag}]: file ({_n} dòng, cột {_orig}) không có job_uid và nội dung JD không khớp với file annotator 1 -> nhiều khả năng file thuộc vòng/mẫu gán nhãn khác. Dùng đúng file của vòng này.')
            print(f'CẢNH BÁO [{tag}]: file thiếu cột job_uid, đã khôi phục từ file annotator 1 qua stt + jd_view (đã kiểm tra nội dung khớp).')
        else:
            raise SystemExit(f'LỖI [{tag}]: thiếu cột job_uid trong {path}. Cột hiện có: {list(df.columns)}. Hãy giữ nguyên tên cột khi gán nhãn.')
    if 'confidence' not in df.columns: df['confidence'] = np.nan
    return df

_a1 = read_ann(A.ann1, 'ann1'); _a2 = read_ann(A.ann2, 'ann2', ref=_a1)
# ---- kiểm tra hai file gán nhãn thuộc đúng mẫu hiện tại ----
_new_uids = set(s.loc[~s['gold_reused'].astype(bool), 'job_uid'].astype(str))
for _tag, _df in (('ann1', _a1), ('ann2', _a2)):
    _u = set(_df['job_uid'].astype(str))
    if _new_uids - _u:                                   # thiếu JD cần gán nhãn -> lỗi; thừa (ví dụ file 261 dòng) -> bỏ qua
        raise SystemExit(f'LỖI [{_tag}]: thiếu {len(_new_uids - _u)} trong {len(_new_uids)} JD cần gán nhãn của mẫu này. Kiểm tra lại file (có thể thuộc vòng gán nhãn khác).')
    if _u - _new_uids: print(f'[{_tag}] file có {len(_u - _new_uids)} JD ngoài danh sách cần gán nhãn (ví dụ JD gold cũ); các JD này được bỏ qua.')
    _df.drop(_df[~_df['job_uid'].astype(str).isin(_new_uids)].index, inplace=True)
if _a1['label'].astype(str).str.strip().tolist() == _a2['label'].astype(str).str.strip().tolist() and (_a1['job_uid'].astype(str).values == _a2['job_uid'].astype(str).values).all():
    print('CẢNH BÁO: nhãn của ann1 và ann2 giống hệt nhau từng dòng; hãy chắc chắn không dùng nhầm cùng một file hai lần.')
a1 = _a1[['job_uid', 'label', 'confidence']].rename(columns={'label': 'label_1', 'confidence': 'conf_1'})
a2 = _a2[['job_uid', 'label', 'confidence']].rename(columns={'label': 'label_2', 'confidence': 'conf_2'})
adj = read_adj(A.adjudication, A.adj_sheet)
for nm, df in (('ann1', a1), ('ann2', a2)):
    df['job_uid'] = df['job_uid'].astype(str)
d = s.assign(job_uid=s['job_uid'].astype(str)).merge(a1, on='job_uid', how='left').merge(a2, on='job_uid', how='left') \
     .merge(adj.assign(job_uid=adj['job_uid'].astype(str)), on='job_uid', how='left')

GROUPS = sorted(d['pred_group'].unique()); ALLOWED = set(GROUPS) | {'Other'}
new = ~d['gold_reused']                                           # JD cần hai người gán nhãn
for c in ('label_1', 'label_2'): d[c] = d[c].astype('string').str.strip()
d['gold_adj'] = d['gold_adj'].astype('string').str.strip()

# ---------- 2. Kiểm tra đầu vào ----------
if d.loc[new, ['label_1', 'label_2']].isna().any().any(): fail('còn JD mới chưa có nhãn của annotator 1 hoặc 2')
bad = set(d.loc[new, 'label_1']) | set(d.loc[new, 'label_2']) | set(d['gold_adj'].dropna()) | set(d.loc[~new, 'gold_final'].dropna().str.strip())
if bad - ALLOWED: fail(f'nhãn không hợp lệ: {sorted(bad - ALLOWED)}')
dis = new & (d['label_1'] != d['label_2'])
if d.loc[dis, 'gold_adj'].isna().any(): fail(f"{d.loc[dis, 'gold_adj'].isna().sum()} JD bất đồng chưa điền gold_final")
print(f'Kiểm tra đầu vào: OK | JD mẫu {len(d)} | JD mới {new.sum()} | bất đồng {dis.sum()} | gold cũ tái sử dụng {(~new).sum()}')

# ---------- 3. Nhãn chuẩn (gold) ----------
d['gold'] = np.where(~new, d['gold_final'].astype('string').str.strip(), np.where(dis, d['gold_adj'], d['label_1']))
d['gold_source'] = np.where(~new, 'gold_cu', np.where(dis, 'thong_nhat', 'dong_thuan'))
y, p, w = d['gold'], d['pred_group'], d['weight']
n = len(d); l13 = GROUPS; l14 = l13 + ['Other']

# ---------- 4. P/R/F1 từng nhóm (có trọng số) ----------
pr, rc, f1, _ = precision_recall_fscore_support(y, p, labels=l14, sample_weight=w, zero_division=0)
tab = pd.DataFrame({'group': l14, 'precision': pr, 'recall': rc, 'f1': f1, 'support': [int((y == l).sum()) for l in l14]})
tab = pd.concat([tab[tab.group != 'Other'].sort_values('f1', ascending=False), tab[tab.group == 'Other']])
tab.round(4).to_csv(A.out + 'prf_by_group.csv', index=False, encoding='utf-8-sig')

# ---------- 5. Chỉ số tổng hợp + khoảng tin cậy ----------
k = int((y == p).sum()); z = 1.96
ctr = (k/n + z*z/(2*n)) / (1 + z*z/n); half = z*np.sqrt(k/n*(1-k/n)/n + z*z/(4*n*n)) / (1 + z*z/n)
rng = np.random.default_rng(A.seed); b13 = []
for _ in range(A.boot):
    i = rng.integers(0, n, n)
    b13.append(f1_score(y.iloc[i], p.iloc[i], labels=l13, average='macro', sample_weight=w.iloc[i], zero_division=0))
r = d[new]; agree = int((r.label_1 == r.label_2).sum())
rows = [('N (JD trong mẫu)', n), ('JD mới gán nhãn bởi 2 người', len(r)),
        ('Đồng thuận thô 2 annotator', f'{agree}/{len(r)} = {agree/len(r):.4f}'),
        ('Cohen kappa 2 annotator', f'{cohen_kappa_score(r.label_1, r.label_2):.4f}'),
        ('JD bất đồng đã thống nhất', int(dis.sum())),
        ('Accuracy', f'{k/n:.4f} ({n-k} sai)'), ('Wilson 95% CI', f'[{ctr-half:.4f}; {ctr+half:.4f}]'),
        ('Macro-F1 (13 nhóm)', f'{f1_score(y, p, labels=l13, average="macro", sample_weight=w, zero_division=0):.4f}'),
        ('  bootstrap 95% CI', f'[{np.percentile(b13,2.5):.4f}; {np.percentile(b13,97.5):.4f}]'),
        ('Số JD gold = Other', f'{int((y == "Other").sum())}/{n} = {(y == "Other").mean():.4f}')]
summ = pd.DataFrame(rows, columns=['metric', 'value']); summ.to_csv(A.out + 'summary.csv', index=False, encoding='utf-8-sig')
print('\n=== TỔNG HỢP ==='); print(summ.to_string(index=False, header=False))
print('\n=== THEO NHÓM ==='); print(tab.round(4).to_string(index=False))

# ---------- 6. Ma trận nhầm lẫn, lỗi, độ chính xác theo nguồn gốc nhãn ----------
cm = pd.DataFrame(confusion_matrix(y, p, labels=l14), index=[f'gold:{l}' for l in l14], columns=[f'pred:{l}' for l in l14])
cm.to_csv(A.out + 'confusion_matrix.csv', encoding='utf-8-sig')
err = d[y != p]
err[['job_uid', 'source', 'gold', 'pred_group', 'gold_source', 'conf_1', 'conf_2']].to_csv(A.out + 'errors_to_review.csv', index=False, encoding='utf-8-sig')
print('\n=== LỖI THEO NHÃN CHUẨN (x/n JD -> nhóm hệ thống gán) ===')
for g_, v in err.groupby('gold'): print(f'  {g_}: {len(v)}/{int((y==g_).sum())} ->', v.pred_group.value_counts().to_dict())

d['ok'] = y == p
gs = d.groupby('gold_source')['ok'].agg(accuracy='mean', n='size').round(4)
gs.index = gs.index.map({'dong_thuan': 'dong_thuan (2 người đồng thuận ngay)', 'thong_nhat': 'thong_nhat (bất đồng, đã thống nhất)', 'gold_cu': 'gold_cu (tái sử dụng từ vòng trước)'})
gs.to_csv(A.out + 'accuracy_by_gold_source.csv', encoding='utf-8-sig')
print('\n=== ACCURACY THEO NGUỒN GỐC NHÃN ==='); print(gs.to_string())

try:
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    from sklearn.metrics import ConfusionMatrixDisplay
    fig, ax = plt.subplots(figsize=(11, 9))
    ConfusionMatrixDisplay(confusion_matrix(y, p, labels=l14, normalize='true'), display_labels=l14).plot(
        ax=ax, xticks_rotation=45, values_format='.2f', cmap='Blues', colorbar=False)
    ax.set_xlabel('Nhãn hệ thống'); ax.set_ylabel('Nhãn chuẩn (gold)'); plt.tight_layout()
    plt.savefig(A.out + 'confusion_matrix.png', dpi=300)
except Exception as e:
    print('(bỏ qua hình ma trận nhầm lẫn:', e, ')')
print(f'\nĐã ghi kết quả vào {A.out}')
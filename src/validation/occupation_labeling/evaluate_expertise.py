"""
Đánh giá độ chính xác phân loại nhóm nghề trên mẫu kiểm chứng.

Chạy:
  python evaluate_final.py \
      --sample output/sample/validation_with_pred.csv \
      --ann1 annotator_l_filled.xlsx --ann2 annotator_2_filled.xlsx \
      --adjudication gold_final.xlsx --out output/eval_final/
"""
import argparse, os, sys
import numpy as np, pandas as pd
from sklearn.metrics import precision_recall_fscore_support, f1_score, cohen_kappa_score, confusion_matrix

ap = argparse.ArgumentParser()
ap.add_argument('--sample', required=True, help='validation_with_pred.csv (do make_validation.py tạo ra)')
ap.add_argument('--ann1', required=True); ap.add_argument('--ann2', required=True)
ap.add_argument('--adjudication', required=True, help='file thống nhất gold_final, sheet to_adjudicate, cột gold_final')
ap.add_argument('--out', default='output/eval_final/')
ap.add_argument('--seed', type=int, default=42); ap.add_argument('--boot', type=int, default=2000)
A = ap.parse_args(); os.makedirs(A.out, exist_ok=True)
def fail(msg): sys.exit('LỖI: ' + msg)

# ---------- 1. Nạp dữ liệu ----------
s = pd.read_csv(A.sample).drop(columns=['label_1', 'label_2', 'is_adjudicated', 'adjudication_note'], errors='ignore')  # nhãn cũ chỉ giữ gold_final
a1 = pd.read_excel(A.ann1)[['job_uid', 'label', 'confidence']].rename(columns={'label': 'label_1', 'confidence': 'conf_1'})
a2 = pd.read_excel(A.ann2)[['job_uid', 'label', 'confidence']].rename(columns={'label': 'label_2', 'confidence': 'conf_2'})
adj = pd.read_excel(A.adjudication, sheet_name='to_adjudicate')[['job_uid', 'gold_final']].rename(columns={'gold_final': 'gold_adj'})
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

# ---------- 3. Xây dựng nhãn chuẩn ----------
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

"""Đối soát mẫu 261 JD đã gán nhãn với phiên bản jobs_clean MỚI, không gán nhãn lại.
Việc làm: (1) ánh xạ job_uid cũ -> mới qua source_job_id, (2) kiểm tra nhãn hệ thống không đổi,
python src/reconcile_gold.py --gold data/validation/occupation_labeling/gold_final.xlsx --clean 
data/processed/jobs_clean.csv
(3) tính lại trọng số theo tổng thể mới. Kết quả: gold_261_reconciled.csv + reconcile_report.txt."""
import argparse, os, re, unicodedata
import pandas as pd

def load_table(path, sheet=0):
    """Đọc .csv hoặc .xlsx theo phần mở rộng (tránh lỗi UnicodeDecodeError khi đưa file Excel vào read_csv)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in ('.xlsx', '.xlsm', '.xls'): return pd.read_excel(path, sheet_name=sheet)
    for enc in ('utf-8-sig', 'utf-8', 'cp1258', 'cp1252'):
        try: return pd.read_csv(path, encoding=enc)
        except UnicodeDecodeError: continue
    raise SystemExit(f'LỖI: không đọc được file {path} (kiểm tra định dạng/encoding)')

ap = argparse.ArgumentParser()
ap.add_argument('--gold', required=True, help='gold_261.csv (bảng gộp hai vòng)')
ap.add_argument('--clean', required=True, help='jobs_clean mới')
ap.add_argument('--out', default='output/final/'); ap.add_argument('--min-chars', type=int, default=150)
ap.add_argument('--sheet', default=0, help='tên sheet nếu --gold là file .xlsx (mặc định: sheet đầu)')
A = ap.parse_args(); A.out = os.path.join(A.out, ''); os.makedirs(A.out, exist_ok=True)   # đảm bảo có dấu / ở cuối
g = load_table(A.gold, A.sheet); c = load_table(A.clean); log = []
miss = {'job_uid', 'rep_job_id', 'pred_group'} - set(g.columns)
if miss: raise SystemExit(f'LỖI: file --gold thiếu cột {sorted(miss)}. Các cột hiện có: {list(g.columns)}')
miss = {'job_uid', 'source_job_id', 'expertise_category', 'description_raw', 'requirements_raw'} - set(c.columns)
if miss: raise SystemExit(f'LỖI: file --clean thiếu cột {sorted(miss)}')
if 'weight' not in g.columns: g['weight'] = float('nan')
P = lambda m: (print(m), log.append(m))

# 1. Ánh xạ qua source_job_id (id gốc ổn định, không phụ thuộc cách đặt job_uid)
sid = {i: r.job_uid for r in c.itertuples() for i in str(r.source_job_id).split('|')}
g['job_uid_new'] = g['rep_job_id'].astype(str).map(sid)
P(f'1. Ánh xạ: {g.job_uid_new.notna().sum()}/{len(g)} JD tìm thấy trong jobs_clean mới ({len(c)} bản ghi)')
P(f'   JD đổi job_uid: {(g.job_uid_new.notna() & (g.job_uid_new != g.job_uid)).sum()}')
if g.job_uid_new.isna().any(): P('   !! JD không tìm thấy (cần loại khỏi mẫu hoặc xử lý tay): ' + ', '.join(g.loc[g.job_uid_new.isna(), 'job_uid']))

# 2. Nhãn hệ thống có đổi không
cs = c.set_index('job_uid')['expertise_category']
g['pred_group_new'] = g['job_uid_new'].map(cs)
ch = g[g.pred_group_new.notna() & (g.pred_group_new != g.pred_group)]
P(f'2. JD đổi nhãn hệ thống: {len(ch)}' + ('' if ch.empty else ' -> ' + ch[['job_uid', 'pred_group', 'pred_group_new']].to_string(index=False)))
P(f'   JD mà nhóm nghề mới bị trống: {int((g.job_uid_new.notna() & g.pred_group_new.isna()).sum())}')

# 3. Trọng số theo tổng thể mới (cùng quy tắc khung lấy mẫu: đủ độ dài, có nhóm nghề)
nk = lambda s: re.sub(r'\s+', ' ', re.sub(r'[^\w\s]', ' ', unicodedata.normalize('NFKC', str(s)).lower())).strip()
c['n_chars'] = (c['description_raw'].fillna('') + ' ' + c['requirements_raw'].fillna('')).map(nk).str.len()
frame = c[(c['n_chars'] >= A.min_chars) & c['expertise_category'].notna()]
pop = frame['expertise_category'].value_counts()
g['pred_group'] = g['pred_group_new'].fillna(g['pred_group'])       # dùng nhãn trong tập mới; nếu không có thì giữ nhãn cũ
n_s = g['pred_group'].value_counts()
g['weight_old'] = g['weight']; g['weight'] = g['pred_group'].map(pop / n_s)
P(f'3. Tổng thể mới: {len(frame)} JD (khung lấy mẫu); tổng trọng số = {g.weight.sum():.0f}')
P('   Trọng số cũ -> mới theo nhóm:\n' + pd.DataFrame({'N_moi': pop, 'n_mau': n_s, 'w_cu': g.groupby('pred_group').weight_old.first(), 'w_moi': g.groupby('pred_group').weight.first()}).round(3).to_string())

g['job_uid_old'] = g['job_uid']; g['job_uid'] = g['job_uid_new'].fillna(g['job_uid'])
g.drop(columns=['job_uid_new', 'pred_group_new']).to_csv(A.out + 'gold_261_reconciled.csv', index=False, encoding='utf-8-sig')
P(f'Đã ghi {A.out}gold_261_reconciled.csv')
open(A.out + 'reconcile_report.txt', 'w', encoding='utf-8').write('\n'.join(log))
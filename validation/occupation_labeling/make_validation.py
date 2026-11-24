"""Lấy mẫu kiểm chứng từ jobs_clean (đã khử trùng theo title+công ty+city)"""
import argparse, os, re, unicodedata
import numpy as np
import pandas as pd
from openpyxl import load_workbook
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.styles import Alignment

ap = argparse.ArgumentParser()
ap.add_argument('--clean', required=True, help='jobs_clean.csv (tập đã khử trùng dùng cho phân tích)')
ap.add_argument('--prev-gold', default=None, help='(tùy chọn) file gold cũ, sheet full_gold_259, để tái sử dụng nhãn')
ap.add_argument('--out', default='output/sample_v2/')
ap.add_argument('--seed', type=int, default=42); ap.add_argument('--n', type=int, default=260)
ap.add_argument('--min-per-group', type=int, default=10); ap.add_argument('--min-chars', type=int, default=150)
A = ap.parse_args()
OUT = A.out if A.out.endswith('/') else A.out + '/'; os.makedirs(OUT, exist_ok=True)
SEED, N_TOTAL, MIN_PER_GROUP, MIN_CHARS = A.seed, A.n, A.min_per_group, A.min_chars

clean = pd.read_csv(A.clean)                         # 2.659 JD = tổng thể phân tích
n0 = len(clean)
clean['rep_job_id'] = clean['source_job_id'].str.split('|').str[0] # id gốc của bản đại diện
nk = lambda s: re.sub(r'\s+', ' ', re.sub(r'[^\w\s]', ' ', unicodedata.normalize('NFKC', str(s)).lower())).strip()
clean['n_chars'] = (clean['description_raw'].fillna('') + ' ' + clean['requirements_raw'].fillna('')).map(nk).str.len()

# Khung lấy mẫu: loại JD quá ngắn (người gán nhãn không thể phán đoán) -> ghi rõ trong phương pháp
frame = clean[clean['n_chars'] >= MIN_CHARS].reset_index(drop=True)
frame['pred_group'] = frame['expertise_category']
print(f'jobs_clean {n0} -> khung lấy mẫu {len(frame)} (loại {n0-len(frame)} JD < {MIN_CHARS} ký tự)')

# Phân tầng theo nhóm hệ thống gán, tối thiểu 10 JD/nhóm
pop = frame['pred_group'].value_counts()
alloc = {g: min(c, max(MIN_PER_GROUP, round(N_TOTAL * c / len(frame)))) for g, c in pop.items()}
adf = pd.DataFrame({'population': pop, 'sample_n': pd.Series(alloc)})
adf['weight'] = adf['population'] / adf['sample_n']
adf.to_csv(OUT + 'sampling_allocation.csv', encoding='utf-8-sig'); print(adf, '\nTổng mẫu:', adf.sample_n.sum())

sample = pd.concat([frame[frame.pred_group == g].sample(n, random_state=SEED) for g, n in alloc.items()])
sample['weight'] = sample['pred_group'].map(adf['weight'])

# Tái sử dụng nhãn gold đã có (chỉ khi đúng cùng job_id gốc)
if A.prev_gold:
    gold = pd.read_excel(A.prev_gold, sheet_name='full_gold_259')[['job_id', 'label_1', 'label_2', 'is_adjudicated', 'gold_final', 'adjudication_note']]
    sample = sample.merge(gold, left_on='rep_job_id', right_on='job_id', how='left').drop(columns='job_id')
else:
    for c in ('label_1', 'label_2', 'is_adjudicated', 'gold_final', 'adjudication_note'): sample[c] = np.nan
sample['gold_reused'] = sample['gold_final'].notna()
print('Tái sử dụng nhãn cũ:', sample.gold_reused.sum(), '| cần gán nhãn mới:', (~sample.gold_reused).sum())
sample.to_csv(OUT + 'validation_set_v2_with_pred.csv', index=False, encoding='utf-8-sig')

# File gán nhãn mù chỉ cho JD chưa có nhãn
def view(r):
    p = [f'CHỨC DANH: {r.job_title}', f'CÔNG TY: {r.company_name}']
    for lab, col in (('CẤP BẬC', 'level_group'), ('KINH NGHIỆM', 'exp_group'), ('KỸ NĂNG (nguồn)', 'skills_raw')):
        if pd.notna(r[col]): p.append(f'{lab}: {r[col]}')
    if pd.notna(r.description_raw): p.append(f'MÔ TẢ:\n{r.description_raw}')
    if pd.notna(r.requirements_raw): p.append(f'YÊU CẦU:\n{r.requirements_raw}')
    return '\n\n'.join(p)[:32000]

todo = sample[~sample.gold_reused].sample(frac=1, random_state=SEED + 1).reset_index(drop=True)
blind = pd.DataFrame({'stt': range(1, len(todo) + 1), 'job_uid': todo['job_uid'],
                      'jd_view': todo.apply(view, axis=1), 'label': '', 'confidence': '', 'note': ''})
GROUPS = sorted(pop.index) + ['Other']
def write(path):
    blind.to_excel(path, index=False, sheet_name='JDs'); wb = load_workbook(path); ws = wb['JDs']; wl = wb.create_sheet('labels')
    for i, g in enumerate(GROUPS, 1): wl.cell(i, 1, g)
    for col, f in (('D', f'=labels!$A$1:$A${len(GROUPS)}'), ('E', '"1,2,3"')):
        dv = DataValidation(type='list', formula1=f, allow_blank=True); ws.add_data_validation(dv); dv.add(f'{col}2:{col}{ws.max_row}')
    for c, wd in zip('ABCDEF', (6, 24, 110, 18, 12, 30)): ws.column_dimensions[c].width = wd
    for row in ws.iter_rows(min_row=2):
        for c in row: c.alignment = Alignment(wrap_text=True, vertical='top')
    ws.freeze_panes = 'A2'; wb.save(path)
write(OUT + 'annotator_1_v2.xlsx'); write(OUT + 'annotator_2_v2.xlsx')
chk = pd.read_excel(OUT + 'annotator_1_v2.xlsx')
assert 'expertise_category' not in chk.columns and 'pred_group' not in chk.columns and chk.job_uid.is_unique
print('OK')

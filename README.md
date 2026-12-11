# IT Job Market & Skill Demand Analysis
An end-to-end data pipeline and interactive Streamlit dashboard for analyzing IT job market trends and skill requirements in Vietnam across multi-source job postings (ITviec, LinkedIn, XomJobs, TopCV). The project implements data cleaning, a standardized skill taxonomy with hierarchical roll-up rules, statistical co-occurrence/seniority/regional analyses (RQ1–RQ4), and interactive visualizations.
## Install required packages:
pip install -r requirements.txt
## Data Pipeline
```text
[1. Collection]     src/collection/  ──▶  data/raw/{itviec, xomjobs, linkedin}/
                           │
                           ▼
[2. Preprocessing]  src/preprocessing/clean_jobs.py   ──▶  data/preprocessing/clean_jobs.csv
                           │
                           ▼
[3. Taxonomy]       src/taxonomy/build_skill_taxonomy.py  ──▶  data/reference/ & data/derived/
                           │
                           ▼
[4. Analysis]       run_all.py (RQ1 – RQ4)            ──▶  results/rq{1..4}_out/
                           │
                           ▼
[5. Visualization]  dashboard/app.py                  ──▶  Interactive Streamlit Dashboard

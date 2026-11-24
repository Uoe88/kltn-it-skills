# IT Job Market & Skill Demand Analysis

## Overview
This project analyzes IT recruitment data in Vietnam to uncover skill structures, emerging technology trends, and regional talent demands. Through a modular data pipeline and an interactive dashboard, it transforms raw job postings into statistical insights across core technical roles.

## Key Features
- **Multi-Source Data Collection:** Scrapes raw job postings from ITviec, XomJobs, and LinkedIn (`src/collection/`).
- **Core Stack & Co-occurrence (RQ1):** Evaluates skill coverage rates and common technology combinations across 5 core IT roles.
- **Emerging Tech & Language Density (RQ2):** Quantifies market demand for AI/LLM, Cloud/DevOps, and foreign language requirements (English, French, Japanese).
- **Skill Breadth & Complexity (RQ3):** Measures role-specific skill diversity and technical depth using non-parametric statistical testing.
- **Senior Talent Distribution (RQ4):** Identifies geographic hubs with the highest concentration of senior-level IT positions.
- **Validation & Interactive Dashboard:** Tracks source quality and occupation labeling accuracy while presenting findings via Streamlit.

## Data Pipeline
```text
[1. Collection]     src/collection/  ──▶  data/raw/{itviec, xomjobs, linkedin}/
                           │
                           ▼
[2. Preprocessing]  src/preprocessing/clean_jobs.py   ──▶  data/processed/clean_jobs.csv
                           │
                           ▼
[3. Taxonomy]       src/taxonomy/build_skill_taxonomy.py  ──▶  data/reference/ & data/derived/
                           │
                           ▼
[4. Analysis]       run_all.py (RQ1 – RQ4)            ──▶  results/rq{1..4}_out/
                           │
                           ▼
[5. Visualization]  dashboard/app.py                  ──▶  Interactive Streamlit Dashboard

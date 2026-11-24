# IT Job Market & Skill Demand Analysis

## Overview
This project analyzes IT recruitment data in Vietnam to uncover skill structures, emerging technology trends, and regional talent demands. Through a modular data pipeline and an interactive dashboard, it transforms raw job postings into statistical insights across core technical roles.

## Key Features
- **Core Stack & Co-occurrence (RQ1):** Evaluates skill coverage rates and common technology combinations across 5 core IT roles.
- **Emerging Tech & Language Density (RQ2):** Quantifies market demand for AI/LLM, Cloud/DevOps, and foreign language requirements (English, French, Japanese).
- **Skill Breadth & Complexity (RQ3):** Measures role-specific skill diversity and technical depth using non-parametric statistical testing.
- **Senior Talent Distribution (RQ4):** Identifies geographic hubs with the highest concentration of senior-level IT positions.
- **End-to-End Pipeline & Dashboard:** Automates preprocessing, taxonomy mapping, statistical analysis, and interactive visualization.

## Tech Stack
- **Data Processing & Analysis:** Python, Pandas, NumPy, SciPy
- **Visualization & Dashboard:** Streamlit, Plotly, Matplotlib, Seaborn
- **Pipeline Architecture:** `clean_jobs.py` → `build_skill_taxonomy.py` → `run_all.py` → `app.py`

## Installation
1. Clone the repository:
   ```bash
   git clone [https://github.com/Uoe88/](https://github.com/Uoe88/)<your-repo-name>.git
   cd <your-repo-name>

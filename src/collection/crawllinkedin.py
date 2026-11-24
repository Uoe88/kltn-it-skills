"""
LinkedIn (LNK).
    python crawllinkedin.py -o raw_jobs_linkedin.csv --category "Backend" --max-pages 5 --delay 4 
        --from-date 20/10/2026 --to-date 30/10/2026 --append
    Phase 0 — CONFIG                      : hằng số, từ khóa, alias domain
    Phase 1 — ID, URL & TEXT HELPERS      : chuẩn hóa định danh, URL, văn bản
    Phase 2 — NETWORK & DATE HANDLING     : session, retry/rate-limit, ngày tháng
    Phase 3 — SEARCH PARSING & DETAIL     : đọc trang tìm kiếm, bóc tách chi tiết JD
    Phase 4 — STORAGE, DEDUP, REPORT & ORCHESTRATION : lưu CSV, khử trùng, điều phối
    Phase 5 — CLI & MAIN ENTRYPOINT       : đọc tham số dòng lệnh và chạy
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode, urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


# ============================================================
# PHASE 0 — CONFIG (CẤU HÌNH & HẰNG SỐ)
# ============================================================

BASE_URL = "https://www.linkedin.com"
SOURCE_ID = "LNK"
SEARCH_API = f"{BASE_URL}/jobs-guest/jobs/api/seeMoreJobPostings/search"
DETAIL_API = f"{BASE_URL}/jobs-guest/jobs/api/jobPosting"
DEFAULT_LOCATION = "Vietnam"
DEFAULT_GEO_ID = "104195383"

# Regex nhận diện job_id dạng số (>= 8 chữ số)
JOB_ID_RE = re.compile(r"(\d{8,})")
LINKEDIN_RETENTION_DAYS = 30

# Ngưỡng dừng sớm cho MỘT từ khóa: 10 thẻ/trang -> 3 trang liên tiếp
# toàn tin cũ hơn --from-date thì dừng (kết quả đã sắp theo ngày mới nhất).
STALE_LIMIT = 30

# chỉ có đúng 3 mốc lọc "Date posted": Past 24 hours / Past week / Past
TPR_PRESETS: list[tuple[int, str]] = [
    (1, "r86400"),      # Past 24 hours
    (7, "r604800"),     # Past week
    (30, "r2592000"),   # Past month — mốc XA NHẤT còn tin cậy
]

# Danh sách từ khóa tìm kiếm tương ứng với từng domain (nhóm nghề)
EXPERTISE_QUERIES: dict[str, list[str]] = {
    "Architect": [
        "Software Architect",
        "Solution Architect",
        "Technical Architect",
    ],
    "Security": [
        "Security Engineer",
        "Information Security",
        "Cyber Security Engineer",
    ],
    "Fullstack": [
        "Fullstack Developer",
        "Full Stack Engineer",
    ],
    "Frontend": [
        "Frontend Developer",
        "Front End Engineer",
    ],
    "DevOps/SRE": [
        "DevOps Engineer",
        "Site Reliability Engineer",
        "Cloud Engineer",
    ],
    "Mobile": [
        "Mobile Developer",
        "Android Developer",
        "iOS Developer",
        "Flutter Developer",
    ],
    "Backend": [
        "Backend Developer",
        "Backend Engineer",
        "Java Developer",
        "Python Developer",
        ".NET Developer",
        "Node.js Developer",
    ],
    "Data Analyst": [
        "Data Analyst",
        "BI Analyst",
        "Business Intelligence Developer",
    ],
    "Data Scientist": [
        "Data Scientist",
        "Machine Learning Engineer",
    ],
    "BA/PM": [
        "Business Analyst",
        "IT Business Analyst",
        "Project Manager IT",
        "Product Manager",
    ],
    "QA/Tester": [
        "QA Engineer",
        "Software Tester",
        "Automation Tester",
        "QC Engineer",
    ],
    "AI Engineer": [
        "AI Engineer",
        "LLM Engineer",
        "Generative AI Engineer",
        "Computer Vision Engineer",
    ],
    "Data Engineer": [
        "Data Engineer",
        "Big Data Engineer",
        "ETL Developer",
    ],
}

# Alias (viết tắt / biến thể) -> tên domain chuẩn trong EXPERTISE_QUERIES
DOMAIN_ALIASES: dict[str, str] = {
    "architect": "Architect",
    "software-architect": "Architect",
    "solution-architect": "Architect",
    "technical-architect": "Architect",
    "security": "Security",
    "security-engineer": "Security",
    "sec": "Security",
    "cyber": "Security",
    "cyber-security": "Security",
    "fullstack": "Fullstack",
    "full-stack": "Fullstack",
    "fullstack-developer": "Fullstack",
    "fs": "Fullstack",
    "frontend": "Frontend",
    "front-end": "Frontend",
    "frontend-developer": "Frontend",
    "fe": "Frontend",
    "devops": "DevOps/SRE",
    "devops/sre": "DevOps/SRE",
    "devops-engineer": "DevOps/SRE",
    "sre": "DevOps/SRE",
    "site-reliability-engineer": "DevOps/SRE",
    "cloud": "DevOps/SRE",
    "cloud-engineer": "DevOps/SRE",
    "mobile": "Mobile",
    "mobile-developer": "Mobile",
    "android": "Mobile",
    "ios": "Mobile",
    "flutter": "Mobile",
    "backend": "Backend",
    "back-end": "Backend",
    "be": "Backend",
    "data-engineer": "Data Engineer",
    "de": "Data Engineer",
    "data-scientist": "Data Scientist",
    "ds": "Data Scientist",
    "data-analyst": "Data Analyst",
    "da": "Data Analyst",
    "ai": "AI Engineer",
    "ai-engineer": "AI Engineer",
    "ba": "BA/PM",
    "pm": "BA/PM",
    "ba/pm": "BA/PM",
    "ba-pm": "BA/PM",
    "qa": "QA/Tester",
    "qc": "QA/Tester",
    "tester": "QA/Tester",
    "qa/tester": "QA/Tester",
}

# Các User-Agent xoay vòng để giảm nguy cơ bị chặn
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
]

# Thứ tự cột của file CSV đầu ra
FIELDNAMES = [
    "job_id", "source_id", "job_title", "company_name", "level",
    "salary_raw", "experience_raw", "updated_at", "deadline",
    "location", "job_url", "description_raw", "requirements_raw",
    "skills_raw", "expertise_category", "crawled_at", "error",
]


# ============================================================
# PHASE 1 — ID, URL & TEXT HELPERS (ĐỊNH DANH, URL, VĂN BẢN)
# ============================================================

def resolve_domain_key(token: str) -> str | None:
    """Đổi tên domain người dùng gõ (không phân biệt hoa/thường, có alias)
    thành tên domain chuẩn. Trả None nếu không nhận diện được."""
    t = token.strip()
    if not t:
        return None
    for key in EXPERTISE_QUERIES:
        if key.casefold() == t.casefold():
            return key
    return DOMAIN_ALIASES.get(t.casefold())


def clean_text(value: str) -> str:
    """Gộp mọi khoảng trắng thành một dấu cách (văn bản một dòng). Nếu bắt
    đầu bằng '=' thì thêm "'" phía trước để Excel không hiểu là công thức.
    Trả về chuỗi đã làm sạch."""
    cleaned = re.sub(r"\s+", " ", value).strip()
    # Tránh lỗi #NAME? khi mở CSV trong Excel
    if cleaned.startswith("="):
        cleaned = "'" + cleaned
    return cleaned


def clean_block(value: str) -> str:
    """Làm sạch văn bản nhiều dòng (JD): giữ ngắt dòng nhưng bỏ dòng trống
    và khoảng trắng thừa. Cũng chặn '=' ở đầu như clean_text."""
    if not value:
        return ""
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in value.splitlines()]
    lines = [ln for ln in lines if ln]
    text = "\n".join(lines)
    if text.startswith("="):
        text = "'" + text
    return text


def extract_job_id(value: str) -> str:
    """Lấy job_id dạng số từ URL (/jobs/view/...-4012345678) hoặc từ
    data-entity-urn (urn:li:jobPosting:4012345678). Trả "" nếu không có."""
    if not value:
        return ""
    # urn:li:jobPosting:4012345678
    if "jobPosting:" in value:
        tail = value.rsplit("jobPosting:", 1)[1]
        match = JOB_ID_RE.search(tail)
        if match:
            return match.group(1)
    # .../jobs/view/frontend-developer-at-abc-4012345678?...
    path = urlparse(value).path
    matches = JOB_ID_RE.findall(path)
    if matches:
        return matches[-1]
    return ""


def canonical_job_url(job_id: str) -> str:
    """Dựng URL chuẩn `.../jobs/view/<job_id>`; trả "" nếu thiếu job_id."""
    return f"{BASE_URL}/jobs/view/{job_id}" if job_id else ""


def job_key(job_url: str = "", job_id: str = "") -> str:
    """Khóa nhận diện DUY NHẤT của một job = ID số của LinkedIn (lấy từ URL,
    dự phòng từ job_id dạng 'LNK_<id>'). Dùng để chống trùng ở mọi bước."""
    return extract_job_id(job_url) or extract_job_id(job_id)


def build_search_url(
    keyword: str,
    *,
    location: str,
    geo_id: str,
    start: int,
    f_tpr: str | None,
) -> str:
    """Dựng URL gọi API tìm kiếm (sắp xếp theo ngày mới nhất, phân trang
    bằng `start`). geoId và f_TPR chỉ thêm khi có giá trị."""
    params: dict[str, Any] = {
        "keywords": keyword,
        "location": location,
        "start": start,
        "sortBy": "DD",
    }
    if geo_id:
        params["geoId"] = geo_id
    if f_tpr:
        params["f_TPR"] = f_tpr
    return f"{SEARCH_API}?{urlencode(params)}"


def build_detail_url(job_id: str) -> str:
    """Dựng URL API lấy trang chi tiết của một job."""
    return f"{DETAIL_API}/{job_id}"


# ============================================================
# PHASE 2 — NETWORK & DATE HANDLING (MẠNG & NGÀY THÁNG)
# ============================================================

class RateLimited(Exception):
    """Báo hiệu LinkedIn đang giới hạn/từ chối yêu cầu (HTTP 429/999 hoặc
    trang rỗng bất thường liên tiếp) — cần dừng hoặc nghỉ lâu."""


def make_session() -> requests.Session:
    """Tạo requests.Session dùng chung: retry tự động cho lỗi 5xx (chỉ GET),
    header giống trình duyệt, User-Agent chọn ngẫu nhiên."""
    session = requests.Session()
    retries = Retry(
        total=3,
        backoff_factor=1.5,
        status_forcelist=(500, 502, 503, 504),
        allowed_methods=("GET",),
        raise_on_status=False,
    )
    session.mount("https://", HTTPAdapter(max_retries=retries))
    session.headers.update(
        {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
            "Accept": (
                "text/html,application/xhtml+xml,"
                "application/xml;q=0.9,*/*;q=0.8"
            ),
            "X-Requested-With": "XMLHttpRequest",
        }
    )
    return session


def fetch_html(
    url: str,
    session: requests.Session,
    *,
    max_429: int = 3,
) -> str:
    """HTTP GET lấy HTML, trả về `response.text`.

    - Lỗi SSL/kết nối/timeout: tối đa 3 lần thử lại, nghỉ tăng dần, và dựng
      session mới ở mỗi lần thử.
    - HTTP 429/999 (LinkedIn chặn bot): nghỉ 30s rồi gấp đôi mỗi lần, đổi
      User-Agent; quá `max_429` lần thì ném RateLimited.
    - Mã lỗi khác: raise_for_status() ném requests.HTTPError."""
    wait = 30.0
    attempt_net = 0
    for attempt in range(max_429 + 1):
        try:
            response = session.get(url, timeout=30)
        except (
            requests.exceptions.SSLError,
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
        ) as exc:
            # Lỗi kết nối/SSL/timeout => thử lại với thời gian nghỉ tăng dần
            attempt_net += 1
            if attempt_net > 3:
                raise
            sleep_s = 4.0 * (2 ** (attempt_net - 1)) + random.uniform(1.0, 3.0)
            print(
                f"  [NET/SSL RETRY] {type(exc).__name__} (lần"
                f" {attempt_net}/{3}), nghỉ {sleep_s:.1f}s...",
                file=sys.stderr,
            )
            try:
                session.close()
            except Exception:
                pass
            session = make_session()
            time.sleep(sleep_s)
            continue

        # 999 là mã "Request denied" riêng của LinkedIn cho bot.
        if response.status_code in (429, 999):
            if attempt == max_429:
                raise RateLimited(
                    f"HTTP {response.status_code} sau {max_429} lần chờ: {url}"
                )
            print(
                f"  [RATE LIMIT] HTTP {response.status_code}, nghỉ {wait:.0f}s "
                f"rồi thử lại ({attempt + 1}/{max_429})...",
                file=sys.stderr,
            )
            time.sleep(wait)
            wait *= 2
            # Đổi User-Agent cho lần thử sau
            session.headers["User-Agent"] = random.choice(USER_AGENTS)
            continue

        response.raise_for_status()
        return response.text

    raise RateLimited(f"Không lấy được: {url}")


# Cụm thời gian tương đối: "2 weeks ago", "3 ngày trước", ...
_RELATIVE_TIME_RE = re.compile(
    r"(\d+)\s*(hours?|giờ|days?|ngày|weeks?|tuần|months?|tháng)"
)


def parse_posted_date(raw: str, reference: datetime | None = None) -> date | None:
    """Chuyển `updated_at` thành `date` để so sánh. Thứ tự thử: ISO 8601 ->
    cụm tương đối ("X ngày/giờ/tuần/tháng trước|ago") -> today/yesterday.
    Trả None nếu không parse được — khi đó job được GIỮ LẠI mặc định
    (an toàn hơn loại nhầm)."""
    if not raw:
        return None

    text = raw.strip()

    # 1. ISO 8601 / YYYY-MM-DD — nguồn chính (<time datetime="...">)
    try:
        iso_text = text[:-1] + "+00:00" if text.endswith("Z") else text
        return datetime.fromisoformat(iso_text).date()
    except ValueError:
        pass

    # 2. Dự phòng: cụm tương đối "X ngày/giờ/tuần/tháng trước|ago"
    reference = reference or datetime.now()
    match = _RELATIVE_TIME_RE.search(text.casefold())
    if match:
        amount = int(match.group(1))
        unit = match.group(2)

        if unit.startswith(("hour", "giờ")):
            delta = timedelta(hours=amount)
        elif unit.startswith(("day", "ngày")):
            delta = timedelta(days=amount)
        elif unit.startswith(("week", "tuần")):
            delta = timedelta(weeks=amount)
        else:  # month / tháng — ước lượng 30 ngày
            delta = timedelta(days=amount * 30)

        return (reference - delta).date()

    lowered = text.casefold()
    if "today" in lowered or "hôm nay" in lowered:
        return reference.date()
    if "yesterday" in lowered or "hôm qua" in lowered:
        return (reference - timedelta(days=1)).date()

    return None


def is_estimated_date(raw: str) -> bool:
    """True nếu ngày phải ước lượng từ chuỗi tương đối ("2 weeks ago"),
    tức không phải chuỗi ISO chính xác."""
    text = (raw or "").strip()
    if not text:
        return False
    try:
        datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
        return False
    except ValueError:
        return True


def is_within_date_range(
    updated_at: str,
    date_from: date | None,
    date_to: date | None,
) -> bool:
    """True nếu KHÔNG có bộ lọc, hoặc job nằm trong khoảng, hoặc không
    parse được ngày (giữ lại mặc định thay vì loại nhầm do lỗi parse)."""
    if date_from is None and date_to is None:
        return True

    posted = parse_posted_date(updated_at)
    if posted is None:
        return True
    if date_from is not None and posted < date_from:
        return False
    if date_to is not None and posted > date_to:
        return False
    return True


def derive_f_tpr(date_from: date | None, date_to: date | None = None) -> str | None:
    """Chọn tham số f_TPR (mốc 'Date posted' chính thức, xem TPR_PRESETS) đủ
    rộng để phủ --from-date. Không có ngày nào -> None (không lọc phía
    server); chỉ có --to-date -> mốc xa nhất (30 ngày)."""
    if date_from is None:
        return TPR_PRESETS[-1][1] if date_to is not None else None
    days_needed = (date.today() - date_from).days + 1
    for max_days, f_tpr in TPR_PRESETS:
        if days_needed <= max_days:
            return f_tpr
    return TPR_PRESETS[-1][1]


def assess_coverage(date_from: date | None, date_to: date | None) -> dict[str, Any]:
    """Tính phần của [date_from, date_to] mà LinkedIn còn trả về được (trong
    LINKEDIN_RETENTION_DAYS). Ngày tương lai được tách riêng, không tính vào
    mẫu số. In cảnh báo ra stderr; trả dict gồm requested, reachable_window,
    coverage_pct, future_days."""
    today = date.today()
    reachable_start = today - timedelta(days=LINKEDIN_RETENTION_DAYS)
    d_from = date_from or reachable_start
    d_to = date_to or today

    future_days = max(0, (d_to - today).days)
    d_to_eff = min(d_to, today)
    elapsed_days = (d_to_eff - d_from).days + 1
    lo, hi = max(d_from, reachable_start), d_to_eff
    reachable_days = (hi - lo).days + 1 if lo <= hi else 0
    pct = 100 * reachable_days / elapsed_days if elapsed_days > 0 else 0

    info = {
        "requested": (d_from, d_to),
        "reachable_window": (lo, hi) if reachable_days > 0 else None,
        "coverage_pct": round(pct, 1),
        "future_days": future_days,
    }

    if reachable_days == 0:
        print(
            f"[CẢNH BÁO NẶNG] Khoảng {d_from:%d/%m/%Y}–{d_to:%d/%m/%Y} nằm hoàn toàn "
            f"ngoài phạm vi LinkedIn còn index (từ {reachable_start:%d/%m/%Y}). "
            "Kết quả rỗng KHÔNG có nghĩa là thị trường không tuyển dụng.",
            file=sys.stderr,
        )
    elif pct < 100:
        print(
            f"[CẢNH BÁO] Chỉ ~{pct:.0f}% phần đã qua của khoảng yêu cầu truy cập được: "
            f"{lo:%d/%m/%Y}–{hi:%d/%m/%Y}. Phần {d_from:%d/%m/%Y}–"
            f"{(lo - timedelta(days=1)):%d/%m/%Y} cần nguồn dữ liệu khác.",
            file=sys.stderr,
        )

    if future_days > 0:
        print(
            f"[CẢNH BÁO] --to-date ({d_to:%d/%m/%Y}) còn {future_days} ngày nữa mới tới. "
            f"Hãy chạy lại với --append vào ngày {(d_to + timedelta(days=1)):%d/%m/%Y} "
            "để lấy nốt các job đăng ở những ngày đó.",
            file=sys.stderr,
        )
    return info


# ============================================================
# PHASE 3 — SEARCH PARSING & DETAIL EXTRACTION
#           (TRANG TÌM KIẾM & BÓC TÁCH CHI TIẾT JD)
# ============================================================

# --- 3a. Trang kết quả tìm kiếm -> danh sách "thẻ" job -----------------

def parse_job_cards(html: str, stats: dict[str, int] | None = None) -> list[dict[str, str]]:
    """Đọc HTML trang tìm kiếm thành danh sách thẻ job (job_id, job_url,
    job_title, company_name, location, updated_at). Thẻ không lấy được ID
    thì bỏ qua và cộng stats["cards_without_id"] (nếu có truyền stats)."""
    soup = BeautifulSoup(html, "html.parser")
    cards: list[dict[str, str]] = []

    for node in soup.select("li"):
        base = node.select_one("[data-entity-urn]") or node.select_one(".base-card")
        link = node.select_one(
            "a.base-card__full-link, a.base-search-card__title-link, "
            "a[href*='/jobs/view/']"
        )
        if base is None and link is None:
            continue  # <li> không phải thẻ job

        job_id = ""
        if base is not None:
            job_id = extract_job_id(str(base.get("data-entity-urn", "")))
        href = link.get("href", "") if link else ""
        if not job_id:
            job_id = extract_job_id(str(href))
        if not job_id:
            if stats is not None:
                stats["cards_without_id"] += 1
            continue

        title_node = node.select_one("h3.base-search-card__title, .sr-only")
        company_node = node.select_one(
            "h4.base-search-card__subtitle a, h4.base-search-card__subtitle"
        )
        location_node = node.select_one(".job-search-card__location")
        time_node = node.select_one("time")

        posted = ""
        if time_node is not None:
            posted = clean_text(str(time_node.get("datetime", "")))
            if not posted:
                posted = clean_text(time_node.get_text(" ", strip=True))

        cards.append(
            {
                "job_id": job_id,
                "job_url": canonical_job_url(job_id),
                "job_title": clean_text(title_node.get_text(" ", strip=True)) if title_node else "",
                "company_name": clean_text(company_node.get_text(" ", strip=True)) if company_node else "",
                "location": clean_text(location_node.get_text(" ", strip=True)) if location_node else "",
                "updated_at": posted,
            }
        )

    return cards


def classify_search_page(html: str, cards: list[dict[str, str]], start: int) -> str:
    """Phân loại trang tìm kiếm: 'ok' (có thẻ), 'end' (hết kết quả thật) hoặc
    'suspect' (nghi bị chặn). Trang rỗng ở trang đầu (start == 0) hoặc có dấu
    hiệu authwall/captcha KHÔNG được coi là hết kết quả."""
    low = html.lower()
    if any(m in low for m in ("authwall", "captcha", "checkpoint", "challenge", "unusual activity")):
        return "suspect"
    if cards:
        return "ok"
    return "end" if start > 0 else "suspect"


def fetch_search_page(
    url: str,
    session: requests.Session,
    start: int,
    stats: dict[str, int],
) -> list[dict[str, str]] | None:
    """Tải + phân tích một trang tìm kiếm. Trả danh sách thẻ, hoặc None nếu
    là trang cuối thật. Trang nghi bị chặn: nghỉ 60s/120s/180s rồi thử lại
    (cộng stats["suspect_pages"]); sau 3 lần vẫn rỗng thì ném RateLimited."""
    for attempt in range(3):
        html = fetch_html(url, session)
        cards = parse_job_cards(html, stats)
        kind = classify_search_page(html, cards, start)
        if kind == "ok":
            return cards
        if kind == "end":
            return None
        stats["suspect_pages"] += 1
        wait = 60 * (attempt + 1)
        print(
            f"  [NGHI BỊ CHẶN] trang rỗng ở start={start}, nghỉ {wait}s "
            f"({attempt + 1}/3)",
            file=sys.stderr,
        )
        time.sleep(wait)
    raise RateLimited(f"Trang rỗng bất thường liên tiếp ở start={start}: {url}")


def collect_domain_cards(
    keywords: list[str],
    session: requests.Session,
    *,
    location: str,
    geo_id: str,
    f_tpr: str | None,
    max_pages: int | None,
    limit: int | None,
    delay: float,
    date_from: date | None,
    date_to: date | None,
    is_known: Callable[[str], bool],
    stats: dict[str, int],
) -> list[dict[str, Any]]:
    """Thu thập thẻ job của MỘT domain: duyệt LUÂN PHIÊN từng trang của mọi từ
    khóa, khử trùng theo job_id, gộp từ khóa khớp vào card["matched_keywords"]
    (set), lọc ngày và dừng khi đủ `limit` job MỚI của CẢ domain.

    Cập nhật `stats` (pages, cards_seen, too_old, too_new, in_range,
    date_unknown, date_estimated, stopped_early). Trả danh sách thẻ (gồm cả
    job đã biết để còn gộp nhãn). RateLimited được ném lên cho caller xử lý."""
    state = {
        kw: {"start": 0, "page": 0, "stale": 0, "done": False, "seen": set()}
        for kw in keywords
    }
    by_id: dict[str, dict[str, Any]] = {}
    new_count = 0

    def finish() -> list[dict[str, Any]]:
        """Trả các thẻ đã gom, cắt số job MỚI (chưa biết) theo `limit`;
        job đã biết luôn được giữ lại để chỉ gộp nhãn."""
        out, taken = [], 0
        for card in by_id.values():
            if not is_known(card["job_url"]):
                if limit is not None and taken >= limit:
                    continue
                taken += 1
            out.append(card)
        return out

    while any(not s["done"] for s in state.values()):
        for kw in keywords:
            st = state[kw]
            if st["done"]:
                continue
            if max_pages is not None and st["page"] >= max_pages:
                st["done"] = True
                continue

            url = build_search_url(
                kw, location=location, geo_id=geo_id,
                start=st["start"], f_tpr=f_tpr,
            )
            print(f"  [trang {st['page'] + 1}] {kw} (start={st['start']})", file=sys.stderr)

            try:
                cards = fetch_search_page(url, session, st["start"], stats)
            except requests.HTTPError as error:
                print(f"  [LỖI HTTP] {kw}: {error}", file=sys.stderr)
                st["done"] = True
                continue
            # RateLimited được ném lên cho crawl_by_expertise xử lý

            stats["pages"] += 1
            if cards is None:  # hết kết quả thật
                st["done"] = True
                continue

            fresh = 0
            for card in cards:
                jid = card["job_id"]
                if not jid or jid in st["seen"]:
                    continue
                st["seen"].add(jid)
                fresh += 1
                stats["cards_seen"] += 1

                posted = parse_posted_date(card["updated_at"])
                if posted is None:
                    stats["date_unknown"] += 1
                else:
                    if is_estimated_date(card["updated_at"]):
                        stats["date_estimated"] += 1
                    if date_from and posted < date_from:
                        stats["too_old"] += 1
                        st["stale"] += 1
                        continue
                    if date_to and posted > date_to:
                        stats["too_new"] += 1
                        continue
                    stats["in_range"] += 1
                if jid in by_id:
                    by_id[jid]["matched_keywords"].add(kw)
                    continue
                card["matched_keywords"] = {kw}
                by_id[jid] = card
                if not is_known(card["job_url"]):
                    new_count += 1

            if fresh == 0:
                st["done"] = True
            elif st["stale"] >= STALE_LIMIT:
                # Dừng sớm: kết quả sắp theo ngày mới nhất, nên khi đã gặp
                # STALE_LIMIT job liên tiếp cũ hơn --from-date thì các trang
                # sau chỉ càng cũ -> không cần duyệt tiếp từ khóa này.
                print(
                    f"  (dừng sớm '{kw}': {STALE_LIMIT} job liên tiếp cũ hơn --from-date)",
                    file=sys.stderr,
                )
                stats["stopped_early"] += 1
                st["done"] = True
            else:
                st["start"] += 10
                st["page"] += 1

            if limit is not None and new_count >= limit:
                return finish()
            time.sleep(delay + random.uniform(0, 1.5))

    return finish()


# --- 3b. Trang chi tiết: JSON-LD, criteria, mô tả ----------------------

def find_job_posting_json(soup: BeautifulSoup) -> dict[str, Any]:
    """Tìm khối JSON-LD có @type == "JobPosting" trong trang chi tiết.
    Trả dict (rỗng nếu không có)."""
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.get_text(strip=True))
        except (json.JSONDecodeError, TypeError):
            continue

        candidates = data if isinstance(data, list) else [data]
        for candidate in candidates:
            if isinstance(candidate, dict) and candidate.get("@type") == "JobPosting":
                return candidate
    return {}


def job_criteria(soup: BeautifulSoup) -> dict[str, str]:
    """Đọc khối 'Seniority level / Employment type / Job function /
    Industries' ở trang chi tiết. Trả dict có key viết thường."""
    result: dict[str, str] = {}
    for item in soup.select("li.description__job-criteria-item, li.job-criteria__item"):
        header = item.select_one(
            ".description__job-criteria-subheader, .job-criteria__subheader"
        )
        value = item.select_one(
            ".description__job-criteria-text, .job-criteria__text"
        )
        if header and value:
            key = clean_text(header.get_text(" ", strip=True)).casefold().rstrip(":")
            result[key] = clean_text(value.get_text(" ", strip=True))
    return result


def extract_full_description(soup: BeautifulSoup) -> str:
    """Lấy toàn bộ JD dạng text, giữ ngắt dòng theo <br>/<li>/<p>. Lưu ý: sửa
    trực tiếp (decompose/replace) cây `soup` truyền vào."""
    container = soup.select_one(
        ".show-more-less-html__markup, .description__text, "
        ".jobs-description__content, .jobs-box__html-content"
    )
    if container is None:
        container = soup.select_one("section.description") or soup

    for tag in container.select("script, style, button"):
        tag.decompose()

    # Chèn ngắt dòng trước khi lấy text để không dính liền các bullet
    for br in container.find_all("br"):
        br.replace_with("\n")
    for tag in container.find_all(["li", "p", "div", "h1", "h2", "h3", "h4"]):
        tag.append("\n")

    return clean_block(container.get_text(" ", strip=False))


# Heading báo hiệu BẮT ĐẦU phần Yêu cầu
REQUIREMENT_HEADINGS = (
    "requirements", "requirement", "job requirements",
    "qualifications", "your skills and experience", "skills and experience",
    "skills & experience", "required skills",
    "must have", "must-have", "must haves",
    "what you need", "what you'll need", "what we are looking for",
    "what we're looking for", "who you are", "your profile", "candidate profile",
    "yêu cầu công việc", "yêu cầu ứng viên", "yêu cầu", "kỹ năng yêu cầu",
    "kinh nghiệm yêu cầu",
    "what you bring",
    "your qualifications", "skills & qualifications", "experience & skills",
)

# Heading báo hiệu ĐÃ HẾT phần yêu cầu (phúc lợi, quy trình...)
END_HEADINGS = (
    "benefits",
    "what we offer",
    "why join us",
    "perks",
    "compensation",
    "our offer",
    "quyền lợi",
    "phúc lợi",
    "chế độ đãi ngộ",
)


def _matches_heading(line: str, headings: tuple[str, ...]) -> bool:
    """True nếu `line` là một dòng heading thuộc `headings` (so khớp không
    phân biệt hoa/thường, bỏ ký tự trang trí, tối đa 80 ký tự)."""
    text = line.strip().strip(":*-–—•# ").casefold()
    if not text or len(text) > 80:
        return False
    return any(text == h or text.startswith((f"{h}:", f"{h} ")) for h in headings)


def split_description_requirements(full_text: str) -> tuple[str, str]:
    """Cắt JD một khối thành (description_raw, requirements_raw) dựa trên dòng
    heading: Yêu cầu bắt đầu ở REQUIREMENT_HEADINGS đầu tiên, kết thúc ở
    END_HEADINGS đầu tiên sau đó. Không tìm thấy mốc cắt -> (toàn bộ JD, "")."""
    if not full_text:
        return "", ""

    lines = full_text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if _matches_heading(line, REQUIREMENT_HEADINGS):
            start = index
            break

    if start is None:
        return full_text, ""

    end = len(lines)
    for index in range(start + 1, len(lines)):
        if _matches_heading(lines[index], END_HEADINGS):
            end = index
            break

    description = "\n".join(lines[:start]).strip()
    requirements = "\n".join(lines[start:end]).strip()

    # JD bắt đầu ngay bằng "Requirements" -> đừng để description rỗng
    if not description:
        description = full_text

    return description, requirements


# --- 3c. Các trường đơn lẻ: lương, kinh nghiệm, level, địa điểm --------

_SALARY_RE = re.compile(
    r"(?:"
    r"(?:USD|VND|\$|₫)\s?[\d.,]+\s*(?:[-–—to]+\s*(?:USD|VND|\$|₫)?\s?[\d.,]+)?"
    r"(?:\s*(?:k|K|tr|triệu|million|/\s*(?:month|year|tháng|năm)))?"
    r"|[\d.,]+\s*(?:[-–—]\s*[\d.,]+\s*)?(?:triệu|tr)\b"
    r"|up to\s+(?:USD|VND|\$)?\s?[\d.,]+"
    r")",
    re.IGNORECASE,
)


def extract_salary(soup: BeautifulSoup, schema: dict[str, Any], full_text: str) -> str:
    """Lấy mức lương thô (LinkedIn hiếm khi công bố). Thứ tự: khối salary trên
    UI -> baseSalary trong JSON-LD -> regex quét trong JD. Trả "" nếu không có."""
    node = soup.select_one(
        ".compensation__salary, .salary, .job-details-jobs-unified-top-card__job-insight"
    )
    if node:
        text = clean_text(node.get_text(" ", strip=True))
        if text and _SALARY_RE.search(text):
            return text

    base = schema.get("baseSalary")
    if isinstance(base, dict):
        value = base.get("value")
        currency = clean_text(str(base.get("currency", "")))
        if isinstance(value, dict):
            low = value.get("minValue")
            high = value.get("maxValue")
            single = value.get("value")
            unit = clean_text(str(value.get("unitText", "")))
            if low or high:
                parts = [str(p) for p in (low, high) if p]
                return clean_text(f"{currency} {' - '.join(parts)} {unit}")
            if single:
                return clean_text(f"{currency} {single} {unit}")

    if full_text:
        match = _SALARY_RE.search(full_text)
        if match:
            return clean_text(match.group(0))

    return ""


def extract_experience(full_text: str, schema: dict[str, Any]) -> str:
    """Lấy số năm kinh nghiệm: ưu tiên experienceRequirements trong JSON-LD,
    sau đó regex quét JD (giống bản ITviec, có cả mẫu tiếng Việt). Trả ""
    nếu không có."""
    req = schema.get("experienceRequirements")
    if isinstance(req, dict):
        months = req.get("monthsOfExperience")
        if months:
            try:
                years = int(months) / 12
                return f"{years:.0f} years" if years >= 1 else f"{months} months"
            except (TypeError, ValueError):
                pass
    elif isinstance(req, str) and req.strip():
        return clean_text(req)

    if not full_text:
        return ""

    patterns = [
        r"\b\d+\s*(?:[-–—]\s*\d+\s*)?\+?\s*(?:years?|yrs?)(?:\s+of)?\s+experience\b",
        r"\b\d+\s*(?:[-–—]\s*\d+\s*)?năm\s+kinh\s*nghiệm\b",
        r"\b\d+\s*(?:[-–—]\s*\d+\s*)?\+?\s*(?:years?|yrs?)\b",
        r"\b\d+\s*(?:[-–—]\s*\d+\s*)?năm\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, full_text, re.IGNORECASE)
        if match:
            result = clean_text(match.group(0))
            if result:
                return result
    return ""


def extract_level(criteria: dict[str, str], title: str) -> str:
    """Lấy cấp bậc: 'Seniority level' của LinkedIn (bỏ 'Not Applicable'),
    dự phòng bằng từ khóa trong tiêu đề (nhiều level ghép bằng ' | ')."""
    seniority = criteria.get("seniority level", "")
    if seniority and seniority.casefold() not in ("not applicable", "n/a"):
        return seniority

    title_lower = title.lower()
    level_mapping = {
        "intern": "Intern",
        "fresher": "Fresher",
        "junior": "Junior",
        "middle": "Middle",
        "mid-level": "Middle",
        "senior": "Senior",
        "lead": "Lead",
        "principal": "Principal",
        "staff": "Staff",
        "manager": "Manager",
        "head of": "Head",
        "director": "Director",
        "quản lý": "Manager",
        "trưởng phòng": "Manager",
        "giám đốc": "Director",
    }
    found = [lvl for kw, lvl in level_mapping.items() if kw in title_lower]
    return " | ".join(dict.fromkeys(found)) if found else ""


def extract_location(soup: BeautifulSoup, schema: dict[str, Any], fallback: str) -> str:
    """Lấy địa điểm: ưu tiên nhãn trên UI, sau đó jobLocation trong JSON-LD,
    cuối cùng là `fallback` (địa điểm trên thẻ tìm kiếm)."""
    node = soup.select_one(
        ".topcard__flavor--bullet, .job-details-jobs-unified-top-card__bullet"
    )
    if node:
        text = clean_text(node.get_text(" ", strip=True))
        if text:
            return text

    job_location = schema.get("jobLocation")
    candidates = job_location if isinstance(job_location, list) else [job_location]
    parts: list[str] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        address = candidate.get("address")
        if isinstance(address, dict):
            chunk = [
                clean_text(str(address.get(key, "")))
                for key in ("addressLocality", "addressRegion", "addressCountry")
            ]
            joined = ", ".join(p for p in chunk if p)
            if joined:
                parts.append(joined)
    if parts:
        return " | ".join(dict.fromkeys(parts))

    return clean_text(fallback)


# --- 3d. Kỹ năng thô (Phase 1 — KHÔNG chuẩn hóa) -----------------------

# Giữ nguyên bộ pattern của bản ITviec để hai nguồn dữ liệu so sánh
# được với nhau ở Phase 2, bổ sung thêm một số công cụ thiên về
# Security / DevOps / Mobile vốn xuất hiện nhiều trên LinkedIn.
RAW_SKILL_PATTERNS = [
    # --- Ngôn ngữ lập trình ---
    r"\bTypeScript\b", r"\bJavaScript\b", r"\bNode\.js\b",
    r"\bObjective-C\b", r"\bC\+\+\b", r"\bC#\b", r"\b\.NET\b",
    r"\bJava\b", r"\bKotlin\b", r"\bScala\b", r"\bGroovy\b",
    r"\bPython\b", r"\bGo(lang)?\b", r"\bRust\b", r"\bRuby\b", r"\bPHP\b",
    r"\bSwift\b", r"\bDart\b", r"\bBash\b", r"\bPowerShell\b",

    # --- Backend framework ---
    r"\bSpring Cloud\b", r"\bSpring Boot\b", r"\bSpring\b",
    r"\bRuby on Rails\b", r"\bASP\.NET( Core)?\b",
    r"\bDjango\b", r"\bFlask\b", r"\bFastAPI\b",
    r"\bExpress(\.js)?\b", r"\bNestJS\b",
    r"\bLaravel\b", r"\bSymfony\b", r"\bGin\b", r"\bEcho\b",

    # --- Frontend framework ---
    r"\bReact Native\b", r"\bNext\.js\b", r"\bNuxt(\.js)?\b", r"\bReact\b",
    r"\bVue\b", r"\bAngular\b", r"\bSvelte\b", r"\bRemix\b",
    r"\bTailwind( ?CSS)?\b", r"\bBootstrap\b", r"\bRedux\b",
    r"\bHTML5?\b", r"\bCSS3?\b", r"\bSASS\b", r"\bSCSS\b", r"\bWebpack\b",

    # --- Mobile ---
    r"\bJetpack Compose\b", r"\bSwiftUI\b", r"\bFlutter\b",
    r"\bAndroid\b", r"\biOS\b", r"\bXcode\b", r"\bKMM\b", r"\bXamarin\b",

    # --- CSDL / Database ---
    r"\bPostgre\s*SQL\b", r"\bPostgres\b",
    r"\bSQL\s*Server\b", r"\bMariaDB\b",
    r"\bMySQL\b", r"\bOracle\b", r"\bSQLite\b", r"\bMS\s*SQL\b", r"\bT-SQL\b", r"\bSQL\b",
    r"\bMongoDB\b", r"\bCassandra\b", r"\bDynamoDB\b", r"\bNoSQL\b",
    r"\bElasticsearch\b", r"\bOpenSearch\b", r"\bRedis\b",
    r"\bClickHouse\b", r"\bSnowflake\b", r"\bBigQuery\b", r"\bNeo4j\b",

    # --- ORM / Data access ---
    r"\bSQLAlchemy\b", r"\bHibernate\b", r"\bMyBatis\b",
    r"\bjOOQ\b", r"\bJPA\b", r"\bPrisma\b", r"\bTypeORM\b", r"\bSequelize\b",

    # --- Kiến trúc / Architecture ---
    r"\bEvent[- ]?Driven\b", r"\bSaga Pattern\b", r"\bMessage Queue\b",
    r"\bMicroservices\b", r"\bMonolith\b", r"\bServerless\b",
    r"\bDDD\b", r"\bCQRS\b", r"\bREST API\b", r"\bGraphQL\b",
    r"\bgRPC\b", r"\bWebSocket\b", r"\bSOAP\b",
    r"\bRabbitMQ\b", r"\bActiveMQ\b", r"\bKafka\b", r"\bPub/?Sub\b",
    r"\bTOGAF\b", r"\bC4 Model\b", r"\bUML\b",

    # --- Cloud / Hạ tầng ---
    r"\bGoogle Cloud\b", r"\bAlibaba Cloud\b", r"\bAWS\b", r"\bAzure\b", r"\bGCP\b",
    r"\bFirebase\b", r"\bSupabase\b", r"\bHeroku\b", r"\bVercel\b", r"\bNetlify\b",
    r"\bLambda\b", r"\bEC2\b", r"\bS3\b", r"\bECS\b", r"\bEKS\b",

    # --- DevOps / CI-CD ---
    r"\bGitHub Actions\b", r"\bGitLab CI\b", r"\bCircleCI\b",
    r"\bCI/CD\b", r"\bKubernetes\b", r"\bK8s\b", r"\bDocker\b",
    r"\bTerraform\b", r"\bAnsible\b", r"\bJenkins\b", r"\bPulumi\b",
    r"\bArgoCD\b", r"\bHelm\b", r"\bNginx\b", r"\bApache\b",
    r"\bPrometheus\b", r"\bGrafana\b", r"\bDatadog\b", r"\bELK\b",
    r"\bOpenTelemetry\b", r"\bIstio\b", r"\bVault\b",

    # --- Version control / Công cụ ---
    r"\bGitHub\b", r"\bGitLab\b", r"\bBitbucket\b", r"\bGit\b",
    r"\bJira\b", r"\bConfluence\b", r"\bPostman\b", r"\bSwagger\b", r"\bOpenAPI\b",

    # --- Testing ---
    r"\bPlaywright\b", r"\bSelenium\b", r"\bCypress\b",
    r"\bJUnit\b", r"\bMockito\b", r"\bPytest\b", r"\bJest\b", r"\bTestNG\b", r"\bK6\b",

    # --- Build tool ---
    r"\bGradle\b", r"\bMaven\b", r"\bVite\b",
    r"\bnpm\b", r"\byarn\b", r"\bpnpm\b",

    # --- AI / Dev tools ---
    r"\bClaude Code\b", r"\bClaude\b", r"\bCursor\b", r"\bCopilot\b",
    r"\bChatGPT\b", r"\bGemini\b", r"\bWindsurf\b",

    # --- Bảo mật / Security ---
    r"\bOAuth2?\b", r"\bKeycloak\b", r"\bJWT\b", r"\bSSO\b", r"\bSAML\b", r"\bOKTA\b",
    r"\bSIEM\b", r"\bSOC\b", r"\bIDS\b", r"\bIPS\b", r"\bWAF\b", r"\bDLP\b",
    r"\bSplunk\b", r"\bQRadar\b", r"\bWazuh\b", r"\bSnort\b",
    r"\bBurp Suite\b", r"\bMetasploit\b", r"\bNmap\b", r"\bWireshark\b",
    r"\bOWASP\b", r"\bPenetration Testing\b", r"\bPentest\b",
    r"\bISO\s?27001\b", r"\bPCI[- ]?DSS\b", r"\bNIST\b", r"\bSOC\s?2\b",
    r"\bCISSP\b", r"\bCEH\b", r"\bOSCP\b", r"\bCISM\b", r"\bCompTIA\b",
    r"\bSAST\b", r"\bDAST\b", r"\bDevSecOps\b", r"\bZero Trust\b",

    # --- Big Data / Data Engineering ---
    r"\bAirflow\b", r"\bHadoop\b", r"\bSpark\b", r"\bFlink\b", r"\bDbt\b", r"\bETL\b",

    # --- Design / Product / Collaboration tools ---
    r"\bFigma\b", r"\bSketch\b", r"\bAdobe XD\b", r"\bZeplin\b",
    r"\bInVision\b", r"\bMiro\b", r"\bCanva\b",
    r"\bNotion\b", r"\bTrello\b", r"\bAsana\b", r"\bClickUp\b",
    r"\bSlack\b", r"\bMicrosoft Teams\b",

    # --- Soft skill / Chứng chỉ ngôn ngữ ---
    r"\bTOEIC\b", r"\bIELTS\b", r"\bTOEFL\b",
    r"\bproblem[- ]solving\b", r"\bteamwork\b",
    r"\bcommunication skills?\b", r"\b(giao tiếp|tư duy phản biện)\b",
    r"\btime management\b", r"\bcritical thinking\b",
    r"\bleadership\b", r"\badaptability\b",

    # --- Data / ML / AI ---
    r"\bPyTorch\b", r"\bTensorFlow\b", r"\bKeras\b", r"\bscikit-learn\b",
    r"\bPandas\b", r"\bNumPy\b", r"\bPySpark\b", r"\bLangChain\b",
    r"\bLLM\b", r"\bRAG\b", r"\bHugging ?Face\b", r"\bOpenCV\b",
    r"\bMLflow\b", r"\bKubeflow\b", r"\bDatabricks\b", r"\bRedshift\b",
    r"\bPower ?BI\b", r"\bTableau\b", r"\bLooker\b", r"\bExcel\b",
    r"\bNLP\b", r"\bMachine Learning\b", r"\bDeep Learning\b",
    r"\bR\b(?=[,;/ ])",  # cẩn thận: dễ khớp nhầm

    # --- BA / PM ---
    r"\bAgile\b", r"\bScrum\b", r"\bKanban\b", r"\bBRD\b", r"\bSRS\b",
    r"\bUser Stories\b", r"\bBPMN\b", r"\bWireframe\b", r"\bStakeholder\b",

    # --- QA / Testing ---
    r"\bAppium\b", r"\bJMeter\b", r"\bRobot Framework\b", r"\bTestRail\b",
    r"\bManual Testing\b", r"\bAutomation Testing\b", r"\bAPI Testing\b",
    r"\bPerformance Testing\b", r"\bSoapUI\b", r"\bCucumber\b", r"\bBDD\b",
]


def _scan_skills_in_text(text: str) -> list[str]:
    """Quét `text` bằng RAW_SKILL_PATTERNS; trả danh sách kỹ năng không
    trùng (không phân biệt hoa/thường) nhưng giữ NGUYÊN VĂN cách viết
    hoa/thường xuất hiện trong JD."""
    found: list[str] = []
    if not text:
        return found
    for pattern in RAW_SKILL_PATTERNS:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            exact_word = match.group(0)
            if exact_word.casefold() not in {f.casefold() for f in found}:
                found.append(exact_word)
    return found


def extract_skills_raw(
    schema: dict[str, Any],
    criteria: dict[str, str],
    requirements_raw: str,
    description_raw: str,
) -> list[str]:
    """Gom kỹ năng thô (chưa chuẩn hóa), khử trùng không phân biệt hoa/thường,
    theo thứ tự nguồn: JSON-LD `skills` -> ô 'Job function' -> quét
    Yêu cầu -> quét Mô tả. Trả list[str]."""
    combined: list[str] = []

    def _add_all(items):
        """Thêm từng mục vào `combined` (sau khi làm sạch), bỏ mục rỗng/trùng."""
        seen_lower = {s.casefold() for s in combined}
        for item in items:
            item = clean_text(str(item))
            if item and item.casefold() not in seen_lower:
                combined.append(item)
                seen_lower.add(item.casefold())

    # 1. JSON-LD Schema
    schema_skills = schema.get("skills")
    if schema_skills:
        if isinstance(schema_skills, list):
            _add_all(str(s) for s in schema_skills if str(s).strip())
        elif isinstance(schema_skills, str):
            _add_all(s for s in re.split(r"[,;|]", schema_skills) if s.strip())

    # 2. Ô "Job function" trong job criteria của LinkedIn
    function = criteria.get("job function", "")
    if function:
        _add_all(s for s in re.split(r"[,;|]", function) if s.strip())

    # 3. Quét trong Yêu cầu + Mô tả bằng RAW_SKILL_PATTERNS
    _add_all(_scan_skills_in_text(requirements_raw))
    _add_all(_scan_skills_in_text(description_raw))

    return combined


# --- 3e. Crawl trọn một job --------------------------------------------

def crawl_job(
    card: dict[str, str],
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Tải trang chi tiết của một job (theo `card`) và bóc tách thành một
    dòng dữ liệu thô (dict theo FIELDNAMES, chưa có `error`/
    `expertise_category`). Có thể ném RateLimited hoặc lỗi mạng/HTTP."""
    session = session or make_session()
    job_id = card["job_id"]

    html = fetch_html(build_detail_url(job_id), session)
    soup = BeautifulSoup(html, "html.parser")
    schema = find_job_posting_json(soup)
    criteria = job_criteria(soup)

    title = clean_text(str(schema.get("title", ""))) or card.get("job_title", "")
    if not title:
        heading = soup.select_one("h1, h2.top-card-layout__title")
        if heading:
            title = clean_text(heading.get_text(" ", strip=True))

    organization = schema.get("hiringOrganization", {})
    company = (
        clean_text(str(organization.get("name", "")))
        if isinstance(organization, dict)
        else ""
    )
    if not company:
        node = soup.select_one("a.topcard__org-name-link, .topcard__flavor")
        if node:
            company = clean_text(node.get_text(" ", strip=True))
    if not company:
        company = card.get("company_name", "")

    full_text = extract_full_description(soup)
    description_raw, requirements_raw = split_description_requirements(full_text)

    skills_raw = extract_skills_raw(schema, criteria, requirements_raw, description_raw)

    # updated_at: ưu tiên <time datetime> ở thẻ job (đáng tin nhất cho
    # khách), dự phòng bằng datePosted trong JSON-LD.
    updated_at = card.get("updated_at", "") or clean_text(
        str(schema.get("datePosted", ""))
    )

    return {
        "job_id": f"{SOURCE_ID}_{job_id}",
        "source_id": SOURCE_ID,
        "job_title": title,
        "company_name": company,
        "level": extract_level(criteria, title),
        "salary_raw": extract_salary(soup, schema, full_text),
        "experience_raw": extract_experience(full_text, schema),
        "updated_at": updated_at,
        "deadline": clean_text(str(schema.get("validThrough", ""))),
        "location": extract_location(soup, schema, card.get("location", "")),
        "job_url": card.get("job_url") or canonical_job_url(job_id),
        "description_raw": description_raw,
        "requirements_raw": requirements_raw,
        "skills_raw": skills_raw,
        "crawled_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def crawl_one_job_safe(
    card: dict[str, str],
    session: requests.Session,
    category: str = "",
) -> dict[str, Any]:
    """Bọc crawl_job: lỗi thường -> trả dòng 'lỗi' (các trường rỗng, `error`
    ghi nội dung lỗi) để vẫn lưu và thử lại sau bằng --retry-errors. RateLimited
    KHÔNG bị nuốt mà ném tiếp để dừng cả phiên. Luôn gán `expertise_category`
    = `category` (nhãn lần gặp đầu)."""
    try:
        result = crawl_job(card, session)
        result["error"] = ""
        print(f"  ✓ {result['job_title']}", file=sys.stderr)
    except RateLimited:
        raise
    except Exception as error:
        print(f"  ✗ ERROR: {error}", file=sys.stderr)
        result = {
            "job_id": f"{SOURCE_ID}_{card.get('job_id', '')}",
            "source_id": SOURCE_ID,
            "job_title": card.get("job_title", ""),
            "company_name": card.get("company_name", ""),
            "level": "", "salary_raw": "", "experience_raw": "",
            "updated_at": card.get("updated_at", ""), "deadline": "",
            "location": card.get("location", ""),
            "job_url": card.get("job_url", ""),
            "description_raw": "", "requirements_raw": "",
            "skills_raw": [], "error": str(error),
            "crawled_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    result["expertise_category"] = category
    return result


# ============================================================
# PHASE 4 — STORAGE, DEDUP, REPORT & ORCHESTRATION
#           (LƯU TRỮ, KHỬ TRÙNG, BÁO CÁO & ĐIỀU PHỐI THEO DOMAIN)
# ============================================================

def _merge_pipe(existing: str, new_items) -> str:
    """Gộp chuỗi 'a | b' với các phần tử mới, không trùng, giữ thứ tự.
    Trả chuỗi dạng 'a | b | c'."""
    items = [x.strip() for x in str(existing or "").split("|") if x.strip()]
    for item in new_items:
        item = str(item).strip()
        if item and item not in items:
            items.append(item)
    return " | ".join(items)


def dedupe_rows_by_url(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Khử trùng: mỗi job (theo ID số, xem job_key) chỉ còn 1 dòng. Quy tắc:
    - Giữ dòng xuất hiện TRƯỚC, trừ khi dòng đó lỗi mà dòng sau không lỗi.
    - expertise_category luôn là của lần gặp đầu.
    - matched_domains / matched_keywords được gộp từ mọi lần gặp.
    Dòng không xác định được khóa thì giữ nguyên."""
    out: list[dict[str, Any]] = []
    pos_by_key: dict[str, int] = {}
    for row in rows:
        key = job_key(row.get("job_url", ""), row.get("job_id", ""))
        if not key:
            out.append(row)
            continue
        if key not in pos_by_key:
            pos_by_key[key] = len(out)
            out.append(row)
            continue
        i = pos_by_key[key]
        old = out[i]
        winner = row if (old.get("error") and not row.get("error")) else old
        winner["expertise_category"] = (
            old.get("expertise_category") or winner.get("expertise_category", "")
        )
        for col in ("matched_domains", "matched_keywords"):
            winner[col] = _merge_pipe(old.get(col, ""), str(row.get(col, "")).split("|"))
        out[i] = winner
    return out


def load_existing_results(output: Path) -> list[dict[str, Any]]:
    """Đọc CSV đã crawl trước đó (cho --append) và khử trùng theo job. CSV cũ
    chưa có cột matched_domains thì điền từ expertise_category. Trả [] nếu
    file chưa tồn tại."""
    if not output.exists():
        return []
    with output.open("r", newline="", encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    for row in rows:  # CSV cũ chưa có cột mới -> điền từ nhãn thu thập ban đầu
        if not row.get("matched_domains"):
            row["matched_domains"] = row.get("expertise_category", "")
    return dedupe_rows_by_url(rows)


def save_results(data: list[dict[str, Any]], output: Path) -> None:
    """Ghi toàn bộ `data` ra CSV (utf-8-sig, theo FIELDNAMES, cột thừa bị bỏ).
    Tạo thư mục cha nếu cần, ghi đè file; `skills_raw` dạng list được nối
    bằng ' | '."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        for record in data:
            row = record.copy()
            if isinstance(row.get("skills_raw"), list):
                row["skills_raw"] = " | ".join(row["skills_raw"])
            writer.writerow(row)


def new_stats() -> dict[str, int]:
    """Tạo bộ đếm thống kê rỗng cho một domain (mọi giá trị bằng 0)."""
    return {
        "pages": 0, "cards_seen": 0, "cards_without_id": 0,
        "too_new": 0, "too_old": 0, "in_range": 0, "date_unknown": 0,
        "suspect_pages": 0, "crawl_errors": 0, "date_estimated": 0, "stopped_early": 0,
    }


def assert_no_duplicate_urls(results: list[dict[str, Any]]) -> int:
    """Kiểm tra trùng job theo job_key (không phải theo chuỗi URL). In cảnh
    báo ra stderr nếu có; trả số dòng trùng (0 là đạt)."""
    keys = [job_key(r.get("job_url", ""), r.get("job_id", "")) for r in results]
    keys = [k for k in keys if k]
    dup = len(keys) - len(set(keys))
    if dup:
        print(f"[LỖI DỮ LIỆU] {dup} dòng trùng job trong kết quả!", file=sys.stderr)
    return dup


def write_run_report(
    output: Path,
    per_domain: dict[str, dict[str, int]],
    coverage: dict[str, Any],
    args_repr: str,
) -> None:
    """Ghi báo cáo lần chạy (thời điểm, tham số, khoảng ngày yêu cầu/truy cập
    được, % phủ, thống kê từng domain) ra `<output>.report.json`."""
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "args": args_repr,
        "requested_window": [str(d) for d in coverage["requested"]],
        "reachable_window": (
            [str(d) for d in coverage["reachable_window"]]
            if coverage["reachable_window"] else None
        ),
        "coverage_pct": coverage["coverage_pct"],
        "future_days": coverage.get("future_days", 0),
        "per_domain": per_domain,
    }
    path = output.with_suffix(".report.json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[INFO] Báo cáo chạy: {path}", file=sys.stderr)


def crawl_by_expertise(
    expertise_map: dict[str, list[str]],
    output: Path,
    *,
    location: str,
    geo_id: str,
    max_pages: int | None = None,
    limit: int | None = None,
    delay: float = 4.0,
    date_from: date | None = None,
    date_to: date | None = None,
    append: bool = False,
    retry_errors: bool = False,
    coverage: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Điều phối cả phiên crawl, lần lượt từng domain:
    (1) thu thập thẻ job (collect_domain_cards), (2) tải chi tiết từng job mới,
    gộp nhãn cho job đã có, lọc ngày, lưu CSV sau MỖI job, (3) khử trùng theo
    job_key, ghi `.report.json` (nếu có `coverage`).

    Bị LinkedIn chặn (RateLimited) -> dừng sạch sẽ, vẫn lưu phần đã crawl.
    Tác dụng phụ: ghi CSV + report, in tiến trình ra stderr.
    Luôn trả về danh sách `results` (kể cả khi dừng sớm)."""
    session = make_session()
    f_tpr = derive_f_tpr(date_from, date_to)

    # Với --append: nạp dữ liệu cũ (đã khử trùng) rồi lập chỉ mục job_key -> vị trí
    results: list[dict[str, Any]] = load_existing_results(output) if append else []
    index_by_id: dict[str, int] = {}
    for i, r in enumerate(results):
        k = job_key(r.get("job_url", ""), r.get("job_id", ""))
        if k:
            index_by_id[k] = i
    # ID đã tải nhưng ngoài khoảng ngày -> không tải lại trong lần chạy này
    rejected: set[str] = set()

    if append:
        n_err = sum(1 for r in results if r.get("error"))
        print(
            f"[INFO] --append: nạp {len(results)} bản ghi ({n_err} lỗi). "
            + ("Sẽ crawl lại job lỗi." if retry_errors
               else "Job lỗi bị bỏ qua (dùng --retry-errors để thử lại)."),
            file=sys.stderr,
        )

    def is_known(url: str) -> bool:
        """True nếu job đã có (hoặc đã bị loại do ngoài khoảng ngày) nên KHÔNG
        cần crawl lại; job lỗi vẫn được crawl lại khi bật --retry-errors."""
        k = job_key(url)
        if k in rejected:
            return True
        i = index_by_id.get(k)
        if i is None:
            return False
        return not (retry_errors and results[i].get("error"))

    skipped_out_of_range = 0
    stopped = False
    per_domain: dict[str, dict[str, int]] = {}

    for domain, keywords in expertise_map.items():
        if stopped:
            break

        print(f"\n{'=' * 60}\nDOMAIN: {domain}\n{'=' * 60}", file=sys.stderr)
        stats = per_domain.setdefault(domain, new_stats())

        # 1. Thu thập thẻ job: duyệt luân phiên các từ khóa, limit tính cho CẢ domain
        try:
            domain_cards = collect_domain_cards(
                keywords, session,
                location=location, geo_id=geo_id, f_tpr=f_tpr,
                max_pages=max_pages, limit=limit, delay=delay,
                date_from=date_from, date_to=date_to,
                is_known=is_known, stats=stats,
            )
        except RateLimited as error:
            print(
                f"\n[DỪNG] Bị LinkedIn chặn khi tìm kiếm: {error}\n"
                "Đợi vài giờ rồi chạy lại với --append.",
                file=sys.stderr,
            )
            stopped = True
            break

        n_new = sum(1 for x in domain_cards if not is_known(x["job_url"]))
        print(
            f"[{domain}] {len(domain_cards)} thẻ: {n_new} job mới cần tải, "
            f"{len(domain_cards) - n_new} đã có (chỉ gộp nhãn).",
            file=sys.stderr,
        )

        # 2. Tải chi tiết từng job
        for index, card in enumerate(domain_cards, start=1):
            url = card["job_url"]
            kws = sorted(card["matched_keywords"])
            key = job_key(url)  # khóa chống trùng: ID số của LinkedIn, không so chuỗi URL
            pos = index_by_id.get(key)

            if is_known(url):
                # Đã có: không crawl lại, chỉ bổ sung domain/từ khóa khớp thêm
                if pos is not None:
                    row = results[pos]
                    row["matched_domains"] = _merge_pipe(row.get("matched_domains", ""), [domain])
                    row["matched_keywords"] = _merge_pipe(row.get("matched_keywords", ""), kws)
                continue

            print(f"[{domain} {index}/{len(domain_cards)}] {url}", file=sys.stderr)
            try:
                result = crawl_one_job_safe(card, session, category=domain)
            except RateLimited as error:
                print(
                    f"\n[DỪNG] Bị LinkedIn chặn: {error}\n"
                    "Dữ liệu đã crawl vẫn được giữ. Đợi vài giờ rồi chạy lại "
                    "với --append.",
                    file=sys.stderr,
                )
                stopped = True
                break

            if result.get("error"):
                stats["crawl_errors"] += 1

            if pos is not None:
                # Đang thử lại job lỗi: GIỮ expertise_category của lần gặp đầu,
                # gộp thêm domain/từ khóa mới
                old = results[pos]
                result["expertise_category"] = old.get("expertise_category") or domain
                result["matched_domains"] = _merge_pipe(old.get("matched_domains", ""), [domain])
                result["matched_keywords"] = _merge_pipe(old.get("matched_keywords", ""), kws)
            else:
                # Lần gặp đầu: expertise_category = domain hiện tại (đã gán trong
                # crawl_one_job_safe), các lần gặp sau chỉ gộp nhãn matched_*
                result["matched_domains"] = domain
                result["matched_keywords"] = " | ".join(kws)

            if not is_within_date_range(result.get("updated_at", ""), date_from, date_to):
                # Ngày chính xác (từ trang chi tiết) nằm ngoài khoảng lọc: không
                # lưu, nhớ vào `rejected` để không tải lại trong lần chạy này
                skipped_out_of_range += 1
                rejected.add(key)
                print(
                    f"  (bỏ qua, ngoài khoảng ngày lọc: {result.get('updated_at')!r})",
                    file=sys.stderr,
                )
            else:
                if pos is None:
                    results.append(result)
                    index_by_id[key] = len(results) - 1
                else:
                    results[pos] = result   # thay đúng dòng lỗi cũ, không tạo dòng trùng
                save_results(results, output)   # lưu tăng dần sau mỗi job để không mất dữ liệu

            if index < len(domain_cards):
                time.sleep(delay + random.uniform(0, 1.5))
        save_results(results, output)   # chốt lưu sau mỗi domain

    # 3. Kết thúc: lưu lần cuối, kiểm tra trùng theo job_key, ghi báo cáo
    save_results(results, output)
    assert_no_duplicate_urls(results)
    if coverage is not None:
        write_run_report(output, per_domain, coverage, " ".join(sys.argv[1:]))
    return results


# ============================================================
# PHASE 5 — CLI & MAIN ENTRYPOINT (ĐIỂM VÀO CHƯƠNG TRÌNH)
# ============================================================

def main() -> None:
    """Điểm vào: đọc tham số CLI, kiểm tra ngày/phạm vi LinkedIn còn index,
    chọn domain cần crawl rồi gọi crawl_by_expertise và in tổng kết.
    Thoát với mã 1 nếu tham số sai, mã 2 nếu khoảng ngày ngoài phạm vi mà
    không có --force."""
    parser = argparse.ArgumentParser(
        description="Crawl Raw Job Data từ LinkedIn",
        epilog=(
            'Ví dụ: python crawllinkedin.py --expertise "Frontend,DevOps/SRE" '
            "--from-date 17/09/2026 --to-date 30/09/2026 --limit 150 --append"
        ),
    )
    parser.add_argument(
        "-o", "--output", type=Path, default=Path("raw_jobs_linkedin.csv"),
        help="Output CSV Path",
    )
    parser.add_argument("--max-pages", type=int, help="Số trang tối đa mỗi từ khóa")
    parser.add_argument(
        "--limit", type=int,
        help="Số job tối đa. Khi dùng --expertise, limit áp dụng RIÊNG cho từng domain.",
    )
    parser.add_argument(
        "--delay", type=float, default=4.0,
        help="Delay giữa các request (giây). LinkedIn chặn mạnh, đừng để dưới 3.0.",
    )
    parser.add_argument(
        "--location", default=DEFAULT_LOCATION,
        help=f"Địa điểm tìm kiếm (mặc định: {DEFAULT_LOCATION})",
    )
    parser.add_argument(
        "--geo-id", default=DEFAULT_GEO_ID,
        help=(
            f"geoId của LinkedIn cho địa điểm (mặc định {DEFAULT_GEO_ID} = Vietnam). "
            "Lấy geoId bằng cách tìm job trên trình duyệt rồi đọc tham số geoId "
            "trên thanh địa chỉ. Truyền chuỗi rỗng để bỏ qua."
        ),
    )
    parser.add_argument(
        "--expertise", nargs="?", const="all", default="all",
        help=(
            "Chọn domain cần crawl. Dùng '--expertise' không kèm giá trị "
            "(hoặc 'all') để crawl HẾT. Muốn chọn NHIỀU domain, PHẢI để "
            "trong MỘT chuỗi có ngoặc kép, cách nhau bằng dấu PHẨY — không "
            'phải dấu cách, vd: --expertise "Frontend,Mobile". '
            f"Danh sách domain: {', '.join(EXPERTISE_QUERIES)}."
        ),
    )
    parser.add_argument(
        "--from-date", type=str, default=None,
        help=(
            "Chỉ giữ job có ngày đăng >= ngày này, định dạng DD/MM/YYYY "
            "(vd 01/07/2026). Script tự chốt f_TPR vào mốc chính thức gần "
            "nhất của LinkedIn (24h/tuần/tháng); quá 30 ngày trước hôm nay "
            "thì gần như không lấy lại được job cũ, kể cả với cờ này."
        ),
    )
    parser.add_argument(
        "--to-date", type=str, default=None,
        help="Chỉ giữ job có ngày đăng <= ngày này, định dạng DD/MM/YYYY (vd 30/09/2026)",
    )
    parser.add_argument(
        "--append", action="store_true",
        help=(
            "Nối kết quả vào file CSV đã có ở --output thay vì ghi đè. Tự động "
            "bỏ qua (không crawl lại, không ghi trùng) các job đã có sẵn dựa "
            "theo job_url — dùng để chạy tiếp vào những ngày sau."
        ),
    )
    parser.add_argument(
        "--retry-errors", action="store_true",
        help="Với --append: crawl lại các job đang có lỗi và thay thế dòng lỗi cũ.",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Vẫn chạy khi khoảng ngày nằm ngoài phạm vi LinkedIn còn index.",
    )

    args = parser.parse_args()

    def _parse_cli_date(value: str | None, flag_name: str) -> date | None:
        """Đổi chuỗi DD/MM/YYYY thành date (None nếu không truyền); sai định
        dạng thì in lỗi và thoát với mã 1."""
        if value is None:
            return None
        try:
            return datetime.strptime(value, "%d/%m/%Y").date()
        except ValueError:
            print(
                f"[ERROR] {flag_name} phải theo định dạng DD/MM/YYYY, "
                f"nhận được: {value!r}",
                file=sys.stderr,
            )
            sys.exit(1)

    date_from = _parse_cli_date(args.from_date, "--from-date")
    date_to = _parse_cli_date(args.to_date, "--to-date")

    if date_from and date_to and date_from > date_to:
        print("[ERROR] --from-date phải nhỏ hơn hoặc bằng --to-date", file=sys.stderr)
        sys.exit(1)

    coverage = assess_coverage(date_from, date_to)
    if coverage["reachable_window"] is None and not args.force:
        print("Dừng. Thêm --force nếu vẫn muốn chạy.", file=sys.stderr)
        sys.exit(2)

    if args.delay < 2.0:
        print(
            f"[CẢNH BÁO] --delay {args.delay}s quá thấp cho LinkedIn, rất dễ bị "
            "chặn IP. Khuyến nghị >= 3.0.",
            file=sys.stderr,
        )

    # Chọn domain: 'all' hoặc danh sách tên/alias cách nhau bằng dấu phẩy
    if args.expertise.strip().lower() == "all":
        expertise_map = EXPERTISE_QUERIES
    else:
        selected = [d.strip() for d in args.expertise.split(",") if d.strip()]
        expertise_map = {}
        for token in selected:
            key = resolve_domain_key(token)
            if key is None:
                print(
                    f"[WARNING] Domain '{token}' không nhận diện được, bỏ qua. "
                    f"Domain hỗ trợ: {list(EXPERTISE_QUERIES)}",
                    file=sys.stderr,
                )
                continue
            expertise_map[key] = EXPERTISE_QUERIES[key]

        if not expertise_map:
            print(
                "Không có domain hợp lệ nào được chọn. "
                f"Domain hỗ trợ: {list(EXPERTISE_QUERIES)}",
                file=sys.stderr,
            )
            sys.exit(1)

    results = crawl_by_expertise(
        expertise_map,
        args.output,
        location=args.location,
        geo_id=args.geo_id,
        max_pages=args.max_pages,
        limit=args.limit,
        delay=args.delay,
        date_from=date_from,
        date_to=date_to,
        append=args.append,
        retry_errors=args.retry_errors,
        coverage=coverage,
    )

    errors = sum(bool(item.get("error")) for item in results)
    print(
        f"\nHoàn tất: {len(results)} jobs trên {len(expertise_map)} domain, "
        f"{errors} lỗi."
    )
    print(f"File lưu tại: {args.output.resolve()}")


if __name__ == "__main__":
    main()

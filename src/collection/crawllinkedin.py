"""
LinkedIn (LNK).
Cách chạy:
    python src/collection/crawllinkedin.py --authorized-access --expertise "Backend" --max-pages 5 --delay 4 --from-date 20/11/2026  --to-date 04/12/2026 --append
Trong đó:
    --authorized-access: dùng cookie đã đăng nhập LinkedIn để truy cập nhiều hơn (không có thì bỏ)
    --expertise: tên domain (nhóm nghề) hoặc từ khóa tìm kiếm, có thể dùng alias (xem DOMAIN_ALIASES)
    --max-pages: số trang tối đa mỗi từ khóa (mỗi trang ~25 job)
    --delay: thời gian chờ giữa các request (giây)
    --from-date và --to-date: ngày tháng theo định dạng dd/mm/yyyy, lọc job theo "Date posted"
    --append: thêm dữ liệu vào file CSV nếu đã tồn tại, nếu không có thì sẽ ghi đè
    Kết quả được lưu mặc định ở data/raw/linkedin.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Callable
from urllib.parse import urlencode, urlparse
import hashlib
import requests
from bs4 import BeautifulSoup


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
# Các mốc lọc "Date posted" trên giao diện, không phải thời hạn lưu tin.
TPR_PRESETS: list[tuple[int, str]] = [
    (1, "r86400"),      # Past 24 hours
    (7, "r604800"),     # Past week
    (30, "r2592000"),   # Past month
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

HASH_ID_LEN = 16  # 16 ký tự hex = 64 bit
def make_job_id(linkedin_id: str) -> str:
    """Tạo job_id ổn định từ ID số LinkedIn: LNK_<hash>.
    Cùng một job luôn cho cùng một job_id giữa các lần chạy."""
    if not linkedin_id:
        return ""
    digest = hashlib.sha256(f"{SOURCE_ID}:{linkedin_id}".encode("utf-8")).hexdigest()
    return f"{SOURCE_ID}_{digest[:HASH_ID_LEN]}"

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

LEGACY_ID_RE = re.compile(rf"^{SOURCE_ID}_(\d{{8,}})$")
def job_key(job_url: str = "", job_id: str = "") -> str:
    """Khóa duy nhất = ID số LinkedIn, lấy từ URL. Chỉ dự phòng bằng job_id
    khi nó là định dạng cũ LNK_<số>; job_id dạng hash KHÔNG chứa ID số."""
    key = extract_job_id(job_url)
    if key:
        return key
    match = LEGACY_ID_RE.match(job_id or "")
    return match.group(1) if match else ""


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
    """LinkedIn giới hạn số request. Dừng phiên."""


class AccessDenied(RateLimited):
    """LinkedIn từ chối truy cập hoặc yêu cầu xác thực. Cũng phải dừng phiên."""


class UnexpectedPage(Exception):
    """Phản hồi HTTP không có cấu trúc HTML hoặc dữ liệu job cần thiết."""


class CrawlSession(requests.Session):
    """Giữ khoảng cách tối thiểu giữa mọi request, kể cả khi đổi phase."""

    def __init__(self, delay: float):
        super().__init__()
        self.delay = delay
        self.next_request = 0.0

    def get(self, url, **kwargs):
        wait = self.next_request - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            return super().get(url, **kwargs)
        finally:
            self.next_request = time.monotonic() + self.delay


def make_session(delay: float = 4.0) -> requests.Session:
    """Tạo session với định danh cố định, dùng chung cho tìm kiếm và chi tiết."""
    session = CrawlSession(delay)
    session.headers.update({
        "User-Agent": "Onegai-JobResearch/1.0",
        "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
        "Accept": "text/html,application/xhtml+xml",
    })
    return session


def fetch_html(url: str, session: requests.Session) -> str:
    """Đọc HTML và ghi chẩn đoán HTTP. Dừng ngay khi bị giới hạn truy cập."""
    try:
        response = session.get(url, timeout=30, allow_redirects=False)
    except requests.RequestException as error:
        print(f"  [MẠNG] {type(error).__name__}: {url}: {error}", file=sys.stderr)
        raise

    status = response.status_code
    location = response.headers.get("Location", "")
    media_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
    retry_after = response.headers.get("Retry-After", "")
    print(
        f"  [HTTP] {status} {url} type={media_type or '-'} "
        f"bytes={len(response.content)} redirect={urlparse(location).path or '-'} "
        f"retry_after={retry_after or '-'}",
        file=sys.stderr,
    )
    access_path = urlparse(location).path.lower().split("/")
    auth_redirect = any(
        part in {"authwall", "login", "signin", "sign-in", "signup", "checkpoint", "challenge"}
        for part in access_path
    )
    if status == 429:
        raise RateLimited(f"HTTP 429, Retry-After={retry_after or '-'}: {url}")
    if status in (401, 403, 999) or (300 <= status < 400 and auth_redirect):
        raise AccessDenied(f"HTTP {status}: {url}")
    response.raise_for_status()
    if not 200 <= status < 300:
        raise UnexpectedPage(f"HTTP {status}: chuyển hướng ngoài dự kiến: {url}")
    if media_type and media_type not in {"text/html", "application/xhtml+xml"}:
        raise UnexpectedPage(f"Content-Type ngoài dự kiến: {media_type}: {url}")
    return response.text


# Cụm thời gian tương đối: "2 weeks ago", "3 ngày trước", ...
_RELATIVE_TIME_RE = re.compile(
    r"\b(\d{1,4})\s*(minutes?|phút|hours?|giờ|days?|ngày|weeks?|tuần|months?|tháng)\b"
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

        if unit.startswith(("minute", "phút")):
            delta = timedelta(minutes=amount)
        elif unit.startswith(("hour", "giờ")):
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
    """Dùng mốc Date posted đủ rộng. Khoảng mở hoặc quá 30 ngày lọc cục bộ."""
    if date_from is None:
        return None
    days_needed = (date.today() - date_from).days + 2  # đệm biên ngày giữa máy và nguồn
    for max_days, f_tpr in TPR_PRESETS:
        if days_needed <= max_days:
            return f_tpr
    return None


def assess_coverage(date_from: date | None, date_to: date | None) -> dict[str, Any]:
    """Ghi phạm vi yêu cầu. Độ phủ của nguồn chỉ có thể xác định từ dữ liệu."""
    today = date.today()
    future_start = max(date_from or today, today + timedelta(days=1))
    future_days = max(0, ((date_to or today) - future_start).days + 1)
    if future_days:
        print(f"[CẢNH BÁO] Khoảng yêu cầu có {future_days} ngày trong tương lai.",
              file=sys.stderr)
    return {
        "requested": (date_from, date_to),
        "reachable_window": None,
        "coverage_pct": None,
        "future_days": future_days,
    }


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

    # Fragment có thể chứa card độc lập hoặc card nằm trong <li>.
    selector = ".base-card, .base-search-card, [data-entity-urn*='jobPosting:']"
    for node in soup.select(f"{selector}, li:has(a[href*='/jobs/view/']):not(:has({selector}))"):
        if node.find_parent(class_=("base-card", "base-search-card")) or node.find_parent(
            attrs={"data-entity-urn": re.compile(r"jobPosting:")}
        ):
            continue
        base = node
        link = node.select_one(
            "a.base-card__full-link, a.base-search-card__title-link, a[href*='/jobs/view/']"
        )
        if stats is not None:
            stats["card_slots"] = stats.get("card_slots", 0) + 1

        job_id = ""
        if base is not None:
            job_id = extract_job_id(str(base.get("data-entity-urn", "")))
        href = link.get("href", "") if link else ""
        if not job_id and "/jobs/view/" in urlparse(str(href)).path:
            job_id = extract_job_id(str(href))
        if not job_id:
            if stats is not None:
                stats["cards_without_id"] += 1
            continue

        title_node = node.select_one(".base-search-card__title, .job-card-list__title")
        if title_node is None and link:
            title_node = link.select_one(".sr-only") or link
        company_node = node.select_one(
            ".base-search-card__subtitle, .job-card-container__primary-description"
        )
        location_node = node.select_one(".job-search-card__location, .job-card-container__metadata-item")
        time_node = node.select_one("time, .job-search-card__listdate, .job-search-card__listdate--new")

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


def has_access_wall(soup: BeautifulSoup) -> bool:
    """Nhận diện form/trang xác thực bằng cấu trúc DOM."""
    if soup.select_one(
        "form[action*='/checkpoint/'], form[action*='/challenge/'], form#login, "
        "form[action*='login-submit'], form[action*='/uas/login'], "
        "main.authwall, #captcha-internal, iframe[src*='recaptcha']"
    ):
        return True
    heading = soup.select_one("title, main h1, h1")
    return bool(heading and heading.get_text(" ", strip=True).casefold() in {
        "sign in | linkedin", "linkedin login, sign in | linkedin", "authwall",
        "quick security check", "security verification", "verify your identity",
    })


def classify_search_page(html: str, cards: list[dict[str, str]], start: int) -> str:
    """Phân biệt thẻ hợp lệ, trang xác thực, hết kết quả, rỗng và HTML lạ."""
    if cards:
        return "ok"
    if not html.strip():
        return "empty"
    soup = BeautifulSoup(html, "html.parser")
    if has_access_wall(soup):
        return "access"
    if soup.select_one(".jobs-search-no-results, .no-results, .no-results__title"):
        return "end"
    results = soup.select_one(".jobs-search__results-list")
    if results is not None and not results.find(recursive=False):
        return "end"
    return "suspect"


def fetch_search_page(
    url: str,
    session: requests.Session,
    start: int,
    stats: dict[str, int],
) -> list[dict[str, str]] | None:
    """Tải một trang tìm kiếm. Phân loại HTML trước khi điều khiển phân trang."""
    html = fetch_html(url, session)
    stats["pages"] += 1
    cards = parse_job_cards(html, stats)
    kind = classify_search_page(html, cards, start)
    print(f"  [SEARCH] start={start} type={kind} cards={len(cards)}", file=sys.stderr)
    if kind == "ok":
        return cards
    if kind == "access":
        raise AccessDenied(f"Trang xác thực tại start={start}: {url}")
    if kind == "empty":
        stats["empty_pages"] += 1
    if kind == "end" or (kind == "empty" and start > 0):
        return None
    stats["suspect_pages"] += 1
    raise UnexpectedPage(f"HTML tìm kiếm {kind}, không có thẻ hợp lệ: {url}")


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
    on_progress: Callable[[list[dict[str, Any]]], None] | None = None,
) -> list[dict[str, Any]]:
    """Thu thập thẻ job của MỘT domain: duyệt LUÂN PHIÊN từng trang của mọi từ
    khóa, khử trùng theo job_id, gộp từ khóa khớp vào card["matched_keywords"]
    (set), lọc ngày và dừng khi đủ `limit` job MỚI của CẢ domain.

    Cập nhật `stats` (pages, cards_seen, too_old, too_new, in_range,
    date_unknown, date_estimated, stopped_early). Trả danh sách thẻ (gồm cả
    job đã biết để còn gộp nhãn). Báo các thẻ đã gom sau mỗi trang để lưu
    tiến độ. Lỗi truy cập/kết nối được ném lên cho caller xử lý."""
    state = {
        kw: {"start": 0, "page": 0, "done": False, "seen": set(), "page_ids": set()}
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

            previous_slots = stats["card_slots"]
            try:
                cards = fetch_search_page(url, session, st["start"], stats)
            except (requests.HTTPError, UnexpectedPage) as error:
                stats["search_errors"] += 1
                print(f"  [LỖI TÌM KIẾM] {kw}: {type(error).__name__}: {error}", file=sys.stderr)
                st["done"] = True
                continue

            if cards is None:  # hết kết quả thật
                st["done"] = True
                continue

            page_ids = frozenset(card["job_id"] for card in cards)
            if page_ids in st["page_ids"]:
                stats["repeated_pages"] += 1
                st["done"] = True
                print(f"  [PHÂN TRANG] '{kw}': phản hồi lặp tại start={st['start']}", file=sys.stderr)
                continue
            st["page_ids"].add(page_ids)

            for card in cards:
                jid = card["job_id"]
                if not jid or jid in st["seen"]:
                    continue
                st["seen"].add(jid)
                stats["cards_seen"] += 1

                posted = parse_posted_date(card["updated_at"])
                if posted is None:
                    stats["date_unknown"] += 1
                else:
                    # Ngày tương đối được kiểm tra lại từ trang chi tiết.
                    if is_estimated_date(card["updated_at"]):
                        stats["date_estimated"] += 1
                    elif date_from and posted < date_from:
                        stats["too_old"] += 1
                        continue
                    elif date_to and posted > date_to:
                        stats["too_new"] += 1
                        continue
                    else:
                        stats["in_range"] += 1
                if jid in by_id:
                    by_id[jid]["matched_keywords"].add(kw)
                    continue
                card["matched_keywords"] = {kw}
                by_id[jid] = card
                if not is_known(card["job_url"]):
                    new_count += 1

            st["start"] += max(len(cards), stats["card_slots"] - previous_slots)
            st["page"] += 1

            if on_progress is not None:
                on_progress(finish())
            if limit is not None and new_count >= limit:
                return finish()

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
            if not isinstance(candidate, dict):
                continue
            types = candidate.get("@type")
            if types == "JobPosting" or (isinstance(types, list) and "JobPosting" in types):
                return candidate
            graph = candidate.get("@graph")
            if isinstance(graph, list):
                candidates.extend(graph)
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
    """Lấy JD từ vùng mô tả hoặc JSON-LD JobPosting, giữ ngắt dòng."""
    container = soup.select_one(
        ".show-more-less-html__markup, .jobs-description__content, .jobs-box__html-content"
    ) or soup.select_one(".description__text, section.description")
    description = find_job_posting_json(soup).get("description")
    if container is None and not isinstance(description, str):
        return ""

    # Sao chép vùng JD để không sửa DOM dùng trong các bước trích xuất sau.
    sources = [str(container)] if container else []
    if isinstance(description, str):
        sources.append(description)
    for source in sources:
        fragment = BeautifulSoup(source, "html.parser")
        for tag in fragment.select("script, style, button, form, .description__job-criteria-list"):
            tag.decompose()
        for br in fragment.find_all("br"):
            br.replace_with("\n")
        for tag in fragment.find_all(["li", "p", "div", "h1", "h2", "h3", "h4"]):
            tag.append("\n")
        text = clean_block(fragment.get_text(" ", strip=False))
        if text:
            return text
    return ""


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
    r"|up to\s+(?:USD|VND|\$|₫)\s?[\d.,]+"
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
    r"\bObjective-C\b", r"(?<!\w)C\+\+(?![\w+#])", r"(?<!\w)C#(?![\w+#])", r"(?<!\w)\.NET\b",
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
    r"\bR\b(?=[,;/ ])",  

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
    if session is None:
        with make_session() as owned_session:
            return crawl_job(card, owned_session)
    job_id = card["job_id"]

    html = fetch_html(build_detail_url(job_id), session)
    soup = BeautifulSoup(html, "html.parser")
    schema = find_job_posting_json(soup)
    criteria = job_criteria(soup)

    full_text = extract_full_description(soup)
    heading = soup.select_one(".topcard__title, .top-card-layout__title, .top-card-layout h1")
    if has_access_wall(soup) and not (full_text and (schema or heading)):
        raise AccessDenied(f"Trang xác thực ở chi tiết job {job_id}")

    title = clean_text(str(schema.get("title") or ""))
    if not title and heading:
        title = clean_text(heading.get_text(" ", strip=True))
    title = title or card.get("job_title", "")

    organization = schema.get("hiringOrganization", {})
    company = (
        clean_text(str(organization.get("name") or ""))
        if isinstance(organization, dict)
        else ""
    )
    if not company:
        node = soup.select_one("a.topcard__org-name-link, .topcard__flavor")
        if node:
            company = clean_text(node.get_text(" ", strip=True))
    if not company:
        company = card.get("company_name", "")

    schema_url = urlparse(str(schema.get("url") or ""))
    detail_id = extract_job_id(schema_url.path) if "/jobs/view/" in schema_url.path else ""
    if detail_id and detail_id != job_id:
        raise UnexpectedPage(f"Chi tiết trả job ID {detail_id}, yêu cầu {job_id}")
    if not (title and company and full_text and (schema or heading)):
        raise UnexpectedPage(f"Job {job_id}: thiếu cấu trúc chi tiết, tiêu đề, công ty hoặc JD hợp lệ")
    description_raw, requirements_raw = split_description_requirements(full_text)

    skills_raw = extract_skills_raw(schema, criteria, requirements_raw, description_raw)

    # Ưu tiên ngày ISO từ chi tiết, sau đó đến ngày trên thẻ tìm kiếm.
    detail_date = clean_text(str(schema.get("datePosted") or ""))
    detail_time = soup.select_one(".topcard time[datetime], .top-card-layout time[datetime]")
    if detail_time and (not parse_posted_date(detail_date) or is_estimated_date(detail_date)):
        detail_date = str(detail_time["datetime"])
    card_date = card.get("updated_at", "")
    dates = [value for value in (detail_date, card_date) if parse_posted_date(value)]
    updated_at = min(dates, key=is_estimated_date, default=card_date or detail_date)

    return {
        "job_id": make_job_id(job_id),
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
    except (RateLimited, requests.ConnectionError, requests.Timeout):
        raise
    except (UnexpectedPage, requests.RequestException) as error:
        message = f"{type(error).__name__}: {error}"
        print(f"  ✗ ERROR: {message}", file=sys.stderr)
        result = {
            "job_id": make_job_id(card.get("job_id", "")),
            "source_id": SOURCE_ID,
            "job_title": card.get("job_title", ""),
            "company_name": card.get("company_name", ""),
            "level": "", "salary_raw": "", "experience_raw": "",
            "updated_at": card.get("updated_at", ""), "deadline": "",
            "location": card.get("location", ""),
            "job_url": card.get("job_url", ""),
            "description_raw": "", "requirements_raw": "",
            "skills_raw": [], "error": message,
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
    out: list[dict[str, Any]] = []
    pos_by_key: dict[str, int] = {}
    for row in rows:
        key = job_key(row.get("job_url", ""), row.get("job_id", ""))
        if key:
            row["job_id"] = make_job_id(key)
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
    if not output.exists() or output.stat().st_size == 0:
        return []
    with output.open("r", newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        if not {"job_id", "job_url"} <= set(reader.fieldnames or []):
            raise ValueError(f"CSV hiện có thiếu cột job_id/job_url: {output}")
        rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError(f"CSV hiện có chứa dòng sai số cột: {output}")
    for row in rows:  # CSV cũ chưa có cột mới -> điền từ nhãn thu thập ban đầu
        if not row.get("matched_domains"):
            row["matched_domains"] = row.get("expertise_category", "")
    return dedupe_rows_by_url(rows)


@contextmanager
def atomic_output(output: Path, encoding: str = "utf-8"):
    """Ghi vào file tạm cùng thư mục rồi thay thế file đích khi đã ghi xong."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", dir=output.parent, newline="", encoding=encoding, delete=False
    ) as file:
        temporary = Path(file.name)
        try:
            yield file
            file.close()
            temporary.replace(output)
        finally:
            file.close()
            temporary.unlink(missing_ok=True)


def save_results(data: list[dict[str, Any]], output: Path) -> None:
    """Ghi toàn bộ `data` ra CSV (utf-8-sig, theo FIELDNAMES, cột thừa bị bỏ).
    Tạo thư mục cha nếu cần, ghi đè file; `skills_raw` dạng list được nối
    bằng ' | '."""
    with atomic_output(output, "utf-8-sig") as file:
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
        "card_slots": 0, "empty_pages": 0, "repeated_pages": 0, "search_errors": 0,
        "detail_attempted": 0, "detail_success": 0, "detail_invalid": 0,
        "detail_out_of_range": 0, "known_skipped": 0, "cards_resumed": 0,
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
    run_status: dict[str, Any],
) -> None:
    """Ghi báo cáo lần chạy (thời điểm, tham số, khoảng ngày yêu cầu/truy cập
    được, % phủ, thống kê từng domain) ra `<output>.report.json`."""
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "args": args_repr,
        "requested_window": [d.isoformat() if d else None for d in coverage["requested"]],
        "reachable_window": (
            [str(d) for d in coverage["reachable_window"]]
            if coverage["reachable_window"] else None
        ),
        "coverage_pct": coverage["coverage_pct"],
        "future_days": coverage.get("future_days", 0),
        "per_domain": per_domain,
        "run": run_status,
    }
    path = output.with_suffix(".report.json")
    with atomic_output(path) as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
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
    run_status: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Điều phối cả phiên crawl, lần lượt từng domain:
    (1) thu thập thẻ job (collect_domain_cards), (2) tải chi tiết từng job mới,
    gộp nhãn cho job đã có, lọc ngày, lưu CSV sau MỖI job, (3) khử trùng theo
    job_key, ghi `.report.json` (nếu có `coverage`).

    Khi bị giới hạn, bị từ chối hoặc mất kết nối -> dừng và giữ thẻ chờ.
    Tác dụng phụ: ghi CSV + report, in tiến trình ra stderr.
    Luôn trả về danh sách `results` (kể cả khi dừng sớm)."""
    f_tpr = derive_f_tpr(date_from, date_to)
    pending_path = output.with_suffix(output.suffix + ".pending.json")
    saved_batches = json.loads(pending_path.read_text(encoding="utf-8")) if pending_path.exists() else {}
    scope = json.dumps([location, geo_id, date_from, date_to, max_pages, limit], default=str)
    pending = saved_batches.get(scope, {})
    if not append and pending.keys() & expertise_map.keys():
        raise ValueError(f"Có thẻ chờ trong {pending_path}; dùng --append để tiếp tục.")

    def save_pending(domain: str, cards: list[dict[str, Any]]) -> None:
        if cards:
            pending[domain] = [
                {**card, "matched_keywords": sorted(card["matched_keywords"])} for card in cards
            ]
        else:
            pending.pop(domain, None)
        if pending:
            saved_batches[scope] = pending
        else:
            saved_batches.pop(scope, None)
        if saved_batches:
            with atomic_output(pending_path) as file:
                json.dump(saved_batches, file, ensure_ascii=False)
        else:
            pending_path.unlink(missing_ok=True)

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

    if run_status is None:
        run_status = {}
    run_status.update(status="completed", stop_reason=None, stop_phase=None)

    def stop(phase: str, error: Exception) -> None:
        reason = f"{type(error).__name__}: {error}"
        run_status.update(status="stopped", stop_reason=reason, stop_phase=phase)
        print(f"\n[DỪNG {phase}] {reason}", file=sys.stderr)
        if pending:
            print(f"Thẻ chờ lấy JD: {pending_path}", file=sys.stderr)

    per_domain: dict[str, dict[str, int]] = {}

    with make_session(delay) as session:
        for domain, keywords in expertise_map.items():
            print(f"\n{'=' * 60}\nDOMAIN: {domain}\n{'=' * 60}", file=sys.stderr)
            stats = per_domain.setdefault(domain, new_stats())

            # 1. Thu thập thẻ job: duyệt luân phiên các từ khóa, limit tính cho CẢ domain
            try:
                if domain in pending:
                    domain_cards = pending[domain]
                    stats["cards_resumed"] = len(domain_cards)
                else:
                    domain_cards = collect_domain_cards(
                        keywords, session,
                        location=location, geo_id=geo_id, f_tpr=f_tpr,
                        max_pages=max_pages, limit=limit, delay=delay,
                        date_from=date_from, date_to=date_to,
                        is_known=is_known, stats=stats,
                        on_progress=lambda cards: save_pending(domain, cards),
                    )
            except (RateLimited, requests.RequestException) as error:
                stats["search_errors"] += 1
                stop("search", error)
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
                    stats["known_skipped"] += 1
                    # Đã có: không crawl lại, chỉ bổ sung domain/từ khóa khớp thêm
                    if pos is not None:
                        row = results[pos]
                        row["matched_domains"] = _merge_pipe(row.get("matched_domains", ""), [domain])
                        row["matched_keywords"] = _merge_pipe(row.get("matched_keywords", ""), kws)
                    continue

                print(f"[{domain} {index}/{len(domain_cards)}] {url}", file=sys.stderr)
                stats["detail_attempted"] += 1
                try:
                    result = crawl_one_job_safe(card, session, category=domain)
                except (RateLimited, requests.ConnectionError, requests.Timeout) as error:
                    stats["crawl_errors"] += 1
                    if index > 1:
                        save_pending(domain, domain_cards[index - 1:])
                    stop("detail", error)
                    break

                if result.get("error"):
                    stats["crawl_errors"] += 1
                    if result["error"].startswith("UnexpectedPage:"):
                        stats["detail_invalid"] += 1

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
                    stats["detail_out_of_range"] += 1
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
                    if not result.get("error"):
                        stats["detail_success"] += 1

            if run_status["status"] == "stopped":
                break
            if domain_cards:
                save_pending(domain, [])

    # 3. Kết thúc: lưu lần cuối, kiểm tra trùng theo job_key, ghi báo cáo
    if run_status["status"] == "completed" and any(
        st["search_errors"] or st["crawl_errors"] for st in per_domain.values()
    ):
        run_status["status"] = "partial"
    output_preserved = not results and output.exists() and run_status["status"] != "completed"
    if not output_preserved:
        save_results(results, output)
    else:
        print(f"[CSV] Giữ nguyên file hiện có vì phiên lỗi trước khi có dòng mới: {output}",
              file=sys.stderr)
    assert_no_duplicate_urls(results)
    run_status["existing_output_preserved"] = output_preserved
    run_status["saved_rows"] = len(results)
    run_status["saved_valid_rows"] = sum(not r.get("error") for r in results)
    run_status["pending_cards"] = sum(len(cards) for cards in pending.values())
    if coverage is not None:
        write_run_report(output, per_domain, coverage, " ".join(sys.argv[1:]), run_status)
    return results


# ============================================================
# PHASE 5 — CLI & MAIN ENTRYPOINT (ĐIỂM VÀO CHƯƠNG TRÌNH)
# ============================================================
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "raw" / "linkedin.csv"
def main() -> None:
    """Đọc CLI, kiểm tra phạm vi ngày và in tổng kết phiên crawl."""
    parser = argparse.ArgumentParser(
        description="Crawl Raw Job Data từ LinkedIn",
        epilog=(
            'Ví dụ: python linkedin.py --authorized-access --expertise "Frontend,DevOps/SRE" '
            "--from-date 17/09/2026 --to-date 30/09/2026 --limit 150 --append"
        ),
    )
    parser.add_argument(
        "-o", "--output", type=Path, default=Path("DEFAULT_OUTPUT"),
        help="Output CSV Path",
    )
    parser.add_argument("--max-pages", type=int, help="Số trang tối đa mỗi từ khóa")
    parser.add_argument(
        "--limit", type=int,
        help="Số job tối đa. Khi dùng --expertise, limit áp dụng RIÊNG cho từng domain.",
    )
    parser.add_argument(
        "--delay", type=float, default=4.0,
        help="Khoảng nghỉ tối thiểu giữa các request (giây).",
    )
    parser.add_argument(
        "--location", default=DEFAULT_LOCATION,
        help=f"Địa điểm tìm kiếm (mặc định: {DEFAULT_LOCATION})",
    )
    parser.add_argument(
        "--geo-id", default=None,
        help=(
            f"geoId của LinkedIn (mặc định {DEFAULT_GEO_ID} nếu location là Vietnam). "
            "Truyền chuỗi rỗng để bỏ qua."
        ),
    )
    parser.add_argument(
        "--expertise", "--category", nargs="?", const="all", default="all",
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
            "(vd 01/07/2026). Dùng f_TPR nếu mốc tìm kiếm bao trùm khoảng yêu cầu."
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
        help="Vẫn chạy khi --from-date nằm trong tương lai.",
    )
    parser.add_argument(
        "--authorized-access", action="store_true",
        help="Xác nhận LinkedIn đã cấp quyền truy cập tự động vào các endpoint này.",
    )

    args = parser.parse_args()
    for flag, value in (("--max-pages", args.max_pages), ("--limit", args.limit)):
        if value is not None and value <= 0:
            parser.error(f"{flag} phải là số nguyên dương.")
    if not math.isfinite(args.delay) or args.delay < 0:
        parser.error("--delay phải là số hữu hạn không âm.")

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
    if date_from and date_from > date.today() and not args.force:
        parser.error("--from-date nằm trong tương lai. Dùng --force nếu vẫn muốn chạy.")
    if not args.authorized_access:
        parser.error(
            "LinkedIn yêu cầu cấp quyền rõ ràng cho truy cập tự động. "
            "Dùng --authorized-access khi đã có quyền cho các endpoint Jobs Guest."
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

    geo_id = args.geo_id
    if geo_id is None:
        geo_id = DEFAULT_GEO_ID if args.location.strip().casefold() == DEFAULT_LOCATION.casefold() else ""
    run_status: dict[str, Any] = {}
    try:
        results = crawl_by_expertise(
            expertise_map,
            args.output,
            location=args.location,
            geo_id=geo_id,
            max_pages=args.max_pages,
            limit=args.limit,
            delay=args.delay,
            date_from=date_from,
            date_to=date_to,
            append=args.append,
            retry_errors=args.retry_errors,
            coverage=coverage,
            run_status=run_status,
        )
    except (ValueError, OSError, csv.Error) as error:
        print(f"[LỖI LƯU TRỮ] {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(1)

    errors = sum(bool(item.get("error")) for item in results)
    print(f"Phiên {run_status['status']}: {len(results) - errors} dòng không gắn lỗi, {errors} dòng lỗi.")
    print(f"File lưu tại: {args.output.resolve()}")
    if run_status["status"] != "completed":
        sys.exit(3)


if __name__ == "__main__":
    main()

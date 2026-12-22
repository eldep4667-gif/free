from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler
import json
import re
from urllib.parse import urljoin, urlparse, urldefrag

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
    "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Referer": "https://www.google.com/",
}

TARGETS = [
    ("Kafiil", "https://kafiil.com/projects?page=1"),
    ("Kafiil", "https://kafiil.com/projects?page=2"),
    ("Kafiil", "https://kafiil.com/projects?page=3"),
    ("Kafiil", "https://kafiil.com/projects?page=4"),
    ("Nafezly", "https://nafezly.com/projects"),
    ("Ureed", "https://ureed.com/projects"),
    ("Bahr", "https://bahr.sa/"),
]

DATA_TERMS = [
    "تحليل بيانات", "تحليل البيانات", "تحليل إحصائي", "تنظيف بيانات",
    "تنظيف البيانات", "هندسة بيانات", "هندسة البيانات", "مستودع بيانات",
    "مستودعات البيانات", "لوحة معلومات", "لوحات معلومات", "لوحة تحكم",
    "داشبورد", "تقارير", "مؤشرات الأداء", "سلاسل الإمداد", "سلسلة الإمداد",
    "supply chain", "data analysis", "data analyst", "data analytics",
    "data engineering", "data engineer", "data cleaning", "data pipeline",
    "data pipelines", "data warehouse", "dashboard", "power bi", "tableau",
    "excel", "sql", "python", "pandas", "pyspark", "spark", "etl", "elt",
    "dbt", "snowflake", "bigquery", "postgresql", "mysql", "sql server",
    "بيانات", "تحليل"
]

AUTOMATION_TERMS = [
    "أتمتة", "اتمتة", "n8n", "make.com", "zapier", "web scraping",
    "scraping", "استخراج بيانات", "سحب بيانات", "جمع بيانات",
    "استخلاص البيانات", "استخراج المعلومات", "selenium", "playwright",
    "ai agent", "agent workflow", "workflow", "workflows", "rpa",
    "browser automation", "أتمتة المتصفح", "أتمتة العمليات",
    "automation", "automate", "robotic process"
]

EXCLUDE_TERMS = [
    "ديسكورد", "discord", "غرف صوتية", "غرفة صوتية", "ترجمة", "مترجم",
    "translation", "seo", "تحسين محركات البحث", "تصميم", "مصمم",
    "جرافيك", "graphic design", "شعار", "لوجو", "مونتاج", "فيديو",
    "ألعاب", "العاب", "game", "gaming", "wordpress theme design"
]

CLOSED_TERMS = ["مكتمل", "مغلق", "قيد التنفيذ", "completed", "closed", "in progress"]
LEADING_STATUS_RE = re.compile(
    r"^\s*(?:مفتوح|مكتمل|مغلق|قيد\s+التنفيذ|open|closed|completed)\s*[-:|–—]*\s*",
    re.IGNORECASE,
)
ARABIC_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")
SPACE_RE = re.compile(r"\s+")


def normalize(value):
    value = ARABIC_DIACRITICS_RE.sub("", str(value or "")).lower()
    value = value.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    value = value.replace("ى", "ي")
    return SPACE_RE.sub(" ", value).strip()


def clean_title(title):
    title = BeautifulSoup(str(title or ""), "html.parser").get_text(" ", strip=True)
    title = SPACE_RE.sub(" ", title).strip()
    previous = None
    while previous != title:
        previous = title
        title = LEADING_STATUS_RE.sub("", title).strip()
    return title.strip(" -:|–—")


def classify(title):
    text = normalize(title)
    if not text:
        return None
    if any(normalize(term) in text for term in EXCLUDE_TERMS):
        return None

    data_match = any(normalize(term) in text for term in DATA_TERMS)
    automation_match = any(normalize(term) in text for term in AUTOMATION_TERMS)

    if data_match and automation_match:
        positions = []
        for term in DATA_TERMS:
            p = text.find(normalize(term))
            if p >= 0:
                positions.append((p, "Data"))
        for term in AUTOMATION_TERMS:
            p = text.find(normalize(term))
            if p >= 0:
                positions.append((p, "Automation"))
        return min(positions)[1] if positions else "Data"
    if data_match:
        return "Data"
    if automation_match:
        return "Automation"
    return None


def is_closed(title, status_text=""):
    combined = normalize(f"{title} {status_text}")
    return any(normalize(term) in combined for term in CLOSED_TERMS)


def is_self_named(title):
    text = normalize(title)
    return bool(re.search(r"(?<!\w)(محمد|دسوقي)(?!\w)", text))


def is_project_link(platform, href, base_url):
    absolute = urljoin(base_url, href)
    parsed = urlparse(absolute)
    if parsed.scheme not in ("http", "https"):
        return False
    path = parsed.path.lower().rstrip("/")
    if not path or path == urlparse(base_url).path.lower().rstrip("/"):
        return False
    rules = {
        "Kafiil": ("/project",),
        "Nafezly": ("/project",),
        "Ureed": ("/project",),
        "Bahr": ("/project", "/task", "/opportunity"),
    }
    return any(token in path for token in rules.get(platform, ("/project",)))


def extract_html_projects(html, base_url, platform):
    soup = BeautifulSoup(html, "html.parser")
    results = []

    for anchor in soup.select("a[href]"):
        href = anchor.get("href", "").strip()
        if not is_project_link(platform, href, base_url):
            continue
        title_node = anchor.select_one(
            "h1,h2,h3,h4,[class*='title'],[class*='name'],[data-testid*='title']"
        )
        raw_text = title_node.get_text(" ", strip=True) if title_node else anchor.get_text(" ", strip=True)
        title = clean_title(raw_text)
        if not title or len(title) < 8:
            continue
        absolute = urldefrag(urljoin(base_url, href))[0]
        results.append({
            "platform": platform,
            "title": title,
            "url": absolute,
            "status": anchor.get("data-status", "") + " " + raw_text,
        })
    return results


def fetch_html_target(target):
    platform, url = target
    try:
        res = requests.get(url, headers=HEADERS, timeout=6, allow_redirects=True)
        res.raise_for_status()
        items = extract_html_projects(res.text, url, platform)
        return items, None
    except Exception as e:
        return [], f"{platform} ({url}): {e}"


def fetch_remoteok():
    try:
        headers = dict(HEADERS)
        headers["Accept"] = "application/json"
        res = requests.get("https://remoteok.com/api", headers=headers, timeout=6)
        res.raise_for_status()
        payload = res.json()
        items = []
        for job in payload if isinstance(payload, list) else []:
            if not isinstance(job, dict) or not job.get("id") or not job.get("position"):
                continue
            title = clean_title(job.get("position"))
            tags = " ".join(job.get("tags") or [])
            category = classify(f"{title} {tags}")
            if not category:
                continue
            items.append({
                "platform": "RemoteOK",
                "title": title,
                "url": job.get("url") or f"https://remoteok.com/remote-jobs/{job.get('id')}",
                "status": "",
                "category": category,
            })
        return items, None
    except Exception as e:
        return [], f"RemoteOK: {e}"


def normalize_project(item):
    title = clean_title(item.get("title"))
    if not title or is_closed(title, item.get("status", "")) or is_self_named(title):
        return None
    category = item.get("category") or classify(title)
    if not category:
        return None
    url = urldefrag(str(item.get("url") or "").strip())[0]
    if not url.startswith(("https://", "http://")):
        return None
    return {
        "platform": str(item.get("platform") or "Unknown"),
        "category": category,
        "title": title[:180],
        "url": url,
    }


def scrape_all():
    raw = []
    errors = []

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(fetch_html_target, t) for t in TARGETS]
        futures.append(executor.submit(fetch_remoteok))

        for future in as_completed(futures):
            items, err = future.result()
            raw.extend(items)
            if err:
                errors.append(err)

    output = []
    seen = set()
    for item in raw:
        project = normalize_project(item)
        if not project:
            continue
        key = project["url"].rstrip("/").lower()
        if key in seen:
            continue
        seen.add(key)
        output.append(project)

    return output, len(raw), errors


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        projects, raw_count, errors = scrape_all()
        payload = projects if projects else [{
            "status": "no_matching_projects",
            "raw_cards_found": raw_count,
            "errors": errors,
        }]
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.do_GET()

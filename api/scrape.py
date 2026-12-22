import json
import os
import re
import time
import hashlib
from urllib.parse import urljoin, urlparse, urldefrag
from http.server import BaseHTTPRequestHandler

import requests
from bs4 import BeautifulSoup

try:
    import cloudscraper
except Exception:
    cloudscraper = None


SOURCES = [
    ("Kafiil", "https://kafiil.com/projects", 4),
    ("Nafezly", "https://nafezly.com/projects", 1),
    ("Ureed", "https://ureed.com/projects", 1),
    ("Bahr", "https://bahr.sa/", 1),
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
              "application/json;q=0.8,*/*;q=0.7",
    "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}

# كلمات المجال: نستخدم عبارات محددة لتقليل النتائج غير المرتبطة.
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
    "تحليل", "بيانات"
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
    re.IGNORECASE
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

    # استبعاد غير المرغوب أولاً، حتى لو احتوى العنوان مصادفةً على كلمة من المجال.
    if any(normalize(term) in text for term in EXCLUDE_TERMS):
        return None

    # لا نقبل api أو bot منفردتين؛ لا توجد أي مطابقة عامة لهما هنا.
    data_match = any(normalize(term) in text for term in DATA_TERMS)
    automation_match = any(normalize(term) in text for term in AUTOMATION_TERMS)

    if data_match and automation_match:
        # التصنيف الأقرب بحسب أول مجموعة كلمات تظهر في العنوان.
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
    # مطابقة الاسم ككلمة مستقلة لتجنب التطابق داخل كلمات أخرى.
    return bool(re.search(r"(?<!\w)(محمد|دسوقي)(?!\w)", text))


def make_session():
    if cloudscraper:
        try:
            session = cloudscraper.create_scraper(
                browser={"browser": "chrome", "platform": "windows", "mobile": False}
            )
            session.headers.update(HEADERS)
            return session
        except Exception:
            pass
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def fetch_html(session, url):
    response = session.get(url, timeout=18, allow_redirects=True)
    response.raise_for_status()
    # لا نحاول تجاوز CAPTCHA أو تسجيل الدخول أو وسائل الحماية.
    return response.text


def extract_jsonld(soup, base_url, platform):
    found = []
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            payload = json.loads(script.string or script.get_text())
        except Exception:
            continue
        stack = payload if isinstance(payload, list) else [payload]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
                continue
            if not isinstance(item, dict):
                continue
            stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
            title = item.get("name") or item.get("headline")
            link = item.get("url") or item.get("@id")
            if title and link:
                found.append({
                    "platform": platform,
                    "title": str(title),
                    "url": urljoin(base_url, str(link)),
                    "status": item.get("availability") or item.get("status") or ""
                })
    return found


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
    results = extract_jsonld(soup, base_url, platform)

    for anchor in soup.select("a[href]"):
        href = anchor.get("href", "").strip()
        if not is_project_link(platform, href, base_url):
            continue

        title_node = anchor.select_one(
            "h1,h2,h3,h4,[class*='title'],[class*='name'],[data-testid*='title']"
        )
        title = title_node.get_text(" ", strip=True) if title_node else anchor.get_text(" ", strip=True)
        title = clean_title(title)

        if not title or len(title) < 8:
            continue

        absolute = urldefrag(urljoin(base_url, href))[0]
        results.append({
            "platform": platform,
            "title": title,
            "url": absolute,
            "status": anchor.get("data-status", "")
        })

    # بعض المواقع تعرض العنوان في عناصر لا تحتوي على رابط مباشر؛ لا نخمن روابطها.
    return results


def scrape_remoteok(session):
    url = "https://remoteok.com/api"
    headers = dict(HEADERS)
    headers["Accept"] = "application/json"
    response = session.get(url, headers=headers, timeout=20)
    response.raise_for_status()
    payload = response.json()
    results = []

    # أول عنصر في بعض استجابات RemoteOK عبارة عن بيانات تعريفية.
    for job in payload if isinstance(payload, list) else []:
        if not isinstance(job, dict) or not job.get("id") or not job.get("position"):
            continue
        title = clean_title(job.get("position"))
        tags = " ".join(job.get("tags") or [])
        category = classify(f"{title} {tags}")
        if not category:
            continue
        results.append({
            "platform": "RemoteOK",
            "category": category,
            "title": title,
            "url": job.get("url") or f"https://remoteok.com/remote-jobs/{job.get('id')}",
            "status": ""
        })
    return results


def normalize_project(item):
    title = clean_title(item.get("title"))
    if not title or is_closed(title, item.get("status", "")) or is_self_named(title):
        return None

    category = classify(title)
    if not category:
        return None

    url = urldefrag(str(item.get("url") or "").strip())[0]
    if not url.startswith(("https://", "http://")):
        return None

    return {
        "platform": str(item.get("platform") or "Unknown"),
        "category": category,
        "title": title,
        "url": url
    }


def scrape_all():
    session = make_session()
    raw = []

    for platform, base_url, page_count in SOURCES:
        for page in range(1, page_count + 1):
            page_url = base_url
            if page > 1:
                separator = "&" if "?" in base_url else "?"
                page_url = f"{base_url}{separator}page={page}"
            try:
                html = fetch_html(session, page_url)
                raw.extend(extract_html_projects(html, page_url, platform))
            except Exception:
                # فشل مصدر واحد لا يمنع بقية المصادر من العمل.
                continue
            time.sleep(0.25)

    try:
        raw.extend(scrape_remoteok(session))
    except Exception:
        pass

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

    return output


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            projects = scrape_all()
            body = json.dumps(projects, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "s-maxage=300, stale-while-revalidate=600")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception:
            # لا نضع كائن خطأ داخل مصفوفة النتائج.
            body = b"[]"
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def do_POST(self):
        self.do_GET()
from concurrent.futures import ThreadPoolExecutor, as_completed

# ... نفس الكود السابق لحد class handler ...

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        all_projects = []
        seen = set()

        # تجهيز كل الروابط لتُفحص بالتوازي في نفس اللحظة
        targets = [
            ("https://kafiil.com/projects?page=1", "https://kafiil.com", "a[href*='/project/']", "Kafiil"),
            ("https://kafiil.com/projects?page=2", "https://kafiil.com", "a[href*='/project/']", "Kafiil"),
            ("https://kafiil.com/projects?page=3", "https://kafiil.com", "a[href*='/project/']", "Kafiil"),
            ("https://nafezly.com/projects", "https://nafezly.com", "a[href*='/project/']", "Nafezly"),
            ("https://ureed.com/projects", "https://ureed.com", "a[href*='/project']", "Ureed"),
            ("https://bahr.sa/", "https://bahr.sa", "a[href*='project']", "Bahr"),
        ]

        def fetch(target):
            url, base_url, selector, platform = target
            local_results = []
            try:
                res = requests.get(url, headers=HEADERS, timeout=4)
                res.raise_for_status()
                soup = BeautifulSoup(res.text, "html.parser")
                for card in soup.select(selector):
                    raw_title = card.get_text(" ", strip=True)
                    title = clean_title(raw_title)
                    href = card.get("href", "")
                    if href.startswith("/"):
                        href = base_url + href
                    category = classify_project(raw_title)
                    if category and title and len(title) >= 8:
                        local_results.append({
                            "platform": platform,
                            "category": category,
                            "title": title[:160],
                            "url": href
                        })
            except Exception:
                pass
            return local_results

        # تشغيل كل الطلبات مع بعض في نفس الوقت (يخلص في حوالي 3-4 ثواني)
        with ThreadPoolExecutor(max_workers=6) as executor:
            futures = [executor.submit(fetch, t) for t in targets]
            for f in as_completed(futures):
                for item in f.result():
                    if item["url"] not in seen:
                        seen.add(item["url"])
                        all_projects.append(item)

        response_data = all_projects if all_projects else [{"status": "no_matching_projects"}]

        self.send_response(200)
        self.send_header("Content-type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(response_data, ensure_ascii=False).encode("utf-8"))

        
        res = requests.get(url, headers=HEADERS, timeout=7)

        errors = []
        # جوه دالة fetch(target) بدل except Exception: pass
        # خليها:
        # except Exception as e:
        #     errors.append(f"{platform}: {str(e)}")

        response_data = all_projects if all_projects else [{
            "status": "no_matching_projects",
            "errors": errors
        }]

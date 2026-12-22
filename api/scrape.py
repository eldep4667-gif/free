from http.server import BaseHTTPRequestHandler
import json
import re
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
    "Referer": "https://www.google.com/",
}

EXCLUDED_WORDS = [
    "محمد", "دسوقي", "مكتمل", "مغلق", "تم التنفيذ",
    "غرف صوتية", "ديسكورد", "discord", "تطبيق صوتي", "لعبة", "متجر سلة"
]

# كلمات دقيقة جداً للداتا فقط
DATA_KEYWORDS = [
    "تحليل بيانات", "تحليل البيانات", "تنظيف بيانات", "هندسة بيانات",
    "استخراج بيانات", "سحب بيانات", "بيانات", "داشبورد", "لوحة تحكم",
    "لوحة معلومات", "باور بي اي", "باور بي آي", "تابلو", "اكسل", "إكسل",
    "قواعد بيانات", "تقارير", "سلاسل الامداد", "سلاسل الإمداد", "ذكاء الأعمال",
    "data analysis", "data analyst", "data engineer", "data cleaning",
    "data visualization", "power bi", "powerbi", "tableau", "sql",
    "excel", "dashboard", "etl", "elt", "dbt", "snowflake", "pyspark",
    "pandas", "supply chain", "kpi", "reporting", "bi ", "bigquery"
]

# كلمات دقيقة للأتمتة والـ Scraping والـ AI Agents (بدون كلمات عامة زي bot أو api)
AUTOMATION_KEYWORDS = [
    "أتمتة", "اتمتة", "سكرايب", "سكريبنج", "سكرابر", "بايثون",
    "n8n", "make.com", "zapier", "web scraping", "scraping", "scraper",
    "selenium", "playwright", "ai agent", "automation", "workflow", "rpa"
]

def clean_title(text):
    text = " ".join(text.split())
    text = re.sub(r"^(مفتوح|مكتمل|مغلق|قيد التنفيذ)\s*[-|:]?\s*", "", text)
    return text.strip()

def classify_project(title):
    t = title.lower()
    if any(bad in t for bad in EXCLUDED_WORDS):
        return None
    if any(kw in t for kw in DATA_KEYWORDS):
        return "Data"
    if any(kw in t for kw in AUTOMATION_KEYWORDS):
        return "Automation"
    return None

def scrape_url(url, base_url, selector, platform, seen, results, max_items=30):
    try:
        res = requests.get(url, headers=HEADERS, timeout=8)
        res.raise_for_status()
        soup = BeautifulSoup(res.text, "html.parser")
        cards = soup.select(selector)

        for card in cards:
            raw_title = card.get_text(" ", strip=True)
            title = clean_title(raw_title)
            href = card.get("href", "")
            if href.startswith("/"):
                href = base_url + href

            if not title or len(title) < 8 or href in seen:
                continue

            category = classify_project(raw_title)
            if category:
                seen.add(href)
                results.append({
                    "platform": platform,
                    "category": category,
                    "title": title[:160],
                    "url": href
                })
                if len(results) >= max_items:
                    break
    except Exception:
        pass

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        all_projects = []
        seen = set()

        # فحص أول 4 صفحات من كفيل لتجميع أكبر عدد من مشاريع الداتا والأتمتة
        for page in range(1, 5):
            kafiil_url = f"https://kafiil.com/projects?page={page}"
            scrape_url(kafiil_url, "https://kafiil.com", "a[href*='/project/']", "Kafiil", seen, all_projects)

        # محاولة فحص نفذلي وأريد وبحر (لو اشتغلوا بدون 403)
        scrape_url("https://nafezly.com/projects", "https://nafezly.com", "a[href*='/project/']", "Nafezly", seen, all_projects)
        scrape_url("https://ureed.com/projects", "https://ureed.com", "a[href*='/project']", "Ureed", seen, all_projects)
        scrape_url("https://bahr.sa/", "https://bahr.sa", "a[href*='project']", "Bahr", seen, all_projects)

        response_data = all_projects if all_projects else [{"status": "no_matching_projects"}]

        self.send_response(200)
        self.send_header("Content-type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(response_data, ensure_ascii=False).encode("utf-8"))

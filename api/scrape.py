from http.server import BaseHTTPRequestHandler
import json
import re
import requests
from bs4 import BeautifulSoup

# هيدرز كاملة تحاكي متصفح حقيقي لتقليل الحظر
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
    "Referer": "https://www.google.com/",
    "Connection": "keep-alive",
}

# استبعاد المشاريع التي تحتوي على اسمك أو المشاريع المغلقة
EXCLUDED_WORDS = ["محمد", "دسوقي", "مكتمل", "مغلق", "تم التنفيذ"]

# كلمات مفتاحية لمجالك (الداتا والأتمتة والـ Scraping والـ AI)
TARGET_KEYWORDS = [
    # عربي
    "تحليل بيانات", "تحليل البيانات", "بيانات", "باور بي اي", "اكسل", "إكسل",
    "أتمتة", "اتمتة", "بوت", "سكرايب", "سحب بيانات", "استخراج بيانات",
    "ذكاء اصطناعي", "داشبورد", "لوحة تحكم", "بايثون", "قواعد بيانات",
    "تقارير", "تنظيف بيانات", "هندسة بيانات", "سلاسل الامداد", "سلاسل الإمداد",
    # إنجليزي
    "data", "analyst", "analytics", "engineering", "pipeline", "etl",
    "sql", "python", "pandas", "pyspark", "power bi", "powerbi", "tableau",
    "excel", "dashboard", "bi ", "dbt", "snowflake", "kafka", "airflow",
    "n8n", "automation", "automate", "scraping", "scraper", "selenium",
    "ai agent", "bot", "api", "webhook", "make.com", "zapier", "supply chain"
]

def clean_title(text):
    text = " ".join(text.split())
    # إزالة كلمة "مفتوح" اللازقة في أول عناوين كفيل
    text = re.sub(r"^مفتوح\s*[-|:]?\s*", "", text)
    return text.strip()

def is_target_project(title, url):
    if not title or not url or len(title) < 8:
        return False

    title_lower = title.lower()

    # استبعاد الكلمات غير المرغوبة (اسمك أو مشاريع مكتملة)
    for bad in EXCLUDED_WORDS:
        if bad in title_lower:
            return False

    # التحقق من وجود كلمة مفتاحية من مجالك
    return any(kw in title_lower for kw in TARGET_KEYWORDS)

def scrape_site(url, base_url, selector, platform, max_items=15):
    results = []
    seen = set()
    try:
        res = requests.get(url, headers=HEADERS, timeout=10)
        res.raise_for_status()
        soup = BeautifulSoup(res.text, "html.parser")
        cards = soup.select(selector)

        for card in cards:
            raw_title = card.get_text(" ", strip=True)
            title = clean_title(raw_title)
            href = card.get("href", "")
            if href.startswith("/"):
                href = base_url + href

            if href not in seen and is_target_project(raw_title, href):
                seen.add(href)
                results.append({
                    "platform": platform,
                    "title": title[:160],
                    "url": href
                })
                if len(results) >= max_items:
                    break
    except Exception as e:
        # لا نعيد الخطأ كمشروع عشان ما يبوظش نود الفلترة أو Gemini في n8n
        results.append({
            "platform": platform,
            "error": str(e)
        })
    return results

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        all_projects = []
        # يمكنك إضافة ?page=2 في كفيل لو حبيت تزود عدد المشاريع المفحوصة
        all_projects.extend(scrape_site("https://kafiil.com/projects", "https://kafiil.com", "a[href*='/project/']", "Kafiil"))
        all_projects.extend(scrape_site("https://nafezly.com/projects", "https://nafezly.com", "a[href*='/project/']", "Nafezly"))
        all_projects.extend(scrape_site("https://ureed.com/projects", "https://ureed.com", "a[href*='/project']", "Ureed"))
        all_projects.extend(scrape_site("https://bahr.sa/", "https://bahr.sa", "a[href*='project']", "Bahr"))

        # لو مفيش مشاريع جديدة في مجالك، يرجع رسالة واضحة بدل مصفوفة فاضية
        valid_only = [p for p in all_projects if "error" not in p]
        response_data = valid_only if valid_only else [{"status": "no_matching_projects", "checked_errors": [p for p in all_projects if "error" in p]}]

        self.send_response(200)
        self.send_header("Content-type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(response_data, ensure_ascii=False).encode("utf-8"))

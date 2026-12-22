from http.server import BaseHTTPRequestHandler
import json
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

EXCLUDED_WORDS = ["محمد", "دسوقي"]

def is_valid_project(title, url):
    if not title or not url or len(title) < 10:
        return False
    for word in EXCLUDED_WORDS:
        if word in title:
            return False
    return True

def scrape_site(url, base_url, selector, platform):
    results = []
    seen = set()
    try:
        res = requests.get(url, headers=HEADERS, timeout=8)
        res.raise_for_status()
        soup = BeautifulSoup(res.text, "html.parser")
        cards = soup.select(selector)

        for card in cards:
            title = " ".join(card.get_text(strip=True).split())
            href = card.get("href", "")
            if href.startswith("/"):
                href = base_url + href

            if href not in seen and is_valid_project(title, href):
                seen.add(href)
                results.append({
                    "platform": platform,
                    "title": title[:150],
                    "url": href
                })
                if len(results) >= 5:
                    break
    except Exception as e:
        results.append({"platform": platform, "error": str(e)})
    return results

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        all_projects = []
        all_projects.extend(scrape_site("https://nafezly.com/projects", "https://nafezly.com", "a[href*='/project/']", "Nafezly"))
        all_projects.extend(scrape_site("https://kafiil.com/projects", "https://kafiil.com", "a[href*='/project/']", "Kafiil"))
        all_projects.extend(scrape_site("https://ureed.com/projects", "https://ureed.com", "a[href*='/project']", "Ureed"))
        all_projects.extend(scrape_site("https://bahr.sa/", "https://bahr.sa", "a[href*='project']", "Bahr"))

        self.send_response(200)
        self.send_header("Content-type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(all_projects, ensure_ascii=False).encode("utf-8"))

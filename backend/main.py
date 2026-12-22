from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse, quote, quote_plus
from uuid import uuid4

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, HttpUrl
from playwright.async_api import async_playwright, BrowserContext

load_dotenv()
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", "./prices.sqlite3"))
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
REFRESH_HOURS = max(1, int(os.getenv("REFRESH_INTERVAL_HOURS", "6")))
STORES = {
    "incehesap.com": {"name": "İncehesap", "search": "https://www.incehesap.com/arama/?q={query}"},
    "gaming.gen.tr": {"name": "Gaming.gen.tr", "search": "https://www.gaming.gen.tr/?s={query}&post_type=product"},
    "itopya.com": {"name": "İtopya", "search": "https://www.itopya.com/arama/?q={query}"},
    "vatanbilgisayar.com": {"name": "Vatan Bilgisayar", "search": "https://www.vatanbilgisayar.com/arama/{path_query}/"},
    "sinerji.gen.tr": {"name": "Sinerji", "search": "https://www.sinerji.gen.tr/search?search={query}"},
}
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
USE_PLAYWRIGHT = os.getenv("USE_PLAYWRIGHT", "false").strip().lower() in {"1", "true", "yes"}
PLAYWRIGHT_HEADLESS = os.getenv("PLAYWRIGHT_HEADLESS", "true").strip().lower() in {"1", "true", "yes"}
BROWSER_PROFILE = Path(os.getenv("BROWSER_PROFILE", "./browser-profile"))
playwright_manager = None
browser_context: BrowserContext | None = None
scheduler = AsyncIOScheduler()


async def fetch_page_html(url: str, timeout_ms: int = 20000) -> tuple[str, int | None, str]:
    """Read public store pages with a normal local Chromium browser when enabled."""
    if USE_PLAYWRIGHT and browser_context is not None:
        page = await browser_context.new_page()
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            await page.wait_for_timeout(1000)
            return await page.content(), (response.status if response else None), page.url
        finally:
            await page.close()
    timeout = httpx.Timeout(timeout_ms / 1000, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True,
                                 headers={"User-Agent": USER_AGENT, "Accept-Language": "tr-TR,tr;q=0.9"}) as client:
        response = await client.get(url)
        return response.text, response.status_code, str(response.url)


def db() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS tracked_products (
            id TEXT PRIMARY KEY, url TEXT NOT NULL UNIQUE, store TEXT NOT NULL,
            product_name TEXT, created_at TEXT NOT NULL, last_checked TEXT
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, product_id TEXT NOT NULL,
            price REAL NOT NULL, currency TEXT NOT NULL, availability TEXT,
            checked_at TEXT NOT NULL,
            FOREIGN KEY(product_id) REFERENCES tracked_products(id)
        )""")


def store_for_url(url: str) -> str | None:
    parsed = urlparse(url)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        return None
    host = parsed.hostname.lower().rstrip(".")
    for domain, data in STORES.items():
        if host == domain or host.endswith("." + domain):
            return data["name"]
    return None


def clean_price(value: Any) -> float | None:
    if isinstance(value, dict):
        value = value.get("price") or value.get("minPrice")
    if value is None:
        return None
    try:
        number = Decimal(str(value).replace(",", "."))
        if number <= 0 or number > Decimal("100000000"):
            return None
        return float(number)
    except (InvalidOperation, ValueError):
        return None


def iter_jsonld(value: Any):
    if isinstance(value, list):
        for item in value:
            yield from iter_jsonld(item)
    elif isinstance(value, dict):
        if "@graph" in value:
            yield from iter_jsonld(value["@graph"])
        yield value


def parse_product_page(html: str, url: str, store: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    offers: list[dict[str, Any]] = []
    for script in soup.select('script[type="application/ld+json"]'):
        raw = script.string or script.get_text()
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        for node in iter_jsonld(data):
            node_type = node.get("@type", [])
            if isinstance(node_type, str):
                node_type = [node_type]
            if not any(str(t).lower() in {"product", "individualproduct"} for t in node_type):
                continue
            name = node.get("name") or (soup.title.get_text(" ", strip=True) if soup.title else "Ürün")
            raw_offers = node.get("offers", [])
            if isinstance(raw_offers, dict):
                raw_offers = [raw_offers]
            for offer in raw_offers if isinstance(raw_offers, list) else []:
                if not isinstance(offer, dict):
                    continue
                price = clean_price(offer.get("price") or offer.get("priceSpecification"))
                if price is None:
                    continue
                availability = str(offer.get("availability", "")).rsplit("/", 1)[-1]
                offers.append({
                    "product_name": str(name or "Ürün")[:300],
                    "store": store,
                    "price": price,
                    "currency": str(offer.get("priceCurrency") or "TRY"),
                    "availability": availability or None,
                    "url": url,
                })
    return offers


async def gemini_search_terms(query: str) -> list[str]:
    """Gemini only normalizes/expands the user's query; it does not invent products or prices."""
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY ayarlanmamış. backend/.env dosyasına Gemini API anahtarını ekle.")
    prompt = (
        "Bir Türkiye bilgisayar donanımı ürün arama yardımcısısın. Kullanıcı sorgusunu mağaza içi aramada "
        "kullanılacak en fazla 3 kısa Türkçe/teknik arama ifadesine dönüştür. Marka/model/VRAM gibi "
        "ayırt edici özellikleri koru; yeni ürün modeli uydurma. Sadece JSON döndür: "
        '{"queries":["..."]}. Kullanıcı sorgusu: ' + json.dumps(query, ensure_ascii=False)
    )
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    headers = {"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"}
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json",
                             "responseSchema": {"type": "OBJECT", "properties": {
                                 "queries": {"type": "ARRAY", "items": {"type": "STRING"}}},
                                 "required": ["queries"]}}
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(endpoint, headers=headers, json=body)
            if response.status_code == 429:
                raise HTTPException(status_code=429, detail="Gemini ücretsiz kota sınırına ulaşıldı. Biraz sonra tekrar dene.")
            if response.status_code in (400, 403, 404):
                raise HTTPException(status_code=502, detail=f"Gemini API isteği reddedildi (HTTP {response.status_code}). GEMINI_MODEL ve API erişimini kontrol et.")
            response.raise_for_status()
            payload = response.json()
        text = payload["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        terms = [str(x).strip()[:100] for x in parsed.get("queries", []) if str(x).strip()]
        return list(dict.fromkeys([query, *terms]))[:3]
    except HTTPException:
        raise
    except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError, TypeError):
        # Search remains usable with the original query if AI parsing is temporarily unavailable.
        return [query]


def canonical_product_url(url: str) -> str:
    parsed = urlparse(url)
    # Remove tracking/cart query strings so the same product is not listed twice.
    return parsed._replace(query="", fragment="").geturl().rstrip("/")


def normalized_text(value: str) -> str:
    value = value.casefold().replace("ı", "i").replace("İ", "i")
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def is_relevant_product(name: str, query: str) -> bool:
    product = normalized_text(name)
    wanted = normalized_text(query)
    if not product or not wanted:
        return False

    # Never treat a laptop or complete PC as a standalone graphics card.
    product_words = set(product.split())
    excluded_words = {
        "laptop", "notebook", "dizustu", "bilgisayar", "computer", "desktop",
        "masaustu", "sistem", "system", "pc", "aio", "barebone", "mini"
    }
    if product_words & excluded_words:
        return False
    excluded_phrases = (
        "hazir sistem", "sistem tavsiyesi", "gaming pc", "oyun bilgisayari",
        "masaustu bilgisayar", "gaming laptop", "oyun laptopu", "mini pc",
        "all in one", "monitor", "monitör"
    )
    if any(phrase in product for phrase in excluded_phrases):
        return False

    tokens = [x for x in wanted.split()
              if len(x) > 1 and x not in {"ekran", "karti", "kart", "gpu"}]
    if not tokens or not all(token in product_words for token in tokens):
        return False

    # RTX 5070 and RTX 5070 Ti are different products, including 5070Ti spelling.
    query_ti = bool(re.search(r"(?:\bti\b|\d{3,4}ti\b)", wanted))
    product_ti = bool(re.search(r"(?:\bti\b|\d{3,4}ti\b)", product))
    if re.search(r"\b(rtx|gtx|rx)\s*\d{3,4}\b", wanted) and query_ti != product_ti:
        return False
    return True


async def find_store_product_urls(query: str, domain: str) -> dict[str, Any]:
    config = STORES[domain]
    found: dict[str, str] = {}
    diagnostics: dict[str, Any] = {"store": config["name"], "status": "not_started",
                                   "http_status": None, "candidate_links": 0, "matched_links": 0,
                                   "search_url": config["search"].format(query=quote_plus(query)),
                                   "attempted_urls": [], "attempted_statuses": []}
    try:
        search_url = (config["search"].format(path_query=quote(query, safe=""))\n                      if domain == "vatanbilgisayar.com"\n                      else config["search"].format(query=quote_plus(query)))\n        search_urls = [search_url]
        # Verified public category routes for this exact GPU model. These avoid
        # broken/overly broad store search endpoints without changing other queries.
        if normalized_text(query) in {"rtx 5070", "geforce rtx 5070"}:
            category_urls = {
                "incehesap.com": "https://www.incehesap.com/rtx-5070/",
                "gaming.gen.tr": "https://www.gaming.gen.tr/ozellik/gpu-model/geforce-rtx-5070/",
                "itopya.com": "https://www.itopya.com/ekran-karti_k11?grafikislemcisi=geforce-rtx-5070-q7612",
                "sinerji.gen.tr": "https://www.sinerji.gen.tr/ekran-karti-c-2023?fx=gpu-model%3A7519%2C7582",
            }
            if domain in category_urls:
                search_urls.insert(0, category_urls[domain])
        html, response_url = "", search_urls[0]
        for search_url in search_urls:
            diagnostics["search_url"] = search_url
            diagnostics["attempted_urls"].append(search_url)
            try:
                page_html, status, final_url = await fetch_page_html(search_url)
                diagnostics["http_status"] = status
                diagnostics["attempted_statuses"].append({"url": search_url, "http_status": status})
                if status is not None and status >= 400:
                    continue
                if len(page_html) > 500:
                    html, response_url = page_html, final_url
                    break
            except Exception as exc:
                diagnostics["attempted_statuses"].append({"url": search_url, "error": type(exc).__name__})
                diagnostics["last_error"] = type(exc).__name__
        if not html:
            diagnostics["status"] = "search_page_unavailable"
            return {"urls": [], "diagnostics": diagnostics}
        soup = BeautifulSoup(html, "html.parser")
        for anchor in soup.select("a[href]"):
            href = urljoin(response_url, anchor.get("href", ""))
            parsed = urlparse(href)
            if not parsed.hostname or not (parsed.hostname == domain or parsed.hostname.endswith("." + domain)):
                continue
            path = parsed.path.lower()
            if path in {"", "/"} or any(x in path for x in ("/arama", "/search", "/kategori", "/category", "/sepet", "/cart", "/uye", "/login", "/hesabim", "/marka", "/blog")):
                continue
            diagnostics["candidate_links"] += 1
            labels = [anchor.get_text(" ", strip=True), anchor.get("title", ""), anchor.get("aria-label", "")]
            labels.extend(img.get("alt", "") for img in anchor.select("img[alt]"))
            for node in [anchor, *list(anchor.parents)[:4]]:
                if not hasattr(node, "get"):
                    continue
                marker = (" ".join(node.get("class", [])) + " " + str(node.get("id", ""))).casefold()
                if any(word in marker for word in ("product", "urun", "item", "card", "listing")):
                    labels.append(node.get_text(" ", strip=True)[:900])
            if is_relevant_product(" ".join(x for x in labels if x), query):
                canonical = canonical_product_url(href)
                found[canonical] = canonical
        diagnostics["matched_links"] = len(found)
        diagnostics["status"] = "matches_found" if found else "no_matching_product_links"
    except Exception as exc:
        diagnostics["status"] = "browser_or_network_error"
        diagnostics["last_error"] = type(exc).__name__
    return {"urls": list(found.values())[:12], "diagnostics": diagnostics}


async def inspect_offer(url: str, query: str | None = None) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    store = store_for_url(url)
    diagnostic: dict[str, Any] = {
        "store": store, "url": url, "status": "not_started",
        "http_status": None, "html_length": 0,
        "jsonld_blocks": 0, "product_nodes": 0, "offers_with_price": 0,
        "rejected_by_query": 0,
    }
    if not store:
        diagnostic["status"] = "unsupported_domain"
        return None, diagnostic
    try:
        html, status, final_url = await fetch_page_html(url)
        diagnostic["http_status"] = status
        diagnostic["final_url"] = canonical_product_url(final_url)
        diagnostic["html_length"] = len(html)
        if status is not None and status >= 400:
            diagnostic["status"] = "product_page_http_error"
            return None, diagnostic
        final_url = canonical_product_url(final_url)
        final_store = store_for_url(final_url)
        if not final_store:
            diagnostic["status"] = "redirected_outside_supported_stores"
            return None, diagnostic
        soup = BeautifulSoup(html, "html.parser")
        scripts = soup.select('script[type="application/ld+json"]')
        diagnostic["jsonld_blocks"] = len(scripts)
        offers = parse_product_page(html, final_url, final_store)
        diagnostic["product_nodes"] = sum(
            1 for script in scripts
            for node in _safe_jsonld_nodes(script.string or script.get_text())
            if any(str(t).lower() in {"product", "individualproduct"}
                   for t in ([node.get("@type")] if isinstance(node.get("@type"), str)
                             else node.get("@type", [])))
        )
        diagnostic["page_title"] = (soup.title.get_text(" ", strip=True)[:180]
                                     if soup.title else None)
        diagnostic["offers_with_price"] = len(offers)
        for offer in offers:
            if not query or is_relevant_product(offer["product_name"], query):
                diagnostic["status"] = "offer_found"
                return offer, diagnostic
            diagnostic["rejected_by_query"] += 1
        diagnostic["status"] = (
            "query_mismatch" if diagnostic["offers_with_price"]
            else "no_product_jsonld" if not scripts
            else "no_offer_price"
        )
        return None, diagnostic
    except Exception as exc:
        diagnostic["status"] = "product_page_error"
        diagnostic["error"] = type(exc).__name__
        return None, diagnostic


def _safe_jsonld_nodes(raw: str):
    try:
        yield from iter_jsonld(json.loads(raw))
    except (json.JSONDecodeError, TypeError):
        return


async def fetch_offer(url: str, query: str | None = None) -> dict[str, Any] | None:
    offer, _ = await inspect_offer(url, query)
    return offer

def save_offer(offer: dict[str, Any]) -> None:
    with db() as conn:
        row = conn.execute("SELECT id FROM tracked_products WHERE url=?", (offer["url"],)).fetchone()
        now = datetime.now(timezone.utc).isoformat()
        if row:
            product_id = row["id"]
            conn.execute("UPDATE tracked_products SET product_name=?,last_checked=? WHERE id=?",
                         (offer["product_name"], now, product_id))
        else:
            product_id = str(uuid4())
            conn.execute("INSERT INTO tracked_products(id,url,store,product_name,created_at,last_checked) VALUES(?,?,?,?,?,?)",
                         (product_id, offer["url"], offer["store"], offer["product_name"], now, now))
        conn.execute("INSERT INTO price_history(product_id,price,currency,availability,checked_at) VALUES(?,?,?,?,?)",
                     (product_id, offer["price"], offer["currency"], offer["availability"], now))


async def refresh_tracked() -> None:
    with db() as conn:
        rows = conn.execute("SELECT url FROM tracked_products").fetchall()
    for row in rows:
        offer = await fetch_offer(row["url"])
        if offer:
            save_offer(offer)
        await asyncio.sleep(1.5)


class TrackRequest(BaseModel):
    url: HttpUrl


@asynccontextmanager
async def lifespan(_: FastAPI):
    global playwright_manager, browser_context
    init_db()
    if USE_PLAYWRIGHT:
        try:
            playwright_manager = await async_playwright().start()
            BROWSER_PROFILE.mkdir(parents=True, exist_ok=True)
            browser_context = await playwright_manager.chromium.launch_persistent_context(
                user_data_dir=str(BROWSER_PROFILE.resolve()), headless=PLAYWRIGHT_HEADLESS,
                viewport={"width": 1440, "height": 1000}, locale="tr-TR", timezone_id="Europe/Istanbul")
        except Exception as exc:
            browser_context = None
            print(f"Playwright başlatılamadı; HTTPX kullanılacak: {type(exc).__name__}")
    scheduler.add_job(refresh_tracked, "interval", hours=REFRESH_HOURS, id="refresh_prices", replace_existing=True)
    scheduler.start()
    yield
    scheduler.shutdown(wait=False)
    if browser_context is not None:
        await browser_context.close()
    if playwright_manager is not None:
        await playwright_manager.stop()


app = FastAPI(title="Omer Proje - Donanım Fiyat API", version="0.2.0", lifespan=lifespan)
origins = [x.strip() for x in os.getenv("CORS_ORIGINS", "http://localhost:5500,http://127.0.0.1:5500").split(",") if x.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"], allow_headers=["Content-Type"])


@app.get("/health")
def health():
    return {"status": "ok", "stores": [x["name"] for x in STORES.values()],
            "ai": GEMINI_MODEL, "gemini_configured": bool(GEMINI_API_KEY), "browser_mode": "playwright" if browser_context is not None else "httpx"}


@app.get("/api/search")
async def search_products(q: str = Query(min_length=2, max_length=100)):
    query = q.strip()
    terms = await gemini_search_terms(query)
    jobs = [(term, domain, find_store_product_urls(term, domain))
            for domain in STORES for term in terms]
    # Keep store traffic deliberately low; aggressive parallel requests can trigger blocks.
    search_limit = asyncio.Semaphore(2)
    async def limited_search(coro):
        async with search_limit:
            return await coro
    batches = await asyncio.gather(*(limited_search(job[2]) for job in jobs), return_exceptions=True)

    urls_by_store: dict[str, list[str]] = {item["name"]: [] for item in STORES.values()}
    search_diagnostics: dict[str, dict[str, Any]] = {}
    for (term, domain, _), batch in zip(jobs, batches):
        store_name = STORES[domain]["name"]
        if store_name not in search_diagnostics:
            search_diagnostics[store_name] = {
                "store": store_name, "status": "search_not_completed",
                "search_attempts": [], "attempted_urls": [],
                "attempted_statuses": [], "candidate_links": 0,
                "matched_links": 0,
            }
        diag = search_diagnostics[store_name]
        if isinstance(batch, dict):
            current = batch["diagnostics"]
            diag["search_attempts"].append({
                "term": term, "status": current.get("status"),
                "http_status": current.get("http_status"),
                "search_url": current.get("search_url"),
                "candidate_links": current.get("candidate_links", 0),
                "matched_links": current.get("matched_links", 0),
                "attempted_statuses": current.get("attempted_statuses", []),
                "last_error": current.get("last_error"),
            })
            diag["attempted_urls"].extend(current.get("attempted_urls", []))
            diag["attempted_statuses"].extend(current.get("attempted_statuses", []))
            diag["candidate_links"] += current.get("candidate_links", 0)
            diag["matched_links"] += current.get("matched_links", 0)
            urls_by_store[store_name].extend(batch["urls"])
        else:
            diag["search_attempts"].append({
                "term": term, "status": "search_failed",
                "error": type(batch).__name__,
            })

    all_urls: list[str] = []
    url_owner: dict[str, str] = {}
    for store_name, store_urls in urls_by_store.items():
        for url in store_urls:
            canonical = canonical_product_url(url)
            if canonical not in url_owner:
                url_owner[canonical] = store_name
                all_urls.append(canonical)
    all_urls = all_urls[:60]

    fetch_limit = asyncio.Semaphore(2)
    async def limited_fetch(url: str):
        async with fetch_limit:
            result = await inspect_offer(url, query)
            await asyncio.sleep(0.25)
            return result
    fetch_results = await asyncio.gather(
        *(limited_fetch(url) for url in all_urls), return_exceptions=True
    )

    offers: list[dict[str, Any]] = []
    for url, result in zip(all_urls, fetch_results):
        store_name = url_owner.get(url) or store_for_url(url) or "Unknown"
        diag = search_diagnostics.setdefault(store_name, {
            "store": store_name, "search_attempts": [], "attempted_urls": [],
            "attempted_statuses": [], "candidate_links": 0, "matched_links": 0,
        })
        if "product_pages" not in diag:
            diag["product_pages"] = []
        if isinstance(result, tuple):
            offer, page_diag = result
            diag["product_pages"].append(page_diag)
            if offer:
                offers.append(offer)
        else:
            diag["product_pages"].append({
                "url": url, "status": "product_fetch_exception",
                "error": type(result).__name__,
            })

    for store_name, diag in search_diagnostics.items():
        pages = diag.get("product_pages", [])
        diag["product_pages_checked"] = len(pages)
        diag["offers_found"] = sum(1 for page in pages if page.get("status") == "offer_found")
        diag["product_http_errors"] = sum(1 for page in pages if page.get("status") == "product_page_http_error")
        diag["jsonld_missing"] = sum(1 for page in pages if page.get("status") == "no_product_jsonld")
        diag["jsonld_without_price"] = sum(1 for page in pages if page.get("status") == "no_offer_price")
        diag["query_mismatches"] = sum(1 for page in pages if page.get("status") == "query_mismatch")
        diag["product_page_errors"] = sum(1 for page in pages if page.get("status") in {"product_page_error", "product_fetch_exception"})
        attempts = diag.get("search_attempts", [])
        diag["status"] = (
            "offers_found" if diag["offers_found"] else
            "product_pages_no_valid_offer" if pages else
            "search_page_unavailable" if attempts and all(x.get("status") == "search_page_unavailable" for x in attempts) else
            "no_matching_product_links" if attempts else "search_failed"
        )

    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for offer in offers:
        if offer.get("price") is None or not is_relevant_product(str(offer.get("product_name", "")), query):
            continue
        key = (offer["store"], normalized_text(offer["product_name"]))
        current = unique.get(key)
        if current is None or offer["price"] < current["price"]:
            unique[key] = offer
    offers = sorted(unique.values(), key=lambda item: item["price"])
    for offer in offers:
        save_offer(offer)

    store_counts = {store["name"]: sum(1 for item in offers if item["store"] == store["name"])
                    for store in STORES.values()}
    return {
        "query": query,
        "search_terms": terms,
        "stores_checked": list(store_counts.keys()),
        "store_results": store_counts,
        "candidate_pages": len(all_urls),
        "store_diagnostics": search_diagnostics,
        "offers": offers,
        "message": "Arama ve ürün sayfası aşamalarında doğrulanabilir fiyat bulunamadı. Ayrıntılı mağaza teşhislerini kontrol et." if not offers else None
    }

@app.post("/api/track")
async def track_product(request: TrackRequest):
    url = str(request.url)
    store = store_for_url(url)
    if not store:
        raise HTTPException(status_code=400, detail="Yalnızca desteklenen beş mağazanın HTTPS ürün sayfaları eklenebilir.")
    offer = await fetch_offer(url)
    if not offer:
        raise HTTPException(status_code=422, detail="Ürün sayfasında okunabilir Schema.org ürün/fiyat verisi bulunamadı.")
    save_offer(offer)
    return {"tracked": True, "offer": offer}


@app.get("/api/history/{product_id}")
def price_history(product_id: str):
    with db() as conn:
        product = conn.execute("SELECT * FROM tracked_products WHERE id=?", (product_id,)).fetchone()
        if not product:
            raise HTTPException(status_code=404, detail="Takip edilen ürün bulunamadı.")
        rows = conn.execute("SELECT price,currency,availability,checked_at FROM price_history WHERE product_id=? ORDER BY checked_at",
                            (product_id,)).fetchall()
    return {"product": dict(product), "history": [dict(row) for row in rows]}

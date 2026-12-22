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
from urllib.parse import urljoin, urlparse, quote_plus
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
    "vatanbilgisayar.com": {"name": "Vatan Bilgisayar", "search": "https://www.vatanbilgisayar.com/arama/?q={query}"},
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
        search_urls = [config["search"].format(query=quote_plus(query))]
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


async def fetch_offer(url: str, query: str | None = None) -> dict[str, Any] | None:
    store = store_for_url(url)
    if not store:
        return None
    try:
        html, status, final_url = await fetch_page_html(url)
        if status is not None and status >= 400:
            return None
        final_url = canonical_product_url(final_url)
        final_store = store_for_url(final_url)
        if not final_store:
            return None
        for offer in parse_product_page(html, final_url, final_store):
            if not query or is_relevant_product(offer["product_name"], query):
                return offer
    except Exception:
        return None
    return None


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
    # Search all configured stores and normalized terms concurrently, with bounded timeouts.
    jobs = [(term, domain, find_store_product_urls(term, domain))
            for domain in STORES for term in terms]
    search_limit = asyncio.Semaphore(4)
    async def limited_search(coro):
        async with search_limit:
            return await coro
    batches = await asyncio.gather(*(limited_search(job[2]) for job in jobs), return_exceptions=True)
    urls: list[str] = []
    search_diagnostics: dict[str, dict[str, Any]] = {}
    for (_, domain, _), batch in zip(jobs, batches):
        store_name = STORES[domain]["name"]
        if isinstance(batch, dict):
            urls.extend(batch["urls"])
            current = batch["diagnostics"]
            previous = search_diagnostics.get(store_name)
            if previous is None or current.get("matched_links", 0) > previous.get("matched_links", 0):
                search_diagnostics[store_name] = current
        else:
            search_diagnostics[store_name] = {"store": store_name, "status": "search_failed",
                                              "error": type(batch).__name__}
    urls = list(dict.fromkeys(canonical_product_url(url) for url in urls))[:40]

    semaphore = asyncio.Semaphore(8)
    async def limited_fetch(url: str):
        async with semaphore:
            return await fetch_offer(url, query)

    results = await asyncio.gather(*(limited_fetch(url) for url in urls), return_exceptions=True)
    offers = [
        item for item in results
        if isinstance(item, dict)
        and item.get("price") is not None
        and is_relevant_product(str(item.get("product_name", "")), query)
    ]
    # De-duplicate the same store/product even if search pages expose tracking variants.
    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for offer in offers:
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
        "candidate_pages": len(urls),
        "store_diagnostics": search_diagnostics,
        "offers": offers,
        "message": "Eşleşen ürünlerde doğrulanabilir fiyat bulunamadı. Mağaza arama sayfaları veya JSON-LD verileri erişime kapalı olabilir." if not offers else None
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

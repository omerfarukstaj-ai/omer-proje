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
from urllib.parse import urlparse
from uuid import uuid4

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, HttpUrl

load_dotenv()
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", "./prices.sqlite3"))
BRAVE_API_KEY = os.getenv("BRAVE_SEARCH_API_KEY", "").strip()
REFRESH_HOURS = max(1, int(os.getenv("REFRESH_INTERVAL_HOURS", "6")))
STORES = {
    "incehesap.com": "İncehesap",
    "gaming.gen.tr": "Gaming.gen.tr",
    "itopya.com": "İtopya",
    "vatanbilgisayar.com": "Vatan Bilgisayar",
    "sinerji.gen.tr": "Sinerji",
}
USER_AGENT = "OmerProjePriceResearch/0.1 (+public product metadata reader)"
scheduler = AsyncIOScheduler()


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
    if parsed.scheme != "https" or not parsed.hostname:
        return None
    host = parsed.hostname.lower().rstrip(".")
    for domain, name in STORES.items():
        if host == domain or host.endswith("." + domain):
            return name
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
            if not any(t.lower() in {"product", "individualproduct"} for t in node_type):
                continue
            name = node.get("name") or soup.title.get_text(" ", strip=True) if soup.title else node.get("name")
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


async def fetch_offer(url: str) -> dict[str, Any] | None:
    store = store_for_url(url)
    if not store:
        return None
    timeout = httpx.Timeout(12.0, connect=6.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
            response = await client.get(url)
            response.raise_for_status()
            final_url = str(response.url)
            final_store = store_for_url(final_url)
            if not final_store:
                return None
            parsed = parse_product_page(response.text, final_url, final_store)
            return parsed[0] if parsed else None
    except (httpx.HTTPError, ValueError):
        return None


async def search_brave(query: str) -> list[str]:
    if not BRAVE_API_KEY:
        raise HTTPException(status_code=503, detail="BRAVE_SEARCH_API_KEY ayarlanmamış. backend/.env dosyasına API anahtarı ekle.")
    domains = " OR ".join(f"site:{domain}" for domain in STORES)
    headers = {"Accept": "application/json", "X-Subscription-Token": BRAVE_API_KEY}
    params = {"q": f"{query} ({domains})", "count": 20, "country": "TR", "search_lang": "tr"}
    async with httpx.AsyncClient(timeout=15.0, headers=headers) as client:
        response = await client.get("https://api.search.brave.com/res/v1/web/search", params=params)
        if response.status_code == 429:
            raise HTTPException(status_code=429, detail="Arama sağlayıcısı istek sınırına ulaştı. Biraz sonra tekrar dene.")
        response.raise_for_status()
        payload = response.json()
    urls = []
    for item in payload.get("web", {}).get("results", []):
        candidate = item.get("url")
        if candidate and store_for_url(candidate) and candidate not in urls:
            urls.append(candidate)
    return urls[:15]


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
    init_db()
    scheduler.add_job(refresh_tracked, "interval", hours=REFRESH_HOURS, id="refresh_prices", replace_existing=True)
    scheduler.start()
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(title="Omer Proje - Donanım Fiyat API", version="0.1.0", lifespan=lifespan)
origins = [x.strip() for x in os.getenv("CORS_ORIGINS", "http://localhost:5500,http://127.0.0.1:5500").split(",") if x.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"], allow_headers=["Content-Type"])


@app.get("/health")
def health():
    return {"status": "ok", "stores": list(STORES.values())}


@app.get("/api/search")
async def search_products(q: str = Query(min_length=2, max_length=100)):
    try:
        urls = await search_brave(q.strip())
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Arama sağlayıcısı HTTP {exc.response.status_code} döndürdü.") from exc
    semaphore = asyncio.Semaphore(5)

    async def limited_fetch(url: str):
        async with semaphore:
            return await fetch_offer(url)

    results = await asyncio.gather(*(limited_fetch(url) for url in urls))
    offers = [item for item in results if item and item["price"] is not None]
    offers.sort(key=lambda item: item["price"])
    for offer in offers:
        save_offer(offer)
    return {"query": q, "offers": offers, "message": "Yapılandırılmış fiyat verisi bulunamadı." if not offers else None}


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

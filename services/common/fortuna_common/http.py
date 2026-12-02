"""Client HTTP avec limitation de débit par hôte et ré-essais (sources publiques gratuites)."""
import logging
import threading
import time
from urllib.parse import urlparse

import httpx

from .config import get_settings

log = logging.getLogger("http")

# requêtes / seconde maximum par hôte (la SEC impose <= 10 req/s)
DEFAULT_RATES = {
    "www.sec.gov": 8.0,
    "data.sec.gov": 8.0,
    "efdsearch.senate.gov": 2.0,
    "disclosures-clerk.house.gov": 4.0,
    "www.hatvp.fr": 4.0,
    "bdif.amf-france.org": 2.0,
    "api.openfigi.com": 0.4,   # 25 req/min sans clé
    "query1.finance.yahoo.com": 2.0,
    "query2.finance.yahoo.com": 2.0,
    "stooq.com": 1.0,
    "www.wikidata.org": 1.0,  # Wikimedia limite fortement les clients automatisés
}


class RateLimitedClient:
    def __init__(self, rates: dict[str, float] | None = None, headers: dict[str, str] | None = None):
        s = get_settings()
        self.rates = {**DEFAULT_RATES, **(rates or {})}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self.client = httpx.Client(
            timeout=s.http_timeout,
            follow_redirects=True,
            headers={"User-Agent": s.sec_user_agent, "Accept-Encoding": "gzip, deflate", **(headers or {})},
        )

    def _throttle(self, url: str) -> None:
        host = urlparse(url).hostname or ""
        rate = self.rates.get(host, 5.0)
        with self._lock:
            wait = self._last.get(host, 0) + 1.0 / rate - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()

    def request(self, method: str, url: str, retries: int = 3, **kw) -> httpx.Response:
        for attempt in range(retries + 1):
            self._throttle(url)
            try:
                r = self.client.request(method, url, **kw)
            except httpx.TransportError as e:
                if attempt == retries:
                    raise
                log.warning("%s %s : %s (essai %d)", method, url, e, attempt + 1)
                time.sleep(2 ** attempt)
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                delay = float(r.headers.get("Retry-After", 2 ** (attempt + 1)))
                log.warning("%s %s -> %d, nouvel essai dans %.0fs", method, url, r.status_code, delay)
                time.sleep(min(delay, 60))
                continue
            return r
        raise RuntimeError("unreachable")

    def get(self, url: str, **kw) -> httpx.Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw) -> httpx.Response:
        return self.request("POST", url, **kw)

    def close(self) -> None:
        self.client.close()

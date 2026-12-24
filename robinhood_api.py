"""Robinhood v1 quote adapter: mock/test transport only in this release.

No account credentials, network transport, order endpoint or execution method.
The injected signer/transport boundary is for a future separately reviewed integration.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from urllib.parse import urlencode
import base64
import time

BASE = "https://trading.robinhood.com"
PATH = "/api/v1/crypto/marketdata/best_bid_ask/"
PAIRS = frozenset(("BTC-USD", "ETH-USD", "SOL-USD"))

@dataclass(frozen=True)
class Quote:
    symbol: str
    bid: Decimal
    ask: Decimal
    timestamp: datetime

    @property
    def spread_fraction(self):
        return (self.ask - self.bid) / ((self.ask + self.bid) / 2)

def checked_quote(row, now):
    try:
        symbol = row["symbol"]
        bid = Decimal(str(row["bid_inclusive_of_sell_spread"]))
        ask = Decimal(str(row["ask_inclusive_of_buy_spread"]))
        ts = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
        if ts.tzinfo is None:
            raise ValueError("missing timezone")
        age = (now-ts).total_seconds()
        if symbol not in PAIRS or not bid.is_finite() or not ask.is_finite() or not 0 < bid <= ask or not -5 <= age <= 60:
            raise ValueError("invalid or stale quote")
        return Quote(symbol,bid,ask,ts)
    except (KeyError, TypeError, InvalidOperation, AttributeError, ValueError) as e:
        raise ValueError("invalid or stale quote") from e

class RobinhoodQuoteAdapter:
    """Dependency-injected GET-only adapter; no default transport or signer."""
    def __init__(self, api_key, signer, transport, clock=time.time):
        self.api_key, self.signer, self.transport, self.clock = api_key, signer, transport, clock

    def quotes(self, symbols):
        symbols = tuple(symbols)
        if not symbols or len(set(symbols)) != len(symbols) or not set(symbols) <= PAIRS:
            raise ValueError("invalid symbols")
        stamp = int(self.clock())
        path = PATH + "?" + urlencode([("symbol",s) for s in symbols])
        message = f"{self.api_key}{stamp}{path}GET".encode()
        signature = self.signer(message)
        headers = {"x-api-key":self.api_key, "x-timestamp":str(stamp),
                   "x-signature":base64.b64encode(signature).decode("ascii")}
        data = self.transport("GET", BASE+path, headers)
        now = datetime.fromtimestamp(self.clock(),timezone.utc)
        quotes = [checked_quote(row,now) for row in data["results"]]
        if len(quotes)!=len(symbols) or {q.symbol for q in quotes}!=set(symbols):
            raise ValueError("incomplete or duplicate quotes")
        return {q.symbol:q for q in quotes}

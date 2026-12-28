"""Coinbase Advanced spot eligibility and order PREVIEW only.
The only authenticated POST is /orders/preview. No order execution exists.
Credentials are loaded locally only; never put them in GitHub or chat.
"""
from dataclasses import dataclass
from decimal import Decimal as D, InvalidOperation, ROUND_DOWN, ROUND_UP
from datetime import datetime, timezone
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from pathlib import Path
import argparse
import json
import re

CAPITAL=D("20")
MAX_TRADE=D("5")
NOTIONAL_BUDGET=D("4.90")  # conservative fee reserve; actual preview must still pass
TP=D(".05")
SL=D(".02")
PAIRS=("BTC-USD","ETH-USD","SOL-USD")
ROOT="/api/v3/brokerage"
PREVIEW=ROOT+"/orders/preview"
PRODUCTS={p:ROOT+"/products/"+p for p in PAIRS}
TICKERS={p:"/products/"+p+"/ticker" for p in PAIRS}

class Rejected(ValueError): pass

def decimal(v, zero=False):
    try:
        d=D(str(v))
        if not d.is_finite() or d<0 or (d==0 and not zero): raise ValueError()
        return d
    except (InvalidOperation,ValueError,TypeError):
        raise Rejected("invalid numeric field") from None

def floor(v,inc):return (v/inc).to_integral_value(rounding=ROUND_DOWN)*inc
def ceil(v,inc):return (v/inc).to_integral_value(rounding=ROUND_UP)*inc
def wire(v):return format(v,"f")

@dataclass(frozen=True)
class Plan:
    symbol:str
    entry:D
    qty:D
    target:D
    stop:D
    def body(self):
        return {"product_id":self.symbol,"side":"BUY",
                "order_configuration":{"limit_limit_gtc":{"base_size":wire(self.qty),"limit_price":wire(self.entry)}},
                "attached_order_configuration":{"trigger_bracket_gtc":{"limit_price":wire(self.target),"stop_trigger_price":wire(self.stop)}}}

def make_plan(symbol,product,ticker,now):
    if symbol not in PAIRS or product.get("product_id")!=symbol or product.get("product_type")!="SPOT":
        raise Rejected("unsupported or non-spot product")
    if product.get("status") not in ("online","ONLINE"):
        raise Rejected("product status missing or offline")
    for field in ("trading_disabled","cancel_only","view_only"):
        if product.get(field) is True:
            raise Rejected(field+" is enabled")
        if product.get(field) is not False:
            raise Rejected(field+" missing or invalid")
    if product.get("auction_mode") or product.get("post_only"):
        raise Rejected("unsupported market state")
    try:
        ts=datetime.fromisoformat(ticker["time"].replace("Z","+00:00"))
        if ts.tzinfo is None or not -5<=(now-ts).total_seconds()<=30:
            raise Rejected("stale market reference")
        bid,ask=decimal(ticker["bid"]),decimal(ticker["ask"])
        if bid>ask:raise Rejected("crossed market reference")
        inc=decimal(product["price_increment"])
        step=decimal(product["base_increment"])
        bmin,bmax=decimal(product["base_min_size"]),decimal(product["base_max_size"])
        qmin,qmax=decimal(product["quote_min_size"]),decimal(product["quote_max_size"])
        entry=floor(ask,inc)
        if entry<=0: raise Rejected("invalid entry increment")
        qty=floor(NOTIONAL_BUDGET/entry,step)
        target=ceil(entry*(1+TP),inc)
        stop=ceil(entry*(1-SL),inc)
        if not (bmin<=qty<=bmax and qmin<=qty*entry<=qmax and qmin<=qty*stop<=qmax and qty*target<=qmax and 0<stop<entry<target):
            raise Rejected("size or exit below/above exchange minimum/maximum")
        return Plan(symbol,entry,qty,target,stop)
    except (KeyError,TypeError,AttributeError,ValueError,InvalidOperation) as e:
        if isinstance(e,Rejected):raise
        raise Rejected("missing or invalid market fields") from None

def codes(values):
    # Never echo arbitrary response messages, identifiers or request details.
    if not isinstance(values,list) or not values:
        return "missing or invalid code list"
    return ", ".join(v if isinstance(v,str) and re.fullmatch(
        r"(?:PREVIEW_[A-Z0-9_]{1,85}|INSUFFICIENT_FUND[S]?|UNKNOWN)",v)
        else "unrecognized code" for v in values[:4])

def validate_preview(plan,response):
    if not isinstance(response,dict):
        raise Rejected("invalid response structure")
    if response.get("errs")!=[]:
        raise Rejected("errs "+codes(response.get("errs")))
    if response.get("warning") not in ([],["UNKNOWN"]):
        raise Rejected("warning "+codes(response.get("warning")))
    try:
        for field in ("order_total","commission_total","base_size","quote_size","best_bid","best_ask"):
            if field not in response:raise Rejected("missing "+field)
        total=decimal(response["order_total"]);fee=decimal(response["commission_total"],True)
        base=decimal(response["base_size"]);q=decimal(response["quote_size"])
        bid,ask=decimal(response["best_bid"]),decimal(response["best_ask"])
        if bid>ask or base!=plan.qty or q>plan.entry*plan.qty+D(".01"):
            raise Rejected("preview size/price mismatch")
        if response.get("leverage") not in (None,"","1","1.0","1.00",1):
            raise Rejected("leverage not allowed")
        conservative=max(total,plan.entry*plan.qty+fee,q+fee)
        if conservative>MAX_TRADE or fee>=total or q+fee<total-D(".01"):
            raise Rejected("preview exceeds $5 limit or inconsistent costs")
        return conservative,fee
    except (KeyError,TypeError,ValueError,InvalidOperation) as e:
        if isinstance(e,Rejected):raise
        raise Rejected("incomplete preview") from None

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        raise HTTPError(req.full_url,code,"Redirect blocked",headers,None)

class PreviewClient:
    def __init__(self,signer=None,opener=None):
        self.signer=signer
        self.opener=opener if opener is not None else build_opener(NoRedirect())
    def _request(self,method,path,plan=None):
        public=method=="GET" and path in TICKERS.values() and plan is None
        private=method=="GET" and path in PRODUCTS.values() and plan is None
        preview=method=="POST" and path==PREVIEW and isinstance(plan,Plan)
        if not (public or private or preview):raise Rejected("endpoint not allowed")
        headers={"Accept":"application/json","User-Agent":"personal-coinbase-preview/1"}
        payload=None
        host="https://api.exchange.coinbase.com" if public else "https://api.coinbase.com"
        if not public:
            if self.signer is None:raise Rejected("local authentication missing")
            headers["Authorization"]="Bearer "+self.signer(method,path)
        if preview:
            if plan.symbol not in PAIRS or not (0<plan.stop<plan.entry<plan.target and plan.qty>0 and plan.qty*plan.entry<=NOTIONAL_BUDGET):
                raise Rejected("invalid plan")
            headers["Content-Type"]="application/json"
            payload=json.dumps(plan.body()).encode()
        query="?get_tradability_status=true" if private else ""
        req=Request(host+path+query,data=payload,headers=headers,method=method)
        with self.opener.open(req,timeout=15) as res:
            if res.status!=200:raise Rejected("unexpected HTTP status")
            raw=res.read(1_000_001)
            if len(raw)>1_000_000:raise Rejected("response too large")
            return json.loads(raw,parse_float=D)
    def product(self,symbol):return self._request("GET",PRODUCTS[symbol])
    def ticker(self,symbol):return self._request("GET",TICKERS[symbol])
    def preview(self,plan):return self._request("POST",PREVIEW,plan)

def preview_message(plan,total,fee):
    return (f"{plan.symbol} | COINBASE PREVIEW ONLY — no order placed\n"
            f"Proposed limit entry: ${plan.entry}\n"
            f"Take profit: ${plan.target} (+5% reference)\n"
            f"Stop loss: ${plan.stop} (-2% reference)\n"
            f"Estimated total upper cost: ${total:.2f}; entry fee: ${fee:.2f}\n"
            "Actual fills, costs and stop execution may differ.")

def load_credentials(path):
    try:
        credentials=json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError,ValueError,UnicodeError):
        raise Rejected("Key file missing, unreadable or invalid JSON.") from None
    if not isinstance(credentials,dict):
        raise Rejected("Key file must be a JSON object.")
    key=credentials.get("name") or credentials.get("id")
    secret=credentials.get("privateKey")
    if not isinstance(key,str) or not key.strip() or any(c.isspace() for c in key):
        raise Rejected("Key identifier missing or invalid (expected name or id).")
    if not isinstance(secret,str) or not secret.strip():
        raise Rejected("Private key missing or invalid.")
    if not secret.lstrip().startswith(("-----BEGIN EC PRIVATE KEY-----","-----BEGIN PRIVATE KEY-----")):
        raise Rejected("Key is not an ECDSA PEM candidate. Coinbase App requires ECDSA (ES256).")
    return key,secret

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key-file",required=True,type=Path,help="local CDP JSON key file, never commit it")
    parser.add_argument("--notify",action="store_true",help="send clearly marked preview alerts using existing local NTFY_TOPIC")
    args=parser.parse_args()
    try:
        from coinbase import jwt_generator
        key,secret=load_credentials(args.key_file)
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        from cryptography.hazmat.primitives.asymmetric import ec
        try:
            parsed=load_pem_private_key(secret.encode(),password=None)
        except (ValueError,TypeError):
            raise Rejected("Private key is not valid unencrypted PEM.") from None
        if not isinstance(parsed,ec.EllipticCurvePrivateKey) or not isinstance(parsed.curve,ec.SECP256R1):
            raise Rejected("Coinbase App requires an ECDSA P-256 (ES256) private key.")
        print("PASS: Local key file and ECDSA P-256 format validated; credentials hidden.")
        def signer(method,path):
            return jwt_generator.build_rest_jwt(jwt_generator.format_jwt_uri(method,path),key,secret)
        client=PreviewClient(signer)
        passed=0
        for symbol in PAIRS:
            try:
                stage="product"
                product=client.product(symbol)
                if not isinstance(product,dict):raise Rejected("invalid product response")
                print(f"{symbol}: authenticated product request returned HTTP 200.")
                stage="public ticker"
                ticker=client.ticker(symbol)
                stage="local market checks"
                plan=make_plan(symbol,product,ticker,datetime.now(timezone.utc))
                stage="Coinbase preview request"
                result=client.preview(plan)
                stage="preview response checks"
                total,fee=validate_preview(plan,result)
                message=preview_message(plan,total,fee)
                print(message)
                if args.notify:
                    from bot import notify
                    try:
                        if not notify(message,"Coinbase preview test"):print("Phone notification not configured.")
                    except (HTTPError,URLError,OSError,ValueError):
                        print("Phone notification failed; no automatic retry.")
                passed+=1
            except Rejected as e:
                print(f"{symbol}: {stage} failed - {e}. No order placed.")
            except HTTPError as e:
                print(f"{symbol}: {stage} HTTP {e.code}; no order placed.")
            except (URLError,OSError,ValueError,KeyError,TypeError,InvalidOperation) as e:
                print(f"{symbol}: {stage} failed - {type(e).__name__}; no order placed.")
        print(f"{passed}/3 previews validated. No orders placed.")
        return 0 if passed==len(PAIRS) else 1
    except Rejected as e:
        print("FAIL:",str(e),"No credentials displayed; no orders placed.")
        return 1
    except ImportError:
        print("FAIL: Coinbase SDK not installed. Run python -m pip install --upgrade coinbase-advanced-py.")
        return 1
    except (OSError,ValueError,KeyError,TypeError):
        print("Local SDK/key setup failed. No credentials displayed; no orders placed.")
        return 1
if __name__=="__main__":raise SystemExit(main())

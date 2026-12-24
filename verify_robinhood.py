"""Windows-local Robinhood authenticated GET verification. No order execution."""
import base64
import getpass
import json
import os
import subprocess
import time
import warnings
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlencode

ORIGIN = "https://trading.robinhood.com"
ACCOUNTS = "/api/v2/crypto/trading/accounts/"
PAIRS = ("BTC-USD","ETH-USD","SOL-USD")
QUOTES = "/api/v2/crypto/marketdata/best_bid_ask/?" + urlencode([("symbol",p) for p in PAIRS])

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url,code,"Redirect blocked",headers,None)

def windows_seed():
    if os.name != "nt":
        raise RuntimeError("This connection test requires Windows and the original Windows user.")
    ps = r'''
$ErrorActionPreference = "Stop"
$p = Join-Path $env:LOCALAPPDATA "RobinhoodBot\private-key.enc"
if (-not (Test-Path -LiteralPath $p)) { throw "Key file missing" }
$s = (Get-Content -LiteralPath $p -Raw).Trim() | ConvertTo-SecureString
$b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
try { [Console]::Out.Write([Runtime.InteropServices.Marshal]::PtrToStringBSTR($b)) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
'''
    run = subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",ps],
                         capture_output=True,check=True,text=True,timeout=20)
    seed = base64.b64decode(run.stdout.strip(),validate=True)
    if len(seed)!=32: raise ValueError("Unexpected private key size")
    return seed

class ReadOnlyClient:
    def __init__(self,key,signer,opener=None,clock=time.time):
        if not key or any(c in key for c in "\r\n"):
            raise ValueError("Invalid API key")
        self._key,self._signer,self._clock=key,signer,clock
        self._opener=opener if opener is not None else build_opener(NoRedirect())
    def get(self,path):
        if path not in (ACCOUNTS,QUOTES):
            raise ValueError("Endpoint is not allowlisted")
        timestamp=str(int(self._clock()))
        signature=base64.b64encode(self._signer(f"{self._key}{timestamp}{path}GET".encode())).decode()
        req=Request(ORIGIN+path,method="GET",headers={
            "x-api-key":self._key,"x-timestamp":timestamp,"x-signature":signature,
            "Accept":"application/json","User-Agent":"crypto-alert-connection-test/1.0"})
        with self._opener.open(req,timeout=15) as response:
            if response.status!=200:
                raise ValueError("Unexpected response status")
            raw=response.read(1_000_001)
            if len(raw)>1_000_000: raise ValueError("Response too large")
            return json.loads(raw,parse_float=Decimal)

def valid_decimal(value):
    v=Decimal(str(value))
    if not v.is_finite(): raise ValueError("Nonfinite response")
    return v

class CheckError(ValueError):
    """Only fixed, non-sensitive diagnostic strings are passed here."""

def report(client, progress=lambda message:None):
    progress("STEP 3: Requesting authenticated account information.")
    data=client.get(ACCOUNTS)
    progress("PASS: Account endpoint returned HTTP 200.")
    accounts=data.get("results") if isinstance(data,dict) else None
    if not isinstance(accounts,list) or not all(isinstance(a,dict) for a in accounts):
        raise CheckError("Account response did not contain the expected results list.")
    active=[a for a in accounts if str(a.get("status","")).lower()=="active" and str(a.get("buying_power_currency","")).upper()=="USD"]
    progress(f"Account check: {len(accounts)} account record(s), {len(active)} active USD account(s).")
    if data.get("next"):
        raise CheckError("Account response has additional pages; account selection required.")
    if len(active)!=1:
        raise CheckError("Expected exactly one active USD crypto account. No account was selected.")
    try:
        enough=valid_decimal(active[0]["buying_power"])>=20
    except (KeyError,ValueError,InvalidOperation,TypeError):
        raise CheckError("Buying-power field missing or invalid.") from None
    progress("PASS: Active USD account and buying-power field validated.")
    progress("STEP 4: Requesting BTC, ETH and SOL bid/ask quotes.")
    data=client.get(QUOTES)
    progress("PASS: Quotes endpoint returned HTTP 200.")
    rows=data.get("results") if isinstance(data,dict) else None
    if not isinstance(rows,list) or not all(isinstance(q,dict) for q in rows):
        raise CheckError("Quote response did not contain the expected results list.")
    present={q.get("symbol") for q in rows if isinstance(q.get("symbol"),str)}
    missing=[p for p in PAIRS if p not in present]
    if missing:
        raise CheckError("Missing requested quotes: "+", ".join(missing))
    if len(rows)!=len(PAIRS) or present!=set(PAIRS):
        raise CheckError("Unexpected or duplicate quote results.")
    try:
        for q in rows:
            bid,ask=valid_decimal(q["bid"]),valid_decimal(q["ask"])
            if not 0<bid<=ask: raise ValueError("invalid price")
    except (KeyError,ValueError,InvalidOperation,TypeError):
        raise CheckError("One or more quote bid/ask fields are missing, invalid or crossed.") from None
    return enough, len(rows)

def main():
    try:
        from nacl.signing import SigningKey
        if os.name!="nt":
            raise RuntimeError("Run this on the Windows PC where the key was created")
        print("STEP 1: Loading encrypted local private key.")
        keypair=SigningKey(windows_seed())
        print("PASS: Private key decrypted successfully.")
        with warnings.catch_warnings():
            warnings.simplefilter("error",getpass.GetPassWarning)
            api_key=getpass.getpass("Paste your Robinhood API key (hidden; press Enter): ").strip()
        if not api_key:
            raise CheckError("No API key was entered. Paste the full credential at the hidden prompt.")
        if not api_key.isascii() or any(c.isspace() for c in api_key) or api_key.startswith("..."):
            raise CheckError("API key format appears invalid or truncated. Use the full API key.")
        print("STEP 2: API key present (not displayed).")
        client=ReadOnlyClient(api_key,lambda msg:keypair.sign(msg).signature)
        enough,count=report(client,print)
        print("PASS: Robinhood API authentication and active USD account.")
        print(f"PASS: {count}/3 BTC, ETH, SOL bid/ask quotes returned.")
        print("Buying power of at least $20:", "YES" if enough else "NO")
        print("No orders placed. No credentials or account identifiers printed.")
        return 0
    except CheckError as e:
        print("FAIL:",str(e),"No orders placed.")
    except HTTPError as e:
        print("FAIL: HTTP",e.code,"Check API permissions, matched public/private key, and Windows system time.")
    except ModuleNotFoundError:
        print("FAIL: Install PyNaCl with python -m pip install pynacl")
    except (OSError,ValueError,TypeError,KeyError,InvalidOperation,RuntimeError,subprocess.SubprocessError,getpass.GetPassWarning,URLError) as e:
        print("FAIL:",type(e).__name__,"Check key file, Python, network and account eligibility. No orders placed.")
    return 1

if __name__=="__main__":
    raise SystemExit(main())

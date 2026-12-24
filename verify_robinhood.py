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
QUOTE_PATH = "/api/v2/crypto/marketdata/best_bid_ask/?"
QUOTES = QUOTE_PATH + urlencode([("symbol",p) for p in PAIRS])
SINGLE_QUOTES = {p: QUOTE_PATH + urlencode([("symbol",p)]) for p in PAIRS}
READ_ONLY_PATHS = frozenset((ACCOUNTS, QUOTES, *SINGLE_QUOTES.values()))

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
        if path not in READ_ONLY_PATHS:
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

def select_local_account(accounts):
    print("Multiple active USD accounts. Select one for this read-only check.")
    print("Account endings are displayed locally; do not share these lines.")
    for i, account in enumerate(accounts, 1):
        number = account.get("account_number")
        masked = "ending " + number[-4:] if isinstance(number,str) and len(number)>4 and number[-4:].isascii() and number[-4:].isalnum() else "ending unavailable"
        try:
            enough = "YES" if valid_decimal(account["buying_power"]) >= 20 else "NO"
        except (KeyError,ValueError,InvalidOperation,TypeError):
            enough = "UNKNOWN"
        print(f"  {i}. Account {masked} | Buying power at least $20: {enough}")
    answer = input("Enter account option number, or press Enter to cancel: ").strip()
    if answer not in {str(i) for i in range(1,len(accounts)+1)}:
        raise CheckError("Account selection cancelled or invalid. No account was selected.")
    return int(answer)-1

def report(client, progress=lambda message:None, select_account=None, quote_attempts=1, pause=time.sleep, individual_fallback=False):
    if type(quote_attempts) is not int or not 1<=quote_attempts<=3:
        raise CheckError("Quote attempts must be between 1 and 3.")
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
    if not active:
        raise CheckError("No active USD crypto account was found. No account was selected.")
    if len(active)>1:
        if select_account is None:
            raise CheckError("Multiple active USD accounts; explicit selection is required.")
        selected=select_account(active)
        if type(selected) is not int or not 0<=selected<len(active):
            raise CheckError("Account selection cancelled or invalid. No account was selected.")
        progress("PASS: Account explicitly selected for this read-only check.")
    else:
        selected=0
    try:
        enough=valid_decimal(active[selected]["buying_power"])>=20
    except (KeyError,ValueError,InvalidOperation,TypeError):
        raise CheckError("Buying-power field missing or invalid.") from None
    progress("PASS: Active USD account and buying-power field validated.")
    progress("STEP 4: Requesting BTC, ETH and SOL bid/ask quotes.")
    for attempt in range(1, quote_attempts+1):
        data=client.get(QUOTES)
        progress(f"PASS: Quotes endpoint returned HTTP 200 (attempt {attempt}/{quote_attempts}).")
        try:
            count=check_quotes(data,progress)
            return enough,count
        except CheckError as error:
            if attempt==quote_attempts:
                if individual_fallback:
                    progress("STEP 5: Checking each symbol separately after the bulk quote failed.")
                    return enough,check_individual_quotes(client,progress)
                raise
            progress(f"RETRY: {error} Retrying read-only quotes in 2 seconds.")
            pause(2)
    raise CheckError("Quote validation did not complete.")

def check_individual_quotes(client,progress=lambda message:None):
    valid=[]
    failures=[]
    for symbol in PAIRS:
        try:
            data=client.get(SINGLE_QUOTES[symbol])
            check_quotes(data,progress,expected=(symbol,))
            valid.append(symbol)
        except CheckError:
            failures.append(symbol)
            progress(f"UNAVAILABLE: {symbol} excluded from this quote verification.")
        except HTTPError as e:
            failures.append(symbol)
            progress(f"UNAVAILABLE: {symbol} HTTP {e.code}.")
        except (URLError,OSError,ValueError,TypeError):
            failures.append(symbol)
            progress(f"UNAVAILABLE: {symbol} read-only quote request failed.")
    progress(f"SUMMARY: {len(valid)}/3 individual quotes validated.")
    if failures:
        raise CheckError("Quote verification incomplete. Unavailable: "+", ".join(failures)+
                         ". Do not use rejected quotes for trading.")
    return len(valid)

def check_quotes(data,progress=lambda message:None,*,expected=PAIRS):
    if not expected or any(p not in PAIRS for p in expected):
        raise CheckError("Unexpected quote verification symbols.")
    rows=data.get("results") if isinstance(data,dict) else None
    if not isinstance(rows,list) or not all(isinstance(q,dict) for q in rows):
        raise CheckError("Quote response did not contain the expected results list.")
    present={q.get("symbol") for q in rows if isinstance(q.get("symbol"),str)}
    missing=[p for p in expected if p not in present]
    if missing:
        raise CheckError("Missing requested quotes: "+", ".join(missing))
    if len(rows)!=len(expected) or present!=set(expected):
        raise CheckError("Unexpected or duplicate quote results.")
    failures=[]
    for q in rows:
        symbol=q["symbol"]  # already checked against the fixed allowlist
        problems=[]
        values={}
        for side in ("bid","ask"):
            if side not in q:
                problems.append(f"{side} missing")
                continue
            if q[side] is None:
                problems.append(f"{side} is null")
                continue
            try:
                value=valid_decimal(q[side])
                if value<=0:
                    problems.append(f"{side} not positive")
                else:
                    values[side]=value
            except (ValueError,InvalidOperation,TypeError):
                problems.append(f"{side} is not a finite numeric price")
        if "bid" in values and "ask" in values and values["bid"]>values["ask"]:
            problems.append("crossed quote (bid exceeds ask)")
        if problems:
            if ("bid" not in q or "ask" not in q) and (
                "bid_inclusive_of_sell_spread" in q or "ask_inclusive_of_buy_spread" in q):
                problems.append("legacy spread-inclusive field(s) present; v2 fields required")
            detail=f"{symbol}: "+", ".join(problems)
            progress("QUOTE INVALID: "+detail)
            failures.append(detail)
        else:
            progress(f"PASS: {symbol} valid bid/ask.")
    if failures:
        raise CheckError("; ".join(failures))
    return len(rows)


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
        enough,count=report(client,print,select_local_account,individual_fallback=True)
        print("PASS: Robinhood API authentication and active USD account.")
        print(f"PASS: {count}/3 BTC, ETH, SOL bid/ask quotes returned.")
        print("Buying power of at least $20:", "YES" if enough else "NO")
        print("No orders placed. No credentials or full account identifiers printed. Account choice was not saved.")
        return 0
    except CheckError as e:
        print("FAIL:",str(e),"No orders placed.")
    except HTTPError as e:
        print("FAIL: HTTP",e.code,"Check API permissions, matched public/private key, and Windows system time.")
    except ModuleNotFoundError:
        print("FAIL: Install PyNaCl with python -m pip install pynacl")
    except (EOFError,OSError,ValueError,TypeError,KeyError,InvalidOperation,RuntimeError,subprocess.SubprocessError,getpass.GetPassWarning,URLError) as e:
        print("FAIL:",type(e).__name__,"Check key file, Python, network and account eligibility. No orders placed.")
    return 1

if __name__=="__main__":
    raise SystemExit(main())

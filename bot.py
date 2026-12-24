#!/usr/bin/env python3
"""Read-only five-minute crypto research alerts. Python 3.10+, standard library."""
import argparse
import copy
import json
import math
import os
import re
import secrets
import sys
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from statistics import mean
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from risk import allow_entry, record_exit, rollover, DAILY_LOSS_LIMIT

PAIRS = ("BTC-USD", "ETH-USD", "SOL-USD")
CAPITAL, SIZE = 20.0, 5.0
FEE, SLIP = 0.0095, 0.001  # per side; illustrative, user editable
TARGET, STOP = 0.05, 0.02
INTERVAL = 300
ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state.json"
API = "https://api.exchange.coinbase.com"

def utc(t=None):
    return datetime.fromtimestamp(time.time() if t is None else t, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url,code,"Redirect blocked",headers,None)

def request(url, data=None, headers=None):
    # Public candles GET or phone notification POST only; no brokerage access.
    allowed_public={f"{API}/products/{pair}/candles?granularity=300" for pair in PAIRS}
    if not ((data is None and url in allowed_public) or
            (isinstance(data,bytes) and re.fullmatch(r"https://ntfy\.sh/[A-Za-z0-9_-]{20,128}",url))):
        raise ValueError("Unsupported network request")
    req = Request(url, data=data, headers={"User-Agent": "personal-crypto-alerts/1.0", **(headers or {})})
    with build_opener(NoRedirect()).open(req, timeout=12) as response:
        raw=response.read(1_000_001)
        if len(raw)>1_000_000:
            raise ValueError("response too large")
        return raw

def numeric(value):
    return type(value) in (int,float) and math.isfinite(value)

def candles(pair, now):
    if pair not in PAIRS:
        raise ValueError("unsupported market")
    raw = json.loads(request(f"{API}/products/{pair}/candles?granularity=300"))
    if not isinstance(raw,list) or len(raw)>350:
        raise ValueError("invalid candle response")
    rows=[]
    for r in raw:
        if not isinstance(r,list) or len(r)!=6 or not all(numeric(v) for v in r):
            raise ValueError("invalid candle fields")
        t,low,high,op,close,vol=r
        if t<0 or t%300 or t>now or not 0<low<=min(op,close)<=max(op,close)<=high or vol<0:
            raise ValueError("invalid candle interval or OHLCV")
        if t+300<=now:
            rows.append(r)
    rows=sorted(rows,key=lambda r:r[0])[-100:]
    if len(rows)<60 or now-(rows[-1][0]+300)>600:
        raise ValueError("insufficient or stale completed candles")
    if any(b[0]-a[0]!=300 for a,b in zip(rows,rows[1:])):
        raise ValueError("missing or duplicate candle interval")
    return rows

def ema(values, period):
    result = mean(values[:period])
    for v in values[period:]:
        result += (v-result)*2/(period+1)
    return result

def rsi(values, period=14):
    diffs=[b-a for a,b in zip(values,values[1:])]
    gains=mean(max(d,0) for d in diffs[:period])
    losses=mean(max(-d,0) for d in diffs[:period])
    for d in diffs[period:]:
        gains=(gains*(period-1)+max(d,0))/period
        losses=(losses*(period-1)+max(-d,0))/period
    return 50 if gains==losses==0 else (100 if losses==0 else 100-100/(1+gains/losses))

def metrics(rows):
    c=[r[4] for r in rows]
    base=mean(r[5] for r in rows[-21:-1])
    resistance=max(r[2] for r in rows[-21:-1])
    fast, slow, strength=ema(c,9),ema(c,21),rsi(c)
    vol=rows[-1][5]/base if base>0 else 0
    return dict(price=c[-1], fast=fast, slow=slow, rsi=strength, volume=vol,
                signal=c[-1]>resistance and fast>slow and 50<=strength<=70 and vol>=1.3)

def fee(notional):
    return max(0.01,notional*FEE) if FEE else 0

def quantity(entry):
    # Solve total outlay = notional plus fee, accounting for adverse fill.
    notional=min(SIZE/(1+FEE), SIZE-0.01) if FEE else SIZE
    return notional/(entry*(1+SLIP))

def proceeds(q, price):
    notional=q*price*(1-SLIP)
    return notional-fee(notional)

def net(entry, exit_price):
    return proceeds(quantity(entry),exit_price)-SIZE

def new_state():
    return {"version":1,"cash":CAPITAL,"positions":{},"last_candle":{},"closed":0,"realized":0.0,"heartbeat":"","outbox":[]}

def load_state():
    if not STATE.exists(): return new_state()
    s=json.loads(STATE.read_text(encoding="utf-8"))
    validate_state(s)
    return s

def validate_state(s):
    if not isinstance(s,dict) or s.get("version")!=1:
        raise ValueError("unsupported state version")
    if not numeric(s.get("cash")) or s["cash"]<0 or not numeric(s.get("realized")):
        raise ValueError("invalid simulation ledger")
    if type(s.get("closed")) is not int or s["closed"]<0:
        raise ValueError("invalid simulation count")
    positions=s.get("positions")
    if not isinstance(positions,dict) or not set(positions)<=set(PAIRS):
        raise ValueError("invalid simulation positions")
    for pos in positions.values():
        if not isinstance(pos,dict) or not all(numeric(pos.get(k)) for k in ("entry","target","stop","qty","time")):
            raise ValueError("invalid position data")
        cost=pos.get("cost",SIZE)
        if not numeric(cost) or cost!=SIZE or not 0<pos["stop"]<pos["entry"]<pos["target"] or pos["qty"]<=0:
            raise ValueError("invalid position limits")
    if not math.isclose(s["cash"]+sum(p.get("cost",SIZE) for p in positions.values()),CAPITAL+s["realized"],abs_tol=1e-6):
        raise ValueError("simulation ledger mismatch")
    last=s.get("last_candle")
    if not isinstance(last,dict) or not set(last)<=set(PAIRS) or any(not numeric(v) or v<0 or v%300 for v in last.values()):
        raise ValueError("invalid candle checkpoint")
    if not isinstance(s.get("heartbeat"),str) or not isinstance(s.get("outbox"),list):
        raise ValueError("invalid notification state")
    for item in s["outbox"]:
        if not isinstance(item,dict) or not isinstance(item.get("msg"),str) or not isinstance(item.get("title"),str):
            raise ValueError("invalid notification item")
        if "created_at" in item and (not numeric(item["created_at"]) or item["created_at"]<0):
            raise ValueError("invalid notification time")
    if "notify_retry_at" in s and (not numeric(s["notify_retry_at"]) or s["notify_retry_at"]<0):
        raise ValueError("invalid notification retry time")
    if "notify_failures" in s and (type(s["notify_failures"]) is not int or not 0<=s["notify_failures"]<=20):
        raise ValueError("invalid notification retry counter")
    if "gross_daily_loss" in s and (not numeric(s["gross_daily_loss"]) or s["gross_daily_loss"]<0):
        raise ValueError("invalid daily loss counter")
    if "risk_day" in s and not isinstance(s["risk_day"],str):
        raise ValueError("invalid risk date")

def save_state(s):
    validate_state(s)
    tmp=STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s,indent=2)+"\n",encoding="utf-8")
    tmp.replace(STATE)

def notify(message, title="Crypto research alert"):
    topic=os.environ.get("NTFY_TOPIC","").strip()
    if not topic:
        print("Phone alerts disabled: set NTFY_TOPIC. Console only.")
        return False
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}",topic):
        raise ValueError("NTFY_TOPIC must be a random 20-128 character topic")
    # Never print topic or notification endpoint.
    request("https://ntfy.sh/"+topic, message.encode("utf-8"),
            {"Title":title,"Content-Type":"text/plain; charset=utf-8"})
    return True

def enqueue(s, msg, title):
    s["outbox"].append({"msg":msg,"title":title,"created_at":time.time()})

def retry_seconds(error, failures, now):
    # Respect any service-provided Retry-After; never retry in a tight loop.
    code=error.code if isinstance(error,HTTPError) else None
    base=900 if code==429 else 300
    delay=min(21600,base*2**min(failures-1,6))
    if isinstance(error,HTTPError) and error.headers:
        value=error.headers.get("Retry-After","")
        try:
            if not value.isascii() or not value.isdigit():
                date=parsedate_to_datetime(value)
                if date.tzinfo is None:
                    date=date.replace(tzinfo=timezone.utc)
                seconds=math.ceil(date.timestamp()-now)
            else:
                seconds=int(value)
            if 0<=seconds<=315360000:
                delay=max(delay,seconds)
        except (AttributeError,ValueError,TypeError,OverflowError):
            pass
    return delay

def notification_failure(s,error,now):
    s["notify_failures"]=min(20,s.get("notify_failures",0)+1)
    delay=retry_seconds(error,s["notify_failures"],now)
    s["notify_retry_at"]=now+delay
    code=f"HTTP {error.code}" if isinstance(error,HTTPError) else type(error).__name__
    print(f"Phone alert deferred ({code}); retry in at least {delay} seconds. Queued alerts retained.",flush=True)
    save_state(s)

def deliver(s):
    if not s["outbox"]: return
    if time.time()<s.get("notify_retry_at",0):
        print("Phone notification cooldown active; pending messages retained.",flush=True)
        return
    # One bounded batch per scan; no immediate retries. A delayed alert is historical.
    for _ in range(min(3,len(s["outbox"]))):
        item=s["outbox"][0]
        age=time.time()-item.get("created_at",0)
        msg=item["msg"]
        if "created_at" not in item or age>600:
            msg="DELAYED / HISTORICAL PAPER ALERT - not a current trading signal.\n"+msg
        try:
            if not notify(msg,item["title"]):
                notification_failure(s,RuntimeError("Notification topic not configured"),time.time())
                return
        except Exception as e:
            notification_failure(s,e,time.time())
            return
        print(msg,flush=True)
        s["outbox"].pop(0)
        s.pop("notify_retry_at",None)
        s.pop("notify_failures",None)
        save_state(s)


def process(s,pair,rows,decision_time=None):
    stamp=rows[-1][0]
    decision_time=stamp+300 if decision_time is None else decision_time
    m=metrics(rows)
    p=m["price"]
    print(f"{utc(stamp+300)} {pair}: {p:.4f} RSI {m['rsi']:.1f} volume {m['volume']:.2f}x; {'setup' if m['signal'] else 'watch'}",flush=True)
    if stamp<=s["last_candle"].get(pair,0): return
    s["last_candle"][pair]=stamp
    pos=s["positions"].get(pair)
    if pos:
        # Only use completed close; no assumption that an intrabar order filled.
        if p<=pos["stop"] or p>=pos["target"]:
            reason="STOP threshold" if p<=pos["stop"] else "TARGET threshold"
            value=proceeds(pos["qty"],p)
            pnl=value-SIZE
            s["cash"]+=value
            s["closed"]+=1
            s["realized"]+=pnl
            record_exit(s,pnl,decision_time)
            del s["positions"][pair]
            enqueue(s,f"{pair} | SIMULATED SELL ({reason})\n{utc(stamp+300)}\nObserved exit reference: ${p:,.4f}\nPaper entry: ${pos['entry']:,.4f}\nTake profit: ${pos['target']:,.4f} (+{TARGET:.0%})\nStop loss: ${pos['stop']:,.4f} (-{STOP:.0%})\nEstimated net P/L: {pnl:+.2f} USD\nCoinbase public data; not a Robinhood fill. No order placed.",f"PAPER SELL | {pair}")
        return
    # Never open a new hypothetical position on a missed/stale candle.
    if decision_time-(stamp+300)>300:
        print(f"{pair}: delayed candle; new entries skipped")
        return
    if not m["signal"] or s["cash"]+1e-9<SIZE: return
    target,stop=p*(1+TARGET),p*(1-STOP)
    gain,loss=net(p,target),net(p,stop)
    if gain<=0 or loss>=0 or gain/abs(loss)<0.5: return
    allowed, why = allow_entry(s,pair,SIZE,-loss,decision_time,
        lambda pos: pos.get("cost",SIZE)-proceeds(pos["qty"],pos["stop"]))
    if not allowed:
        print(f"{pair}: risk gate blocked simulated entry ({why})")
        return
    s["cash"]-=SIZE
    s["positions"][pair]={"entry":p,"target":target,"stop":stop,"qty":quantity(p),"time":stamp+300,"cost":SIZE}
    enqueue(s,f"{pair} | SIMULATED BUY\n{utc(stamp+300)} | Coinbase 5m closed candle\nEntry reference: ${p:,.4f}\nTake profit: ${target:,.4f} (+{TARGET:.0%})\nStop loss: ${stop:,.4f} (-{STOP:.0%})\n$5 simulated total outlay; net target P/L {gain:+.2f}, net stop P/L {loss:+.2f} USD\nEMA9 > EMA21, RSI {m['rsi']:.1f}, volume {m['volume']:.2f}x, 20-bar breakout. Unvalidated rule. Verify Robinhood quote and costs. No order placed.",f"PAPER BUY | {pair}")

def scan():
    # Fail closed if an unsupported live mode is requested.
    if os.getenv("TRADING_MODE","simulation").strip().lower() != "simulation":
        raise RuntimeError("Only simulation mode is implemented")
    s=load_state()
    now=time.time()
    rollover(s,now)
    ok=0
    for pair in PAIRS:
        try:
            rows=candles(pair,now)
            candidate=copy.deepcopy(s)
            process(candidate,pair,rows,decision_time=now)
            validate_state(candidate)
            s=candidate
            ok+=1
        except Exception as e:
            print(f"{pair}: scan skipped ({type(e).__name__})",flush=True)
    day=utc(now)[:10]
    if s["heartbeat"]!=day:
        s["heartbeat"]=day
        enqueue(s,f"Bot status {utc(now)}: {ok}/3 markets scanned, {len(s['positions'])} simulated open, {s['closed']} closed, simulated cash ${s['cash']:.2f}, realized P/L ${s['realized']:+.2f}. Not continuous monitoring. No orders placed.","Crypto bot status")
    save_state(s)
    print(f"SIMULATION ONLY: {ok}/3 markets scanned; cash ${s['cash']:.2f}; "
          f"{len(s['positions'])} open; {s['closed']} closed; realized P/L ${s['realized']:+.2f}.",
          flush=True)
    deliver(s)
    if not ok: raise RuntimeError("All markets unavailable")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--once",action="store_true")
    group.add_argument("--test-notification",action="store_true")
    group.add_argument("--new-topic",action="store_true")
    args=parser.parse_args()
    if args.new_topic:
        print("crypto-"+secrets.token_hex(24)); return
    if args.test_notification:
        state=load_state()
        if time.time()<state.get("notify_retry_at",0):
            raise SystemExit("Notification test deferred: active delivery cooldown.")
        try:
            if not notify("TEST ONLY - PAPER BUY example\nEntry: $100.00\nTake profit: $105.00 (+5%)\nStop loss: $98.00 (-2%)\n$5 virtual position. No order placed.","Crypto bot notification test"):
                raise SystemExit("Notification test failed: NTFY_TOPIC is missing.")
        except HTTPError as e:
            wait=retry_seconds(e,1,time.time())
            raise SystemExit(f"Phone test failed: HTTP {e.code}; retry no sooner than {wait} seconds.") from None
        except (OSError,ValueError) as e:
            raise SystemExit(f"Phone test failed: {type(e).__name__}.") from None
        print("Notification service accepted test message. Confirm receipt on your iPhone.")
        return
    while True:
        started=time.monotonic()
        try: scan()
        except Exception as e:
            print("Scan error:",type(e).__name__,flush=True)
            if args.once: sys.exit(1)
        if args.once: return
        time.sleep(max(0,INTERVAL-(time.monotonic()-started)))
if __name__=="__main__":
    try: main()
    except KeyboardInterrupt: print("\nStopped.")


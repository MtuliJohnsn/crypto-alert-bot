#!/usr/bin/env python3
"""Read-only five-minute crypto research alerts. Python 3.10+, standard library."""
import argparse
import json
import math
import os
import re
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from urllib.request import Request, urlopen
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

def request(url, data=None, headers=None):
    req = Request(url, data=data, headers={"User-Agent": "personal-crypto-alerts/1.0", **(headers or {})})
    with urlopen(req, timeout=20) as response:
        return response.read()

def candles(pair, now):
    raw = json.loads(request(f"{API}/products/{pair}/candles?granularity=300"))
    rows = sorted([r for r in raw if len(r) >= 6 and r[0]+300 <= now], key=lambda r:r[0])
    rows = rows[-100:]
    if len(rows) < 60 or now - (rows[-1][0]+300) > 600:
        raise ValueError("insufficient or stale completed candles")
    if any(b[0]-a[0] != 300 for a,b in zip(rows,rows[1:])):
        raise ValueError("missing or duplicate candle interval")
    if any(not all(math.isfinite(float(v)) for v in r[:6]) or min(r[1:5])<=0 or r[5]<0 for r in rows):
        raise ValueError("invalid price/volume")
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
    if s.get("version")!=1: raise ValueError("unsupported state version")
    return s

def save_state(s):
    tmp=STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s,indent=2)+"\n",encoding="utf-8")
    tmp.replace(STATE)

def notify(message, title="Crypto research alert"):
    topic=os.environ.get("NTFY_TOPIC","").strip()
    if not topic:
        print("Phone alerts disabled: set NTFY_TOPIC. Console only.")
        return
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}",topic):
        raise ValueError("NTFY_TOPIC must be a random 20-128 character topic")
    # Never print topic or notification endpoint.
    request("https://ntfy.sh/"+topic, message.encode("utf-8"),
            {"Title":title,"Content-Type":"text/plain; charset=utf-8"})

def enqueue(s, msg, title):
    s["outbox"].append({"msg":msg,"title":title})

def deliver(s):
    while s["outbox"]:
        item=s["outbox"][0]
        try:
            notify(item["msg"],item["title"])
        except Exception as e:
            print("Notification failed:",type(e).__name__,"(will retry)")
            return
        print(item["msg"],flush=True)
        s["outbox"].pop(0)
        save_state(s)

def process(s,pair,rows):
    stamp=rows[-1][0]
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
            record_exit(s,pnl,stamp+300)
            del s["positions"][pair]
            enqueue(s,f"{pair} | SIMULATED EXIT ({reason})\n{utc(stamp+300)}\nObserved candle close: ${p:,.4f}\nOriginal reference: ${pos['entry']:,.4f}\nEstimated net P/L: {pnl:+.2f} USD\nCoinbase public data; not a Robinhood fill. No order placed.","Crypto exit watch")
        return
    if not m["signal"] or s["cash"]+1e-9<SIZE: return
    target,stop=p*(1+TARGET),p*(1-STOP)
    gain,loss=net(p,target),net(p,stop)
    if gain<=0 or loss>=0 or gain/abs(loss)<0.5: return
    allowed, why = allow_entry(s,pair,SIZE,-loss,stamp+300,
        lambda pos: pos.get("cost",SIZE)-proceeds(pos["qty"],pos["stop"]))
    if not allowed:
        print(f"{pair}: risk gate blocked simulated entry ({why})")
        return
    s["cash"]-=SIZE
    s["positions"][pair]={"entry":p,"target":target,"stop":stop,"qty":quantity(p),"time":stamp+300,"cost":SIZE}
    enqueue(s,f"{pair} | HYPOTHETICAL ENTRY WATCH\n{utc(stamp+300)} | Coinbase 5m closed candle\nReference: ${p:,.4f}\nTarget: ${target:,.4f} (+{TARGET:.0%})\nStop threshold: ${stop:,.4f} (-{STOP:.0%})\n$5 simulated total outlay; net target P/L {gain:+.2f}, net stop P/L {loss:+.2f} USD\nEMA9 > EMA21, RSI {m['rsi']:.1f}, volume {m['volume']:.2f}x, 20-bar breakout. Unvalidated rule. Verify Robinhood quote and costs. No order placed.","Crypto entry watch")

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
            process(s,pair,rows)
            ok+=1
        except Exception as e:
            print(f"{pair}: scan skipped ({type(e).__name__})",flush=True)
    day=utc(now)[:10]
    if s["heartbeat"]!=day:
        s["heartbeat"]=day
        enqueue(s,f"Bot status {utc(now)}: {ok}/3 markets scanned, {len(s['positions'])} simulated open, {s['closed']} closed, simulated cash ${s['cash']:.2f}, realized P/L ${s['realized']:+.2f}. Not continuous monitoring. No orders placed.","Crypto bot status")
    save_state(s)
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
        notify("Test alert: phone channel configured. No market trade or account connection.","Crypto bot test"); return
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


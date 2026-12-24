"""Fault-injection order lifecycle model. NO broker client or network calls.
Intentionally models one position; not an executable trading strategy.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from uuid import uuid4

D=Decimal
class Blocked(ValueError): pass

def positive(value, zero=False):
    try:
        v=D(str(value))
        if not v.is_finite() or v<0 or (not zero and v==0): raise ValueError()
        return v
    except (InvalidOperation,ValueError,TypeError): raise Blocked("bad numeric field") from None

@dataclass
class Order:
    key:str
    side:str
    requested:D
    filled:D=D(0)
    state:str="unknown"

class OrderLab:
    """Model-only intent and fill reconciliation. No actual order methods."""
    def __init__(self):
        self.cash=D(20); self.position=D(0);self.cost=D(0)
        self.pending=None;self.seen=set();self.entry=None

    def buy_intent(self, size, estimate, quote_age, bid, ask):
        size=positive(size);estimate=positive(estimate)
        if self.pending or self.position or size>D(5) or size>self.cash or estimate>size:
            raise Blocked("existing exposure or budget")
        if not 0<=quote_age<=30 or positive(bid)>positive(ask):
            raise Blocked("invalid quote")
        self.pending=Order(str(uuid4()),"buy",size)
        return self.pending.key

    def exit_intent(self, price, quote_age, bid, ask):
        if self.pending or not self.position or self.entry is None:
            raise Blocked("unreconciled order or no position")
        if not 0<=quote_age<=30 or positive(bid)>positive(ask):
            raise Blocked("invalid quote")
        price=positive(price)
        if not (price>=self.entry*D("1.05") or price<=self.entry*D(".98")):
            return None
        self.pending=Order(str(uuid4()),"sell",self.position)
        return self.pending.key

    def reconcile_fill(self,key,fill_id,qty,price,fee):
        if not self.pending or self.pending.key!=key:
            raise Blocked("unmatched order; manual reconciliation")
        marker=(key,fill_id)
        if marker in self.seen: return
        if not fill_id: raise Blocked("missing fill ID")
        qty=positive(qty);price=positive(price);fee=positive(fee,True)
        o=self.pending
        if o.side=="buy":
            outlay=qty*price+fee
            if self.cost+outlay>o.requested or outlay>self.cash:
                raise Blocked("over-budget actual fill; halt/manual reconciliation")
            self.position+=qty;self.cash-=outlay;self.cost+=outlay
            self.entry=((self.entry or D(0))*o.filled+qty*price)/(o.filled+qty)
        else:
            if qty>self.position or o.filled+qty>o.requested or fee>qty*price:
                raise Blocked("invalid sell execution")
            self.cash+=qty*price-fee;self.position-=qty
            if not self.position: self.entry=None;self.cost=D(0)
        o.filled+=qty;self.seen.add(marker);o.state="partial"

    def terminal(self,key,state):
        if not self.pending or self.pending.key!=key or state not in ("filled","canceled","rejected"):
            raise Blocked("unconfirmed terminal state")
        if state=="filled" and (not self.pending.filled or (self.pending.side=="sell" and self.pending.filled!=self.pending.requested)):
            raise Blocked("missing fills")
        self.pending=None

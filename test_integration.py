import base64
import os
import unittest
from unittest.mock import patch, Mock
from datetime import datetime, timezone
from decimal import Decimal
import bot
import risk
from robinhood_api import RobinhoodQuoteAdapter, checked_quote, BASE, PATH

NOW = 1760000000
TS = datetime.fromtimestamp(NOW,timezone.utc)
def row(symbol="BTC-USD", **kw):
    return {"symbol":symbol,"bid_inclusive_of_sell_spread":99.9,
            "ask_inclusive_of_buy_spread":100.1,"timestamp":TS.isoformat(), **kw}

class AdapterTests(unittest.TestCase):
    def test_signed_get_only(self):
        signer=Mock(return_value=b"mock")
        transport=Mock(return_value={"results":[row()]})
        client=RobinhoodQuoteAdapter("test-key",signer,transport,lambda:NOW)
        q=client.quotes(["BTC-USD"])["BTC-USD"]
        path=PATH+"?symbol=BTC-USD"
        signer.assert_called_once_with(f"test-key{NOW}{path}GET".encode())
        transport.assert_called_once_with("GET",BASE+path,{"x-api-key":"test-key","x-timestamp":str(NOW),"x-signature":base64.b64encode(b"mock").decode()})
        self.assertEqual(q.spread_fraction,Decimal("0.002"))
    def test_stale_rejected(self):
        with self.assertRaises(ValueError):
            checked_quote(row(timestamp="2020-01-01T00:00:00Z"),TS)
    def test_crossed_or_nan_rejected(self):
        for v in (101,"NaN",0):
            with self.assertRaises(ValueError):
                checked_quote(row(bid_inclusive_of_sell_spread=v),TS)
    def test_invalid_symbol_no_transport(self):
        transport=Mock()
        with self.assertRaises(ValueError):
            RobinhoodQuoteAdapter("fake",Mock(),transport,lambda:NOW).quotes(["DOGE-USD"])
        transport.assert_not_called()
    def test_missing_quote_rejected(self):
        client=RobinhoodQuoteAdapter("fake", Mock(return_value=b"x"), Mock(return_value={"results":[]}),lambda:NOW)
        with self.assertRaises(ValueError): client.quotes(["BTC-USD"])

class RiskTests(unittest.TestCase):
    def setUp(self):
        self.s=bot.new_state()
    def allowed(self,**kwargs):
        args=dict(s=self.s,pair="BTC-USD",size=5,planned_loss=.2,timestamp=NOW,stop_loss_estimate=lambda p:.2)
        args.update(kwargs)
        return risk.allow_entry(**args)[0]
    def test_default(self): self.assertTrue(self.allowed())
    def test_daily_loss_and_next_day_reset(self):
        risk.record_exit(self.s,-.9,NOW)
        self.assertFalse(self.allowed())
        self.assertTrue(self.allowed(timestamp=NOW+86400))
    def test_gains_do_not_erase_loss(self):
        risk.record_exit(self.s,-.9,NOW)
        risk.record_exit(self.s,1.2,NOW)
        self.assertFalse(self.allowed())
    def test_max_size_and_cash(self):
        self.assertFalse(self.allowed(size=6))
        self.s["cash"]=4
        self.assertFalse(self.allowed())
    def test_duplicate_and_max_positions(self):
        self.s["positions"]={"BTC-USD":{"cost":5}}
        self.assertFalse(self.allowed())
        self.s["positions"]["ETH-USD"]={"cost":5}
        self.assertFalse(self.allowed(pair="SOL-USD"))
    def test_pause_still_allows_exit(self):
        with patch("bot.metrics",return_value=dict(price=100,signal=True,rsi=60,volume=2)):
            bot.process(self.s,"BTC-USD",[[300,99,101,100,100,10]])
        with patch.dict(os.environ,{"PAUSE_ENTRIES":"1"}), patch("bot.metrics",return_value=dict(price=106,signal=True,rsi=60,volume=2)):
            bot.process(self.s,"ETH-USD",[[600,99,106,100,106,10]])
            bot.process(self.s,"BTC-USD",[[600,99,106,100,106,10]])
        self.assertEqual(self.s["positions"],{})
        self.assertGreater(self.s["realized"],0)
        self.assertEqual(self.s["closed"],1)
    def test_gap_stop_records_observed_loss(self):
        with patch("bot.metrics",return_value=dict(price=100,signal=True,rsi=60,volume=2)):
            bot.process(self.s,"BTC-USD",[[300,99,101,100,100,10]])
        with patch("bot.metrics",return_value=dict(price=70,signal=False,rsi=20,volume=2)):
            bot.process(self.s,"BTC-USD",[[600,69,101,100,70,10]])
        self.assertGreater(self.s["gross_daily_loss"],1)
        self.assertFalse(self.allowed(timestamp=900))
    def test_live_mode_rejected_before_any_io(self):
        with patch.dict(os.environ,{"TRADING_MODE":"live"}), patch("bot.load_state") as load, patch("bot.candles") as candles:
            with self.assertRaises(RuntimeError): bot.scan()
            load.assert_not_called()
            candles.assert_not_called()

if __name__=="__main__": unittest.main()

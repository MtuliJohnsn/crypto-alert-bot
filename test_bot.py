import unittest
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
import bot

class Tests(unittest.TestCase):
    def test_costs(self):
        self.assertAlmostEqual(bot.net(100,105),0.1408,delta=.002)
        self.assertLess(bot.net(100,100),0)
        self.assertLess(bot.net(100,98),-.1)
    def test_indicators_flat(self):
        self.assertEqual(bot.rsi([100]*50),50)
        self.assertEqual(bot.ema([100]*50,21),100)
    def test_simulated_lifecycle(self):
        s=bot.new_state()
        rows=[[300,99,101,100,100,10]]
        with patch("bot.metrics",return_value=dict(price=100,signal=True,rsi=60,volume=2)):
            bot.process(s,"BTC-USD",rows)
            bot.process(s,"BTC-USD",rows)
        self.assertEqual(s["cash"],15)
        self.assertEqual(len(s["outbox"]),1)
        with patch("bot.metrics",return_value=dict(price=97,signal=False,rsi=40,volume=1)):
            bot.process(s,"BTC-USD",[[600,96,101,100,97,10]])
        self.assertEqual(s["closed"],1)
        self.assertLess(s["cash"],20)
        self.assertEqual(len(s["positions"]),0)
    def test_budget(self):
        s=bot.new_state()
        s["cash"]=4
        with patch("bot.metrics",return_value=dict(price=100,signal=True,rsi=60,volume=2)):
            bot.process(s,"BTC-USD",[[300,99,101,100,100,10]])
        self.assertFalse(s["positions"])
    def test_no_signal(self):
        s=bot.new_state()
        with patch("bot.metrics",return_value=dict(price=100,signal=False,rsi=60,volume=2)):
            bot.process(s,"BTC-USD",[[300,99,101,100,100,10]])
        self.assertFalse(s["positions"])

class CloudTests(unittest.TestCase):
    NOW=300*100+10
    def rows(self):
        return [[300*i,99,101,100,100,10] for i in range(1,100)]
    def test_candles_accept_complete_reversed_rows(self):
        rows=self.rows()
        with patch("bot.request",return_value=json.dumps(list(reversed(rows))).encode()):
            self.assertEqual(bot.candles("BTC-USD",self.NOW),rows)
    def test_candles_reject_bad_ohlc_or_duplicate_or_stale(self):
        for bad in ("crossed","duplicate","stale","nan","wrong_shape"):
            rows=self.rows()
            if bad=="crossed": rows[-1][1]=102
            if bad=="duplicate": rows[-2]=rows[-1][:]
            if bad=="stale": rows=rows[:-3]
            if bad=="nan": rows[-1][4]=float("nan")
            if bad=="wrong_shape": rows[-1]=["bad"]
            with self.subTest(bad=bad), patch("bot.request",return_value=json.dumps(rows).encode()):
                with self.assertRaises(ValueError):
                    bot.candles("BTC-USD",self.NOW)
    def test_no_brokerage_requests(self):
        with patch("bot.build_opener") as opener:
            with self.assertRaises(ValueError):
                bot.request("https://trading.robinhood.com/api/v2/crypto/trading/orders/",b"{}")
            opener.assert_not_called()
    def test_stale_signal_cannot_open_but_can_exit(self):
        s=bot.new_state()
        with patch("bot.metrics",return_value=dict(price=100,signal=True,rsi=60,volume=2)):
            bot.process(s,"BTC-USD",[[300,99,101,100,100,10]],decision_time=901)
            self.assertFalse(s["positions"])
            bot.process(s,"BTC-USD",[[600,99,101,100,100,10]],decision_time=901)
            self.assertIn("BTC-USD",s["positions"])
        with patch("bot.metrics",return_value=dict(price=96,signal=False,rsi=40,volume=1)):
            bot.process(s,"BTC-USD",[[900,95,101,100,96,10]],decision_time=1600)
            self.assertEqual(s["closed"],1)
    def test_state_validation_and_round_trip(self):
        with tempfile.TemporaryDirectory() as d, patch("bot.STATE",Path(d)/"state.json"):
            s=bot.new_state()
            bot.save_state(s)
            self.assertEqual(bot.load_state(),s)
            s["cash"]=float("nan")
            with self.assertRaises(ValueError): bot.save_state(s)
            self.assertEqual(bot.load_state()["cash"],20)
            bad=bot.new_state(); bad["cash"]=999
            bot.STATE.write_text(json.dumps(bad))
            with self.assertRaises(ValueError): bot.load_state()
    def test_cloud_scan_roundtrip_and_alerts(self):
        with tempfile.TemporaryDirectory() as d, patch("bot.STATE",Path(d)/"state.json"), \
             patch("bot.time.time",return_value=self.NOW), patch("bot.candles",return_value=self.rows()), \
             patch("bot.metrics",return_value=dict(price=100,signal=True,rsi=60,volume=2)), \
             patch("bot.notify",return_value=True) as notify, patch.dict(os.environ,{"TRADING_MODE":"simulation","PAUSE_ENTRIES":""}):
            bot.scan()
            s=bot.load_state()
            self.assertEqual(s["cash"],10)
            self.assertEqual(len(s["positions"]),2)
            self.assertEqual(s["outbox"],[])
            self.assertEqual(notify.call_count,3)
            bot.scan()
            self.assertEqual(bot.load_state(),s)
            self.assertEqual(notify.call_count,3)
    def test_notification_transport_only_topic_and_no_secret_in_message(self):
        topic="abcde"*8
        with patch.dict(os.environ,{"NTFY_TOPIC":topic}), patch("bot.request") as req:
            self.assertTrue(bot.notify("SIMULATION","Test"))
            req.assert_called_once_with("https://ntfy.sh/"+topic,b"SIMULATION",{"Title":"Test","Content-Type":"text/plain; charset=utf-8"})
        with patch.dict(os.environ,{"NTFY_TOPIC":""}), patch("bot.request") as req:
            self.assertFalse(bot.notify("SIMULATION"))
            req.assert_not_called()
    def test_failed_notification_remains_queued(self):
        with tempfile.TemporaryDirectory() as d, patch("bot.STATE",Path(d)/"state.json"), patch("bot.notify",side_effect=OSError):
            s=bot.new_state(); bot.enqueue(s,"SIMULATION","Test")
            bot.save_state(s)
            bot.deliver(s)
            self.assertEqual(len(bot.load_state()["outbox"]),1)
    def test_missing_phone_topic_does_not_report_test_success(self):
        with patch.dict(os.environ,{"NTFY_TOPIC":""}), patch("sys.argv",["bot.py","--test-notification"]):
            with self.assertRaises(SystemExit): bot.main()
    def test_estimated_thresholds_include_costs(self):
        self.assertAlmostEqual(bot.net(100,105),.1408,delta=.002)
        self.assertAlmostEqual(bot.net(100,98),-.202,delta=.003)

if __name__=="__main__": unittest.main()


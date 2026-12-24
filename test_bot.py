import unittest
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

if __name__=="__main__": unittest.main()

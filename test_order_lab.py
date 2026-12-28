import unittest
from decimal import Decimal as D
from order_lab import OrderLab,Blocked

class LabTests(unittest.TestCase):
    def setUp(self): self.l=OrderLab()
    def entry(self):
        l=self.l;k=l.buy_intent(5,5,1,99,100)
        l.reconcile_fill(k,"one",".049",100,".05");l.terminal(k,"filled")
        return k
    def test_buy_budget_and_unknown_state(self):
        with self.assertRaises(Blocked): self.l.buy_intent(6,6,1,99,100)
        k=self.l.buy_intent(5,5,1,99,100)
        with self.assertRaises(Blocked): self.l.buy_intent(5,5,1,99,100)
        with self.assertRaises(Blocked): self.l.terminal(k,"unknown")
    def test_duplicates_and_partial_buy(self):
        l=self.l;k=l.buy_intent(5,5,1,99,100)
        l.reconcile_fill(k,"a",".01",100,".01");l.reconcile_fill(k,"a",".01",100,".01")
        self.assertEqual(l.position,D(".01"))
        with self.assertRaises(Blocked): l.exit_intent(105,1,104,105)
        l.reconcile_fill(k,"b",".02",100,".02");l.terminal(k,"canceled")
        self.assertEqual(l.position,D(".03"))
    def test_take_profit_and_stop_loss(self):
        for price in (105,98):
            self.l=OrderLab();self.entry();l=self.l
            self.assertIsNone(l.exit_intent(104.99,1,104,105))
            k=l.exit_intent(price,1,price,price)
            l.reconcile_fill(k,"sell",".049",price,".05");l.terminal(k,"filled")
            self.assertEqual(l.position,0)
            self.assertEqual(l.cash>D(20),price==105)
    def test_partial_exit_and_no_oversell(self):
        self.entry();l=self.l;k=l.exit_intent(98,1,98,99)
        l.reconcile_fill(k,"partial",".02",98,".02")
        with self.assertRaises(Blocked):l.reconcile_fill(k,"oversell",".05",98,".02")
        with self.assertRaises(Blocked):l.terminal(k,"filled")
        l.terminal(k,"canceled")
        self.assertEqual(l.position,D(".029"))
        self.assertIsNotNone(l.exit_intent(97,1,97,98))
    def test_close_timeout_blocks_new_exit_and_entry(self):
        self.entry();l=self.l;l.exit_intent(98,1,98,99)
        with self.assertRaises(Blocked):l.exit_intent(97,1,97,98)
        with self.assertRaises(Blocked):l.buy_intent(5,5,1,99,100)
    def test_stale_crossed_data_and_inconsistent_fill(self):
        l=self.l
        for age,bid,ask in [(31,99,100),(1,101,100),(1,0,100)]:
            with self.assertRaises(Blocked):l.buy_intent(5,5,age,bid,ask)
        k=l.buy_intent(5,5,1,99,100)
        with self.assertRaises(Blocked):l.reconcile_fill(k,"bad",1,100,0)
        self.assertEqual(l.cash,20)
        self.assertEqual(l.pending.key,k)

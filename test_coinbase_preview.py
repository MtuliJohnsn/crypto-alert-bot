import io,json,unittest
from unittest.mock import Mock
from datetime import datetime,timezone,timedelta
from decimal import Decimal as D
from coinbase_preview import *

class Response(io.BytesIO):status=200
def resp(data):return Response(json.dumps(data).encode())
class CoinbaseTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,24,tzinfo=timezone.utc)
        self.product=dict(product_id="BTC-USD",product_type="SPOT",status="online",trading_disabled=False,cancel_only=False,view_only=False,price_increment=".01",base_increment=".0001",base_min_size=".0001",base_max_size="100",quote_min_size=".50",quote_max_size="10000")
        self.ticker=dict(time=self.now.isoformat(),bid="99.99",ask="100")
        self.plan=make_plan("BTC-USD",self.product,self.ticker,self.now)
    def test_exact_thresholds_and_budget(self):
        self.assertEqual((self.plan.entry,self.plan.target,self.plan.stop,self.plan.qty),(D(100),D(105),D(98),D(".049")))
        self.assertEqual(self.plan.body()["side"],"BUY")
        self.assertNotIn("base_size",self.plan.body()["attached_order_configuration"]["trigger_bracket_gtc"])
        self.assertNotIn("leverage",self.plan.body())
    def test_min_size_applies_to_stop_as_well(self):
        with self.assertRaises(Rejected):make_plan("BTC-USD",dict(self.product,quote_min_size="4.85"),self.ticker,self.now)
    def test_rejects_stale_crossed_unavailable_markets(self):
        for t in (dict(self.ticker,bid="101"),dict(self.ticker,time=(self.now-timedelta(seconds=31)).isoformat())):
            with self.assertRaises(Rejected):make_plan("BTC-USD",self.product,t,self.now)
        for p in (dict(self.product,trading_disabled=True),dict(self.product,product_type="FUTURE"),dict(self.product,view_only=True)):
            with self.assertRaises(Rejected):make_plan("BTC-USD",p,self.ticker,self.now)
    def sample(self):
        return dict(order_total="4.95",commission_total=".05",errs=[],warning=["UNKNOWN"],quote_size="4.9",base_size=".049",best_bid="99.99",best_ask="100")
    def test_preview_fee_cap(self):
        self.assertEqual(validate_preview(self.plan,self.sample()),(D("4.95"),D(".05")))
        for item in (dict(commission_total=".20",order_total="5.10"),dict(errs=["INSUFFICIENT_FUND"]),dict(warning=["UNKNOWN_NEW_WARNING"]),dict(base_size=".05"),dict(best_bid="101"),dict(leverage="2")):
            with self.subTest(item=item),self.assertRaises(Rejected):validate_preview(self.plan,dict(self.sample(),**item))
    def test_blocks_missing_cost(self):
        item=self.sample();del item["commission_total"]
        with self.assertRaises(Rejected):validate_preview(self.plan,item)
    def test_preview_endpoint_and_hard_order_block(self):
        opener=Mock();opener.open.return_value=resp(self.sample());sign=Mock(return_value="fake")
        c=PreviewClient(sign,opener)
        c.preview(self.plan)
        req=opener.open.call_args.args[0];self.assertEqual(req.full_url,"https://api.coinbase.com"+PREVIEW);self.assertEqual(req.method,"POST")
        self.assertEqual(json.loads(req.data),self.plan.body())
        for path in (ROOT+"/orders",ROOT+"/orders/batch_cancel",ROOT+"/withdrawals"):
            with self.assertRaises(Rejected):c._request("POST",path,self.plan)
        self.assertEqual(opener.open.call_count,1)
    def test_public_ticker_never_uses_key(self):
        opener=Mock();opener.open.return_value=resp(self.ticker);sign=Mock()
        c=PreviewClient(sign,opener);c.ticker("BTC-USD")
        self.assertEqual(opener.open.call_args.args[0].full_url,"https://api.exchange.coinbase.com/products/BTC-USD/ticker")
        sign.assert_not_called()

    def test_alert_is_marked_hypothetical_and_contains_both_exits(self):
        msg=preview_message(self.plan,D("4.95"),D(".05"))
        for word in ("PREVIEW ONLY","no order placed","(+5% reference)","(-2% reference)","4.95"):
            self.assertIn(word,msg)

    def test_key_loads_current_id_and_legacy_name_with_bom(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as d:
            p=Path(d)/"key.json"
            for field in ("id","name"):
                p.write_text(json.dumps({field:"mock-key","privateKey":"-----BEGIN EC PRIVATE KEY-----\nmock"}),encoding="utf-8-sig")
                key,secret=load_credentials(p)
                self.assertEqual(key,"mock-key")
                self.assertTrue(secret.startswith("-----BEGIN"))
    def test_reject_missing_id_or_non_pem_without_printing_secret(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as d:
            p=Path(d)/"key.json"
            for obj in ({"privateKey":"SECRET"},{"id":"mock-key","privateKey":"SECRET"}):
                p.write_text(json.dumps(obj))
                with self.assertRaises(Rejected) as e:load_credentials(p)
                self.assertNotIn("SECRET",str(e.exception))

    def test_product_tradability_query_only_on_wire(self):
        opener=Mock()
        opener.open.return_value=resp(self.product)
        signer=Mock(return_value="fake")
        PreviewClient(signer,opener).product("BTC-USD")
        signer.assert_called_once_with("GET",PRODUCTS["BTC-USD"])
        self.assertEqual(opener.open.call_args.args[0].full_url,
            "https://api.coinbase.com"+PRODUCTS["BTC-USD"]+"?get_tradability_status=true")

    def test_missing_view_only_is_blocked(self):
        del self.product["view_only"]
        with self.assertRaisesRegex(Rejected,"view_only missing"):
            make_plan("BTC-USD",self.product,self.ticker,self.now)

    def test_preview_codes_without_raw_message(self):
        item=dict(self.sample(),errs=["PREVIEW_INSUFFICIENT_FUND","secret token"],message="secret token")
        with self.assertRaisesRegex(Rejected,"PREVIEW_INSUFFICIENT_FUND") as err:
            validate_preview(self.plan,item)
        self.assertNotIn("secret",str(err.exception))

    def test_missing_fee_has_specific_reason(self):
        item=self.sample()
        del item["commission_total"]
        with self.assertRaisesRegex(Rejected,"missing commission_total"):
            validate_preview(self.plan,item)

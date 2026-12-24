import io
import json
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request
from verify_robinhood import ReadOnlyClient, ACCOUNTS, QUOTES, ORIGIN, report, NoRedirect, select_local_account, check_quotes, SINGLE_QUOTES, PAIRS

class Response(io.BytesIO):
    status=200

def response(data): return Response(json.dumps(data).encode())

class VerifyTests(unittest.TestCase):
    def test_integration_get_only(self):
        opener=Mock()
        opener.open.side_effect=[
            response({"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD","account_number":"mock-sensitive"}],"next":None}),
            response({"results":[{"symbol":p,"bid":"99","ask":"100"} for p in ("BTC-USD","ETH-USD","SOL-USD")]})]
        signer=Mock(return_value=b"fake-signature")
        c=ReadOnlyClient("fake-api-key",signer,opener,lambda:123)
        self.assertEqual(report(c),(True,3))
        self.assertEqual(signer.call_args_list[0].args[0],f"fake-api-key123{ACCOUNTS}GET".encode())
        for call,path in zip(opener.open.call_args_list,(ACCOUNTS,QUOTES)):
            req=call.args[0]
            self.assertEqual(req.get_method(),"GET")
            self.assertEqual(req.full_url,ORIGIN+path)
            self.assertIsNone(req.data)
    def test_diagnostics_do_not_disclose_account_data(self):
        c=Mock()
        c.get.return_value={"results":[{"account_number":"private-identifier",
                                        "status":"inactive","buying_power":"12345"}]}
        progress=[]
        with self.assertRaisesRegex(ValueError,"No active USD crypto account"):
            report(c,progress.append)
        self.assertIn("PASS: Account endpoint returned HTTP 200.",progress)
        self.assertNotIn("private-identifier"," ".join(progress))
        self.assertNotIn("12345"," ".join(progress))
        c.get.assert_called_once_with(ACCOUNTS)
    def test_missing_quote_diagnostic(self):
        c=Mock()
        c.get.side_effect=[{"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD"}]},
                           {"results":[{"symbol":"BTC-USD","bid":99,"ask":100}]}]
        with self.assertRaisesRegex(ValueError,"Missing requested quotes: ETH-USD, SOL-USD"):
            report(c)
    def test_multi_account_requires_explicit_selection(self):
        c=Mock()
        c.get.return_value={"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD"},
                                       {"status":"active","buying_power":"0","buying_power_currency":"USD"}]}
        with self.assertRaisesRegex(ValueError,"explicit selection"):
            report(c)
        c.get.assert_called_once_with(ACCOUNTS)
    def test_multi_account_selects_only_chosen_balance(self):
        c=Mock()
        c.get.side_effect=[{"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD"},
                                       {"status":"active","buying_power":"0","buying_power_currency":"USD"}]},
                           {"results":[{"symbol":p,"bid":99,"ask":100} for p in ("BTC-USD","ETH-USD","SOL-USD")]}]
        self.assertEqual(report(c,select_account=lambda accounts:1),(False,3))
    def test_invalid_account_choice_fails_closed(self):
        c=Mock()
        c.get.return_value={"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD"}]*2}
        for index in (None,-1,2,True,"1"):
            with self.assertRaisesRegex(ValueError,"cancelled or invalid"):
                report(c,select_account=lambda accounts:index)
        self.assertTrue(all(call.args==(ACCOUNTS,) for call in c.get.call_args_list))
    def test_local_account_menu_masks_identifiers_and_amounts(self):
        accounts=[{"account_number":"SECRET1234","buying_power":"34.56"},
                  {"account_number":"SECRET5678","buying_power":"0"}]
        with patch("builtins.input",return_value="2"), patch("builtins.print") as output:
            self.assertEqual(select_local_account(accounts),1)
            lines=str(output.call_args_list)
            self.assertIn("1234",lines)
            self.assertIn("5678",lines)
            self.assertNotIn("SECRET",lines)
            self.assertNotIn("34.56",lines)
        with patch("builtins.input",return_value=""), patch("builtins.print"):
            with self.assertRaisesRegex(ValueError,"cancelled or invalid"):
                select_local_account(accounts)
    def test_quote_diagnostic_distinguishes_missing_null_crossed(self):
        rows=[{"symbol":"BTC-USD","bid_inclusive_of_sell_spread":99,"ask":101},
              {"symbol":"ETH-USD","bid":None,"ask":"secret-value"},
              {"symbol":"SOL-USD","bid":101,"ask":100}]
        progress=[]
        with self.assertRaisesRegex(ValueError,"BTC-USD: bid missing") as cm:
            check_quotes({"results":rows},progress.append)
        self.assertIn("legacy spread-inclusive",str(cm.exception))
        self.assertIn("ETH-USD: bid is null, ask is not a finite numeric price",str(cm.exception))
        self.assertIn("SOL-USD: crossed quote",str(cm.exception))
        self.assertNotIn("secret-value",str(cm.exception)+" ".join(progress))
    def test_quote_retry_recovers_only_with_valid_prices(self):
        c=Mock(); pause=Mock()
        good=[{"symbol":p,"bid":99,"ask":100} for p in ("BTC-USD","ETH-USD","SOL-USD")]
        bad=[dict(q) for q in good]; bad[0]["ask"]=0
        c.get.side_effect=[{"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD"}]},
                           {"results":bad},{"results":good}]
        self.assertEqual(report(c,quote_attempts=3,pause=pause),(True,3))
        self.assertEqual([x.args[0] for x in c.get.call_args_list],[ACCOUNTS,QUOTES,QUOTES])
        pause.assert_called_once_with(2)
    def test_quote_retry_stops_after_three_failures(self):
        c=Mock(); pause=Mock()
        bad={"results":[{"symbol":p,"bid":101,"ask":100} for p in ("BTC-USD","ETH-USD","SOL-USD")]}
        c.get.side_effect=[{"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD"}]}]+[bad]*3
        with self.assertRaisesRegex(ValueError,"crossed quote"):
            report(c,quote_attempts=3,pause=pause)
        self.assertEqual([x.args[0] for x in c.get.call_args_list],[ACCOUNTS,QUOTES,QUOTES,QUOTES])
        self.assertEqual(pause.call_count,2)
    def test_individual_fallback_rejects_crossed_and_summarizes(self):
        c=Mock()
        account={"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD"}]}
        bad=lambda p:{"symbol":p,"bid":101,"ask":100}
        good=lambda p:{"symbol":p,"bid":99,"ask":100}
        c.get.side_effect=[account,{"results":[bad(PAIRS[0]),bad(PAIRS[1]),good(PAIRS[2])]},
                           {"results":[bad(PAIRS[0])]},{"results":[bad(PAIRS[1])]},{"results":[good(PAIRS[2])]}]
        progress=[]
        with self.assertRaisesRegex(ValueError,"Unavailable: BTC-USD, ETH-USD"):
            report(c,progress.append,individual_fallback=True)
        self.assertIn("SUMMARY: 1/3 individual quotes validated.",progress)
        self.assertEqual([x.args[0] for x in c.get.call_args_list],
                         [ACCOUNTS,QUOTES,*SINGLE_QUOTES.values()])
    def test_individual_fallback_can_validate_all_three(self):
        c=Mock()
        account={"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD"}]}
        good=lambda p:{"symbol":p,"bid":99,"ask":100}
        c.get.side_effect=[account,{"results":[]}]+[{"results":[good(p)]} for p in PAIRS]
        self.assertEqual(report(c,individual_fallback=True),(True,3))
    def test_single_quote_endpoint_get_only(self):
        opener=Mock()
        opener.open.return_value=response({"results":[]})
        c=ReadOnlyClient("fake",Mock(return_value=b"signature"),opener)
        path=SINGLE_QUOTES["SOL-USD"]
        c.get(path)
        req=opener.open.call_args.args[0]
        self.assertEqual(req.get_method(),"GET")
        self.assertEqual(req.full_url,ORIGIN+path)
        self.assertIsNone(req.data)
        with self.assertRaises(ValueError): c.get(path+"&extra=1")
    def test_order_endpoint_blocked(self):
        signer,opener=Mock(),Mock()
        c=ReadOnlyClient("fake",signer,opener)
        with self.assertRaises(ValueError): c.get("/api/v2/crypto/trading/orders/")
        signer.assert_not_called()
        opener.open.assert_not_called()
    def test_no_redirect(self):
        with self.assertRaises(HTTPError):
            NoRedirect().redirect_request(Request(ORIGIN+ACCOUNTS),None,302,"redirect",{}, "https://example.org")
    def test_failed_quote(self):
        c=Mock()
        c.get.side_effect=[{"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD"}]},
                           {"results":[{"symbol":"BTC-USD","bid":100,"ask":99}]}]
        with self.assertRaises(ValueError): report(c)
    def test_pagination_fails_closed(self):
        c=Mock(); c.get.return_value={"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD"}],"next":"page"}
        with self.assertRaises(ValueError): report(c)

class EstimateTests(unittest.TestCase):
    def setUp(self):
        from datetime import datetime, timezone
        self.now=datetime(2026,12,23,tzinfo=timezone.utc)
        self.account={"results":[{"status":"active","buying_power":"20","buying_power_currency":"USD"}]}
    def fake_client(self, cross=False, stale=False, over=False):
        from verify_robinhood import PAIR_PATHS
        from decimal import Decimal
        c=Mock()
        def get(path):
            if path==ACCOUNTS: return self.account
            for symbol in PAIRS:
                if path==PAIR_PATHS[symbol]:
                    return {"results":[{"symbol":symbol,"quote_code":"USD","is_api_tradable":True,"status":"tradable","asset_increment":"0.001","max_order_size":"100","min_order_amount":"1"}]}
                if path==SINGLE_QUOTES[symbol]:
                    return {"results":[{"symbol":symbol,"ask":"100","bid":"101"}]}
            raise AssertionError(path)
        def estimate(symbol,side,qty):
            self.assertEqual(qty,Decimal(".047"))
            price=Decimal("100") if side=="ask" else Decimal("101" if cross else "99")
            if over and side=="ask": price=Decimal("120")
            fee=price*qty*Decimal(".0095")
            total=price*qty+(fee if side=="ask" else -fee)
            return {"results":[{"symbol":symbol,"side":side,"quantity":str(qty),"timestamp":"2020-01-01T00:00:00Z" if stale else self.now.isoformat(),side:str(price),"fee_ratio":".0095","est_fee":str(fee),("est_total_cost" if side=="ask" else "est_total_credit"):str(total)}]}
        c.get.side_effect=get
        c.estimate.side_effect=estimate
        return c
    def test_crossed_indicative_quote_not_used_as_execution_price(self):
        from verify_robinhood import check_size_estimates
        c=self.fake_client()
        self.assertEqual(check_size_estimates(c,clock=lambda:self.now),3)
        self.assertEqual(c.estimate.call_count,6)
    def test_invalid_estimates_blocked(self):
        from verify_robinhood import check_size_estimates
        for settings in ({"cross":True},{"stale":True},{"over":True}):
            with self.subTest(settings=settings), self.assertRaisesRegex(ValueError,"verification incomplete"):
                check_size_estimates(self.fake_client(**settings),clock=lambda:self.now)
    def test_estimate_requests_are_get_only_and_canonical(self):
        from decimal import Decimal
        from verify_robinhood import ESTIMATE_PATH
        opener=Mock(); opener.open.return_value=response({"results":[]})
        c=ReadOnlyClient("fake",Mock(return_value=b"signature"),opener)
        c.estimate("BTC-USD","ask",Decimal(".0001"))
        req=opener.open.call_args.args[0]
        self.assertEqual(req.get_method(),"GET")
        self.assertEqual(req.full_url,ORIGIN+ESTIMATE_PATH+"symbol=BTC-USD&side=ask&quantity=0.0001")
        self.assertIsNone(req.data)
        for symbol,side,qty in (("BTC-USD&x","ask",Decimal("1")),("BTC-USD","buy",Decimal("1")),("BTC-USD","ask",Decimal("NaN"))):
            with self.assertRaises(ValueError): c.estimate(symbol,side,qty)
        self.assertEqual(opener.open.call_count,1)

if __name__=="__main__": unittest.main()

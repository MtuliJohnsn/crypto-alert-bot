import io
import json
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request
from verify_robinhood import ReadOnlyClient, ACCOUNTS, QUOTES, ORIGIN, report, NoRedirect, select_local_account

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
if __name__=="__main__": unittest.main()

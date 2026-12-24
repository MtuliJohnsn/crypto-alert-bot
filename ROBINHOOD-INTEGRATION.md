# Cloud paper trading — simulation only

The cloud bot requires no Robinhood API key or private signing key. The Windows-local verifier is a separate read-only utility. Authentication and buying power were verified locally, but crossed Robinhood v2 quotes failed market-price validation. The updated verifier uses the documented v2 estimated-price endpoint with a small hypothetical quantity, derived from an indicative ask and the pair's size increment. The raw bid/ask is never substituted for an execution price, and crossed estimates, inconsistent fees, stale quotes, unsupported sizes, and costs above $5 are rejected. This is GET-only, not an order preview or a live order. The estimate endpoint has not yet been validated using the Windows-local signing key. No automatic live order path exists.

## Settings and safety
- $20 virtual starting capital, $5 total virtual outlay per position including estimated entry fee; maximum two simultaneous positions and $10 combined initial cost.
- +5% take-profit and -2% stop-loss reference thresholds, before modeled costs. Estimated per-side fee 0.95% (minimum modeled fee $0.01) and adverse fill 0.10%. A $5 position reaching the thresholds produces roughly +$0.14 or -$0.20 net under these assumptions. Fees, spread, slippage, delayed scans and actual fills may differ.
- Maximum $1 planned gross daily-loss budget, including open positions' estimated stop losses. New entries pause after the risk budget is consumed. This is not a guaranteed loss cap; gap losses can exceed it.
- Public Coinbase BTC-USD, ETH-USD and SOL-USD completed 5-minute candles only. Malformed, inconsistent, stale, duplicate or gapped candles are skipped; no entry on a delayed close older than five minutes. Existing simulated exits may use a later observed close.
- State is validated before use and saving; a malformed ledger fails closed. Never reset a damaged state automatically or add real account data to it. Legacy virtual positions retain their $5 cost convention.
- Only explicit public candle GETs and ntfy notification POSTs are allowed in the cloud bot. Unsupported trading modes are rejected. No orders, keys, actual holdings or real brokerage balances are sent.
- Strategy is unvalidated and no overnight profit is guaranteed.

## Run in the existing public GitHub repository
The draft PR contains the upgrade. After review and merge to main, the existing five-minute scheduled workflow runs on standard GitHub-hosted public runners without a paid service. No Windows computer must be on. GitHub may delay or skip schedules; no real-time stop-loss guarantee.

1. Set repository Actions secret NTFY_TOPIC to your existing random ntfy topic (never commit or share it). Subscribe on your iPhone and allow notifications. No Robinhood credentials belong on GitHub.
2. In Actions > Crypto paper trading scan, select main and Run workflow. Choose notification_test for a phone-only message; this does not fetch candles or alter virtual positions. Confirm the notification on the phone; a missing topic fails the test.
3. For a normal scan leave notification_test false. The workflow runs offline unit tests first, scans all three markets, logs the virtual cash and realized P/L, and persists virtual state.json on main. A failed API or git push must be investigated. A daily UTC status message and entry/exit notifications are sent when configured. Delivery can fail or arrive late; pending alerts are retried.
4. To pause entries while continuing simulated exits, set repository Actions variable PAUSE_ENTRIES to 1. To stop the bot entirely, disable the workflow. Never run both cloud and local simulation using the same topic unless you expect duplicate messages.
5. Verify successful Actions runs and phone receipt before relying even on paper alerts. Public state and logs contain only simulated data.

## Testing
Run python3 -m unittest discover -v. Tests use synthetic/mocked inputs, no credentials or live trading. They verify fee-aware thresholds, risk controls, complete/stale/invalid candles, persistence and duplicate prevention, notification success/failure behavior, read-only verifier and refusal of live trading. Local and CI pass does not establish strategy profitability, actual fee estimates, live quote availability or phone delivery.

References: https://docs.github.com/en/actions/concepts/billing-and-usage ; https://docs.github.com/en/actions/how-tos/troubleshoot-workflows ; https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles ; https://docs.robinhood.com/crypto/trading/ ; https://robinhood.com/us/en/support/articles/crypto-fee-tiers/.

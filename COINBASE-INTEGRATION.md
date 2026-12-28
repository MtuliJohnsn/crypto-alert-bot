# Coinbase Advanced integration — simulation and order previews only

The existing GitHub paper bot already monitors public Coinbase BTC/USD, ETH/USD and SOL/USD five-minute candles and sends simulated buy and sell alerts using NTFY_TOPIC. This update preserves it and the Robinhood verifier. It does not switch production to Coinbase execution. Settings: $20 virtual capital, maximum $5 total per trade, 5% reference take-profit, 2% reference stop-loss, maximum two simulated positions, no leverage. The existing modeled fees are illustrative, not Coinbase fees.

The separate local Coinbase preview utility validates USD spot pairs, fresh non-crossed public reference data, trading status, tick size, quantity increments and both entry/exit minimums. A $4.90 indicative notional leaves $0.10 fee headroom; the authenticated preview rejects any fee-inclusive upper bound over $5. Prices are rounded to valid ticks (target up, stop up) relative to the proposed limit; actual fill price and fees may differ. Native attached TP/SL preview uses one primary limit order with a bracket, no size on the bracket. The only POST allowed is the documented Coinbase /orders/preview endpoint; there is no order creation, cancellation, fund transfer or live-trading switch. A preview validates a hypothetical request, not fills; static sandbox responses and mocks are not proof of live order management.

## Local authenticated preview, only when ready

1. On your own device, open Coinbase Developer Platform and create a Coinbase Advanced Trade API key scoped to a dedicated portfolio, with **View** only initially (no Trade or Transfer permissions). Check current official documentation for the required key type; choose signature algorithm ECDSA (ES256/P-256), not Ed25519. Download/save the JSON key securely outside the repo and Downloads shared folders; do not upload it or paste its private material here or into a GitHub repository. The utility accepts local JSON fields name or id, plus privateKey (ECDSA P-256 PEM only; no Ed25519 per Coinbase App documentation). Delete/revoke test credentials when no longer needed.
2. From a local Python environment, install the official SDK: python -m pip install coinbase-advanced-py
3. Run: python coinbase_preview.py --key-file "PATH_TO_LOCAL_KEY_JSON"
4. The utility calls authenticated product GET, public ticker GET, and hypothetical order preview only. It prints only validation outcomes, prices and hypothetical costs. If a View-only key cannot preview, do not expand permissions automatically; stop and verify Coinbase's current requirements. If the account has no buying power or any pair fails, leave trading disabled.
5. Optional --notify uses the existing local NTFY_TOPIC environment setting, sends a clearly marked hypothetical preview only, never credentials or account balances. For cloud paper alerts use the existing GitHub Actions notification_test input; the service accepting a message does not establish device delivery.

Run offline tests with python -m unittest discover -v. Tests mock network responses; no real orders. A production integration still needs credential isolation, live account/product checks, verified bracket availability for $5 orders, durable order/holdings reconciliation, retry/idempotency handling, shutdown and monitoring. Not a profitable strategy or guaranteed downside protection. Do not use real money solely because simulation passed.

Official documentation:
https://docs.cdp.coinbase.com/coinbase-app/advanced-trade-apis/guides/orders
https://docs.cdp.coinbase.com/api-reference/advanced-trade-api/rest-api/orders/preview-orders
https://docs.cdp.coinbase.com/api-reference/advanced-trade-api/rest-api/products/get-product
https://docs.cdp.coinbase.com/coinbase-app/advanced-trade-apis/sandbox
https://coinbase.github.io/coinbase-advanced-py/jwt_generator.html

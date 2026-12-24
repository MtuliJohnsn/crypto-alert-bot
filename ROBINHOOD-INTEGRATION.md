# Robinhood integration preparation (simulation only)

**Not connected to Robinhood. No order endpoint, live transport, private key, or account permissions are included.** The existing scanner still uses public Coinbase candles. The separate `RobinhoodQuoteAdapter` implements the documented v1 best-bid/ask request format, signing-message construction, base64 signature header, and quote-schema validation. Its clock, signer and GET transport must be supplied explicitly; this version uses only mock implementations in tests. No Robinhood credentials are requested or sent. An independently reviewed read-only transport and real signing implementation will be needed before any connected use.

## Risk controls
- $20 starting simulated capital; $5 maximum outlay; maximum two open simulated positions and $10 combined position cost.
- Existing +5% target and -2% stop reference levels; modeled fees and adverse fills preserved.
- $1 UTC-day gross realized loss budget, including projected stop losses for existing and proposed positions. Profits do not replenish the loss budget. Blocks new entries, not exits. A gap, unavailable data, or missed scan can exceed the limit.
- Set PAUSE_ENTRIES=1 locally to pause new simulated entries while allowing exits. No automatic sale of real holdings.
- New positions carry a cost field; old positions default to the existing $5 convention. The new daily risk counter starts when this version first runs, not reconstructed from earlier sessions.
- TRADING_MODE defaults to simulation and any other value raises an error before market IO or loading account state. There is no live execution path.
- Stops are evaluated using latest completed candle closes, not intrabar touches; they do not place exchange-native stop orders. Hypothetical exits use observed closes and modeled costs. No real portfolio is reconciled and no real fills are verified.
- GitHub's public scheduled workflow can be late or unavailable. Never use this repository as an unattended real-money stop manager.

## Testing
Run `python3 -m unittest discover -v`. No dependencies or network access needed. The tests verify the mocked signed-request message and quote validation, existing simulation lifecycle, controls, and refusal of live mode. They do not verify a Robinhood connection, strategy profitability, production uptime, or actual fees.

Official reference: https://docs.robinhood.com/crypto/trading/ and https://robinhood.com/us/en/support/articles/crypto-api/.
Do not put API credentials, private keys, account data or real balances in this public repository. No purchase or account enrollment is performed.

# Crypto Alert Bot — Robinhood companion (read-only)

This is an external Python 3.10+ program, **not** a Robinhood plugin. It has no access to your account, no brokerage authentication, no order functions, and no trading permissions. It uses public Coinbase Exchange USD market candles for BTC, ETH and SOL. Quotes on Robinhood will differ. **Every tracked position is hypothetical**, even if you manually buy or sell in Robinhood. No real money is used by the program.

## Quick start on Windows (free)

1. Extract the entire ZIP into a folder, e.g. Downloads\CryptoAlertBot.
2. Install Python 3.10 or later from https://www.python.org/downloads/windows/ if needed. Keep the Python launcher (py.exe) enabled.
3. Double-click START-WINDOWS.bat. For now press Enter to use console-only mode.
4. Leave the window open. Your computer must stay powered on, connected to the Internet and awake. The bot scans roughly every five minutes, immediately on startup. Ctrl+C stops it.
5. Read the status lines, including RSI, relative volume, observed candle price, and whether the rule finds a candidate. No signal is a valid result.

To run a single check using PowerShell, open the extracted folder, open a terminal there, and type:

    py -3 bot.py --once

No pip installs or subscription required. If py is unavailable, try python instead of py -3.

## iPhone notifications

1. Install the free ntfy app from https://ntfy.sh/ (or search "ntfy" in the App Store).
2. In PowerShell opened in the bot folder, run:

    py -3 bot.py --new-topic

3. Copy the generated random topic. In ntfy, subscribe to that exact topic on the default https://ntfy.sh server and allow phone notifications. Don't share your topic, even in screenshots.
4. In the same PowerShell session, set your topic and test:

    $env:NTFY_TOPIC = "paste-your-generated-topic-here"
    py -3 bot.py --test-notification

5. Confirm a test alert appears. Then run:

    py -3 bot.py

Alternatively, double-click START-WINDOWS.bat and paste the topic when prompted. A daily UTC status heartbeat is also sent, even without opportunities. A missed heartbeat is a reason to investigate, not proof that the bot is offline. Notifications can fail or arrive late. No private or brokerage keys needed. On the public ntfy service, anyone who knows the topic can read or publish there: use a long random topic, and never send account details or personal information. Check https://docs.ntfy.sh/publish/ for current limits.

## Optional free cloud hosting — GitHub Actions

You already have a GitHub account? Use a **new, dedicated repository**. Do not change your other sites. GitHub-hosted scheduling is not continuous or guaranteed. Standard hosted runners are currently free in public repositories; a private repository has a limited free quota and can run out. Do not enable paid runners or paid overages. Verify current pricing before enabling. Public repositories expose code, workflow logs and the simulation state with hypothetical positions; do NOT upload account details or secrets in files.

1. Create an empty public repository named crypto-alert-bot at https://github.com/new (if you accept the visibility above); without initializing it with README. If you prefer privacy, run locally instead or monitor private-repo free minute usage carefully.
2. Open PowerShell inside the extracted folder, install Git from https://git-scm.com/ if necessary, and run:

    git init -b main
    git add bot.py test_bot.py README.md START-WINDOWS.bat .gitignore .github
    git commit -m "Add read-only crypto alert bot"
    git remote add origin https://github.com/YOUR_USERNAME/crypto-alert-bot.git
    git push -u origin main

   Replace YOUR_USERNAME with your GitHub username. Sign in through Git's normal authentication flow. Never put credentials in source code. The command deliberately excludes any local state.json.
3. In repository Settings > Secrets and variables > Actions, add repository secret NTFY_TOPIC with your random ntfy topic. Do not put it in code, publicly visible variables, or commits. No exchange credentials are used.
4. In Settings > Actions > General verify workflows are allowed and that repository policy permits workflow write access to save state.json. The workflow declares contents: write; organization policies may prevent this. If writes are not permitted, use local mode instead; otherwise positions and duplicate protection will not persist.
5. Open Actions > Crypto research scan > Run workflow. Check the output for three market scans, and verify that state.json was committed to main. The first run should also send a status notification. Check the latest run to know the cloud bot is working. A failed live API or Git push must be investigated.
6. Leave the repository enabled; the included schedule requests a run at UTC minutes 2, 7, 12, etc. It may be delayed, skipped or disabled by GitHub; scheduled public workflows can be disabled after inactivity. It is NOT a five-minute price feed or reliable stop-loss system. GitHub job logs are not a real-time alert log.
7. Stop cloud runs via Actions > Crypto research scan > menu > Disable workflow. Run either cloud OR local, not both, to avoid separate simulated positions and duplicate alerts.

Docs:
- https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax
- https://docs.github.com/en/actions/concepts/billing-and-usage
- https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles
- https://robinhood.com/us/en/support/articles/crypto-fee-tiers/
- https://robinhood.com/us/en/support/articles/crypto-order-routing/

## Default strategy and settings

This is a transparent, **unvalidated rule-based research bot**, not an AI model or a proven strategy. It reads only fully completed 5-minute candles, checks a close above the preceding 20 candles' highs, EMA(9) > EMA(21), Wilder RSI(14) from 50 to 70, and volume at least 1.3 times the mean of the previous 20 candles. It skips stale/incomplete/gapped candle histories. The latest completed candle is the reference, not a guaranteed fill.

- Starting simulated cash: $20; total simulated outlay per entry: $5 including estimated buy fee.
- Up to one virtual position per coin; reserved simulated cash prevents exceeding the cash balance.
- Target: 5% above reference; stop threshold: 2% below reference.
- Fee assumption: 0.95% per side (minimum $0.01), plus 0.10% adverse fill per side. Adjustable constants in bot.py. These are examples; actual Robinhood costs depend on routing and quote, and market-maker spread is not necessarily the same as exchange fees. Taxes excluded.
- Only latest completed candle closes are used to trigger hypothetical exits; intrabar crossings and skipped intervals may be missed. Exits are estimated at the observed close with assumed slippage, not the threshold price.
- The default stop/target ratio is BEFORE costs; a $5 position has about $0.14 net gain at +5%, and about $0.20 net loss at -2%, with these assumptions. This asymmetric net result requires a high win rate just to break even. There is no evidence the rule achieves it.
- No take-profit or stop orders are installed in Robinhood. No automatic protection, no leverage, no sell recommendations for actual holdings.
- Daily heartbeat shows simulated cash and realized P/L, not real account equity.
- state.json stores open virtual positions, cash, realized P/L, processed candle times and pending alerts. Keep it to resume. Stop the bot and delete state.json only if you want to reset all hypothetical history to $20. Do not edit while it is running. If a notification fails it will be retried; interruption after delivery but before saving can result in a duplicate.

## Tests and limitations

Run: py -3 -m unittest -v

The bundled tests use synthetic data and check fee math, indicators, hypothetical entry/exit, available cash and duplicate entry prevention. They do NOT establish profitability, validate live data, test the provider's availability, or verify phone delivery. Use test-notification and inspect scans after setup. If Coinbase or ntfy access fails, check your internet connectivity and provider status; don't retry aggressively. No guarantee of data accuracy, price execution, uptime or income. Crypto trading can lose your entire investment. For learning, observe hypothetical positions and compare to your actual app quotes before considering any real-money action.

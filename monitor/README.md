# Independent paper-trading market-data health monitor

Separate Cloudflare Workers Free candidate. It never receives broker credentials, never sends orders, never reads brokerage balances, and does not change the existing GitHub paper bot. Each minute it checks the three public Coinbase ticker endpoints, rejects crossed or stale prices and stores only market health and timestamps in a SQLite-backed Durable Object. /health returns HTTP 503 when stale or degraded, 200 when healthy. This is a heartbeat check, not execution pricing or a stop-loss guarantee.

## Local tests
From repository root: node --test monitor/worker.test.mjs
Python fault-injection model: python -m unittest discover -v

## Deploy separately only if the account has a spare Free plan cron slot
Under Cloudflare Workers Free, create a *new* Worker named crypto-paper-health-monitor; do not modify any existing HABARI Worker or buy a plan. The included wrangler.toml declares a SQLite-backed Durable Object and one per-minute cron. Use a separate checked-out repo and the official Wrangler CLI (npx wrangler deploy --config monitor/wrangler.toml) after authenticating and confirming the selected account and Free quota. If the account has no available cron slot, or the dashboard requires a paid upgrade, stop. Do not upgrade. Inspect /health after two or more minutes and verify timestamps and actual cron logs. This package is not deployed, and its Cloudflare runtime has not been tested. No iPhone notifications are sent from this separate monitor. Existing ntfy paper bot alerts remain separate.

Free limits include 10 ms CPU per invocation and five per-account cron triggers. Schedules, data feeds, and provider availability can fail. A stale monitor must never authorize orders. No 24/7 or guaranteed TP/SL claim is made.

## Order lab
order_lab.py is an isolated in-memory model for fault injection, NOT a broker adapter or live executor. It tests $5 outlay, duplicate fills, partial buys/sells, uncertain timeouts, price rejection and +5%/-2% exit intent. Real order management needs a durable, atomic journal, broker order/holding reconciliation, actual fee/collar and minimum-size checks, server-side exit order handling or an adequately supervised executor, and read-only signed data checks. Do not use the model to submit trades. Trading mode remains simulation only.

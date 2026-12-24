/* Independent, read-only public price health monitor. Never trades. */
export const PAIRS = ["BTC-USD","ETH-USD","SOL-USD"];
const MAX_AGE_MS = 60_000;
export function validateTicker(data, now) {
  const bid = Number(data?.bid), ask = Number(data?.ask);
  const timestamp = Date.parse(data?.time);
  if (typeof data?.bid !== "string" || typeof data?.ask !== "string" ||
      !data.bid.trim() || !data.ask.trim() ||
      !Number.isFinite(bid) || !Number.isFinite(ask) || bid <= 0 || ask < bid ||
      !Number.isFinite(timestamp) || timestamp > now + 5_000 || now - timestamp > MAX_AGE_MS)
    throw new Error("invalid or stale quote");
  return {bid, ask, timestamp};
}
export async function pollMarkets(fetcher=fetch, clock=Date.now) {
  const results = await Promise.all(PAIRS.map(async symbol => {
    try {
      const response = await fetcher("https://api.exchange.coinbase.com/products/"+symbol+"/ticker",
        {method:"GET",redirect:"error",headers:{"Accept":"application/json","User-Agent":"paper-market-health/1.0"},signal:AbortSignal.timeout(5000)});
      if (!response.ok) throw new Error("upstream failure");
      const quote = validateTicker(await response.json(),clock());
      return {symbol,ok:true,quoteAt:quote.timestamp};
    } catch { return {symbol,ok:false}; }
  }));
  return {checkedAt:clock(), markets:results, mode:"read-only"};
}
export function health(snapshot, now=Date.now()) {
  if (!snapshot || typeof snapshot.checkedAt !== "number" ||
      now-snapshot.checkedAt > 150_000 || snapshot.checkedAt > now+5_000)
    return {status:"stale",mode:"read-only",checkedAt:snapshot?.checkedAt??null};
  return {status:snapshot.markets.length===3&&snapshot.markets.every(m=>m.ok)?"healthy":"degraded",...snapshot};
}
export class MarketHealth {
  constructor(ctx, env) { this.ctx=ctx; }
  async update() {
    const snapshot=await pollMarkets();
    await this.ctx.storage.put("snapshot",snapshot);
  }
  async fetch(request) {
    const path=new URL(request.url).pathname;
    if (path==="/update" && request.method==="POST") {
      await this.update();
      return new Response(null,{status:204});
    }
    if (path==="/status" && request.method==="GET") return Response.json(health(await this.ctx.storage.get("snapshot")));
    return new Response("Not found",{status:404});
  }
}
export default {
  async scheduled(controller,env,ctx) {
    const monitor=env.HEALTH.get(env.HEALTH.idFromName("public-market-health"));
    ctx.waitUntil(monitor.fetch("https://internal/update",{method:"POST"}).then(r=>{if(!r.ok)throw new Error("health update failed");}));
  },
  async fetch(request,env) {
    if (request.method!=="GET" || new URL(request.url).pathname!=="/health")
      return new Response("Not found",{status:404});
    const response=await env.HEALTH.get(env.HEALTH.idFromName("public-market-health")).fetch("https://internal/status");
    const status=await response.json();
    return Response.json(status,{status:status.status==="healthy"?200:503,headers:{"Cache-Control":"no-store"}});
  }
};

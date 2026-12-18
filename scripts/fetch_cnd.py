"""Pull the full C+D Data product extract and write a compact search index for docs/compare.html.

Usage: CND_APP_KEY=... CND_APP_SECRET=... python scripts/fetch_cnd.py
Writes docs/data/cnd-index.json.

API: https://api.cddata.co.uk/public/swagger/documentation/
  GET /api/v1/token                    headers app-key, app-secret  -> response header access-token
  GET /api/v1/subscriber/fullExtract   headers app-key, token; ?page=N, follow data.nextpage until negative
"""
import json, os, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone

BASE = "https://api.cddata.co.uk/api/v1"
KEY = os.environ.get("CND_APP_KEY", "").strip()
SECRET = os.environ.get("CND_APP_SECRET", "").strip()
OUT = "docs/data/cnd-index.json"
RAW = "docs/data/cnd-raw.json"  # full API record per PIP code, for the JSON view on compare.html
FIELDS = ["pip", "description", "manufacturer", "pack", "legal_code", "trade_price_p", "retail_price_p",
          "gross_trade_price_p", "ampp_id", "vmpp_id", "gtin", "drug_tariff_price_p", "fridge", "products_per_outer",
          "trade_price_outer_p"]
# trade_price_p is per pack: C+D quotes trade per outer case, so it is divided by products_per_outer.


def redact(s):
    for v in (KEY, SECRET):
        if v:
            s = s.replace(v, "***")
    return s.replace("\n", " ")


def call(path, headers):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "dmd-coverage-test", **headers})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def token():
    status, headers, body = call("/token", {"app-key": KEY, "app-secret": SECRET})
    tok = {k.lower(): v for k, v in headers.items()}.get("access-token")
    if status >= 300 or not tok:
        print(f"::error::C+D /token returned HTTP {status}: {redact(body.decode('utf-8', 'replace')[:300])}")
        sys.exit(1)
    return tok


def pence(v):
    try:
        return round(float(v) * 100) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def main():
    if not (KEY and SECRET):
        print("::warning::CND_APP_KEY / CND_APP_SECRET secrets are not set. Add them in Settings > Secrets and variables > Actions.")
        return
    tok, page, products, meta = token(), None, [], {}
    while True:
        q = f"?page={page}" if page is not None else ""
        for attempt in range(3):
            status, _, body = call("/subscriber/fullExtract" + q, {"app-key": KEY, "token": tok})
            if status == 401:  # token expired mid-run
                tok = token()
                continue
            if status < 500:
                break
            time.sleep(10 * (attempt + 1))
        if status != 200:
            print(f"::error::C+D fullExtract page {page} returned HTTP {status}: {redact(body.decode('utf-8', 'replace')[:300])}")
            sys.exit(1)
        res = json.loads(body)
        data = res.get("data") or {}
        meta = meta or data.get("nhsfileversion") or {}
        batch = (data.get("products") or {}).get("inuse") or []
        products += batch
        nxt = res.get("nextpage")
        print(f"page {page or 1}: {len(batch)} products (total {len(products)}), next {nxt}")
        if not isinstance(nxt, (int, float)) or nxt <= 0 or not batch:
            break
        page = int(nxt)

    dump = [x.strip() for x in os.environ.get("CND_DUMP_PIPS", "").split(",") if x.strip()]
    if dump:  # print the raw API records for these PIP codes and stop, without touching the index
        for p in products:
            if p.get("pipcode") in dump:
                print(f"----- raw C+D record, PIP {p.get('pipcode')} -----")
                print(json.dumps(p, indent=2))
        return

    makers, rows = [], []
    mi = {}
    for p in products:
        g = lambda k: p.get(k) or {}
        name = (g("manufacturer").get("name") or "").strip()
        if name not in mi:
            mi[name] = len(makers)
            makers.append(name)
        labels, price, dmd, legal, gtin = g("labels"), g("price"), g("dmd"), g("legal"), g("gtin")
        pack = " ".join(x for x in (p.get("size"), p.get("quantity")) if x)
        try:
            per_outer = max(int(float(price.get("productsperouter") or 1)), 1)
        except (TypeError, ValueError):
            per_outer = 1
        div = lambda v: round(v / per_outer) if v is not None else None
        rows.append([
            p.get("pipcode") or "",
            labels.get("fulldescription") or labels.get("description") or "",
            mi[name],
            pack,
            legal.get("legalcode") or "",
            div(pence(price.get("trade"))),
            pence(price.get("retail")),
            div(pence(price.get("grosstrade"))),
            dmd.get("ampp") or "",
            dmd.get("vmpp") or "",
            gtin.get("gtin13") or gtin.get("gtin14") or "",
            pence((dmd.get("drugtariff") or {}).get("price")),
            1 if legal.get("fridgeline") else 0,
            per_outer,
            pence(price.get("trade")),
        ])

    dmdv = meta.get("dmdversion") or {}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"source": "C+D Data full extract",
                   "fetched": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                   "dmdRelease": dmdv.get("release"),
                   "fields": FIELDS, "manufacturers": makers, "rows": rows}, f, separators=(",", ":"))
    raw = {}
    for p in products:
        if p.get("pipcode"):
            raw[p["pipcode"]] = {k: v for k, v in p.items() if k != "imageurl"}  # image links expire after 330 min
    with open(RAW, "w") as f:
        json.dump(raw, f, separators=(",", ":"))
    print(f"Wrote {RAW}: {os.path.getsize(RAW) / 1e6:.1f} MB")
    print(f"Wrote {OUT}: {len(rows)} products, {sum(1 for r in rows if r[8])} with a dm+d pack ID")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as s:
            s.write(f"C+D Data: {len(rows):,} products, {sum(1 for r in rows if r[8]):,} mapped to dm+d, "
                    f"{sum(1 for r in rows if r[5]):,} with a trade price\n")


if __name__ == "__main__":
    main()

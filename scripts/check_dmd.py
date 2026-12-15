"""Pull the latest NHSBSA dm+d release from TRUD and check coverage of Streamline's product range.

Usage: TRUD_API_KEY=... python scripts/check_dmd.py
Writes results/coverage.csv and results/summary.md.
"""
import csv, glob, io, json, os, re, sys, urllib.request, zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict

ITEM = os.environ.get("TRUD_ITEM", "24")  # NHSBSA dm+d
KEY = os.environ.get("TRUD_API_KEY", "").strip()
WORK = "work"
OUT = "results"

# Streamline product groups -> search terms (case-insensitive, matched against AMP/AMPP names and descriptions)
PRODUCTS = {
    "Toxins": ["botox", "bocouture", "azzalure", "dysport", "xeomin", "letybo", "alluzience", "relfydess",
               "botulinum"],
    "Fillers & skin boosters": ["juvederm", "juvéderm", "restylane", "profhilo", "teosyal", "belotero",
                                "sculptra", "radiesse", "stylage", "revolax", "sunekos", "seventy hyal",
                                "jalupro", "polynucleotide", "dermal filler", "hyaluronic acid"],
    "Weight loss": ["mounjaro", "tirzepatide", "wegovy", "ozempic", "semaglutide", "saxenda", "liraglutide"],
    "Clinic consumables": ["hyalase", "hyaluronidase", "emla", "lmx4", "lidocaine", "lignocaine"],
}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "dmd-coverage-test"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def download():
    if not KEY:
        print("::warning::TRUD_API_KEY secret is not set. Add it in Settings > Secrets and variables > Actions.")
        sys.exit(0)
    meta = json.loads(get(f"https://isd.digital.nhs.uk/trud/api/v1/keys/{KEY}/items/{ITEM}/releases?latest"))
    rel = meta["releases"][0]
    print("Release:", rel.get("name"), rel.get("releaseDate"))
    data = get(rel["archiveFileUrl"])
    os.makedirs(WORK, exist_ok=True)
    unzip(io.BytesIO(data), WORK)
    return rel


def unzip(fobj, dest):
    with zipfile.ZipFile(fobj) as z:
        for n in z.namelist():
            if n.endswith("/"):
                continue
            target = os.path.join(dest, os.path.basename(n))
            with open(target, "wb") as f:
                f.write(z.read(n))
            if n.lower().endswith(".zip"):
                unzip(target, dest)


def find(prefix):
    hits = sorted(glob.glob(os.path.join(WORK, f"{prefix}*.xml")))
    return hits[-1] if hits else None


def records(path, tag):
    """Yield dicts of child text for every <tag> element, wherever it sits."""
    if not path:
        return
    for _, el in ET.iterparse(path, events=("end",)):
        if el.tag == tag:
            yield {c.tag: (c.text or "").strip() for c in el}
            el.clear()


def sections(path):
    """Yield (section, record_dict) for a dm+d file where records sit two levels below the root."""
    root = ET.parse(path).getroot()
    for sec in root:
        for rec in sec:
            yield sec.tag, {c.tag: (c.text or "").strip() for c in rec}


def money(p):
    try:
        return f"£{int(p) / 100:.2f}"
    except (TypeError, ValueError):
        return ""


def main():
    rel = download()
    files = sorted(os.path.basename(f) for f in glob.glob(os.path.join(WORK, "*")))
    print("Files:", files)

    suppliers = {}
    lk = find("f_lookup")
    if lk:
        root = ET.parse(lk).getroot()
        sup = root.find("SUPPLIER")
        if sup is not None:
            for info in sup:
                suppliers[info.findtext("CD")] = info.findtext("DESC")

    amps = {}
    for sec, r in sections(find("f_amp")):
        if sec == "AMPS":
            amps[r["APID"]] = r

    ampps, price, dt = {}, {}, {}
    for sec, r in sections(find("f_ampp")):
        if sec == "AMPPS":
            ampps[r["APPID"]] = r
        elif sec == "MEDICINAL_PRODUCT_PRICE":
            price[r["APPID"]] = r.get("PRICE")
    for sec, r in sections(find("f_vmpp")):
        if sec == "DRUG_TARIFF_INFO":
            dt[r["VPPID"]] = r.get("PRICE")

    gtins = defaultdict(list)
    gfile = find("f_gtin")
    if gfile:
        root = ET.parse(gfile).getroot()
        for ampp in root.iter("AMPP"):
            appid = ampp.findtext("AMPPID")
            for g in ampp.iter("GTINDATA"):
                if not g.findtext("ENDDT"):
                    gtins[appid].append(g.findtext("GTIN"))

    by_amp = defaultdict(list)
    for appid, r in ampps.items():
        by_amp[r["APID"]].append(appid)

    rows, counts = [], {}
    for group, terms in PRODUCTS.items():
        for term in terms:
            n = 0
            for apid, a in amps.items():
                hay = f"{a.get('NM','')} {a.get('DESC','')}".lower()
                if not re.search(re.escape(term), hay):
                    continue
                if a.get("INVALID") == "1":
                    continue
                packs = by_amp.get(apid) or [None]
                for appid in packs:
                    p = ampps.get(appid, {}) if appid else {}
                    rows.append({
                        "group": group, "term": term, "amp_id": apid, "product": a.get("DESC") or a.get("NM"),
                        "supplier": suppliers.get(a.get("SUPPCD"), a.get("SUPPCD")),
                        "ampp_id": appid or "", "pack": p.get("NM", ""),
                        "nhs_list_price": money(price.get(appid)) if appid else "",
                        "drug_tariff_price": money(dt.get(p.get("VPPID"))) if p else "",
                        "gtin": " ".join(gtins.get(appid, [])) if appid else "",
                        "discontinued": "yes" if p.get("DISCCD") else "",
                    })
                    n += 1
            counts[(group, term)] = n

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "coverage.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["group"])
        w.writeheader()
        w.writerows(rows)

    lines = [f"# dm+d coverage for Streamline", "",
             f"Release: {rel.get('name')} ({rel.get('releaseDate')})", "",
             f"Totals in release: {len(amps):,} AMPs, {len(ampps):,} packs, {len(price):,} with list price, "
             f"{len(gtins):,} with a live GTIN", "",
             "| Group | Term | Packs found | With price | With GTIN |", "|---|---|---|---|---|"]
    for (group, term), n in counts.items():
        sub = [r for r in rows if r["group"] == group and r["term"] == term]
        lines.append(f"| {group} | {term} | {n} | {sum(1 for r in sub if r['nhs_list_price'])} | "
                     f"{sum(1 for r in sub if r['gtin'])} |")
    open(os.path.join(OUT, "summary.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

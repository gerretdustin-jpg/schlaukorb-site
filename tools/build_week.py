"""Baut den Abschnitt „Diese Woche im Angebot" der Startseite aus echten Daten.

Holt die aktuellen Angebote aus der Schlaukorb-API (dieselbe, die die App nutzt),
wählt eine kleine, abwechslungsreiche Auswahl an Lebensmitteln mit echtem
Streichpreis und drei Fleisch-Angebote mit Haltungsform, lädt die Produktbilder,
speichert sie als WebP unter assets/deals/ und schreibt das fertige HTML zwischen
die Marker in index.html. So zeigt die Seite auch ohne JavaScript echte Preise.

Aufruf (aus dem Repo-Wurzelordner):
    python tools/build_week.py

Danach index.html + assets/ prüfen und committen. Am besten einmal pro Woche
nach dem Samstags-Scrape laufen lassen (Angebote gelten Mo–Sa).
"""
from __future__ import annotations

import html
import io
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from PIL import Image

API = "https://korbly-production.up.railway.app"
REGION = "Nordrhein-Westfalen"
ROOT = Path(__file__).resolve().parent.parent
DEALS_DIR = ROOT / "assets" / "deals"
INDEX = ROOT / "index.html"
UA = {"User-Agent": "schlaukorb-site-build/1.0"}

# Ketten für die Auswahl (in NRW vertreten). Reihenfolge = Priorität.
STRIP_CHAINS = ["Kaufland", "Aldi Süd", "Penny", "Lidl", "Aldi Nord", "Netto", "REWE", "Edeka", "Globus", "Marktkauf"]
HF_CHAINS = ["Aldi Süd", "Aldi Nord", "Kaufland", "Penny", "REWE"]

NON_FOOD = re.compile(r"haushalt|elektronik|hygiene|pflege|drogerie|tier|sonstig|garten|kleidung|"
                      r"spielzeug|freizeit|wein|bier|spirituos|alkohol|baumarkt|textil|reinigung", re.I)
FRESH = re.compile(r"obst|gemüse|milch|käse|molkerei|fleisch|geflügel|fisch|brot|backwaren|eier|wurst", re.I)
SWEET = re.compile(r"snack|süß", re.I)
# Gewogene Ware (Preis je kg / 100 g, „ca. 2 kg") sähe als Stückpreis falsch aus.
WEIGHED = re.compile(r"(?<![a-z])ca\.|je\s*kg|pro\s*kg|je\s*100\s*g|per\s*kg|kg-Preis", re.I)


def get(path: str, **params) -> object:
    url = f"{API}{path}?{urllib.parse.urlencode(params)}" if params else f"{API}{path}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return json.load(r)


def eur(x: float) -> str:
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def short_detail(d: str | None) -> str:
    if not d:
        return ""
    d = re.split(r"[;•·]| ab Mo| Ab Mo| Nur mit", d)[0].strip()
    return d[:46].rstrip(" ,") + ("…" if len(d) > 46 else "")


def tidy_name(n: str) -> str:
    n = n.replace('"', "„", 1).replace('"', "“", 1) if n.count('"') == 2 else n
    return n if len(n) <= 52 else n[:50].rstrip() + "…"


def valid(o: dict, today: str) -> bool:
    return (o.get("valid_to") or "9999") >= today and not o.get("requires_card")


def save_image(o: dict) -> str | None:
    url = o.get("image_url")
    if not url:
        return None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
            raw = r.read()
        im = Image.open(io.BytesIO(raw))
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        im = bg.convert("RGB")
        im.thumbnail((320, 320), Image.LANCZOS)
        name = f"{o['id']}.webp"
        im.save(DEALS_DIR / name, "WEBP", quality=78, method=6)
        return f"assets/deals/{name}"
    except Exception as e:  # ein kaputtes Bild darf den Build nicht stoppen
        print("  Bild übersprungen:", o["product_name"], e, file=sys.stderr)
        return None


def pick_strip(by_chain: dict[str, list[dict]], today: str, n: int = 8) -> list[dict]:
    cands = []
    for chain in STRIP_CHAINS:
        for o in by_chain.get(chain, []):
            p, op = o.get("price") or 0, o.get("original_price") or 0
            if not (o.get("image_url") and op > p > 0 and p < 10 and valid(o, today)):
                continue
            if NON_FOOD.search(o.get("category") or "Sonstiges"):
                continue
            if o.get("unit_label") or WEIGHED.search(o.get("product_detail") or ""):
                continue
            pct = round((1 - p / op) * 100)
            if not 15 <= pct <= 70:
                continue
            score = pct + (25 if FRESH.search(o["category"]) else 0) - (15 if SWEET.search(o["category"]) else 0)
            cands.append((score, pct, o))
    cands.sort(key=lambda t: -t[0])
    out, per_chain, per_cat, names = [], {}, {}, set()
    for score, pct, o in cands:
        c, cat = o["store"], o["category"]
        key = o["product_name"].split()[0].lower()
        if per_chain.get(c, 0) >= 2 or per_cat.get(cat, 0) >= 2 or key in names:
            continue
        o = dict(o, pct=pct)
        out.append(o)
        per_chain[c] = per_chain.get(c, 0) + 1
        per_cat[cat] = per_cat.get(cat, 0) + 1
        names.add(key)
        if len(out) >= n:
            break
    return out


def pick_hf(by_chain: dict[str, list[dict]], today: str) -> list[dict]:
    seen_levels, seen_chains, out = set(), set(), []
    pool = [o for c in HF_CHAINS for o in by_chain.get(c, [])
            if o.get("haltungsform") and o.get("image_url") and not o.get("unit_label")
            and not WEIGHED.search(o.get("product_detail") or "") and valid(o, today) and (o.get("price") or 0) > 0]
    pool.sort(key=lambda o: (-int(o["haltungsform"]), o["price"]))
    for o in pool:
        lvl = int(o["haltungsform"])
        if lvl in seen_levels or o["store"] in seen_chains:
            continue
        out.append(o)
        seen_levels.add(lvl)
        seen_chains.add(o["store"])
        if len(out) == 3:
            break
    return sorted(out, key=lambda o: int(o["haltungsform"]))


def deal_li(o: dict) -> str:
    img = o.get("img")
    old = f'<s aria-label="vorher {eur(o["original_price"])} Euro">{eur(o["original_price"])}</s>' if o.get("original_price") else ""
    pct = f'<span class="deal-pct">−{o["pct"]}%</span>' if o.get("pct") else ""
    return (
        f'<li class="deal">'
        f'<span class="deal-chain">{html.escape(o["store"])}</span>{pct}'
        f'<span class="deal-img">{f"""<img src="{img}" alt="" width="160" height="160" loading="lazy" decoding="async">""" if img else ""}</span>'
        f'<span class="deal-name">{html.escape(tidy_name(o["product_name"]))}</span>'
        f'<span class="deal-detail">{html.escape(short_detail(o.get("product_detail")))}</span>'
        f'<span class="deal-price">{old}<b>{eur(o["price"])}&nbsp;€</b></span>'
        f"</li>"
    )


def hf_li(o: dict) -> str:
    lvl = int(o["haltungsform"])
    names = {1: "Stall", 2: "StallPlus", 3: "Frischluftstall", 4: "Auslauf/Weide", 5: "Bio"}
    return (
        f'<li class="hf-item">'
        f'<span class="deal-img">{f"""<img src="{o["img"]}" alt="" width="160" height="160" loading="lazy" decoding="async">""" if o.get("img") else ""}</span>'
        f'<span class="hf-text"><span class="deal-chain">{html.escape(o["store"])}</span>'
        f'<span class="deal-name">{html.escape(tidy_name(o["product_name"]))}</span>'
        f'<span class="deal-price"><b>{eur(o["price"])}&nbsp;€</b></span></span>'
        f'<span class="hf-badge hf-{lvl}" aria-label="Haltungsform {lvl}: {names[lvl]}">'
        f'<span class="hf-num">{lvl}</span><span class="hf-label">{names[lvl]}</span></span>'
        f"</li>"
    )


def replace_block(src: str, name: str, body: str) -> str:
    pat = re.compile(rf"(<!--{name}:START-->).*?(<!--{name}:END-->)", re.S)
    if not pat.search(src):
        raise SystemExit(f"Marker {name} fehlt in index.html")
    return pat.sub(lambda m: m.group(1) + "\n" + body + "\n" + m.group(2), src)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    today = date.today().isoformat()
    wh = get("/weekly-highlight")
    kw, kw_range = wh["kw"], wh["kw_range"]
    by_chain = {}
    for c in dict.fromkeys(STRIP_CHAINS + HF_CHAINS):
        try:
            by_chain[c] = get("/products", store=c, region=REGION, sort="discount", limit=400)
        except Exception as e:
            print("Kette übersprungen:", c, e, file=sys.stderr)
    strip, hf = pick_strip(by_chain, today), pick_hf(by_chain, today)
    if len(strip) < 4:
        raise SystemExit("Zu wenige Angebote gefunden – index.html bleibt unverändert.")

    DEALS_DIR.mkdir(parents=True, exist_ok=True)
    for old in DEALS_DIR.glob("*.webp"):
        old.unlink()
    for o in strip + hf:
        o["img"] = save_image(o)
    strip = [o for o in strip if o["img"]][:8]

    valid_to = min(o.get("valid_to") or "9999-12-31" for o in strip)
    src = INDEX.read_text(encoding="utf-8")
    src = replace_block(src, "DEALS", "\n".join(deal_li(o) for o in strip))
    src = replace_block(src, "HF", "\n".join(hf_li(o) for o in hf))
    src = re.sub(r'(<span class="kw-label">)[^<]*(</span>)', rf"\g<1>KW {kw} · {kw_range}\g<2>", src)
    src = re.sub(r'(data-valid-to=")[^"]*(")', rf"\g<1>{valid_to}\g<2>", src)
    INDEX.write_text(src, encoding="utf-8")
    print(f"KW {kw} ({kw_range}), gültig bis {valid_to}: {len(strip)} Angebote, {len(hf)} Haltungsform")
    for o in strip:
        print(f"  {o['store']:10} {o['product_name'][:40]:40} {eur(o['price'])} statt {eur(o['original_price'])} (−{o['pct']} %)")
    for o in hf:
        print(f"  HF{o['haltungsform']} {o['store']:10} {o['product_name'][:40]:40} {eur(o['price'])}")


if __name__ == "__main__":
    main()

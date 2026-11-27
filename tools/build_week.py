"""OPTIONAL: frischt die Platzhalter im Abschnitt „Gerade im Angebot" auf.

Die Startseite holt die Angebote bei jedem Aufruf selbst live aus der
Schlaukorb-API (siehe <script> am Ende von index.html). Dieses Skript ist
NICHT nötig, damit die Seite aktuell bleibt. Es schreibt nur eine Auswahl
echter Angebote als Platzhalter ins HTML, damit der Abschnitt sofort etwas
zeigt, solange die Live-Daten noch laden (und für Besucher ohne JavaScript).
Abgelaufene Platzhalter blendet die Seite von selbst aus.

Aufruf (aus dem Repo-Wurzelordner), danach index.html + assets/deals prüfen
und committen:
    python tools/build_week.py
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

# Gleiche Auswahl-Regeln wie das Live-Skript in index.html.
CHAINS = ["Kaufland", "Aldi Süd", "Penny", "Lidl", "Aldi Nord", "Netto", "REWE", "Edeka", "Globus"]
NON_FOOD = re.compile(r"haushalt|elektronik|hygiene|pflege|drogerie|tier|sonstig|garten|kleidung|"
                      r"spielzeug|freizeit|wein|bier|spirituos|alkohol|baumarkt|textil|reinigung", re.I)
FRESH = re.compile(r"obst|gemüse|milch|käse|molkerei|fleisch|geflügel|fisch|brot|backwaren|eier|wurst", re.I)
SWEET = re.compile(r"snack|süß", re.I)
# Gewogene Ware (Preis je kg / 100 g, „ca. 2 kg") sähe als Stückpreis falsch aus.
WEIGHED = re.compile(r"(?<![a-z])ca\.|je\s*kg|pro\s*kg|je\s*100\s*g|per\s*kg", re.I)
ALCOHOL = re.compile(r"wein|bier|sekt|likör|wodka|whisk|prosecco|spirituos|aperol|\brum\b|\bgin\b", re.I)
WEEKDAYS = ["Mo.", "Di.", "Mi.", "Do.", "Fr.", "Sa.", "So."]


def get(path: str, **params) -> object:
    url = f"{API}{path}?{urllib.parse.urlencode(params)}" if params else f"{API}{path}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return json.load(r)


def eur(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def pick(by_chain: dict[str, list[dict]], today: str, n: int = 10) -> list[dict]:
    cands = []
    for rows in by_chain.values():
        for o in rows:
            p, op = o.get("price") or 0, o.get("original_price") or 0
            if not (o.get("image_url") and op > p > 0 and p < 10):
                continue
            if o.get("requires_card") or o.get("unit_label") or WEIGHED.search(o.get("product_detail") or ""):
                continue
            if NON_FOOD.search(o.get("category") or "Sonstiges") or ALCOHOL.search(o["product_name"]):
                continue
            if (o.get("valid_to") or "9999") < today or (o.get("valid_from") or "0000") > today:
                continue
            pct = round((1 - p / op) * 100)
            if not 15 <= pct <= 70:
                continue
            cat = o.get("category") or ""
            cands.append((pct + (25 if FRESH.search(cat) else 0) - (15 if SWEET.search(cat) else 0), o))
    cands.sort(key=lambda t: -t[0])
    out, per_chain, per_cat, names = [], {}, {}, set()
    for _, o in cands:
        k = o["product_name"].split()[0].lower()
        if per_chain.get(o["store"], 0) >= 2 or per_cat.get(o["category"], 0) >= 2 or k in names:
            continue
        out.append(o)
        per_chain[o["store"]] = per_chain.get(o["store"], 0) + 1
        per_cat[o["category"]] = per_cat.get(o["category"], 0) + 1
        names.add(k)
        if len(out) >= n:
            break
    return out


def save_image(o: dict) -> str | None:
    try:
        req = urllib.request.Request(o["image_url"], headers=UA)
        with urllib.request.urlopen(req, timeout=40) as r:
            im = Image.open(io.BytesIO(r.read())).convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        im = bg.convert("RGB")
        im.thumbnail((280, 240), Image.LANCZOS)
        name = f"{o['id']}.webp"
        im.save(DEALS_DIR / name, "WEBP", quality=78, method=6)
        return f"/assets/deals/{name}"
    except Exception as e:  # ein kaputtes Bild darf den Lauf nicht stoppen
        print("  Bild übersprungen:", o["product_name"], e, file=sys.stderr)
        return None


def deal_li(o: dict) -> str:
    return (f'<li class="deal"><img src="{o["img"]}" alt="" width="76" height="76" loading="lazy" decoding="async">'
            f'<span class="p">{eur(o["price"])}&nbsp;€</span><s>statt {eur(o["original_price"])}</s>'
            f'<span class="n">{html.escape(o["product_name"])}</span><span class="m">{html.escape(o["store"])} · statt {eur(o["original_price"])}</span></li>')


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    today = date.today().isoformat()
    by_chain = {}
    for c in CHAINS:
        try:
            by_chain[c] = get("/products", store=c, region=REGION, sort="discount", limit=150)
        except Exception as e:
            print("Kette übersprungen:", c, e, file=sys.stderr)
    picks = pick(by_chain, today)
    if len(picks) < 4:
        raise SystemExit("Zu wenige Angebote gefunden, index.html bleibt unverändert.")
    DEALS_DIR.mkdir(parents=True, exist_ok=True)
    for old in DEALS_DIR.glob("*.webp"):
        old.unlink()
    for o in picks:
        o["img"] = save_image(o)
    picks = [o for o in picks if o["img"]]

    valid_to = min(o.get("valid_to") or "9999-12-31" for o in picks)
    d = date.fromisoformat(valid_to) if valid_to < "9999" else None
    label = f"gültig bis {WEEKDAYS[d.weekday()]}, {d:%d.%m.}" if d else ""

    src = INDEX.read_text(encoding="utf-8")
    pat = re.compile(r"(<!--DEALS:START-->).*?(<!--DEALS:END-->)", re.S)
    if not pat.search(src):
        raise SystemExit("Marker DEALS fehlt in index.html")
    src = pat.sub(lambda m: m.group(1) + "\n" + "\n".join(deal_li(o) for o in picks) + "\n" + m.group(2), src)
    src = re.sub(r'(id="angebote"[^>]*data-valid-to=")[^"]*(")', rf"\g<1>{valid_to}\g<2>", src)
    src = re.sub(r'(<span class="valid" id="valid">)[^<]*(</span>)', rf"\g<1>{label}\g<2>", src)
    INDEX.write_text(src, encoding="utf-8")
    print(f"{len(picks)} Platzhalter-Angebote, gültig bis {valid_to}")
    for o in picks:
        print(f"  {o['store']:10} {o['product_name'][:44]:44} {eur(o['price'])} statt {eur(o['original_price'])}")


if __name__ == "__main__":
    main()

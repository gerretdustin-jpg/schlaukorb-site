# -*- coding: utf-8 -*-
"""Angebote einer Kette für eine Woche laden, Zutaten zuordnen, Gerichte rechnen und auswählen.

Regel Nr. 1: lieber ein Angebot verpassen als ein falsches zeigen. Die Seite ist öffentlich.
Nur Standardbibliothek, damit die GitHub Action nichts installieren muss.
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

HIER = os.path.dirname(os.path.abspath(__file__))
API = 'https://korbly-production.up.railway.app'
LAENDER = ['Baden-Württemberg', 'Bayern', 'Berlin', 'Brandenburg', 'Bremen', 'Hamburg', 'Hessen', 'Mecklenburg-Vorpommern',
           'Niedersachsen', 'Nordrhein-Westfalen', 'Rheinland-Pfalz', 'Saarland', 'Sachsen', 'Sachsen-Anhalt', 'Schleswig-Holstein', 'Thüringen']
HAUSMARKEN = r'^(METZGERFRISCH|MILBONA|DELUXE|FISCHER-?STOLZ|NAUTICA|FRESHONA|ALESTO|KANIA|BARESA|COMBINO|CHEF SELECT|GRAFSCHAFTER|DULANO|SANSIBAR DELUXE|SANSIBAR|GOLDEN SUN|HARVEST BASKET|VITASIA|EL TEQUITO)\s+'


def lade(name):
    with open(os.path.join(HIER, name), encoding='utf-8') as f:
        return json.load(f)


def cent(x):
    return Decimal(str(x)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def zielmontag(heute):
    """Sonntags die kommende Woche, sonst die laufende."""
    return heute + timedelta(days=1) if heute.weekday() == 6 else heute - timedelta(days=heute.weekday())


# ── Laden ────────────────────────────────────────────────────────────────────
def _hole(land, markt):
    u = API + '/products?' + urllib.parse.urlencode({'store': markt, 'region': land, 'limit': 2000})
    for versuch in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'schlaukorb-site-build/1.0'}), timeout=120) as r:
                d = json.load(r)
            return d if isinstance(d, list) else d.get('products') or []
        except OSError:
            if versuch == 2:
                raise
            time.sleep(10)


def rohdaten(montag, datei=None, kette='lidl', markt='Lidl'):
    """{Bundesland: [Zeilen]} – aus einer von Hand geprüften Wochendatei, einer Testdatei oder der API."""
    hand = os.path.join(HIER, 'wochen', ('' if kette == 'lidl' else kette + '-') + montag.isoformat() + '.json')
    if datei:
        with open(datei, encoding='utf-8') as f:
            return json.load(f), 'Testdatei'
    if os.path.exists(hand):
        with open(hand, encoding='utf-8') as f:
            d = json.load(f)
        bis = montag + timedelta(days=5)
        z = [dict(r, valid_from=r.get('valid_from') or montag.isoformat(), valid_to=r.get('valid_to') or bis.isoformat()) for r in d['angebote']]
        return {b: z for b in LAENDER}, 'Prospekt, von Hand geprüft'
    roh = {b: _hole(b, markt) for b in LAENDER}
    if markt != 'Lidl':                                # Aldi gibt es nicht überall: nur Länder zählen, in denen die Kette verkauft
        roh = {b: z for b, z in roh.items() if z}
        if len(roh) < 5:
            return {}, 'API'
    return roh, 'API'


def _norm(s):
    return re.sub(r'\s+', ' ', re.sub(r'[^a-zäöüß0-9 ]', ' ', s.lower())).strip()


def bundesweit(roh, montag):
    """Nur Zeilen, die in dieser Woche gelten und in allen 16 Ländern denselben Preis haben (das verspricht die Seite)."""
    sonntag = montag + timedelta(days=6)
    gruppen, preise = {}, {}
    for land, zeilen in roh.items():
        for r in zeilen:
            von, bis = (r.get('valid_from') or '')[:10], (r.get('valid_to') or '')[:10]
            if not von or not bis or not r.get('price'):
                continue
            if date.fromisoformat(bis) < montag or date.fromisoformat(von) > sonntag:
                continue
            n = _norm(r['product_name'])
            g = gruppen.setdefault((n, float(r['price']), von), {'laender': set(), 'r': r})
            g['laender'].add(land)
            preise.setdefault((n, von), {}).setdefault(land, set()).add(float(r['price']))
    out = []
    for (n, p, von), g in gruppen.items():
        if len(g['laender']) == len(roh) and all(p in v for v in preise[(n, von)].values()):
            out.append(g['r'])
    return out


# ── Packungsgröße ────────────────────────────────────────────────────────────
EINH = {'kg': ('g', 1000), 'g': ('g', 1), 'l': ('ml', 1000), 'ml': ('ml', 1)}
ZAHL = r'(\d+(?:[.,]\d+)?)'


def _z(s):
    return float(s.replace(',', '.'))


def packung(detail):
    """(Menge, Einheit, Beschriftung) aus „Je 800 g, Abtropfgewicht: 720 g; 1 kg = 13.88". None, wenn unklar."""
    t = re.split(r'Standardpackung', detail or '')[0]
    if re.search(r'GRATIS|\d FÜR \d|z\. ?B\.|\bca\.', t):
        return None                                    # Preis gilt nur für mehrere Packungen, oder das Gewicht schwankt
    if re.search(r'kg-Preis', t):
        return None                                    # Stückware nach Gewicht: man kauft nie genau 1 kg
    m = re.search(r'Abtropfgewicht:?\s*' + ZAHL + r'\s*(kg|g)\b', t)
    if m:
        e, f = EINH[m.group(2)]
        return _z(m.group(1)) * f, e, '%s %s' % (m.group(1), m.group(2))
    m = re.search(r'\bJe\s+(\d+)\s*x\s*' + ZAHL + r'\s*(kg|g|ml|l)\b', t)
    if m:
        e, f = EINH[m.group(3)]
        return int(m.group(1)) * _z(m.group(2)) * f, e, '%s × %s %s' % (m.group(1), m.group(2), m.group(3))
    m = re.search(r'\bJe\s+' + ZAHL + r'(?:/[\d.,/]+)?\s*(kg|g|ml|l)\b', t)     # „Je 175/200 g": die kleinere zählt
    if m:
        e, f = EINH[m.group(2)]
        return _z(m.group(1)) * f, e, '%s %s' % (m.group(1), m.group(2))
    m = re.search(r'\bJe\s+(\d+)\s*(Stück|Eier|St\.)', t)
    if m:
        return float(m.group(1)), 'st', m.group(1) + ' Stück'
    if re.search(r'\bJe\s+(Stück|Dose|Bund|Kopf)\b', t):
        return 1.0, 'st', 'Stück'
    return packung_aldi(t)


def packung_aldi(t):
    """Aldi schreibt „400-g-Packung; (1 kg = 8,98 €)", „1.000-g-Packung", „je 650–670-g-Glas" oder nur „300 g"."""
    t = re.sub(r'\([^)]*\)', ' ', t)                    # Kilopreis in Klammern
    if 'Abtropfgewicht' in t:
        return None
    t = re.sub(r'\b(\d)\.(\d{3})(?=-g\b)', r'\1\2', t)
    if re.search(r'\d\s*x\s*\d', t):
        return None
    m = re.search(r'\b' + ZAHL + r'(?:–[\d.,]+)?-(kg|g|ml|l|L)-(?:Packung|Netz|Beutel|Flasche|Dose|Glas|Schale|Becher|Tube)\b', t) or re.match(r'\s*' + ZAHL + r'()?\s*(kg|g|ml|l)\s*(?:;|·|$)', t)
    if m:
        eh = (m.group(2) or m.group(3)).lower()
        e, f = EINH[eh]
        return _z(m.group(1)) * f, e, '%s %s' % (m.group(1), eh)
    m = re.search(r'\b(\d+)er-Packung\b', t) or re.match(r'\s*(\d+) Stück\b', t)
    if m:
        return float(m.group(1)), 'st', m.group(1) + ' Stück'
    return (1.0, 'st', 'Stück') if re.match(r'\s*Stück\s*(;|$)', t) else None


def stimmig(preis, pk, detail):
    """Nennt der Text einen Kilopreis, muss er zu Preis und Menge passen (fängt Lesefehler ab)."""
    if pk[1] == 'st':
        return True
    soll = []
    for m in re.finditer(r'1\s*(kg|l|Liter)\s*=\s*([\d.,/]+)', re.split(r'Normalpreis', detail or '')[0] or ''):
        soll += [_z(x) for x in m.group(2).strip('.,/').split('/') if re.fullmatch(r'\d+(?:[.,]\d+)?', x)]
    if not soll:
        return True
    ist = preis / pk[0] * 1000
    return any(abs(ist - s) <= max(0.03 * s, 0.02) for s in soll)


def nur_mit_app(r):
    """Im Regal zum Normalpreis, billiger nur mit Lidl Plus: kein Angebot für alle."""
    m = re.search(r'Normalpreis:?\s*(\d+[.,]\d{2})', r.get('product_detail') or '')
    return bool(r.get('requires_card')) or bool(m and abs(_z(m.group(1)) - float(r['price'])) < 0.005)


# ── Zutaten ──────────────────────────────────────────────────────────────────
def zuordnen(zeilen, zutaten):
    """{Zutat: {angebot: …, normal: …}} – je Zutat der günstigste passende Artikel."""
    out = {}
    for key, z in zutaten.items():
        if 'ja' not in z:
            continue
        for r in zeilen:
            name, det = r['product_name'], r.get('product_detail') or ''
            if not re.search(z['kategorie'], r.get('category') or '', re.I) or not re.search(z['ja'], name, re.I):
                continue
            if re.search(z['nein'], name, re.I) or (z.get('nein_text') and re.search(z['nein_text'], det, re.I)):
                continue
            pk = packung(det)
            if z.get('dose') and pk and pk[1] == 'g' and 200 <= pk[0] <= 900:
                pk = (1.0, 'st', pk[2])                # eine Dose ist eine Dose
            if not pk or pk[1] != z['einheit'] and not (pk[1] == 'g' and z['einheit'] == 'ml') or not stimmig(float(r['price']), pk, det):
                continue
            a = {'key': key, 'name': name, 'preis': float(r['price']), 'statt': r.get('original_price'), 'menge': pk[0], 'einheit': pk[1], 'packung': pk[2],
                 'von': r['valid_from'][:10], 'bis': r['valid_to'][:10], 'je': float(r['price']) / pk[0]}
            art = 'normal' if nur_mit_app(r) else 'angebot'
            alt = out.setdefault(key, {}).get(art)
            if not alt or a['je'] < alt['je']:
                out[key][art] = a
    for key, d in list(out.items()):                  # teurer als sonst = kein Argument, dann gilt der Normalpreis
        basis = zutaten[key]['basis'][0] / zutaten[key]['basis'][1]
        frisch = 'Obst' in zutaten[key]['kategorie']  # Gemüsepreise schwanken mit der Saison, da gilt der Prospekt
        if 'angebot' in d and d['angebot']['je'] > basis * (1.25 if frisch else 1.03):
            del d['angebot']
        if not d:
            del out[key]
    return out


# ── Gerichte ─────────────────────────────────────────────────────────────────
def rechnen(g, treffer, zutaten):
    """Anteilige Preise je Zutat. Die gerundeten Zeilen ergeben zusammen genau die Summe."""
    zeilen, summe, ang = [], Decimal('0'), Decimal('0')
    for z in g['zutaten']:
        if not z['key']:
            zeilen.append(dict(z, preis=None, art='vorrat'))
            continue
        t = treffer.get(z['key'], {})
        if 'angebot' in t:
            je, art, von = t['angebot']['je'], 'angebot', t['angebot']['von']
        elif 'normal' in t:
            je, art, von = t['normal']['je'], 'normal', None
        else:
            b = zutaten[z['key']]['basis']
            je, art, von = b[0] / b[1], 'schaetzung', None
        p = cent(je * z['bedarf'])
        summe += p
        if art == 'angebot':
            ang += p
        zeilen.append(dict(z, preis=p, art=art, von=von))
    return dict(g, zeilen=zeilen, summe=summe, portion=cent(summe / g['portionen']), anteil=float(ang / summe) if summe else 0,
                n_angebot=sum(1 for z in zeilen if z['art'] == 'angebot'))


def auswahl(gerichte, zuletzt, n=5, grenze=3.0):
    """n Gerichte: viel davon im Angebot, abwechslungsreich, mindestens eins ohne Fleisch, möglichst nicht aus den letzten Wochen."""
    def punkte(g, schon):
        neu = sum(1 for z in g['zeilen'] if z['art'] == 'angebot' and z['key'] not in schon)
        s = g['anteil'] * 2 + min(neu, 4) * 0.3 - float(g['portion']) * 0.15
        return s - (1.5 if g['slug'] in zuletzt else 0)
    alle = [g for g in gerichte if g['portion'] < Decimal(str(grenze)) and g['n_angebot'] >= 1]
    gut = [g for g in alle if g['anteil'] >= 0.35 or g['n_angebot'] >= 2]
    for kand, max_gruppe, max_nudeln in ((gut, 1, 2), (gut, 2, 2), (gut, 2, 3), (alle, 2, 3)):   # das letzte nur in dünnen Wochen
        wahl, schon = [], set()
        while len(wahl) < n:
            frei = [g for g in kand if g not in wahl and sum(w['gruppe'] == g['gruppe'] for w in wahl) < max_gruppe
                    and not (g['nudeln'] and sum(w['nudeln'] for w in wahl) >= max_nudeln)]
            if len(wahl) == n - 1 and not any(w['ohne_fleisch'] for w in wahl):
                frei = [g for g in frei if g['ohne_fleisch']]
            if not frei:
                break
            g = max(frei, key=lambda g: (punkte(g, schon), g['slug']))
            wahl.append(g)
            schon |= {z['key'] for z in g['zeilen'] if z['art'] == 'angebot'}
        if len(wahl) == n:
            return wahl
    return []


TEILE = [('Fleisch und Fisch', ('haehnchen', 'hack', 'keulen', 'bratwurst', 'lachs', 'garnelen')),
         ('Milch, Käse, Eier', ('butter', 'sahne', 'mozzarella', 'cheddar', 'parmesan', 'gorgonzola', 'ofenkaese', 'weisskaese', 'schmelzkaese', 'joghurt', 'sauresahne', 'eier')),
         ('Gemüse', ('kartoffeln', 'spitzpaprika', 'tomatenmix', 'eisberg', 'brokkoli', 'moehren', 'lauch', 'spinat')),
         ('Nudeln und Vorrat', ('pasta', 'gnocchi', 'reis', 'pesto', 'passata', 'dosentomaten', 'kidney', 'mais', 'sauerkraut', 'linsen', 'erbsen', 'toast', 'wraps', 'buns', 'walnuss'))]
REIHE = [k for _, ks in TEILE for k in ks]


def beste(treffer, wahl, zutaten, n=12):
    """Bis zu n Angebote: die drei größten Ersparnisse, dann alles aus den Gerichten, dann der Rest nach Ersparnis."""
    genutzt = {z['key'] for g in wahl for z in g['zeilen'] if z['art'] == 'angebot'}
    def lohnt(a):
        b = zutaten[a['key']]['basis']
        return a['je'] / (b[0] / b[1])
    alle = sorted((t['angebot'] for t in treffer.values() if 'angebot' in t), key=lambda a: (lohnt(a), REIHE.index(a['key'])))
    a = (alle[:3] + [x for x in alle[3:] if x['key'] in genutzt] + [x for x in alle[3:] if x['key'] not in genutzt])[:n]
    return sorted(a, key=lambda x: REIHE.index(x['key'])), genutzt


def hausmarke(s, marken=None):
    m = re.match(marken or HAUSMARKEN, s)
    return anzeigename(m.group(1)) if m else ''


def anzeigename(s, kurz=False, marken=None):
    """„METZGERFRISCH Frisches Rinder-Hackfleisch" → „Metzgerfrisch Frisches Rinder-Hackfleisch" / kurz „Rinder-Hackfleisch"."""
    if kurz:
        s = re.sub(marken or HAUSMARKEN, '', s)
        s = re.sub(r'^(Frische[rs]?|ASC|MSC)\s+', '', s)
        s = re.sub(r'\s+XXL$', '', re.sub(r'\s+\d+(?:[.,]\d+)?\s*k?g$', '', s))
    def wort(m):
        w = m.group(0)
        return w if w in ('ASC', 'MSC', 'DOP', 'XXL', 'BBQ', 'TK') else w[0] + w[1:].lower()
    return re.sub(r'\b[A-ZÄÖÜ]{2,}\b', wort, s).strip()

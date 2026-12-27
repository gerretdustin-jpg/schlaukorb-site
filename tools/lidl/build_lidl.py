# -*- coding: utf-8 -*-
"""Baut https://schlaukorb.app/angebote/<kette>/ für eine Woche neu (Ketten und ihre Texte: ketten.py).

  python tools/lidl/build_lidl.py                 Zielwoche: sonntags die kommende, sonst die laufende
  python tools/lidl/build_lidl.py --woche 2026-12-14 --neu
  python tools/lidl/build_lidl.py --kette aldi-sued   (ohne --kette: lidl)
  python tools/lidl/build_lidl.py --streng        noch keine Daten = Fehler (letzter Versuch am Montag)

Woher die Preise kommen: tools/lidl/wochen/<Montag>.json (von Hand geprüft), sonst die Angebots-API der App.
Reichen die Daten nicht für eine ehrliche Seite, bleibt die alte stehen. Lieber alt als falsch.
"""
import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from html import escape

import angebote as A
from ketten import KETTEN as ALLE

WURZEL = os.path.dirname(os.path.dirname(A.HIER))
K = ALLE['lidl']                        # die gewählte Kette, main() setzt sie
URL = 'https://schlaukorb.app/angebote/lidl/'
KETTEN = 14
IOS = 'https://apps.apple.com/de/app/id6763761390'
ANDROID = 'https://play.google.com/store/apps/details?id=com.gert31.korbly&amp;referrer=utm_source%3Dschlaukorb.app%26utm_medium%3Dweb%26utm_campaign%3D{kette}-seite'
MONATE = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember']
TAGE = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So']
NB = '&nbsp;'


class NochNicht(Exception):
    """Die Daten für die Woche sind noch nicht da oder reichen nicht."""


def eur(x, ca=False):
    return ('ca.' + NB if ca else '') + ('%.2f' % x).replace('.', ',') + NB + '€'


def tag(d):
    return '%d. %s' % (d.day, MONATE[d.month - 1])


def zeitraum(a, b):
    return '%d. bis %s' % (a.day, tag(b)) if a.month == b.month else '%s bis %s' % (tag(a), tag(b))


def kurzzeit(a, b):
    return '%d.–%d.%d.' % (a.day, b.day, b.month) if a.month == b.month else '%d.%d.–%d.%d.' % (a.day, a.month, b.day, b.month)


def kilopreis(a):
    je = Decimal(str(a['preis'])) / Decimal(str(a['menge']))      # kaufmännisch gerundet wie im Prospekt
    if a['einheit'] == 'st':
        return 'pro Stück' if a['menge'] == 1 else eur(A.cent(je)) + '/Stück'
    return eur(A.cent(je * 1000)) + ('/kg' if a['einheit'] == 'g' else '/l')


def pack(a):
    return a['packung'] if a['packung'] != 'Stück' else '1 Stück'


# ── Inhalt ───────────────────────────────────────────────────────────────────
def woche_rechnen(montag, datei=None):
    zutaten, bibliothek = A.lade('zutaten.json')['zutaten'], A.lade('gerichte.json')['gerichte']
    fehlt = {z['key'] for g in bibliothek for z in g['zutaten'] if z['key']} - set(zutaten)
    if fehlt:
        raise SystemExit('Zutaten ohne Regel in zutaten.json: %s' % sorted(fehlt))
    roh, quelle = A.rohdaten(montag, datei, K['slug'], K['markt'])
    zeilen = A.bundesweit(roh, montag)
    treffer = A.zuordnen(zeilen, zutaten)
    try:
        verlauf = A.lade(K['verlauf'])
    except FileNotFoundError:
        verlauf = {}
    letzte = [w for w in sorted(verlauf) if w < montag.isoformat()][-3:]
    zuletzt = {s for w in letzte for s in verlauf[w]['gerichte']}
    if K['slug'] != 'lidl':                                      # nicht dieselben Gerichte wie auf den anderen Seiten dieser Woche
        for k in ALLE.values():
            if k is K or k['slug'] == 'aldi-nord' and K['slug'] == 'aldi-sued':
                continue
            try:
                zuletzt |= set(A.lade(k['verlauf']).get(montag.isoformat(), {}).get('gerichte', []))
            except FileNotFoundError:
                pass
    wahl = A.auswahl([A.rechnen(g, treffer, zutaten) for g in bibliothek], zuletzt)
    tabelle, genutzt = A.beste(treffer, wahl, zutaten)
    if len(tabelle) < 6 or len(wahl) < 5 or sum(a['von'] <= montag.isoformat() for a in tabelle) < 3:
        raise NochNicht('%s: %d bundesweite Zeilen, %d passende Angebote, %d Gerichte' % (montag, len(zeilen), len(tabelle), len(wahl)))
    return {'montag': montag, 'bis': date.fromisoformat(Counter(a['bis'] for a in tabelle).most_common(1)[0][0]), 'wahl': wahl, 'tabelle': tabelle,
            'genutzt': genutzt, 'quelle': quelle, 'verlauf': verlauf, 'zutaten': zutaten}


def aufmacher(w):
    """Drei Angebote für den ersten Satz: das beste Fleisch oder Fisch und die zwei größten Ersparnisse sonst."""
    def lohnt(a):
        b = w['zutaten'][a['key']]['basis']
        return a['je'] / (b[0] / b[1])
    gleich = [a for a in w['tabelle'] if a['von'] <= w['montag'].isoformat()]      # der Satz beginnt mit „Ab Montag"
    fleisch = sorted((a for a in gleich if a['key'] in A.TEILE[0][1] and lohnt(a) < 0.95), key=lambda a: (a['key'] not in ('hack', 'haehnchen'), lohnt(a)))
    rest = sorted((a for a in gleich if a['key'] not in A.TEILE[0][1]), key=lohnt)
    top = fleisch[:1] + rest + fleisch[1:]                                        # dünne Woche (Weihnachten 2026): dann eben zweimal Fleisch
    return (top + [a for a in gleich if a not in top] + [a for a in w['tabelle'] if a not in gleich])[:3]


def gericht_html(g, i, montag):
    li = []
    for z in g['zeilen']:
        if z['art'] == 'vorrat':
            p, m = 'Vorrat', ''
        else:
            p = eur(z['preis'], z['art'] == 'schaetzung')
            m = ''
            if z['art'] == 'angebot':
                von = date.fromisoformat(z['von'])
                m = ' <em>im Angebot%s</em>' % (' ab ' + TAGE[von.weekday()] if von > montag else '')
        li.append('<li%s><span>%s%s%s</span><span>%s</span></li>' % (' class="v"' if z['art'] == 'vorrat' else '', escape(z['menge']) + ' ', escape(z['name']), m, p))
    laden = 'fetchpriority="high"' if i == 0 else 'loading="lazy" decoding="async"'
    return '''
      <article class="gericht" id="%(slug)s">
        <img src="/assets/gerichte/%(slug)s-800.webp" srcset="/assets/gerichte/%(slug)s-400.webp 400w, /assets/gerichte/%(slug)s-800.webp 800w" sizes="(max-width: 820px) 100vw, 540px" width="800" height="600" %(laden)s alt="%(titel)s">
        <div class="was">
          <h3>%(titel)s</h3>
          <p class="preis">%(portion)s <small>pro Portion</small></p>
          <p class="fakten">%(min)d Minuten · %(port)d Portionen%(fleisch)s<br>ca. %(kcal)s kcal und %(ew)d g Eiweiß pro Portion</p>
          <ul class="zutaten">
            %(li)s
            <li class="summe"><span>Zusammen für %(port)d Portionen</span><span>%(summe)s</span></li>
          </ul>
        </div>
        <ol>
          %(ol)s
        </ol>
      </article>''' % {
        'slug': g['slug'], 'titel': escape(g['titel']), 'laden': laden, 'portion': eur(g['portion']), 'min': g['minuten'], 'port': g['portionen'],
        'fleisch': ' · ohne Fleisch' if g['ohne_fleisch'] else '', 'kcal': '{:,}'.format(round(g['kcal'])).replace(',', '.'), 'ew': round(g['eiweiss']), 'li': '\n            '.join(li),
        'summe': eur(g['summe'], any(z['art'] == 'schaetzung' for z in g['zeilen'])), 'ol': '\n          '.join('<li>%s</li>' % escape(s) for s in g['schritte'])}


def fragen(w):
    """Sichtbarer Text und FAQ-Daten kommen aus derselben Liste, damit sie nie auseinanderlaufen."""
    naechste = w['montag'] + timedelta(days=7)
    return [
        ('Wann stehen hier die %s-Angebote für nächste Woche?' % K['komp'],
         'Jeden Sonntagmorgen. %s-Angebote gelten meist von Montag bis Samstag. Diese Seite zeigt die Woche vom %s, die nächste Auswahl ab %s kommt am Sonntag davor.' % (K['komp'], zeitraum(w['montag'], w['bis']), tag(naechste))),
        K['gebiet'],
        K['karte'],
        ('Wie rechnet ihr den Preis pro Portion?',
         'Wir zählen nur die Menge, die im Gericht landet, nicht die ganze Packung. Zutaten ohne Angebot sind mit %s geschätzt und mit „ca.“ markiert. Öl, Salz und Gewürze sind nicht eingerechnet.' % K['ueblich']),
        *K['extra'],
        ('Welche App macht Rezepte aus den aktuellen %s-Angeboten?' % K['komp'],
         'Schlaukorb. Die App liest jede Woche die Angebote von %d Supermarktketten ein, darunter Lidl, Aldi, REWE, Edeka und Kaufland, und macht daraus Rezepte mit Preisen, einen Wochenplan und die Einkaufsliste. Angebote, Suche und Einkaufsliste sind kostenlos, dazu ein Plan pro Woche mit bis zu 3 Gerichten.' % KETTEN),
    ]


def daten(w, titel, beschreibung, heute, fr):
    def rezept(g):
        return {'@type': 'Recipe', '@id': URL + '#' + g['slug'], 'url': URL + '#' + g['slug'], 'name': g['titel'], 'inLanguage': 'de', 'recipeCategory': 'Abendessen',
                'description': '%s aus den %s-Angeboten, %s € pro Portion, fertig in %d Minuten.' % (g['titel'], K['komp'], ('%.2f' % g['portion']).replace('.', ','), g['minuten']),
                'image': ['https://schlaukorb.app/assets/gerichte/%s-800.webp' % g['slug']], 'author': {'@type': 'Organization', 'name': 'Schlaukorb', 'url': 'https://schlaukorb.app/'},
                'datePublished': heute.isoformat(), 'recipeYield': ['%d' % g['portionen'], '%d Portionen' % g['portionen']], 'totalTime': 'PT%dM' % g['minuten'],
                'recipeIngredient': ['%s %s' % (z['menge'], z['name']) for z in g['zutaten']], 'recipeInstructions': [{'@type': 'HowToStep', 'text': s} for s in g['schritte']],
                'nutrition': {'@type': 'NutritionInformation', 'servingSize': '1 Portion', 'calories': '%d kcal' % round(g['kcal']), 'proteinContent': '%d g' % round(g['eiweiss'])}}
    return {'@context': 'https://schema.org', '@graph': [
        {'@type': 'WebPage', '@id': URL, 'url': URL, 'name': titel, 'description': beschreibung, 'inLanguage': 'de', 'dateModified': heute.isoformat(),
         'publisher': {'@type': 'Organization', 'name': 'Schlaukorb', 'url': 'https://schlaukorb.app/', 'logo': 'https://schlaukorb.app/assets/img/icon-512.png'}},
        {'@type': 'ItemList', 'name': 'Gerichte aus den %s-Angeboten vom %s' % (K['komp'], zeitraum(w['montag'], w['bis'])), 'numberOfItems': len(w['wahl']),
         'itemListElement': [{'@type': 'ListItem', 'position': i + 1, 'item': rezept(g)} for i, g in enumerate(w['wahl'])]},
        {'@type': 'FAQPage', 'mainEntity': [{'@type': 'Question', 'name': f, 'acceptedAnswer': {'@type': 'Answer', 'text': a}} for f, a in fr]}]}


def andere():
    """Links zu den Seiten der anderen Ketten, sobald es sie gibt."""
    l = ['<a href="/angebote/%s/">%s</a>' % (k['slug'], k['name']) for k in ALLE.values()
         if k is not K and os.path.exists(os.path.join(WURZEL, 'angebote', k['slug'], 'index.html'))]
    return '\n      <p>Angebote und Gerichte von anderen Märkten: %s</p>' % ' und '.join(l) if l else ''


def seite(w, heute):
    mo, bis = w['montag'], w['bis']
    billig = min(g['portion'] for g in w['wahl'])
    titel = '%s-Angebote ab Montag, %d.%d.: 5 günstige Gerichte daraus' % (K['komp'], mo.day, mo.month)
    beschreibung = 'Was du vom %s aus den %s-Angeboten kochen kannst: %d Lebensmittel mit Preis und Kilopreis, dazu 5 Abendessen ab %s € pro Portion.' % (
        kurzzeit(mo, bis), K['komp'], len(w['tabelle']), ('%.2f' % billig).replace('.', ','))
    top = ['%s (%s) für %s' % (escape(A.anzeigename(a['name'], True, K['marken'])), pack(a), eur(a['preis'])) for a in aufmacher(w)]
    intro = 'Ab Montag, %s, gibt es bei %s zum Beispiel %s, %s und %s. Aus den Angeboten der Woche kannst du fünf Abendessen kochen, ab %s pro Portion.' % (tag(mo), K['name'], top[0], top[1], top[2], eur(billig))
    fr = fragen(w)
    spaet = [a for a in w['tabelle'] if date.fromisoformat(a['von']) > mo]
    def zeile(a):
        von = date.fromisoformat(a['von'])
        kurz, marke = A.anzeigename(a['name'], True, K['marken']), A.hausmarke(a['name'], K['marken'])
        return '<tr><th scope="row">%s <small>%s%s%s</small></th><td>%s</td><td>%s</td></tr>' % (
            escape(kurz[0].upper() + kurz[1:]), escape(marke) + ', ' if marke else '', pack(a).replace(' ', NB), ', erst ab ' + TAGE[von.weekday()] if von > mo else '', eur(a['preis']), kilopreis(a))
    ers = {
        'TITEL': titel, 'BESCHREIBUNG': beschreibung, 'URL': URL, 'WOCHE': mo.isoformat(), 'ENDE': bis.isoformat(),
        'DATEN': json.dumps(daten(w, titel, beschreibung, heute, fr), ensure_ascii=False).replace('</', '<\\/'),
        'ZEITRAUM': '%s %d' % (zeitraum(mo, bis), bis.year), 'H1': '%s-Angebote ab Montag, %s: 5 günstige Gerichte daraus' % (K['komp'], tag(mo).replace(' ', NB)), 'INTRO': intro,
        'MENUE': '\n        '.join('<li><a href="#%s"><img src="/assets/gerichte/%s-400.webp" width="400" height="300" alt=""><span>%s</span><b>%s <small>pro Portion</small></b></a></li>' % (
            g['slug'], g['slug'], escape(g['titel']), eur(g['portion'])) for g in w['wahl']),
        'ANZAHL': str(len(w['tabelle'])), 'TABELLE': '\n          '.join(zeile(a) for a in w['tabelle']),
        'TABELLENTEXT': 'Alle Preise gelten %s%s.' % (K['tabelle_ohne'], ', die meisten die ganze Woche' if spaet else ' und die ganze Woche, solange der Vorrat reicht'),
        'GERICHTE': ''.join(gericht_html(g, i, mo) for i, g in enumerate(w['wahl'])), 'KETTEN': str(KETTEN), 'IOS': IOS, 'ANDROID': ANDROID.replace('{kette}', K['slug']), 'KETTE': K['name'], 'KOMP': K['komp'],
        'PROSPEKT': K['prospekt'], 'PROSPEKTTEXT': K['prospekt_text'],
        'NACHBAR': '\n      <p class="intro">%s <a href="%s">%s</a></p>' % K['nachbar'] if K['nachbar'] else '', 'ANDERE': andere(),
        'FRAGEN': '\n        '.join('<h3>%s</h3>\n        <p>%s</p>' % (escape(f), escape(a)) for f, a in fr),
        'STAND': heute.strftime('%d.%m.%Y'), 'JAHR': str(heute.year)}
    with open(os.path.join(A.HIER, 'vorlage.html'), encoding='utf-8') as f:
        html = f.read()
    for k, v in ers.items():
        html = html.replace('{{%s}}' % k, v)
    return html


def pruefen(html, w):
    """Letzte Kontrolle vor dem Schreiben. Alles hier wäre auf der Seite peinlich."""
    fehler = []
    sichtbar = re.sub(r'<(script|style|svg)\b.*?</\1>', '', html, flags=re.S)
    rest = re.findall(r'\{\{\w+\}\}|\bNone\b|\bnan\b', html) + re.findall(r'-\d*,\d\d|=\s*-', re.sub(r'<[^>]+>', ' ', sichtbar))
    if rest:
        fehler.append('Platzhalter übrig: %s' % rest[:3])
    for g in w['wahl']:
        if not 0.4 <= float(g['portion']) < 3.0:
            fehler.append('%s kostet %s pro Portion' % (g['slug'], g['portion']))
        if sum(z['preis'] for z in g['zeilen'] if z['preis'] is not None) != g['summe']:
            fehler.append('%s: Zeilen ergeben nicht die Summe' % g['slug'])
        for s in (400, 800):
            if not os.path.exists(os.path.join(WURZEL, 'assets', 'gerichte', '%s-%d.webp' % (g['slug'], s))):
                fehler.append('Foto fehlt: %s-%d' % (g['slug'], s))
    for a in w['tabelle']:
        if not w['montag'].isoformat() <= a['bis'] or a['von'] > w['bis'].isoformat():
            fehler.append('%s gilt nicht in dieser Woche' % a['name'])
    json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1).replace('<\\/', '</'))
    if fehler:
        raise SystemExit('Seite NICHT geschrieben:\n  ' + '\n  '.join(fehler))


def sitemap(heute):
    p = os.path.join(WURZEL, 'sitemap.xml')
    with open(p, encoding='utf-8') as f:
        s = f.read()
    eintrag = '<url><loc>%s</loc><lastmod>%s</lastmod></url>' % (URL, heute.isoformat())
    neu = re.sub(r'<url><loc>%s</loc>.*?</url>' % re.escape(URL), eintrag, s) if URL in s else s.replace('</urlset>', eintrag + '</urlset>')
    schreibe(p, neu)


def schreibe(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--kette', default='lidl', choices=sorted(ALLE))
    ap.add_argument('--woche', help='Montag, JJJJ-MM-TT')
    ap.add_argument('--datei', help='gespeicherte API-Antwort statt Abruf (Test)')
    ap.add_argument('--ziel', help='nur in diese Datei schreiben (Test)')
    ap.add_argument('--neu', action='store_true', help='auch bauen, wenn die Woche schon online ist')
    ap.add_argument('--streng', action='store_true', help='fehlende Daten sind ein Fehler')
    o = ap.parse_args()
    global K, URL
    K = ALLE[o.kette]
    URL = 'https://schlaukorb.app/angebote/%s/' % K['slug']
    heute = datetime.now(timezone(timedelta(hours=1))).date()
    montag = date.fromisoformat(o.woche) if o.woche else A.zielmontag(heute)
    if montag.weekday():
        raise SystemExit('--woche muss ein Montag sein')
    ziel = o.ziel or os.path.join(WURZEL, 'angebote', K['slug'], 'index.html')
    if not o.neu and not o.ziel and os.path.exists(ziel):
        with open(ziel, encoding='utf-8') as f:
            online = re.search(r'data-woche="([\d-]+)"', f.read())
        if online and online.group(1) >= montag.isoformat():      # nie auf eine ältere Woche zurückfallen
            print('Woche %s ist schon gebaut.' % online.group(1))
            return
    try:
        w = woche_rechnen(montag, o.datei)
    except (NochNicht, OSError) as e:                             # OSError: API nicht erreichbar
        print('Noch nicht genug Daten: %s' % e)
        sys.exit(1 if o.streng else 0)
    html = seite(w, heute)
    pruefen(html, w)
    schreibe(ziel, html)
    if not o.ziel:
        sitemap(heute)
        w['verlauf'][montag.isoformat()] = {'gebaut': heute.isoformat(), 'quelle': w['quelle'], 'gerichte': [g['slug'] for g in w['wahl']],
                                            'portion': {g['slug']: float(g['portion']) for g in w['wahl']},
                                            'angebote': {a['key']: [a['name'], a['packung'], a['preis']] for a in w['tabelle']}}
        schreibe(os.path.join(A.HIER, K['verlauf']), json.dumps(w['verlauf'], ensure_ascii=False, indent=1) + '\n')
    print('Gebaut: ' + K['name'] + ', Woche %s (%s), %d Angebote, Gerichte: %s' % (montag, w['quelle'], len(w['tabelle']), ', '.join('%s %s' % (g['slug'], g['portion']) for g in w['wahl'])))


if __name__ == '__main__':
    main()

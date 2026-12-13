# -*- coding: utf-8 -*-
"""Was sich je Kette unterscheidet. Alles andere (Rechnen, Auswahl, Vorlage) ist gemeinsam."""

ALDI_MARKEN = (r'^(MEINE METZGEREI|GOLDEN SEAFOOD|ALMARE SEAFOOD|ALMARE|GOURMET FINEST CUISINE|MILSANI|CUCINA|NUR NUR NATUR|KING’S CROWN|ALL SEASONS|'
               r'GUT DREI EICHEN|GÜLDENHOF|LE GUSTO|DELIKATO|GOLDÄHREN|BARILLA|MEGGLE|SALAKIS|FARMER NATURALS|LANDLIEBE)\s+')
OHNE_KARTE = ('Brauche ich eine App oder eine Kundenkarte für diese Preise?',
              'Nein. Alle Preise auf dieser Seite sind die normalen Regalpreise der Woche und gelten für alle.')


def _aldi(slug, name, anderer, prospekt, anderes_gebiet):
    return {
        'slug': slug, 'markt': name, 'name': name, 'komp': name.replace(' ', '-'), 'marken': ALDI_MARKEN, 'prospekt': prospekt, 'prospekt_text': name,
        'verlauf': 'verlauf-%s.json' % slug, 'ueblich': 'üblichen Discounter-Preisen', 'tabelle_ohne': 'ohne Kundenkarte',
        'gebiet': ('Gelten die Preise in jeder Filiale von %s?' % name,
                   'Wir vergleichen die Prospekte von %s aus allen Bundesländern, die wir einlesen, und zeigen hier nur Angebote, die überall gleich sind. '
                   'Einzelne Filialen können abweichen.' % name),
        'karte': OHNE_KARTE,
        'extra': [('Sind die Angebote bei %s und %s gleich?' % (name, anderer),
                   'Nein. Es sind zwei eigene Unternehmen mit eigenen Prospekten. %s findest du %s. Für %s gibt es eine eigene Seite, der Link steht oben.' % (anderer, anderes_gebiet, anderer))],
        'nachbar': ('Kaufst du bei %s ein? Das sind andere Angebote.' % anderer, '/angebote/%s/' % anderer.lower().replace(' ', '-').replace('ü', 'ue'), 'Zu den Angeboten von %s' % anderer),
    }


KETTEN = {
    'lidl': {
        'slug': 'lidl', 'markt': 'Lidl', 'name': 'Lidl', 'komp': 'Lidl', 'marken': None, 'prospekt': 'https://www.lidl.de/c/online-prospekte/s10005610', 'prospekt_text': 'Lidl auf lidl.de',
        'verlauf': 'verlauf.json', 'ueblich': 'üblichen Lidl-Preisen', 'tabelle_ohne': 'ohne Lidl Plus',
        'gebiet': ('Gelten die Preise in ganz Deutschland?',
                   'Ja. Wir vergleichen die Lidl-Prospekte aller 16 Bundesländer und zeigen hier nur Angebote, die überall gleich sind. Artikel, die sich je nach Region unterscheiden, lassen wir weg.'),
        'karte': ('Brauche ich Lidl Plus für diese Preise?',
                  'Nein. Alle Preise auf dieser Seite sind die normalen Regalpreise der Woche. Mit Lidl Plus sind manche Artikel noch günstiger.'),
        'extra': [], 'nachbar': None,
    },
    'aldi-sued': _aldi('aldi-sued', 'Aldi Süd', 'Aldi Nord', 'https://www.aldi-sued.de/prospekte', 'vor allem im Norden und Osten'),
    'aldi-nord': _aldi('aldi-nord', 'Aldi Nord', 'Aldi Süd', 'https://www.aldi-nord.de/prospekte.html', 'vor allem im Süden und Westen'),
}

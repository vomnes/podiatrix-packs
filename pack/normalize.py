"""Normalization of address text: the only place it is defined in this repo.

    normalize("Saint-Martin-d'Étampes") == "saint martin d etampes"

Three steps, in this order:
  1. lowercase;
  2. accents removed, with the explicit table below (œ → oe, æ → ae);
  3. every character that is not a-z or 0-9 becomes a space; runs of spaces
     collapse to one; no space at either end.

The FTS5 index of ban.sqlite stores normalize("numero suffixe voie code_postal
commune"). The app normalizes what the user types with the very same rule
(podiatrix: lib/model/normalize.dart), so both must change together: the shared
cases in tests/normalize_cases.json pin it down. Abbreviations (av → avenue …)
are expanded by the app on the query only, never in the index.
"""

ACCENTS = {
    'à': 'a', 'â': 'a', 'ä': 'a', 'á': 'a', 'ã': 'a', 'å': 'a',
    'ç': 'c',
    'é': 'e', 'è': 'e', 'ê': 'e', 'ë': 'e',
    'î': 'i', 'ï': 'i', 'í': 'i', 'ì': 'i',
    'ô': 'o', 'ö': 'o', 'ó': 'o', 'ò': 'o', 'õ': 'o',
    'ù': 'u', 'û': 'u', 'ü': 'u', 'ú': 'u',
    'ÿ': 'y', 'ñ': 'n',
    'œ': 'oe', 'æ': 'ae',
}

_KEEP = set('abcdefghijklmnopqrstuvwxyz0123456789')


def normalize(text: str) -> str:
    out = []
    space = True  # drops leading spaces and collapses runs
    for ch in text.lower():
        for c in ACCENTS.get(ch, ch):
            if c in _KEEP:
                out.append(c)
                space = False
            elif not space:
                out.append(' ')
                space = True
    return ''.join(out).rstrip()


def address_text(numero: str, suffixe: str, voie: str, code_postal: str, commune: str) -> str:
    """The text indexed for one address (lieux-dits: numero and suffixe empty)."""
    return normalize(f'{numero} {suffixe} {voie} {code_postal} {commune}')

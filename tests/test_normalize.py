import json
from pathlib import Path

from pack.normalize import address_text, normalize

CASES = json.loads((Path(__file__).parent / 'normalize_cases.json').read_text(encoding='utf-8'))['cases']


def test_shared_cases():
    for text, expected in CASES:
        assert normalize(text) == expected, text


def test_address_text_of_a_lieu_dit_has_no_number():
    assert address_text('', '', 'La Montagne', '91150', 'Étampes') == 'la montagne 91150 etampes'
    assert address_text('12', 'bis', 'Rue des Lilas', '91150', 'Étampes') == '12 bis rue des lilas 91150 etampes'

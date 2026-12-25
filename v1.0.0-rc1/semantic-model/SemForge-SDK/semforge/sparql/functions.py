#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""The platform's SPARQL functions, for rdflib: what shacl2flink compiles to SQL.

`ifn:jsonNumber(?json, "key1", "key2", …)` follows the keys in the JSON object
`?json` and gives the number found there as an xsd:double -- a JSON number, or a
string whose text is a number as shacl2flink reads one (`NUMBER_TEXT`). Anything
else -- a missing key, an object, other text, no JSON -- leaves it unbound.

The literal is written as Java writes a double (Flink's CAST to STRING), which is
the form shacl2flink fixes for SQLite too: `400` and `4e2` are `400.0`, `1e8` is
`1.0E8`, `1e-4` is `1.0E-4`. Python's own form differs (`100000000.0`), so the
lexical form is made here and kept by rdflib for STR().
"""
import json
import math
import re
from decimal import Decimal

IFN = 'https://industry-fusion.com/functions/v0.9/'
JSON_NUMBER = IFN + 'jsonNumber'

# The text of a number, as shacl2flink's number check (lib/utils.py NUMBER_TEXT).
NUMBER_TEXT = re.compile(r'^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?$')


def java_double_text(value):
    """`value` (a finite float) as Java's Double.toString writes it, for up to
    17 significant digits from Python's shortest round-trip digits."""
    if value == 0:
        return '-0.0' if math.copysign(1.0, value) < 0 else '0.0'
    magnitude = abs(value)
    if 1e-3 <= magnitude < 1e7:
        text = repr(value)
        if 'e' in text or 'E' in text:          # pragma: no cover -- repr is decimal here
            text = format(Decimal(text), 'f')
        return text if '.' in text else text + '.0'
    sign, all_digits, exponent = Decimal(repr(value)).as_tuple()
    power = exponent + len(all_digits) - 1         # of the leading digit
    digits = ''.join(map(str, all_digits)).rstrip('0') or '0'
    mantissa = digits[0] + '.' + (digits[1:] or '0')
    return ('-' if sign else '') + f'{mantissa}E{power}'


def json_number(text, keys):
    """The float found in JSON `text` along `keys`, or None."""
    try:
        node = json.loads(text)
    except (TypeError, ValueError):
        return None
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    if isinstance(node, bool):
        return None
    if isinstance(node, (int, float)):
        number = float(node)
    elif isinstance(node, str) and NUMBER_TEXT.match(node):
        number = float(node)
    else:
        return None
    return number if math.isfinite(number) else None


def _json_number(json_term, *keys):
    from rdflib import Literal
    from rdflib.namespace import XSD
    from rdflib.plugins.sparql.sparql import SPARQLError

    number = json_number(str(json_term), [str(key) for key in keys])
    if number is None:
        raise SPARQLError('ifn:jsonNumber: no number at this key path')
    # normalize=False: rdflib would write its own form of the double for STR()
    return Literal(java_double_text(number), datatype=XSD.double, normalize=False)


def install():
    """Make rdflib's SPARQL know the platform's functions. Idempotent."""
    from rdflib import URIRef
    from rdflib.plugins.sparql.operators import register_custom_function

    register_custom_function(URIRef(JSON_NUMBER), _json_number, override=True)

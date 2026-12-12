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
"""lib/fast_yaml.py writes exactly what ruamel.yaml's own emitter writes."""

import io
import random

import pytest
import ruamel.yaml
from ruamel.yaml.scalarstring import DoubleQuotedScalarString, LiteralScalarString

from lib.fast_yaml import FastEmitter, yaml_dumper

# Characters that matter to the writer: spaces, breaks, quotes, backslashes,
# control characters, the escapes with names, non-ASCII on both sides of the
# allow_unicode ranges, a BOM, a surrogate-range neighbour and an astral one.
ALPHABET = list('abcdefghijklmnopqrstuvwxyz0123456789') * 4 + \
    [' '] * 30 + ['\n'] * 6 + list('"\'\\`{}[],:#&*!|>%@-?') + \
    ['\t', '\r', '\0', '\x07', '\x1b', '\x7f', '\x85', '\xa0', '\xe9', '\u2028', '\u2029',
     '\ufeff', '\ud7ff', '\ue000', '\ufffd', '\ufffe', '\U0001f600', '\u00e4', '\u00df', '\u4e2d']


def random_string(rng, length):
    return ''.join(rng.choice(ALPHABET) for _ in range(length))


def documents(seed):
    rng = random.Random(seed)
    docs = []
    for _ in range(60):
        values = [random_string(rng, rng.randint(0, 400)) for _ in range(rng.randint(1, 6))]
        # long words: a fold point only after an escape, or none at all
        values.append('x' * rng.randint(70, 200) + rng.choice(['\n', '\\', '"', '\t', ' ']) +
                      'y' * rng.randint(70, 200))
        values.append(' ' * rng.randint(1, 5) + random_string(rng, 150) + ' ' * rng.randint(0, 3) + '\n')
        values.append('\n' * rng.randint(1, 3))
        # one line: the plain-scalar decisions
        one_line = [c for c in ALPHABET if c not in '\n\x85\u2028\u2029']
        for _ in range(12):
            text = ''.join(rng.choice(one_line) for _ in range(rng.choice([1, 2, 3, 8, 40, 120, 300])))
            values.append(rng.choice(['', '', '-', '- ', '---', '...', '?', '? ', ':', ': ', '#', ' ', '@']) + text)
        values += ['-', '?', ':', '#', 'a: b', 'a :b', 'a #b', 'a#b', 'x,y', '{x}', 'a ', ' a', 'ok',
                   "CAST (NULL as STRING),'http://x/y',1", 'a,b', 'a?b', 'a[0]', 'x}']
        # plain text, as the constraint rows: words and runs of spaces, long enough to fold
        words = ['INSERT', 'INTO', 'VALUES(0,CAST', '(NULL', 'as', "STRING),'http://x/y#z',1,'0'", 'a', 'bb',
                 'x' * 90, ',', "'it''s'"]
        for _ in range(4):
            values.append(''.join(rng.choice(words) + ' ' * rng.choice([1, 1, 1, 2, 3])
                                  for _ in range(rng.randint(20, 120))).strip(' '))
        literal = LiteralScalarString(rng.choice(['one line ', 'one line', 'x  ']))
        docs.append({'apiVersion': 'v1', 'data': {i: v for i, v in enumerate(values)},
                     'list': values[:3], random_string(rng, 20) + '\n': 'key with a break',
                     'styled': [DoubleQuotedScalarString(values[0]), LiteralScalarString(values[1].strip(' ') or 'x'),
                                literal]})
    return docs


def dump(data, emitter, width=None, unicode=True, indent=None, version=None, flow=False):
    yaml = ruamel.yaml.YAML()
    if version is not None:
        yaml.version = version
    if flow:
        yaml.default_flow_style = True
    if emitter is not None:
        yaml.Emitter = emitter
    if width is not None:
        yaml.width = width
    yaml.allow_unicode = unicode
    if indent is not None:
        yaml.indent(mapping=indent, sequence=indent + 2, offset=indent)
    out = io.StringIO()
    yaml.dump(data, out)
    return out.getvalue()


@pytest.mark.parametrize('seed', range(3))
@pytest.mark.parametrize('width,unicode,indent', [(None, True, None), (None, False, None),
                                                  (30, True, None), (120, True, 4), (12, False, 2)])
def test_same_bytes_as_ruamel(seed, width, unicode, indent):
    for doc in documents(seed):
        assert dump(doc, FastEmitter, width, unicode, indent) == dump(doc, None, width, unicode, indent)


@pytest.mark.parametrize('seed', range(3))
@pytest.mark.parametrize('version,flow', [((1, 1), False), ((1, 1), True), (None, True)])
def test_same_bytes_as_ruamel_in_yaml_1_1_and_flow_style(seed, version, flow):
    for doc in documents(seed):
        assert dump(doc, FastEmitter, version=version, flow=flow) == dump(doc, None, version=version, flow=flow)


def test_the_generated_sql_shape():
    """Indented SQL with backticks and quotes, as the ConfigMaps hold it."""
    sql = '\n'.join(f"            SELECT A.`id{i}` AS this, 'it''s' AS \"q\" -- comment {i} " + 'w' * (i % 90)
                    for i in range(300))
    doc = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'm'}, 'data': {0: sql, 1: sql + ' '}}
    assert dump(doc, FastEmitter) == dump(doc, None)


def test_yaml_dumper_uses_the_fast_emitter():
    yaml = yaml_dumper()
    out = io.StringIO()
    yaml.dump({'a': 'x\ny'}, out)
    assert yaml.Emitter is FastEmitter
    assert out.getvalue() == 'a: "x\\ny"\n'


def ruamel_special(ch, allow_unicode, unicode_supplementary):
    """ruamel.yaml's Emitter.analyze_scalar: is ch a special character?"""
    if ch == '\n' or '\x20' <= ch <= '\x7E':
        return False
    unicode_char = (ch == '\x85' or '\xA0' <= ch <= '\uD7FF' or '\uE000' <= ch <= '\uFFFD' or
                    (unicode_supplementary and '\U00010000' <= ch <= '\U0010FFFF')) and \
        ch != '\uFEFF'
    return not (unicode_char and allow_unicode)


@pytest.mark.parametrize('allow_unicode', [True, False])
@pytest.mark.parametrize('unicode_supplementary', [True, False])
def test_special_characters_as_ruamel_for_every_code_point(allow_unicode, unicode_supplementary):
    from lib.fast_yaml import _SPECIAL
    pattern = _SPECIAL[(allow_unicode, unicode_supplementary)]
    wrong = [hex(code) for code in range(0x110000)
             if (pattern.search(chr(code)) is not None) !=
             ruamel_special(chr(code), allow_unicode, unicode_supplementary)]
    assert wrong == []


def test_the_patterns_name_no_character_beyond_the_bmp():
    """A character beyond U+FFFF in a pattern's text is read as U+FFFD by code
    scanning, which then reports a range overlapping \\uff00-\\ufffd
    (py/overly-large-range); the patterns say the same with BMP characters."""
    import lib.fast_yaml as fast_yaml
    patterns = [p.pattern for p in fast_yaml._SPECIAL.values()] + \
        [p.pattern for p in fast_yaml._ESCAPED.values()]
    assert [p for p in patterns if any(ord(c) > 0xFFFF for c in p)] == []

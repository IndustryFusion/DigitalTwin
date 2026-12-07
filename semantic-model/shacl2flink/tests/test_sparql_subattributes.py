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
"""Sub-attributes, the JSON payload and ifn:jsonNumber in SPARQL expressions
(openspec gh-1300-opcua-rulesets, shacl2flink/sparql-expressions).

As in test_sparql_semantics: every query is evaluated by rdflib on the model,
with ifn:jsonNumber registered as the pySHACL comparison registers it, and as
the SQL it compiles to, in SQLite. The same must come out of both.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys

import pytest
import rdflib

import lib.utils as utils
from lib import sparql_ladder
from lib.jsonld_numbers import read_jsonld
from lib.query_check import check
from lib.sparql_to_sql import translate_sparql

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, 'pyshacl-compare'))
import ifn_functions  # noqa: E402

ifn_functions.install()

EX = 'https://example.org/'
PREFIXES = f'''PREFIX ex: <{EX}>
PREFIX ngsild: <https://uri.etsi.org/ngsi-ld/>
PREFIX ifn: <https://industry-fusion.com/functions/v0.9/>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
'''
CONTEXT = {'@context': [{'ex': {'@id': EX, '@prefix': True},
                         'xsd': {'@id': 'http://www.w3.org/2001/XMLSchema#', '@prefix': True},
                         'ngsi-ld': {'@id': 'https://uri.etsi.org/ngsi-ld/', '@prefix': True},
                         'id': '@id', 'type': '@type', 'value': 'ngsi-ld:hasValue',
                         'object': {'@id': 'ngsi-ld:hasObject', '@type': '@id'},
                         'json': {'@id': 'ngsi-ld:hasJSON', '@type': '@json'},
                         'Property': 'ngsi-ld:Property', 'Relationship': 'ngsi-ld:Relationship',
                         'JsonProperty': 'ngsi-ld:JsonProperty'}]}
SHAPES = f'''@prefix ex: <{EX}> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
ex:MachineShape a sh:NodeShape ; sh:targetClass ex:Machine .
'''
KNOWLEDGE = f'''@prefix ex: <{EX}> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
ex:Machine a owl:Class .
'''


def prop(value, **subs):
    return dict({'type': 'Property', 'value': value}, **{f'ex:{name}': sub for name, sub in subs.items()})


def range_of(low=None, high=None, **more):
    rng = {key: value for key, value in (('xsd:Low', low), ('xsd:High', high)) if value is not None}
    return {'type': 'JsonProperty', 'json': {'xsd:Body': dict({'xsd:Range': rng}, **more)}}


def machine(number, **attributes):
    return dict({'id': f'urn:m:{number}', 'type': 'ex:Machine'},
                **{f'ex:{name}': value for name, value in attributes.items()})


MODEL = [
    # above its own limit
    machine(1, temperature=prop(50, limit=prop(40)), pressure=prop(3, limit=prop(5))),
    # only the pressure above its own
    machine(2, temperature=prop(30, limit=prop(40)), pressure=prop(9, limit=prop(5))),
    # no limit of the temperature; the pressure's is lower than the temperature
    machine(3, temperature=prop(50), pressure=prop(1, limit=prop(0.5))),
    # a limit of a relationship, and a temperature on the limit
    machine(4, temperature=prop(10, limit=prop(20)),
            hasPart={'type': 'Relationship', 'object': 'urn:m:1', 'ex:limit': prop(1)}),
    # ranges as JSON
    machine(5, temperature=prop(500, range=range_of(0.0, 400.0)), pressure=prop(3, range=range_of(4))),
    machine(6, temperature=prop(-1, range=range_of(0, 400)), pressure=prop(2, range=range_of(high=1e8))),
    machine(7, temperature=prop(0.3, range=range_of(high='0.30000000000000004')),
            pressure=prop(5, range=range_of(high='abc'))),
    machine(8, temperature=prop(1, range=range_of(low=True, high={'v': 1}))),
    machine(9, config={'type': 'JsonProperty', 'json': {'a': {'b': 4e2}}},
            other={'type': 'JsonProperty', 'json': {'a': {'b': 1e-4}}}),
    machine(10, config={'type': 'JsonProperty', 'json': {'a': {'b': 400}}},
            other={'type': 'JsonProperty', 'json': {'a': {'b': '-2'}}}),
    machine(11, config={'type': 'JsonProperty', 'json': {'a': {'b': 0.5}}},
            other={'type': 'JsonProperty', 'json': {'a': [1]}}),
    machine(12, config={'type': 'JsonProperty', 'json': {'a': {'c': 1}}}),
]
MACHINES = [f'urn:m:{n}' for n in range(1, 13)]

SAME = {
    # The value of a sub-attribute: the limit of its own attribute, not another's
    'the value of a sub-attribute':
        '$this ex:temperature [ ngsild:hasValue ?v ; ex:limit [ ngsild:hasValue ?l ] ] . FILTER(?v > ?l)',
    # Through a path
    'through a path': '$this ex:temperature ?a . ?a ngsild:hasValue ?v . ?a ex:limit/ngsild:hasValue ?l . '
                      'FILTER(?v > ?l)',
    'a named sub-attribute': '$this ex:temperature ?a . ?a ngsild:hasValue ?v . ?a ex:limit ?s . '
                             '?s ngsild:hasValue ?l . FILTER(?v > ?l)',
    'any attribute above its limit': '$this ?attribute ?a . ?a ngsild:hasValue ?v . ?a ex:limit ?s . '
                                     '?s ngsild:hasValue ?l . FILTER(?v > ?l)',
    'only the sub-attribute': '$this ex:temperature ?a . ?a ex:limit [ ngsild:hasValue ?l ] . FILTER(?l > 30)',
    'a sub-attribute of a relationship': '$this ex:hasPart [ ngsild:hasObject ?p ; ex:limit [ ngsild:hasValue ?l ] '
                                         '] . ?p ex:temperature [ ngsild:hasValue ?v ] . FILTER(?v > ?l)',
    'a sub-attribute in not exists': '$this ex:temperature [ ngsild:hasValue ?v ] . '
                                     'FILTER NOT EXISTS { $this ex:temperature [ ex:limit [ ngsild:hasValue ?l ] ] }',
    'a sub-attribute in an optional': '$this ex:pressure [ ngsild:hasValue ?v ] . '
                                      'OPTIONAL { $this ex:temperature [ ex:limit [ ngsild:hasValue ?l ] ] } '
                                      'FILTER(!BOUND(?l))',
    'a JSON payload': '$this ex:config [ ngsild:hasJSON ?j ] . FILTER(BOUND(?j))',
    'a number of a JSON payload': '$this ex:config [ ngsild:hasJSON ?j ] . '
                                  'FILTER(ifn:jsonNumber(?j, "a", "b") > 300)',
    'JSON of a sub-attribute': '$this ?attribute ?a . ?a ngsild:hasValue ?v . ?a ex:range [ ngsild:hasJSON ?j ] . '
                               'BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:High") AS ?high) '
                               'FILTER(?v > ?high)',
    'below the low bound': '$this ?attribute ?a . ?a ngsild:hasValue ?v . ?a ex:range [ ngsild:hasJSON ?j ] . '
                           'BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:Low") AS ?low) '
                           'FILTER(BOUND(?low) && ?v < ?low)',
    # Seventeen digits: 0.3 is below 0.30000000000000004 in every engine
    'seventeen digits': '$this ex:temperature [ ngsild:hasValue ?v ; ex:range [ ngsild:hasJSON ?j ] ] . '
                        'BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:High") AS ?high) '
                        'FILTER(?v < ?high)',
}


def select(where, projection='$this'):
    return f'{PREFIXES}SELECT {projection} WHERE {{ {where} }}'


@pytest.fixture(scope='module')
def platform(tmp_path_factory):
    """(graph the query is written against, graph it is compiled with, database)."""
    root = str(tmp_path_factory.mktemp('platform'))

    def write(name, text):
        with open(os.path.join(root, name), 'w') as handle:
            handle.write(text)
    write('shacl.ttl', SHAPES)
    write('knowledge.ttl', KNOWLEDGE)
    write('model.jsonld', json.dumps([dict(entity, **CONTEXT) for entity in MODEL]))
    os.makedirs(os.path.join(root, 'output'))
    for script, args in (('create_rdf_table.py', ['knowledge.ttl']), ('create_core_tables.py', []),
                         ('create_ngsild_tables.py', []),
                         ('create_ngsild_models.py', ['shacl.ttl', 'knowledge.ttl', 'model.jsonld'])):
        subprocess.run([sys.executable, os.path.join(TOOLS, script)] + args, cwd=root, check=True,
                       env=dict(os.environ, PYTHONPATH=TOOLS), capture_output=True)
    database = sqlite3.connect(':memory:')
    database.create_function('REGEXP', 2, lambda pattern, text: text is not None and
                             re.search(pattern, str(text)) is not None)
    for name in ('rdf', 'core', 'ngsild', 'ngsild-models'):
        with open(os.path.join(root, 'output', f'{name}.sqlite')) as handle:
            database.executescript(handle.read())
    written = rdflib.Graph()
    text, base = read_jsonld(os.path.join(root, 'model.jsonld'))
    written.parse(data=text, format='json-ld', publicID=base)
    knowledge = utils.load_graph(os.path.join(root, 'shacl.ttl'), os.path.join(root, 'knowledge.ttl'))
    return written, utils.transitive_closure(knowledge), database


def in_sparql(graph, where, projection='$this'):
    query = select(where, projection)
    found = set()
    for entity in MACHINES:
        for row in graph.query(query, initBindings={'this': rdflib.URIRef(entity)}):
            found.add(tuple(str(term) if term is not None else None for term in row))
    return sorted(found, key=str)


def in_sql(platform, where, projection='$this'):
    sql, _ = translate_sparql(None, None, select(where, projection), rdflib.URIRef(EX + 'Machine'), platform[1])
    utils.process_sql_dialect(sql, False)                       # what Flink gets is complete, too
    rows = platform[2].execute(utils.process_sql_dialect(sql, True)).fetchall()
    return sorted({tuple(str(term) if term is not None else None for term in row) for row in rows}, key=str)


@pytest.mark.parametrize('name', sorted(SAME))
def test_a_query_answers_the_same(platform, name):
    expected = in_sparql(platform[0], SAME[name])
    assert expected, 'a query nothing answers proves nothing'
    assert len(expected) < len(MACHINES), 'nor does one everything answers'
    assert in_sql(platform, SAME[name]) == expected


def test_the_value_of_a_sub_attribute(platform):
    """Its own limit, not another attribute's (urn:m:3) and not another entity's."""
    assert in_sql(platform, SAME['the value of a sub-attribute']) == [('urn:m:1',)]


def test_through_a_path_answers_what_the_blank_node_answers(platform):
    assert in_sql(platform, SAME['through a path']) == in_sql(platform, SAME['the value of a sub-attribute'])


def test_with_a_variable_attribute(platform):
    """Every attribute with the sub-attribute, its name in ?attribute."""
    where = '$this ?attribute ?a . ?a ngsild:hasValue ?v . ?a ex:limit ?s . ?s ngsild:hasValue ?l'
    expected = in_sparql(platform[0], where, '$this ?attribute ?v ?l')
    assert {(row[0], row[1]) for row in expected} == {
        ('urn:m:1', EX + 'temperature'), ('urn:m:1', EX + 'pressure'), ('urn:m:2', EX + 'temperature'),
        ('urn:m:2', EX + 'pressure'), ('urn:m:3', EX + 'pressure'), ('urn:m:4', EX + 'temperature')}
    assert [(row[0], row[1]) for row in in_sql(platform, where, '$this ?attribute')] == \
        sorted({(row[0], row[1]) for row in expected}, key=str)


# The text of a number read from JSON: STR of the result, in rdflib (ifn_functions) and in SQLite
TEXT = ('$this ?attribute [ ngsild:hasJSON ?j ] . BIND(ifn:jsonNumber(?j, "a", "b") AS ?n) '
        'BIND(IF(BOUND(?n), STR(?n), "unbound") AS ?text)')


def test_the_text_of_a_number_read_from_json(platform):
    expected = in_sparql(platform[0], TEXT, '$this ?attribute ?text')
    rows = in_sql(platform, TEXT, '$this ?attribute ?text')
    found = [(entity, attribute, text[1:-1]) for entity, attribute, text in rows]
    assert found == expected
    texts = {(entity, attribute.rsplit('/', 1)[-1]): text for entity, attribute, text in found}
    assert texts == {('urn:m:9', 'config'): '400.0', ('urn:m:9', 'other'): '1.0E-4',
                     ('urn:m:10', 'config'): '400.0', ('urn:m:10', 'other'): '-2.0',
                     ('urn:m:11', 'config'): '0.5', ('urn:m:11', 'other'): 'unbound',
                     ('urn:m:12', 'config'): 'unbound'}


def test_the_eurange_rule(platform):
    """The rule of uarules-core (design, decision 9), with the attributes of these examples."""
    where = '''$this ?attribute ?a .
    ?a ngsild:hasValue ?value .
    ?a ex:range [ ngsild:hasJSON ?j ] .
    BIND(xsd:double(?value) AS ?v)
    BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:Low") AS ?low)
    BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:High") AS ?high)
    FILTER(!(BOUND(?low) && BOUND(?high) && ?low > ?high))
    FILTER((BOUND(?low) && ?v < ?low) || (BOUND(?high) && ?v > ?high))
    BIND(CONCAT(STR(?attribute), " not in [", IF(BOUND(?low), STR(?low), "-INF"), ", ",
                IF(BOUND(?high), STR(?high), "INF"), "]") AS ?text)'''
    expected = in_sparql(platform[0], where, '$this ?text')
    found = [(entity, text[1:-1]) for entity, text in in_sql(platform, where, '$this ?text')]
    assert found == expected == [('urn:m:5', EX + 'pressure not in [4.0, INF]'),
                                 ('urn:m:5', EX + 'temperature not in [0.0, 400.0]'),
                                 ('urn:m:6', EX + 'temperature not in [0.0, 400.0]')]


@pytest.mark.parametrize('json_text, keys, number', [
    ('{"a": {"b": 400}}', ['a', 'b'], 400.0), ('{"a": {"b": 4e2}}', ['a', 'b'], 400.0),
    ('{"a": {"b": "400"}}', ['a', 'b'], 400.0), ('{"a": {"b": "abc"}}', ['a', 'b'], None),
    ('{"a": {"b": " 5 "}}', ['a', 'b'], None), ('{"a": {"b": true}}', ['a', 'b'], None),
    ('{"a": {"b": null}}', ['a', 'b'], None), ('{"a": {"b": {"c": 1}}}', ['a', 'b'], None),
    ('{"a": {"b": [1]}}', ['a', 'b'], None), ('{"a": {"c": 1}}', ['a', 'b'], None),
    ('not json', ['a'], None), ('[1]', ['a'], None), ('{"a": 1e400}', ['a'], None),
    ('{"xsd:Body": {"a.b": 2}}', ['xsd:Body', 'a.b'], 2.0), ('{"a": -2}', ['a'], -2.0)])
def test_a_number_read_from_json(json_text, keys, number):
    """Present, or missing or not a number, in SQLite as in ifn_functions."""
    assert ifn_functions.json_number(json_text, keys) == number
    quoted = json_text.replace("'", "''")
    sql = utils.process_sql_dialect(utils.json_number_macro('payload', keys), True)
    database = sqlite3.connect(':memory:')
    database.create_function('REGEXP', 2, lambda pattern, text: text is not None and
                             re.search(pattern, str(text)) is not None)
    assert database.execute(f"SELECT {sql} FROM (SELECT '{quoted}' AS payload)").fetchone()[0] == number
    flink = utils.process_sql_dialect(utils.json_number_macro("`T`.`attributeValue`", keys), False)
    assert 'JSON_VALUE(CAST(`T`.`attributeValue` AS STRING), ' in flink and 'TRY_CAST' in flink


@pytest.mark.parametrize('value', [400.0, 0.5, -2.0, 1e8, 1e-4, 0.001, 9999999.0, 1e7, 12345678.9, -1.5e-10,
                                   0.0, 123456.789012345, 1.5e300, 0.30000000000000004])
def test_the_text_of_a_double(value):
    """As Java writes it, for up to 15 significant digits."""
    database = sqlite3.connect(':memory:')
    text = database.execute('SELECT ' + utils.process_sql_dialect(f'SQL_DIALECT_DOUBLE_TEXT{{{value!r}}}',
                                                                  True)).fetchone()[0]
    expected = ifn_functions.java_double_text(value)
    if value == 0.30000000000000004:
        assert (text, expected) == ('0.3', '0.30000000000000004')      # more than 15 digits may differ
    else:
        assert text == expected
    assert utils.process_sql_dialect(f'SQL_DIALECT_DOUBLE_TEXT{{{value!r}}}', False) == \
        f'CAST(CAST({value!r} AS DOUBLE) AS STRING)'


REFUSED = {
    'a sub-attribute of a sub-attribute': (
        '$this ex:temperature [ ngsild:hasValue ?v ; ex:limit [ ngsild:hasValue ?l ; ex:trust [ ngsild:hasValue ?t '
        '] ] ]', 'sub-attribute of a sub-attribute'),
    'a sub-attribute of a sub-attribute only': (
        '$this ex:temperature [ ngsild:hasValue ?v ; ex:limit [ ex:trust [ ngsild:hasValue ?t ] ] ]',
        'sub-attribute of a sub-attribute'),
    'a value of a sub-attribute without its instance': (
        '$this ex:temperature [ ngsild:hasValue ?v ; ex:limit ?l ]', 'without the instance of the sub-attribute'),
    'a variable predicate for a sub-attribute': (
        '$this ex:temperature [ ngsild:hasValue ?v ; ?sub [ ngsild:hasValue ?l ] ]',
        'variable predicate for a sub-attribute'),
    'JSON compared as a text': ('$this ex:config [ ngsild:hasJSON ?j ] . FILTER(?j = "{}")', 'JSON payload'),
    'JSON as a text': ('$this ex:config [ ngsild:hasJSON ?j ] . BIND(STR(?j) AS ?t)', 'JSON payload'),
    'JSON in two places': ('$this ex:config [ ngsild:hasJSON ?j ] . $this ex:other [ ngsild:hasJSON ?j ]',
                           'JSON payload'),
    'JSON projected': ('$this ex:config [ ngsild:hasJSON ?j ]', 'JSON payload'),
    'a key that is not constant': ('$this ex:config [ ngsild:hasJSON ?j ] . '
                                   'BIND("a" AS ?k) BIND(ifn:jsonNumber(?j, ?k) AS ?n)', 'ifn:jsonNumber'),
    'no JSON payload': ('$this ex:temperature [ ngsild:hasValue ?v ] . BIND(ifn:jsonNumber(?v, "a") AS ?n)',
                        'ifn:jsonNumber'),
    'no key': ('$this ex:config [ ngsild:hasJSON ?j ] . BIND(ifn:jsonNumber(?j) AS ?n)', 'ifn:jsonNumber'),
    'a quote in a key': ('$this ex:config [ ngsild:hasJSON ?j ] . BIND(ifn:jsonNumber(?j, "a\'b") AS ?n)',
                         'ifn:jsonNumber'),
    'a number in concat': ('$this ex:config [ ngsild:hasJSON ?j ] . BIND(ifn:jsonNumber(?j, "a") AS ?n) '
                           'BIND(CONCAT("x", ?n) AS ?t)', 'STR(?n)'),
}


@pytest.mark.parametrize('name', sorted(REFUSED))
def test_what_is_not_compiled_is_refused_by_name(platform, name):
    where, said = REFUSED[name]
    projection = '$this ?j' if name == 'JSON projected' else '$this'
    problems = check(platform[1], draft={'target': rdflib.URIRef(EX + 'Machine'), 'query': select(where, projection)})
    assert len(problems) == 1 and said.lower() in problems[0].reason.lower(), problems
    assert 'defect' not in problems[0].reason


LADDER_SHAPES = f'''@prefix ex: <{EX}> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
ex:LimitShape a sh:NodeShape ; sh:targetClass ex:Machine ;
    sh:sparql [ sh:message "{{?attribute}} above its limit" ; sh:select """{PREFIXES}
SELECT $this ?attribute WHERE {{ QUERY }}""" ] .
'''


@pytest.mark.parametrize('where, said', [
    ('$this ex:temperature [ ngsild:hasValue ?v ; ex:limit [ ngsild:hasValue ?l ] ] . FILTER(?v > ?l)',
     f'the sub-attribute <{EX}limit>'),
    ('$this ex:temperature ?a . ?a ngsild:hasValue ?v . ?a ex:limit/ngsild:hasValue ?l . FILTER(?v > ?l)',
     f'the sub-attribute <{EX}limit>'),
    ('$this ?attribute ?a . ?a ngsild:hasValue ?v . ?a ex:range [ ngsild:hasJSON ?j ] . '
     'FILTER(ifn:jsonNumber(?j, "a") < ?v)', f'the sub-attribute <{EX}range>'),
    ('$this ex:config [ ngsild:hasJSON ?j ] . FILTER(BOUND(?j))', 'the JSON payload (ngsild:hasJSON)'),
    ('$this ex:temperature [ ngsild:hasValue ?v ] . BIND(ifn:jsonNumber(?v, "a") AS ?n) FILTER(?n > 1)',
     'jsonNumber')])
def test_the_ladder_refuses_by_name(where, said):
    """The ladder method: the build fails and names the sub-attribute, the JSON payload or the function."""
    graph = rdflib.Graph()
    graph.parse(data=LADDER_SHAPES.replace('QUERY', where), format='turtle')
    graph.parse(data=KNOWLEDGE, format='turtle')
    with pytest.raises(sparql_ladder.UnsupportedQuery) as refused:
        sparql_ladder.compile_rules(utils.transitive_closure(graph), graph, {'sh': rdflib.SH, 'rdfs': rdflib.RDFS})
    assert said in str(refused.value) and 'SPARQL_ENGINE=classic' in str(refused.value)


def test_the_eurange_alerts_belong_to_the_shacl_validator():
    """A deployment of a changed package closes the open alerts of service
    "SHACL Validator" (shacl-resync REPLACE=package) before the re-snapshot
    raises what is still violated: the alerts of the rule set's rules are
    among them, so a rule switched off leaves no alert open."""
    import importlib

    shacl_sparql_to_sql = importlib.reload(importlib.import_module('lib.shacl_sparql_to_sql'))
    core = os.path.join(os.path.dirname(__file__), '..', '..', 'opcua', 'rulesets', 'core')
    sqlite, (flink, _, _) = shacl_sparql_to_sql.translate(
        os.path.join(core, 'shacl', 'eurange.ttl'), os.path.join(core, 'knowledge', 'uarules-core.ttl'), {})
    alerts = [s for s in sqlite.split(';') if 'alerts_bulk' in s and 'EURange' in s]
    assert alerts and all("'[SHACL Validator]' AS service" in s for s in alerts)
    flink_text = '\n'.join(map(str, flink))
    assert 'EURange' in flink_text and "ARRAY ['SHACL Validator'] AS service" in flink_text

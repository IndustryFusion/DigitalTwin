#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""
Every query of tests/test_sparql_semantics.py through SPARQL_ENGINE=ladder
(ALPHA): either the ladder refuses it by name, or it answers as SPARQL does
and as the classic method does, the text of every alert included.
"""
import importlib
import json
import os
import re
import sqlite3
import subprocess
import sys

import pytest
import rdflib

import lib.utils as utils
from lib import shacl_construct_to_sql, shacl_sparql_to_sql, sparql_ladder, sparql_ladder_sql
from lib.jsonld_numbers import read_jsonld
import test_sparql_semantics as semantics

TOOLS = semantics.TOOLS
EX = semantics.EX
SH_PREFIXES = {'sh': rdflib.SH, 'rdfs': rdflib.RDFS}

# What the ladder does not compile, and the words it says so with. Anything
# else it refuses fails the test: nothing is refused unnoticed.
LADDER_REFUSED = {
    'a relationship between two known': 'the predicate',
    'a state valid for the class or a subclass, exists': 'the expression Builtin_EXISTS',
    'any attribute': 'the predicate',
    'any property': 'the predicate',
    'any property, by knowledge': 'the predicate',
    'any property, by name': 'the predicate',
    'any property, by number': 'the predicate',
    'any property, by text': 'the predicate',
    'any property, by value': 'the predicate',
    'any property, name known first': 'the predicate',
    'any property, none of': 'the predicate',
    'any property, one of': 'the predicate',
    'any relationship': 'the predicate',
    'any relationship, on': 'the predicate',
    'any value in concat': 'the predicate',
    'another name in the group that binds it': 'the variable ?p where nothing binds it',
    'backwards, then on': 'the predicate Path(',
    'exists': 'the expression Builtin_EXISTS',
    'exists, in two': 'the expression Builtin_EXISTS',
    'exists, the same attribute': 'the expression Builtin_EXISTS',
    'exists, the same attribute of another': 'the expression Builtin_EXISTS',
    'exists, the same relationship': 'the expression Builtin_EXISTS',
    'inverse path': 'the predicate Path(',
    'not exists any': 'the predicate',
    'not exists, any of the same': 'the predicate',
    'not exists, with an outer value': 'the variable ?v where nothing binds it',
    'one time in two attributes': 'the predicate',
    'path': 'the predicate Path(',
    'path in the knowledge': 'the predicate Path(',
    'the same attribute of another': 'the predicate',
    'three steps': 'the predicate Path(',
    'two attributes, one value': 'the predicate',
}


@pytest.fixture(scope='module')
def platform(tmp_path_factory):
    """(folder, graph the queries are written against, database with the data)."""
    return build_platform(tmp_path_factory)


def build_platform(tmp_path_factory):
    """The platform fixture, also of tests/test_sparql_ladder_fallback.py."""
    root = tmp_path_factory.mktemp('ladder-platform')
    (root / 'knowledge.ttl').write_text(semantics.KNOWLEDGE)
    (root / 'shacl.ttl').write_text(semantics.SHAPES)
    (root / 'model.jsonld').write_text(json.dumps([dict(entity, **semantics.CONTEXT) for entity in semantics.MODEL]))
    (root / 'output').mkdir()
    for script, args in (('create_rdf_table.py', ['knowledge.ttl']), ('create_core_tables.py', []),
                         ('create_ngsild_tables.py', []),
                         ('create_ngsild_models.py', ['shacl.ttl', 'knowledge.ttl', 'model.jsonld'])):
        subprocess.run([sys.executable, os.path.join(TOOLS, script)] + args, cwd=root, check=True,
                       env=dict(os.environ, PYTHONPATH=TOOLS), capture_output=True)
    database = sqlite3.connect(':memory:')
    for name in ('rdf', 'core', 'ngsild', 'ngsild-models'):
        database.executescript((root / 'output' / f'{name}.sqlite').read_text())
    written = rdflib.Graph()
    text, base = read_jsonld(str(root / 'model.jsonld'))
    written.parse(data=text, format='json-ld', publicID=base)
    written.parse(data=semantics.KNOWLEDGE, format='turtle')
    return root, written, database


def shape_file(platform, name, kind, query, target='Machine'):
    message = '{?text}' if '?text' in query.split('WHERE')[0] else 'found'
    body = f'sh:message "{message}" ; sh:select' if kind == 'sparql' else 'a sh:SPARQLRule ; sh:construct'
    folder = platform[0] / re.sub(r'\W+', '-', f'{kind}-{target}-{name}')
    folder.mkdir(exist_ok=True)
    escaped = query.replace('\\', '\\\\').replace('"""', '\\"\\"\\"')
    (folder / 'shacl.ttl').write_text(
        semantics.SHAPES + f'ex:Checked a sh:NodeShape ; sh:targetClass ex:{target} ; '
        f'sh:{"sparql" if kind == "sparql" else "rule"} [ {body} """{escaped}""" ] .\n')
    return str(folder / 'shacl.ttl'), str(platform[0] / 'knowledge.ttl')


def run(platform, sql, ladder):
    database = sqlite3.connect(':memory:')
    platform[2].backup(database)
    database.create_function('REGEXP', 2, lambda pattern, text: text is not None and
                             re.search(pattern, str(text)) is not None)
    if ladder:
        sparql_ladder.register_sqlite(database)
    database.executescript(sql)
    alerts = database.execute("SELECT resource, severity, `text` FROM alerts_bulk "
                              "WHERE event LIKE '%Checked%'").fetchall()
    written = database.execute(f"SELECT entityId, attributeValue FROM attributes_insert_filter "
                               f"WHERE name = '{EX}summary'").fetchall()
    return sorted(alerts), sorted(set(written))


def both(platform, name, kind, query, target='Machine'):
    """(classic, ladder) results, or (classic, the refusal) when the ladder refuses."""
    shacl, knowledgefile = shape_file(platform, name, kind, query, target)
    knowledge = rdflib.Graph().parse(knowledgefile)
    classic = importlib.reload(shacl_sparql_to_sql).translate(shacl, knowledgefile, SH_PREFIXES)[0] + \
        importlib.reload(shacl_construct_to_sql).translate(shacl, knowledge)[0]
    try:
        ladder = sparql_ladder_sql.translate(shacl, knowledgefile, knowledge, SH_PREFIXES)[0]
    except utils.UnsupportedShape as refusal:
        return run(platform, classic, False), refusal
    return run(platform, classic, False), run(platform, ladder, True)


def check(platform, name, kind, query, target='Machine'):
    classic, ladder = both(platform, name, kind, query, target)
    if isinstance(ladder, Exception):
        assert name in LADDER_REFUSED, f'refused unexpectedly: {ladder}'
        assert LADDER_REFUSED[name] in str(ladder) and 'SPARQL_ENGINE=classic' in str(ladder)
        return classic, None
    assert name not in LADDER_REFUSED, 'compiled now: take it off the list'
    assert ladder == classic
    return classic, ladder


def select(where, text=True):
    return f'{semantics.PREFIXES}SELECT $this {"?text " if text else ""}WHERE {{ {where} }}'


@pytest.mark.parametrize('name', sorted(semantics.SAME))
def test_a_query_answers_as_sparql_and_as_classic(platform, name):
    where = semantics.SAME[name]
    (alerts, _), ladder = check(platform, name, 'sparql', select(where, text=False))
    if ladder is not None:
        violating = sorted({resource for resource, severity, _ in alerts if severity != 'ok'})
        assert violating == semantics.in_sparql(platform[1], where)


# An end of rdfs:subClassOf* that a FILTER names, FILTERs only, and where the FILTER is not all that binds the end
# (#1423). Beside the suite, not in it: the ladder's coverage counts the suite, and queries written for a form the
# ladder just learnt would raise it without covering more.
FILTER_FORMS = {
    'a filter names it': '$this ex:state [ ngsild:hasValue ?s ] . ?s rdfs:subClassOf* ?c . FILTER(?c = ex:on)',
    'the name first': '$this ex:state [ ngsild:hasValue ?s ] . ?s rdfs:subClassOf* ?c . FILTER(ex:on = ?c)',
    'the lower end': '$this ex:state [ ngsild:hasValue ?s ] . ?c rdfs:subClassOf* ?s . FILTER(?c = ex:on)',
    'the class of the target': '$this a ?t . ?t rdfs:subClassOf* ?c . FILTER(?c = ex:Press)',
    'read again': (
        '$this ex:state [ ngsild:hasValue ?s ] . ?s rdfs:subClassOf* ?c . FILTER(?c = ex:on) '
        'FILTER NOT EXISTS { ?c ex:label "off" }'),
    'a triple binds it too': (
        '$this ex:state [ ngsild:hasValue ?s ] . ?s rdfs:subClassOf* ?c . ?c ex:label ?l . '
        'FILTER(?c = ex:on)'),
    'the outside binds it': (
        '$this ex:state [ ngsild:hasValue ?c ] . FILTER NOT EXISTS { '
        '$this ex:state [ ngsild:hasValue ?s ] . ?s rdfs:subClassOf* ?c . FILTER(?c = ex:on) }'),
    'two patterns, two names': (
        '$this ex:speed [ ngsild:hasValue ?v ] . '
        'FILTER NOT EXISTS { $this ex:state [ ngsild:hasValue ?s ] . ?s rdfs:subClassOf* ?c . FILTER(?c = ex:on) } '
        'FILTER NOT EXISTS { $this ex:state [ ngsild:hasValue ?s ] . ?s rdfs:subClassOf* ?c . FILTER(?c = ex:off) }'),
    'filters only': (
        'FILTER NOT EXISTS { $this ex:speed [ ngsild:hasValue ?v ] } '
        'FILTER NOT EXISTS { $this ex:state [ ngsild:hasValue ?s ] }'),
}


@pytest.mark.parametrize('name', sorted(FILTER_FORMS))
def test_a_filter_names_the_end_of_a_path_or_stands_alone(platform, name):
    where = FILTER_FORMS[name]
    (alerts, _), ladder = check(platform, f'filter form {name}', 'sparql', select(where, text=False))
    assert ladder is not None
    violating = sorted({resource for resource, severity, _ in alerts if severity != 'ok'})
    assert violating == semantics.in_sparql(platform[1], where)
    assert violating and violating != semantics.MACHINES


# Arithmetic (#1209) with the casts (#1439) and IN (#1324), beside the suite as FILTER_FORMS: a computed number is
# written by its value with both methods, a cast to xsd:double or xsd:decimal too.
SPEED = '$this ex:speed [ ngsild:hasValue ?v ] . '
SPEED_AND_LIMIT = SPEED + '$this ex:limit [ ngsild:hasValue ?l ] . '
COMPUTED = {
    'a cast': SPEED + 'BIND(STR(xsd:double(?v)) AS ?text)',
    'a decimal cast': SPEED + 'BIND(STR(xsd:decimal(?v)) AS ?text)',
    'a bound cast': SPEED + 'BIND(xsd:double(?v) AS ?d) BIND(CONCAT("is ", STR(?d)) AS ?text)',
    'the cast itself': SPEED + 'BIND(xsd:double(?v) AS ?text)',
    'a cast and a sum': SPEED + 'BIND(STR(xsd:double(?v) + 1) AS ?text)',
    'a cast of a quotient': SPEED + 'BIND(STR(xsd:double(?v / 8)) AS ?text)',
    'a bound cast in a quotient': SPEED + 'BIND(xsd:decimal(?v) AS ?d) BIND(STR(?d / 4) AS ?text)',
    'a float stays a float': SPEED + 'BIND(STR(xsd:float(?v / 4)) AS ?text)',
    'a sum in a list': SPEED + 'FILTER(?v + 1 IN (10, 11, 101.5)) BIND(STR(?v + 1) AS ?text)',
    'a cast in a list': SPEED + 'FILTER(xsd:double(?v) IN (9, 10.0)) BIND(STR(xsd:double(?v)) AS ?text)',
    'an integer cast in a list': SPEED + 'FILTER(xsd:integer(?v) IN (9, 10)) BIND(STR(xsd:integer(?v)) AS ?text)',
    'a float cast against a number': SPEED + 'FILTER(xsd:float(?v) != 9) BIND(STR(?v + 0) AS ?text)',
    'a cast against a cast': SPEED_AND_LIMIT + 'FILTER(xsd:double(?v) != xsd:decimal(?l)) BIND(STR(?v + 0) AS ?text)',
    'a cast against a value': SPEED_AND_LIMIT + 'FILTER(xsd:double(?v) = ?l) BIND(STR(?v + 0) AS ?text)',
    'a cast against a difference': SPEED_AND_LIMIT + 'FILTER(xsd:double(?v) = ?l - 1) BIND(STR(?l - 1) AS ?text)',
    'a condition of an optional': (
        SPEED_AND_LIMIT + 'OPTIONAL { $this ex:bound [ ngsild:hasValue ?b ] FILTER(?b + 1 > xsd:double(?v)) } '
        'BIND(IF(BOUND(?b), STR(?b - ?v), "no") AS ?text)'),
}


@pytest.mark.parametrize('name', sorted(COMPUTED))
def test_a_computed_number_is_the_same_text(platform, name):
    (alerts, _), ladder = check(platform, f'computed {name}', 'sparql', select(COMPUTED[name]))
    assert ladder is not None
    texts = [text for _, severity, text in alerts if severity != 'ok']
    assert texts and not any(text.endswith('.0') for text in texts if name != 'a float stays a float')


def test_the_name_a_filter_gives_is_in_the_text(platform):
    where = '$this ex:state [ ngsild:hasValue ?s ] . ?s rdfs:subClassOf* ?c . FILTER(?c = ex:on) ' \
            'BIND(CONCAT("reaches ", STR(?c)) AS ?text)'
    (alerts, _), ladder = check(platform, 'filter form text', 'sparql', select(where))
    assert ladder is not None
    assert {text for _, severity, text in alerts if severity != 'ok'} == {f'reaches {EX}on'}


def test_a_rule_of_filters_only_writes_for_its_focus_nodes(platform):
    query = f'{semantics.PREFIXES}CONSTRUCT {{ $this ex:summary [ ngsild:hasValue ?text ] }} WHERE {{ ' \
            'FILTER NOT EXISTS { $this ex:speed [ ngsild:hasValue ?v ] } BIND("no speed" AS ?text) }'
    (_, written), ladder = check(platform, 'filter only rule', 'construct', query)
    assert ladder is not None
    assert [entity for entity, _ in written] == \
        semantics.in_sparql(platform[1], 'FILTER NOT EXISTS { $this ex:speed [ ngsild:hasValue ?v ] }')


@pytest.mark.parametrize('name', sorted(semantics.TEXTS))
def test_a_text_is_the_text_of_classic(platform, name):
    (alerts, _), ladder = check(platform, name, 'sparql', select(semantics.TEXTS[name]))
    assert any(severity != 'ok' for _, severity, _ in alerts), 'a query nothing answers proves nothing'


@pytest.mark.parametrize('name', sorted(semantics.RULES))
def test_a_rule_writes_the_text_of_classic(platform, name):
    query = f'{semantics.PREFIXES}CONSTRUCT {{ $this ex:summary [ ngsild:hasValue ?text ] }} ' \
            f'WHERE {{ {semantics.RULES[name]} }}'
    (_, written), _ = check(platform, name, 'construct', query)
    assert written


def test_a_pattern_may_start_with_optional(platform):
    """Optional limits first, as a check of a value against them may be written: the
    target is read from its type."""
    where = ('OPTIONAL { $this ex:bound [ ngsild:hasValue ?max ] } '
             'OPTIONAL { $this ex:limit [ ngsild:hasValue ?min ] } '
             '$this ex:speed [ ngsild:hasValue ?v ] . '
             'FILTER((bound(?max) && ?v > ?max) || (bound(?min) && ?v < ?min)) '
             'BIND(CONCAT("violation: ", STR(?v), IF(BOUND(?min) && ?v < ?min, '
             'CONCAT(" < ", STR(?min)), CONCAT(" > ", STR(?max)))) AS ?text)')
    (alerts, _), ladder = check(platform, 'leading optional', 'sparql', select(where))
    assert ladder is not None
    violating = sorted({resource for resource, severity, _ in alerts if severity != 'ok'})
    assert violating == semantics.in_sparql(platform[1], where)
    assert violating


@pytest.mark.parametrize('op, holds', [('=', False), ('!=', True), ('<', False)])
def test_a_text_and_a_number_are_never_equal_and_not_ordered(platform, op, holds):
    """Scenario "A text and a number": = does not hold, != does, < is an error."""
    where = f'$this ex:limit [ ngsild:hasValue ?l ] . FILTER(STR(?l) {op} 10)'
    (alerts, _), ladder = check(platform, f'text {op} number', 'sparql', select(where, text=False))
    assert ladder is not None
    with_limit = sorted(entity for entity in semantics.MACHINES
                        if platform[1].query(f'{semantics.PREFIXES}ASK {{ <{entity}> ex:limit [] }}').askAnswer)
    violating = sorted({resource for resource, severity, _ in alerts if severity != 'ok'})
    assert with_limit
    assert violating == (with_limit if holds else [])


@pytest.mark.parametrize('where', [
    '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v > 10)',
    '$this ex:state [ ngsild:hasValue ex:on ]'])
def test_a_target_class_the_knowledge_does_not_declare(platform, where):
    """A constraint on a target class the knowledge does not declare reports as SPARQL does, with both
    methods (#1144)."""
    (alerts, _), ladder = check(platform, f'robot {where}', 'sparql', select(where, text=False), 'Robot')
    assert ladder is not None
    assert sorted({resource for resource, _, _ in alerts}) == semantics.ROBOTS
    violating = sorted({resource for resource, severity, _ in alerts if severity != 'ok'})
    assert violating == semantics.in_sparql(platform[1], where, semantics.ROBOTS)
    assert violating and violating != semantics.ROBOTS


def test_a_rule_on_a_target_class_the_knowledge_does_not_declare(platform):
    """A rule on a target class the knowledge does not declare writes for its entities, with both methods (#1144)."""
    query = f'{semantics.PREFIXES}CONSTRUCT {{ $this ex:summary [ ngsild:hasValue ?text ] }} ' \
            'WHERE { $this ex:speed [ ngsild:hasValue ?v ] . BIND(STR(?v) AS ?text) }'
    (_, written), ladder = check(platform, 'robot rule', 'construct', query, 'Robot')
    assert ladder is not None
    assert sorted(entity for entity, _ in written) == semantics.ROBOTS


@pytest.mark.parametrize('constants', [['<https://e.org/A>', '<https://e.org/B>'], ['`x`', '7', '<https://e.org/A>']])
@pytest.mark.parametrize('value', ['<https://e.org/A>', '<https://e.org/C>', None, '`x`', '"https://e.org/A"', '7',
                                   '7.0', 'true'])
def test_in_is_the_or_of_its_comparisons(value, constants):
    """A rule's target class and its subclasses are one IN, which holds when one of its comparisons with '='
    holds, and is unbound for an unbound value (#1324)."""
    slots = [None, value]
    listed = sparql_ladder.evaluate(['in', ['s', 1]] + [['c', c] for c in constants], slots)
    chained = sparql_ladder.evaluate(['or'] + [['=', ['s', 1], ['c', c]] for c in constants], slots)
    assert listed == chained


THOUSAND = {
    'sparql': select('$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v > 9)', text=False),
    'construct': f'{semantics.PREFIXES}CONSTRUCT {{ $this ex:summary [ ngsild:hasValue ?text ] }} '
                 'WHERE { $this ex:speed [ ngsild:hasValue ?v ] . BIND(STR(?v) AS ?text) }',
}


@pytest.mark.parametrize('kind', sorted(THOUSAND))
def test_a_target_class_with_a_thousand_subclasses_answers_the_same(platform, kind):
    """1000 more subclasses of the target class in the knowledge, which no entity has, change nothing,
    with both methods; the classic method holds $this to the types with IN lists, not OR chains (#1324)."""
    query = THOUSAND[kind]
    expected, _ = check(platform, f'thousand {kind}', kind, query)
    assert expected != ([], [])
    shacl, _ = shape_file(platform, f'thousand {kind}', kind, query)
    knowledgefile = os.path.join(os.path.dirname(shacl), 'knowledge.ttl')
    with open(knowledgefile, 'w') as f:
        f.write(semantics.KNOWLEDGE + ''.join(f'ex:Machine{i} rdfs:subClassOf ex:Machine .\n' for i in range(1000)))
    knowledge = rdflib.Graph().parse(knowledgefile)
    classic = importlib.reload(shacl_sparql_to_sql).translate(shacl, knowledgefile, SH_PREFIXES)[0] + \
        importlib.reload(shacl_construct_to_sql).translate(shacl, knowledge)[0]
    ladder = sparql_ladder_sql.translate(shacl, knowledgefile, knowledge, SH_PREFIXES)[0]
    assert classic.count(f'{EX}Machine999') >= 1
    assert 'OR `type` =' not in classic and "||'>' = '<" not in classic
    assert run(platform, classic, False) == expected
    assert run(platform, ladder, True) == expected


@pytest.mark.parametrize('name', sorted(name for name, (_, said) in semantics.REFUSED.items()
                                        if said == 'which the group does not bind'))
def test_a_bind_of_what_only_the_outside_binds_is_refused(platform, name):
    """Scenario "A BIND of what the group does not bind": SPARQL leaves the name unbound in the
    group, and the ladder says so by name rather than answering with the outer value (#1143)."""
    shacl, knowledgefile = shape_file(platform, name, 'sparql', select(semantics.REFUSED[name][0], text=False))
    with pytest.raises(utils.UnsupportedShape) as refusal:
        sparql_ladder_sql.translate(shacl, knowledgefile, rdflib.Graph().parse(knowledgefile), SH_PREFIXES)
    said = str(refusal.value)
    assert 'which the group does not bind' in said and 'BIND(' in said
    assert EX + 'Checked' in said and 'SPARQL_ENGINE=classic' not in said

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

"""A compiled query answers what SPARQL answers.

Every query is evaluated by rdflib on the model and the knowledge -- that is
what an author sees while writing it -- and as the SQL it compiles to, in
SQLite. The same entities must come out of both.
"""

import importlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile

import pytest
import rdflib

import lib.utils as utils
from lib.jsonld_numbers import read_jsonld
from lib.query_check import check
from lib.sparql_to_sql import translate_sparql

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
EX = 'https://example.org/'
PREFIXES = f'''PREFIX ex: <{EX}>
PREFIX ngsild: <https://uri.etsi.org/ngsi-ld/>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
'''
CONTEXT = {'@context': [{'ex': {'@id': EX, '@prefix': True},
                         'base': {'@id': EX + 'base/', '@prefix': True},
                         'xsd': {'@id': 'http://www.w3.org/2001/XMLSchema#', '@prefix': True},
                         'ngsi-ld': {'@id': 'https://uri.etsi.org/ngsi-ld/', '@prefix': True},
                         'id': '@id', 'type': '@type', 'value': 'ngsi-ld:hasValue',
                         'object': {'@id': 'ngsi-ld:hasObject', '@type': '@id'},
                         'Property': 'ngsi-ld:Property', 'Relationship': 'ngsi-ld:Relationship',
                         'observedAt': {'@id': 'ngsi-ld:observedAt', '@type': 'ngsi-ld:DateTime'},
                         'datasetId': {'@id': 'ngsi-ld:datasetId', '@type': '@id'}}]}
SHAPES = f'''@prefix ex: <{EX}> .
@prefix ngsild: <https://uri.etsi.org/ngsi-ld/> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
ex:MachineShape a sh:NodeShape ; sh:targetClass ex:Machine ;
    sh:property [ sh:path ex:speed ; sh:nodeKind sh:BlankNode ; sh:minCount 0 ;
        sh:property [ sh:path ngsild:hasValue ; sh:nodeKind sh:Literal ; sh:minCount 1 ] ] ;
    sh:property [ sh:path ex:state ; sh:nodeKind sh:BlankNode ; sh:minCount 0 ;
        sh:property [ sh:path ngsild:hasValue ; sh:nodeKind sh:IRI ; sh:minCount 1 ] ] ;
    sh:property [ sh:path ex:summary ; sh:nodeKind sh:BlankNode ; sh:minCount 0 ;
        sh:property [ sh:path ngsild:hasValue ; sh:nodeKind sh:Literal ; sh:minCount 1 ] ] .
ex:PartShape a sh:NodeShape ; sh:targetClass ex:Part ;
    sh:property [ sh:path ex:weight ; sh:nodeKind sh:BlankNode ; sh:minCount 0 ;
        sh:property [ sh:path ngsild:hasValue ; sh:nodeKind sh:Literal ; sh:minCount 1 ] ] .
# Reached through sh:node alone, as an instance declaration of OPC UA is.
ex:PartsDeclarationShape a sh:NodeShape ;
    sh:property [ sh:path ex:hasPart ; sh:nodeKind sh:BlankNode ; sh:minCount 0 ;
        sh:property [ sh:path ngsild:hasObject ; sh:nodeKind sh:IRI ; sh:minCount 1 ] ] .
'''
KNOWLEDGE = f'''@prefix ex: <{EX}> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:Machine a owl:Class . ex:Part a owl:Class .
ex:Press a owl:Class ; rdfs:subClassOf ex:Machine, ex:Base .
ex:on ex:label "on" ; ex:follows ex:off ; ex:word "abc" ; ex:twenty 20 .
ex:off ex:follows ex:third . ex:hasPart ex:unit "pieces" .
ex:off ex:label "off" .
ex:speed ex:unit "rpm" . ex:limit ex:unit "rpm" . ex:text ex:unit "words" .
ex:on ex:maximum 20 ; ex:range [ ex:max 10 ] ; ex:words [ ex:w "abc", "9" ] .
ex:on ex:sign "a \\"b\\" <c> {{d}} 'e'" .
ex:on ex:validFor ex:Machine . ex:off ex:validFor ex:Press .
'''


def prop(value, **more):
    return dict({'type': 'Property', 'value': value}, **more)


def machine(number, **attributes):
    kind = attributes.pop('kind', 'ex:Machine')
    return dict({'id': f'urn:m:{number}', 'type': kind},
                **{f'ex:{name}': value for name, value in attributes.items()})


MODEL = [
    machine(1, speed=prop(9), limit=prop(10), bound=prop(10), state=prop({'@id': 'ex:on'}), text=prop('abc'),
            dangling={'type': 'Relationship', 'object': 'urn:nowhere:1'}),
    machine(2, speed=prop(10), limit=prop(9), bound=prop(10), state=prop({'@id': 'ex:off'}), text=prop('abd')),
    machine(3, speed=prop(100.5), limit=prop(20), text=prop('9'), note=prop('say "hi" <b> {x} \'y\'')),
    # (its spare is another part than its part)
    machine(4, speed=prop({'@value': '7.0', '@type': 'xsd:double'}), limit=prop(7), kind='ex:Press',
            spare={'type': 'Relationship', 'object': 'urn:p:2'},
            hasPart=dict({'type': 'Relationship', 'object': 'urn:p:1'}, observedAt='2024-02-28T13:52:32.000Z')),
    machine(5, limit=prop(3), state=prop({'@id': 'ex:on'}), spare={'type': 'Relationship', 'object': 'urn:p:2'},
            hasPart={'type': 'Relationship', 'object': 'urn:p:2'}),
    machine(6, speed=prop(5, observedAt='2024-02-28T13:52:32.000Z'),
            spare={'type': 'Relationship', 'object': 'urn:p:2', 'observedAt': '2024-02-28T13:52:32.000Z'},
            undeclared=prop('yes'), kind='ex:Press'),
    machine(7),
    {'id': 'urn:p:1', 'type': 'ex:Part', 'ex:weight': prop(12), 'ex:name': prop('wheel')},
    {'id': 'urn:p:2', 'type': 'ex:Part', 'ex:weight': prop(3), 'ex:name': prop('axle')},
    # of a class the knowledge does not declare (#1144)
    {'id': 'urn:r:1', 'type': 'ex:Robot', 'ex:speed': prop(4), 'ex:state': prop({'@id': 'ex:on'})},
    {'id': 'urn:r:2', 'type': 'ex:Robot', 'ex:speed': prop(12)}]

SAME = {
    # an attribute, in every way it can be written
    'blank node': '$this ex:speed [ ngsild:hasValue ?v ]',
    'named instance': '$this ex:speed ?a . ?a ngsild:hasValue ?v',
    'path': '$this ex:speed/ngsild:hasValue ?v . FILTER(?v > 9)',
    'two payloads': '$this ex:speed [ ngsild:hasValue ?v ; ngsild:observedAt ?t ] . FILTER(?v < 6)',
    'constant iri': '$this ex:state [ ngsild:hasValue ex:on ]',
    'constant text': '$this ex:text [ ngsild:hasValue "abc" ]',
    'constant number': '$this ex:limit [ ngsild:hasValue 10 ]',
    # arithmetic on numbers (#1209): SQLite divided integers as integers, 7 / 2 = 3
    'a sum compared': '$this ex:limit [ ngsild:hasValue ?l ] . FILTER(?l + 1 > 10)',
    'a quotient compared': '$this ex:limit [ ngsild:hasValue ?l ] . FILTER(?l / 2 = 3.5)',
    'a division by zero is unbound': '$this ex:limit [ ngsild:hasValue ?l ] . BIND(?l / 0 AS ?x) FILTER(!BOUND(?x))',
    'a product of a declared double': '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v * 2 > 200)',
    'constant object': '$this ex:hasPart [ ngsild:hasObject <urn:p:2> ]',
    # whatever shape says what it is, or none
    'from a shape without target': '$this ex:hasPart [ ngsild:hasObject ?p ]',
    'in no shape': '$this ex:undeclared [ ngsild:hasValue ?v ]',
    'in no shape, compared': '$this ex:undeclared [ ngsild:hasValue ?v ] . FILTER(?v = "yes")',
    'an entity compared': '$this ex:hasPart [ ngsild:hasObject ?p ] . FILTER(?p = <urn:p:1>)',
    'an entity not': '$this ex:hasPart [ ngsild:hasObject ?p ] . FILTER(?p != <urn:p:1>)',
    'another entity': '?o a ex:Press . $this ex:speed [ ngsild:hasValue ?v ] . ?o ex:speed [ ngsild:hasValue ?w ] . '
                      'FILTER(?o != $this && ?v < ?w)',
    'through a relationship': '$this ex:hasPart [ ngsild:hasObject ?p ] . ?p ex:weight [ ngsild:hasValue ?w ] . '
                              'FILTER(?w < 12)',
    # any attribute
    'any property': '$this ?attribute [ ngsild:hasValue ?v ]',
    'any property, by value': '$this ?attribute [ ngsild:hasValue ?v ] . FILTER(?v = ex:on)',
    'any property, by text': '$this ?attribute [ ngsild:hasValue ?v ] . FILTER(?v = "abd")',
    'any property, by number': '$this ?attribute [ ngsild:hasValue ?v ] . '
                               'FILTER(?attribute IN (ex:speed, ex:limit) && ?v > 50)',
    'any property, by name': '$this ?attribute [ ngsild:hasValue ?v ] . FILTER(?attribute = ex:undeclared)',
    'any property, one of': '$this ?attribute [ ngsild:hasValue ?v ] . FILTER(?attribute IN (ex:state, ex:text))',
    'any property, none of':
        '$this ?attribute [ ngsild:hasValue ?v ] . FILTER(?attribute NOT IN (ex:speed, ex:limit))',
    'any property, by knowledge': '$this ?attribute [ ngsild:hasValue ?v ] . ?attribute ex:unit "rpm" . '
        'FILTER(?v > 15)',
    'any property, name known first': '?attribute ex:unit "words" . $this ?attribute [ ngsild:hasValue ?v ]',
    'any relationship': '$this ?r [ ngsild:hasObject ?p ] . ?p a ex:Part',
    'any relationship, on': '$this ?r [ ngsild:hasObject ?p ] . ?p ?a [ ngsild:hasValue ?w ] . FILTER(?w = "axle")',
    'two attributes, one value': '$this ?a [ ngsild:hasValue ?v ] . $this ?b [ ngsild:hasValue ?w ] . '
        'FILTER(?a = ex:speed && ?b = ex:limit && ?v > ?w)',
    'the same attribute of another': '$this ?a [ ngsild:hasValue ?v ] . ?o ?a [ ngsild:hasValue ?w ] . '
        '?o a ex:Press . FILTER(?v < ?w)',
    # numbers are numbers
    'greater': '$this ex:speed [ ngsild:hasValue ?v ] ; ex:limit [ ngsild:hasValue ?w ] . FILTER(?v > ?w)',
    'less': '$this ex:speed [ ngsild:hasValue ?v ] ; ex:limit [ ngsild:hasValue ?w ] . FILTER(?v < ?w)',
    'at least': '$this ex:speed [ ngsild:hasValue ?v ] ; ex:limit [ ngsild:hasValue ?w ] . FILTER(?v >= ?w)',
    'than a constant': '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v >= 10)',
    'a constant than': '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(10 > ?v)',
    'than a decimal': '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v > 100.25)',
    'equal': '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v = 7)',
    'not equal': '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v != 7)',
    'one of': '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v IN (5, 9))',
    'none of': '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v NOT IN (5, 9))',
    'cast': '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(xsd:double(?v) > 9.5)',
    'cast against a variable': '$this ex:speed [ ngsild:hasValue ?v ] ; ex:limit [ ngsild:hasValue ?w ] . '
        'FILTER(xsd:double(?v) > ?w)',
    'decimal cast': '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(xsd:decimal(?v) < 9.5)',
    # a text that is no number casts to nothing, in SPARQL and in both methods (#1439): 'abc', not '9'
    'a cast of a text that is no number': '$this ex:text [ ngsild:hasValue ?t ] . BIND(xsd:double(?t) AS ?d) '
        'FILTER(!bound(?d))',
    'a decimal cast of a text that is no number': '$this ex:text [ ngsild:hasValue ?t ] . '
        'BIND(xsd:decimal(?t) AS ?d) FILTER(!bound(?d))',
    'texts': '$this ex:text [ ngsild:hasValue ?v ] . FILTER(?v > "abc")',
    'optional first': 'OPTIONAL { $this ex:limit [ ngsild:hasValue ?max ] } '
        'OPTIONAL { $this ex:text [ ngsild:hasValue ?t ] } '
        '$this ex:speed [ ngsild:hasValue ?v ] . '
        'FILTER((bound(?max) && ?v > ?max) || (bound(?t) && ?t = "abc"))',
    'optional last': '$this ex:speed [ ngsild:hasValue ?v ] . OPTIONAL { $this ex:limit [ ngsild:hasValue ?max ] } '
        'FILTER(!bound(?max))',
    'not exists': 'FILTER NOT EXISTS { $this ex:speed [ ngsild:hasValue ?v ] }',
    'exists': 'FILTER EXISTS { $this ex:hasPart [ ngsild:hasObject ?p ] }',
    'not exists any': 'FILTER NOT EXISTS { $this ?attribute [ ngsild:hasValue ?v ] }',
    'not exists a value': '$this ex:limit [ ngsild:hasValue ?w ] . '
        'FILTER NOT EXISTS { $this ex:state [ ngsild:hasValue ex:on ] }',
    'not exists, the same attribute': '$this ex:state [ ngsild:hasValue ?s ] . '
        'FILTER NOT EXISTS { $this ex:state [ ngsild:hasValue ex:on ] }',
    'exists, the same attribute': '$this ex:state [ ngsild:hasValue ?s ] . '
        'FILTER EXISTS { $this ex:state [ ngsild:hasValue ex:off ] }',
    'exists, the same attribute of another': '$this ex:speed [ ngsild:hasValue ?v ] . '
        'FILTER EXISTS { ?o ex:speed [ ngsild:hasValue ?w ] . ?o a ex:Press . '
        'FILTER(?w > ?v) }',
    'not exists, with an outer value': '$this ex:speed [ ngsild:hasValue ?v ] . '
        'FILTER NOT EXISTS { $this ex:limit [ ngsild:hasValue ?w ] . FILTER(?w >= ?v) }',
    'not exists, any of the same': '$this ?a [ ngsild:hasValue ex:on ] . '
        'FILTER NOT EXISTS { $this ?b [ ngsild:hasValue "abc" ] }',
    'not exists, over a relationship': '$this ex:limit [ ngsild:hasValue ?l ] . '
        'FILTER NOT EXISTS { $this ex:hasPart [ ngsild:hasObject ?p ] }',
    'exists, in two': '$this ex:limit [ ngsild:hasValue ?l ] . '
        'FILTER EXISTS { $this ex:state [ ngsild:hasValue ex:on ] } '
        'FILTER NOT EXISTS { $this ex:state [ ngsild:hasValue ex:off ] }',
    'optional, then compared': '$this ex:limit [ ngsild:hasValue ?l ] . '
        'OPTIONAL { $this ex:state [ ngsild:hasValue ?s ] } FILTER(!bound(?s) || ?s = ex:off)',
    'optional constant': '$this ex:limit [ ngsild:hasValue ?l ] . '
        'OPTIONAL { $this ex:state [ ngsild:hasValue ex:on ] . $this ex:text [ ngsild:hasValue ?t ] } '
        'FILTER(bound(?t))',
    'optional relationship': '$this ex:limit [ ngsild:hasValue ?l ] . '
        'OPTIONAL { $this ex:hasPart [ ngsild:hasObject ?p ] . '
        '?p ex:weight [ ngsild:hasValue ?w ] } '
        'FILTER(!bound(?w) || ?w > 5)',
    'optional three': '$this ex:limit [ ngsild:hasValue ?l ] . '
        'OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ] . $this ex:text [ ngsild:hasValue ?t ] . '
        '$this ex:state [ ngsild:hasValue ?s ] . FILTER(?v > 9) } FILTER(bound(?s))',
    'optional with a filter': '$this ex:limit [ ngsild:hasValue ?l ] . '
        'OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v > ?l) } '
        'FILTER(!bound(?v))',
    'one value in two attributes': '$this ex:limit [ ngsild:hasValue ?v ] . $this ex:bound [ ngsild:hasValue ?v ]',
    'one value of two entities': '?o a ex:Press . $this ex:speed [ ngsild:hasValue ?v ] . '
        '?o ex:speed [ ngsild:hasValue ?v ]',
    'one target twice': '$this ex:hasPart [ ngsild:hasObject ?p ] . $this ex:spare [ ngsild:hasObject ?p ]',
    'the time apart': '$this ex:speed [ ngsild:hasValue ?v ] . $this ex:speed [ ngsild:observedAt ?t ] . '
        'FILTER(?v < 6)',
    'of a certain entity': '<urn:m:1> ex:limit [ ngsild:hasValue ?v ] . $this ex:bound [ ngsild:hasValue ?v ]',
    'of another entity, by value': '$this ex:bound [ ngsild:hasValue ?v ] . ?o ex:limit [ ngsild:hasValue ?v ] . '
        'FILTER(?o != $this)',
    'a target that does not exist': '$this ex:dangling [ ngsild:hasObject <urn:nowhere:1> ]',
    'not a target that does not exist':
        'FILTER NOT EXISTS { $this ex:dangling [ ngsild:hasObject <urn:nowhere:1> ] }',
    'with a time': '$this ex:speed [ ngsild:hasValue ?v ; ngsild:observedAt ?t ]',
    'without a time': '$this ex:speed [ ngsild:hasValue ?v ] . '
        'FILTER NOT EXISTS { $this ex:speed [ ngsild:hasValue ?w ; ngsild:observedAt ?t ] }',
    'perhaps with a time': '$this ex:speed [ ngsild:hasValue ?v ] . '
        'OPTIONAL { $this ex:speed [ ngsild:observedAt ?t ] } FILTER(bound(?t))',
    'another name': '$this ex:limit [ ngsild:hasValue ?v ] . BIND(?v AS ?w) FILTER(?w > 9)',
    'a computed number': '$this ex:speed [ ngsild:hasValue ?v ] . $this ex:limit [ ngsild:hasValue ?l ] . '
        'BIND(xsd:float(?v) AS ?w) FILTER(?w > ?l)',
    'a chosen number': '$this ex:limit [ ngsild:hasValue ?v ] . BIND(IF(?v > 9, 100, 5) AS ?w) FILTER(?w > 20)',
    'backwards, then on': '$this ex:state [ ngsild:hasValue ?s ] . ?s ^ex:follows/ex:label "on"',
    'three steps': '$this ex:state/ngsild:hasValue/ex:follows/ex:follows ex:third',
    'a subclass': '$this a ?c . ?c rdfs:subClassOf* ex:Press',
    'optional in optional': '$this ex:limit [ ngsild:hasValue ?l ] . OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ] '
        'OPTIONAL { $this ex:text [ ngsild:hasValue ?t ] . FILTER(?v > 8.5) } } FILTER(bound(?t))',
    'a time after an optional': '$this ex:speed [ ngsild:hasValue ?v ] . OPTIONAL { $this ex:limit [ ngsild:hasValue '
        '?l ] } $this ex:speed [ ngsild:observedAt ?t ]',
    'a number bound before': 'BIND(20 AS ?w) . $this ex:limit [ ngsild:hasValue ?w ]',
    'a target and an entity of one IRI': '$this ex:hasPart [ ngsild:hasObject <urn:p:2> ] . <urn:p:2> ex:name '
        '[ ngsild:hasValue ?x ]',
    'one time in two attributes': '$this ex:speed [ ngsild:hasValue ?v ; ngsild:observedAt ?t ] . '
        '$this ?r [ ngsild:hasObject ?p ; ngsild:observedAt ?t ]',
    'a superclass nothing declares': '$this a ?c . ?c rdfs:subClassOf* ex:Base',
    # the zero-length step to or from what the knowledge names, but not as a class (#1144)
    'to a value the knowledge names only as an instance':
        '$this ex:state [ ngsild:hasValue ?s ] . ?s rdfs:subClassOf* ex:on',
    'from a value the knowledge names only as an instance':
        '$this ex:state [ ngsild:hasValue ?s ] . ex:on rdfs:subClassOf* ?s',
    'the path first, its end bound later':
        '?s rdfs:subClassOf* ex:on . $this ex:state [ ngsild:hasValue ?s ]',
    # the path alone in its pattern, both ends bound by the enclosing pattern and a constant
    'not reaching a value the knowledge names only as an instance':
        '$this ex:state [ ngsild:hasValue ?s ] . FILTER NOT EXISTS { ?s rdfs:subClassOf* ex:on }',
    'not reaching what nothing names':
        '$this ex:state [ ngsild:hasValue ?s ] . FILTER NOT EXISTS { ?s rdfs:subClassOf* ex:nowhere }',
    # an OPTIONAL with the knowledge inside a NOT EXISTS: its outer join stays one (main made it an inner join)
    'an optional with the knowledge, inside not exists':
        '$this ex:speed [ ngsild:hasValue ?v ] . FILTER NOT EXISTS { $this ex:state [ ngsild:hasValue ?s ] . '
        'OPTIONAL { ?s ex:maximum ?m } }',
    # the outer join inside a NOT EXISTS, after a pattern of its own
    'not reaching by a variable, inside not exists':
        '$this ex:speed [ ngsild:hasValue ?v ] . FILTER NOT EXISTS { $this ex:state [ ngsild:hasValue ?s ] . '
        '?s rdfs:subClassOf* ?c . FILTER(?c = ex:on) }',
    # both ends of the path read before it, one of them inside the NOT EXISTS: a condition, not an outer join on a
    # value of the enclosing query, which Flink answered wrongly (#1257)
    'a state valid for the class or a superclass':
        '$this a ?t . $this ex:state [ ngsild:hasValue ?s ] . '
        'FILTER NOT EXISTS { ?s ex:validFor ?c . ?t rdfs:subClassOf* ?c }',
    'a state valid for the class or a superclass, the path first':
        '$this a ?t . $this ex:state [ ngsild:hasValue ?s ] . '
        'FILTER NOT EXISTS { ?t rdfs:subClassOf* ?c . ?s ex:validFor ?c }',
    'a state valid for the class or a subclass, exists':
        '$this a ?t . $this ex:state [ ngsild:hasValue ?s ] . '
        'FILTER EXISTS { ?s ex:validFor ?c . ?c rdfs:subClassOf* ?t }',
    # both ends from the enclosing pattern: the path has nothing of its own to join on, and keeps its outer join
    'a class that is no subclass of a state that follows':
        '$this a ?t . $this ex:state [ ngsild:hasValue ?s ] . '
        'FILTER NOT EXISTS { ?s ex:follows ?x . ?t rdfs:subClassOf* ?s }',
    'not reached from a value the knowledge names only as an instance':
        '$this ex:state [ ngsild:hasValue ?s ] . FILTER NOT EXISTS { ex:on rdfs:subClassOf* ?s }',
    'one value, with the knowledge': '$this ex:state [ ngsild:hasValue ?s ] . ex:on ex:follows ?s',
    'with the knowledge': '$this ex:limit [ ngsild:hasValue ?v ] ; ex:state [ ngsild:hasValue ?s ] . '
        '?s ex:maximum ?max . FILTER(?v < ?max)',
    'optional with the knowledge': '$this ex:limit [ ngsild:hasValue ?l ] . '
        'OPTIONAL { $this ex:state [ ngsild:hasValue ?s ] . ?s ex:maximum ?max } '
        'FILTER(bound(?max))',
    'two named instances': '$this ex:speed ?a . ?a ngsild:hasValue ?v . $this ex:limit ?b . ?b ngsild:hasValue ?w . '
        'FILTER(?v > ?w)',
    'a named instance in not exists': 'FILTER NOT EXISTS { $this ex:speed ?a . ?a ngsild:hasValue ?v }',
    'exists, the same relationship': '$this ex:hasPart [ ngsild:hasObject ?p ] . '
        'FILTER EXISTS { $this ex:hasPart [ ngsild:hasObject ?p ] . '
        '?p ex:weight [ ngsild:hasValue ?w ] . FILTER(?w > 5) }',
    'not exists, the same relationship': '$this ex:limit [ ngsild:hasValue ?l ] . '
        'FILTER NOT EXISTS { $this ex:hasPart [ ngsild:hasObject <urn:p:1> ] }',
    'a relationship between two known': '$this ex:hasPart [ ngsild:hasObject ?p ] . '
        '$this ?r [ ngsild:hasObject ?p ] . ?p ex:name [ ngsild:hasValue "axle" ]',
    'class': '$this a ex:Press',
    'and or': '$this ex:speed [ ngsild:hasValue ?v ] . FILTER((?v > 9 && ?v < 50) || ?v = 5)',
    'iri of a state': '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:label "off"',
    'a blank node of the knowledge': '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:follows [ ex:follows ?x ]',
    'a blank node of the knowledge, compared': '$this ex:state [ ngsild:hasValue ?s ] . '
                                               '?s ex:follows [ ex:label ?l ] . FILTER(?l = "off")',
    'a text of the knowledge in a blank node': '$this ex:text [ ngsild:hasValue ?t ] . ex:on ex:words [ ex:w ?t ]',
    'path in the knowledge': '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:follows/ex:label "off"',
    'inverse path': '$this ex:state [ ngsild:hasValue ?s ] . ?s ^ex:follows ex:on',
    # another name for an entity is the entity (#1143)
    'another name of an entity': '$this ex:hasPart [ ngsild:hasObject ?p ] . BIND(?p AS ?q) FILTER(?q = <urn:p:1>)',
    'another name, compared with an IRI':
        '$this ex:hasPart [ ngsild:hasObject ?p ] . BIND(?p AS ?q) FILTER(?q != <urn:p:1>)',
    'another name, read on': '$this ex:hasPart [ ngsild:hasObject ?p ] . BIND(?p AS ?q) . '
        '?q ex:weight [ ngsild:hasValue ?w ] . FILTER(?w > 5)',
    'another name, as a target': '$this ex:hasPart [ ngsild:hasObject ?p ] . BIND(?p AS ?q) . '
        '?m ex:spare [ ngsild:hasObject ?q ] . FILTER(?m != $this)',
    'another name, of an entity by its IRI': '$this ex:hasPart [ ngsild:hasObject ?p ] . BIND(?p AS ?q) . '
        '<urn:m:5> ex:spare [ ngsild:hasObject ?q ]',
    # an attribute read again after the OPTIONAL that reads it, sharing nothing but the entity (#1143)
    'read again after an optional': '$this ex:spare [ ngsild:hasObject ?p ] . OPTIONAL { $this ex:speed '
        '[ ngsild:hasValue ?v ] . FILTER(?v > 100) } $this ex:speed [ ngsild:observedAt ?t ]',
    'read again after an optional first': 'OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v > 100) } '
        '$this ex:speed [ ngsild:observedAt ?t ]',
    'read again after an optional that finds nothing': '$this ex:spare [ ngsild:hasObject ?p ] . '
        'OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ] . $this ex:nothing [ ngsild:hasValue ?n ] } '
        '$this ex:speed [ ngsild:observedAt ?t ]',
    # an entity named by its IRI inside an OPTIONAL (#1143)
    'an entity by its IRI in an optional': '$this ex:limit [ ngsild:hasValue ?l ] . OPTIONAL { $this ex:hasPart '
        '[ ngsild:hasObject <urn:p:2> ] . <urn:p:2> ex:weight [ ngsild:hasValue ?w ] } FILTER(bound(?w))',
    'an entity by its IRI in a group': '$this ex:limit [ ngsild:hasValue ?l ] . { $this ex:hasPart '
        '[ ngsild:hasObject <urn:p:2> ] . <urn:p:2> ex:weight [ ngsild:hasValue ?w ] }',
    'another name in the group that binds it': '$this ex:limit [ ngsild:hasValue ?l ] . OPTIONAL { $this ex:hasPart '
        '[ ngsild:hasObject ?p ] . BIND(?p AS ?q) ?q ex:weight [ ngsild:hasValue ?w ] } FILTER(bound(?w) && ?w > 5)',
}

REFUSED = {
    # SPARQL matches every node of the graph (#1144)
    'a path with both ends unknown': ('$this ex:speed [ ngsild:hasValue ?v ] . ?a rdfs:subClassOf* ?b',
                                      'anything read before them: ?a rdfs:subClassOf* ?b'),
    'plain triple': ('$this ex:speed ?v', 'ngsild:hasValue'),
    'any plain triple': ('$this ?p ?o', 'variable as predicate'),
    'sub-attribute': ('$this ex:speed [ ngsild:hasValue ?v ; ex:trust [ ex:source [ ngsild:hasValue ?t ] ] ]',
                      'sub-attribute of a sub-attribute'),
    'unit': ('$this ex:speed [ ngsild:unitCode ?u ; ngsild:hasValue ?v ]', 'unitCode'),
    'union': ('{ $this ex:speed [ ngsild:hasValue ?v ] } UNION { $this ex:limit [ ngsild:hasValue ?v ] }', 'UNION'),
    'values': ('VALUES ?v { 1 2 } $this ex:speed [ ngsild:hasValue ?v ]', 'VALUES'),
    'minus': ('$this ex:speed [ ngsild:hasValue ?v ] MINUS { $this ex:limit [ ngsild:hasValue ?v ] }', 'MINUS'),
    'alternative path': ('$this ex:state [ ngsild:hasValue ?s ] . ?s ex:follows|ex:label ?x', 'path'),
    'loose optional': ('OPTIONAL { $this ?a [ ngsild:hasValue ?v ] . ?a ex:unit "words" } '
                       '$this ex:limit [ ngsild:hasValue ?l ]', 'OPTIONAL'),
    'two values': ('$this ex:speed [ ngsild:hasValue ?v ] . $this ex:speed [ ngsild:hasValue ?w ]', 'two values'),
    'two values, one optional': ('$this ex:speed [ ngsild:hasValue ?v ] . '
                                 'OPTIONAL { $this ex:speed [ ngsild:hasValue ?w ] }', 'two values'),
    'two constants': ('$this ex:state [ ngsild:hasValue ex:on ] . $this ex:state [ ngsild:hasValue ex:off ]',
                      'two values'),
    'two values of any': ('$this ?a [ ngsild:hasValue ?v ] . $this ?a [ ngsild:hasValue ?w ]', 'two values'),
    'two targets': ('$this ex:hasPart [ ngsild:hasObject ?p ] . $this ex:hasPart [ ngsild:hasObject ?q ]',
                    'two targets'),
    'one or more': ('$this ex:state [ ngsild:hasValue ?s ] . ?s ex:follows+ ex:third', 'path'),
    'any number of': ('$this ex:state [ ngsild:hasValue ?s ] . ?s ex:follows* ex:third', 'path'),
    'a sequence with any number of': ('$this ex:state [ ngsild:hasValue ?s ] . ?s ex:follows*/ex:label "off"', 'path'),
    'optional, read already': ('$this ex:speed [ ngsild:hasValue ?v ] . OPTIONAL { $this ex:speed '
                               '[ ngsild:observedAt ?t ] . FILTER(?v > 100) } FILTER(bound(?t))', 'OPTIONAL'),
    'entities joined by a time': ('$this ex:speed [ ngsild:hasValue ?v ; ngsild:observedAt ?t ] . '
                                  '?o ex:hasPart [ ngsild:hasObject ?p ; ngsild:observedAt ?t ]', 'not connected'),
    'a number of the knowledge after': (
        '$this ex:limit [ ngsild:hasValue ?v ] . ?s ex:maximum ?v',
        'literal of the knowledge'),
    'a number of the knowledge before': (
        'ex:on ex:maximum ?m . $this ex:limit [ ngsild:hasValue ?m ]',
        'literal of the knowledge'),
    'a number of the knowledge in exists': (
        '$this ex:limit [ ngsild:hasValue ?v ] . FILTER EXISTS { ?s ex:maximum ?v }',
        'literal of the knowledge'),
    'the knowledge first, in exists': (
        '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:word ?m . '
        'FILTER EXISTS { $this ex:text [ ngsild:hasValue ?m ] }',
        'literal of the knowledge'),
    'the knowledge first, in not exists': (
        '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:word ?m . '
        'FILTER NOT EXISTS { $this ex:bound [ ngsild:hasValue ?m ] } '
        'FILTER NOT EXISTS { $this ex:hasPart [ ngsild:hasObject ?p ] }',
        'literal of the knowledge'),
    'the knowledge first, not in exists': (
        '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:word ?m . '
        'FILTER NOT EXISTS { $this ex:text [ ngsild:hasValue ?m ] }',
        'literal of the knowledge'),
    'the knowledge first, optional': (
        '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:word ?m . '
        'OPTIONAL { $this ex:text [ ngsild:hasValue ?m ] } '
        'FILTER(?m = "abc" && ?s = ex:on) FILTER NOT EXISTS { $this ex:text ?a . '
        '?a ngsild:hasValue "x" }',
        'literal of the knowledge'),
    'a constant in a blank node of the knowledge': (
        '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:follows [ ex:label "off" ]', '?s ex:follows [ ex:label "off" ]'),
    'another name, in an optional': (
        '$this ex:hasPart [ ngsild:hasObject ?p ] . OPTIONAL { BIND(?p AS ?q) } '
        '?q ex:weight [ ngsild:hasValue ?w ] . FILTER(?w > 5)', 'which the group does not bind'),
    'a loose blank node': ('$this ex:hasPart [ ngsild:hasObject ?p ] . [] ex:spare ?p', 'blank node'),
    'a blank node with a constant': (
        '$this ex:hasPart [ ngsild:hasObject ?p ] . [] ex:follows ex:off', '[ ex:follows ex:off ]'),
    'instance of two': ('$this ex:speed ?a . $this ex:limit ?a . ?a ngsild:hasValue ?v', 'two attributes'),
    'function': ('$this ex:text [ ngsild:hasValue ?v ] . FILTER(regex(?v, "a"))', 'regex'),
    'unbound': ('$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?nobody > 5)', '?nobody'),
    'unbound test': ('$this ex:speed [ ngsild:hasValue ?v ] . FILTER(bound(?nobody))', '?nobody'),
    'a second root': ('?m ex:hasPart [ ngsild:hasObject ?p ] . FILTER(?m = $this)', 'not connected'),
    'loose': ('$this ex:speed [ ngsild:hasValue ?v ] . ?x ex:follows ?y', 'not connected'),
    'syntax': ('$this ex:speed [ ngsild:hasValue ?v ', 'parse'),
    'concat of a number': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(CONCAT("x", 5) AS ?t)', 'STR(5)'),
    'concat of an IRI': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(CONCAT("x", ex:on) AS ?t)', 'texts'),
    'concat of an IRI value': ('$this ex:state [ ngsild:hasValue ?s ] . BIND(CONCAT("x", ?s) AS ?t)', 'STR(?s)'),
    'concat of an entity': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(CONCAT("x", $this) AS ?t)', 'STR(?this)'),
    'concat of a chosen number': ('$this ex:limit [ ngsild:hasValue ?l ] . '
                                  'BIND(CONCAT("x", IF(?l > 5, 5, "a")) AS ?t)', 'STR(5)'),
    'concat of a computed number': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(CONCAT("x", ?l + 1) AS ?t)',
                                    'CONCAT takes texts'),
    'concat of a cast': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(CONCAT("x", xsd:integer(?l)) AS ?t)',
                         'CONCAT takes texts'),
    'concat of a truth value': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(?l < 5 AS ?b) '
                                'BIND(CONCAT("x", ?b) AS ?t)', 'STR(?b)'),
    'concat of a bound truth value': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(true AS ?k) '
                                      'BIND(CONCAT("a", ?k) AS ?t)', 'STR(?k)'),
    'concat of a typed constant': ('$this ex:limit [ ngsild:hasValue ?l ] . '
                                   'BIND(CONCAT("x", "2024-01-01"^^xsd:date) AS ?t)', 'STR("2024-01-01"^^xsd:date)'),
    'concat of a time': ('$this ex:speed [ ngsild:hasValue ?v ; ngsild:observedAt ?o ] . '
                         'BIND(CONCAT("x", ?o) AS ?t)', 'STR(?o)'),
    # SPARQL evaluates a BIND in a group over that group alone: what only the outside binds is unbound there
    'a value, another name in an optional': (
        '$this ex:limit [ ngsild:hasValue ?l ] . OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ] BIND(?l AS ?k) } '
        'FILTER(bound(?k))', 'which the group does not bind'),
    'a value, computed in an optional': (
        '$this ex:limit [ ngsild:hasValue ?l ] . OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ] '
        'BIND(?l + 1 AS ?k) } FILTER(bound(?k) && ?k > 9)', 'which the group does not bind'),
    'a value, another name alone in an optional': (
        '$this ex:limit [ ngsild:hasValue ?l ] . OPTIONAL { BIND(?l AS ?k) } FILTER(bound(?k))',
        'which the group does not bind'),
    # an unbound variable of the OPTIONAL is compatible with any value: a join Flink cannot key
    'read again, sharing a variable': (
        '$this ex:spare [ ngsild:hasObject ?p ] . OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ; '
        'ngsild:observedAt ?t ] . FILTER(?v > 100) } $this ex:speed [ ngsild:observedAt ?t ]', 'shares ?t'),
}


def select(where):
    return f'{PREFIXES}SELECT $this WHERE {{ {where} }}'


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
    compiled_with = utils.transitive_closure(knowledge)
    written.parse(data=KNOWLEDGE, format='turtle')
    return written, compiled_with, database


MACHINES = [f'urn:m:{n}' for n in range(1, 8)]
PARTS = ['urn:p:1', 'urn:p:2']
ROBOTS = ['urn:r:1', 'urn:r:2']


def in_sparql(graph, where, entities=MACHINES):
    """Each entity on its own, $this bound to it: as SHACL runs a constraint."""
    query = select(where)
    return [entity for entity in entities
            if len(list(graph.query(query, initBindings={'this': rdflib.URIRef(entity)})))]


def in_sql(platform, where, target='Machine'):
    sql, _ = translate_sparql(None, None, select(where), rdflib.URIRef(EX + target), platform[1])
    utils.process_sql_dialect(sql, False)                       # what Flink gets is complete, too
    rows = platform[2].execute(utils.process_sql_dialect(sql, True)).fetchall()
    return sorted({row[0] for row in rows})


@pytest.mark.parametrize('name', sorted(SAME))
def test_a_query_answers_the_same(platform, name):
    expected = in_sparql(platform[0], SAME[name])
    assert expected, 'a query nothing answers proves nothing'
    assert expected != MACHINES, 'nor does one everything answers'
    assert in_sql(platform, SAME[name]) == expected


@pytest.mark.parametrize('where', [
    '?m ex:hasPart [ ngsild:hasObject $this ] . ?m ex:state [ ngsild:hasValue ?s ]',
    '?m ?relationship [ ngsild:hasObject $this ] . ?m ex:state [ ngsild:hasValue ex:on ]',
    '?m ex:hasPart [ ngsild:hasObject $this ] . ?m ex:limit [ ngsild:hasValue ?l ] . FILTER(?l > 5)',
    '?m ex:hasPart [ ngsild:hasObject $this ] . ?m a ex:Press',
    '?m ?r [ ngsild:hasObject $this ] . ?r ex:unit "pieces" . ?m a ex:Press',
    '<urn:m:4> ex:hasPart [ ngsild:hasObject $this ]'])
def test_a_query_from_the_other_end(platform, where):
    """What points at the target, whatever it is."""
    expected = in_sparql(platform[0], where, PARTS)
    assert len(expected) == 1
    assert in_sql(platform, where, 'Part') == expected


@pytest.mark.parametrize('where', [
    '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v > 10)',
    '$this ex:state [ ngsild:hasValue ex:on ]',
    '$this ex:speed [ ngsild:hasValue ?v ] . FILTER NOT EXISTS { $this ex:state [ ngsild:hasValue ?s ] }'])
def test_a_target_class_the_knowledge_does_not_declare(platform, where):
    """The entities of a target class the knowledge does not declare are found as SPARQL finds them (#1144)."""
    expected = in_sparql(platform[0], where, ROBOTS)
    assert expected and expected != ROBOTS
    assert in_sql(platform, where, 'Robot') == expected


def with_subclasses(graph, count):
    """The compile graph with `count` more subclasses of ex:Machine, which no entity has."""
    more = rdflib.Graph()
    for triple in graph:
        more.add(triple)
    for i in range(count):
        more.add((rdflib.URIRef(f'{EX}Machine{i}'), rdflib.RDFS.subClassOf, rdflib.URIRef(EX + 'Machine')))
    return more


def test_the_target_class_and_its_subclasses_are_one_in_list(platform):
    """$this is held to its target class and the subclasses as one IN list, not one comparison per class
    joined by OR: Flink's planner overflowed its stack on an OR chain of a few hundred classes (#1324)."""
    where = '$this ex:speed [ ngsild:hasValue ?v ]'
    sql, _ = translate_sparql(None, None, select(where), rdflib.URIRef(EX + 'Machine'), platform[1])
    flink = utils.process_sql_dialect(sql, False)
    assert f" IN ('<{EX}Machine>', '<{EX}Press>')" in flink
    assert "||'>' = '<" not in flink


@pytest.mark.parametrize('where', [
    '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v > 9)',
    '$this ex:state [ ngsild:hasValue ex:on ]',
    '$this ex:speed [ ngsild:hasValue ?v ] . FILTER NOT EXISTS { $this ex:state [ ngsild:hasValue ?s ] }'])
def test_a_target_class_with_a_thousand_subclasses_answers_the_same(platform, where):
    """With 1000 more subclasses in the knowledge, the IN list of the types gives the same entities (#1324)."""
    expected = in_sparql(platform[0], where)
    assert expected and expected != MACHINES
    compiled = (platform[0], with_subclasses(platform[1], 1000), platform[2])
    sql, _ = translate_sparql(None, None, select(where), rdflib.URIRef(EX + 'Machine'), compiled[1])
    assert sql.count(f"'<{EX}Machine") >= 1001
    assert in_sql(compiled, where) == expected


def test_a_rule_on_a_target_class_the_knowledge_does_not_declare(platform):
    """A rule writes its attributes for the entities of a target class the knowledge does not declare (#1144)."""
    where = '$this ex:speed [ ngsild:hasValue ?v ] . BIND(STR(?v) AS ?text)'
    query = f'{PREFIXES}CONSTRUCT {{ $this ex:summary [ ngsild:hasValue ?text ] }} WHERE {{ {where} }}'
    expected = sorted((entity, str(row[1])) for entity in ROBOTS
                      for row in platform[0].query(f'{PREFIXES}SELECT $this ?text WHERE {{ {where} }}',
                                                   initBindings={'this': rdflib.URIRef(entity)}))
    assert len(expected) == len(ROBOTS)
    sql, _ = translate_sparql(None, None, query, rdflib.URIRef(EX + 'Robot'), platform[1])
    database = platform[2]
    database.execute('DELETE FROM attributes_insert_filter')
    database.execute(utils.process_sql_dialect(sql, True))
    assert sorted(database.execute("SELECT entityId, attributeValue FROM attributes_insert_filter "
                                   f"WHERE name = '{EX}summary'").fetchall()) == expected


@pytest.mark.parametrize('form, where, knowledge', [
    ('SELECT $this WHERE', '$this ex:speed [ ngsild:hasValue ?v ]', 0),
    ('CONSTRUCT { $this ex:summary [ ngsild:hasValue ?v ] } WHERE', '$this ex:speed [ ngsild:hasValue ?v ]', 0),
    ('SELECT $this WHERE', '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:label ?l', 1)])
def test_the_target_is_no_join_with_the_knowledge(platform, form, where, knowledge):
    """The target class of a constraint or rule is a list of types known when the SHACL is compiled: it adds no
    join with the knowledge, which before #1144 it did to every SPARQL shape. Only the knowledge a query reads
    is joined."""
    sql, _ = translate_sparql(None, None, f'{PREFIXES}{form} {{ {where} }}', rdflib.URIRef(EX + 'Machine'),
                              platform[1])
    assert len(re.findall(r'\brdf AS ', utils.process_sql_dialect(sql, False))) == knowledge


# The joins with the rdf table of every SPARQL shape of the e2e KMS (tests/e2e-kms), as main compiled them before
# #1144 and as they are now: one fewer each, the target's. A rdfs:subClassOf* from a bound end to a constant is
# a test of the classes the constant reaches, no join: one more fewer. On Flink, the e2e suites show the behaviour.
E2E_JOINS = {  # shape: (main before #1144, now)
    'E2EQueryAnyAttributeShape': (1, 0), 'E2EQueryDeclaredShape': (1, 0), 'E2EQueryMessageShape': (2, 1),
    'E2EQueryNumbersShape': (1, 0), 'E2EQueryOptionalFirstShape': (1, 0), 'E2EQueryOptionalFilterShape': (1, 0),
    'E2EQuerySameAttributeShape': (1, 0),
    'E2EQuerySubclassStarShape': (2, 1), 'E2EQuerySubclassStarNotShape': (2, 0),
    'E2EQuerySubclassStarConstShape': (2, 0), 'E2EStateValueShape': (3, 2), 'E2EUndeclaredShape': (1, 0),
    'E2EReadingsOfTheLastHourShape': (1, 0), 'E2EReadingsUnlikeTheReferenceShape': (1, 0),
    # gh-1300, as main would have compiled them before #1144; the deactivated shapes are compiled by none, and
    # E2EEURangeShape has no target class (sh:targetSubjectsOf)
    'E2EQueryListShape': (1, 0), 'E2EQueryListConstantShape': (1, 0),
}
KNOWN_CLASSES = {'E2EQuerySubclassStarNotShape', 'E2EQuerySubclassStarConstShape'}


def test_the_e2e_kms_joins_the_knowledge_once_less_per_sparql_shape():
    kms = os.path.join(os.path.dirname(__file__), 'e2e-kms')
    g = utils.transitive_closure(utils.load_graph(os.path.join(kms, 'shacl.ttl'), os.path.join(kms, 'knowledge.ttl')))
    found = {}
    for shape, target, query in g.query('''PREFIX sh: <http://www.w3.org/ns/shacl#>
            SELECT ?shape ?target ?query WHERE { ?shape sh:targetClass ?target .
            { ?shape sh:sparql ?node . ?node sh:select ?query }
            UNION { ?shape sh:rule ?node . ?node sh:construct ?query }
            FILTER NOT EXISTS { ?shape sh:deactivated true } FILTER NOT EXISTS { ?node sh:deactivated true } }'''):
        sql, _ = translate_sparql(None, None, str(query), target, g)
        found[str(shape).rsplit('/', 1)[-1]] = len(re.findall(r'\brdf AS ', utils.process_sql_dialect(sql, False)))
    assert found == {shape: now for shape, (_, now) in E2E_JOINS.items()}
    assert all(before - now == (2 if shape in KNOWN_CLASSES else 1) for shape, (before, now) in E2E_JOINS.items())


@pytest.mark.parametrize('name', ['a state valid for the class or a superclass',
                                  'a state valid for the class or a superclass, the path first',
                                  'a state valid for the class or a subclass, exists'])
def test_a_path_between_two_known_ends_joins_on_no_outer_value(platform, name):
    """Inside a (NOT) EXISTS no outer join is ON a value of the enclosing query: Flink planned that and retracted
    every violation (#1257). The path is joined on an end read inside, and compared with the outer end after."""
    sql, _ = translate_sparql(None, None, select(SAME[name]), rdflib.URIRef(EX + 'Machine'), platform[1])
    flink = ' '.join(utils.process_sql_dialect(sql, False).split())
    inner = flink[flink.index('EXISTS (SELECT'):]
    joins = re.findall(r'LEFT JOIN rdf AS \w+ ON (.*?) WHERE', inner)
    assert joins, inner
    assert not [on for on in joins if re.search(r'`?THIS\w*`?\.', on)], joins      # the tables of $this are outside


@pytest.mark.parametrize('name', sorted(REFUSED))
def test_what_is_not_compiled_is_refused_by_name(platform, name):
    where, said = REFUSED[name]
    problems = check(platform[1], draft={'target': rdflib.URIRef(EX + 'Machine'), 'query': select(where)})
    assert len(problems) == 1 and said.lower() in problems[0].reason.lower(), problems
    assert 'defect' not in problems[0].reason


@pytest.mark.parametrize('text, number', [('5', True), ('-5.5', True), ('.5', True), ('5.', True), ('1e+21', True),
                                          ('5d', False), ('0x10', False), (' 5 ', False), ('NaN', False),
                                          ('Infinity', False), ('', False), ('abc', False)])
def test_what_is_a_number(platform, text, number):
    """By one pattern on both targets: Flink's own conversion takes more than SQLite's."""
    quoted = text.replace("'", "''")
    sql = utils.process_sql_dialect(f"SQL_DIALECT_NUMBER{{'{quoted}'}}", True)
    assert (platform[2].execute(f'SELECT {sql}').fetchone()[0] is not None) == number
    assert utils.NUMBER_TEXT in utils.process_sql_dialect("SQL_DIALECT_NUMBER{x}", False)


def test_a_target_that_is_read_is_an_entity(platform):
    """The one thing in which the platform knows more than the graph: a target
    nobody created, or that was deleted, is no solution."""
    where = '$this ex:dangling [ ngsild:hasObject ?p ]'
    assert in_sparql(platform[0], where) == ['urn:m:1']
    assert in_sql(platform, where) == []


# What CONCAT and STR give, value by value
TEXTS = {
    # both ends of the path known before it, at the top level: one solution per match, as many as SPARQL gives,
    # also where both ends hold the same class and the knowledge holds a row for each of its subclasses (#1257)
    'a state valid for the class or a superclass, one solution each':
        '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:validFor ?c . $this a ?t . ?t rdfs:subClassOf* ?c . '
        'BIND(STR(?s) AS ?text)',
    'a state valid for the class or a subclass, one solution each':
        '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:validFor ?c . $this a ?t . ?c rdfs:subClassOf* ?t . '
        'BIND(STR(?s) AS ?text)',
    # the same value at both ends, no class: the knowledge holds no row for it, and the path is its own zero steps
    'a value that is no class follows itself, one solution each':
        '$this ex:state [ ngsild:hasValue ?s ] . ?x ex:follows ?y . ?s rdfs:subClassOf* ?y . BIND(STR(?x) AS ?text)',
    'a message': ('$this ex:speed [ ngsild:hasValue ?v ] ; ex:limit [ ngsild:hasValue ?l ] . '
                  'BIND(CONCAT("Max violation: ", STR(?v), " > ", STR(?l)) AS ?text)'),
    'delimiters in a constant': ('$this ex:limit [ ngsild:hasValue ?l ] . '
                                 'BIND(CONCAT(" < ", STR(?l), " > \\" {?l} \'x\' <>") AS ?text)'),
    'delimiters in a value': '$this ex:note [ ngsild:hasValue ?n ] . BIND(CONCAT("[", STR(?n), "]") AS ?text)',
    'delimiters in the knowledge': ('$this ex:state [ ngsild:hasValue ?s ] . ?s ex:sign ?g . '
                                    'BIND(CONCAT("[", STR(?g), "]") AS ?text)'),
    'a chosen text': ('$this ex:speed [ ngsild:hasValue ?v ] . OPTIONAL { $this ex:limit [ ngsild:hasValue ?min ] } '
                      'OPTIONAL { $this ex:bound [ ngsild:hasValue ?max ] } '
                      'BIND(CONCAT("speed ", STR(?v), IF(BOUND(?min) && ?v < ?min, CONCAT(" < ", STR(?min)), '
                      'CONCAT(" > ", STR(?max)))) AS ?text)'),
    'an unbound argument': ('$this ex:limit [ ngsild:hasValue ?l ] . '
                            'OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ] } '
                            'BIND(CONCAT("speed ", STR(?v)) AS ?text)'),
    'an IRI': ('$this ex:state [ ngsild:hasValue ?s ] . '
               'BIND(CONCAT(STR(?s), " ", STR(ex:on), " ", STR($this)) AS ?text)'),
    'a target': '$this ex:hasPart [ ngsild:hasObject ?p ] . BIND(STR(?p) AS ?text)',
    'a time': '$this ex:speed [ ngsild:hasValue ?v ; ngsild:observedAt ?t ] . BIND(CONCAT("at ", STR(?t)) AS ?text)',
    'a text and a number': ('$this ex:text [ ngsild:hasValue ?t ] ; ex:limit [ ngsild:hasValue ?l ] . '
                            'BIND(CONCAT(?t, "/", STR(?l), "/", STR(3)) AS ?text)'),
    'any attribute': ('$this ?a [ ngsild:hasValue ?v ] . FILTER(?a IN (ex:state, ex:text)) '
                      'BIND(CONCAT(STR(?a), "=", STR(?v)) AS ?text)'),
    'nested': ('$this ex:limit [ ngsild:hasValue ?l ] . '
               'BIND(CONCAT(STR(CONCAT("a", STR(STR(?l)))), CONCAT("b")) AS ?text)'),
    'of a computed text': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(CONCAT("{", STR(?l), "\\"") AS ?a) '
                           'BIND(CONCAT(STR(?a), "}") AS ?text)'),
    'of a computed number': '$this ex:limit [ ngsild:hasValue ?l ] . BIND(xsd:float(?l) AS ?n) BIND(STR(?n) AS ?text)',
    'of an expression': '$this ex:limit [ ngsild:hasValue ?l ] . BIND(CONCAT(STR(xsd:float(?l)), "!") AS ?text)',
    'in a filter': ('$this ex:state [ ngsild:hasValue ?s ] . FILTER(STR(?s) = "https://example.org/on") '
                    'BIND(STR(?s) AS ?text)'),
    'compared in a filter': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(CONCAT(STR(?l), "x") AS ?text) '
                             'FILTER(?text = "10x" || CONCAT("<", ?text) = "<9x")'),
    'a text is no number': '$this ex:limit [ ngsild:hasValue ?l ] . BIND(STR(?l) AS ?text) FILTER(?text != 10)',
    'a condition without a value': ('$this ex:speed [ ngsild:hasValue ?v ] . '
                                    'OPTIONAL { $this ex:limit [ ngsild:hasValue ?min ] } '
                                    'BIND(CONCAT("s", IF(?v < ?min, "lo", "hi")) AS ?text)'),
    'a text ordered against a value': ('$this ex:speed [ ngsild:hasValue ?v ] ; ex:text [ ngsild:hasValue ?t ] . '
                                       'BIND(CONCAT(?t, "") AS ?text) FILTER(?text < ?v || ?text > "abc")'),
    'a text or a constant': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(IF(?l > 5, STR(?l), "10") AS ?text) '
                             'FILTER(?text = 10 || ?text = "9")'),
    'a brace in a condition': ('$this ex:text [ ngsild:hasValue ?t ] . BIND(IF(?t = "{", "a", STR(?t)) AS ?a) '
                               'BIND(CONCAT(?a, "!") AS ?text)'),
    'a brace in a condition of constants': ('$this ex:text [ ngsild:hasValue ?t ] . '
                                            'BIND(IF(?t = "{", "a", "b") AS ?a) BIND(STR(?a) AS ?text)'),
    'texts ordered by their characters': ('$this ex:text [ ngsild:hasValue ?t ] . BIND(CONCAT(?t) AS ?text) '
                                          'FILTER(?text < CONCAT(?t, " ") && "a b" > CONCAT("a") && ?text <= STR(?t))'),
    'a text as a value of a pattern': ('$this ex:note [ ngsild:hasValue ?n ] . BIND(CONCAT(STR(?n)) AS ?text) '
                                       '$this ex:note [ ngsild:hasValue ?text ]'),
    'the knowledge in concat': ('$this ex:state [ ngsild:hasValue ?s ] . ?s ex:follows ?y . ?s ex:label ?b . '
                                'OPTIONAL { ?s ex:maximum ?m } '
                                'BIND(CONCAT(?b, "|", IF(BOUND(?m), CONCAT("m", ?m), "-"), "|", '
                                'CONCAT("y", ?y)) AS ?a) '
                                'BIND(CONCAT(?b, IF(BOUND(?a), "!", "?")) AS ?text)'),
    'any value in concat': ('$this ?a [ ngsild:hasValue ?v ] . FILTER(?a IN (ex:state, ex:text)) '
                            'BIND(CONCAT(STR(?a), "=", ?v) AS ?text)'),
    'a computed term in concat': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(xsd:float(?l) AS ?n) '
                                  'BIND(IF(?l > 5, "big", "small") AS ?k) BIND(CONCAT("x", ?k, ?n) AS ?a) '
                                  'BIND(CONCAT(?k, IF(BOUND(?a), "!", "?")) AS ?text)'),
    'a truth value': ('$this ex:limit [ ngsild:hasValue ?l ] . BIND(?l < 5 AS ?b) '
                      'BIND(CONCAT(STR(?l < 5), STR(BOUND(?l)), STR(true), STR(?b), STR(!?b)) AS ?text)'),
    'a text unequal to a number': ('$this ex:limit [ ngsild:hasValue ?l ] ; ex:text [ ngsild:hasValue ?t ] . '
                                   'BIND(STR(?l) AS ?text) FILTER(?text != ?l && ?l != ?text && !(?text = ?l))'),
    'another name for a text': ('$this ex:note [ ngsild:hasValue ?n ] . BIND(CONCAT("[", STR(?n), "]") AS ?a) '
                                'BIND(?a AS ?text)'),
}


@pytest.mark.parametrize('name, where, expected', [
    # SPARQL: a text and a number are not ordered, the comparison is an error
    # (rdflib orders them by type instead)
    ('a text ordered against a number', '$this ex:limit [ ngsild:hasValue ?l ] . BIND(STR(?l) AS ?text) '
     'FILTER(?text < 5 || STR(?l) > 5 || 5 < ?text || ?text >= 9.5 || !(?text > 5) || !(STR(?l) < 10) || '
     '?text < ex:on || ?text < $this || ?text < true || ?l = 9)',
     {'urn:m:2': ['9']}),
    ('a text ordered against an IRI of the knowledge', '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:follows ?y . '
     'BIND(STR(?y) AS ?text) FILTER(STR(?s) < ?y || ?text = "https://example.org/third")',
     {'urn:m:2': ['https://example.org/third']}),
    # (rdflib takes the same characters for the same term)
    ('a chosen text variable is no number', '$this ex:limit [ ngsild:hasValue ?l ] . '
     'BIND(CONCAT("<", STR(?l)) AS ?a) BIND(IF(?l > 9, ?a, STR(?l)) AS ?text) FILTER(?text < 5 || ?l = 9)',
     {'urn:m:2': ['9']}),
    ('a text in a pattern is no number', '$this ex:limit [ ngsild:hasValue ?l ] . BIND(STR(?l) AS ?text) '
     '$this ex:bound [ ngsild:hasValue ?text ]', {}),
    ('a text is no IRI', '$this ex:state [ ngsild:hasValue ?s ] . BIND(STR(?s) AS ?text) '
     '$this ex:state [ ngsild:hasValue ?text ]', {}),
    # SPARQL: STR of a blank node is an error (rdflib gives its id)
    ('a blank node', '$this ex:state [ ngsild:hasValue ?s ] . ?s ex:range ?r . BIND(CONCAT("r", STR(?r)) AS ?text)',
     {'urn:m:1': ['unbound'], 'urn:m:5': ['unbound']})])
def test_a_text_is_what_the_standard_gives(platform, name, where, expected):
    """Where rdflib differs from the SPARQL standard, the standard counts."""
    assert {entity: texts for entity, texts in texts_in_sql(platform, where).items() if texts} == expected


def texts_in_sparql(graph, where):
    query = f'{PREFIXES}SELECT $this ?text WHERE {{ {where} }}'
    return {entity: sorted(str(row[1]) if row[1] is not None else 'unbound'
                           for row in graph.query(query, initBindings={'this': rdflib.URIRef(entity)}))
            for entity in MACHINES}


def texts_in_sql(platform, where):
    query = f'{PREFIXES}SELECT $this ?text WHERE {{ {where} }}'
    sql, _ = translate_sparql(None, None, query, rdflib.URIRef(EX + 'Machine'), platform[1])
    utils.process_sql_dialect(sql, False)
    found = {entity: [] for entity in MACHINES}
    for entity, text in platform[2].execute(utils.process_sql_dialect(sql, True)).fetchall():
        # what BIND gives is the text of its term: a literal, in quotes
        found[entity].append(text[1:-1] if text is not None else 'unbound')
    return {entity: sorted(texts) for entity, texts in found.items()}


@pytest.mark.parametrize('name', sorted(TEXTS))
def test_a_text_is_what_sparql_gives(platform, name):
    expected = texts_in_sparql(platform[0], TEXTS[name])
    assert any(expected.values()), 'a query nothing answers proves nothing'
    assert texts_in_sql(platform, TEXTS[name]) == expected


RULES = {
    'a text': '$this ex:note [ ngsild:hasValue ?n ] . BIND(CONCAT("[", STR(?n), "] \\" <x> {y}") AS ?text)',
    'compared, then chosen': ('$this ex:text [ ngsild:hasValue ?t ] . FILTER(STR(?t) != "abd") '
                              'BIND(IF(STR(?t) = "9", CONCAT("<", ?t, ">"), STR(?t)) AS ?text)'),
    'a text or a constant': ('$this ex:note [ ngsild:hasValue ?n ] . '
                             'BIND(IF(BOUND(?n), CONCAT("[", STR(?n), "]"), "none") AS ?text)'),
    'another name': ('$this ex:note [ ngsild:hasValue ?n ] . BIND(CONCAT("[", STR(?n), "]") AS ?a) '
                     'BIND(?a AS ?text)'),
    'a text variable chosen': ('$this ex:note [ ngsild:hasValue ?n ] . BIND(CONCAT("[", STR(?n), "]") AS ?a) '
                               'BIND(IF(BOUND(?n), ?a, "none") AS ?text)'),
}


@pytest.mark.parametrize('name', sorted(RULES))
def test_a_rule_writes_the_text(platform, name):
    """What a rule constructs is written as the text, a quote in it kept."""
    where = RULES[name]
    query = f'{PREFIXES}CONSTRUCT {{ $this ex:summary [ ngsild:hasValue ?text ] }} WHERE {{ {where} }}'
    expected = sorted((entity, str(row[1])) for entity in MACHINES
                      for row in platform[0].query(f'{PREFIXES}SELECT $this ?text WHERE {{ {where} }}',
                                                   initBindings={'this': rdflib.URIRef(entity)}))
    assert expected
    sql, _ = translate_sparql(None, None, query, rdflib.URIRef(EX + 'Machine'), platform[1])
    flink = utils.process_sql_dialect(sql, False)
    assert 'SQL_DIALECT' not in flink
    # on Flink the strip of a literal removes every quote in it
    assert 'REGEXP_REPLACE' not in flink.split('as `attributeValue`')[0].rsplit('\n', 1)[-1]
    database = platform[2]
    database.execute('DELETE FROM attributes_insert_filter')
    database.execute(utils.process_sql_dialect(sql, True))
    assert sorted(database.execute("SELECT entityId, attributeValue FROM attributes_insert_filter "
                                   f"WHERE name = '{EX}summary'").fetchall()) == expected


@pytest.mark.parametrize('name', sorted(TEXTS))
def test_flink_keeps_every_character(platform, name):
    """Flink's strip macros remove every delimiter in a text, so a text never
    passes them; a brace is a character code, as no macro may hold one."""
    query = f'{PREFIXES}SELECT $this ?text WHERE {{ {TEXTS[name]} }}'
    sql, _ = translate_sparql(None, None, query, rdflib.URIRef(EX + 'Machine'), platform[1])
    flink = utils.process_sql_dialect(sql, False)
    assert 'SQL_DIALECT' not in flink
    if 'xsd:' not in TEXTS[name]:       # what a cast reads is stripped as before
        assert 'REGEXP_REPLACE' not in flink


def test_now_is_written_as_a_time(platform):
    """STR of NOW() and of a variable it is bound to: the ISO form of a time."""
    where = '$this ex:limit [ ngsild:hasValue ?l ] . BIND(NOW() AS ?n) BIND(CONCAT(STR(NOW()), "|", STR(?n)) AS ?text)'
    iso = r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z'
    texts = [text for found in texts_in_sql(platform, where).values() for text in found]
    assert texts and all(re.fullmatch(f'{iso}[|]{iso}', text) for text in texts), texts


def test_a_brace_of_a_condition_reaches_no_macro(platform):
    """A text whose IF compares with a brace, read again in another macro."""
    where = ('$this ex:text [ ngsild:hasValue ?t ] . BIND(IF(?t = "{", "a", STR(?t)) AS ?a) '
             'BIND(xsd:integer(?a) AS ?text) FILTER(?text = 9)')
    assert in_sql(platform, where) == in_sparql(platform[0], where) == ['urn:m:3']


def test_a_text_read_again_is_not_stripped_again(platform):
    """A text BIND gave is read as it was built: a chain of them grows by
    what each adds, not twice per step."""
    binds = ' '.join(f'BIND(CONCAT(STR(?a{n}), "x") AS ?a{n + 1})' for n in range(8))
    query = f'{PREFIXES}SELECT $this ?a8 WHERE {{ $this ex:limit [ ngsild:hasValue ?a0 ] . {binds} }}'
    sql, _ = translate_sparql(None, None, query, rdflib.URIRef(EX + 'Machine'), platform[1])
    flink = utils.process_sql_dialect(sql, False)
    assert flink.count('REGEXP_EXTRACT') == 0 and len(flink) < 3000
    assert '{' not in flink and '}' not in flink


@pytest.mark.parametrize('term, text', [("'<urn:a>'", 'urn:a'), ("'\"a\"'", 'a'), ("'\"say \"hi\"\"'", 'say "hi"'),
                                        ("'\"<a>\"'", '<a>'), ("'<a\"b>'", 'a"b'), ("'\"\"'", ''), ("'11'", '11'),
                                        ('11.5', '11.5'), ("'\"'", '"'), ("'<a'", '<a'), ("'\"a>'", '"a>'),
                                        ('NULL', None)])
def test_the_text_of_a_term(platform, term, text):
    """One delimiter at each end, and only a pair of them."""
    sql = utils.process_sql_dialect(f'SQL_DIALECT_STRIP_TERM{{{term}}}', True)
    assert platform[2].execute(f'SELECT {sql}').fetchone()[0] == text
    flink = utils.process_sql_dialect(f'SQL_DIALECT_STRIP_TERM{{{term}}}', False)
    assert flink.startswith('COALESCE(REGEXP_EXTRACT(') and r'\z' in flink


def test_a_brace_is_a_character_code(platform):
    sql = utils.process_sql_dialect("'a' || SQL_DIALECT_CHAR_OPEN || SQL_DIALECT_CHAR_CLOSE", True)
    assert platform[2].execute(f'SELECT {sql}').fetchone()[0] == 'a{}'
    assert utils.process_sql_dialect('SQL_DIALECT_CHAR_OPEN || SQL_DIALECT_CHAR_CLOSE', False) == \
        'CHR(123) || CHR(125)'


MESSAGES = {
    'a text': ('$this ex:speed [ ngsild:hasValue ?v ] ; ex:limit [ ngsild:hasValue ?l ] . '
               'BIND(CONCAT("Max violation: ", STR(?v), " > ", STR(?l)) AS ?text)'),
    'delimiters in it': '$this ex:note [ ngsild:hasValue ?n ] . BIND(CONCAT("[", STR(?n), "] \\" <x>") AS ?text)',
    'an IRI': '$this ex:state [ ngsild:hasValue ?s ] . BIND(IF(?s = ex:on, ex:off, ex:on) AS ?text)',
    'a number': '$this ex:limit [ ngsild:hasValue ?l ] . BIND(?l + 1 AS ?text)',
    'another name': ('$this ex:note [ ngsild:hasValue ?n ] . BIND(CONCAT("[", STR(?n), "]") AS ?a) '
                     'BIND(?a AS ?text)'),
    'an attribute': '$this ex:text [ ngsild:hasValue ?text ]',
    'an IRI of an attribute': '$this ex:state [ ngsild:hasValue ?text ]',
}


def alert_texts(platform, where):
    """The texts of the alerts of a constraint with sh:message "got {?text}"."""
    # reloaded: the unit tests of the module replace functions in it
    shacl_sparql_to_sql = importlib.reload(importlib.import_module('lib.shacl_sparql_to_sql'))
    root = tempfile.mkdtemp()
    shacl = os.path.join(root, 'shacl.ttl')
    query = select(where).replace('SELECT $this', 'SELECT $this ?text').replace('\\', '\\\\')
    with open(shacl, 'w') as handle:
        handle.write(f'{SHAPES}ex:Checked a sh:NodeShape ; sh:targetClass ex:Machine ; sh:sparql [ '
                     f'sh:message "got {{?text}}" ; sh:select """{query}""" ] .\n')
    with open(os.path.join(root, 'knowledge.ttl'), 'w') as handle:
        handle.write(KNOWLEDGE)
    sqlite, (flink, _, _) = shacl_sparql_to_sql.translate(shacl, os.path.join(root, 'knowledge.ttl'), {})
    database = sqlite3.connect(':memory:')
    # a copy waits for nothing: the rule tests leave a transaction open
    platform[2].commit()
    platform[2].backup(database)
    database.create_function('REGEXP', 2, lambda pattern, text: text is not None and
                             re.search(pattern, str(text)) is not None)
    database.executescript(sqlite)
    rows = database.execute("SELECT resource, `text` FROM alerts_bulk WHERE event LIKE '%Checked%' "
                            "AND severity != 'ok'").fetchall()
    return {resource: text for resource, text in rows}, flink[0]


@pytest.mark.parametrize('name', sorted(MESSAGES))
def test_a_message_gets_the_text_of_a_value(platform, name):
    """SHACL fills {?var} of a message with the lexical form of the value."""
    where = MESSAGES[name]
    expected = {}
    for entity in MACHINES:
        for row in platform[0].query(f'{PREFIXES}SELECT $this ?text WHERE {{ {where} }}',
                                     initBindings={'this': rdflib.URIRef(entity)}):
            expected[entity] = f'got {row[1]}'
    assert expected
    texts, flink = alert_texts(platform, where)
    assert texts == expected
    # on Flink, too, only a term which BIND computed loses its delimiters
    stripped = 'REGEXP_EXTRACT(CAST(`text` as STRING)' in flink
    assert stripped == (name not in ('an attribute', 'an IRI of an attribute'))


# A computed number, written by its value as the SPARQL ladder writes it (#1209): a whole one without a
# fraction, any other as its digits, never an exponent.
ARITHMETIC = {
    'a sum': ('?l + 1', lambda l: l + 1),
    'a quotient': ('?l / 2', lambda l: l / 2),
    'a small product': ('?l * 0.00001', lambda l: l * 0.00001),
    'a difference with a decimal': ('?l - 1.5', lambda l: l - 1.5),
}


@pytest.mark.parametrize('name', sorted(ARITHMETIC))
def test_a_computed_number_is_written_by_its_value(platform, name):
    from lib.sparql_ladder import number_term
    expression, compute = ARITHMETIC[name]
    where = f'$this ex:limit [ ngsild:hasValue ?l ] . BIND({expression} AS ?text)'
    expected = {}
    for entity in MACHINES:
        for row in platform[0].query(f'{PREFIXES}SELECT ?l WHERE {{ $this ex:limit [ ngsild:hasValue ?l ] }}',
                                     initBindings={'this': rdflib.URIRef(entity)}):
            expected[entity] = f'got {number_term(compute(float(row[0])))}'
    texts, flink = alert_texts(platform, where)
    assert texts == expected
    # Flink computes with numbers too: no text is added to a text (STRING + CHAR, which it refuses)
    assert 'NULLIF' in flink or '+' in expression or '-' in expression or '*' in expression
    assert re.search(r"\+ '|- '|\* '|/ '", flink) is None


@pytest.mark.parametrize('value', [7.0, 3.5, 5e-05, 1e20, 0.0, -0.0, 0.30000000000000004, 0.1, -2.5, 1e-07,
                                   123456789012345.6, 1e15, 1e16, 2.5e-05, -80793.06852453283] +
                         [float(n) / 7 for n in range(-20, 20)])
def test_sqlite_writes_a_number_as_the_ladder_does(platform, value):
    """SQLite's text of a number by its value (utils.number_term) is the ladder's (sparql_ladder.number_term)
    for up to 15 significant digits; beyond, SQLite's printf may differ in the last digit, and both read back
    as the same double. Flink's is checked against the ladder's UDF in make test-flink-plan."""
    from lib.sparql_ladder import number_term
    sql = utils.process_sql_dialect(f'SQL_DIALECT_NUMBER_TERM{{{value!r}}}', True)
    written = platform[2].execute(f'SELECT {sql}').fetchone()[0]
    expected = number_term(value)
    digits = len(expected.replace('-', '').replace('.', '').strip('0'))
    assert written == expected or (digits > 15 and float(written) == float(expected) == value)


@pytest.mark.parametrize('value', ['NULL', '1e999', '-1e999'])
def test_no_number_and_an_infinite_one_are_unbound(platform, value):
    sql = utils.process_sql_dialect(f'SQL_DIALECT_NUMBER_TERM{{{value}}}', True)
    assert platform[2].execute(f'SELECT {sql}').fetchone()[0] is None


@pytest.mark.parametrize('condition', ['xsd:double(?v) = 9', 'xsd:decimal(?v) != 9.5', 'xsd:integer(?v) IN (9, 10)',
                                       'xsd:float(?v) != 9', '9 = xsd:double(?v)'])
def test_a_cast_is_compared_with_a_number_not_its_text(platform, condition):
    """Flink refuses DOUBLE = '9' (implicit type conversion between DOUBLE and CHAR), which SQLite converts: a deploy
    failed on what every SQLite test passed (#1209)."""
    where = f'$this ex:speed [ ngsild:hasValue ?v ] . FILTER({condition})'
    sql, _ = translate_sparql(None, None, f'{PREFIXES}SELECT $this WHERE {{ {where} }}', rdflib.URIRef(EX + 'Machine'),
                              platform[1])
    flink = utils.process_sql_dialect(sql, False)
    assert not re.search(r"""(AS (DOUBLE|FLOAT|INTEGER)\)\s*(=|<>)\s*'"?9)|('"?9[.0-9]*"?'\s*(=|<>))""", flink, re.I)
    assert in_sql(platform, where) == in_sparql(platform[0], where)

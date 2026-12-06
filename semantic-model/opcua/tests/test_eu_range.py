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
"""The EURange an instance variable carries: its own non-empty one, otherwise the nearest declaration's
(openspec gh-1300-opcua-rulesets, decision 11)."""

import json

import pytest
from rdflib import Graph, Literal, Namespace
from rdflib.namespace import RDF, RDFS

import owl2instances
import lib.utils as utils
from lib.jsonld import JsonLd

OPCUA = Namespace('http://opcfoundation.org/UA/')
BASE = Namespace('https://industryfusion.github.io/contexts/ontology/v0/base/')
EX = Namespace('http://example.com/')
KEY = 'opcua:hasEURange'


def eu_range(low, high):
    """The JSON of a Range ExtensionObject as nodeset2owl.py decodes it."""
    return {'xsd:TypeId': {'xsd:Identifier': 'i=886'},
            'xsd:Body': {'xsd:Range': {'xsd:Low': low, 'xsd:High': high}}}


def variable(g, parent, bridge, node, value=None):
    """A variable `node` of `parent` under the semantic bridge `bridge`, with an EURange Property holding `value`
    (a dict, {} for an empty one) unless `value` is None."""
    g.add((bridge, RDFS.subPropertyOf, OPCUA['HasComponent']))
    g.add((bridge, RDFS.subPropertyOf, utils.UARDF['semanticBridgeReferenceType']))
    g.add((parent, bridge, node))
    if value is not None:
        rangenode = EX[f'{node.split("/")[-1]}Range']
        g.add((node, OPCUA['hasEURange'], rangenode))
        g.add((rangenode, BASE['hasValue'], Literal(json.dumps(value), datatype=RDF.JSON)))
    return node


def objecttype(g, typeclass, supertype=None):
    """An ObjectType: its type node, defining `typeclass`, a subclass of `supertype`."""
    typenode = EX[f'{typeclass.split("/")[-1]}Node']
    g.add((typenode, utils.UARDF['definesType'], typeclass))
    g.add((typeclass, RDFS.subClassOf, supertype if supertype is not None else OPCUA['BaseObjectType']))
    return typenode


@pytest.fixture
def g(monkeypatch):
    """owl2instances' module state: a BaseType declaring hasTemperature with 0.0 to 400.0, and a SubType."""
    g = Graph()
    g.add((OPCUA['hasEURange'], RDFS.subPropertyOf, OPCUA['HasProperty']))
    g.add((OPCUA['hasEURange'], RDFS.subPropertyOf, utils.UARDF['semanticBridgeReferenceType']))
    g.add((OPCUA['HasProperty'], RDFS.subPropertyOf, OPCUA['HasChild']))
    g.add((OPCUA['HasComponent'], RDFS.subPropertyOf, OPCUA['HasChild']))
    base = objecttype(g, EX['BaseType'])
    variable(g, base, EX['hasTemperature'], EX['BaseTemperature'], eu_range(0.0, 400.0))
    objecttype(g, EX['SubType'], EX['BaseType'])
    monkeypatch.setattr(owl2instances, 'g', g, raising=False)
    monkeypatch.setattr(owl2instances, 'opcuans', OPCUA)
    monkeypatch.setattr(owl2instances, 'basens', BASE)
    monkeypatch.setattr(owl2instances, 'rdfutils', utils.RdfUtils(BASE, OPCUA), raising=False)
    monkeypatch.setattr(owl2instances, 'jsonld', JsonLd(BASE, OPCUA), raising=False)
    monkeypatch.setattr(owl2instances, 'parse_properties', True, raising=False)
    monkeypatch.setattr(owl2instances, 'eu_range_key', KEY)
    monkeypatch.setattr(owl2instances, 'declared_eu_ranges', {})
    return g


def carried(g, objtype, value=None, instance=EX['pump']):
    """The attribute of an instance's hasTemperature variable after owl2instances set its EURange; the
    variable has an EURange Property holding `value` unless it is None. An own range is already in the
    attribute, as the scan of the variable's Properties puts it there."""
    node = variable(g, instance, EX['hasTemperature'], EX[f'{instance.split("/")[-1]}Temperature'], value)
    attribute = {'type': 'Property', 'value': 401.0}
    if value is not None:
        attribute[KEY] = {'type': 'JsonProperty', 'json': value}
    owl2instances.set_instance_eu_range(attribute, node, instance, str(objtype))
    return attribute.get(KEY)


def test_own_range(g):
    assert carried(g, EX['BaseType'], eu_range(0.0, 300.0)) == {'type': 'JsonProperty', 'json': eu_range(0.0, 300.0)}


def test_range_of_the_declaration(g):
    assert carried(g, EX['BaseType']) == {'type': 'JsonProperty', 'json': eu_range(0.0, 400.0)}


def test_an_empty_own_range_takes_the_declarations(g):
    assert carried(g, EX['BaseType'], {}) == {'type': 'JsonProperty', 'json': eu_range(0.0, 400.0)}


def test_the_declaration_of_a_supertype(g):
    assert carried(g, EX['SubType']) == {'type': 'JsonProperty', 'json': eu_range(0.0, 400.0)}


def test_the_nearest_declaration_wins(g):
    variable(g, EX['SubTypeNode'], EX['hasTemperature'], EX['SubTemperature'], eu_range(10.0, 300.0))
    assert carried(g, EX['SubType']) == {'type': 'JsonProperty', 'json': eu_range(10.0, 300.0)}


def test_an_empty_nearer_declaration_does_not_hide_a_range(g):
    variable(g, EX['SubTypeNode'], EX['hasTemperature'], EX['SubTemperature'], {})
    assert carried(g, EX['SubType']) == {'type': 'JsonProperty', 'json': eu_range(0.0, 400.0)}


def test_no_declaration_with_a_range_leaves_the_attribute(g):
    objecttype(g, EX['OtherType'])
    assert carried(g, EX['OtherType']) is None
    assert carried(g, EX['OtherType'], {}, instance=EX['other']) == {'type': 'JsonProperty', 'json': {}}


def test_another_variable_takes_no_range(g):
    node = variable(g, EX['pump'], EX['hasPressure'], EX['pumpPressure'])
    attribute = {'type': 'Property', 'value': 5.0}
    owl2instances.set_instance_eu_range(attribute, node, EX['pump'], str(EX['BaseType']))
    assert attribute == {'type': 'Property', 'value': 5.0}


def test_no_properties_gives_no_range(g, monkeypatch):
    monkeypatch.setattr(owl2instances, 'parse_properties', False)
    assert carried(g, EX['BaseType']) is None


def test_a_variable_without_type_takes_no_range(g):
    node = variable(g, EX['pump'], EX['hasTemperature'], EX['pumpTemperature'])
    attribute = {}
    owl2instances.set_instance_eu_range(attribute, node, EX['pump'], None)
    assert attribute == {}

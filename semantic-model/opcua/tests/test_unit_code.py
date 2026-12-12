#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""EngineeringUnits become the NGSI-LD unitCode of an attribute (openspec gh-1276-opcua-unit-code): the decoding of
the UN/CEFACT common code, the unit rule of the shapes, the warnings, instance units and redeclared units."""
import json
import warnings

import pytest
from rdflib import Graph, Namespace, Literal, BNode
from rdflib.collection import Collection
from rdflib.namespace import SH, RDFS, XSD

import lib.utils as utils
from lib.shacl import Shacl
import owl2instances

OPCUA = Namespace("http://opcfoundation.org/UA/")
BASE = Namespace("https://industryfusion.github.io/contexts/ontology/v0/base/")
EX = Namespace("http://example.org/")
UNECE = 'http://www.opcfoundation.org/UA/units/un/cefact'
KEL, CEL, DD, C62 = 4932940, 4408652, 17476, 4404786


def euinformation(unit_id, namespace=UNECE):
    """EUInformation as nodeset2owl writes it: an ExtensionObject with xsd: prefixed keys, as JSON."""
    information = {'xsd:NamespaceUri': namespace, 'xsd:DisplayName': {'xsd:Text': 'x'}}
    if unit_id is not None:
        information['xsd:UnitId'] = unit_id
    return json.dumps({'xsd:TypeId': {'xsd:Identifier': 'i=888'}, 'xsd:Body': {'xsd:EUInformation': information}})


def unit_warnings(callback):
    """The warnings `callback` raises."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        callback()
    return [str(warning.message) for warning in caught]


def variable_with_units(g, variable, value):
    units = BNode()
    g.add((variable, OPCUA['hasEngineeringUnits'], units))
    if value is not None:
        g.add((units, BASE['hasValue'], Literal(value)))


class TestDecoding:

    @pytest.mark.parametrize('unit_id, code', [
        (KEL, 'KEL'),        # 0x4B454C
        (CEL, 'CEL'),
        (DD, 'DD'),          # 0x4444: two characters
        (C62, 'C62'),        # 0x433632: a digit in the code
        (str(KEL), 'KEL'),   # a number as a string
    ])
    def test_a_common_code(self, unit_id, code):
        assert utils.decode_unece_unit_id(unit_id) == (code, None)

    @pytest.mark.parametrize('unit_id', [None, -1])
    def test_no_unit_id(self, unit_id):
        assert utils.decode_unece_unit_id(unit_id) == (None, utils.UNIT_NO_UNIT_ID)

    @pytest.mark.parametrize('unit_id', [
        0, -5,
        1263421772,          # 0x4B4E4C4C: four bytes, no common code has four characters
        0x4B,                # one character: Recommendation 20 has none
        0x4B456C,            # a lower-case character
        0x4B0A4C,            # a control character
        0x440044,            # a zero byte inside
        'KEL', 3.5, True,
    ])
    def test_an_invalid_unit_id(self, unit_id):
        assert utils.decode_unece_unit_id(unit_id) == (None, utils.UNIT_INVALID_UNIT_ID)


class TestEUInformation:

    def test_the_extension_object_of_nodeset2owl(self):
        assert utils.unit_code_from_euinformation(euinformation(KEL)) == ('KEL', None, None)

    def test_a_plain_structure_and_a_trailing_slash(self):
        value = {'NamespaceUri': UNECE + '/', 'UnitId': CEL}
        assert utils.unit_code_from_euinformation(value) == ('CEL', None, None)
        assert utils.unit_code_from_euinformation({'EUInformation': value}) == ('CEL', None, None)

    def test_another_namespace(self):
        code, kind, detail = utils.unit_code_from_euinformation(euinformation(KEL, namespace='http://my.units/'))
        assert (code, kind) == (None, utils.UNIT_OTHER_NAMESPACE)
        assert detail == 'the unit namespace http://my.units/ is not UN/CEFACT'

    @pytest.mark.parametrize('unit_id', [-1, None])
    def test_no_unit_id(self, unit_id):
        code, kind, _ = utils.unit_code_from_euinformation(euinformation(unit_id))
        assert (code, kind) == (None, utils.UNIT_NO_UNIT_ID)

    def test_an_invalid_unit_id(self):
        code, kind, detail = utils.unit_code_from_euinformation(euinformation(0))
        assert (code, kind) == (None, utils.UNIT_INVALID_UNIT_ID)
        assert 'UnitId 0' in detail

    @pytest.mark.parametrize('value', ['no json', '[1]', {'Body': [1]}])
    def test_no_euinformation(self, value):
        assert utils.unit_code_from_euinformation(value)[:2] == (None, utils.UNIT_INVALID_UNIT_ID)

    @pytest.mark.parametrize('value', [None, '{}', {'Body': {'EUInformation': {}}}])
    def test_no_value_is_no_unit(self, value):
        assert utils.unit_code_from_euinformation(value) == (None, None, None)

    def test_the_unit_of_a_variable(self):
        g = Graph()
        variable_with_units(g, EX['kelvin'], euinformation(KEL))
        variable_with_units(g, EX['empty'], None)
        assert utils.get_unit_code(g, EX['kelvin'], OPCUA, BASE) == ('KEL', None, None)
        assert utils.get_unit_code(g, EX['empty'], OPCUA, BASE) == (None, None, None)
        assert utils.get_unit_code(g, EX['without'], OPCUA, BASE) == (None, None, None)


class TestWarnings:

    def no_code(self, reporter, values):
        def callback():
            for index, value in enumerate(values):
                _, kind, detail = utils.unit_code_from_euinformation(value)
                reporter.no_code(kind, EX[f'variable{index}'], detail)
        return unit_warnings(callback)

    def test_two_units_of_another_namespace_warn_once(self):
        caught = self.no_code(utils.UnitCodeReporter(), [euinformation(1, namespace='http://my.units/'),
                                                         euinformation(2, namespace='http://other.units/')])
        assert len(caught) == 1
        assert caught[0].startswith('NO_UNIT_CODE')
        assert utils.UNIT_OTHER_NAMESPACE in caught[0]

    def test_invalid_unit_ids_warn_once(self):
        caught = self.no_code(utils.UnitCodeReporter(), [euinformation(0), euinformation(-5),
                                                         euinformation(1263421772)])
        assert len(caught) == 1
        assert utils.UNIT_INVALID_UNIT_ID in caught[0]

    def test_no_unit_id_warns_once(self):
        caught = self.no_code(utils.UnitCodeReporter(), [euinformation(-1)])
        assert len(caught) == 1
        assert utils.UNIT_NO_UNIT_ID in caught[0]

    def test_each_kind_once(self):
        reporter = utils.UnitCodeReporter()
        values = [euinformation(1, namespace='http://my.units/'), euinformation(0), euinformation(-1)] * 2
        assert len(self.no_code(reporter, values)) == 3

    def test_a_variable_without_units_does_not_warn(self):
        caught = self.no_code(utils.UnitCodeReporter(), [None])
        assert caught == []


class TestInstanceUnits:

    def instance_unit(self, own, required):
        reporter = utils.UnitCodeReporter()
        result = []
        caught = unit_warnings(lambda: result.append(
            reporter.instance_unit(utils.unit_code_from_euinformation(own), required, 'urn:test:alpha',
                                   'test:hasTemperature')))
        return result[0], caught

    def test_its_own_unit(self):
        assert self.instance_unit(euinformation(KEL), 'KEL') == ('KEL', [])

    def test_the_unit_of_its_type(self):
        assert self.instance_unit(None, 'KEL') == ('KEL', [])

    def test_a_different_unit_is_kept(self):
        assert self.instance_unit(euinformation(CEL), 'KEL') == ('CEL', [])

    def test_a_unit_of_another_namespace_under_a_type_in_kelvin(self):
        code, caught = self.instance_unit(euinformation(1, namespace='http://my.units/'), 'KEL')
        assert code is None
        assert len(caught) == 1
        assert caught[0].startswith('INSTANCE_UNIT_WITHOUT_CODE')
        for name in ('urn:test:alpha', 'test:hasTemperature', 'KEL'):
            assert name in caught[0]

    def test_a_unit_without_code_under_a_type_without_unit(self):
        code, caught = self.instance_unit(euinformation(-1), None)
        assert code is None
        assert len(caught) == 1 and caught[0].startswith('NO_UNIT_CODE')

    def test_no_unit(self):
        assert self.instance_unit(None, None) == (None, [])


def new_shacl():
    return Shacl(Graph(), "http://example.org/", BASE, OPCUA)


def declare(shacl, targetclass, code=None, path=EX['hasTemperature']):
    shape = shacl.get_shape(targetclass) or shacl.create_shacl_type(targetclass)
    property = shacl.create_shacl_property(shape, path, False, False, True, False, None, [XSD.double])
    if code is not None:
        shacl.add_unit_code(property, code)
    return property


class TestUnitRule:

    def test_the_rule_in_the_form_of_semforge(self):
        shacl = new_shacl()
        property = declare(shacl, EX['AlphaType'])
        assert shacl.get_unit_code_of_property(property) is None
        unit = shacl.add_unit_code(property, 'KEL')
        g = shacl.get_graph()
        assert (property, SH.property, unit) in g
        assert (unit, SH.path, utils.NGSILD['unitCode']) in g
        assert (unit, SH.minCount, Literal(1)) in g
        codes = next(g.objects(unit, SH['in']))
        assert list(Collection(g, codes)) == [Literal('KEL')]
        assert (unit, SH.hasValue, None) not in g
        assert (unit, SH.maxCount, None) not in g
        assert shacl.get_unit_code_of_property(property) == 'KEL'
        assert shacl.get_unit_code_of_property(None) is None

    def test_the_nearest_declaration_with_a_unit(self):
        shacl = new_shacl()
        declare(shacl, EX['BaseType'], 'KEL')
        declare(shacl, EX['MidType'])   # redeclared without a unit
        declare(shacl, EX['OtherType'], path=EX['hasPressure'])
        shacl.add_superclass(EX['MidType'], EX['BaseType'])
        shacl.add_superclass(EX['SubType'], EX['MidType'])
        assert shacl.get_unit_code(EX['SubType'], EX['hasTemperature']) == 'KEL'
        assert shacl.get_unit_code(EX['MidType'], EX['hasTemperature']) == 'KEL'
        assert shacl.get_unit_code(EX['OtherType'], EX['hasPressure']) is None
        assert shacl.get_unit_code(None, EX['hasTemperature']) is None

    def test_the_unit_of_an_added_variable(self):
        shacl = new_shacl()
        declaration_shape = EX['Alpha_LinkDeclarationShape']
        shacl.create_declaration_shape(declaration_shape)
        property = shacl.create_shacl_property(declaration_shape, EX['hasLevel'], False, False, True, False, None,
                                               [XSD.double])
        shacl.add_unit_code(property, 'MTR')
        assert shacl.get_unit_code(None, EX['hasLevel'], shape=declaration_shape) == 'MTR'
        assert shacl.get_unit_code(EX['LinkType'], EX['hasLevel'], shape=declaration_shape) == 'MTR'


class TestRedeclaredUnits:

    def test_another_unit_fails(self):
        shacl = new_shacl()
        declare(shacl, EX['BaseType'], 'KEL')
        declare(shacl, EX['SubType'], 'CEL')
        shacl.add_superclass(EX['SubType'], EX['BaseType'])
        assert shacl.find_unit_conflicts() == [(EX['SubType'], EX['hasTemperature'], 'CEL', 'KEL')]

    def test_the_same_unit_passes(self):
        shacl = new_shacl()
        declare(shacl, EX['BaseType'], 'KEL')
        declare(shacl, EX['SubType'], 'KEL')
        shacl.add_superclass(EX['SubType'], EX['BaseType'])
        assert shacl.find_unit_conflicts() == []

    def test_the_nearest_declaration_counts_across_two_levels(self):
        shacl = new_shacl()
        declare(shacl, EX['BaseType'], 'KEL')
        declare(shacl, EX['MidType'])          # no unit of its own: the base's applies
        declare(shacl, EX['SubType'], 'CEL')
        shacl.add_superclass(EX['MidType'], EX['BaseType'])
        shacl.add_superclass(EX['SubType'], EX['MidType'])
        assert shacl.find_unit_conflicts() == [(EX['SubType'], EX['hasTemperature'], 'CEL', 'KEL')]

    def test_only_the_nearest_declaration_with_a_unit_counts(self):
        shacl = new_shacl()
        declare(shacl, EX['BaseType'], 'KEL')
        declare(shacl, EX['MidType'], 'CEL')
        declare(shacl, EX['SubType'], 'CEL')
        shacl.add_superclass(EX['MidType'], EX['BaseType'])
        shacl.add_superclass(EX['SubType'], EX['MidType'])
        # MidType changes the unit; SubType agrees with MidType, its nearest declaration
        assert shacl.find_unit_conflicts() == [(EX['MidType'], EX['hasTemperature'], 'CEL', 'KEL')]


@pytest.fixture
def generator(monkeypatch):
    """owl2instances' module state for a graph with two variables, one of them with EngineeringUnits."""
    g = Graph()
    for predicate in (OPCUA['hasEngineeringUnits'], EX['hasEURange']):
        g.add((predicate, RDFS.subPropertyOf, utils.UARDF['semanticBridgeReferenceType']))
    g.add((EX['temperature'], OPCUA['hasEngineeringUnits'], EX['units']))
    g.add((EX['units'], BASE['hasValue'], Literal(euinformation(KEL))))
    g.add((EX['temperature'], EX['hasEURange'], EX['range']))
    shacl = new_shacl()
    monkeypatch.setattr(owl2instances, 'g', g, raising=False)
    monkeypatch.setattr(owl2instances, 'shaclg', shacl, raising=False)
    monkeypatch.setattr(owl2instances, 'opcuans', OPCUA)
    monkeypatch.setattr(owl2instances, 'basens', BASE)
    monkeypatch.setattr(owl2instances, 'rdfutils', utils.RdfUtils(BASE, OPCUA), raising=False)
    monkeypatch.setattr(owl2instances, 'unit_codes', utils.UnitCodeReporter())
    monkeypatch.setattr(owl2instances, 'parse_properties', True, raising=False)
    return shacl


class TestGenerator:

    def test_engineering_units_are_no_sub_attribute(self, generator):
        assert owl2instances.is_engineering_units(EX['temperature'], EX['units'])
        assert not owl2instances.is_engineering_units(EX['temperature'], EX['range'])

    def test_the_rule_of_a_declaration(self, generator):
        property = declare(generator, EX['AlphaType'])
        owl2instances.add_unit_code_rule(EX['temperature'], property)
        assert generator.get_unit_code_of_property(property) == 'KEL'

    def variable_type(self, typeclass, unit_id=None, supertype=None):
        """A VariableType: its class, its type node, and EngineeringUnits with unit_id on the type node."""
        g = owl2instances.g
        typenode = EX[str(typeclass).rsplit('/', 1)[-1] + 'Node']
        g.add((typenode, utils.UARDF['definesType'], typeclass))
        if supertype is not None:
            g.add((typeclass, RDFS.subClassOf, supertype))
        if unit_id is not None:
            variable_with_units(g, typenode, euinformation(unit_id))
        return typeclass

    def test_a_declaration_without_unit_takes_its_variable_types(self, generator):
        variabletype = self.variable_type(EX['TemperatureType'], KEL)
        property = declare(generator, EX['AlphaType'])
        owl2instances.add_unit_code_rule(EX['bare'], property, variabletype)
        assert generator.get_unit_code_of_property(property) == 'KEL'

    def test_the_unit_of_a_supertype_of_its_variable_type(self, generator):
        base = self.variable_type(EX['BaseTemperatureType'], KEL)
        variabletype = self.variable_type(EX['TemperatureType'], supertype=base)
        property = declare(generator, EX['AlphaType'])
        owl2instances.add_unit_code_rule(EX['bare'], property, variabletype)
        assert generator.get_unit_code_of_property(property) == 'KEL'

    def test_its_own_unit_wins_over_its_variable_types(self, generator):
        variabletype = self.variable_type(EX['TemperatureType'], CEL)
        property = declare(generator, EX['AlphaType'])
        owl2instances.add_unit_code_rule(EX['temperature'], property, variabletype)
        assert generator.get_unit_code_of_property(property) == 'KEL'

    def test_no_unit_anywhere_gives_no_rule(self, generator):
        variabletype = self.variable_type(EX['TemperatureType'])
        property = declare(generator, EX['AlphaType'])
        owl2instances.add_unit_code_rule(EX['bare'], property, variabletype)
        assert generator.get_unit_code_of_property(property) is None

    def test_the_unit_of_an_instance(self, generator):
        attribute = {}
        owl2instances.set_instance_unit_code(attribute, EX['temperature'], 'urn:a', 'hasTemperature', 'CEL')
        assert attribute == {'unitCode': 'KEL'}
        attribute = {}
        owl2instances.set_instance_unit_code(attribute, EX['other'], 'urn:a', 'hasTemperature', 'CEL')
        assert attribute == {'unitCode': 'CEL'}
        attribute = {}
        owl2instances.set_instance_unit_code(attribute, EX['other'], 'urn:a', 'hasTemperature', None)
        assert attribute == {}

    def test_no_properties_gives_no_unit(self, generator, monkeypatch):
        monkeypatch.setattr(owl2instances, 'parse_properties', False)
        property = declare(generator, EX['AlphaType'])
        owl2instances.add_unit_code_rule(EX['temperature'], property)
        assert generator.get_unit_code_of_property(property) is None
        attribute = {}
        owl2instances.set_instance_unit_code(attribute, EX['temperature'], 'urn:a', 'hasTemperature', 'KEL')
        assert attribute == {}

    def test_a_subtype_with_another_unit_stops_the_build(self, generator, capsys):
        declare(generator, EX['BaseType'], 'KEL')
        declare(generator, EX['SubType'], 'CEL')
        generator.add_superclass(EX['SubType'], EX['BaseType'])
        with pytest.raises(SystemExit) as stopped:
            owl2instances.check_unit_redeclarations()
        assert stopped.value.code == 1
        error = capsys.readouterr().err
        for name in ('SubType', 'hasTemperature', 'KEL', 'CEL'):
            assert name in error

    def test_a_subtype_with_the_same_unit_passes(self, generator, capsys):
        declare(generator, EX['BaseType'], 'KEL')
        declare(generator, EX['SubType'], 'KEL')
        generator.add_superclass(EX['SubType'], EX['BaseType'])
        owl2instances.check_unit_redeclarations()
        assert capsys.readouterr().err == ''

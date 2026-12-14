import lib.configs as configs
import glob
import hashlib
import os
import re
#
# Copyright (c) 2022 Intel Corporation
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

from unittest.mock import MagicMock, patch
import lib.sparql_to_sql
import lib.utils
from munch import Munch
from rdflib import term
import pytest
from rdflib import Variable


hasObjectURI = term.URIRef("https://uri.etsi.org/ngsi-ld/hasObject")
stateURI = term.URIRef("https://industry-fusion.com/types/v0.9/state")
hasFilterURI = term.URIRef("https://industry-fusion.com/types/v0.9/hasFilter")
hasValueURI = term.URIRef("https://uri.etsi.org/ngsi-ld/hasValue")
target_class = term.URIRef("https://industry-fusion.com/types/v0.9/cutter")
target_class_filter = term.URIRef("https://industry-fusion.com/types/v0.9/filter")
cutter = term.URIRef("cutter")


@patch('lib.sparql_to_sql.translate')
def test_translate_query(mock_translate):
    query = MagicMock()
    algebra = MagicMock()
    algebra.name = 'SelectQuery'
    query.algebra = algebra
    algebra['target_sql'] = 'target_sql'
    target_class = 'class'
    result = lib.sparql_to_sql.translate_query(query, target_class, 'query')
    assert result['classes'] == {'this': target_class}
    assert mock_translate.called


@patch('lib.sparql_to_sql.translate_function')
def test_translate(mock_translate_function):
    elem = MagicMock()
    elem.name = 'test'
    ctx = MagicMock()
    with pytest.raises(lib.sparql_to_sql.utils.WrongSparqlStructure):
        lib.sparql_to_sql.translate(ctx, elem)

    elem.name = 'Function'
    lib.sparql_to_sql.translate(ctx, elem)
    assert mock_translate_function.called


def test_translate_function(monkeypatch):
    def create_varname(var):
        return var.toPython()[1:]
    hash = {
        'bounds': {
            'var': 'vartest'
        },
        'entity_variables': {},
        'property_variables': {},
        'time_variables': {}
    }
    monkeypatch.setattr(lib.sparql_to_sql.utils, "create_varname", create_varname)

    ctx = MagicMock()
    ctx.__getitem__.side_effect = hash.__getitem__
    function = MagicMock()
    function.iri = term.URIRef('http://www.w3.org/2001/XMLSchema#float')
    function.expr = [term.Variable('var')]
    result = lib.sparql_to_sql.translate_function(ctx, function)
    assert result == 'SQL_DIALECT_CAST(SQL_DIALECT_NUMBER{SQL_DIALECT_STRIP_LITERAL{vartest}} as FLOAT)'
    function = MagicMock()
    function.iri = term.URIRef('https://industry-fusion.com/aggregators/v0.9/test')
    function.expr = [term.Variable('var')]
    result = lib.sparql_to_sql.translate_function(ctx, function)
    assert result == 'test(vartest)'
    function = MagicMock()
    function.iri = term.URIRef('https://industry-fusion.com/functions/v0.9/test')
    function.expr = [term.Variable('var')]
    result = lib.sparql_to_sql.translate_function(ctx, function)
    assert result == 'test(vartest)'


@patch('lib.sparql_to_sql.translate')
def test_translate_builtin_if(mock_translate, monkeypatch):
    ctx = MagicMock()
    mock_translate.side_effect = ["condition", "<arg2>", "<arg3>"]
    builtin_if = MagicMock()
    result = lib.sparql_to_sql.translate_builtin_if(ctx, builtin_if)
    assert result == "CASE WHEN condition THEN <arg2> ELSE <arg3> END"
    assert mock_translate.called


@patch('lib.sparql_to_sql.bgp_translation_utils.process_ngsild_spo')
@patch('lib.sparql_to_sql.bgp_translation_utils.process_rdf_spo')
@patch('lib.sparql_to_sql.bgp_translation_utils.sort_triples')
@patch('lib.sparql_to_sql.bgp_translation_utils.create_ngsild_mappings')
def test_translate_BGP(mock_create_ngsild_mappings, mock_sort_triples, mock_process_rdf_spo, mock_process_ngsild_spo):
    ctx = MagicMock()
    bgp = MagicMock()
    bgp.name = 'BGP'
    hash = {
        'add_triples': [],
        'bounds': {},
        'tables': {'tables': 'tables'},
        'properties': {},
        'relationships': {},
        'entity_variables': {},
        'property_variables': {},
        'time_variables': {}
    }
    bgp.triples = []
    ctx.__getitem__.side_effect = hash.__getitem__
    ctx.get.side_effect = hash.get

    lib.sparql_to_sql.translate_BGP(ctx, bgp)
    assert not mock_create_ngsild_mappings.called

    mock_create_ngsild_mappings.return_value = ({}, {}, {})
    bgp.triples = [(term.Variable('this'), term.URIRef('hasValue'), term.Literal('test'))]
    mock_sort_triples.return_value = bgp.triples
    lib.sparql_to_sql.translate_BGP(ctx, bgp)
    assert mock_sort_triples.called
    assert mock_process_rdf_spo.called
    assert mock_create_ngsild_mappings.called
    assert not mock_process_ngsild_spo.called


@patch('lib.sparql_to_sql.translate')
def test_translate_relational_expression(monkeypatch):
    def create_varname(var):
        return var.toPython()[1:]
    hash = {
        'bounds': {
            'var': 'vartest'
        },
        'entity_variables': {},
        'property_variables': {},
        'time_variables': {}
    }
    monkeypatch.setattr(lib.sparql_to_sql.utils, "create_varname", create_varname)

    ctx = MagicMock()
    ctx.__getitem__.side_effect = hash.__getitem__
    elem = MagicMock()
    elem.other = term.URIRef('testuri')
    elem.expr = term.Literal('literal')
    elem.op = '<='
    result = lib.sparql_to_sql.translate_relational_expression(ctx, elem)
    assert result == "'\"literal\"' <= '<testuri>'"


@patch('lib.sparql_to_sql.translate')
def test_translate_left_join(mock_translate):

    hash1 = {
        'target_sql': 'target_sql1',
        'where': 'where1'
    }
    hash2 = {
        'target_sql': 'target_sql2',
        'where': 'where2'
    }
    ctx = MagicMock()
    join = Munch()
    join['target_sql'] = ''
    join.p1 = hash1
    join.p2 = hash2
    lib.sparql_to_sql.translate_left_join(ctx, join)
    assert join['target_sql'] == ' target_sql1 LEFT JOIN target_sql2 ON where2'
    assert join['where'] == 'where1'
    assert mock_translate.call_count == 2
    hash2 = {
        'target_sql': '',
        'where': 'where2'
    }
    join.p2 = hash2
    lib.sparql_to_sql.translate_left_join(ctx, join)
    assert join['target_sql'] == 'target_sql1'
    assert join['where'] == '((where1 and where2) or where1)'
    assert mock_translate.call_count == 4


@patch('lib.sparql_to_sql.translate')
def test_translate_join(mock_translate):

    hash1 = {
        'target_sql': 'target_sql1',
        'where': 'where1'
    }
    hash2 = {
        'target_sql': 'target_sql2',
        'where': 'where2'
    }
    ctx = MagicMock()
    join = Munch()
    join['target_sql'] = ''
    join.p1 = hash1
    join.p2 = hash2
    lib.sparql_to_sql.translate_join(ctx, join)
    assert join['target_sql'] == ' target_sql1 JOIN target_sql2 ON where2'
    assert join['where'] == 'where1'
    assert mock_translate.call_count == 2
    hash2 = {
        'target_sql': '',
        'where': 'where2'
    }
    join.p2 = hash2
    lib.sparql_to_sql.translate_join(ctx, join)
    # the right side only adds conditions: the left side's tables stay
    assert join['target_sql'] == 'target_sql1'
    assert join['where'] == '(where1 and where2)'
    assert mock_translate.call_count == 4


def test_remap_join_constraint_to_where():

    node = {
        'where': 'where',
        'target_sql': 'target_sql'
    }
    lib.sparql_to_sql.remap_join_constraint_to_where(node)
    assert node == {'where': 'where', 'target_sql': 'target_sql'}

    node = {
        'where': 'A = B',
        'target_sql': 'A.subject = s and A.predicate = p and A.object = o'
    }
    lib.sparql_to_sql.remap_join_constraint_to_where(node)
    assert node['where'] == 'A = B and A.subject = s and A.object = o'
    assert node['target_sql'] == ' A.predicate = p '
    node = {
        'where': '',
        'target_sql': 'A.subject = s and A.predicate = p and A.object = o'
    }
    lib.sparql_to_sql.remap_join_constraint_to_where(node)
    assert node['where'] == 'A.subject = s and A.object = o'
    assert node['target_sql'] == ' A.predicate = p '


@patch('lib.sparql_to_sql.utils.create_varname')
def test_wrap_sql_projection(mock_create_varname):
    ctx = {
        'bounds': {
            'var': 'bound'
        },
        'target_modifiers': [],
        'PV': ['varx']
    }
    node = {
        'where': 'where',
        'target_sql': 'target_sql'
    }
    mock_create_varname.return_value = 'var'
    lib.sparql_to_sql.wrap_sql_projection(ctx, node)
    assert node == {'where': 'where', 'target_sql': 'SELECT bound AS `var`  FROM target_sql WHERE where'}


@patch('lib.sparql_to_sql.translateQuery')
@patch('lib.sparql_to_sql.parseQuery')
@patch('lib.sparql_to_sql.translate_query')
@patch('lib.sparql_to_sql.Graph')
def test_translate_sparql(mock_graph, mock_translate_query, mock_parseQuery, mock_translateQuery,
                          monkeypatch):

    g = MagicMock()
    monkeypatch.setattr(lib.sparql_to_sql, "g", g)
    shaclfile = MagicMock()
    knowledgefile = MagicMock()
    sparql_query = ''
    target_class = 'class'
    ctx = {
        'target_sql': 'target_sql',
        'sql_tables': 'sql_tables'
    }
    mock_translate_query.return_value = ctx
    row1 = Munch()
    row2 = Munch()
    row1.property = term.URIRef('property')
    row1.relationship = term.URIRef('relationship')
    row1.kind = term.URIRef('kind')
    row2.property = term.URIRef('property2')
    row2.relationship = term.URIRef('relationship2')
    row2.kind = term.URIRef('kind')
    g.query = MagicMock(side_effect=[[row1], [row2]])
    relationships = {
        "https://industry-fusion.com/types/v0.9/hasFilter": True
    }
    properties = {
        "https://industry-fusion.com/types/v0.9/state": True
    }
    monkeypatch.setattr(lib.sparql_to_sql, "properties", properties)
    monkeypatch.setattr(lib.sparql_to_sql, "relationships", relationships)
    result = lib.sparql_to_sql.translate_sparql(shaclfile, knowledgefile, sparql_query, target_class, g)
    assert result == ('target_sql', 'sql_tables')
    assert mock_translate_query.called
    assert mock_translateQuery.called
    assert mock_parseQuery.called


@patch('lib.sparql_to_sql.translate')
def test_translate_filter(mock_translate):
    filter = Munch()
    p = {
        'where': 'where',
        'target_sql': 'target_sql'
    }
    p['where'] = 'where'
    filter.p = p
    filter.expr = 'expr'
    ctx = MagicMock()
    mock_translate.return_value = 'wherex'
    lib.sparql_to_sql.translate_filter(ctx, filter)
    assert mock_translate.called
    assert filter['where'] == 'wherex and where'


@patch('lib.sparql_to_sql.translate')
@patch('lib.sparql_to_sql.bgp_translation_utils')
def test_translate_aggregate_join(mock_translation_utils, mock_translate):
    ctx = MagicMock()
    elem = Munch()
    p = {
        'target_sql': 'target_sql',
        'where': 'where'
    }
    elem.p = p
    lib.sparql_to_sql.translate_aggregate_join(ctx, elem)
    assert mock_translate.called
    # the FROM and the WHERE, which holds a FILTER (NOT) EXISTS subquery (#1267)
    calls = mock_translation_utils.replace_attributes_table_expression.call_args_list
    assert [call.args[0] for call in calls] == ['target_sql', 'where']
    assert elem['where'] == mock_translation_utils.replace_attributes_table_expression.return_value


def test_get_attribute_column_value(monkeypatch):
    ctx = {
        'bounds': {'var': 'TABLE.`id`'},
        'PV': ['var'],
        'property_variables': {term.Variable('y'): False},
        'tables': {},
        'properties': {
            "https://industry-fusion.com/types/v0.9/state": True
        },
        'relationships': {
            "https://industry-fusion.com/types/v0.9/hasFilter": True
        }
    }
    node = {
        'template': [
            (term.Variable("var"), term.URIRef("https://industry-fusion.com/types/v0.9/state"), term.BNode("x")),
            (term.BNode("x"), term.URIRef("https://uri.etsi.org/ngsi-ld/hasValue"), term.Variable("y"))
        ]
    }
    result = lib.sparql_to_sql.get_attribute_columns(ctx, node)
    assert result[0][0] == term.Variable('var')
    assert result[0][1] == 'https://industry-fusion.com/types/v0.9/state'
    assert result[0][2] == 'https://uri.etsi.org/ngsi-ld/Property'
    assert result[0][3] == term.Variable('y')
    assert result[0][4] == '@value'


def test_get_attribute_column_iri(monkeypatch):
    ctx = {
        'bounds': {'var': 'TABLE.`id`'},
        'PV': ['var'],
        'property_variables': {term.Variable('y'): True},
        'tables': {},
        'properties': {
            "https://industry-fusion.com/types/v0.9/state": True
        },
        'relationships': {
            "https://industry-fusion.com/types/v0.9/hasFilter": True
        }
    }
    node = {
        'template': [
            (term.Variable("var"), term.URIRef("https://industry-fusion.com/types/v0.9/state"), term.BNode("x")),
            (term.BNode("x"), term.URIRef("https://uri.etsi.org/ngsi-ld/hasValue"), term.Variable("y"))
        ]
    }
    result = lib.sparql_to_sql.get_attribute_columns(ctx, node)
    assert result[0][0] == term.Variable('var')
    assert result[0][1] == 'https://industry-fusion.com/types/v0.9/state'
    assert result[0][2] == 'https://uri.etsi.org/ngsi-ld/Property'
    assert result[0][3] == term.Variable('y')
    assert result[0][4] == '@id'


@patch('lib.sparql_to_sql.get_bound_trim_string')
@patch('lib.sparql_to_sql.get_attribute_columns')
def test_wrap_sql_construct(attribute_column_mock, get_bound_trim_string_mock):
    attribute_column_mock.return_value = [(term.Variable("var"), 'name', 'type', 'value', 'nodetype')]
    get_bound_trim_string_mock.return_value = 'bound_trim_string'
    ctx = {
        'bounds': {'var': 'TABLE.`id`'},
        'PV': ['var'],
        'property_variables': {term.Variable('y')},
        'tables': {}
    }
    node = {
        'target_sql': 'target_sql',
        'where': 'where'
    }
    lib.sparql_to_sql.wrap_sql_construct(ctx, node)
    assert node['target_sql'] == "SQL_DIALECT_INSERT_ATTRIBUTES\
\nSELECT DISTINCT TABLE.`id` || SQL_DIALECT_ATTRIBUTE_ID{name} as id,\
\nCAST(NULL as STRING) as parentId,\
\nTABLE.`id` as entityId,\
\n'name' as name,\
\n'nodetype' as nodeType,\
\nCAST(NULL as STRING) as valueType,\
\n'type' as `type`,\
\nbound_trim_string as `attributeValue`,\
\n'@none' as `datasetId`,\
\nCAST(NULL as STRING) as unitCode,\
\nCAST(NULL as STRING) as lang,\
\nfalse as `deleted`,\
\nfalse as `synched`\
\n,SQL_DIALECT_SQLITE_TIMESTAMP\
\nFROM target_sql WHERE where"


@patch('lib.sparql_to_sql.translate')
@patch('lib.sparql_to_sql.wrap_sql_construct')
@patch('lib.sparql_to_sql.bgp_translation_utils.merge_vartypes')
@patch('lib.sparql_to_sql.bgp_translation_utils.create_ngsild_mappings')
def test_translate_construct_query(create_ngsild_mappings_mock, merge_vartypes_mock,
                                   wrap_sql_construct_mock, translate_mock):
    ctx = {}
    query = MagicMock()
    query.p = {
        'target_sql': 'target_sql',
        'where': 'where'
    }
    d = {}
    query.__setitem__.side_effect = d.__setitem__
    create_ngsild_mappings_mock.return_value = ({}, {}, {})
    lib.sparql_to_sql.translate_construct_query(ctx, query)
    assert d['where'] == 'where'
    assert d['target_sql'] == 'target_sql'


def test_merge_bgp_context():
    bgp_context = [
        {
            'statement': 'statement',
            'join_condition': 'join_condition',
        },
        {
            'statement': 'statement2',
            'join_condition': 'join_condition2',
        }
    ]
    expression, where = lib.sparql_to_sql.merge_bgp_context(bgp_context, True)
    assert where == 'join_condition'
    assert expression == 'statement JOIN statement2 ON join_condition2'


@patch('lib.utils.unwrap_variables')
def test_translate_additive_expression(mock_unwrap_variables):
    """Values are read as numbers, a numeric constant is a DOUBLE, a division by zero is NULL (#1209)."""
    ctx = {'time_variables': {}, 'property_variables': {term.Variable('var1'): False, term.Variable('var2'): False},
           'bounds': {'var1': 'var1_value', 'var2': 'var2_value'}}
    elem = MagicMock()
    elem.expr = term.Variable('var1')
    elem.op = ['+', '/']
    elem.other = [term.Variable('var2'), term.Literal(2)]
    mock_unwrap_variables.side_effect = lambda ctx, variable: ctx['bounds'][variable.toPython()[1:]]

    result = lib.sparql_to_sql.translate_additive_expression(ctx, elem)
    assert result == ("((SQL_DIALECT_NUMBER{var1_value} + SQL_DIALECT_NUMBER{var2_value}) "
                      "/ NULLIF(CAST(2 AS DOUBLE), 0))")
    assert mock_unwrap_variables.call_count == 2


@patch('lib.utils.set_is_aggregate_var')
@patch('lib.sparql_to_sql.translate')
@patch('lib.utils.create_varname')
def test_process_aggregate(mock_create_varname, mock_translate, mock_set_is_aggregate_var):
    ctx = {
        'bounds': {'var': 'resolved_var'},
        'time_variables': {},
    }
    elem = MagicMock()
    elem.distinct = 'DISTINCT'
    elem.vars = term.Variable('var')

    # Mocking utility functions
    mock_create_varname.return_value = 'var'
    mock_translate.return_value = 'translated_var'

    # Run the function
    result_expression, result_distinct = lib.sparql_to_sql.process_aggregate(ctx, elem)

    # Asserting the results
    assert result_expression == 'translated_var'
    assert result_distinct == 'DISTINCT'
    assert mock_translate.called
    assert mock_set_is_aggregate_var.call_count == 2


# Tests for get_bound_trim_string function
def test_get_bound_trim_string_property_variable():
    ctx = {
        'bounds': {'foo': 'bar'},
        'property_variables': {Variable('foo'): True},
        'time_variables': {},
        'query': 'SELECT ?foo WHERE { ... }'
    }
    result = lib.sparql_to_sql.get_bound_trim_string(ctx, Variable('foo'))
    assert result == "SQL_DIALECT_STRIP_IRI{bar}"


def test_get_bound_trim_string_property_variable_false():
    ctx = {
        'bounds': {'foo': 'bar'},
        'property_variables': {Variable('foo'): False},
        'time_variables': {},
        'query': 'SELECT ?foo WHERE { ... }'
    }
    result = lib.sparql_to_sql.get_bound_trim_string(ctx, Variable('foo'))
    assert result == "SQL_DIALECT_STRIP_LITERAL{bar}"


def test_get_bound_trim_string_time_variable():
    ctx = {
        'bounds': {'foo': 'bar'},
        'property_variables': {},
        'time_variables': {Variable('foo'): True},
        'query': 'SELECT ?foo WHERE { ... }'
    }
    result = lib.sparql_to_sql.get_bound_trim_string(ctx, Variable('foo'))
    assert result == "SQL_DIALECT_STRIP_LITERAL{bar}"


def test_get_bound_trim_string_complex_variable_name():
    """Test with more complex variable names"""
    ctx = {
        'bounds': {'entityId': 'urn:ngsi-ld:Entity:123'},
        'property_variables': {Variable('entityId'): True},
        'time_variables': {},
        'query': 'SELECT ?entityId WHERE { ... }'
    }
    result = lib.sparql_to_sql.get_bound_trim_string(ctx, Variable('entityId'))
    assert result == "SQL_DIALECT_STRIP_IRI{urn:ngsi-ld:Entity:123}"


def test_get_bound_trim_string_literal_value():
    """Test with literal value in bounds"""
    ctx = {
        'bounds': {'value': '"42"^^xsd:int'},
        'property_variables': {Variable('value'): False},
        'time_variables': {},
        'query': 'SELECT ?value WHERE { ... }'
    }
    result = lib.sparql_to_sql.get_bound_trim_string(ctx, Variable('value'))
    assert result == 'SQL_DIALECT_STRIP_LITERAL{"42"^^xsd:int}'


def test_get_bound_trim_string_time_variable_with_timestamp():
    """Test time variable with actual timestamp value"""
    ctx = {
        'bounds': {'timestamp': '2023-07-25T10:30:00Z'},
        'property_variables': {},
        'time_variables': {Variable('timestamp'): True},
        'query': 'SELECT ?timestamp WHERE { ... }'
    }
    result = lib.sparql_to_sql.get_bound_trim_string(ctx, Variable('timestamp'))
    assert result == "SQL_DIALECT_STRIP_LITERAL{2023-07-25T10:30:00Z}"


@pytest.mark.parametrize('sqlite', [True, False])
def test_get_bound_trim_string_time_variable_reaches_sql(sqlite):
    """The strip of a time is a macro both dialects resolve: no placeholder is left in the SQL (gh-1205)."""
    ctx = {
        'bounds': {'timestamp': '`T`.`observedAt`'},
        'property_variables': {},
        'time_variables': {Variable('timestamp'): True},
        'query': 'SELECT ?timestamp WHERE { ... }'
    }
    result = lib.sparql_to_sql.get_bound_trim_string(ctx, Variable('timestamp'))
    sql = lib.utils.process_sql_dialect(result, sqlite)
    assert 'SQL_DIAL' not in sql
    assert '`T`.`observedAt`' in sql


def test_every_sql_dialect_macro_is_one_the_resolver_knows():
    """A macro name the compiler writes but utils.process_sql_dialect does not
    resolve would reach the SQL as it is, e.g. a misspelt one (gh-1205)."""
    root = os.path.join(os.path.dirname(__file__), '..')
    sources = glob.glob(os.path.join(root, 'lib', '*.py')) + glob.glob(os.path.join(root, '*.py'))
    with open(os.path.join(root, 'lib', 'utils.py')) as handle:
        known = set(re.findall(r'SQL_DIAL[A-Z_]*', handle.read()))
    used = {}
    for source in sources:
        with open(source) as handle:
            for name in re.findall(r'SQL_DIAL[A-Z_]*', handle.read()):
                used.setdefault(name, os.path.relpath(source, root))
    assert used
    assert {name: where for name, where in used.items() if name not in known} == {}


def test_get_bound_trim_string_variable_in_both_collections():
    """Test when variable exists in both property_variables and time_variables (property takes precedence)"""
    ctx = {
        'bounds': {'foo': 'bar'},
        'property_variables': {Variable('foo'): True},
        'time_variables': {Variable('foo'): True},
        'query': 'SELECT ?foo WHERE { ... }'
    }
    result = lib.sparql_to_sql.get_bound_trim_string(ctx, Variable('foo'))
    # Property variables should take precedence
    assert result == "SQL_DIALECT_STRIP_IRI{bar}"


# The job sets no state TTL, so nothing expires and no join needs a STATE_TTL
# pin: the knowledge in `rdf`, written once, stays in the join state for the
# life of the job like everything else.
@patch('lib.sparql_to_sql.utils.create_varname')
def test_wrap_sql_projection_emits_no_state_ttl_hint(mock_create_varname):
    for modifiers, head in (([], 'SELECT bound'), (['Distinct'], 'SELECT DISTINCT bound')):
        ctx = {
            'bounds': {
                'var': 'bound'
            },
            'target_modifiers': modifiers,
            'PV': ['varx']
        }
        node = {
            'where': '',
            'target_sql': 'entities_view AS A JOIN rdf AS KNOWTABLE ON KNOWTABLE.subject = A.id'
        }
        mock_create_varname.return_value = 'var'
        lib.sparql_to_sql.wrap_sql_projection(ctx, node)
        assert 'STATE_TTL' not in node['target_sql']
        assert node['target_sql'].startswith(head), node['target_sql'][:60]


@patch('lib.sparql_to_sql.get_bound_trim_string')
@patch('lib.sparql_to_sql.get_attribute_columns')
def test_wrap_sql_construct_emits_no_state_ttl_hint(attribute_column_mock, get_bound_trim_string_mock):
    ctx = {
        'bounds': {
            'varx': 'bound'
        },
        'property_variables': {},
        'target_modifiers': [],
        'PV': ['varx']
    }
    node = {
        'where': '',
        'target_sql': 'entities_view AS A JOIN rdf AS RULETABLE ON RULETABLE.subject = A.id'
    }
    attribute_column_mock.return_value = [(Variable('varx'), 'name', 'type', Variable('varx'), '@id')]
    get_bound_trim_string_mock.return_value = 'bound'
    lib.sparql_to_sql.wrap_sql_construct(ctx, node)
    assert 'STATE_TTL' not in node['target_sql']
    assert 'SELECT DISTINCT ' in node['target_sql']


def test_attribute_id_matches_what_the_bridge_writes():
    """A rule must name an attribute exactly as debeziumBridge.js does.

    The bridge hashes everything after the urn prefix --
    sha256("<name>\\<datasetId>") truncated to kafkaBridge.hashlength -- and
    attributes_view partitions on (id, datasetId). Two spellings therefore land
    as two rows, and a [1,1] property is reported as "Found 2" for a value that
    exists once. Measured on a live cluster: the rule wrote
    urn:cartridge:1\\<full IRI>, the bridge wrote
    urn:cartridge:1\\6fb7b362d0a8eebcf7344a43, and isUsedUntil was counted twice.

    The expected value here is computed the way the bridge computes it rather
    than copied, so changing kafkaBridge.hashlength without recompiling the KMS
    shows up as a failure instead of as a duplicate attribute.
    """
    name = 'https://industryfusion.github.io/contexts/example/v0/base_entities/isUsedUntil'
    expected = hashlib.sha256(f'{name}\\@none'.encode()).hexdigest()[:configs.attribute_hash_length]
    assert lib.utils.attribute_id_suffix(name) == f'\\{expected}'
    # The one observed on the cluster, so the algorithm is pinned to reality
    # and not merely to itself.
    assert lib.utils.attribute_id_suffix(name) == '\\6fb7b362d0a8eebcf7344a43'


def test_attribute_id_keeps_the_parts_for_sqlite():
    """The oracle loads its attributes from create_ngsild_models, which writes
    the parts verbatim, so the sqlite spelling must stay unhashed -- matching
    its own loader rather than the bridge's."""
    name = 'https://industryfusion.github.io/contexts/example/v0/base_entities/isUsedUntil'
    assert lib.utils.attribute_id_suffix(name, sqlite=True) == f'\\{name}\\@none'

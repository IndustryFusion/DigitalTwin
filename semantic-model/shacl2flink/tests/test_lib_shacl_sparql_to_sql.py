#
# Copyright (c) 2023 Intel Corporation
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
import importlib
import lib.shacl_sparql_to_sql
import lib.utils
from munch import Munch


@patch('lib.shacl_sparql_to_sql.translate_sparql')
@patch('lib.shacl_sparql_to_sql.add_variables_to_message')
@patch('lib.shacl_sparql_to_sql.utils')
def test_translate(mock_utils, mock_add_variables_to_message, mock_translate_sparql,
                   monkeypatch):
    def mock_add_variables_to_message(message, terms=(), sqlite=True):
        return message
    # The graph comes from utils.load_graph (utils is mocked here).
    g = MagicMock()
    mock_utils.load_graph.return_value = g

    def mock_strip_class(klass):
        return klass

    monkeypatch.setattr(lib.shacl_sparql_to_sql, "add_variables_to_message", mock_add_variables_to_message)
    monkeypatch.setattr(mock_utils, "strip_class", mock_strip_class)
    monkeypatch.setattr(mock_utils, "class_to_obj_name", mock_strip_class)
    monkeypatch.setattr(mock_utils, "camelcase_to_snake_case", mock_strip_class)
    monkeypatch.setattr(mock_utils, "transitive_closure", mock_strip_class)
    monkeypatch.setattr(mock_utils, "in_stable_order", lib.utils.in_stable_order)

    message = MagicMock()
    message.toPython.return_value = 'message'
    select = MagicMock()
    select.toPython.return_value = 'select'
    nodeshape = MagicMock()
    nodeshape.toPython.return_value = 'nodeshape'
    targetclass = MagicMock()
    targetclass.toPython.return_value = 'targetclass'
    severitylabel = MagicMock()
    severitylabel.toPython.return_value = 'severitylabel'
    mock_translate_sparql.return_value = ([], [])
    subclass = MagicMock()
    subclass.toPython.return_value = 'subclass'
    g.query.return_value = [Munch()]
    g.query.return_value[0].message = message
    g.query.return_value[0].select = select
    g.query.return_value[0].nodeshape = nodeshape
    g.query.return_value[0].targetclass = targetclass
    g.query.return_value[0].subjectsof = None
    g.query.return_value[0].severitylabel = severitylabel
    g.query.return_value[0].subclass = subclass
    prefixes = {"sh": "http://example.com/sh", "base": "http://example.com/base"}
    mock_utils.process_sql_dialect.return_value = 'adapted_sql_dialect'
    sqlite, (statementsets, tables, views) = \
        lib.shacl_sparql_to_sql.translate('kms/shacl.ttl',
                                          'kms/knowledge.ttl', prefixes)
    assert tables == ['alerts-bulk', 'rdf']
    assert views == []
    assert len(statementsets) == 1
    lower_sqlite = sqlite.lower()
    assert lower_sqlite.count('select') == 3


def test_add_variables_to_message():
    """An attribute value as it is, a term which BIND computed as its lexical form."""
    # reloaded: other tests leave the function replaced
    add_variables_to_message = importlib.reload(lib.shacl_sparql_to_sql).add_variables_to_message
    sql = add_variables_to_message('v={?v} t={?text}!', {'text'}, True)
    assert sql.startswith("v=' || IFNULL(`v`, 'NULL') || ' t=' || IFNULL(")
    assert 'SQL_DIALECT' not in sql and '`text`' in sql
    flink = add_variables_to_message('t={$text}', {'text'}, False)
    assert flink.startswith("t=' || IFNULL(COALESCE(REGEXP_EXTRACT(CAST(`text` as STRING)")
    assert flink.endswith(", 'NULL') || '")
    assert add_variables_to_message('{?v}') == "' || IFNULL(`v`, 'NULL') || '"

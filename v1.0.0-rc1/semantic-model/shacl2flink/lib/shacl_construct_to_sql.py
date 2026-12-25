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

from rdflib import Graph, RDFS
from rdflib.namespace import SH
import owlrl
import os
from urllib.parse import urlparse
import re
import ruamel.yaml


import lib.configs as configs
import lib.utils as utils
import lib.horizon as horizon
from lib.query_check import problem_of
from lib.sparql_nodes import sparql_get_all_rule_nodes
from lib.sparql_to_sql import translate_sparql

yaml = ruamel.yaml.YAML()
alerts_bulk_table = configs.alerts_bulk_table_name
alerts_bulk_table_object = configs.alerts_bulk_table_object_name
attributes_insert_table_obj_name = configs.attributes_insert_table_obj_name
sql_check_sparql_base = """
            INSERT {% if sqlite %}OR REPlACE{% endif %} INTO {{alerts_bulk_table}}
            SELECT
            this_left AS resource,
                'SPARQLConstraintComponent({{nodeshape}})' AS event,
                'Development' AS environment,
                {% if sqlite %}
                '[SHACL Validator]' AS service,
                {% else %}
                ARRAY ['SHACL Validator'] AS service,
                {% endif %}
                CASE WHEN this IS NOT NULL
                    THEN '{{severity}}'
                    ELSE 'ok' END AS severity,
                'customer'  customer,
                CASE WHEN this IS NOT NULL
                THEN '{{message}}'
                ELSE 'All ok' END  as `text`
                {%- if sqlite %}
                ,CURRENT_TIMESTAMP
                {%- endif %}

            FROM (SELECT A.this as this_left, B.this as this, * FROM (SELECT id as this) as A LEFT JOIN ({{sql_expression}}) as B ON A.this = B.this)
"""  # noqa E501


def strip_class(klass):
    """Get class postfix of IRI

    For instance: "http://example.com/class" => "class"
    Args:
        klass (String): IRI

    Returns:
        string: class
    """
    a = urlparse(klass)
    return os.path.basename(a.path)


def add_variables_to_message(message):
    """Replace ?vars or $vars with SQL term

    For instance: "value is {?value}!" => "value is " || IFNULL(`value`, 'NULL') || '!'
    Args:
        message (string): string with {?var} or {$var} definition

    Returns:
        string: Adapted string
    """
    return re.sub(r"\{([\?\$])(\w*)\}", r"' || IFNULL(`\2`, 'NULL') || '", message)


def needs_closure(g):
    """Whether the rule query needs the RDFS closure of `g`.

    The closure only feeds the rule query. Without an sh:rule triple it cannot
    produce one -- RDFS derives sh:rule triples only through
    rdfs:subPropertyOf sh:rule -- so the query finds nothing either way, and
    on a large knowledge the closure costs minutes.
    """
    return (None, SH.rule, None) in g or (None, RDFS.subPropertyOf, SH.rule) in g


def translate(shaclfile, knowledgefile, shapes=None, only=None, compiled=None):
    """
    Translate shacl properties into SQL constraints.

    Parameters:
        shaclname: filename of SHACL file
        knowledgename: filename of knowledge file
        shapes: optional, the shapes of shaclfile with the triples of the
            knowledge added, as this builds them: then they are not parsed and
            copied again. Only read; a package
            with rules is closed on a graph of its own.
        only: the shapes (utils.shape_key) to compile, the shapes the ladder falls back for; None: every shape
        compiled: optional, a dict the number of compiled queries per shape is added to

    Returns:
        sql-statement-list: list of plain SQL objects
        (statementset, tables, views): statementset in yaml format

    """
    if shapes is not None and not needs_closure(shapes):
        g = shapes
    else:
        # The knowledge may come parsed: create_sql_checks_from_shacl reads it
        # once for this and the other translation (8 s for a 12 MB file). It is
        # only read here; g gets a copy of its triples.
        g = Graph()
        g.parse(shaclfile)
        if isinstance(knowledgefile, (str, os.PathLike)):
            h = Graph()
            h.parse(knowledgefile)
        else:
            h = knowledgefile
        g += h
        if needs_closure(g):
            owlrl.RDFSClosure.RDFS_Semantics(g, axioms=True, daxioms=False, rdfs=True).closure()
    tables_all = []
    views = []
    statementsets = []
    sqlite = ''
    # Get all NGSI-LD Relationship
    qres = g.query(sparql_get_all_rule_nodes)
    problems = []

    for row in qres:
        shape = utils.shape_key(g, row.nodeshape)
        if only is not None and shape not in only:
            continue
        target_class = row.targetclass
        construct = row.construct.toPython() if row.construct else None
        try:
            sql_expression, tables = translate_sparql(shaclfile, knowledgefile, construct, target_class, g,
                                                      horizon.of_rule(g, getattr(row, 'rule', None), row.nodeshape))

            sql_command_yaml = utils.process_sql_dialect(sql_expression, False)
            sql_command_sqlite = utils.process_sql_dialect(sql_expression, True)
        except Exception as error:              # noqa: BLE001
            problems.append(problem_of(error, row.nodeshape, target_class, 'sh:construct', '', construct,
                                       [shaclfile]))
            continue

        sql_command_sqlite += ";"
        sql_command_yaml += ";"
        sql_command_sqlite = '\n' + sql_command_sqlite
        sqlite += sql_command_sqlite
        statementsets.append(sql_command_yaml)
        if compiled is not None:
            compiled[shape] = compiled.get(shape, 0) + 1
        tables_all += map(utils.snake_case_to_kebab_case, tables)

    if problems:
        raise utils.UnsupportedQueries(problems)
    views = []
    tables = list(set(tables_all))
    for table in tables:
        if table != configs.rdf_table_obj_name:
            views.append(f'{table}-view')
    tables.append(alerts_bulk_table_object)
    tables.append(configs.rdf_table_name)
    tables.append(configs.attributes_table_obj_name)
    tables.append(attributes_insert_table_obj_name)
    return sqlite, (statementsets, tables, views)

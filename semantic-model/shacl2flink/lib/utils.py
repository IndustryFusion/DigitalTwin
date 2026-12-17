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

import io
import json
import os
import hashlib
import re
import rdflib
import ruamel.yaml
from urllib.parse import urlparse
from enum import Enum
from rdflib import Graph, RDFS, RDF, OWL, XSD, Literal, SH, Namespace, BNode
from rdflib.collection import Collection
from collections import deque
from lib.configs import constraint_table_name, constraint_trigger_table_name, constraint_combination_table_name
from lib.configs import attribute_hash_length
from lib.jsonld_numbers import read_jsonld
import lib.configs as configs
import lib.horizon as horizon

NGSILD = Namespace('https://uri.etsi.org/ngsi-ld/')
commonyamlfile = '../../../helm/common.yaml'


class WrongSparqlStructure(Exception):
    pass


class SparqlValidationFailed(Exception):
    pass


class UnsupportedQueries(Exception):
    """
    SPARQL expressions that cannot be compiled, all of them, each with the
    shape it belongs to (lib/query_check.py says what a problem holds).
    """

    def __init__(self, problems):
        self.problems = problems
        super().__init__(f'{len(problems)} SPARQL expression(s) cannot be compiled')


# What an attribute's value is when no shape says sh:nodeKind, or the predicate
# is a variable: only the instance itself knows (attributes.nodeType).
ANY_VALUE = 'any'


def wrap_any_value(column):
    """The RDF term of an attribute value of unknown kind, decided per row."""
    nodetype = column.replace('attributeValue', 'nodeType')
    return f"CASE WHEN {nodetype} = '@id' THEN '<' || {column} || '>' ELSE '\"' || {column} || '\"' END"


class UnsupportedShape(Exception):
    """
    A shape the compiler cannot translate.

    Raised at build time rather than skipped. A constraint that is silently not
    compiled is worse than a build failure: validation then reports conformant
    for something it never checked, and nothing anywhere says so.
    """


class SQL_DIALECT(Enum):
    SQL = 0
    SQLITE = 1
    POSTGRES = 2


class DnsNameNotCompliant(Exception):
    """
    Exception for non compliant DNS name
    """


def in_stable_order(rows):
    """
    Sort query results or graph triples into a canonical order.

    Neither SPARQL nor an rdflib graph defines an iteration order, and Python
    randomises string hashing per process, so the same shapes compiled twice
    yield the same rows in a different sequence. Everything downstream inherits
    that: row order in the generated SQL, and -- because ids are handed out as
    rows arrive -- which constraint gets which id.

    Sorting on the stringified bindings makes a build a function of its inputs
    alone.
    """
    return sorted(rows, key=lambda row: tuple(str(value) for value in row))


def shape_key(graph, shape):
    """
    What names a shape in every graph its file is parsed into: its IRI, or for
    a shape without one a name made of what its SPARQL constraints and rules
    say. A blank node's id is another one in every parse, and a build parses
    the shapes several times. Two shapes that share the name have the same
    targets, queries and messages, so a method compiles both or neither.

    Args:
        graph: the graph `shape` is a node of
        shape: the node

    Returns:
        string: the IRI, or _:<target>-<hash>
    """
    if not isinstance(shape, rdflib.BNode):
        return str(shape)
    targets = sorted(str(o) for p in (rdflib.SH.targetClass, rdflib.SH.targetSubjectsOf)
                     for o in graph.objects(shape, p))
    said = sorted([str(held), str(p), str(o)] for held in (rdflib.SH.sparql, rdflib.SH.rule)
                  for node in graph.objects(shape, held)
                  for p in (rdflib.SH.select, rdflib.SH.construct, rdflib.SH.message)
                  for o in graph.objects(node, p))
    digest = hashlib.sha256(json.dumps([targets, said]).encode()).hexdigest()[:12]
    return f'_:{strip_class(targets[0]) if targets else "shape"}-{digest}'


# How many levels of attribute nesting a shape may use. 1 means an attribute
# and one sub-attribute; the OPC UA generator needs 2 for its
# hasC ==> hasE ==> hasValueList chains.
#
# This is a knob rather than a fact about SHACL. Every level costs one more
# LEFT JOIN of attributes_view in the generated SQL -- and one more join's
# worth of Flink state -- so it is deliberately not set higher than a real
# model has needed. Raising it requires nothing but this number: the path
# columns and the join chain are both generated from it.
MAX_SUBPROPERTY_DEPTH = 2


def path_columns(depth=None):
    """
    The constraint_table columns holding an attribute path, outermost first.

    The first two keep their historical names so that raising the limit does
    not rewrite the columns a two-level model already uses.
    """
    levels = (MAX_SUBPROPERTY_DEPTH if depth is None else depth) + 1
    names = ["propertyPath", "subpropertyPath"]
    names += [f"subpropertyPath{level}" for level in range(2, levels)]
    return names[:levels]


constraint_table_primary_key = ["id"]
constraint_table = [
    {"id": "INTEGER"},
    {"operation": "STRING"},
    {"circuit_level": "INTEGER"},
    # 1 for a circuit node over the values of one attribute: it is judged per
    # attribute instance (#1106). 0 for leaves and for nodes over the entity.
    {"instanceScoped": "INTEGER"},
    # For such a node, a leaf below it: its attribute path gives the
    # instances the node is judged for when it fires on the ABSENCE of a
    # violation (NOT, XONE; #1176). NULL for every other row.
    {"scopeConstraintId": "INTEGER"},
    {"targetClass": "STRING"},
] + [
    {column: "STRING"} for column in path_columns()
] + [
    {"propertyClass": "STRING"},
    {"propertyNodetype": "STRING"},
    {"attributeType": "STRING"},
    {"maxCount": "STRING"},
    {"minCount": "STRING"},
    {"severity": "STRING"},
    {"minExclusive": "STRING"},
    {"maxExclusive": "STRING"},
    {"minInclusive": "STRING"},
    {"maxInclusive": "STRING"},
    {"minLength": "STRING"},
    {"maxLength": "STRING"},
    {"pattern": "STRING"},
    {"ins": "STRING"},
    {"datatypes": "STRING"},
    {"hasValue": "STRING"},
    # The datatype of the sh:hasValue constant; NULL for none (#965).
    {"hasValueType": "STRING"},
    {"eventName": "STRING"},
    # sh:message, when the shape gave one. It replaces the generated
    # explanation at publish time; NULL means "use the generated one".
    {"message": "STRING"}
]

# `instance` is the attribute instance a verdict is about (see
# instance_chain in shacl_properties_to_sql), '' for the entity as a whole. A
# node judged per instance writes one verdict per instance under one event.
constraint_trigger_table_primary_key = ["resource", "constraint_id", "event", "instance"]
constraint_trigger_table = [
    {"resource": "STRING"},
    {"event": "STRING"},
    {"constraint_id": "INTEGER"},
    {"triggered": "BOOLEAN"},
    {"severity": "STRING"},
    {"text": "STRING"},
    {'ts': "TIMESTAMP(3) METADATA FROM 'timestamp' VIRTUAL"},
    {"instance": "STRING"}
]

constraint_combination_table_primary_key = ["member_constraint_id", "target_constraint_id"]
constraint_combination_table = [
    {"member_constraint_id": "INTEGER"},
    {"operation": "STRING"},
    {"target_constraint_id": "INTEGER"}
]


def get_common_data():
    commonyaml = ruamel.yaml.YAML()
    try:
        with open(os.path.join(os.path.dirname(__file__), commonyamlfile), "r") as file:
            yaml_dict = commonyaml.load(file)
        return yaml_dict
    except Exception:
        raise Exception("Could not read common.yaml file.")


def shape_parent(g, node):
    """
    The enclosing shape, seen through logical connectives.

    A property shape written inside a connective has that connective's list
    element as its direct sh:property parent, not the attribute shape that owns
    it. Stopping there loses the parent path, the constraint ends up with
    subpropertyPath NULL, and the generated SQL then looks for the
    sub-attribute directly on the entity (parentId IS NULL) -- where it never
    matches, so the constraint silently never fires.
    """
    parent = next(g.subjects(SH.property, node), None)
    if parent is not None:
        return parent
    # `node` may instead be an element of an RDF list a connective points at.
    for cell in g.subjects(RDF.first, node):
        head = cell
        while True:
            previous = next(g.subjects(RDF.rest, head), None)
            if previous is None:
                break
            head = previous
        for predicate in (SH['or'], SH['and'], SH.xone):
            owner = next(g.subjects(predicate, head), None)
            if owner is not None:
                return owner
    return next(g.subjects(SH['not'], node), None)


def get_full_path_of_shacl_property(g, property):
    cur_property = property
    paths = []
    seen = set()
    while (cur_property is not None and cur_property not in seen):
        seen.add(cur_property)
        path = g.value(cur_property, SH.path)
        if path is not None:
            paths.append(path)
        cur_property = shape_parent(g, cur_property)
    return paths


def get_timevars(ctx, vars):
    """calculate time-attribute of variables

    Args:
        bounds (dict): dictionary of varialbe bounds
        vars (list): list of variables
    """
    sqltables = []
    timevars = []
    bounds = ctx['bounds']
    for var in vars:
        sqlvar = bounds[var]
        sqltable = sqlvar.split('.')[0]
        sqltable = sqltable.strip('`')
        sqltables.append(sqltable)
    sqltables = list(set(sqltables))
    for tab in sqltables:
        timevars.append(f'{tab}.ts')
    return timevars


def set_group_by_vars(ctx, vars):
    for var in vars:
        if 'group_by_vars' not in ctx:
            ctx['group_by_vars'] = []
        ctx['group_by_vars'].append(create_varname(var))


def add_group_by_vars(ctx, rdfvar):
    var = create_varname(rdfvar)
    if 'group_by_vars' in ctx:
        if var not in ctx['group_by_vars']:
            ctx['group_by_vars'].append(var)
    else:
        ctx['group_by_vars'] = [var]


def get_group_by_vars(ctx):
    if 'group_by_vars' in ctx:
        return ctx['group_by_vars']
    else:
        return None


def set_is_aggregate_var(ctx, state):
    ctx['is_aggregate_var'] = state


def get_is_aggregate_var(ctx):
    if 'is_aggregate_var' in ctx:
        return ctx['is_aggregate_var']
    else:
        return False


def get_aggregate_vars(ctx):
    vars = None
    if 'aggregate_vars' in ctx:
        vars = ctx['aggregate_vars']
    return vars


def set_aggregate_vars(ctx, vars):
    for var in vars:
        if 'aggregate_vars' not in ctx:
            ctx['aggregate_vars'] = []
        ctx['aggregate_vars'].append(var)


def add_aggregate_var_to_context(ctx, var):
    if 'is_aggregate_var' not in ctx or not ctx['is_aggregate_var']:
        return
    if 'aggregate_vars' not in ctx:
        ctx['aggregate_vars'] = []
    ctx['aggregate_vars'].append(var)


def create_varname(variable):
    """
    creates a plain varname from RDF varialbe
    e.g. ?var => var
    """
    return variable.toPython()[1:]


def check_dns_name(name):
    regex = re.compile('^(?![0-9]+$)(?!-)[a-zA-Z0-9-]{,63}(?<!-)$')
    return regex.match(name) is not None


def camelcase_to_snake_case(name):
    name = re.sub(r'(?<!^)(?=[A-Z])', '_', name).lower()
    return name


def snake_case_to_kebab_case(name):
    name = name.replace('_', '-')
    return name


def class_to_obj_name(name):
    obj_name = camelcase_to_snake_case(name)
    return obj_name.replace("_", "-")


def create_yaml_table(name, connector, table, primary_key, kafka, value):
    obj_name = class_to_obj_name(name)
    if not check_dns_name(obj_name):
        raise DnsNameNotCompliant
    yaml_table = {}
    yaml_table['apiVersion'] = 'industry-fusion.com/v1alpha2'
    yaml_table['kind'] = 'BeamSqlTable'
    metadata = {}
    yaml_table['metadata'] = metadata
    metadata['name'] = obj_name
    spec = {}
    yaml_table['spec'] = spec
    spec['name'] = name
    spec['connector'] = connector
    spec['fields'] = table
    spec['kafka'] = kafka
    spec['value'] = value
    if primary_key is not None:
        spec['primaryKey'] = primary_key
    return yaml_table


def create_yaml_table_cdc(name, connector, table, primary_key, cdc):
    obj_name = class_to_obj_name(name)
    if not check_dns_name(obj_name):
        raise DnsNameNotCompliant
    yaml_table = {}
    yaml_table['apiVersion'] = 'industry-fusion.com/v1alpha3'
    yaml_table['kind'] = 'BeamSqlTable'
    metadata = {}
    yaml_table['metadata'] = metadata
    metadata['name'] = obj_name
    spec = {}
    yaml_table['spec'] = spec
    spec['name'] = name
    spec['connector'] = connector
    spec['fields'] = table
    spec['cdc'] = cdc
    if primary_key is not None:
        spec['primaryKey'] = primary_key
    return yaml_table


def postgres_type(ftype):
    """The Postgres type of a schema type: it has neither STRING nor INTEGER."""
    return ftype.replace('STRING', 'TEXT').replace('INTEGER', 'BIGINT')


def create_sql_table(name, table, primary_key, dialect=SQL_DIALECT. SQL):
    if dialect in [SQL_DIALECT.SQL, SQL_DIALECT.SQLITE]:
        sqltable = f'DROP TABLE IF EXISTS `{name}`;\n'
    elif dialect == SQL_DIALECT.POSTGRES:
        sqltable = f'DROP TABLE IF EXISTS "{name}";\n'
    first = True
    if dialect in [SQL_DIALECT.SQL, SQL_DIALECT.SQLITE]:
        sqltable += f'CREATE TABLE `{name}` (\n'
    elif dialect == SQL_DIALECT.POSTGRES:
        sqltable += f'CREATE TABLE "{name}" (\n'
    for field in table:
        for fname, ftype in field.items():
            if fname.lower() == 'watermark':
                break
            if (fname.lower() == 'offset' and
                    dialect in [SQL_DIALECT.SQLITE, SQL_DIALECT.POSTGRES]):
                # The Kafka offset; SQLite's rowid takes its place.
                continue
            if 'metadata' in ftype.lower() and 'timestamp' in ftype.lower():
                if dialect in [SQL_DIALECT.SQLITE, SQL_DIALECT.POSTGRES]:
                    ftype = 'DEFAULT CURRENT_TIMESTAMP'
                else:
                    ftype = 'TIMESTAMP(3)'
            if first:
                first = False
            else:
                sqltable += ',\n'
            if dialect in [SQL_DIALECT.POSTGRES, SQL_DIALECT.SQLITE]:
                # Neither has a STRING type. Postgres rejects it outright;
                # SQLite accepts any type name and derives affinity from the
                # letters in it, and STRING contains no CHAR, CLOB or TEXT, so
                # it lands in NUMERIC affinity -- silently turning '1.0' into
                # 1, '007' into 7 and '1e3' into 1000. Flink keeps the string,
                # so a constraint parameter that looks like a number was
                # compared differently by the two dialects.
                ftype = ftype.replace('STRING', 'TEXT')
            if dialect == SQL_DIALECT.POSTGRES:
                # Postgres does not have INTEGER
                ftype = postgres_type(ftype)
            if dialect in [SQL_DIALECT.SQL, SQL_DIALECT.SQLITE]:
                sqltable += f'`{fname}` {ftype}'
            elif dialect == SQL_DIALECT.POSTGRES:
                sqltable += f'"{fname}" {ftype}'
    if primary_key is not None:
        sqltable += ',\nPRIMARY KEY('
        first = True
        for key in primary_key:
            if first:
                first = False
            else:
                sqltable += ','
            if dialect in [SQL_DIALECT.SQL, SQL_DIALECT.SQLITE]:
                sqltable += f'`{key}`'
            elif dialect == SQL_DIALECT.POSTGRES:
                sqltable += f'"{key}"'
        sqltable += ')\n'
    sqltable += ');\n'

    return sqltable


def create_yaml_view(name, table, primary_key=None, live_only=False):
    table_name = class_to_obj_name(name)
    if not check_dns_name(table_name):
        raise DnsNameNotCompliant
    yaml_view = {}
    yaml_view['apiVersion'] = 'industry-fusion.com/v1alpha1'
    yaml_view['kind'] = 'BeamSqlView'
    metadata = {}
    yaml_view['metadata'] = metadata
    metadata['name'] = f'{table_name}-view'
    spec = {}
    yaml_view['spec'] = spec
    spec['name'] = f'{name}_view'
    # The table's rowtime: the column its watermark is declared FOR.
    rowtime = None
    for field in table:
        for field_name, field_type in field.items():
            if field_name.lower() == 'watermark':
                match = re.match(r'\s*FOR\s+`?(\w+)`?', str(field_type), re.IGNORECASE)
                if match:
                    rowtime = match.group(1).lower()
    sqlstatement = "SELECT `type`"
    for field in table:
        for field_name, field_type in field.items():
            if ('metadata' not in field_name.lower() and
                    field_name.lower() != "watermark" and
                    field_name.lower() != "offset" and
                    # the dedup's rowtime: ordering input, not view output.
                    # Projecting it would carry a time attribute into the
                    # downstream joins, which is not what they are.
                    field_name.lower() != "eventtime" and
                    field_name.lower() != "type"):
                if field_name.lower() == rowtime:
                    # A rowtime the view must output (entities_view's `ts`)
                    # leaves it as a plain TIMESTAMP(3). Left a time
                    # attribute, it reaches the sub-plans the statements
                    # share, and with
                    # table.optimizer.reuse-optimize-block-with-digest-enabled
                    # Flink 1.20 merges sub-plans of equal digest whose `ts`
                    # is a rowtime in one statement and already materialized
                    # in another; the planner then fails with "Cannot add
                    # expression of different type to set" (the time
                    # attribute of a shared block, cf. FLINK-18070). The
                    # inner ORDER BY still sorts by the rowtime, so the Rank
                    # is unchanged; only the projection after it casts.
                    sqlstatement += f',\n CAST(`{field_name}` AS TIMESTAMP(3)) AS `{field_name}`'
                else:
                    sqlstatement += f',\n `{field_name}`'
    sqlstatement += " FROM (\n  SELECT *,\nROW_NUMBER() OVER (PARTITION BY "
    first = True
    for key in (primary_key or []):
        if first:
            first = False
        else:
            sqlstatement += ', '
        sqlstatement += f'`{key}`'
    # A top-1 RANK, not a rowtime Deduplicate.
    #
    # With ONE rowtime sort column Flink compiles this into Deduplicate
    # (keep-last-row). Under mini-batch that operator buffers its input until
    # a watermark crosses the end of the allow-latency window, and the
    # watermark comes from the records on the same topic. The last records of
    # a burst therefore waited for the next record on that topic: in a local
    # reproduction of the e2e delete cycle a deleted entity's alert stayed
    # open until something else was written. idle-timeout cannot help, it
    # never advances a watermark. A second sort column makes the planner choose a top-1 Rank
    # (AppendFastStrategy), which has no bundle and emits at once.
    #
    # The columns after the first break a tie. A Rank keeps the INCUMBENT on
    # a tie and replaces it only on a strictly greater key, while Deduplicate
    # took the later arrival. Same-instant records are real: the bridge stamps
    # records lacking an observedAt with its receive time, a snapshot
    # re-emission repeats its record's observedAt exactly, and the records of
    # one producer batch share their Kafka timestamp. Measured on
    # urn:filter:1 hasStrength when this was a Rank once before: the view
    # latched a deleted=true row, four later re-emissions of the live value
    # tied and lost. So where the event time is not `ts` itself, the write
    # time `ts` (the Kafka record timestamp) breaks the tie, and the Kafka
    # `offset` breaks a tie of both: the later write wins, as it did in the
    # Deduplicate. The records of one key are in one partition, so its
    # offsets increase with every write. A delete and a re-creation written
    # with the same timestamp would otherwise keep whichever came first.
    #
    # Flink 2.1+ declares a top-1 ROW_NUMBER whose ORDER BY is not a single
    # time attribute INSERT_ONLY and drops its retractions (see
    # bug-reports/flink-2.1-topn-lost-retraction/README.md). This form is
    # sound on 1.20, which the platform runs; check that bug before moving to
    # 2.x.
    #
    # Event time first: it travels in the payload as observedAt, and `ts` is
    # the write time, so retention.ms acts on the write time and not on a 2024
    # observation.

    def has(field_name):
        return any(fn.lower() == field_name
                   for field in table for fn in field)

    # `eventTime` is COALESCE(observedAt, ts) declared on the table, so a
    # writer that sets no observedAt falls back to the write time instead of
    # producing NULL and losing every comparison.
    if has('eventtime'):
        order_by = "`eventTime` DESC, `ts` DESC"
    elif has('observedat'):
        order_by = "COALESCE(`observedAt`, `ts`) DESC, `ts` DESC"
    else:
        order_by = "ts DESC"
    if has('offset'):
        order_by += ", `offset` DESC"
    elif order_by == "ts DESC" and primary_key:
        # No offset to break a tie: the partition key, constant per
        # partition, only makes the sort two columns, hence a Rank.
        order_by += ', ' + ', '.join(f'`{key}`' for key in primary_key)
    sqlstatement += f"\nORDER BY {order_by}) AS rownum\n"
    sqlstatement += f'FROM `{name}` )\nWHERE rownum = 1'
    if live_only:
        # Filter AFTER the dedup, never before it: the dedup must still see
        # the deleted=true row so that it replaces (retracts) the live one.
        # Downstream a delete is then a pure retraction (-U of the live row;
        # the +U of the deleted row is dropped here), so joins and aggregates
        # free their rows instead of keeping a deleted row in state. The
        # history keeps the flag: this filters the view, not the topic.
        sqlstatement += ' AND COALESCE(`deleted`, false) = false'
    spec['sqlstatement'] = sqlstatement
    return yaml_view


def create_sql_view(table_name, table, primary_key=None,
                    additional_keys=['type'], live_only=False):
    sqlstatement = f'DROP VIEW IF EXISTS `{table_name}_view`;\n'
    sqlstatement += f"CREATE VIEW `{table_name}_view` AS\n"
    sqlstatement += "SELECT "
    first = True
    for key in additional_keys:
        if first:
            first = False
        else:
            sqlstatement += ','
        sqlstatement += f'`{key}`'
    if additional_keys:
        sqlstatement += ',\n'
    first = True
    for field in table:
        for field_name, field_type in field.items():
            if ('metadata' not in field_name.lower() and
                    field_name.lower() != "watermark" and
                    # Kafka-only: the oracle's tie-break is its rowid
                    field_name.lower() != "offset" and
                    field_name.lower() != "type"):
                if first:
                    first = False
                else:
                    sqlstatement += ',\n'
                sqlstatement += f'`{field_name}`'
    sqlstatement += " FROM (\n  SELECT *,\nROW_NUMBER() OVER (PARTITION BY "
    first = True
    for key in (primary_key or []):
        if first:
            first = False
        else:
            sqlstatement += ','
        sqlstatement += f'`{key}`'
    # The order of create_yaml_view: the event time, the write time, then
    # rowid, SQLite's insertion order, for the Kafka offset: on equal times
    # the later-inserted row wins. Without it a tie is resolved arbitrarily
    # and the oracle could disagree with Flink on exactly the delete-vs-value
    # case the tie-break exists for.
    if any(fn.lower() == 'observedat' for field in table for fn in field):
        order_by = 'COALESCE(`observedAt`, `ts`) DESC, ts DESC'
    else:
        order_by = 'ts DESC'
    sqlstatement += f"\nORDER BY {order_by}, rowid DESC) AS rownum\n"
    sqlstatement += f'FROM `{table_name}` )\nWHERE rownum = 1'
    if live_only:
        # Mirrors create_yaml_view(live_only=True): filter after the dedup.
        sqlstatement += ' AND COALESCE(`deleted`, 0) = 0'
    sqlstatement += ';\n'
    return sqlstatement


def create_configmap(object_name, sqlstatementset, labels=None):
    data = {}
    for index, value in enumerate(sqlstatementset):
        data[index] = value
    return create_configmap_generic(object_name, data, labels)


def create_configmap_generic(object_name, data, labels=None):
    yaml_cm = {}
    yaml_cm['apiVersion'] = 'v1'
    yaml_cm['kind'] = 'ConfigMap'
    metadata = {}
    if labels is not None:
        metadata['labels'] = labels
    yaml_cm['metadata'] = metadata
    metadata['name'] = object_name
    yaml_cm['data'] = data
    return yaml_cm


# The ROCKSDB state backend settings of the validation job.
def rocksdb_settings():
    return [
        {"state.backend": "rocksdb"},
        # 4 mb, not 64 kb: with 64 kb every few hundred records filled a
        # memtable, and the flushes ran into write stalls (RocksDB.put blocked
        # on fsync). Measured locally on the same job: about 41 msg/s with the
        # old settings, 550-600 msg/s with 4 mb on one slot. The buffer is
        # taken from the slot's managed memory, so a TaskManager with many
        # slots and little managed memory can still stall.
        {"state.backend.rocksdb.writebuffer.size": "4 mb"},
        {"state.backend.rocksdb.use-bloom-filter": "true"},
        {"state.backend.rocksdb.predefined-options": "SPINNING_DISK_OPTIMIZED_HIGH_MEM"},
        # Incremental checkpoints upload only the new SST files instead of
        # the whole state each time.
        {"state.backend.incremental": "true"},
        # One transfer thread per RocksDB instance: the default pools of every
        # stateful operator added up to about 2400 threads and kept the
        # TaskManager's resident memory growing.
        {"state.backend.rocksdb.checkpoint.transfer.thread.num": "1"}
    ]


CHECKPOINT_INTERVAL_SETTING = {"execution.checkpointing.interval": "{{ .Values.flink.checkpointInterval }}"}


# The HASHMAP state backend settings (the highthroughput profile, see
# helm/README.md): the state lives on the TaskManager's JVM heap. HashMap
# takes only full checkpoints, so it always checkpoints, at the interval the
# profile sets (60 s), and takes no RocksDB option.
def hashmap_settings():
    return [
        {"state.backend": "hashmap"},
        dict(CHECKPOINT_INTERVAL_SETTING)
    ]


# Stands in the sqlsettings of a statementset whose state backend the chart
# picks at deploy time (backend_from_values); dump_statementmap replaces it.
STATE_BACKEND_MARKER = '__state_backend_from_helm_values__'
_MARKER_LINE = re.compile(r'^(?P<indent>\s*)- ' + STATE_BACKEND_MARKER + r': (?P<checkpointing>\w+)$', re.MULTILINE)


def _helm_state_backend_block(indent, enable_checkpointing):
    """The sqlsettings items of the state backend, chosen by the helm value
    flink.stateBackend when the chart is rendered: hashmap or, by default,
    rocksdb. The rocksdb branch is exactly what use_rocksdb emits; it sets
    the checkpoint interval only when the build enables checkpointing."""
    yaml = ruamel.yaml.YAML()

    def items(settings):
        stream = io.StringIO()
        yaml.dump(settings, stream)
        return [f'{indent}{line}' for line in stream.getvalue().splitlines()]

    rocksdb = rocksdb_settings() + ([dict(CHECKPOINT_INTERVAL_SETTING)] if enable_checkpointing else [])
    block = [f'{indent}{{{{- if eq (toString .Values.flink.stateBackend) "hashmap" }}}}']
    block += items(hashmap_settings())
    block += [f'{indent}{{{{- else }}}}']
    block += items(rocksdb)
    block += [f'{indent}{{{{- end }}}}']
    return '\n'.join(block)


def dump_statementmap(statementmap, stream):
    """Dump a statementset as a helm template: a backend chosen at deploy
    time (STATE_BACKEND_MARKER) becomes a block on flink.stateBackend."""
    yaml = ruamel.yaml.YAML()
    text = io.StringIO()
    yaml.dump(statementmap, text)
    stream.write(_MARKER_LINE.sub(
        lambda m: _helm_state_backend_block(m.group('indent'), m.group('checkpointing') == 'checkpointing'),
        text.getvalue()))


MINI_BATCH_LATENCY = "{{ .Values.flink.miniBatchLatencyMilliseconds }} ms"
NETWORK_BUFFER_TIMEOUT = "{{ .Values.flink.networkBufferTimeoutMilliseconds }} ms"


def create_statementmap(object_name, table_object_names,
                        view_object_names, statementmaps, enable_checkpointing=False, refresh_interval=None,
                        use_rocksdb=True, backend_from_values=False,
                        parallelism="{{ .Values.flink.defaultParalellism }}"):
    """A BeamSqlStatementSet. use_rocksdb puts the RocksDB settings in;
    with backend_from_values as well, the chart picks the backend when it is
    rendered (flink.stateBackend), and the statementset must be written with
    dump_statementmap."""
    yaml_bsqls = {}
    yaml_bsqls['apiVersion'] = 'industry-fusion.com/v1alpha4'
    yaml_bsqls['kind'] = 'BeamSqlStatementSet'
    metadata = {}
    yaml_bsqls['metadata'] = metadata
    metadata['name'] = object_name

    spec = {}
    yaml_bsqls['spec'] = spec
    spec['tables'] = table_object_names
    if refresh_interval:
        spec['refreshInterval'] = refresh_interval
    spec['views'] = view_object_names
    spec['sqlsettings'] = [
        # AUTO inserts a SinkUpsertMaterializer that remembers the last row
        # emitted per key and drops updates that do not change it. Without it
        # every intermediate changelog state is written to Kafka: measured ~25
        # msg/s reaching alerts_bulk to produce ~0.5 useful alerts/min, i.e.
        # roughly 2900:1 write amplification that CoreServices' AlertSettler
        # then had to absorb downstream. Suppressing at the sink keeps those
        # records out of Kafka entirely.
        {"table.exec.sink.upsert-materialize": "auto"},
        # Mini-batch buffers changelog records per key and emits once per
        # window, collapsing the convergence churn of a multi-level constraint
        # circuit (measured: 76% of verdict changes land within 2ms of the
        # previous one, and the trigger topic took ~670 writes/s without it).
        # All three keys are required for it to take effect.
        #
        # Mini-batch bundles flush only when a watermark crosses the end of
        # the allow-latency window, and the watermark comes from the records
        # themselves. So the views must not be rowtime Deduplicates: those
        # held the last records of a burst until the next record on the same
        # topic came, which on a quiet topic can be never. See
        # create_yaml_view, which makes them a top-1 Rank. With no rowtime
        # operator left the watermarks are processing-time ones, and sources
        # must not go idle for them to flow; see the idle-timeout below.
        {"table.exec.mini-batch.enabled": "true"},
        # A re-sent value reaches the joins as the withdrawal of its row and
        # the addition of the same one; a batch that ends between the two
        # writes a wrong verdict, corrected with a later batch. The shorter
        # the latency, the sooner; Core Services waits that time out
        # (openspec contracts/alert-forwarding). A value of the chart.
        {"table.exec.mini-batch.allow-latency": MINI_BATCH_LATENCY},
        # Every hand-over between two operators waits for a full buffer or
        # this long. A change passes several per round through the trigger
        # topic; at Flink's default of 100 ms they were 0.2 to 0.5 s of an
        # alert's way. A value of the chart.
        {"execution.buffer-timeout.interval": NETWORK_BUFFER_TIMEOUT},
        {"table.exec.mini-batch.size": str(configs.MINI_BATCH_SIZE)},
        # One-phase aggregation, no local pre-aggregation. With mini-batch on,
        # TWO_PHASE has FLINK-31595 in its local aggregate (open on every
        # branch). ONE_PHASE has FLINK-35661 instead, a bundle with a
        # retraction-only key loses the rest of the bundle; that one is fixed
        # in Flink 1.20.6.
        {"table.optimizer.agg-phase-strategy": "ONE_PHASE"},
        # Reuse sub-plans of equal digest across the statements, not only
        # sub-plans that are the same object: the statements repeat the same
        # view joins, and merging them cut 520 to 444 tasks on k3d and about
        # doubled the throughput. It needs the views to output no time
        # attribute; see create_yaml_view.
        {"table.optimizer.reuse-optimize-block-with-digest-enabled": "true"},
        # A ChangelogNormalize after every CDC source (the postgres-cdc
        # constraint_table and constraint_combination_table). Not for
        # duplicates: it keeps the mini-batch assigner after those sources.
        # With digest reuse, a source that all statements read with nothing
        # shared above it becomes an optimize block of its own whose root is
        # the bare scan, and Flink's MiniBatchIntervalInferRule only puts an
        # assigner above a scan that is the input of another node in the
        # same block. Without the assigner the CDC branch emits no watermark
        # at all, every join with a constraint table forwards Long.MIN_VALUE,
        # and the bundles after it flush only at a checkpoint: each pass
        # through the trigger topic cost one checkpoint interval, and the e2e
        # node-shape alert came 1-3 min late on k3d. The upsert-kafka sources
        # have their ChangelogNormalize anyway and kept their assigners.
        {"table.exec.source.cdc-events-duplicate": "true"},
        {"execution.savepoint.ignore-unclaimed-state": "true"},
        {"pipeline.object-reuse": "true"},
        {"parallelism.default": parallelism},
        # No source idleness. The job has no event-time operator (the views
        # are Ranks, see create_yaml_view), so mini-batch runs in processing
        # time: an assigner after every source emits a watermark each
        # allow-latency, and that watermark is what flushes the bundles. A
        # source marked idle stops it -- Flink drops every watermark an
        # operator emits while its input is idle -- and the entities and
        # attributes sources went idle one idle-timeout after their last
        # record. A bundle whose inputs all come from those two topics, such
        # as the GROUP BY of a node check's focus over entities_view and
        # attributes_view, then held its records until the next write to the
        # topics or the next checkpoint (which flushes every bundle).
        # Measured with the in-process MiniCluster on the e2e node-shape
        # scenario, with the idle-timeout shorter than the processing
        # latency: without checkpoints the owner's NodeConstraint alert never
        # came, with a checkpoint every 60 s it came 42 s late; without
        # idleness it came in 1.5 s, as with mini-batch off. (The late alert
        # on k3d had another cause, the missing assigner after the CDC
        # sources; see cdc-events-duplicate above.) 0 ms disables idleness.
        {"table.exec.source.idle-timeout": "0 ms"}
    ]
    if use_rocksdb and backend_from_values:
        spec['sqlsettings'].append({STATE_BACKEND_MARKER: 'checkpointing' if enable_checkpointing else 'none'})
    elif use_rocksdb:
        spec['sqlsettings'] += rocksdb_settings()
    # No table.exec.state.ttl: the job's state never expires. The views carry
    # live rows only, so a delete is a retraction and frees the state it held;
    # what remains is bounded by the live model plus one dedup row per key
    # ever seen. An expiring state needed a periodic Debezium re-snapshot to
    # re-feed it, and every input that must not expire needed a STATE_TTL
    # pin; both are gone.
    if enable_checkpointing and not (use_rocksdb and backend_from_values):
        spec['sqlsettings'].append(dict(CHECKPOINT_INTERVAL_SETTING))
    spec['sqlstatementmaps'] = statementmaps
    spec['updateStrategy'] = "none"
    return yaml_bsqls


MIN_SEGMENT_MS = 3600000
_HELM_VALUE = re.compile(r'^\{\{\s*(\.Values\.[\w.]+)\s*\}\}$')


def segment_ms(retention_ms):
    """segment.ms for a topic: max(retention.ms, 1 h), the rule the charts use.

    Kafka deletes only whole segments, and only once the newest record in a
    segment is older than retention.ms. A topic that is written to keeps its
    open segment until segment.ms (broker default 7 days), so a 1 h topic kept
    days of records. A record now goes after at most retention.ms + segment.ms
    + log.retention.check.interval.ms. Shorter topics roll hourly: rolling a
    10 s topic at 10 s would delete records a restarted consumer still reads.
    A helm value placeholder becomes the same expression in sprig; any other
    string is kept as it is.
    """
    if isinstance(retention_ms, int):
        return max(MIN_SEGMENT_MS, retention_ms)
    match = _HELM_VALUE.match(str(retention_ms))
    if match:
        return f'{{{{ max {MIN_SEGMENT_MS} (int64 {match.group(1)}) }}}}'
    return retention_ms


def create_kafka_topic(object_name, topic_name, kafka_topic_object_label,
                       config, partitions=1, replicas=1):
    yaml_kafka_topics = {}
    yaml_kafka_topics['apiVersion'] = 'kafka.strimzi.io/v1beta2'
    yaml_kafka_topics['kind'] = 'KafkaTopic'

    metadata = {}
    metadata['name'] = object_name
    labels = {}
    metadata['labels'] = labels
    labels[kafka_topic_object_label[0]] = kafka_topic_object_label[1]
    yaml_kafka_topics['metadata'] = metadata
    spec = {}
    yaml_kafka_topics['spec'] = spec
    spec['partitions'] = partitions
    spec['replicas'] = replicas
    config = dict(config)
    if 'retention.ms' in config:
        config.setdefault('segment.ms', segment_ms(config['retention.ms']))
    spec['config'] = config
    spec['topicName'] = topic_name
    return yaml_kafka_topics


def strip_class(klass):
    """strip off baseclass
    e.g. http://addr/klass => klass
         http://addr/path#klass => klass

    Args:
        klass (string): url to strip off the baseclass

    Returns:
        string: stripped url
    """
    parsed = urlparse(klass)
    result = os.path.basename(parsed.path)
    if parsed.fragment is not None and parsed.fragment != '':
        result = parsed.fragment

    return result


def create_output_folder(path='output'):
    """
    """
    try:
        os.mkdir(path)
    except FileExistsError:
        pass


# Literals written as numbers, not as quoted text: the numeric datatypes the
# SPARQL compilers treat as numbers (sparql_to_sql.NUMERIC, sparql_ladder.NUMERIC).
# Knowledge from nodesets carries xsd:int (OPC UA's Int32) and its kin (#947).
NUMERIC_DATATYPES = (rdflib.XSD.decimal, rdflib.XSD.double, rdflib.XSD.float, rdflib.XSD.integer,
                     rdflib.XSD.int, rdflib.XSD.long, rdflib.XSD.short, rdflib.XSD.byte,
                     rdflib.XSD.nonNegativeInteger, rdflib.XSD.positiveInteger,
                     rdflib.XSD.nonPositiveInteger, rdflib.XSD.negativeInteger,
                     rdflib.XSD.unsignedInt, rdflib.XSD.unsignedLong, rdflib.XSD.unsignedShort,
                     rdflib.XSD.unsignedByte)


def format_node_type(node):
    """
    formats node dependent on node-type
    IRI: iri => '<iri>'
    Literal: literal => '"literal"'
    BNodde: id => '_:id'
    """
    if isinstance(node, rdflib.URIRef):
        return f"\'<{node.toPython()}>\'"
    elif isinstance(node, rdflib.Literal):
        if node.datatype in NUMERIC_DATATYPES:
            return f"'{node.toPython()}'"
        else:
            # The lexical form: toPython() gives a bool, int or datetime for
            # xsd:boolean, xsd:int or xsd:dateTime, which OPC UA knowledge has.
            quoted_string = str(node).replace("'", "''")
            return f'\'"{quoted_string}"\''
    elif isinstance(node, rdflib.BNode):
        return f'\'_:{node.toPython()}\''
    else:
        raise ValueError('Node is not IRI, Literal, BNode')


NUMBER_TEXT = r'^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?$'
NUMBER_TEXT_RE = re.compile(NUMBER_TEXT)


def json_number_macro(column, keys):
    """SQL_DIALECT_JSON_NUMBER{column|keys}: ifn:jsonNumber of the JSON text in column, keys (JSON text of the
    list of keys) as hex, so that no character of a key meets the macros."""
    return f'SQL_DIALECT_JSON_NUMBER{{{column}|{json.dumps(keys).encode().hex()}}}'


def json_number(match, isSqlite):
    """The number found in a JSON object by following the keys, as a DOUBLE: a JSON number, or a JSON string
    whose text is a number as the platform reads one (NUMBER_TEXT); NULL for anything else, a missing key and
    text that is no JSON. A key holds no quote and no backslash (sparql_to_sql refuses them)."""
    column, keys = match.group(1).rsplit('|', 1)
    keys = json.loads(bytes.fromhex(keys).decode())
    if isSqlite:
        # json_extract gives 1 for true, and fails on text that is no JSON: the kind first
        path = '$' + ''.join(f'."{key}"' for key in keys)
        path = path.replace("'", "''")
        return (f"(SELECT CASE WHEN jn_kind IN ('integer', 'real', 'text') THEN SQL_DIALECT_NUMBER{{jn_value}} END "
                f"FROM (SELECT CASE WHEN json_valid(jn_json) THEN json_type(jn_json, '{path}') END AS jn_kind, "
                f"CASE WHEN json_valid(jn_json) THEN json_extract(jn_json, '{path}') END AS jn_value "
                f"FROM (SELECT CAST({column} AS TEXT) AS jn_json)))")
    path = '$' + ''.join("[''" + key.replace("'", "\\''") + "'']" for key in keys)
    # JSON_VALUE gives the text of a scalar (true for true) and NULL for an object, an array and no JSON
    return f"SQL_DIALECT_NUMBER{{JSON_VALUE(CAST({column} AS STRING), '{path}')}}"


def double_text(match, isSqlite):
    """SQL_DIALECT_DOUBLE_TEXT{x}: the text of the double x as Java writes it (Double.toString, Flink's CAST to
    STRING): a decimal with at least one digit after the point for 0 and magnitudes from 0.001 below 10^7, else
    one digit before the point and an exponent, 1.0E8, 1.0E-4. SQLite writes 15 significant digits."""
    value = match.group(1)
    if not isSqlite:
        return f'CAST(CAST({value} AS DOUBLE) AS STRING)'
    return ("(SELECT CASE WHEN dt_d IS NULL THEN NULL "
            "WHEN dt_d = 0 THEN CASE WHEN printf('%g', dt_d) LIKE '-%' THEN '-0.0' ELSE '0.0' END "
            "WHEN abs(dt_d) >= 0.001 AND abs(dt_d) < 10000000 "
            "THEN CASE WHEN instr(printf('%.15g', dt_d), '.') > 0 THEN printf('%.15g', dt_d) "
            "ELSE printf('%.15g', dt_d) || '.0' END "
            "ELSE CASE WHEN substr(dt_m, -1) = '.' THEN dt_m || '0' ELSE dt_m END || 'E' || "
            "CAST(CAST(substr(dt_e, instr(dt_e, 'e') + 1) AS INTEGER) AS TEXT) END "
            "FROM (SELECT dt_d, dt_e, rtrim(substr(dt_e, 1, instr(dt_e, 'e') - 1), '0') AS dt_m "
            "FROM (SELECT dt_d, printf('%.14e', dt_d) AS dt_e "
            f"FROM (SELECT CAST({value} AS REAL) AS dt_d))))")


def _plain_number(sign, mantissa, exponent, sql):
    """The plain decimal of sign || mantissa * 10^exponent, the mantissa one digit, maybe a point and more digits.
    `sql` names the dialect's functions: zeros(n), rtrim0(x), length(x), substr(x, start[, length])."""
    digits = sql['rtrim0'](f"REPLACE({mantissa}, '.', '')")
    point = f'(1 + {exponent})'
    length = sql['length'](digits)
    return (f"{sign} || CASE WHEN {point} >= {length} THEN {digits} || {sql['zeros'](f'{point} - {length}')} "
            f"WHEN {point} <= 0 THEN '0.' || {sql['zeros'](f'-{point}')} || {digits} "
            f"ELSE {sql['substr'](digits, '1', point)} || '.' || {sql['substr'](digits, f'{point} + 1')} END")


FLINK_TEXT = {'zeros': lambda n: f"REPEAT('0', {n})", 'rtrim0': lambda x: f"TRIM(TRAILING '0' FROM {x})",
              'length': lambda x: f'CHAR_LENGTH({x})',
              'substr': lambda x, start, length=None: f"SUBSTRING({x}, {start}{f', {length}' if length else ''})"}
SQLITE_TEXT = {'zeros': lambda n: f"replace(printf('%*s', {n}, ''), ' ', '0')", 'rtrim0': lambda x: f"rtrim({x}, '0')",
               'length': lambda x: f'length({x})',
               'substr': lambda x, start, length=None: f"substr({x}, {start}{f', {length}' if length else ''})"}


def number_term(match, isSqlite):
    """SQL_DIALECT_NUMBER_TERM{x}: the term of the number x that arithmetic computed, by its value (#1209): a
    whole number without a fraction, any other one as its decimal digits, never an exponent; NULL for NULL,
    NaN and an infinite value; '0' for zero. As the SPARQL ladder writes it (sparql_ladder.number_term and its
    Java twin): Flink from Java's digits (CAST to STRING), SQLite from the shortest of 15, 16 or 17
    significant digits that reads back as the same double."""
    value = match.group(1)
    if not isSqlite:
        text = f'CAST(CAST({value} AS DOUBLE) AS STRING)'
        body = f"(CASE WHEN SUBSTRING({text}, 1, 1) = '-' THEN SUBSTRING({text}, 2) ELSE {text} END)"
        sign = f"(CASE WHEN SUBSTRING({text}, 1, 1) = '-' THEN '-' ELSE '' END)"
        at = f"POSITION('E' IN {body})"
        mantissa = f'SUBSTRING({body}, 1, {at} - 1)'
        exponent = f'CAST(SUBSTRING({body}, {at} + 1) AS INT)'
        plain = (f"(CASE WHEN {text} LIKE '%.0' THEN SUBSTRING({text}, 1, CHAR_LENGTH({text}) - 2) "
                 f"ELSE {text} END)")
        written = _plain_number(sign, mantissa, exponent, FLINK_TEXT)
        return (f"(CASE WHEN CAST({value} AS DOUBLE) IS NULL OR {text} IN ('NaN', 'Infinity', '-Infinity') "
                f"THEN CAST(NULL AS STRING) WHEN CAST({value} AS DOUBLE) = 0 THEN '0' "
                f"WHEN {at} = 0 THEN {plain} ELSE {written} END)")
    shortest = ("CASE WHEN CAST(printf('%!.15g', nt_d) AS REAL) = nt_d THEN printf('%!.15g', nt_d) "
                "WHEN CAST(printf('%!.16g', nt_d) AS REAL) = nt_d THEN printf('%!.16g', nt_d) "
                "ELSE printf('%!.17g', nt_d) END")
    written = _plain_number("CASE WHEN substr(nt_g, 1, 1) = '-' THEN '-' ELSE '' END",
                            "substr(ltrim(nt_g, '-'), 1, instr(nt_g, 'e') - 1 - (substr(nt_g, 1, 1) = '-'))",
                            "CAST(substr(nt_g, instr(nt_g, 'e') + 1) AS INTEGER)", SQLITE_TEXT)
    return ("(SELECT CASE WHEN nt_d IS NULL OR abs(nt_d) > 1.7976931348623157e308 THEN NULL "
            "WHEN nt_d = 0 THEN '0' "
            "WHEN instr(nt_g, 'e') = 0 THEN CASE WHEN instr(nt_g, '.') > 0 "
            "THEN rtrim(rtrim(nt_g, '0'), '.') ELSE nt_g END "
            f"ELSE {written} END "
            f"FROM (SELECT nt_d, {shortest} AS nt_g FROM (SELECT CAST({value} AS REAL) AS nt_d)))")


def process_sql_dialect(expression, isSqlite):
    result_expression = expression
    # One round per level of nesting, and an expression nests as deep as it is written.
    max_recursion = 100
    while "SQL_DIALECT_STRIP" in result_expression or "SQL_DIALECT_CAST" in result_expression \
            or "SQL_DIALECT_ATTRIBUTE_ID" in result_expression \
            or "SQL_DIALECT_TIME_TO_MILLISECONDS" in result_expression \
            or "SQL_DIALECT_ISO_TIMESTAMP" in result_expression \
            or "SQL_DIALECT_NUMBER" in result_expression \
            or "SQL_DIALECT_CHAR_" in result_expression \
            or "SQL_DIALECT_STRING_OF_TERM" in result_expression \
            or "SQL_DIALECT_HZ_WINDOW" in result_expression \
            or "SQL_DIALECT_JSON_NUMBER" in result_expression \
            or "SQL_DIALECT_DOUBLE_TEXT" in result_expression \
            or "SQL_DIALECT_NUMBER_TERM" in result_expression:
        max_recursion = max_recursion - 1
        if max_recursion == 0:
            raise WrongSparqlStructure("Unexpected problem with SQL_DIALECT macros.")
        result_expression = re.sub(r'SQL_DIALECT_JSON_NUMBER{([^{}]*)}',
                                   lambda m: json_number(m, isSqlite), result_expression)
        result_expression = re.sub(r'SQL_DIALECT_DOUBLE_TEXT{([^{}]*)}',
                                   lambda m: double_text(m, isSqlite), result_expression)
        result_expression = re.sub(r'SQL_DIALECT_NUMBER_TERM{([^{}]*)}',
                                   lambda m: number_term(m, isSqlite), result_expression)
        if isSqlite:

            result_expression = re.sub(r'SQL_DIALECT_STRIP_IRI{([^{}]*)}',
                                       r"ltrim(rtrim(\1, '>'), '<')",
                                       result_expression)
            # One delimiter at each end, the text in between as it is.
            result_expression = re.sub(r'SQL_DIALECT_STRIP_TERM{([^{}]*)}',
                                       lambda m: "(SELECT CASE WHEN term LIKE '<%>' OR term LIKE '\"%\"' "
                                       "THEN substr(term, 2, length(term) - 2) "
                                       "WHEN substr(term, 1, 2) = '_:' THEN NULL ELSE term END "
                                       f"FROM (SELECT CAST({m.group(1)} AS TEXT) AS term))",
                                       result_expression)
            # The text of a string term; NULL for an IRI, a number or a blank node.
            result_expression = re.sub(r'SQL_DIALECT_STRING_OF_TERM{([^{}]*)}',
                                       lambda m: "(SELECT CASE WHEN term LIKE '\"%\"' "
                                       "THEN substr(term, 2, length(term) - 2) END "
                                       f"FROM (SELECT CAST({m.group(1)} AS TEXT) AS term))",
                                       result_expression)
            result_expression = result_expression.replace('SQL_DIALECT_CHAR_OPEN', "char(123)") \
                .replace('SQL_DIALECT_CHAR_CLOSE', "char(125)")
            result_expression = re.sub(r'SQL_DIALECT_STRIP_LITERAL{([^{}]*)}', r"trim(\1, '\"')",
                                       result_expression)
            # The number a text is, or NULL: what TRY_CAST is in Flink.
            result_expression = re.sub(r'SQL_DIALECT_NUMBER{([^{}]*)}',
                                       r"(CASE WHEN CAST(\1 AS TEXT) REGEXP '" + NUMBER_TEXT +
                                       r"' THEN CAST(\1 AS REAL) END)",
                                       result_expression)
            result_expression = re.sub(r'SQL_DIALECT_TIME_TO_MILLISECONDS{([^{}]*)}',
                                       r"CAST(julianday(\1) * 86400000 as INTEGER)",
                                       result_expression)
            # Canonical time serialization: ISO 8601 UTC with milliseconds and
            # 'Z'. Fixed-width, so lexical order equals chronological order --
            # which is what makes ISO strings a valid comparison domain.
            # julianday/strftime accept both the SQL (' ') and ISO ('T'/'Z')
            # input forms, so the macro is format-tolerant on the way in.
            result_expression = re.sub(r'SQL_DIALECT_ISO_TIMESTAMP{([^{}]*)}',
                                       r"(strftime('%Y-%m-%dT%H:%M:%f', \1) || 'Z')",
                                       result_expression)
            result_expression = result_expression.replace('SQL_DIALECT_CURRENT_TIMESTAMP', 'datetime()')
            result_expression = result_expression.replace('SQL_DIALECT_INSERT_ATTRIBUTES',
                                                          'INSERT OR REPLACE INTO attributes_insert_filter')
            result_expression = result_expression.replace('SQL_DIALECT_SQLITE_TIMESTAMP', 'CURRENT_TIMESTAMP')
            result_expression = re.sub(r'SQL_DIALECT_ATTRIBUTE_ID{([^{}]*)}',
                                       lambda m: "'" + attribute_id_suffix(m.group(1), sqlite=True) + "'",
                                       result_expression)
            result_expression = result_expression.replace('SQL_DIALECT_CAST', 'CAST')
            result_expression = horizon_window_macro(result_expression, True)
        else:
            result_expression = re.sub(r'SQL_DIALECT_STRIP_IRI{([^{}]*)}',
                                       r"REGEXP_REPLACE(CAST(\1 as STRING), '>|<', '')",
                                       result_expression)
            # One delimiter at each end, the text in between as it is.
            result_expression = re.sub(r'SQL_DIALECT_STRIP_TERM{([^{}]*)}',
                                       lambda m: f"COALESCE(REGEXP_EXTRACT(CAST({m.group(1)} as STRING), "
                                       "'(?s)^(?:<(?=.*>\\z)|\"(?=.*\"\\z))(.*).\\z', 1), "
                                       f"REGEXP_EXTRACT(CAST({m.group(1)} as STRING), '(?s)^(?!_:)(.*)\\z', 1))",
                                       result_expression)
            result_expression = re.sub(r'SQL_DIALECT_STRING_OF_TERM{([^{}]*)}',
                                       lambda m: f"REGEXP_EXTRACT(CAST({m.group(1)} as STRING), "
                                       "'(?s)^\"(.*)\"\\z', 1)",
                                       result_expression)
            result_expression = result_expression.replace('SQL_DIALECT_CHAR_OPEN', "CHR(123)") \
                .replace('SQL_DIALECT_CHAR_CLOSE', "CHR(125)")
            result_expression = re.sub(r'SQL_DIALECT_STRIP_LITERAL{([^{}]*)}',
                                       r"REGEXP_REPLACE(CAST(\1 as STRING), '\"', '')",
                                       result_expression)
            # By the same pattern as in SQLite: Java's parser also takes "5d" and " 5 ".
            result_expression = re.sub(r'SQL_DIALECT_NUMBER{([^{}]*)}',
                                       r"(CASE WHEN REGEXP(CAST(\1 AS STRING), '" + NUMBER_TEXT +
                                       r"') THEN TRY_CAST(\1 AS DOUBLE) END)",
                                       result_expression)
            # The REPLACE pair normalizes ISO 8601 input ('T' separator,
            # trailing 'Z') to the SQL form Flink's UNIX_TIMESTAMP and
            # TIMESTAMP cast understand; a TIMESTAMP column casts to the SQL
            # form already, so the pair is a no-op there.
            # normalizes ISO 8601 input ('T' separator, trailing 'Z') to the
            # SQL form Flink's time functions parse; no-op for the string
            # form a TIMESTAMP column casts to.
            flink_norm = r"REPLACE(REPLACE(TRY_CAST(\1 AS STRING), 'T', ' '), 'Z', '')"
            result_expression = re.sub(r'SQL_DIALECT_TIME_TO_MILLISECONDS{([^{}]*)}',
                                       r"1000 * UNIX_TIMESTAMP(" + flink_norm + r") + " +
                                       r"EXTRACT(MILLISECOND FROM TRY_CAST(" +
                                       flink_norm + r" as TIMESTAMP))",
                                       result_expression)
            # Canonical time serialization: ISO 8601 UTC with milliseconds and
            # 'Z' (see the sqlite branch). DATE_FORMAT has no reliable
            # millisecond pattern, so the milliseconds are appended from
            # EXTRACT, zero-padded.
            result_expression = re.sub(r'SQL_DIALECT_ISO_TIMESTAMP{([^{}]*)}',
                                       r"(DATE_FORMAT(TRY_CAST(" + flink_norm +
                                       r" AS TIMESTAMP), 'yyyy-MM-dd''T''HH:mm:ss.') || " +
                                       r"LPAD(CAST(EXTRACT(MILLISECOND FROM TRY_CAST(" +
                                       flink_norm +
                                       r" AS TIMESTAMP)) AS STRING), 3, '0') || 'Z')",
                                       result_expression)
            result_expression = result_expression.replace('SQL_DIALECT_CURRENT_TIMESTAMP',
                                                          'CURRENT_TIMESTAMP')
            result_expression = result_expression.replace('SQL_DIALECT_INSERT_ATTRIBUTES',
                                                          'INSERT into attributes_insert')
            result_expression = result_expression.replace(',SQL_DIALECT_SQLITE_TIMESTAMP', '')
            result_expression = re.sub(r'SQL_DIALECT_ATTRIBUTE_ID{([^{}]*)}',
                                       lambda m: "'" + attribute_id_suffix(m.group(1)) + "'",
                                       result_expression)
            result_expression = result_expression.replace('SQL_DIALECT_CAST', 'TRY_CAST')
            result_expression = horizon_window_macro(result_expression, False)
    return result_expression


def horizon_window_macro(expression, isSqlite):
    """SQL_DIALECT_HZ_WINDOW{name|ms}: the window of the attribute instances of
    name, of every attribute if name is empty (a variable predicate) (lib/horizon.py,
    bgp_translation_utils.replace_attributes_table_expression)."""
    def window(m):
        name, ms = m.group(1).rsplit('|', 1)
        return horizon.window({name or None: int(ms)}, isSqlite)
    return re.sub(r'SQL_DIALECT_HZ_WINDOW{([^{}]*)}', window, expression)


def refuse_json_payload(ctx, var):
    """A variable bound to the JSON payload of an attribute (ngsild:hasJSON) is passed to ifn:jsonNumber or
    tested with BOUND, which read its column themselves; any other use is refused."""
    if var in ctx.get('json_variables', ()):
        raise SparqlValidationFailed(f'?{create_varname(var)} is the JSON payload of an attribute (ngsild:hasJSON), \
which can only be passed to ifn:jsonNumber or tested with BOUND.')


def unwrap_variables(ctx, var):
    """unwrap variables for arithmetic operations
       ngsild variables are not touched except times variables
       rdf variables are assumed to be Simple Literals and are treatet
       as strings when not casted
    Args:
        ctx (hash): context
        var (Variable): RDFLib variable
    """
    refuse_json_payload(ctx, var)
    bounds = ctx['bounds']
    time_variables = ctx['time_variables']
    varname = create_varname(var)
    add_aggregate_var_to_context(ctx, varname)
    if varname not in bounds:
        raise SparqlValidationFailed(f'?{varname} is not bound here: no pattern the compiler could \
translate gives it a value.')

    if var in time_variables:
        return f"SQL_DIALECT_TIME_TO_MILLISECONDS{{{bounds[varname]}}}"
    return bounds[varname]


def wrap_ngsild_variable(ctx, var):
    """
    Wrap NGSI_LD variables into RDF
    e.g. if var is literal => '"' || bounds[var] || '"'
    if var is IRI => '<' || bounds[var] || '>'

    ctx: context containing property_variables, entity_variables, bounds
    var: variable
    """
    if not isinstance(var, rdflib.Variable):
        raise TypeError("NGSI-LD Wrapping of non-variables is not allowed.")
    refuse_json_payload(ctx, var)
    bounds = ctx['bounds']
    property_variables = ctx['property_variables']
    time_variables = ctx['time_variables']
    varname = create_varname(var)
    add_aggregate_var_to_context(ctx, varname)
    if varname not in bounds:
        raise SparqlValidationFailed(f'?{varname} is not bound here: no pattern the compiler could \
translate gives it a value.')
    if var in property_variables:
        if property_variables[var] == ANY_VALUE:
            return wrap_any_value(bounds[varname])
        if property_variables[var]:
            return "'<' || " + bounds[varname] + " || '>'"
        else:
            return "'\"' || " + bounds[varname] + " || '\"'"
    elif var in time_variables:
        if varname in bounds:
            # Times serialize and compare as ISO 8601 UTC strings
            # ('YYYY-MM-DDTHH:mm:ss.SSSZ'). The form is fixed-width, so
            # lexical comparison equals chronological comparison, and the
            # same representation lands in written attribute values --
            # one canonical time format from model to writeback. Millis
            # remain the domain of arithmetic only (unwrap_variables).
            return f"'\"' || SQL_DIALECT_ISO_TIMESTAMP{{{bounds[varname]}}} || '\"'"
    else:  # plain RDF variable
        return bounds[varname]


def split_statementsets(statementsets, max_map_size):
    grouped_strings = []  # This will hold the final list of grouped strings
    current_group = []    # Temporary list to hold the current group of strings
    current_size = 0       # Keep track of the total size of the current group

    for string in statementsets:
        string_size = len(string)  # Calculate the size of the current string

        # If adding the current string exceeds the max_map_size, save the current group
        if current_size + string_size > max_map_size and current_size > 0:
            grouped_strings.append(current_group)
            current_group = []    # Start a new group
            current_size = 0      # Reset the size counter for the new group

        # Add the current string to the group and update the size
        current_group.append(string)
        current_size += string_size

    # Don't forget to add the last group if it's not empty
    if current_group:
        grouped_strings.append(current_group)

    return grouped_strings


def create_constraint_yaml_table(connector, kafka, value, cdc=None):
    """
    Create a YAML table for constraints.
    If is_cdc is True, it creates a CDC table.
    """
    if cdc is None:
        return create_yaml_table(constraint_table_name, connector, constraint_table,
                                 constraint_table_primary_key, kafka, value)
    return create_yaml_table_cdc(constraint_table_name, connector, constraint_table,
                                 constraint_table_primary_key, cdc)


def create_constraint_sql_table(sql_dialect=SQL_DIALECT.SQLITE):
    return create_sql_table(constraint_table_name, constraint_table, constraint_table_primary_key,
                            sql_dialect)


def create_constraint_trigger_yaml_table(connector, kafka, value):
    return create_yaml_table(constraint_trigger_table_name,
                             connector,
                             constraint_trigger_table,
                             constraint_trigger_table_primary_key,
                             kafka, value)


def create_constraint_trigger_sql_table():
    return create_sql_table(constraint_trigger_table_name,
                            constraint_trigger_table,
                            constraint_trigger_table_primary_key,
                            SQL_DIALECT.SQLITE)


def create_constraint_combination_yaml_table(connector, kafka, value, cdc=None):
    """Create a YAML table for constraint combinations.

    Args:
        connector (Any): Connector configuration.
        kafka (Any): Kafka configuration.
        value (Any): Value configuration.
        cdc (Any, optional): CDC configuration. Defaults to None.

    Returns:
        dict: YAML table definition.
    """
    if cdc is None:
        return create_yaml_table(constraint_combination_table_name,
                                 connector,
                                 constraint_combination_table,
                                 constraint_combination_table_primary_key, kafka, value)

    return create_yaml_table_cdc(constraint_combination_table_name,
                                 connector,
                                 constraint_combination_table,
                                 constraint_combination_table_primary_key, cdc)


def create_constraint_combination_sql_table(sql_dialect=SQL_DIALECT.SQLITE):
    return create_sql_table(constraint_combination_table_name,
                            constraint_combination_table,
                            constraint_combination_table_primary_key,
                            sql_dialect)


def add_table_values(values, table, sqldialect, table_name, max_size=500):
    """
    Create a list of SQL insert statements, each with at most max_size rows.

    Args:
        values (list of dict): Each dict contains field names and values.
        table (list of dict): Table schema, each dict maps field name to type.
        sqldialect (SQL_DIALECT): SQL dialect to use.
        table_name (str): Name of the table.
        max_size (int): Maximum number of rows per statement.

    Returns:
        list of str: List of SQL insert statements.
    """
    statements = []
    total_values = len(values)
    for start in range(0, total_values, max_size):
        chunk = values[start:start + max_size]
        if sqldialect == SQL_DIALECT.SQLITE:
            statement = f'INSERT OR REPLACE INTO {table_name} VALUES'
        else:
            statement = f'INSERT INTO {table_name} VALUES'
        first_row = True
        for value in chunk:
            lcheck = {}
            for k, v in value.items():
                try:
                    datatype = next((typ[k] for typ in table if k in typ))
                except Exception:
                    print(f"Error: You provided a table field {k} which does not have a type in the given table \
schema {table}.")
                    datatype = "STRING"
                if sqldialect == SQL_DIALECT.POSTGRES:
                    # A NULL is cast to the column's own Postgres type, as
                    # create_sql_table declares it: Postgres has no assignment
                    # cast from text to bigint, so a `CAST (NULL as TEXT)` in
                    # an INTEGER column failed the whole INSERT (#1176). Other
                    # values stay quoted literals, which Postgres coerces to
                    # the column type.
                    null_type = postgres_type(datatype)
                    datatype = "TEXT"
                    if v is None:
                        lcheck[k] = f'CAST (NULL as {null_type})'
                        continue
                if v is None:
                    lcheck[k] = f'CAST (NULL as {datatype})'
                else:
                    if datatype in ("STRING", "TEXT"):
                        lcheck[k] = f"'{v}'"
                    else:
                        lcheck[k] = f"{v}"
            if first_row:
                first_row = False
            else:
                statement += ', '
            statement += '('
            first_col = True
            for col in table:
                col_name = next(iter(col))
                if first_col:
                    first_col = False
                else:
                    statement += ','
                statement += lcheck[col_name]
            statement += ')'
        statement += ';'
        statements.append(statement)
    return statements


_checks_index = {'checks': None, 'count': 0, 'last': None, 'by_id': {}}


def checks_with_id(constraint_checks, constraint_id):
    """
    The checks of `constraint_checks` whose id is `constraint_id`, in list order.

    The same as `[c for c in constraint_checks if c.get('id') == constraint_id]`
    without the scan: building a circuit looks members up once per node, and on
    a large package the scans took most of a build. The index follows the list as it grows -- a
    check's id is set before it is appended and never changes -- and is built
    again whenever the list is another one, or was shortened or rewritten.
    """
    index = _checks_index
    count = len(constraint_checks)
    if index['checks'] is not constraint_checks or count < index['count'] or \
            (index['count'] and constraint_checks[index['count'] - 1] is not index['last']):
        index.update(checks=constraint_checks, count=0, last=None, by_id={})
    by_id = index['by_id']
    for check in constraint_checks[index['count']:count]:
        by_id.setdefault(check.get('id'), []).append(check)
    if count:
        index['count'], index['last'] = count, constraint_checks[count - 1]
    return by_id.get(constraint_id, [])


def circuit_level_of(constraint_checks, member_ids):
    """
    Level of an internal circuit node: 1 + max(level of its members).

    Levels are assigned by LONGEST path from a leaf, so a node is never
    evaluated before every one of its members has been. The evaluator is
    unrolled once per level, which is what keeps the whole thing expressible
    without recursion.
    """
    levels = [check['circuit_level'] for member in set(member_ids)
              for check in checks_with_id(constraint_checks, member)]
    return 1 + max(levels, default=0)


def init_constraint_check():
    check = {}
    # `operation` is NULL for leaf constraints and holds the boolean connective
    # ('OR', 'AND', 'NOT', 'XONE') for internal nodes of the constraint circuit.
    # `circuit_level` is 0 for leaves and 1 + max(level of members) for internal
    # nodes, so the evaluator can be unrolled one statement per level.
    check["operation"] = None
    check["circuit_level"] = 0
    check["instanceScoped"] = 0
    check["scopeConstraintId"] = None
    check["targetClass"] = None
    for column in path_columns():
        check[column] = None
    check["propertyClass"] = None
    check["propertyNodetype"] = None
    check["attributeType"] = None
    check["maxCount"] = None
    check["minCount"] = None
    check["severity"] = None
    check["minExclusive"] = None
    check["maxExclusive"] = None
    check["minInclusive"] = None
    check["maxInclusive"] = None
    check["minLength"] = None
    check["maxLength"] = None
    check["pattern"] = None
    check["ins"] = None
    check["datatypes"] = None
    check["hasValue"] = None
    check["hasValueType"] = None
    check["eventName"] = None
    check["message"] = None
    return check


# Formats Oxigraph parses natively, by rdflib's name for them.
OXIGRAPH_FORMATS = {'turtle': 'ox-turtle', 'nt': 'ox-nt', 'nt11': 'ox-nt11', 'ntriples': 'ox-ntriples',
                    'xml': 'ox-xml', 'trig': 'ox-trig', 'nquads': 'ox-nquads'}


def load_graph(*sources):
    """An Oxigraph-backed graph holding the triples of `sources` (files).

    Turtle and the other formats Oxigraph knows are read by its native parser:
    on a 12 MB knowledge file 0.6 s instead of 8 s for rdflib's. The triples
    are the same -- the Oxigraph store normalises literals ("x" is
    "x"^^xsd:string) whichever parser feeds it, and each source gets fresh
    blank nodes either way. Oxigraph is stricter than rdflib, so a file it
    rejects is read again, from scratch, with rdflib's parser.
    """
    graph = Graph(store="Oxigraph")
    try:
        for source in sources:
            _parse_source(graph, source, strict=True)
    except SyntaxError:
        graph = Graph(store="Oxigraph")
        for source in sources:
            _parse_source(graph, source, strict=False)
    return graph


def _parse_source(graph, source, strict):
    """Parse one file into `graph`.

    A JSON-LD file is read with its plain numbers as JSON-LD 1.1 types them
    (lib/jsonld_numbers.py): rdflib alone would make a plain 80.0 a double,
    which neither the standard nor Flink does. Other files go to Oxigraph's
    parser when `strict` and it knows the format, else to rdflib's.
    """
    fmt = rdflib.util.guess_format(str(source))
    if fmt == 'json-ld':
        data, base = read_jsonld(source)
        graph.parse(data=data, format='json-ld', base=base, publicID=base)
    elif strict:
        graph.parse(source, format=OXIGRAPH_FORMATS.get(fmt, fmt))
    else:
        graph.parse(source)


def with_canonical_blank_nodes(graph):
    """`graph` (Oxigraph-backed) with canonical blank-node labels.

    A parser names blank nodes at random, so a table written from the graph --
    the RDF table holds its labels -- differed between two builds of the same
    knowledge, and so did every deployment of it. Oxigraph canonicalises the
    labels in well under a second for 200,000 triples: the same triples give
    the same labels, whatever the parser chose and in which order the files
    came. (The labels may change with the Oxigraph version, which is pinned.)
    """
    # oxrdflib keeps an rdflib graph's triples in a named graph of its store,
    # named after the graph (to_ox(graph)); read and write exactly those.
    # Here and not at the top: checking a query (lib/query_check.py) needs neither.
    import pyoxigraph
    from oxrdflib._converter import to_ox

    triples = graph.store._inner.quads_for_pattern(None, None, None, to_ox(graph))
    dataset = pyoxigraph.Dataset(pyoxigraph.Quad(q.subject, q.predicate, q.object) for q in triples)
    dataset.canonicalize(pyoxigraph.CanonicalizationAlgorithm.UNSTABLE)
    result = Graph(store="Oxigraph")
    name = to_ox(result)
    result.store._inner.extend(pyoxigraph.Quad(q.subject, q.predicate, q.object, name) for q in dataset)
    return result


def union_graph(*graphs):
    """A new Oxigraph-backed graph holding the triples of all `graphs`.

    The same triples as `Graph(store="Oxigraph")` += each graph, blank nodes
    included, but an Oxigraph-backed graph is copied inside Oxigraph: += turns
    every term into an rdflib term and back, 5 s for a 200,000-triple
    knowledge graph, where this takes a fraction of a second. Any other graph
    is added with +=.
    """
    import pyoxigraph
    from oxrdflib import OxigraphStore
    from oxrdflib._converter import to_ox

    result = Graph(store="Oxigraph")
    name = to_ox(result)
    for graph in graphs:
        if isinstance(graph.store, OxigraphStore):
            quads = graph.store._inner.quads_for_pattern(None, None, None, to_ox(graph))
            result.store._inner.extend(pyoxigraph.Quad(q.subject, q.predicate, q.object, name)
                                       for q in quads)
        else:
            result += graph
    return result


# This creates a transitive closure of all OWL.TransitiveProperty elements given in the ontology
# plus rdfs:subClassOf. In addition is makes sure that every rdfs:Class and owl:Class are reflexive
def transitive_closure(g):
    closure_graph = union_graph(g)

    # Ensure rdfs:subClassOf is defined as an OWL.TransitiveProperty if it is not already defined
    if (RDFS.subClassOf, RDF.type, OWL.TransitiveProperty) not in closure_graph:
        closure_graph.add((RDFS.subClassOf, RDF.type, OWL.TransitiveProperty))

    # Handle subClassOf separately
    # Add reflexive subClassOf relationships for all classes
    for s in closure_graph.subjects(predicate=RDFS.subClassOf):
        if (s, RDFS.subClassOf, s) not in closure_graph:
            closure_graph.add((s, RDFS.subClassOf, s))
    # and the classes it names only as a superclass
    for s in set(closure_graph.objects(predicate=RDFS.subClassOf)):
        if isinstance(s, rdflib.URIRef) and (s, RDFS.subClassOf, s) not in closure_graph:
            closure_graph.add((s, RDFS.subClassOf, s))

    # Add reflexive subClassOf relationships for every element of type rdfs:Class and owl:Class
    for s in closure_graph.subjects(predicate=RDF.type, object=RDFS.Class):
        if (s, RDFS.subClassOf, s) not in closure_graph:
            closure_graph.add((s, RDFS.subClassOf, s))
    for s in closure_graph.subjects(predicate=RDF.type, object=OWL.Class):
        if (s, RDFS.subClassOf, s) not in closure_graph:
            closure_graph.add((s, RDFS.subClassOf, s))

    # Handle other transitive properties
    transitive_properties = set(closure_graph.subjects(predicate=RDF.type, object=OWL.TransitiveProperty))
    for prop in transitive_properties:
        # Use a queue for BFS for each transitive property
        queue = deque(closure_graph.triples((None, prop, None)))
        visited = set(queue)

        while queue:
            s1, _, o1 = queue.popleft()

            # Find all objects that o1 is related to via the same property
            for _, _, o2 in closure_graph.triples((o1, prop, None)):
                if (s1, prop, o2) not in visited:
                    # Add new inferred triple
                    closure_graph.add((s1, prop, o2))
                    queue.append((s1, prop, o2))
                    visited.add((s1, prop, o2))

    # Handle generalization of rdf:Bag/rdf:Container
    for bag in closure_graph.subjects(predicate=RDF.type, object=RDF.Bag):
        # Add rdf:Bag and rdfs:Container types
        closure_graph.add((bag, RDF.type, RDFS.Container))

        # Collect all rdf:_n properties (e.g., rdf:_1, rdf:_2, etc.)
        members = []
        for p, o in closure_graph.predicate_objects(subject=bag):
            if p.startswith(str(RDF) + "_"):
                members.append(o)
                # Ensure all values are xsd:string literals
                if not isinstance(o, Literal) or o.datatype != XSD.string:
                    closure_graph.set((bag, p, Literal(str(o), datatype=XSD.string)))

        # Add rdfs:member relationships
        if members:
            closure_graph.add((bag, RDFS.member, Literal(members[0], datatype=XSD.string)))
            for member in members[1:]:
                closure_graph.add((bag, RDFS.member, Literal(member, datatype=XSD.string)))

    return closure_graph


def rdf_list_to_pylist(graph, head):
    """
    Recursively convert an RDF Collection (starting at `head`)
    into a Python list. If an element is itself a blank‐node list,
    recurse; otherwise, convert Literals/URIs to str.
    """
    if not isinstance(head, BNode) and head != RDF.nil:
        # allow returning of potentially wrong list elements to allow
        # debugging
        return head
    py_list = []
    if head == RDF.nil:
        # empty list
        return py_list
    if not isinstance(head, BNode):
        raise TypeError("Head of RDF list must be a blank node or RDF.nil")
    col = Collection(graph, head)
    for item in col:
        if isinstance(item, BNode) and (item, RDF.first, None) in graph:
            # nested list
            py_list.append(rdf_list_to_pylist(graph, item))
        else:
            # leaf node: Literal or URIRef
            if isinstance(item, Literal):
                py_list.append(item.toPython())
            else:
                # you can choose .n3(), .toPython(), or str(item) for URIs
                py_list.append(str(item))
    return py_list


def attribute_id_suffix(name, datasetId='@none', sqlite=False):
    """The id an attribute must carry to BE the attribute the platform already
    knows, rather than a second one beside it.

    A rule writing an attribute back has to name it exactly as its other writer
    does. attributes_view partitions on (id, datasetId), so two spellings land
    as two rows and a [1,1] property is reported as "Found 2" for a value that
    exists once. Measured: the rule wrote urn:cartridge:1\\<full IRI> while the
    bridge wrote urn:cartridge:1\\6fb7b362d0a8eebcf7344a43, and isUsedUntil was
    counted twice.

    The two readers spell it differently, so this does too. Flink reads what
    debeziumBridge.js wrote, which hashes everything after the urn prefix --
    sha256("<name>\\<datasetId>") truncated to kafkaBridge.hashlength. The
    SQLite oracle reads what create_ngsild_models.py wrote, which keeps the
    parts verbatim. Both are computed here rather than in SQL, because name and
    datasetId are known while generating and neither dialect needs a hash.
    """
    if sqlite:
        return f'\\{name}\\{datasetId}'
    hashed = hashlib.sha256(f'{name}\\{datasetId}'.encode()).hexdigest()
    return '\\' + hashed[:attribute_hash_length]

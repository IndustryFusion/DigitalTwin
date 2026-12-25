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

from rdflib import Graph, Literal, RDF, RDFS, BNode, URIRef
from rdflib.collection import Collection
from rdflib.namespace import SH
import decimal
import hashlib
import math
import os
import ruamel.yaml
from jinja2 import Template
from lib.utils import get_full_path_of_shacl_property, NGSILD, UnsupportedShape

import lib.configs as configs
import lib.utils as utils
import lib.shape_rows as shape_rows
import lib.shared_joins as shared_joins


MAX_SUBPROPERTY_DEPTH = utils.MAX_SUBPROPERTY_DEPTH
# Read the join chain of the property and the relationship statement once for all constraint kinds instead of
# once per kind (lib/shared_joins.py). On by default; create_sql_checks_from_shacl.py --no-shared-joins or
# SHACL2FLINK_SHARED_JOINS=0 switch back to one branch per kind.
SHARED_JOINS = os.environ.get('SHACL2FLINK_SHARED_JOINS', '1') not in ('0', 'false')
# How many statements of the last translate() read their join chain once; the build writes it for the deploy test,
# which compares it with the running job's plan.
SHARED_STATEMENTS = 0
# Join aliases for the attribute chain, outermost first. B and E are what the
# first two levels have always been called, so a two-level model's generated
# SQL keeps the same shape.
ATTRIBUTE_ALIASES = ('B', 'E', 'F', 'G', 'H', 'I', 'J', 'K')


def shape_message(g, shape):
    """
    The sh:message a shape gives for its own violations, if any.

    SHACL lets an author replace the generated explanation. Only the shape's
    own message is used -- a message on a nested value shape explains that
    shape, not this one. sh:node resolution copies a referenced shape's message
    onto the referring node, which is how the OPC UA ValueRank messages arrive
    here.
    """
    message = g.value(shape, SH.message)
    return str(message) if message is not None else None


def set_attribute_path(check, paths, property_path):
    """
    Spread an attribute path across the constraint's path columns.

    `paths` runs innermost-first, the columns outermost-first, and the columns
    beyond this constraint's own depth stay NULL -- which is what makes the
    deeper joins fall through for it.
    """
    chain = [property_path] + list(paths[1:])
    for column, path in zip(utils.path_columns(), reversed(chain)):
        check[column] = path


def attribute_level_context(filter_deleted=False):
    """
    The SQL that walks an entity down to the attribute a constraint is about.

    Attribute nesting is resolved by one LEFT JOIN of attributes_view per
    level, each hanging off the previous one's id. That join chain was written
    out by hand for exactly two levels, which is the only reason a third was
    rejected -- nothing about the semantics stops at two. Generating it means
    the depth limit is a number rather than a rewrite.

    A constraint declares its own depth by leaving the deeper path columns
    NULL: `name = NULL` never matches, so the unused joins contribute nothing
    and the COALESCEs fall through to the deepest level that did match.
    """
    columns = utils.path_columns()
    aliases = ATTRIBUTE_ALIASES[:len(columns)]

    def deepest(column):
        """
        The attribute at the constraint's DECLARED depth -- not the deepest
        join that happened to match.

        COALESCE(F, E, B) reads the innermost row that exists, so a constraint
        naming a sub-attribute silently fell back to the PARENT's values when
        that sub-attribute was absent. A1 compensated by refusing such rows
        outright, which made a missing sub-attribute invisible -- and a
        sh:minCount on one could never fire, which is the case it exists to
        catch.

        Selecting by declared depth instead lets the row through with NULLs.
        Every value check is guarded on `index`/`attr_typ` being non-NULL, so
        none of them fire on it; the count checks have no such guard and see
        the zero they are supposed to see.
        """
        if len(aliases) <= 1:
            return f'{aliases[0]}.`{column}`' if aliases else f'`{column}`'
        branches = ' '.join(
            f'WHEN D.`{columns[level]}` IS NOT NULL THEN {aliases[level]}.`{column}`'
            for level in range(len(columns) - 1, 0, -1))
        return f'CASE {branches} ELSE {aliases[0]}.`{column}` END'

    def dataset_index(expression):
        return (f"CASE WHEN {expression} = '@none' THEN '0' "
                f"ELSE {expression} END")

    joins = []
    for level, (column, alias) in enumerate(zip(columns, aliases)):
        parent = 'IS NULL' if level == 0 else f'= {aliases[level - 1]}.id'
        deleted = f' and COALESCE({alias}.`deleted`, false) = false' \
            if filter_deleted else ''
        joins.append(
            f'LEFT JOIN attributes_view AS {alias} ON D.`{column}` = {alias}.name '
            f'and {alias}.entityId = A.id and {alias}.parentId {parent}{deleted}')

    value_paths = ', '.join(f"'{path}'" for path in sorted(VALUE_PATH_ATTRIBUTE_TYPES))

    effective_path = 'COALESCE(' + ', '.join(
        f'D.`{column}`' for column in reversed(columns)) + ')'

    # Every level above the innermost one, rendered as `path[index] ==> `. A
    # level is part of the parent path only when a deeper one exists.
    parent_path = ' || '.join(
        f"CASE WHEN D.`{columns[level + 1]}` IS NULL THEN '' "
        f"ELSE D.`{columns[level]}` || '[' || "
        f"{dataset_index(f'{aliases[level]}.`datasetId`')} || '] ==> ' END"
        for level in range(len(columns) - 1))

    # The attribute instance a row is about, as the chain of its datasetIds
    # from the top attribute down to the constraint's declared depth:
    # `[a]` for an instance of a top-level attribute, `[a][b]` for an
    # instance of its sub-attribute. A circuit node over the values of an
    # attribute is judged per instance (#1106), and a member row applies to
    # every instance its chain is a prefix of. A count is about the instances
    # of its parent, so it carries the parent's chain: '' at the top level,
    # which applies to every instance of the entity.
    def instance_term(level, declared_column):
        return (f"CASE WHEN D.`{declared_column}` IS NULL THEN '' ELSE '[' || "
                f"COALESCE({dataset_index(f'{aliases[level]}.`datasetId`')}, '') "
                f"|| ']' END")

    instance_chain = ' || '.join(
        instance_term(level, columns[level]) for level in range(len(columns)))
    parent_instance_chain = ' || '.join(
        instance_term(level, columns[level + 1])
        for level in range(len(columns) - 1)) or "''"

    return {
        'attribute_joins': '\n            '.join(joins),
        'deepest': deepest,
        'effective_path': effective_path,
        'parent_path': parent_path,
        'instance_chain': instance_chain,
        'parent_instance_chain': parent_instance_chain,
        'print_path': f"{effective_path} || '[' || "
                      f"{dataset_index(deepest('datasetId'))} || ']'",
        # An absent sub-ATTRIBUTE must still yield a row when its PARENT is
        # present -- that is exactly what a sh:minCount on it has to see, and
        # requiring the join to match made the violation invisible.
        #
        # Two cases must stay excluded. If the parent is absent there are no
        # value nodes for the child to be missing from, so the parent's own
        # count owns that failure and firing here would double-report it. And
        # a value PATH names how to read the parent's value, never a row of
        # its own, so its join can never match and a count over it would
        # report every conforming attribute as missing.
        'level_guard': ' and '.join(
            f'(D.`{columns[level]}` IS NULL or {aliases[level]}.id is not NULL'
            f' or ({aliases[level - 1]}.id is not NULL'
            f' and D.`{columns[level]}` NOT IN ({value_paths})))'
            for level in range(1, len(columns))) or 'true',
    }


# Distinguishes a property node's own parameters from the members of a
# connective on the same node, so the two never land in the same circuit group.
OWN_PARAMS_SUFFIX = '#ownparams'
# SHACL names its logical constraint components this way, and every leaf alert
# is already <sourceConstraintComponent>(<resultPath>). Circuit nodes were the
# one place that departed from it, by substituting a build artifact.
CONNECTIVE_COMPONENTS = {'OR': 'OrConstraintComponent',
                         'AND': 'AndConstraintComponent',
                         'XONE': 'XoneConstraintComponent',
                         'NOT': 'NotConstraintComponent'}


def circuit_event_name(operation, focus):
    """
    Stable identity for a circuit node's alert.

    Derived from the operator and what it constrains, never from the
    constraint id: ids are positional, so inserting one shape renumbered
    every alert after it. The alert key is what Alerta resolves against, so a
    rename leaves the old alert with no producer to clear it.

    Deliberately independent of the constraint's CONTENTS, which makes it more
    stable than a hash would be -- retuning sh:minInclusive keeps the name, and
    keeps the alert.
    """
    component = CONNECTIVE_COMPONENTS.get(operation, 'LogicalConstraintComponent')
    # A blank node is not a name: its id is a parser artifact and changes
    # between runs, so it would be worse than no discriminator at all.
    if focus is None or isinstance(focus, BNode):
        return component
    return f'{component}({focus})'


# Connectives that can fire when NONE of their members fired. These cannot be
# evaluated from the (sparse) trigger rows alone and need the focus-node
# universe re-joined. OR and AND are monotone and do not.
ABSENCE_FIRING_OPERATIONS = ('NOT', 'XONE')

# sh:or, sh:and and sh:xone all take an RDF list of shapes, so the extraction
# pattern is shared and ?connective says which one matched.
CONNECTIVE_OPERATION = {
    str(SH['or']): 'OR',
    str(SH['and']): 'AND',
    str(SH.xone): 'XONE',
    str(SH['not']): 'NOT',
}


def connective_operation(connective):
    """Map a SHACL connective predicate onto a circuit operation.

    No connective is a conjunction: every shape beside another on a node must
    hold. Folded as OR, two value shapes of one property alerted only when an
    instance violated both, and per instance (#1106) not even when two
    instances violated one each.
    """
    if connective is None:
        return 'AND'
    return CONNECTIVE_OPERATION.get(str(connective), 'OR')


yaml = ruamel.yaml.YAML()

# Marker stored in constraint_table.attributeType for sh:inversePath count
# constraints. It is deliberately NOT an NGSI-LD attribute type IRI: the focus
# node of an inverse constraint has no attribute of its own -- the counted
# rows belong to OTHER entities -- so none of the attribute-shaped templates
# may ever pick these rows up, and each of them selects on a genuine NGSI-LD
# type IRI.
INVERSE_RELATIONSHIP_TYPE = 'inverse-relationship'

alerts_bulk_table = configs.alerts_bulk_table_name
alerts_bulk_table_object = configs.alerts_bulk_table_object_name
constraint_table_name = configs.constraint_table_name
constraint_trigger_table_name = configs.constraint_trigger_table_name
constraint_combination_table_name = configs.constraint_combination_table_name

sparql_get_all_relationships = """
SELECT ?nodeshape ?targetclass ?inheritedTargetclass ?propertypath ?mincount ?maxcount ?attributeclass ?severitycode ?property ?innerOr ?connective ?ownparams ?clause ?innerconnective
where {
    ?nodeshape a sh:NodeShape .
    ?nodeshape sh:targetClass ?targetclass .
    ?inheritedTargetclass rdfs:subClassOf* ?targetclass .
    ?nodeshape (sh:property|(sh:or|sh:and|sh:xone)/rdf:rest*/rdf:first|sh:not)+ ?property .
    ?property sh:path ?propertypath .
    { VALUES ?connective { sh:or sh:and sh:xone }
      ?property ?connective ?outerOr .
      ?outerOr rdf:rest*/rdf:first ?clause . }
    UNION
    { BIND(sh:not AS ?connective)
      ?property sh:not ?clause . }
    UNION
    ## No connective: the property node IS the clause. See the note in
    ## sparql_get_all_properties.
    { ?property sh:path ?propertypath .
      FILTER EXISTS { ?property (sh:minCount|sh:maxCount|sh:nodeKind|sh:property) ?ownparam }
      BIND(?property AS ?clause)
      BIND(true AS ?ownparams) }
        OPTIONAL{?clause sh:maxCount ?maxcount ; }
        OPTIONAL{?clause sh:minCount ?mincount ; }
        OPTIONAL{?clause sh:severity ?severity . ?severity rdfs:label ?severitycode .}
        ?clause     sh:property    ?innerProp .
        { VALUES ?innerconnective { sh:or sh:and sh:xone }
          ?innerProp sh:path ngsi-ld:hasObject ;
              ?innerconnective   ?innerOr .
          ?innerOr rdf:rest*/rdf:first ?innerclause . }
        UNION
        { BIND(sh:not AS ?innerconnective)
          ?innerProp sh:path ngsi-ld:hasObject ;
              sh:not ?innerclause . }
        UNION
        { ?innerProp sh:path ngsi-ld:hasObject .
          FILTER NOT EXISTS { ?innerProp (sh:or|sh:and|sh:xone|sh:not) ?anyinnerconnective }
          BIND(?innerProp AS ?innerclause) }
        OPTIONAL { ?innerclause sh:class ?attributeclass ; }
}
order by ?inhertiedTargetclass
"""  # noqa: E501

# The inverse of an NGSI-LD relationship: which entities point AT this one.
#
# NGSI-LD does not store a relationship as one triple. `filter hasCartridge
# cartridge` is really `filter hasCartridge _:b` plus `_:b hasObject
# cartridge`, so a bare `[ sh:inversePath hasCartridge ]` matches nothing --
# nothing points at the cartridge with that predicate. The spelling that
# means what the author intends, and that the reference engine agrees with,
# walks both hops back:
#
#     sh:path ( [ sh:inversePath ngsi-ld:hasObject ]
#               [ sh:inversePath iff:hasCartridge ] )
#
# which is the same explicitness the FORWARD relationship shapes already
# require of a value shape. The bare form is rejected by unsupported_shapes
# rather than quietly given the meaning it does not have.
#
# The focus node is the REFERENCED entity and the value nodes are the
# referring entities, so none of the attribute-walking machinery above
# applies: matched at the top level of the node shape, no connectives
# descended -- an inverse count is a statement about the focus node, not a
# branch of an attribute shape.
sparql_get_all_inverse_relationships = """
SELECT ?nodeshape ?targetclass ?inheritedTargetclass ?inversepath ?mincount ?maxcount ?severitycode ?property
where {
    ?nodeshape a sh:NodeShape .
    ?nodeshape sh:targetClass ?targetclass .
    ?inheritedTargetclass rdfs:subClassOf* ?targetclass .
    ?nodeshape sh:property ?property .
    ?property sh:path ?pathlist .
    ?pathlist rdf:first ?objectstep .
    ?objectstep sh:inversePath ngsi-ld:hasObject .
    ?pathlist rdf:rest ?rest .
    ?rest rdf:first ?attributestep .
    ?rest rdf:rest rdf:nil .
    ?attributestep sh:inversePath ?inversepath .
    FILTER(isIRI(?inversepath))
    OPTIONAL { ?property sh:maxCount ?maxcount . }
    OPTIONAL { ?property sh:minCount ?mincount . }
    OPTIONAL { ?property sh:severity ?severity . ?severity rdfs:label ?severitycode . }
}
order by ?inheritedTargetclass
"""  # noqa: E501

sparql_get_all_properties = """
SELECT
    ?nodeshape ?targetclass ?inheritedTargetclass ?propertypath ?mincount ?maxcount ?attributeclass ?nodekind
    ?minexclusive ?maxexclusive ?mininclusive ?maxinclusive ?minlength ?maxlength ?pattern ?severitycode ?property ?valuepath ?innerOr ?hasValue ?connective ?ownparams ?clause ?innerconnective
    (GROUP_CONCAT(CONCAT('"', ?in, '"'); separator=',') as ?ins)
    (GROUP_CONCAT(?datatype; separator=',') as ?datatypes)
where {
    ?nodeshape a sh:NodeShape .
    ?nodeshape sh:targetClass ?targetclass .
    ?inheritedTargetclass rdfs:subClassOf* ?targetclass .
    ?nodeshape (sh:property|(sh:or|sh:and|sh:xone)/rdf:rest*/rdf:first|sh:not)+ ?property .
      ## First-level property. sh:or, sh:and and sh:xone are all an RDF list of
      ## shapes, so one pattern covers them; ?connective carries which it was.
  ?property sh:path ?propertypath .
    { VALUES ?connective { sh:or sh:and sh:xone }
      ?property ?connective ?outerOr .
      ?outerOr rdf:rest*/rdf:first ?clause . }
    UNION
    { BIND(sh:not AS ?connective)
      ?property sh:not ?clause . }
    UNION
    ## The property node's OWN parameters. They are conjoined with any
    ## connective, never a member of it, so they are collected under a separate
    ## group (?ownparams) and published as an independent constraint. When there
    ## is no connective at all this is the only arm that matches, and the node
    ## simply IS the clause -- which is what a shape looks like as written. The
    ## former normalisation pass existed only to wrap that in a singleton sh:or
    ## so the two patterns above could match it.
    ## NOTE: ?property must be re-bound INSIDE the arm. UNION arms are evaluated
    ## independently of the patterns preceding them, so a FILTER here would
    ## otherwise see ?property unbound and match every triple in the graph.
    { ?property sh:path ?propertypath .
      FILTER EXISTS { ?property (sh:minCount|sh:maxCount|sh:nodeKind|sh:property) ?ownparam }
      BIND(?property AS ?clause)
      BIND(true AS ?ownparams) }
    OPTIONAL { ?clause  sh:minCount ?mincount ; }
    OPTIONAL { ?clause sh:maxCount ?maxcount ; }
    OPTIONAL { ?clause sh:severity ?severity . ?severity rdfs:label ?severitycode .}
    ?clause     sh:property    ?innerProp .
    ## Same three cases again one level down, for the value shape. Its
    ## connective gets its own circuit node rather than being folded into the
    ## property's -- see the two-level grouping in translate().
    { VALUES ?innerconnective { sh:or sh:and sh:xone }
      ?innerProp sh:path ?valuepath ;
          ?innerconnective   ?innerOr .
      ?innerOr rdf:rest*/rdf:first ?innerclause . }
    UNION
    { BIND(sh:not AS ?innerconnective)
      ?innerProp sh:path ?valuepath ;
          sh:not ?innerclause . }
    UNION
    { ?innerProp sh:path ?valuepath .
      FILTER NOT EXISTS { ?innerProp (sh:or|sh:and|sh:xone|sh:not) ?anyinnerconnective }
      BIND(?innerProp AS ?innerclause) }
    FILTER(?valuepath = ngsi-ld:hasValue || ?valuepath = ngsi-ld:hasValueList || ?valuepath = ngsi-ld:hasJSON)
    ## Value parameters may sit on the value shape itself or on the branch of a
    ## connective inside it -- `sh:nodeKind sh:Literal` beside `sh:or (datatype
    ## a) (datatype b)` is the common case. Both are read: the branch binds
    ## first and the value shape fills in whatever the branch did not set, so a
    ## parameter written next to a connective is never lost.
    OPTIONAL { ?innerclause sh:minExclusive ?minexclusive ; }
    OPTIONAL { ?innerProp   sh:minExclusive ?minexclusive ; }
    OPTIONAL { ?innerclause sh:maxExclusive ?maxexclusive ; }
    OPTIONAL { ?innerProp   sh:maxExclusive ?maxexclusive ; }
    OPTIONAL { ?innerclause sh:minInclusive ?mininclusive ; }
    OPTIONAL { ?innerProp   sh:minInclusive ?mininclusive ; }
    OPTIONAL { ?innerclause sh:maxInclusive ?maxinclusive ; }
    OPTIONAL { ?innerProp   sh:maxInclusive ?maxinclusive ; }
    OPTIONAL { ?innerclause sh:minLength ?minlength ; }
    OPTIONAL { ?innerProp   sh:minLength ?minlength ; }
    OPTIONAL { ?innerclause sh:maxLength ?maxlength ; }
    OPTIONAL { ?innerProp   sh:maxLength ?maxlength ; }
    OPTIONAL { ?innerclause sh:pattern ?pattern ; }
    OPTIONAL { ?innerProp   sh:pattern ?pattern ; }
    ## sh:in is one flat list. Not (rdf:rest*/rdf:first)+: that walks on from
    ## each member, and rdflib takes a falsy one (0, false, "") for an unbound
    ## subject -- sh:in ( 0 1 2 ) then held the members of every list in the
    ## graph.
    OPTIONAL { ?innerclause sh:in/rdf:rest*/rdf:first ?in ; }
    OPTIONAL { ?innerProp   sh:in/rdf:rest*/rdf:first ?in ; }
    OPTIONAL { ?innerclause sh:hasValue ?hasValue ; }
    OPTIONAL { ?innerProp   sh:hasValue ?hasValue ; }
    OPTIONAL { ?innerclause sh:class ?attributeclass ; }
    OPTIONAL { ?innerProp   sh:class ?attributeclass ; }
    OPTIONAL { ?innerclause sh:nodeKind ?nodekind ; }
    OPTIONAL { ?innerProp   sh:nodeKind ?nodekind ; }
    OPTIONAL { ?innerclause sh:or/rdf:rest*/rdf:first ?dtShape  . ?dtShape sh:datatype ?datatype .}
    OPTIONAL { ?innerclause sh:property/sh:or/rdf:rest*/rdf:first ?dtShape  . ?dtShape sh:datatype ?datatype .}
    OPTIONAL { ?innerclause sh:datatype ?datatype ; }
    OPTIONAL { ?innerProp   sh:datatype ?datatype ; }
    ## The datatype of a LIST ELEMENT. It sits on a nested sh:property whose
    ## sh:path is a path EXPRESSION -- ([sh:zeroOrMorePath rdf:rest] rdf:first)
    ## -- rather than a plain predicate, which is what distinguishes it from a
    ## sub-attribute. Without these two arms the element datatype never reached
    ## constraint_table at all, so "a list of integers" compiled to "is a JSON
    ## array" and a list of strings satisfied it.
    OPTIONAL { ?innerclause sh:property ?elemShape . ?elemShape sh:path ?elemPath .
               FILTER(isBlank(?elemPath)) . ?elemShape sh:datatype ?datatype . }
    OPTIONAL { ?innerProp   sh:property ?elemShape . ?elemShape sh:path ?elemPath .
               FILTER(isBlank(?elemPath)) . ?elemShape sh:datatype ?datatype . }
}
GROUP BY ?nodeshape ?targetclass ?propertypath ?mincount ?maxcount ?attributeclass ?nodekind
    ?minexclusive ?maxexclusive ?mininclusive ?maxinclusive ?minlength ?maxlength ?pattern ?severitycode ?inheritedTargetclass ?property ?valuepath ?innerOr ?hasValue ?connective ?ownparams ?clause ?innerconnective
order by ?inheritedTargetclass
"""  # noqa: E501
sql_check_relationship_base = """
            INSERT {% if sqlite %}OR REPlACE{% endif %} INTO {{alerts_bulk_table}}
            WITH {{ focus_ctes }}A1 as (
                    SELECT A.id AS this,
                        A.`type` as typ,
                        -- Deleted entities stay in A1 and carry the flag, so
                        -- that a count of zero can be told apart from an
                        -- entity that is gone. Read it in the value checks
                        -- directly and in the counts as an aggregate -- never
                        -- as a grouping key. See
                        -- sql_check_relationship_property_count.
                        IFNULL(A.`deleted`, false) as edeleted,
                        C.`type` AS entity,
                        G.subject AS foundClass,
                        {{ deepest('type') }} AS link,
                        {{ deepest('nodeType') }} as nodeType,
                        {{ deepest('deleted') }} as `adeleted`,
                        {{ deepest('datasetId') }} as `index`,
                        {{ instance_chain }} as `instance`,
                        {{ parent_instance_chain }} as `parentInstance`,
                        D.targetClass as targetClass,
                        {{ effective_path }} as propertyPath,
                        {{ parent_path }} as parentPath,
                        {{ print_path }} as printPath,
                        D.propertyClass as propertyClass,
                        D.attributeType as attributeType,
                        D.maxCount as maxCount,
                        D.minCount as minCount,
                        D.severity as severity,
                        D.id as constraint_id
                    FROM {% if focus_view %}{{ focus_view }}{% else %}{{target_class}}_view{% endif %} AS A JOIN {{constraint_table}} as D ON A.`type` = D.targetClass
            {{ attribute_joins }}
                    LEFT JOIN {{target_class}}_view AS C ON {{ deepest('attributeValue') }} = C.id and COALESCE(C.`deleted`, false) = false
                    -- The target's CLASS, not merely its existence. C alone
                    -- answers "does the referenced entity exist", which is a
                    -- weaker question than sh:class asks: a relationship
                    -- pointing at an entity that exists but is of the wrong
                    -- class satisfied the check, because `entity` was
                    -- non-null. The knowledge closure materialises
                    -- rdfs:subClassOf transitively, so one lookup decides
                    -- whether the target's type IS the required class or a
                    -- subclass of it, and inheritance keeps working.
                    LEFT JOIN {{rdf_table_name}} as G ON G.subject = '<' || C.`type` || '>'
                        and G.predicate = '<http://www.w3.org/2000/01/rdf-schema#subClassOf>'
                        and G.object = '<' || D.propertyClass || '>'
                    WHERE {{ level_guard }} and D.attributeType = 'https://uri.etsi.org/ngsi-ld/Relationship'
            )
"""  # noqa: E501

sql_check_relationship_property_class = """
            {% set constraint_cond%}
            NOT edeleted AND NOT IFNULL(adeleted, false) AND link IS NOT NULL
            AND (entity IS NULL OR (entity <> propertyClass AND foundClass IS NULL))
            {% endset %}
            {#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    'ClassConstraintComponent(' || `parentPath` || `printPath` || ')'
{%- endset %}{#
#}{% set text -%}
    'Model validation for relationship ' || `propertyPath` || ' failed for '|| this || '. Relationship not linked to existing entity of type ' ||  `propertyClass` || '.'
{%- endset %}{#
#}{% set where -%}
    A1.propertyClass IS NOT NULL and `index` IS NOT NULL and {{ constraint_cond }}
{%- endset %}{#
#}SELECT this AS resource,
                {{ event }} AS event,
                `constraint_id` as constraint_id,
                true as triggered,
                `severity` AS severity,
                {{ text }}
                    as `text`
                {%- if sqlite %}
                ,CURRENT_TIMESTAMP
                {%- endif %}
    , `instance` AS `instance`
            FROM A1 WHERE {{ where }}
"""  # noqa: E501

# A count of zero means two different things and the count alone cannot tell
# them apart: an entity that is alive and has lost its mandatory attribute MUST
# alert, and an entity that has been deleted MUST NOT. Only `edeleted`
# separates them, so the check has to read it.
#
# It must not be a GROUPING KEY, which is how it was written originally: on
# Flink a deleted entity then MIGRATES its rows from group (id, false) to group
# (id, true) rather than emptying the first, and muting the new group says
# nothing about the old one. That group is only retracted once every row it
# holds is retracted, and an hour of state TTL is enough for those retractions
# to stop arriving, so the alert outlives the entity. Worse, a retraction
# landing in a group whose accumulator was rebuilt from fewer rows drives the
# SUM NEGATIVE and the entity is reported as having "-1 relationships" -- a
# value this expression cannot produce in batch, which is why the SQLite oracle
# agreed throughout.
#
# Filtering deleted entities out of A1 instead was worse still, because it made
# correctness depend on the rows DISAPPEARING and a retraction propagating
# through a LEFT JOIN and a COUNT(DISTINCT). Measured: deleting the kms model in
# Scorpio raised thirteen CountConstraint alerts that never cleared, with every
# row-level check -- all of which carry `NOT edeleted` -- correctly silent. The
# attributes were gone and the count went on being evaluated for the entity.
#
# So: read `edeleted`, but as an AGGREGATE in the HAVING. The group is keyed the
# same whether the entity is alive or deleted, so nothing migrates and no
# accumulator is rebuilt; and the alert is suppressed by re-evaluating the same
# group rather than by waiting for its rows to vanish.
#
# It has to be read INSIDE the counted expression as well, not only in the
# HAVING. The HAVING decides whether to report; the CASE decides what is
# counted. With rows for a deleted incarnation left in A1 and only `adeleted`
# tested, those rows went on contributing to the SUM, and deleting a model and
# reinstalling it under the same ids reported "Found 2 relationships" for
# relationships that exist exactly once -- measured on hasCartridge, hasFilter
# and hasXXXWorkpiece, where tsdb held a single row per attribute. A count must
# count live data only.
#
# The accumulator must never expire: once it has, the next input for that
# group is a RETRACTION with nothing to subtract from, so it is dropped in
# silence and the constraint can neither fire nor clear (measured with
# per-vertex counters while the job ran with a state TTL). The job sets no
# state TTL; the views are live-only, so a deleted entity's rows are retracted
# and its groups empty instead of accumulating.
sql_check_relationship_property_count = """
            {# What is counted, and how; a shared join chain (lib/shared_joins.py) counts a column of its own. -#}
            {% set counted_case %}CASE WHEN NOT edeleted AND NOT COALESCE(adeleted, FALSE) AND link IS NOT NULL THEN 1 ELSE 0 END{% endset %}{#
#}{% set relationship_count %}SUM({{ counted_column or counted_case }}){% endset %}{#
#}{% set constraint_cond %}
            (MAX(CASE WHEN edeleted THEN 1 ELSE 0 END) = 0 AND
            ({{ relationship_count }} > SQL_DIALECT_CAST(`maxCount` AS INTEGER)
                                            OR {{ relationship_count }} < SQL_DIALECT_CAST(`minCount` AS INTEGER)))
            {% endset %}
            {#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    'CountConstraintComponent(' || `parentPath` || `propertyPath` || ')'
{%- endset %}{#
#}{% set text -%}
    'Model validation for relationship ' || `propertyPath` || ' failed for ' || this || '. Found ' ||
                            SQL_DIALECT_CAST({{ relationship_count }} AS STRING) || ' relationships instead of [' || IFNULL(`minCount`, '0') || ', ' || IFNULL(`maxCount`, '*') || ']!'
{%- endset %}{#
#}{% set where -%}
    `minCount` is NOT NULL or `maxCount` is NOT NULL
{%- endset %}{#
#}SELECT this AS resource,
                {{ event }} AS event,
                `constraint_id` as constraint_id,
                true as triggered,
                `severity` AS severity,
               {{ text }}
                    as `text`
                {%- if sqlite %}
                ,CURRENT_TIMESTAMP
                {%- endif %}
    , `parentInstance` AS `instance`
            FROM A1 WHERE {{ where }}
            GROUP BY this, propertyPath, maxCount, minCount, severity, constraint_id, parentPath, parentInstance
            HAVING {{ constraint_cond }}
"""  # noqa: E501

# The inverse count: for each focus entity, the number of DISTINCT live
# entities referring to it through the forward relationship. DISTINCT is
# SHACL semantics, not fan-out hygiene -- the value nodes of an inverse path
# are a SET of referring nodes, so a referrer carrying two attribute
# instances of the relationship still counts once.
#
# Everything the forward count learned the hard way applies unchanged (see
# sql_check_relationship_property_count): `edeleted` is read as an AGGREGATE,
# never a grouping key; deletion flags are read INSIDE the counted expression
# as well, so only live references are counted -- with one more liveness flag
# than the forward count, `redeleted`, because a reference here has two
# owners: the attribute row (adeleted) and the REFERRING entity (redeleted),
# and a deleted referrer whose attribute rows have not been swept must not
# keep a violation alive. The accumulator and the join inputs must never
# expire (the job sets no state TTL), both load-bearing for retraction.
#
# One streaming property is unique to the inverse form: the GROUP KEY is the
# attribute VALUE, so re-pointing a reference MIGRATES rows between groups.
# That migration is the intended semantics -- the retraction of the old row
# lands in the old focus node's group and clears its violation, the insert
# lands in the new one's -- and it is exactly why the accumulator must not
# expire: an expired accumulator would drop that retraction in silence and
# freeze the violation on the old focus node forever.
sql_check_inverse_relationship_count = """
            INSERT {% if sqlite %}OR REPlACE{% endif %} INTO {{alerts_bulk_table}}
            WITH A1 as (
                    SELECT
                        A.id AS this,
                        IFNULL(A.`deleted`, false) as edeleted,
                        R.`entityId` as referrer,
                        COALESCE(R.`deleted`, false) as adeleted,
                        IFNULL(RE.`deleted`, false) as redeleted,
                        D.propertyPath as propertyPath,
                        D.maxCount as maxCount,
                        D.minCount as minCount,
                        D.severity as severity,
                        D.id as constraint_id
                    FROM {{target_class}}_view AS A JOIN {{constraint_table}} as D ON A.`type` = D.targetClass
                    LEFT JOIN attributes_view AS R ON R.name = D.propertyPath
                        and R.`attributeValue` = A.id and R.parentId IS NULL
                        and R.`type` = 'https://uri.etsi.org/ngsi-ld/Relationship'
                    LEFT JOIN {{target_class}}_view AS RE ON RE.id = R.`entityId`
                    WHERE D.attributeType = '{{ inverse_marker }}'
            )
            {%- set live_referrers %}COUNT(DISTINCT CASE WHEN NOT edeleted AND NOT adeleted AND NOT redeleted THEN referrer ELSE NULL END){% endset %}
            SELECT this AS resource,
                'CountConstraintComponent(^' || `propertyPath` || ')' AS event,
                `constraint_id` as constraint_id,
                true as triggered,
                `severity` AS severity,
                'Model validation for inverse relationship ^' || `propertyPath` || ' failed for ' || this || '. Found ' ||
                    SQL_DIALECT_CAST({{ live_referrers }} AS STRING) || ' referring entities instead of [' || IFNULL(`minCount`, '0') || ', ' || IFNULL(`maxCount`, '*') || ']!'
                    as `text`
                {%- if sqlite %}
                ,CURRENT_TIMESTAMP
                {%- endif %}
    , '' AS `instance`
            FROM A1 WHERE `minCount` is NOT NULL or `maxCount` is NOT NULL
            GROUP BY this, propertyPath, maxCount, minCount, severity, constraint_id
            HAVING MAX(CASE WHEN edeleted THEN 1 ELSE 0 END) = 0 AND
                ({{ live_referrers }} > SQL_DIALECT_CAST(`maxCount` AS INTEGER)
                 OR {{ live_referrers }} < SQL_DIALECT_CAST(`minCount` AS INTEGER));
"""  # noqa: E501

sql_check_relationship_nodeType = """
            {#- '@blank': see sql_check_property_nodeType -#}
            {% set node_type %}{% if sqlite %}REPLACE(nodeType, '@blank', '@value'){% else %}nodeType{% endif %}{% endset %}
            {% set constraint_cond %}
            NOT edeleted AND NOT IFNULL(`adeleted`, false) AND (nodeType <> '{{ property_nodetype }}'  OR link <> attributeType)
            {% endset %}
            {#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    'NodeKindConstraintComponent(' || `parentPath` || `printPath` || ')'
{%- endset %}{#
#}{% set text -%}
    'Model validation for relationship ' || `propertyPath` || ' failed for ' || this || '. Either NodeType '|| {{ node_type }} || ' is not an IRI or type is not a Relationship.'
{%- endset %}{#
#}{% set where -%}
    `index` IS NOT NULL AND {{ constraint_cond }}
{%- endset %}{#
#}SELECT this AS resource,
                {{ event }} AS event,
                `constraint_id` as constraint_id,
                true as triggered,
                `severity` AS severity,
                {{ text }}
                    as `text`
                {%- if sqlite %}
                ,CURRENT_TIMESTAMP
                {%- endif %}
    , `instance` AS `instance`
            FROM A1 WHERE {{ where }}
"""  # noqa: E501

# The propertyNodetype of a row that holds only the datatypes of a value shape
# without sh:nodeKind (#1097). It is not a node kind: only the datatype check
# reads it, and the node kind check must not.
DATATYPE_ONLY = '@datatype'
# What such a row sees as the type of a value that is no literal.
NOT_A_LITERAL = '@no-literal'

# The classes every node of the knowledge is an instance of: the classes it is
# typed with and each of their superclasses. sh:class asks for a value that is
# an instance of the class or of a subclass of it (SHACL 4.1.1), and the
# knowledge types a node with its most specific class only -- an OPC UA node
# is a uacore:Object, and the shape asks for a uacore:Node. Looking up the
# rdf:type triple alone reported every such value as not of the class.
#
# The knowledge closure materialises rdfs:subClassOf, so one join reaches every
# superclass; the direct type is listed as well, for a class the knowledge
# never declares. A node typed with several classes reaches a superclass on
# several paths, and a join against them all would give one row per path, so
# they are grouped to one row per (node, class): the base keeps one
# row per attribute, and the lookup stays a key lookup as the rdf:type triple
# was. The knowledge is static and, like every input, never expires.
sql_class_member_ctes = """rdf_type_closure AS (
                SELECT T.subject AS subject, S.object AS object
                FROM {{rdf_table_name}} AS T
                JOIN {{rdf_table_name}} AS S ON S.subject = T.object
                    AND S.predicate = '<http://www.w3.org/2000/01/rdf-schema#subClassOf>'
                WHERE T.predicate = '<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>'
                UNION ALL
                SELECT subject, object FROM {{rdf_table_name}}
                WHERE predicate = '<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>'
            ),
            rdf_class_members AS (
                SELECT subject, object
                FROM rdf_type_closure
                GROUP BY subject, object
            ),
            """  # noqa: E501

sql_check_property_iri_base = """
INSERT {% if sqlite %} OR REPlACE{% endif %} INTO {{alerts_bulk_table}}
WITH {{ focus_ctes }}{{ class_member_ctes }}A1 AS (SELECT A.id as this,
                   A.`type` as typ,
                   -- Carried, not filtered; see sql_check_relationship_base.
                   IFNULL(A.`deleted`, false) as edeleted,
                   {{ deepest('attributeValue') }} as val,
                   {{ deepest('nodeType') }} as nodeType,
                   {{ deepest('type') }} as attr_typ,
                   {{ deepest('deleted') }} as `adeleted`,
                   -- A value that is no literal has no datatype: NOT_A_LITERAL for a
                   -- datatype-only row (#1097). Told here, for every check of a
                   -- type, and not in the datatype check alone: Flink keeps one
                   -- deduplication of the attributes, with its joins, per set of
                   -- columns the checks read, and a set of its own costs another.
                   CASE WHEN D.propertyNodetype = 'DATATYPE_ONLY' AND {{ deepest('nodeType') }} <> '@value' THEN 'NOT_A_LITERAL'
                        ELSE {{ deepest('valueType') }} END as `valueType`,
                   C.subject as foundVal,
                   C.object as foundClass,
                   {{ deepest('datasetId') }} as `index`,
                   {{ instance_chain }} as `instance`,
                   {{ parent_instance_chain }} as `parentInstance`,
                   {{ effective_path }} as propertyPath,
                   {{ parent_path }} as parentPath,
                   {{ print_path }} as printPath,
                   D.propertyClass as propertyClass,
                   IFNULL(D.propertyNodetype, 'null') as propertyNodetype,
                   D.attributeType as attributeType,
                   D.maxCount as maxCount,
                   D.minCount as minCount,
                   D.severity as severity,
                   D.minExclusive as minExclusive,
                   D.maxExclusive as maxExclusive,
                   D.minInclusive as minInclusive,
                   D.maxInclusive as maxInclusive,
                   D.minLength as minLength,
                   D.maxLength as maxLength,
                   D.`pattern` as `pattern`,
                   D.ins as ins,
                   D.datatypes as datatypes,
                   D.hasValue as hasValue,
                   D.hasValueType as hasValueType,
                   D.id as constraint_id
                   FROM {% if focus_view %}{{ focus_view }}{% else %}`{{target_class}}_view`{% endif %} AS A JOIN {{constraint_table}} as D ON A.`type` = D.targetClass
            {{ attribute_joins }}
            -- An instance of the class or of a subclass; see sql_class_member_ctes.
            LEFT JOIN rdf_class_members as C ON C.subject = '<' || {{ deepest('attributeValue') }} || '>'
                and C.object = '<' || D.propertyClass || '>'
             WHERE {{ level_guard }} and (attributeType IS NULL or attributeType IN ('https://uri.etsi.org/ngsi-ld/Property', 'https://uri.etsi.org/ngsi-ld/ListProperty', 'https://uri.etsi.org/ngsi-ld/JsonProperty'))
            )
""".replace('DATATYPE_ONLY', DATATYPE_ONLY).replace('NOT_A_LITERAL', NOT_A_LITERAL)  # noqa: E501

# `edeleted` is read as an aggregate here too, and is not a grouping key -- see
# sql_check_relationship_property_count for what both alternatives cost.
#
# The count is COUNT(DISTINCT `index`) -- the number of distinct datasetIds
# carrying a live attribute, which IS the number of instances, an NGSI-LD
# attribute being (entity, name, datasetId).
#
# It used to be SUM(DISTINCT CASE WHEN ... THEN 1 ELSE 0 END). Every term of
# that is 0 or 1, and summing the DISTINCT values of a set drawn from {0, 1}
# is at most 1 -- so the count could never exceed one however many instances
# existed, and sh:maxCount on a Property could never fire at all. It reported
# the shape as satisfied, which is why nothing noticed. Counting datasetIds
# instead also survives the join fan-out that the DISTINCT was there to
# absorb: one attribute matched by several sub-property joins still counts
# once.
sql_check_property_count = """
{#- What is counted, and how; a shared join chain (lib/shared_joins.py) counts a column of its own. -#}
{%- set counted_case %}CASE WHEN NOT edeleted AND NOT COALESCE(adeleted, FALSE) and attr_typ IS NOT NULL THEN `index` ELSE NULL END{% endset %}{#
#}{% set instance_count %}COUNT(DISTINCT {{ counted_column or counted_case }}){% endset %}
{% set constraint_cond%}
    (MAX(CASE WHEN edeleted THEN 1 ELSE 0 END) = 0 AND
    ({{ instance_count }} > SQL_DIALECT_CAST(`maxCount` AS INTEGER)
                                    OR {{ instance_count }} < SQL_DIALECT_CAST(`minCount` AS INTEGER)))
{% endset %}
{#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    'CountConstraintComponent(' || `parentPath` || `propertyPath` || ')'
{%- endset %}{#
#}{% set text -%}
    'Model validation for Property ' || `propertyPath` || ' failed for ' || this || '. Found ' ||
                            SQL_DIALECT_CAST({{ instance_count }} AS STRING) || ' properties instead of [' || IFNULL(`minCount`, '0') || ', ' || IFNULL(`maxCount`, '*') || ']!'
{%- endset %}{#
#}{% set where -%}
    `minCount` is NOT NULL or `maxCount` is NOT NULL
{%- endset %}{#
#}SELECT this AS resource,
    {{ event }} AS event,
    `constraint_id` as constraint_id,
    true as triggered,
    `severity` AS severity,
   {{ text }}
        as `text`
        {% if sqlite %}
        ,CURRENT_TIMESTAMP
        {% endif %}
    , `parentInstance` AS `instance`
FROM A1  WHERE {{ where }}
GROUP BY this, typ, propertyPath, minCount, maxCount, severity, constraint_id, parentPath, parentInstance
HAVING {{ constraint_cond }}
"""  # noqa: E501

sql_check_property_iri_class = """
{% set constraint_cond%}
NOT edeleted AND attr_typ IS NOT NULL AND NOT IFNULL(adeleted, false) AND (val is NULL OR foundVal is NULL)
{% endset %}

{#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    'ClassConstraintComponent(' || `parentPath` || `printPath` || ')'
{%- endset %}{#
#}{% set text -%}
    'Model validation for Property ' || `propertyPath` || ' failed for ' || this || '. Invalid value ' || IFNULL(val, 'NULL')  || ' not type of ' || `propertyClass` || '.'
{%- endset %}{#
#}{% set where -%}
    propertyNodetype = '@id' and propertyClass IS NOT NULL and `index` IS NOT NULL AND {{ constraint_cond }}
{%- endset %}{#
#}SELECT this AS resource,
    {{ event }} AS event,
    `constraint_id` as constraint_id,
    true as triggered,
    `severity` AS severity,
    {{ text }}
        as `text`
        {% if sqlite %}
        ,CURRENT_TIMESTAMP
        {% endif %}
    , `instance` AS `instance`
FROM A1  WHERE {{ where }}
"""  # noqa: E501

sql_check_property_nodeType = """
{#- Only the SQLite model reader writes '@blank' (#1097). This check reads it as
    the '@value' it was, so it gives the verdict it gave. -#}
{% set node_type %}{% if sqlite %}REPLACE(`nodeType`, '@blank', '@value'){% else %}`nodeType`{% endif %}{% endset %}
{% set constraint_cond%}
NOT edeleted AND NOT IFNULL(adeleted, false)
  AND ({{ node_type }} <> `propertyNodetype` OR attr_typ <> attributeType)
{% endset %}
{#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    'NodeKindConstraintComponent(' || `parentPath` || `printPath` || ')'
{%- endset %}{#
#}{% set text -%}
    'Model validation for Property ' || `propertyPath` || ' failed for ' || this || '. Node is not ' ||
            'of nodetype "' || {{ node_type }} || '" or not of attribute type "' || attributeType || '"'
{%- endset %}{#
#}{% set where -%}
    `propertyNodetype` <> 'null' and `propertyNodetype` <> '@datatype' and `index` IS NOT NULL AND {{ constraint_cond }}
{%- endset %}{#
#}SELECT this AS resource,
    {{ event }} AS event,
    `constraint_id` as constraint_id,
    true as triggered,
    `severity` AS severity,
    {{ text }}
        as `text`
        {% if sqlite %}
        ,CURRENT_TIMESTAMP
        {% endif %}
    , `instance` AS `instance`
-- A1 coerces a NULL propertyNodetype to the STRING 'null' (see the IFNULL in
-- sql_check_property_iri_base), so `IS NOT NULL` never excludes anything here.
-- A constraint that spans attribute types -- e.g. a count beneath an
-- sh:or(hasValue, hasValueList) -- carries no nodeKind at all, and comparing a
-- real nodeType against the sentinel reported every valid value as a NodeKind
-- violation. Test against the sentinel, not against NULL.
-- '@datatype' is no node kind either (DATATYPE_ONLY).
FROM A1 WHERE {{ where }}
"""  # noqa: E501

sql_check_property_minmax = """
-- Comparability is decided by the lexical form, not by the declared type, and
-- that is deliberate. SHACL compares with the SPARQL operators, where a string
-- and a number are incomparable and the bound counts as violated; pyshacl
-- reports eight such violations in test5 that we do not. But NGSI-LD payloads
-- carry numbers as JSON strings all the time -- height "100", weight "10000"
-- in the kms models -- and reading the declared type strictly would raise a
-- range violation on ordinary data. A value that parses as a number is
-- compared as one. See tests/pyshacl-compare/expected-divergences.txt.
-- Whether it parses is decided by one pattern on both targets
-- (the NUMBER macro of lib/utils.py): SQLite's CAST reads 'abc' as 0, where Flink's TRY_CAST
-- finds no number. Only a value that is no number is "not comparable" (#1266).
{% set constraint_cond%}
NOT edeleted AND NOT IFNULL(adeleted, false) AND attr_typ IS NOT NULL AND (SQL_DIALECT_NUMBER{val} is NULL or NOT (SQL_DIALECT_NUMBER{val} {{ operator }} SQL_DIALECT_CAST(`{{ comparison_value }}` AS DOUBLE)) )
{% endset %}
{% set constraint_cond2%}
typ IS NOT NULL AND attr_typ IS NOT NULL AND NOT (SQL_DIALECT_NUMBER{val} {{ operator }} SQL_DIALECT_CAST( `{{ comparison_value }}` as DOUBLE) )
{% endset %}
{#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    '{{minmaxname}}ConstraintComponent(' || `parentPath` || `printPath` || ')'
{%- endset %}{#
#}{% set text -%}
    CASE WHEN SQL_DIALECT_NUMBER{val} IS NULL
        THEN 'Model validation for Property ' || `propertyPath` || ' failed for ' || this || '. Value ' || IFNULL(val, 'NULL') || ' not comparable with ' || `{{ comparison_value }}` || '.'
        ELSE 'Model validation for Property ' || `propertyPath` || ' failed for ' || this || '. Value ' || IFNULL(val, 'NULL') || ' is not {{ operator }} ' || `{{ comparison_value }}` || '.'
        END
{%- endset %}{#
#}{% set where -%}
    `{{ comparison_value}}` IS NOT NULL and `index` IS NOT NULL AND ({{ constraint_cond }} OR {{ constraint_cond2 }})
{%- endset %}{#
#}SELECT this AS resource,
 {{ event }} AS event,
    `constraint_id` as constraint_id,
    true as triggered,
    `severity` AS severity,
    {{ text }} as `text`
        {% if sqlite %}
        ,CURRENT_TIMESTAMP
        {% endif %}
    , `instance` AS `instance`
FROM A1 where {{ where }}
"""  # noqa: E501

sql_check_string_length = """
{% set constraint_cond%}
NOT edeleted  AND NOT IFNULL(adeleted, false) AND attr_typ IS NOT NULL AND {%- if sqlite %} LENGTH(val) {%- else  %} CHAR_LENGTH(val) {%- endif %} {{ operator }} SQL_DIALECT_CAST(`{{ comparison_value }}` AS INTEGER)
{% endset %}
{#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    '{{minmaxname}}ConstraintComponent(' || `parentPath` || `printPath` || ')'
{%- endset %}{#
#}{% set text -%}
    'Model validation for Property ' || `propertyPath` || ' failed for ' || this || '. Length of ' || IFNULL(val, 'NULL') || ' is {{ operator }} ' || `{{ comparison_value }}` || '.'
{%- endset %}{#
#}{% set where -%}
    `{{ comparison_value }}` IS NOT NULL and `index` IS NOT NULL AND {{ constraint_cond }}
{%- endset %}{#
#}SELECT this AS resource,
 {{ event }} AS event,
    `constraint_id` as constraint_id,
    true as triggered,
    `severity` AS severity,
    {{ text }}
         as `text`
        {% if sqlite %}
        ,CURRENT_TIMESTAMP
        {% endif %}
    , `instance` AS `instance`
FROM A1 WHERE {{ where }}
"""  # noqa: E501

sql_check_literal_pattern = """
{% set constraint_cond%}
NOT edeleted AND NOT IFNULL(adeleted, false) AND attr_typ IS NOT NULL AND {%- if sqlite %} NOT (val REGEXP `pattern`) {%- else  %} NOT REGEXP(val, `pattern`) {%- endif %}
{% endset %}
{#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    '{{validationname}}ConstraintComponent(' || `parentPath` || `printPath` || ')'
{%- endset %}{#
#}{% set text -%}
    'Model validation for Property ' || `propertyPath` || ' failed for ' || this || '. Value ' || IFNULL(val, 'NULL') || ' does not match pattern ' || `pattern`
{%- endset %}{#
#}{% set where -%}
    `pattern` IS NOT NULL and `index` IS NOT NULL AND {{ constraint_cond }}
{%- endset %}{#
#}SELECT this AS resource,
 {{ event }} AS event,
    `constraint_id` as constraint_id,
    true as triggered,
    `severity` AS severity,
    {{ text }}
         as `text`
        {% if sqlite %}
        ,CURRENT_TIMESTAMP
        {% endif %}
    , `instance` AS `instance`
FROM A1 WHERE {{ where }}
"""  # noqa: E501

# sh:in: `ins` lists the members as "lexical"^^datatype (shape_rows.in_token).
# A value is in the list when its lexical form matches a member's and -- if
# the attribute declares a datatype -- so does the datatype: SHACL compares
# RDF terms, so 1, 1.0 and "1" are three different values. A value that
# declares none is read by its lexical form alone, as sh:datatype reads it
# (the bridge sets valueType only when the message carries an @type).
# The test is a case-sensitive substring search -- `,"<value>"^^` plus
# `<datatype>,` when there is one -- not LIKE: SQLite's LIKE ignores case, so
# the SQLite checks let 'on' through where Flink rejected it. INSTR(haystack,
# needle) means the same in both dialects. Not POSITION(needle IN haystack):
# Flink's parser accepts no || concatenation (nor a parenthesised expression)
# as its first operand, the statement set fails to deploy, and only the Flink
# deployment notices -- SQLite has no POSITION.
sql_check_literal_in = """
{% set constraint_cond%}
NOT edeleted AND NOT IFNULL(adeleted, false) AND attr_typ IS NOT NULL AND NOT INSTR(',' || `ins` || ',',
    ',"' || replace(replace(val, '\\', '\\\\'), '"', '\\\"') || '"^^' || COALESCE(`valueType` || ',', '')) > 0
{% endset %}
{#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    '{{constraintname}}(' || `parentPath` || `printPath` || ')'
{%- endset %}{#
#}{% set text -%}
    'Model validation for Property ' || `propertyPath` || ' failed for ' || this || '. Value ' || IFNULL(val, 'NULL') || ' is not allowed.'
{%- endset %}{#
#}{% set where -%}
    `ins` IS NOT NULL and `index` IS NOT NULL AND {{ constraint_cond }}
{%- endset %}{#
#}SELECT this AS resource,
 {{ event }} AS event,
    `constraint_id` as constraint_id,
    true as triggered,
    `severity` AS severity,
    {{ text }}
        as `text`
        {% if sqlite %}
        ,CURRENT_TIMESTAMP
        {% endif %}
    , `instance` AS `instance`
FROM A1 where {{ where }}
"""  # noqa: E501

# Element datatypes for a list, matched against the serialised array. Both
# dialects emit compact JSON for a list -- json.dumps(separators=(',', ':'))
# and JSON.stringify agree -- so the elements can be matched positionally.
# `( ... )?` makes an empty list satisfy every datatype vacuously.
LIST_ELEMENT_PATTERNS = (
    ('integer', r'^\[(-?[0-9]+(,-?[0-9]+)*)?\]$'),
    ('double', r'^\[(-?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?'
               r'(,-?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?)*)?\]$'),
    ('boolean', r'^\[((true|false)(,(true|false))*)?\]$'),
    ('string', r'^\[("(\\.|[^"\\])*"(,"(\\.|[^"\\])*")*)?\]$'),
)


def list_element_checks(sqlite):
    """
    Whether every element of the serialised list matches its declared datatype.

    The argument order of REGEXP is NOT the same in both dialects, and getting
    it wrong fails silently rather than erroring. SQLite follows the SQL
    convention that `X REGEXP Y` is regexp(Y, X), so its function takes
    (pattern, subject); Flink's REGEXP(str, regex) takes (subject, pattern).
    Calling SQLite's with (subject, pattern) compiles the VALUE as a pattern,
    which for a list like ["abc","def"] is a valid character class -- so it
    matched everything and the check passed on every input.

    The scalar datatype checks and sh:pattern already branch on the dialect for
    exactly this reason; this generates the same distinction for lists.
    """
    terms = []
    for name, pattern in LIST_ELEMENT_PATTERNS:
        iri = f'http://www.w3.org/2001/XMLSchema#{name}'
        match = f"`val` REGEXP '{pattern}'" if sqlite \
            else f"REGEXP(`val`, '{pattern}')"
        terms.append(f"(datatypes LIKE '%{iri}%' AND {match})")
    return '\n    OR '.join(terms)


sql_check_literal_datatypes = r"""
{%set common_datatypes%}
(datatypes LIKE '%http://www.w3.org/2001/XMLSchema#double%' OR
 datatypes LIKE '%http://www.w3.org/2001/XMLSchema#boolean%' OR
 datatypes LIKE '%http://www.w3.org/2001/XMLSchema#integer%' OR
 datatypes LIKE '%http://www.w3.org/2001/XMLSchema#string%'
)
{%endset%}

{#- xsd:double (#958, specification shacl2flink/literal-datatypes).
    Without a declared type the text decides, as JSON-LD 1.1 types a plain
    number: a double has a decimal point or an exponent (1.5e-7 has both).
    That covers both readers of a plain number -- Flink gets the bridge's
    JavaScript text (80.0 arrives as 80, 1e21 as 1e+21), SQLite the reading
    of lib/jsonld_numbers.py -- and strings, which are judged by their text.
    A whole number is an integer, 0 included: there is no exception for it.
    Declared as xsd:double, any number is one, 80 included: Flink gets the
    bridge's text 80 for {"@value": 80.0, "@type": "xsd:double"}.
    The type is compared through IFNULL: NULL = '...' is NULL, not false, and
    one NULL inside NOT ( ... OR ... ) turns the whole check NULL, so a string
    such as "80" was never reported. -#}
{#- The last two arms are for a list that also names another datatype, such as
    xsd:decimal or rdf:langString (#1097): a value declared with it satisfies
    the list as it satisfies that datatype alone, and the bridge passes no type
    on for a language-tagged string. A declared boolean may be written 1 or 0,
    and a declared double INF, -INF or NaN. They hold for every row, with or
    without sh:nodeKind, now that a connective over the values is judged per
    instance (#1106). -#}
{% set undeclared_double %}^[+-]?(?:\d+\.\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)${% endset %}
{% set any_number %}^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?${% endset %}
{% set check_datatypes %}
(datatypes LIKE '%http://www.w3.org/2001/XMLSchema#double%' AND (
        (`valueType` IS NULL AND {%- if sqlite %} `val` REGEXP '{{ undeclared_double }}' {%- else %}
        REGEXP(val, '{{ undeclared_double }}') {%- endif %})
     OR (IFNULL(`valueType`, '') = 'http://www.w3.org/2001/XMLSchema#double' AND {%- if sqlite %} `val` REGEXP '{{ any_number }}' {%- else %}
        REGEXP(val, '{{ any_number }}') {%- endif %})))
    OR (datatypes LIKE '%http://www.w3.org/2001/XMLSchema#integer%' AND COALESCE(`valueType`, 'http://www.w3.org/2001/XMLSchema#integer') = 'http://www.w3.org/2001/XMLSchema#integer'
        AND {%- if sqlite %} `val` REGEXP '^[+-]?\d+$' {%- else %}
        REGEXP(val, '^[+-]?\d+$') {%- endif %})
    OR (datatypes LIKE '%http://www.w3.org/2001/XMLSchema#boolean%' AND COALESCE(`valueType`, 'http://www.w3.org/2001/XMLSchema#boolean') = 'http://www.w3.org/2001/XMLSchema#boolean'
        AND {%- if sqlite %} `val`  REGEXP '^(?i:true|false)$' {%- else %}
        REGEXP(val, '^(?i:true|false)$'){%- endif %})
    OR (datatypes LIKE '%http://www.w3.org/2001/XMLSchema#double%'
        AND IFNULL(`valueType`, '') = 'http://www.w3.org/2001/XMLSchema#double'
        AND LOWER(`val`) IN ('inf', '+inf', '-inf', 'nan'))
    OR (datatypes LIKE '%http://www.w3.org/2001/XMLSchema#boolean%' AND IFNULL(`valueType`, '') = 'http://www.w3.org/2001/XMLSchema#boolean'
        AND `val` IN ('1', '0'))
    OR (datatypes LIKE '%http://www.w3.org/2001/XMLSchema#string%' AND COALESCE(`valueType`, 'http://www.w3.org/2001/XMLSchema#string') = 'http://www.w3.org/2001/XMLSchema#string')
    OR (IFNULL(`valueType`, '') NOT IN ('', 'http://www.w3.org/2001/XMLSchema#double', 'http://www.w3.org/2001/XMLSchema#boolean',
                                        'http://www.w3.org/2001/XMLSchema#integer', 'http://www.w3.org/2001/XMLSchema#string')
        AND INSTR(',' || datatypes || ',', ',' || IFNULL(`valueType`, '') || ',') > 0)
    OR (`valueType` IS NULL AND datatypes LIKE '%http://www.w3.org/1999/02/22-rdf-syntax-ns#langString%')
{%endset%}

{% set constraint_cond%}
NOT edeleted AND NOT IFNULL(adeleted, false) AND attr_typ IS NOT NULL AND
        CASE
        -- A datatype-only row (datatype_only_checks). sh:datatype applies to
        -- the value nodes of hasValue: an attribute of another type has none
        -- and conforms, and an IRI is not a literal of any datatype. Flink
        -- tells a GeoProperty apart, whose value is never a literal.
        WHEN propertyNodetype = 'DATATYPE_ONLY' AND attr_typ NOT IN
            ('https://uri.etsi.org/ngsi-ld/Property', 'https://uri.etsi.org/ngsi-ld/GeoProperty') THEN false
        WHEN propertyNodetype = 'DATATYPE_ONLY' AND IFNULL(`valueType`, '') = 'NOT_A_LITERAL' THEN true
        WHEN propertyNodetype IN ('@value', 'DATATYPE_ONLY') AND datatypes IS NOT NULL THEN
            CASE
                WHEN `val` IS NULL THEN true -- val cannot be NULL when a datatype is defined
                -- A datatype we cannot inspect the lexical form of is still a
                -- datatype the value has to declare. Accepting anything here
                -- let a sh:datatype naming a custom type -- iff:steelGrade --
                -- compile into a check that could never fire.
                -- Only a declared type that disagrees is a violation. A NULL
                -- valueType means the value declared none, and that is the
                -- normal case: the bridge sets valueType only when the
                -- expanded attribute carries an @type, and nothing in the
                -- live store does. Treating "undeclared" as "wrong" would
                -- alert on every value of every custom-datatype shape.
                -- One of the listed datatypes, compared whole: as a substring
                -- xsd:gYear passed xsd:gYearMonth (#1106).
                WHEN NOT ({{ common_datatypes }}) THEN INSTR(',' || datatypes || ',', ',' || `valueType` || ',') = 0
                ELSE NOT ({{ check_datatypes }}) -- if val is defined and datatypes are known, we check the value
            END
        WHEN propertyNodetype = '@json' THEN
            -- Valid JSON, not a JSON object. The shape asks for sh:datatype
            -- rdf:JSON and any JSON value satisfies that -- RFC 8259 allows a
            -- scalar at the top level, and an array is the ordinary shape of a
            -- JsonProperty. Requiring an object rejected both, which is a rule
            -- no shape ever stated.
            CASE
                WHEN {%- if sqlite %} json_valid(`val`) {%- else %} `val` IS JSON {%- endif %} THEN false
                ELSE true
            END
        WHEN propertyNodetype = '@list' THEN
            CASE
                WHEN NOT ({%- if sqlite %} json_valid(`val`) AND json_type(`val`) = 'array' {%- else %} `val` IS JSON ARRAY {%- endif %}) THEN true
                WHEN datatypes IS NULL THEN false -- a list with no element datatype declared
                WHEN NOT ({{ common_datatypes }}) THEN false -- we check only common datatypes
                ELSE NOT ({{ check_list_elements }}) -- every element must match
            END
        ELSE false -- we do not check other propertyNodetypes
        END
{% endset %}
{#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    '{{constraintname}}(' || `parentPath` || `printPath` || ')'
{%- endset %}{#
#}{% set text -%}
    'Datatype check failed: ' || CASE WHEN IFNULL(`valueType`, '') = 'NOT_A_LITERAL' THEN
        'value="' || COALESCE(`val`, 'NULL') || '" is no literal, expected datatypes="' || COALESCE(`datatypes`, 'NULL') || '"!'
        WHEN `propertyNodetype` IN ('@value', 'DATATYPE_ONLY') THEN
        'value="' || COALESCE(`val`, 'NULL') || '", expected datatypes="' || COALESCE(`datatypes`, 'NULL')
        || '" and found datatype="' || COALESCE(`valueType`, 'NULL') || '" do not match!'  ELSE '" There is a mismatch between value "'
                                            || `val`
                                            || '", expected datatypes "'
                                            || `datatypes`
                                            || '" and '
                                            || 'property node type "'
                                            || `propertyNodetype`
                                            || '".'
        END
{%- endset %}{#
#}{% set where -%}
    `index` IS NOT NULL AND `propertyNodetype` IN ('@value', '@list', '@json', 'DATATYPE_ONLY') AND ({{ constraint_cond }})
{%- endset %}{#
#}SELECT this AS resource,
 {{ event }} AS event,
    `constraint_id` as constraint_id,
    true as triggered,
    `severity` AS severity,
    {{ text }}
       as `text`
        {% if sqlite %}
        ,CURRENT_TIMESTAMP
        {% endif %}
    , `instance` AS `instance`
FROM A1 where {{ where }}
""".replace('DATATYPE_ONLY', DATATYPE_ONLY).replace('NOT_A_LITERAL', NOT_A_LITERAL)  # noqa: E501 W605


# The XSD datatypes of numbers. A sh:hasValue constant of one of them is a
# number, and so is a value that declares one of them or none at all.
NUMERIC_XSD_TYPES = tuple(f'http://www.w3.org/2001/XMLSchema#{name}' for name in (
    'integer', 'decimal', 'double', 'float', 'long', 'int', 'short', 'byte',
    'nonNegativeInteger', 'positiveInteger', 'nonPositiveInteger', 'negativeInteger',
    'unsignedLong', 'unsignedInt', 'unsignedShort', 'unsignedByte'))

# The datatypes a sh:hasValue constant or a value has when it is a string.
# create_ngsild_models.py turns a value's xsd:string into no type, the bridge
# keeps a declared one, so both mean "a string" here.
STRING_XSD_TYPES = ('', 'http://www.w3.org/2001/XMLSchema#string')
BOOLEAN_XSD_TYPE = 'http://www.w3.org/2001/XMLSchema#boolean'
# The hasValueType of a string constant whose text is exactly what the
# platform writes for a number (#1044, see platform_number_text). It is not a
# datatype: the constant is a string, and the mark only tells the check that a
# number value can meet it. The constraint table is generated and read only by
# shacl2flink, so the mark stays internal.
NUMBER_TEXT_MARK = 'urn:iff:shacl2flink:numberText'


def platform_number_text(number):
    """The text the platform writes for `number`: JavaScript's Number::toString.

    The bridge is JavaScript, and Flink receives a number as the text
    JSON.stringify writes for it: 1.0 as 1, 1e21 as 1e+21, 1.5e-7 as 1.5e-7,
    0.000001 as 0.000001. Python's repr gives the same shortest digits that
    round-trip; only where the decimal point goes and when an exponent is used
    differ, and those are ECMA-262's Number::toString rules.
    """
    number = float(number)
    if number != number:
        return 'NaN'
    if number in (float('inf'), float('-inf')):
        return 'Infinity' if number > 0 else '-Infinity'
    if number == 0:
        return '0'
    sign = '-' if number < 0 else ''
    mantissa, _, exponent = repr(abs(number)).partition('e')
    whole, _, fraction = mantissa.partition('.')
    digits = (whole + fraction).lstrip('0')
    point = len(whole) + int(exponent or 0) - (len(whole + fraction) - len(digits))
    digits = digits.rstrip('0')
    if len(digits) <= point <= 21:
        text = digits + '0' * (point - len(digits))
    elif 0 < point <= 21:
        text = digits[:point] + '.' + digits[point:]
    elif -6 < point <= 0:
        text = '0.' + '0' * -point + digits
    else:
        power = point - 1
        text = digits[0] + ('.' + digits[1:] if len(digits) > 1 else '') \
            + 'e' + ('+' if power >= 0 else '-') + str(abs(power))
    return sign + text


def is_platform_number_text(text):
    """Whether `text` is exactly what the platform writes for some finite
    number. NaN and the infinities are no such text: JSON.stringify writes them
    as null, and SQLite would cast the text 'NaN' to 0.0."""
    try:
        number = float(text)
    except ValueError:
        return False
    return math.isfinite(number) and platform_number_text(number) == text


def has_value_constant(constant):
    """The sh:hasValue `constant` as the constraint table holds it.

    Returns (hasValue, hasValueType, problem). A number keeps its datatype and
    Python's text of it, a boolean becomes true or false. Any other literal
    -- a string, a language-tagged string, an xsd:gYear, an xsd:token, a
    datatype of the model's own -- keeps the text the shape wrote, since it is
    compared with the text the platform sends, and is marked when that text is
    the platform's text of a finite number (#1044). `problem` names a constant
    the check cannot compare the same way on SQLite and Flink: a number that is
    ill-typed or not finite, or an ill-typed boolean. SQLite casts such a text
    to 0, Flink's TRY_CAST to NULL, which never alerts.
    """
    datatype = getattr(constant, 'datatype', None)
    datatype = str(datatype) if datatype is not None else None
    if datatype in NUMERIC_XSD_TYPES:
        value = constant.toPython()
        if isinstance(value, bool) or not isinstance(value, (int, float, decimal.Decimal)) \
                or not math.isfinite(value):
            return str(constant), datatype, \
                'sh:hasValue "%s"^^<%s> is not a finite number' % (constant, datatype)
        return value, datatype, None
    if datatype == BOOLEAN_XSD_TYPE:
        if getattr(constant, 'ill_typed', False):
            # rdflib has already replaced the text, so only the kind can be named.
            return str(constant), datatype, \
                'sh:hasValue with an xsd:boolean constant that is none of true, false, 1 and 0'
        # toPython() gives Python's True; the check compares the text true or
        # false, as the platform writes a boolean.
        return ('true' if constant.toPython() is True else 'false'), datatype, None
    if datatype is None and not isinstance(constant, Literal):
        return constant.toPython(), None, None  # an IRI
    # str() of a literal is its lexical form; toPython() would turn an xsd:gYear
    # "2020" into the date 2020-01-01.
    text = str(constant)
    return text, (NUMBER_TEXT_MARK if is_platform_number_text(text) else datatype), None


# sh:hasValue (#965, #1044, #1045). The check compares by the constant's
# datatype (hasValueType), never by casting a value to the datatype it
# declares: SQLite truncates CAST('80.5' AS INTEGER) to 80 and casts any text
# to a BOOLEAN with numeric affinity ('True', 'False' and 'true' are all 0),
# and Flink's TRY_CAST yields NULL, which never alerts.
#
# - A number constant (#965) equals a value whose text is the same number,
#   whatever its notation: 80, 80.0 and a declared xsd:double 80 all equal
#   sh:hasValue 80.0 and sh:hasValue 80. Comparing texts could not work on
#   Flink: the bridge writes a plain 80.0 -- and a declared double 80.0 -- as
#   80, and passes no type on for a plain number. A string is read by its text,
#   as sh:datatype reads it (#958): "80.0" is the number 80.0. The text is
#   matched with the number pattern of sh:datatype before it is cast, so
#   nothing else is cast. Numbers are compared as DOUBLE, so integers beyond
#   2^53 are compared approximately, as JavaScript writes them anyway.
# - A boolean constant (#1045), stored as true or false, is met by the same
#   boolean: a value declared xsd:boolean (SQLite holds True/False, Flink the
#   text the model gave, true/false or 1/0), or an untyped value whose text is
#   exactly true or false -- on Flink that is also a plain boolean, which the
#   bridge sends without a type. "True", "1" and numbers do not meet it.
# - Any other constant, a string above all (#1044), is compared with the text
#   the platform sends. An untyped value by its text, as Flink does: Flink gets
#   a plain number as the text JavaScript writes for it. A number value, which
#   SQLite holds typed and in Python's notation, meets the constant only when
#   the compiler marked the constant as the platform's text of a number
#   (NUMBER_TEXT_MARK) and it is the same number: plain 1, 1.0 and a declared
#   double 1 meet "1", nothing but the string "1.0" meets "1.0". A boolean
#   value is written true or false.
sql_check_literal_hasvalue = """
{% set any_number %}^[+-]?(?:\\d+\\.?\\d*|\\.\\d+)(?:[eE][+-]?\\d+)?${% endset %}
{% set is_number -%}
  {%- if sqlite %} `val` REGEXP '{{ any_number }}' {%- else %} REGEXP(val, '{{ any_number }}') {%- endif %}
{%- endset %}
{% set boolean_text -%}
  (CASE WHEN LOWER(`val`) IN ('true', '1') THEN 'true' WHEN LOWER(`val`) IN ('false', '0') THEN 'false' ELSE '' END)
{%- endset %}
{% set constraint_cond %}
  /* only non-deleted entities with a value present */
  NOT edeleted AND NOT IFNULL(adeleted, false)
  AND attr_typ IS NOT NULL
  /* and the actual value <> the required hasValue constant */
  AND CASE
    WHEN IFNULL(`hasValueType`, '') IN (NUMERIC_XSD_TYPES) THEN
      CASE WHEN IFNULL(`valueType`, '') IN (STRING_XSD_TYPES, NUMERIC_XSD_TYPES) AND {{ is_number }}
        THEN SQL_DIALECT_CAST(val AS DOUBLE) <> SQL_DIALECT_CAST(hasValue AS DOUBLE)
        ELSE true END
    WHEN `hasValueType` = 'BOOLEAN_XSD_TYPE' THEN
      CASE WHEN `valueType` = 'BOOLEAN_XSD_TYPE' THEN {{ boolean_text }} <> `hasValue`
        WHEN IFNULL(`valueType`, '') IN (STRING_XSD_TYPES) THEN `val` <> `hasValue`
        ELSE true END
    ELSE
      CASE WHEN IFNULL(`valueType`, '') IN (STRING_XSD_TYPES) THEN `val` <> `hasValue`
        WHEN `valueType` = 'BOOLEAN_XSD_TYPE' THEN {{ boolean_text }} <> `hasValue`
        WHEN `valueType` IN (NUMERIC_XSD_TYPES) THEN
          NOT (IFNULL(`hasValueType`, '') = 'NUMBER_TEXT_MARK' AND {{ is_number }}
               AND SQL_DIALECT_CAST(val AS DOUBLE) = SQL_DIALECT_CAST(hasValue AS DOUBLE))
        ELSE `val` <> `hasValue` END
    END
{% endset %}
  {#
    The parts a shared join chain reads (lib/shared_joins.py).
#}{% set event -%}
    'HasValueConstraintComponent('
    || parentPath
    || propertyPath
    || ')'
{%- endset %}{#
#}{% set text -%}
    'Model validation for Property '
      || propertyPath
      || ' failed for '
      || this
      || '. Value "'
      || val
      || '" does not match required "'
      || hasValue
      || '".'
{%- endset %}{#
#}{% set where -%}
    hasValue IS NOT NULL AND `index` IS NOT NULL AND {{ constraint_cond }}
{%- endset %}{#
#}SELECT this           AS resource,
  {{ event }}         AS event,
  `constraint_id` as constraint_id,
  TRUE AS triggered,
  `severity` AS severity,
  {{ text }}
    AS text
  {% if sqlite %}, CURRENT_TIMESTAMP{% endif %}
    , `instance` AS `instance`
FROM A1

WHERE {{ where }}
"""
sql_check_literal_hasvalue = sql_check_literal_hasvalue.replace(
    'NUMERIC_XSD_TYPES', ', '.join(f"'{name}'" for name in NUMERIC_XSD_TYPES)).replace(
    'STRING_XSD_TYPES', ', '.join(f"'{name}'" for name in STRING_XSD_TYPES)).replace(
    'BOOLEAN_XSD_TYPE', BOOLEAN_XSD_TYPE).replace('NUMBER_TEXT_MARK', NUMBER_TEXT_MARK)

# A node shape applied to the object of a relationship (openspec
# gh-985-instance-declaration-shapes): `sh:node` on the `ngsi-ld:hasObject`
# value shape of an owning type's relationship. The node shape constrains the
# REFERENCED entity, and the alert belongs to the OWNING entity.
#
# The node shape is compiled as an ordinary shape, through every row, circuit
# and leaf the compiler has, so its constraints mean exactly what they mean on
# an entity's own attributes -- including the sh:or the OPC UA ValueRank
# shapes are made of, which only the circuit evaluates correctly. Its target is
# a synthetic class per (owning class, relationship), and the entities it
# targets are the ones such a relationship refers to: `node_focus` below. The
# relationship and property statements are rendered a second time over that
# focus. A referenced entity that is missing or deleted is still in the focus,
# with no attributes, so its required members evaluate as absent.
#
# The circuit tops of the node shape feed a NODE edge instead of publishing,
# and sql_relationship_node_check raises one alert per relationship instance
# on the owning entity from them.
#
# The state is bounded by the live model (one row per live relationship); the
# job sets no state TTL, as an expired join or accumulator would stop the
# check for good.
#
# The focus types EVERY relationship's object with the synthetic class of its
# owner's type and the relationship, and leaves it to the base's
# `A JOIN D ON A.type = D.targetClass` to keep the classes that have constraint
# rows. Joining the node rows here instead, to keep only relationships with a
# node check, is what it did first, and Flink defeated it: it pushes the
# GROUP BY below that join, replacing the node rows by a GROUP BY targetClass of
# their own; while the job had a state TTL, that pushed-down state was not
# pinned and the check answered nothing once the job was an hour old. Here the
# grouping key depends on both sides of the one join, so nothing can be pushed
# below it.
sql_node_focus_ctes = """node_focus_join AS (
                SELECT
                    RL.`attributeValue` AS id,
                    '{{ class_prefix }}' || O.`type` || '{{ class_separator }}' || RL.name AS `type`
                FROM {{target_class}}_view AS O
                JOIN attributes_view AS RL ON RL.entityId = O.id AND RL.parentId IS NULL
                    AND RL.`type` = 'https://uri.etsi.org/ngsi-ld/Relationship'
                    AND COALESCE(RL.`deleted`, false) = false
                WHERE COALESCE(O.`deleted`, false) = false
            ),
            node_focus AS (
                SELECT id, `type`, false AS `deleted`
                FROM node_focus_join
                GROUP BY id, `type`
            ),
            """  # noqa: E501

# One statement for every node check of a package. The violated circuit tops of
# the referenced entity (trigger rows of the members of the node row) are
# grouped per owning entity and relationship instance.
#
# The text has to be deterministic: an alert whose text changes is updated, and
# Flink's LISTAGG has no ORDER BY, so a concatenation could reorder on every
# retraction. Each member has a static position instead -- its rank among the
# members of its node row, from the edge list -- and the text is the
# concatenation of one slot per position, `slots` being the largest number of
# members of a node row in the package.
#
# The group key is the relationship instance, not the entity it refers to: a
# relationship pointed at another entity updates its alert instead of moving it
# to a new group, which would race a delete against an insert on the same key.
# `odeleted` is read as an aggregate, never as a key -- see
# sql_check_relationship_property_count.
# memberId/nodeId, not member/node: MEMBER is reserved in Flink's parser (MEMBER OF), and SQLite
# does not mind, so only a Flink deployment would notice.
sql_relationship_node_check = """
INSERT {% if sqlite %}OR REPLACE {% endif %}INTO {{ constraint_trigger_table }}
WITH node_member_pairs AS (
    SELECT
        M.member_constraint_id AS memberId,
        M.target_constraint_id AS nodeId
    FROM {{ constraint_combination_table }} AS M
    JOIN {{ constraint_combination_table }} AS M2
        ON M2.target_constraint_id = M.target_constraint_id
        AND M2.operation = '{{ node_operation }}'
        AND M2.member_constraint_id <= M.member_constraint_id
    WHERE M.operation = '{{ node_operation }}'
),
node_members AS (
    SELECT memberId, nodeId, COUNT(*) AS pos
    FROM node_member_pairs
    GROUP BY memberId, nodeId
),
node_violations AS (
    SELECT
        O.id AS owner,
        IFNULL(O.`deleted`, false) AS odeleted,
        RL.name AS relPath,
        CASE WHEN RL.`datasetId` = '@none' THEN '0' ELSE RL.`datasetId` END AS relIndex,
        RL.`attributeValue` AS referenced,
        N.id AS nodeId,
        N.severity AS severity,
        NM.pos AS pos,
        T.`text` AS `text`
    FROM {{ target_class }}_view AS O
    JOIN attributes_view AS RL ON RL.entityId = O.id AND RL.parentId IS NULL
        AND RL.`type` = 'https://uri.etsi.org/ngsi-ld/Relationship'
        AND COALESCE(RL.`deleted`, false) = false
    JOIN {{ constraint_table }} AS N
        ON N.targetClass = '{{ class_prefix }}' || O.`type` || '{{ class_separator }}' || RL.name
        AND N.operation = '{{ node_operation }}'
    JOIN node_members AS NM ON NM.nodeId = N.id
    JOIN {{ constraint_trigger_table }} AS T
        ON T.resource = RL.`attributeValue` AND T.constraint_id = NM.memberId AND T.triggered
)
SELECT owner AS resource,
    'NodeConstraintComponent(' || relPath || '[' || relIndex || '])' AS event,
    nodeId AS constraint_id,
    true AS triggered,
    MAX(severity) AS severity,
    'Model validation for relationship ' || relPath || '[' || relIndex || '] failed for ' || owner
        || '. The referenced entity ' || MAX(referenced) || ' does not conform to the node shape:'
{%- for slot in range(1, slots + 1) %}
        || COALESCE(' ' || MAX(CASE WHEN pos = {{ slot }} THEN `text` END), '')
{%- endfor %}
        AS `text`
    {% if sqlite %},CURRENT_TIMESTAMP{% endif %}
    , '' AS `instance`
FROM node_violations
GROUP BY owner, relPath, relIndex, nodeId
HAVING MAX(CASE WHEN odeleted THEN 1 ELSE 0 END) = 0;
"""  # noqa: E501

sql_insert_constraint_in_alerts = """
INSERT {% if sqlite %} OR REPlACE{% endif %} INTO {{alerts_bulk_table}}
SELECT
  t.resource,
  t.event,
  'Development'                      AS environment,
    {% if sqlite %}
    '[SHACL Validator]' AS service,
    {% else %}
    ARRAY ['SHACL Validator'] AS service,
    {% endif %}

  -- A node judged per instance (#1106) leaves one row per instance under the
  -- event, 'ok' ones among them: severity and text come from the violated.
  MAX(CASE WHEN t.triggered THEN t.severity ELSE NULL END) AS severity,
  'customer'                        AS customer,
-- sh:message replaces the generated explanation. Every alert -- leaf
-- constraint and circuit node alike -- is published by this one statement, so
-- honouring it here covers all of them. NULL means the shape gave no message
-- and the generated text stands.
 MAX(CASE WHEN t.triggered THEN COALESCE(ct.`message`, t.text) ELSE NULL END) AS text
    {% if sqlite %}
    ,CURRENT_TIMESTAMP
    {% endif %}
FROM
  constraint_trigger_table AS t
  JOIN constraint_combination_table AS comb
    ON comb.operation = 'PUBLISH'
   AND comb.member_constraint_id = t.constraint_id
  JOIN constraint_table AS ct
    ON ct.id = comb.member_constraint_id
GROUP BY
  t.resource,
  t.event
  HAVING MAX(CASE WHEN t.triggered THEN 1 ELSE 0 END) = 1;
"""  # noqa: E501


"""
One evaluation pass over the constraint circuit.

The circuit is described by two tables: `constraint_table` carries the boolean
connective of every internal node in `operation` plus its `circuit_level`, and
`constraint_combination_table` is the edge list. This template is rendered once
per level, so an arbitrarily nested shape is evaluated by a fixed number of
non-recursive statements known at build time.

`needed_count` is always taken from the static edge list, never from observed
triggers, which is what lets leaves stay sparse and emit only violations.

Connectives that fire on the ABSENCE of a violation (NOT, XONE) additionally
need the set of focus nodes they range over, because "no member fired" is not
observable from the trigger rows alone. Those levels are rendered with
`needs_universe`, which re-joins the entity view -- and, for a node over the
values of an attribute, that attribute's live instances (#1176). OR and AND are monotone --
they can only fire when at least one member fired, so the resource is always
present in the trigger table -- and are rendered without it.
"""
sql_combine_logic = """
INSERT{% if sqlite %} OR REPlACE {% endif %} INTO constraint_trigger_table
{%- set triggered_expr %}CASE f.operation
    WHEN 'OR'   THEN (f.needed_count = IFNULL(f.fired_count, 0))
    WHEN 'AND'  THEN (IFNULL(f.fired_count, 0) >= 1)
    WHEN 'NOT'  THEN (IFNULL(f.fired_count, 0) = 0)
    WHEN 'XONE' THEN ((f.needed_count - IFNULL(f.fired_count, 0)) <> 1)
  END{% endset %}
WITH
  -- 1) How many members each circuit node has. Static: from the edge list.
  needed AS (
    SELECT
      target_constraint_id,
      COUNT(*) AS needed_count
    FROM
      constraint_combination_table
    WHERE
      operation <> 'PUBLISH'
    GROUP BY
      target_constraint_id
  ),

{%- if not needs_universe %}
  -- 2a) The member verdicts of the circuit nodes on this level.
  member_rows AS (
    SELECT
      t.resource AS resource,
      t.instance AS instance,
      t.constraint_id AS constraint_id,
      t.triggered AS triggered,
      t.text AS text,
      ct.id AS target_constraint_id,
      ct.operation AS operation,
      ct.severity AS severity,
      ct.`eventName` AS `eventName`,
      ct.instanceScoped AS instanceScoped
    FROM (
      -- Pre-sort the data for Calcite
      SELECT *
      FROM constraint_trigger_table
      ORDER BY event, text
    ) AS t
    JOIN
      constraint_combination_table AS comb
      ON comb.member_constraint_id = t.constraint_id
     AND comb.operation <> 'PUBLISH'
    JOIN
      constraint_table AS ct
      ON ct.id = comb.target_constraint_id
     AND ct.circuit_level = {{ level }}{% if split_by_operation %}
     AND ct.operation NOT IN ('NOT', 'XONE'){% endif %}
  ),

  -- 2b) What each node is judged for (#1106). A node over the values of an
  --     attribute is judged per instance: once for every instance chain its
  --     members report, so that two instances each meeting a different
  --     branch of an sh:or are not taken as one value meeting neither. Any
  --     other node is judged once for the entity ('').
  node_groups AS (
    SELECT DISTINCT
      m.resource AS resource,
      m.target_constraint_id AS target_constraint_id,
      CASE WHEN m.instanceScoped = 1 THEN m.instance ELSE '' END AS instance
    FROM member_rows AS m
  ),
{%- else %}
  -- 2c) What NOT and XONE are judged for: they fire when no member did, so
  --     the trigger rows alone cannot say what they range over. A node over
  --     the entity ranges over the live entities of its class. A node over
  --     the values of an attribute ranges over that attribute's live
  --     instances (#1176), read with the attribute path of a leaf below it
  --     (scopeConstraintId). An entity without the attribute has no value to
  --     judge and gets no verdict, as in SHACL.
  universe AS (
    SELECT
      A.id AS resource,
      ct.id AS target_constraint_id,
      '' AS instance
    FROM {{target_class}}_view AS A
    JOIN
      constraint_table AS ct
      ON A.`type` = ct.targetClass
     AND ct.circuit_level = {{ level }}
     AND ct.operation IN ('NOT', 'XONE')
     AND ct.instanceScoped = 0
    WHERE IFNULL(A.`deleted`, false) IS FALSE
    UNION ALL
    SELECT DISTINCT
      A.id AS resource,
      ct.id AS target_constraint_id,
      {{ instance_chain }} AS instance
    FROM {{target_class}}_view AS A
    JOIN
      constraint_table AS ct
      ON A.`type` = ct.targetClass
     AND ct.circuit_level = {{ level }}
     AND ct.operation IN ('NOT', 'XONE')
     AND ct.instanceScoped = 1
    JOIN
      constraint_table AS D
      ON D.id = ct.scopeConstraintId
    {{ attribute_joins }}
    WHERE IFNULL(A.`deleted`, false) IS FALSE
      AND {{ deepest('id') }} IS NOT NULL
  ),
{%- endif %}

  -- 2) For each focus node and each circuit node on this level, how many
  --    distinct members actually triggered, plus their collected texts.
  fired AS (
    -- constraint_table and the needed counts are STATIC: loaded once by CDC at
    -- start and never updated, so their join state must never expire (the job
    -- sets no state TTL). While it had one, the circuit nodes silently stopped
    -- producing verdicts an hour after the start. Connectives are exactly the
    -- constraints that cannot be expressed any other way, so losing them is
    -- invisible in the alert stream: fewer alerts looks like a healthier model.
    SELECT
{%- if needs_universe %}
      u.resource AS resource,
      u.instance AS instance,
      ct.id AS target_constraint_id,
      ct.operation AS operation,
      ct.severity AS severity,
      nm.needed_count as needed_count,
      COUNT(DISTINCT CASE WHEN t.triggered THEN t.constraint_id ELSE NULL END) AS fired_count,
      {% if sqlite %}
      -- SQLite: GROUP_CONCAT only takes one argument when DISTINCT
      ct.`eventName` AS events,
      'AND(' || GROUP_CONCAT(DISTINCT t.text ORDER BY t.text) || ')' AS texts
      {% else %}
      ct.`eventName` AS events,
      -- Sorted: LISTAGG has no ORDER BY, and an alert whose members arrive in
      -- another order would go out again with another text (#1234). NULLIF: no
      -- text at all stays NULL, as with LISTAGG.
      NULLIF(ARRAY_JOIN(ARRAY_SORT(ARRAY_AGG(DISTINCT CASE WHEN t.triggered THEN t.text ELSE NULL END)),
        ' AND '), '') AS texts
      {% endif %}
    FROM universe AS u
    JOIN
      constraint_table AS ct
      ON ct.id = u.target_constraint_id
    JOIN
      needed AS nm
      ON nm.target_constraint_id = ct.id
    JOIN
      constraint_combination_table AS comb
      ON comb.target_constraint_id = ct.id
     AND comb.operation <> 'PUBLISH'
    -- A member row counts for every instance its chain is a prefix of, as
    -- for OR and AND below; a node over the entity takes them all.
    LEFT JOIN (
      -- Pre-sort the data for Calcite
      SELECT *
      FROM constraint_trigger_table
      ORDER BY event, text
    ) AS t
      ON t.constraint_id = comb.member_constraint_id
     AND t.resource = u.resource
     AND (ct.instanceScoped = 0
          OR SUBSTR(u.instance, 1, {% if sqlite %}LENGTH{% else %}CHAR_LENGTH{% endif %}(t.instance)) = t.instance)
    GROUP BY
      u.resource,
      u.instance,
      ct.id,
      ct.operation,
      ct.`eventName`,
      ct.severity,
      nm.needed_count
{%- else %}
      g.resource AS resource,
      g.instance AS instance,
      m.target_constraint_id AS target_constraint_id,
      m.operation AS operation,
      m.severity AS severity,
      nm.needed_count as needed_count,
      COUNT(DISTINCT CASE WHEN m.triggered THEN m.constraint_id ELSE NULL END) AS fired_count,
      {% if sqlite %}
      -- SQLite: GROUP_CONCAT only takes one argument when DISTINCT
      m.`eventName` AS events,
      -- Sorted: GROUP_CONCAT follows the order its rows arrive in, which
      -- the join decides and differs between SQLite versions.
      'AND(' || GROUP_CONCAT(DISTINCT m.text ORDER BY m.text) || ')' AS texts
      {% else %}
      m.`eventName` AS events,
      -- Sorted: LISTAGG has no ORDER BY, and an alert whose members arrive in
      -- another order would go out again with another text (#1234). NULLIF: no
      -- text at all stays NULL, as with LISTAGG.
      NULLIF(ARRAY_JOIN(ARRAY_SORT(ARRAY_AGG(DISTINCT CASE WHEN m.triggered THEN m.text ELSE NULL END)),
        ' AND '), '') AS texts
      {% endif %}
    -- A member row counts for every instance its chain is a prefix of: a
    -- count of the attribute ('') for all its instances, a value check of
    -- instance [a] for [a] alone. A node over the entity takes them all.
    FROM node_groups AS g
    JOIN member_rows AS m
      ON m.resource = g.resource
     AND m.target_constraint_id = g.target_constraint_id
     AND (m.instanceScoped = 0
          OR SUBSTR(g.instance, 1, {% if sqlite %}LENGTH{% else %}CHAR_LENGTH{% endif %}(m.instance)) = m.instance)
    JOIN
      needed AS nm
      ON nm.target_constraint_id = m.target_constraint_id
    GROUP BY
      g.resource,
      g.instance,
      m.target_constraint_id,
      m.operation,
      m.`eventName`,
      m.severity,
      nm.needed_count
{%- endif %}
  )

SELECT
  f.resource                             AS resource,
  f.events                               AS event,
  f.target_constraint_id                 AS constraint_id,
     ({{ triggered_expr }}) AS triggered,
     CASE WHEN {{ triggered_expr }} THEN f.severity ELSE 'ok' END AS severity,
-- Text must be DETERMINISTIC per node, not an aggregate of member texts.
-- LISTAGG of member texts changes as the member set fills in during
-- convergence, so an unchanged verdict still produced a different alert every
-- time. Measured: one focus node emitted 99 alerts carrying only 2-3 distinct
-- values, and CoreServices' AlertSettler forwards each of them because it keys
-- on (severity, text). Naming the node instead collapses that to one alert.
-- Member detail remains inspectable in constraint_trigger_table.
-- Identity and explanation are separate. `event` is the stable name of the
-- constraint and is what a clear is addressed to; `text` says what actually
-- happened and is free to change as members report, because a changed text
-- now UPDATES the alert instead of creating a new one under a new key.
-- Absence-firing operators (NOT, XONE) can trigger with no member text at
-- all, so the name stands in.
CASE WHEN {{ triggered_expr }} THEN COALESCE(f.texts, f.events) ELSE 'All ok' END AS text
  {% if sqlite %}
    ,CURRENT_TIMESTAMP AS ts
    {% endif %}
  ,f.instance AS instance
FROM  fired AS f;
;
"""


def node_focus(focus):
    """The template variables that root a base at the entities relationships with a node check refer
    to (sql_node_focus_ctes), or none: the base then reads the entities themselves."""
    if not focus:
        return {}
    ctes = Template(sql_node_focus_ctes).render(
        target_class="entities", class_prefix=NODE_CHECK_CLASS_PREFIX,
        class_separator=NODE_CHECK_SEPARATOR)
    return {'focus_ctes': ctes, 'focus_view': 'node_focus'}


def kinds_statement(base, kinds, render):
    """
    A base statement (its join chain A1) and the constraint kinds that read it, for SQLite and for Flink.

    `kinds` lists (template, parameters, is_count) in the order of the classic UNION ALL branches; the parameters
    may be a function of the dialect. Classic: one branch per kind. With SHARED_JOINS: one consumer of A1 for all
    kinds (lib/shared_joins.py), built from the parts each kind's template names.
    """
    result = []
    for sqlite in (True, False):
        head = Template(base).render(sqlite=sqlite, **render)
        kinds_of_dialect = [(template, params(sqlite) if callable(params) else params, count)
                            for template, params, count in kinds]
        if SHARED_JOINS:
            parts = [shared_joins.Kind(Template(template).make_module(
                dict(params, sqlite=sqlite, counted_column='citem' if count else None)), count)
                for template, params, count in kinds_of_dialect]
            sql = shared_joins.shared_statement(
                head, next(kind for kind in parts if kind.count), [kind for kind in parts if not kind.count],
                sqlite)
        else:
            sql = head + "\nUNION ALL".join(
                Template(template).render(sqlite=sqlite, **params) for template, params, _ in kinds_of_dialect)
        result.append(utils.process_sql_dialect(sql + ";", sqlite))
    return result[0], result[1]


RELATIONSHIP_KINDS = (
    (sql_check_relationship_property_class, {}, False),
    (sql_check_relationship_property_count, {}, True),
    (sql_check_relationship_nodeType, {'property_nodetype': '@id'}, False),
)


def create_relationship_sql(focus=False):
    levels = attribute_level_context(filter_deleted=True)
    levels.update(node_focus(focus))
    return kinds_statement(sql_check_relationship_base, RELATIONSHIP_KINDS, dict(
        alerts_bulk_table=constraint_trigger_table_name,
        constraint_table=constraint_table_name,
        target_class="entities",
        rdf_table_name=configs.rdf_table_name, **levels))


def create_inverse_relationship_sql():
    render = dict(alerts_bulk_table=constraint_trigger_table_name,
                  constraint_table=constraint_table_name,
                  target_class="entities",
                  inverse_marker=INVERSE_RELATIONSHIP_TYPE)
    sql_command_yaml = Template(sql_check_inverse_relationship_count).render(
        sqlite=False, **render)
    sql_command_sqlite = Template(sql_check_inverse_relationship_count).render(
        sqlite=True, **render)
    sql_command_sqlite = utils.process_sql_dialect(sql_command_sqlite, True)
    sql_command_yaml = utils.process_sql_dialect(sql_command_yaml, False)
    return sql_command_sqlite, sql_command_yaml


def create_relationship_node_sql(slots):
    """The node statement (sql_relationship_node_check) with `slots` text positions."""
    render = dict(constraint_trigger_table=constraint_trigger_table_name,
                  constraint_combination_table=constraint_combination_table_name,
                  constraint_table=constraint_table_name, target_class="entities",
                  class_prefix=NODE_CHECK_CLASS_PREFIX, class_separator=NODE_CHECK_SEPARATOR,
                  node_operation=NODE_CHECK_OPERATION, slots=slots)
    sql_command_sqlite = utils.process_sql_dialect(
        Template(sql_relationship_node_check).render(sqlite=True, **render), True)
    sql_command_yaml = utils.process_sql_dialect(
        Template(sql_relationship_node_check).render(sqlite=False, **render), False)
    return sql_command_sqlite, sql_command_yaml


PROPERTY_KINDS = (
    (sql_check_property_nodeType, {}, False),
    (sql_check_property_iri_class, {}, False),
    (sql_check_property_minmax, {'operator': '>', 'comparison_value': 'minExclusive',
                                 'minmaxname': 'MinExclusive'}, False),
    (sql_check_property_minmax, {'operator': '<', 'comparison_value': 'maxExclusive',
                                 'minmaxname': 'MaxExclusive'}, False),
    (sql_check_property_minmax, {'operator': '<=', 'comparison_value': 'maxInclusive',
                                 'minmaxname': 'MaxInclusive'}, False),
    (sql_check_property_minmax, {'operator': '>=', 'comparison_value': 'minInclusive',
                                 'minmaxname': 'MinInclusive'}, False),
    (sql_check_literal_in, {'constraintname': 'InConstraintComponent'}, False),
    (sql_check_literal_pattern, {'validationname': 'Pattern'}, False),
    (sql_check_property_count, {}, True),
    (sql_check_string_length, {'operator': '<', 'comparison_value': 'minLength', 'minmaxname': 'MinLength'}, False),
    (sql_check_string_length, {'operator': '>', 'comparison_value': 'maxLength', 'minmaxname': 'MaxLength'}, False),
    (sql_check_literal_datatypes, lambda sqlite: {'constraintname': 'DatatypeConstraintComponent',
                                                  'check_list_elements': list_element_checks(sqlite)}, False),
    (sql_check_literal_hasvalue, {}, False),
)


def create_property_sql(focus=False):
    levels = attribute_level_context()
    levels.update(node_focus(focus))
    levels['class_member_ctes'] = Template(sql_class_member_ctes).render(
        rdf_table_name=configs.rdf_table_name)
    return kinds_statement(sql_check_property_iri_base, PROPERTY_KINDS, dict(
        alerts_bulk_table=constraint_trigger_table_name,
        constraint_table=constraint_table_name,
        target_class="entities",
        rdf_table_name=configs.rdf_table_name, **levels))


LIST_CONNECTIVES = ((SH['and'], 'AND'), (SH['or'], 'OR'), (SH.xone, 'XONE'))


class ShapeCycle(Exception):
    """A cyclic shape graph cannot be unrolled into a finite circuit."""


def agreed_message(checks, member_ids):
    """
    A circuit node's message, taken from its members when they all agree.

    The connective is what actually fires for a shape like the OPC UA
    ValueRank -- the branches are only its inputs -- so the node has to carry
    the message or the author's text never reaches an alert. Members that
    disagree have no single explanation, so the generated one stands.
    """
    messages = {check.get('message') for member in set(member_ids)
                for check in utils.checks_with_id(checks, member)}
    return messages.pop() if len(messages) == 1 else None


def emit_circuit_node(ctx, operation, member_ids, target_class, focus=None):
    """Add one internal circuit node over `member_ids` and return its id."""
    node_id = ctx['next_id']
    ctx['next_id'] += 1
    severity_of = next(iter(utils.checks_with_id(ctx['checks'], member_ids[0])), None)
    check = utils.init_constraint_check()
    check['id'] = node_id
    check['operation'] = operation
    check['targetClass'] = target_class
    check['eventName'] = circuit_event_name(operation, focus)
    check['severity'] = (severity_of or {}).get('severity') or 'warning'
    check['message'] = agreed_message(ctx['checks'], member_ids)
    check['circuit_level'] = utils.circuit_level_of(ctx['checks'], member_ids)
    ctx['checks'].append(check)
    for member in member_ids:
        ctx['combination'].append({'operation': operation,
                                   'member_constraint_id': member,
                                   'target_constraint_id': node_id})
    return node_id


def walk_shape(g, shape, target_class, ctx):
    """
    Build the circuit for `shape` and return its node id, or None if nothing
    underneath it produced constraints.

    Recursion is what makes arbitrary nesting work: every branch returns an id
    that the enclosing connective can use as a member, so depth falls out
    rather than needing another query arm per level. Each node is named as it
    is emitted (Tseitin), so the encoding stays linear instead of distributing
    into an exponential number of terms.
    """
    key = (shape, target_class)
    if key in ctx['memo']:
        return ctx['memo'][key]
    if key in ctx['stack']:
        raise ShapeCycle(f'shape graph is cyclic at {shape}: a cycle has no '
                         f'finite circuit, and Flink SQL has no fixpoint to '
                         f'evaluate one with')
    ctx['stack'].add(key)

    members = []
    # Property shapes already have a circuit node from the property-level pass.
    for prop in g.objects(shape, SH.property):
        # A property node contributes up to two groups: the members of its own
        # connective, and its own parameters. Both are members of the enclosing
        # node-level shape, so both must be consumed here -- missing one would
        # publish it separately and take it out of the node-level logic.
        for key in ((str(prop), target_class),
                    (str(prop) + OWN_PARAMS_SUFFIX, target_class)):
            top = ctx['property_top'].get(key)
            if top is not None:
                members.append(top)
                ctx['consumed'].add(key)

    for predicate, operation in LIST_CONNECTIVES:
        for collection in g.objects(shape, predicate):
            branches = [walk_shape(g, branch, target_class, ctx)
                        for branch in Collection(g, collection)]
            branches = [b for b in branches if b is not None]
            if branches:
                members.append(emit_circuit_node(ctx, operation, branches,
                                                 target_class, shape))
    for inner in g.objects(shape, SH['not']):
        inner_id = walk_shape(g, inner, target_class, ctx)
        if inner_id is not None:
            members.append(emit_circuit_node(ctx, 'NOT', [inner_id],
                                             target_class, shape))

    ctx['stack'].discard(key)
    if not members:
        result = None
    elif len(members) == 1:
        result = members[0]
    else:
        # Every constraint on a shape must hold: implicit conjunction.
        result = emit_circuit_node(ctx, 'AND', members, target_class, shape)
    ctx['memo'][key] = result
    return result


sparql_get_node_shapes = """
SELECT DISTINCT ?nodeshape ?inheritedTargetclass
where {
    ?nodeshape a sh:NodeShape .
    ?nodeshape sh:targetClass ?targetclass .
    ?inheritedTargetclass rdfs:subClassOf* ?targetclass .
}
"""


def apply_node_level_logic(g, prefixes, constraint_checks,
                           constraint_combination, property_top, next_id):
    """
    Build circuits for connectives attached directly to a NodeShape.

    These group whole shapes rather than the values of one path, so their
    branches may each constrain a different property. A SPARQL property path
    can reach the leaves but cannot report the tree that groups them, which is
    why this walks the graph instead.

    Returns (next_id, consumed, roots): `consumed` are property shapes that are
    now members of a node-level connective and must not raise their own alert,
    `roots` are the circuit nodes to publish.
    """
    ctx = {'checks': constraint_checks, 'combination': constraint_combination,
           'next_id': next_id, 'property_top': property_top,
           'consumed': set(), 'memo': {}, 'stack': set()}
    roots = []
    for row in utils.in_stable_order(g.query(sparql_get_node_shapes, initNs=prefixes)):
        nodeshape = row.nodeshape
        target_class = row.inheritedTargetclass.toPython()
        for predicate, operation in LIST_CONNECTIVES:
            for collection in g.objects(nodeshape, predicate):
                branches = [walk_shape(g, branch, target_class, ctx)
                            for branch in Collection(g, collection)]
                branches = [b for b in branches if b is not None]
                if branches:
                    roots.append(emit_circuit_node(ctx, operation, branches,
                                                   target_class, nodeshape))
        for inner in g.objects(nodeshape, SH['not']):
            inner_id = walk_shape(g, inner, target_class, ctx)
            if inner_id is not None:
                roots.append(emit_circuit_node(ctx, 'NOT', [inner_id],
                                               target_class, nodeshape))
    return ctx['next_id'], ctx['consumed'], roots


def inject_synthetic_circuit(constraint_checks, constraint_combination, next_id):
    """
    Graft a NOT node and a level-2 AND node onto already-extracted constraints.

    Debug only, see the call site. Deliberately adds no PUBLISH edge, so the
    synthetic verdicts land in constraint_trigger_table and never reach
    alerts_bulk. Returns the next free constraint id.
    """
    leaf = next((check for check in constraint_checks
                 if check['operation'] is None and check['targetClass']), None)
    if leaf is None:
        print('SHACL_DEBUG_SYNTHETIC_CIRCUIT: no leaf with a targetClass, skipping')
        return next_id
    target_class = leaf['targetClass']

    not_id = next_id
    next_id += 1
    not_node = utils.init_constraint_check()
    not_node['id'] = not_id
    not_node['operation'] = 'NOT'
    not_node['circuit_level'] = utils.circuit_level_of(constraint_checks, [leaf['id']])
    not_node['targetClass'] = target_class
    not_node['severity'] = 'warning'
    constraint_checks.append(not_node)
    constraint_combination.append({'operation': 'NOT',
                                   'member_constraint_id': leaf['id'],
                                   'target_constraint_id': not_id})

    # Pair the NOT with an existing OR node so the AND lands on level 2.
    members = [not_id]
    or_node = next((check for check in constraint_checks
                    if check['operation'] == 'OR' and
                    check['targetClass'] == target_class), None)
    if or_node is not None:
        members.append(or_node['id'])

    and_id = next_id
    next_id += 1
    and_node = utils.init_constraint_check()
    and_node['id'] = and_id
    and_node['operation'] = 'AND'
    and_node['circuit_level'] = utils.circuit_level_of(constraint_checks, members)
    and_node['targetClass'] = target_class
    and_node['severity'] = 'warning'
    constraint_checks.append(and_node)
    for member in members:
        constraint_combination.append({'operation': 'AND',
                                       'member_constraint_id': member,
                                       'target_constraint_id': and_id})

    print(f'SHACL_DEBUG_SYNTHETIC_CIRCUIT: NOT({leaf["id"]})={not_id}, '
          f'AND{tuple(members)}={and_id} at level {and_node["circuit_level"]}, '
          f'targetClass={target_class}')
    return next_id


sparql_get_countonly_parameters = """
SELECT ?nodeshape ?targetclass ?inheritedTargetclass ?propertypath ?mincount ?maxcount ?severitycode ?property
where {
    ?nodeshape a sh:NodeShape .
    ?nodeshape sh:targetClass ?targetclass .
    ?inheritedTargetclass rdfs:subClassOf* ?targetclass .
    ?nodeshape (sh:property|(sh:or|sh:and|sh:xone)/rdf:rest*/rdf:first|sh:not)+ ?property .
    ?property sh:path ?propertypath .
    ## A property node whose counts are conjoined with a connective and which
    ## has no value shape of its own. The main queries reach a constraint only
    ## through a value shape, so this case is picked up separately rather than
    ## by making that join optional -- the attribute type then has to be
    ## derived from the connective, which is a graph walk, not a join.
    FILTER EXISTS { ?property (sh:or|sh:and|sh:xone|sh:not) ?anyconnective }
    FILTER NOT EXISTS { ?property sh:property ?anyvalueshape }
    FILTER EXISTS { ?property (sh:minCount|sh:maxCount) ?anycount }
    OPTIONAL { ?property sh:minCount ?mincount ; }
    OPTIONAL { ?property sh:maxCount ?maxcount ; }
    OPTIONAL { ?property sh:severity ?severity . ?severity rdfs:label ?severitycode .}
}
"""  # noqa: E501

# Value path -> the NGSI-LD attribute type it implies.
VALUE_PATH_ATTRIBUTE_TYPES = {
    'https://uri.etsi.org/ngsi-ld/hasValue': 'https://uri.etsi.org/ngsi-ld/Property',
    'https://uri.etsi.org/ngsi-ld/hasValueList': 'https://uri.etsi.org/ngsi-ld/ListProperty',
    'https://uri.etsi.org/ngsi-ld/hasJSON': 'https://uri.etsi.org/ngsi-ld/JsonProperty',
    'https://uri.etsi.org/ngsi-ld/hasObject': 'https://uri.etsi.org/ngsi-ld/Relationship',
}


def branch_attribute_type(g, property_node):
    """
    Attribute type of a property node that only carries counts.

    Its own shape says nothing about whether the attribute is a Property or a
    Relationship, so the answer comes from the value shapes inside the
    connective it is conjoined with. Sorted, so a shape that mixes them
    compiles to the same thing on every run rather than picking whichever
    binding the store happened to yield first.
    """
    found = set()
    for clause in connective_clauses(g, property_node):
        for value_shape in g.objects(clause, SH.property):
            for path in g.objects(value_shape, SH.path):
                attribute_type = VALUE_PATH_ATTRIBUTE_TYPES.get(str(path))
                if attribute_type is not None:
                    found.add((str(path), attribute_type))
    types = {attribute_type for _, attribute_type in found}
    if len(types) > 1:
        # The branches disagree: an OPC UA variable is a Property when scalar
        # and a ListProperty when an array, and `sh:maxCount 1` on the node
        # above them means one attribute of EITHER kind. Committing to one
        # branch would count only that kind and alert on the other, so the
        # count spans them -- expressed as no attribute type at all.
        return (None, None)
    return sorted(found)[0] if found else (None, None)


def connective_clauses(g, node):
    """Every branch of every connective directly on this node."""
    for predicate, _ in LIST_CONNECTIVES:
        for collection in g.objects(node, predicate):
            for branch in Collection(g, collection):
                yield branch
    for branch in g.objects(node, SH['not']):
        yield branch


# Paths that make a nested sh:property a VALUE shape rather than an attribute
# shape. Anything else at that position names an NGSI-LD attribute.
NGSILD_VALUE_PATHS = frozenset(VALUE_PATH_ATTRIBUTE_TYPES)


def shape_subtree(g, shape):
    """Every shape node at or beneath this one."""
    seen, frontier = set(), [shape]
    while frontier:
        node = frontier.pop()
        if node in seen:
            continue
        seen.add(node)
        frontier.extend(g.objects(node, SH.property))
        frontier.extend(connective_clauses(g, node))
    return seen


def attribute_shapes(g):
    """
    Every property shape that names an NGSI-LD attribute, with its node shape.

    These are the shapes that must produce constraints. Only node-level
    connectives are descended through: a shape nested inside an attribute shape
    describes that attribute -- its value (ngsi-ld:hasValue and friends), or its
    rdf:type -- rather than naming an attribute of its own, and the compiler
    folds those into the attribute's constraint instead of emitting one.
    """
    for nodeshape in g.subjects(RDF.type, SH.NodeShape):
        if not list(g.objects(nodeshape, SH.targetClass)):
            continue
        seen, frontier = set(), [nodeshape]
        while frontier:
            shape = frontier.pop()
            if shape in seen:
                continue
            seen.add(shape)
            frontier.extend(connective_clauses(g, shape))
            for prop in g.objects(shape, SH.property):
                paths = list(g.objects(prop, SH.path))
                if len(paths) == 1 and str(paths[0]) not in NGSILD_VALUE_PATHS \
                        and paths[0] != RDF.type:
                    yield nodeshape, prop, paths[0]


# Everything on a referenced shape that describes THAT SHAPE rather than the
# value nodes it constrains. Targets are explicitly ignored by sh:node (the
# referenced shape applies to the referring node's values, not to its own
# targets), and the rest are annotations the compiler does not translate.
#
# sh:message is NOT in this list. It describes violations of the constraints
# being copied, and those constraints are now the referring node's -- so the
# message travels with them. This is where the OPC UA generator puts its
# ValueRank messages, and dropping them left the alert with a generated text
# that named a blank node's datatype instead of the rank it violated.
NODE_SHAPE_ANNOTATIONS = frozenset({
    RDF.type, SH.targetClass, SH.targetNode, SH.targetObjectsOf,
    SH.targetSubjectsOf, SH.name, SH.description, SH.order, SH.group,
})

CONNECTIVE_PREDICATES = frozenset({SH['or'], SH['and'], SH.xone, SH['not']})

# A reference chain longer than this is a cycle in practice. The limit exists
# to terminate, not to express a real modelling bound.
MAX_NODE_SHAPE_DEPTH = 10


def node_shape_cycles(g):
    """
    Reference cycles, named by the shapes that form them.

    Inlining resolves a cycle by expanding it forever, so it has to be found
    first. Reporting it as the cycle it is matters: expansion turns A -> B -> A
    into a self-reference on A after one round, and telling an author that A
    references itself when they wrote two shapes sends them to the wrong file.
    """
    edges = {}
    for referring, shape in g.subject_objects(SH.node):
        edges.setdefault(referring, set()).add(shape)

    problems, state = [], {}

    def visit(node, stack):
        state[node] = 'open'
        for following in sorted(edges.get(node, ()), key=str):
            if state.get(following) == 'open':
                cycle = stack[stack.index(following):] + [following]
                trail = ' -> '.join(f'<{n}>' for n in cycle)
                problems.append(f'sh:node references form a cycle: {trail}')
            elif following not in state:
                visit(following, stack + [following])
        state[node] = 'done'

    for node in sorted(edges, key=str):
        if node not in state:
            visit(node, [node])
    return problems


def stable_bnode(g, origin):
    """
    A blank node for the compiler's own shapes, labelled after the node it stems from.

    The parser labels blank nodes with one random prefix per parse and a counter in document order, so
    they sort in document order; an rdflib BNode() is random. The label is the origin's with the first
    serial not yet in the graph, so it sorts next to its origin and is the same in every build. An IRI
    origin is replaced by a digest of it, which makes a plain label.
    """
    stem = origin if isinstance(origin, BNode) else 'u' + hashlib.sha256(str(origin).encode()).hexdigest()[:32]
    serial = 0
    while (BNode(f'{stem}c{serial}'), None, None) in g:
        serial += 1
    return BNode(f'{stem}c{serial}')


def clone_shape_node(g, node, mapping):
    """
    Copy a shape subtree, minting a fresh blank node for every blank node.

    Sharing the original blank nodes instead would be cheaper and wrong twice
    over. A referenced shape used by several properties would give them one
    shared set of clause nodes, so their constraints would collide; and the
    shared nodes stay reachable from the referenced shape as well as from the
    referring one, so walking up from a value shape finds two parents. The
    second one is not hypothetical -- it silently reparented a hasValueList
    count from `hasVariable ==> hasValueList` to a top-level `hasValueList`,
    which then fired on every valid scalar.

    The copy is labelled after its original (stable_bnode): ids are handed out in the order of the
    stringified rows, so a random label numbered the same package differently in every build.
    """
    if not isinstance(node, BNode):
        return node
    if node in mapping:
        return mapping[node]
    fresh = stable_bnode(g, node)
    mapping[node] = fresh
    for predicate, obj in sorted(g.predicate_objects(node), key=str):
        g.add((fresh, predicate, clone_shape_node(g, obj, mapping)))
    return fresh


def remove_shape(g, shape):
    """Drop a shape and everything only it can reach."""
    frontier, seen = [shape], set()
    while frontier:
        node = frontier.pop()
        if node in seen:
            continue
        seen.add(node)
        for predicate, obj in list(g.predicate_objects(node)):
            if isinstance(obj, BNode):
                frontier.append(obj)
            g.remove((node, predicate, obj))


def inline_node_shape(g, referring, shape):
    """
    Copy one referenced shape's constraints onto the node that references it.

    `sh:node S` says the value nodes conform to S, and S carries exactly what
    would otherwise be written inline. Conjoining the two is therefore the
    whole of the semantics -- for the subset that reaches here.
    """
    problems = []
    mapping = {}
    own_connectives = [p for p in CONNECTIVE_PREDICATES if (referring, p, None) in g]

    for predicate, obj in sorted(g.predicate_objects(shape), key=str):
        if predicate in NODE_SHAPE_ANNOTATIONS:
            continue
        if predicate == SH.deactivated:
            # Dropping it would activate constraints the author switched off;
            # copying it would switch off the referring shape's own ones too.
            problems.append(
                f'sh:deactivated on <{shape}> referenced by sh:node is not '
                f'supported: its constraints cannot be conjoined without '
                f'either activating them or deactivating the referring shape.')
            continue
        if predicate in CONNECTIVE_PREDICATES and own_connectives:
            # connective_clauses() iterates EVERY connective on a node and
            # yields their branches as one set, so two sh:or lists on the same
            # node read as a single wider sh:or. That turns an AND of two
            # disjunctions into one disjunction -- strictly weaker, and
            # invisible in the output.
            problems.append(
                f'sh:node <{shape}> carries sh:{str(predicate).rsplit("#", 1)[-1]} '
                f'and the referring shape already carries a connective. '
                f'Conjoining them would read as a single wider connective and '
                f'silently weaken the constraint.')
            continue
        if predicate != SH.property and (referring, predicate, None) in g \
                and obj not in set(g.objects(referring, predicate)):
            problems.append(
                f'sh:node <{shape}> sets {predicate} to {obj}, but the '
                f'referring shape already sets it to '
                f'{sorted(str(o) for o in g.objects(referring, predicate))}. '
                f'The compiler cannot conjoin two values of the same parameter.')
            continue
        g.add((referring, predicate, clone_shape_node(g, obj, mapping)))

    return problems


NODE_CHECK_OPERATION = 'NODE'
NODE_CHECK_CLASS_PREFIX = 'urn:shacl2flink:node-check:'
NODE_CHECK_SEPARATOR = '::'
SUBCLASS_STAR = shape_rows.SUBCLASS_STAR
TARGET_PREDICATES = (SH.targetClass, SH.targetNode, SH.targetSubjectsOf, SH.targetObjectsOf)


def node_check_class(owner_class, relationship):
    """The synthetic target class of a node shape applied to `relationship`'s object on `owner_class`."""
    return URIRef(f'{NODE_CHECK_CLASS_PREFIX}{owner_class}{NODE_CHECK_SEPARATOR}{relationship}')


def is_node_check_class(target_class):
    return target_class is not None and str(target_class).startswith(NODE_CHECK_CLASS_PREFIX)


def shape_closure(g, shape):
    """Every node of a shape's tree: sh:property, the list connectives, sh:not and sh:node, followed."""
    seen, todo = set(), [shape]
    while todo:
        node = todo.pop()
        if node in seen:
            continue
        seen.add(node)
        for predicate, obj in g.predicate_objects(node):
            if predicate in (SH.property, SH['not'], SH.node):
                todo.append(obj)
            elif predicate in (SH['or'], SH['and'], SH.xone):
                todo.extend(Collection(g, obj))
    return seen


def describe_property(g, prop):
    """A property shape as a reader finds it: its node shape and path, or itself when it is named."""
    if isinstance(prop, URIRef):
        return f'<{prop}>'
    owner = next(iter(sorted(g.subjects(SH.property, prop), key=str)), None)
    path = g.value(prop, SH.path)
    where = f'<{owner}>' if isinstance(owner, URIRef) else 'a property shape'
    return f'{where} sh:path <{path}>' if path is not None else where


def node_shape_problems(g, shape):
    """Why a node shape applied to a relationship's object cannot be compiled, as messages."""
    problems = []
    for node in sorted(shape_closure(g, shape), key=str):
        if (node, SH.path, NGSILD.hasObject) in g and (node, SH.node, None) in g:
            problems.append(
                f'<{shape}> applies sh:node to the object of a further relationship. Only one '
                f'relationship is followed from the owning entity; a node shape on the object of a '
                f'relationship of the referenced entity is not evaluated.')
        if (node, SH.sparql, None) in g:
            problems.append(f'<{shape}> holds an sh:sparql constraint, which is not evaluated on the '
                            f'entity a relationship refers to.')
        if (node, SH['not'], None) in g or (node, SH.xone, None) in g:
            problems.append(f'<{shape}> uses sh:not or sh:xone, which are not evaluated on the entity a '
                            f'relationship refers to.')
        for path in g.objects(node, SH.path):
            steps = list(Collection(g, path)) if (path, RDF.first, None) in g else [path]
            if any(g.value(step, SH.inversePath) is not None for step in steps):
                problems.append(f'<{shape}> constrains an inverse path, which is not evaluated on the '
                                f'entity a relationship refers to.')
    return sorted(set(problems))


def severity_code(g, shape):
    labels = sorted(str(label) for severity in g.objects(shape, SH.severity)
                    for label in g.objects(severity, RDFS.label))
    return labels[0] if labels else 'warning'


def extract_relationship_node_checks(g):
    """
    Take the node shapes applied to a relationship's object out of sh:node substitution.

    `sh:node` on the `ngsi-ld:hasObject` value shape of a relationship constrains the entity the
    relationship refers to, not the referring one, so inlining it -- as expand_node_shapes does for every
    other sh:node -- turned its constraints into sub-attributes of the relationship that never match.
    Each such node shape is cloned instead into a shape targeting the synthetic class of its owning class
    and relationship (node_check_class), one per owning class and subclass, and the reference is
    removed. The declaration shape itself is removed when nothing else refers to it.

    Returns (checks, problems): one check per relationship property shape -- its node shape, relationship
    path, synthetic classes and severity -- and the messages for every form that cannot be compiled.
    """
    checks, problems = [], []
    clones = {}                  # clone -> whether each site it is made for applies it
    for value_shape in sorted(g.subjects(SH.path, NGSILD.hasObject), key=str):
        if (value_shape, SH.property, None) in g:
            referring = next(iter(sorted(g.subjects(SH.property, value_shape), key=str)), value_shape)
            problems.append(
                f'{describe_property(g, referring)} has a property shape directly underneath '
                f'ngsi-ld:hasObject. The object of a relationship is an entity, not a set of attributes: '
                f'constrain the referenced entity with sh:node on the ngsi-ld:hasObject value shape.')

    references = sorted(((value_shape, shape) for value_shape, shape in g.subject_objects(SH.node)
                         if (value_shape, SH.path, NGSILD.hasObject) in g),
                        key=lambda pair: (str(pair[0]), str(pair[1])))
    # Judge every declaration shape on the graph as written, before any reference is removed: removing the
    # reference inside a declaration shape first would hide the second hop from the judgement of the outer one,
    # and which comes first is only the order of the blank nodes. A reference that sits inside a declaration
    # shape IS that second hop; it is not extracted on its own, the outer shape's rejection names it.
    closures = {shape: shape_closure(g, shape) for _, shape in references}
    found_by_shape = {shape: node_shape_problems(g, shape) for shape in closures}
    inner = {value_shape for value_shape, _ in references
             if any(value_shape in closure for closure in closures.values())}
    for value_shape, shape in references:
        g.remove((value_shape, SH.node, shape))
        if value_shape in inner:
            continue
        found = found_by_shape[shape]
        if found:
            problems.extend(found)
            continue
        referring = sorted(g.subjects(SH.property, value_shape), key=str)
        sites = [(owner, prop) for prop in referring
                 for owner in sorted(g.subjects(SH.property, prop), key=str)
                 if (owner, SH.targetClass, None) in g]
        if not sites or {prop for _, prop in sites} != set(referring):
            problems.append(
                f'<{shape}> is applied with sh:node to the object of a relationship that is not a '
                f'property of a node shape with sh:targetClass, so no entity owns its alert.')
            continue
        for owner, prop in sites:
            relationship = g.value(prop, SH.path)
            if not isinstance(relationship, URIRef):
                problems.append(f'<{shape}> is applied to the object of {describe_property(g, prop)}, '
                                f'whose path is not a single relationship.')
                continue
            classes = sorted({node_check_class(owner_class, relationship)
                              for target in g.objects(owner, SH.targetClass)
                              for owner_class, _, _ in g.triples((None, SUBCLASS_STAR, target))}, key=str)
            clone = URIRef(f'{NODE_CHECK_CLASS_PREFIX}{owner}{NODE_CHECK_SEPARATOR}{relationship}'
                           f'{NODE_CHECK_SEPARATOR}{shape}')
            mapping = {}
            g.add((clone, RDF.type, SH.NodeShape))
            for predicate, obj in sorted(g.predicate_objects(shape), key=str):
                if predicate == RDF.type or predicate in TARGET_PREDICATES:
                    continue
                g.add((clone, predicate, clone_shape_node(g, obj, mapping)))
            for synthetic in classes:
                g.add((clone, SH.targetClass, synthetic))
            clones.setdefault(clone, []).append(
                not any(is_deactivated(g, node) for node in (owner, prop, value_shape)))
            checks.append({'shape': str(shape), 'property': prop, 'relationship': str(relationship),
                           'classes': [str(synthetic) for synthetic in classes],
                           'severity': severity_code(g, prop)})

    for clone, applied in clones.items():
        if not any(applied):
            # Read by datatype_only_checks: the declaration applies nowhere.
            g.add((clone, SH.deactivated, Literal(True)))
    for shape in sorted({shape for _, shape in references}, key=str):
        if not list(g.subjects(SH.node, shape)) and \
                not any((shape, predicate, None) in g for predicate in TARGET_PREDICATES):
            remove_shape(g, shape)
    return checks, problems


def expand_node_shapes(g):
    """
    Replace every sh:node reference with the constraints it points at.

    The OPC UA generator factors its ValueRank constraints into named shapes
    and references them, rather than inlining the same sh:or(hasValue,
    hasValueList) at every variable. Nothing downstream understands the
    indirection, so a referencing property shape reached the extractor with no
    value shape at all. Resolving it here means the extractor, the circuit
    builder and every SQL template stay untouched.
    """
    cycles = node_shape_cycles(g)
    if cycles:
        raise UnsupportedShape(
            'the following shapes cannot be compiled and would be silently '
            'unvalidated:\n  - ' + '\n  - '.join(cycles))

    referenced = set()
    for _ in range(MAX_NODE_SHAPE_DEPTH):
        references = sorted(g.subject_objects(SH.node),
                            key=lambda pair: (str(pair[0]), str(pair[1])))
        if not references:
            break
        problems = []
        for referring, shape in references:
            g.remove((referring, SH.node, shape))
            referenced.add(shape)
            problems.extend(inline_node_shape(g, referring, shape))
        if problems:
            raise UnsupportedShape(
                'the following shapes cannot be compiled and would be '
                'silently unvalidated:\n  - ' + '\n  - '.join(problems))
    else:
        raise UnsupportedShape(
            f'sh:node references nest deeper than {MAX_NODE_SHAPE_DEPTH}, '
            f'which means they form a cycle.')

    # Every reference now owns a private copy, so the original is dead weight
    # -- and not harmlessly so: its value shapes still answer graph-wide
    # queries, which is how an orphaned hasValueList count came to be
    # published in its own right. A shape with targets of its own is a real
    # node shape that happens to also be referenced, so it stays.
    for shape in sorted(referenced, key=str):
        if not list(g.objects(shape, SH.targetClass)):
            remove_shape(g, shape)


UNIT_CODE = URIRef(str(NGSILD) + 'unitCode')

# What a unit rule says about the unit's VALUE, as opposed to how many units
# there are (sh:minCount, sh:maxCount) or how its violations are reported
# (sh:severity, sh:message). These move to the value shape of the unitCode
# sub-attribute.
UNIT_CODE_VALUE_PARAMETERS = (
    SH['in'], SH.hasValue, SH.datatype, SH.nodeKind, SH['class'], SH.pattern,
    SH.flags, SH.minLength, SH.maxLength, SH.minInclusive, SH.maxInclusive,
    SH.minExclusive, SH.maxExclusive, SH['or'], SH['and'], SH.xone, SH['not'])


def unit_code_value_shapes(g):
    """
    Give every unit rule the value shape of a sub-attribute.

    A unit rule is a nested property shape on ngsi-ld:unitCode inside an
    attribute's property shape -- `[ sh:path ngsi-ld:unitCode ; sh:in ( "KEL" )
    ; sh:minCount 1 ]`, the form the OPC UA tools and SemForge write. In
    NGSI-LD the unitCode is a literal member of the attribute, so the rule has
    no value shape (ngsi-ld:hasValue) of its own, and the extractor, which
    reaches every constraint through a value shape, silently skipped it.

    In the data, the Debezium bridge and the SQLite oracle carry the unit as a
    sub-attribute row under the attribute, named ngsi-ld:unitCode, with the
    code as its value (shacl2flink/unit-codes). So the rule is rewritten into
    what it means for that row: the counts and the severity stay on the
    sub-attribute shape, and what it says about the code moves to a value
    shape `[ sh:path ngsi-ld:hasValue ; ... ]` beneath it. From there on it is
    an ordinary sub-attribute constraint: a missing unit row is a count
    violation per live attribute instance, a code outside sh:in an In
    violation, and both are named after `unitCode`, as a SHACL processor
    names them on the JSON-LD.

    Only the graph the compiler reads is rewritten; the shapes the package
    ships, and that pySHACL validates, are unchanged. A unitCode shape that
    already has a value shape of its own is left as it is.
    """
    rewritten = []
    for shape in sorted(set(g.subjects(SH.path, UNIT_CODE)), key=str):
        # Only under an attribute's property shape: a unitCode on the entity
        # itself is no unit of an attribute.
        if not any(g.value(parent, SH.path) is not None
                   for parent in g.subjects(SH.property, shape)):
            continue
        if list(g.objects(shape, SH.property)):
            continue
        value_shape = stable_bnode(g, shape)
        g.add((shape, SH.property, value_shape))
        g.add((value_shape, SH.path, URIRef(str(NGSILD) + 'hasValue')))
        for parameter in UNIT_CODE_VALUE_PARAMETERS:
            for value in list(g.objects(shape, parameter)):
                g.remove((shape, parameter, value))
                g.add((value_shape, parameter, value))
        rewritten.append(shape)
    return rewritten


def inverse_relationship_predicate(g, path):
    """
    The predicate of a canonical NGSI-LD inverse path, or None.

    Canonical is the two-hop sequence that walks back out of the blank node
    NGSI-LD stores a relationship in:

        sh:path ( [ sh:inversePath ngsi-ld:hasObject ]
                  [ sh:inversePath <predicate> ] )

    Anything else -- a bare inverse, a longer sequence, a nested expression
    in the second hop -- returns None and is reported by unsupported_shapes.
    """
    try:
        steps = list(Collection(g, path))
    except Exception:
        return None
    if len(steps) != 2:
        return None
    if g.value(steps[0], SH.inversePath) != NGSILD.hasObject:
        return None
    predicate = g.value(steps[1], SH.inversePath)
    if predicate is None or isinstance(predicate, BNode):
        return None
    return predicate


def unsupported_shapes(g, compiled):
    """
    Shapes the extractor will not compile, as a list of messages.

    `compiled` is the set of property nodes that produced at least one
    constraint.
    """
    problems = []
    seen_messages = set()

    # Inverse paths. Two things are checked here, and both exist because the
    # alternative is a shape that is accepted and never checked.
    #
    # First the SPELLING. NGSI-LD stores `filter hasCartridge cartridge` as
    # two triples through a blank node, so a bare `[ sh:inversePath
    # hasCartridge ]` has no matches at all -- pyshacl reports nothing for it,
    # and giving it the meaning the author clearly wanted would make this
    # compiler disagree with the reference engine about what a shape MEANS.
    # It is refused, with the spelling that works.
    #
    # Then the PARAMETERS. Only count bounds are evaluated, so sh:class on the
    # referrers, a nodeKind or a value shape would be silently ignored.
    canonical = ('sh:path ( [ sh:inversePath ngsi-ld:hasObject ] '
                 '[ sh:inversePath <predicate> ] )')
    for prop in sorted(g.subjects(SH.path, None), key=str):
        for path in g.objects(prop, SH.path):
            bare = g.value(path, SH.inversePath)
            if bare is not None:
                problems.append(
                    f'<{prop}> uses sh:inversePath directly. An NGSI-LD '
                    f'relationship reaches its target through '
                    f'ngsi-ld:hasObject, so this path matches nothing and the '
                    f'shape would never be checked -- by this compiler or by '
                    f'a standard SHACL engine. Write both hops: {canonical}.')
                continue
            steps = [step for step in g.objects(path, RDF.first)]
            if not steps or not any(g.value(step, SH.inversePath) is not None
                                    for step in steps):
                continue
            inverse = inverse_relationship_predicate(g, path)
            if inverse is None:
                problems.append(
                    f'the inverse path in <{prop}> is not a supported NGSI-LD '
                    f'inverse relationship. Exactly two hops are compiled, '
                    f'the second naming a plain predicate: {canonical}.')
                continue
            supported = {SH.path, SH.minCount, SH.maxCount, SH.severity,
                         SH.message, SH.order, SH.name, SH.description,
                         SH.group, RDF.type}
            written = {str(p) for p in g.predicates(prop, None)}
            extra = sorted(written - {str(s) for s in supported})
            if extra:
                names = ', '.join(p.rsplit('#', 1)[-1] for p in extra)
                problems.append(
                    f'the inverse path shape for <{inverse}> carries '
                    f'parameters the inverse check does not evaluate: {names}. '
                    f'Only sh:minCount/sh:maxCount are compiled on an inverse '
                    f'path, so those parameters would be accepted and never '
                    f'checked.')
            if g.value(prop, SH.minCount) is None and \
                    g.value(prop, SH.maxCount) is None:
                problems.append(
                    f'the inverse path shape for <{inverse}> has no '
                    f'sh:minCount or sh:maxCount. An inverse path constrains '
                    f'nothing but the number of referring entities, so it '
                    f'would be accepted and never checked.')

    # NGSI-LD value predicates the data path cannot represent. create_ngsild_
    # models builds the attributes table from hasValue/hasObject/hasValueList/
    # hasJSON only, so an attribute carrying one of these produces no attribute
    # row at all -- the entity row exists and the attribute simply is not
    # there. A shape constraining one is therefore not merely unchecked: a
    # count over it reports "Found 0" for an attribute that is present, and any
    # bound on it can never fire. Rejected until the data path can see them.
    for value_shape in g.subjects(SH.path, None):
        for path in g.objects(value_shape, SH.path):
            path = str(path)
            if not path.startswith(str(NGSILD) + 'has'):
                continue
            if path in VALUE_PATH_ATTRIBUTE_TYPES:
                continue
            supported = ', '.join(sorted(
                p.rsplit('/', 1)[-1] for p in VALUE_PATH_ATTRIBUTE_TYPES))
            problems.append(
                f'<{path}> is an NGSI-LD value path the data pipeline does not '
                f'build attributes for, so a shape using it would report a '
                f'present attribute as missing rather than checking it. '
                f'Supported value paths are: {supported}.')

    # The extractor descends one connective on the property shape and one on
    # the value shape. A connective on a BRANCH is a third level: its members
    # would contribute nothing, exactly the way a value-level sh:xone used to.
    for value_shape in g.subjects(SH.path, None):
        paths = [str(path) for path in g.objects(value_shape, SH.path)]
        if not any(path in NGSILD_VALUE_PATHS for path in paths):
            continue
        for branch in connective_clauses(g, value_shape):
            for predicate, operation in LIST_CONNECTIVES + ((SH['not'], 'NOT'),):
                if list(g.objects(branch, predicate)):
                    problems.append(
                        f'sh:{operation.lower()} nested inside a branch of the value '
                        f'shape of <{paths[0]}> is not supported. Connectives are '
                        f'descended one level on the property shape and one on the '
                        f'value shape; a third level would contribute no constraint.')

    for nodeshape, prop, path in attribute_shapes(g):
        # The constraint may be attributed to a sub-attribute rather than to
        # this shape -- iff:assembly carrying only iff:torque compiles to a
        # constraint on torque. So the requirement is that the subtree
        # contributes something, not this exact node.
        if not any(str(node) in compiled for node in shape_subtree(g, prop)):
            problems.append(
                f'the property shape for <{path}> in node shape <{nodeshape}> '
                f'produced no constraint. It would be accepted and never checked. '
                f'Check that it has a value shape (sh:property with an ngsi-ld '
                f'path) and that its parameters are ones the compiler supports.')

    problems += attribute_target_problems(g)
    return [p for p in problems if not (p in seen_messages or seen_messages.add(p))]


# What a node shape with sh:targetSubjectsOf may hold besides its node-level sh:sparql constraints: SHACL terms
# that validate nothing. Terms of other vocabularies (rdfs:label, dcterms:source, ...) validate nothing either.
ATTRIBUTE_TARGET_TERMS = {SH.targetSubjectsOf, SH.sparql, SH.message, SH.severity, SH.deactivated, SH.prefixes,
                          SH.name, SH.description, SH.order, SH.group}


def attribute_target_problems(g):
    """A shape with sh:targetSubjectsOf is compiled for its node-level sh:sparql constraints only
    (shacl_sparql_to_sql.attribute_focus); this translation and the one of SPARQL constraints nested in property
    shapes take shapes with sh:targetClass. Any other constraint of it would be accepted and never checked."""
    problems = []
    for shape in sorted(set(g.subjects(SH.targetSubjectsOf, None)), key=str):
        if is_deactivated(g, shape):
            continue
        extra = sorted({p for p in g.predicates(shape, None) if str(p).startswith(str(SH))} -
                       ATTRIBUTE_TARGET_TERMS - {SH.targetClass, SH.targetNode, SH.targetObjectsOf, SH.target})
        if extra:
            names = ', '.join(f'sh:{p[len(str(SH)):]}' for p in extra)
            problems.append(
                f'the node shape <{shape}> has the target sh:targetSubjectsOf and {names}. A shape with '
                f'sh:targetSubjectsOf is compiled for its node-level sh:sparql constraints only; anything else of '
                f'it would be accepted and never checked. Move it to a shape of its own.')
    return problems


def is_deactivated(g, shape):
    return any(getattr(value, 'value', None) is True for value in g.objects(shape, SH.deactivated))


def states_literal_or_iri(g, shape):
    return any(kind in (SH.IRI, SH.Literal) for kind in g.objects(shape, SH.nodeKind))


class RequiredDatatypes:
    """
    The datatypes a shape requires of each value, as a set of tuples: the value
    has to be of one datatype of each.

    `own(node)` gives those a node of the shape states beside its connectives.
    Every tuple is a NECESSARY condition of the shape, read from where it can be
    proven without evaluating a connective: what the shape states itself, what
    its sh:and branches require, and the union over an sh:or whose branches all
    require one. What proves nothing contributes nothing, and as a branch makes
    the whole sh:or require nothing:

    - sh:not and sh:xone;
    - a deactivated shape, to which everything conforms;
    - a branch with an sh:path, which is about other values than the shape's;
    - a branch that leads back to the shape, whose meaning SHACL leaves open.

    Every shape is read once, so a shape shared by many branches costs no more.
    """

    def __init__(self, g, own):
        self.g = g
        self.own = own
        self.required = {}
        self.reachable = {}

    def branches(self, shape):
        """(connective, branches) of the sh:and and sh:or of a shape."""
        return [(predicate, list(Collection(self.g, collection)))
                for predicate in (SH['and'], SH['or'])
                for collection in self.g.objects(shape, predicate)]

    def reach(self, shape):
        """The shapes reached from a shape through sh:and and sh:or."""
        if shape not in self.reachable:
            found = set()
            todo = [shape]
            while todo:
                for _, branches in self.branches(todo.pop()):
                    todo.extend(branch for branch in branches if branch not in found)
                    found.update(branches)
            self.reachable[shape] = found
        return self.reachable[shape]

    def of_branch(self, shape, branch):
        if (branch, SH.path, None) in self.g or shape in self.reach(branch) or branch == shape:
            return frozenset()
        return self.of(branch)

    def of(self, shape):
        if shape in self.required:
            return self.required[shape]
        required = set()
        if not is_deactivated(self.g, shape):
            required.update(self.own(shape))
            for predicate, branches in self.branches(shape):
                parts = [self.of_branch(shape, branch) for branch in branches]
                if predicate == SH['and']:
                    required.update(*parts)
                elif parts and all(parts):
                    # the shortest of each branch: the fewer datatypes, the more it says
                    shortest = [min(part, key=lambda datatypes: (len(datatypes), datatypes)) for part in parts]
                    required.add(tuple(sorted({datatype for datatypes in shortest for datatype in datatypes})))
        self.required[shape] = frozenset(required)
        return self.required[shape]


def datatype_only_checks(g):
    """
    The sh:datatype constraints of value shapes without sh:nodeKind (#1097).

    The rows of the ordinary extraction keep such a datatype unchecked, also as
    a member of a connective: the circuit judges a connective over all instances
    of an attribute together, so a member that starts to fire could raise an
    alert although every instance conforms. The datatypes a property shape
    requires of each instance on its own are added here instead, as rows of
    their own that no connective reads.

    Only a property shape reached from its targeted node shape through
    sh:property alone is considered: under a connective it constrains nothing
    by itself.

    Returns the rows in a stable order: (target class, paths innermost first,
    datatypes, message, severity). No blank node is part of a row, so two builds
    of the same shapes give the same rows.
    """
    found = set()

    # A shape or branch that states sh:nodeKind sh:Literal or sh:IRI requires
    # nothing here: its datatype is checked by the row of the ordinary extraction.
    # Nor does rdf:JSON: the bridge names it @json, the model reader rdf:JSON.
    of_value_shape = RequiredDatatypes(g, lambda node: [] if states_literal_or_iri(g, node) else [
        (str(datatype),) for datatype in g.objects(node, SH.datatype) if datatype != RDF.JSON])
    of_property_shape = RequiredDatatypes(g, lambda node: {
        datatypes for value_shape in g.objects(node, SH.property)
        if g.value(value_shape, SH.path) == NGSILD.hasValue and not states_literal_or_iri(g, value_shape)
        for datatypes in of_value_shape.of(value_shape)})
    too_deep = set()

    def visit(prop, paths, classes, seen):
        path = g.value(prop, SH.path)
        if prop in seen or is_deactivated(g, prop) or not isinstance(path, URIRef) or \
                str(path) in NGSILD_VALUE_PATHS or path == NGSILD.hasObject:
            return
        paths = (str(path),) + paths
        if len(paths) > MAX_SUBPROPERTY_DEPTH + 1:
            # Reported by translate(); one path to each shape is enough.
            if prop in too_deep:
                return
            too_deep.add(prop)
        for datatypes in of_property_shape.of(prop):
            for target_class in classes:
                found.add((target_class, paths, ','.join(datatypes),
                           shape_message(g, prop), severity_code(g, prop)))
        for inner in g.objects(prop, SH.property):
            visit(inner, paths, classes, seen | {prop})

    for nodeshape in g.subjects(RDF.type, SH.NodeShape):
        if is_deactivated(g, nodeshape):
            continue
        classes = {str(inherited) for target in g.objects(nodeshape, SH.targetClass)
                   for inherited, _, _ in g.triples((None, SUBCLASS_STAR, target))}
        for prop in g.objects(nodeshape, SH.property):
            visit(prop, (), classes, frozenset())
    return utils.in_stable_order(found)


def translate(shaclefile, knowledgefile, prefixes, shapes=None):
    """
    Translate shacl properties into SQL constraints.

    Parameters:
        filename: filename of SHACL file
        shapes: optional, the shapes of the SHACL file with the triples of the
            knowledge added, as this builds them: then they are not parsed and
            copied again. They are changed (sh:node inlined, among others).

    Returns:
        sql-statement-list: list of plain SQL objects
        (statementset, tables, views): statementset in yaml format

    """
    # The knowledge may come parsed: create_sql_checks_from_shacl reads it once
    # for this and the other translation (8 s for a 12 MB file). It is only
    # read here; g gets a copy of its triples.
    if shapes is not None:
        g = shapes
    else:
        g = Graph()
        g.parse(shaclefile)
        if isinstance(knowledgefile, (str, os.PathLike)):
            h = Graph()
            h.parse(knowledgefile)
        else:
            h = knowledgefile
        g += h
    # A node shape on a relationship's object is evaluated on the referenced
    # entity, so it is taken out before substitution (openspec
    # gh-985-instance-declaration-shapes).
    node_checks, node_problems = extract_relationship_node_checks(g)
    # Resolve sh:node before anything reads the shapes, so the extractor only
    # ever sees inlined constraints.
    expand_node_shapes(g)
    # A unit rule becomes a constraint on the unitCode sub-attribute row.
    unit_code_value_shapes(g)
    tables = [alerts_bulk_table_object, configs.attributes_table_obj_name,
              configs.rdf_table_obj_name]
    views = [configs.attributes_view_obj_name]
    statementsets = []
    value_statementsets = []
    sqlite = ''
    postgres_constraints = ''
    # Get all NGSI-LD Relationship

    constraint_checks = []
    constraint_combination = []
    constraint_id_counter = 0
    depth_problems = set()

    property_nodes = {}          # property node -> its clause keys
    property_connectives = {}
    clause_nodes = {}            # clause key -> the leaf constraints it holds
    clause_connectives = {}
    focus_paths = {}             # property node -> the path it constrains
    # The shape queries are answered by walking the shape tree
    # (lib/shape_rows.py): rdflib's SPARQL engine needs most of a build for
    # them on a large package. Their SPARQL texts above remain the definition.
    implicit = set()        # keys whose shapes stand beside each other, no connective

    def set_connective(connectives, key, connective):
        """An explicit connective wins over shapes that merely stand beside it."""
        if connective is None:
            if key not in connectives:
                connectives[key] = connective_operation(None)
                implicit.add(key)
            return
        connectives[key] = connective_operation(connective)
        implicit.discard(key)

    qres = utils.in_stable_order(shape_rows.relationship_rows(g, sparql_get_all_relationships))
    for row in qres:
        paths = get_full_path_of_shacl_property(g, row.property)
        if len(paths) > MAX_SUBPROPERTY_DEPTH + 1:
            depth_problems.add(
                f'subproperty depth {len(paths)} is not supported (limit '
                f'{MAX_SUBPROPERTY_DEPTH + 1}) in path {paths}')
            continue
        check = utils.init_constraint_check()
        target_class = row.inheritedTargetclass.toPython() \
            if row.targetclass else None
        property_path = row.propertypath.toPython() if row.propertypath \
            else None
        property_class = row.attributeclass.toPython() if row.attributeclass \
            else None
        mincount = row.mincount.toPython() if row.mincount is not None else 0
        maxcount = row.maxcount.toPython() if row.maxcount is not None else None
        property = row.property.toPython()
        # A property node's own parameters are conjoined with any connective on
        # that node, not a member of it, so they get their own group. At arity
        # 1 that group publishes directly, which is exactly the conjunction.
        node_key = (property + OWN_PARAMS_SUFFIX, target_class) \
            if getattr(row, 'ownparams', None) else (property, target_class)
        # A value shape's connective is its own circuit node, fed into the
        # property's. Folding the two together would evaluate the inner one
        # with the outer one's operator -- fine while both were OR, since OR
        # flattens, but XONE(a, OR(b, c)) is not XONE(a, b, c).
        clause_key = (node_key, str(getattr(row, 'clause', property)))
        set_connective(clause_connectives, clause_key, getattr(row, 'innerconnective', None))
        if node_key not in property_nodes.keys():
            property_nodes[node_key] = []
        if clause_key not in property_nodes[node_key]:
            property_nodes[node_key].append(clause_key)
        set_connective(property_connectives, node_key, getattr(row, 'connective', None))
        focus_paths[node_key] = property_path
        severitycode = row.severitycode.toPython() if row.severitycode \
            else 'warning'
        check['targetClass'] = target_class
        set_attribute_path(check, paths, property_path)
        check['message'] = shape_message(g, row.property)
        check['propertyClass'] = property_class
        check['attributeType'] = 'https://uri.etsi.org/ngsi-ld/Relationship'
        check['maxCount'] = maxcount
        check['minCount'] = mincount
        check['severity'] = severitycode
        check['id'] = constraint_id_counter
        constraint_checks.append(check)
        clause_nodes.setdefault(clause_key, []).append(constraint_id_counter)
        constraint_id_counter += 1
    # Get all NGSI-LD Properties
    qres = utils.in_stable_order(shape_rows.property_rows(g, sparql_get_all_properties))
    for row in qres:
        paths = get_full_path_of_shacl_property(g, row.property)
        if len(paths) > MAX_SUBPROPERTY_DEPTH + 1:
            depth_problems.add(
                f'subproperty depth {len(paths)} is not supported (limit '
                f'{MAX_SUBPROPERTY_DEPTH + 1}) in path {paths}')
            continue
        check = utils.init_constraint_check()
        target_class = row.inheritedTargetclass.toPython() \
            if row.targetclass else None
        property_path = row.propertypath.toPython() if row.propertypath \
            else None
        property_class = row.attributeclass.toPython() if row.attributeclass\
            else None
        mincount = row.mincount.toPython() if row.mincount is not None else None
        maxcount = row.maxcount.toPython() if row.maxcount is not None else None
        property = row.property.toPython()
        # A property node's own parameters are conjoined with any connective on
        # that node, not a member of it, so they get their own group. At arity
        # 1 that group publishes directly, which is exactly the conjunction.
        node_key = (property + OWN_PARAMS_SUFFIX, target_class) \
            if getattr(row, 'ownparams', None) else (property, target_class)
        # A value shape's connective is its own circuit node, fed into the
        # property's. Folding the two together would evaluate the inner one
        # with the outer one's operator -- fine while both were OR, since OR
        # flattens, but XONE(a, OR(b, c)) is not XONE(a, b, c).
        clause_key = (node_key, str(getattr(row, 'clause', property)))
        set_connective(clause_connectives, clause_key, getattr(row, 'innerconnective', None))
        if node_key not in property_nodes.keys():
            property_nodes[node_key] = []
        if clause_key not in property_nodes[node_key]:
            property_nodes[node_key].append(clause_key)
        set_connective(property_connectives, node_key, getattr(row, 'connective', None))
        focus_paths[node_key] = property_path
        severitycode = row.severitycode.toPython() if row.severitycode \
            else 'warning'
        nodekind = row.nodekind if row.nodekind else None
        valuepath = row.valuepath
        # Every one of these tests `is not None` rather than truthiness, and
        # that is not style: rdflib.Literal(0) is FALSY. Written as
        # `if row.maxinclusive`, a bound of 0 -- "at most zero errors", "not
        # above zero" -- was read as "no bound given" and the constraint was
        # dropped from the build. Nothing said so; the shape simply stopped
        # being enforced, which is indistinguishable from a conformant model.
        min_exclusive = row.minexclusive.toPython() if row.minexclusive \
            is not None else None
        max_exclusive = row.maxexclusive.toPython() if row.maxexclusive \
            is not None else None
        min_inclusive = row.mininclusive.toPython() if row.mininclusive \
            is not None else None
        max_inclusive = row.maxinclusive.toPython() if row.maxinclusive \
            is not None else None
        min_length = row.minlength.toPython() if row.minlength is not None \
            else None
        max_length = row.maxlength.toPython() if row.maxlength is not None \
            else None
        pattern = row.pattern.toPython() if row.pattern is not None else None
        ins = row.ins.toPython() if str(row.ins) != '' else None
        # GROUP_CONCAT does not define an order, so the same shape can yield
        # 'integer,double' or 'double,integer' from one build to the next.
        datatypes = ','.join(sorted(row.datatypes.toPython().split(','))) \
            if str(row.datatypes) != '' else None
        hasValue = row.hasValue if row.hasValue is not None else None

        check['targetClass'] = target_class
        set_attribute_path(check, paths, property_path)
        check['message'] = shape_message(g, row.property)
        check['propertyClass'] = property_class
        if nodekind == SH.IRI:
            check['propertyNodetype'] = '@id'
        elif nodekind == SH.Literal:
            check['propertyNodetype'] = '@value'
        else:
            check['propertyNodetype'] = None
        if valuepath == NGSILD['hasValue']:
            check['attributeType'] = 'https://uri.etsi.org/ngsi-ld/Property'
            if hasValue is not None:
                # The check compares by the constant's datatype (#965, #1044,
                # #1045); see sql_check_literal_hasvalue.
                hasValue, check['hasValueType'], problem = has_value_constant(hasValue)
                if problem:
                    depth_problems.add(f'{problem} in path {paths}')
        elif valuepath == NGSILD['hasJSON']:
            check['attributeType'] = 'https://uri.etsi.org/ngsi-ld/JsonProperty'
            check['propertyNodetype'] = '@json'
            if hasValue is not None:
                hasValue = hasValue.toPython()
        elif valuepath == NGSILD['hasValueList']:
            check['attributeType'] = 'https://uri.etsi.org/ngsi-ld/ListProperty'
            check['propertyNodetype'] = '@list'
            if hasValue:
                hasValue = utils.rdf_list_to_pylist(g, hasValue)
        check['maxCount'] = maxcount
        check['minCount'] = mincount
        check['severity'] = severitycode
        check['minExclusive'] = min_exclusive
        check['maxExclusive'] = max_exclusive
        check['minInclusive'] = min_inclusive
        check['maxInclusive'] = max_inclusive
        check['minLength'] = min_length
        check['maxLength'] = max_length
        check['pattern'] = pattern
        check['ins'] = ins
        check['datatypes'] = datatypes
        check['hasValue'] = hasValue
        check['id'] = constraint_id_counter
        # `ins` lists every sh:in member as "lexical"^^datatype
        # (shape_rows.in_token), whatever its kind. A list of anything but
        # plain strings used to be dropped here with a warning, so sh:in
        # ( 0 1 2 ) was silently not checked at all.
        constraint_checks.append(check)
        clause_nodes.setdefault(clause_key, []).append(constraint_id_counter)
        constraint_id_counter += 1

    # Counts written beside a connective, on a node with no value shape of its
    # own. They are conjoined with the connective, so they get their own group
    # and publish independently -- see sparql_get_countonly_parameters.
    for row in utils.in_stable_order(shape_rows.countonly_rows(g, sparql_get_countonly_parameters)):
        paths = get_full_path_of_shacl_property(g, row.property)
        if len(paths) > MAX_SUBPROPERTY_DEPTH + 1:
            depth_problems.add(
                f'subproperty depth {len(paths)} is not supported (limit '
                f'{MAX_SUBPROPERTY_DEPTH + 1}) in path {paths}')
            continue
        value_path, attribute_type = branch_attribute_type(g, row.property)
        if not list(connective_clauses(g, row.property)):
            # Nothing in the connective says what kind of attribute this is, so
            # there is no count to compile.
            continue
        target_class = row.inheritedTargetclass.toPython() if row.targetclass else None
        property_path = row.propertypath.toPython() if row.propertypath else None
        check = utils.init_constraint_check()
        check['targetClass'] = target_class
        set_attribute_path(check, paths, property_path)
        check['message'] = shape_message(g, row.property)
        check['attributeType'] = attribute_type
        if value_path == 'https://uri.etsi.org/ngsi-ld/hasValueList':
            check['propertyNodetype'] = '@list'
        elif value_path == 'https://uri.etsi.org/ngsi-ld/hasJSON':
            check['propertyNodetype'] = '@json'
        check['minCount'] = row.mincount.toPython() \
            if row.mincount is not None else None
        check['maxCount'] = row.maxcount.toPython() \
            if row.maxcount is not None else None
        check['severity'] = row.severitycode.toPython() if row.severitycode else 'warning'
        check['id'] = constraint_id_counter
        node_key = (row.property.toPython() + OWN_PARAMS_SUFFIX, target_class)
        clause_key = (node_key, 'countonly')
        clause_connectives[clause_key] = 'OR'
        if node_key not in property_nodes.keys():
            property_nodes[node_key] = []
        if clause_key not in property_nodes[node_key]:
            property_nodes[node_key].append(clause_key)
        property_connectives[node_key] = 'OR'
        focus_paths[node_key] = property_path
        constraint_checks.append(check)
        clause_nodes.setdefault(clause_key, []).append(constraint_id_counter)
        constraint_id_counter += 1

    # Inverse relationship counts. Appended AFTER every forward loop on
    # purpose: constraint ids are positional, and appending keeps the ids of
    # every existing constraint stable across this feature's introduction.
    qres = utils.in_stable_order(
        shape_rows.inverse_relationship_rows(g, sparql_get_all_inverse_relationships))
    for row in qres:
        inversepath = getattr(row, 'inversepath', None)
        if inversepath is None:
            continue
        mincount = row.mincount.toPython() if row.mincount is not None else None
        maxcount = row.maxcount.toPython() if row.maxcount is not None else None
        if mincount is None and maxcount is None:
            # An inverse path constrains nothing but the count of its
            # referrers; without a bound there is nothing to compile.
            continue
        target_class = row.inheritedTargetclass.toPython() \
            if row.targetclass else None
        inverse_path = inversepath.toPython()
        property = row.property.toPython()
        check = utils.init_constraint_check()
        node_key = (property + OWN_PARAMS_SUFFIX, target_class)
        clause_key = (node_key, 'inversecount')
        clause_connectives[clause_key] = 'OR'
        if node_key not in property_nodes.keys():
            property_nodes[node_key] = []
        if clause_key not in property_nodes[node_key]:
            property_nodes[node_key].append(clause_key)
        property_connectives[node_key] = 'OR'
        focus_paths[node_key] = '^' + inverse_path
        check['targetClass'] = target_class
        check['propertyPath'] = inverse_path
        check['message'] = shape_message(g, row.property)
        check['attributeType'] = INVERSE_RELATIONSHIP_TYPE
        check['maxCount'] = maxcount
        check['minCount'] = mincount
        check['severity'] = row.severitycode.toPython() \
            if row.severitycode else 'warning'
        check['id'] = constraint_id_counter
        constraint_checks.append(check)
        clause_nodes.setdefault(clause_key, []).append(constraint_id_counter)
        constraint_id_counter += 1

    def fold(members, operation, target_class, focus):
        """
        Collapse members into one circuit node, or pass a lone member through.

        OR/AND/XONE at arity 1 all reduce to "violated iff the member
        violated", so the member can stand in for the group. NOT does not.
        """
        nonlocal constraint_id_counter
        if len(members) == 1 and operation != 'NOT':
            return members[0]
        target_constraint_id = constraint_id_counter
        constraint_id_counter += 1
        check = utils.init_constraint_check()
        severity_id = members[0] if members else None
        severity_object = next(iter(utils.checks_with_id(constraint_checks, severity_id)), None)
        check['id'] = target_constraint_id
        check['severity'] = severity_object['severity'] if severity_object else 'warning'
        # Internal node of the constraint circuit. The target class is needed
        # so that connectives which fire on the ABSENCE of a violation
        # (NOT, XONE) can be scoped to the right set of focus nodes.
        check['operation'] = operation
        # A node of this pass is over the values of one attribute, so it is
        # judged per instance of it (#1106); node-level ones are not.
        check['instanceScoped'] = 1
        # A leaf below the node, whose attribute path names the instances a
        # NOT or XONE is judged for (#1176): its own member if that is a leaf,
        # else the leaf its member node names.
        check['scopeConstraintId'] = (severity_object.get('scopeConstraintId')
                                      if severity_object and severity_object.get('operation')
                                      else severity_id)
        check['targetClass'] = target_class
        check['eventName'] = circuit_event_name(operation, focus)
        check['message'] = agreed_message(constraint_checks, members)
        check['circuit_level'] = utils.circuit_level_of(constraint_checks, members)
        constraint_checks.append(check)
        for member in members:
            constraint_combination.append({'operation': operation,
                                           'member_constraint_id': member,
                                           'target_constraint_id': target_constraint_id})
        return target_constraint_id

    # A value shape's connective folds first, then the property's folds over
    # the results. Two levels, so a connective inside a value shape keeps its
    # own operator instead of inheriting the one above it.
    # The AND of shapes beside each other, by node id, with its members. It
    # raises no alert of its own -- the shape names no sh:and -- but lets its
    # members raise theirs, unless a node-level connective reads it.
    implicit_ids = {}
    clause_top = {}
    for clause_key, members in clause_nodes.items():
        clause_top[clause_key] = fold(members,
                                      clause_connectives.get(clause_key, 'OR'),
                                      clause_key[0][1],
                                      focus_paths.get(clause_key[0]))
        if clause_key in implicit and clause_top[clause_key] not in members:
            implicit_ids[clause_top[clause_key]] = members

    # Build the circuit node for each property shape but do NOT publish yet: a
    # property that turns out to sit under a node-level connective has to feed
    # that connective instead of raising an alert of its own.
    property_top = {}
    for property_node, clause_keys in property_nodes.items():
        members = [clause_top[key] for key in clause_keys if key in clause_top]
        if not members:
            continue
        property_top[property_node] = fold(
            members, property_connectives.get(property_node, 'OR'), property_node[1],
            focus_paths.get(property_node))
        if property_node in implicit and property_top[property_node] not in members:
            implicit_ids[property_top[property_node]] = members

    # Connectives attached directly to a NodeShape group whole shapes, so their
    # branches can each constrain a different property. Only a graph walk can
    # recover that tree -- see apply_node_level_logic.
    constraint_id_counter, consumed, node_level_roots = apply_node_level_logic(
        g, prefixes, constraint_checks, constraint_combination,
        property_top, constraint_id_counter)

    # Not before the circuits are built: no connective reads these rows.
    for row in datatype_only_checks(g):
        target_class, paths, datatypes, message, severity = row
        if len(paths) > MAX_SUBPROPERTY_DEPTH + 1:
            depth_problems.add(
                f'subproperty depth {len(paths)} is not supported (limit '
                f'{MAX_SUBPROPERTY_DEPTH + 1}) in path {list(paths)}')
            continue
        check = utils.init_constraint_check()
        check['targetClass'] = target_class
        set_attribute_path(check, paths, paths[0])
        check['message'] = message
        check['propertyNodetype'] = DATATYPE_ONLY
        check['attributeType'] = 'https://uri.etsi.org/ngsi-ld/Property'
        check['severity'] = severity
        check['datatypes'] = datatypes
        check['id'] = constraint_id_counter
        constraint_checks.append(check)
        property_top[('#datatype', row)] = constraint_id_counter
        constraint_id_counter += 1

    # The tops of a node shape applied to a relationship's object feed its node
    # row instead of raising alerts on the referenced entity: one node row per
    # synthetic class, appended after every other row so existing ids stay put.
    node_rows = {}
    for check in node_checks:
        for synthetic in check['classes']:
            if synthetic in node_rows:
                continue
            node_row = utils.init_constraint_check()
            node_row['id'] = constraint_id_counter
            node_row['operation'] = NODE_CHECK_OPERATION
            node_row['targetClass'] = synthetic
            node_row['severity'] = check['severity']
            node_rows[synthetic] = constraint_id_counter
            constraint_id_counter += 1
            constraint_checks.append(node_row)
    target_class_of = {check['id']: check['targetClass'] for check in constraint_checks}
    node_members = {}

    def publish(top_id):
        target_class = target_class_of.get(top_id)
        if is_node_check_class(target_class):
            node_members.setdefault(target_class, []).append(top_id)
            constraint_combination.append({'operation': NODE_CHECK_OPERATION,
                                           'member_constraint_id': top_id,
                                           'target_constraint_id': node_rows[target_class]})
            return
        constraint_combination.append({'operation': 'PUBLISH',
                                       'member_constraint_id': top_id,
                                       'target_constraint_id': -1})

    def publish_shapes(top_id):
        if top_id not in implicit_ids:
            publish(top_id)
            return
        for member in implicit_ids[top_id]:
            publish_shapes(member)
        unused.add(top_id)

    unused = set()
    for property_node, top_id in property_top.items():
        if property_node in consumed:
            continue
        publish_shapes(top_id)
    # An implicit AND nothing reads is not evaluated at all.
    constraint_checks[:] = [c for c in constraint_checks if c.get('id') not in unused]
    constraint_combination[:] = [e for e in constraint_combination
                                 if e['target_constraint_id'] not in unused]
    for root_id in node_level_roots:
        publish(root_id)
    for synthetic, node_id in node_rows.items():
        constraint_combination.append({'operation': 'PUBLISH',
                                       'member_constraint_id': node_id,
                                       'target_constraint_id': -1})
    for check in node_checks:
        if not any(synthetic in node_members for synthetic in check['classes']):
            node_problems.append(
                f'<{check["shape"]}> is applied to the object of '
                f'{describe_property(g, check["property"])} but produced no constraint, so the '
                f'referenced entity would never be checked.')

    # Debug hook. The extractor cannot yet emit AND/NOT/XONE or a circuit deeper
    # than one level, so there is no way to exercise those code paths against a
    # real cluster. Setting SHACL_DEBUG_SYNTHETIC_CIRCUIT grafts a small
    # multi-level circuit onto existing constraints, which keeps the generated
    # SQL and the constraint rows consistent with each other. Never set in
    # production: it publishes nothing, but it does add rows to constraint_table.
    if os.getenv('SHACL_DEBUG_SYNTHETIC_CIRCUIT'):
        constraint_id_counter = inject_synthetic_circuit(
            constraint_checks, constraint_combination, constraint_id_counter)

    tables.append(configs.kafka_topic_ngsi_prefix_name)
    views.append(configs.kafka_topic_ngsi_prefix_name + "-view")
    sqlite += '\n'
    sqlite += "\n".join(utils.add_table_values(constraint_checks,
                                               utils.constraint_table,
                                               utils.SQL_DIALECT.SQLITE,
                                               configs.constraint_table_name))
    postgres_constraints += '\n'
    postgres_constraints += "\n".join(utils.add_table_values(constraint_checks,
                                                             utils.constraint_table,
                                                             utils.SQL_DIALECT.POSTGRES,
                                                             configs.constraint_table_name))
    sql_command_yaml = utils.add_table_values(constraint_checks,
                                              utils.constraint_table,
                                              utils.SQL_DIALECT.SQL,
                                              configs.constraint_table_name)
    value_statementsets.extend(sql_command_yaml)
    tables.append(configs.constraint_table_object_name)
    postgres_constraints += '\n'
    postgres_constraints += "\n".join(utils.add_table_values(constraint_combination,
                                                             utils.constraint_combination_table,
                                                             utils.SQL_DIALECT.POSTGRES,
                                                             configs.constraint_combination_table_name))
    sqlite += '\n'
    sqlite += "\n".join(utils.add_table_values(constraint_combination,
                                               utils.constraint_combination_table,
                                               utils.SQL_DIALECT.SQLITE,
                                               configs.constraint_combination_table_name))
    sql_command_yaml = utils.add_table_values(constraint_combination,
                                              utils.constraint_combination_table,
                                              utils.SQL_DIALECT.SQL,
                                              configs.constraint_combination_table_name)
    value_statementsets.extend(sql_command_yaml)
    sqlite += '\n'
    sql_command_sqlite, sql_command_yaml = create_relationship_sql()
    statementsets.append(sql_command_yaml)
    sqlite += sql_command_sqlite
    sqlite += '\n'
    sql_command_sqlite, sql_command_yaml = create_property_sql()
    sqlite += sql_command_sqlite
    statementsets.append(sql_command_yaml)
    # Only when a node check exists: the constraints of the node shapes, over
    # the entities relationships with a node check refer to.
    if node_rows:
        for create in (create_relationship_sql, create_property_sql):
            sqlite += '\n'
            sql_command_sqlite, sql_command_yaml = create(focus=True)
            sqlite += sql_command_sqlite
            statementsets.append(sql_command_yaml)
    global SHARED_STATEMENTS
    SHARED_STATEMENTS = (4 if node_rows else 2) if SHARED_JOINS else 0
    # Only when an inverse constraint exists: the check is a whole extra job
    # vertex with its own state, and a model without inverse shapes should not
    # pay for it.
    if any(check['attributeType'] == INVERSE_RELATIONSHIP_TYPE
           for check in constraint_checks):
        sqlite += '\n'
        sql_command_sqlite, sql_command_yaml = create_inverse_relationship_sql()
        sqlite += sql_command_sqlite
        statementsets.append(sql_command_yaml)

    # Evaluate the constraint circuit bottom up, one statement per level. The
    # levels are known at build time, so no recursion is needed at runtime.
    levels = sorted({check['circuit_level'] for check in constraint_checks
                     if check['circuit_level'] > 0})
    # The attribute walk of the leaves, for the universe of NOT and XONE judged
    # per instance (#1176); only live attributes count as instances.
    universe_levels = attribute_level_context(filter_deleted=True)
    for level in levels:
        needs_universe = any(check['circuit_level'] == level and
                             check['operation'] in ABSENCE_FIRING_OPERATIONS
                             for check in constraint_checks)
        # Only NOT and XONE need the universe: the entities they range over,
        # joined by type, or the attribute instances for a node over the
        # values of an attribute (#1176). A level with them gets two statements, the universe
        # one for NOT and XONE alone and the other for OR and AND, which are
        # judged per attribute instance (#1106) and, read from the members'
        # verdicts, also reach the circuit nodes of node checks, whose
        # synthetic type no entity has (NOT and XONE are rejected there).
        variants = [(True, True), (False, True)] if needs_universe else [(False, False)]
        for universe, split_by_operation in variants:
            for dialect in (False, True):
                sql_command = Template(sql_combine_logic).render(
                    alerts_bulk_table=alerts_bulk_table,
                    constraint_trigger_table=constraint_trigger_table_name,
                    constraint_combination_table=constraint_combination_table_name,
                    target_class="entities",
                    level=level,
                    needs_universe=universe,
                    split_by_operation=split_by_operation,
                    sqlite=dialect, **universe_levels)
                if dialect:
                    sqlite += sql_command
                else:
                    statementsets.append(sql_command)
    # After the circuit: the node statement reads the verdicts of its members,
    # which may be circuit nodes, and its own verdict is published below.
    if node_rows:
        sqlite += '\n'
        sql_command_sqlite, sql_command_yaml = create_relationship_node_sql(
            max(len(members) for members in node_members.values()) if node_members else 1)
        sqlite += sql_command_sqlite
        statementsets.append(sql_command_yaml)
    tables.append(configs.constraint_combination_table_object_name)
    tables.append(configs.constraint_trigger_table_object_name)
    sqlite += '\n'
    sql_command_yaml = Template(sql_insert_constraint_in_alerts).render(
        alerts_bulk_table=alerts_bulk_table,
        constraint_table=constraint_table_name,
        constraint_trigger_table=constraint_trigger_table_name,
        constraint_combination_table=constraint_combination_table_name,
        target_class="entities",
        sqlite=False)
    sql_command_sqlite = Template(sql_insert_constraint_in_alerts).render(
        alerts_bulk_table=alerts_bulk_table,
        constraint_table=constraint_table_name,
        constraint_trigger_table=constraint_trigger_table_name,
        constraint_combination_table=constraint_combination_table_name,
        target_class="entities",
        sqlite=True)
    statementsets.append(sql_command_yaml)
    sqlite += sql_command_sqlite
    sqlite += '\n'
    tables.append(utils.class_to_obj_name(configs.constraint_table_object_name))
    # Fail loud. Every problem is collected first so one build reports all of
    # them, rather than making the author rediscover them one at a time.
    compiled = {node.removesuffix(OWN_PARAMS_SUFFIX)
                for node, _ in property_nodes if property_nodes[(node, _)]}
    problems = sorted(depth_problems) + sorted(set(node_problems)) + unsupported_shapes(g, compiled)
    if problems:
        raise UnsupportedShape(
            'the following shapes cannot be compiled and would be silently '
            'unvalidated:\n  - ' + '\n  - '.join(problems))

    return sqlite, (statementsets, tables, views, value_statementsets, postgres_constraints)

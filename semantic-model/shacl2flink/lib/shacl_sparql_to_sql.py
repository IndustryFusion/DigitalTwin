import re
import ruamel.yaml
from jinja2 import Template
from rdflib import URIRef, Variable
from rdflib.namespace import OWL, RDF, RDFS, SH
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery


import lib.configs as configs
import lib.utils as utils
import lib.horizon as horizon
from lib.query_check import problem_of
import lib.sparql_to_sql as sparql_to_sql
from lib.sparql_to_sql import translate_sparql

yaml = ruamel.yaml.YAML()
alerts_bulk_table = configs.alerts_bulk_table_name
alerts_bulk_table_object = configs.alerts_bulk_table_object_name

sparql_get_all_sparql_nodes = """
SELECT ?nodeshape ?targetclass ?subjectsof ?message ?select ?severitylabel
where {
    ?nodeshape a sh:NodeShape .
    # the instances of a class, or the attributes which carry a sub-attribute (attribute_focus)
    { ?nodeshape sh:targetClass ?targetclass . } UNION { ?nodeshape sh:targetSubjectsOf ?subjectsof . }
    ?nodeshape sh:sparql ?constraint .
    ?constraint sh:message ?message ;
            sh:select ?select .

    OPTIONAL {
        ?constraint sh:severity ?severity .
        ?severity rdfs:label ?severitylabel .
    }
    # a deactivated shape or constraint contributes nothing, as in SHACL (sh:deactivated true)
    FILTER NOT EXISTS { ?nodeshape sh:deactivated true }
    FILTER NOT EXISTS { ?constraint sh:deactivated true }
}
"""

sparql_get_all_subclasses = """
SELECT ?targetclass ?subclass
where {
    ?subclass rdfs:subClassOf+ ?targetclass .
    FILTER( ?subclass != ?targetclass)
}
"""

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
                {%- if listed %}
                CASE WHEN MAX(hit) = 1
                    THEN '{{severity}}'
                    ELSE 'ok' END AS severity,
                'customer'  customer,
                CASE WHEN MAX(hit) = 1
                {%- if sqlite %}
                THEN group_concat(msg, '; ' ORDER BY msg)
                {%- else %}
                THEN ARRAY_JOIN(ARRAY_SORT(ARRAY_AGG(DISTINCT msg)), '; ')
                {%- endif %}
                ELSE 'All ok' END  as `text`
                {%- else %}
                CASE WHEN MAX(CASE WHEN this IS NOT NULL THEN 1 ELSE 0 END) = 1
                    THEN '{{severity}}'
                    ELSE 'ok' END AS severity,
                'customer'  customer,
                MAX(CASE WHEN this IS NOT NULL
                THEN '{{message}}'
                ELSE 'All ok' END)  as `text`
                {%- endif %}
                {%- if sqlite %}
                ,CURRENT_TIMESTAMP
                {%- endif %}
            {% if listed %}
            FROM (SELECT {% if sqlite %}DISTINCT {% endif %}this_left, CASE WHEN this IS NOT NULL THEN 1 ELSE 0 END AS hit,
                CASE WHEN this IS NOT NULL THEN '{{message}}' END AS msg
            FROM (SELECT A.this as this_left, B.this as this, * FROM (SELECT id as this, `type` from {{targetclass}}_view {{types_constraints}}) as A LEFT JOIN ({{sql_expression}}) as B ON A.this = B.this))
            {%- else %}
            FROM (SELECT A.this as this_left, B.this as this, * FROM (SELECT id as this, `type` from {{targetclass}}_view {{types_constraints}}) as A LEFT JOIN ({{sql_expression}}) as B ON A.this = B.this)
            {%- endif %}
            GROUP BY this_left
"""  # noqa E501


# What is not SPARQL code in a query's text: a string, an IRI, a comment. $this is rewritten only outside of them.
NOT_CODE = re.compile(r'''"""(?:[^"\\]|\\.|"(?!""))*"""|\'\'\'(?:[^'\\]|\\.|'(?!''))*\'\'\'|"(?:[^"\\\n]|\\.)*"'''
                      r'''|'(?:[^'\\\n]|\\.)*'|<[^<>"{}|^`\\\x00-\x20]*>|#[^\n]*''', re.S)
THIS = re.compile(r'[?$]this\b')
THIS_VARIABLE = Variable('this')
# the parts of an algebra node that belong to the same group of patterns as the node (top_level)
SAME_GROUP = {'Project': ('p',), 'Distinct': ('p',), 'Reduced': ('p',), 'Slice': ('p',), 'OrderBy': ('p',),
              'Group': ('p',), 'AggregateJoin': ('p',), 'Filter': ('p',), 'Extend': ('p',), 'Join': ('p1', 'p2'),
              'LeftJoin': ('p1',), 'Minus': ('p1',), 'BGP': ()}


def code_sub(pattern, replacement, text):
    """re.sub only where `text` is SPARQL code, not inside a string, an IRI or a comment."""
    out, last = [], 0
    for skipped in NOT_CODE.finditer(text):
        out.append(pattern.sub(replacement, text[last:skipped.start()]))
        out.append(skipped.group(0))
        last = skipped.end()
    out.append(pattern.sub(replacement, text[last:]))
    return ''.join(out)


def first_brace(text):
    """The position of the first `{` of SPARQL code, or None."""
    last = 0
    for skipped in list(NOT_CODE.finditer(text)) + [None]:
        end = skipped.start() if skipped else len(text)
        position = text.find('{', last, end)
        if position >= 0:
            return position
        if skipped is None:
            return None
        last = skipped.end()


def occurs(node, variable):
    """Whether `variable` occurs anywhere in a part of the algebra."""
    if isinstance(node, Variable):
        return node == variable
    if isinstance(node, dict):
        return any(occurs(value, variable) for key, value in node.items() if not str(key).startswith('_'))
    if isinstance(node, (list, tuple, set)):
        return any(occurs(value, variable) for value in node)
    return False


def all_triples(node):
    """Every triple pattern of a part of the algebra, at any level, inside an EXISTS as well."""
    if isinstance(node, dict):
        found = list(node.get('triples') or ()) if getattr(node, 'name', None) == 'BGP' else []
        for key, value in node.items():
            if not str(key).startswith('_') and key != 'triples':
                found += all_triples(value)
        return found
    if isinstance(node, (list, tuple, set)):
        return [triple for value in node for triple in all_triples(value)]
    return []


# what an expression or a nested group of the algebra is written as, for a message
EXPRESSION_KINDS = {'Filter': 'FILTER (EXISTS and NOT EXISTS too)', 'Extend': 'BIND or a projection expression',
                    'OrderBy': 'ORDER BY', 'Group': 'GROUP BY', 'AggregateJoin': 'GROUP BY or an aggregate',
                    'LeftJoin': 'OPTIONAL'}
NESTED_KINDS = {'LeftJoin': 'OPTIONAL', 'Minus': 'MINUS', 'Union': 'UNION', 'ToMultiSet': 'a sub-select or VALUES',
                'Graph': 'GRAPH', 'values': 'VALUES', 'Project': 'a sub-select'}


def top_level(node, groups, expressions, nested):
    """Splits the algebra of a query's WHERE clause: the triple patterns of its top-level group, one list per
    block of them that the compiler reads as one (a BIND, an OPTIONAL or a `{ }` group ends a block), the
    expressions of that group (FILTER, BIND, ORDER BY, GROUP BY, an EXISTS among them) and the nested groups
    (OPTIONAL, MINUS, UNION, a sub-select, VALUES, GRAPH), each as (what it is written as, the part)."""
    name = getattr(node, 'name', None)
    parts = SAME_GROUP.get(name)
    if parts is None:
        nested.append((NESTED_KINDS.get(name, name), node))
        return
    if name == 'BGP':
        groups.append(list(node.triples))
        return
    for key, value in node.items():
        if str(key).startswith('_') or key == 'PV':
            continue
        if key in parts:
            top_level(value, groups, expressions, nested)
        elif key in ('p', 'p1', 'p2'):
            nested.append((NESTED_KINDS.get(name, name), value))
        else:
            expressions.append((EXPRESSION_KINDS.get(name, name), value))


def attribute_focus(select, subjectsof):
    """A SPARQL constraint on the attributes which carry the sub-attribute `subjectsof` (sh:targetSubjectsOf): its
    $this is such an attribute, at any depth, and `?owner ?attribute $this` names it. The tables hold attributes
    as rows of their entity, and an alert is about an entity: the query is read as one about the entity, $this,
    with its attribute ?focus... at any depth, `$this ?attribute ?focus...`, which carries `subjectsof` (read by
    the query, or added as `?focus... <subjectsof> ?sub...`). Returns the query and the variable of the
    attribute's name, whose table is joined at any depth.

    $this may be read only in the triple patterns of the query's top-level group: as the subject of a pattern,
    and once as the object of `?owner ?attribute $this`, with a variable for the name and for the holder, which
    is read nowhere else. Anything else is refused by name."""
    target = f'With the target sh:targetSubjectsOf <{subjectsof}>'
    try:
        algebra = translateQuery(parseQuery(select)).algebra
    except Exception as error:              # noqa: BLE001 -- any parse error is the query's
        raise utils.SparqlValidationFailed(f'The query does not parse: {error}')
    groups, expressions, nested = [], [], []
    top_level(algebra['p'], groups, expressions, nested)
    triples = [triple for group in groups for triple in group]
    kinds = sorted({kind for kind, part in nested + expressions if occurs(part, THIS_VARIABLE)})
    if kinds:
        raise utils.SparqlValidationFailed(f'{target}, $this is an attribute, which the query may read only in the \
triple patterns of its top-level group. It reads it in: {", ".join(kinds)}.')
    if any(p == THIS_VARIABLE for _, p, _ in triples):
        raise utils.SparqlValidationFailed(f'{target}, $this is an attribute and cannot be a predicate.')
    if len([group for group in groups if any(THIS_VARIABLE in (s, o) for s, _, o in group)]) > 1:
        raise utils.SparqlValidationFailed(f'{target}, the triple patterns of $this (and `?owner ?attribute $this`) \
are split by a BIND, an OPTIONAL or a {{ }} group between them. Write them together, before any BIND.')
    payloads = sparql_to_sql.bgp_translation_utils.PAYLOADS
    subs = {o: p for s, p, o in triples if s == THIS_VARIABLE and p not in payloads and p != RDF.type}
    for s, p, _ in triples:
        if s in subs and p not in payloads:
            raise utils.SparqlValidationFailed(f'{target}, the query reads {p.n3()} of the sub-attribute \
{subs[s].n3()} of $this: a sub-attribute of a sub-attribute of $this is not supported.')
    owners = [triple for triple in triples if triple[2] == THIS_VARIABLE]
    if len(owners) > 1:
        raise utils.SparqlValidationFailed(f'$this is named twice, as ?owner ?attribute $this. {target}, $this is \
an attribute, which has one name.')
    read = [p for s, p, _ in triples if s == THIS_VARIABLE and isinstance(p, URIRef) and
            p not in sparql_to_sql.bgp_translation_utils.PAYLOADS]
    twice = sorted({p for p in read if read.count(p) > 1})
    if twice:
        raise utils.SparqlValidationFailed(f'{target}, $this is an attribute, and the query reads its \
sub-attribute {twice[0].n3()} in two patterns. Read it in one: $this {twice[0].n3()} [ ngsild:hasValue ?v ; \
ngsild:observedAt ?t ].')
    focus = '?focus' + get_suffix()
    start = first_brace(select)
    head, body = select[:start + 1], code_sub(THIS, focus, select[start + 1:])
    if owners:
        owner, name, _ = owners[0]
        if not isinstance(owner, Variable) or owner == THIS_VARIABLE:
            raise utils.SparqlValidationFailed(f'{target}, the holder of $this in `{owner.n3()} {name.n3()} $this` \
must be a variable which is read nowhere else.')
        if not isinstance(name, Variable):
            raise utils.SparqlValidationFailed(f'{target}, the name of the attribute $this in `?{owner} \
{name.n3()} $this` must be a variable: a constant name is not supported.')
        others = [triple for triple in all_triples(algebra) if triple != owners[0]]
        if occurs(others, owner) or occurs(expressions, owner) or occurs(nested, owner) or \
                occurs(algebra.get('PV'), owner) or owner == name:
            raise utils.SparqlValidationFailed(f'?{owner} holds the attribute $this and is read elsewhere. {target}, \
`?{owner} ?{name} $this` only names the attribute: its holder is an entity or an attribute, which the query cannot \
read.')
        if occurs(others, name):
            raise utils.SparqlValidationFailed(f'?{name} names the attribute $this and is read in another triple \
pattern. {target}, `?{owner} ?{name} $this` is the only pattern that may read it.')
        pattern = re.compile(r'[?$]' + re.escape(str(owner)) + r'\s+(?P<name>[?$]' + re.escape(str(name)) +
                             r')\s+' + re.escape(focus) + r'\b\s*\.?')
        found = list(pattern.finditer(body))
        if len(found) != 1:
            raise utils.SparqlValidationFailed(f'{target}, write `?{owner} ?{name} $this` as one triple pattern of \
its own, ended by a dot.')
        name = found[0].group('name')
        at, end = found[0].start(), found[0].end()
    else:
        # in the block of patterns that reads $this, before its first pattern
        name = '?focusname' + get_suffix()
        at = end = max(body.find(focus), 0)
    injected = f'?this {name} {focus} . '
    if not any(s == THIS_VARIABLE and p == URIRef(subjectsof) for s, p, _ in triples):
        # only an attribute which carries the sub-attribute is a focus node, as in SHACL
        # (whatever its type: the row of the sub-attribute is joined, nothing of it read)
        injected += f'{focus} <{subjectsof}> [ <{sparql_to_sql.bgp_translation_utils.INSTANCE}> \
?focussub{get_suffix()} ] . '
    return head + body[:at] + injected + body[end:], name[1:]


TARGETS = (SH.targetClass, SH.targetNode, SH.targetSubjectsOf, SH.targetObjectsOf, SH.target)


def other_targets(graph, shape):
    """A shape with sh:targetSubjectsOf has no other target: each target is compiled into a statement of its own,
    and two statements would write the alert of one entity and shape."""
    found = sorted({(target, value) for target in TARGETS for value in graph.objects(shape, target)}, key=str)
    if len(found) > 1:
        targets = ', '.join(f'{graph.namespace_manager.normalizeUri(t)} {v.n3()}' for t, v in found)
        raise utils.SparqlValidationFailed(f'The shape has the target sh:targetSubjectsOf and other targets \
({targets}). A SPARQL constraint with sh:targetSubjectsOf is compiled only for a shape with that one target.')


def entity_attribute(graph, shape, subjectsof):
    """The sub-attribute of a target sh:targetSubjectsOf <s> is held only by attributes: pySHACL would take an
    entity that carries <s> as a focus node too, which the compiled constraint, about attributes, does not. Refused
    where the shapes or the knowledge say that <s> is an attribute of an entity:
      * a property shape of a node shape with a target (sh:targetClass, sh:targetNode, or a shape that is a
        class) has sh:path <s> -- a property shape nested in a property shape is a sub-attribute's;
      * the knowledge gives <s> an rdfs:domain, which is how it declares an attribute of an entity class."""
    s = URIRef(subjectsof)
    name = graph.namespace_manager.normalizeUri(s)
    own = graph.namespace_manager.normalizeUri(URIRef(shape))
    for node_shape in sorted(set(graph.subjects(RDF.type, SH.NodeShape)), key=str):
        targeted = (node_shape, SH.targetClass, None) in graph or (node_shape, SH.targetNode, None) in graph or \
            (node_shape, RDF.type, RDFS.Class) in graph or (node_shape, RDF.type, OWL.Class) in graph
        if targeted and any((prop, SH.path, s) in graph for prop in graph.objects(node_shape, SH.property)):
            raise utils.SparqlValidationFailed(f'The shape {own} has the target sh:targetSubjectsOf {name}, and \
the shape {graph.namespace_manager.normalizeUri(node_shape)} has it as an attribute of an entity (sh:property with \
sh:path {name}). pySHACL would take such an entity as a focus node, which the compiled constraint, about \
attributes, does not.')
    domains = sorted(graph.objects(s, RDFS.domain), key=str)
    if domains:
        raise utils.SparqlValidationFailed(f'The shape {own} has the target sh:targetSubjectsOf {name}, and the \
knowledge declares it an attribute of the entity class {graph.namespace_manager.normalizeUri(domains[0])} \
(rdfs:domain). pySHACL would take such an entity as a focus node, which the compiled constraint, about attributes, \
does not.')


def get_suffix():
    return sparql_to_sql.bgp_translation_utils.get_unique_suffix(8)


def names_a_variable(message):
    """Whether a constraint's message names a variable ({?x}, {$x}): its alert lists the distinct messages of
    all solutions, sorted and joined with '; ', in both engines, where a constant message is the text as it
    is."""
    return message is not None and re.search(r"\{[\?\$]\w*\}", message) is not None


def add_variables_to_message(message, terms=(), sqlite=True):
    """Replace ?vars or $vars with SQL term

    For instance: "value is {?value}!" => "value is " || IFNULL(`value`, 'NULL') || '!'
    A variable that holds a term (what BIND computed: '"text"', '<iri>') is
    written as its lexical form, as SHACL fills a message.
    Args:
        message (string): string with {?var} or {$var} definition
        terms: names of the variables which hold a term
        sqlite: the dialect

    Returns:
        string: Adapted string
    """
    def column(match):
        name = match.group(2)
        value = f'`{name}`'
        if name in terms:
            value = utils.process_sql_dialect(f'SQL_DIALECT_STRIP_TERM{{{value}}}', sqlite)
        return f"' || IFNULL({value}, 'NULL') || '"
    return re.sub(r"\{([\?\$])(\w*)\}", column, message)


def translate(shaclfile, knowledgefile, prefixes, only=None, compiled=None):
    """
    Translate shacl properties into SQL constraints.

    Parameters:
        shaclname: filename of SHACL file
        knowledgename: filename of knowledge file
        only: the shapes (utils.shape_key) to compile, the shapes the ladder falls back for; None: every shape
        compiled: optional, a dict the number of compiled queries per shape is added to

    Returns:
        sql-statement-list: list of plain SQL objects
        (statementset, tables, views): statementset in yaml format

    """
    g = utils.load_graph(shaclfile, knowledgefile)
    g = utils.transitive_closure(g)
    tables_all = []
    statementsets = []
    sqlite = ''
    # Get all SHACL NODES using SPARQL
    # Both loops below are sorted: an Oxigraph query yields rows in the store's
    # order, which depends on how the graph was loaded, and the generated SQL
    # would follow it.
    qres = utils.in_stable_order(g.query(sparql_get_all_sparql_nodes, initNs=prefixes))
    problems = []
    for row in qres:
        shape = utils.shape_key(g, row.nodeshape)
        if only is not None and shape not in only:
            continue
        target_class = row.targetclass
        message = row.message.toPython() if row.message else None
        select = row.select.toPython() if row.select else None
        nodeshape = utils.strip_class(row.nodeshape.toPython()) if row.nodeshape else None
        targetclass = f'{configs.kafka_topic_ngsi_prefix_name}'
        severitylabel = row.severitylabel.toPython() if row.severitylabel is not None else 'warning'
        focus = None
        try:
            query = select
            if row.subjectsof is not None or (row.nodeshape, SH.targetSubjectsOf, None) in g:
                other_targets(g, row.nodeshape)
            if row.subjectsof is not None:
                entity_attribute(g, row.nodeshape, row.subjectsof)
                query, focus = attribute_focus(select, row.subjectsof)
            sql_expression, tables = translate_sparql(shaclfile, knowledgefile, query, target_class, g,
                                                      horizon.of_rule(g, None, row.nodeshape), focus=focus)
            terms = set(sparql_to_sql.terms)
            sql_expression_yaml = utils.process_sql_dialect(sql_expression, False)
            sql_expression_sqlite = utils.process_sql_dialect(sql_expression, True)
        except Exception as error:              # noqa: BLE001
            # All of them are said, each by its shape: one at a time, without
            # a name, nobody can find the expression to fix.
            problems.append(problem_of(error, row.nodeshape, target_class or row.subjectsof, 'sh:select', message,
                                       select, [shaclfile]))
            continue
        if focus is not None:
            # the entities of any type that hold a focus node, an attribute at any depth which carries the
            # sub-attribute: only they have a result in SHACL, ok or not. An entity that loses its last such
            # attribute leaves the set, as an entity leaves a target class: its row is retracted.
            # The sub-attribute's row and its attribute's row are both live.
            name = str(row.subjectsof).replace("'", "''")
            types_constraints = f"WHERE id IN (SELECT sub.entityId FROM attributes_view AS sub \
JOIN attributes_view AS att ON sub.parentId = att.id AND sub.entityId = att.entityId \
WHERE sub.name = '{name}' AND IFNULL(sub.`deleted`, FALSE) IS FALSE AND IFNULL(att.`deleted`, FALSE) IS FALSE)"
        else:
            # Get all superclasses and create the proper "where command"
            initBindings = {"targetclass": target_class}
            qres_subclasses = g.query(sparql_get_all_subclasses, initNs=prefixes, initBindings=initBindings)
            # one IN list, not one comparison per class joined by OR: Flink's planner overflows its
            # stack on an OR chain of a few hundred classes (#1324)
            types = [str(target_class)] + sorted(str(row.subclass) for row in qres_subclasses)
            types_constraints = 'WHERE `type` IN (' + ', '.join("'" + t.replace("'", "''") + "'" for t in types) + ')'
        sql_command_yaml = Template(sql_check_sparql_base).render(
            alerts_bulk_table=alerts_bulk_table,
            sql_expression=sql_expression_yaml,
            targetclass=targetclass,
            types_constraints=types_constraints,
            message=add_variables_to_message(message, terms, False),
            nodeshape=nodeshape,
            severity=severitylabel,
            listed=names_a_variable(message),
            sqlite=False
        )
        sql_command_sqlite = Template(sql_check_sparql_base).render(
            alerts_bulk_table=alerts_bulk_table,
            sql_expression=sql_expression_sqlite,
            targetclass=targetclass,
            types_constraints=types_constraints,
            message=add_variables_to_message(message, terms, True),
            nodeshape=nodeshape,
            severity=severitylabel,
            listed=names_a_variable(message),
            sqlite=True
        )

        sql_command_sqlite += ";"
        sql_command_yaml += ";"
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
    return sqlite, (statementsets, tables, views)

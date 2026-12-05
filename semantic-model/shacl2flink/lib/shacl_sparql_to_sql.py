import re
import ruamel.yaml
from jinja2 import Template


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
SELECT ?nodeshape ?targetclass ?message ?select ?severitylabel
where {
    ?nodeshape a sh:NodeShape .
    ?nodeshape sh:targetClass ?targetclass .
    ?nodeshape sh:sparql [
            sh:message ?message ;
            sh:select ?select ;
            ] ;

    OPTIONAL {
        ?nodeshape sh:sparql [
            sh:severity ?severity ;
        ] .
        ?severity rdfs:label ?severitylabel .
    }
    # a deactivated shape contributes nothing, as in SHACL (sh:deactivated true)
    FILTER NOT EXISTS { ?nodeshape sh:deactivated true }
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


def translate(shaclfile, knowledgefile, prefixes):
    """
    Translate shacl properties into SQL constraints.

    Parameters:
        shaclname: filename of SHACL file
        knowledgename: filename of knowledge file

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
        target_class = row.targetclass
        message = row.message.toPython() if row.message else None
        select = row.select.toPython() if row.select else None
        nodeshape = utils.strip_class(row.nodeshape.toPython()) if row.nodeshape else None
        targetclass = f'{configs.kafka_topic_ngsi_prefix_name}'
        severitylabel = row.severitylabel.toPython() if row.severitylabel is not None else 'warning'
        try:
            sql_expression, tables = translate_sparql(shaclfile, knowledgefile, select, target_class, g,
                                                      horizon.of_rule(g, None, row.nodeshape))
            terms = set(sparql_to_sql.terms)
            sql_expression_yaml = utils.process_sql_dialect(sql_expression, False)
            sql_expression_sqlite = utils.process_sql_dialect(sql_expression, True)
        except Exception as error:              # noqa: BLE001
            # All of them are said, each by its shape: one at a time, without
            # a name, nobody can find the expression to fix.
            problems.append(problem_of(error, row.nodeshape, target_class, 'sh:select', message,
                                       select, [shaclfile]))
            continue
        # Get all superclasses and create the proper "where command"
        initBindings = {"targetclass": target_class}
        qres_subclasses = g.query(sparql_get_all_subclasses, initNs=prefixes, initBindings=initBindings)
        types_constraints = f"WHERE (`type` = '{target_class}'"
        for row_subclass in sorted(qres_subclasses, key=lambda r: str(r.subclass)):
            types_constraints += f" OR `type` = '{row_subclass.subclass}'"
        types_constraints += ')'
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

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
"""
ALPHA: compile the SPARQL constraints and rules of a KMS into data
(SPARQL_ENGINE=ladder). lib/sparql_ladder_sql.py renders the SQL which runs it.

Every triple pattern becomes a row, every query a join tree over its patterns.
All queries run through ONE ladder of joins on (tree node, key of the shared
variables); what a level does with a row travels with the row. So the Flink job
grows with the height of the highest tree, not with the number of queries.

A binding row is a string of slots joined with SEP: three per pattern (subject,
object, observedAt), the right slots appended to the left ones, an empty slot is
unbound. Terms are written as <iri>, "literal" or _:blank.
"""
import copy
import decimal
import json
import math
import re
from rdflib import BNode, Literal, URIRef, Variable, RDF, RDFS, XSD
from rdflib.paths import MulPath, SequencePath
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue

import lib.utils as utils
import lib.horizon as horizon
from lib.bgp_translation_utils import ngsild
from lib.shacl_construct_to_sql import sparql_get_all_rule_nodes
from lib.shacl_sparql_to_sql import sparql_get_all_sparql_nodes, sparql_get_all_subclasses
import lib.sparql_to_sql as sparql_to_sql
import lib.sparql_scope as sparql_scope

SEP = '\x01'
RDF_TYPE = str(RDF.type)
PAYLOAD = {str(ngsild['hasValue']): 'value', str(ngsild['hasObject']): 'object', str(ngsild['observedAt']): 'time'}
# xsd:double and xsd:decimal are both DOUBLE in classic: one operator, written by value (#1209, #1439)
CASTS = {XSD.integer: 'integer', XSD.float: 'float', XSD.double: 'double', XSD.decimal: 'double', XSD.string: 'string',
         XSD.dateTime: 'dateTime'}
AGGREGATES = ('count', 'sum')


class UnsupportedQuery(utils.UnsupportedShape):
    """A query the ladder cannot compile: a build error, unless the build falls back to classic for its shape."""


class Coverage:
    """
    What the ladder compiles of a build. Given to compile_rules, a refused query does not stop it: its shape is
    refused as a whole, as the constraints of a shape share one alert, and the build compiles the shape with the
    classic method (openspec shacl2flink/sparql-compilation, "A shape the ladder refuses falls back to classic").
    """

    def __init__(self):
        # a shape is named by utils.shape_key: the constraints, the rules and classic each read another graph
        self.queries = {}           # shape -> the number of its SPARQL constraints and rules
        self.refused = {}           # shape -> what the ladder does not support in it, one text per refused query

    def count(self, shape):
        self.queries[shape] = self.queries.get(shape, 0) + 1

    def refuse(self, shape, err):
        self.refused.setdefault(shape, []).append(str(err))


def term(node):
    """The one spelling of a term. Unlike utils.format_node_type, numbers are quoted as well."""
    if isinstance(node, URIRef):
        return f'<{node}>'
    if isinstance(node, BNode):
        return f'_:{node}'
    return f'"{node}"'


NUMERIC = (XSD.integer, XSD.decimal, XSD.double, XSD.float, XSD.int, XSD.long, XSD.short,
           XSD.nonNegativeInteger, XSD.positiveInteger, XSD.negativeInteger, XSD.nonPositiveInteger,
           XSD.unsignedInt, XSD.unsignedLong, XSD.unsignedShort, XSD.byte, XSD.unsignedByte)


def constant(node):
    """A constant of an expression as a value of the ladder, its kind with it:
    <iri>, a number bare, true or false, `string` for a string, "literal" else.
    See kind."""
    if isinstance(node, URIRef):
        return f'<{node}>'
    if node.datatype in NUMERIC:
        return str(node)
    if node.datatype == XSD.boolean:
        return 'true' if node.toPython() is True else 'false'
    if node.datatype in (None, XSD.string) or node.language is not None:
        return f'`{node}`'
    return f'"{node}"'


def is_number(text):
    try:
        float(text)
    except ValueError:
        return False
    return True


# ---------------------------------------------------------------------------
# Join trees
# ---------------------------------------------------------------------------

class Leaf:
    height = 0
    slots = 3

    def __init__(self, p, src, s, o, ts=None):
        self.p, self.src = p, src
        self.cs = self.co = None
        self.filters = []
        self.vars = [None, None, None if ts is None else str(ts)]
        for pos, node in enumerate((s, o)):
            if isinstance(node, (Variable, BNode)):
                self.vars[pos] = str(node)
            elif node is not None and pos == 0:
                self.cs = term(node)
            elif isinstance(node, Literal) and node.datatype in NUMERIC:
                # by its value: the knowledge writes a number bare, an attribute in quotes
                self.filters.append(['=', ['s', 1], ['c', constant(node)]])
            elif node is not None:
                self.co = term(node)
        if self.vars[0] is not None and self.vars[0] == self.vars[1]:
            raise UnsupportedQuery(f'the variable ?{self.vars[0]} as subject and object of one triple')
        if ts is not None:
            # observedAt is a triple of its own: an attribute without one does not match
            self.filters.append(['bound', ['s', 2]])

    def layout(self):
        return {var: pos for pos, var in enumerate(self.vars) if var is not None}

    def leaves(self):
        return [self]


class Join:
    def __init__(self, left, right, kind='inner', env=None):
        self.left, self.right, self.kind = left, right, kind
        self.conditions = []
        # of a left join: the FILTER of its OPTIONAL over both sides, decided per pair of rows in the join (udf_match)
        self.matching = []
        llay, rlay = left.layout(), right.layout()
        self.on = [(['s', llay[v]], rlay[v]) for v in llay if v in rlay]
        # A variable the left side has bound with BIND is part of the key too.
        for var in rlay:
            if env and var in env and var not in llay:
                self.on.append((resolve(env[var], llay), rlay[var]))

    @property
    def height(self):
        return 1 + max(self.left.height, self.right.height)

    @property
    def slots(self):
        return self.left.slots + self.right.slots

    def layout(self):
        result = dict(self.left.layout())
        if self.kind != 'anti':
            for var, slot in self.right.layout().items():
                result.setdefault(var, slot + self.left.slots)
        return result

    def leaves(self):
        return self.left.leaves() + self.right.leaves()


def canonical(tree):
    """A tree as text, the same in every process: what decides a tie between two trees."""
    if isinstance(tree, Leaf):
        return json.dumps([tree.p, tree.src, tree.cs, tree.co, tree.vars, tree.filters], sort_keys=True)
    return json.dumps([tree.kind, canonical(tree.left), canonical(tree.right), tree.conditions], sort_keys=True)


def plan(trees):
    """Join connected trees first and keep the result low: its height is the number of levels needed.
    The trees come in the order rdflib gives their triples, which changes with the process's hash
    seed: sorted first, the same package compiles to the same rows, so a deploy of it keeps the job."""
    trees = sorted(trees, key=canonical)
    while len(trees) > 1:
        best = None
        for i, a in enumerate(trees):
            for j in range(i + 1, len(trees)):
                b = trees[j]
                rank = (not set(a.layout()) & set(b.layout()), 1 + max(a.height, b.height),
                        abs(a.height - b.height), a.slots + b.slots, i, j)
                if best is None or rank < best:
                    best = rank
        i, j = best[-2:]
        right = trees.pop(j)
        left = trees.pop(i)
        trees.append(Join(left, right))
    return trees[0] if trees else None


# ---------------------------------------------------------------------------
# Expressions: ['s', slot] | ['c', term] | [operator, argument...]; before the
# slots are known a variable is ['v', name].
# ---------------------------------------------------------------------------

def variables(ast):
    if ast[0] == 'v':
        return {ast[1]}
    return set().union(set(), *[variables(arg) for arg in ast[1:] if isinstance(arg, list)])


def resolve(ast, layout):
    """Replace the variables with their slots."""
    if ast[0] == 'v':
        if ast[1] not in layout:
            raise UnsupportedQuery(f'the variable ?{ast[1]} where nothing binds it')
        return ['s', layout[ast[1]]]
    return [ast[0]] + [resolve(arg, layout) if isinstance(arg, list) else arg for arg in ast[1:]]


def find_aggregate(ast):
    if ast[0] == 'agg':
        return ast
    return next((found for found in (find_aggregate(a) for a in ast[1:] if isinstance(a, list)) if found), None)


def replace_aggregate(ast, replacement):
    if ast[0] == 'agg':
        return replacement
    return [ast[0]] + [replace_aggregate(a, replacement) if isinstance(a, list) else a for a in ast[1:]]


def to_json(ast):
    return json.dumps(ast, separators=(',', ':'))


def conjuncts(expr):
    if getattr(expr, 'name', None) == 'ConditionalAndExpression':
        return conjuncts(expr.expr) + [c for other in expr.other for c in conjuncts(other)]
    return [expr]


def group_nodes(node, mandatory=True):
    """(algebra node, whether every solution of the group has it) of a group: not inside an expression, so not inside
    FILTER (NOT) EXISTS, and what an OPTIONAL holds is not mandatory."""
    if not isinstance(node, CompValue):
        return
    yield node, mandatory
    if node.name in ('Join', 'LeftJoin', 'Union', 'Minus'):
        yield from group_nodes(node.p1, mandatory and node.name != 'Union')
        yield from group_nodes(node.p2, mandatory and node.name == 'Join')
    elif 'p' in node:
        yield from group_nodes(node.p, mandatory)


def pinned_ends(root, bound):
    """
    {variable: IRI} of a query's pattern, or of a FILTER NOT EXISTS: FILTER(?v = <IRI>) of the outermost group sets
    ?v, where else only an end of rdfs:subClassOf* stands for it. Every solution then has ?v = <IRI>, so the end can
    be the IRI (#1423). Not where anything else binds ?v (another triple, a BIND, the enclosing pattern), as the IRI
    would replace a comparison with it, and not where an OPTIONAL alone holds the path, as ?v may be unbound there.

    Args:
        root: the algebra
        bound: the variables the enclosing patterns bind
    """
    node = root
    while node.name != 'Filter':
        if node.name not in ('SelectQuery', 'ConstructQuery', 'Project', 'Distinct', 'AggregateJoin', 'Group',
                             'Extend'):
            return {}
        node = node.p
    named = {}
    for cond in conjuncts(node.expr):
        if getattr(cond, 'name', None) == 'RelationalExpression' and cond.op == '=':
            for var, iri in ((cond.expr, cond.other), (cond.other, cond.expr)):
                if isinstance(var, Variable) and isinstance(iri, URIRef):
                    named.setdefault(str(var), iri)
    ends, other = set(), set(bound)
    for part, mandatory in group_nodes(root):
        if part.name == 'Extend':
            other.add(str(part.var))
        for s, p, o in part.triples if part.name == 'BGP' else ():
            for term_ in (s, p, o):
                if isinstance(term_, Variable):
                    if not isinstance(p, MulPath):
                        other.add(str(term_))
                    elif mandatory:
                        ends.add(str(term_))
    return {var: iri for var, iri in named.items() if var in ends - other}


class Query:
    """One SPARQL query as a join tree plus the expressions its BINDs give."""

    def __init__(self, relationships, outer=None):
        self.relationships = relationships
        self.env = outer.env if outer else {}
        self.entities = outer.entities if outer else {'this'}
        self.aggregated = outer.aggregated if outer else set()
        self.group = None
        self.outer_tree = None
        # {variable: IRI}: ends of rdfs:subClassOf* a FILTER sets (pinned_ends), also of the enclosing patterns
        self.pinned = dict(outer.pinned) if outer else {}
        self.pins = None            # those of this pattern, once it is read

    def expression(self, e, env=None):
        env = self.env if env is None else env

        def sub(x):
            return self.expression(x, env)

        if isinstance(e, Variable):
            return env.get(str(e), ['v', str(e)])
        if isinstance(e, (Literal, URIRef)):
            return ['c', constant(e)]
        name = e.name
        if name == 'RelationalExpression':
            if e.op in ('IN', 'NOT IN'):
                found = ['or'] + [['=', sub(e.expr), sub(o)] for o in e.other]
                return found if e.op == 'IN' else ['not', found]
            return [e.op, sub(e.expr), sub(e.other)]
        if name in ('ConditionalAndExpression', 'ConditionalOrExpression'):
            return ['and' if 'And' in name else 'or', sub(e.expr)] + [sub(o) for o in e.other]
        if name == 'UnaryNot':
            return ['not', sub(e.expr)]
        if name == 'Builtin_BOUND':
            return ['bound', sub(e.arg)]
        if name == 'Builtin_IF':
            return ['if', sub(e.arg1), sub(e.arg2), sub(e.arg3)]
        if name == 'Builtin_STR':
            return ['string', sub(e.arg)]
        if name == 'Builtin_CONCAT':
            return ['join'] + [sub(a) for a in e.arg]
        if name in ('AdditiveExpression', 'MultiplicativeExpression'):
            result = sub(e.expr)
            for op, other in zip(e.op, e.other):
                result = [op, result, sub(other)]
            return result
        if name == 'Function':
            if e.iri in CASTS and len(e.expr) == 1:
                return [CASTS[e.iri], sub(e.expr[0])]
            raise UnsupportedQuery(f'the function <{e.iri}>')
        if name.startswith('Aggregate_') and name[10:].lower() in AGGREGATES:
            # The attributes whose variables are written inside an aggregate
            # are read with their history, as the classic method does.
            self.aggregated |= variables(self.expression(e.vars, {}))
            return ['agg', name[10:].lower(), e.distinct == 'DISTINCT', sub(e.vars)]
        raise UnsupportedQuery(f'the expression {name}')

    def bgp(self, triples):
        nodes, payload = {}, {}
        # An attribute is a blank node or a variable that holds a payload.
        holders = {s for s, p, _ in triples if str(p) in PAYLOAD}
        for s, p, o in triples:
            # what an attribute's instance holds besides its payloads is a sub-attribute, also on a path
            first = p.args[0] if isinstance(p, SequencePath) else p
            if s in holders | {s for s, q, _ in triples if q == ngsild['hasJSON']} and isinstance(first, URIRef) \
                    and not str(first).startswith(str(ngsild)) and first != RDF.type:
                raise UnsupportedQuery(f'the sub-attribute <{first}> of an attribute')
        for s, p, o in triples:
            if (isinstance(o, BNode) or isinstance(o, Variable) and o in holders) and isinstance(p, URIRef):
                nodes[o] = (s, p)
        for s, p, o in triples:
            if s in nodes and str(p) in PAYLOAD:
                payload.setdefault(s, {})[PAYLOAD[str(p)]] = o
        for s, p, o in triples:
            # Anything else inside the [ ... ] of an attribute would be dropped.
            if (s in payload or s in nodes and str(p).startswith(str(ngsild))) and str(p) not in PAYLOAD:
                if p == ngsild['hasJSON']:
                    raise UnsupportedQuery('the JSON payload (ngsild:hasJSON) of an attribute')
                if not str(p).startswith(str(ngsild)):
                    # its facts are the attributes of entities only (sparql_ladder_sql.attribute_facts)
                    raise UnsupportedQuery(f'the sub-attribute <{p}> of an attribute')
                raise UnsupportedQuery(f'<{p}> of an attribute')

        # hasValue and observedAt of one attribute are one row of it
        attributes = {}
        for node, content in payload.items():
            key = nodes[node]
            if key in attributes and set(attributes[key]) & set(content):
                key = key + (node,)
            attributes.setdefault(key, {}).update(content)
        leaves = []
        for key, content in attributes.items():
            s, p = key[:2]
            if 'value' in content and 'object' in content:
                raise UnsupportedQuery(f'<{p}> with hasValue and with hasObject')
            is_relationship = 'object' in content or 'value' not in content and str(p) in self.relationships
            leaves.append(Leaf(str(p), 'R' if is_relationship else 'P', s,
                               content.get('object', content.get('value')), content.get('time')))
            self.entities.add(str(s))

        # A relationship counts only when its object exists as an entity.
        subjects = {str(key[0]) for key in attributes} | {str(s) for s, _, _ in triples if not isinstance(s, BNode)}
        for content in attributes.values():
            target = content.get('object')
            if isinstance(target, Variable) and str(target) not in subjects | self.entities:
                leaves.append(Leaf(RDF_TYPE, 'E', target, None))
                self.entities.add(str(target))

        stars = []
        for s, p, o in triples:
            if o in payload or s in payload:
                continue
            if isinstance(p, MulPath):
                # rdfs:subClassOf*: the knowledge holds the closure but for the zero-length step of a class in no
                # rdfs:subClassOf triple, which an outer join on the bound ends gives (#1144)
                stars.append((self.pinned.get(str(s), s), self.pinned.get(str(o), o)))
                continue
            if not isinstance(p, URIRef):
                raise UnsupportedQuery(f'the predicate {p}')
            leaves.append(Leaf(str(p), None, s, o))
        tree = plan(leaves)
        for s, o in stars:
            tree = self.zero_or_more(tree, s, o)
        # bound by BIND before the pattern: the pattern holds that value
        for var in sorted({var for leaf in leaves for var in leaf.vars[:2] if var in self.env}):
            if not variables(self.env[var]):
                self.add_condition(tree, ['=', ['v', var], self.env[var]])
        return tree

    def zero_or_more(self, tree, s, o):
        """`s rdfs:subClassOf* o` as the classic method compiles it (#1144): the knowledge's rdfs:subClassOf
        joined outer on the ends the rest of the pattern binds, and kept where it has a row or where the two
        ends are one node, the zero-length step. An end nothing before it binds is refused."""
        # An end the enclosing pattern binds (inside NOT EXISTS): the leaf that binds it there joins this pattern
        # too. The anti join keys on the shared variables, so it restricts nothing the outer row does not hold.
        for node in (s, o):
            if isinstance(node, (Variable, BNode)) and (tree is None or str(node) not in tree.layout()) and \
                    self.outer_tree is not None:
                binding = next((leaf for leaf in self.outer_tree.leaves() if str(node) in leaf.vars), None)
                if binding is not None:
                    binding = copy.deepcopy(binding)
                    tree = binding if tree is None else Join(tree, binding, 'inner', self.env)
        if tree is None:
            raise UnsupportedQuery('rdfs:subClassOf* without a pattern that binds one of its ends')
        layout = tree.layout()
        ends = []
        for node in (s, o):
            if isinstance(node, (Variable, BNode)):
                if str(node) not in layout:
                    raise UnsupportedQuery('rdfs:subClassOf* with an end that no other pattern binds')
                ends.append(['v', str(node)])
            else:
                ends.append(self.expression(node))
        join = Join(tree, Leaf(str(RDFS.subClassOf), 'K', s, o), 'left', self.env)
        if not join.on:
            raise UnsupportedQuery('rdfs:subClassOf* between two constants')
        matched = ['bound', ['s', tree.slots]]      # the knowledge's subject, where it has a row
        join.conditions.append(['or', matched, resolve(['='] + ends, join.layout())])
        return join

    def add_condition(self, tree, cond):
        """Put a FILTER as deep as its variables allow: the less a join has to keep, the better."""
        used = variables(cond)
        if isinstance(tree, Leaf):
            const = cond[2][1] if cond[0] == '=' and cond[1][0] == 'v' and cond[2][0] == 'c' else None
            # An IRI, or a text which reads as no number, is matched with the
            # stored term; anything else is compared as evaluate does.
            stored = const if const and kind(const) == 'I' else \
                f'"{lexical(const)}"' if const and kind(const) == 'S' else None
            if stored and tree.vars[1] == cond[1][1] and tree.co is None:
                tree.co = stored
            else:
                tree.filters.append(resolve(cond, tree.layout()))
            return
        for child in (tree.left, tree.right):
            if used and used <= set(child.layout()) and (tree.kind == 'inner' or child is tree.left):
                self.add_condition(child, cond)
                return
        tree.conditions.append(resolve(cond, tree.layout()))

    def pin(self, root):
        """Set the ends of rdfs:subClassOf* which a FILTER of this pattern names, before the pattern is read."""
        bound = set(self.env) | (set(self.outer_tree.layout()) if self.outer_tree is not None else set())
        self.pins = pinned_ends(root, bound)
        for var, iri in self.pins.items():
            self.pinned[var] = iri
            self.env[var] = ['c', constant(iri)]

    def unpin(self):
        """A variable only a FILTER NOT EXISTS names is unbound outside it, and another one there may name another
        IRI: the environment is shared with the enclosing pattern."""
        for var in self.pins:
            del self.env[var]

    def tree(self, node):
        if self.pins is None:
            self.pin(node)
        name = node.name
        if name in ('SelectQuery', 'ConstructQuery', 'Project', 'Distinct', 'AggregateJoin'):
            return self.tree(node.p)
        if name == 'Group':
            self.group = [str(v) for v in node.expr or [] if isinstance(v, Variable)]
            if len(self.group) != len(node.expr or []):
                raise UnsupportedQuery('GROUP BY an expression')
            return self.tree(node.p)
        if name == 'BGP':
            return self.bgp(node.triples)
        if name in ('Join', 'LeftJoin'):
            left, right = self.tree(node.p1), self.tree(node.p2)
            optional_filter = name == 'LeftJoin' and getattr(node.expr, 'name', None) != 'TrueFilter'
            if left is None and name == 'LeftJoin' and right is not None:
                left = Leaf(RDF_TYPE, 'E', Variable('this'), None)
            if optional_filter and right is None:
                raise UnsupportedQuery('a FILTER inside OPTIONAL without a triple')
            if left is None or right is None:
                return right if left is None else left
            join = Join(left, right, 'inner' if name == 'Join' else 'left', self.env)
            if optional_filter:
                self.optional_filter(join, node.expr)
            return join
        if name == 'Extend':
            tree = self.tree(node.p)
            self.env[str(node.var)] = self.expression(node.expr)
            return tree
        if name == 'Filter':
            return self.filter(node)
        raise UnsupportedQuery(f'{name} in the WHERE clause')

    def optional_filter(self, join, expr):
        """OPTIONAL { P FILTER(e) }: e is the condition of the left join (#1440). A conjunct over the optional side's
        variables only filters its rows before the join; the others decide per pair of rows, so a row of the left
        side none of whose matches pass keeps the optional side unbound."""
        right = set(join.right.layout())
        for cond in conjuncts(expr):
            expression = self.expression(cond)
            used = variables(expression)
            if used and used <= right and not used & set(join.left.layout()):
                self.add_condition(join.right, expression)
            else:
                join.matching.append(resolve(expression, join.layout()))

    def filter(self, node):
        tree = self.tree(node.p)
        if tree is None:
            # FILTERs only: the empty pattern has one solution per focus node, the instances of the target class
            # (an attribute as $this is refused before, constraint_rules)
            tree = Leaf(RDF_TYPE, 'E', Variable('this'), None)
        absent = []
        for cond in conjuncts(node.expr):
            if getattr(cond, 'name', None) == 'Builtin_NOTEXISTS':
                absent.append(cond.graph)
            else:
                self.add_condition(tree, self.expression(cond))
        for graph in absent:
            nested = Query(self.relationships, self)
            nested.outer_tree = tree        # what binds the variables it shares with this pattern
            inner = nested.tree(graph)
            nested.unpin()
            if inner is None:
                raise UnsupportedQuery('NOT EXISTS without a triple')
            tree = Join(tree, inner, 'anti', self.env)
        return tree

    def finish(self, tree):
        if tree is None:
            raise UnsupportedQuery('no triple in the WHERE clause')
        for leaf in tree.leaves():
            if leaf.src is None:
                leaf.src = 'E' if leaf.p == RDF_TYPE and leaf.vars[0] in self.entities else 'K'
            if self.group is not None and leaf.src in ('P', 'R') and leaf.vars[1] in self.aggregated:
                leaf.src += 'H'
        return tree


def pattern_rows(rule, tree, levels, root_key):
    """
    The rows of one tree. The root sits on level `levels`, every node one level
    below its parent, so a level feeds the next one only. A left row carries the
    path up to where its branch joins from the right, per level:
    [join kind, conditions, right slots, next side, next key, next node].
    """
    rows = []

    def walk(tree, level, node, side, key, path):
        if isinstance(tree, Leaf):
            rows.append({'p': tree.p, 'src': tree.src, 'cs': tree.cs or '', 'co': tree.co or '',
                         'flt': to_json(['and'] + tree.filters) if tree.filters else '',
                         'lvl': level + 1, 'node': node, 'side': side, 'key': to_json(key),
                         'path': to_json([path.get(i, 0) for i in range(1, levels + 1)]) if side == 'L' else ''})
            return
        walk.joins += 1
        this = f'{rule}.{walk.joins}'
        step = [tree.kind, ['and'] + tree.conditions if tree.conditions else 0, tree.right.slots, side, key, node]
        if tree.matching:
            step.append(['and'] + tree.matching)
        walk(tree.left, level - 1, this, 'L', [left for left, _ in tree.on], {**path, level: step})
        walk(tree.right, level - 1, this, 'R', [['s', right] for _, right in tree.on], {})

    walk.joins = 0
    walk(tree, levels, rule, 'Z', root_key, {})
    return rows


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

class Rule:
    """A compiled query: its tree, where it runs and the rows which say what becomes of its result."""

    def __init__(self, name, query, tree, horizon_ms=None):
        self.name, self.query, self.tree = name, query, tree
        # the time horizon of its aggregate over history (lib/horizon.py)
        self.horizon_ms = horizon_ms
        self.layout = tree.layout()
        # Attribute history is unbounded, so it must not enter the joins over
        # the live model, whose state never expires.
        self.ladder = 'current' if query.group is None else 'history'
        if self.ladder == 'history':
            # A history leaf reads the window of its own horizon: its source
            # names it (PH7200000), so the facts of each (attribute, horizon)
            # pair come from that pair's window, and rules of one horizon over
            # an attribute share it (sparql_ladder_sql.facts).
            if self.horizon_ms is None:
                self.horizon_ms = horizon.default_ms()
            for leaf in tree.leaves():
                if leaf.src in ('PH', 'RH'):
                    leaf.src += str(self.horizon_ms)
        self.root_key = []
        self.rows = []              # (kind, row)

    def value(self, var):
        return resolve(self.query.env.get(var, ['v', var]), self.layout)


def history_source(src):
    """(P|R, horizon ms) of a history leaf's source (PH7200000), else None"""
    found = re.fullmatch(r'([PR])H(\d*)', src or '')
    if not found:
        return None
    return found[1], int(found[2]) if found[2] else None


def message_ast(message, rule):
    parts = ['concat']
    for part in re.split(r'(\{[?$]\w+\})', message):
        var = re.fullmatch(r'\{[?$](\w+)\}', part)
        if var:
            parts.append(rule.value(var[1]))
        elif part:
            parts.append(['c', f'"{part}"'])
    return parts


def parse(text):
    try:
        return translateQuery(parseQuery(text)).algebra
    except Exception as err:
        raise utils.SparqlValidationFailed(f'Failed to parse: {text}') from err


def failing_for(shape, text, err):
    query = re.sub(r'^\s*PREFIX.*$', '', text, flags=re.M | re.I).strip()
    return UnsupportedQuery(f'SPARQL_ENGINE=ladder does not support {err}. Change the query of {shape} or build with '
                            f'SPARQL_ENGINE=classic. The query:\n{query}')


def scoped(shape, text, algebra):
    """The algebra of the query, unless a BIND in it reads what its group does not bind: refused as by the
    classic method, which answers it no better (lib/sparql_scope.py)."""
    unbound = sparql_scope.unbound_in_bind(algebra, text)
    if unbound:
        query = re.sub(r'^\s*PREFIX.*$', '', text, flags=re.M | re.I).strip()
        raise utils.UnsupportedShape(f'{unbound} Change the query of {shape}. The query:\n{query}')
    return algebra


def constraint_rules(g, prefixes, relationships, coverage=None):
    rules = []
    for num, row in enumerate(utils.in_stable_order(g.query(sparql_get_all_sparql_nodes, initNs=prefixes))):
        name = f'S{num}'
        text = row.select.toPython()
        shape = utils.shape_key(g, row.nodeshape)
        if coverage is not None:
            coverage.count(shape)
        try:
            # an invalid ifa:horizon on the shape stops the build, as for a rule (construct_rules)
            horizon_ms = horizon.of_rule(g, None, row.nodeshape)
            if row.subjectsof is not None:
                raise UnsupportedQuery(f'the target sh:targetSubjectsOf <{row.subjectsof}>, an attribute as $this')
            query = Query(relationships)
            tree = query.finish(query.tree(scoped(row.nodeshape, text, parse(text))))
            if query.group is not None:
                raise UnsupportedQuery('GROUP BY in a constraint')
            rule = Rule(name, query, tree, horizon_ms)
            rule.root_key = [rule.value('this')]
            msg = to_json(message_ast(row.message.toPython(), rule))
        except UnsupportedQuery as err:
            if coverage is None:
                raise failing_for(row.nodeshape, text, err) from err
            coverage.refuse(shape, err)
            continue
        rule.shape = shape
        event = f'SPARQLConstraintComponent({utils.strip_class(row.nodeshape.toPython())})'
        severity = row.severitylabel.toPython() if row.severitylabel is not None else 'warning'
        types = {str(row.targetclass)}
        for sub in g.query(sparql_get_all_subclasses, initNs=prefixes, initBindings={'targetclass': row.targetclass}):
            types.add(str(sub.subclass))
        rule.rows = [('constraint', {'rule': name, 'type': cls, 'event': event, 'severity': severity, 'msg': msg})
                     for cls in sorted(types)]
        rules.append(rule)
    return rules


def output_attributes(template, relationships):
    """[(entity variable, attribute, value variable)] of a CONSTRUCT"""
    nodes = {o: (s, p) for s, p, o in template if isinstance(o, BNode)}
    result = []
    for s, p, o in template:
        if s not in nodes:
            continue
        entity, name = nodes[s]
        if p != ngsild['hasValue'] or str(name) in relationships or not isinstance(o, Variable) or \
                not isinstance(entity, Variable):
            raise UnsupportedQuery('constructing anything else than the value of a Property from a variable')
        result.append((str(entity), str(name), str(o)))
    if not result or len(result) * 2 != len(template):
        raise UnsupportedQuery('a CONSTRUCT template which is not a list of attributes')
    return sorted(result)


def construct_rules(g, relationships, coverage=None):
    rules = []
    found = sorted(g.query(sparql_get_all_rule_nodes),
                   key=lambda r: (str(r.nodeshape), str(r.construct), str(r.targetclass)))
    for num, row in enumerate(found):
        name = f'C{num}'
        text = row.construct.toPython()
        shape = utils.shape_key(g, row.nodeshape)
        if coverage is not None:
            coverage.count(shape)
        try:
            algebra = scoped(row.nodeshape, text, parse(text))
            query = Query(relationships)
            tree = query.tree(algebra)
            if tree is None:
                raise UnsupportedQuery('no triple in the WHERE clause')
            # the rule applies to the instances of its target class only: the class and its subclasses in the
            # knowledge, known when the SHACL is compiled, as the constraints' rows hold them; the target class
            # whether or not the knowledge declares it (#1144)
            types = {str(row.targetclass)} | {str(sub.subclass) for sub in g.query(
                sparql_get_all_subclasses, initNs={'rdfs': RDFS}, initBindings={'targetclass': row.targetclass})}
            typed = Leaf(RDF_TYPE, 'E', Variable('this'), Variable('this type'))
            typed.filters.append(['in', ['s', 1]] + [['c', term(URIRef(cls))] for cls in sorted(types)])
            tree = Join(tree, typed)
            rule = Rule(name, query, query.finish(tree), horizon.of_rule(g, row.rule, row.nodeshape))
            rule.rows = [construct_row(rule, *output)
                         for output in output_attributes(algebra.template, relationships)]
        except UnsupportedQuery as err:
            if coverage is None:
                raise failing_for(row.nodeshape, text, err) from err
            coverage.refuse(shape, err)
            continue
        rule.shape = shape
        rules.append(rule)
    return rules


def construct_row(rule, entity, attribute, var):
    query = rule.query
    row = {'rule': rule.name, 'name': attribute, 'id': utils.attribute_id_suffix(attribute),
           'sqlite_id': utils.attribute_id_suffix(attribute, sqlite=True)}
    value = query.env.get(var, ['v', var])
    if query.group is None:
        row.update(entity=to_json(rule.value(entity)), value=to_json(resolve(value, rule.layout)))
        return 'construct', row
    # the group is the GROUP BY variables plus the instance of the target class
    group = sorted({*query.group, entity, 'this'})
    layout = {v: pos for pos, v in enumerate(group)}
    aggregate = find_aggregate(value)
    if aggregate is None:
        raise UnsupportedQuery('GROUP BY without an aggregate in the constructed value')
    value = resolve(replace_aggregate(value, ['s', len(group)]), layout)
    _, function, distinct, argument = aggregate
    row.update(entity=to_json(['s', layout[entity]]), value=to_json(value),
               group=to_json([rule.value(v) for v in group]), function=function + ('-distinct' if distinct else ''),
               argument=to_json(resolve(argument, rule.layout)))
    return 'aggregate', row


def compile_rules(g, knowledge_graph, prefixes, coverage=None):
    """
    Args:
        g: shapes and knowledge with the closure of the classes, for the constraints
        knowledge_graph: shapes and knowledge, for the rules
        prefixes: of the queries over the graphs
        coverage: a Coverage, to collect the refused shapes instead of stopping at the first refused query.
            Every rule of a refused shape is left out, also those compiled; the others keep their names.
    """
    # The same reading of the shapes as the classic method.
    relationships = set()
    for graph in (g, knowledge_graph):
        sparql_to_sql.read_attributes(graph)
        relationships |= set(sparql_to_sql.relationships)
    rules = constraint_rules(g, prefixes, relationships, coverage) + \
        construct_rules(knowledge_graph, relationships, coverage)
    if coverage is None:
        return rules
    return [rule for rule in rules if rule.shape not in coverage.refused]


# ---------------------------------------------------------------------------
# Evaluation. The Flink twin is FlinkSqlGateway/sparql-udf; both are tested
# with tests/sparql-ladder-vectors.json.
# ---------------------------------------------------------------------------

def lexical(value):
    if isinstance(value, bool):
        return 'true' if value else 'false'     # STR of a truth value, as SPARQL writes it
    return value[1:-1] if len(value) > 1 and value[0] in '<"\'`' else value


NUMBER = re.compile(r'[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?')


def kind(value):
    """I an IRI, P a literal of the data (an attribute's value, a text of the
    knowledge), T a text (what STR and CONCAT give), S a string constant, N a
    number (of the knowledge, a constant, computed), B a truth value."""
    if isinstance(value, bool) or value in ('true', 'false'):
        return 'B'
    first = value[:1]
    if first in ('<', '_'):
        return 'I'
    if first == "'":
        return 'T'
    if first == '`':
        return 'S'
    if first == '"':
        return 'P'
    return 'N' if NUMBER.fullmatch(value) else 'P'


def number(value):
    """The value of a number, or of a literal of the data which reads as one, else None"""
    if value is None or isinstance(value, bool):
        return None
    text = lexical(value)
    return float(text) if kind(value) in ('N', 'P') and NUMBER.fullmatch(text) else None


def number_term(value):
    """Written out, a whole number without a fraction, as SQL writes an INTEGER"""
    if not math.isfinite(value):
        return None
    return '0' if value == 0 else f'{decimal.Decimal(repr(value)).normalize():f}'


def float_term(value):
    """xsd:float of a number, written as SPARQL writes it"""
    return repr(float(value)) if math.isfinite(value) else None


ORDER = {'=': lambda x, y: x == y, '!=': lambda x, y: x != y, '<': lambda x, y: x < y,
         '>': lambda x, y: x > y, '<=': lambda x, y: x <= y, '>=': lambda x, y: x >= y}


def compare(op, left, right):
    """As the classic method compiles SPARQL's comparisons: numbers by their
    value, texts by their characters; a text and a number are unequal and not
    ordered; a number and a literal which reads as none are an error."""
    kinds = kind(left), kind(right)
    numbers = number(left), number(right)
    unequal = {'=': False, '!=': True}.get(op)
    if 'S' in kinds:
        # a string constant: by its text with any literal, else as the terms
        other = kinds[1] if kinds[0] == 'S' else kinds[0]
        if other in ('S', 'T', 'P'):
            return ORDER[op](lexical(left), lexical(right))
        return ORDER[op](rdf_term(left), rdf_term(right))
    if 'T' in kinds:
        other, k = (right, kinds[1]) if kinds[0] == 'T' else (left, kinds[0])
        if k == 'T' or k == 'P' and number(other) is None:
            return ORDER[op](lexical(left), lexical(right))
        return unequal
    if None not in numbers:
        return ORDER[op](*numbers)
    if 'N' in kinds and 'I' not in kinds and 'B' not in kinds:
        return None             # a number and a literal which reads as none
    if kinds == ('P', 'P') and numbers == (None, None):
        return ORDER[op](lexical(left), lexical(right))
    if kinds in (('I', 'I'), ('B', 'B')):
        return ORDER[op](lexical(left), lexical(right)) if op in ('=', '!=') else None
    return unequal


def rdf_term(value):
    """The text of a value's RDF term, as the classic method compares terms"""
    k = kind(value)
    if k in ('S', 'T', 'P'):
        return f'"{lexical(value)}"'
    return lexical(value) if k == 'B' else value


DATETIME = re.compile(r'([0-9]{4}-[0-9]{2}-[0-9]{2})[T ]([0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]{1,3})[0-9]*)?Z?')


def truth(value):
    return value if isinstance(value, bool) else {'true': True, 'false': False}.get(value)


def evaluate(ast, slots):
    op = ast[0]
    if op == 's':
        return slots[ast[1]] or None if ast[1] < len(slots) else None
    if op == 'c':
        return ast[1]
    if op in ('and', 'or'):
        # SPARQL's logic of three values: an error (None) decides nothing
        # when another operand decides alone
        values = [truth(evaluate(a, slots)) for a in ast[1:]]
        decisive = op == 'or'
        if any(v is decisive for v in values):
            return decisive
        return None if any(v is None for v in values) else not decisive
    if op == 'bound':
        return evaluate(ast[1], slots) is not None
    if op == 'in':
        # ['in', expression, ['c', constant], ...]: the OR of its comparisons with '=', an IRI by
        # one look-up (a rule's target class and its subclasses, #1324)
        value = evaluate(ast[1], slots)
        if value is None:
            return None
        constants = [c[1] for c in ast[2:]]
        if kind(value) == 'I' and all(kind(c) == 'I' for c in constants):
            return value in set(constants)
        return evaluate(['or'] + [['=', ['c', value], ['c', c]] for c in constants], slots)
    if op == 'if':
        condition = truth(evaluate(ast[1], slots))
        if condition is None:
            return None             # an error in the condition is an error of IF
        return evaluate(ast[2] if condition else ast[3], slots)
    if op == 'concat':
        # the text of a message: every value as its text, NULL for none
        values = [evaluate(a, slots) for a in ast[1:]]
        return "'" + ''.join('NULL' if v is None else lexical(v) for v in values) + "'"
    args = [evaluate(a, slots) for a in ast[1:]]
    if any(a is None for a in args):
        return None
    if op == 'not':
        value = truth(args[0])
        return None if value is None else not value
    if op in ORDER:
        return compare(op, *args)
    if op == 'string':
        return f"'{lexical(args[0])}'"
    if op == 'join':
        # SPARQL CONCAT takes texts: a number, an IRI or a truth value is none
        if any(kind(a) not in ('T', 'S', 'P') for a in args):
            return None
        return "'" + ''.join(lexical(a) for a in args) + "'"
    if op == 'dateTime':
        match = DATETIME.fullmatch(lexical(args[0]))
        return f'"{match[1]}T{match[2]}.{(match[3] or "").ljust(3, "0")}Z"' if match else None
    numbers = [number(a) for a in args]
    if any(n is None for n in numbers):
        return None
    if op == 'integer':
        return f'{int(numbers[0])}' if abs(numbers[0]) < 1e18 else None
    if op == 'float':
        return float_term(numbers[0])
    if op == 'double':
        return number_term(numbers[0])
    left, right = numbers
    if op == '/' and right == 0:
        return None
    return number_term(left + right if op == '+' else left - right if op == '-' else
                       left * right if op == '*' else left / right)


def key_part(value):
    """Equal values, equal keys: a number by its value, a text and a literal of
    the data which reads as no number by their characters."""
    if isinstance(value, bool):
        value = lexical(value)
    n = number(value)
    if n is not None:
        return '#' + (number_term(n) or lexical(value))
    if kind(value) in ('T', 'S', 'P'):
        return "'" + lexical(value)
    return value


def make_key(key, slots):
    """Unbound never joins. Every part ends with SEP, so no two keys run into each other."""
    values = [evaluate(part, slots) for part in key]
    return None if any(v is None for v in values) else ''.join(key_part(v) + SEP for v in values)


def holds(condition, slots):
    return not condition or evaluate(condition, slots) is True


def udf_route(lvl, node, side, key, flt, path, s, o, ts):
    """A fact as a leaf row: [level, node, side, key, bindings, path] or NULL"""
    if s is None or o is None:
        return None
    slots = [v.replace(SEP, '') for v in (s, o, ts or '')]
    if not holds(json.loads(flt) if flt else None, slots):
        return None
    return json.dumps([lvl, node, side, make_key(json.loads(key), slots), SEP.join(slots), path])


def udf_step(level, path, left, right):
    """A joined row as an input of the next level, or NULL"""
    if left is None or not path:
        return None
    kind, condition, width, side, key, node = json.loads(path)[level - 1][:6]
    if kind == 'inner' and right is None or kind == 'anti' and right is not None:
        return None
    bindings = left + SEP + (right if right is not None else SEP * (width - 1))
    slots = bindings.split(SEP)
    if not holds(condition, slots):
        return None
    return json.dumps([level + 1, node, side, make_key(key, slots), bindings, path if side == 'L' else ''])


def udf_match(level, path, left, right):
    """Whether a pair of rows joins on a level: the condition of an OPTIONAL's FILTER over both (#1440), true for a
    step without one. An error does not hold."""
    if left is None or right is None or not path:
        return True
    step = json.loads(path)[level - 1]
    if not step or len(step) < 7:
        return True
    return holds(step[6], (left + SEP + right).split(SEP))


def udf_value(expression, bindings):
    if expression is None or bindings is None:
        return None
    value = evaluate(json.loads(expression), bindings.split(SEP))
    return lexical(value) if isinstance(value, bool) else value


def udf_text(expression, bindings):
    value = udf_value(expression, bindings)
    return None if value is None else lexical(value)


def udf_group(group, bindings):
    if group is None or bindings is None:
        return None
    slots = bindings.split(SEP)
    return SEP.join(evaluate(g, slots) or '' for g in json.loads(group))


SQLITE_FUNCTIONS = {'sparql_route': (9, udf_route), 'sparql_step': (4, udf_step), 'sparql_value': (2, udf_value),
                    'sparql_text': (2, udf_text), 'sparql_group': (2, udf_group), 'sparql_match': (4, udf_match)}


def register_sqlite(connection):
    for name, (num_args, function) in SQLITE_FUNCTIONS.items():
        connection.create_function(name, num_args, function, deterministic=True)

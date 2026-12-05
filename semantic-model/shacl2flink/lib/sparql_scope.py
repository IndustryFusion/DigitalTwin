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

"""What a BIND sees (#1143).

SPARQL evaluates a BIND over the patterns of its group before it, and over
nothing else: in `OPTIONAL { … BIND(?l AS ?k) }` a ?l that only the outside
binds is unbound, and so is ?k. Both compilation methods would read the outer
?l instead and answer otherwise, so such a BIND is refused by name, in both.

$this is bound everywhere (SHACL binds it before the query runs), and a
pattern inside EXISTS sees the outer bindings (they are substituted into it),
so neither counts.
"""

import re

from rdflib.plugins.sparql.parserutils import CompValue
from rdflib.term import Variable

BOUND_EVERYWHERE = {'this'}
SUBSTITUTED = ('Builtin_EXISTS', 'Builtin_NOTEXISTS')


def named(expr):
    """The variables an expression reads, outside of EXISTS."""
    if isinstance(expr, Variable):
        return {str(expr)}
    if isinstance(expr, CompValue):
        if expr.name in SUBSTITUTED:
            return set()
        return set().union(*(named(value) for value in expr.values()))
    if isinstance(expr, (list, tuple)):
        return set().union(*(named(value) for value in expr))
    return set()


def written(query, var):
    """The BIND as the author wrote it, or its outline."""
    found = re.search(rf'BIND\s*\((.+?)\s+AS\s+\?{re.escape(var)}\s*\)', query or '', re.I | re.S)
    return f'BIND({" ".join(found.group(1).split())} AS ?{var})' if found else f'BIND(… AS ?{var})'


def unbound_in_bind(algebra, query=None):
    """Why a BIND of the query reads what its group does not bind, or None."""
    if not isinstance(algebra, CompValue):
        return None
    if algebra.name == 'Extend' and isinstance(algebra.get('p'), CompValue) and '_vars' in algebra.p:
        bound = {str(v) for v in algebra.p['_vars']} | BOUND_EVERYWHERE
        missing = sorted(named(algebra.expr) - bound)
        if missing:
            names = ' and '.join(f'?{name}' for name in missing)
            return (f'{written(query, str(algebra.var))} names {names}, which the group does not bind before it: '
                    f'SPARQL evaluates a BIND over the patterns of its group before it alone, so ?{algebra.var} is '
                    f'unbound there. Bind {names} in the group before the BIND, or move the BIND out of the group.')
    for key in ('p', 'p1', 'p2'):
        if key in algebra:
            reason = unbound_in_bind(algebra[key], query)
            if reason:
                return reason
    return None

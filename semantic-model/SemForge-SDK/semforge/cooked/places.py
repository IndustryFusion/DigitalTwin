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

"""Where a shape constrains an attribute: every place, in every statement and file (#1476).

Turtle lets a file say more about a shape in a second statement, and a
package may keep its shapes in several files. The editor addresses a property
shape by its path -- the chain of `sh:path` steps from the shape -- and used
to look in one statement only: an attribute constrained in another was "no
property shape", and one constrained in both was changed in one of them while
the other stayed in force.

So an edit asks here. A path that stands once is edited where it stands. One
that stands several times is refused, naming every place, before anything is
written: they are separate property shapes, SHACL applies all of them, and
only the author knows whether they differ on purpose.

Steps are compared as IRIs: two files may write one term with two prefixes.
"""

import os
from dataclasses import dataclass
from functools import lru_cache

from ..errors import PackageError
from ..rdfio import TurtleIndex, property_blocks
from ..rdfio.turtle_index import _prefixes, _resolve


class SeveralPlaces(PackageError):
    """The path stands in more than one place: an edit of one would leave the others."""


@dataclass(frozen=True)
class Place:
    """One property shape: its file, that file's text, its statement and its block."""
    path: str
    text: str
    statement: object
    group: object

    @property
    def line(self):
        return self.text.count('\n', 0, self.group.start) + 1


@lru_cache(maxsize=16)
def _table(text):
    return _prefixes(text)


def _iri(text, token):
    prefixes, base = _table(text)
    return _resolve(str(token), prefixes, base)


def _wanted(texts, chain):
    """Per step, every IRI it may mean: as any of these files reads it."""
    return [{_iri(text, step) for text in texts} | {str(step)} for step in chain]


def _follow(text, groups, wanted):
    """Every block reached by the steps -- not only the first one."""
    found = list(groups)
    for depth, names in enumerate(wanted):
        if depth:
            found = [child for group in found for child in group.children]
        found = [g for g in found if g.path and (_iri(text, g.path) in names or g.path in names)]
    return found


def statements(package, shape):
    """[(file, text, statement)] about `shape`, in the order of the files and within each."""
    index = package.index('shapes')
    return [(path, index.source_of(path), block) for path, block in index.blocks_for(shape)]


def _found(about, wanted):
    return [Place(path, text, block, group) for path, text, block in about
            for group in _follow(text, property_blocks(text, block), wanted)]


def component_places(package, shape, chain):
    """The Places of the path in the components' statements about the shape."""
    about = [entry for entry in statements(package, shape) if package.component_of(entry[0]) is not None]
    return _found(about, _wanted(list(dict.fromkeys(text for _, text, _ in about)), chain))


def places(package, shape, chain):
    """Every Place of the path. With components, the package's own when it has
    any -- that is what it may change -- and the component's otherwise."""
    about = statements(package, shape)
    wanted = _wanted(list(dict.fromkeys(text for _, text, _ in about)), chain)
    found = _found(about, wanted)
    if getattr(package, 'components', None):
        own = [place for place in found if package.component_of(place.path) is None]
        return own or found
    return found


def _head(text):
    """The prefix lines of a file, to read a part of it by itself."""
    prefixes, base = _table(text)
    return (f'@base <{base}> .\n' if base else '') + \
        ''.join(f'@prefix {name}: <{iri}> .\n' for name, iri in prefixes.items())


def saying(package, shape, predicate, value):
    """[(file, text, statement)] of the statements that say `<shape> <predicate> <value>`, however written."""
    from rdflib import Graph, URIRef

    triple = (URIRef(str(shape)), URIRef(str(predicate)), URIRef(str(value)))
    return [(path, text, block) for path, text, block in statements(package, shape)
            if triple in Graph().parse(data=_head(text) + block.text(text), format='turtle')]


def alone(found, shape):
    """A text in which `shape` says only what stands at this Place, to read it by itself."""
    return f'{_head(found.text)}<{shape}> sh:property {found.text[found.group.start:found.group.end]} .\n'


def several(shape, chain, where):
    """The refusal: `where` names each place."""
    from .choices import local

    return SeveralPlaces(
        f'{" / ".join(str(step) for step in chain)} is constrained in {len(where)} places in '
        f'{local(shape)}: {", ".join(where)}. SHACL applies all of them, so changing one would '
        f'leave the others in force. Nothing was changed: join them in the .ttl first.')


def place(package, shape, chain):
    """The one Place of the path; refused when there is none, or more than one."""
    from .choices import local

    index = package.index('shapes')
    if not index.blocks_for(shape):
        raise PackageError(f'{shape} is not a statement in '
                           + ', '.join(os.path.basename(p) for p in index.paths))
    found = places(package, shape, chain)
    if not found:
        raise PackageError(f'no property shape at {" / ".join(chain)} in {local(shape)}')
    if len(found) > 1:
        raise several(shape, chain, [f'{os.path.relpath(p.path, package.path)}:{p.line}'
                                     for p in found])
    return found[0]


def group_in(text, shape, chain):
    """The property block of the path in `text`, which an edit may have just
    changed; refused when there is none any more, or more than one."""
    from .choices import local

    about = TurtleIndex(text).blocks_for(shape)
    if not about:
        raise PackageError(f'{shape} is not in this file any more')
    wanted = _wanted([text], chain)
    found = [group for block in about for group in _follow(text, property_blocks(text, block), wanted)]
    if not found:
        raise PackageError(f'no property shape at {" / ".join(chain)} in '
                           f'{local(shape)}; the file has changed')
    if len(found) > 1:
        raise several(shape, chain, [f'line {text.count(chr(10), 0, g.start) + 1}' for g in found])
    return found[0]

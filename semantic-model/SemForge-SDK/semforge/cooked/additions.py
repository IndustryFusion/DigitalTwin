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

"""Adding to a component's IRI (semforge-sdk/components-editor).

Anything may be said about an IRI, so a package adds to a component's shape or
class in its OWN file: a statement about the same subject there. Never about a
blank node -- a property shape, an attribute instance -- which only the
document that wrote it can name.
"""

import re


def own_block(package, subject, role='shapes'):
    """(path, block) of the package's own statement about `subject`, else (None, None)."""
    index = package.index(role)
    for path in index.files_for(str(subject)):
        if package.component_of(path) is None:
            return path, index.indexes[path].block_for(str(subject))
    return None, None


def is_components(package, subject, role='shapes'):
    """Does only a component say something about `subject`?"""
    if not getattr(package, 'components', None):
        return False
    path, _ = package.index(role).block_for(str(subject))
    return path is not None and package.component_of(path) is not None


def ensure_own_statement(package, subject, role='shapes', kind='sh:NodeShape'):
    """The package's own file of `role`, holding a statement about `subject`
    (`<subject> a <kind> .` written when there is none). Returns the path."""
    from .tree import _write_verified

    path, _ = own_block(package, subject, role)
    if path is not None:
        return path
    target = package.sources[role]
    with open(target, encoding='utf-8') as handle:
        text = handle.read()
    head = ''
    if kind.startswith('sh:') and not re.search(r'^@prefix\s+sh:', text, re.M):
        head = '@prefix sh: <http://www.w3.org/ns/shacl#> .\n'
    statement = (f'\n# Added to <{subject}>, which a component declares.\n'
                 f'<{subject}> a {kind} .\n')
    _write_verified(target, head + text.rstrip('\n') + '\n' + statement)
    return target

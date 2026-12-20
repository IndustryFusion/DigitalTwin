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
"""sh:class on the elements of a list attribute (#1210).

shacl2flink checks the sh:datatype of each element of a ListProperty
(ngsi-ld:hasValueList), but not its sh:class: the member shape's class is
read nowhere. The full check is #1453. Until then the build says so, once per
node shape and attribute, instead of passing the shape silently. The OPC UA
generator writes such member shapes for every enumeration or array variable,
so they are not refused: everything else of those shapes is checked as before.
"""
import sys

from rdflib import BNode, Namespace

SH = Namespace('http://www.w3.org/ns/shacl#')

MESSAGE = 'sh:class on the elements of a list attribute is not checked, see #1453'

# A node shape's attribute shape, the hasValueList shape under it (through
# sh:property, sh:node and the members of sh:or / sh:and / sh:xone), and a member
# shape there: a list-member path (a blank node, such as
# ( [ sh:zeroOrMorePath rdf:rest ] rdf:first )) with sh:class.
# sh:property, sh:node and the members of sh:or / sh:and / sh:xone, one step
STEP = '(sh:property|sh:node|sh:or/rdf:rest*/rdf:first|sh:and/rdf:rest*/rdf:first|sh:xone/rdf:rest*/rdf:first)'
QUERY = '''
PREFIX sh: <http://www.w3.org/ns/shacl#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX ngsi-ld: <https://uri.etsi.org/ngsi-ld/>
SELECT DISTINCT ?shape ?attribute ?class WHERE {
    ?shape sh:property ?attributeShape .
    ?attributeShape sh:path ?attribute .
    FILTER(isIRI(?attribute))
    ?attributeShape STEP+ ?listShape .
    ?listShape sh:path ngsi-ld:hasValueList .
    ?listShape STEP+ ?member .
    ?member sh:path ?memberPath ;
        sh:class ?class .
    FILTER(isBlank(?memberPath))
}
'''.replace('STEP', STEP)


def _name(g, shape):
    """The shape's IRI; an unnamed shape by its targets, so that the text is the same in every run."""
    if not isinstance(shape, BNode):
        return 'shape ' + str(shape)
    targets = sorted(str(t) for t in g.objects(shape, SH.targetClass))
    return 'an unnamed shape' + (' with sh:targetClass ' + ', '.join(targets) if targets else '')


def unchecked(g):
    """[(shape, attribute, [classes])], sorted: each node shape and attribute whose
    list elements carry an sh:class that the validation does not check."""
    found = {}
    for row in g.query(QUERY):
        found.setdefault((_name(g, row.shape), str(row.attribute)), set()).add(str(row['class']))
    return [(shape, attribute, sorted(classes)) for (shape, attribute), classes in sorted(found.items())]


def warnings(g):
    """One line per node shape and attribute."""
    return ['WARNING: ' + MESSAGE + ': ' + shape + ', attribute ' + attribute + ' (class ' + ', '.join(classes) + ')'
            for shape, attribute, classes in unchecked(g)]


def warn(g, stream=sys.stderr):
    for line in warnings(g):
        print(line, file=stream)

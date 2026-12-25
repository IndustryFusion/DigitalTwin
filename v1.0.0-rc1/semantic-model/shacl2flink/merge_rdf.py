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
Merge Turtle files into one Turtle document, with Oxigraph.

`rdfpipe -i ttl -o ttl` did this with rdflib: a pure-Python parser (about 10 s for the 13 MB knowledge of
the opcua-pumps package that `make kms-packages` generates) and a serialiser that looks up a prefixed
name for every term twice (another 8 s).
Oxigraph parses and writes the same triples in under a second. What a reader of the merged file -- Fuseki,
and every step of the build -- gets is what rdfpipe gave it:

- each file is parsed with its own location as base, so relative IRIs resolve as they did;
- blank nodes are numbered per file in the order they first appear (`_:m2b17`), so a `_:b0` in two
  files stays two nodes, and the same input gives the same bytes;
- a typed literal is written in the form rdflib wrote it: rdflib normalises the lexical form of the
  types it knows ("042"^^xsd:integer became 42, a dateTime in Z got +00:00), Oxigraph keeps it; but a
  double rdflib rounded to six significant digits keeps all the digits of its value (#1341);
- a triple in several files is written once;
- the prefixes are the ones the files declare: the first file to declare a name gives it its
  namespace, and a namespace keeps the first name it got. (rdfpipe kept the last one and made up names
  for namespaces it had no name for; a prefix is not part of the triples.)

What remains different is what RDF 1.1 says is the same: "x" and "x"^^xsd:string are one literal, which
Oxigraph writes as "x", and a language tag is written in lower case.
"""

import decimal
import math
import pathlib
import sys

import pyoxigraph
import rdflib

TURTLE = pyoxigraph.RdfFormat.TURTLE
KEPT_AS_WRITTEN = {'http://www.w3.org/2001/XMLSchema#string',
                   'http://www.w3.org/1999/02/22-rdf-syntax-ns#langString'}


XSD_DOUBLE = 'http://www.w3.org/2001/XMLSchema#double'


def lossless_double(lexical, token):
    """rdflib's form of a double (`%e`, six significant digits, trailing zeros dropped), unless it reads back
    as another number: then the shortest digits that read back as the same one, in that form (#1341)."""
    try:
        value = float(lexical)
        if not math.isfinite(value) or float(token) == value:
            return token
    except ValueError:
        return token
    digits = len(decimal.Decimal(repr(value)).normalize().as_tuple().digits)
    mantissa, exponent = f'{value:.{digits - 1}e}'.split('e')
    if '.' in mantissa:
        mantissa = mantissa.rstrip('0').rstrip('.')
    return f'{mantissa}e{exponent}'


class LiteralForms:
    """Typed literals in the lexical form rdflib's Turtle serialiser gave them."""

    def __init__(self):
        self.forms = {}

    def __call__(self, literal):
        datatype = literal.datatype.value
        if literal.language or datatype in KEPT_AS_WRITTEN:
            return literal
        key = (literal.value, datatype)
        form = self.forms.get(key)
        if form is None:
            # What rdfpipe wrote for it, read back by a Turtle parser.
            token = rdflib.Literal(literal.value, datatype=rdflib.URIRef(datatype))._literal_n3(use_plain=True)
            if datatype == XSD_DOUBLE:
                token = lossless_double(literal.value, token)
            form = next(iter(pyoxigraph.parse(input=f'<s:s> <p:p> {token} .', format=TURTLE))).object
            if form == literal:
                form = literal
            self.forms[key] = form
        return form


def file_triples(number, path, literal_form, prefixes, names):
    """The triples of one file, blank nodes numbered for it; its prefixes added to prefixes."""
    parser = pyoxigraph.parse(path=path, format=TURTLE, base_iri=pathlib.Path(path).absolute().as_uri())
    labels = {}

    def node(term):
        if isinstance(term, pyoxigraph.BlankNode):
            label = labels.get(term.value)
            if label is None:
                label = labels[term.value] = pyoxigraph.BlankNode(f'm{number}b{len(labels)}')
            return label
        if isinstance(term, pyoxigraph.Literal):
            return literal_form(term)
        return term

    for quad in parser:
        subject, obj = quad.subject, quad.object
        if isinstance(subject, pyoxigraph.BlankNode) or not isinstance(obj, pyoxigraph.NamedNode):
            yield pyoxigraph.Triple(node(subject), quad.predicate, node(obj))
        else:
            yield quad.triple
    for name, namespace in parser.prefixes.items():
        if name not in prefixes and namespace not in names:
            prefixes[name] = namespace
            names.add(namespace)


def merge_like_rdfpipe(paths):
    """The merge as `rdfpipe -i ttl -o ttl` did it, with rdflib."""
    graph = rdflib.Graph()
    for path in paths:
        graph.parse(path, format='turtle')
    return graph.serialize(format='turtle', encoding='utf-8')


def merge(paths):
    """The merged Turtle document as bytes."""
    prefixes, names, seen, triples = {}, set(), set(), []
    literal_form = LiteralForms()
    for number, path in enumerate(paths):
        try:
            for triple in file_triples(number, path, literal_form, prefixes, names):
                if triple not in seen:
                    seen.add(triple)
                    triples.append(triple)
        except SyntaxError as error:
            # Oxigraph is stricter than rdflib: it refuses IRIs rdflib reads
            # (a bad percent escape, `[` in a URN, a port that is not a
            # number), and cannot hold them. rdfpipe merged such files, so
            # they are merged as it did, all of them, with rdflib.
            print(f'merge_rdf.py: {path}: {error}; merging with rdflib instead', file=sys.stderr)
            return merge_like_rdfpipe(paths)
    return pyoxigraph.serialize(triples, format=TURTLE, prefixes=prefixes)


def main(args):
    if not args:
        print('usage: merge_rdf.py <file.ttl>... > merged.ttl', file=sys.stderr)
        return 2
    sys.stdout.buffer.write(merge(args))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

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
"""Check that the generated opcua-pumps package holds the core rule set (openspec gh-1300-opcua-rulesets).

    python3 tests/kms-packages/check_pumps_rulesets.py <package directory>

- The shapes hold the rule EURange of uarules-core (https://industry-fusion.com/rulesets/core/EURange).
- kms.yaml names uarules-core under assembledFrom.
- Every triple uarules-core's knowledge states about a term of the core namespace is in the knowledge the package
  generated from the core nodeset ("Nothing new about the specification's terms").

A package built with --rulesets none fails both. Every failure is reported, naming the package and the rule set;
the exit code is 1 if there is one.
"""
import glob
import os
import sys

import yaml
from rdflib import Graph, RDF, URIRef
from rdflib.namespace import SH

from check_pumps_units import shapes_files

RULESET = 'uarules-core'
CORE = 'http://opcfoundation.org/UA/'
RULE = URIRef('https://industry-fusion.com/rulesets/core/EURange')


def new_terms(package, name):
    """"Nothing new about the specification's terms": every triple the rule set's knowledge states about a term of
    the core namespace is in the knowledge the package generated from the core nodeset."""
    knowledge = os.path.join(package, 'knowledge')
    ruleset, generated = Graph(), Graph()
    for path in sorted(glob.glob(os.path.join(knowledge, f'{RULESET}--*.ttl'))):
        ruleset.parse(path, format='turtle')
    for path in sorted(glob.glob(os.path.join(knowledge, f'{name}--*.ttl'))):
        generated.parse(path, format='turtle')
    stated = [t for t in ruleset if isinstance(t[0], URIRef) and str(t[0]).startswith(CORE)]
    return [f'the rule set {RULESET} states {s.n3()} {p.n3()} {o.n3()}, which the generated core ontology does not'
            for s, p, o in sorted(stated) if (s, p, o) not in generated]


def check(package):
    name = os.path.basename(os.path.normpath(package))
    failures = []
    shapes = Graph()
    for path in shapes_files(package):
        shapes.parse(path, format='turtle')
    if (RULE, RDF.type, SH.NodeShape) not in shapes:
        failures.append(f'the shapes do not hold the rule {RULE} of the rule set {RULESET}')
    with open(os.path.join(package, 'kms.yaml'), encoding='utf-8') as handle:
        descriptor = yaml.safe_load(handle) or {}
    assembled = descriptor.get('assembledFrom') or {}
    components = [c.get('name') for c in assembled.get('components') or [] if isinstance(c, dict)]
    if RULESET not in components:
        failures.append(f'kms.yaml does not name the rule set {RULESET} under assembledFrom')
    failures += new_terms(package, descriptor.get('name') or name)
    for failure in failures:
        print(f'{name}: {failure}', file=sys.stderr)
    return not failures


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    sys.exit(0 if check(sys.argv[1]) else 1)

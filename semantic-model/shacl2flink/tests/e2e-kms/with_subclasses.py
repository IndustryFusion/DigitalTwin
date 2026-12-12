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
Copies a KMS and gives one of its classes many subclasses in the knowledge.

    with_subclasses.py <kms dir> <target dir> <class name> <count>

A SPARQL shape restricts $this to its target class and every subclass the
knowledge declares. With a large OPC UA package that list holds hundreds of
classes, and a condition with one comparison per class overflowed Flink's
planner (#1324). make test-flink-plan plans a copy of the e2e KMS made with
this script. The class is named by the last part of its IRI; it must be the
target class of a shape in the KMS, so the copy cannot silently miss the
SPARQL shapes it is for.
"""
import shutil
import sys
from pathlib import Path

import rdflib

SH = rdflib.Namespace('http://www.w3.org/ns/shacl#')


def target_class(shacl, name):
    """The IRI of the target class called `name` in the shapes"""
    found = {t for t in rdflib.Graph().parse(shacl).objects(None, SH.targetClass)
             if str(t).rsplit('/', 1)[-1].rsplit('#', 1)[-1] == name}
    if len(found) != 1:
        raise SystemExit(f'{name}: {len(found)} target classes of that name in {shacl}')
    return str(found.pop())


def subclass_triples(cls, count):
    """`count` subclasses of `cls`, as N-Triples lines, which Turtle reads too"""
    return ''.join(f'<{cls}Sub{i}> <http://www.w3.org/2000/01/rdf-schema#subClassOf> <{cls}> .\n'
                   for i in range(1, count + 1))


def main(source, target, name, count):
    source, target = Path(source), Path(target)
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target, symlinks=False, ignore=shutil.ignore_patterns('*.py', '__pycache__'))
    cls = target_class(target / 'shacl.ttl', name)
    with open(target / 'knowledge.ttl', 'a') as f:
        f.write('\n' + subclass_triples(cls, count))
    return cls


if __name__ == '__main__':
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]))

#!/usr/bin/env python3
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
"""A package and its compacted form validate alike (openspec gh-1153-kms-compaction).

    compare.py [--semforge CMD] [--sqlite3 CMD] [--keep DIR] PACKAGE [--compacted DIR]

Compacts PACKAGE with the SemForge SDK (or takes the compacted form given), builds both with
`make build KMS=...`, and requires:

* every output file except the rdf table's (rdf.sqlite, rdf.postgres) identical: the compiled
  statements do not depend on what was dropped, so Flink plans the same;
* the rdf table: every row of the compacted form is a row of the source's, and the rows of
  rdf:type, rdfs:subClassOf and of every owl:TransitiveProperty -- what the closure is built
  from and made of -- are the same (blank-node labels aside);
* the same SQLite alerts for the main model and every document of the examples suite.

A directory without kms.yaml (tests/e2e-kms) is wrapped into a package first. Exits 1 naming the
package and what differs.
"""

import argparse
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
S2F = os.path.normpath(os.path.join(HERE, '..', '..'))
SKIPPED = {'rdf.sqlite', 'rdf.postgres', 'database.db'}
RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
CLOSURE = {f'<{RDF}type>', '<http://www.w3.org/2000/01/rdf-schema#subClassOf>'}
TRANSITIVE = '<http://www.w3.org/2002/07/owl#TransitiveProperty>'
BLANK = re.compile(r"'_:[^']*'")


class Differs(Exception):
    pass


def run(cmd, cwd=S2F, env=None):
    result = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f'{" ".join(cmd)} failed ({result.returncode}):\n{result.stdout[-3000:]}')
    return result.stdout


def as_package(source, work):
    """`source` itself when it is a package; else a package holding its three files."""
    if os.path.isfile(os.path.join(source, 'kms.yaml')):
        return source
    target = os.path.join(work, 'source', os.path.basename(os.path.normpath(source)))
    os.makedirs(target)
    for name in ('knowledge.ttl', 'shacl.ttl', 'model-instance.jsonld', 'context.jsonld'):
        if os.path.isfile(os.path.join(source, name)):
            shutil.copyfile(os.path.join(source, name), os.path.join(target, name))
    with open(os.path.join(target, 'kms.yaml'), 'w', encoding='utf-8') as handle:
        handle.write(f'name: {os.path.basename(target)}\nversion: 0.0.0\nformat: 1\n')
    return target


def build(package, out, semforge):
    """Builds `package` and keeps its output in `out`; returns (shacl, knowledge) the build read.
    The build writes into shacl2flink's output/, as `make build` always does."""
    make = ['make', '-s', f'KMS={package}', f'SEMFORGE={semforge}']
    shutil.rmtree(os.path.join(S2F, 'output'), ignore_errors=True)
    run(make + ['build'])
    shutil.copytree(os.path.join(S2F, 'output'), out)
    files = dict(line.split('=', 1) for line in run(make + ['kms-files']).splitlines() if '=' in line)
    return os.path.join(S2F, files['SHACL']), os.path.join(S2F, files['KNOWLEDGE'])


def rdf_rows(out):
    db = sqlite3.connect(':memory:')
    with open(os.path.join(out, 'rdf.sqlite'), encoding='utf-8') as handle:
        db.executescript(handle.read())
    rows = db.execute('SELECT subject, predicate, object, `index` FROM rdf').fetchall()
    return [tuple(BLANK.sub("'_:'", repr(v)) if isinstance(v, str) else v for v in row) for row in rows]


def compare_outputs(full, compacted):
    names = sorted(set(os.listdir(full)) | set(os.listdir(compacted)))
    for name in names:
        if name in SKIPPED:
            continue
        a, b = os.path.join(full, name), os.path.join(compacted, name)
        if not (os.path.isfile(a) and os.path.isfile(b)):
            raise Differs(f'the output file {name} exists for one form only')
        with open(a, 'rb') as one, open(b, 'rb') as two:
            if one.read() != two.read():
                raise Differs(f'the output file {name} differs: the compiled statements depend on the '
                              f'knowledge that was dropped')
    return len([n for n in names if n not in SKIPPED])


def compare_rdf(full_rows, compacted_rows):
    from collections import Counter

    full, compacted = Counter(full_rows), Counter(compacted_rows)
    extra = compacted - full
    if extra:
        raise Differs(f'the compacted rdf table holds rows the source does not: {sorted(extra)[:3]}')
    transitive = {row[0] for row in compacted_rows if row[1] == repr(f'<{RDF}type>') and row[2] == repr(TRANSITIVE)}
    closure = {repr(p) for p in CLOSURE} | transitive
    for predicate in sorted(closure):
        one = Counter(r for r in full_rows if r[1] == predicate)
        two = Counter(r for r in compacted_rows if r[1] == predicate)
        if one != two:
            missing = sorted(one - two)[:3]
            raise Differs(f'the rdf rows of {predicate} differ ({sum(one.values())} and {sum(two.values())}), '
                          f'missing for example {missing}')


def models(package):
    found = []
    for name in ('model-instance.jsonld', os.path.join('model', 'model-instance.jsonld')):
        if os.path.isfile(os.path.join(package, name)):
            found.append(name)
    for suite in ('examples', os.path.join('model', 'examples')):
        for where, _, files in os.walk(os.path.join(package, suite)):
            found.extend(os.path.relpath(os.path.join(where, f), package)
                         for f in sorted(files) if f.endswith('.jsonld'))
    return sorted(found)


def alerts(form, out, shacl, knowledge, model, sqlite3_cmd, scratch):
    """The SQLite alerts of one model, with the statements built into `out`."""
    work = os.path.join(scratch, 'run')
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(out, os.path.join(work, 'output'))
    run([sys.executable, os.path.join(S2F, 'create_ngsild_models.py'), shacl, knowledge,
         os.path.join(form, model)], cwd=work)
    db = os.path.join(work, 'db')
    script = ''.join(f'.read output/{name}.sqlite\n'
                     for name in ('rdf', 'core', 'ngsild', 'ngsild-models', 'shacl-validation'))
    script += '.mode quote\n.headers off\nselect resource, event, severity from alerts_bulk_view;\n'
    result = subprocess.run(shlex.split(sqlite3_cmd) + [db], input=script, cwd=work, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    if result.returncode != 0:
        raise RuntimeError(f'sqlite3 failed on {model}:\n{result.stdout[-2000:]}')
    return sorted(line for line in result.stdout.splitlines() if line.strip())


def triples(knowledge):
    import rdflib

    return len(rdflib.Graph().parse(knowledge, format='turtle'))


def compare(source, compacted, semforge, sqlite3_cmd, work):
    name = os.path.basename(os.path.normpath(source))
    package = as_package(os.path.abspath(source), work)
    if compacted is None:
        compacted = os.path.join(work, 'compacted', name)
        run(shlex.split(semforge) + ['compact', package, '-o', compacted])
    outs = {}
    for form, where in (('source', package), ('compacted', compacted)):
        out = os.path.join(work, f'out-{form}')
        outs[form] = (where, out) + build(where, out, semforge)
    files = compare_outputs(outs['source'][1], outs['compacted'][1])
    full_rows, compacted_rows = rdf_rows(outs['source'][1]), rdf_rows(outs['compacted'][1])
    compare_rdf(full_rows, compacted_rows)
    print(f'{name}: knowledge {triples(outs["source"][3])} -> {triples(outs["compacted"][3])} triples, '
          f'rdf table {len(full_rows)} -> {len(compacted_rows)} rows; {files} output files identical')
    count = 0
    for model in models(package):
        verdicts = [alerts(*outs[form], model, sqlite3_cmd, work) for form in ('source', 'compacted')]
        if verdicts[0] != verdicts[1]:
            raise Differs(f'{model} raises other alerts with the compacted form: '
                          f'{sorted(set(verdicts[0]) ^ set(verdicts[1]))[:3]}')
        count += 1
        print(f'  same alerts  {model}  ({len(verdicts[0])})')
    print(f'{name}: the same alerts on {count} model(s)')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('package')
    parser.add_argument('--compacted', help='the compacted form to compare, instead of compacting')
    parser.add_argument('--semforge', default=os.environ.get('SEMFORGE', 'semforge'))
    parser.add_argument('--sqlite3', default=os.environ.get('SQLITE3', 'sqlite3'))
    parser.add_argument('--keep', help='work in this directory and keep it')
    args = parser.parse_args(argv)
    work = args.keep or tempfile.mkdtemp(prefix='compaction-')
    os.makedirs(work, exist_ok=True)
    try:
        compare(args.package, args.compacted and os.path.abspath(args.compacted), args.semforge,
                args.sqlite3, work)
    except Differs as exc:
        print(f'FAIL {args.package}: {exc}', file=sys.stderr)
        return 1
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())

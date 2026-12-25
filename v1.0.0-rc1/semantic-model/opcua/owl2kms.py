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
"""Assemble a KMS package from the output of nodeset2owl.py and owl2instances.py, e.g.

    python3 owl2kms.py instanceexample.owl.ttl entities.ttl -s shacl.ttl \\
        -m instances.jsonld -c context.jsonld -n opcua-pumps -o ../kms/opcua-pumps

The knowledge becomes a directory holding the owl:imports closure of the given
files, one file per ontology, so the type system travels with the package. The
package holds the model only, no examples: it is a draft. Check it with
`semforge verify <package>`.

The package holds the rule set of every companion specification it contains
(rulesets/catalog.yaml), assembled with the SemForge SDK: shacl/ and
knowledge/ then hold one file per owner, and kms.yaml names the rule sets
under assembledFrom. `--rulesets none` writes the package without them, and
without the SDK. The package's version stays yours: a package rebuilt with
other rule sets needs another version, and a MAJOR one when a rule set it
holds changed its MAJOR version or is no longer held.
"""

import argparse
import functools
import os
import sys

from lib import rulesets
from lib.kms_package import DEFAULT_NGSILD, EXCLUDED, MAX_DOWNLOAD, PackagingError, build_package, downloader

DEFAULT_CONTEXT_URL = 'https://industryfusion.github.io/contexts/staging/opcua/v0.2/context.jsonld'


def parse_args(args=sys.argv[1:]):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('knowledge', nargs='+',
                        help='Knowledge files: the instance ontology (nodeset2owl.py) and entities.ttl '
                             '(owl2instances.py). Their owl:imports are followed.')
    parser.add_argument('-s', '--shacl', required=True, help='shacl.ttl from owl2instances.py.')
    parser.add_argument('-m', '--model', required=True, help='instances.jsonld from owl2instances.py.')
    parser.add_argument('-c', '--context', required=True, help='context.jsonld from owl2instances.py.')
    parser.add_argument('-xc', '--context-url', default=DEFAULT_CONTEXT_URL,
                        help='The context url the entities name (owl2instances.py -xc).')
    parser.add_argument('-n', '--name', required=True,
                        help='Package name, e.g. opcua-pumps: letters, digits, ".", "_" and "-".')
    parser.add_argument('-v', '--version', default='0.1.0',
                        help='Package version, MAJOR.MINOR.PATCH (default: 0.1.0).')
    parser.add_argument('--ngsild', default=DEFAULT_NGSILD,
                        help='The NGSI-LD vocabulary file to copy into the package '
                             '(default: the repository\'s semantic-model/ontology/ngsild.ttl).')
    parser.add_argument('-x', '--exclude', nargs='*', default=[],
                        help='More imports neither copied nor followed: url/path prefixes, or *suffix. '
                             f'They add to the defaults, which are always excluded: {", ".join(EXCLUDED)}.')
    parser.add_argument('--allow-host', action='append', default=None, metavar='HOST',
                        help='A host url imports may be fetched from (repeatable): the strict mode, only '
                             'the listed hosts. Without it, any host whose addresses are all public; that '
                             'check resolves the name, and the download resolves the name again, so a name '
                             'that resolves to another address in between (DNS rebinding) is not caught. '
                             'Redirects are followed to http(s) and allowed hosts only, and a download holds '
                             f'at most {MAX_DOWNLOAD // (1024 * 1024)} MiB.')
    parser.add_argument('-o', '--output', required=True, help='The package directory to create.')
    parser.add_argument('--rulesets', default=rulesets.ALL,
                        help='The rule sets to hold: all (default) of the specifications the package contains, '
                             'none, or a comma-separated list of abbreviations of rulesets/catalog.yaml.')
    parser.add_argument('--catalog', default=rulesets.CATALOG, help='The rule-set catalogue.')
    parser.add_argument('--semforge', default=os.environ.get('SEMFORGE', 'semforge'),
                        help='The semforge command line that assembles the rule sets (default: $SEMFORGE '
                             'or semforge).')
    return parser.parse_args(args)


def main(args):
    build = functools.partial(build_package, knowledge=args.knowledge, shacl=args.shacl,
                              instances=args.model, context=args.context, published=args.context_url,
                              name=args.name, version=args.version, ngsild=args.ngsild,
                              exclude=EXCLUDED + tuple(args.exclude),
                              read=downloader(allowed_hosts=args.allow_host))
    try:
        if args.rulesets.strip() == rulesets.NONE:
            build(args.output)
            held = None
        else:
            catalog = rulesets.load_catalog(args.catalog)
            choice = rulesets.parse_choice(args.rulesets, catalog)
            held = rulesets.build_with_rulesets(build, args.output, args.knowledge, args.name, choice,
                                                catalog, args.semforge)
    except PackagingError as exc:
        print(f'owl2kms.py: {exc}', file=sys.stderr)
        return 1
    if held is not None:
        for warning in held.warnings:
            print(f'owl2kms.py: warning: {warning}', file=sys.stderr)
        for note in held.notes:
            print(f'Note: {note}')
        names = ', '.join(h.entry.describe() for h in held.held)
        print(f'Rule sets held: {names or "none"}')
    print(f'Wrote {args.name} {args.version} into {args.output}')
    return 0


if __name__ == '__main__':
    sys.exit(main(parse_args()))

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

"""The archive `make flink-deploy` hands the KMS deployer Job.

    python3 -m kms_deployer.pack <package dir> <out.kms.zip>
    python3 -m kms_deployer.pack --shacl F --knowledge F --model F <out.kms.zip>

A package is packed as it is, without the published-version check of
`semforge pack`: a development build may deploy a changed published version,
and the digest still says exactly what was deployed. Loose files (the e2e
targets' SHACL=, KNOWLEDGE=, MODEL=) become a throwaway package `adhoc 0.0.0`.
Prints the archive's path and digest; exit 2 for a package that is not valid.

The archive is reproducible: the same content packs to the same bytes, whatever
the files' times, modes or order (the SDK's packer). So a digest that differs
under the same name and version means other content: typically a directory
unpacked from a release (it holds that release's SHA256SUMS) and edited since.
That is allowed for a development build, but it is said, with the members that
differ, so nobody mistakes the deployed package for the release.
"""

import argparse
import os
import shutil
import sys
import tempfile

from semforge.package.archive import PackageInvalid, pack
from semforge.package.conformance import SUMS, digest_of, sums_text


def digest_of_sums(path):
    with open(path, 'rb') as handle:
        return digest_of(handle.read())


def _lines(text):
    return {line.split('  ', 1)[1]: line.split('  ', 1)[0]
            for line in text.splitlines() if '  ' in line}


def _changed_since_packed(root, packed):
    """A warning when `root` holds a SHA256SUMS that its members no longer match."""
    recorded = os.path.join(root, SUMS)
    if not os.path.isfile(recorded):
        return ''
    before = digest_of_sums(recorded)
    if before == packed.digest:
        return ''
    with open(recorded, encoding='utf-8', errors='replace') as handle:
        old = _lines(handle.read())
    new = _lines(sums_text(root, packed.members).decode('utf-8'))
    differ = sorted(m for m in set(old) | set(new) if old.get(m) != new.get(m))
    return (f'warning: {root} changed since it was packed: {packed.name} {packed.version} '
            f'was packed as {before}, this is {packed.digest} (differs: {", ".join(differ)})')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='kms_deployer.pack')
    parser.add_argument('package', nargs='?')
    parser.add_argument('output')
    parser.add_argument('--shacl')
    parser.add_argument('--knowledge')
    parser.add_argument('--model')
    args = parser.parse_args(argv)
    loose = [args.shacl, args.knowledge, args.model]
    if any(loose) and not all(loose):
        parser.error('--shacl, --knowledge and --model go together')
    if bool(args.package) == all(loose):
        parser.error('give a package directory or the three files, not both')

    temporary = None
    root = args.package
    if not root:
        temporary = root = tempfile.mkdtemp(prefix='kms-adhoc-')
        with open(os.path.join(root, 'kms.yaml'), 'w', encoding='utf-8') as handle:
            handle.write('# made by make flink-deploy from loose files\n'
                         'name: adhoc\nversion: 0.0.0\nformat: 1\n')
        shutil.copyfile(args.shacl, os.path.join(root, 'shacl.ttl'))
        shutil.copyfile(args.knowledge, os.path.join(root, 'knowledge.ttl'))
        shutil.copyfile(args.model, os.path.join(root, 'model-instance.jsonld'))
    try:
        packed = pack(root, args.output)
    except PackageInvalid as exc:
        print(f'not a valid package: {exc}', file=sys.stderr)
        return 2
    finally:
        if temporary:
            shutil.rmtree(temporary, ignore_errors=True)
    warning = _changed_since_packed(root, packed) if args.package else ''
    if warning:
        print(warning, file=sys.stderr)
    print(f'{packed.path} {packed.digest}')
    return 0


if __name__ == '__main__':      # pragma: no cover
    sys.exit(main())

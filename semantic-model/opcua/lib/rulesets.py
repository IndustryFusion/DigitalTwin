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
"""The rule sets of companion specifications in a generated package.

openspec change gh-1300-opcua-rulesets, capability `opcua/kms-packaging`.

A rule set (rulesets/<abbreviation>/) is a KMS package of hand-written SPARQL
rules for one specification; rulesets/catalog.yaml maps the specification's
namespace URI -- the ontology IRI nodeset2owl.py writes -- to it, with the
versions of the specification it supports. owl2kms.py holds the rule set of
every specification whose ontology it copies into a package:

1. the generated layer is written as before (lib/kms_package.py), into a
   staging directory;
2. each rule set found is vendored into it as a component
   (`semforge component add`), which makes the staging package format 2;
3. `semforge assemble` writes the flat format-1 package, which names the rule
   sets under `assembledFrom` and so can itself be a component of another
   package -- components do not nest.

The SemForge SDK is needed only for 2 and 3, and only when a rule set is
found: a package without one keeps today's layout.
"""

import os
import re
import shlex
import shutil
import subprocess  # nosec B404 -- runs the semforge command line the caller names
import tempfile
from collections import OrderedDict
from dataclasses import dataclass, field

from rdflib import Graph, Literal, OWL, RDF, XSD

from lib.kms_package import KNOWLEDGE_DIR, PackagingError

RULESETS_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'rulesets'))
CATALOG = os.path.join(RULESETS_DIR, 'catalog.yaml')
ALL, NONE = 'all', 'none'

# The origin lines lib/kms_package.py writes into kms.yaml: "#   knowledge/<file> <- <origin>".
ORIGIN = re.compile(r'^#   (' + KNOWLEDGE_DIR + r'/\S+) <- (.*)$')
VERSION = re.compile(r'^(\d+)\.(\d+)(?:\.|$)')


@dataclass
class Entry:
    """A rule set as the catalogue names it."""
    namespace: str
    ruleset: str
    version: str
    supports: list = field(default_factory=list)
    path: str = ''

    @property
    def package(self):
        """The rule set's package name, from its kms.yaml (e.g. uarules-core)."""
        import yaml

        try:
            with open(os.path.join(self.path, 'kms.yaml'), encoding='utf-8') as handle:
                return str((yaml.safe_load(handle) or {}).get('name') or self.ruleset)
        except (OSError, yaml.YAMLError):
            return self.ruleset

    def describe(self):
        return f'{self.package} {self.version}'


@dataclass
class Held:
    """A rule set held in a package, and the specification it serves."""
    entry: Entry
    specification: str
    specification_version: str


@dataclass
class Choice:
    """What the catalogue and the option give for one package."""
    held: list = field(default_factory=list)        # [Held]
    warnings: list = field(default_factory=list)    # version mismatches
    notes: list = field(default_factory=list)       # specifications without a rule set


def load_catalog(path=CATALOG):
    """The catalogue's entries. Raises PackagingError on a malformed one."""
    import yaml

    try:
        with open(path, encoding='utf-8') as handle:
            data = yaml.safe_load(handle) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise PackagingError(f'cannot read the rule-set catalogue {path}: {exc}') from exc
    entries = []
    for at, raw in enumerate(data.get('rulesets') or [] if isinstance(data, dict) else []):
        if not isinstance(raw, dict) or not all(raw.get(k) for k in ('namespace', 'ruleset', 'version')):
            raise PackagingError(f'{path}: rulesets[{at}] needs namespace, ruleset and version')
        entries.append(Entry(namespace=str(raw['namespace']), ruleset=str(raw['ruleset']),
                             version=str(raw['version']),
                             supports=[str(s) for s in raw.get('supports') or []],
                             path=os.path.join(os.path.dirname(os.path.abspath(path)), str(raw['ruleset']))))
    return entries


def parse_choice(text, catalog):
    """`--rulesets`: ALL, NONE or the set of abbreviations listed. An
    abbreviation the catalogue does not know raises PackagingError naming it."""
    text = (text or ALL).strip()
    if text in (ALL, NONE):
        return text
    listed = [part.strip() for part in text.split(',') if part.strip()]
    known = {entry.ruleset for entry in catalog}
    unknown = [name for name in listed if name not in known]
    if unknown or not listed:
        raise PackagingError(f'--rulesets: unknown rule set(s) {", ".join(unknown) or repr(text)}; '
                             f'the catalogue knows {", ".join(sorted(known)) or "none"} '
                             f'(or give "{ALL}" or "{NONE}")')
    return set(listed)


def _key(iri):
    """A namespace URI compared without its closing / or #."""
    return iri.rstrip('/#')


def ontologies(files):
    """{ontology IRI: model version or ''} of the given Turtle files, in order.

    The model version is the text owl:versionInfo nodeset2owl.py records from a
    nodeset's <Model Version="...">; a number (the 0.1 of other ontologies) is
    none.
    """
    found = OrderedDict()
    for path in files:
        graph = Graph()
        graph.parse(path, format='turtle')
        for subject in sorted(graph.subjects(RDF.type, OWL.Ontology), key=str):
            versions = sorted(str(v) for v in graph.objects(subject, OWL.versionInfo)
                              if isinstance(v, Literal) and v.datatype in (None, XSD.string))
            found.setdefault(str(subject), versions[0] if versions else '')
    return found


def _major_minor(version):
    match = VERSION.match(version or '')
    return (int(match.group(1)), int(match.group(2))) if match else None


def choose(catalog, specifications, choice=ALL):
    """The rule sets to hold for `specifications` ({ontology IRI: version}).

    A specification without a rule set is noted; an ontology that records no
    model version (a vocabulary, not a nodeset's model) is not a
    specification and is skipped silently. Its version decides
    (decision 5): a supported MAJOR.MINOR holds the rule set, another minor
    version holds it with a warning, another major version or none recorded
    leaves it out with a warning.
    """
    result = Choice()
    if choice == NONE:
        return result
    by_namespace = {_key(entry.namespace): entry for entry in catalog}
    for iri, version in specifications.items():
        entry = by_namespace.get(_key(iri))
        if entry is None:
            if choice == ALL and version:
                result.notes.append(f'{iri} has no rule set')
            continue
        if choice != ALL and entry.ruleset not in choice:
            continue
        supported = ', '.join(entry.supports) or 'none'
        found = _major_minor(version)
        supports = [_major_minor(s) for s in entry.supports]
        if found is not None and found in supports:
            result.held.append(Held(entry, iri, version))
        elif found is not None and any(s and s[0] == found[0] for s in supports):
            result.held.append(Held(entry, iri, version))
            result.warnings.append(f'{iri} is version {version}, the rule set {entry.ruleset} supports '
                                   f'{supported}: held, check its rules against this version')
        else:
            recorded = f'version {version}' if version else 'no version recorded'
            result.warnings.append(f'{iri} has {recorded}, the rule set {entry.ruleset} supports '
                                   f'{supported}: left out')
    return result


def _run(semforge, *args):
    command = shlex.split(semforge) + list(args)
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=False)  # nosec B603
    except OSError as exc:
        raise PackagingError(f'cannot run the SemForge SDK ({semforge}): {exc}; a package with rule sets '
                             f'needs it, or build with --rulesets none') from exc
    if done.returncode != 0:
        raise PackagingError(f'{" ".join(args[:2])} failed:\n{done.stdout}{done.stderr}'.rstrip())
    return done.stdout


def origins(config):
    """[(knowledge file, origin)] as lib/kms_package.py recorded them in kms.yaml."""
    with open(config, encoding='utf-8') as handle:
        return [m.groups() for m in (ORIGIN.match(line.rstrip('\n')) for line in handle) if m]


def assemble(staging, out, held, semforge='semforge'):
    """Write into `out` the format-1 package assembled from the generated
    layer in `staging` and the rule sets `held` as its components."""
    if os.path.exists(out) and os.listdir(out):
        raise PackagingError(f'{out} exists and is not empty')
    name = os.path.basename(os.path.normpath(staging))
    recorded = origins(os.path.join(staging, 'kms.yaml'))
    for item in held:
        _run(semforge, 'component', 'add', item.entry.path, '--to', staging)
    _run(semforge, 'assemble', staging, '--out', out)
    # The generated layer's knowledge is now knowledge/<name>--<file>.
    lines = ['', '# Written by owl2kms.py with the rule sets ' +
             ', '.join(h.entry.describe() for h in held) + '.',
             f'# {KNOWLEDGE_DIR}/{name}--* is the owl:imports closure of the model, one file per ontology:']
    lines += [f'#   {KNOWLEDGE_DIR}/{name}--{os.path.basename(target)} <- {origin}' for target, origin in recorded]
    with open(os.path.join(out, 'kms.yaml'), 'a', encoding='utf-8') as handle:
        handle.write('\n'.join(lines) + '\n')


def build_with_rulesets(build, out, roots, name, choice, catalog, semforge='semforge'):
    """Write the package `name` into `out` with the rule sets `choice` selects.

    `build(directory)` writes the generated layer (lib/kms_package.py's
    build_package). The specifications are the ontologies of the package's
    knowledge besides the `roots` given on the command line. Returns the
    Choice, whose rule sets the package holds.
    """
    if os.path.exists(out) and os.listdir(out):
        raise PackagingError(f'{out} exists and is not empty')
    parent = tempfile.mkdtemp(prefix='owl2kms-')
    try:
        staging = os.path.join(parent, name)
        build(staging)
        knowledge = os.path.join(staging, KNOWLEDGE_DIR)
        files = sorted(os.path.join(knowledge, f) for f in os.listdir(knowledge) if f.endswith('.ttl'))
        own = ontologies(roots)
        specifications = OrderedDict((iri, version) for iri, version in ontologies(files).items()
                                     if iri not in own)
        result = choose(catalog, specifications, choice)
        if result.held:
            assemble(staging, out, result.held, semforge)
        else:
            os.makedirs(out, exist_ok=True)
            for entry in os.listdir(staging):
                shutil.move(os.path.join(staging, entry), os.path.join(out, entry))
        return result
    except BaseException:
        if os.path.isdir(out):
            shutil.rmtree(out, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(parent, ignore_errors=True)

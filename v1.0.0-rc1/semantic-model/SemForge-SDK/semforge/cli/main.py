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

"""semforge command line.

Exit codes are the CI contract:
  0 conformant   1 violations   2 package invalid   3 internal
"""

import os
import sys

import click

from .. import __version__
from ..errors import CapabilityError, PackageError
from ..expect import (coverage, load_expectations, run_tests,
                      save_expectations)
from ..expect.store import Example
from ..package import load
from ..package.archive import (PackageInvalid, is_archive, pack as pack_archive,
                               verify as verify_archive, verify_directory)
from ..package.discover import describe
from ..provenance import build_provenance
from ..sanity import known_constraints
from ..target import builtin_profile, check_package
from ..target.crosscheck import cross_check
from ..diff import semantic_diff
from ..diff.model import format_changes
from ..diff.impact import format_regression, regression_report
from ..validate import validate_package
from ..validate.orchestrator import validate_graphs


class PackageArgument(click.Path):
    """A path that resolves to the package it lies in.

    `cargo`, `npm` and `git` all let you stand anywhere inside a project.
    SemForge did not: it read the given directory and only that one, so running
    a command one level inside a package reported all three roles missing, and
    running it one level above reported the same. Both are the normal place to
    be standing, and the error told you nothing about where to stand instead.
    """

    name = 'package'

    def __init__(self, *args, writes=False, **kwargs):
        super().__init__(*args, **kwargs)
        # A command that changes the package cannot take an archive: its
        # tree is a verified, throw-away extraction, and an edit to it would
        # be lost without a word.
        self.writes = writes

    def convert(self, value, param, ctx):
        given = super().convert(value, param, ctx)
        if is_archive(given):
            if self.writes:
                self.fail(f'{given} is a packed package, and a packed package '
                          f'is read-only. Unpack it, or run this on the '
                          f'directory it was packed from.', param, ctx)
            tree = open_archive(given, lambda message: self.fail(message, param, ctx))
            click.echo(f'package: {given}  (verified archive, read-only)', err=True)
            return tree
        found, why, _ = describe(given)
        if found is None:
            self.fail('package error: ' + why, param, ctx)
        # Say which package was resolved, on stderr so that piping a report
        # stays a report. This one line is the answer to "which directory does
        # this apply to?", and you are usually not standing in it.
        click.echo(f'package: {found}  ({why})', err=True)
        return found


PACKAGE = PackageArgument(exists=True)
PACKAGE_RW = PackageArgument(exists=True, writes=True)

# The extracted trees of archives given on this command line: read-only.
ARCHIVE_TREES = set()


def open_archive(path, fail):
    """Verify an archive and return its extracted tree, removed at exit.

    Nothing of an archive is used before all of it verified: `fail` is called
    with every problem otherwise, and the tree never exists."""
    import atexit
    import shutil
    import tempfile

    holder = tempfile.mkdtemp(prefix='semforge-archive-')
    atexit.register(shutil.rmtree, holder, True)
    result = verify_archive(path, into=os.path.join(holder, 'package'))
    if not result.ok:
        fail('archive does not verify:\n' +
             '\n'.join(f'  {problem}' for problem in result.problems))
    ARCHIVE_TREES.add(result.tree)
    return result.tree


# Up to 120 columns, so that a wide terminal shows each command's summary whole.
@click.group(context_settings={'max_content_width': 120})
@click.version_option(__version__)
def cli():
    """SemForge: write, test, version and package KMS packages, offline.

    A KMS package holds the knowledge (ontology), the SHACL shapes and the NGSI-LD model that the
    IndustryFusion platform checks machine data against. docs/concept.md explains it, and
    docs/commands.md describes every command.
    """


@cli.command()
@click.argument('path', type=PACKAGE, default='.')
@click.option('--no-strict', is_flag=True,
              help='report a problem with the data view the shapes declare instead of failing on it')
@click.option('--cross-check', type=click.Choice(['sqlite']), default=None,
              help="also run the model through shacl2flink's SQLite build and compare the results")
@click.option('--shacl2flink', type=click.Path(), default=None,
              help='the shacl2flink directory of a checkout, for --cross-check (default: found beside the package)')
def validate(path, no_strict, cross_check, shacl2flink):
    """Check the package's model against its shapes and list every violation.

    The rules run first. Each violation names its severity, the entity, the attribute and the
    constraint. It exits 1 if there is a violation. The test cases are run by `semforge test`.

    \b
    Reads:   the package and its model
    Writes:  nothing
    Example: semforge validate demo
    See:     docs/concept.md: Model and test cases; Rules
    """
    try:
        package = load(path)
        report = validate_package(package, strict=not no_strict)
    except PackageError as exc:
        click.echo(f'package error: {exc}', err=True)
        sys.exit(2)
    except CapabilityError as exc:
        click.echo(str(exc), err=True)
        sys.exit(2)

    for stats in report.view_stats:
        detail = [f'view={stats.view.value}']
        if stats.collapsed:
            detail.append(f'collapsed={stats.collapsed} attribute instances')
        if stats.empty_lists:
            detail.append(f'empty-lists={stats.empty_lists}')
        click.echo('  '.join(detail))

    for result in sorted(report.violations, key=lambda r: r.key()):
        click.echo(f'{result.severity:>9}  {result.resource}  '
                   f'{result.component}({result.attribute})  [{result.shape_name}]')
        # Why a node constraint failed: the inner violations on the referenced entity
        for cause in result.cause:
            click.echo(f'{"":>9}    cause: {cause.resource}  {cause.component}({cause.attribute})'
                       f'{"  " + cause.message if cause.message else ""}')

    if cross_check:
        # A courtesy check. Its findings are bug reports for the compiler, and
        # they never block a package whose pyshacl verdict is clean.
        target = shacl2flink or _default_shacl2flink(path)
        divergences = cross_check_sqlite(package, report, target)
        click.echo(f'\ncross-check against {target or "(not found)"}')
        for diagnostic in divergences:
            click.echo(f'  {diagnostic}')
        # An expected difference is one the compiler makes on purpose, listed
        # with its reason; it is no disagreement.
        if all(d.code == 'SF-XCHK-EXPECTED' for d in divergences):
            click.echo('  cross-check: the compiled SQL agrees with pyshacl')

    count = len(report.violations)
    click.echo(f'\n{len(report.evaluated)} constraints evaluated, '
               f'{count} violation{"" if count == 1 else "s"}')
    if not report.complete:
        # V1: a report that cannot account for every applicable constraint must
        # say so. Silence is never success.
        for diagnostic in report.diagnostics:
            click.echo(f'  {diagnostic}', err=True)
        click.echo('note: this report is INCOMPLETE -- conformance cannot be '
                   'trusted for the shapes above.', err=True)
    sys.exit(1 if count else 0)


def _default_shacl2flink(package_path):
    """Look for a sibling shacl2flink checkout, walking up from the package."""
    here = os.path.abspath(package_path)
    while here != os.path.dirname(here):
        candidate = os.path.join(here, 'shacl2flink')
        if os.path.isdir(candidate):
            return candidate
        here = os.path.dirname(here)
    return ''


def cross_check_sqlite(package, report, shacl2flink_dir):
    return cross_check(package, report, shacl2flink_dir, python_exe=sys.executable)


def _examples_and_reports(package, expectations):
    """Every declared example paired with its report.

    A package with no expectation file is still testable: its own model is the
    single example, so `semforge test` works before anything is declared.
    """
    if not expectations.examples:
        # No declared cases: the model documents ARE the examples, one each.
        report = validate_package(package)
        # A component's model is the component's scratchpad, not this one's.
        return [(Example(path=os.path.relpath(document, package.path)), report)
                for document in package.files('model')
                if package.component_of(document) is None]

    from ..expect.store import compose

    paired = []
    for example in expectations.examples:
        graph = compose(package, example)
        paired.append((example, validate_graphs(
            graph, package.shapes, package.knowledge, strict=False)))
    return paired


@cli.command('new')
@click.argument('name')
@click.option('--in', 'parent', type=click.Path(), default='.',
              help='the directory to create it in (default: here)')
@click.option('--name', 'package_name',
              help='the package name (default: NAME, or the directory\'s name)')
@click.option('--namespace',
              help='the base IRI of the package\'s names, e.g. https://example.org/plant/')
@click.option('--published',
              help='the URL the context will be published at (default: <namespace>context.jsonld)')
@click.option('--layout', type=click.Choice(['grouped', 'flat']),
              default='grouped', show_default=True,
              help='grouped: model and test cases under model/; flat: at the root')
def new_command(name, parent, package_name, namespace, published, layout):
    """Create a package that validates from the start.

    NAME is a name or a directory. A name such as "Plant Line" becomes the directory plant-line. A
    directory is used as it is. If it exists, it must be empty. The package has one entity type, one
    shape, a model with one machine, and two test cases. One test case makes the shape's constraint
    fire, the other holds.

    \b
    Reads:   nothing
    Writes:  kms.yaml, knowledge, shapes, model, context, NGSI-LD vocabulary and two test cases
    Example: semforge new demo --namespace https://example.org/demo/
    See:     docs/concept.md: What a package is
    """
    import re

    from ..package.scaffold import create_package

    separators = [sep for sep in (os.sep, os.altsep) if sep]
    if any(sep in name for sep in separators) or os.path.isdir(os.path.join(parent, name)):
        path = os.path.join(parent, name)
        default_name = None
    else:
        slug = re.sub(r'[^A-Za-z0-9]+', '-', name).strip('-').lower()
        if not slug:
            click.echo('a name needs letters or digits in it', err=True)
            sys.exit(2)
        path = os.path.join(parent, slug)
        default_name = name
    if os.path.isdir(path) and os.listdir(path):
        click.echo(f'{path} already exists and is not empty', err=True)
        sys.exit(2)
    os.makedirs(path, exist_ok=True)
    try:
        written = create_package(path, name=package_name or default_name, namespace=namespace,
                                 published=published, layout=layout)
    except PackageError as exc:
        click.echo(str(exc), err=True)
        sys.exit(2)

    for created in written:
        click.echo(f'  {os.path.relpath(created, path)}')

    # Prove it rather than claim it: a scaffold that does not pass its own
    # checks is worse than none, because the first run blames the author.
    try:
        package = load(path)
        report = validate_package(package, strict=False)
    except (PackageError, CapabilityError) as exc:
        click.echo(f'\nwritten, but it does not load: {exc}', err=True)
        sys.exit(2)

    click.echo(f'\n{len(written)} file(s) in {os.path.abspath(path)}')
    click.echo(f'{len(report.results)} constraint(s) evaluated, '
               f'{len(report.violations)} violation(s)')
    click.echo('\nNext:')
    click.echo(f'  semforge test {path}             the declared cases')
    click.echo(f'  semforge test {path} --coverage  what no test case makes fire')
    click.echo('  open the folder in VS Code for the Constraints, Model and '
               'Knowledge views')


@cli.command('check')
@click.argument('path', type=PACKAGE, default='.')
@click.option('--strict', is_flag=True,
              help='fail on warnings too, not only on errors')
def check_command(path, strict):
    """Find broken references between the package's files, and shapes the platform cannot run.

    It reports a shape path to an attribute the knowledge does not declare. It reports an attribute
    in the model or a test case that no knowledge declares. It reports an expectation for a
    constraint that no longer exists. It reports a shape that shacl2flink cannot compile: the
    platform would never validate it. It exits 1 on an error, and with --strict also on a warning.
    Run it after editing and in CI.

    \b
    Reads:   the package; a shacl2flink checkout beside it, if there is one
    Writes:  nothing
    Example: semforge check demo --strict
    See:     docs/concept.md: Model and test cases; Deployment
    """
    try:
        package = load(path)
    except (PackageError, CapabilityError) as exc:
        click.echo(f'error: {exc}', err=True)
        sys.exit(2)

    rows = check_rows(package)
    for file, line, severity, code, message in rows:
        click.echo(f'{os.path.relpath(file, package.path)}:{line}  '
                   f'{severity:<11} {code:<18} {message}')

    errors = sum(1 for r in rows if r[2] == 'error')
    warnings = sum(1 for r in rows if r[2] == 'warning')
    others = len(rows) - errors - warnings
    click.echo(f'\n{errors} error(s), {warnings} warning(s), {others} note(s)'
               + ('' if rows else ' -- every reference resolves'))
    if errors or (strict and warnings):
        sys.exit(1)


def check_rows(package):
    """What `semforge check` finds: (file, line, severity, code, message), sorted."""
    from ..expect.vocabulary import undeclared_attributes
    from ..sanity import sanity
    from ..target.deploy import describe, problems as not_deployable
    from ..validate.normalise import local as local_name

    rows = [(f.file, f.line, f.severity, f.code, f.message)
            for f in sanity(package)]
    for problem in not_deployable(package):
        pattern = f' -- {problem.pattern}' if problem.pattern else ''
        rows.append((problem.file or package.sources['shapes'], problem.line or 1, 'error', 'not-deployable',
                     f'{local_name(problem.shape)}: {describe(problem)} cannot be compiled to Flink SQL: '
                     f'{problem.reason}{pattern}'))
    # What shacl2flink's profile cannot express is never validated on the platform; the former
    # `semforge export` refused it.
    for diagnostic in check_package(package, builtin_profile('shacl2flink')):
        if diagnostic.code == 'SF-CAP-006':
            continue                       # a SPARQL query: listed above as not-deployable
        file, _, line = diagnostic.locator.rpartition(':')
        if not line.isdigit():
            file, line = diagnostic.locator, '1'
        rows.append((os.path.abspath(file) if file else package.sources['shapes'], int(line),
                     'error', diagnostic.code, diagnostic.message))
    for entry in undeclared_attributes(package):
        for where, line in entry.places:
            rows.append((os.path.abspath(where), line, entry.severity,
                         'undeclared-key', entry.message))

    order = {'error': 0, 'warning': 1}
    rows.sort(key=lambda r: (r[0], r[1], order.get(r[2], 2)))
    return rows


def _problems(problems):
    for problem in problems:
        click.echo(f'  {problem}', err=True)


@cli.command('pack')
@click.argument('path', type=PACKAGE, default='.')
@click.option('--output', '-o', type=click.Path(dir_okay=False), default=None,
              help='the archive to write (default: <name>-<version>.kms.zip in the current directory)')
@click.option('--store', is_flag=True,
              help='do not compress; the digest is the same either way')
def pack_command(path, output, store):
    """Write the package's archive, <name>-<version>.kms.zip.

    pack checks the package first. Files that are not part of the package are left out and listed.
    Use it to hand a package on or to deploy a draft. To release a version, use `semforge publish`.

    \b
    Reads:   the package
    Writes:  the archive at --output
    Example: semforge pack demo -o dist/demo-0.2.0.kms.zip
    See:     docs/concept.md: Versions, archives and publishing
    """
    try:
        packed = pack_archive(path, output=output, compress=not store)
    except PackageInvalid as exc:
        click.echo('package does not conform; nothing written:', err=True)
        _problems(exc.problems)
        sys.exit(2)
    for left in packed.left_out:
        click.echo(f'left out  {left}', err=True)
    click.echo(f'packed   {packed.path}')
    click.echo(f'name     {packed.name} {packed.version}')
    click.echo(f'members  {len(packed.members)}')
    click.echo(f'digest   {packed.digest}')


@cli.command('compact')
@click.argument('path', type=PACKAGE, default='.')
@click.option('-o', '--out', 'out', type=click.Path(file_okay=False), required=True,
              help='the directory to write the compacted form to; must not exist or be empty')
@click.option('--pack', 'and_pack', is_flag=True,
              help='also pack it, beside the directory, as <name>-<version>.kms.zip')
def compact_command(path, out, and_pack):
    """Write the form of a package you deploy: the same validation, a smaller knowledge.

    The knowledge keeps only what the shapes and rules read. Before writing, compact validates the
    model and every test case with both knowledges. It refuses on any difference. A package with
    components is assembled first. The package itself is not changed. Deploy the compacted form;
    publish the package.

    \b
    Reads:   the package, its components, its model and its test cases
    Writes:  the compacted form at -o; with --pack also its archive
    Example: semforge compact line -o deploy/line-0.1.0 --pack
    See:     docs/concept.md: Compaction
    """
    from ..package.archive import default_name
    from ..package.conformance import check

    # The compacted form has the source's name and version, so its archive has
    # the source's file name: one already beside `out` is never replaced.
    archive = os.path.join(os.path.dirname(os.path.abspath(out)), default_name(check(path, parse=False))) \
        if and_pack else None
    if archive and os.path.exists(archive):
        click.echo(f'not compacted; nothing written: {archive} exists (the compacted form has the source\'s '
                   f'name and version); write the compacted form into another directory', err=True)
        sys.exit(2)
    try:
        result = _compact_assembled(path, out)
    except PackageError as exc:
        click.echo(f'not compacted; nothing written: {exc}', err=True)
        sys.exit(2)
    share = 100.0 * result.after / result.before if result.before else 100.0
    click.echo(f'compacted {result.name} {result.version} -> {result.path}')
    click.echo(f'knowledge {result.before} -> {result.after} triples ({share:.1f} %)')
    click.echo(f'checked   {result.models} model(s): the same validation results')
    click.echo(f'from      {result.source_digest}')
    click.echo(f'digest    {result.digest}')
    if result.unreached:
        click.echo(f'warning   {result.unreached} kept blank node(s) are reached from no IRI: a SPARQL query or '
                   f'target reads their predicate in every triple, so they stay. shacl2flink labels the rdf '
                   f'table\'s blank nodes canonically, which is slow for many alike ones (lists).', err=True)
    if archive:
        packed = pack_archive(result.path, output=archive)
        click.echo(f'packed    {packed.path}')


def _compact_assembled(path, out):
    """Compact the package; one with components is assembled first, into a temporary directory.

    The compacted form records the package with its components as its source."""
    import shutil
    import tempfile

    from ..package import components as comp
    from ..package.assemble import assemble, context_setting
    from ..package.compaction import compact
    from ..package.conformance import check

    if not comp.declares_components(path):
        return compact(path, out)
    source = check(path, parse=False).digest
    scratch = tempfile.mkdtemp(prefix='semforge-assemble-')
    try:
        assembled = assemble(path, os.path.join(scratch, 'package'),
                             (context_setting(path) or 'published') == 'inline')
        click.echo(f'assembled {assembled.name} {assembled.version} with its components first')
        return compact(assembled.path, out, record_digest=source)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


@cli.command('verify')
@click.argument('target', type=click.Path(exists=True))
@click.option('--tests', 'with_tests', is_flag=True,
              help='also run the test cases, offline, and measure coverage')
@click.option('--record', type=click.Path(exists=True, dir_okay=False), default=None,
              help='the release record (.kms/releases.yaml) to compare an archive\'s test results with')
@click.option('--against', metavar='GIT-REF', default=None,
              help='also fail when the release record removes or changes an '
                   'entry it has at this git ref (a directory in git only)')
@click.option('--allow-network', is_flag=True,
              help='let the tests fetch remote JSON-LD contexts and NGSI-LD '
                   'vocabularies the package and the SDK do not hold')
@click.option('--format', 'fmt', type=click.Choice(['text', 'json']),
              default='text', help='json: name, version, digest and problems, for a script')
def verify_command(target, with_tests, record, against, allow_network, fmt):
    """Check that a package or an archive follows the package rules, and print its digest.

    For an archive, it checks every file against SHA256SUMS. For a directory, it also checks that a
    published version is unchanged. --tests also runs the test cases, offline. --against checks that
    the release record only grew since a git ref. It exits 0 if everything holds, 2 otherwise. Run
    it before you hand a package on, and in CI.

    \b
    Reads:   a package directory or archive; with --against the release record at a git ref
    Writes:  nothing
    Example: semforge verify dist/demo-0.2.0.kms.zip
    See:     docs/concept.md: Versions, archives and publishing
    """
    import shutil
    import tempfile

    from ..package.offline import ServiceRefused
    from ..package.releases import (compare_with_record, history_problems,
                                    record_path, run_tests)

    holder = None
    if against and not os.path.isdir(target):
        click.echo('--against compares a package directory with its git history; '
                   'an archive has none', err=True)
        sys.exit(2)
    if is_archive(target):
        if with_tests:
            holder = tempfile.mkdtemp(prefix='semforge-verify-')
            result = verify_archive(target, into=os.path.join(holder, 'package'))
        else:
            result = verify_archive(target)
        tree = result.tree
    elif os.path.isdir(target):
        result = verify_directory(target)
        tree = result.source
        if record is None and os.path.isfile(record_path(tree)):
            record = record_path(tree)
    else:
        click.echo(f'{target} is neither a package directory nor a .zip', err=True)
        sys.exit(2)

    run, compared, history = None, '', ''
    try:
        if with_tests and result.ok:
            try:
                run = run_tests(tree, allow_network=allow_network)
            except ServiceRefused as exc:
                from ..package.conformance import Problem
                result.problems.extend(Problem(s, m) for s, m in exc.problems)
            except (PackageError, CapabilityError) as exc:
                from ..package.conformance import Problem
                result.problems.append(Problem('', f'tests do not run: {exc}'))
            else:
                problems, compared = compare_with_record(run, result, record)
                result.problems.extend(problems)
            result.ok = not result.problems
    finally:
        if holder:
            shutil.rmtree(holder, ignore_errors=True)
    if against:
        # After the tests, so a rewritten record does not hide their result.
        problems, history = history_problems(tree, against)
        result.problems.extend(problems)
        result.ok = result.ok and not problems

    if fmt == 'json':
        import json
        out = result.as_dict()
        if run is not None:
            out['tests'] = run.as_dict()
            out['record'] = compared
        if against:
            out['against'] = {'ref': against, 'result': history}
        click.echo(json.dumps(out, indent=2))
    else:
        if result.ok:
            click.echo(f'verified {result.source}')
            click.echo(f'name     {result.name} {result.version}')
            click.echo(f'digest   {result.digest}')
        else:
            click.echo(f'does not verify: {result.source}', err=True)
            _problems(result.problems)
        if run is not None:
            click.echo(f'examples {run.met} of {run.examples} meet their expectations')
            click.echo(f'coverage {run.coverage:g} % of {len(run.constraints)} '
                       f'constraints (threshold {run.threshold:g} %)')
            click.echo(f'record   {compared}')
        if against:
            click.echo(f'history  {history}')
    sys.exit(0 if result.ok else 2)


@cli.command('publish')
@click.argument('path', type=PACKAGE_RW, default='.')
@click.option('--output', '-o', type=click.Path(dir_okay=False), default=None,
              help='the archive to write (default: <name>-<version>.kms.zip in the current directory)')
@click.option('--allow-network', is_flag=True,
              help='let the tests fetch remote JSON-LD contexts and NGSI-LD '
                   'vocabularies the package and the SDK do not hold')
def publish_command(path, output, allow_network):
    """Release the current version: test it, pack it and record it. It cannot change afterwards.

    Every test case must meet its expectations. Coverage must reach the threshold: tests.coverage in
    kms.yaml, 80 % by default. Otherwise nothing is written. The tests run offline. A compacted form
    cannot be published; publish its package.

    \b
    Reads:   the package, its test cases and .kms/releases.yaml
    Writes:  the archive at --output and the version's entry in .kms/releases.yaml
    Example: semforge publish demo
    See:     docs/concept.md: Versions, archives and publishing
    """
    from ..package.releases import PublishRefused, publish

    try:
        published = publish(path, output=output, allow_network=allow_network)
    except PublishRefused as exc:
        click.echo('not published; nothing written:', err=True)
        _problems(exc.problems)
        if exc.run is not None and exc.run.uncovered:
            click.echo('not covered:', err=True)
            for constraint in exc.run.uncovered:
                click.echo(f'  {constraint}', err=True)
        sys.exit(2)
    click.echo(f'packed   {published.path}')
    click.echo(f'name     {published.name} {published.version}')
    click.echo(f'digest   {published.digest}')
    if published.unchanged:
        click.echo('already published; the record is unchanged')
    else:
        run = published.run
        click.echo(f'examples {run.met} of {run.examples}')
        click.echo(f'coverage {run.coverage:g} % (threshold {run.threshold:g} %)')
        click.echo('recorded in .kms/releases.yaml')


@cli.command('version')
@click.argument('part', type=click.Choice(['patch', 'minor', 'major']))
@click.argument('path', type=PACKAGE_RW, default='.')
def version_command(part, path):
    """Raise the package's version.

    patch: a fix. minor: something added. major: a change that makes valid models invalid. The new
    version is a draft until you publish it.

    \b
    Reads:   kms.yaml
    Writes:  the new version into kms.yaml
    Example: semforge version minor demo
    See:     docs/concept.md: Versions, archives and publishing
    """
    from ..package.releases import raise_version

    try:
        old, new = raise_version(path, part)
    except ValueError as exc:
        click.echo(str(exc), err=True)
        sys.exit(2)
    click.echo(f'version  {old} -> {new}')


@cli.command('packages')
@click.argument('directory', type=click.Path(exists=True, file_okay=False), default='.')
@click.option('--format', 'fmt', type=click.Choice(['text', 'json', 'paths']),
              default='text', help='json for a script; paths: one package directory per line')
def packages_command(directory, fmt):
    """List the packages in a directory such as semantic-model/kms (a tool command: not needed by authors).

    Each package is listed once. The one `default` links to is marked. Scripts use --format paths.

    \b
    Reads:   DIRECTORY
    Writes:  nothing
    Example: semforge packages . --format paths
    See:     docs/concept.md: What a package is
    """
    from ..package.discover import packages_below

    found = packages_below(directory)
    if fmt == 'json':
        import json
        click.echo(json.dumps([{'name': n, 'path': p, 'default': d}
                               for n, p, d in found], indent=2))
    elif fmt == 'paths':
        for _, where_, _ in found:
            click.echo(where_)
    else:
        for name, where_, is_default in found:
            click.echo(f'{name:<24} {where_}{"  (default)" if is_default else ""}')
    if not found:
        click.echo(f'no packages in {directory}', err=True)


# The coverage statuses on the command line (#1564); the editor keeps the internal names.
SHOWN = {'no-firing-example': 'no-firing-test-case', 'no-conforming-example': 'no-conforming-test-case'}


class StatusChoice(click.Choice):
    """The statuses by their names, the names of earlier releases still accepted."""

    ALIASES = {old: new for old, new in SHOWN.items()}

    def convert(self, value, param, ctx):
        return super().convert(self.ALIASES.get(value, value), param, ctx)


STATUS = StatusChoice(sorted(SHOWN.values()))


@cli.command()
@click.argument('path', type=PACKAGE, default='.')
@click.option('--coverage', 'want_coverage', is_flag=True,
              help='also list, for every constraint, whether a test case makes it fire and whether one satisfies it')
@click.option('--fail-on', type=STATUS,
              help='fail when a constraint has this status: no test case makes it fire, or none satisfies it')
@click.option('--shape', metavar='SHAPE',
              help='the coverage of the shapes whose name contains SHAPE, with the file and line that '
                   'declare each (implies --coverage)')
@click.option('--with-components', is_flag=True,
              help="also run the components' test cases on this package; reported, never failing")
def test(path, want_coverage, fail_on, shape, with_components):
    """Run the package's test cases and compare each with its expectations.

    Every test case is validated against all constraints. A test case fails if it does not show what
    its expectations.yaml says. It also fails if its residue changed. --coverage lists which
    constraints a test case makes fire. --shape shows this for one shape, with the file and line that
    declare it. Run it after every change.

    \b
    Reads:   the package, its test cases and their expectations.yaml
    Writes:  nothing
    Example: semforge test demo --coverage
    See:     docs/concept.md: Model and test cases
    """
    try:
        package = load(path)
        expectations = load_expectations(path)
        paired = _examples_and_reports(package, expectations)
    except (PackageError, CapabilityError) as exc:
        click.echo(str(exc), err=True)
        sys.exit(2)

    from ..expect.identity import (dangling_references, duplicate_ids,
                                   missing_context)

    duplicates = (missing_context(package)
                  + dangling_references(package, expectations)
                  + duplicate_ids(package, expectations))
    if duplicates:
        click.echo('Identity')
        for duplicate in duplicates:
            marker = '  !!  ' if duplicate.severity == 'error' else '  ..  '
            click.echo(f'{marker}{duplicate.entity}  [{duplicate.kind}]')
            click.echo(f'        {duplicate.message}')
        click.echo('')

    # An attribute the knowledge never declared. In a CASE that is an error:
    # no sh:path selects it, so the case proves nothing while passing. In the
    # scratchpad it is reported and left alone -- the scratchpad cannot fail.
    from ..expect.vocabulary import (undeclared_attributes,
                                     unknown_ngsild_terms)

    unknown = undeclared_attributes(package)
    if unknown:
        click.echo('Vocabulary')
        for entry in unknown:
            marker = '  !!  ' if entry.severity == 'error' else '  ..  '
            where = ', '.join(sorted({os.path.relpath(place, path)
                                      for place, _ in entry.places})[:3])
            click.echo(f'{marker}{entry.term}  [{where}]')
            click.echo(f'        {entry.message}')
        click.echo('')

    # And the encoding's own terms, judged by the same rule.
    strangers = unknown_ngsild_terms(package)
    if strangers:
        click.echo('NGSI-LD vocabulary')
        for entry in strangers:
            click.echo(f'  ..  ngsild:{entry.term}  [{", ".join(entry.where)}]')
            click.echo(f'        {entry.message}')
        click.echo('')

    failed = 0
    for outcome in run_tests(paired, known_constraints(package)):
        if outcome.passed:
            click.echo(f'ok    {outcome.example}')
            continue
        failed += 1
        click.echo(f'FAIL  {outcome.example}')
        for failure in outcome.failures:
            click.echo(f'        {failure}')

    want_coverage = want_coverage or bool(shape)
    if want_coverage:
        # A package with components: its own constraints (component_ops.own_constraints).
        from ..package.component_ops import own_constraints
        own = own_constraints(package, known_constraints(package)) \
            if package.components else None
        entries = [e for e in coverage(paired) if own is None or e.constraint in own]
        click.echo('\nCoverage')
        if shape:
            entries = [e for e in entries if shape in e.constraint.split('/')[0]]
            if not _shape_coverage(package, shape, entries):
                click.echo(f'no shape whose name contains {shape!r}', err=True)
                sys.exit(1)
        for entry in ([] if shape else entries):
            marker = {'two-sided': '  ok  ', 'no-firing-example': '  !!  ',
                      'no-conforming-example': '  ..  '}[entry.status]
            click.echo(f'{marker}{entry.constraint}  [{SHOWN.get(entry.status, entry.status)}]')
        if fail_on:
            offenders = [e for e in entries if SHOWN.get(e.status) == fail_on]
            if offenders:
                click.echo(f'\n{len(offenders)} constraint(s) are {fail_on}', err=True)
                failed += len(offenders)

    # An id naming two entities inside one case, or an entity with no context,
    # is a broken test rather than a style question: the one merges two entities
    # into one, the other validates nothing while passing.
    broken = [d for d in duplicates if d.severity == 'error']
    if broken:
        click.echo(f'{len(broken)} id(s) name more than one entity in the same '
                   f'case', err=True)

    invisible = [entry for entry in unknown if entry.severity == 'error']
    if invisible:
        click.echo(f'{len(invisible)} attribute(s) used by a case are declared '
                   f'nowhere, so nothing constrains them', err=True)

    if want_coverage:
        _coverage_summary(path, package, expectations, paired, coverage(paired),
                          passed=not (failed or broken or invisible))

    if with_components:
        from .components import report_component_examples
        report_component_examples(package)

    sys.exit(1 if failed or broken or invisible else 0)


def _shape_coverage(package, shape, entries):
    """Print, per shape matching `shape`, where it is declared and its constraints' examples.

    False when no shape matches."""
    provenance = build_provenance(package)
    matched = False
    for origin in sorted(provenance.origins.values(), key=lambda o: o.subject):
        if shape not in origin.subject:
            continue
        name = origin.subject.rsplit('/', 1)[-1].rsplit('#', 1)[-1]
        related = [e for e in entries if e.constraint.split('/')[0].endswith(name)]
        matched = True
        click.echo(f'{origin.subject}')
        click.echo(f'  declared  {origin.locator or "unknown"}')
        for entry in sorted(related, key=lambda e: e.constraint):
            click.echo(f'  {entry.constraint.split("/", 1)[-1]}  [{SHOWN.get(entry.status, entry.status)}]')
            click.echo(f'      fires on  {", ".join(entry.firing_examples) or "no test case"}')
            click.echo(f'      holds on  {", ".join(entry.conforming_examples) or "no test case"}')
        click.echo('')
    return matched


def _coverage_summary(path, package, expectations, paired, entries, passed):
    """The coverage `publish` gates on, and how the list above adds up to it.

    The list counts what some example evaluates and any firing; the contract
    counts every constraint, and a firing only where an example asserts it.
    Both are shown, reconciled, so nobody reads one as the other.
    """
    from ..package.conformance import check
    from ..package.component_ops import own_constraints
    from ..package.releases import asserted_coverage

    constraints = own_constraints(package, known_constraints(package))
    declared = paired if expectations.examples else []   # the scratchpad is no test
    covered, unasserted = asserted_coverage(declared, constraints)
    evaluated = {entry.constraint for entry in entries} & constraints
    percent = 100.0 if not constraints else round(100.0 * len(covered) / len(constraints), 1)
    threshold = check(path, parse=False).coverage_threshold
    publishable = passed and percent >= threshold

    def fire(n):
        return f'{n} fire{"s" if n == 1 else ""}'

    unevaluated = len(constraints - evaluated)
    click.echo(f'\ncoverage {percent:g} % of {len(constraints)} constraints: '
               f'{fire(len(covered))} as asserted, {fire(len(unasserted))} without '
               f'a test case asserting it, {unevaluated} '
               f'{"is" if unevaluated == 1 else "are"} evaluated by no test case')
    click.echo(f'threshold {threshold:g} %{_default_mark(path)} -- '
               f'{"publishable" if publishable else "not publishable"}')


def _default_mark(path):
    """' (the default)' when the package declares no tests.coverage."""
    from ..package.config import settings
    try:
        row = {s.key: s for s in settings(path)}.get('tests.coverage')
    except (PackageError, OSError):
        return ''
    return ' (the default)' if row is not None and not row.value else ''


@cli.command('prefixes')
@click.argument('path', type=PACKAGE, default='.')
@click.option('--fix', is_flag=True, help='rewrite the package\'s files to the agreed names')
@click.option('--define', 'definitions', multiple=True, metavar='PREFIX=IRI',
              help='add a short name for a namespace to kms.yaml')
def prefixes_command(path, fix, definitions):
    """Make every file of the package use the same prefix for each namespace.

    The prefixes come from the context and from namespaces: in kms.yaml. Without options, it reports
    differences. --fix rewrites the files. --define adds a prefix to kms.yaml. Use it after you
    copied files from elsewhere into the package.

    \b
    Reads:   the package
    Writes:  with --fix its files; with --define kms.yaml
    Example: semforge prefixes demo --fix
    See:     docs/concept.md: Contexts and offline work
    """
    if (fix or definitions) and path in ARCHIVE_TREES:
        click.echo('a packed package is read-only; run this on its directory',
                   err=True)
        sys.exit(2)
    from ..package.prefixes import add_namespace, align, check

    for definition in definitions:
        name, _, namespace = definition.partition('=')
        try:
            made = add_namespace(path, name, namespace)
        except PackageError as exc:
            click.echo(f'{exc}', err=True)
            sys.exit(2)
        click.echo(f'defined {made["prefix"]}: {made["namespace"]}  '
                   f'({os.path.relpath(made["file"], path)}:{made["line"]})')

    try:
        package = load(path)
    except PackageError as exc:
        click.echo(f'package error: {exc}', err=True)
        sys.exit(2)

    if fix:
        applied = align(package)
        if not applied:
            click.echo('already aligned; nothing to rewrite')
        for role, renames in sorted(applied.items()):
            for old, new in sorted(renames.items()):
                click.echo(f'{role:>10}  {old or "(default)"}: -> {new}:')
        package = load(path)

    findings = check(package)
    for finding in findings:
        click.echo(f'{finding.code:<12} {finding.severity:<8} {finding.message}')
    errors = [f for f in findings if f.severity == 'error']
    if not findings:
        click.echo('every namespace has one agreed name across the package')
    sys.exit(1 if errors else 0)


@cli.command('diff')
@click.argument('before', type=PACKAGE)
@click.argument('after', type=PACKAGE)
@click.option('--impact/--no-impact', default=True,
              help='also run the test cases under both versions (the default); --no-impact compares the files only')
def diff_command(before, after, impact):
    """Show what changed between two versions of a package, and which test case results changed.

    It lists each changed constraint and rule, for example a maximum that was raised. It runs the
    test cases under both versions. A changed SPARQL query is listed without a guess about its effect.
    Use it before you raise the version or publish.

    \b
    Reads:   two versions of a package, each a directory or an archive
    Writes:  nothing
    Example: semforge diff dist/demo-0.1.0.kms.zip demo
    See:     docs/concept.md: Model and test cases; Versions, archives and publishing
    """
    try:
        old = load(before)
        new = load(after)
    except PackageError as exc:
        click.echo(f'package error: {exc}', err=True)
        sys.exit(2)

    changes = semantic_diff(old.shapes, new.shapes)
    if not changes:
        click.echo('no semantic changes')
    else:
        click.echo(f'{len(changes)} semantic change(s)')
        for line in format_changes(changes, new.shapes):
            click.echo(f'  {line}')

    if not impact:
        sys.exit(0)

    report = regression_report(
        (old.model, old.shapes, old.knowledge),
        (new.model, new.shapes, new.knowledge),
        [(os.path.basename(document), new.model)
         for document in new.files('model')],
        changes=changes)
    lines = format_regression(report)
    if lines:
        click.echo('\nAffected test cases')
        for line in lines:
            click.echo(line)
        # A weakening that changes behaviour is the case worth stopping for.
        weakened = [c for c in changes if c.direction.value == 'weakened']
        sys.exit(1 if weakened else 0)
    click.echo('\nno test case changed behaviour')
    sys.exit(0)


@cli.command()
@click.argument('path', type=PACKAGE_RW, default='.')
def accept(path):
    """Record the current residue of every test case as the expected one.

    Run it after `semforge test` reports a changed residue. Check first that the new violations are
    right. For example, a new constraint may now also fire on an older test case. Only the
    expectations files change.

    \b
    Reads:   the package and its test cases
    Writes:  the residue of each test case into its expectations.yaml
    Example: semforge accept demo
    See:     docs/concept.md: Model and test cases
    """
    try:
        package = load(path)
        expectations = load_expectations(path)
        paired = _examples_and_reports(package, expectations)
    except (PackageError, CapabilityError) as exc:
        click.echo(str(exc), err=True)
        sys.exit(2)

    changed = 0
    outcomes = {o.example: o for o in run_tests(paired, known_constraints(package))}
    for example, _ in paired:
        outcome = outcomes[example.path]
        if example.residue != outcome.residue:
            example.residue = outcome.residue
            changed += 1
    if not expectations.examples:
        expectations.examples = [example for example, _ in paired]
    save_expectations(expectations)
    click.echo(f'accepted residue for {changed} test case(s) -> {expectations.path}')

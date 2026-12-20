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

"""`semforge component …`, `semforge override …`, `semforge assemble` (PoC).

See semforge/package/components.py for what a component is.
"""

import sys
from dataclasses import replace

import click

from ..errors import CapabilityError, PackageError
from .main import PACKAGE, PACKAGE_RW, cli


def _fail(exc, code=2):
    click.echo(str(exc), err=True)
    sys.exit(code)


@cli.group('component')
def component_group():
    """Components: packages this one is built on, vendored and read-only."""


@component_group.command('add')
@click.argument('archive', type=click.Path(exists=True))
@click.option('--to', 'path', type=click.Path(file_okay=False), default='.',
              help='the package (created when the directory has no kms.yaml)')
def component_add(archive, path):
    """Vendor ARCHIVE (a .kms.zip, or a package directory) as a component.

    \b
    Reads:   ARCHIVE, a .kms.zip or a package directory (packed on the way in)
    Writes:  the archive under components/ and its entry in kms.yaml (a format 1 package becomes
             format 2)
    When:    to build a package on another one, such as a generated OPC UA package
    Example: semforge component add dist/demo-0.2.0.kms.zip --to line
    """
    from ..package.component_ops import add

    try:
        component, made = add(path, archive)
    except PackageError as exc:
        _fail(exc)
    click.echo(f'component {component.name} {component.version}  {component.digest}')
    click.echo(f'  vendored as {component.source}')
    for name in made:
        click.echo(f'  created {name}')


@component_group.command('update')
@click.argument('name')
@click.argument('archive', type=click.Path(exists=True))
@click.option('--in', 'path', type=PACKAGE_RW, default='.',
              help='the package that has the component (default: the one here)')
@click.option('--check', 'check_only', is_flag=True,
              help='only say what the new version would break here; write nothing')
@click.option('--force', is_flag=True,
              help='replace it although some of this package no longer fits')
@click.option('--downgrade', is_flag=True,
              help='take an OLDER version of the same major line, deliberately')
def component_update(name, archive, path, check_only, force, downgrade):
    """Replace component NAME by a newer patch or minor version (ARCHIVE: a
    .kms.zip or a package directory), checked first. Another major version is
    a new model: `semforge component switch`.

    \b
    Reads:   the package and ARCHIVE
    Writes:  the vendored archive and its entry in kms.yaml; nothing with --check
    When:    when a newer patch or minor version of a component is out
    Example: semforge component update demo dist/demo-0.3.0.kms.zip --in line --check
    """
    from ..package.component_ops import update

    try:
        report = update(path, name, archive, force=force, check_only=check_only,
                        downgrade=downgrade)
    except PackageError as exc:
        _fail(exc)
    _report_update(report, name, check_only)


@component_group.command('switch')
@click.argument('name')
@click.argument('archive', type=click.Path(exists=True))
@click.option('--in', 'path', type=PACKAGE_RW, default='.',
              help='the package that has the component (default: the one here)')
@click.option('--check', 'check_only', is_flag=True,
              help='only say what the other major would break here; write nothing')
@click.option('--force', is_flag=True,
              help='switch although some of this package no longer fits')
def component_switch(name, archive, path, check_only, force):
    """Switch component NAME to ANOTHER MAJOR version (a new model): the
    package's own layer is checked against it first, and one major of a model
    is in a package at a time.

    \b
    Reads:   the package and ARCHIVE
    Writes:  the vendored archive and its entry in kms.yaml; nothing with --check
    When:    to move to another major version of the model a component holds
    Example: semforge component switch demo dist/demo-1.0.0.kms.zip --in line --check
    """
    from ..package.component_ops import switch

    try:
        report = switch(path, name, archive, force=force, check_only=check_only)
    except PackageError as exc:
        _fail(exc)
    _report_update(report, name, check_only)


def _report_update(report, name, check_only):
    from ..diff.model import format_changes

    if report.step == 'identical':
        click.echo(f'{name} {report.new_version} is already the component; nothing changed')
        return
    click.echo(f'component {name}  {report.old_version} -> {report.new_version}  '
               f'({report.step})')
    if report.refused:
        click.echo(f'refused: {report.refused}', err=True)
        sys.exit(2)
    click.echo(f'  {report.new_digest}')
    if report.changes:
        click.echo(f'\n{len(report.changes)} change(s) in its shapes')
        for line in format_changes(report.changes, report.shapes):
            click.echo(f'  {line}')
    else:
        click.echo('\nno change in its shapes')
    if report.added_rules:
        click.echo(f'\n{len(report.added_rules)} rule(s) added -- the update may raise '
                   f'alerts of them')
        for line in report.added_rules:
            click.echo(f'  +   {line}')
    if report.removed_rules:
        click.echo(f'\n{len(report.removed_rules)} rule(s) removed')
        for line in report.removed_rules:
            click.echo(f'  -   {line}')
    for title, lines in (('override(s) to review', report.stale),
                         ('reference(s) the new version no longer declares', report.dangling),
                         ('SPARQL rule(s) naming what it no longer declares',
                          report.broken_rules),
                         ('extended entit(y/ies) it no longer has', report.broken_entities)):
        if lines:
            click.echo(f'\n{len(lines)} {title}')
            for line in lines:
                click.echo(f'  !!  {line}')
    if not report.applied:
        click.echo('\nnot replaced: ' + ('--check' if check_only else
                                         'this package no longer fits; fix it, or --force'))
        sys.exit(1 if report.breaks else 0)
    if report.version:
        click.echo(f'\npackage version  {report.version[0]} -> {report.version[1]} '
                   f'(the old one is published)')
    if report.regressions:
        click.echo(f'\n{len(report.regressions)} example(s) that passed before and fail now')
        for line in report.regressions:
            click.echo(f'  !!  {line}')
    click.echo(f'\nreplaced: {name} {report.new_version}')
    sys.exit(1 if report.breaks or report.regressions else 0)


@component_group.command('remove')
@click.argument('name')
@click.option('--in', 'path', type=PACKAGE_RW, default='.',
              help='the package that has the component (default: the one here)')
def component_remove(name, path):
    """Remove component NAME and its vendored archive.

    \b
    Reads:   kms.yaml
    Writes:  removes the vendored archive and its entry in kms.yaml
    When:    when the package no longer builds on that component
    Example: semforge component remove demo --in line
    """
    from ..package.component_ops import remove

    try:
        found = remove(path, name)
    except PackageError as exc:
        _fail(exc)
    click.echo(f'removed {found.name} {found.version} ({found.source})')


@component_group.command('list')
@click.argument('path', type=PACKAGE, default='.')
def component_list(path):
    """The components and overrides of a package.

    \b
    Reads:   kms.yaml and the vendored components
    Writes:  nothing
    When:    to see what a package is built on and what its overrides replace
    Example: semforge component list line
    """
    from ..package import components as comp

    components, overrides, problems = comp.declared(path)
    for problem in problems:
        click.echo(f'!!  {problem}')
    if not components:
        click.echo('no components')
        return
    for component in components:
        try:
            comp.extract(path, component)
            state = 'verified'
        except PackageError as exc:
            state = f'!! {exc}'
        click.echo(f'{component.name} {component.version}  {component.digest[:19]}…  '
                   f'{component.source}  {state}')
    if overrides:
        try:
            from ..package import load
            applied = load(path).overrides
        except PackageError:
            applied = []
        click.echo(f'\n{len(overrides)} override(s)')
        for at, override in enumerate(overrides):
            found = next((a for a in applied if a.override.index == at), None)
            state = ('matches nothing' if found is not None and not found.matched else
                     f'replaces {", ".join(map(str, found.before)) or "-"}'
                     if found is not None else '')
            click.echo(f'  [{at}] {override.describe()}  {state}')


@cli.command('override')
@click.argument('shape')
@click.option('--path', 'attribute', default='', help='the property, e.g. pumps:hasMotorTemperature')
@click.option('--constraint', default='', help='e.g. sh:maxInclusive')
@click.option('--value', default=None, help='the replacing value')
@click.option('--remove', 'remove_', is_flag=True, help='drop the constraint')
@click.option('--deactivate', is_flag=True,
              help='switch off the shape (or, with --path, that property)')
@click.option('--reason', default='', help='why, recorded with the override in kms.yaml')
@click.option('--in', 'path', type=PACKAGE_RW, default='.',
              help='the package that has the component (default: the one here)')
@click.option('--drop', type=int, default=None, help='remove override number N instead')
def override_command(shape, attribute, constraint, value, remove_, deactivate, reason,
                     path, drop):
    """Replace, remove or deactivate a component's constraint.

    \b
      semforge override pumps:DriveMeasurementsTypeShape \\
          --path pumps:hasMotorTemperature --constraint sh:maxInclusive --value 120

    \b
    Reads:   kms.yaml and the shapes of the components
    Writes:  the override in kms.yaml; --drop removes one
    When:    when a component's constraint does not fit and the component must stay as it is
    Example: semforge override demoShacl:MachineShape --deactivate --in line
    """
    from ..package.component_ops import add_override, remove_override

    try:
        if drop is not None:
            gone = remove_override(path, drop)
            click.echo(f'removed override {gone.describe()}')
            return
        applied = add_override(path, shape, attribute, constraint, _number(value),
                               remove_, deactivate, reason)
    except PackageError as exc:
        _fail(exc)
    before = ', '.join(map(str, applied.before)) or '-'
    click.echo(f'override {applied.override.describe()}  '
               f'({applied.matched} match(es), was {before})')


def _number(text):
    if text is None:
        return None
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return text


@cli.command('assemble')
@click.argument('path', type=PACKAGE, default='.')
@click.option('-o', '--out', 'out', type=click.Path(file_okay=False), required=True,
              help='the directory to write the flat package to')
@click.option('--pack', 'and_pack', is_flag=True,
              help='also pack it, beside the directory, as <name>-<version>.kms.zip')
@click.option('--context', 'context', type=click.Choice(['inline', 'published']),
              help='inline: each entity carries the context (deployable before the '
                   'published context is served); published: each names its URL')
@click.option('--default-context', type=click.Choice(['inline', 'published']),
              default='published', show_default=True,
              help='without --context and without `assemble: {context: …}` in kms.yaml')
def assemble_command(path, out, and_pack, context, default_context):
    """Write the package, with its components, as one plain (format 1) package.

    In the one layout shacl2flink and the platform read, whatever layout the
    package uses; shacl2flink's `make build` does it itself for every package.
    A package without components is only laid out again: its entities are
    not changed.

    \b
    Reads:   the package, its components and the overrides in kms.yaml
    Writes:  one format 1 package at -o; with --pack its .kms.zip beside it
    When:    to hand a package with components to a tool that reads one plain package (shacl2flink's
             make build assembles by itself)
    Example: semforge assemble line -o dist/line-0.1.0 --pack
    """
    from ..package.assemble import assemble, context_setting

    how = context or context_setting(path) or default_context
    try:
        result = assemble(path, out, how == 'inline')
    except PackageError as exc:
        _fail(exc)
    click.echo(f'assembled {result.name} {result.version} -> {result.path}')
    click.echo(f'digest   {result.digest}')
    for name, version, digest in result.sources:
        click.echo(f'  from {name} {version}  {digest[:19]}…')
    for applied in result.overrides:
        click.echo(f'  override {applied.override.describe()} '
                   f'({applied.matched} match(es))')
    if and_pack:
        import os

        from ..package.archive import default_name, pack
        from ..package.conformance import check

        packed = pack(result.path, output=os.path.join(
            os.path.dirname(result.path), default_name(check(result.path, parse=False))))
        click.echo(f'packed   {packed.path}')


def component_examples(package):
    """[(component, example, report)] for every component's declared examples,
    validated against the package (its components and its own content)."""
    from ..expect import load_expectations
    from ..expect.store import compose
    from ..validate.orchestrator import validate_graphs

    out = []
    for component in package.components:
        expectations = load_expectations(component.root)
        seen_from = replace(package, path=component.root)
        for example in expectations.examples:
            graph = compose(seen_from, example)
            out.append((component, example, validate_graphs(
                graph, package.shapes, package.knowledge, strict=False)))
    return out


def report_component_examples(package):
    """Run the components' examples on the package: report-only."""
    from ..expect import run_tests
    from ..sanity import known_constraints

    try:
        runs = component_examples(package)
    except (PackageError, CapabilityError) as exc:
        click.echo(f'\ncomponents\' examples could not run: {exc}')
        return
    if not runs:
        click.echo('\ncomponents: no examples')
        return
    known = known_constraints(package)
    click.echo('\nComponents\' examples on this package (report-only)')
    failed = 0
    for component, example, report in runs:
        outcome = next(iter(run_tests([(example, report)], known)))
        if outcome.passed:
            click.echo(f'ok    {component.name}: {example.path}')
            continue
        failed += 1
        click.echo(f'..    {component.name}: {example.path}')
        for failure in outcome.failures:
            click.echo(f'        {failure}')
    click.echo(f'{failed} of {len(runs)} component example(s) behave differently '
               f'here -- reported, not failed' if failed else
               f'all {len(runs)} component example(s) behave as in their component')


__all__ = ['component_group', 'override_command', 'assemble_command',
           'report_component_examples']

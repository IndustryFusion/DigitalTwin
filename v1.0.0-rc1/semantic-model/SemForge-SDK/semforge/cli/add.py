# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""`semforge add`: put a file into a role of a package (#1329).

semforge/package/addfile.py does the work; this is its command line.
"""

import os
import sys

import click

from ..errors import CapabilityError, PackageError
from ..package.addfile import ROLES, Refused, add
from ..validate import validate_package
from .main import PACKAGE_RW, check_rows, cli


def _errors(package):
    return [f'{os.path.relpath(file, package.path)}:{line}  {code}  {message}'
            for file, line, severity, code, message in check_rows(package) if severity == 'error']


def _violations(package):
    report = validate_package(package, strict=False)
    return {result.key(): f'{result.severity}  {result.resource}  {result.component}({result.attribute})  '
                          f'[{result.shape_name}]'
            for result in report.violations}


@cli.command('add')
@click.argument('file', type=click.Path(exists=True, dir_okay=False))
@click.option('--as', 'role', type=click.Choice(list(ROLES)), required=True,
              help='the role the file joins: knowledge (Turtle), shacl (Turtle) or model (JSON-LD entities)')
@click.option('--to', 'path', type=PACKAGE_RW, default='.',
              help='the package (default: the one the current directory is in)')
@click.option('--dry-run', is_flag=True,
              help='report what it would add and change nothing')
def add_command(file, role, path, dry_run):
    """Put an ontology, SHACL shapes or NGSI-LD entities you have into the package.

    The file is added as a file of its own. When the role is one file, that file becomes a
    directory first, the old file kept in it under its name. It refuses and changes nothing if the
    role has a file of that name, if the file is not the role's format, or if the package does not
    load with it. Then it lists what the file declares, the errors `semforge check` finds, and the
    violations of the model that are new. It exits 0 when the file was added, 1 when `check` finds
    an error, and 2 when it refused.

    \b
    Reads:   the file and the package
    Writes:  the file into the role; a role file becomes a directory
    Example: semforge add plant.ttl --as knowledge --to demo
    See:     docs/concept.md: What a package is
    """
    try:
        report = add(path, file, role, dry_run=dry_run, check=_errors, violations=_violations)
    except Refused as exc:
        click.echo(f'refused, nothing changed: {exc}', err=True)
        sys.exit(2)
    except (PackageError, CapabilityError) as exc:
        click.echo(f'refused, nothing changed: {exc}', err=True)
        sys.exit(2)

    step = report.plan
    if step.moved:
        click.echo(f'move {step.moved[0]} -> {step.moved[1]}')
    if step.dropped:
        click.echo(f'remove the empty {step.dropped}')
    click.echo(f'add {step.target}')
    click.echo(f'\n{os.path.basename(file)} declares {len(report.added)} name(s):')
    for name in report.added:
        click.echo(f'  {name}')
    click.echo(f'\n{len(report.new_violations)} new violation(s) of the model')
    for violation in report.new_violations:
        click.echo(f'  {violation}')
    click.echo(f'\n{len(report.errors)} error(s) from check')
    for error in report.errors:
        click.echo(f'  {error}')
    if dry_run:
        click.echo('\ndry run: nothing was written', err=True)
    sys.exit(1 if report.errors else 0)

#!/usr/bin/env python3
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
"""NOTICE and THIRD-PARTY-LICENSES.md of an image built from another project's jars (#1527).

Scorpio's image holds the jars of its Quarkus application. Apache-2.0 section 4(d) asks that the NOTICE
texts of such jars travel with them; and the image lists what it holds. Both are written at build time
from the jars themselves:

- NOTICE: the project's own notice, then every META-INF/NOTICE* text of the jars, each once, headed by
  the jars that carry it;
- THIRD-PARTY-LICENSES.md: every jar with its Maven coordinates, version and the licenses its own pom
  declares, the data an SBOM reads from a jar as well.
"""

import os
import re
import zipfile
from xml.etree import ElementTree

NOTICE_NAME = re.compile(r'(?i)^META-INF/NOTICE(\.txt|\.md)?$')
POM_PROPERTIES = re.compile(r'^META-INF/maven/[^/]+/[^/]+/pom\.properties$')


def jars(app):
    """Every jar under the application's directory, by path."""
    found = []
    for here, dirs, files in os.walk(app):
        dirs.sort()
        found += [os.path.join(here, f) for f in sorted(files) if f.endswith('.jar')]
    return found


def _licenses(pom):
    """The license names a pom declares."""
    try:
        root = ElementTree.fromstring(pom)
    except ElementTree.ParseError:
        return []
    local = lambda element: element.tag.split('}')[-1]  # noqa: E731
    names = [child.text.strip() for element in root.iter() if local(element) == 'license'
             for child in element if local(child) == 'name' and child.text and child.text.strip()]
    return list(dict.fromkeys(names))


def read(jar):
    """(notice texts, [(group, artifact, version, licenses)]) of one jar."""
    notices, packages = [], []
    with zipfile.ZipFile(jar) as archive:
        names = archive.namelist()
        for name in names:
            if NOTICE_NAME.match(name):
                text = archive.read(name).decode('utf-8', 'replace').replace('\r\n', '\n').strip()
                if text:
                    notices.append(text)
            if POM_PROPERTIES.match(name):
                props = dict(line.split('=', 1) for line in archive.read(name).decode('utf-8', 'replace').splitlines()
                             if '=' in line and not line.startswith('#'))
                pom = name[:-len('pom.properties')] + 'pom.xml'
                declared = _licenses(archive.read(pom)) if pom in names else []
                packages.append((props.get('groupId', '').strip(), props.get('artifactId', '').strip(),
                                 props.get('version', '').strip(), declared))
    return notices, packages


def write(app, out, project, source, revision, license_name):
    """Write NOTICE and THIRD-PARTY-LICENSES.md for the jars under `app` into `out`; the number of jars."""
    found = jars(app)
    if not found:
        raise SystemExit(f'error: no jars under {app}: build the application first')
    by_text, rows = {}, []
    for jar in found:
        rel = os.path.relpath(jar, app)
        notices, packages = read(jar)
        for text in notices:
            by_text.setdefault(text, []).append(os.path.basename(jar))
        if packages:
            rows += [(f'{g}:{a}', v, ', '.join(lic) or 'not declared in the jar', rel) for g, a, v, lic in packages]
        else:
            rows.append((os.path.basename(jar)[:-4], '', 'not declared in the jar (no Maven metadata)', rel))
    with open(os.path.join(out, 'NOTICE'), 'w', encoding='utf-8') as handle:
        handle.write(f'{project}\n\nThis image is built by IndustryFusion DigitalTwin from {source} at {revision}.\n'
                     f'The project is under the {license_name} license, in LICENSE in this directory.\n\n'
                     'The jars of this image carry the notices below. Each notice is given once, after the jars '
                     'that carry it.\n')
        for text, carriers in by_text.items():
            handle.write(f'\n----------------------------------------------------------------------\n'
                         f'{", ".join(sorted(set(carriers)))}\n\n{text}\n')
    with open(os.path.join(out, 'THIRD-PARTY-LICENSES.md'), 'w', encoding='utf-8') as handle:
        handle.write(f'# Third-party software in this image\n\n{project}, built from {source} at {revision}, holds '
                     'the jars below. The licenses are those each jar\'s own Maven metadata declares; the texts are '
                     'in the jars and in NOTICE.\n\n| Package | Version | License | Jar |\n|---|---|---|---|\n')
        for name, version, declared, rel in sorted(rows):
            handle.write(f'| {name} | {version} | {declared} | {rel} |\n')
    return len(found)

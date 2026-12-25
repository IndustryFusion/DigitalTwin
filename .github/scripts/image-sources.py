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
#

"""The source code the published images owe (#1527, point 4), list mode.

  image-sources.py list --sbom <image>=<SPDX JSON>... --out <list.json> [--release]
                        [--licenses-from <list.json of a run before>]

For every package of an image, of the base system or of an application, it
decides whether its license asks for the source: a license of the GPL, LGPL,
AGPL, MPL, EPL, CDDL, EUPL, OSL or CC-BY-SA family, or one that is unknown.
For each that does, it finds the exact source at its distributor and writes
it into the list, with the license and where it was read.

The license comes from the SBOM; else from deps.dev; else, when deps.dev
knows only a license without a standard name, from the package's own
declaration at its registry (a Maven POM's <licenses>, a PyPI package's
license fields); else from images/sources/table.json, whose entries name
their evidence and the versions they hold for. A package the table names
only in another version stops a release. Only package names and versions from the SBOMs are sent there. An
answer of deps.dev is kept in the list, and --licenses-from takes them from a
list before, so that a release doesn't depend on deps.dev answering. A
deps.dev that doesn't answer is reported as such, never as "no license".

A Maven package under the GPL or LGPL with no other license to choose needs
its complete source (#1658): besides the sources jar, the upstream project's
tag at that version and the .pom, named in the table's "complete"; one with
only its sources jar stops a release. The table's "licenses" correct what an
SBOM reads wrong, e.g. a package offered under several licenses whose pom
lists them, which the SBOM joins with AND; each names its evidence.

With --release every package that needs its source and has none found, or
whose license can't be told, ends the run with an error that names it.
Standard library only.
"""
import argparse
import concurrent.futures
import gzip
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
TABLE = os.environ.get('SOURCES_TABLE', os.path.join(ROOT, 'images', 'sources', 'table.json'))
COPYLEFT = re.compile(r'GPL|MPL|EPL|CDDL|EUPL|OSL|CC-BY-SA|General Public|Mozilla Public|Eclipse Public|Common Development|European Union Public|Open Software License|ShareAlike', re.I)
UNKNOWN = {'', 'NOASSERTION', 'NONE', 'UNKNOWN', 'non-standard'}
# the distributors; an environment variable points one at a stand-in
DEPS_DEV = os.environ.get('DEPS_DEV', 'https://api.deps.dev')
SNAPSHOT = os.environ.get('SNAPSHOT_DEBIAN', 'https://snapshot.debian.org')
LAUNCHPAD = os.environ.get('LAUNCHPAD', 'https://api.launchpad.net')
UBI = os.environ.get('UBI_SOURCES', 'https://cdn-ubi.redhat.com/content/public/ubi/dist')
MAVEN = os.environ.get('MAVEN_CENTRAL', 'https://repo1.maven.org/maven2')
NPM = os.environ.get('NPM_REGISTRY', 'https://registry.npmjs.org')
PYPI = os.environ.get('PYPI', 'https://pypi.org')
GOPROXY = os.environ.get('GOPROXY_URL', 'https://proxy.golang.org')
SYSTEMS = {'maven': 'maven', 'npm': 'npm', 'pypi': 'pypi', 'golang': 'go'}


class Unavailable(Exception):
    """A distributor or deps.dev didn't answer"""


def fetch(url, method='GET'):
    """The body, or None for 404; Unavailable after retries"""
    for attempt in range(4):
        try:
            request = urllib.request.Request(url, method=method, headers={'User-Agent': 'image-sources'})
            with urllib.request.urlopen(request, timeout=60) as answer:
                return answer.read()
        except urllib.error.HTTPError as error:
            if error.code in (404, 410):
                return None
            if error.code < 500 and error.code != 429:
                raise Unavailable(f'{url}: {error.code}') from error
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(2 ** attempt)
    raise Unavailable(url)


def packages(name, sbom):
    """(kind, key, version, license, image) for every package with a purl"""
    for package in sbom.get('packages', []):
        purl = next((r['referenceLocator'] for r in package.get('externalRefs') or []
                     if r.get('referenceType') == 'purl'), None)
        if not purl:
            continue
        match = re.match(r'pkg:([a-z]+)/(.+?)@([^?#]+)(?:\?([^#]*))?', purl)
        if not match:
            continue
        kind, path, version, query = match[1], urllib.parse.unquote(match[2]), urllib.parse.unquote(match[3]), match[4] or ''
        qualifiers = dict(urllib.parse.parse_qsl(query))
        license_ = package.get('licenseDeclared') or package.get('licenseConcluded') or ''
        if kind in ('deb', 'rpm', 'apk'):
            distro, _, binary = path.partition('/')
            upstream = qualifiers.get('upstream', '')
            if kind == 'rpm':
                source = upstream or f'{binary}-{version}.src.rpm'
                yield 'rpm', (distro, source), source, license_, name
            else:
                source, _, source_version = upstream.partition('@')
                source_version = source_version or version
                if kind == 'deb':
                    source_version = re.sub(r'\+b\d+$', '', source_version)
                yield kind, (distro, source or binary), source_version, license_, name
        elif kind in SYSTEMS:
            yield kind, path, version, license_, name
        elif kind == 'generic' and path.endswith('/openjdk'):
            yield 'jdk', qualifiers.get('repository_url', ''), version, license_, name


def table_entry(table, kind, key, version):
    """The entry for the package, or ('outside', entry) when only its version is outside"""
    for entry in table:
        if entry['type'] == kind and re.fullmatch(entry['name'], key):
            if re.fullmatch(entry['versions'], version):
                return entry
            return ('outside', entry)
    return None


def deps_dev(kind, name, version):
    """The licenses deps.dev knows, [] when it knows none; Unavailable when it doesn't answer"""
    system = SYSTEMS[kind]
    if kind == 'maven':
        name = name.replace('/', ':', 1)
    url = f'{DEPS_DEV}/v3/systems/{system}/packages/{urllib.parse.quote(name, safe="")}/versions/{urllib.parse.quote(version, safe="")}'
    body = fetch(url)
    return json.loads(body).get('licenses', []) if body else []


def declared(kind, name, version):
    """The licenses the package declares at its registry, [] when it declares none"""
    if kind == 'maven':
        group, _, artifact = name.partition('/')
        body = fetch(f'{MAVEN}/{group.replace(".", "/")}/{artifact}/{version}/{artifact}-{version}.pom')
        if not body:
            return []
        block = re.search(r'<licenses>(.*?)</licenses>', body.decode('utf-8', 'replace'), re.S)
        return [n.strip() for n in re.findall(r'<name>(.*?)</name>', block[1], re.S)] if block else []
    if kind == 'pypi':
        body = fetch(f'{PYPI}/pypi/{urllib.parse.quote(name)}/{urllib.parse.quote(version)}/json')
        if not body:
            return []
        info = json.loads(body).get('info', {})
        found = [info.get('license_expression') or '']
        found += [c.split('::')[-1].strip() for c in info.get('classifiers') or [] if c.startswith('License ::')]
        if not any(found) and info.get('license') and len(info['license']) < 200:
            found.append(info['license'])
        return [f for f in found if f]
    return []


class Sources:
    """Where the exact source of a package is"""

    def __init__(self):
        self.ubi = None
        self.ubi_repositories = []

    def ubi_index(self):
        if self.ubi is None:
            self.ubi = {}
            for release in ('8', '9'):
                for repo in ('baseos', 'appstream', 'codeready-builder'):
                    base = f'{UBI}/ubi{release}/{release}/x86_64/{repo}/source/SRPMS/'
                    index = fetch(base + 'repodata/repomd.xml')
                    if index is None:
                        continue
                    self.ubi_repositories.append(base)
                    primary = re.search(r'<data type="primary">.*?href="([^"]+)"', index.decode(), re.S)[1]
                    raw = fetch(base + primary)
                    if primary.endswith('.gz'):
                        text = gzip.decompress(raw).decode()
                    elif primary.endswith('.zst'):
                        text = subprocess.run(['zstd', '-dc'], input=raw, capture_output=True, check=True).stdout.decode()
                    else:
                        text = subprocess.run(['xz', '-dc'], input=raw, capture_output=True, check=True).stdout.decode()
                    for package in re.findall(r'<package type="rpm">.*?</package>', text, re.S):
                        checksum = re.search(r'<checksum type="sha256"[^>]*>([0-9a-f]+)</checksum>', package)
                        href = re.search(r'<location href="([^"]+)"', package)[1]
                        self.ubi.setdefault(href.rsplit('/', 1)[-1], (base + href, checksum[1] if checksum else ''))
        return self.ubi

    def find(self, kind, key, version):
        """[{url, name, sha...}] of the exact source, [] when none is found"""
        if kind == 'deb':
            distro, source = key
            if distro == 'debian':
                body = fetch(f'{SNAPSHOT}/mr/package/{urllib.parse.quote(source)}/{urllib.parse.quote(version)}/srcfiles?fileinfo=1')
                if not body:
                    return []
                info = json.loads(body)
                return [{'name': files[0]['name'], 'url': f'{SNAPSHOT}/file/{sha1}', 'sha1': sha1}
                        for sha1, files in info.get('fileinfo', {}).items()]
            if distro == 'ubuntu':
                body = fetch(f'{LAUNCHPAD}/1.0/ubuntu/+archive/primary?ws.op=getPublishedSources&exact_match=true'
                             f'&source_name={urllib.parse.quote(source)}&version={urllib.parse.quote(version)}')
                entries = json.loads(body).get('entries', []) if body else []
                if not entries:
                    return []
                urls = json.loads(fetch(entries[0]['self_link'] + '?ws.op=sourceFileUrls') or b'[]')
                return [{'name': url.rsplit('/', 1)[-1], 'url': url} for url in urls]
            return []
        if kind == 'rpm':
            found = self.ubi_index().get(version)
            if found:
                return [{'name': version, 'url': found[0], 'sha256': found[1]}]
            # the index names the newest version only, the files before it stay where they were
            for base in self.ubi_repositories:
                url = f'{base}Packages/{version[0].lower()}/{urllib.parse.quote(version)}'
                if fetch(url, 'HEAD') is not None:
                    return [{'name': version, 'url': url}]
            return []
        if kind == 'maven':
            group, _, artifact = key.partition('/')
            url = f'{MAVEN}/{group.replace(".", "/")}/{artifact}/{version}/{artifact}-{version}-sources.jar'
            return [{'name': url.rsplit('/', 1)[-1], 'url': url}] if fetch(url, 'HEAD') is not None else []
        if kind == 'npm':
            body = fetch(f'{NPM}/{key.replace("/", "%2f")}/{urllib.parse.quote(version)}')
            dist = json.loads(body).get('dist', {}) if body else {}
            return [{'name': dist['tarball'].rsplit('/', 1)[-1], 'url': dist['tarball'], 'sha512': dist.get('integrity', '')}] if dist.get('tarball') else []
        if kind == 'pypi':
            body = fetch(f'{PYPI}/pypi/{urllib.parse.quote(key)}/{urllib.parse.quote(version)}/json')
            files = [u for u in json.loads(body).get('urls', []) if u.get('packagetype') == 'sdist'] if body else []
            return [{'name': f['filename'], 'url': f['url'], 'sha256': f['digests']['sha256']} for f in files]
        if kind == 'golang':
            escaped = re.sub(r'[A-Z]', lambda m: '!' + m[0].lower(), key)
            url = f'{GOPROXY}/{escaped}/@v/{version}.zip'
            return [{'name': f'{key.rsplit("/", 1)[-1]}-{version}.zip', 'url': url}] if fetch(url, 'HEAD') is not None else []
        return []


def decide(entry_licenses):
    licenses = [l for l in entry_licenses if l not in UNKNOWN]
    if not licenses:
        return 'unknown'
    return 'needs source' if any(COPYLEFT.search(l) for l in licenses) else 'no source needed'


GPL_FAMILY = re.compile(r'(?<![A-Za-z])(A|L)?GPL|General Public', re.I)


def alternatives(license_):
    """The licenses one may choose from in an expression: its parts joined by OR"""
    return [part.strip(' ()') for part in re.split(r'\s+OR\s+', license_)]


def gpl_only(licenses):
    """Whether every license one may choose is of the GPL family (GPL, LGPL, AGPL): the complete source is owed"""
    choices = [a for license_ in licenses if license_ not in UNKNOWN for a in alternatives(license_)]
    return bool(choices) and all(GPL_FAMILY.search(choice) for choice in choices)


def build_list(sboms, table, earlier, corrections=()):
    found = {}
    for name, path in sboms:
        sbom = json.load(open(path, encoding='utf-8'))
        for kind, key, version, license_, image in packages(name, sbom):
            item = found.setdefault((kind, json.dumps(key), version), {'type': kind, 'key': key, 'version': version,
                                                                        'images': [], 'licenses': [], 'from': ''})
            if image not in item['images']:
                item['images'].append(image)
            if license_ and license_ not in UNKNOWN and license_ not in item['licenses']:
                item['licenses'].append(license_)
                item['from'] = 'sbom'
    sources = Sources()

    def resolve(item):
        kind, key, version = item['type'], item['key'], item['version']
        name = key if isinstance(key, str) else key[1]
        if kind == 'jdk':
            # the Classpath Exception does not take the JDK's source obligation away
            # Adoptium's own source archive of the release, which its binaries are built from (#1658)
            match = re.search(r'adoptium/jdk(\d+)u', key)
            plain = re.sub(r'-LTS$', '', version)
            tag = 'jdk-' + plain
            archive = f'OpenJDK{match[1]}U-jdk-sources_{plain.replace("+", "_")}.tar.gz' if match else ''
            item.update(licenses=['GPL-2.0-only WITH Classpath-exception-2.0'], **{'from': 'image release file'})
            item['sources'] = [{'name': archive, 'url': f'https://github.com/adoptium/temurin{match[1]}-binaries/releases/download/'
                                f'{urllib.parse.quote(tag)}/{archive}'}] if match else []
        elif not item['licenses'] and kind in SYSTEMS:
            remembered = earlier.get((kind, name, version))
            if remembered:
                item.update(licenses=remembered, **{'from': 'kept from an earlier list (deps.dev or the registry)'})
            else:
                try:
                    licenses = deps_dev(kind, name, version)
                    if licenses:
                        item.update(licenses=licenses, **{'from': 'deps.dev'})
                    if not [l for l in item['licenses'] if l not in UNKNOWN]:
                        licenses = declared(kind, name, version)
                        if licenses:
                            item.update(licenses=licenses, **{'from': 'declared by the package at its registry'})
                except Unavailable as error:
                    item['problem'] = f'deps.dev or the registry did not answer: {error}'
            # the table names what no registry does
            if not item.get('problem') and not [l for l in item['licenses'] if l not in UNKNOWN]:
                entry = table_entry(table, kind, name, version)
                if isinstance(entry, tuple):
                    item['problem'] = f'version outside the table entry {entry[1]["name"]} ({entry[1]["versions"]})'
                elif entry:
                    item.update(licenses=[entry['license']], **{'from': f'table: {entry["evidence"]}'})
                    artifact = name.rsplit('/', 1)[-1]
                    if entry.get('source'):
                        url = entry['source'].format(version=version, artifact=artifact)
                        item['sources'] = [{'name': url.rsplit('/', 1)[-1], 'url': url}]
                    elif entry.get('covered_by'):
                        item['covered_by'] = entry['covered_by']
                        item['sources'] = []
        correction = table_entry(corrections, kind, name, version)
        if isinstance(correction, tuple):
            item['problem'] = item.get('problem') or \
                f'version outside the licenses entry {correction[1]["name"]} ({correction[1]["versions"]})'
        elif correction:
            item.update(licenses=[correction['license']], **{'from': f'table, corrected: {correction["evidence"]}'})
        item['decision'] = 'unknown' if item.get('problem') else decide(item['licenses'])
        if item['decision'] != 'no source needed' and 'sources' not in item:
            try:
                item['sources'] = sources.find(kind, key, version)
            except Unavailable as error:
                item['problem'] = item.get('problem') or f'distributor did not answer: {error}'
                item['sources'] = []
        return item

    if any(i['type'] == 'rpm' for i in found.values()):
        sources.ubi_index()
    with concurrent.futures.ThreadPoolExecutor(12) as pool:
        items = list(pool.map(resolve, found.values()))
    return sorted(items, key=lambda i: (i['type'], json.dumps(i['key']), i['version']))


def covered(items):
    """An item covered by another one of the same image needs that one's source found"""
    by_image = {}
    for item in items:
        name = item['key'] if isinstance(item['key'], str) else item['key'][1]
        for image in item['images']:
            by_image.setdefault(image, []).append((f'{item["type"]}:{name}', item))
    for item in items:
        if not item.get('covered_by'):
            continue
        missing = []
        for image in item['images']:
            hits = [other for label, other in by_image.get(image, [])
                    if other is not item and re.match(item['covered_by'], label) and other.get('sources')]
            if hits:
                item.setdefault('covered', []).append(f'{image}: {hits[0]["type"]} {hits[0]["key"] if isinstance(hits[0]["key"], str) else hits[0]["key"][1]} {hits[0]["version"]}')
            else:
                missing.append(image)
        if missing:
            item['problem'] = f'not covered in {", ".join(missing)}: no package matching {item["covered_by"]} with its source'


def bundled(items, bundles):
    """The parts a package bundles under licenses of their own, as packages of their own.

    A wheel can carry a Fortran runtime, a jar the classes of an API: no SBOM names them, but they ship.
    Each entry of the table's "bundles" names the package and the versions it holds for, and each part
    its version, license, evidence and source; {version} in them is the package's version, for a part
    whose source is the package's own. A package can have several entries, for different versions; one
    in a version outside all of them is a problem."""
    parts = {}
    for item in list(items):
        name = item['key'] if isinstance(item['key'], str) else item['key'][1]
        entries = [e for e in bundles if e['type'] == item['type'] and re.fullmatch(e['name'], name)]
        fitting = [e for e in entries if re.fullmatch(e['versions'], item['version'])]
        if entries and not fitting:
            item['problem'] = 'version outside the bundles entry ' + ', '.join(f'{e["name"]} ({e["versions"]})' for e in entries)
        for entry in fitting:
            for part in entry['parts']:
                part = {k: v.replace('{version}', item['version']) for k, v in part.items()}
                found = parts.get((part['name'], part['version']))
                if found is None:
                    found = parts[(part['name'], part['version'])] = {
                        'type': 'bundled', 'key': part['name'], 'version': part['version'], 'images': [],
                        'licenses': [part['license']], 'from': f'table: {part["evidence"]}',
                        'bundled_in': [], 'sources': ([{'name': part['source'].rsplit('/', 1)[-1],
                                                        'url': part['source']}] if part.get('source') else [])}
                    found['decision'] = decide(found['licenses'])
                    items.append(found)
                host = f'{item["type"]} {name} {item["version"]}'
                if host not in found['bundled_in']:
                    found['bundled_in'].append(host)
                found['images'] += [image for image in item['images'] if image not in found['images']]


def complete(items, entries):
    """A Maven package whose every license to choose is of the GPL family owes its complete source: the upstream
    project's tag at that version and the .pom, besides the sources jar. Each entry of the table's "complete" names
    the package, the versions and the upstream archive ({version}), and the .pom where the SBOM's group is wrong;
    one without an entry is a problem."""
    for item in items:
        if item['type'] != 'maven' or item.get('covered_by') or item['decision'] == 'no source needed' \
                or not gpl_only(item['licenses']):
            continue
        group, _, artifact = item['key'].partition('/')
        entry = table_entry(entries, 'maven', item['key'], item['version'])
        if isinstance(entry, tuple):
            item['problem'] = item.get('problem') or f'version outside the complete entry {entry[1]["name"]} ({entry[1]["versions"]})'
        elif not entry:
            item['problem'] = item.get('problem') or ('under the GPL or LGPL only, and only its sources jar is known: '
                                                      'the upstream tag and the .pom belong in the table\'s "complete"')
        else:
            upstream = entry['upstream'].format(version=item['version'])
            # where the SBOM names the group wrongly, the entry names the .pom itself
            pom = entry['pom'].format(version=item['version']) if entry.get('pom') else \
                f'{MAVEN}/{group.replace(".", "/")}/{artifact}/{item["version"]}/{artifact}-{item["version"]}.pom'
            item['sources'] = list(item.get('sources') or []) + [{'name': pom.rsplit('/', 1)[-1], 'url': pom},
                                                                 {'name': upstream.rsplit('/', 1)[-1], 'url': upstream}]
            item['complete'] = entry['evidence']


def excepted(items, exceptions):
    """A reviewed exception in the table, with its reason, turns a problem into a note"""
    for item in items:
        name = item['key'] if isinstance(item['key'], str) else '/'.join(item['key'])
        for entry in exceptions:
            if not entry.get('reason', '').strip():
                raise SystemExit(f'an exception without a reason: {entry}')
            if entry['type'] == item['type'] and re.fullmatch(entry['name'], name) \
                    and re.fullmatch(entry['versions'], item['version']):
                item['exception'] = entry['reason']


def problems(items):
    bad = []
    for item in items:
        if item.get('covered') and not item.get('problem') or item.get('exception'):
            continue
        name = item['key'] if isinstance(item['key'], str) else '/'.join(item['key'])
        where = f'{item["type"]} {name} {item["version"]} ({", ".join(item["images"])})'
        if item.get('problem'):
            bad.append(f'{where}: {item["problem"]}')
        elif item['decision'] != 'no source needed' and not item.get('sources'):
            bad.append(f'{where}: {item["decision"]}, and no source of this exact version found')
    return bad


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('command', choices=['list'])
    parser.add_argument('--sbom', action='append', required=True, help='<image>=<SPDX JSON>')
    parser.add_argument('--out', required=True)
    parser.add_argument('--release', action='store_true', help='fail on every package whose source is missing')
    parser.add_argument('--licenses-from', help='a list before, whose deps.dev answers are used')
    args = parser.parse_args()
    reviewed = json.load(open(TABLE, encoding='utf-8'))
    table = reviewed['entries']
    earlier = {}
    if args.licenses_from:
        for item in json.load(open(args.licenses_from, encoding='utf-8'))['packages']:
            if item.get('from', '').startswith(('deps.dev', 'declared')) and isinstance(item['key'], str):
                earlier[(item['type'], item['key'], item['version'])] = item['licenses']
    items = build_list([s.split('=', 1) for s in args.sbom], table, earlier, reviewed.get('licenses', []))
    bundled(items, reviewed.get('bundles', []))
    covered(items)
    complete(items, reviewed.get('complete', []))
    excepted(items, reviewed.get('exceptions', []))
    bad = problems(items)
    needed = [i for i in items if i['decision'] != 'no source needed']
    with open(args.out, 'w', encoding='utf-8') as out:
        json.dump({'packages': items, 'problems': bad}, out, indent=1)
    print(f'{len(items)} packages, {len(needed)} need their source, {len(bad)} problems', file=sys.stderr)
    for line in bad:
        print(f'{"error" if args.release else "warning"}: {line}', file=sys.stderr)
    return 1 if bad and args.release else 0


if __name__ == '__main__':
    sys.exit(main())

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

"""The source image of a nightly or a release (#1527, point 4), collect mode.

  source-image.py --list <list.json> --to <registry>/<repository>:<tag>
                  [--earlier <tag>|newest-nightly] [--state <file>]
                  [--groups 88] [--plain-http]

Takes the list of image-sources.py, gets every source file it names, compares
it with the distributor's checksum and pushes one image with:

  /sources/index.json                          every package that needs its source
  /sources/<type>/<package>/<version>/<file>   its source

Docker refuses an image of more than about 127 layers, so the packages are
spread over a fixed number of groups, by a hash of their name, a layer each.
A group whose files are those of the image tagged --earlier is taken over: its
files are neither downloaded nor uploaded again.

--state names a file that keeps what was pushed: a run after a failed one
goes on from there. A distributor gets few requests at a time, is waited for
as long as it asks (Retry-After), and is given up after ten files it failed.

The tag is written last. A problem in the list, a file that can't be had or
one with another checksum ends the run with an error that names it, and no tag.

Credentials for the registry: REGISTRY_USERNAME and REGISTRY_PASSWORD.
Standard library only.
"""
import argparse
import base64
import concurrent.futures
import hashlib
import http.client
import io
import json
import os
import re
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

CHUNK = 1 << 20
MANIFEST = 'application/vnd.oci.image.manifest.v1+json'
CONFIG = 'application/vnd.oci.image.config.v1+json'
LAYER = 'application/vnd.oci.image.layer.v1.tar'
GROUP = 'org.industry-fusion.sources.group'
MAVEN = os.environ.get('MAVEN_CENTRAL', 'https://repo1.maven.org/maven2')
WAIT = float(os.environ.get('RETRY_WAIT', '2'))
LONGEST_WAIT = 120
# requests at a time; snapshot.debian.org and Launchpad serve most of the files and limit the rate
AT_A_TIME = {'snapshot.debian.org': 2, 'launchpad.net': 2}
GIVEN_UP = 10
NETWORK = (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException)


class Failed(Exception):
    """A source or the registry, with the reason"""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Host:
    """A distributor: how many requests it gets at a time, how many files it failed"""
    known, lock = {}, threading.Lock()

    def __init__(self, name):
        self.free, self.failed = threading.Semaphore(AT_A_TIME.get(name, 4)), 0

    @classmethod
    def of(cls, url):
        name = urllib.parse.urlsplit(url).hostname
        with cls.lock:
            if name not in cls.known:
                cls.known[name] = cls(name)
            return cls.known[name]


def asked(url, action):
    """retried(), within what the distributor of this URL gets at a time"""
    host = Host.of(url)
    with host.free:
        if host.failed >= GIVEN_UP:
            raise Failed(f'{url}: given up, its server failed {host.failed} files')
        try:
            return retried(url, action)
        except Failed:
            host.failed += 1
            raise


def retried(what, action):
    """action() again after a network error, 429 or 5xx"""
    error = None
    for attempt in range(7):
        wait = WAIT * 2 ** attempt
        try:
            return action()
        except urllib.error.HTTPError as caught:
            if caught.code < 500 and caught.code != 429:
                raise Failed(f'{what}: HTTP {caught.code}') from caught
            error = caught
            asks = (caught.headers or {}).get('Retry-After') or ''
            wait = max(wait, int(asks)) if asks.isdigit() else wait
        except NETWORK as caught:
            error = caught
        if attempt < 6:
            wait = min(wait, LONGEST_WAIT)
            print(f'again in {wait:g} s: {what}: {error}', file=sys.stderr, flush=True)
            time.sleep(wait)
    raise Failed(f'{what}: {error}')


class Registry:
    def __init__(self, reference, plain):
        host, _, rest = reference.partition('/')
        self.repository, _, self.tag = rest.rpartition(':')
        if not self.repository or not self.tag:
            raise SystemExit(f'not <registry>/<repository>:<tag>: {reference}')
        # Docker Hub's registry has another name than its images
        host = 'registry-1.docker.io' if host == 'docker.io' else host
        self.base = f'{"http" if plain else "https"}://{host}/v2/{self.repository}'
        self.token = None
        self.opener = urllib.request.build_opener(NoRedirect)

    def login(self, challenge):
        fields = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
        user, password = os.environ.get('REGISTRY_USERNAME'), os.environ.get('REGISTRY_PASSWORD')
        basic = {'Authorization': 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode()} if user else {}
        if not challenge.lower().startswith('bearer'):
            return basic.get('Authorization')
        query = urllib.parse.urlencode({'service': fields.get('service', ''),
                                        'scope': f'repository:{self.repository}:pull,push'})
        with urllib.request.urlopen(urllib.request.Request(f'{fields["realm"]}?{query}', headers=basic), timeout=60) as answer:
            body = json.load(answer)
        return 'Bearer ' + (body.get('token') or body['access_token'])

    def call(self, method, url, data=None, headers=None):
        """(status, headers, body); data is bytes or a function that opens the file"""
        def once():
            for attempt in (1, 2):
                body = data() if callable(data) else data
                request = urllib.request.Request(url, data=body, method=method, headers=dict(headers or {}))
                if self.token:
                    request.add_unredirected_header('Authorization', self.token)
                try:
                    with self.opener.open(request, timeout=900) as answer:
                        return answer.status, answer.headers, answer.read()
                except urllib.error.HTTPError as error:
                    # a token lasts for minutes only
                    if error.code == 401 and attempt == 1:
                        self.token = self.login(error.headers.get('WWW-Authenticate', ''))
                        continue
                    if error.code in (301, 302, 303, 307, 308, 404):
                        return error.code, error.headers, b''
                    raise
                finally:
                    if callable(data):
                        body.close()
            return None
        return retried(f'{method} {url.split("?")[0]}', once)

    def has(self, digest):
        # a redirect leads to the storage that holds it
        return self.call('HEAD', f'{self.base}/blobs/{digest}')[0] != 404

    def push(self, opened, digest, size):
        if self.has(digest):
            return
        status, headers, _ = self.call('POST', f'{self.base}/blobs/uploads/', b'')
        if status != 202:
            raise Failed(f'the registry takes no upload: HTTP {status}')
        url = urllib.parse.urljoin(self.base, headers['Location'])
        url += ('&' if '?' in url else '?') + 'digest=' + urllib.parse.quote(digest)
        status = self.call('PUT', url, opened, {'Content-Type': 'application/octet-stream', 'Content-Length': str(size)})[0]
        if status != 201:
            raise Failed(f'upload of {digest}: HTTP {status}')

    def blob(self, digest):
        status, headers, body = self.call('GET', f'{self.base}/blobs/{digest}')
        if status in (301, 302, 303, 307, 308):
            def once():
                with urllib.request.urlopen(headers['Location'], timeout=300) as answer:
                    return answer.read()
            body = retried(f'blob {digest}', once)
        if 'sha256:' + hashlib.sha256(body).hexdigest() != digest:
            raise Failed(f'blob {digest}: other content')
        return body

    def newest_nightly(self):
        """The newest tag nightly-<date> but this run's own, None when there is none"""
        url, tags = f'{self.base}/tags/list?n=1000', []
        while url:
            status, headers, body = self.call('GET', url)
            if status != 200:
                break
            tags += json.loads(body).get('tags') or []
            following = re.match(r'<([^>]+)>;\s*rel="?next"?', headers.get('Link') or '')
            url = urllib.parse.urljoin(url, following[1]) if following else None
        nightlies = [t for t in tags if re.fullmatch(r'nightly-\d{4}-\d\d-\d\d', t) and t != self.tag]
        return max(nightlies, default=None)

    def manifest(self, tag):
        status, _, body = self.call('GET', f'{self.base}/manifests/{tag}', headers={'Accept': MANIFEST})
        return json.loads(body) if status == 200 else None


def text(url):
    """A small file of a distributor, None when there is none"""
    def once():
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'source-image'}), timeout=60) as answer:
                return answer.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as error:
            if error.code in (404, 410):
                return None
            raise
    return asked(url, once)


def download(source, target):
    """Into target; {algorithm: hex digest}"""
    def once():
        sums = {name: hashlib.new(name) for name in ('sha1', 'sha256', 'sha512')}
        request = urllib.request.Request(source['url'], headers={'User-Agent': 'source-image'})
        with urllib.request.urlopen(request, timeout=300) as answer, open(target, 'wb') as out:
            size = 0
            while chunk := answer.read(CHUNK):
                out.write(chunk)
                size += len(chunk)
                for value in sums.values():
                    value.update(chunk)
            expected = answer.headers.get('Content-Length')
            if expected and int(expected) != size:
                raise ConnectionError(f'{size} of {expected} bytes')
        return {name: value.hexdigest() for name, value in sums.items()}
    return asked(source['url'], once)


def published(source):
    """(algorithm, hex digest) the distributor gives for this file, or None"""
    for name in ('sha256', 'sha1'):
        if re.fullmatch(r'[0-9a-f]+', source.get(name) or ''):
            return name, source[name]
    integrity = re.match(r'(sha\d+)-(\S+)', source.get('sha512') or '')
    if integrity:
        return integrity[1], base64.b64decode(integrity[2]).hex()
    if source['url'].startswith(MAVEN + '/'):
        found = re.match(r'[0-9a-f]{40}\b', text(source['url'] + '.sha1') or '')
        if found:
            return 'sha1', found[0]
    return None


def dsc_sums(content):
    """{file: sha256} from a Debian source control file"""
    block = re.search(r'^Checksums-Sha256:\s*\n((?: .*\n?)+)', content, re.M)
    return {line.split()[2]: line.split()[0] for line in block[1].splitlines() if len(line.split()) == 3} if block else {}


def name_of(package):
    """(name, version); a Red Hat source is listed by its file, gnutls-3.8.10-9.el9_8.src.rpm"""
    name = package['key'] if isinstance(package['key'], str) else package['key'][-1]
    file = re.fullmatch(r'(.+)-([^-]+-[^-]+)\.src\.rpm', name) if package['type'] == 'rpm' else None
    return (file[1], file[2]) if file else (name, package['version'])


def safe(part):
    """A path component that can't leave its directory"""
    part = re.sub(r'[^A-Za-z0-9._+~@-]', '_', part)
    return '_' + part if part.startswith('.') else part


def plan(packages, groups):
    """The packages with the path of every file, and the files of each group"""
    index, layers, placed, directories, paths = [], {}, {}, set(), set()
    for package in packages:
        if package['decision'] == 'no source needed':
            continue
        name, version = name_of(package)
        entry = {'package': name, 'type': package['type'], 'version': version, 'images': package['images'],
                 'licenses': package['licenses'], 'files': []}
        for key in ('covered', 'exception', 'bundled_in'):
            if package.get(key):
                entry[key] = package[key]
        number = int(hashlib.sha256(f'{package["type"]}:{name}'.encode()).hexdigest(), 16) % groups
        directory = '/'.join([safe(package['type']), *(safe(p) for p in name.split('/')), safe(version)])
        # Ubuntu takes packages of Debian over, version and all: the second one is beside the first
        if directory in directories:
            directory += '_' + safe('_'.join(package['key'][:-1]) if isinstance(package['key'], list) else 'other')
        directories.add(directory)
        for source in package.get('sources') or []:
            # two packages of one source file: it is in the image once
            if source['url'] not in placed:
                file = {'path': f'/sources/{directory}/{safe(source["name"])}', 'url': source['url']}
                # Docker refuses a layer that has a path twice, and only when somebody pulls it
                if file['path'] in paths:
                    raise Failed(f'{file["path"]} would be in the image twice, also from {source["url"]}')
                paths.add(file['path'])
                placed[source['url']] = file
                layers.setdefault(number, []).append((file, source))
            entry['files'].append(placed[source['url']])
        index.append(entry)
    return index, layers


def fingerprint(files):
    return hashlib.sha256(json.dumps(sorted([f['path'], f['url']] for f, _ in files)).encode()).hexdigest()


def add(tar, path, size, content):
    info = tarfile.TarInfo(path.lstrip('/'))
    info.size, info.mode = size, 0o644
    tar.addfile(info, content)


def build(files, work):
    """A layer of these files: the same files give the same bytes. (path, digest, size)"""
    with tempfile.TemporaryDirectory(dir=work) as directory:
        problems, sums = [], {}
        got = []
        for number, (file, source) in enumerate(sorted(files, key=lambda f: f[0]['path'])):
            target = os.path.join(directory, str(number))
            try:
                found = download(source, target)
                expected = published(source)
            except Failed as error:
                problems.append(f'{file["path"]}: {error}')
                continue
            if source['name'].endswith('.dsc'):
                folder = file['path'].rpartition('/')[0]
                with open(target, encoding='utf-8', errors='replace') as content:
                    sums.update({f'{folder}/{safe(n)}': s for n, s in dsc_sums(content.read()).items()})
            got.append((file, target, found, expected))
        for file, _, found, expected in got:
            expected = expected or (('sha256', sums[file['path']]) if file['path'] in sums else None)
            if expected and found[expected[0]] != expected[1]:
                problems.append(f'{file["path"]}: {expected[0]} is {found[expected[0]]}, the distributor says {expected[1]}')
            file['sha256'] = found['sha256']
            file['checked'] = f'{expected[0]} of the distributor' if expected else 'the distributor gives no checksum'
        if problems:
            raise Failed('\n'.join(problems))
        handle, path = tempfile.mkstemp(dir=work)
        with os.fdopen(handle, 'wb') as out, tarfile.open(fileobj=out, mode='w', format=tarfile.PAX_FORMAT) as tar:
            for file, target, _, _ in got:
                with open(target, 'rb') as content:
                    add(tar, file['path'], os.path.getsize(target), content)
        value = hashlib.sha256()
        with open(path, 'rb') as content:
            while chunk := content.read(CHUNK):
                value.update(chunk)
        return path, 'sha256:' + value.hexdigest(), os.path.getsize(path)


def layers_before(registry, tag):
    """What the image of that tag holds: its layers by fingerprint, its files by path"""
    manifest = registry.manifest(tag) if tag else None
    if not manifest:
        return {}, {}
    known = {layer['annotations'][GROUP]: layer for layer in manifest['layers'] if GROUP in layer.get('annotations', {})}
    last = registry.blob(manifest['layers'][-1]['digest'])
    with tarfile.open(fileobj=io.BytesIO(last)) as tar:
        index = json.load(tar.extractfile('sources/index.json'))
    return known, {file['path']: file for package in index['packages'] for file in package['files']}


class State:
    """The groups pushed so far: {fingerprint: {layer, files}}, in a file when one is named"""

    def __init__(self, path):
        self.path, self.groups, self.lock = path, {}, threading.Lock()
        if path and os.path.exists(path):
            with open(path, encoding='utf-8') as content:
                self.groups = json.load(content)

    def keep(self, mark, layer, files):
        with self.lock:
            self.groups[mark] = {'layer': layer, 'files': [{k: f[k] for k in ('path', 'sha256', 'checked')} for f, _ in files]}
            if self.path:
                with open(self.path + '.new', 'w', encoding='utf-8') as out:
                    json.dump(self.groups, out)
                os.replace(self.path + '.new', self.path)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--list', required=True, help='what image-sources.py list wrote')
    parser.add_argument('--to', required=True, help='<registry>/<repository>:<tag>')
    parser.add_argument('--earlier', help='a tag there whose unchanged groups are taken over, or newest-nightly')
    parser.add_argument('--state', help='a file that keeps what was pushed, for a run after a failed one')
    parser.add_argument('--groups', type=int, default=88)
    parser.add_argument('--plain-http', action='store_true')
    args = parser.parse_args()
    if not 0 < args.groups <= 100:
        raise SystemExit('--groups: 1 to 100, Docker refuses images of more than about 127 layers')
    with open(args.list, encoding='utf-8') as content:
        listed = json.load(content)
    if listed['problems']:
        print('\n'.join(f'error: {p}' for p in listed['problems']), file=sys.stderr)
        return 1
    registry = Registry(args.to, args.plain_http)
    index, groups = plan(listed['packages'], args.groups)
    earlier = registry.newest_nightly() if args.earlier == 'newest-nightly' else args.earlier
    known, files_before = layers_before(registry, earlier)
    state = State(args.state)
    for mark, group in state.groups.items():
        known.setdefault(mark, group['layer'])
        files_before.update({f['path']: f for f in group['files'] if f['path'] not in files_before})
    taken, begun = 0, time.monotonic()

    def layer(number, work):
        files = groups[number]
        mark = fingerprint(files)
        before = known.get(mark)
        if before and all(f['path'] in files_before for f, _ in files) and registry.has(before['digest']):
            for file, _ in files:
                file.update({k: files_before[file['path']][k] for k in ('sha256', 'checked')})
            return before, True
        path, digest, size = build(files, work)
        registry.push(lambda: open(path, 'rb'), digest, size)
        os.remove(path)
        made = {'mediaType': LAYER, 'digest': digest, 'size': size, 'annotations': {GROUP: mark}}
        state.keep(mark, made, files)
        print(f'{time.monotonic() - begun:6.0f} s  group {number}: {len(files)} files, {size >> 20} MiB', file=sys.stderr, flush=True)
        return made, False

    layers, bad = [], []
    with tempfile.TemporaryDirectory() as work, concurrent.futures.ThreadPoolExecutor(8) as pool:
        running = [pool.submit(layer, number, work) for number in sorted(groups)]
        for future in running:
            try:
                made, same = future.result()
                layers.append(made)
                taken += same
            except Failed as error:
                bad += str(error).split('\n')
    if bad:
        print('\n'.join(f'error: {b}' for b in bad), file=sys.stderr)
        print(f'{len(bad)} errors, {args.to} is not written', file=sys.stderr)
        return 1

    body = json.dumps({'packages': index}, indent=1, sort_keys=True).encode()
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode='w', format=tarfile.PAX_FORMAT) as tar:
        add(tar, 'sources/index.json', len(body), io.BytesIO(body))
    last = packed.getvalue()
    digest = 'sha256:' + hashlib.sha256(last).hexdigest()
    registry.push(lambda: io.BytesIO(last), digest, len(last))
    layers.append({'mediaType': LAYER, 'digest': digest, 'size': len(last)})
    # the layers are not compressed (sources are): their digests are those of their content
    config = json.dumps({'architecture': 'amd64', 'os': 'linux', 'config': {'Labels': {
        'org.opencontainers.image.title': 'Source code of the IndustryFusion DigitalTwin images',
        'org.opencontainers.image.source': 'https://github.com/IndustryFusion/DigitalTwin',
        'org.opencontainers.image.version': registry.tag}},
        'rootfs': {'type': 'layers', 'diff_ids': [l['digest'] for l in layers]}}, sort_keys=True).encode()
    digest = 'sha256:' + hashlib.sha256(config).hexdigest()
    registry.push(lambda: io.BytesIO(config), digest, len(config))
    manifest = json.dumps({'schemaVersion': 2, 'mediaType': MANIFEST,
                           'config': {'mediaType': CONFIG, 'digest': digest, 'size': len(config)}, 'layers': layers}).encode()
    status = registry.call('PUT', f'{registry.base}/manifests/{registry.tag}', manifest, {'Content-Type': MANIFEST})[0]
    if status != 201:
        raise Failed(f'the registry takes no manifest: HTTP {status}')
    count = sum(len(g) for g in groups.values())
    print(f'{args.to}: {len(index)} packages, {count} files, {len(layers)} layers ({taken} taken over), '
          f'{sum(l["size"] for l in layers) >> 20} MiB', file=sys.stderr)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Failed as failure:
        sys.exit(f'error: {failure}')

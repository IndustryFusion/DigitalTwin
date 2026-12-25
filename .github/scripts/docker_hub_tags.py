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
"""Lists the tags of our nine Docker Hub repositories, and of the one with their
source images, that go (#1527).

  docker_hub_tags.py list [--today YYYY-MM-DD] [--from <file of recorded pages>]
  docker_hub_tags.py delete --list <the file list wrote> [--nightlies-only | --others]
  docker_hub_tags.py delete-latest [--dry-run]


Kept are the nightlies (nightly-YYYY-MM-DD) of the last 30 days, the releases
from OLDEST_RELEASE on, candidates (v1.0.0-rc1) and tags with a suffix
(v0.10-latest) included, `latest` (the newest release) and `nightly` (the
newest nightly); the maintainers decided it on 2026-12-18, `nightly` Marcel
on 2026-12-22. Every other nightly and release goes. A release is a tag of this git repository (vX...), or one with a
suffix; RELEASES, a file with one per line, lists them, else git ls-remote of
the repository. Every other tag is marked other: it goes too, but only
`delete --others` deletes it. Every other tag stays, with its reason. Prints
tab-separated lines: repository, tag, go|keep, reason; and a summary on stderr.
`list` only reads. `delete` deletes the tags marked go in a list that `list`
wrote in an earlier run, after a person has seen it, and nothing else: no
other repository, no tag the list keeps, and no tag that would stay if judged
again today. With --nightlies-only it deletes no release (the weekly run). It needs DOCKER_USERNAME and DOCKER_PASSWORD (a token of an
account that may delete in the namespace) and prints what it deleted.
"""
import argparse
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

NAMESPACE = 'ibn40'
HUB = os.environ.get('DOCKER_HUB_API', 'https://hub.docker.com')
REPOSITORIES = ('flink-sql-gateway', 'flink-services-operator', 'debezium-postgresql-connector', 'kafka-bridge',
                'keycloak', 'flink-operator', 'fuseki', 'kms-deployer', 'scorpio-all-in-one-runner',
                # last: an image's sources are there as long as the image
                'digitaltwin-sources')
# exists from the first source image on
SOURCES = REPOSITORIES[-1]
NIGHTLY_DAYS = 30
# this release and every later one stays, with its suffixes
OLDEST_RELEASE = (0, 9)
SOURCE = 'https://github.com/IndustryFusion/DigitalTwin'


def releases():
    if os.environ.get('RELEASES'):
        names = open(os.environ['RELEASES'], encoding='utf-8').read().split()
    else:
        import subprocess
        lines = subprocess.run(['git', 'ls-remote', '--tags', '--refs', SOURCE, 'v*'], check=True,
                               capture_output=True, text=True).stdout.splitlines()
        names = [line.split('refs/tags/')[1] for line in lines]
    if not names:
        sys.exit('error: no release of the repository found; nothing is judged')
    return set(names)


def pages(repository, recorded):
    if recorded is not None:
        yield from recorded.get(repository, [])
        return
    url = f'{HUB}/v2/repositories/{NAMESPACE}/{repository}/tags?page_size=100'
    while url:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'tag-list'}), timeout=60) as answer:
                page = json.load(answer)
        except urllib.error.HTTPError as error:
            if error.code == 404 and repository == SOURCES:
                return
            raise
        yield page
        url = page.get('next')


def judge(tag, pushed, today, known):
    nightly = re.fullmatch(r'nightly-(\d{4}-\d\d-\d\d)', tag)
    if nightly:
        age = (today - datetime.date.fromisoformat(nightly[1])).days
        return ('go', f'nightly, {age} days old') if age > NIGHTLY_DAYS else ('keep', f'nightly, {age} days old')
    if tag in ('latest', 'nightly'):
        return 'keep', f'{tag}, pushed {(pushed or "?")[:10]}'
    release = next((r for r in sorted(known) if tag == r or tag.startswith(r + '-')), None)
    if release:
        number = re.match(r'v(\d+)\.(\d+)', release)
        # a release whose number can't be read stays: a person looks at it
        kept = number is None or (int(number[1]), int(number[2])) >= OLDEST_RELEASE
        return ('keep' if kept else 'go'), f'release {release}{" (kept)" if kept else ""}, pushed {(pushed or "?")[:10]}'
    return 'other', f'neither a nightly nor a release of this repository, pushed {(pushed or "?")[:10]}'


def request(method, url, token=None, body=None):
    """The answer's status; waits and tries again on 429 and 5xx"""
    headers = {'User-Agent': 'tag-list', 'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=60) as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500:
                return error.code, error.read()
            time.sleep(float(error.headers.get('Retry-After') or 2 ** attempt))
    return 0, b''


def login():
    status, answer = request('POST', f'{HUB}/v2/users/login',
                             body={'username': os.environ['DOCKER_USERNAME'], 'password': os.environ['DOCKER_PASSWORD']})
    if status != 200:
        sys.exit(f'error: Docker Hub refused the login ({status})')
    return json.loads(answer)['token']


class Session:
    """Requests with a token; Docker Hub's token ends after a while, so on 401
    it logs in again and asks once more"""
    def __init__(self):
        self.token = login()

    def __call__(self, method, url):
        status, answer = request(method, url, self.token)
        if status == 401:
            self.token = login()
            status, answer = request(method, url, self.token)
        return status, answer


def delete(listing, today, nightlies_only=False, others=False):
    known = set() if nightlies_only else releases()
    hub = Session()
    deleted = failed = 0
    for line in open(listing, encoding='utf-8'):
        repository, tag, verdict, _ = line.rstrip('\n').split('\t')
        if verdict not in ('go', 'other') or (verdict == 'other') != others \
                or (nightlies_only and not tag.startswith('nightly-')):
            continue
        if repository not in REPOSITORIES:
            sys.exit(f'error: {repository} is not one of our repositories; nothing more is deleted')
        url = f'{HUB}/v2/repositories/{NAMESPACE}/{repository}/tags/{tag}/'
        status, answer = hub('GET', url)
        if status == 404:
            print(f'{repository}\t{tag}\twas not there')
            continue
        if status != 200:
            print(f'{repository}\t{tag}\tfailed: {status}')
            failed += 1
            continue
        now = json.loads(answer)
        if judge(tag, now.get('tag_last_pushed') or now.get('last_updated'), today, known)[0] != verdict:
            print(f'{repository}\t{tag}\tkept: it would stay if judged today')
            continue
        status, _ = hub('DELETE', url)
        if status in (204, 404):
            print(f'{repository}\t{tag}\t{"deleted" if status == 204 else "was not there"}')
            deleted += status == 204
        else:
            print(f'{repository}\t{tag}\tfailed: {status}')
            failed += 1
    print(f'{deleted} tags deleted, {failed} failed', file=sys.stderr)
    return 1 if failed else 0


def delete_latest(dry_run=False):
    """Deletes `latest` of the nine image repositories, never of the source images: before the first release
    `latest` points at no release, and the first release (v1.0.0) sets it again. Refuses once a release from 1.0
    on exists, because `latest` is then that release. Prints repository, tag, digest and push date of each first."""
    final = [tag for tag in releases() if re.fullmatch(r'v\d+(\.\d+)*', tag)
             and tuple(int(part) for part in tag[1:].split('.'))[:2] >= (1, 0)]
    if final:
        sys.exit(f'error: {", ".join(sorted(final))} is a release, so latest is that release; nothing is deleted')
    hub = Session()
    deleted = failed = 0
    for repository in REPOSITORIES:
        if repository == SOURCES:
            continue
        url = f'{HUB}/v2/repositories/{NAMESPACE}/{repository}/tags/latest/'
        status, answer = hub('GET', url)
        if status == 404:
            print(f'{repository}\tlatest\twas not there')
            continue
        if status != 200:
            print(f'{repository}\tlatest\tfailed: {status}')
            failed += 1
            continue
        now = json.loads(answer)
        what = f'{now.get("digest") or "?"}\tpushed {(now.get("tag_last_pushed") or now.get("last_updated") or "?")[:10]}'
        if dry_run:
            print(f'{repository}\tlatest\twould be deleted\t{what}')
            continue
        status, _ = hub('DELETE', url)
        if status in (204, 404):
            print(f'{repository}\tlatest\t{"deleted" if status == 204 else "was not there"}\t{what}')
            deleted += status == 204
        else:
            print(f'{repository}\tlatest\tfailed: {status}\t{what}')
            failed += 1
    print(f'{deleted} tags deleted, {failed} failed', file=sys.stderr)
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('command', choices=['list', 'delete', 'delete-latest'])
    parser.add_argument('--dry-run', action='store_true', help='for delete-latest: only print what would go')
    parser.add_argument('--list', dest='listing', help='for delete: the file list wrote')
    parser.add_argument('--nightlies-only', action='store_true', help='for delete: no release')
    parser.add_argument('--others', action='store_true', help='for delete: only the tags marked other')
    parser.add_argument('--today', type=datetime.date.fromisoformat, default=datetime.date.today())
    parser.add_argument('--from', dest='recorded', help='recorded pages, for tests: {repository: [page, ...]}')
    args = parser.parse_args()
    if args.command == 'delete-latest':
        return delete_latest(args.dry_run)
    if args.command == 'delete':
        if not args.listing:
            parser.error('delete needs --list')
        if args.nightlies_only and args.others:
            parser.error('--nightlies-only and --others exclude each other')
        return delete(args.listing, args.today, args.nightlies_only, args.others)
    recorded = json.load(open(args.recorded)) if args.recorded else None
    known = releases()
    count = {'go': 0, 'keep': 0, 'other': 0}
    for repository in REPOSITORIES:
        tags = 0
        for page in pages(repository, recorded):
            for result in page.get('results', []):
                verdict, reason = judge(result['name'], result.get('tag_last_pushed') or result.get('last_updated'),
                                        args.today, known)
                print(f'{repository}\t{result["name"]}\t{verdict}\t{reason}')
                count[verdict] += 1
                tags += 1
        if not tags and repository != SOURCES:
            sys.exit(f'error: {NAMESPACE}/{repository} lists no tag; nothing is judged')
    print(f'{count["go"]} tags go, {count["other"]} others go only with --others, {count["keep"]} stay', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())

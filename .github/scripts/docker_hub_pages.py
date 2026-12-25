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
"""The Docker Hub pages of our images (#1527), from images/hub/.

  docker_hub_pages.py list                      the images, one per line
  docker_hub_pages.py render [--short] <image>  the full, or the short, description
  docker_hub_pages.py check [<image>...]        compares the pages on Docker Hub with the texts
  docker_hub_pages.py probe <image>             may this token set the image's page?
  docker_hub_pages.py publish --tag <release>   sets both for every image

`probe` writes the page's own text back to Docker Hub, so nothing changes; it
needs the credentials of `publish`. `list` and `render` need no network, `check` no credentials: it names every
image whose page differs or can't be read. `publish` needs DOCKER_USERNAME and
DOCKER_PASSWORD (a token that may administer the repositories). It sets no
page unless the source image that the pages name, digitaltwin-sources:<release>,
is on Docker Hub, and checks every page afterwards. Exits 1 when a page could
not be set or differs, 2 on a wrong text or call.
"""
import argparse
import json
import pathlib
import re
import sys

import docker_hub_tags as hub

TEXTS = pathlib.Path(__file__).resolve().parents[2] / 'images' / 'hub'
SOURCES = 'digitaltwin-sources'
# Docker Hub's limits
SHORT_CHARACTERS = 100
FULL_BYTES = 25000


class TextError(Exception):
    pass


def images():
    return json.loads((TEXTS / 'images.json').read_text(encoding='utf-8'))


def known(*names):
    for name in names:
        if name not in images():
            raise TextError(f'{name} is none of our images')


def license_of(image):
    """(the main component's part, our part)"""
    ours = f'the [Apache License 2.0]({hub.SOURCE}/blob/main/LICENSE)'
    main = image.get('main')
    if not main:
        return '', f'What this repository provides, {image["ours"]}, is under {ours}.'
    return (f'The image is mainly [{main["name"]}]({main["url"]}) by {main["by"]}, '
            f'under the {main["license"]}.\n\n',
            f'What this repository adds, {image["ours"]}, is under {ours}.')


def short(name):
    text = images()[name]['short']
    if len(text) > SHORT_CHARACTERS:
        raise TextError(f'{name}: the short description has {len(text)} characters, '
                        f'Docker Hub takes {SHORT_CHARACTERS}')
    return text


def full(name):
    image = images()[name]
    parts = {'name': name, 'what': image['what']}
    if 'template' not in image:
        parts['source'] = image['source']
        parts['main'], parts['ours'] = license_of(image)
    template = (TEXTS / image.get('template', 'template.md')).read_text(encoding='utf-8')
    # only the names above are placeholders: the text has braces of its own
    text = re.sub(r'\{(' + '|'.join(parts) + r')\}', lambda match: parts[match[1]], template).strip() + '\n'
    if len(text.encode()) > FULL_BYTES:
        raise TextError(f'{name}: the full description has {len(text.encode())} bytes, Docker Hub takes {FULL_BYTES}')
    return text


def base():
    return f'{hub.HUB}/v2/repositories/{hub.NAMESPACE}'


def difference(name):
    """What is wrong with the image's page on Docker Hub, or None"""
    status, answer = hub.request('GET', f'{base()}/{name}/')
    if status != 200:
        return f'its page cannot be read ({status})'
    page = json.loads(answer)
    if (page.get('description') or '').strip() != short(name).strip():
        return 'its short description differs from the text in images/hub'
    if (page.get('full_description') or '').strip() != full(name).strip():
        return 'its full description differs from the text in images/hub'
    return None


def check(names):
    wrong = 0
    for name in names:
        problem = difference(name)
        if problem:
            print(f'{name}: {problem}', file=sys.stderr)
            wrong += 1
        else:
            print(f'{name}: as in images/hub')
    return 1 if wrong else 0


def probe(name):
    """Writes the page that is there back: the right `publish` needs, no change"""
    url = f'{base()}/{name}/'
    texts = ('description', 'full_description')
    status, answer = hub.request('GET', url)
    if status != 200:
        print(f'{name}: its page cannot be read ({status}); nothing was written', file=sys.stderr)
        return 1
    before = {text: json.loads(answer).get(text) or '' for text in texts}
    status, answer = hub.request('PATCH', url, hub.login(), before)
    if status != 200:
        print(f'{name}: this token may not set the page ({status}) {answer.decode(errors="replace")[:200]}',
              file=sys.stderr)
        return 1
    status, answer = hub.request('GET', url)
    after = {text: json.loads(answer).get(text) or '' for text in texts} if status == 200 else None
    if after != before:
        print(f'{name}: the token may set the page, but the page is not as before', file=sys.stderr)
        return 1
    print(f'{name}: this token may set the page; it is as before')
    return 0


def publish(tag):
    # a release, or by hand a release candidate (v1.0.0-rc1): the pages name its source image; never a nightly
    if not re.fullmatch(r'v\d+\.\d+(\.\d+)?(-rc\d+)?', tag):
        raise TextError(f'{tag} is no release and no release candidate')
    # every text is rendered before anything is set
    pages = {name: {'description': short(name), 'full_description': full(name)} for name in images()}
    status, _ = hub.request('GET', f'{base()}/{SOURCES}/tags/{tag}')
    if status != 200:
        print(f'error: {SOURCES}:{tag}, which the pages name, is not on Docker Hub ({status}); no page was set',
              file=sys.stderr)
        return 1
    token = hub.login()
    failed = 0
    for name, page in pages.items():
        status, answer = hub.request('PATCH', f'{base()}/{name}/', token, page)
        if status != 200:
            print(f'{name}: not set ({status}) {answer.decode(errors="replace")[:200]}', file=sys.stderr)
            failed += 1
    return 1 if check(pages) or failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list')
    render = commands.add_parser('render')
    render.add_argument('--short', action='store_true')
    render.add_argument('image')
    commands.add_parser('check').add_argument('image', nargs='*')
    commands.add_parser('probe').add_argument('image')
    commands.add_parser('publish').add_argument('--tag', required=True, help='the release, e.g. v1.0.0, or a release candidate, e.g. v1.0.0-rc1')
    args = parser.parse_args()
    try:
        if args.command == 'list':
            print('\n'.join(images()))
        elif args.command == 'render':
            known(args.image)
            print(short(args.image) if args.short else full(args.image).rstrip('\n'))
        elif args.command == 'check':
            known(*args.image)
            return check(args.image or images())
        elif args.command == 'probe':
            known(args.image)
            return probe(args.image)
        else:
            return publish(args.tag)
    except TextError as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())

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
"""Writes the bake file of the platform's images (#1527, point 3).

  platform-bake.py --licenses <empty dir> [--scorpio <checkout>] [--output registry|docker] [--no-attest]

For every image of docker-compose.yml, and Scorpio's when --scorpio names its
checkout, two targets: `<name>-app` builds the component's own Dockerfile, and
`<name>` builds images/Dockerfile on top of it, linked, so that one SBOM and one
provenance record cover both. The base image of each component is pinned to
the digest it has now, which the label org.opencontainers.image.base.digest
names. Images go to ${LOCAL_REGISTRY}/ibn40/<name>:${DOCKER_TAG}.

Reads DOCKER_TAG and LOCAL_REGISTRY. IMAGE_TAG is the tag the images will be
published under (nightly-<date>); without it the release tag of this commit
counts, if it has one. It is the images' version, and their README names the
source image of that tag. Needs docker with buildx, and git.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jar_licenses  # noqa: E402  (beside this script)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SOURCE = 'https://github.com/IndustryFusion/DigitalTwin'
SCORPIO_SOURCE = 'https://github.com/IndustryFusion/ScorpioBroker'
# the account on Docker Hub, and the image with the source code (.github/scripts/source-image.py)
PUBLISHER = 'ibn40'
SOURCES = f'{PUBLISHER}/digitaltwin-sources'
SCORPIO_DOCKERFILE = os.path.join(ROOT, 'images', 'scorpio-all-in-one-runner.Dockerfile')
# BuildKit's Syft scanner, by digest
SBOM_GENERATOR = 'docker/buildkit-syft-scanner@sha256:a190379321cf51fba8c284a1834555b55e7bf58d577d574db23370461defc430'


def run(*command, cwd=ROOT):
    return subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True).stdout


def base_of(dockerfile, args=None):
    """The image the last stage starts from: names of stages followed, ARG defaults and build args put in"""
    values, stages, last = {}, {}, None
    text = re.sub(r'\\\n', ' ', open(dockerfile, encoding='utf-8').read())
    for line in text.splitlines():
        arg = re.match(r'\s*ARG\s+(\w+)=(\S+)', line, re.I)
        if arg and last is None:
            values[arg[1]] = arg[2].strip('"\'')
        start = re.match(r'\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?', line, re.I)
        if start:
            merged = {**values, **(args or {})}
            name = re.sub(r'\$\{?(\w+)\}?', lambda m: merged.get(m[1], m[0]), start[1])
            last = stages.get(name.lower(), name)
            if start[2]:
                stages[start[2].lower()] = last
    if not last or '$' in last:
        sys.exit(f'error: no base image found in {dockerfile}: {last}')
    return last


def bases_of(dockerfile, args=None):
    """Every image from outside the Dockerfile that a stage starts from or copies files from, in order.

    All of them are pinned by digest: what a build stage makes and the last stage copies (a jar, the Python
    under /usr/local) ships in the image too, so its base is part of what the image holds."""
    values, stages, found = {}, set(), []
    text = re.sub(r'\\\n', ' ', open(dockerfile, encoding='utf-8').read())

    def outside(name):
        merged = {**values, **(args or {})}
        name = re.sub(r'\$\{?(\w+)\}?', lambda m: merged.get(m[1], m[0]), name)
        if '$' in name:
            sys.exit(f'error: a base of {dockerfile} is not resolved: {name}')
        if name.lower() not in stages and name.lower() != 'scratch' and not name.isdigit() and name not in found:
            found.append(name)
        return name

    started = False
    for line in text.splitlines():
        arg = re.match(r'\s*ARG\s+(\w+)=(\S+)', line, re.I)
        if arg and not started:
            values[arg[1]] = arg[2].strip('"\'')
        start = re.match(r'\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?', line, re.I)
        if start:
            started = True
            outside(start[1])
            if start[2]:
                stages.add(start[2].lower())
        copy = re.match(r'\s*(?:COPY|ADD)\s+(?:--\S+\s+)*?--from=(\S+)', line, re.I)
        if copy:
            outside(copy[1])
    return found


def digest_of(image):
    answer = run('docker', 'buildx', 'imagetools', 'inspect', image, '--format', '{{json .Manifest}}')
    digest = json.loads(answer).get('digest', '')
    if not digest.startswith('sha256:'):
        sys.exit(f'error: no digest for {image}')
    return digest


def sources_text(tag):
    """How the README of /licenses says where the source code is; the pages in images/hub say the same"""
    if not tag:
        return ('This image was built outside a nightly or a release, so no source image belongs to it. '
                f'The images published at https://hub.docker.com/u/{PUBLISHER} name theirs here.')
    text = (f'The source code of the packages whose license asks for it is in the image `{SOURCES}:{tag}`. '
            'It holds files only and can\'t be run; copy them out with Docker:\n\n'
            f'    id=$(docker create {SOURCES}:{tag} none)\n'
            '    docker cp "$id":/sources/index.json .    # every package: images, version, license, files\n'
            '    docker cp "$id":/sources/deb/bash .      # one package\'s source, by its path in index.json\n'
            '    docker rm "$id"')
    if tag.startswith('nightly-'):
        text += '\n\nThis image is a nightly, a test build. It and its source image are offered for 30 days.'
    return text


def readme(template, target, tag):
    with open(os.path.join(ROOT, 'images', template), encoding='utf-8') as content:
        text = content.read()
    # between the markers: a text for the manual, which shows images/README.md as it is
    place = re.compile(r'<!-- sources:[^\n]*-->\n.*?<!-- /sources -->', re.S)
    if len(place.findall(text)) != 1:
        sys.exit(f'error: images/{template} has no place for the source code: <!-- sources: ... --> ... <!-- /sources -->')
    with open(os.path.join(target, 'README.md'), 'w', encoding='utf-8') as out:
        out.write(place.sub(lambda _: sources_text(tag), text))


def licenses(directory, name, checkout, public, context=None, source=SCORPIO_SOURCE, license_name='BSD-3-Clause'):
    """The context of the last step: the license files of the project.

    An image built from another project's jars (Scorpio's) gets its own NOTICE and THIRD-PARTY-LICENSES.md,
    written from the jars of its application (target/quarkus-app, what its Dockerfile copies)."""
    target = os.path.join(directory, name, 'licenses')
    os.makedirs(target)
    if checkout == ROOT:
        for file in ('LICENSE', 'NOTICE', 'THIRD-PARTY-LICENSES.md'):
            shutil.copy(os.path.join(ROOT, file), target)
        readme('README.md', target, public)
        # What packages of this image carry inside them, and the side of a dual license we take
        own = os.path.join(ROOT, 'images', 'licenses', name)
        for file in sorted(os.listdir(own)) if os.path.isdir(own) else []:
            shutil.copy(os.path.join(own, file), target)
    else:
        shutil.copy(os.path.join(checkout, 'LICENSE'), target)
        readme('README-other-project.md', target, public)
        revision = run('git', 'rev-parse', 'HEAD', cwd=checkout).strip()
        count = jar_licenses.write(os.path.join(context, 'target', 'quarkus-app'), target, name, source, revision,
                                   license_name)
        print(f'{name}: NOTICE and THIRD-PARTY-LICENSES.md from {count} jars', file=sys.stderr)
    return os.path.dirname(target)


def targets(name, context, dockerfile, args, checkout, source, license, prefix, tag, public, version, directory, attest, output):
    base = base_of(dockerfile, args)
    pinned = {image: digest_of(image) for image in bases_of(dockerfile, args)}
    digest = pinned[base]
    app = {'context': context, 'dockerfile': dockerfile, 'args': args,
           'contexts': {image: f'docker-image://{image}@{pinned[image]}' for image in pinned}}
    final = {
        'context': licenses(directory, name, checkout, public, context, source, license),
        'dockerfile': os.path.join(ROOT, 'images', 'Dockerfile'),
        'contexts': {'app': f'target:{name}-app'},
        'args': {'IMAGE': 'app', 'LICENSES': license, 'SOURCE': source, 'REVISION': run('git', 'rev-parse', 'HEAD', cwd=checkout).strip(),
                 'VERSION': version, 'BASE_NAME': base, 'BASE_DIGEST': digest},
        'tags': [f'{prefix}/{name}:{tag}'],
        'output': [f'type={output}'],
    }
    if attest:
        final['attest'] = [f'type=sbom,generator={SBOM_GENERATOR}', 'type=provenance,mode=max']
    print(f'{name}: on {base}@{digest}', file=sys.stderr)
    return {f'{name}-app': app, name: final}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--licenses', required=True, help='an empty directory for the license files')
    parser.add_argument('--scorpio', help="Scorpio's checkout, with its application built")
    parser.add_argument('--output', choices=['registry', 'docker'], default='registry')
    parser.add_argument('--no-attest', action='store_true', help='no SBOM and provenance (a docker load drops them)')
    args = parser.parse_args()
    tag = os.environ['DOCKER_TAG']
    prefix = f'{os.environ["LOCAL_REGISTRY"]}/ibn40'
    revision = run('git', 'rev-parse', '--short=9', 'HEAD').strip()
    public = os.environ.get('IMAGE_TAG') or subprocess.run(
        ['git', 'describe', '--tags', '--exact-match'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    common = dict(prefix=prefix, tag=tag, public=public, version=public or f'{tag}-{revision}', directory=os.path.abspath(args.licenses),
                  attest=not args.no_attest, output=args.output)
    compose = json.loads(run('docker', 'compose', 'config', '--format', 'json'))
    target = {}
    for service in compose['services'].values():
        name = service['image'].rsplit('/', 1)[-1].split(':')[0]
        build = service['build']
        target.update(targets(name, build['context'], os.path.join(build['context'], build.get('dockerfile', 'Dockerfile')),
                              build.get('args') or {}, ROOT, SOURCE, 'Apache-2.0', **common))
    if args.scorpio:
        scorpio = os.path.abspath(args.scorpio)
        target.update(targets('scorpio-all-in-one-runner', os.path.join(scorpio, 'AllInOneRunner'), SCORPIO_DOCKERFILE,
                              {}, scorpio, SCORPIO_SOURCE, 'BSD-3-Clause', **common))
    finals = sorted(n for n in target if not n.endswith('-app'))
    json.dump({'group': {'default': {'targets': finals}}, 'target': target}, sys.stdout, indent=2)
    print()


if __name__ == '__main__':
    main()

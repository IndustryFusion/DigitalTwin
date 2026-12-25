#!/usr/bin/env python3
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

"""
Paced NGSI-LD records for the validation's Kafka topics, one JSON per line.

Writes to stdout, for kafkacat -P: the records skip Scorpio and the bridges,
so the rate is what the validation job's sources get (tools/loadgen.py drives
the whole chain through Scorpio instead, at far lower rates).

    inject_attributes.py entities --prefix urn:x: --count 200 --type <class IRI>
        | kafkacat -P -t iff.ngsild.entities -b <broker>
    inject_attributes.py attributes --prefix urn:x: --count 200 --attribute <IRI> \\
        --rate 400 --duration 120 | kafkacat -P -t iff.ngsild.attributes -b <broker>

The attribute records are what create_ngsild_models.py and the bridge write
for a Property with an integer value. Every record changes the value of its
entity (round robin over the entities, values from --min upwards), so each one
is real work for the job and none is dropped as an unchanged re-send. A
summary goes to stderr.
"""

import argparse
import json
import sys
import time

PROPERTY = 'https://uri.etsi.org/ngsi-ld/Property'
INTEGER = 'http://www.w3.org/2001/XMLSchema#integer'


def entity_id(prefix, index):
    return f'{prefix}{index}'


def entity_record(prefix, index, entity_type, deleted=False):
    return {'id': entity_id(prefix, index), 'type': entity_type, 'deleted': deleted}


def attribute_record(prefix, index, attribute, value):
    entity = entity_id(prefix, index)
    return {'id': f'{entity}\\{attribute}\\@none', 'entityId': entity, 'name': attribute,
            'nodeType': '@value', 'valueType': INTEGER, 'type': PROPERTY,
            'attributeValue': str(value), 'datasetId': '@none', 'deleted': False, 'synced': True}


def attribute_value(sequence, count, minimum, span):
    """The value of the sequence-th record: each round over the entities
    takes the next value, within [minimum, minimum + span)."""
    return minimum + (sequence // count) % span


def emit(line, out):
    out.write(line)
    out.write('\n')


def inject_attributes(args, out, clock=time.monotonic, sleep=time.sleep):
    """Writes rate records per second for duration seconds, in ticks of
    1/ticks s; returns the number written."""
    total = int(args.rate * args.duration)
    per_tick = args.rate / args.ticks
    started = clock()
    sent = 0
    tick = 0
    while sent < total:
        tick += 1
        due = min(total, int(round(tick * per_tick)))
        while sent < due:
            index = sent % args.count
            value = attribute_value(sent, args.count, args.min, args.span)
            emit(json.dumps(attribute_record(args.prefix, index, args.attribute, value)), out)
            sent += 1
        out.flush()
        delay = started + tick / args.ticks - clock()
        if delay > 0:
            sleep(delay)
    return sent, clock() - started


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('kind', choices=['entities', 'deleted-entities', 'attributes'])
    parser.add_argument('--prefix', required=True, help='entity id prefix; the ids are <prefix><n>')
    parser.add_argument('--count', type=int, default=200, help='number of entities')
    parser.add_argument('--type', help='entity type IRI (entities, deleted-entities)')
    parser.add_argument('--attribute', help='attribute IRI (attributes)')
    parser.add_argument('--rate', type=float, default=400.0, help='records per second (attributes)')
    parser.add_argument('--duration', type=float, default=120.0, help='seconds (attributes)')
    parser.add_argument('--ticks', type=int, default=10, help='bursts per second (attributes)')
    parser.add_argument('--min', type=int, default=100, help='smallest value (attributes)')
    parser.add_argument('--span', type=int, default=800, help='number of distinct values (attributes)')
    args = parser.parse_args(argv)
    if args.kind in ('entities', 'deleted-entities') and not args.type:
        parser.error('--type is required for entities')
    if args.kind == 'attributes' and not args.attribute:
        parser.error('--attribute is required for attributes')
    if args.count < 1 or args.rate <= 0 or args.ticks < 1 or args.span < 1:
        parser.error('--count, --rate, --ticks and --span must be positive')
    return args


def main(argv=None, out=sys.stdout, err=sys.stderr):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.kind == 'attributes':
        sent, elapsed = inject_attributes(args, out)
        err.write(f'attributes: {sent} records in {elapsed:.1f} s ({sent / max(elapsed, 1e-9):.0f}/s)\n')
        return 0
    deleted = args.kind == 'deleted-entities'
    for index in range(args.count):
        emit(json.dumps(entity_record(args.prefix, index, args.type, deleted)), out)
    out.flush()
    err.write(f'{args.kind}: {args.count} records\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())

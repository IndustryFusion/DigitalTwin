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
"""Check the units and Properties of the generated opcua-pumps package (openspec gh-1276-opcua-unit-code).

    python3 tests/kms-packages/check_pumps_units.py <package directory>

- The shape of pumps:DriveMeasurementsType requires on pumps:hasMotorTemperature the unitCode from ("KEL").
- The model instance carries unitCode "KEL" on pumps:hasMotorTemperature.
- The shapes constrain the Property pumps:hasKindOfQuantity under pumps:hasMotorTemperature.
- Neither the shapes nor the instances nor the entities mention opcua:hasEngineeringUnits.

Every failure is reported, naming the package; the exit code is 1 if there is one.
"""
import glob
import json
import os
import sys

from rdflib import Graph

# Remote JSON-LD contexts: the NGSI-LD core context from the repository, never from uri.etsi.org (#1420).
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_CONTEXTS = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), _os.pardir, _os.pardir, _os.pardir, 'contexts')
if _CONTEXTS not in _sys.path:
    _sys.path.insert(0, _CONTEXTS)
try:
    import vendored_contexts  # noqa: E402
except ImportError:  # a copy outside the repository
    vendored_contexts = None
if vendored_contexts is not None:
    vendored_contexts.install()

PUMPS = 'http://opcfoundation.org/UA/Pumps/'
MOTOR_TEMPERATURE = PUMPS + 'hasMotorTemperature'
ENGINEERING_UNITS = 'hasEngineeringUnits'
PREFIXES = """
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX sh: <http://www.w3.org/ns/shacl#>
PREFIX ngsi-ld: <https://uri.etsi.org/ngsi-ld/>
PREFIX pumps: <http://opcfoundation.org/UA/Pumps/>
"""
UNIT_RULE = PREFIXES + """
ask where {
  ?shape sh:targetClass pumps:DriveMeasurementsType ;
      sh:property ?variable .
  ?variable sh:path pumps:hasMotorTemperature ;
      sh:property ?unit .
  ?unit sh:path ngsi-ld:unitCode ;
      sh:minCount 1 ;
      sh:in ?codes .
  ?codes rdf:first "KEL" ;
      rdf:rest rdf:nil .
}
"""
KIND_OF_QUANTITY = PREFIXES + """
ask where {
  ?shape sh:targetClass pumps:DriveMeasurementsType ;
      sh:property ?variable .
  ?variable sh:path pumps:hasMotorTemperature ;
      sh:property ?kind .
  ?kind sh:path pumps:hasKindOfQuantity .
}
"""


def motor_temperature_units(document):
    """The unitCode of every pumps:hasMotorTemperature in a model document (compacted or expanded keys)."""
    found = []
    if isinstance(document, dict):
        for key, value in document.items():
            if key in ('pumps:hasMotorTemperature', MOTOR_TEMPERATURE):
                for attribute in value if isinstance(value, list) else [value]:
                    if isinstance(attribute, dict):
                        found.append(attribute.get('unitCode'))
            else:
                found += motor_temperature_units(value)
    elif isinstance(document, list):
        for item in document:
            found += motor_temperature_units(item)
    return found


def shapes_files(package):
    """The shapes of either layout: shacl.ttl, or shacl/<owner>--<file>.ttl of a package that holds rule sets
    (openspec gh-1300-opcua-rulesets)."""
    single = os.path.join(package, 'shacl.ttl')
    return [single] if os.path.isfile(single) else sorted(glob.glob(os.path.join(package, 'shacl', '*.ttl')))


def entities_files(package):
    """knowledge/entities*.ttl, or knowledge/<package>--entities*.ttl in the assembled layout."""
    knowledge = os.path.join(package, 'knowledge')
    return sorted(glob.glob(os.path.join(knowledge, 'entities*.ttl')) +
                  glob.glob(os.path.join(knowledge, '*--entities*.ttl')))


def check(package):
    name = os.path.basename(os.path.normpath(package))
    failures = []
    files = shapes_files(package)
    shapes_file = ', '.join(files) or os.path.join(package, 'shacl.ttl')
    shapes = Graph()
    for path in files:
        shapes.parse(path, format='turtle')
    if not shapes.query(UNIT_RULE).askAnswer:
        failures.append(f'the shape of pumps:DriveMeasurementsType does not require the unitCode from ("KEL") on '
                        f'pumps:hasMotorTemperature ({shapes_file})')
    if not shapes.query(KIND_OF_QUANTITY).askAnswer:
        failures.append('the shapes do not constrain pumps:hasKindOfQuantity under pumps:hasMotorTemperature '
                        f'({shapes_file})')
    models = sorted(glob.glob(os.path.join(package, 'model-instance*.jsonld')))
    units = []
    for model in models:
        with open(model, encoding='utf-8') as handle:
            units += motor_temperature_units(json.load(handle))
    if not units or any(unit != 'KEL' for unit in units):
        failures.append(f'the model instance does not carry the unitCode "KEL" on pumps:hasMotorTemperature '
                        f'(found {units or "no pumps:hasMotorTemperature"})')
    mentioning = []
    for path in files + models + entities_files(package):
        with open(path, encoding='utf-8') as handle:
            if ENGINEERING_UNITS in handle.read():
                mentioning.append(path)
    if mentioning:
        failures.append(f'opcua:hasEngineeringUnits is mentioned in {", ".join(mentioning)}: a unit is the '
                        'attribute\'s unitCode, no sub-attribute')
    for failure in failures:
        print(f'{name}: {failure}', file=sys.stderr)
    return not failures


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    sys.exit(0 if check(sys.argv[1]) else 1)

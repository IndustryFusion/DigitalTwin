#
# Copyright (c) 2024 Intel Corporation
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

PYTHON := python3
LINTER := python3 -m flake8
PIP := pip
HELM_DIR := ../../helm/charts/shacl
NAMESPACE := iff
TOLINT := tests/kms-packages/check_pumps_units.py tests/kms-packages/check_pumps_rulesets.py lib/rulesets.py rulesets/check_rulesets.py nodeset2owl.py owl2instances.py owl2kms.py lib/kms_package.py lib/instance_coverage.py nodeset-dump.py validate.py start_fuseki.py extractIffBindings.py owl2vt.py virtual_type_stats.py check_consistency.py lib/nodesetparser.py lib/utils.py lib/shacl.py lib/entity.py lib/jsonld.py lib/bindings.py lib/owlbuilder.py
PYTEST := python3 -m pytest


lint: requirements-dev.txt
	$(LINTER) ${TOLINT}

setup: requirements.txt setup-dev
	$(PIP) install -r requirements.txt

setup-dev: requirements-dev.txt
	$(PIP) install -r requirements-dev.txt

# The example KMS packages (openspec gh-944-opcua-kms-package): generated, never
# committed. Every example writes shacl.ttl, entities.ttl, ... into this
# directory, so each starts from its own clean slate. `kms-packages` downloads
# NodeSets and ontologies; `kms-packages-check` only verifies what it wrote.
KMS_EXAMPLES := pumpExample:opcua-pumps laserExample:opcua-laser simpleExample:opcua-simple
KMS_OUT ?= ../kms
SEMFORGE ?= ../SemForge-SDK/venv/bin/semforge
# The rule sets the packages hold (openspec gh-1300-opcua-rulesets): all, none or a list. They are assembled
# with $(SEMFORGE).
RULESETS ?= all

kms-packages:
	for entry in $(KMS_EXAMPLES); do \
		example=$${entry%%:*}; \
		$(MAKE) -f translate_$$example.make clean && \
		$(MAKE) -f translate_$$example.make package compact KMS_OUT="$(KMS_OUT)" \
			RULESETS="$(RULESETS)" SEMFORGE="$(SEMFORGE)" || exit 1; \
	done
	$(MAKE) kms-eurange-package

# The pump example with an EURange of 0.0 to 400.0 on MotorTemperature itself and the value 401.0 (openspec
# gh-1300-opcua-rulesets): the package shacl2flink's tests/rulesets/test.sh runs, raising the alert of the rule
# EURange of uarules-core, and with the rule switched off in a package that uses it, none.
EURANGE_NODESET := tests/owl2instances/test_pumps_eurange.xml
EURANGE_PACKAGE := opcua-pumps-eurange

kms-eurange-package:
	$(MAKE) -f translate_pumpExample.make clean
	$(MAKE) -f translate_pumpExample.make package compact INSTANCE_URL="$(EURANGE_NODESET)" \
		PACKAGE_NAME="$(EURANGE_PACKAGE)" KMS_OUT="$(KMS_OUT)" RULESETS="$(RULESETS)" SEMFORGE="$(SEMFORGE)"
	$(MAKE) -f translate_pumpExample.make clean

# validate reads a package's model through the package's own context.jsonld, so a name the instances use but
# that context does not define fails here. opcua-laser is not validated: its example nodeset lacks mandatory
# members (Activity, UtilityName of the prognoses), which the shapes rightly report.
KMS_VALIDATED := opcua-pumps opcua-simple

# OPC UA Properties are followed (openspec gh-1136-properties-by-default), and the EngineeringUnits of a variable
# are its attribute's unitCode (openspec gh-1276-opcua-unit-code): the pump package requires unitCode "KEL" on the
# analog variable pumps:hasMotorTemperature, its model carries it, the Property pumps:hasKindOfQuantity is a
# sub-attribute, and neither the shapes nor the instances nor the entities mention opcua:hasEngineeringUnits.
UNITS_CHECK := tests/kms-packages/check_pumps_units.py

# The pump package holds the rule EURange of uarules-core and names uarules-core under assembledFrom (openspec
# gh-1300-opcua-rulesets); the checks above read the shapes of both layouts, shacl.ttl and shacl/.
RULESETS_CHECK := tests/kms-packages/check_pumps_rulesets.py

# Every package and its compacted form (openspec gh-1153-kms-compaction).
kms-packages-check:
	for entry in $(KMS_EXAMPLES); do \
		$(SEMFORGE) verify "$(KMS_OUT)/$${entry##*:}" || exit 1; \
		$(SEMFORGE) verify "$(KMS_OUT)/$${entry##*:}-compact" || exit 1; \
	done
	$(SEMFORGE) verify "$(KMS_OUT)/$(EURANGE_PACKAGE)-compact"
	for package in $(KMS_VALIDATED); do \
		$(SEMFORGE) validate "$(KMS_OUT)/$$package" || exit 1; \
	done
	$(PYTHON) $(UNITS_CHECK) "$(KMS_OUT)/opcua-pumps"
	$(PYTHON) $(RULESETS_CHECK) "$(KMS_OUT)/opcua-pumps"

# The prepared rule sets (openspec gh-1300-opcua-rulesets), with the SemForge SDK's Python: the tests of the rule-set
# check, the check itself -- form, catalogue, examples and coverage, and the version against RULESETS_BASE (a git
# ref; the Build passes the base branch, or the commit before on the main branch) -- and every rule set packed into
# RULESETS_PACKED.
SDK_PYTHON ?= ../SemForge-SDK/venv/bin/python
RULESETS_BASE ?=
RULESETS_PACKED ?= ../kms/rulesets

rulesets-check:
	$(SDK_PYTHON) -m pytest -q -p no:cacheprovider rulesets/tests
	$(SDK_PYTHON) rulesets/check_rulesets.py rulesets $(if $(RULESETS_BASE),--base-ref $(RULESETS_BASE)) \
		--semforge "$(abspath $(SDK_PYTHON)) -m semforge"
	mkdir -p "$(RULESETS_PACKED)"
	for kms in rulesets/*/kms.yaml; do \
		(cd "$(RULESETS_PACKED)" && $(abspath $(SDK_PYTHON)) -m semforge pack "$(CURDIR)/$${kms%/kms.yaml}") || exit 1; \
	done

test:
	${PYTEST} tests --cov=lib . --cov-fail-under=80
	make -f translate_default_nodesets.make
	(cd tests/nodeset2owl; bash ./test.bash)
	(cd tests/owl2instances; bash ./test.bash)
	(cd tests/owl2instances; bash ./e2e_shacl2flink.bash)
	(cd tests/nodeset-dump; bash ./test.bash)
	(cd tests/validation; bash ./test.bash)
	(cd tests/extractIffBindings; bash ./test.bash)
	(cd tests/owl2vt; bash ./test.bash)
	$(PYTHON) check_consistency.py
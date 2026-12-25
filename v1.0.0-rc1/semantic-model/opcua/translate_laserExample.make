#
# Copyright (c) 2026 Intel Corporation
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

# Makefile for generating TTL files from NodeSet XML files using nodeset2owl.py

# Server URI (svu) of the example instance nodesets. Instance nodes are dynamic, i.e. server
# specific, and are only exported by nodeset2owl.py when a server URI is given.
SERVER_URI ?= urn:example:opcua-server

# Version and source NodeSet URLs
INSTANCE_NS_PREFIX 	:= http://demo.machine/
ONTOLOGY_NS 		:= http://vdma.org/UA/LaserSystem-Example/
INSTANCE_TYPE 		:= http://opcfoundation.org/UA/LaserSystems/LaserSystemType

# Base Ontology URL
# The base ontology the instance imports: the same document the default
# NodeSets import (translate_default_nodesets.make), so a package built from
# the example holds one version of it (openspec gh-944-opcua-kms-package).
BASE_ONTOLOGY := https://industryfusion.github.io/contexts/staging/ontology/v0.3/base.ttl

# Set OPCUA_PREFIX based on whether remote mode is enabled.
# By default (local mode) the generated files are used (empty prefix).
ifdef REMOTE
  OPCUA_PREFIX := TBD
  $(info *** Remote mode selected ***)
else
  OPCUA_PREFIX :=
endif

# Makefile for generating TTL files from NodeSet XML files using nodeset2owl.py

# -----------------------------------------------------------------------------
# Version and source NodeSet URLs
# -----------------------------------------------------------------------------
NODESET_DIR := .

INSTANCE_NODESET          	:= https://raw.githubusercontent.com/OPCFoundation/UA-Nodeset/UA-1.05.03-2023-12-15/LaserSystems/LaserSystem-Example.NodeSet2.xml

# Dependent Ontology URLs (or local files if not in remote mode)
CORE_ONTOLOGY                       := $(OPCUA_PREFIX)core.owl.ttl
DEVICES_ONTOLOGY                    := $(OPCUA_PREFIX)di.owl.ttl
MACHINERY_ONTOLOGY                  := $(OPCUA_PREFIX)machinery.owl.ttl
MACHINERY_JOBS_ONTOLOGY             := $(OPCUA_PREFIX)machinery_jobs.owl.ttl
MACHINERY_RESULT_ONTOLOGY             := $(OPCUA_PREFIX)machinery_result.owl.ttl
MACHINERY_PROCESSVALUES_ONTOLOGY    := $(OPCUA_PREFIX)machinery_processvalues.owl.ttl
PUMPS_ONTOLOGY                      := $(OPCUA_PREFIX)pumps.owl.ttl
IA_ONTOLOGY                         := $(OPCUA_PREFIX)ia.owl.ttl
MACHINETOOL_ONTOLOGY                := $(OPCUA_PREFIX)machinetool.owl.ttl
LASERSYSTEMS_ONTOLOGY               := $(OPCUA_PREFIX)lasersystems.owl.ttl
DICTIONARY_IRDI_ONTOLOGY            := $(OPCUA_PREFIX)dictionary_irdi.owl.ttl
PADIM_ONTOLOGY                      := $(OPCUA_PREFIX)padim.owl.ttl
PACKML_ONTOLOGY                     := $(OPCUA_PREFIX)packml.owl.ttl


# Instance Definition and dependencies
INSTANCE_URL           			:= $(INSTANCE_NODESET)
INSTANCE_ONTOLOGY          		:= lasersystemsexample.owl.ttl
INSTANCE_OPTS					:= -p lasersystemsexample -n $(ONTOLOGY_NS) --serverUri $(SERVER_URI)
INSTANCE_JSONLD_OPTS			:= -n $(INSTANCE_IRI)
INSTANCE_TYPE					:= $(INSTANCE_TYPE)
INSTANCE_DEPENDENCIES      		= $(CORE_ONTOLOGY) $(DEVICES_ONTOLOGY) $(MACHINERY_ONTOLOGY) $(IA_ONTOLOGY) $(MACHINETOOL_ONTOLOGY) $(LASERSYSTEMS_ONTOLOGY)


# -----------------------------------------------------------------------------
# BUILD instance file
#
# -----------------------------------------------------------------------------
shacl.ttl instances.jsonld entities.ttl context.jsonld $(INSTANCE_ONTOLOGY): $(INSTANCE_DEPENDENCIES)
	@echo "Creating $@"
	python3 nodeset2owl.py  $(INSTANCE_URL) -i $(INSTANCE_DEPENDENCIES) $(INSTANCE_OPTS) -burl $(BASE_ONTOLOGY) -o $(INSTANCE_ONTOLOGY)
	echo "Creating shacl.ttl, instances.jsonld, context.jsonld and entities.ttl"
	python3 owl2instances.py -ma -i "urn:laser:sn1234:" -sb -n $(INSTANCE_NS_PREFIX) $(INSTANCE_ONTOLOGY)


$(INSTANCE_DEPENDENCIES):
	@echo "Building missing default nodesets"
	make -f translate_default_nodesets.make $(INSTANCE_DEPENDENCIES)
# -----------------------------------------------------------------------------
# Inter-target dependencies (if you need to ensure that some ontologies are built
# before others, list them here)
# -----------------------------------------------------------------------------


all: $(INSTANCE)

# -----------------------------------------------------------------------------
# The example as a KMS package (openspec gh-944-opcua-kms-package): the model
# only, no examples. Generated, never committed -- semantic-model/kms ignores
# opcua-* packages. Check it with `semforge verify $(KMS_OUT)/$(PACKAGE_NAME)`.
# -----------------------------------------------------------------------------
KMS_OUT ?= ../kms
PACKAGE_NAME := opcua-laser
PACKAGE_VERSION ?= 0.1.0
# The rule sets of its companion specifications (openspec gh-1300-opcua-rulesets):
# all, none or a list; assembled with the SemForge SDK unless none.
RULESETS ?= all
SEMFORGE ?= ../SemForge-SDK/venv/bin/semforge

# The package name is checked before any rule uses it. The shell reads it from
# the environment, never from the recipe's text, so no name can end a quote
# or run a command (#947).
export PACKAGE_NAME
package-name:
	@case "$$PACKAGE_NAME" in \
		''|[!A-Za-z0-9]*|*[!A-Za-z0-9._-]*) \
			printf "PACKAGE_NAME '%s' is not a package name\n" "$$PACKAGE_NAME" >&2; exit 1 ;; \
	esac

# owl2kms.py downloads imports only from these hosts (--allow-host, the strict mode; #1354).
KMS_ALLOW_HOSTS ?= industryfusion.github.io
KMS_ALLOW_HOST_ARGS = $(foreach host,$(KMS_ALLOW_HOSTS),--allow-host $(host))

package: package-name shacl.ttl instances.jsonld entities.ttl context.jsonld $(INSTANCE_ONTOLOGY)
	$(if $(strip $(KMS_OUT)),,$(error KMS_OUT must not be empty))
	rm -rf -- "$(KMS_OUT)/$(PACKAGE_NAME)"
	python3 owl2kms.py $(INSTANCE_ONTOLOGY) entities.ttl -s shacl.ttl -m instances.jsonld \
		-c context.jsonld -n "$(PACKAGE_NAME)" -v "$(PACKAGE_VERSION)" -o "$(KMS_OUT)/$(PACKAGE_NAME)" \
		--rulesets "$(RULESETS)" --semforge "$(SEMFORGE)" $(KMS_ALLOW_HOST_ARGS)

# The compacted form beside the package (openspec gh-1153-kms-compaction): the knowledge reduced to what the
# package's validation reads, checked by validating with both before it is written. Deploy this one; the package
# itself keeps its whole type system. `make -f translate_laserExample.make package compact`.
compact: package-name
	$(if $(strip $(KMS_OUT)),,$(error KMS_OUT must not be empty))
	rm -rf -- "$(KMS_OUT)/$(PACKAGE_NAME)-compact"
	$(SEMFORGE) compact "$(KMS_OUT)/$(PACKAGE_NAME)" -o "$(KMS_OUT)/$(PACKAGE_NAME)-compact"

# Clean target to remove generated TTL files
clean:
	@echo "Cleaning generated files..."
	rm -f  $(INSTANCE_ONTOLOGY) shacl.ttl instances.jsonld entities.ttl context.jsonld

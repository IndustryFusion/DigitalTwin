# The KMS package to build from: kms/default links to the one used when none
# is named (openspec gh-939-kms-package). `make KMS=../kms/<name>` picks another.
KMS ?= ../kms/default
# Every package is built from its assembled form (openspec
# gh-1328-kms-deployer): the SemForge SDK verifies it, resolves its roles
# wherever contracts/kms-package lets a package keep them, and its components
# and overrides, into one plain package in ONE layout (assemble_kms.sh, again
# only when the package changed); KMS_BUILD names that. The Makefile knows
# that layout only: shacl/ and knowledge/ with the files, model-instance.jsonld.
# KMS itself is never replaced: a nested make (`make helm` after `clean`, which
# deletes merged-kms) gets the package, not a form that may be gone, and
# assembles it again.
# A package that is missing or does not assemble fails only the goals that
# read it (KMS_UNASSEMBLED): undeploy and resync need none, and the deployer's
# image has no kms/default. The goals of a fresh checkout skip it, so
# `make setup` can install the SDK, and so do the goals that read no package
# (KMS_FREE_GOALS; tests/layouts).
SEMFORGE ?= semforge
# Where KMS came from: shacl-resync refuses a KMS given on the command line.
KMS_ORIGIN := $(origin KMS)
KMS_UNASSEMBLED := merged-kms/unassembled
KMS_FREE_GOALS := setup setup-dev lint clean distclean flink-undeploy shacl-resync kms-deployer-build-key
# A prepared build (validation-prepare; the deployer passes PREPARED in the
# environment): a deploy reads it as it is, and nothing is assembled or built.
PREPARED ?=
KMS_BUILD :=
# A package path may hold spaces: the wildcard sees it as one word (#947).
empty :=
space := $(empty) $(empty)
ifneq ($(and $(if $(PREPARED),,no prepared build),$(wildcard $(subst $(space),\ ,$(KMS))),$(if $(MAKECMDGOALS),$(filter-out $(KMS_FREE_GOALS),$(MAKECMDGOALS)),build)),)
KMS_BUILD := $(shell bash ./assemble_kms.sh '$(KMS)' '$(SEMFORGE)')
endif
KMS_BUILD := $(or $(KMS_BUILD),$(KMS_UNASSEMBLED))
# One file of a role is read as it is, several are merged first.
SHACL_FILES := $(sort $(wildcard $(KMS_BUILD)/shacl/*.ttl))
KNOWLEDGE_FILES := $(sort $(wildcard $(KMS_BUILD)/knowledge/*.ttl))
SHACL_FILES := $(or $(SHACL_FILES),$(KMS_BUILD)/shacl/shacl.ttl)
KNOWLEDGE_FILES := $(or $(KNOWLEDGE_FILES),$(KMS_BUILD)/knowledge/knowledge.ttl)
MODEL := $(KMS_BUILD)/model-instance.jsonld
PYTHON := python3
LINTER := flake8
PIP := pip
OUTPUTDIR := output
# shacl2flink reads one file each for the shapes and the knowledge; several
# are merged first. Not into $(OUTPUTDIR): `make helm` ships that. One
# directory per package, named after its assembled form (one per package
# path, without spaces: assemble_kms.sh), so switching KMS never reuses
# another package's merge (#947).
MERGEDDIR := merged-kms/merged-$(notdir $(KMS_BUILD))
SHACL := $(if $(word 2,$(SHACL_FILES)),$(MERGEDDIR)/shacl.ttl,$(SHACL_FILES))
KNOWLEDGE := $(if $(word 2,$(KNOWLEDGE_FILES)),$(MERGEDDIR)/knowledge.ttl,$(KNOWLEDGE_FILES))
ifneq ($(PREPARED),)
SHACL := $(PREPARED)/merged/shacl.ttl
KNOWLEDGE := $(PREPARED)/merged/knowledge.ttl
endif
SQLITEDB := $(OUTPUTDIR)/database.db
SQLITE3 := sqlite3
HELM_DIR := ../../helm/charts/shacl
NAMESPACE := iff
ONTDIR := ../kms/ontology
CHECKPOINT ?= false
# How SPARQL constraints and rules are compiled: classic, one statement per query,
# or ladder (ALPHA), all queries as data for one fixed set of joins. See README.
SPARQL_ENGINE ?= classic
# The time horizon of the aggregates over attribute history (lib/horizon.py):
# AGGREGATE_HORIZON overrides flink.aggregateHorizon, AGGREGATE_VERSIONS
# flink.aggregateVersions (the most versions per attribute instance: an
# integer, or auto = table.exec.mini-batch.size / 10) of
# helm/common.yaml.
AGGREGATE_HORIZON ?=
AGGREGATE_VERSIONS ?=
COMMON_CONFIG_FILE = ../../helm/common.yaml
ENVIRONMENT_CONFIG_FILE = ../../helm/environment/default.yaml
FUSEKI_HOSTNAME = $$(cat $(ENVIRONMENT_CONFIG_FILE) | yq '.fuseki.externalHostname')
FUSEKI_REALM = $$(cat $(ENVIRONMENT_CONFIG_FILE) | yq '.fuseki.realms[0]')
FLINK_DATABASE = $$(cat $(COMMON_CONFIG_FILE) | yq '.flink.db.name')
FLINK_DATABASE_SERVICE = $$(cat $(COMMON_CONFIG_FILE) | yq '.db.teamId')-$$(cat $(COMMON_CONFIG_FILE) | yq '.db.clusterSvcPostfix')
FLINK_DATABASE_PORT = $$(cat $(COMMON_CONFIG_FILE) | yq '.db.svcPort')
FLINK_DATABASE_USER_NAME = $$(cat $(COMMON_CONFIG_FILE) | yq '.flink.db.writeUser')
FLINK_DATABASE_USER = $$(echo $(FLINK_DATABASE_USER_NAME) | tr '_' '-')

# Conditionally set CHECKPOINTVAR based on CHECKPOINT
ifeq ($(CHECKPOINT), true)
    CHECKPOINTSWITCH = -p
else
    CHECKPOINTSWITCH =
endif

# Conditionally set NOROCKSDBVAR based on NOROCKSDB
ifeq ($(NOROCKSDB), true)
    NOROCKSDBSWITCH = -d
else
    NOROCKSDBSWITCH =
endif

sqlite_files = $(OUTPUTDIR)/core.sqlite $(OUTPUTDIR)/ngsild.sqlite $(OUTPUTDIR)/rdf.sqlite $(OUTPUTDIR)/ngsild-models.sqlite $(OUTPUTDIR)/shacl-validation.sqlite

# The three files a build reads (tests/layouts).
kms-files:
	@echo SHACL=$(SHACL)
	@echo KNOWLEDGE=$(KNOWLEDGE)
	@echo MODEL=$(MODEL)

$(KMS_UNASSEMBLED)/%:
	@echo "KMS=$(KMS): no package to build from: it does not exist, or the SemForge SDK refused it (its reason is above; make setup installs the SDK)" >&2
	@exit 2

# The files a merge is made from, rewritten only when the list changes: a
# file removed from the package makes the merge again, as a changed or an
# added one does (#947).
$(MERGEDDIR)/knowledge.files: FORCE
	@mkdir -p $(MERGEDDIR)
	@printf '%s\n' $(KNOWLEDGE_FILES) > $@.tmp
	@if cmp -s $@.tmp $@; then rm -f $@.tmp; else mv $@.tmp $@; fi

$(MERGEDDIR)/shacl.files: FORCE
	@mkdir -p $(MERGEDDIR)
	@printf '%s\n' $(SHACL_FILES) > $@.tmp
	@if cmp -s $@.tmp $@; then rm -f $@.tmp; else mv $@.tmp $@; fi

# Sorted (KNOWLEDGE_FILES): the merge's blank-node labels and prefixes follow
# the file order.
$(MERGEDDIR)/knowledge.ttl: $(KNOWLEDGE_FILES) $(MERGEDDIR)/knowledge.files
	mkdir -p $(MERGEDDIR)
	$(PYTHON) merge_rdf.py $(KNOWLEDGE_FILES) > $@.tmp
	mv $@.tmp $@

$(MERGEDDIR)/shacl.ttl: $(SHACL_FILES) $(MERGEDDIR)/shacl.files
	mkdir -p $(MERGEDDIR)
	rdfpipe -i ttl -o ttl $(SHACL_FILES) > $@.tmp
	mv $@.tmp $@

FORCE:

build: $(SHACL) $(KNOWLEDGE) $(MODEL)
	@echo Build tables
	$(PYTHON) create_rdf_table.py $(KNOWLEDGE)
	$(PYTHON) create_core_tables.py
	${PYTHON} create_udfs.py
	$(PYTHON) create_ngsild_tables.py $(KAFKA_TOPICS)
	$(PYTHON) create_ngsild_models.py $(SHACL) $(KNOWLEDGE) $(MODEL)
	$(PYTHON) create_sql_checks_from_shacl.py $(CHECKPOINTSWITCH) $(NOROCKSDBSWITCH) --sparql-engine $(SPARQL_ENGINE) \
		$(if $(AGGREGATE_HORIZON),--aggregate-horizon $(AGGREGATE_HORIZON)) \
		$(if $(AGGREGATE_VERSIONS),--aggregate-versions $(AGGREGATE_VERSIONS)) \
		$(if $(filter 0 false,$(SHARED_JOINS)),--no-shared-joins) \
		$(SHACL) $(KNOWLEDGE)

# Which SPARQL expressions of the package cannot be compiled, and why, without a build.
check-queries: $(SHACL) $(KNOWLEDGE)
	$(PYTHON) check_queries.py $(SHACL) --knowledge $(KNOWLEDGE)

# Builds the chart. The tables are written by the deploy, and only when it
# replaces the validation (deploy_validation.sh, #1165): written under a
# running job, change data capture would hand it every row once more.
helm: export IFF_HELM=true
helm: build
	mkdir -p ${HELM_DIR}
	rm -rf ${HELM_DIR}/templates 
	cp -rf ${OUTPUTDIR} ${HELM_DIR}/templates
	rm -f ${HELM_DIR}/templates/*.sqlite ${HELM_DIR}/templates/*.postgres ${HELM_DIR}/templates/*.txt ${HELM_DIR}/templates/*.json ${HELM_DIR}/templates/core.yaml ${HELM_DIR}/templates/knowledge.yaml ${HELM_DIR}/templates/rdf-maps.yaml
	rm -f ${HELM_DIR}/templates/shacl-constraints*.yaml
	cp Chart.yaml ${HELM_DIR}

test: requirements-dev.txt
	$(PYTHON) -m pytest --cov . --cov-fail-under=80

lint: requirements-dev.txt
	$(LINTER)

setup: requirements.txt setup-dev
	$(PIP) install -r requirements.txt
	# The SemForge SDK, for packages with components (assemble_kms.sh). It pins
	# the same RDF stack as requirements.txt.
	$(PIP) install -e ../SemForge-SDK
	echo ".headers on" > ~/.sqliterc
	echo ".mode column" >> ~/.sqliterc
	echo ".load /usr/lib/sqlite3/pcre2.so" >> ~/.sqliterc

# update-rdf-cm: delete-rdf-cm
# 	kubectl -n $(NAMESPACE) create -f output/rdf-maps.yaml
# 	rm -f ${HELM_DIR}/templates/rdf-maps.yaml

#  delete-rdf-cm:
# 	kubectl -n $(NAMESPACE) delete configmap -l "shacl-data"="rdf-configmap"


setup-dev: requirements-dev.txt
	$(PIP) install -r requirements-dev.txt

test-sqlite:
	@echo Test with sqlite
	cat $(sqlite_files) | $(SQLITE3) $(SQLITEDB)
	echo "Alerts"
	echo ------------------------------------------------
	echo 'select * from alerts_bulk;'| sqlite3 ${SQLITEDB}
	echo "Inserts"
	echo ------------------------------------------------
	echo "select * from attributes_insert_filter;"| sqlite3 ${SQLITEDB}


test-sqlite-udf:
	@echo Test with sqlite
	for file in $(sqlite_files); do \
		${PYTHON} udf/sqlite3_insert.py $(SQLITEDB) $${file};\
	done
	echo "Alerts"
	echo ------------------------------------------------
	echo 'select * from alerts_bulk;'| sqlite3 ${SQLITEDB}
	echo "Inserts"
	echo ------------------------------------------------
	echo "select * from attributes_insert_filter;"| sqlite3 ${SQLITEDB}


test-sqlite-update:
	@echo Update model
	$(PYTHON) create_ngsild_models.py $(SHACL) $(KNOWLEDGE) $(MODEL)
	cat $(OUTPUTDIR)/ngsild-models.sqlite | $(SQLITE3) $(SQLITEDB)
	sleep 1
	cat $(OUTPUTDIR)/shacl-validation.sqlite | $(SQLITE3) $(SQLITEDB)


test-kms:
	@echo Test different kms setups
	cd tests/sql-tests && bash tests.sh

# A package with components builds from its assembled form: one built on
# kms/example, with an override and a rule of its own (tests/components).
test-components:
	@echo Test a package with components
	bash tests/components/test.sh

test-layouts:
	@echo Test the package layouts, built from the assembled form
	bash tests/layouts/test.sh

# Loads the Postgres files of the e2e KMS and of kms/example, built with each
# SPARQL engine, into a real Postgres, as the deploy does (#1364). The server
# comes from the PG* environment. SQLite takes any type in any column: an
# INSERT only Postgres refuses leaves its table empty on the platform, and the
# validation then raises nothing, without an error anywhere (#1176).
POSTGRES_LOAD_KMS := tests/e2e-kms ../kms/example
# The coverage of SPARQL_ENGINE=ladder (alpha) as Markdown, the semantics suite
# and the e2e KMS (tests/ladder_coverage.py): the Build workflow shows it.
LADDER_COVERAGE_DIR := $(CURDIR)/ladder-coverage
ladder-coverage:
	@rm -rf $(LADDER_COVERAGE_DIR) && mkdir -p $(LADDER_COVERAGE_DIR)
	@cd $(LADDER_COVERAGE_DIR) && $(PYTHON) $(CURDIR)/create_sql_checks_from_shacl.py --sparql-engine ladder \
		-c $(CURDIR)/../kms/example/context.jsonld $(CURDIR)/tests/e2e-kms/shacl.ttl \
		$(CURDIR)/tests/e2e-kms/knowledge.ttl > /dev/null 2>&1 \
		|| { echo "the e2e KMS does not build with SPARQL_ENGINE=ladder" >&2; exit 1; }
	@$(PYTHON) tests/ladder_coverage.py $(LADDER_COVERAGE_DIR)/output/sparql-coverage.json

test-postgres-load:
	@for engine in classic ladder; do for kms in $(POSTGRES_LOAD_KMS); do \
		dir=$$kms; \
		echo "Load the Postgres files of $$kms, SPARQL_ENGINE=$$engine"; \
		$(MAKE) -s build SPARQL_ENGINE=$$engine SHACL=$$dir/shacl.ttl KNOWLEDGE=$$dir/knowledge.ttl \
			MODEL=$$dir/model-instance.jsonld > /dev/null || exit 1; \
		$(PYTHON) tests/postgres_load.py $$(basename $$kms)-$$engine $(OUTPUTDIR) || exit 1; \
	done; done

# Lets Flink plan every validation statement of the e2e KMS, built with each
# SPARQL engine (the ladder with its fallback shapes on classic, #1401), with each
# environment's settings: default (RocksDB) and highthroughput (HashMap,
# #1271). A statement Flink can't plan otherwise shows only when a K8s shard
# deploys it, as DEPLOYMENT_FAILURE without the planner's message (#1236).
# The tables and views come from the operator's code, the settings and the
# statements from the rendered releases (tests/flink_plan/plan_sql.py); Flink
# 1.20's sql-client runs every statement as EXPLAIN, embedded in the image of
# FlinkSqlGateway/Dockerfile's stage plan (tests/flink_plan/run_plan.py). The
# check of the check: a statement with the reserved alias `one` must fail.
FLINK_PLAN_IMAGE ?= iff-flink-plan
FLINK_PLAN_HELMFILE ?= helmfile
FLINK_PLAN_ENVIRONMENTS := default highthroughput
# A SPARQL shape's target class with this many subclasses in the knowledge: a
# condition with one comparison per class overflowed the planner (#1324).
FLINK_PLAN_SUBCLASSES := 1000
FLINK_PLAN_SUBCLASSES_KMS := $(CURDIR)/e2e-kms-subclasses
FLINK_PLAN_DIR := $(CURDIR)/flink-plan
flink-plan-image:
	DOCKER_BUILDKIT=1 docker build -q --target plan -t $(FLINK_PLAN_IMAGE) ../../FlinkSqlGateway
test-flink-plan:
	@mkdir -p $(FLINK_PLAN_DIR)
	@echo "Check that the plan check fails on a statement Flink can't plan"
	@printf 'EXPLAIN SELECT 1 AS one;\n' > $(FLINK_PLAN_DIR)/known-failure.sql
	@echo '[{"label": "a reserved word as alias", "sql": "EXPLAIN SELECT 1 AS one"}]' \
		> $(FLINK_PLAN_DIR)/known-failure.sql.json
	@$(PYTHON) tests/flink_plan/run_plan.py $(FLINK_PLAN_DIR)/known-failure.sql --image $(FLINK_PLAN_IMAGE) \
		--expect-failure 'Encountered "one"'
	@(cd ../../helm && $(FLINK_PLAN_HELMFILE) -f helmfile.yaml -l app=sql-core template) \
		> $(FLINK_PLAN_DIR)/sql-core.yaml 2> $(FLINK_PLAN_DIR)/sql-core.err \
		|| { cat $(FLINK_PLAN_DIR)/sql-core.err; exit 1; }
	@for engine in classic ladder; do \
		dir=tests/e2e-kms; \
		$(MAKE) -s helm SPARQL_ENGINE=$$engine SHACL=$$dir/shacl.ttl KNOWLEDGE=$$dir/knowledge.ttl \
			MODEL=$$dir/model-instance.jsonld > /dev/null || exit 1; \
		for environment in $(FLINK_PLAN_ENVIRONMENTS); do \
			name=$(FLINK_PLAN_DIR)/$$engine-$$environment; \
			echo "Plan the validation of the e2e KMS, SPARQL_ENGINE=$$engine, environment $$environment"; \
			(cd ../../helm && $(FLINK_PLAN_HELMFILE) -f helmfile-shacl.yaml -e $$environment template) \
				> $$name.yaml 2> $$name.err || { cat $$name.err; exit 1; }; \
			$(PYTHON) tests/flink_plan/plan_sql.py $$name.yaml $(FLINK_PLAN_DIR)/sql-core.yaml -o $$name.sql \
				|| exit 1; \
			$(PYTHON) tests/flink_plan/run_plan.py $$name.sql --image $(FLINK_PLAN_IMAGE) || exit 1; \
		done; \
	done
	@echo "Write computed numbers in Flink as the SPARQL ladder writes them (#1209)"
	@$(PYTHON) tests/flink_plan/run_number_terms.py --image $(FLINK_PLAN_IMAGE) --workdir $(FLINK_PLAN_DIR)/number-terms
	@echo "Join the texts of several violated members in Flink, whatever their order (#1234)"
	@$(PYTHON) tests/flink_plan/run_member_texts.py --image $(FLINK_PLAN_IMAGE) --workdir $(FLINK_PLAN_DIR)/member-texts
	@echo "Run a sparql constraint with rdfs:subClassOf* inside FILTER NOT EXISTS in Flink (#1257)"
	@$(PYTHON) tests/flink_plan/run_query.py tests/flink_plan/state-value-not-exists.json --image $(FLINK_PLAN_IMAGE) \
		--workdir $(FLINK_PLAN_DIR)/state-value-not-exists
	@$(PYTHON) tests/e2e-kms/with_subclasses.py tests/e2e-kms $(FLINK_PLAN_SUBCLASSES_KMS) E2EQueryMachine $(FLINK_PLAN_SUBCLASSES)
	@for engine in classic ladder; do \
		dir=$(FLINK_PLAN_SUBCLASSES_KMS); \
		name=$(FLINK_PLAN_DIR)/$$engine-subclasses; \
		echo "Plan the validation of the e2e KMS with $(FLINK_PLAN_SUBCLASSES) subclasses of a SPARQL target class, SPARQL_ENGINE=$$engine"; \
		$(MAKE) -s helm SPARQL_ENGINE=$$engine SHACL=$$dir/shacl.ttl KNOWLEDGE=$$dir/knowledge.ttl \
			MODEL=$$dir/model-instance.jsonld > /dev/null || exit 1; \
		(cd ../../helm && $(FLINK_PLAN_HELMFILE) -f helmfile-shacl.yaml template) \
			> $$name.yaml 2> $$name.err || { cat $$name.err; exit 1; }; \
		$(PYTHON) tests/flink_plan/plan_sql.py $$name.yaml $(FLINK_PLAN_DIR)/sql-core.yaml -o $$name.sql \
			|| exit 1; \
		$(PYTHON) tests/flink_plan/run_plan.py $$name.sql --image $(FLINK_PLAN_IMAGE) || exit 1; \
	done


# Compile every shape the OPC UA generator emits. The kms-constraints fixtures
# cover its patterns with real data; this covers its actual output, so a
# generator that starts emitting something untranslatable fails here rather
# than the next time somebody tries it by hand.
# Validate every kms fixture with pyshacl as well and compare. The fixtures say
# what we EXPECTED; only an independent implementation can say what SHACL
# REQUIRES. Needs the fixture outputs, so it runs them with DEBUG=true first --
# that is what keeps the per-model testout files instead of deleting them.
test-pyshacl-compare:
	@echo Compare kms fixture results against pyshacl
	cd tests/sql-tests && DEBUG=true bash tests.sh > /dev/null 2>&1 || true
	cd tests/sql-tests && $(PYTHON) ../pyshacl-compare/compare.py .


# A package and its compacted form validate alike (openspec gh-1153-kms-compaction): compacted with the
# SemForge SDK, both built, the same output files except the rdf table's, no rdf row the source lacks and
# the same rows of everything its closure is built from, and the same SQLite alerts on the main model and
# every example (tests/compaction/compare.py). The CI job of the OPC UA packages runs it on those.
COMPACTION_KMS ?= tests/e2e-kms ../kms/example
test-compaction:
	@for kms in $(COMPACTION_KMS); do \
		echo "Compare $$kms with its compacted form"; \
		$(PYTHON) tests/compaction/compare.py --semforge "$(SEMFORGE)" --sqlite3 "$(SQLITE3)" "$$kms" || exit 1; \
	done


test-opcua-shapes:
	@echo Compile the shapes emitted by the opcua generator
	cd tests/opcua-shapes && bash test.sh


# The core rule set in a generated OPC UA package (openspec gh-1300-opcua-rulesets): the package opcua's
# `make kms-eurange-package` writes raises the EURange alert, and an override in a package that uses it switches
# the rule off alone. Needs the SemForge SDK; the opcua-kms-packages CI job runs it.
EURANGE_PACKAGE ?= ../kms/opcua-pumps-eurange

test-opcua-rulesets:
	@echo The core rule set in a generated OPC UA package
	SEMFORGE="$(SEMFORGE)" SQLITE3="$(SQLITE3)" bash tests/rulesets/test.sh "$(EURANGE_PACKAGE)"


disable-strimzi:
	kubectl -n $(NAMESPACE) scale deployment -l "strimzi.io/name=my-cluster-entity-operator" --replicas=0


enable-strimzi:
	kubectl -n $(NAMESPACE) scale deployment -l "strimzi.io/name=my-cluster-entity-operator" --replicas=1


# Deploys the package, fresh or over a running validation (#1165,
# specification shacl2flink/validation-deployment): the same package over the
# running job writes nothing and keeps the job; anything else replaces the
# validation through `make shacl-resync REPLACE=package`, with deploy-install
# as its install. See deploy_validation.sh.
# The deploy of the validation, as the KMS deployer Job runs it in the cluster
# (openspec gh-1328-kms-deployer).
validation-deploy: $(if $(PREPARED),,clean)
	@echo deploy helm package
	$(if $(PREPARED),bash ./prepared.sh restore '$(PREPARED)' '$(OUTPUTDIR)' '$(HELM_DIR)',make helm)
	NAMESPACE=$(NAMESPACE) ./deploy_validation.sh
	@# A dry run deploys nothing, so there is no deployment to test.
	@if [ "$(DRY_RUN)" = true ]; then echo "dry run: nothing deployed, nothing to test"; \
	else $(MAKE) test-flink-is-deployed; fi

# flink-deploy and flink-undeploy run the KMS deployer Job, the one deploy path
# (kms_deployer_run.sh): the package packed, or the loose SHACL, KNOWLEDGE and
# MODEL the e2e targets give, with the build settings; the Job's log and exit
# code. The Job runs validation-deploy or validation-undeploy.
KMS_DEPLOYER_FILES = $(if $(filter command line,$(origin SHACL)),SHACL_FILE=$(abspath $(SHACL)) KNOWLEDGE_FILE=$(abspath $(KNOWLEDGE)) MODEL_FILE=$(abspath $(MODEL)))
KMS_DEPLOYER_SETTINGS = NAMESPACE=$(NAMESPACE) SPARQL_ENGINE=$(SPARQL_ENGINE) CHECKPOINT=$(CHECKPOINT) \
	NOROCKSDB=$(NOROCKSDB) SHARED_JOINS=$(SHARED_JOINS) AGGREGATE_HORIZON=$(AGGREGATE_HORIZON) \
	AGGREGATE_VERSIONS=$(AGGREGATE_VERSIONS)

flink-deploy:
	$(KMS_DEPLOYER_SETTINGS) $(KMS_DEPLOYER_FILES) ./kms_deployer_run.sh validation deploy '$(KMS)'

# The install of a new package, run by the resync while no validation job
# reads the tables: the tables, then the release. The KafkaTopic resources are
# deleted while Strimzi's entity operator is held back, so that the topics
# themselves stay; `sync` recreates the statementset the resync's stop
# deleted, also when the chart is unchanged.
# The resync runs the two parts apart (RESYNC_INSTALL_TABLES): the tables
# while Core Services restarts, the chart, which creates the statementset,
# only after it reads again.
deploy-install:
	make deploy-install-tables
	make deploy-install-chart

deploy-install-tables:
	make submit-postgres-tables

deploy-install-chart:
	make disable-strimzi || echo "Can fail"
	kubectl -n $(NAMESPACE) delete -f output/ngsild-kafka.yaml --ignore-not-found || { $(MAKE) -C $(CURDIR) enable-strimzi; exit 1; }
	cd ../../helm && ./helmfile -f helmfile-shacl.yaml sync || { $(MAKE) -C $(CURDIR) enable-strimzi; exit 1; }
	make enable-strimzi


# Publish all existing entities again (a Debezium re-snapshot) once the
# deployed validation reads them, so that it validates them. Fails, and leaves
# Kafka Connect alone, when the validation doesn't run in time
# (VALIDATION_START_TIMEOUT, seconds).
# The prepared build (openspec gh-1328-kms-deployer, design 15): the package
# is assembled and built once, at its upload, and what a deploy reads goes to
# PREPARED_OUT (prepared.sh); `make validation-deploy PREPARED=<that>` uses it.
validation-prepare: clean
	@test -n "$(PREPARED_OUT)" || { echo "PREPARED_OUT names the directory to fill" >&2; exit 2; }
	make helm
	bash ./prepared.sh save '$(PREPARED_OUT)' '$(OUTPUTDIR)' '$(HELM_DIR)' '$(SHACL)' '$(KNOWLEDGE)'
	@# what a deploy of it compares with the kept fingerprint: a GUI tells
	@# unchanged from replace without a Job (gh-1328)
	FINGERPRINT_ONLY=true ./deploy_validation.sh > '$(PREPARED_OUT)/fingerprint'

restart-connect:
	NAMESPACE=$(NAMESPACE) ./restart_connect.sh


# Bring the SHACL alerts in Alerta in line with what the deployed validation
# finds now (shacl_resync.sh): mark the validation degraded, with REPLACE=fresh
# stop its job and empty the topics it reads back, close the SHACL alerts,
# reset Core Services, start the job again, re-snapshot, wait until that is
# processed and end the degraded state. REPLACE=checkpoint RESTORE_FROM=<path>
# is refused until the statementset can start from a checkpoint (#1042). Needs
# no KMS: it works on the deployed statementset; on a statementset without a
# state TTL, REPLACE=none runs as REPLACE=fresh. REPLACE=package, the
# replacement by a new package, is run by `make flink-deploy`, which passes
# the install of the package (#1165).
REPLACE ?= none
RESTORE_FROM ?=
# The resync works on the deployed package. A KMS= on its command line would
# suggest it switches to that package, which it doesn't: it refuses (#1195).
shacl-resync:
	@if [ "$(KMS_ORIGIN)" = "command line" ]; then \
		echo "shacl-resync works on the deployed package and takes no KMS. To deploy another package: make flink-deploy KMS=$(KMS)" >&2; \
		exit 2; \
	fi
	NAMESPACE=$(NAMESPACE) REPLACE=$(REPLACE) RESTORE_FROM=$(RESTORE_FROM) ./shacl_resync.sh


flink-undeploy:
	NAMESPACE=$(NAMESPACE) ./kms_deployer_run.sh validation undeploy

# Records the current image's build key in kms-deployer-prepared, where a GUI
# reads it. The chart's hook does this on every install or upgrade; an image
# pushed again under the same tag without a chart upgrade needs this target
# (helm/charts/kms-deployer/README.md).
kms-deployer-build-key:
	NAMESPACE=$(NAMESPACE) ./kms_deployer_run.sh package build-key

validation-undeploy:
	@echo undeploy helm package
	# A validation deployed before #1038 declares the platform's entity topic
	# without keep, and destroying it would delete the topic: refuse instead.
	cd ../../helm && bash ./check-release-keeps-topics.sh $(NAMESPACE) shacl iff.ngsild.entities iff.rdf
	cd ../../helm && ./helmfile -f helmfile-shacl.yaml destroy
	make test-flink-is-undeployed
	cd ../../helm && ./helmfile -f helmfile-shacl.yaml destroy # undeploy a scnd time to make sure that there are no kafkatopics left
	# No fingerprint is left for an undeployed validation (#1165).
	kubectl -n $(NAMESPACE) delete configmap shacl-validation-fingerprint --ignore-not-found
	make fuseki-undeploy-kms


test-flink-is-deployed:
	ln -fs ../../../../test/bats/lib tests/bats/lib || echo 'Bats framework not installed'
	cd tests/bats && bats test-shacl-flink-deployment
	rm tests/bats/lib


test-full-flink-deployment:
	@echo test deployment of helm package
	make helm
	make flink-deploy
	make flink-undeploy


# End-to-end test of the compiled pipeline against a live Flink.
#
# A standard platform install deploys NO shacl-validation, so this target owns
# the whole lifecycle: it compiles and deploys its own throwaway KMS, runs the
# bats suites against it, and undeploys again. The KMS in $(KMS) is never
# touched -- SHACL/KNOWLEDGE/MODEL are overridden for the sub-makes, which
# `make` forwards automatically because they are set on the command line.
#
# test-flink-deploy-e2e runs test-shacl-flink-deploy alone, on a platform
# with no validation deployed: an entity created before the first deployment
# must be validated after it, and so must the entities after a deployment over
# the running validation (#1114, #1165). It deploys seven times, about an hour,
# so it is a CI shard of its own (flink-deploy, #1202). test-kms-deployer
# then checks the KMS deployer Job itself (openspec gh-1328-kms-deployer): its
# chart and admission policy, the result, a dry run, the Lease, and the model
# target's safeguard.
#
# test-flink-e2e deploys the KMS once and runs the other suites against it.
# test-shacl-flink-e2e drives Kafka directly, so a failure there is Flink's or
# the generated SQL's; test-shacl-flink-scorpio-e2e drives the NGSI-LD API and
# reads Alerta, so a failure there is somewhere in Postgres, the bridges or
# the alert path. Run together they say not just "the SQL is right" but
# "deleting an entity closes its alert", which is the property operators
# depend on.
#
# test-shacl-flink-unitcode checks the unit rule of an attribute (#1276)
# through Scorpio, live values in iff.ngsild.attributes and Alerta, and again
# after its own `make shacl-resync REPLACE=fresh`.
#
# test-shacl-flink-resync runs last: it runs `make shacl-resync` without and
# with REPLACE=fresh against the same deployment and checks the alerts after
# each, and leaves the deployment for the teardown.
#
# The teardown of both must run even when the tests fail, otherwise a red
# build leaves a statementset behind and the next run inherits it.
#
# With SPARQL_ENGINE=ladder (alpha) test-flink-e2e deploys the same KMS, the
# shapes the ladder refuses on classic (#1401), and the suites expect the same
# alerts; test-shacl-flink-ladder checks that the job runs the ladder, joined as often
# as the build says. The deployer's Job builds in its own pod, so the same
# package is built here too, with the same settings (a build is
# reproducible), for the counts those two suites compare the job with.
E2E_KMS = $(CURDIR)/tests/e2e-kms
E2E_KMS_VARS = SHACL=$(E2E_KMS)/shacl.ttl KNOWLEDGE=$(E2E_KMS)/knowledge.ttl MODEL=$(E2E_KMS)/model-instance.jsonld

test-flink-e2e: export SPARQL_ENGINE := $(SPARQL_ENGINE)
test-flink-e2e:
	@echo deploy throwaway e2e KMS, SPARQL_ENGINE=$(SPARQL_ENGINE)
	$(MAKE) flink-deploy $(E2E_KMS_VARS); rc=$$?; \
		if [ $$rc -eq 0 ]; then \
			$(MAKE) build $(E2E_KMS_VARS) || rc=1; \
			ln -fs ../../../../test/bats/lib tests/bats/lib || echo 'Bats framework not installed'; \
			( cd tests/bats && bats test-shacl-flink-ladder test-shacl-flink-shared-joins test-shacl-flink-e2e test-shacl-flink-scorpio-e2e \
				test-shacl-flink-unitcode test-shacl-flink-resync test-shacl-flink-alert-timing ) || rc=1; \
			echo "the platform watchdog with the validation deployed"; \
			VALIDATION_DEPLOYED=true bats $(CURDIR)/../../test/bats/test-jobs/platform-watchdog.bats || rc=1; \
			rm -f tests/bats/lib; \
		fi; \
		$(MAKE) flink-undeploy $(E2E_KMS_VARS); \
		exit $$rc

test-flink-deploy-e2e:
	( cd tests/bats && bats test-shacl-flink-deploy test-kms-deployer ); rc=$$?; \
		$(MAKE) flink-undeploy $(E2E_KMS_VARS); \
		exit $$rc

# test-flink-throughput-e2e: the high-throughput profile (helm/README.md) on a
# platform installed with HELMFILE_ENVIRONMENT=highthroughput or
# highthroughput-ci, which the deploy of the validation takes from the
# environment as well. It deploys tests/e2e-kms, checks that the job runs as
# the profile says (test-shacl-flink-throughput/profile.bats), runs
# test-shacl-flink-scorpio-e2e, whose results must be those of the default
# profile, and then a short throughput smoke test (load.bats: RATE records/s
# into iff.ngsild.attributes for DURATION s, read within DRAIN_TIMEOUT s).
# The flink-throughput shard of K8s e2e runs it.
test-flink-throughput-e2e:
	@echo deploy throwaway e2e KMS with HELMFILE_ENVIRONMENT=$${HELMFILE_ENVIRONMENT:-default}
	$(MAKE) flink-deploy $(E2E_KMS_VARS); rc=$$?; \
		if [ $$rc -eq 0 ]; then \
			ln -fs ../../../../test/bats/lib tests/bats/lib || echo 'Bats framework not installed'; \
			( cd tests/bats && bats test-shacl-flink-throughput/profile.bats ) || rc=1; \
			( cd tests/bats && bats test-shacl-flink-scorpio-e2e ) || rc=1; \
			( cd tests/bats && bats test-shacl-flink-throughput/load.bats ) || rc=1; \
			rm -f tests/bats/lib; \
		fi; \
		$(MAKE) flink-undeploy $(E2E_KMS_VARS); \
		exit $$rc


test-flink-is-undeployed:
	@echo test undeployment of helm package
	ln -fs ../../../../test/bats/lib tests/bats/lib || echo 'Bats framework not installed'
	cd tests/bats && bats test-shacl-flink-undeploy
	rm tests/bats/lib

prepare-kms:
ifdef KMS_DIR
	@echo 'copy kms values from $(KMS_DIR) into $(KMS)'
	dest=$$(cd '$(KMS)' && pwd) && cd ../kms && cp $(KMS_DIR)/* "$$dest"/
else
	@echo No KMS_DIR defined, doing nothing
endif


ontology2kms:
	BASEURI=$$(cat ../../helm/common.yaml | yq '.ontology.baseUri') && \
		if [ -z "$(ONTDEBUG)" ]; then rm -rf $(ONTDIR); wget -r --no-parent  --directory-prefix=$(ONTDIR) -nd -A ttl,jsonld $${BASEURI}; else \
		echo Not updating local ontolgoy directory; fi
	@for ontology in $(ONTOLOGIES) base; do \
		echo "Processing $${ontology}"; \
		entitiesfile=$(ONTDIR)/$${ontology}_entities.ttl; \
		knowledgefile=$(ONTDIR)/$${ontology}_knowledge.ttl; \
		shaclfile=$(ONTDIR)/$${ontology}_shacl.ttl; \
		if [ -f "$${entitiesfile}" ]; then ontpattern=$${ontpattern}" $${entitiesfile}"; fi; \
		if [ -f "$${knowledgefile}" ]; then ontpattern=$${ontpattern}" $${knowledgefile}"; fi; \
		if [ -f "$${shaclfile}" ]; then shaclpattern=$${shaclpattern}" $${shaclfile}"; fi; \
	done; \
	/bin/bash -O extglob -c 'echo creating knowledge.ttl with $${ontpattern} $(ONTDIR)/!(*_shacl.ttl|*.html|*.jsonld|*.txt); rdfpipe -i ttl -o ttl $${ontpattern} $(ONTDIR)/!(*_shacl.ttl|*.html|*.jsonld|*.txt) > "$(KMS)/knowledge.ttl"'; \
	echo creating shacl.ttl with $${shaclpattern}; rdfpipe -i ttl -o ttl $${shaclpattern} > '$(KMS)/shacl.ttl'

# start-database-service:
# 	POD=$$(kubectl -n $(NAMESPACE) get ep $(FLINK_DATABASE_SERVICE)   -o jsonpath='{.subsets[0].addresses[0].targetRef.name}') && \
# 	kubectl -n $(NAMESPACE) port-forward pod/$${POD} $(FLINK_DATABASE_PORT):$(FLINK_DATABASE_PORT) &

# stop-database-service:
# 	killall -9 kubectl >/dev/null 2>&1 || echo "No database service found to stop"

submit-postgres-tables:
	@echo Create RDF table in database
	@FLINK_USER_SECRET=$$(kubectl -n $(NAMESPACE) get secrets | grep $(FLINK_DATABASE_USER) | cut -d " " -f 1) && \
	echo usersecret $${FLINK_USER_SECRET} from $(FLINK_DATABASE_USER) which is transformed from $(FLINK_DATABASE_USER_NAME) && \
	PGPASSWORD=$$(kubectl -n $(NAMESPACE) get secret $${FLINK_USER_SECRET} -o go-template='{{index .data "password" | base64decode}}') && \
	POD=$$(kubectl -n $(NAMESPACE) get ep $(FLINK_DATABASE_SERVICE) -o jsonpath='{.subsets[0].addresses[0].targetRef.name}') && \
	kubectl -n $(NAMESPACE) exec -i $${POD} -- bash -c "PGPASSWORD='$${PGPASSWORD}' PGSSLMODE=require psql -h localhost -U $(FLINK_DATABASE_USER_NAME) -d $(FLINK_DATABASE)" < $(OUTPUTDIR)/rdf.postgres && \
	kubectl -n $(NAMESPACE) exec -i $${POD} -- bash -c "PGPASSWORD='$${PGPASSWORD}' PGSSLMODE=require psql -h localhost -U $(FLINK_DATABASE_USER_NAME) -d $(FLINK_DATABASE)" < $(OUTPUTDIR)/ngsild.postgres && \
	kubectl -n $(NAMESPACE) exec -i $${POD} -- bash -c "PGPASSWORD='$${PGPASSWORD}' PGSSLMODE=require psql -h localhost -U $(FLINK_DATABASE_USER_NAME) -d $(FLINK_DATABASE)" < $(OUTPUTDIR)/shacl-constraints.postgres

# The KMS graphs go to Fuseki through the cluster (a port-forward to its
# service), as the SQL goes to Flink and the tables to Postgres: no ingress,
# no token. The graphs keep their names under the external hostname.
fuseki-deploy-kms: $(SHACL) $(KNOWLEDGE)
	@echo "Uploading shacl.ttl and knowledge.ttl to Fuseki"
	@REALM=$(FUSEKI_REALM) && \
	./fuseki_kms.sh deploy $(NAMESPACE) $${REALM} "http://$(FUSEKI_HOSTNAME)/$${REALM}" $(SHACL) $(KNOWLEDGE)


fuseki-undeploy-kms:
	@echo "Removing shacl.ttl and knowledge.ttl from Fuseki"
	@REALM=$(FUSEKI_REALM) && \
	./fuseki_kms.sh undeploy $(NAMESPACE) $${REALM} "http://$(FUSEKI_HOSTNAME)/$${REALM}" || \
	echo "WARNING: the KMS graphs could not be removed from Fuseki"


# clean keeps the assembled packages (merged-kms/assembled-*): validation-deploy
# runs clean before its nested `make helm`, which would assemble again. Their
# stamp (assemble_kms.sh) assembles a package again once a file of it changed.
# distclean removes them too.
clean:
	@rm -rf $(OUTPUTDIR)
	@find merged-kms -mindepth 1 -maxdepth 1 ! -name 'assembled-*' -exec rm -rf {} + 2>/dev/null || true

distclean: clean
	@rm -rf merged-kms

.PHONY: FORCE clean distclean validation-prepare kms-files test-layouts ladder-coverage test-postgres-load test-flink-plan flink-plan-image flink-deploy flink-undeploy kms-deployer-build-key validation-deploy validation-undeploy restart-connect deploy-install deploy-install-tables deploy-install-chart shacl-resync fuseki-deploy-kms fuseki-undeploy-kms test-flink-e2e test-flink-deploy-e2e test-flink-throughput-e2e test-opcua-shapes test-pyshacl-compare test-components

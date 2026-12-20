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

PYTHON := venv/bin/python
PIP := venv/bin/pip
LINTER := venv/bin/flake8

setup: venv
	$(PIP) install -q -r requirements.txt -r requirements-dev.txt
	# Editable install so `semforge` imports regardless of the working
	# directory. The language server is launched with the folder the user
	# opened as its cwd, so an uninstalled package fails there while working
	# fine from a terminal inside this directory.
	$(PIP) install -q -e .

venv:
	python3 -m venv venv

test:
	$(PYTHON) -m pytest --cov semforge --cov-fail-under=80

# The command reference, docs/commands.md, from the CLI's own help (#1564). A
# unit test fails when it differs from the CLI: after changing a command's help
# or options, run this and commit the file.
docs:
	$(PYTHON) -m semforge.cli.reference > docs/commands.md

# The extension in a real VS Code, on a throwaway copy of the kms corpus.
# Downloads VS Code once into vscode/.vscode-test; needs a display (a desktop,
# WSLg, or xvfb-run make test-e2e).
test-e2e:
	cd vscode && npm install --no-audit --no-fund && npm run test:e2e

lint:
	$(LINTER) semforge tests

# Verify and test every KMS package in semantic-model/kms (openspec
# gh-939-kms-package): a package that fails verification -- including a
# published version whose content changed -- fails, and so does an example
# that does not meet its expectations. Coverage is reported for a draft and
# enforced only for a published version.
#
# The release record is append-only (openspec gh-942-append-only-release-record):
# each package's .kms/releases.yaml is compared with the one at KMS_AGAINST,
# a git ref, and removing or changing an entry published there fails. CI sets
# it to the pull request's base branch; an empty value skips the comparison.
KMS_DIR := ../kms
KMS_AGAINST ?= origin/main
kms-check:
	@packages=$$($(PYTHON) -m semforge packages $(KMS_DIR) --format paths); \
	test -n "$$packages" || { echo "no KMS packages in $(KMS_DIR)"; exit 1; }; \
	for package in $$packages; do \
		echo "== $$package"; \
		$(PYTHON) -m semforge verify --tests $(if $(KMS_AGAINST),--against "$(KMS_AGAINST)") "$$package" || exit 1; \
	done

clean:
	rm -rf venv .pytest_cache .coverage

.PHONY: setup test test-e2e lint clean kms-check docs

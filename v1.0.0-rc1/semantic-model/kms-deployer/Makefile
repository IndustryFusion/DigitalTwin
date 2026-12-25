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
# The KMS deployer's Job (openspec gh-1328-kms-deployer). The image is built
# from the repository root (Dockerfile, docker-compose.yml service kms-deployer).

PYTHON ?= python3
PIP ?= pip

setup:
	$(PIP) install -e ../SemForge-SDK -r requirements-dev.txt

lint:
	$(PYTHON) -m flake8 --max-line-length 120 kms_deployer tests

test:
	$(PYTHON) -m pytest -q --cov=kms_deployer --cov-report=term-missing --cov-fail-under=80

.PHONY: setup lint test

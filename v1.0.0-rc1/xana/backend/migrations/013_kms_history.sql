--
-- Copyright (c) 2026 IndustryFusion Foundation
--
-- Licensed under the Apache License, Version 2.0 (the "License");
-- you may not use this file except in compliance with the License.
-- You may obtain a copy of the License at
--
--   http://www.apache.org/licenses/LICENSE-2.0
--
-- Unless required by applicable law or agreed to in writing, software
-- distributed under the License is distributed on an "AS IS" BASIS,
-- WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
-- See the License for the specific language governing permissions and
-- limitations under the License.

-- The history of KMS actions (kms-deploy-api): every deploy, undeploy and import an operator asks for, also the
-- refused ones and those whose Job could not start. When, who (the operator's username; `xana` when no operator asked),
-- the action and its target, whether it was a dry run, the package (name, version, digest; for an undeploy the one the
-- validation held), the deployer's Job when one was started, the result (running, ok, failed, refused) with a short
-- reason, and when it ended. Never a token or a request body.
CREATE TABLE IF NOT EXISTS kms_history (
    id              BIGSERIAL PRIMARY KEY,
    at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    operator        TEXT NOT NULL,
    action          TEXT NOT NULL,
    target          TEXT NOT NULL,
    dry_run         BOOLEAN NOT NULL,
    package_name    TEXT,
    package_version TEXT,
    package_digest  TEXT,
    job             TEXT,
    result          TEXT NOT NULL,
    reason          TEXT,
    finished_at     TIMESTAMPTZ
);

-- Read newest first, and pruned whenever an entry is added (KMS_HISTORY_MAX_ENTRIES, KMS_HISTORY_MAX_AGE_DAYS):
-- both walk this index.
CREATE INDEX IF NOT EXISTS kms_history_newest ON kms_history (at DESC, id DESC);
CREATE INDEX IF NOT EXISTS kms_history_job ON kms_history (job) WHERE job IS NOT NULL;

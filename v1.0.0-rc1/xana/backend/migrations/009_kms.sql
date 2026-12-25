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
--

-- KMS packages uploaded for the platform's deployer, and every action started with them.
CREATE TABLE IF NOT EXISTS kms_packages (
    digest      TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    version     TEXT NOT NULL,
    format      INTEGER NOT NULL,
    size        BIGINT NOT NULL,
    content     BYTEA NOT NULL,
    uploaded_by TEXT,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS kms_actions (
    job             TEXT PRIMARY KEY,
    target          TEXT NOT NULL,
    action          TEXT NOT NULL,
    dry_run         BOOLEAN NOT NULL,
    package_name    TEXT,
    package_version TEXT,
    package_digest  TEXT,
    requested_by    TEXT,
    requested_at    TIMESTAMPTZ NOT NULL,
    outcome         TEXT,
    exit_code       INTEGER,
    result          JSONB,
    finished_at     TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS kms_actions_requested_at ON kms_actions (requested_at DESC);

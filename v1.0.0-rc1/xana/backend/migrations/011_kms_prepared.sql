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

-- A package's build, prepared by the deployer's verify Job at upload and fetched by its deploy Jobs; it goes with
-- the package. The deployer checks its integrity (ConfigMap kms-deployer-prepared); XANA only keeps it.
CREATE TABLE IF NOT EXISTS kms_builds (
    digest    TEXT PRIMARY KEY REFERENCES kms_packages (digest) ON DELETE CASCADE,
    build_key TEXT NOT NULL,
    content   BYTEA NOT NULL,
    size      BIGINT NOT NULL,
    stored_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The deployer's build key when an action was started: a preparation that failed for the current key is not
-- started again by itself.
ALTER TABLE kms_actions ADD COLUMN IF NOT EXISTS build TEXT;

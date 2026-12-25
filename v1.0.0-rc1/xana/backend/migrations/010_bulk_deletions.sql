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

-- Every "Delete by type" in the Data Explorer: who asked, when, the types with the count the operator
-- confirmed (`expected`, null when none was shown) and the count deleted (null for a type not reached
-- because the deletion failed first), the total deleted, and the outcome.
CREATE TABLE IF NOT EXISTS bulk_deletions (
    id            BIGSERIAL PRIMARY KEY,
    at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    requested_by  TEXT,
    types         JSONB NOT NULL,
    total         INTEGER NOT NULL,
    outcome       TEXT NOT NULL,
    message       TEXT
);

CREATE INDEX IF NOT EXISTS bulk_deletions_at ON bulk_deletions (at DESC);

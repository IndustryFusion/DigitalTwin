//
// Copyright (c) 2026 IndustryFusion Foundation
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//   http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//

/** Whose data an item of a data request holds: the entities' IDs, or that there are none. Nothing when not known. */
export default function SharedEntities({ entities }) {
  if (!entities) return null
  if (entities.length === 0) return <p className="muted">No entity is linked to this machine, so the file would be empty.</p>
  return <ul className="shared-entities" aria-label="Entities whose data is sent">{entities.map((id) => <li key={id} className="mono">{id}</li>)}</ul>
}

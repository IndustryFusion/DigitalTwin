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

import { useCallback, useEffect, useState } from 'react'

/**
 * Panes of a screen, each with its own address `#<id>` (the System screen, the Flink area): `paneReader` reads the
 * pane an address names, `usePane` keeps it in step with Back, Forward and reload.
 */

/** The reader of a screen's addresses: the pane the address names (an alias names the pane it stands for), or the first. */
export function paneReader(ids, aliases = {}) {
  return (hash) => {
    const id = decodeURIComponent(String(hash ?? '').replace(/^#/, '')).toLowerCase()
    const known = aliases[id] ?? id
    return ids.includes(known) ? known : ids[0]
  }
}

/** The pane in the address's fragment, kept in step with back and forward; choosing one adds a history entry. */
export function usePane(paneOf) {
  const [pane, setPane] = useState(() => paneOf(window.location.hash))
  useEffect(() => {
    const sync = () => setPane(paneOf(window.location.hash))
    window.addEventListener('hashchange', sync)
    window.addEventListener('popstate', sync)
    return () => {
      window.removeEventListener('hashchange', sync)
      window.removeEventListener('popstate', sync)
    }
  }, [paneOf])
  const choose = useCallback((id) => {
    if (id !== paneOf(window.location.hash)) {
      window.history.pushState(null, '', `${window.location.pathname}${window.location.search}#${id}`)
    }
    setPane(id)
  }, [paneOf])
  return [pane, choose]
}

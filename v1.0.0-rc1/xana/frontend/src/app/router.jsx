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

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

/**
 * Small History-API router. Every area and selected item has its own URL;
 * the route table is flat, so a routing library is not needed.
 */
export const ROUTES = [
  { area: 'dashboard', pattern: '/' },
  { area: 'incidents', pattern: '/incidents' },
  { area: 'incidents', pattern: '/incidents/:runId' },
  { area: 'history', pattern: '/history' },
  { area: 'history', pattern: '/history/:incidentId' },
  { area: 'explorer', pattern: '/explorer' },
  { area: 'explorer', pattern: '/explorer/:entityId' },
  { area: 'alerts', pattern: '/alerts' },
  { area: 'alerts', pattern: '/alerts/:alertId' },
  { area: 'dataspace', pattern: '/dataspace' },
  { area: 'flink', pattern: '/flink' },
  { area: 'system', pattern: '/system' },
  { area: 'users', pattern: '/users' },
  { area: 'signin', pattern: '/signin' },
]

/** Main navigation entries, in display order. */
export const NAV_ITEMS = [
  { area: 'dashboard', label: 'Dashboard', path: '/' },
  { area: 'incidents', label: 'Active incidents', path: '/incidents' },
  { area: 'explorer', label: 'Data explorer', path: '/explorer' },
  { area: 'alerts', label: 'Alerts', path: '/alerts' },
  { area: 'history', label: 'Incident history', path: '/history' },
  { area: 'dataspace', label: 'Dataspace', path: '/dataspace' },
  { area: 'flink', label: 'Flink', path: '/flink' },
  { area: 'system', label: 'System', path: '/system' },
  // Only for an operator the session status names a tenant superuser (see `navItems`).
  { area: 'users', label: 'Users', path: '/users', onlyFor: 'manageUsers' },
]

/** The navigation entries for this session: Users only for a tenant superuser, never with sign-in off. */
export function navItems({ session, authEnabled } = {}) {
  const mayManageUsers = Boolean(authEnabled && session?.valid && session?.mayManageUsers)
  return NAV_ITEMS.filter((item) => item.onlyFor !== 'manageUsers' || mayManageUsers)
}

const enc = encodeURIComponent

/** Builders for every URL the UI links to. */
export const paths = {
  dashboard: () => '/',
  incidents: () => '/incidents',
  run: (runId) => `/incidents/${enc(runId)}`,
  newIncident: (machineId, issue) => `/incidents?new=1${machineId ? `&machine=${enc(machineId)}` : ''}${issue ? `&issue=${enc(issue)}` : ''}`,
  activeIncidentsFor: (machineId) => `/incidents?machine=${enc(machineId)}`,
  history: () => '/history',
  incident: (incidentId) => `/history/${enc(incidentId)}`,
  historyFor: (machineId) => `/history?machine=${enc(machineId)}`,
  explorer: () => '/explorer',
  // `levels`: an attribute and the sub-attributes below it, which the explorer opens and shows.
  entity: (entityId, levels) => `/explorer/${enc(entityId)}${levels?.length ? `?focus=${enc(JSON.stringify(levels))}` : ''}`,
  alerts: () => '/alerts',
  alert: (alertId) => `/alerts/${enc(alertId)}`,
  dataspace: () => '/dataspace',
  flink: () => '/flink',
  system: () => '/system',
  users: () => '/users',
}

/** Matches a pathname against the route table: `{ area, params }` or null. */
export function matchRoute(pathname) {
  const parts = splitPath(pathname)
  for (const route of ROUTES) {
    const pattern = splitPath(route.pattern)
    if (pattern.length !== parts.length) continue
    const params = {}
    let ok = true
    for (let i = 0; i < pattern.length; i++) {
      if (pattern[i].startsWith(':')) {
        try { params[pattern[i].slice(1)] = decodeURIComponent(parts[i]) } catch { ok = false; break }
      } else if (pattern[i] !== parts[i]) { ok = false; break }
    }
    if (ok) return { area: route.area, params }
  }
  return null
}

function splitPath(path) {
  return path.split('/').filter(Boolean)
}

const RouterContext = createContext(null)

function currentLocation() {
  return { pathname: window.location.pathname, search: window.location.search }
}

/*
 * How the current address was reached: `load` (opened or reloaded), `push` (a link or a navigation in an
 * area), `return` (the main navigation's entry, which goes back to an area's last place) or `pop` (the
 * browser's back and forward). Areas that keep their place restore it on `return` and `pop`.
 */
let lastNavigation = 'load'

/** The kind of the navigation that reached the current address. */
export const navigationKind = () => lastNavigation

/** Whether a navigation of this kind goes back to a kept place: the main navigation's entries, back and forward. */
export const isReturn = (kind) => kind === 'return' || kind === 'pop'

export function RouterProvider({ children }) {
  const [location, setLocation] = useState(() => {
    // A new router is a new page: opened or reloaded.
    lastNavigation = 'load'
    return currentLocation()
  })

  useEffect(() => {
    const onPop = () => {
      lastNavigation = 'pop'
      setLocation(currentLocation())
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  /**
   * Goes to `to`. Moving to another area starts at the top of the page;
   * within an area (selecting an item, changing a filter) the page keeps its
   * scroll position. `scroll: true | false` overrides this. `kind: 'return'`
   * marks a return to an area's last place (the main navigation's entries).
   */
  const navigate = useCallback((to, { replace = false, scroll, kind = 'push' } = {}) => {
    const url = new URL(to, window.location.origin)
    const next = { pathname: url.pathname, search: url.search }
    const toTop = scroll ?? matchRoute(url.pathname)?.area !== matchRoute(window.location.pathname)?.area
    lastNavigation = kind
    if (replace) window.history.replaceState(null, '', to)
    else window.history.pushState(null, '', to)
    setLocation(next)
    if (toTop) window.scrollTo?.(0, 0)
  }, [])

  const value = useMemo(() => {
    const match = matchRoute(location.pathname)
    return {
      ...location,
      area: match?.area ?? null,
      params: match?.params ?? {},
      query: Object.fromEntries(new URLSearchParams(location.search)),
      navigate,
    }
  }, [location, navigate])

  return <RouterContext.Provider value={value}>{children}</RouterContext.Provider>
}

export function useRoute() {
  const ctx = useContext(RouterContext)
  if (!ctx) throw new Error('useRoute must be used inside RouterProvider')
  return ctx
}

/** In-app link: plain anchor for the browser, client-side navigation on click. */
export function Link({ to, kind, onClick, children, ...props }) {
  const { navigate } = useRoute()
  function handleClick(e) {
    onClick?.(e)
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    e.preventDefault()
    navigate(to, { kind })
  }
  return <a href={to} onClick={handleClick} {...props}>{children}</a>
}

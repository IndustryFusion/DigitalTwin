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

import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { useData } from '../../data/useData'
import { entityLabel, explorerAccess } from '../../app/EntityRef'
import { useDataAccess } from '../../app/session'
import { Link, paths, useRoute } from '../../app/router'
import { useRevealOnChange } from '../../app/reveal'
import { rememberPath } from '../../app/lastPath'
import { Button, Card, DataView, EmptyState, StatusBadge, useToast } from '../../ui/components'
import { ContextMenu, isMenuKey, LONG_PRESS_MS, menuPointFor } from '../../ui/ContextMenu'
import { copyText } from '../../ui/clipboard'
import { formatAge } from '../../ui/format'
import { SEVERITY_ORDER } from '../../ui/status'
import { useCopy } from '../explorer/Iri'
import { keepResults, keepScroll, keepSelection, keptResults, keptScroll, keptSelection } from './kept'
import AlertActionDialog from './AlertActionDialog'
import AlertDetail from './AlertDetail'
import { ACTIONS, actionInfo, actionsFor, alertPath, alertsPath, readFilters, SORTS, STATUS_FILTERS, toRequest } from './model'
import './alerts.css'

export const REFRESH_KEY = 'xana.alerts.refreshMs'
export const REFRESH_OPTIONS = [
  { value: 0, label: 'Off' },
  { value: 1_000, label: '1 s' },
  { value: 10_000, label: '10 s' },
  { value: 30_000, label: '30 s' },
  { value: 60_000, label: '1 min' },
]
const DEFAULT_REFRESH = 30_000

/** What the operator chose, or null. */
function readChosenRefresh() {
  const raw = localStorage.getItem(REFRESH_KEY)
  const stored = Number(raw)
  return raw !== null && REFRESH_OPTIONS.some((o) => o.value === stored) ? stored : null
}

/** The refresh options, with the configured default among them. */
function refreshOptions(configured) {
  if (configured == null || REFRESH_OPTIONS.some((o) => o.value === configured)) return REFRESH_OPTIONS
  return [...REFRESH_OPTIONS, { value: configured, label: `${configured / 1000} s` }].sort((a, b) => a.value - b.value)
}

/** Number of alerts per severity for the current filter; selecting one filters by it. */
function SeveritySummary({ counts, selected, onSelect }) {
  const severities = SEVERITY_ORDER.filter((s) => counts[s] || s === selected)
  return (
    <div className="severity-summary" role="group" aria-label="Alerts by severity">
      {severities.length === 0 && <span className="muted">No alerts for this filter.</span>}
      {severities.map((s) => (
        <button
          key={s} type="button" className="severity-summary__item" aria-pressed={selected === s}
          onClick={() => onSelect(selected === s ? '' : s)}
        >
          <StatusBadge kind="severity" value={s} />
          <strong>{counts[s] ?? 0}</strong>
        </button>
      ))}
    </div>
  )
}

function Filters({ filters, onChange, refreshMs, options, onRefreshMs, onRefresh }) {
  const environments = useData('alerts', 'listEnvironments')
  const services = useData('alerts', 'listServices')
  const ids = { status: useId(), env: useId(), service: useId(), text: useId(), sort: useId(), refresh: useId() }
  const set = (key) => (e) => onChange({ ...filters, [key]: e.target.value }, key === 'text')
  return (
    <div className="alert-filters">
      <div className="field">
        <label className="field__label" htmlFor={ids.status}>Status</label>
        <select id={ids.status} value={filters.status} onChange={set('status')}>
          {!STATUS_FILTERS.some((s) => s.value === filters.status) && <option value={filters.status}>{filters.status}</option>}
          {STATUS_FILTERS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
        </select>
      </div>
      <div className="field">
        <label className="field__label" htmlFor={ids.env}>Environment</label>
        <select id={ids.env} value={filters.environment} onChange={set('environment')}>
          <option value="">All environments</option>
          {(environments.data ?? []).map((e) => <option key={e} value={e}>{e}</option>)}
        </select>
      </div>
      <div className="field">
        <label className="field__label" htmlFor={ids.service}>Service</label>
        <select id={ids.service} value={filters.service} onChange={set('service')}>
          <option value="">All services</option>
          {(services.data ?? []).map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </div>
      <div className="field alert-filters__text">
        <label className="field__label" htmlFor={ids.text}>Search</label>
        <input id={ids.text} type="search" value={filters.text} onChange={set('text')} placeholder="Resource, event, text…" />
      </div>
      <div className="field">
        <label className="field__label" htmlFor={ids.sort}>Order</label>
        <select id={ids.sort} value={filters.sort} onChange={set('sort')}>
          {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
        </select>
      </div>
      <div className="field">
        <label className="field__label" htmlFor={ids.refresh}>Automatic refresh</label>
        <select id={ids.refresh} value={refreshMs} onChange={(e) => onRefreshMs(Number(e.target.value))}>
          {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      </div>
      <Button onClick={onRefresh}>Refresh now</Button>
    </div>
  )
}

/** Outcome of the last action, per alert. */
function ActionResults({ outcome, onDismiss }) {
  const info = actionInfo(outcome.action)
  const failed = outcome.results.filter((r) => !r.ok)
  return (
    <section className="card action-results" aria-labelledby="action-results-title">
      <header className="card__header">
        <h2 id="action-results-title" className="card__title">{info.label}: {outcome.results.length - failed.length} succeeded, {failed.length} failed</h2>
        <Button size="sm" variant="ghost" onClick={onDismiss}>Dismiss</Button>
      </header>
      <div className="card__body">
        <ul className="plain-list" role="status">
          {outcome.results.map((r) => (
            <li key={r.id}>
              <span className="mono">{r.id}</span>:{' '}
              {r.ok ? <>{info.done}, now <StatusBadge kind="alert" value={r.status} /></> : <span className="field__error">failed: {r.reason}</span>}
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}

/**
 * Alerts area: severity summary, filters (kept in the URL), the alert list
 * with selection and bulk actions, and the selected alert's detail.
 */
export default function Alerts() {
  const { params, query, pathname, search, navigate } = useRoute()
  const access = useDataAccess()
  const filters = readFilters(query)
  const selectedAlert = params.alertId ?? null
  const [chosenRefresh, setChosenRefresh] = useState(readChosenRefresh)
  const settings = useData('alerts', 'getAlertSettings')
  const configuredRefresh = settings.data ? settings.data.refreshIntervalS * 1000 : null
  const refreshMs = chosenRefresh ?? configuredRefresh ?? DEFAULT_REFRESH
  const [refreshKey, setRefreshKey] = useState(0)
  const [selection, setSelection] = useState(keptSelection)
  const [failures, setFailures] = useState({})
  const [pending, setPending] = useState(null)
  const [outcome, setOutcome] = useState(null)
  const [menu, setMenu] = useState(null)
  const detailRef = useRef(null)
  useRevealOnChange(detailRef, selectedAlert ?? '')

  // Side by side, opening the detail narrows the table; keep the selected row in view.
  useEffect(() => {
    if (!selectedAlert || !window.matchMedia?.('(min-width: 900px)').matches) return
    document.querySelector(`tr[data-alert="${CSS.escape(selectedAlert)}"]`)?.scrollIntoView?.({ block: 'nearest' })
  }, [selectedAlert])
  const closeMenu = useCallback(() => setMenu(null), [])
  const notify = useToast()
  const copy = useCopy()
  const request = toRequest(filters)
  const resultsKey = JSON.stringify(request)
  const result = useData('alerts', 'listAlerts', [request], { refreshMs, refreshKey, initial: keptResults(resultsKey) })

  // Back from another area, the page is as it was left: the navigation returns to this address
  // (filters, open alert), and the checked rows, the last list and the scroll position are kept.
  const address = useRef(`${pathname}${search}`)
  address.current = `${pathname}${search}`
  useEffect(() => { rememberPath('alerts', `${pathname}${search}`) }, [pathname, search])
  useEffect(() => { keepSelection(selection) }, [selection])
  // Keep a list only as the answer to its own request: while a new filter loads, the data is still the old one.
  const answered = useRef(resultsKey)
  answered.current = resultsKey
  useEffect(() => { if (result.status === 'success') keepResults(answered.current, result.data) }, [result.status, result.data])
  useLayoutEffect(() => {
    // Only back at the address it was kept for; a link to another filter or alert starts at its own place.
    // Kept under the address current when the area is left, which filters change while it stays open.
    const y = keptScroll(address.current)
    if (y != null) requestAnimationFrame(() => window.scrollTo?.(0, y))
    return () => keepScroll(address.current, window.scrollY)
  }, [])
  const refresh = useCallback(() => setRefreshKey((k) => k + 1), [])

  // An alert that ends leaves the list, and so does its detail, unless the filter lists its new status.
  // Keyboard focus that was in the closed detail goes to the list, never away from anything else.
  const layoutRef = useRef(null)
  const focusList = useRef(false)
  // An action dialog opened for the alert shown keeps the detail while it is open: the dialog says that the
  // alert has ended and offers only to close, and the detail closes with it (#151). A bulk dialog doesn't.
  const endDetail = (status, hadFocus) => {
    if (status && request.status.includes(status)) return false
    if (pending?.forShown && pending.ids[0] === selectedAlert) {
      setPending((p) => p && { ...p, ended: { status } })
      return true
    }
    focusList.current = hadFocus
    navigate(alertsPath(filters), { replace: true })
    return true
  }
  function closeDialog() {
    const ended = pending?.ended
    setPending(null)
    if (ended) {
      focusList.current = true
      navigate(alertsPath(filters), { replace: true })
    }
  }
  useEffect(() => {
    if (selectedAlert || !focusList.current) return
    focusList.current = false
    const active = document.activeElement
    if (!active || active === document.body || !active.isConnected) layoutRef.current?.querySelector('.alert-list')?.focus({ preventScroll: true })
  }, [selectedAlert])

  const changeFilters = (next, typing) => navigate(selectedAlert ? alertPath(selectedAlert, next) : alertsPath(next), { replace: typing })

  function changeRefresh(value) {
    setChosenRefresh(value)
    localStorage.setItem(REFRESH_KEY, String(value))
  }

  function done({ action, results }) {
    setOutcome({ action, results })
    setSelection(results.filter((r) => !r.ok).map((r) => r.id))
    setFailures(Object.fromEntries(results.filter((r) => !r.ok).map((r) => [r.id, r.reason])))
    refresh()
  }

  const toggle = (id) => setSelection((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]))
  const counts = result.data?.bySeverity ?? {}
  const single = selection.length === 1 ? result.data?.alerts.find((a) => a.id === selection[0]) : null

  /** Everything the operator can do from one alert, most direct first. */
  function menuItems(alert) {
    return [
      { label: 'Start new incident', primary: true, onSelect: () => navigate(paths.newIncident(alert.resource, alert.text)) },
      { label: 'Open details', onSelect: () => navigate(alertPath(alert.id, filters)) },
      { label: 'Open resource in the data explorer', onSelect: () => navigate(paths.entity(alert.resource)), ...explorerAccess(access) },
      { label: 'Show active incidents', onSelect: () => navigate(paths.activeIncidentsFor(alert.resource)) },
      { label: 'Show incident history', onSelect: () => navigate(paths.historyFor(alert.resource)) },
      { separator: true },
      ...actionsFor(alert.status).map((a) => ({
        label: `${a.label}…`,
        onSelect: () => setPending({ action: a.action, ids: [alert.id], forShown: alert.id === selectedAlert }),
      })),
      { separator: true },
      {
        label: 'Copy resource IRI',
        onSelect: () => copy(alert.resource, alert.resource),
      },
      {
        label: 'Copy alert ID',
        onSelect: async () => {
          const ok = await copyText(alert.id)
          notify(ok ? `Copied ${alert.id}` : 'Could not copy to the clipboard.', ok ? 'success' : 'danger')
        },
      },
    ]
  }

  return (
    <section className="page alerts" aria-labelledby="page-title">
      <div className="page__header">
        <h1 id="page-title">Alerts</h1>
        {result.data && <p className="muted">{result.data.total} {result.data.total === 1 ? 'alert matches' : 'alerts match'} the filter</p>}
      </div>

      {result.data?.searchLimited && (
        <p className="muted" role="status">
          Only the first {result.data.searched} alerts of this filter were searched, so there may be more matches, and the numbers here count only those. Narrow the status, environment or service.
        </p>
      )}

      <SeveritySummary counts={counts} selected={filters.severity} onSelect={(severity) => changeFilters({ ...filters, severity })} />
      <Filters filters={filters} onChange={changeFilters} refreshMs={refreshMs} options={refreshOptions(configuredRefresh)} onRefreshMs={changeRefresh} onRefresh={refresh} />

      {outcome && <ActionResults outcome={outcome} onDismiss={() => setOutcome(null)} />}

      {selection.length > 0 && (
        <div className="bulk-bar" role="region" aria-label="Selected alerts">
          <strong>{selection.length} selected</strong>
          {single && <Link to={paths.newIncident(single.resource, single.text)} className="btn btn--primary btn--sm">Start new incident</Link>}
          {ACTIONS.map((a) => <Button key={a.action} size="sm" onClick={() => setPending({ action: a.action, ids: selection })}>{a.label}…</Button>)}
          <Button size="sm" variant="ghost" onClick={() => { setSelection([]); setFailures({}) }}>Clear selection</Button>
        </div>
      )}

      <div ref={layoutRef} className={`alerts__layout${selectedAlert ? ' alerts__layout--detail' : ''}`}>
        <Card title="Alert list" className="alert-list" tabIndex={-1}>
          <DataView
            result={result}
            errorTitle="Could not load alerts"
            isEmpty={(data) => data.alerts.length === 0}
            empty={<EmptyState title="No alerts match the current filter.">Change the status, severity, environment, service or search.</EmptyState>}
          >
            {(data) => (
              <AlertTable
                alerts={data.alerts} filters={filters} selected={selectedAlert}
                selection={selection} failures={failures} onToggle={toggle}
                onToggleAll={(all) => setSelection(all ? data.alerts.map((a) => a.id) : [])}
                onOpen={(alert) => navigate(alertPath(alert.id, filters))}
                onMenu={(alert, at) => setMenu({ alert, at })}
              />
            )}
          </DataView>
          {result.data && result.data.total > result.data.alerts.length && (
            <p className="muted">Showing {result.data.alerts.length} of {result.data.total} alerts; narrow the filter to see the others.</p>
          )}
        </Card>
        <div className="alerts__detail" ref={detailRef} hidden={!selectedAlert}>
          {selectedAlert && (
            <AlertDetail
              key={selectedAlert} id={selectedAlert} refreshKey={refreshKey} refreshMs={refreshMs}
              onAction={(action, ids) => setPending({ action, ids, forShown: true })}
              onClose={() => navigate(alertsPath(filters))}
              onEnded={endDetail}
            />
          )}
        </div>
      </div>

      {menu && <ContextMenu at={menu.at} label={`Actions for alert ${menu.alert.id}`} items={menuItems(menu.alert)} onClose={closeMenu} />}
      <AlertActionDialog
        open={!!pending} action={pending?.action} ids={pending?.ids ?? []} ended={pending?.ended}
        onClose={closeDialog} onDone={done}
      />
    </section>
  )
}

const INTERACTIVE = 'a, button, input, select, textarea, label'

/** A cell that keeps to one line, cut off with an ellipsis, with its whole text as tooltip. */
const Clip = ({ text, children, className = '' }) => (
  <td className={`alert-table__clip${className ? ` ${className}` : ''}`} title={text}>{children ?? text}</td>
)

/**
 * The alert list: one line per alert with its basic details, in columns that
 * fit the width. Selecting a row opens its detail; a right click, the menu
 * key or Shift+F10 on the row open its context menu with every action.
 */
function AlertTable({ alerts, filters, selected, selection, failures, onToggle, onToggleAll, onOpen, onMenu }) {
  const allSelected = alerts.length > 0 && alerts.every((a) => selection.includes(a.id))
  // A long press opens the row's menu on touch screens, as the app's other context menus do.
  const press = useRef(null)
  const release = () => { clearTimeout(press.current); press.current = null }
  useEffect(() => release, [])
  const pressProps = (a) => ({
    onPointerDown(e) {
      if (e.pointerType !== 'touch') return
      const point = { x: e.clientX, y: e.clientY }
      release()
      press.current = setTimeout(() => onMenu(a, point), LONG_PRESS_MS)
    },
    onPointerUp: release,
    onPointerCancel: release,
    onPointerMove: release,
  })
  return (
    <div className="alert-table-wrap">
      <table className="table alert-table">
        <caption className="visually-hidden">Alerts, most severe and newest first. Each row has a context menu with its actions.</caption>
        <colgroup>
          <col className="alert-col--select" />
          <col className="alert-col--severity" />
          <col className="alert-col--status" />
          <col className="alert-col--resource" />
          <col className="alert-col--event" />
          <col className="alert-col--text" />
          <col className="alert-col--service" />
          <col className="alert-col--age" />
          <col className="alert-col--count" />
        </colgroup>
        <thead>
          <tr>
            <th scope="col"><input type="checkbox" aria-label="Select all listed alerts" checked={allSelected} onChange={(e) => onToggleAll(e.target.checked)} /></th>
            <th scope="col">Severity</th>
            <th scope="col">Status</th>
            <th scope="col">Resource</th>
            <th scope="col">Event</th>
            <th scope="col">Text</th>
            <th scope="col" className="alert-col--service">Service</th>
            <th scope="col">Age</th>
            <th scope="col" title="Duplicates"><span aria-hidden="true">#</span><span className="visually-hidden">Duplicates</span></th>
          </tr>
        </thead>
        <tbody>
          {alerts.map((a) => (
            <tr
              key={a.id} aria-current={selected === a.id ? 'true' : undefined} data-alert={a.id}
              className="alert-table__row"
              onClick={(e) => { if (!e.target.closest(INTERACTIVE)) onOpen(a) }}
              onContextMenu={(e) => { e.preventDefault(); onMenu(a, { x: e.clientX, y: e.clientY }) }}
              onKeyDown={(e) => { if (isMenuKey(e)) { e.preventDefault(); onMenu(a, menuPointFor(e.target)) } }}
              {...pressProps(a)}
            >
              <td><input type="checkbox" aria-label={`Select ${a.id}`} checked={selection.includes(a.id)} onChange={() => onToggle(a.id)} /></td>
              <td><StatusBadge kind="severity" value={a.severity} /></td>
              <td><StatusBadge kind="alert" value={a.status} /></td>
              <Clip text={a.resource} className="mono">{entityLabel(a.resource)}</Clip>
              <Clip text={a.event}><Link to={alertPath(a.id, filters)} aria-label={`${a.event} (${a.id})`}>{a.event}</Link></Clip>
              <Clip text={failures[a.id] ? `${a.text}. Action failed: ${failures[a.id]}` : a.text} className={failures[a.id] ? 'alert-table__wrap' : ''}>
                {a.text}
                {failures[a.id] && <span className="field__error alert-table__failure">Action failed: {failures[a.id]}</span>}
              </Clip>
              <Clip text={a.service.join(', ')} className="alert-col--service" />
              <td><time dateTime={a.createTime}>{formatAge(a.createTime)}</time></td>
              <td className="alert-table__count">{a.duplicateCount > 0 ? a.duplicateCount : ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

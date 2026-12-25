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

import { DataError } from '../../errors'
import { applyControls, currentControls } from './controls'
import { historicValue, historyStart, seriesOf, sensorValueAt } from './history'
import { compileQuery } from './ngsiQuery'

/**
 * Mock implementation of the `entities` area: an in-browser stand-in for an
 * NGSI-LD context broker with its time-series history and notifications.
 */

/** Base interval of simulated live updates, divided by the playback speed. */
export const LIVE_UPDATE_MS = 5000
/** Sensors updated per interval when a subscription names no entities. */
const UPDATES_PER_TICK = 3

/** Value hints per entity type and attribute (the "data model" of the mock). */
const VALUE_HINTS = {
  Machine: {
    status: ['running', 'idle', 'setup', 'maintenance', 'fault'],
    operatingMode: ['automatic', 'manual', 'setup', 'maintenance'],
    machineType: ['LaserCutter', 'PressBrake', 'Deburring', 'Coating', 'Chiller', 'Extractor'],
  },
  ProductionLine: { shifts: ['early', 'late', 'night'] },
}

const RANGE_HINTS = { Sensor: { value: { minimum: -40, maximum: 1000, maximumExclusive: true } } }
const DATATYPE_HINTS = { Machine: { manufacturer: 'http://www.w3.org/2001/XMLSchema#string' } }

/** Sample documents `fetchImportDocument` serves; the mock makes no network requests. */
export const SAMPLE_DOCUMENTS = {
  'https://samples.example.org/ngsi-ld/line-d.json': [
    { id: 'urn:ngsi-ld:ProductionLine:line-d', type: 'ProductionLine', name: { type: 'Property', value: 'Line D · Welding' }, partOf: { type: 'Relationship', object: 'urn:ngsi-ld:Factory:plant-north' } },
    { id: 'urn:ngsi-ld:Machine:welding-cell-01', type: 'Machine', name: { type: 'Property', value: 'Welding cell 01' }, status: { type: 'Property', value: 'setup' }, partOf: { type: 'Relationship', object: 'urn:ngsi-ld:ProductionLine:line-d' } },
    { id: 'urn:ngsi-ld:Sensor:welding-cell-01-current', type: 'Sensor', name: { type: 'Property', value: 'Welding cell 01 current' }, value: { type: 'Property', value: 182.5, unitCode: 'A' }, measures: { type: 'Relationship', object: 'urn:ngsi-ld:Machine:welding-cell-01' } },
  ],
  'https://samples.example.org/ngsi-ld/machine-names.json': [
    { id: 'urn:ngsi-ld:Machine:laser-cutter-01', type: 'Machine', name: { type: 'Property', value: 'Laser cutter 01 (hall 2)' } },
    { id: 'urn:ngsi-ld:Machine:laser-cutter-02', type: 'Machine', name: { type: 'Property', value: 'Laser cutter 02 (hall 2)' } },
  ],
  'https://samples.example.org/ngsi-ld/incomplete.json': [
    { id: 'urn:ngsi-ld:Machine:saw-01', name: { type: 'Property', value: 'Band saw 01' } },
  ],
}

const ATTRIBUTE_TYPES = ['Property', 'Relationship', 'GeoProperty', 'JsonProperty', 'LanguageProperty', 'ListProperty', 'VocabularyProperty']
const RESERVED = ['id', 'type', '@context', 'scope', 'createdAt', 'modifiedAt']
// A term, or a full IRI as the broker gives names without a context.
const NAME = /^(?:[A-Za-z_][\w-]*|[a-z][\w+.-]*:\S+)$/i

const err = (kind, message) => new DataError('entities', kind, message)
const isAttribute = (v) => v && typeof v === 'object' && !Array.isArray(v) && typeof v.type === 'string'

/**
 * The sub-attribute at `path` below an attribute instance: each entry names
 * one level. A missing level is `not_found`, naming it.
 */
function walk(attr, name, path) {
  let node = attr
  const seen = [name]
  for (const level of path) {
    if (!isAttribute(node?.[level])) throw err('not_found', `${seen.join('.')} has no sub-attribute ${level}.`)
    node = node[level]
    seen.push(level)
  }
  return node
}

/** Configured-context prefixes the mock serves, as a deployment's context would define them. */
const CONTEXT_PREFIXES = [
  { prefix: 'samples', namespace: 'https://samples.example.org/ngsi-ld/' },
]
/** Members an attribute holds about itself; the backend refuses them as sub-attribute names. */
const OWN_MEMBERS = ['type', 'value', 'object', 'objectList', 'json', 'languageMap', 'valueList', 'vocab', 'observedAt', 'unitCode',
  'datasetId', 'lang', 'createdAt', 'modifiedAt', 'deletedAt', 'instanceId', 'objectType', 'previousValue', 'previousObject']
const attributeNames = (e) => Object.keys(e).filter((k) => !RESERVED.includes(k))

/** The places an entity refers to `target` from, like the backend: each a path of attribute names. */
function referencesTo(entity, target) {
  const found = []
  const visit = (attribute, path, dataset) => {
    for (const inst of [].concat(attribute)) {
      if (!inst || typeof inst !== 'object') continue
      const own = path.length === 1 ? inst.datasetId ?? dataset : dataset
      const idOf = (key) => (v) => (v && typeof v === 'object' ? v[key] ?? (key === '@id' && Object.keys(v).join() === 'id' ? v.id : undefined) : v)
      const held = [...[inst.object, inst.value].flat().map(idOf('@id')), ...[inst.objectList].flat().map(idOf('object'))]
      const place = { path, ...(own ? { datasetId: own } : {}) }
      if (held.includes(target) && !found.some((f) => JSON.stringify(f) === JSON.stringify(place))) found.push(place)
      Object.entries(inst).filter(([k]) => !OWN_MEMBERS.includes(k)).forEach(([k, below]) => visit(below, [...path, k], own))
    }
  }
  attributeNames(entity).forEach((name) => visit(entity[name], [name], null))
  return found
}

function parseMoment(at) {
  const t = Date.parse(at)
  if (Number.isNaN(t)) throw err('invalid', 'Choose a valid date and time.')
  if (t > Date.now()) throw err('invalid', 'The moment must be in the past.')
  return t
}

/** The instance of an attribute in the dataset (none: the default instance), or null. */
function instanceIn(attribute, datasetId) {
  const instances = Array.isArray(attribute) ? attribute : attribute ? [attribute] : []
  return instances.find((i) => (i.datasetId ?? null) === (datasetId ?? null)) ?? null
}

/** Whether a value is a number, plain or declared (`{"@value": 42.5, "@type": "…#double"}`). */
const isNumber = (value) => typeof value === 'number' || (!!value && typeof value === 'object' && typeof value['@value'] === 'number')

/** Units the mock's data model allows per entity type and attribute, as `sh:in` on `unitCode` would. */
const UNIT_HINTS = { Sensor: { value: ['CEL', 'KEL'] } }
/** The mock's unit catalogue: a few common UN/CEFACT codes. */
const MOCK_UNITS = [
  { code: 'BAR', symbol: 'bar', name: 'bar' }, { code: 'CEL', symbol: '°C', name: 'degree Celsius' },
  { code: 'KEL', symbol: 'K', name: 'kelvin' }, { code: 'L2', symbol: 'l/min', name: 'litre per minute' },
  { code: 'MMT', symbol: 'mm', name: 'millimetre' }, { code: 'P1', symbol: '%', name: 'percent' },
]
/** A member given as null is taken away, as the backend does for a cleared unit. */
const clearNulls = (attribute) => { if (attribute && attribute.unitCode === null) delete attribute.unitCode }

function validateAttribute(name, attr, existing, force = false) {
  if (!NAME.test(name) || RESERVED.includes(name)) throw err('invalid', `"${name}" is not a valid attribute name.`)
  // An attribute with several instances, one per dataset, as the broker takes it: each instance is checked.
  if (Array.isArray(attr)) {
    if (attr.length === 0 || attr.some((instance) => Array.isArray(instance))) throw err('invalid', `Attribute ${name} needs a type and a value.`)
    attr.forEach((instance) => validateAttribute(name, instance, null, force))
    // As the broker: one default instance at most, and no dataset twice.
    const datasets = attr.map((instance) => instance.datasetId ?? null)
    if (new Set(datasets).size !== datasets.length) throw err('invalid', `Each instance of ${name} needs its own dataset.`)
    return
  }
  if (!isAttribute(attr) && !existing) throw err('invalid', `Attribute ${name} needs a type and a value.`)
  if (attr.type !== undefined && !ATTRIBUTE_TYPES.includes(attr.type)) throw err('invalid', `${attr.type} is not an NGSI-LD attribute type.`)
  const type = attr.type ?? existing?.type
  if (type === 'Relationship' && 'object' in attr && !/^[a-z][\w+.-]*:\S+$/i.test(String(attr.object ?? ''))) {
    throw err('invalid', `The target of ${name} must be an entity ID (URI).`)
  }
  if (!existing && type === 'Property' && (attr.value === undefined || attr.value === '')) throw err('invalid', `Enter a value for ${name}.`)
  if (!existing && type === 'Relationship' && !attr.object) throw err('invalid', `Enter the target entity of ${name}.`)
  // Like the backend, `force` lets a value through that these checks refuse.
  // Plain values compared, as the backend does: a declared number is a number.
  if (!force && existing && 'value' in attr && isNumber(existing.value) && !isNumber(attr.value)) {
    throw err('invalid', `${name} must be a number.`)
  }
  if (!force && existing && 'value' in attr && (attr.value === '' || attr.value === null)) throw err('invalid', `${name} cannot be empty.`)
}

export function createEntitiesArea(store) {
  const withControls = (fn) => async (...args) => {
    await applyControls('entities')
    return fn(...args)
  }
  const speed = () => Number(currentControls().speed) || 1
  const live = () => currentControls().liveUpdates !== 'unavailable' && (currentControls().failure.entities ?? 'none') === 'none'

  const find = (id) => store.get().entities.find((e) => e.id === id)
  const requireEntity = (id) => find(id) ?? (() => { throw err('not_found', `There is no entity ${id}.`) })()
  const now = () => new Date().toISOString()

  /** As the backend: `offset` skips matches, `attrs` keeps only those attributes (and only entities with one),
   *  `hasAttr` keeps entities that have it, whole. `total` is given when every entity was searched. */
  function query(list, params) {
    const { test, limit, needsFilter } = compileQuery(params)
    const offset = params.offset == null || params.offset === '' ? 0 : Number(params.offset)
    if (!Number.isInteger(offset) || offset < 0) throw err('invalid', 'The offset must be a whole number from 0.')
    const names = String(params.attrs ?? '').split(',').map((n) => n.trim()).filter(Boolean)
    const having = String(params.hasAttr ?? '').trim()
    if (having.includes(',')) throw err('invalid', 'Name one attribute for the has-attribute filter.')
    const cap = currentControls().searchCap
    const capped = cap != null && needsFilter && list.length > cap
    const matched = (capped ? list.slice(0, cap) : list).filter(test)
      .filter((e) => !having || having in e)
      .filter((e) => !names.length || names.some((n) => n in e))
    const project = (e) => (names.length
      ? Object.fromEntries(Object.entries(e).filter(([k]) => k === 'id' || k === 'type' || names.includes(k)))
      : e)
    const found = structuredClone(matched.slice(offset, offset + limit).map(project))
    if (capped) found.limited = { scanned: cap, total: list.length }
    else Object.defineProperty(found, 'total', { value: matched.length, enumerable: false })
    return found
  }

  /** Entities as they were at time `t` (see data-interface.md for the approximation). */
  function entitiesAt(t) {
    const { entities, entityLog, createdAt } = store.get()
    const created = (id) => Date.parse(entityLog.created[id] ?? createdAt) - (entityLog.created[id] ? 0 : 90 * 864e5)
    const deleted = entityLog.deleted.filter((d) => Date.parse(d.at) > t).map((d) => d.entity)
    const start = historyStart(createdAt)
    return [...entities, ...deleted].filter((e) => created(e.id) <= t).map((e) => {
      const copy = structuredClone(e)
      for (const name of attributeNames(copy)) {
        const past = t >= start ? historicValue(copy, name, t) : undefined
        if (past && isAttribute(copy[name])) Object.assign(copy[name], past)
      }
      return copy
    })
  }

  function recordDeletion(state, entity) {
    state.entityLog.deleted.push({ at: now(), entity })
    delete state.entityLog.created[entity.id]
  }

  /* ── Live updates ─────────────────────────────────────────────────────── */

  const subscribers = new Set()
  let timer = null
  let cursor = 0

  function stop() {
    clearTimeout(timer)
    timer = null
  }

  function schedule() {
    if (timer || subscribers.size === 0) return
    timer = setTimeout(() => { timer = null; tick() }, LIVE_UPDATE_MS / Math.max(speed(), 0.01))
  }

  function fail(sub) {
    subscribers.delete(sub)
    sub.onEvent({ type: 'error', error: err('unavailable', 'Live updates are not available.') })
  }

  function tick() {
    if (!live()) {
      ;[...subscribers].forEach(fail)
      return
    }
    const sensors = store.get().entities.filter((e) => e.type === 'Sensor' && isAttribute(e.value) && typeof e.value.value === 'number')
    const wanted = new Set()
    let roundRobin = false
    for (const { params } of subscribers) {
      if (params.ids?.length) params.ids.forEach((id) => wanted.add(id))
      else if (!params.type || params.type === 'Sensor') roundRobin = true
    }
    if (roundRobin && sensors.length) {
      for (let i = 0; i < UPDATES_PER_TICK; i++) wanted.add(sensors[(cursor + i) % sensors.length].id)
      cursor = (cursor + UPDATES_PER_TICK) % sensors.length
    }
    const t = Date.now()
    const updates = []
    store.update((state) => {
      for (const e of state.entities) {
        if (!wanted.has(e.id) || e.type !== 'Sensor' || typeof e.value?.value !== 'number') continue
        let next = sensorValueAt(e.id, t, { fine: true })
        if (next == null) continue
        // A live update always carries a changed value.
        if (next === e.value.value) next = Math.round((next + 0.1) * 10) / 10
        e.value.value = next
        e.value.observedAt = new Date(t).toISOString()
        updates.push({ entityId: e.id, entityType: e.type, attributes: { value: structuredClone(e.value) } })
      }
      return state
    })
    for (const sub of subscribers) {
      const { ids, type } = sub.params
      for (const u of updates) {
        if (ids?.length ? ids.includes(u.entityId) : !type || type === u.entityType) {
          sub.onEvent({ type: 'update', entityId: u.entityId, attributes: u.attributes })
        }
      }
    }
    schedule()
  }

  store.onReset?.(() => { stop(); subscribers.clear() })

  return {
    listTypes: withControls(() => [...new Set(store.get().entities.map((e) => e.type))].sort()),
    listAttributes: withControls(() => [...new Set(store.get().entities.flatMap(attributeNames))].sort()),
    queryEntities: withControls((params = {}) => query(store.get().entities, params)),
    getEntity: withControls((id) => structuredClone(requireEntity(id))),
    listReferrers: withControls((id) => store.get().entities
      .map((e) => ({ id: e.id, type: e.type, ...(e.name ? { name: structuredClone(e.name) } : {}), references: referencesTo(e, id) }))
      .filter((e) => e.references.length > 0)
      .sort((a, b) => (a.id < b.id ? -1 : 1))),

    updateAttributes: withControls((id, attrs = {}, { path, datasetId, force = false } = {}) => {
      const entity = requireEntity(id)
      if (path?.length) {
        const [[name, fragment]] = Object.entries(attrs)
        const instance = instanceIn(entity[name], datasetId)
        if (!instance) throw err('not_found', `${id} has no attribute ${name} in that dataset.`)
        const target = walk(instance, name, path)
        validateAttribute(path.at(-1), fragment, target, force)
        store.update((state) => {
          const node = walk(instanceIn(state.entities.find((x) => x.id === id)[name], datasetId), name, path)
          Object.assign(node, structuredClone(fragment))
          clearNulls(node)
          if (node.observedAt && ('value' in fragment || 'vocab' in fragment) && !('observedAt' in fragment)) node.observedAt = now()
          return state
        })
        return
      }
      for (const [name, fragment] of Object.entries(attrs)) {
        if (!entity[name]) throw err('not_found', `${id} has no attribute ${name}.`)
        if (!fragment || typeof fragment !== 'object') throw err('invalid', `Attribute ${name} needs a value.`)
        // Like the backend: the fragment names its instance by its dataset; without one, the default instance.
        const instance = instanceIn(entity[name], fragment.datasetId)
        if (!instance) throw err('not_found', `${name} has no instance with that dataset.`)
        validateAttribute(name, fragment, instance, force)
        for (const [sub, value] of Object.entries(fragment)) {
          if (isAttribute(value)) validateAttribute(sub, value, instance[sub])
        }
      }
      store.update((state) => {
        const e = state.entities.find((x) => x.id === id)
        for (const [name, fragment] of Object.entries(attrs)) {
          const instance = instanceIn(e[name], fragment.datasetId)
          Object.assign(instance, structuredClone(fragment))
          clearNulls(instance)
          // A new value is observed now, unless the fragment names its own observation time.
          if (instance.observedAt && ('value' in fragment || 'vocab' in fragment) && !('observedAt' in fragment)) instance.observedAt = now()
        }
        return state
      })
    }),

    appendAttributes: withControls((id, attrs = {}, { path = [], sub: toAttribute = false, datasetId } = {}) => {
      const entity = requireEntity(id)
      if (path.length || toAttribute) {
        const [[name, fragment]] = Object.entries(attrs)
        const instance = instanceIn(entity[name], datasetId)
        if (!instance) throw err('not_found', `${id} has no attribute ${name} in that dataset.`)
        const target = walk(instance, name, path)
        for (const [sub, attr] of Object.entries(fragment)) {
          if (OWN_MEMBERS.includes(sub)) throw err('invalid', `${sub} is a member of the attribute itself, not a name for a sub-attribute.`)
          if (target[sub] !== undefined) throw err('conflict', `${[name, ...path].join('.')} already has a sub-attribute ${sub}.`)
          validateAttribute(sub, attr, null)
        }
        store.update((state) => {
          Object.assign(walk(instanceIn(state.entities.find((x) => x.id === id)[name], datasetId), name, path), structuredClone(fragment))
          return state
        })
        return
      }
      for (const [name, attr] of Object.entries(attrs)) {
        if (entity[name]) throw err('conflict', `${id} already has an attribute ${name}.`)
        validateAttribute(name, attr, null)
      }
      store.update((state) => {
        Object.assign(state.entities.find((x) => x.id === id), structuredClone(attrs))
        return state
      })
    }),

    deleteAttribute: withControls((id, name, { subAttribute: sub, path: given, datasetId } = {}) => {
      const entity = requireEntity(id)
      if (!entity[name] || RESERVED.includes(name)) throw err('not_found', `${id} has no attribute ${name}.`)
      const path = given?.length ? given : sub ? [sub] : []
      if (!path.length && datasetId) {
        // One instance alone, `@none` the default one; the last one takes the attribute along.
        const wanted = datasetId === '@none' ? null : datasetId
        const instances = [].concat(entity[name])
        if (!instances.some((i) => (i.datasetId ?? null) === wanted)) throw err('not_found', `${name} has no instance with that dataset.`)
        store.update((state) => {
          const e = state.entities.find((x) => x.id === id)
          const rest = [].concat(e[name]).filter((i) => (i.datasetId ?? null) !== wanted)
          if (rest.length === 0) delete e[name]
          else e[name] = rest.length === 1 ? rest[0] : rest
          return state
        })
        return
      }
      const subAttribute = path.length === 1 ? path[0] : sub
      if (path.length > 1 || (path.length === 1 && (Array.isArray(entity[name]) || datasetId))) {
        // Removed from the dataset named, or from each dataset that has it.
        // `@none` names the default instance, as in the backend.
        const mine = (inst) => !datasetId || (inst.datasetId ?? '@none') === datasetId
        const instances = [].concat(entity[name]).filter(mine)
        const holders = instances.filter((inst) => { try { walk(inst, name, path); return true } catch { return false } })
        if (!holders.length) walk(instances[0], name, path)
        store.update((state) => {
          for (const inst of [].concat(state.entities.find((x) => x.id === id)[name]).filter(mine)) {
            try { delete walk(inst, name, path.slice(0, -1))[path.at(-1)] } catch { /* this dataset doesn't have it */ }
          }
          return state
        })
        return
      }
      if (subAttribute && !isAttribute(entity[name][subAttribute])) throw err('not_found', `${name} has no sub-attribute ${subAttribute}.`)
      store.update((state) => {
        const e = state.entities.find((x) => x.id === id)
        if (subAttribute) {
          delete e[name][subAttribute]
        } else {
          delete e[name]
          state.entityLog.deletedAttributes ??= {}
          state.entityLog.deletedAttributes[id] = { ...state.entityLog.deletedAttributes[id], [name]: now() }
        }
        return state
      })
    }),

    deleteEntity: withControls((id) => {
      requireEntity(id)
      store.update((state) => {
        recordDeletion(state, state.entities.find((e) => e.id === id))
        state.entities = state.entities.filter((e) => e.id !== id)
        return state
      })
    }),

    importEntities: withControls((entities) => {
      if (!Array.isArray(entities)) throw err('invalid', 'Import expects a list of NGSI-LD entities.')
      const results = []
      store.update((state) => {
        entities.forEach((raw, i) => {
          const id = typeof raw?.id === 'string' ? raw.id : null
          const fail = (reason) => results.push({ id, result: 'failed', reason })
          if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return fail(`Entry ${i + 1} is not an entity.`)
          if (!id || !/^[a-z][\w+.-]*:\S+$/i.test(id)) return fail('The entity has no valid ID (URI).')
          if (typeof raw.type !== 'string' || !raw.type) return fail('The entity has no type.')
          const attrs = Object.fromEntries(Object.entries(raw).filter(([k]) => !RESERVED.includes(k)))
          try {
            for (const [name, attr] of Object.entries(attrs)) validateAttribute(name, attr, null)
          } catch (e) {
            return fail(e.message)
          }
          const existing = state.entities.find((e) => e.id === id)
          if (existing && existing.type !== raw.type) return fail(`An entity with this ID exists with the type ${existing.type}.`)
          if (existing) {
            // Replaced, as the broker does: attributes that are not in the file are removed.
            for (const key of Object.keys(existing)) if (!RESERVED.includes(key)) delete existing[key]
            Object.assign(existing, structuredClone(attrs))
            results.push({ id, result: 'updated', reason: null })
          } else {
            state.entities.push({ id, type: raw.type, ...structuredClone(attrs) })
            state.entityLog.created[id] = now()
            results.push({ id, result: 'created', reason: null })
          }
          return undefined
        })
        return state
      })
      return results
    }),

    fetchImportDocument: withControls((url) => {
      let parsed
      try { parsed = new URL(String(url ?? '').trim()) } catch { throw err('invalid', 'Enter a complete URL, for example https://…') }
      if (!['http:', 'https:'].includes(parsed.protocol)) throw err('invalid', 'Only http and https URLs can be imported.')
      const document = SAMPLE_DOCUMENTS[parsed.href]
      if (!document) throw err('unavailable', `${parsed.href} could not be fetched: the mock data source only serves its sample documents.`)
      return { url: parsed.href, document: structuredClone(document) }
    }),

    deleteByTypes: withControls((types = [], expected) => {
      const wanted = [...new Set([].concat(types))]
      const counts = Object.fromEntries(wanted.map((t) => [t, 0]))
      store.update((state) => {
        state.entities = state.entities.filter((e) => {
          if (!wanted.includes(e.type)) return true
          counts[e.type]++
          recordDeletion(state, e)
          return false
        })
        // The record of bulk deletions, as the backend keeps it.
        state.bulkDeletions = [{
          at: now(),
          requestedBy: state.user?.username ?? null,
          types: wanted.map((type) => ({ type, expected: expected?.[type] ?? null, count: counts[type] })),
          total: wanted.reduce((sum, type) => sum + counts[type], 0),
          outcome: 'succeeded',
          message: null,
        }, ...(state.bulkDeletions ?? [])]
        return state
      })
      return wanted.map((type) => ({ type, count: counts[type], ...(expected ? { expected: expected[type] ?? null } : {}) }))
    }),

    countByTypes: withControls((types = []) => {
      const { entities: all } = store.get()
      const counted = [...new Set([].concat(types))].map((type) => ({ type, count: all.filter((e) => e.type === type).length }))
      return { types: counted, total: counted.reduce((sum, item) => sum + item.count, 0) }
    }),

    listDeletions: withControls(() => ({ deletions: structuredClone(store.get().bulkDeletions ?? []), detail: null })),

    getAttributeHistory: withControls((id, name, { from, to, path } = {}) => {
      const entity = requireEntity(id)
      if (!entity[name]) throw err('not_found', `${id} has no attribute ${name}.`)
      if (path?.length) {
        // The mock records a sub-attribute's current value at its observation time.
        const sub = walk([].concat(entity[name])[0], name, path)
        const t = Date.parse(sub.observedAt ?? '')
        const lo = from ? Date.parse(from) : -Infinity
        const hi = to ? Date.parse(to) : Date.now()
        return Number.isNaN(t) || t < lo || t > hi ? [] : [{ at: sub.observedAt, value: sub.value ?? sub.object ?? sub.vocab ?? null }]
      }
      const start = Math.max(historyStart(store.get().createdAt), Date.parse(store.get().entityLog.created[id] ?? 0) || 0)
      const lo = Math.max(from ? Date.parse(from) : start, start)
      const hi = Math.min(to ? Date.parse(to) : Date.now(), Date.now())
      if (Number.isNaN(lo) || Number.isNaN(hi)) throw err('invalid', 'The time range is not valid.')
      const points = seriesOf(entity, name, lo, hi) ?? []
      const cap = currentControls().searchCap
      if (cap == null || points.length <= cap) return points
      const newest = points.slice(-cap)
      newest.limited = { newest: cap }
      return newest
    }),

    getAttributeStatus: withControls((id) => {
      const entity = find(id)
      const recorded = entity ? attributeNames(entity).filter((name) => entity[name]?.observedAt) : []
      // Like the backend: the latest state of each instance under `datasets`, `@none` for the default one.
      const state = (deleted, observedAt, dataset = '@none') => ({ deleted, observedAt, datasets: { [dataset]: { deleted, observedAt } } })
      const states = Object.fromEntries(recorded.map((name) => [name, state(false, entity[name].observedAt, entity[name].datasetId ?? '@none')]))
      for (const [name, at] of Object.entries(store.get().entityLog.deletedAttributes?.[id] ?? {})) {
        if (!states[name]) states[name] = state(true, at)
      }
      return states
    }),

    listTypesAt: withControls((at) => [...new Set(entitiesAt(parseMoment(at)).map((e) => e.type))].sort()),
    // The past keeps its limit: no paging or attribute selection there.
    queryEntitiesAt: withControls((at, { offset: _o, attrs: _a, hasAttr: _h, ...params } = {}) => query(entitiesAt(parseMoment(at)), params)),

    subscribeEntities(params = {}, onEvent) {
      const sub = { params: params ?? {}, onEvent }
      let closed = false
      applyControls('entities').then(() => {
        if (closed) return
        if (!live()) { fail(sub); return }
        subscribers.add(sub)
        schedule()
      }, (error) => { if (!closed) onEvent({ type: 'error', error }) })
      return () => {
        closed = true
        subscribers.delete(sub)
        if (subscribers.size === 0) stop()
      }
    },

    getLiveUpdateHealth: withControls(() => (live()
      ? { status: 'ok', state: 'active', detail: null }
      : { status: 'unavailable', state: 'subscription_failed', detail: 'The context broker does not deliver notifications (simulated).' })),

    getPrefixes: withControls(() => ({ prefixes: structuredClone(CONTEXT_PREFIXES), detail: null })),

    getValueHints: withControls(({ entityType, attribute } = {}) => {
      const values = [...(VALUE_HINTS[entityType]?.[attribute] ?? [])]
      const range = RANGE_HINTS[entityType]?.[attribute]
      const datatype = DATATYPE_HINTS[entityType]?.[attribute] ?? null
      return {
        hintType: values.length ? 'enum' : range ? 'range' : datatype ? 'datatype' : 'none',
        values,
        minimum: range?.minimum ?? null,
        maximum: range?.maximum ?? null,
        minimumExclusive: false,
        maximumExclusive: range?.maximumExclusive ?? false,
        datatype,
        units: [...(UNIT_HINTS[entityType]?.[attribute] ?? [])],
        detail: null,
      }
    }),

    getUnits: withControls(() => ({ source: 'built_in', units: structuredClone(MOCK_UNITS), detail: null })),
  }
}

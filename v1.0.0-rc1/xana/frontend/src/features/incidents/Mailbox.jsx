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

import { useCallback, useEffect, useMemo, useState } from 'react'
import { messagesOf } from '../../data/conversationActs'
import { Dialog, EmptyState, Tabs } from '../../ui/components'
import { isDataSent, MessageId, MessageThread, threadEntries } from './Conversation'

/**
 * The history of the conversation with the machine builder, readable at any time: whatever tab is open, whatever
 * state the run is in, and for past incidents. It only reads what the run's steps hold; nothing is sent from here.
 */

/** The messages of a conversation by direction, in time order. The support request is the first one sent. */
export function mailbox(steps = []) {
  const entries = threadEntries(steps).filter((e) => e.node === 'escalate' || isDataSent(e) || (e.node === 'message' && !e.output.internal))
  const received = entries.filter((e) => e.node === 'message' && e.output.sender === 'machine_builder')
  return { all: entries, inbox: received, outbox: entries.filter((e) => !received.includes(e)) }
}

/* ── What the operator has seen ─────────────────────────────────────────── */

const storageKey = (ref) => `xana.seen-messages.${ref}`

function readSeen(ref) {
  try {
    return new Set(JSON.parse(localStorage.getItem(storageKey(ref)) ?? '[]'))
  } catch {
    return new Set()
  }
}

/**
 * The machine builder's messages this browser has not shown yet. They are kept per conversation (by its ref), so
 * that a reload, or reopening the run, doesn't lose what is new. While `showing`, all of them count as seen.
 */
export function useUnseen(ref, steps, showing) {
  const [seen, setSeen] = useState(() => readSeen(ref))
  useEffect(() => setSeen(readSeen(ref)), [ref])
  const received = useMemo(() => messagesOf(steps).filter((m) => m.sender === 'machine_builder').map((m) => m.messageId), [steps])
  const unseen = useMemo(() => received.filter((id) => !seen.has(id)), [received, seen])
  const markSeen = useCallback(() => {
    if (!ref || unseen.length === 0) return
    const next = new Set([...seen, ...unseen])
    try { localStorage.setItem(storageKey(ref), JSON.stringify([...next])) } catch { /* private mode: kept until the reload */ }
    setSeen(next)
  }, [ref, seen, unseen])
  useEffect(() => { if (showing) markSeen() }, [showing, markSeen])
  return { unseen: showing ? NONE : unseen, markSeen }
}

/* ── The bar and its dialog ─────────────────────────────────────────────── */

const NONE = []  // one array, so that an effect depending on it runs once
const EMPTY = { inbox: 'No messages from the machine builder yet.', outbox: 'Nothing was sent yet.', all: 'No messages exchanged yet.' }

/**
 * "Inbox 2 · Outbox 3", which opens the messages. `open` ('inbox' | 'outbox' | 'all' | null) and `onOpen` are the
 * caller's, so that the incident agent can open it as well.
 */
export function MailboxBar({ steps, builder, issue, escalation, unseen = NONE, markSeen, open, onOpen, deliveryOf, requestId }) {
  const boxes = mailbox(steps)
  const [fresh, setFresh] = useState(NONE)  // what was new when the dialog opened, marked until it closes
  useEffect(() => {
    if (!open) { setFresh(NONE); return }
    if (unseen.length > 0) {
      setFresh((known) => [...new Set([...known, ...unseen])])
      markSeen?.()
    }
  }, [open, unseen, markSeen])
  const name = builder ?? 'the machine builder'
  const list = (id) => (boxes[id].length === 0
    ? <EmptyState title={EMPTY[id]} />
    : <MessageThread label={`${id === 'all' ? 'All messages' : id === 'inbox' ? 'Received messages' : 'Sent messages'}`}
        entries={boxes[id]} builder={builder} issue={issue} escalation={escalation} deliveryOf={deliveryOf} fresh={fresh} answered={answeredBy(steps)} showIds requestId={requestId} />)
  return (
    <div className="mailbox" role="group" aria-label={`Messages with ${name}`}>
      <span className="muted">Messages with {name}</span>
      <button type="button" className="mailbox__button" onClick={() => onOpen('inbox')}>
        Inbox <span className="mailbox__count">{boxes.inbox.length}</span>
        {unseen.length > 0 && <span className="badge badge--special">{unseen.length} new</span>}
      </button>
      <button type="button" className="mailbox__button" onClick={() => onOpen('outbox')}>
        Outbox <span className="mailbox__count">{boxes.outbox.length}</span>
      </button>
      <button type="button" className="mailbox__button" onClick={() => onOpen('all')}>History</button>
      <Dialog open={!!open} title={`Messages with ${name}`} onClose={() => onOpen(null)} wide>
        <MessageId label="Conversation ID" id={steps.find((s) => s.node === 'escalate')?.output.conversationId} />
        <Tabs
          label="Messages"
          value={open ?? 'inbox'}
          onChange={onOpen}
          tabs={[
            { id: 'inbox', label: `Inbox (${boxes.inbox.length})`, content: list('inbox') },
            { id: 'outbox', label: `Outbox (${boxes.outbox.length})`, content: list('outbox') },
            { id: 'all', label: 'History', content: list('all') },
          ]}
        />
      </Dialog>
    </div>
  )
}

/** The IDs of messages a later message answers. */
function answeredBy(steps) {
  return new Set(messagesOf(steps).filter((m) => m.sender === 'machine_builder').map((m) => m.inReplyTo).filter(Boolean))
}

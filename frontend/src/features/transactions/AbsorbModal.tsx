import clsx from 'clsx'
import { useState } from 'react'

import { useAbsorbTransaction, useTransactions } from '../../api/hooks'
import { ErrorBanner, Icon, Modal, RowsSkeleton } from '../../components/ui'
import { formatDate } from '../../lib/format'
import { gettext, interpolate } from '../../lib/i18n'
import { formatCents, toCents } from '../../lib/money'
import type { Tracker, Transaction } from '../../lib/types'

interface Props {
  tracker: Tracker
  target: Transaction
  open: boolean
  onClose: () => void
  onDone: () => void
}

/**
 * "Sottrai o aggiungi un movimento" (ADR 0023): questo movimento assorbe un
 * altro dello stesso pagatore. Un rimborso (entrata) si toglie da una spesa,
 * un altro pezzo della stessa spesa si somma. L'altro va nel cestino e resta
 * scritto nella nota.
 */
export function AbsorbModal({ tracker, target, open, onClose, onDone }: Props) {
  const [query, setQuery] = useState('')
  const [picked, setPicked] = useState<Transaction | null>(null)
  const list = useTransactions(
    tracker.id,
    { paid_by: target.paid_by, q: query || undefined, page_size: 30 },
    { enabled: open },
  )
  const absorb = useAbsorbTransaction(tracker.id)
  const candidates = (list.data?.results ?? []).filter((t) => t.id !== target.id)

  const sign = picked ? (picked.type === target.type ? 1 : -1) : 0
  const resultCents = picked ? toCents(target.amount) + sign * toCents(picked.amount) : 0
  const valid = picked !== null && resultCents > 0

  const confirm = async () => {
    if (!picked) return
    await absorb.mutateAsync({ target: target.id, source: picked.id })
    onDone()
  }

  return (
    <Modal open={open} onClose={onClose} title={gettext('Sottrai o aggiungi un movimento')}>
      <div className="grid gap-4">
        <p className="text-body-medium text-on-surface-variant">
          {gettext(
            'Un rimborso si toglie da questa spesa, un altro pezzo della stessa spesa si somma. Il movimento scelto va nel cestino e resta scritto nella nota.',
          )}
        </p>
        <ErrorBanner error={absorb.error} />
        <input
          className="field-input"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={gettext('Cerca per descrizione…')}
          aria-label={gettext('Cerca movimento')}
          autoFocus
        />

        <div className="grid max-h-80 gap-1 overflow-y-auto">
          {list.isLoading ? (
            <RowsSkeleton rows={4} />
          ) : candidates.length === 0 ? (
            <p className="px-2 py-4 text-body-medium text-on-surface-variant">
              {gettext('Nessun movimento dello stesso pagatore.')}
            </p>
          ) : (
            candidates.map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setPicked(t)}
                aria-pressed={picked?.id === t.id}
                className={clsx(
                  'state flex items-center gap-3 rounded-nested px-3 py-2 text-left',
                  picked?.id === t.id ? 'bg-secondary-container' : 'bg-surface',
                )}
              >
                <Icon
                  name={t.type === 'income' ? 'south_west' : 'north_east'}
                  size={18}
                  className={t.type === 'income' ? 'text-primary' : 'text-error'}
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-body-large">{t.title}</span>
                  <span className="text-body-small text-on-surface-variant">
                    {formatDate(t.date)}
                    {t.account_name ? ` · ${t.account_name}` : ''}
                  </span>
                </span>
                <span
                  className={clsx(
                    'amount text-body-large font-medium',
                    t.type === 'income' ? 'text-primary' : 'text-error',
                  )}
                >
                  {formatCents(toCents(t.amount), tracker.currency)}
                </span>
              </button>
            ))
          )}
        </div>

        {picked && (
          <p
            className={clsx(
              'rounded-nested px-4 py-3 text-body-large',
              valid ? 'bg-surface-container' : 'bg-error-container text-on-error-container',
            )}
          >
            {valid
              ? interpolate(
                  gettext('%(target)s %(sign)s %(source)s = %(result)s'),
                  {
                    target: formatCents(toCents(target.amount), tracker.currency),
                    sign: sign > 0 ? '+' : '−',
                    source: formatCents(toCents(picked.amount), tracker.currency),
                    result: formatCents(resultCents, tracker.currency),
                  },
                  true,
                )
              : gettext('Il risultato deve restare sopra zero: scegli un movimento più piccolo.')}
          </p>
        )}

        <div className="flex justify-end gap-2">
          <button type="button" className="btn-text" onClick={onClose}>
            {gettext('Annulla')}
          </button>
          <button
            type="button"
            className="btn-filled"
            disabled={!valid || absorb.isPending}
            onClick={() => void confirm()}
          >
            <Icon name={sign < 0 ? 'remove' : 'add'} size={20} />
            {sign < 0 ? gettext('Sottrai') : gettext('Aggiungi')}
          </button>
        </div>
      </div>
    </Modal>
  )
}

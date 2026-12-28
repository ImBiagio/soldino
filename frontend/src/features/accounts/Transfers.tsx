import { useState } from 'react'

import {
  useAccountTransfers,
  useDeleteAccountTransfer,
  useSaveAccountTransfer,
} from '../../api/hooks'
import { useConfirm } from '../../components/ConfirmDialog'
import { SelectField } from '../../components/selects'
import { ErrorBanner, Field, Icon, IconButton, Modal } from '../../components/ui'
import { formatDate, todayIso } from '../../lib/format'
import { gettext } from '../../lib/i18n'
import { formatMoney, normalizeDecimal } from '../../lib/money'
import type { Account, Tracker } from '../../lib/types'

/** Soldi spostati fra i propri conti: non e' una spesa (ADR 0030). */
export function TransferModal({
  tracker,
  accounts,
  onClose,
}: {
  tracker: Tracker
  accounts: Account[]
  onClose: () => void
}) {
  const save = useSaveAccountTransfer(tracker.id)
  const options = accounts.map((a) => ({ value: a.id, label: a.name }))
  // Il caso piu' comune: dal conto all'investimento.
  const target = accounts.find((a) => a.kind === 'investment') ?? accounts[1]
  const [from, setFrom] = useState(accounts.find((a) => a.id !== target?.id)?.id ?? '')
  const [to, setTo] = useState(target?.id ?? '')

  return (
    <Modal open onClose={onClose} title={gettext('Sposta soldi')}>
      <form
        className="grid gap-3"
        onSubmit={async (event) => {
          event.preventDefault()
          const form = new FormData(event.currentTarget)
          await save.mutateAsync({
            from_account: from,
            to_account: to,
            amount: normalizeDecimal(String(form.get('amount'))),
            date: String(form.get('date')),
            note: String(form.get('note') ?? ''),
          })
          onClose()
        }}
      >
        <ErrorBanner error={save.error} />
        <p className="text-body-medium text-on-surface-variant">
          {gettext(
            'Segna qui i soldi che hai spostato davvero fra due tuoi conti. Non è una spesa: budget e statistiche non cambiano.',
          )}
        </p>
        <Field label={gettext('Dal conto')}>
          <SelectField options={options} value={from} onChange={setFrom} />
        </Field>
        <Field label={gettext('Al conto')}>
          <SelectField options={options} value={to} onChange={setTo} />
        </Field>
        <Field label={gettext('Importo')}>
          <input
            className="field-input amount text-right"
            name="amount"
            required
            autoFocus
            inputMode="decimal"
          />
        </Field>
        <Field label={gettext('Data')}>
          <input
            className="field-input"
            type="date"
            name="date"
            required
            max={todayIso()}
            defaultValue={todayIso()}
          />
        </Field>
        <Field label={gettext('Nota')}>
          <input className="field-input" name="note" maxLength={200} />
        </Field>
        <button className="btn-filled w-full" disabled={save.isPending}>
          {save.isPending ? gettext('Salvo…') : gettext('Salva')}
        </button>
      </form>
    </Modal>
  )
}

export function TransfersCard({ tracker }: { tracker: Tracker }) {
  const { data } = useAccountTransfers(tracker.id)
  const remove = useDeleteAccountTransfer(tracker.id)
  const confirm = useConfirm()
  const transfers = data?.results ?? []
  if (transfers.length === 0) return null

  return (
    <section className="rounded-panel bg-surface-container-low p-5 md:p-6">
      <h2 className="mb-3 text-title-medium">{gettext('Spostamenti fra conti')}</h2>
      <ErrorBanner error={remove.error} />
      <ul className="grid gap-2">
        {transfers.map((transfer) => (
          <li
            key={transfer.id}
            className="flex items-center gap-3 rounded-nested bg-surface px-4 py-2.5"
          >
            <Icon name="swap_horiz" size={22} />
            <div className="min-w-0 flex-1">
              <p className="truncate text-body-medium font-medium">
                {transfer.from_account_name} → {transfer.to_account_name}
              </p>
              <p className="truncate text-body-small text-on-surface-variant">
                {formatDate(transfer.date)}
                {transfer.note && ' · ' + transfer.note}
              </p>
            </div>
            <span className="amount font-medium">
              {formatMoney(transfer.amount, tracker.currency)}
            </span>
            {tracker.my_role !== 'viewer' && (
              <IconButton
                icon="undo"
                label={gettext('Annulla lo spostamento')}
                onClick={async () => {
                  const ok = await confirm({
                    title: gettext('Annullare lo spostamento?'),
                    message: gettext('I saldi che aveva cambiato tornano come prima.'),
                    confirmLabel: gettext('Annulla lo spostamento'),
                    destructive: true,
                  })
                  if (ok) remove.mutate(transfer.id)
                }}
              />
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

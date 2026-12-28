import { useState } from 'react'
import { Link } from 'react-router-dom'

import { useSaveAccount } from '../../api/hooks'
import { SelectField } from '../../components/selects'
import { ErrorBanner, Field, Modal } from '../../components/ui'
import { gettext, interpolate } from '../../lib/i18n'
import { ACCOUNT_KIND_LABEL } from '../../lib/labels'
import { normalizeDecimal } from '../../lib/money'
import type { Account, Membership, Tracker } from '../../lib/types'

/**
 * Nuovo conto: lo stesso modulo dalla pagina Conti e dalla Banca, dove parte
 * col nome del conto in banca e il saldo lo aggiorna poi la sincronizzazione.
 */
export function NewAccountModal({
  tracker,
  owner,
  onClose,
  account,
  onCreated,
  defaultName = '',
  fromBank = false,
}: {
  tracker: Tracker
  owner: Pick<Membership, 'display_name'> & { user: { id: string } | null }
  onClose: () => void
  /** Con un conto si modifica quello (nome, tipo, saldo). */
  account?: Account
  onCreated?: (account: Account) => void
  defaultName?: string
  fromBank?: boolean
}) {
  const save = useSaveAccount(tracker.id)
  const [kind, setKind] = useState<Account['kind']>(account?.kind ?? 'bank')
  const investment = kind === 'investment'

  return (
    <Modal
      open
      onClose={onClose}
      title={
        account
          ? interpolate(gettext('Modifica %(title)s'), { title: account.name }, true)
          : interpolate(gettext('Nuovo conto di %(name)s'), { name: owner.display_name }, true)
      }
    >
      <form
        className="grid gap-3"
        onSubmit={async (event) => {
          event.preventDefault()
          const form = new FormData(event.currentTarget)
          const contributed = normalizeDecimal(String(form.get('contributed') ?? ''))
          const created = await save.mutateAsync({
            id: account?.id,
            name: String(form.get('name')),
            owner: owner.user!.id,
            kind,
            ...(investment && contributed ? { contributed } : {}),
            current_balance: normalizeDecimal(String(form.get('balance') || '0')),
            include_in_totals: form.get('include_in_totals') === 'on',
          })
          onCreated?.(created)
          onClose()
        }}
      >
        <ErrorBanner error={save.error} />
        <Field label={gettext('Nome')}>
          <input
            className="field-input"
            name="name"
            required
            autoFocus
            maxLength={80}
            defaultValue={account?.name ?? defaultName}
            placeholder="Hype, BBVA…"
          />
        </Field>
        <Field label={gettext('Tipo')}>
          <SelectField
            value={kind}
            onChange={(value) => setKind(value as Account['kind'])}
            options={Object.entries(ACCOUNT_KIND_LABEL).map(([value, label]) => ({
              value,
              label,
            }))}
          />
        </Field>
        <Field
          label={investment ? gettext('Valore attuale') : gettext('Saldo attuale')}
          hint={fromBank ? gettext('Lo sovrascrive la prima lettura della banca.') : undefined}
        >
          <input
            className="field-input amount text-right"
            name="balance"
            inputMode="decimal"
            defaultValue={account?.current_balance ?? '0.00'}
          />
        </Field>
        {investment && (
          <Field
            label={gettext('Versato finora')}
            hint={gettext(
              'Quanto ci hai messo in tutto. Nella riconciliazione conta questo, così il mercato non crea scarto. Vuoto = come il valore attuale.',
            )}
          >
            <input
              className="field-input amount text-right"
              name="contributed"
              inputMode="decimal"
              defaultValue={account?.kind === 'investment' ? account.contributed : ''}
            />
          </Field>
        )}
        <label className="flex items-center gap-3 px-1 text-body-medium">
          <input
            type="checkbox"
            name="include_in_totals"
            defaultChecked={account?.include_in_totals ?? true}
            className="h-5 w-5"
          />
          {gettext('Conta nei totali e nella riconciliazione')}
        </label>
        <button className="btn-filled w-full" disabled={save.isPending}>
          {account ? gettext('Salva') : fromBank ? gettext('Crea e abbina') : gettext('Aggiungi')}
        </button>
        {!fromBank && !account && (
          <p className="text-body-small text-on-surface-variant">
            {gettext('Il saldo si aggiorna a mano da questa pagina, quando guardi la banca.')}{' '}
            <Link to={`/t/${tracker.id}/attese`} className="text-primary underline">
              {gettext('I soldi attesi o già promessi vanno in In attesa.')}
            </Link>
          </p>
        )}
      </form>
    </Modal>
  )
}

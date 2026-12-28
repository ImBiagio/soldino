import { useState } from 'react'
import { useOutletContext, useSearchParams } from 'react-router-dom'

import {
  useBudgets,
  useDeleteBudget,
  useQuickSpend,
  useSaveBudget,
  useUndoQuickSpend,
} from '../../api/hooks'
import { useConfirm } from '../../components/ConfirmDialog'
import { activeMembers } from '../../components/Layout'
import { CategoryDot, CategorySelect, SelectField } from '../../components/selects'
import {
  EmptyState,
  ErrorBanner,
  Field,
  Icon,
  IconButton,
  Modal,
  RowsSkeleton,
} from '../../components/ui'
import { useAuth } from '../../lib/auth'
import { formatDate, monthKey, monthKeyLabel, todayIso } from '../../lib/format'
import { gettext, interpolate, ngettext, pgettext } from '../../lib/i18n'
import { formatCents, formatMoney, normalizeDecimal, toCents } from '../../lib/money'
import type { BudgetStatus, Tracker } from '../../lib/types'
import { BudgetBar, budgetTone } from './BudgetBar'

function shiftMonth(key: string, by: number): string {
  const [year, month] = key.split('-').map(Number)
  const index = year * 12 + month - 1 + by
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, '0')}`
}

/** Limiti mensili per categoria e spese al volo (ADR 0029). */
export function BudgetPage() {
  const tracker = useOutletContext<Tracker>()
  const [params, setParams] = useSearchParams()
  const thisMonth = monthKey(todayIso())
  const requested = params.get('mese') ?? ''
  const month = /^\d{4}-(0[1-9]|1[0-2])$/.test(requested) ? requested : thisMonth
  const { data, isLoading, error } = useBudgets(tracker.id, month)
  // null = chiuso, 'new' = nuovo, altrimenti il budget da modificare.
  const [editing, setEditing] = useState<BudgetStatus | 'new' | null>(null)
  const canWrite = tracker.my_role !== 'viewer'
  const goTo = (next: string) =>
    setParams(next === thisMonth ? {} : { mese: next }, { replace: true })

  return (
    <div className="p-5 md:p-7">
      <div className="panel sm:p-6 md:p-7">
        <div className="flex flex-wrap items-start gap-3">
          <div className="min-w-[14rem] flex-1">
            <h1 className="text-title-large">{gettext('Budget')}</h1>
            <p className="mt-1 max-w-2xl text-body-medium text-on-surface-variant">
              {gettext(
                'Un limite al mese per categoria. Scala con i movimenti registrati e con le spese al volo, che non diventano movimenti: quando arriva quello vero, prende il loro posto.',
              )}
            </p>
          </div>
          {canWrite && (
            <button type="button" className="btn-tonal btn-sm" onClick={() => setEditing('new')}>
              <Icon name="add" size={20} />
              {gettext('Budget')}
            </button>
          )}
        </div>

        <div className="mt-4 flex items-center gap-1">
          <IconButton
            icon="chevron_left"
            label={gettext('Mese prima')}
            onClick={() => goTo(shiftMonth(month, -1))}
          />
          <span className="min-w-[9rem] text-center text-body-large font-medium capitalize">
            {monthKeyLabel(month)}
          </span>
          {month < thisMonth && (
            <IconButton
              icon="chevron_right"
              label={gettext('Mese dopo')}
              onClick={() => goTo(shiftMonth(month, 1))}
            />
          )}
        </div>

        <ErrorBanner error={error} />

        <div className="mt-4">
          {isLoading ? (
            <RowsSkeleton rows={3} />
          ) : !data?.budgets.length ? (
            <EmptyState
              icon="data_usage"
              title={gettext('Nessun budget')}
              description={gettext(
                'Scegli una categoria e quanto vuoi spenderci al mese: ti avviso all’80% e quando lo finisci.',
              )}
            />
          ) : (
            <div className="grid gap-3 lg:grid-cols-2">
              {data.budgets.map((budget) => (
                <BudgetCard
                  key={budget.id}
                  tracker={tracker}
                  budget={budget}
                  current={month === thisMonth}
                  onEdit={canWrite ? () => setEditing(budget) : undefined}
                />
              ))}
            </div>
          )}
        </div>
      </div>

      {editing && (
        <BudgetModal
          tracker={tracker}
          budget={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}

function BudgetCard({
  tracker,
  budget,
  current,
  onEdit,
}: {
  tracker: Tracker
  budget: BudgetStatus
  /** Le spese al volo si segnano solo nel mese in corso. */
  current: boolean
  onEdit?: () => void
}) {
  const { user } = useAuth()
  const quick = useQuickSpend(tracker.id)
  const undo = useUndoQuickSpend(tracker.id)
  const [other, setOther] = useState('')
  const [listOpen, setListOpen] = useState(false)
  const remaining = toCents(budget.remaining)
  const mine = !budget.user || budget.user === user?.id
  const canSpend = current && mine && tracker.my_role !== 'viewer'
  const money = (value: string) => formatMoney(value, tracker.currency)

  return (
    <section className="grid content-start gap-3 rounded-card bg-surface-container-low p-5">
      <div className="flex items-center gap-3">
        <CategoryDot
          size={36}
          category={{
            name: budget.category_name,
            color: budget.category_color,
            icon: budget.category_icon,
          }}
        />
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-body-large font-medium">{budget.category_name}</h2>
          <p className="text-body-small text-on-surface-variant">
            {budget.user_detail
              ? interpolate(
                  gettext('Solo la quota di %(name)s'),
                  { name: budget.user_detail.display_name },
                  true,
                )
              : gettext('Tutto il tracker')}
          </p>
        </div>
        {onEdit && <IconButton icon="edit" label={gettext('Modifica')} onClick={onEdit} />}
      </div>

      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <p
          className="amount text-[26px] font-semibold leading-8"
          style={{ color: budgetTone(budget.percent) }}
        >
          {formatCents(Math.abs(remaining), tracker.currency)}
          <span className="ml-2 text-body-medium font-normal text-on-surface-variant">
            {remaining >= 0 ? gettext('rimasti') : gettext('oltre il limite')}
          </span>
        </p>
        <p className="amount text-body-medium text-on-surface-variant">
          {interpolate(
            gettext('%(spent)s su %(limit)s'),
            { spent: money(budget.spent), limit: money(budget.amount) },
            true,
          )}
        </p>
      </div>
      <BudgetBar budget={budget} />

      {toCents(budget.to_review) > 0 && (
        <p className="text-body-small text-on-surface-variant">
          {interpolate(gettext('+%s ancora in Da rivedere: scalano quando li registri.'), [
            money(budget.to_review),
          ])}
        </p>
      )}

      {canSpend && (
        <div className="flex flex-wrap items-center gap-2">
          {budget.quick_amounts.map((amount) => (
            <button
              key={amount}
              type="button"
              className="chip-outlined"
              disabled={quick.isPending}
              onClick={() => quick.mutate({ budget: budget.id, amount: String(amount) })}
            >
              +{amount}
            </button>
          ))}
          <form
            className="flex items-center gap-1"
            onSubmit={(event) => {
              event.preventDefault()
              const amount = normalizeDecimal(other)
              if (toCents(amount) <= 0) return
              quick.mutate({ budget: budget.id, amount }, { onSuccess: () => setOther('') })
            }}
          >
            <input
              className="field-input amount w-20 rounded-row bg-surface px-3 py-1.5 text-right"
              inputMode="decimal"
              placeholder={pgettext('importo', 'Altro')}
              aria-label={gettext('Altro importo')}
              value={other}
              onChange={(event) => setOther(event.target.value)}
            />
            <button
              type="submit"
              className="btn-text btn-sm"
              aria-label={gettext('Segna al volo')}
              disabled={quick.isPending || !other}
            >
              <Icon name="add" size={20} />
            </button>
          </form>
        </div>
      )}
      <ErrorBanner error={quick.error ?? undo.error} />

      {budget.spends.length > 0 && (
        <div>
          <button
            type="button"
            className="btn-text btn-sm -ml-3"
            aria-expanded={listOpen}
            onClick={() => setListOpen((open) => !open)}
          >
            <Icon name={listOpen ? 'expand_less' : 'expand_more'} size={18} />
            {interpolate(ngettext('%s spesa al volo', '%s spese al volo', budget.spends.length), [
              budget.spends.length,
            ])}
          </button>
          {listOpen && (
            <ul className="mt-1 grid gap-1">
              {budget.spends.map((spend) => (
                <li key={spend.id} className="flex items-center gap-3 text-body-medium">
                  <span className={spend.replaced_by ? 'amount line-through opacity-60' : 'amount'}>
                    {money(spend.amount)}
                  </span>
                  <span className="min-w-0 flex-1 truncate text-body-small text-on-surface-variant">
                    {formatDate(spend.spent_at.slice(0, 10))} · {spend.user_name}
                    {spend.replaced_by && ' · ' + gettext('sostituita dal movimento vero')}
                  </span>
                  {spend.user === user?.id && !spend.replaced_by && (
                    <IconButton
                      icon="undo"
                      label={gettext('Annulla la spesa al volo')}
                      onClick={() => undo.mutate({ budget: budget.id, spend: spend.id })}
                    />
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  )
}

function BudgetModal({
  tracker,
  budget,
  onClose,
}: {
  tracker: Tracker
  budget: BudgetStatus | null
  onClose: () => void
}) {
  const save = useSaveBudget(tracker.id)
  const remove = useDeleteBudget(tracker.id)
  const confirm = useConfirm()
  const [formError, setFormError] = useState<string | null>(null)

  return (
    <Modal
      open
      onClose={onClose}
      title={budget ? gettext('Modifica budget') : gettext('Nuovo budget')}
    >
      <form
        className="grid gap-3"
        onSubmit={async (event) => {
          event.preventDefault()
          const form = new FormData(event.currentTarget)
          const category = String(form.get('category') ?? '')
          const quick = String(form.get('quick'))
            .split(/[^0-9]+/)
            .filter(Boolean)
            .map(Number)
          if (!category) return setFormError(gettext('Scegli una categoria.'))
          if (quick.length < 1 || quick.length > 4) {
            return setFormError(gettext('Da uno a quattro tasti rapidi.'))
          }
          setFormError(null)
          await save.mutateAsync({
            id: budget?.id,
            category,
            user: String(form.get('user') ?? '') || null,
            amount: normalizeDecimal(String(form.get('amount'))),
            quick_amounts: quick,
          })
          onClose()
        }}
      >
        <ErrorBanner error={formError ?? save.error ?? remove.error} />
        <Field label={gettext('Categoria')}>
          <CategorySelect
            trackerId={tracker.id}
            type="expense"
            hideArchived
            name="category"
            defaultValue={budget?.category}
            emptyLabel={gettext('Scegli')}
          />
        </Field>
        <Field label={gettext('Limite al mese')}>
          <input
            className="field-input amount text-right"
            name="amount"
            required
            inputMode="decimal"
            defaultValue={budget?.amount.replace('.', ',')}
          />
        </Field>
        <Field
          label={gettext('Di chi')}
          hint={gettext('Per una persona conta solo la sua quota delle spese divise.')}
        >
          <SelectField
            name="user"
            defaultValue={budget?.user ?? ''}
            options={[
              { value: '', label: gettext('Tutto il tracker') },
              ...activeMembers(tracker).map((member) => ({
                value: member.user!.id,
                label: member.display_name,
              })),
            ]}
          />
        </Field>
        <Field
          label={gettext('Tasti rapidi')}
          hint={gettext('Fino a quattro importi interi, per la pagina e per il widget.')}
        >
          <input
            className="field-input"
            name="quick"
            required
            defaultValue={(budget?.quick_amounts ?? [5, 10, 20]).join(' ')}
          />
        </Field>
        <button className="btn-filled w-full" disabled={save.isPending}>
          {save.isPending ? gettext('Salvo…') : gettext('Salva')}
        </button>
        {budget && (
          <button
            type="button"
            className="btn-text w-full text-error"
            onClick={async () => {
              const ok = await confirm({
                title: interpolate(
                  gettext('Eliminare il budget %(name)s?'),
                  { name: budget.category_name },
                  true,
                ),
                confirmLabel: gettext('Elimina'),
                destructive: true,
              })
              if (!ok) return
              await remove.mutateAsync(budget.id)
              onClose()
            }}
          >
            {gettext('Elimina')}
          </button>
        )}
      </form>
    </Modal>
  )
}

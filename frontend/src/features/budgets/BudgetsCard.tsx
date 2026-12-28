import { Link } from 'react-router-dom'

import { useBudgets } from '../../api/hooks'
import { CategoryDot } from '../../components/selects'
import { Icon } from '../../components/ui'
import { monthKey, todayIso } from '../../lib/format'
import { gettext, interpolate } from '../../lib/i18n'
import { formatCents, toCents } from '../../lib/money'
import type { Membership, Tracker } from '../../lib/types'
import { BudgetBar } from './BudgetBar'

/** Quanti budget si vedono in Oggi: i piu' vicini al limite. */
const SHOWN = 4

export function BudgetsCard({ tracker, person }: { tracker: Tracker; person: Membership | null }) {
  const { data } = useBudgets(tracker.id, monthKey(todayIso()))
  const budgets = (data?.budgets ?? [])
    .filter((budget) => !person || !budget.user || budget.user === person.user!.id)
    .sort((a, b) => b.percent - a.percent)
  if (budgets.length === 0) return null

  return (
    <section className="rounded-panel bg-surface-container-low p-5 md:p-6">
      <div className="mb-4 flex items-center gap-3">
        <h2 className="flex-1 text-title-medium">{gettext('Budget del mese')}</h2>
        <Link to={`/t/${tracker.id}/budget`} className="btn-text btn-sm">
          {gettext('Vedi tutti')}
          <Icon name="chevron_right" size={18} />
        </Link>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {budgets.slice(0, SHOWN).map((budget) => {
          const remaining = toCents(budget.remaining)
          return (
            <div key={budget.id} className="grid gap-2">
              <div className="flex items-center gap-2 text-body-medium">
                <CategoryDot
                  category={{
                    name: budget.category_name,
                    color: budget.category_color,
                    icon: budget.category_icon,
                  }}
                />
                <span className="min-w-0 flex-1 truncate font-medium">
                  {budget.category_name}
                  {budget.user_detail && ' · ' + budget.user_detail.display_name}
                </span>
                <span className="amount">
                  {interpolate(remaining >= 0 ? gettext('restano %s') : gettext('oltre di %s'), [
                    formatCents(Math.abs(remaining), tracker.currency),
                  ])}
                </span>
              </div>
              <BudgetBar budget={budget} height={8} />
            </div>
          )
        })}
      </div>
    </section>
  )
}

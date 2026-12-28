import type { BudgetStatus } from '../../lib/types'

/** Colore dello stato: rosso oltre il limite, ambra dall'80%, verde sotto. */
export function budgetTone(percent: number): string {
  if (percent >= 100) return 'var(--error)'
  if (percent >= 80) return 'var(--warning)'
  return 'var(--primary)'
}

/** La parte piena sono i movimenti registrati, quella chiara le spese al volo. */
export function BudgetBar({ budget, height = 10 }: { budget: BudgetStatus; height?: number }) {
  const limit = Number(budget.amount)
  const registered = Math.min(100, (Number(budget.registered) / limit) * 100)
  const quick = Math.min(100 - registered, (Number(budget.quick) / limit) * 100)
  const color = budgetTone(budget.percent)
  return (
    <div
      role="progressbar"
      aria-valuenow={Math.min(100, budget.percent)}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={budget.category_name}
      className="flex w-full overflow-hidden rounded-pill"
      style={{ height, background: 'var(--outline-variant)' }}
    >
      <div style={{ width: `${registered}%`, background: color }} />
      <div style={{ width: `${quick}%`, background: color, opacity: 0.5 }} />
    </div>
  )
}

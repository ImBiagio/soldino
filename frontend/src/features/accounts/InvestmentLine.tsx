import { gettext, interpolate, intlLocale } from '../../lib/i18n'
import { formatMoney, formatSignedCents, toCents } from '../../lib/money'
import type { Account } from '../../lib/types'

/** Versato e guadagno di un investimento: valore meno versato (ADR 0029). */
export function InvestmentLine({ account, currency }: { account: Account; currency: string }) {
  const contributed = toCents(account.contributed)
  const gain = toCents(account.current_balance) - contributed
  // Ripreso tutto (o piu' di quanto messo): una percentuale non dice niente.
  const percent =
    contributed > 0
      ? new Intl.NumberFormat(intlLocale(), {
          style: 'percent',
          maximumFractionDigits: 1,
          signDisplay: 'exceptZero',
        }).format(gain / contributed)
      : null
  return (
    <p className="text-body-small text-on-surface-variant">
      {interpolate(
        gettext('versato %(amount)s'),
        { amount: formatMoney(account.contributed, currency) },
        true,
      )}{' '}
      ·{' '}
      <span className={gain < 0 ? 'amount text-error' : 'amount text-primary'}>
        {formatSignedCents(gain, currency)}
        {percent && ` (${percent})`}
      </span>
    </p>
  )
}

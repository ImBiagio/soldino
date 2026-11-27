import clsx from 'clsx'
import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipProps,
} from 'recharts'

import { useForecast } from '../../api/hooks'
import { categoryColor } from '../../lib/colors'
import { monthLabel } from '../../lib/format'
import { categoryIcon } from '../../lib/icons'
import { formatCents, formatMoney, formatSignedCents, toCents } from '../../lib/money'
import type { Forecast as ForecastData, Tracker, UUID } from '../../lib/types'
import { gettext, interpolate, intlLocale, ngettext } from '../../lib/i18n'
import { ErrorBanner, Icon, IconCircle, Segmented, Skeleton, Stat } from '../../components/ui'

type Months = '3' | '6' | '12'
const MONTH_OPTIONS: { value: Months; label: string }[] = (['3', '6', '12'] as const).map(
  (value) => ({
    value,
    label: interpolate(gettext('%(count)s mesi'), { count: value }, true),
  }),
)

/** Un mese del grafico: passato (vero), in corso (stimato a fine mese) o futuro (medio). */
interface MonthBar {
  month: string
  /** Euro come numero solo per disegnare: i valori mostrati passano da formatCents. */
  net: number
  kind: 'past' | 'current' | 'future'
  balance: number | null
  band: [number, number] | null
}

/**
 * Come stai andando e dove porta la media: il mese in corso contro la media
 * dei mesi completi passati, il risparmio medio e il patrimonio proiettato.
 * Parte sempre da oggi, quindi non segue il periodo scelto sopra; la persona
 * si', come il resto della pagina.
 */
export function Forecast({
  tracker,
  person,
  personName,
  categoryActive,
}: {
  tracker: Tracker
  person: UUID | ''
  personName?: string
  categoryActive: boolean
}) {
  const [params, setParams] = useSearchParams()
  const lookback = (params.get('media') as Months | null) ?? '6'
  const horizon = (params.get('prospetto') as Months | null) ?? '6'
  const setParam = (key: string, value: Months) => {
    const next = new URLSearchParams(params)
    next.set(key, value)
    setParams(next, { replace: true })
  }
  const [asTable, setAsTable] = useState(false)

  const forecast = useForecast(tracker.id, {
    lookback: Number(lookback),
    horizon: Number(horizon),
    user_id: person || undefined,
  })
  const data = forecast.data
  const currency = tracker.currency
  const bars = useMemo(() => (data ? monthBars(data) : []), [data])

  return (
    <section className="card-m3 p-6">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-2xl">
          <h2 className="text-title-medium">
            {personName
              ? interpolate(
                  gettext('Come sta andando %(name)s, e i prospetti'),
                  { name: personName },
                  true,
                )
              : gettext('Come stai andando, e i prospetti')}
          </h2>
          <p className="mt-1 text-body-small text-on-surface-variant">
            {gettext(
              'Il mese in corso contro la media dei mesi completi precedenti, e dove porta quella media. Parte sempre da oggi: il periodo scelto sopra qui non conta.',
            )}
            {categoryActive && ' ' + gettext('Il filtro categoria qui non si applica.')}
          </p>
        </div>
        <button type="button" className="chip-outlined" onClick={() => setAsTable(!asTable)}>
          <Icon name={asTable ? 'bar_chart' : 'table_rows'} size={18} />
          {asTable ? gettext('Grafico') : gettext('Tabella')}
        </button>
      </div>

      <div className="mb-5 flex flex-wrap items-center gap-x-6 gap-y-3">
        <label className="flex flex-wrap items-center gap-2 text-body-medium text-on-surface-variant">
          {gettext('Media degli ultimi')}
          <Segmented<Months>
            value={lookback}
            onChange={(value) => setParam('media', value)}
            options={MONTH_OPTIONS}
          />
        </label>
        <label className="flex flex-wrap items-center gap-2 text-body-medium text-on-surface-variant">
          {gettext('Prospetto per i prossimi')}
          <Segmented<Months>
            value={horizon}
            onChange={(value) => setParam('prospetto', value)}
            options={MONTH_OPTIONS}
          />
        </label>
      </div>

      <ErrorBanner error={forecast.error} />

      {!data ? (
        <Skeleton className="h-[360px] rounded-card" />
      ) : data.months_used === 0 ? (
        <p className="py-6 text-body-medium text-on-surface-variant">
          {gettext(
            'Per una media serve almeno un mese completo di movimenti: i prospetti compaiono dal mese prossimo.',
          )}
        </p>
      ) : (
        <div className={clsx('grid gap-6', forecast.isFetching && 'opacity-70')}>
          <Figures data={data} currency={currency} horizon={Number(horizon)} />
          {asTable ? (
            <MonthTable bars={bars} currency={currency} />
          ) : (
            <div className="grid gap-6 lg:grid-cols-2">
              <NetChart bars={bars} data={data} currency={currency} />
              <BalanceChart bars={bars} currency={currency} />
            </div>
          )}
          <CategoryPace data={data} currency={currency} />
        </div>
      )}
    </section>
  )
}

/* ------------------------------------------------------------- numeri -- */

function Figures({
  data,
  currency,
  horizon,
}: {
  data: ForecastData
  currency: string
  horizon: number
}) {
  const current = data.current_month
  const spent = toCents(current.expense)
  const expected = toCents(current.expected_expense)
  const pace = expected > 0 ? Math.round(((spent - expected) / expected) * 100) : null
  const last = data.projection.at(-1)!
  const averageNet = toCents(data.average.net)
  const projectedNet = toCents(current.projected_net)
  const based = interpolate(
    ngettext('media di %(count)s mese', 'media di %(count)s mesi', data.months_used),
    { count: data.months_used },
    true,
  )

  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <Stat
        label={gettext('Speso questo mese')}
        value={formatMoney(current.expense, currency)}
        tone={pace !== null && pace > 0 ? 'negative' : 'neutral'}
        icon={pace !== null && pace > 0 ? 'trending_up' : 'trending_down'}
        hint={
          pace === null
            ? interpolate(gettext('%(pct)s% del mese passato'), { pct: current.elapsed_pct }, true)
            : interpolate(
                pace > 0
                  ? gettext('%(pct)s% sopra la media a questo punto (%(expected)s)')
                  : gettext('%(pct)s% sotto la media a questo punto (%(expected)s)'),
                { pct: Math.abs(pace), expected: formatCents(expected, currency) },
                true,
              )
        }
      />
      <Stat
        label={gettext('Fine mese stimata')}
        value={formatSignedCents(projectedNet, currency)}
        tone={projectedNet < 0 ? 'negative' : 'positive'}
        icon="event"
        hint={
          current.savings_rate === null
            ? gettext('risparmio stimato del mese')
            : interpolate(
                gettext('risparmio del %(pct)s% delle entrate'),
                { pct: current.savings_rate },
                true,
              )
        }
      />
      <Stat
        label={gettext('Risparmio medio al mese')}
        value={formatSignedCents(averageNet, currency)}
        tone={averageNet < 0 ? 'negative' : 'positive'}
        icon="savings"
        hint={
          data.average.savings_rate === null
            ? based
            : interpolate(
                gettext('il %(pct)s% delle entrate · %(based)s'),
                { pct: data.average.savings_rate, based },
                true,
              )
        }
      />
      <Stat
        label={interpolate(
          ngettext('Patrimonio fra %(count)s mese', 'Patrimonio fra %(count)s mesi', horizon),
          { count: horizon },
          true,
        )}
        value={formatMoney(last.balance, currency)}
        icon="query_stats"
        hint={interpolate(
          gettext('%(change)s da oggi (%(today)s)'),
          {
            change: formatSignedCents(
              toCents(last.balance) - toCents(data.balance_today),
              currency,
            ),
            today: formatMoney(data.balance_today, currency),
          },
          true,
        )}
      />
    </div>
  )
}

/* ------------------------------------------------------------ grafici -- */

function monthBars(data: ForecastData): MonthBar[] {
  const toEuro = (value: string) => toCents(value) / 100
  const past: MonthBar[] = data.history.map((row) => ({
    month: row.month,
    net: toEuro(row.net),
    kind: 'past',
    balance: null,
    band: null,
  }))
  const ahead: MonthBar[] = data.projection.map((point, index) => ({
    month: point.month,
    net: toEuro(index === 0 ? data.current_month.projected_net : data.average.net),
    kind: index === 0 ? 'current' : 'future',
    balance: toEuro(point.balance),
    band: [toEuro(point.low), toEuro(point.high)],
  }))
  return [...past, ...ahead]
}

function shortMonth(month: string): string {
  const [year, number] = month.split('-')
  const label = monthLabel(Number(number)).slice(0, 3)
  return number === '01' ? `${label} ${year.slice(2)}` : label
}

function longMonth(month: string): string {
  const [year, number] = month.split('-')
  return `${monthLabel(Number(number))} ${year}`
}

function useCompact(currency: string) {
  return new Intl.NumberFormat(intlLocale(), {
    style: 'currency',
    currency,
    notation: 'compact',
    maximumFractionDigits: 1,
  })
}

const AXIS = {
  tickLine: false,
  tick: { fill: 'var(--on-surface-variant)', fontSize: 12 },
} as const

/** Il risparmio di ogni mese: pieno quello successo, tenue quello stimato. */
function NetChart({
  bars,
  data,
  currency,
}: {
  bars: MonthBar[]
  data: ForecastData
  currency: string
}) {
  const compact = useCompact(currency)
  const average = toCents(data.average.net) / 100
  return (
    <figure>
      <figcaption className="mb-2 text-title-small">
        {gettext('Risparmio mese per mese')}
      </figcaption>
      <div className="h-[240px]" role="img" aria-label={gettext('Risparmio mese per mese')}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={bars} margin={{ left: 0, right: 8, top: 8 }} barCategoryGap={4}>
            <CartesianGrid vertical={false} stroke="var(--outline-variant)" strokeWidth={1} />
            <XAxis
              dataKey="month"
              tickFormatter={shortMonth}
              axisLine={{ stroke: 'var(--outline-variant)' }}
              interval="preserveStartEnd"
              {...AXIS}
            />
            <YAxis
              width={64}
              axisLine={false}
              tickFormatter={(value: number) => compact.format(value)}
              {...AXIS}
            />
            <ReferenceLine y={0} stroke="var(--outline)" strokeWidth={1} />
            <ReferenceLine
              y={average}
              stroke="var(--on-surface-variant)"
              strokeDasharray="4 4"
              strokeWidth={1}
            />
            <Tooltip
              cursor={{ fill: 'var(--surface-container-high)' }}
              content={<MonthTooltip currency={currency} />}
            />
            <Bar dataKey="net" radius={[4, 4, 4, 4]} maxBarSize={36} isAnimationActive={false}>
              {bars.map((bar) => (
                <Cell
                  key={bar.month}
                  fill={bar.net < 0 ? 'var(--error)' : 'var(--primary)'}
                  fillOpacity={bar.kind === 'past' ? 1 : 0.35}
                  stroke={
                    bar.kind === 'past' ? 'none' : bar.net < 0 ? 'var(--error)' : 'var(--primary)'
                  }
                  strokeDasharray="3 3"
                />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="mt-2 flex flex-wrap gap-4 text-body-small text-on-surface-variant">
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-2.5 rounded-sm bg-primary" />
          {gettext('Successo')}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span
            className="inline-block h-2.5 w-2.5 rounded-sm border border-dashed border-primary"
            style={{ background: 'color-mix(in srgb, var(--primary) 35%, transparent)' }}
          />
          {gettext('Stimato')}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block w-4 border-t border-dashed border-on-surface-variant" />
          {interpolate(
            gettext('Media: %(amount)s'),
            { amount: formatSignedCents(toCents(data.average.net), currency) },
            true,
          )}
        </span>
      </div>
    </figure>
  )
}

/** Il patrimonio a fine mese, con la forbice fra il mese peggiore e il migliore. */
function BalanceChart({ bars, currency }: { bars: MonthBar[]; currency: string }) {
  const compact = useCompact(currency)
  const points = bars.filter((bar) => bar.kind !== 'past')
  const min = Math.min(...points.map((p) => p.band![0]))
  return (
    <figure>
      <figcaption className="mb-2 text-title-small">{gettext('Patrimonio previsto')}</figcaption>
      <div className="h-[240px]" role="img" aria-label={gettext('Patrimonio previsto')}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={points} margin={{ left: 0, right: 12, top: 8 }}>
            <CartesianGrid vertical={false} stroke="var(--outline-variant)" strokeWidth={1} />
            <XAxis
              dataKey="month"
              tickFormatter={shortMonth}
              axisLine={{ stroke: 'var(--outline-variant)' }}
              interval="preserveStartEnd"
              {...AXIS}
            />
            <YAxis
              width={64}
              axisLine={false}
              domain={['auto', 'auto']}
              tickFormatter={(value: number) => compact.format(value)}
              {...AXIS}
            />
            {min < 0 && <ReferenceLine y={0} stroke="var(--outline)" strokeWidth={1} />}
            <Tooltip
              cursor={{ stroke: 'var(--outline)', strokeWidth: 1 }}
              content={<MonthTooltip currency={currency} />}
            />
            <Area
              type="monotone"
              dataKey="band"
              stroke="none"
              fill="var(--primary)"
              fillOpacity={0.12}
              isAnimationActive={false}
              activeDot={false}
            />
            <Line
              type="monotone"
              dataKey="balance"
              stroke="var(--primary)"
              strokeWidth={2}
              dot={{ r: 3, fill: 'var(--primary)', stroke: 'var(--surface)', strokeWidth: 2 }}
              activeDot={{ r: 5, stroke: 'var(--surface)', strokeWidth: 2 }}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <div className="mt-2 flex flex-wrap gap-4 text-body-small text-on-surface-variant">
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-0.5 w-4 rounded bg-primary" />
          {gettext('Con il mese medio')}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span
            className="inline-block h-2.5 w-4 rounded-sm"
            style={{ background: 'color-mix(in srgb, var(--primary) 12%, transparent)' }}
          />
          {gettext('Fra il mese peggiore e il migliore')}
        </span>
      </div>
    </figure>
  )
}

function MonthTooltip({
  active,
  payload,
  currency,
}: TooltipProps<number, string> & { currency: string }) {
  if (!active || !payload?.length) return null
  const bar = payload[0].payload as MonthBar
  const note = {
    past: gettext('Com’è andata'),
    current: gettext('Stima a fine mese'),
    future: gettext('Con il mese medio'),
  }[bar.kind]
  const euros = (value: number) => Math.round(value * 100)
  return (
    <div className="rounded-row bg-surface px-3 py-2 text-body-small shadow-fab">
      <p className="font-medium capitalize">{longMonth(bar.month)}</p>
      <p className="mb-1 text-on-surface-variant">{note}</p>
      <p className="flex justify-between gap-4">
        <span className="text-on-surface-variant">{gettext('Risparmio')}</span>
        <span className="amount font-medium">{formatSignedCents(euros(bar.net), currency)}</span>
      </p>
      {bar.balance !== null && (
        <p className="flex justify-between gap-4">
          <span className="text-on-surface-variant">{gettext('Patrimonio')}</span>
          <span className="amount font-medium">{formatCents(euros(bar.balance), currency)}</span>
        </p>
      )}
      {bar.band && (
        <p className="flex justify-between gap-4">
          <span className="text-on-surface-variant">{gettext('Forbice')}</span>
          <span className="amount">
            {formatCents(euros(bar.band[0]), currency)} –{' '}
            {formatCents(euros(bar.band[1]), currency)}
          </span>
        </p>
      )}
    </div>
  )
}

/** Vista tabella degli stessi numeri dei due grafici. */
function MonthTable({ bars, currency }: { bars: MonthBar[]; currency: string }) {
  const kind = {
    past: gettext('successo'),
    current: gettext('stima'),
    future: gettext('media'),
  }
  return (
    <div className="max-h-[360px] overflow-auto">
      <table className="w-full text-body-medium">
        <thead className="sticky top-0 bg-surface-container-low text-left text-body-small text-on-surface-variant">
          <tr>
            <th className="py-2 font-medium">{gettext('Mese')}</th>
            <th className="py-2 text-right font-medium">{gettext('Risparmio')}</th>
            <th className="py-2 text-right font-medium">{gettext('Patrimonio a fine mese')}</th>
          </tr>
        </thead>
        <tbody>
          {bars.map((bar) => (
            <tr key={bar.month} className="border-t border-outline-variant">
              <td className="py-2">
                <span className="capitalize">{longMonth(bar.month)}</span>{' '}
                <span className="text-body-small text-on-surface-variant">· {kind[bar.kind]}</span>
              </td>
              <td className={clsx('amount py-2 text-right', bar.net < 0 && 'text-error')}>
                {formatSignedCents(Math.round(bar.net * 100), currency)}
              </td>
              <td className="amount py-2 text-right font-medium">
                {bar.balance === null ? '—' : formatCents(Math.round(bar.balance * 100), currency)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/* ---------------------------------------------------------- categorie -- */

/**
 * Le uscite piu' pesanti: quanto speso finora contro la media mensile. La
 * tacca e' dove la media direbbe di essere oggi.
 */
function CategoryPace({ data, currency }: { data: ForecastData; currency: string }) {
  if (data.by_category.length === 0) return null
  const max = Math.max(
    ...data.by_category.map((row) => Math.max(toCents(row.average), toCents(row.current))),
    1,
  )
  return (
    <div>
      <h3 className="text-title-small">{gettext('Uscite del mese per categoria')}</h3>
      <p className="mb-3 text-body-small text-on-surface-variant">
        {gettext(
          'La barra è quanto speso finora, la tacca è dove saresti oggi con la media, il fondo grigio è la media di un mese intero.',
        )}
      </p>
      <ul className="grid gap-x-8 gap-y-2 md:grid-cols-2">
        {data.by_category.map((row, index) => {
          const current = toCents(row.current)
          const expected = toCents(row.expected)
          const average = toCents(row.average)
          const over = current > expected
          return (
            <li
              key={row.category_id ?? 'none'}
              className="grid grid-cols-[32px_1fr] items-center gap-3"
              title={interpolate(
                gettext('%(name)s: %(current)s finora, media %(average)s al mese'),
                {
                  name: row.category_name,
                  current: formatCents(current, currency),
                  average: formatCents(average, currency),
                },
                true,
              )}
            >
              <IconCircle
                name={categoryIcon({ name: row.category_name, icon: row.icon })}
                color={row.category_id ? row.color : categoryColor(undefined, index)}
                size={32}
              />
              <span className="min-w-0">
                <span className="flex items-baseline justify-between gap-2">
                  <span className="truncate text-body-medium font-medium">{row.category_name}</span>
                  <span className="amount shrink-0 text-body-small">
                    <span className={clsx(over && 'text-error')}>
                      {formatCents(current, currency)}
                    </span>
                    <span className="text-on-surface-variant">
                      {' / '}
                      {formatCents(average, currency)}
                    </span>
                  </span>
                </span>
                <span className="relative mt-1 block h-2 rounded-sm bg-surface-container-high">
                  <span
                    className="absolute inset-y-0 left-0 rounded-sm"
                    style={{
                      width: `${Math.min((average / max) * 100, 100)}%`,
                      background: 'var(--outline-variant)',
                    }}
                  />
                  <span
                    className="absolute inset-y-0 left-0 rounded-sm"
                    style={{
                      width: `${current ? Math.max((current / max) * 100, 1) : 0}%`,
                      background: over ? 'var(--error)' : 'var(--primary)',
                    }}
                  />
                  <span
                    className="absolute -inset-y-0.5 w-0.5 rounded bg-on-surface"
                    style={{ left: `${(expected / max) * 100}%` }}
                  />
                </span>
              </span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

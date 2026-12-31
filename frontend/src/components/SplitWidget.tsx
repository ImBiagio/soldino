import clsx from 'clsx'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { initials } from '../lib/format'
import {
  allocate,
  formatMoney,
  fromCents,
  normalizeDecimal,
  normalizePercentages,
  toCents,
} from '../lib/money'
import { memberColor } from '../lib/colors'
import type { Membership, SplitInput, UUID } from '../lib/types'
import { Avatar, Icon, MemberChips, StatusPill } from './ui'
import { gettext, interpolate, intlLocale } from '../lib/i18n'

export type SplitMode = 'personal' | 'other' | 'default' | 'percent' | 'amount'

/** "Solo mia" e "Spetta solo all'altro": tutto a una persona sola (personalUser). */
export function isSingle(mode: SplitMode): boolean {
  return mode === 'personal' || mode === 'other'
}

export interface SplitState {
  mode: SplitMode
  /** In "Solo mia" e "Spetta solo all'altro": l'unico beneficiario. */
  personalUser: UUID
  /** Percentuali per utente, come stringhe che sommano a 100 (mode = default | percent). */
  percentages: Record<UUID, string>
  /** Importi esatti per utente, come stringhe (mode = amount). */
  amounts: Record<UUID, string>
  /** Chi non partecipa alla spesa: la divisione si fa solo fra gli altri. */
  excluded?: UUID[]
}

/** Chi partecipa alla spesa: i membri meno quelli tolti con la spunta. */
export function splitParticipants(state: SplitState, members: Membership[]): Membership[] {
  const excluded = new Set(state.excluded ?? [])
  if (isSingle(state.mode) || excluded.size === 0) return members
  return members.filter((m) => !excluded.has(m.user!.id))
}

/**
 * Mette o toglie una persona dalla spesa. Le percentuali si rifanno solo fra
 * chi resta: quelle di default, oppure quelle gia' scelte in proporzione.
 * L'ultima persona non si toglie.
 */
export function toggleParticipant(
  state: SplitState,
  members: Membership[],
  userId: UUID,
): SplitState {
  const excluded = new Set(state.excluded ?? [])
  if (excluded.has(userId)) excluded.delete(userId)
  else if (members.length - excluded.size <= 1) return state
  else excluded.add(userId)

  const active = members.filter((m) => !excluded.has(m.user!.id))
  const defaults = defaultPercentages(active)
  let shares = defaults
  if (state.mode === 'percent') {
    // Chi rientra (era a zero) parte dalla sua quota di default.
    const weights = active.map((m) => {
      const current = pctToBp(state.percentages[m.user!.id])
      return current > 0 ? current : toCents(defaults[m.user!.id])
    })
    const pcts = normalizePercentages(weights)
    shares = Object.fromEntries(active.map((m, i) => [m.user!.id, pcts[i]])) as Record<UUID, string>
  }
  return {
    ...state,
    excluded: [...excluded],
    percentages: Object.fromEntries(
      members.map((m) => [m.user!.id, shares[m.user!.id] ?? '0.00']),
    ) as Record<UUID, string>,
    amounts: Object.fromEntries(
      members.map((m) => [
        m.user!.id,
        excluded.has(m.user!.id) ? '0.00' : (state.amounts[m.user!.id] ?? '0.00'),
      ]),
    ) as Record<UUID, string>,
  }
}

/**
 * Le quote di default del tracker sono pesi (100/50 e' lecito): qui diventano
 * percentuali vere. Pesi tutti a zero = parti uguali, come fa il backend.
 */
export function defaultPercentages(members: Membership[]): Record<UUID, string> {
  const weights = members.map((m) => toCents(m.default_share_pct))
  const pcts = normalizePercentages(weights.some((w) => w > 0) ? weights : members.map(() => 1))
  return Object.fromEntries(members.map((m, i) => [m.user!.id, pcts[i]])) as Record<UUID, string>
}

/** ``mode``: "personal" nel tracking continuo, "default" nei gruppi (ADR 0010). */
export function initialSplitState(
  members: Membership[],
  paidBy: UUID,
  mode: SplitMode = 'personal',
): SplitState {
  return {
    mode,
    personalUser: paidBy,
    percentages: defaultPercentages(members),
    amounts: Object.fromEntries(members.map((m) => [m.user!.id, '0.00'])) as Record<UUID, string>,
  }
}

export function splitStateFromTransaction(
  members: Membership[],
  splits: { user: UUID; share_pct: string; share_amount: string }[],
  paidBy: UUID,
  amount: string,
): SplitState {
  const base = initialSplitState(members, paidBy)
  if (splits.length === 1) {
    // Pagata da uno e tutta di un altro: "Spetta solo all'altro".
    const mode = splits[0].user === paidBy ? 'personal' : 'other'
    return { ...base, mode, personalUser: splits[0].user }
  }
  const byUser = new Map(splits.map((s) => [s.user, s]))
  const percentages = Object.fromEntries(
    members.map((m) => [m.user!.id, byUser.get(m.user!.id)?.share_pct ?? '0.00']),
  ) as Record<UUID, string>
  const amounts = Object.fromEntries(
    members.map((m) => [m.user!.id, byUser.get(m.user!.id)?.share_amount ?? '0.00']),
  ) as Record<UUID, string>

  // Le percentuali salvate hanno due decimali: 333,33 su 1000 e' 33,33%, che
  // riapplicato da' 333,30. Se non riproducono gli importi si riapre a importi
  // esatti, altrimenti un salvataggio qualsiasi sposterebbe dei centesimi.
  const weights = members.map((m) => toCents(percentages[m.user!.id]))
  const replay = allocate(toCents(amount), weights)
  const faithful = members.every((m, i) => replay[i] === toCents(amounts[m.user!.id]))
  // Chi non ha una quota non partecipa: riaprendo la spesa resta senza spunta.
  // In due non ci sono spunte: lo zero resta una quota modificabile.
  const excluded =
    members.length > 2
      ? members
          .map((m) => m.user!.id)
          .filter((id) => toCents(percentages[id]) === 0 && toCents(amounts[id]) === 0)
      : []
  return { ...base, mode: faithful ? 'percent' : 'amount', percentages, amounts, excluded }
}

/** Traduce lo stato del widget nel payload accettato dall'API. */
export function toSplitPayload(
  state: SplitState,
  members: Membership[],
): { splits_input: SplitInput[] } {
  if (isSingle(state.mode)) {
    return { splits_input: [{ user: state.personalUser, share_pct: '100.00' }] }
  }
  // Chi e' escluso non ha una quota: non si manda nemmeno a zero.
  const active = splitParticipants(state, members)
  if (state.mode === 'amount') {
    return {
      splits_input: active.map((m) => ({
        user: m.user!.id,
        share_amount: toDecimalString(state.amounts[m.user!.id] ?? '0'),
      })),
    }
  }
  return {
    splits_input: active.map((m) => ({
      user: m.user!.id,
      share_pct: toDecimalString(state.percentages[m.user!.id] ?? '0'),
    })),
  }
}

/** "12,5" -> "12.50": il formato che l'API si aspetta. */
function toDecimalString(value: string): string {
  return fromCents(toCents(value))
}

/** Il form usa questo per bloccare il salvataggio quando le quote non quadrano. */
export function splitResidualCents(
  state: SplitState,
  members: Membership[],
  amount: string,
): number {
  if (state.mode !== 'amount') return 0
  const total = toCents(amount)
  const allocated = splitParticipants(state, members).reduce(
    (sum, m) => sum + toCents(state.amounts[m.user!.id] ?? '0'),
    0,
  )
  return total - allocated
}

/** Centesimi di punto che mancano a 100% (negativo se si sfora). Solo in "percentuali". */
export function splitResidualBasisPoints(state: SplitState, members: Membership[]): number {
  if (state.mode !== 'percent') return 0
  return (
    10000 -
    splitParticipants(state, members).reduce(
      (sum, m) => sum + pctToBp(state.percentages[m.user!.id]),
      0,
    )
  )
}

function pctToBp(value: string | undefined): number {
  return Math.max(0, toCents(value ?? '0'))
}

/** "50", "66,67": niente decimali inutili. */
export function formatPct(value: string | number): string {
  return new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 2 }).format(
    Number(value) || 0,
  )
}

interface Props {
  members: Membership[]
  amount: string
  value: SplitState
  onChange: (state: SplitState) => void
  currency?: string
  compact?: boolean
  /** La barra trascinabile solo in "Percentuali" (form dei movimenti). */
  barOnlyInPercent?: boolean
  /**
   * Chi ha pagato (form dei movimenti): "Solo mia" e' sua e compare "Spetta solo
   * all'altro", per le spese pagate da uno ma tutte di un altro.
   */
  paidBy?: UUID
}

export function SplitWidget({
  members: everyone,
  amount,
  value,
  onChange,
  currency = 'EUR',
  compact,
  barOnlyInPercent,
  paidBy,
}: Props) {
  const totalCents = toCents(amount)
  // Da qui in giu' "members" e' chi partecipa: barra, percentuali e importi
  // riguardano solo loro. I colori restano quelli della lista completa.
  const excludedKey = (value.excluded ?? []).join()
  const members = useMemo(
    () => splitParticipants(value, everyone),
    [value.mode, excludedKey, everyone], // eslint-disable-line react-hooks/exhaustive-deps
  )
  const colorOf = (member: Membership) => memberColor(everyone.indexOf(member))
  const barRef = useRef<HTMLDivElement>(null)
  const [dragging, setDragging] = useState<number | null>(null)

  // In "default" le percentuali sono quelle del tracker: si riallineano se un
  // membro cambia la sua quota.
  useEffect(() => {
    if (value.mode !== 'default') return
    const defaults = defaultPercentages(members)
    const changed = members.some((m) => value.percentages[m.user!.id] !== defaults[m.user!.id])
    if (!changed) return
    onChange({
      ...value,
      percentages: Object.fromEntries(
        everyone.map((m) => [m.user!.id, defaults[m.user!.id] ?? '0.00']),
      ) as Record<UUID, string>,
    })
  }, [value.mode, members]) // eslint-disable-line react-hooks/exhaustive-deps

  const visibleMembers = members
  const others = useMemo(
    () => (paidBy ? everyone.filter((m) => m.user!.id !== paidBy) : []),
    [everyone, paidBy],
  )

  // Cambia chi paga: "Solo mia" lo segue, "Spetta solo all'altro" non puo' restare a lui.
  useEffect(() => {
    if (!paidBy) return
    if (value.mode === 'personal' && value.personalUser !== paidBy) {
      onChange({ ...value, personalUser: paidBy })
    } else if (value.mode === 'other' && value.personalUser === paidBy) {
      if (others[0]) onChange({ ...value, personalUser: others[0].user!.id })
      else onChange({ ...value, mode: 'personal' })
    }
  }, [paidBy]) // eslint-disable-line react-hooks/exhaustive-deps

  const selectMode = (mode: SplitMode) => {
    if (mode === 'personal' && paidBy) onChange({ ...value, mode, personalUser: paidBy })
    else if (mode === 'other') {
      const keep = others.some((m) => m.user!.id === value.personalUser)
      onChange({ ...value, mode, personalUser: keep ? value.personalUser : others[0].user!.id })
    } else onChange({ ...value, mode })
  }

  /** Quote in centesimi, calcolate con lo stesso algoritmo del backend. */
  const preview = useMemo(() => {
    if (isSingle(value.mode)) {
      return Object.fromEntries(
        members.map((m) => [m.user!.id, m.user!.id === value.personalUser ? totalCents : 0]),
      ) as Record<UUID, number>
    }
    if (value.mode === 'amount') {
      return Object.fromEntries(
        members.map((m) => [m.user!.id, toCents(value.amounts[m.user!.id] ?? '0')]),
      ) as Record<UUID, number>
    }
    const weights = members.map((m) => toCents(value.percentages[m.user!.id] ?? '0'))
    const parts = allocate(totalCents, weights)
    return Object.fromEntries(members.map((m, i) => [m.user!.id, parts[i]])) as Record<UUID, number>
  }, [value, members, totalCents])

  const allocated = Object.values(preview).reduce((a, b) => a + b, 0)
  const residual = totalCents - allocated
  const residualBp = splitResidualBasisPoints(value, members)
  const balanced = residual === 0 && residualBp === 0

  /** Con due persone l'altra quota si adegua da sola; da tre in su decide l'utente. */
  const setPercentage = (userId: UUID, raw: string) => {
    const percentages = { ...value.percentages, [userId]: normalizeDecimal(raw) }
    if (members.length === 2) {
      const other = members.find((m) => m.user!.id !== userId)!
      const bp = Math.min(10000, pctToBp(percentages[userId]))
      percentages[other.user!.id] = fromCents(10000 - bp)
    }
    onChange({ ...value, mode: 'percent', percentages })
  }

  /**
   * Chi riceve il centesimo dispari. Deriva da allocate(): la quota assegnata
   * supera la parte intera della divisione esatta.
   */
  const oddCentHolder = useMemo(() => {
    if (isSingle(value.mode) || value.mode === 'amount' || totalCents === 0) return null
    const weights = members.map((m) => toCents(value.percentages[m.user!.id] ?? '0'))
    const sum = weights.reduce((a, b) => a + b, 0)
    if (sum <= 0) return null
    for (let i = 0; i < members.length; i += 1) {
      const exact = (totalCents * weights[i]) / sum
      if (preview[members[i].user!.id] > Math.floor(exact)) return members[i]
    }
    return null
  }, [members, preview, totalCents, value])

  /* --- trascinamento della maniglia fra due segmenti --- */
  const handleDrag = useCallback(
    (index: number, clientX: number) => {
      const bar = barRef.current
      if (!bar || members.length < 2) return
      const rect = bar.getBoundingClientRect()
      const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width))

      // In centesimi di punto interi: la coppia trascinata conserva la sua
      // somma esatta, senza che toFixed() sui float aggiunga o tolga 0,01.
      const current = members.map((m) => pctToBp(value.percentages[m.user!.id]))
      const total = current.reduce((a, b) => a + b, 0) || 10000
      const before = current.slice(0, index).reduce((a, b) => a + b, 0)
      const pair = current[index] + current[index + 1]
      const target = Math.min(pair, Math.max(0, Math.round(ratio * total) - before))

      const next = [...current]
      next[index] = target
      next[index + 1] = pair - target

      onChange({
        ...value,
        mode: 'percent',
        percentages: Object.fromEntries(
          members.map((m, i) => [m.user!.id, fromCents(next[i])]),
        ) as Record<UUID, string>,
      })
    },
    [members, onChange, value],
  )

  useEffect(() => {
    if (dragging === null) return
    const move = (event: PointerEvent) => handleDrag(dragging, event.clientX)
    const up = () => setDragging(null)
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    return () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
    }
  }, [dragging, handleDrag])

  const barHeight = compact ? 32 : 40
  const modes: { id: SplitMode; label: string }[] = [
    { id: 'personal', label: gettext('Solo mia') },
    ...(others.length
      ? [
          {
            id: 'other' as const,
            label:
              others.length === 1
                ? interpolate(
                    gettext('Spetta solo a %(name)s'),
                    { name: others[0].display_name },
                    true,
                  )
                : gettext('Spetta a un altro'),
          },
        ]
      : []),
    { id: 'default', label: gettext('Divisi di default') },
    { id: 'percent', label: gettext('Percentuali') },
    { id: 'amount', label: gettext('Importi esatti') },
  ]

  return (
    <div className={clsx('rounded-card bg-surface-container-low', compact ? 'p-4' : 'p-5')}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <p className="text-body-large font-medium">{gettext('Come si divide')}</p>
        <StatusPill ok={balanced}>
          {residualBp !== 0
            ? residualBp > 0
              ? interpolate(
                  gettext('Manca il %(pct)s%'),
                  { pct: formatPct(fromCents(residualBp)) },
                  true,
                )
              : interpolate(
                  gettext('Oltre di %(pct)s%'),
                  { pct: formatPct(fromCents(-residualBp)) },
                  true,
                )
            : residual === 0
              ? interpolate(gettext('Quadra: %s'), [formatMoney(fromCents(allocated), currency)])
              : interpolate(gettext('Residuo %s'), [formatMoney(fromCents(residual), currency)])}
        </StatusPill>
      </div>

      <div className="mb-4 flex flex-wrap gap-2">
        {modes.map((mode) => (
          <button
            key={mode.id}
            type="button"
            onClick={() => selectMode(mode.id)}
            aria-pressed={value.mode === mode.id}
            className={value.mode === mode.id ? 'chip-selected' : 'chip-outlined'}
          >
            {value.mode === mode.id && <Icon name="check" size={18} />}
            {mode.label}
          </button>
        ))}
      </div>

      {/* Chi partecipa: togli la spunta a chi non c'entra (l'alcool di chi non beve). */}
      {!isSingle(value.mode) && everyone.length > 2 && (
        <div className="mb-4" role="group" aria-label={gettext('Chi partecipa')}>
          <p className="mb-2 flex items-baseline justify-between gap-2 text-body-medium font-medium">
            {gettext('Chi partecipa')}
            <span className="text-body-small font-normal text-on-surface-variant">
              {members.length === everyone.length
                ? gettext('Tutti: tocca un nome per toglierlo')
                : interpolate(
                    gettext('%(count)s su %(total)s'),
                    { count: members.length, total: everyone.length },
                    true,
                  )}
            </span>
          </p>
          <div className="flex flex-wrap gap-2">
            {everyone.map((member) => {
              const included = members.includes(member)
              return (
                <button
                  key={member.id}
                  type="button"
                  role="checkbox"
                  aria-checked={included}
                  disabled={included && members.length === 1}
                  onClick={() => onChange(toggleParticipant(value, everyone, member.user!.id))}
                  className={clsx(
                    included ? 'chip-selected' : 'chip-outlined',
                    !included && 'text-on-surface-variant opacity-70',
                  )}
                >
                  <Icon name={included ? 'check_box' : 'check_box_outline_blank'} size={18} />
                  {member.display_name}
                </button>
              )
            })}
          </div>
        </div>
      )}

      {value.mode === 'amount' ? (
        <div className="grid gap-2">
          {visibleMembers.map((member) => (
            <div key={member.id} className="field flex items-center gap-3">
              <Avatar name={member.display_name} size={28} color={colorOf(member)} />
              <span className="min-w-0 flex-1 truncate text-body-medium">
                {member.display_name}
              </span>
              <input
                className="field-input amount w-28 text-right"
                inputMode="decimal"
                value={value.amounts[member.user!.id] ?? '0.00'}
                onChange={(event) =>
                  onChange({
                    ...value,
                    amounts: { ...value.amounts, [member.user!.id]: event.target.value },
                  })
                }
                aria-label={interpolate(gettext('Importo di %s'), [member.display_name])}
              />
            </div>
          ))}
        </div>
      ) : barOnlyInPercent && value.mode !== 'percent' ? null : (
        <>
          <div
            ref={barRef}
            className="relative flex w-full select-none overflow-visible"
            style={{ height: barHeight, gap: 3 }}
          >
            {visibleMembers.map((member, index) => {
              const cents = preview[member.user!.id] ?? 0
              const share = totalCents > 0 ? cents : index === 0 ? 1 : 0
              return (
                <div
                  key={member.id}
                  className="flex min-w-0 items-center justify-center overflow-hidden"
                  style={{
                    flexGrow: Math.max(share, 0.0001),
                    flexBasis: 0,
                    background: colorOf(member),
                    borderRadius: barHeight / 2,
                  }}
                  title={`${member.display_name}: ${formatMoney(fromCents(cents), currency)}`}
                >
                  <span className="amount truncate px-2 text-[14px] font-semibold text-white">
                    {compact
                      ? formatMoney(fromCents(cents), currency)
                      : `${initials(member.display_name)} ${formatMoney(fromCents(cents), currency)}`}
                  </span>
                </div>
              )
            })}

            {/* maniglie: una fra ogni coppia di segmenti */}
            {!isSingle(value.mode) &&
              visibleMembers.slice(0, -1).map((member, index) => {
                const left = cumulativeRatio(visibleMembers, preview, index, totalCents)
                return (
                  <button
                    key={`handle-${member.id}`}
                    type="button"
                    aria-label={interpolate(
                      gettext('Sposta la quota fra %(first)s e %(second)s'),
                      {
                        first: member.display_name,
                        second: visibleMembers[index + 1].display_name,
                      },
                      true,
                    )}
                    onPointerDown={(event) => {
                      event.preventDefault()
                      setDragging(index)
                    }}
                    className="absolute top-1/2 z-10 -translate-x-1/2 -translate-y-1/2 cursor-ew-resize rounded-pill bg-white shadow-fab"
                    style={{ left: `${left * 100}%`, width: 8, height: barHeight - 10 }}
                  />
                )
              })}
          </div>

          {!compact && (
            <div className="mt-2 flex items-center justify-between text-body-small text-on-surface-variant">
              <span>
                {visibleMembers[0]?.display_name}{' '}
                {isSingle(value.mode)
                  ? value.personalUser === visibleMembers[0]?.user?.id
                    ? '100%'
                    : '0%'
                  : `${formatPct(value.percentages[visibleMembers[0]?.user?.id ?? ''] ?? 0)}%`}
              </span>
              {!isSingle(value.mode) && members.length > 1 && (
                <span className="text-outline">{gettext('trascina la maniglia per cambiare')}</span>
              )}
              {visibleMembers.length > 1 && (
                <span>
                  {visibleMembers[visibleMembers.length - 1].display_name}{' '}
                  {isSingle(value.mode)
                    ? value.personalUser === visibleMembers[visibleMembers.length - 1].user?.id
                      ? '100%'
                      : '0%'
                    : `${formatPct(
                        value.percentages[
                          visibleMembers[visibleMembers.length - 1].user?.id ?? ''
                        ] ?? 0,
                      )}%`}
                </span>
              )}
            </div>
          )}
        </>
      )}

      {/* Anche in "di default": si vede la percentuale e, toccandola, si passa a "Percentuali". */}
      {(value.mode === 'percent' || value.mode === 'default') && (
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          {members.map((member) => (
            <div key={member.id} className="field flex items-center gap-3">
              <Avatar name={member.display_name} size={28} color={colorOf(member)} />
              <span className="min-w-0 flex-1 truncate text-body-medium">
                {member.display_name}
              </span>
              <input
                className="field-input amount w-20 text-right"
                inputMode="decimal"
                value={value.percentages[member.user!.id] ?? '0'}
                onChange={(event) => setPercentage(member.user!.id, event.target.value)}
                aria-label={interpolate(gettext('Percentuale di %s'), [member.display_name])}
              />
              <span className="text-body-medium text-on-surface-variant">%</span>
            </div>
          ))}
        </div>
      )}

      {value.mode === 'personal' && !paidBy && (
        <MemberChips
          members={everyone}
          value={value.personalUser}
          onChange={(userId) => onChange({ ...value, personalUser: userId })}
          className="mt-3"
        />
      )}

      {/* "Spetta a un altro" in un gruppo: si sceglie a chi, fra chi non ha pagato. */}
      {value.mode === 'other' && others.length > 1 && (
        <MemberChips
          members={others}
          value={value.personalUser}
          onChange={(userId) => onChange({ ...value, personalUser: userId })}
          className="mt-3"
        />
      )}

      {value.mode === 'other' && !compact && (
        <p className="mt-3 text-body-small text-on-surface-variant">
          {interpolate(
            gettext(
              'Paga %(payer)s ma la spesa è tutta di %(name)s: %(name)s gli deve l’intero importo.',
            ),
            {
              payer: everyone.find((m) => m.user!.id === paidBy)?.display_name ?? '',
              name: everyone.find((m) => m.user!.id === value.personalUser)?.display_name ?? '',
            },
            true,
          )}
        </p>
      )}

      {!compact && oddCentHolder && (
        <p className="mt-3 text-body-small text-on-surface-variant">
          {interpolate(
            gettext(
              'Il centesimo dispari va a %(name)s: la somma delle quote è sempre esattamente il totale.',
            ),
            { name: oddCentHolder.display_name },
            true,
          )}
        </p>
      )}
    </div>
  )
}

function cumulativeRatio(
  members: Membership[],
  preview: Record<UUID, number>,
  index: number,
  totalCents: number,
): number {
  if (totalCents <= 0) return (index + 1) / members.length
  let sum = 0
  for (let i = 0; i <= index; i += 1) sum += preview[members[i].user!.id] ?? 0
  return sum / totalCents
}

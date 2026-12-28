// Etichette italiane dei valori enumerati dell'API: un solo posto per liste,
// select e chip.

import { gettext, interpolate } from './i18n'
import { formatSigned, toCents } from './money'
import type { Account, MemberRole, RecurringRule, TransactionType } from './types'

export const ROLE_LABEL: Record<MemberRole, string> = {
  owner: gettext('Proprietario'),
  editor: gettext('Editor'),
  viewer: gettext('Sola lettura'),
}

/** I ruoli assegnabili: il proprietario non si sceglie da un invito o da una select. */
export const ROLE_OPTIONS = (['editor', 'viewer'] as const).map((value) => ({
  value,
  label: ROLE_LABEL[value],
}))

export const TYPE_LABEL: Record<TransactionType, string> = {
  expense: gettext('Spesa'),
  income: gettext('Entrata'),
}

export const TYPE_OPTIONS = (['expense', 'income'] as const).map((value) => ({
  value,
  label: TYPE_LABEL[value],
}))

export const ACCOUNT_KIND_LABEL: Record<Account['kind'], string> = {
  bank: gettext('Conto corrente'),
  card: gettext('Carta'),
  cash: gettext('Contanti'),
  wallet: gettext('Wallet'),
  investment: gettext('Investimento'),
}

/** Minuscole: si leggono dentro una frase ("mensile · 01/11/2026"). */
export const FREQUENCY_LABEL: Record<RecurringRule['frequency'], string> = {
  weekly: gettext('settimanale'),
  monthly: gettext('mensile'),
  yearly: gettext('annuale'),
  custom: gettext('personalizzata'),
}

/** Le frequenze che si creano dalla UI; "personalizzata" arriva solo dall'API. */
export const FREQUENCY_OPTIONS = (['weekly', 'monthly', 'yearly'] as const).map((value) => ({
  value,
  label: FREQUENCY_LABEL[value].charAt(0).toUpperCase() + FREQUENCY_LABEL[value].slice(1),
}))

export const PERIOD_LABEL = {
  month: gettext('Mese'),
  quarter: gettext('Trimestre'),
  year: gettext('Anno'),
} as const

/** Lo scarto della riconciliazione in una parola: "Quadra" o "Scarto +12,00 €". */
export function deltaText(delta: string, currency: string): string {
  return toCents(delta) === 0
    ? gettext('Quadra')
    : interpolate(gettext('Scarto %s'), [formatSigned(delta, currency)])
}

/**
 * Il conto con la persona a cui appartiene: due persone hanno spesso un conto
 * con lo stesso nome ("Contanti", "Revolut") e nei menu non si distinguevano.
 */
export function accountLabel(account: Pick<Account, 'name' | 'owner_detail'>): string {
  const owner = account.owner_detail?.display_name
  return owner ? `${account.name} - ${owner}` : account.name
}

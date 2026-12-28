/**
 * Le sezioni di un tracker, il loro ordine e quali si vedono. Li sceglie
 * l'utente (`User.nav_order` e `User.nav_hidden`, salvati sul server cosi'
 * valgono su ogni dispositivo) per la rail desktop, la barra in basso e il menu
 * "Altro". Una voce nascosta esce dal menu, ma la sua pagina resta raggiungibile.
 */

import { gettext } from './i18n'
import type { User } from './types'

export interface Destination {
  /** Chiave stabile salvata in `nav_order` e `nav_hidden`. */
  key: string
  /** Segmento di URL sotto /t/:id. */
  to: string
  label: string
  icon: string
  end?: boolean
}

/** Ordine predefinito: e' anche quello che si ripristina. */
export const DESTINATIONS: Destination[] = [
  { key: 'oggi', to: '', label: gettext('Oggi'), icon: 'dashboard', end: true },
  { key: 'movimenti', to: 'movimenti', label: gettext('Movimenti'), icon: 'receipt_long' },
  { key: 'da-rivedere', to: 'da-rivedere', label: gettext('Da rivedere'), icon: 'inbox' },
  { key: 'conti', to: 'conti', label: gettext('Conti'), icon: 'account_balance_wallet' },
  { key: 'budget', to: 'budget', label: gettext('Budget'), icon: 'data_usage' },
  { key: 'attese', to: 'attese', label: gettext('In attesa'), icon: 'hourglass_top' },
  { key: 'grafici', to: 'grafici', label: gettext('Grafici'), icon: 'bar_chart' },
  { key: 'abbonamenti', to: 'abbonamenti', label: gettext('Ricorrenze'), icon: 'autorenew' },
  { key: 'banca', to: 'banca', label: gettext('Banca'), icon: 'account_balance' },
  { key: 'impostazioni', to: 'impostazioni', label: gettext('Setup'), icon: 'tune' },
]

/**
 * Sul mobile la bottom bar tiene le prime quattro voci visibili, le altre
 * passano nel menu. In un tracker "group" le voci sono quattro in tutto.
 */
export const MOBILE_SLOTS = 4

/**
 * Le voci nell'ordine dell'utente. Chiavi sconosciute si ignorano; le sezioni
 * che l'ordine salvato non conosce (aggiunte dopo) vanno in coda, nel loro
 * ordine predefinito.
 */
export function orderDestinations(order: readonly string[] | undefined): Destination[] {
  const position = new Map((order ?? []).map((key, index) => [key, index]))
  return [...DESTINATIONS].sort(
    (a, b) =>
      (position.get(a.key) ?? Infinity) - (position.get(b.key) ?? Infinity) ||
      DESTINATIONS.indexOf(a) - DESTINATIONS.indexOf(b),
  )
}

/** Le voci da mostrare nel menu, nell'ordine dell'utente e senza le nascoste. */
export function menuDestinations(
  user: Pick<User, 'nav_order' | 'nav_hidden'> | null | undefined,
): Destination[] {
  const hidden = new Set(user?.nav_hidden ?? [])
  return orderDestinations(user?.nav_order).filter((destination) => !hidden.has(destination.key))
}

/**
 * Sposta `key` di un posto fra le voci `visible` (quelle che l'utente vede in
 * questo momento) e restituisce l'ordine completo: le voci nascoste, per
 * esempio in un tracker "group" o tolte dal menu, restano dove sono.
 */
export function moveDestination(
  ordered: readonly Destination[],
  visible: ReadonlySet<string>,
  key: string,
  direction: -1 | 1,
): string[] {
  const keys = ordered.map((destination) => destination.key)
  const shown = keys.filter((k) => visible.has(k))
  const from = shown.indexOf(key)
  const neighbour = shown[from + direction]
  if (from < 0 || neighbour === undefined) return keys
  const a = keys.indexOf(key)
  const b = keys.indexOf(neighbour)
  ;[keys[a], keys[b]] = [keys[b], keys[a]]
  return keys
}

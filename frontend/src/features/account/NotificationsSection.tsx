import { useEffect, useState } from 'react'

import {
  useDeletePush,
  usePushConfig,
  useSaveNotifyPreferences,
  useSavePush,
} from '../../api/hooks'
import { ErrorBanner, Switch } from '../../components/ui'
import { useAuth } from '../../lib/auth'
import { gettext } from '../../lib/i18n'
import { type PushState, pushState, subscribe, unsubscribe } from '../../lib/push'
import type { User } from '../../lib/types'

type Preference = 'notify_push' | 'notify_email' | 'notify_only_news'

/** Dove arrivano gli avvisi: letture della banca e budget (ADR 0028). */
export function NotificationsSection({ user }: { user: User }) {
  const { setUser } = useAuth()
  const save = useSaveNotifyPreferences()
  const rows: { key: Preference; label: string; fallback: boolean }[] = [
    { key: 'notify_push', label: gettext('Notifiche sul telefono'), fallback: true },
    { key: 'notify_email', label: gettext('Mail'), fallback: true },
    {
      key: 'notify_only_news',
      label: gettext('Letture della banca solo se c’è qualcosa di nuovo'),
      fallback: false,
    },
  ]

  return (
    <section className="rounded-card bg-surface-container-low p-5">
      <h2 className="text-body-large font-medium">{gettext('Avvisi')}</h2>
      <p className="mt-1 text-body-small text-on-surface-variant">
        {gettext(
          'Un riepilogo dopo ogni lettura programmata dei conti in banca. I saldi stanno solo nella mail. Ogni quanto leggere i conti si sceglie nel Setup del tracker.',
        )}
      </p>
      <div className="mt-4 grid gap-3">
        {rows.map(({ key, label, fallback }) => (
          <div key={key} className="flex items-center gap-4">
            <span className="min-w-0 flex-1 text-body-medium">{label}</span>
            <Switch
              checked={user[key] ?? fallback}
              label={label}
              disabled={save.isPending}
              onChange={(checked) => save.mutate({ [key]: checked }, { onSuccess: setUser })}
            />
          </div>
        ))}
      </div>
      {(user.notify_push ?? true) && <PushRow />}
      <ErrorBanner error={save.error} />
    </section>
  )
}

/**
 * Le notifiche su questo dispositivo (ADR 0028). Lo stato vero e' quello del
 * browser (permesso e iscrizione): il server sa solo quanti dispositivi ci sono.
 */
function PushRow() {
  const { data: config } = usePushConfig()
  const save = useSavePush()
  const remove = useDeletePush()
  const [state, setState] = useState<PushState | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    void pushState().then(setState)
  }, [])

  if (!config?.enabled || state === null) return null

  async function toggle(on: boolean) {
    setBusy(true)
    setError('')
    try {
      if (on) {
        const sub = await subscribe(config!.public_key)
        if (!sub) {
          setState('denied')
          return
        }
        await save.mutateAsync(sub)
        setState('on')
      } else {
        const endpoint = await unsubscribe()
        if (endpoint) await remove.mutateAsync(endpoint)
        setState('off')
      }
    } catch {
      setError(gettext('Non sono riuscito a cambiare le notifiche: riprova.'))
    } finally {
      setBusy(false)
    }
  }

  const hint =
    state === 'ios-install'
      ? gettext(
          "Su iPhone aggiungi prima l'app alla schermata Home (Condividi → Aggiungi alla schermata Home), poi aprila da lì.",
        )
      : state === 'unsupported'
        ? gettext('Questo browser non riceve notifiche.')
        : state === 'denied'
          ? gettext(
              'Le notifiche sono bloccate: riattivale dalle impostazioni del browser per questo sito.',
            )
          : error

  return (
    <div className="mt-3">
      <div className="flex items-center gap-4">
        <span className="min-w-0 flex-1 text-body-medium">
          {gettext('Notifiche su questo dispositivo')}
        </span>
        <Switch
          checked={state === 'on'}
          label={gettext('Notifiche su questo dispositivo')}
          disabled={
            busy || state === 'unsupported' || state === 'ios-install' || state === 'denied'
          }
          onChange={(checked) => void toggle(checked)}
        />
      </div>
      {hint && <p className="mt-1 text-body-small text-on-surface-variant">{hint}</p>}
    </div>
  )
}

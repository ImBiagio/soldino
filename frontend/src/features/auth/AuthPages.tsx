import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Navigate, useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { useAuthConfig } from '../../api/hooks'
import { LanguageSwitcher } from '../../components/LanguageSwitcher'
import { ErrorBanner, Icon, Skeleton } from '../../components/ui'
import { api } from '../../lib/api'
import { loginUrl, useAuth } from '../../lib/auth'
import { gettext, interpolate, ngettext } from '../../lib/i18n'
import { ROLE_LABEL } from '../../lib/labels'

/** Pagina piena: pannello primary con il marchio, card chiara con il form. */
function Shell({
  title,
  children,
  footer,
}: {
  title: string
  children: ReactNode
  footer?: ReactNode
}) {
  return (
    <div className="flex min-h-screen items-center justify-center p-4 sm:p-6">
      <div className="w-full max-w-md rounded-panel bg-primary p-6 text-on-primary sm:p-8">
        <div className="mb-6 flex items-center gap-3">
          <img src="/logo-mark.png" alt="" width={64} height={48} className="h-12 w-auto" />
          <div>
            <p className="text-[34px] font-semibold leading-none">Soldino</p>
            <p className="mt-1 text-body-medium text-primary-container">
              {gettext("Il conto della casa, a colpo d'occhio.")}
            </p>
          </div>
        </div>

        <div className="rounded-card bg-surface p-5 text-on-surface sm:p-6">
          <h1 className="mb-4 text-title-medium">{title}</h1>
          {children}
        </div>

        {footer && <div className="mt-4 text-center text-body-medium">{footer}</div>}
        <div className="mt-4 flex justify-center">
          <LanguageSwitcher />
        </div>
      </div>
    </div>
  )
}

const AUTO_KEY = 'sso-auto-redirect'

const ERRORS: Record<string, string> = {
  annullato: gettext('Accesso annullato.'),
  scaduto: gettext('Il login ha impiegato troppo: riprova.'),
  stato: gettext("Il login non e' andato a buon fine: riprova."),
  cornhub: gettext("L'account della suite non risponde: riprova tra poco."),
  account: gettext("Questo account non puo' entrare in Soldino."),
}

/**
 * Login e registrazione stanno su cornhub (account unico della suite, ADR
 * 0021): qui solo il bottone, e il redirect automatico se non c'e' un errore
 * da mostrare. Dopo il login cornhub torna sull'API, che apre la sessione e
 * rimanda alla pagina di partenza (``next``).
 */
export function LoginPage() {
  const { user, ready } = useAuth()
  const [params] = useSearchParams()
  const next = params.get('next') || '/'
  const error = params.get('errore')
  const target = loginUrl(next)

  // Redirect automatico al massimo una volta ogni 30 secondi: se dopo il
  // ritorno da cornhub la sessione non parte (cornhub irraggiungibile dal
  // backend, account non piu' valido) si resta qui col bottone, senza un
  // giro infinito tra app e cornhub.
  useEffect(() => {
    if (!ready || user || error) return
    let last = 0
    try {
      last = Number(sessionStorage.getItem(AUTO_KEY) || 0)
    } catch {
      /* storage non disponibile: niente redirect automatico */
      return
    }
    if (Date.now() - last < 30_000) return
    try {
      sessionStorage.setItem(AUTO_KEY, String(Date.now()))
    } catch {
      return
    }
    window.location.assign(target)
  }, [ready, user, error, target])

  if (user) return <Navigate to={next} replace />
  return (
    <Shell title={gettext('Accedi')}>
      <p className="mb-4 text-body-medium text-on-surface-variant">
        {gettext("Si entra con l'account della suite ino: lo stesso per tutte le app.")}
      </p>
      {error && (
        <p
          role="alert"
          className="mb-4 rounded-row bg-error-container p-3 text-body-medium text-on-error-container"
        >
          {ERRORS[error] ?? gettext('Accesso non riuscito: riprova.')}
        </p>
      )}
      <a className="btn-filled w-full" href={target}>
        <Icon name="login" size={18} />
        {gettext('Accedi con cornhub')}
      </a>
    </Shell>
  )
}

interface Place {
  id: string
  name: string
}

const NEW_MEMBER = 'new'

/**
 * Chi entra dal link dice chi e' (ADR 0035): uno dei posti liberi, cioe' le
 * persone aggiunte a mano, oppure una persona nuova. Niente scelta gia' fatta.
 */
function PlacePicker({
  places,
  value,
  onChange,
}: {
  places: Place[]
  value: string | null
  onChange: (id: string) => void
}) {
  if (places.length === 0) return null
  const chip = (id: string, label: string, icon?: string) => (
    <button
      key={id}
      type="button"
      aria-pressed={value === id}
      className={value === id ? 'chip-selected' : 'chip-outlined'}
      onClick={() => onChange(id)}
    >
      {(value === id || icon) && <Icon name={value === id ? 'check' : icon!} size={18} />}
      {label}
    </button>
  )
  return (
    <div className="grid gap-2" role="group" aria-label={gettext('Chi sei?')}>
      <div>
        <p className="text-body-large font-medium">{gettext('Chi sei?')}</p>
        <p className="text-body-small text-on-surface-variant">
          {gettext(
            'Se sei una di queste persone trovi la tua parte delle spese già scritta. Altrimenti entra come nuovo membro.',
          )}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        {places.map((place) => chip(place.id, place.name))}
        {chip(NEW_MEMBER, gettext('Sono un nuovo membro'), 'person_add')}
      </div>
    </div>
  )
}

interface InvitePreview {
  tracker_name: string
  invited_email: string
  role: string
  status: string
}

/**
 * L'invito a un tracker (link della mail): l'anteprima e' pubblica. Chi non
 * e' dentro entra con cornhub e torna qui (``next``); chi non ha un account
 * lo crea su cornhub in un'altra scheda (la registrazione di cornhub non
 * riporta indietro) e poi torna qui ad accedere.
 */
export function AcceptInvitePage() {
  const { token } = useParams()
  const { user, ready } = useAuth()
  const { data: config } = useAuthConfig()
  const navigate = useNavigate()
  const [preview, setPreview] = useState<InvitePreview | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const loggedIn = Boolean(user)

  useEffect(() => {
    if (!token || !ready) return
    api.get<InvitePreview>(`/api/invites/${token}`).then(setPreview).catch(setError)
  }, [token, ready, loggedIn])

  if (!ready) {
    return (
      <Shell title={gettext('Invito')}>
        <Skeleton className="h-12" />
      </Shell>
    )
  }

  return (
    <Shell title={gettext('Ti hanno invitato')}>
      <div className="grid gap-3">
        <ErrorBanner error={error} />
        {preview && (
          <div className="rounded-row bg-surface-container p-4">
            <p className="text-body-large font-medium">{preview.tracker_name}</p>
            <p className="text-body-small text-on-surface-variant">
              {interpolate(
                gettext('Invito per %(email)s · ruolo %(role)s'),
                { email: preview.invited_email, role: preview.role },
                true,
              )}
            </p>
          </div>
        )}
        {user ? (
          <button
            type="button"
            className="btn-filled w-full"
            disabled={busy || !preview}
            onClick={async () => {
              setBusy(true)
              setError(null)
              try {
                await api.post(`/api/invites/${token}/accept`)
                navigate('/')
              } catch (err) {
                setError(err)
              } finally {
                setBusy(false)
              }
            }}
          >
            <Icon name="check" size={20} />
            {gettext('Accetta invito')}
          </button>
        ) : (
          <div className="grid gap-2">
            <p className="text-body-medium text-on-surface-variant">
              {gettext("Accedi con l'indirizzo invitato per accettare.")}
            </p>
            <a className="btn-filled w-full" href={loginUrl(`/inviti/${token ?? ''}`)}>
              <Icon name="login" size={18} />
              {gettext('Accedi con cornhub')}
            </a>
            {config && (
              <>
                <a
                  className="btn-outlined w-full"
                  href={config.register_url}
                  target="_blank"
                  rel="noreferrer"
                >
                  {gettext('Crea un account su cornhub')}
                </a>
                <p className="text-body-small text-on-surface-variant">
                  {gettext(
                    "Usa lo stesso indirizzo dell'invito. Confermata la mail, torna su questa pagina e premi Accedi.",
                  )}
                </p>
              </>
            )}
          </div>
        )}
      </div>
    </Shell>
  )
}

interface JoinPreview {
  tracker_name: string
  owner_name: string
  role: 'editor' | 'viewer'
  members: number
  free_places: number
  /** I posti liberi coi nomi: solo a chi e' loggato e non e' gia' fra i membri. */
  places: Place[]
  /** Chi apre il link e' gia' dentro (`active`) o invitato per email (`pending`). */
  member: 'active' | 'pending' | null
  tracker_id: string | null
}

/** Link pubblico per entrare in un tracker (ADR 0024): vale per chiunque lo apra. */
export function JoinTrackerPage() {
  const { code } = useParams()
  const { user, ready } = useAuth()
  const { data: config } = useAuthConfig()
  const navigate = useNavigate()
  const [preview, setPreview] = useState<JoinPreview | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [place, setPlace] = useState<string | null>(null)
  const loggedIn = Boolean(user)

  useEffect(() => {
    if (!code || !ready) return
    api.get<JoinPreview>(`/api/join/${code}`).then(setPreview).catch(setError)
  }, [code, ready, loggedIn])

  if (!ready) {
    return (
      <Shell title={gettext('Entra nel tracker')}>
        <Skeleton className="h-12" />
      </Shell>
    )
  }
  // Gia' dentro: il link porta dritto al tracker, senza chiedere niente.
  if (user && preview?.member === 'active' && preview.tracker_id) {
    return <Navigate to={`/t/${preview.tracker_id}`} replace />
  }
  const mustChoose = Boolean(user && preview && preview.places.length > 0)

  return (
    <Shell title={gettext('Entra nel tracker')}>
      <div className="grid gap-3">
        <ErrorBanner error={error} />
        {preview && (
          <div className="rounded-row bg-surface-container p-4">
            <p className="text-body-large font-medium">{preview.tracker_name}</p>
            <p className="text-body-small text-on-surface-variant">
              {interpolate(
                ngettext(
                  'Di %(owner)s · %(count)s persona dentro · entri come %(role)s',
                  'Di %(owner)s · %(count)s persone dentro · entri come %(role)s',
                  preview.members,
                ),
                {
                  owner: preview.owner_name,
                  count: preview.members,
                  role: ROLE_LABEL[preview.role],
                },
                true,
              )}
              {preview.free_places > 0 && (
                <>
                  {' · '}
                  {interpolate(
                    ngettext(
                      '%(count)s deve entrare',
                      '%(count)s devono entrare',
                      preview.free_places,
                    ),
                    { count: preview.free_places },
                    true,
                  )}
                </>
              )}
            </p>
          </div>
        )}
        {user && preview?.member === 'pending' && (
          <p className="text-body-medium text-on-surface-variant">
            {interpolate(
              gettext('%(email)s è già fra gli invitati: entri subito.'),
              { email: user.email },
              true,
            )}
          </p>
        )}
        {user && preview && (
          <PlacePicker places={preview.places} value={place} onChange={setPlace} />
        )}
        {user ? (
          <button
            type="button"
            className="btn-filled w-full"
            disabled={busy || !preview || (mustChoose && !place)}
            onClick={async () => {
              setBusy(true)
              setError(null)
              try {
                const joined = await api.post<{ tracker_id: string }>(`/api/join/${code}/accept`, {
                  place: place && place !== NEW_MEMBER ? place : undefined,
                  new_member: place === NEW_MEMBER,
                })
                navigate(`/t/${joined.tracker_id}`)
              } catch (err) {
                setError(err)
              } finally {
                setBusy(false)
              }
            }}
          >
            <Icon name="login" size={20} />
            {gettext('Entra')}
          </button>
        ) : (
          <div className="grid gap-2">
            <p className="text-body-medium text-on-surface-variant">
              {gettext('Accedi con il tuo account cornhub per entrare.')}
            </p>
            <a className="btn-filled w-full" href={loginUrl(`/entra/${code ?? ''}`)}>
              <Icon name="login" size={18} />
              {gettext('Accedi con cornhub')}
            </a>
            {config && (
              <>
                <a
                  className="btn-outlined w-full"
                  href={config.register_url}
                  target="_blank"
                  rel="noreferrer"
                >
                  {gettext('Crea un account su cornhub')}
                </a>
                <p className="text-body-small text-on-surface-variant">
                  {gettext(
                    'Non hai ancora un account? Crealo, conferma la mail, poi torna su questa pagina e premi Accedi.',
                  )}
                </p>
              </>
            )}
          </div>
        )}
      </div>
    </Shell>
  )
}

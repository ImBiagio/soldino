import { useDeleteWidgetDevice, useWidgetCode, useWidgetDevices } from '../../api/hooks'
import { useConfirm } from '../../components/ConfirmDialog'
import { ErrorBanner, Icon, IconButton } from '../../components/ui'
import { formatDate } from '../../lib/format'
import { gettext, interpolate } from '../../lib/i18n'

const APK_URL = '/app/soldino.apk'
const PACKAGE = 'it.inoo.soldino'
const isAndroid = /Android/i.test(navigator.userAgent)

/** Apre l'app col codice gia' scritto; il nome del pacchetto evita che lo legga un'altra. */
const linkUrl = (code: string) =>
  `intent://widget?code=${code}#Intent;scheme=soldino;package=${PACKAGE};end`

/** App Android col widget dei budget: scaricarla, collegarla, scollegarla (ADR 0030). */
export function WidgetSection() {
  const devices = useWidgetDevices()
  const code = useWidgetCode()
  const remove = useDeleteWidgetDevice()
  const confirm = useConfirm()

  return (
    <section className="rounded-card bg-surface-container-low p-5">
      <h2 className="text-body-large font-medium">{gettext('App Android e widget')}</h2>
      <p className="mt-1 text-body-small text-on-surface-variant">
        {gettext(
          'I budget sulla schermata del telefono, coi tasti per segnare una spesa al volo. Si installa l’app, si collega con un codice e si aggiunge il widget “Budget”.',
        )}
      </p>
      <div className="mt-4 flex flex-wrap gap-2">
        <a className="btn-tonal btn-sm" href={APK_URL} download>
          <Icon name="download" size={18} />
          {gettext('Scarica l’app')}
        </a>
        <button
          type="button"
          className="btn-outlined btn-sm"
          disabled={code.isPending}
          onClick={() => code.mutate()}
        >
          <Icon name="link" size={18} />
          {gettext('Collega un telefono')}
        </button>
      </div>

      {code.data && (
        <div className="mt-4 grid justify-items-start gap-2 rounded-nested bg-surface p-4">
          <p className="amount select-all text-[26px] font-semibold tracking-widest">
            {code.data.code}
          </p>
          <p className="text-body-small text-on-surface-variant">
            {gettext(
              'Vale 10 minuti e una volta sola. Si scrive nell’app, in “Collega il widget”.',
            )}
          </p>
          {isAndroid && (
            <a className="btn-filled btn-sm" href={linkUrl(code.data.code)}>
              {gettext('Collega questo telefono')}
            </a>
          )}
        </div>
      )}
      <ErrorBanner error={code.error ?? devices.error ?? remove.error} />

      {!!devices.data?.length && (
        <ul className="mt-4 grid gap-1">
          {devices.data.map((device) => (
            <li key={device.id} className="flex items-center gap-3 text-body-medium">
              <Icon name="smartphone" size={20} />
              <span className="min-w-0 flex-1 truncate">
                {device.name}
                <span className="text-body-small text-on-surface-variant">
                  {' · '}
                  {device.last_used_at
                    ? interpolate(
                        gettext('usato il %(date)s'),
                        { date: formatDate(device.last_used_at.slice(0, 10)) },
                        true,
                      )
                    : gettext('mai usato')}
                </span>
              </span>
              <IconButton
                icon="link_off"
                label={interpolate(gettext('Scollega %(name)s'), { name: device.name }, true)}
                onClick={async () => {
                  const ok = await confirm({
                    title: interpolate(
                      gettext('Scollegare %(name)s?'),
                      { name: device.name },
                      true,
                    ),
                    message: gettext('Il widget su quel telefono smette di funzionare.'),
                    confirmLabel: gettext('Scollega'),
                    destructive: true,
                  })
                  if (ok) remove.mutate(device.id)
                }}
              />
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

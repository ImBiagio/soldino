import { gettext } from '../lib/i18n'
import { IconButton } from './ui'

/** Come il backend (apps/trackers/places.py). */
const MAX_PEOPLE = 50

/** Quante persone in tutto, anche quelle che devono ancora entrare (ADR 0027). */
export function PeopleStepper({
  value,
  onChange,
  min = 1,
  disabled = false,
}: {
  value: number
  onChange: (value: number) => void
  min?: number
  disabled?: boolean
}) {
  return (
    <div
      className="flex items-center gap-1"
      role="group"
      aria-label={gettext('Quante persone siete')}
    >
      <IconButton
        icon="remove"
        label={gettext('Una persona in meno')}
        className="disabled:opacity-40"
        disabled={disabled || value <= min}
        onClick={() => onChange(value - 1)}
      />
      <output className="amount w-8 text-center text-title-medium" aria-live="polite">
        {value}
      </output>
      <IconButton
        icon="add"
        label={gettext('Una persona in più')}
        className="disabled:opacity-40"
        disabled={disabled || value >= MAX_PEOPLE}
        onClick={() => onChange(value + 1)}
      />
    </div>
  )
}

// Tipi allineati agli serializer DRF. In fase 2 questo file viene sostituito
// dal client generato da OpenAPI (`npm run api:generate`).

export type UUID = string
export type Money = string // Decimal serializzato: mai un number, mai float.

export type TransactionType = 'expense' | 'income'
export type MemberRole = 'owner' | 'editor' | 'viewer'
export type MemberStatus = 'pending' | 'active' | 'revoked'

export interface User {
  id: UUID
  email: string
  display_name: string
  avatar: string | null
  email_verified_at?: string | null
  /** Ordine delle voci di navigazione (chiavi di `lib/navigation`). */
  nav_order?: string[]
  /** Voci di navigazione nascoste (stesse chiavi). */
  nav_hidden?: string[]
  /** Lingua dell'interfaccia e delle mail ('it' | 'en'). */
  language?: string
  /** Avvisi (ADR 0028): sul telefono, per mail, e solo quando c'e' qualcosa di nuovo. */
  notify_push?: boolean
  notify_email?: boolean
  notify_only_news?: boolean
}

/** `GET /api/push`: chiave pubblica VAPID e dispositivi iscritti. */
export interface PushConfig {
  enabled: boolean
  public_key: string
  devices: number
}

/** `GET /api/auth/config`: l'account della suite su cornhub (ADR 0021). */
export interface AuthConfig {
  login_url: string
  account_url: string
  ai_url: string
  register_url: string
}

/** Stima di cornhub per una funzione AI (vedi components/AiCost.tsx). */
export interface AiQuoteItem {
  feature: string
  label?: string
  tier?: 'small' | 'large'
  allowed: boolean
  billed_to?: 'house' | 'user'
  provider?: string
  model?: string
  code?: string
  message?: string
  note?: string
  estimate_eur?: string
  estimate_label?: string
  estimate_pannocchie?: number
}

export interface AiQuote {
  items: AiQuoteItem[]
  total_label: string
  pannocchie_left: number
  account_url: string
}

/** Portafoglio AI dell'utente su cornhub (contatore delle pannocchie). */
export interface AiWallet {
  pannocchie_left?: number
  pannocchie_day?: number
  own_keys?: string[]
  house_large?: boolean
  spent_today_eur?: string
  daily_limit_eur?: string
  account_url?: string
}

export interface Membership {
  id: UUID
  user: User | null
  invited_email: string
  role: MemberRole
  default_share_pct: Money
  /** Saldo sui conti alla data di partenza: base della riconciliazione. */
  opening_balance: Money
  opening_date: string | null
  status: MemberStatus
  display_name: string
  /** Posto di chi deve ancora entrare (ADR 0027): nelle divisioni conta come gli altri. */
  is_placeholder: boolean
  created_at: string
}

export type TrackerKind = 'household' | 'group'

export interface Tracker {
  id: UUID
  name: string
  currency: string
  owner: User
  archived_at: string | null
  /** Preset di interfaccia (ADR 0010): i calcoli non cambiano, cambia cosa si vede. */
  kind: TrackerKind
  /** Debiti chiusi col minor numero di bonifici; spento = ognuno restituisce a chi ha pagato. */
  simplify_debts: boolean
  /** Ogni quanto si leggono i conti in banca (ADR 0013), default mensile. */
  bank_sync_frequency: 'daily' | 'weekly' | 'monthly' | 'manual'
  /** Cosa vede ognuno degli altri (ADR 0034): banche e conti, solo i conti, niente. */
  others_visibility: 'all' | 'accounts' | 'none'
  members: Membership[]
  my_role: MemberRole | null
  created_at: string
}

export interface Category {
  id: UUID
  /** Il nome nella lingua dell'interfaccia (ADR 0020). */
  name: string
  /** Il nome com'e' stato scritto: unicita', import del foglio, prompt. */
  original_name: string
  /** Il nome per lingua; vuoto finche' il traduttore non l'ha fatto. */
  name_translations: Record<string, string>
  description: string
  type: TransactionType
  color: string
  icon: string
  archived: boolean
}

export interface Account {
  id: UUID
  name: string
  owner: UUID
  owner_detail: User
  kind: 'bank' | 'card' | 'cash' | 'wallet' | 'investment'
  /** Per un investimento e' il valore di mercato. */
  current_balance: Money
  /** Solo investimenti: quanto ci si e' messo, al netto di quanto ripreso (ADR 0030). */
  contributed: Money
  balance_updated_at: string | null
  include_in_totals: boolean
}

/** Soldi spostati fra due conti della stessa persona: non e' un movimento. */
export interface AccountTransfer {
  id: UUID
  from_account: UUID
  from_account_name: string
  to_account: UUID
  to_account_name: string
  owner: UUID
  amount: Money
  date: string
  note: string
}

export interface PendingItem {
  id: UUID
  title: string
  amount: Money
  owner: UUID
  owner_detail: User
  expected_date: string | null
  status: 'open' | 'converted' | 'cancelled'
  converted_transaction: UUID | null
  note: string
}

/** Una spesa segnata al volo: abbassa il contatore, non e' un movimento (ADR 0029). */
export interface QuickSpend {
  id: UUID
  user: UUID
  user_name: string
  amount: Money
  spent_at: string
  /** Il movimento vero che l'ha sostituita: da li' in poi non conta piu'. */
  replaced_by: UUID | null
}

export interface BudgetStatus {
  id: UUID
  category: UUID
  category_name: string
  category_color: string
  category_icon: string
  /** null = tutto il tracker; altrimenti conta solo la quota di quella persona. */
  user: UUID | null
  user_detail: User | null
  amount: Money
  quick_amounts: number[]
  registered: Money
  quick: Money
  spent: Money
  remaining: Money
  percent: number
  /** Righe ancora in Da rivedere: scaleranno quando si registrano. */
  to_review: Money
  spends: QuickSpend[]
}

/** Un telefono col widget dei budget collegato. */
export interface WidgetDevice {
  id: UUID
  name: string
  created_at: string
  last_used_at: string | null
}

export interface BudgetMonth {
  month: string
  budgets: BudgetStatus[]
}

export interface Split {
  id: UUID
  user: UUID
  user_detail: User
  share_pct: Money
  share_amount: Money
}

export interface SplitInput {
  user: UUID
  share_pct?: Money
  share_amount?: Money
}

export interface Transaction {
  id: UUID
  type: TransactionType
  date: string
  title: string
  merchant_normalized: string
  amount: Money
  category: UUID | null
  category_name: string | null
  category_color: string | null
  account: UUID | null
  account_name: string | null
  paid_by: UUID
  paid_by_detail: User
  note: string
  source: string
  fingerprint: string
  splits: Split[]
  possible_duplicates: UUID[]
  created_at: string
}

export interface TransactionPayload {
  type: TransactionType
  date: string
  title: string
  amount: Money
  category?: UUID | null
  account?: UUID | null
  paid_by: UUID
  note?: string
  splits_input?: SplitInput[]
  split_mode?: 'personal' | 'others' | 'default'
}

export interface Settlement {
  id: UUID
  from_user: UUID
  from_user_detail: User
  to_user: UUID
  to_user_detail: User
  amount: Money
  date: string
  note: string
}

export interface Balance {
  user: { id: UUID; display_name: string; email: string }
  paid: Money
  owed: Money
  settlements_sent: Money
  settlements_received: Money
  net: Money
}

export interface BalancesResponse {
  /** Come sono calcolati i `suggested_transfers`: vale `Tracker.simplify_debts`. */
  simplified: boolean
  balances: Balance[]
  suggested_transfers: {
    from_user: { id: UUID; display_name: string }
    to_user: { id: UUID; display_name: string }
    amount: Money
  }[]
}

/** Filtri di `GET /trackers/{id}/summary`. Con `user_id` i totali sono la sua quota. */
export interface SummaryParams {
  year?: number
  month?: number
  date_from?: string
  date_to?: string
  user_id?: UUID
  category?: UUID | 'none'
}

export interface Summary {
  year: number | null
  month: number | null
  total_expense: Money
  total_income: Money
  net: Money
  transaction_count: number
  by_category: {
    category_id: UUID | null
    category_name: string
    color: string
    icon: string
    type: TransactionType
    total: Money
    count: number
  }[]
  by_user: { user_id: UUID; type: TransactionType; total: Money }[]
  by_month: { month: number; year: number; type: TransactionType; total: Money }[]
}

/**
 * Per cassa (ADR 0007): atteso = saldo iniziale + entrate − uscite ± pareggi;
 * reale = conti + in attesa − in attesa in banca; delta = reale − atteso.
 */
export interface ReconciliationFigures {
  opening_balance: Money
  income: Money
  expense: Money
  settlements_net: Money
  transactions_balance: Money
  expected_balance: Money
  accounts_balance: Money
  pending_total: Money
  available_balance: Money
  delta: Money
  /** Pagamenti ancora in attesa in banca, col segno: tolti dal saldo, rimessi nel reale (ADR 0032). */
  bank_pending: Money
  /** Valore meno versato degli investimenti: fuori dallo scarto (ADR 0030). */
  investment_gain: Money
  /** Solo per persona: lo scarto all'ultima chiusura di fine mese. */
  last_closing?: { date: string; delta: Money } | null
}

export type StatementStatus = 'processing' | 'ready' | 'failed' | 'committed'
/** Da dove vengono le righe: PDF dell'estratto conto o foto di uno scontrino (ADR 0014). */
/** Lo scan del PDF, la foto dello scontrino o la banca (ADR 0013): stessa bozza. */
export type StatementSource = 'scan' | 'receipt' | 'bank' | 'voice'
export type CategorySource = 'history' | 'ai' | 'manual' | ''

/** In bozza c'e' anche il pareggio ("ho dato 10 euro a Maurizio"): diventa un Settlement. */
export type StatementLineType = TransactionType | 'transfer'

export interface StatementLine {
  id?: UUID
  date: string
  title: string
  amount: Money
  type: StatementLineType
  /** Solo per i pareggi: chi riceve i soldi da `paid_by`. */
  to_user?: UUID | null
  category: UUID | null
  category_source?: CategorySource
  paid_by: UUID
  split_mode: 'personal' | 'others' | 'default'
  duplicate_of?: UUID | null
  transaction?: UUID | null
  /** La descrizione come l'ha mandata la banca, prima di ripulire il titolo. */
  bank_description?: string
  /** L'altra meta' di un giroconto fra due conti della stessa persona (ADR 0025). */
  own_transfer?: { account_name: string; date: string; recorded: boolean } | null
}

/** Scan di un estratto conto: righe in bozza finche' non si conferma (ADR 0008). */
export interface StatementImport {
  id: UUID
  source: StatementSource
  filename: string
  /** Il testo dettato, per i movimenti a voce. */
  transcript: string
  /** La foto dello scontrino c'e' ancora (fino alla registrazione): si scarica a parte. */
  has_file: boolean
  account: UUID | null
  account_name: string | null
  default_payer: UUID
  status: StatementStatus
  error: string
  /** Codice dell'errore di cornhub: needs_key, limit, house_empty, overloaded... */
  error_code: string
  model_name: string
  period_start: string | null
  period_end: string | null
  committed_at: string | null
  uploaded_by_detail: User
  line_count: number
  lines: StatementLine[]
  created_at: string
  updated_at: string
}

/* ------------------------------------------- open banking (ADR 0013) -- */

export interface BankingApp {
  app_id: UUID
  name: string
  environment: string
  active: boolean
  redirect_urls: string[]
  verified_at: string | null
}

/** `GET /banking/app`: a che punto e' il setup dell'utente. */
export interface BankingStatus {
  configured: boolean
  /** Da incollare nei Redirect URLs dell'applicazione Enable Banking. */
  callback_url: string
  app: BankingApp | null
}

/** Una banca disponibile (ASPSP nel gergo PSD2). */
export interface Aspsp {
  name: string
  country: string
  logo: string
  beta: boolean
  maximum_consent_validity: number | null
}

export interface BankAccountLink {
  id: UUID
  name: string
  iban: string
  currency: string
  account: UUID | null
  account_name: string | null
  auto_commit: boolean
  /** Spento quando il saldo e' corretto a mano: la sincronizzazione non lo tocca. */
  sync_balance: boolean
  /** L'ultimo saldo letto dalla banca, anche quando non va sul conto. */
  bank_balance: Money | null
  bank_balance_at: string | null
  sync_from: string | null
  last_synced_at: string | null
  synced_until: string | null
  last_error: string
  draft: { id: UUID; line_count: number } | null
}

export type BankConnectionStatus = 'active' | 'expired' | 'replaced'

export interface BankConnection {
  id: UUID
  tracker: UUID
  /** Chi l'ha collegata: quelle degli altri arrivano solo con `others_visibility: 'all'`. */
  user: UUID
  aspsp_name: string
  aspsp_country: string
  aspsp_logo: string
  valid_until: string | null
  status: BankConnectionStatus
  error: string
  accounts: BankAccountLink[]
  created_at: string
}

export interface BankSyncResult {
  balance?: Money | null
  committed?: number
  drafted?: number
  skipped?: string
  /** Letti dalla banca ma gia' visti prima (registrati o tolti in revisione). */
  already_seen?: number
}

/** `GET /trackers/{id}/balance-history`: saldo per cassa giorno per giorno. */
export interface BalanceHistory {
  start_balance: Money
  end_balance: Money
  /** balance e' il patrimonio (quote delle spese), cash quello che passa dai conti. */
  points: { date: string; balance: Money; cash: Money; income: Money; expense: Money }[]
}

/** `GET /trackers/{id}/forecast`: media dei mesi completi passati e proiezione. */
export interface Forecast {
  today: string
  lookback: number
  horizon: number
  /** Mesi completi mediati: meno di ``lookback`` se il tracker e' giovane. */
  months_used: number
  history: { month: string; income: Money; expense: Money; net: Money }[]
  /** savings_rate e' una percentuale intera, null senza entrate. */
  average: { income: Money; expense: Money; net: Money; savings_rate: number | null }
  current_month: {
    month: string
    elapsed_pct: number
    income: Money
    expense: Money
    net: Money
    expected_income: Money
    expected_expense: Money
    projected_income: Money
    projected_expense: Money
    projected_net: Money
    savings_rate: number | null
  }
  by_category: {
    category_id: UUID | null
    category_name: string
    color: string
    icon: string
    average: Money
    current: Money
    expected: Money
  }[]
  balance_today: Money
  /** Patrimonio a fine mese: il primo e' il mese in corso. */
  projection: { month: string; balance: Money; low: Money; high: Money }[]
  saved_in_horizon: Money
}

export interface Reconciliation extends ReconciliationFigures {
  people: (ReconciliationFigures & { user: User; opening_date: string | null })[]
}

export interface RecurringRule {
  id: UUID
  type: TransactionType
  title: string
  amount: Money
  category: UUID | null
  account: UUID | null
  paid_by: UUID
  frequency: 'weekly' | 'monthly' | 'yearly' | 'custom'
  rrule: string
  next_run: string
  end_date: string | null
  is_subscription: boolean
  auto_commit: boolean
  split_template: SplitInput[]
  active: boolean
  monthly_cost: Money
  yearly_cost: Money
  /** Calcolato dal backend col suo fuso: c'e' un'occorrenza da approvare o saltare. */
  is_due: boolean
}

export interface Paginated<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

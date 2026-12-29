import { useMutation, useQuery, useQueryClient, type UseQueryOptions } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { api, request } from '../lib/api'
import type {
  Account,
  AccountTransfer,
  AiQuote,
  AiWallet,
  Aspsp,
  AuthConfig,
  BankAccountLink,
  BankConnection,
  BankingStatus,
  BankSyncResult,
  BalanceHistory,
  BudgetMonth,
  BudgetStatus,
  Forecast,
  StatementImport,
  StatementLine,
  StatementSource,
  BalancesResponse,
  Category,
  Membership,
  Paginated,
  PendingItem,
  PushConfig,
  Reconciliation,
  RecurringRule,
  Settlement,
  Summary,
  SummaryParams,
  Tracker,
  TrackerKind,
  Transaction,
  TransactionPayload,
  User,
  UUID,
  WidgetDevice,
} from '../lib/types'

const trackerBase = (trackerId: UUID) => `/api/trackers/${trackerId}`

export const keys = {
  trackers: ['trackers'] as const,
  tracker: (id: UUID) => ['trackers', id] as const,
  members: (id: UUID) => ['trackers', id, 'members'] as const,
  categories: (id: UUID) => ['trackers', id, 'categories'] as const,
  accounts: (id: UUID) => ['trackers', id, 'accounts'] as const,
  pending: (id: UUID) => ['trackers', id, 'pending'] as const,
  transactions: (id: UUID, filters: unknown) => ['trackers', id, 'transactions', filters] as const,
  settlements: (id: UUID) => ['trackers', id, 'settlements'] as const,
  balances: (id: UUID) => ['trackers', id, 'balances'] as const,
  summary: (id: UUID, period: unknown) => ['trackers', id, 'summary', period] as const,
  reconciliation: (id: UUID) => ['trackers', id, 'reconciliation'] as const,
  accountTransfers: (id: UUID) => ['trackers', id, 'account-transfers'] as const,
  budgets: (id: UUID, month: string) => ['trackers', id, 'budgets', month] as const,
  recurring: (id: UUID) => ['trackers', id, 'recurring'] as const,
  authConfig: ['auth-config'] as const,
  aiQuote: (features: string[], fast: boolean) => ['ai-quote', fast, ...features] as const,
  aiWallet: ['ai-wallet'] as const,
  push: ['push'] as const,
}

// --- Account della suite e AI (cornhub, ADR 0021) ---

/** Dove stanno login, account, chiavi AI e registrazione su cornhub. */
export function useAuthConfig() {
  return useQuery({
    queryKey: keys.authConfig,
    queryFn: () => api.get<AuthConfig>('/api/auth/config'),
    staleTime: Infinity,
  })
}

// --- Avvisi (ADR 0028) ---

export function useSaveNotifyPreferences() {
  return useMutation({
    mutationFn: (body: Pick<User, 'notify_push' | 'notify_email' | 'notify_only_news'>) =>
      api.patch<User>('/api/me', body),
  })
}

export function usePushConfig() {
  return useQuery({ queryKey: keys.push, queryFn: () => api.get<PushConfig>('/api/push') })
}

/** Iscrive questo dispositivo alle notifiche (dopo `subscribe` del browser). */
export function useSavePush() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (subscription: PushSubscriptionJSON) =>
      api.post<PushConfig>('/api/push', subscription),
    onSuccess: (data) => client.setQueryData(keys.push, data),
  })
}

/** Toglie questo dispositivo dalle notifiche. */
export function useDeletePush() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (endpoint: string) =>
      request<PushConfig>('/api/push', { method: 'DELETE', body: { endpoint } }),
    onSuccess: (data) => client.setQueryData(keys.push, data),
  })
}

/** Chi paga e quanto costa una funzione AI, prima di premere il bottone. */
export function useAiQuote(features: string[], fast = false, enabled = true) {
  return useQuery({
    queryKey: keys.aiQuote(features, fast),
    queryFn: () =>
      api.get<AiQuote>('/api/ai/quote', { features: features.join(','), fast: fast ? 1 : 0 }),
    enabled: enabled && features.length > 0,
    staleTime: 60_000,
  })
}

/** Pannocchie rimaste oggi e chiavi dell'utente (contatore nell'intestazione). */
export function useAiWallet() {
  return useQuery({
    queryKey: keys.aiWallet,
    queryFn: () => api.get<AiWallet>('/api/ai/wallet'),
    staleTime: 30_000,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  })
}

/** Dopo una chiamata AI: contatore e stime si aggiornano subito. */
export function useRefreshAi() {
  const client = useQueryClient()
  return () => {
    void client.invalidateQueries({ queryKey: keys.aiWallet })
    void client.invalidateQueries({ queryKey: ['ai-quote'] })
  }
}

/** Ogni scrittura invalida saldi, riepiloghi e riconciliazione: sono derivati. */
function useTrackerInvalidation(trackerId: UUID) {
  const client = useQueryClient()
  return () => {
    client.invalidateQueries({ queryKey: ['trackers', trackerId] })
  }
}

/** PATCH se c'e' l'id, altrimenti POST: la stessa mutation crea e modifica. */
function useSaveResource<T, Body extends object>(trackerId: UUID, resource: string) {
  const invalidate = useTrackerInvalidation(trackerId)
  const base = `${trackerBase(trackerId)}/${resource}`
  return useMutation({
    mutationFn: ({ id, ...body }: Body & { id?: UUID }) =>
      id ? api.patch<T>(`${base}/${id}`, body) : api.post<T>(base, body),
    onSuccess: invalidate,
  })
}

function useDeleteResource(trackerId: UUID, resource: string) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: (id: UUID) => api.delete<void>(`${trackerBase(trackerId)}/${resource}/${id}`),
    onSuccess: invalidate,
  })
}

export function useTrackers() {
  return useQuery({
    queryKey: keys.trackers,
    queryFn: () => api.get<Paginated<Tracker>>('/api/trackers'),
  })
}

export function useTracker(trackerId: UUID | undefined) {
  return useQuery({
    queryKey: keys.tracker(trackerId!),
    queryFn: () => api.get<Tracker>(trackerBase(trackerId!)),
    enabled: Boolean(trackerId),
  })
}

/** Impostazioni del tracker (solo il proprietario): nome, valuta, semplifica debiti. */
export function useUpdateTracker(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  const client = useQueryClient()
  return useMutation({
    mutationFn: (
      body: Partial<
        Pick<
          Tracker,
          | 'name'
          | 'currency'
          | 'kind'
          | 'simplify_debts'
          | 'bank_sync_frequency'
          | 'others_visibility'
        >
      > & { people?: number },
    ) => api.patch<Tracker>(trackerBase(trackerId), body),
    onSuccess: () => {
      invalidate()
      return client.invalidateQueries({ queryKey: keys.trackers, exact: true })
    },
  })
}

/** Archivia o ripristina: il tracker resta, cambia solo gruppo nella lista. */
export function useArchiveTracker(trackerId: UUID) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (archived: boolean) =>
      api.post<Tracker>(`${trackerBase(trackerId)}/${archived ? 'archive' : 'unarchive'}`),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.trackers }),
  })
}

export function useDeleteTracker(trackerId: UUID) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => api.delete<void>(trackerBase(trackerId)),
    onSuccess: () => {
      client.removeQueries({ queryKey: keys.tracker(trackerId) })
      return client.invalidateQueries({ queryKey: keys.trackers, exact: true })
    },
  })
}

/** Copia struttura e impostazioni in un tracker nuovo, senza movimenti. */
export function useDuplicateTracker(trackerId: UUID) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: { name: string; members: boolean; accounts: boolean; recurring: boolean }) =>
      api.post<Tracker>(`${trackerBase(trackerId)}/duplicate`, body),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.trackers, exact: true }),
  })
}

export function useCreateTracker() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: { name: string; currency?: string; kind?: TrackerKind; people?: number }) =>
      api.post<Tracker>('/api/trackers', body),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.trackers }),
  })
}

// --- Budget (ADR 0029) ---

/** Speso e rimasto di ogni budget; `month` e' "YYYY-MM". */
export function useBudgets(trackerId: UUID, month: string, enabled = true) {
  return useQuery({
    queryKey: keys.budgets(trackerId, month),
    queryFn: () => api.get<BudgetMonth>(`${trackerBase(trackerId)}/budgets`, { month }),
    enabled,
    // Il widget segna spese da fuori: tornando nell'app il contatore si aggiorna.
    refetchOnWindowFocus: 'always',
  })
}

export function useSaveBudget(trackerId: UUID) {
  return useSaveResource<
    BudgetStatus,
    Partial<Pick<BudgetStatus, 'category' | 'user' | 'amount' | 'quick_amounts'>>
  >(trackerId, 'budgets')
}

export function useDeleteBudget(trackerId: UUID) {
  return useDeleteResource(trackerId, 'budgets')
}

export function useQuickSpend(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: ({ budget, amount }: { budget: UUID; amount: string }) =>
      api.post<unknown>(`${trackerBase(trackerId)}/budgets/${budget}/spends`, { amount }),
    onSuccess: invalidate,
  })
}

export function useUndoQuickSpend(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: ({ budget, spend }: { budget: UUID; spend: UUID }) =>
      api.delete<void>(`${trackerBase(trackerId)}/budgets/${budget}/spends/${spend}`),
    onSuccess: invalidate,
  })
}

// --- Widget Android (ADR 0031) ---

export function useWidgetDevices() {
  return useQuery({
    queryKey: ['widget-devices'],
    queryFn: () => api.get<WidgetDevice[]>('/api/widget/devices'),
    // Il telefono si collega da fuori: tornando qui deve comparire.
    refetchOnWindowFocus: 'always',
  })
}

export function useWidgetCode() {
  return useMutation({
    mutationFn: () => api.post<{ code: string; expires_in: number }>('/api/widget/devices'),
  })
}

export function useDeleteWidgetDevice() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (id: UUID) => api.delete<void>(`/api/widget/devices/${id}`),
    onSuccess: () => client.invalidateQueries({ queryKey: ['widget-devices'] }),
  })
}

export function useMembers(trackerId: UUID) {
  return useQuery({
    queryKey: keys.members(trackerId),
    queryFn: () => api.get<Paginated<Membership>>(`${trackerBase(trackerId)}/members`),
  })
}

export function useInvite(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: (body: { email: string; role: string; default_share_pct: string }) =>
      api.post<Membership & { invite_url: string }>(`${trackerBase(trackerId)}/invite`, body),
    onSuccess: invalidate,
  })
}

export interface JoinLink {
  url: string | null
  role: 'editor' | 'viewer'
}

/** Link pubblico per entrare nel tracker (ADR 0024), solo per il proprietario. */
export function useJoinLink(trackerId: UUID, enabled: boolean) {
  return useQuery({
    queryKey: ['trackers', trackerId, 'join-link'],
    queryFn: () => api.get<JoinLink>(`${trackerBase(trackerId)}/join-link`),
    enabled,
  })
}

/** create = nuovo link (il vecchio smette di valere), role = solo il ruolo, off = spento. */
export function useSetJoinLink(trackerId: UUID) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (
      change: { action: 'create' | 'role'; role: JoinLink['role'] } | { action: 'off' },
    ) => {
      const path = `${trackerBase(trackerId)}/join-link`
      if (change.action === 'off') return api.delete<JoinLink>(path)
      const body = { role: change.role }
      return change.action === 'create'
        ? api.post<JoinLink>(path, body)
        : api.patch<JoinLink>(path, body)
    },
    onSuccess: (data) => client.setQueryData(['trackers', trackerId, 'join-link'], data),
  })
}

/** Il link di un invito ancora in sospeso, chiesto solo quando serve. */
export function useInviteLink(trackerId: UUID) {
  return useMutation({
    mutationFn: (memberId: UUID) =>
      api.get<{ invite_url: string }>(`${trackerBase(trackerId)}/members/${memberId}/invite-link`),
  })
}

export function useUpdateMember(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: ({ id, ...body }: { id: UUID; place_name?: string } & Partial<Membership>) =>
      api.patch<Membership>(`${trackerBase(trackerId)}/members/${id}`, body),
    onSuccess: invalidate,
  })
}

export function useRemoveMember(trackerId: UUID) {
  return useDeleteResource(trackerId, 'members')
}

export function useCategories(trackerId: UUID) {
  return useQuery({
    queryKey: keys.categories(trackerId),
    queryFn: () =>
      api.get<Paginated<Category>>(`${trackerBase(trackerId)}/categories`, { page_size: 200 }),
  })
}

export function useSaveCategory(trackerId: UUID) {
  return useSaveResource<Category, Partial<Category>>(trackerId, 'categories')
}

export function useDeleteCategory(trackerId: UUID) {
  return useDeleteResource(trackerId, 'categories')
}

export function useAccounts(trackerId: UUID) {
  return useQuery({
    queryKey: keys.accounts(trackerId),
    queryFn: () =>
      api.get<Paginated<Account>>(`${trackerBase(trackerId)}/accounts`, { page_size: 200 }),
  })
}

export function useSaveAccount(trackerId: UUID) {
  return useSaveResource<Account, Partial<Account>>(trackerId, 'accounts')
}

export function useDeleteAccount(trackerId: UUID) {
  return useDeleteResource(trackerId, 'accounts')
}

/** Soldi spostati fra i propri conti (ADR 0030): non sono spese. */
export function useAccountTransfers(trackerId: UUID) {
  return useQuery({
    queryKey: keys.accountTransfers(trackerId),
    queryFn: () =>
      api.get<Paginated<AccountTransfer>>(`${trackerBase(trackerId)}/account-transfers`, {
        page_size: 50,
      }),
  })
}

export function useSaveAccountTransfer(trackerId: UUID) {
  return useSaveResource<
    AccountTransfer,
    Pick<AccountTransfer, 'from_account' | 'to_account' | 'amount' | 'date' | 'note'>
  >(trackerId, 'account-transfers')
}

export function useDeleteAccountTransfer(trackerId: UUID) {
  return useDeleteResource(trackerId, 'account-transfers')
}

export function usePendingItems(trackerId: UUID, status = 'open') {
  return useQuery({
    queryKey: [...keys.pending(trackerId), status],
    queryFn: () =>
      api.get<Paginated<PendingItem>>(`${trackerBase(trackerId)}/pending-items`, {
        status,
        page_size: 200,
      }),
  })
}

export function useSavePendingItem(trackerId: UUID) {
  return useSaveResource<PendingItem, Partial<PendingItem>>(trackerId, 'pending-items')
}

export function useConvertPendingItem(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: ({ id, ...body }: { id: UUID } & Record<string, unknown>) =>
      api.post<Transaction>(`${trackerBase(trackerId)}/pending-items/${id}/convert`, body),
    onSuccess: invalidate,
  })
}

export function useDeletePendingItem(trackerId: UUID) {
  return useDeleteResource(trackerId, 'pending-items')
}

export type TransactionFilters = Record<string, string | number | undefined>

export function useTransactions(
  trackerId: UUID,
  filters: TransactionFilters,
  options?: Partial<UseQueryOptions<Paginated<Transaction>>>,
) {
  return useQuery({
    queryKey: keys.transactions(trackerId, filters),
    queryFn: () =>
      api.get<Paginated<Transaction>>(`${trackerBase(trackerId)}/transactions`, filters),
    placeholderData: (previous) => previous,
    ...options,
  })
}

export function useSaveTransaction(trackerId: UUID) {
  return useSaveResource<Transaction, Partial<TransactionPayload>>(trackerId, 'transactions')
}

export function useDeleteTransaction(trackerId: UUID) {
  return useDeleteResource(trackerId, 'transactions')
}

/** Sottrae o aggiunge un altro movimento a questo; l'altro va nel cestino (ADR 0023). */
export function useAbsorbTransaction(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: ({ target, source }: { target: UUID; source: UUID }) =>
      api.post<Transaction>(`${trackerBase(trackerId)}/transactions/${target}/absorb`, { source }),
    onSuccess: invalidate,
  })
}

export function useBalances(trackerId: UUID) {
  return useQuery({
    queryKey: keys.balances(trackerId),
    queryFn: () => api.get<BalancesResponse>(`${trackerBase(trackerId)}/balances`),
  })
}

export function useSettlements(trackerId: UUID) {
  return useQuery({
    queryKey: keys.settlements(trackerId),
    queryFn: () => api.get<Paginated<Settlement>>(`${trackerBase(trackerId)}/settlements`),
  })
}

export function useCreateSettlement(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: (body: Partial<Settlement>) =>
      api.post<Settlement>(`${trackerBase(trackerId)}/settlements`, body),
    onSuccess: invalidate,
  })
}

export function useSummary(trackerId: UUID, params: SummaryParams) {
  return useQuery({
    queryKey: keys.summary(trackerId, params),
    queryFn: () => api.get<Summary>(`${trackerBase(trackerId)}/summary`, { ...params }),
    placeholderData: (previous) => previous,
  })
}

/* ---------------------------------------------------- scan estratto conto -- */

const statementsBase = (trackerId: UUID) => `${trackerBase(trackerId)}/statements`

export function useStatements(trackerId: UUID) {
  return useQuery({
    queryKey: ['trackers', trackerId, 'statements'] as const,
    queryFn: () => api.get<Paginated<StatementImport>>(statementsBase(trackerId)),
    // Finche' qualcosa e' in lettura la lista si aggiorna da sola.
    refetchInterval: (query) =>
      query.state.data?.results.some((s) => s.status === 'processing') ? 2500 : false,
  })
}

/**
 * Bozze ancora da rivedere (in lettura, da rivedere, non riuscite): "Da rivedere".
 * Sta nel layout del tracker, quindi e' anche il punto in cui ci si accorge che
 * una lettura AI (estratto conto, scontrino, vocale) e' finita: allora il
 * contatore delle pannocchie e le stime si aggiornano.
 */
export function useOpenStatements(trackerId: UUID | undefined) {
  const query = useQuery({
    queryKey: ['trackers', trackerId, 'statements', 'open'] as const,
    enabled: Boolean(trackerId),
    queryFn: () =>
      api.get<Paginated<StatementImport>>(statementsBase(trackerId!), { open: 1, page_size: 200 }),
    refetchInterval: (query) =>
      query.state.data?.results.some((s) => s.status === 'processing') ? 2500 : false,
  })
  const refreshAi = useRefreshAi()
  const reading = (query.data?.results ?? []).filter((s) => s.status === 'processing').length
  const previous = useRef(reading)
  useEffect(() => {
    if (reading < previous.current) refreshAi()
    previous.current = reading
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reading])
  return query
}

/** Movimento a voce: il testo si legge in background, come uno scontrino. */
export function useSendVoice(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: (text: string) =>
      api.post<StatementImport>(`${statementsBase(trackerId)}/voice`, { text }),
    onSuccess: invalidate,
  })
}

export function useStatement(trackerId: UUID, statementId: UUID | undefined) {
  return useQuery({
    queryKey: ['trackers', trackerId, 'statements', statementId] as const,
    queryFn: () => api.get<StatementImport>(`${statementsBase(trackerId)}/${statementId}`),
    enabled: Boolean(statementId),
    refetchInterval: (query) => (query.state.data?.status === 'processing' ? 2500 : false),
  })
}

export function useUploadStatement(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: ({
      file,
      account,
      source = 'scan',
    }: {
      file: File
      account?: UUID | null
      source?: StatementSource
    }) => {
      const form = new FormData()
      form.append('file', file)
      form.append('source', source)
      if (account) form.append('account', account)
      return api.post<StatementImport>(statementsBase(trackerId), form)
    },
    onSuccess: invalidate,
  })
}

/** La foto dello scontrino come object URL, liberato quando la pagina se ne va. */
export function useStatementFile(trackerId: UUID, statement: StatementImport | undefined) {
  const enabled = Boolean(statement?.has_file && statement.source === 'receipt')
  const query = useQuery({
    queryKey: ['trackers', trackerId, 'statements', statement?.id, 'file'] as const,
    queryFn: () => api.blob(`${statementsBase(trackerId)}/${statement!.id}/file`),
    enabled,
    staleTime: Infinity,
  })
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!query.data) return
    const objectUrl = URL.createObjectURL(query.data)
    setUrl(objectUrl)
    return () => URL.revokeObjectURL(objectUrl)
  }, [query.data])
  return { url: enabled ? url : null, isLoading: query.isLoading && enabled, error: query.error }
}

export function useStatementAction(trackerId: UUID, statementId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  const base = `${statementsBase(trackerId)}/${statementId}`
  return {
    save: useMutation({
      mutationFn: (lines: StatementLine[]) => api.put<StatementImport>(`${base}/lines`, { lines }),
      onSuccess: invalidate,
    }),
    commit: useMutation({
      mutationFn: () => api.post<StatementImport>(`${base}/commit`),
      onSuccess: invalidate,
    }),
    // Toglie i giroconti: le due righe di ogni coppia, qui e nella bozza dell'altro conto.
    ownTransfers: useMutation({
      mutationFn: () => api.post<StatementImport>(`${base}/own-transfers`),
      onSuccess: invalidate,
    }),
    retry: useMutation({
      mutationFn: () => api.post<StatementImport>(`${base}/retry`),
      onSuccess: invalidate,
    }),
    discard: useMutation({
      mutationFn: () => api.delete<void>(base),
      onSuccess: invalidate,
    }),
  }
}

export function useBalanceHistory(
  trackerId: UUID,
  params: { date_from: string; date_to: string; user_id?: UUID },
) {
  return useQuery({
    queryKey: ['trackers', trackerId, 'balance-history', params] as const,
    queryFn: () =>
      api.get<BalanceHistory>(`${trackerBase(trackerId)}/balance-history`, { ...params }),
    placeholderData: (previous) => previous,
  })
}

export function useForecast(
  trackerId: UUID,
  params: { lookback: number; horizon: number; user_id?: UUID },
) {
  return useQuery({
    queryKey: ['trackers', trackerId, 'forecast', params] as const,
    queryFn: () => api.get<Forecast>(`${trackerBase(trackerId)}/forecast`, { ...params }),
    placeholderData: (previous) => previous,
  })
}

/** ``enabled`` falso nei tracker "group", dove la riconciliazione non si mostra. */
export function useReconciliation(trackerId: UUID, enabled = true) {
  return useQuery({
    queryKey: keys.reconciliation(trackerId),
    queryFn: () => api.get<Reconciliation>(`${trackerBase(trackerId)}/reconciliation`),
    enabled,
  })
}

export function useRecurringRules(trackerId: UUID) {
  return useQuery({
    queryKey: keys.recurring(trackerId),
    queryFn: () =>
      api.get<Paginated<RecurringRule>>(`${trackerBase(trackerId)}/recurring-rules`, {
        page_size: 200,
      }),
  })
}

export function useSaveRecurringRule(trackerId: UUID) {
  return useSaveResource<RecurringRule, Partial<RecurringRule>>(trackerId, 'recurring-rules')
}

/**
 * Proposte ricorrenti da approvare.
 *
 * Con `auto_commit=false` la regola propone e basta, ma il backend non espone
 * ancora le occorrenze in sospeso. Finché non esiste
 * `GET /trackers/{id}/recurring/pending`, le proposte si derivano dalle regole
 * scadute e non auto-confermate: stessa informazione, calcolata dal client.
 */
export function useRecurringProposals(trackerId: UUID) {
  const query = useRecurringRules(trackerId)
  const proposals = (query.data?.results ?? []).filter((rule) => rule.is_due && !rule.auto_commit)
  return { ...query, proposals }
}

/**
 * Approva o salta l'occorrenza `next_run` di una ricorrenza. Una sola chiamata
 * atomica lato backend; `occurrence` evita che un doppio clic scriva due volte.
 */
export function useRecurringOccurrence(trackerId: UUID, action: 'approve' | 'skip') {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: (rule: Pick<RecurringRule, 'id' | 'next_run'>) =>
      api.post<unknown>(`${trackerBase(trackerId)}/recurring-rules/${rule.id}/${action}`, {
        occurrence: rule.next_run,
      }),
    onSuccess: invalidate,
  })
}

export function useDeleteRecurringRule(trackerId: UUID) {
  return useDeleteResource(trackerId, 'recurring-rules')
}

/* ------------------------------------------------ open banking (ADR 0013) -- */

const bankingKey = ['banking'] as const

export function useBankingStatus() {
  return useQuery({
    queryKey: [...bankingKey, 'app'] as const,
    queryFn: () => api.get<BankingStatus>('/api/banking/app'),
  })
}

export function useSaveBankingApp() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ appId, key }: { appId: string; key: File }) => {
      const form = new FormData()
      form.append('app_id', appId)
      form.append('key', key)
      return api.put<BankingStatus>('/api/banking/app', form)
    },
    onSuccess: (status) => {
      client.setQueryData([...bankingKey, 'app'], status)
      client.invalidateQueries({ queryKey: bankingKey })
    },
  })
}

export function useDeleteBankingApp() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => api.delete<void>('/api/banking/app'),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: bankingKey })
      client.invalidateQueries({ queryKey: ['trackers'] })
    },
  })
}

export function useAspsps(country: string, enabled: boolean) {
  return useQuery({
    queryKey: [...bankingKey, 'aspsps', country] as const,
    queryFn: () => api.get<Aspsp[]>('/api/banking/aspsps', { country }),
    enabled,
    staleTime: 60 * 60 * 1000,
  })
}

const connectionsBase = (trackerId: UUID) => `${trackerBase(trackerId)}/bank-connections`

export function useBankConnections(trackerId: UUID, enabled = true) {
  return useQuery({
    queryKey: ['trackers', trackerId, 'bank-connections'] as const,
    queryFn: () => api.get<BankConnection[]>(connectionsBase(trackerId)),
    enabled,
  })
}

/** Apre l'autorizzazione: la risposta ha l'URL della banca dove mandare l'utente. */
export function useStartBankConnection(trackerId: UUID) {
  return useMutation({
    mutationFn: (aspsp: Aspsp) =>
      api.post<{ id: UUID; url: string }>(connectionsBase(trackerId), {
        aspsp_name: aspsp.name,
        country: aspsp.country,
        logo: aspsp.logo,
        max_validity: aspsp.maximum_consent_validity,
      }),
  })
}

export function useCompleteBankConnection() {
  return useMutation({
    mutationFn: (body: { code: string; state: string }) =>
      api.post<BankConnection>('/api/banking/complete', body),
  })
}

export function useDeleteBankConnection(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: (id: UUID) => api.delete<void>(`${connectionsBase(trackerId)}/${id}`),
    onSuccess: invalidate,
  })
}

const bankAccountsBase = (trackerId: UUID) => `${trackerBase(trackerId)}/bank-accounts`

export function useUpdateBankAccount(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: ({ id, ...body }: Partial<BankAccountLink> & { id: UUID }) =>
      api.patch<BankAccountLink>(`${bankAccountsBase(trackerId)}/${id}`, body),
    onSuccess: invalidate,
  })
}

export function useSyncBankAccount(trackerId: UUID) {
  const invalidate = useTrackerInvalidation(trackerId)
  return useMutation({
    mutationFn: (id: UUID) => api.post<BankSyncResult>(`${bankAccountsBase(trackerId)}/${id}/sync`),
    onSettled: invalidate,
  })
}

import { CheckCircle2, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { apiRequest, ApiError } from '../api/client'
import { EmptyState, ErrorBanner, LoadingRows } from '../components/Feedback'
import { StatusBadge } from '../components/StatusBadge'
import type { CollectionError, QuarantinedRecord } from '../types/api'
import { formatDateTime } from '../utils/format'

const ERROR_CATEGORIES = [
  'network_failure',
  'timeout',
  'access_denied',
  'invalid_configuration',
  'structure_changed',
  'invalid_data',
  'database_failure',
  'rss_generation_failure',
]

export function ErrorsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const tab = (searchParams.get('tab') as 'errors' | 'quarantine') || 'errors'
  const category = searchParams.get('category') ?? ''
  const severity = searchParams.get('severity') ?? ''
  const unresolvedOnly = searchParams.get('unresolved') === 'true'

  const [errors, setErrors] = useState<CollectionError[]>([])
  const [quarantine, setQuarantine] = useState<QuarantinedRecord[]>([])
  const [loading, setLoading] = useState(true)
  const [errMsg, setErrMsg] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setErrMsg(null)
    try {
      if (tab === 'errors') {
        const res = await apiRequest<CollectionError[]>('/api/errors', {
          params: {
            category: category || undefined,
            severity: severity || undefined,
            unresolved_only: unresolvedOnly ? 'true' : undefined,
          },
        })
        setErrors(res)
      } else {
        const res = await apiRequest<QuarantinedRecord[]>('/api/quarantine')
        setQuarantine(res)
      }
    } catch (err) {
      setErrMsg(err instanceof ApiError ? err.detail : 'Failed to load logs')
    } finally {
      setLoading(false)
    }
  }, [tab, category, severity, unresolvedOnly])

  useEffect(() => {
    void load()
  }, [load])

  function setParam(key: string, value: string | null) {
    const next = new URLSearchParams(searchParams)
    if (!value) next.delete(key)
    else next.set(key, value)
    setSearchParams(next)
  }

  async function handleResolve(id: string) {
    try {
      await apiRequest(`/api/errors/${id}/resolve`, { method: 'POST' })
      await load()
    } catch (err) {
      setErrMsg(err instanceof ApiError ? err.detail : 'Failed to mark error resolved')
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900">Error logs &amp; quarantine</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Structured error classification across extraction, schema drift, validation, database, and RSS delivery
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-50"
        >
          <RefreshCw className="h-4 w-4 text-zinc-500" strokeWidth={1.5} />
          Refresh
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200 pb-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setParam('tab', 'errors')}
            className={`rounded-lg px-3.5 py-1.5 text-sm font-medium ${
              tab === 'errors'
                ? 'bg-zinc-900 text-white'
                : 'border border-zinc-300 bg-white text-zinc-700'
            }`}
          >
            Error logs
          </button>
          <button
            type="button"
            onClick={() => setParam('tab', 'quarantine')}
            className={`rounded-lg px-3.5 py-1.5 text-sm font-medium ${
              tab === 'quarantine'
                ? 'bg-zinc-900 text-white'
                : 'border border-zinc-300 bg-white text-zinc-700'
            }`}
          >
            Quarantined records
          </button>
        </div>

        {tab === 'errors' ? (
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Filter by error category"
              value={category}
              onChange={(e) => setParam('category', e.target.value || null)}
              className="rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">All categories</option>
              {ERROR_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter by severity"
              value={severity}
              onChange={(e) => setParam('severity', e.target.value || null)}
              className="rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">All severities</option>
              <option value="critical">Critical</option>
              <option value="error">Error</option>
              <option value="warning">Warning</option>
              <option value="info">Info</option>
            </select>
            <label className="inline-flex items-center gap-1.5 text-xs text-zinc-700">
              <input
                type="checkbox"
                checked={unresolvedOnly}
                onChange={(e) => setParam('unresolved', e.target.checked ? 'true' : null)}
                className="h-3.5 w-3.5 accent-teal-700"
              />
              Unresolved only
            </label>
          </div>
        ) : null}
      </div>

      {errMsg ? <ErrorBanner message={errMsg} onRetry={() => void load()} /> : null}
      {loading ? <LoadingRows rows={5} /> : null}

      {!loading && tab === 'errors' ? (
        errors.length === 0 ? (
          <EmptyState
            title="No error logs matching filters"
            description="Collection, persistence, and RSS generation pipelines have no logged errors for this filter."
          />
        ) : (
          <div className="space-y-3">
            {errors.map((item) => (
              <div
                key={item.id}
                className="rounded-xl border border-zinc-200 bg-white p-4 text-sm"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-3">
                      <StatusBadge status={item.resolved_at ? 'resolved' : item.severity} />
                      <span className="rounded bg-zinc-100 px-2 py-0.5 font-mono text-xs text-zinc-700">
                        {item.category}
                      </span>
                      {item.source_name ? (
                        <span className="text-xs font-medium text-zinc-700">{item.source_name}</span>
                      ) : null}
                      <span className="font-mono text-xs text-zinc-400">
                        corr:{item.correlation_id} · {formatDateTime(item.created_at)}
                      </span>
                    </div>
                    <p className="text-zinc-900">{item.message}</p>
                    {Object.keys(item.details).length > 0 ? (
                      <pre className="mt-2 max-h-36 overflow-auto rounded-md border border-zinc-200 bg-zinc-50 p-2 font-mono text-xs text-zinc-600">
                        {JSON.stringify(item.details, null, 2)}
                      </pre>
                    ) : null}
                  </div>
                  {!item.resolved_at ? (
                    <button
                      type="button"
                      onClick={() => void handleResolve(item.id)}
                      className="inline-flex shrink-0 items-center gap-1 rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" strokeWidth={1.5} />
                      Resolve
                    </button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        )
      ) : null}

      {!loading && tab === 'quarantine' ? (
        quarantine.length === 0 ? (
          <EmptyState
            title="Quarantine queue is empty"
            description="Records failing required-field or type validation are isolated here without interrupting valid sibling records."
          />
        ) : (
          <div className="space-y-3">
            {quarantine.map((item) => (
              <div
                key={item.id}
                className="rounded-xl border border-zinc-200 bg-white p-4 text-sm"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-zinc-900">
                    {item.source_name}{' '}
                    <span className="font-mono text-xs text-zinc-500">
                      ({item.external_id_candidate ?? 'no ID candidate'})
                    </span>
                  </span>
                  <span className="font-mono text-xs text-zinc-500">
                    {formatDateTime(item.created_at)}
                  </span>
                </div>
                <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-red-700">
                  {item.validation_errors.map((e, i) => (
                    <li key={i}>{e}</li>
                  ))}
                </ul>
                <pre className="mt-2 max-h-40 overflow-auto rounded-md border border-zinc-200 bg-zinc-50 p-2.5 font-mono text-xs text-zinc-700">
                  {JSON.stringify(item.raw_payload, null, 2)}
                </pre>
              </div>
            ))}
          </div>
        )
      ) : null}
    </div>
  )
}

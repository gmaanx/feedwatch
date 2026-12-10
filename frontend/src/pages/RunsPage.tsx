import { RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { apiRequest, ApiError } from '../api/client'
import { EmptyState, ErrorBanner, LoadingRows } from '../components/Feedback'
import { StatusBadge } from '../components/StatusBadge'
import type { CollectionRun, Source } from '../types/api'
import { formatDateTime, formatDuration } from '../utils/format'

export function RunsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [runs, setRuns] = useState<CollectionRun[]>([])
  const [sources, setSources] = useState<Source[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const sourceId = searchParams.get('source_id') ?? ''
  const statusFilter = searchParams.get('status') ?? ''

  useEffect(() => {
    void apiRequest<Source[]>('/api/sources').then(setSources).catch(() => {})
  }, [])

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await apiRequest<CollectionRun[]>('/api/runs', {
        params: {
          source_id: sourceId || undefined,
          status: statusFilter || undefined,
          limit: 100,
        },
      })
      setRuns(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load run history')
    } finally {
      setLoading(false)
    }
  }, [sourceId, statusFilter])

  useEffect(() => {
    void load()
  }, [load])

  function updateFilter(key: string, val: string) {
    const next = new URLSearchParams(searchParams)
    if (!val) next.delete(key)
    else next.set(key, val)
    setSearchParams(next)
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900">Collection run history</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Audit execution status, durations, extracted totals, change counts, and partial scrape indicators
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

      <search>
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-zinc-200 bg-white p-4">
          <select
            aria-label="Filter runs by source"
            value={sourceId}
            onChange={(e) => updateFilter('source_id', e.target.value)}
            className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All sources</option>
            {sources.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter runs by status"
            value={statusFilter}
            onChange={(e) => updateFilter('status', e.target.value)}
            className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All statuses</option>
            <option value="succeeded">Succeeded</option>
            <option value="partial">Partial</option>
            <option value="failed">Failed</option>
            <option value="running">Running</option>
          </select>
        </div>
      </search>

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {loading ? <LoadingRows rows={6} /> : null}

      {!loading && runs.length === 0 ? (
        <EmptyState
          title="No collection runs found"
          description="Run a collection job on any source to see execution telemetry here."
        />
      ) : null}

      {!loading && runs.length > 0 ? (
        <div
          tabIndex={0}
          role="region"
          aria-label="Collection run history table"
          className="overflow-x-auto rounded-xl border border-zinc-200 bg-white"
        >
          <table className="w-full border-collapse text-left text-sm">
            <thead className="border-b border-zinc-200 bg-zinc-50 text-xs font-medium text-zinc-500">
              <tr>
                <th scope="col" className="px-5 py-3">Source / Trigger</th>
                <th scope="col" className="px-3 py-3">Status</th>
                <th scope="col" className="px-3 py-3 text-right">Extracted</th>
                <th scope="col" className="px-3 py-3 text-right">New</th>
                <th scope="col" className="px-3 py-3 text-right">Updated</th>
                <th scope="col" className="px-3 py-3 text-right">Dup / Inv</th>
                <th scope="col" className="px-3 py-3 text-right">Duration</th>
                <th scope="col" className="px-5 py-3">Started</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {runs.map((run) => (
                <tr key={run.id} className="hover:bg-zinc-50">
                  <td className="px-5 py-3">
                    <p className="font-medium text-zinc-900">{run.source_name}</p>
                    <p className="font-mono text-xs text-zinc-500">
                      {run.trigger_type} · corr:{run.correlation_id}
                    </p>
                    {run.error_summary ? (
                      <p className="mt-1 max-w-md text-xs text-red-700">{run.error_summary}</p>
                    ) : null}
                  </td>
                  <td className="px-3 py-3">
                    <StatusBadge status={run.status} />
                    {run.error_category ? (
                      <p className="mt-0.5 font-mono text-[11px] text-zinc-500">
                        {run.error_category}
                      </p>
                    ) : null}
                  </td>
                  <td className="px-3 py-3 text-right font-mono tabular-nums">{run.extracted_count}</td>
                  <td className="px-3 py-3 text-right font-mono tabular-nums text-emerald-700">
                    {run.new_count}
                  </td>
                  <td className="px-3 py-3 text-right font-mono tabular-nums text-teal-700">
                    {run.updated_count}
                  </td>
                  <td className="px-3 py-3 text-right font-mono tabular-nums text-zinc-600">
                    {run.duplicate_count} / {run.invalid_count}
                  </td>
                  <td className="px-3 py-3 text-right font-mono tabular-nums text-zinc-600">
                    {formatDuration(run.duration_ms)}
                  </td>
                  <td className="px-5 py-3 font-mono text-xs text-zinc-500">
                    {formatDateTime(run.started_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  )
}

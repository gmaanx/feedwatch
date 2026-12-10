import { RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { apiRequest, ApiError } from '../api/client'
import { ActivityChart } from '../components/ActivityChart'
import { EmptyState, ErrorBanner, LoadingRows } from '../components/Feedback'
import { StatusBadge } from '../components/StatusBadge'
import type { OverviewData } from '../types/api'
import { formatDateTime, formatDuration, formatRelativeTime } from '../utils/format'

export function OverviewPage() {
  const [data, setData] = useState<OverviewData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const res = await apiRequest<OverviewData>('/api/overview')
      setData(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load overview metrics')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900">Operations overview</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Live metrics queried from PostgreSQL collection runs, records, and scheduler state
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex items-center gap-2 rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
        >
          <RefreshCw className="h-4 w-4 text-zinc-500" strokeWidth={1.5} />
          Refresh
        </button>
      </div>

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {loading ? <LoadingRows rows={5} /> : null}

      {data ? (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <div className="rounded-xl border border-zinc-200 bg-white p-5">
              <p className="text-sm text-zinc-500">Active sources</p>
              <p className="mt-2 text-2xl font-semibold tabular-nums text-zinc-900">
                {data.active_sources}
                <span className="ml-1.5 text-sm font-normal text-zinc-400">
                  / {data.total_sources}
                </span>
              </p>
              <p className="mt-2 text-xs text-zinc-500">
                {data.healthy_sources} healthy · {data.degraded_sources} degraded ·{' '}
                {data.paused_sources} paused
              </p>
            </div>

            <div className="rounded-xl border border-zinc-200 bg-white p-5">
              <p className="text-sm text-zinc-500">Total persisted records</p>
              <p className="mt-2 text-2xl font-semibold tabular-nums text-zinc-900">
                {data.total_records.toLocaleString()}
              </p>
              <p className="mt-2 text-xs text-zinc-500">
                +{data.new_records_24h.toLocaleString()} new · {data.updated_records_24h.toLocaleString()}{' '}
                updated in 24h
              </p>
            </div>

            <div className="rounded-xl border border-zinc-200 bg-white p-5">
              <p className="text-sm text-zinc-500">Collection success rate</p>
              <p className="mt-2 text-2xl font-semibold tabular-nums text-zinc-900">
                {data.collection_success_rate.toFixed(1)}%
              </p>
              <p className="mt-2 text-xs text-zinc-500">
                {data.quarantined_records_24h} quarantined row(s) in 24h
              </p>
            </div>

            <div className="rounded-xl border border-zinc-200 bg-white p-5">
              <p className="text-sm text-zinc-500">RSS feeds &amp; scheduler</p>
              <p className="mt-2 text-2xl font-semibold tabular-nums text-zinc-900">
                {data.total_feeds}
                <span className="ml-2 text-sm font-normal text-zinc-500">feeds</span>
              </p>
              <div className="mt-2">
                <StatusBadge
                  status={data.scheduler_healthy ? 'healthy' : 'warning'}
                  label={data.scheduler_healthy ? 'Scheduler heartbeat active' : 'No active worker heartbeat'}
                />
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
            <section className="rounded-xl border border-zinc-200 bg-white p-5 xl:col-span-2">
              <div className="mb-4 flex items-center justify-between">
                <h2 className="text-sm font-semibold text-zinc-900">Collection activity</h2>
                <Link to="/runs" className="text-xs font-medium text-teal-700 hover:underline">
                  View run history
                </Link>
              </div>
              <ActivityChart data={data.activity_series} />
            </section>

            <section className="rounded-xl border border-zinc-200 bg-white p-5">
              <div className="mb-4 flex items-center justify-between">
                <h2 className="text-sm font-semibold text-zinc-900">Upcoming scheduled jobs</h2>
                <Link to="/scheduler" className="text-xs font-medium text-teal-700 hover:underline">
                  Scheduler
                </Link>
              </div>
              {data.upcoming_jobs.length === 0 ? (
                <p className="py-8 text-center text-sm text-zinc-500">No upcoming jobs scheduled</p>
              ) : (
                <ul className="divide-y divide-zinc-100">
                  {data.upcoming_jobs.map((job) => (
                    <li key={job.source_id} className="flex items-center justify-between gap-3 py-2.5">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-zinc-900">{job.source_name}</p>
                        <p className="font-mono text-xs text-zinc-500">
                          {job.extraction_method} ·{' '}
                          {job.schedule_type === 'cron'
                            ? job.cron_expression
                            : `${job.interval_seconds}s`}
                        </p>
                      </div>
                      <span className="shrink-0 font-mono text-xs tabular-nums text-zinc-600">
                        {formatRelativeTime(job.next_run_at)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          <section className="rounded-xl border border-zinc-200 bg-white">
            <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-4">
              <h2 className="text-sm font-semibold text-zinc-900">Recent collection runs</h2>
              <Link to="/runs" className="text-xs font-medium text-teal-700 hover:underline">
                All runs
              </Link>
            </div>

            {data.recent_runs.length === 0 ? (
              <div className="p-6">
                <EmptyState
                  title="No collection runs recorded"
                  description="Configure a source and run collection to see live operational telemetry."
                  action={
                    <Link
                      to="/sources"
                      className="inline-flex rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800"
                    >
                      Go to sources
                    </Link>
                  }
                />
              </div>
            ) : (
              <div tabIndex={0} role="region" aria-label="Recent collection runs" className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-sm">
                  <thead className="border-b border-zinc-200 bg-zinc-50 text-xs font-medium text-zinc-500">
                    <tr>
                      <th scope="col" className="px-5 py-3">Source</th>
                      <th scope="col" className="px-4 py-3">Status</th>
                      <th scope="col" className="px-4 py-3 text-right">Extracted</th>
                      <th scope="col" className="px-4 py-3 text-right">New / Updated</th>
                      <th scope="col" className="px-4 py-3 text-right">Duration</th>
                      <th scope="col" className="px-5 py-3">Started</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-100">
                    {data.recent_runs.map((run) => (
                      <tr key={run.id} className="hover:bg-zinc-50">
                        <td className="px-5 py-3 font-medium text-zinc-900">{run.source_name}</td>
                        <td className="px-4 py-3">
                          <StatusBadge status={run.status} />
                        </td>
                        <td className="px-4 py-3 text-right font-mono tabular-nums text-zinc-700">
                          {run.extracted_count}
                        </td>
                        <td className="px-4 py-3 text-right font-mono tabular-nums text-zinc-700">
                          +{run.new_count} / {run.updated_count}
                        </td>
                        <td className="px-4 py-3 text-right font-mono tabular-nums text-zinc-600">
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
            )}
          </section>
        </>
      ) : null}
    </div>
  )
}

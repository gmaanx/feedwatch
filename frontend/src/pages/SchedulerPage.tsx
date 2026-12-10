import { Pause, Play, RefreshCw, RotateCcw } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { apiRequest, ApiError } from '../api/client'
import { ErrorBanner, LoadingRows } from '../components/Feedback'
import { StatusBadge } from '../components/StatusBadge'
import type { SchedulerStatus } from '../types/api'
import { formatDateTime, formatInterval, formatRelativeTime } from '../utils/format'

export function SchedulerPage() {
  const [data, setData] = useState<SchedulerStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const res = await apiRequest<SchedulerStatus>('/api/scheduler/status')
      setData(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load scheduler status')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function handleRecoverStale() {
    setNotice(null)
    setError(null)
    try {
      const res = await apiRequest<{ recovered_runs: number }>('/api/scheduler/recover-stale', {
        method: 'POST',
      })
      setNotice(`Stale run recovery completed (${res.recovered_runs} orphaned run(s) recovered)`)
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Stale run recovery failed')
    }
  }

  async function handleRun(sourceId: string, name: string) {
    setBusyId(sourceId)
    setError(null)
    setNotice(null)
    try {
      await apiRequest(`/api/sources/${sourceId}/run`, { method: 'POST' })
      setNotice(`Manual run completed for "${name}"`)
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Manual run failed')
    } finally {
      setBusyId(null)
    }
  }

  async function handlePauseToggle(sourceId: string, paused: boolean) {
    setBusyId(sourceId)
    try {
      await apiRequest(`/api/sources/${sourceId}/${paused ? 'resume' : 'pause'}`, {
        method: 'POST',
      })
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Unable to update schedule state')
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900">Scheduler &amp; workers</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Persistent PostgreSQL-coordinated intervals, cron schedules, worker heartbeats, and crash recovery
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void handleRecoverStale()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-50"
          >
            <RotateCcw className="h-4 w-4 text-zinc-500" strokeWidth={1.5} />
            Recover stale jobs
          </button>
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-50"
          >
            <RefreshCw className="h-4 w-4 text-zinc-500" strokeWidth={1.5} />
            Refresh
          </button>
        </div>
      </div>

      {notice ? (
        <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
          {notice}
        </div>
      ) : null}
      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {loading ? <LoadingRows rows={5} /> : null}

      {data ? (
        <>
          <section className="rounded-xl border border-zinc-200 bg-white p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-zinc-900">Worker heartbeats</h2>
              <StatusBadge
                status={data.healthy ? 'healthy' : 'warning'}
                label={`${data.active_worker_count} active worker(s)`}
              />
            </div>

            {data.workers.length === 0 ? (
              <p className="mt-4 text-sm text-zinc-500">
                No scheduler worker heartbeats recorded yet. Start the scheduler worker service or enable the embedded scheduler.
              </p>
            ) : (
              <div tabIndex={0} role="region" aria-label="Scheduler workers" className="mt-4 overflow-x-auto">
                <table className="w-full border-collapse text-left text-sm">
                  <thead className="border-b border-zinc-200 bg-zinc-50 text-xs font-medium text-zinc-500">
                    <tr>
                      <th scope="col" className="px-4 py-2.5">Worker ID</th>
                      <th scope="col" className="px-4 py-2.5">Host</th>
                      <th scope="col" className="px-4 py-2.5">Status</th>
                      <th scope="col" className="px-4 py-2.5 text-right">Active jobs</th>
                      <th scope="col" className="px-4 py-2.5 text-right">Total executed</th>
                      <th scope="col" className="px-4 py-2.5">Last heartbeat</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-100">
                    {data.workers.map((w) => (
                      <tr key={w.worker_id}>
                        <td className="px-4 py-2.5 font-mono text-xs text-zinc-900">{w.worker_id}</td>
                        <td className="px-4 py-2.5 font-mono text-xs text-zinc-600">{w.hostname}</td>
                        <td className="px-4 py-2.5">
                          <StatusBadge
                            status={w.is_fresh ? 'running' : w.status}
                            label={w.is_fresh ? 'Running (fresh)' : w.status}
                          />
                        </td>
                        <td className="px-4 py-2.5 text-right font-mono tabular-nums">{w.active_jobs}</td>
                        <td className="px-4 py-2.5 text-right font-mono tabular-nums">
                          {w.jobs_executed_total}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-zinc-500">
                          {formatDateTime(w.last_heartbeat_at)} ({formatRelativeTime(w.last_heartbeat_at)})
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="rounded-xl border border-zinc-200 bg-white">
            <div className="border-b border-zinc-200 px-5 py-4">
              <h2 className="text-sm font-semibold text-zinc-900">Scheduled sources</h2>
            </div>
            <div tabIndex={0} role="region" aria-label="Scheduled sources" className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-sm">
                <thead className="border-b border-zinc-200 bg-zinc-50 text-xs font-medium text-zinc-500">
                  <tr>
                    <th scope="col" className="px-5 py-3">Source</th>
                    <th scope="col" className="px-4 py-3">Cadence</th>
                    <th scope="col" className="px-4 py-3">State</th>
                    <th scope="col" className="px-4 py-3">Last run</th>
                    <th scope="col" className="px-4 py-3">Next run</th>
                    <th scope="col" className="px-5 py-3 text-right">Controls</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-100">
                  {data.scheduled_sources.map((s) => (
                    <tr key={s.id} className="hover:bg-zinc-50">
                      <td className="px-5 py-3 font-medium text-zinc-900">{s.name}</td>
                      <td className="px-4 py-3 font-mono text-xs text-zinc-600">
                        {s.schedule_type === 'cron'
                          ? `cron: ${s.cron_expression}`
                          : `every ${formatInterval(s.interval_seconds)}`}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge
                          status={!s.is_enabled ? 'disabled' : s.is_paused ? 'paused' : 'active'}
                        />
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-zinc-500">
                        {formatDateTime(s.last_run_at)}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-zinc-700">
                        {formatDateTime(s.next_run_at)}
                      </td>
                      <td className="px-5 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            type="button"
                            disabled={busyId === s.id}
                            onClick={() => void handleRun(s.id, s.name)}
                            className="inline-flex items-center gap-1 rounded-md border border-zinc-300 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-100 disabled:opacity-50"
                          >
                            <Play className="h-3.5 w-3.5" strokeWidth={1.5} />
                            Run now
                          </button>
                          <button
                            type="button"
                            disabled={busyId === s.id}
                            onClick={() => void handlePauseToggle(s.id, s.is_paused)}
                            className="inline-flex items-center gap-1 rounded-md border border-zinc-300 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-100 disabled:opacity-50"
                          >
                            {s.is_paused ? (
                              <>
                                <Play className="h-3.5 w-3.5" strokeWidth={1.5} />
                                Resume
                              </>
                            ) : (
                              <>
                                <Pause className="h-3.5 w-3.5" strokeWidth={1.5} />
                                Pause
                              </>
                            )}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : null}
    </div>
  )
}

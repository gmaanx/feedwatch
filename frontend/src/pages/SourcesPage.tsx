import { Pause, Play, Plus, RefreshCw, Trash2, Edit3 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { apiRequest, ApiError } from '../api/client'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { EmptyState, ErrorBanner, LoadingRows } from '../components/Feedback'
import { SourceModal } from '../components/SourceModal'
import { StatusBadge } from '../components/StatusBadge'
import type { CollectionRun, Source } from '../types/api'
import { formatDateTime, formatInterval } from '../utils/format'

export function SourcesPage() {
  const [sources, setSources] = useState<Source[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)

  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<Source | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Source | null>(null)
  const [deleting, setDeleting] = useState(false)

  const load = useCallback(async () => {
    setError(null)
    try {
      const res = await apiRequest<Source[]>('/api/sources')
      setSources(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load sources')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function handleRunNow(src: Source) {
    setBusyId(src.id)
    setNotice(null)
    setError(null)
    try {
      const run = await apiRequest<CollectionRun>(`/api/sources/${src.id}/run`, { method: 'POST' })
      setNotice(
        `Run completed for "${src.name}": ${run.status} (${run.extracted_count} extracted, +${run.new_count} new, ${run.updated_count} updated, ${run.invalid_count} invalid)`
      )
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Collection run failed')
    } finally {
      setBusyId(null)
    }
  }

  async function handleTogglePause(src: Source) {
    setBusyId(src.id)
    setError(null)
    try {
      await apiRequest(`/api/sources/${src.id}/${src.is_paused ? 'resume' : 'pause'}`, {
        method: 'POST',
      })
      setNotice(`Source "${src.name}" ${src.is_paused ? 'resumed' : 'paused'}`)
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to update source state')
    } finally {
      setBusyId(null)
    }
  }

  async function handleDelete() {
    if (!deleteTarget) return
    setDeleting(true)
    try {
      await apiRequest(`/api/sources/${deleteTarget.id}`, { method: 'DELETE' })
      setNotice(`Deleted source "${deleteTarget.name}"`)
      setDeleteTarget(null)
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to delete source')
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900">Monitored sources</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Configure HTTP-first adapters, assess target capabilities, preview extractions, and manage schedules
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-2 rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-50"
          >
            <RefreshCw className="h-4 w-4 text-zinc-500" strokeWidth={1.5} />
            Refresh
          </button>
          <button
            type="button"
            onClick={() => {
              setEditing(null)
              setModalOpen(true)
            }}
            className="inline-flex items-center gap-2 rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-teal-800"
          >
            <Plus className="h-4 w-4" strokeWidth={1.5} />
            Add source
          </button>
        </div>
      </div>

      {notice ? (
        <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
          {notice}
        </div>
      ) : null}
      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {loading ? <LoadingRows rows={4} /> : null}

      {!loading && sources.length === 0 ? (
        <EmptyState
          title="No sources configured yet"
          description="Add a website or API source, run capability assessment and test extraction, then activate scheduled monitoring."
          action={
            <button
              type="button"
              onClick={() => {
                setEditing(null)
                setModalOpen(true)
              }}
              className="rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800"
            >
              Add first source
            </button>
          }
        />
      ) : null}

      {!loading && sources.length > 0 ? (
        <div
          tabIndex={0}
          role="region"
          aria-label="Monitored sources table"
          className="overflow-x-auto rounded-xl border border-zinc-200 bg-white"
        >
          <table className="w-full border-collapse text-left text-sm">
            <thead className="border-b border-zinc-200 bg-zinc-50 text-xs font-medium text-zinc-500">
              <tr>
                <th scope="col" className="px-5 py-3">Source</th>
                <th scope="col" className="px-4 py-3">Method</th>
                <th scope="col" className="px-4 py-3">State</th>
                <th scope="col" className="px-4 py-3">Schedule</th>
                <th scope="col" className="px-4 py-3 text-right">Records</th>
                <th scope="col" className="px-4 py-3">Last / Next run</th>
                <th scope="col" className="px-5 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {sources.map((src) => {
                const stateStatus = !src.is_enabled
                  ? 'disabled'
                  : src.is_paused
                    ? 'paused'
                    : src.consecutive_failures > 0
                      ? 'degraded'
                      : 'active'
                return (
                  <tr key={src.id} className="hover:bg-zinc-50">
                    <td className="px-5 py-3.5">
                      <p className="font-medium text-zinc-900">{src.name}</p>
                      <p className="max-w-xs truncate font-mono text-xs text-zinc-500">
                        {src.base_url}
                      </p>
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-zinc-700">
                      {src.extraction_method}
                    </td>
                    <td className="px-4 py-3.5">
                      <StatusBadge status={stateStatus} />
                      {src.consecutive_failures > 0 ? (
                        <p className="mt-0.5 text-xs text-red-600">
                          {src.consecutive_failures} consecutive failure(s)
                        </p>
                      ) : null}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-zinc-600">
                      {src.schedule_type === 'cron'
                        ? src.cron_expression
                        : `Every ${formatInterval(src.interval_seconds)}`}
                    </td>
                    <td className="px-4 py-3.5 text-right font-mono tabular-nums text-zinc-800">
                      {src.record_count.toLocaleString()}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-zinc-500">
                      <div>Last: {formatDateTime(src.last_run_at)}</div>
                      <div>Next: {formatDateTime(src.next_run_at)}</div>
                    </td>
                    <td className="px-5 py-3.5">
                      <div className="flex items-center justify-end gap-1.5">
                        <button
                          type="button"
                          disabled={busyId === src.id}
                          onClick={() => void handleRunNow(src)}
                          title="Run collection now"
                          className="inline-flex items-center gap-1 rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100 disabled:opacity-50"
                        >
                          <Play className="h-3.5 w-3.5" strokeWidth={1.5} />
                          {busyId === src.id ? 'Running...' : 'Run'}
                        </button>
                        <button
                          type="button"
                          disabled={busyId === src.id}
                          onClick={() => void handleTogglePause(src)}
                          title={src.is_paused ? 'Resume schedule' : 'Pause schedule'}
                          className="rounded-md border border-zinc-300 bg-white p-1.5 text-zinc-600 hover:bg-zinc-100 disabled:opacity-50"
                        >
                          {src.is_paused ? (
                            <Play className="h-3.5 w-3.5" strokeWidth={1.5} />
                          ) : (
                            <Pause className="h-3.5 w-3.5" strokeWidth={1.5} />
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setEditing(src)
                            setModalOpen(true)
                          }}
                          title="Edit source"
                          aria-label={`Edit ${src.name}`}
                          className="rounded-md border border-zinc-300 bg-white p-1.5 text-zinc-600 hover:bg-zinc-100"
                        >
                          <Edit3 className="h-3.5 w-3.5" strokeWidth={1.5} />
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget(src)}
                          title="Delete source"
                          aria-label={`Delete ${src.name}`}
                          className="rounded-md border border-zinc-300 bg-white p-1.5 text-red-600 hover:bg-red-50"
                        >
                          <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} />
                        </button>
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : null}

      <SourceModal
        open={modalOpen}
        source={editing}
        onClose={() => setModalOpen(false)}
        onSaved={() => {
          setModalOpen(false)
          setNotice(editing ? `Updated "${editing.name}"` : 'Source created')
          void load()
        }}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete monitored source"
        description={`Deleting "${deleteTarget?.name ?? ''}" removes its configuration, collection runs, and ${deleteTarget?.record_count ?? 0} persisted records. This action cannot be undone.`}
        confirmLabel="Delete source"
        destructive
        busy={deleting}
        onConfirm={() => void handleDelete()}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  )
}

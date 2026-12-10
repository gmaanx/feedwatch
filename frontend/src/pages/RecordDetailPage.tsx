import { ArrowLeft, ExternalLink } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { apiRequest, ApiError } from '../api/client'
import { ErrorBanner, LoadingRows } from '../components/Feedback'
import { StatusBadge } from '../components/StatusBadge'
import type { RecordDetail, VersionDiffResponse } from '../types/api'
import { formatDateTime } from '../utils/format'

export function RecordDetailPage() {
  const { recordId } = useParams<{ recordId: string }>()
  const [record, setRecord] = useState<RecordDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [fromVer, setFromVer] = useState<number>(1)
  const [toVer, setToVer] = useState<number>(1)
  const [diffData, setDiffData] = useState<VersionDiffResponse | null>(null)
  const [loadingDiff, setLoadingDiff] = useState(false)

  const load = useCallback(async () => {
    if (!recordId) return
    setLoading(true)
    setError(null)
    try {
      const res = await apiRequest<RecordDetail>(`/api/records/${recordId}`)
      setRecord(res)
      if (res.versions.length >= 2) {
        const latest = res.versions[0].version_number
        const prev = res.versions[1].version_number
        setFromVer(prev)
        setToVer(latest)
      } else if (res.versions.length === 1) {
        setFromVer(1)
        setToVer(1)
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load record details')
    } finally {
      setLoading(false)
    }
  }, [recordId])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    if (!recordId || !record || record.versions.length < 2 || fromVer === toVer) {
      setDiffData(null)
      return
    }
    setLoadingDiff(true)
    apiRequest<VersionDiffResponse>(`/api/records/${recordId}/diff`, {
      params: { from_version: fromVer, to_version: toVer },
    })
      .then(setDiffData)
      .catch(() => setDiffData(null))
      .finally(() => setLoadingDiff(false))
  }, [recordId, record, fromVer, toVer])

  return (
    <div className="space-y-6">
      <div>
        <Link
          to="/records"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-zinc-600 hover:text-zinc-900"
        >
          <ArrowLeft className="h-4 w-4" strokeWidth={1.5} />
          Back to records
        </Link>
      </div>

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {loading ? <LoadingRows rows={6} /> : null}

      {record ? (
        <>
          <div className="rounded-xl border border-zinc-200 bg-white p-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-3">
                  <StatusBadge
                    status={record.is_missing ? 'missing' : 'active'}
                    label={record.is_missing ? 'Missing from source' : 'Active'}
                  />
                  <span className="font-mono text-xs text-zinc-500">
                    {record.source_name} · ID: {record.external_id}
                  </span>
                </div>
                <h1 className="mt-2 text-xl font-semibold text-zinc-900">{record.title}</h1>
                {record.summary ? (
                  <p className="mt-2 text-sm leading-6 text-zinc-600">{record.summary}</p>
                ) : null}
              </div>

              {record.canonical_url ? (
                <a
                  href={record.canonical_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-50"
                >
                  Open source URL
                  <ExternalLink className="h-3.5 w-3.5 text-zinc-500" strokeWidth={1.5} />
                </a>
              ) : null}
            </div>

            <dl className="mt-6 grid grid-cols-1 gap-4 border-t border-zinc-200 pt-5 text-sm sm:grid-cols-2 lg:grid-cols-4">
              <div>
                <dt className="text-xs text-zinc-500">First seen</dt>
                <dd className="mt-1 font-mono text-xs text-zinc-900">
                  {formatDateTime(record.first_seen_at)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-zinc-500">Last seen</dt>
                <dd className="mt-1 font-mono text-xs text-zinc-900">
                  {formatDateTime(record.last_seen_at)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-zinc-500">Last changed</dt>
                <dd className="mt-1 font-mono text-xs text-zinc-900">
                  {formatDateTime(record.last_changed_at)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-zinc-500">Stable RSS GUID</dt>
                <dd className="mt-1 break-all font-mono text-xs text-zinc-700">{record.rss_guid}</dd>
              </div>
            </dl>
          </div>

          {record.versions.length >= 2 ? (
            <section className="rounded-xl border border-zinc-200 bg-white p-6">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <h2 className="text-sm font-semibold text-zinc-900">
                    Field-level version diff
                  </h2>
                  <p className="mt-0.5 text-xs text-zinc-500">
                    Compare any two stored historical versions
                  </p>
                </div>
                <div className="flex items-center gap-2 text-sm">
                  <label htmlFor="diff-from" className="text-xs text-zinc-500">
                    From
                  </label>
                  <select
                    id="diff-from"
                    value={fromVer}
                    onChange={(e) => setFromVer(Number(e.target.value))}
                    className="rounded-md border border-zinc-300 bg-white px-2.5 py-1 font-mono text-xs"
                  >
                    {record.versions.map((v) => (
                      <option key={v.id} value={v.version_number}>
                        v{v.version_number}
                      </option>
                    ))}
                  </select>
                  <label htmlFor="diff-to" className="text-xs text-zinc-500">
                    To
                  </label>
                  <select
                    id="diff-to"
                    value={toVer}
                    onChange={(e) => setToVer(Number(e.target.value))}
                    className="rounded-md border border-zinc-300 bg-white px-2.5 py-1 font-mono text-xs"
                  >
                    {record.versions.map((v) => (
                      <option key={v.id} value={v.version_number}>
                        v{v.version_number}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {loadingDiff ? (
                <p className="mt-4 text-sm text-zinc-500">Computing differences...</p>
              ) : diffData && Object.keys(diffData.diff).length > 0 ? (
                <div tabIndex={0} role="region" aria-label="Version differences" className="mt-4 overflow-x-auto">
                  <table className="w-full border-collapse text-left text-xs">
                    <thead className="border-b border-zinc-200 bg-zinc-50 text-zinc-500">
                      <tr>
                        <th scope="col" className="px-3 py-2 font-medium">Field</th>
                        <th scope="col" className="px-3 py-2 font-medium">Change</th>
                        <th scope="col" className="px-3 py-2 font-medium">v{diffData.from_version}</th>
                        <th scope="col" className="px-3 py-2 font-medium">v{diffData.to_version}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-100 font-mono">
                      {Object.entries(diffData.diff).map(([field, entry]) => (
                        <tr key={field}>
                          <td className="px-3 py-2.5 font-medium text-zinc-900">{field}</td>
                          <td className="px-3 py-2.5 text-zinc-600">{entry.change}</td>
                          <td className="bg-red-50/60 px-3 py-2.5 text-red-900">
                            {JSON.stringify(entry.old)}
                          </td>
                          <td className="bg-emerald-50/60 px-3 py-2.5 text-emerald-900">
                            {JSON.stringify(entry.new)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="mt-4 text-sm text-zinc-500">
                  Select two distinct versions to inspect field changes.
                </p>
              )}
            </section>
          ) : null}

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <section className="rounded-xl border border-zinc-200 bg-white p-6">
              <h2 className="text-sm font-semibold text-zinc-900">Normalized fields</h2>
              <pre className="mt-3 max-h-96 overflow-auto rounded-lg border border-zinc-200 bg-zinc-50 p-3 font-mono text-xs text-zinc-800">
                {JSON.stringify(record.normalized_data, null, 2)}
              </pre>
            </section>

            <section className="rounded-xl border border-zinc-200 bg-white p-6">
              <h2 className="text-sm font-semibold text-zinc-900">
                Version history ({record.versions.length})
              </h2>
              <ul className="mt-3 divide-y divide-zinc-100">
                {record.versions.map((v) => (
                  <li key={v.id} className="py-3 text-sm">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-medium text-zinc-900">
                        v{v.version_number}
                      </span>
                      <span className="font-mono text-xs text-zinc-500">
                        {formatDateTime(v.created_at)}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-zinc-700">{v.title}</p>
                    <p className="mt-0.5 font-mono text-[11px] text-zinc-400">
                      Hash: {v.content_hash.slice(0, 16)}
                    </p>
                    {v.diff_from_previous && Object.keys(v.diff_from_previous).length > 0 ? (
                      <p className="mt-1 text-xs text-teal-800">
                        Changed fields: {Object.keys(v.diff_from_previous).join(', ')}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            </section>
          </div>
        </>
      ) : null}
    </div>
  )
}

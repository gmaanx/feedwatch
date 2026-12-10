import { Download, Search } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { apiRequest, ApiError, downloadAuthenticatedFile } from '../api/client'
import { EmptyState, ErrorBanner, LoadingRows } from '../components/Feedback'
import { StatusBadge } from '../components/StatusBadge'
import type { Category, PaginatedRecords, Source } from '../types/api'
import { formatDateTime } from '../utils/format'

export function RecordsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [data, setData] = useState<PaginatedRecords | null>(null)
  const [sources, setSources] = useState<Source[]>([])
  const [categories, setCategories] = useState<Category[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [exporting, setExporting] = useState<'csv' | 'json' | null>(null)

  const q = searchParams.get('q') ?? ''
  const sourceId = searchParams.get('source_id') ?? ''
  const categoryId = searchParams.get('category_id') ?? ''
  const missingFilter = searchParams.get('is_missing') ?? ''
  const dateFrom = searchParams.get('date_from') ?? ''
  const dateTo = searchParams.get('date_to') ?? ''
  const sortBy = searchParams.get('sort_by') ?? 'last_changed_at'
  const sortDir = searchParams.get('sort_dir') ?? 'desc'
  const page = Number(searchParams.get('page') ?? '1') || 1

  const [searchInput, setSearchInput] = useState(q)
  useEffect(() => setSearchInput(q), [q])

  useEffect(() => {
    void Promise.all([
      apiRequest<Source[]>('/api/sources').then(setSources).catch(() => {}),
      apiRequest<Category[]>('/api/categories').then(setCategories).catch(() => {}),
    ])
  }, [])

  const updateParam = useCallback(
    (updates: Record<string, string | null>) => {
      const next = new URLSearchParams(searchParams)
      for (const [k, v] of Object.entries(updates)) {
        if (!v) next.delete(k)
        else next.set(k, v)
      }
      if (!('page' in updates)) {
        next.set('page', '1')
      }
      setSearchParams(next)
    },
    [searchParams, setSearchParams]
  )

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await apiRequest<PaginatedRecords>('/api/records', {
        params: {
          q: q || undefined,
          source_id: sourceId || undefined,
          category_id: categoryId || undefined,
          is_missing: missingFilter === '' ? undefined : missingFilter,
          date_from: dateFrom ? new Date(`${dateFrom}T00:00:00Z`).toISOString() : undefined,
          date_to: dateTo ? new Date(`${dateTo}T23:59:59Z`).toISOString() : undefined,
          sort_by: sortBy,
          sort_dir: sortDir,
          page,
          page_size: 25,
        },
      })
      setData(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load records')
    } finally {
      setLoading(false)
    }
  }, [q, sourceId, categoryId, missingFilter, dateFrom, dateTo, sortBy, sortDir, page])

  useEffect(() => {
    void load()
  }, [load])

  async function handleExport(fmt: 'csv' | 'json') {
    setExporting(fmt)
    try {
      await downloadAuthenticatedFile(
        '/api/records/export',
        {
          format: fmt,
          q: q || undefined,
          source_id: sourceId || undefined,
          category_id: categoryId || undefined,
          is_missing: missingFilter === '' ? undefined : missingFilter,
          date_from: dateFrom ? new Date(`${dateFrom}T00:00:00Z`).toISOString() : undefined,
          date_to: dateTo ? new Date(`${dateTo}T23:59:59Z`).toISOString() : undefined,
        },
        `feedwatch-records.${fmt}`
      )
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Export failed')
    } finally {
      setExporting(null)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900">Collected records</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Search, filter, inspect version histories, and export normalized historical data
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={exporting !== null}
            onClick={() => void handleExport('csv')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
          >
            <Download className="h-4 w-4 text-zinc-500" strokeWidth={1.5} />
            {exporting === 'csv' ? 'Exporting...' : 'Export CSV'}
          </button>
          <button
            type="button"
            disabled={exporting !== null}
            onClick={() => void handleExport('json')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
          >
            <Download className="h-4 w-4 text-zinc-500" strokeWidth={1.5} />
            {exporting === 'json' ? 'Exporting...' : 'Export JSON'}
          </button>
        </div>
      </div>

      <search>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            updateParam({ q: searchInput.trim() || null })
          }}
          className="grid grid-cols-1 gap-3 rounded-xl border border-zinc-200 bg-white p-4 sm:grid-cols-2 lg:grid-cols-6"
        >
          <div className="sm:col-span-2">
            <label htmlFor="rec-q" className="block text-xs font-medium text-zinc-600">
              Search
            </label>
            <div className="relative mt-1">
              <Search
                className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-zinc-400"
                strokeWidth={1.5}
              />
              <input
                id="rec-q"
                type="search"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Title, summary, external ID"
                className="w-full rounded-lg border border-zinc-300 py-1.5 pr-3 pl-9 text-sm"
              />
            </div>
          </div>

          <div>
            <label htmlFor="rec-source" className="block text-xs font-medium text-zinc-600">
              Source
            </label>
            <select
              id="rec-source"
              value={sourceId}
              onChange={(e) => updateParam({ source_id: e.target.value || null })}
              className="mt-1 w-full rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-sm"
            >
              <option value="">All sources</option>
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="rec-category" className="block text-xs font-medium text-zinc-600">
              Category
            </label>
            <select
              id="rec-category"
              value={categoryId}
              onChange={(e) => updateParam({ category_id: e.target.value || null })}
              className="mt-1 w-full rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-sm"
            >
              <option value="">All categories</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.record_count})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="rec-from" className="block text-xs font-medium text-zinc-600">
              Changed from
            </label>
            <input
              id="rec-from"
              type="date"
              value={dateFrom}
              onChange={(e) => updateParam({ date_from: e.target.value || null })}
              className="mt-1 w-full rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-sm"
            />
          </div>

          <div>
            <label htmlFor="rec-to" className="block text-xs font-medium text-zinc-600">
              Changed to
            </label>
            <input
              id="rec-to"
              type="date"
              value={dateTo}
              onChange={(e) => updateParam({ date_to: e.target.value || null })}
              className="mt-1 w-full rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-sm"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 sm:col-span-2 lg:col-span-6">
            <div className="flex flex-wrap items-center gap-3">
              <select
                aria-label="Availability filter"
                value={missingFilter}
                onChange={(e) => updateParam({ is_missing: e.target.value || null })}
                className="rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-xs text-zinc-700"
              >
                <option value="">All statuses</option>
                <option value="false">Active records</option>
                <option value="true">Missing from source</option>
              </select>

              <select
                aria-label="Sort field"
                value={sortBy}
                onChange={(e) => updateParam({ sort_by: e.target.value })}
                className="rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-xs text-zinc-700"
              >
                <option value="last_changed_at">Sort by last changed</option>
                <option value="first_seen_at">Sort by first seen</option>
                <option value="published_at">Sort by published date</option>
                <option value="version_count">Sort by version count</option>
                <option value="title">Sort by title</option>
              </select>

              <select
                aria-label="Sort direction"
                value={sortDir}
                onChange={(e) => updateParam({ sort_dir: e.target.value })}
                className="rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-xs text-zinc-700"
              >
                <option value="desc">Descending</option>
                <option value="asc">Ascending</option>
              </select>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setSearchParams(new URLSearchParams())}
                className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-xs font-medium text-zinc-600 hover:bg-zinc-50"
              >
                Reset filters
              </button>
              <button
                type="submit"
                className="rounded-lg bg-teal-700 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-teal-800"
              >
                Apply search
              </button>
            </div>
          </div>
        </form>
      </search>

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {loading ? <LoadingRows rows={6} /> : null}

      {!loading && data && data.items.length === 0 ? (
        <EmptyState
          title="No matching records"
          description="Try clearing active search filters or run a collection job on a configured source."
        />
      ) : null}

      {!loading && data && data.items.length > 0 ? (
        <div className="rounded-xl border border-zinc-200 bg-white">
          <div tabIndex={0} role="region" aria-label="Collected records table" className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead className="border-b border-zinc-200 bg-zinc-50 text-xs font-medium text-zinc-500">
                <tr>
                  <th scope="col" className="px-5 py-3">Record</th>
                  <th scope="col" className="px-4 py-3">Source</th>
                  <th scope="col" className="px-4 py-3">Categories</th>
                  <th scope="col" className="px-4 py-3">Status</th>
                  <th scope="col" className="px-4 py-3 text-right">Versions</th>
                  <th scope="col" className="px-5 py-3">Last changed</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {data.items.map((rec) => (
                  <tr key={rec.id} className="hover:bg-zinc-50">
                    <td className="px-5 py-3.5">
                      <Link
                        to={`/records/${rec.id}`}
                        className="font-medium text-zinc-900 hover:text-teal-700 hover:underline"
                      >
                        {rec.title}
                      </Link>
                      <p className="mt-0.5 font-mono text-xs text-zinc-500">{rec.external_id}</p>
                    </td>
                    <td className="px-4 py-3.5 text-zinc-700">{rec.source_name}</td>
                    <td className="px-4 py-3.5 text-xs text-zinc-600">
                      {rec.categories.length > 0 ? rec.categories.join(', ') : '—'}
                    </td>
                    <td className="px-4 py-3.5">
                      <StatusBadge
                        status={rec.is_missing ? 'missing' : 'active'}
                        label={rec.is_missing ? 'Missing' : 'Active'}
                      />
                    </td>
                    <td className="px-4 py-3.5 text-right font-mono tabular-nums text-zinc-700">
                      v{rec.version_count}
                    </td>
                    <td className="px-5 py-3.5 font-mono text-xs text-zinc-500">
                      {formatDateTime(rec.last_changed_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-zinc-200 px-5 py-3 text-xs text-zinc-600">
            <span className="tabular-nums">
              Showing page {data.page} of {data.total_pages} ({data.total.toLocaleString()} total
              records)
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={data.page <= 1}
                onClick={() => updateParam({ page: String(data.page - 1) })}
                className="rounded-md border border-zinc-300 bg-white px-3 py-1.5 font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-40"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={data.page >= data.total_pages}
                onClick={() => updateParam({ page: String(data.page + 1) })}
                className="rounded-md border border-zinc-300 bg-white px-3 py-1.5 font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  )
}

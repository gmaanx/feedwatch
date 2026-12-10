import { useEffect, useId, useRef, useState } from 'react'
import { apiRequest, ApiError } from '../api/client'
import type { Category, RssFeed, Source } from '../types/api'

interface FeedModalProps {
  open: boolean
  feed: RssFeed | null
  sources: Source[]
  categories: Category[]
  onClose: () => void
  onSaved: (savedFeed: RssFeed) => void
}

export function FeedModal({
  open,
  feed,
  sources,
  categories,
  onClose,
  onSaved,
}: FeedModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const titleId = useId()

  const [name, setName] = useState('')
  const [slug, setSlug] = useState('')
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [sourceId, setSourceId] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const [itemLimit, setItemLimit] = useState(50)
  const [updatePolicy, setUpdatePolicy] = useState<
    'keep_original' | 'bump_pubdate' | 'new_entry_on_update'
  >('keep_original')
  const [filterRulesJson, setFilterRulesJson] = useState('{}')
  const [includeMissing, setIncludeMissing] = useState(false)
  const [isEnabled, setIsEnabled] = useState(true)
  const [isPrivate, setIsPrivate] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    else if (!open && dialog.open) dialog.close()
  }, [open])

  useEffect(() => {
    if (!open) return
    setError(null)
    if (feed) {
      setName(feed.name)
      setSlug(feed.slug)
      setTitle(feed.title)
      setDescription(feed.description)
      setSourceId(feed.source_id ?? '')
      setCategoryId(feed.category_id ?? '')
      setItemLimit(feed.item_limit)
      setUpdatePolicy(feed.update_policy)
      setFilterRulesJson(JSON.stringify(feed.filter_rules ?? {}, null, 2))
      setIncludeMissing(feed.include_missing)
      setIsEnabled(feed.is_enabled)
      setIsPrivate(feed.is_private)
    } else {
      setName('')
      setSlug('')
      setTitle('')
      setDescription('')
      setSourceId('')
      setCategoryId('')
      setItemLimit(50)
      setUpdatePolicy('keep_original')
      setFilterRulesJson('{}')
      setIncludeMissing(false)
      setIsEnabled(true)
      setIsPrivate(false)
    }
  }, [open, feed])

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    let filterRules: Record<string, unknown> = {}
    try {
      filterRules = JSON.parse(filterRulesJson)
    } catch (err) {
      setError(`Invalid filter rules JSON: ${(err as Error).message}`)
      return
    }

    setSaving(true)
    try {
      const payload = {
        name: name.trim(),
        slug: slug.trim() || undefined,
        title: title.trim(),
        description: description.trim(),
        source_id: sourceId || null,
        category_id: categoryId || null,
        filter_rules: filterRules,
        item_limit: Number(itemLimit),
        update_policy: updatePolicy,
        include_missing: includeMissing,
        is_enabled: isEnabled,
        is_private: isPrivate,
      }
      const saved = feed
        ? await apiRequest<RssFeed>(`/api/rss-feeds/${feed.id}`, { method: 'PUT', body: payload })
        : await apiRequest<RssFeed>('/api/rss-feeds', { method: 'POST', body: payload })
      onSaved(saved)
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : (err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault()
        if (!saving) onClose()
      }}
      className="m-auto max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-zinc-200 bg-white p-0 text-zinc-900 shadow-xl"
    >
      <form onSubmit={handleSubmit} className="divide-y divide-zinc-200">
        <div className="flex items-center justify-between px-6 py-4">
          <h1 id={titleId} className="text-base font-semibold text-zinc-900">
            {feed ? `Edit RSS feed: ${feed.name}` : 'Create custom RSS 2.0 feed'}
          </h1>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md px-2.5 py-1 text-sm text-zinc-500 hover:bg-zinc-100"
          >
            Close
          </button>
        </div>

        <div className="space-y-4 p-6">
          {error ? (
            <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
              {error}
            </div>
          ) : null}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="feed-name" className="block text-sm font-medium text-zinc-700">
                Internal name
              </label>
              <input
                id="feed-name"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
                placeholder="Critical Security Advisories"
              />
            </div>
            <div>
              <label htmlFor="feed-slug" className="block text-sm font-medium text-zinc-700">
                URL slug (optional)
              </label>
              <input
                id="feed-slug"
                disabled={Boolean(feed)}
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 px-3 py-2 font-mono text-sm disabled:bg-zinc-100"
                placeholder="critical-security"
              />
            </div>
          </div>

          <div>
            <label htmlFor="feed-title" className="block text-sm font-medium text-zinc-700">
              RSS channel title
            </label>
            <input
              id="feed-title"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
              placeholder="FeedWatch — Critical Security Notices"
            />
          </div>

          <div>
            <label htmlFor="feed-desc" className="block text-sm font-medium text-zinc-700">
              Channel description
            </label>
            <input
              id="feed-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm"
              placeholder="Automatically updated feed of monitored records"
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="feed-source" className="block text-sm font-medium text-zinc-700">
                Source scope
              </label>
              <select
                id="feed-source"
                value={sourceId}
                onChange={(e) => setSourceId(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm"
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
              <label htmlFor="feed-category" className="block text-sm font-medium text-zinc-700">
                Category scope
              </label>
              <select
                id="feed-category"
                value={categoryId}
                onChange={(e) => setCategoryId(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm"
              >
                <option value="">All categories</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name} ({c.record_count})
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="feed-limit" className="block text-sm font-medium text-zinc-700">
                Item limit
              </label>
              <input
                id="feed-limit"
                type="number"
                min={1}
                max={500}
                value={itemLimit}
                onChange={(e) => setItemLimit(Number(e.target.value))}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 px-3 py-2 font-mono text-sm tabular-nums"
              />
            </div>
            <div>
              <label htmlFor="feed-policy" className="block text-sm font-medium text-zinc-700">
                Updated record publication policy
              </label>
              <select
                id="feed-policy"
                value={updatePolicy}
                onChange={(e) => setUpdatePolicy(e.target.value as typeof updatePolicy)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm"
              >
                <option value="keep_original">Keep original pubDate &amp; GUID</option>
                <option value="bump_pubdate">Update pubDate on change (stable GUID)</option>
                <option value="new_entry_on_update">Publish updated version as new GUID</option>
              </select>
            </div>
          </div>

          <div>
            <label htmlFor="feed-filters" className="block text-sm font-medium text-zinc-700">
              Custom filter rules (JSON)
            </label>
            <textarea
              id="feed-filters"
              rows={4}
              spellCheck={false}
              value={filterRulesJson}
              onChange={(e) => setFilterRulesJson(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-zinc-50 p-2.5 font-mono text-xs"
            />
          </div>

          <div className="flex flex-wrap gap-6">
            <label className="inline-flex items-center gap-2 text-sm text-zinc-700">
              <input
                type="checkbox"
                checked={isEnabled}
                onChange={(e) => setIsEnabled(e.target.checked)}
                className="h-4 w-4 accent-teal-700"
              />
              Feed enabled
            </label>
            <label className="inline-flex items-center gap-2 text-sm text-zinc-700">
              <input
                type="checkbox"
                checked={isPrivate}
                onChange={(e) => setIsPrivate(e.target.checked)}
                className="h-4 w-4 accent-teal-700"
              />
              Private feed (require revocable token)
            </label>
            <label className="inline-flex items-center gap-2 text-sm text-zinc-700">
              <input
                type="checkbox"
                checked={includeMissing}
                onChange={(e) => setIncludeMissing(e.target.checked)}
                className="h-4 w-4 accent-teal-700"
              />
              Include missing records
            </label>
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 bg-zinc-50 px-6 py-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-zinc-300 bg-white px-4 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-100"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving}
            className="rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-teal-800 disabled:opacity-50"
          >
            {saving ? 'Saving...' : feed ? 'Save feed' : 'Create feed'}
          </button>
        </div>
      </form>
    </dialog>
  )
}

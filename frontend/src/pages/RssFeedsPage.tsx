import { Check, Copy, Edit3, Eye, KeyRound, Plus, ShieldOff, Trash2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { apiRequest, ApiError } from '../api/client'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { FeedModal } from '../components/FeedModal'
import { EmptyState, ErrorBanner, LoadingRows } from '../components/Feedback'
import { StatusBadge } from '../components/StatusBadge'
import type { Category, RssFeed, RssPreview, Source } from '../types/api'
import { formatDateTime } from '../utils/format'

export function RssFeedsPage() {
  const [feeds, setFeeds] = useState<RssFeed[]>([])
  const [sources, setSources] = useState<Source[]>([])
  const [categories, setCategories] = useState<Category[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [revealedToken, setRevealedToken] = useState<{ slug: string; token: string } | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)

  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<RssFeed | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<RssFeed | null>(null)
  const [deleting, setDeleting] = useState(false)

  const [preview, setPreview] = useState<RssPreview | null>(null)
  const [previewTab, setPreviewTab] = useState<'items' | 'xml'>('items')
  const [previewLoading, setPreviewLoading] = useState(false)

  const load = useCallback(async () => {
    setError(null)
    try {
      const [f, s, c] = await Promise.all([
        apiRequest<RssFeed[]>('/api/rss-feeds'),
        apiRequest<Source[]>('/api/sources'),
        apiRequest<Category[]>('/api/categories'),
      ])
      setFeeds(f)
      setSources(s)
      setCategories(c)
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load RSS feeds')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function handleCopyUrl(feed: RssFeed) {
    try {
      await navigator.clipboard.writeText(feed.feed_url)
      setCopiedId(feed.id)
      setTimeout(() => setCopiedId(null), 2000)
    } catch {
      setNotice(`Feed URL: ${feed.feed_url}`)
    }
  }

  async function handlePreview(feed: RssFeed) {
    setPreviewLoading(true)
    setError(null)
    try {
      const res = await apiRequest<RssPreview>(`/api/rss-feeds/${feed.id}/preview`)
      setPreview(res)
      setPreviewTab('items')
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to generate feed preview')
    } finally {
      setPreviewLoading(false)
    }
  }

  async function handleToggleEnabled(feed: RssFeed) {
    try {
      await apiRequest(`/api/rss-feeds/${feed.id}`, {
        method: 'PUT',
        body: { is_enabled: !feed.is_enabled },
      })
      setNotice(`Feed "${feed.name}" ${feed.is_enabled ? 'disabled' : 'enabled'}`)
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to toggle feed')
    }
  }

  async function handleRotateToken(feed: RssFeed) {
    try {
      const updated = await apiRequest<RssFeed>(`/api/rss-feeds/${feed.id}/rotate-token`, {
        method: 'POST',
      })
      if (updated.plaintext_token) {
        setRevealedToken({ slug: updated.slug, token: updated.plaintext_token })
      }
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to rotate feed token')
    }
  }

  async function handleRevokeToken(feed: RssFeed) {
    try {
      await apiRequest(`/api/rss-feeds/${feed.id}/revoke-token`, { method: 'POST' })
      setNotice(`Revoked active access token for "${feed.name}"`)
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to revoke feed token')
    }
  }

  async function handleDelete() {
    if (!deleteTarget) return
    setDeleting(true)
    try {
      await apiRequest(`/api/rss-feeds/${deleteTarget.id}`, { method: 'DELETE' })
      setNotice(`Deleted RSS feed "${deleteTarget.name}"`)
      setDeleteTarget(null)
      if (preview?.feed_id === deleteTarget.id) setPreview(null)
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to delete feed')
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900">RSS 2.0 feeds</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Create filtered RSS endpoints with stable GUIDs, conditional ETag caching, and revocable private tokens
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setEditing(null)
            setModalOpen(true)
          }}
          className="inline-flex items-center gap-2 rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800"
        >
          <Plus className="h-4 w-4" strokeWidth={1.5} />
          Create RSS feed
        </button>
      </div>

      {revealedToken ? (
        <div role="status" className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
          <p className="font-medium">
            Private feed access token for <span className="font-mono">{revealedToken.slug}</span>{' '}
            (shown once)
          </p>
          <p className="mt-1.5 break-all rounded-md border border-amber-200 bg-white p-2 font-mono text-xs text-zinc-900">
            {revealedToken.token}
          </p>
          <p className="mt-1.5 text-xs text-amber-900">
            Authenticate via <code className="font-mono">Authorization: Bearer &lt;token&gt;</code>{' '}
            or <code className="font-mono">?token=&lt;token&gt;</code>. Copy now; only a SHA-256 hash is stored.
          </p>
          <button
            type="button"
            onClick={() => setRevealedToken(null)}
            className="mt-2 rounded-md border border-amber-400 bg-white px-3 py-1 text-xs font-medium text-amber-900"
          >
            Dismiss
          </button>
        </div>
      ) : null}

      {notice ? (
        <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
          {notice}
        </div>
      ) : null}
      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {loading ? <LoadingRows rows={4} /> : null}

      {!loading && feeds.length === 0 ? (
        <EmptyState
          title="No RSS feeds configured"
          description="Create an all-records feed or filter by source, category, and custom matching rules."
          action={
            <button
              type="button"
              onClick={() => {
                setEditing(null)
                setModalOpen(true)
              }}
              className="rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800"
            >
              Create first feed
            </button>
          }
        />
      ) : null}

      {!loading && feeds.length > 0 ? (
        <div className="space-y-4">
          {feeds.map((feed) => (
            <div
              key={feed.id}
              className="rounded-xl border border-zinc-200 bg-white p-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-3">
                    <h2 className="text-base font-semibold text-zinc-900">{feed.name}</h2>
                    <StatusBadge
                      status={feed.is_enabled ? 'enabled' : 'disabled'}
                      label={feed.is_enabled ? 'Enabled' : 'Disabled'}
                    />
                    {feed.is_private ? (
                      <span className="rounded border border-zinc-300 bg-zinc-50 px-2 py-0.5 font-mono text-xs text-zinc-700">
                        Private ({feed.access_token_prefix ?? 'revoked'})
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-1 text-sm text-zinc-600">{feed.title}</p>
                  <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-xs text-zinc-500">
                    <span>Source: {feed.source_name ?? 'All'}</span>
                    <span>Category: {feed.category_name ?? 'All'}</span>
                    <span>Limit: {feed.item_limit}</span>
                    <span>Policy: {feed.update_policy}</span>
                    <span>Last built: {formatDateTime(feed.last_built_at)}</span>
                  </div>
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <code className="rounded-md border border-zinc-200 bg-zinc-50 px-2.5 py-1 font-mono text-xs text-zinc-800">
                      {feed.feed_url}
                    </code>
                    <button
                      type="button"
                      onClick={() => void handleCopyUrl(feed)}
                      className="inline-flex items-center gap-1 rounded-md border border-zinc-300 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
                    >
                      {copiedId === feed.id ? (
                        <>
                          <Check className="h-3.5 w-3.5 text-emerald-600" strokeWidth={1.5} />
                          Copied
                        </>
                      ) : (
                        <>
                          <Copy className="h-3.5 w-3.5 text-zinc-500" strokeWidth={1.5} />
                          Copy URL
                        </>
                      )}
                    </button>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    disabled={previewLoading}
                    onClick={() => void handlePreview(feed)}
                    className="inline-flex items-center gap-1 rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100"
                  >
                    <Eye className="h-3.5 w-3.5" strokeWidth={1.5} />
                    Preview &amp; validate
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleToggleEnabled(feed)}
                    className="rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100"
                  >
                    {feed.is_enabled ? 'Disable' : 'Enable'}
                  </button>
                  {feed.is_private ? (
                    <>
                      <button
                        type="button"
                        onClick={() => void handleRotateToken(feed)}
                        title="Generate / rotate private feed token"
                        className="rounded-md border border-zinc-300 bg-white p-1.5 text-zinc-600 hover:bg-zinc-100"
                      >
                        <KeyRound className="h-3.5 w-3.5" strokeWidth={1.5} />
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleRevokeToken(feed)}
                        title="Revoke active token"
                        className="rounded-md border border-zinc-300 bg-white p-1.5 text-zinc-600 hover:bg-zinc-100"
                      >
                        <ShieldOff className="h-3.5 w-3.5" strokeWidth={1.5} />
                      </button>
                    </>
                  ) : null}
                  <button
                    type="button"
                    onClick={() => {
                      setEditing(feed)
                      setModalOpen(true)
                    }}
                    aria-label={`Edit ${feed.name}`}
                    className="rounded-md border border-zinc-300 bg-white p-1.5 text-zinc-600 hover:bg-zinc-100"
                  >
                    <Edit3 className="h-3.5 w-3.5" strokeWidth={1.5} />
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeleteTarget(feed)}
                    aria-label={`Delete ${feed.name}`}
                    className="rounded-md border border-zinc-300 bg-white p-1.5 text-red-600 hover:bg-red-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {preview ? (
        <section className="rounded-xl border border-zinc-200 bg-white p-5">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200 pb-4">
            <div>
              <div className="flex items-center gap-3">
                <h2 className="text-sm font-semibold text-zinc-900">
                  Feed preview: <span className="font-mono">{preview.slug}.xml</span>
                </h2>
                <StatusBadge
                  status={preview.validation.valid ? 'valid' : 'failed'}
                  label={preview.validation.valid ? 'RSS 2.0 XML valid' : 'Validation errors'}
                />
              </div>
              <p className="mt-1 font-mono text-xs text-zinc-500">
                {preview.item_count} item(s) · ETag: {preview.etag} · Last-Modified:{' '}
                {formatDateTime(preview.last_modified)}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setPreviewTab('items')}
                className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                  previewTab === 'items'
                    ? 'bg-zinc-900 text-white'
                    : 'border border-zinc-300 bg-white text-zinc-700'
                }`}
              >
                Parsed items ({preview.items.length})
              </button>
              <button
                type="button"
                onClick={() => setPreviewTab('xml')}
                className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                  previewTab === 'xml'
                    ? 'bg-zinc-900 text-white'
                    : 'border border-zinc-300 bg-white text-zinc-700'
                }`}
              >
                Raw XML
              </button>
            </div>
          </div>

          {preview.validation.errors.length > 0 ? (
            <div className="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-800">
              {preview.validation.errors.join('; ')}
            </div>
          ) : null}

          {previewTab === 'items' ? (
            <ul className="mt-4 divide-y divide-zinc-100">
              {preview.items.length === 0 ? (
                <li className="py-6 text-center text-sm text-zinc-500">
                  Feed currently contains zero matching items
                </li>
              ) : (
                preview.items.map((item) => (
                  <li key={item.guid} className="py-3">
                    <p className="text-sm font-medium text-zinc-900">{item.title}</p>
                    {item.summary ? (
                      <p className="mt-0.5 text-xs text-zinc-600">{item.summary}</p>
                    ) : null}
                    <p className="mt-1 font-mono text-[11px] text-zinc-500">
                      GUID: {item.guid} · Published: {formatDateTime(item.pub_date)}
                    </p>
                  </li>
                ))
              )}
            </ul>
          ) : (
            <pre className="mt-4 max-h-[480px] overflow-auto rounded-lg border border-zinc-200 bg-zinc-50 p-4 font-mono text-xs text-zinc-800">
              {preview.raw_xml}
            </pre>
          )}
        </section>
      ) : null}

      <FeedModal
        open={modalOpen}
        feed={editing}
        sources={sources}
        categories={categories}
        onClose={() => setModalOpen(false)}
        onSaved={(saved) => {
          setModalOpen(false)
          if (saved.plaintext_token) {
            setRevealedToken({ slug: saved.slug, token: saved.plaintext_token })
          }
          setNotice(editing ? `Updated RSS feed "${saved.name}"` : `Created RSS feed "${saved.name}"`)
          void load()
        }}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete RSS feed"
        description={`Delete RSS feed "${deleteTarget?.name ?? ''}"? Subscribers requesting /rss/${deleteTarget?.slug ?? ''}.xml will receive HTTP 404.`}
        confirmLabel="Delete feed"
        destructive
        busy={deleting}
        onConfirm={() => void handleDelete()}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  )
}

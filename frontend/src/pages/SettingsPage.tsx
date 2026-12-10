import { useCallback, useEffect, useState } from 'react'
import { apiRequest, ApiError } from '../api/client'
import { ErrorBanner, LoadingRows } from '../components/Feedback'
import { StatusBadge } from '../components/StatusBadge'
import type { SystemSettings } from '../types/api'

interface ReadyStatus {
  status: string
  database: { connected: boolean; error: string | null }
  scheduler: { healthy: boolean; active_worker_count: number }
  timestamp: string
}

export function SettingsPage() {
  const [settings, setSettings] = useState<SystemSettings | null>(null)
  const [ready, setReady] = useState<ReadyStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const [maxRunDays, setMaxRunDays] = useState(90)
  const [maxErrorDays, setMaxErrorDays] = useState(90)
  const [maxQuarantineDays, setMaxQuarantineDays] = useState(30)
  const [maxVersions, setMaxVersions] = useState(50)

  const [webhookUrl, setWebhookUrl] = useState('')
  const [webhookSecret, setWebhookSecret] = useState('')
  const [minSeverity, setMinSeverity] = useState<'info' | 'warning' | 'error' | 'critical'>('error')

  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [savingSection, setSavingSection] = useState<string | null>(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const [s, r] = await Promise.all([
        apiRequest<SystemSettings>('/api/settings'),
        apiRequest<ReadyStatus>('/readyz', { auth: false }),
      ])
      setSettings(s)
      setReady(r)
      setMaxRunDays(s.retention.max_run_days)
      setMaxErrorDays(s.retention.max_error_days)
      setMaxQuarantineDays(s.retention.max_quarantine_days)
      setMaxVersions(s.retention.max_versions_per_record)
      setWebhookUrl(s.alerting.webhook_url)
      setMinSeverity(s.alerting.min_severity)
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load settings')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function saveRetention(e: React.FormEvent) {
    e.preventDefault()
    setSavingSection('retention')
    setError(null)
    setNotice(null)
    try {
      await apiRequest('/api/settings/retention', {
        method: 'PUT',
        body: {
          max_run_days: maxRunDays,
          max_error_days: maxErrorDays,
          max_quarantine_days: maxQuarantineDays,
          max_versions_per_record: maxVersions,
        },
      })
      setNotice('Retention policy saved')
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to save retention policy')
    } finally {
      setSavingSection(null)
    }
  }

  async function runRetentionCleanup() {
    setSavingSection('cleanup')
    setError(null)
    setNotice(null)
    try {
      const res = await apiRequest<Record<string, number>>('/api/settings/retention/run', {
        method: 'POST',
      })
      setNotice(
        `Retention cleanup completed: ${res.runs_deleted} runs, ${res.errors_deleted} errors, ${res.quarantined_deleted} quarantined, ${res.versions_deleted} excess versions pruned`
      )
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Retention cleanup failed')
    } finally {
      setSavingSection(null)
    }
  }

  async function saveAlerting(e: React.FormEvent) {
    e.preventDefault()
    setSavingSection('alerting')
    setError(null)
    setNotice(null)
    try {
      await apiRequest('/api/settings/alerting', {
        method: 'PUT',
        body: {
          webhook_url: webhookUrl,
          webhook_secret: webhookSecret ? webhookSecret : null,
          min_severity: minSeverity,
        },
      })
      setWebhookSecret('')
      setNotice('Alert webhook settings saved')
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to save alert settings')
    } finally {
      setSavingSection(null)
    }
  }

  async function handlePasswordChange(e: React.FormEvent) {
    e.preventDefault()
    setSavingSection('password')
    setError(null)
    setNotice(null)
    try {
      await apiRequest('/api/auth/change-password', {
        method: 'POST',
        body: { current_password: currentPassword, new_password: newPassword },
      })
      setCurrentPassword('')
      setNewPassword('')
      setNotice('Administrator password updated')
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to update password')
    } finally {
      setSavingSection(null)
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-zinc-900">System settings</h1>
        <p className="mt-1 text-sm text-zinc-500">
          Manage historical retention policies, alert webhooks, credentials, and service health
        </p>
      </div>

      {notice ? (
        <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
          {notice}
        </div>
      ) : null}
      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {loading ? <LoadingRows rows={5} /> : null}

      {settings && ready ? (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <section className="rounded-xl border border-zinc-200 bg-white p-6">
            <h2 className="text-sm font-semibold text-zinc-900">Service health &amp; runtime</h2>
            <dl className="mt-4 space-y-3 text-sm">
              <div className="flex items-center justify-between">
                <dt className="text-zinc-500">PostgreSQL connectivity</dt>
                <dd>
                  <StatusBadge
                    status={ready.database.connected ? 'healthy' : 'failed'}
                    label={ready.database.connected ? 'Connected' : 'Disconnected'}
                  />
                </dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-zinc-500">Scheduler heartbeat</dt>
                <dd>
                  <StatusBadge
                    status={ready.scheduler.healthy ? 'healthy' : 'warning'}
                    label={`${ready.scheduler.active_worker_count} active`}
                  />
                </dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-zinc-500">Environment</dt>
                <dd className="font-mono text-xs text-zinc-800">{settings.app_env}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-zinc-500">Public base URL</dt>
                <dd className="font-mono text-xs text-zinc-800">{settings.app_base_url}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-zinc-500">Local fixture SSRF override</dt>
                <dd className="font-mono text-xs text-zinc-800">
                  {settings.allow_local_fixture_hosts ? 'Enabled (test mode)' : 'Disabled (strict)'}
                </dd>
              </div>
            </dl>
          </section>

          <form
            onSubmit={saveRetention}
            className="rounded-xl border border-zinc-200 bg-white p-6 space-y-4"
          >
            <h2 className="text-sm font-semibold text-zinc-900">Historical retention policy</h2>
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label htmlFor="ret-runs" className="block text-xs font-medium text-zinc-600">
                  Collection runs (days)
                </label>
                <input
                  id="ret-runs"
                  type="number"
                  min={1}
                  value={maxRunDays}
                  onChange={(e) => setMaxRunDays(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-zinc-300 px-3 py-1.5 font-mono text-sm tabular-nums"
                />
              </div>
              <div>
                <label htmlFor="ret-errs" className="block text-xs font-medium text-zinc-600">
                  Error logs (days)
                </label>
                <input
                  id="ret-errs"
                  type="number"
                  min={1}
                  value={maxErrorDays}
                  onChange={(e) => setMaxErrorDays(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-zinc-300 px-3 py-1.5 font-mono text-sm tabular-nums"
                />
              </div>
              <div>
                <label htmlFor="ret-quar" className="block text-xs font-medium text-zinc-600">
                  Quarantine rows (days)
                </label>
                <input
                  id="ret-quar"
                  type="number"
                  min={1}
                  value={maxQuarantineDays}
                  onChange={(e) => setMaxQuarantineDays(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-zinc-300 px-3 py-1.5 font-mono text-sm tabular-nums"
                />
              </div>
              <div>
                <label htmlFor="ret-vers" className="block text-xs font-medium text-zinc-600">
                  Max versions per record
                </label>
                <input
                  id="ret-vers"
                  type="number"
                  min={1}
                  value={maxVersions}
                  onChange={(e) => setMaxVersions(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-zinc-300 px-3 py-1.5 font-mono text-sm tabular-nums"
                />
              </div>
            </div>
            <div className="flex items-center justify-between pt-2">
              <button
                type="button"
                disabled={savingSection !== null}
                onClick={() => void runRetentionCleanup()}
                className="rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
              >
                {savingSection === 'cleanup' ? 'Pruning...' : 'Run cleanup now'}
              </button>
              <button
                type="submit"
                disabled={savingSection !== null}
                className="rounded-lg bg-teal-700 px-4 py-2 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-50"
              >
                {savingSection === 'retention' ? 'Saving...' : 'Save policy'}
              </button>
            </div>
          </form>

          <form
            onSubmit={saveAlerting}
            className="rounded-xl border border-zinc-200 bg-white p-6 space-y-4"
          >
            <h2 className="text-sm font-semibold text-zinc-900">Alert webhook hook</h2>
            <div>
              <label htmlFor="alert-url" className="block text-xs font-medium text-zinc-600">
                Webhook URL (HTTPS)
              </label>
              <input
                id="alert-url"
                type="url"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                value={webhookUrl}
                onChange={(e) => setWebhookUrl(e.target.value)}
                placeholder="https://hooks.example.com/feedwatch"
                className="mt-1 w-full rounded-lg border border-zinc-300 px-3 py-1.5 font-mono text-sm"
              />
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="alert-secret" className="block text-xs font-medium text-zinc-600">
                  HMAC signing secret {settings.alerting.has_webhook_secret ? '(configured)' : ''}
                </label>
                <input
                  id="alert-secret"
                  type="password"
                  value={webhookSecret}
                  onChange={(e) => setWebhookSecret(e.target.value)}
                  placeholder="Leave blank to keep existing"
                  className="mt-1 w-full rounded-lg border border-zinc-300 px-3 py-1.5 text-sm"
                />
              </div>
              <div>
                <label htmlFor="alert-sev" className="block text-xs font-medium text-zinc-600">
                  Minimum severity
                </label>
                <select
                  id="alert-sev"
                  value={minSeverity}
                  onChange={(e) => setMinSeverity(e.target.value as typeof minSeverity)}
                  className="mt-1 w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm"
                >
                  <option value="warning">Warning and above</option>
                  <option value="error">Error and above</option>
                  <option value="critical">Critical only</option>
                </select>
              </div>
            </div>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={savingSection !== null}
                className="rounded-lg bg-teal-700 px-4 py-2 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-50"
              >
                {savingSection === 'alerting' ? 'Saving...' : 'Save webhook'}
              </button>
            </div>
          </form>

          <form
            onSubmit={handlePasswordChange}
            className="rounded-xl border border-zinc-200 bg-white p-6 space-y-4"
          >
            <h2 className="text-sm font-semibold text-zinc-900">Administrator password</h2>
            <div>
              <label htmlFor="pw-curr" className="block text-xs font-medium text-zinc-600">
                Current password
              </label>
              <input
                id="pw-curr"
                type="password"
                required
                autoComplete="current-password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                className="mt-1 w-full rounded-lg border border-zinc-300 px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label htmlFor="pw-new" className="block text-xs font-medium text-zinc-600">
                New password (minimum 10 characters)
              </label>
              <input
                id="pw-new"
                type="password"
                required
                minLength={10}
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="mt-1 w-full rounded-lg border border-zinc-300 px-3 py-1.5 text-sm"
              />
            </div>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={savingSection !== null}
                className="rounded-lg bg-teal-700 px-4 py-2 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-50"
              >
                {savingSection === 'password' ? 'Updating...' : 'Update password'}
              </button>
            </div>
          </form>
        </div>
      ) : null}
    </div>
  )
}

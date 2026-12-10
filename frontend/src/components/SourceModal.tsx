import { useEffect, useId, useRef, useState } from 'react'
import { apiRequest, ApiError } from '../api/client'
import type { AssessResponse, Source, TestExtractionResponse } from '../types/api'
import { StatusBadge } from './StatusBadge'

interface SourceModalProps {
  open: boolean
  source: Source | null
  onClose: () => void
  onSaved: () => void
}

const DEFAULT_FIELD_MAPPINGS = JSON.stringify(
  {
    id: { source: 'id', type: 'string', required: true },
    title: { source: 'title', type: 'string', required: true },
    url: { source: 'url', type: 'url' },
    summary: { source: 'summary', type: 'string' },
    category: { source: 'category', type: 'string' },
    published_at: { source: 'published_at', type: 'datetime' },
  },
  null,
  2
)

export function SourceModal({ open, source, onClose, onSaved }: SourceModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const titleId = useId()

  const [name, setName] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [description, setDescription] = useState('')
  const [method, setMethod] = useState<'api_json' | 'html_static' | 'playwright_dynamic'>('api_json')
  const [scheduleType, setScheduleType] = useState<'interval' | 'cron'>('interval')
  const [intervalSeconds, setIntervalSeconds] = useState(3600)
  const [cronExpression, setCronExpression] = useState('0 * * * *')
  const [timeoutSeconds, setTimeoutSeconds] = useState(30)
  const [maxRetries, setMaxRetries] = useState(3)
  const [rateLimitRps, setRateLimitRps] = useState(2.0)
  const [missingThreshold, setMissingThreshold] = useState(2)
  const [respectRobots, setRespectRobots] = useState(true)
  const [isEnabled, setIsEnabled] = useState(true)
  const [defaultCategories, setDefaultCategories] = useState('')
  const [volatileFields, setVolatileFields] = useState('scraped_at, fetched_at')

  const [adapterConfigJson, setAdapterConfigJson] = useState('{\n  "items_path": "items"\n}')
  const [fieldMappingsJson, setFieldMappingsJson] = useState(DEFAULT_FIELD_MAPPINGS)
  const [identityConfigJson, setIdentityConfigJson] = useState(
    '{\n  "strategy": "field",\n  "field": "id"\n}'
  )
  const [paginationConfigJson, setPaginationConfigJson] = useState('{\n  "mode": "none"\n}')
  const [detailConfigJson, setDetailConfigJson] = useState('{\n  "enabled": false\n}')
  const [filterConfigJson, setFilterConfigJson] = useState('{}')
  const [categoryRulesJson, setCategoryRulesJson] = useState('[]')

  const [saving, setSaving] = useState(false)
  const [assessing, setAssessing] = useState(false)
  const [testing, setTesting] = useState(false)
  const [validating, setValidating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [validationResult, setValidationResult] = useState<{
    valid: boolean
    errors: string[]
    warnings: string[]
  } | null>(null)
  const [assessment, setAssessment] = useState<AssessResponse | null>(null)
  const [testResult, setTestResult] = useState<TestExtractionResponse | null>(null)

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (open && !dialog.open) {
      dialog.showModal()
    } else if (!open && dialog.open) {
      dialog.close()
    }
  }, [open])

  useEffect(() => {
    if (!open) return
    setError(null)
    setAssessment(null)
    setTestResult(null)
    setValidationResult(null)

    if (source) {
      const cfg = source.active_config
      setName(source.name)
      setBaseUrl(source.base_url)
      setDescription(source.description)
      setMethod(source.extraction_method)
      setScheduleType(source.schedule_type)
      setIntervalSeconds(source.interval_seconds)
      setCronExpression(source.cron_expression ?? '0 * * * *')
      setTimeoutSeconds(source.timeout_seconds)
      setMaxRetries(source.max_retries)
      setRateLimitRps(source.rate_limit_rps)
      setMissingThreshold(source.missing_threshold_runs)
      setRespectRobots(source.respect_robots_txt)
      setIsEnabled(source.is_enabled)
      setDefaultCategories(source.default_categories.join(', '))
      setVolatileFields((cfg?.volatile_fields ?? []).join(', '))
      setAdapterConfigJson(JSON.stringify(cfg?.adapter_config ?? {}, null, 2))
      setFieldMappingsJson(JSON.stringify(cfg?.field_mappings ?? {}, null, 2))
      setIdentityConfigJson(
        JSON.stringify(cfg?.identity_config ?? { strategy: 'field', field: 'id' }, null, 2)
      )
      setPaginationConfigJson(JSON.stringify(cfg?.pagination_config ?? { mode: 'none' }, null, 2))
      setDetailConfigJson(JSON.stringify(cfg?.detail_config ?? { enabled: false }, null, 2))
      setFilterConfigJson(JSON.stringify(cfg?.filter_config ?? {}, null, 2))
      setCategoryRulesJson(JSON.stringify(cfg?.category_rules ?? [], null, 2))
    } else {
      setName('')
      setBaseUrl('')
      setDescription('')
      setMethod('api_json')
      setScheduleType('interval')
      setIntervalSeconds(3600)
      setCronExpression('0 * * * *')
      setTimeoutSeconds(30)
      setMaxRetries(3)
      setRateLimitRps(2.0)
      setMissingThreshold(2)
      setRespectRobots(true)
      setIsEnabled(true)
      setDefaultCategories('')
      setVolatileFields('scraped_at, fetched_at')
      setAdapterConfigJson('{\n  "items_path": "items"\n}')
      setFieldMappingsJson(DEFAULT_FIELD_MAPPINGS)
      setIdentityConfigJson('{\n  "strategy": "field",\n  "field": "id"\n}')
      setPaginationConfigJson('{\n  "mode": "none"\n}')
      setDetailConfigJson('{\n  "enabled": false\n}')
      setFilterConfigJson('{}')
      setCategoryRulesJson('[]')
    }
  }, [open, source])

  function buildPayload() {
    const parseJson = (raw: string, label: string) => {
      try {
        return JSON.parse(raw)
      } catch (e) {
        throw new Error(`Invalid JSON in ${label}: ${(e as Error).message}`)
      }
    }

    return {
      name: name.trim(),
      base_url: baseUrl.trim(),
      description: description.trim(),
      extraction_method: method,
      is_enabled: isEnabled,
      is_paused: source?.is_paused ?? false,
      schedule_type: scheduleType,
      interval_seconds: Number(intervalSeconds),
      cron_expression: scheduleType === 'cron' ? cronExpression.trim() : null,
      timeout_seconds: Number(timeoutSeconds),
      max_retries: Number(maxRetries),
      rate_limit_rps: Number(rateLimitRps),
      missing_threshold_runs: Number(missingThreshold),
      respect_robots_txt: respectRobots,
      default_categories: defaultCategories
        .split(',')
        .map((c) => c.trim())
        .filter(Boolean),
      config: {
        adapter_config: parseJson(adapterConfigJson, 'Adapter config'),
        field_mappings: parseJson(fieldMappingsJson, 'Field mappings'),
        identity_config: parseJson(identityConfigJson, 'Identity config'),
        pagination_config: parseJson(paginationConfigJson, 'Pagination config'),
        detail_config: parseJson(detailConfigJson, 'Detail config'),
        filter_config: parseJson(filterConfigJson, 'Filter config'),
        category_rules: parseJson(categoryRulesJson, 'Category rules'),
        volatile_fields: volatileFields
          .split(',')
          .map((v) => v.trim())
          .filter(Boolean),
        notes: '',
      },
    }
  }

  async function handleAssess() {
    if (!baseUrl.trim()) {
      setError('Enter a target URL before running capability assessment')
      return
    }
    setError(null)
    setAssessing(true)
    try {
      const res = await apiRequest<AssessResponse>('/api/sources/assess', {
        method: 'POST',
        body: { url: baseUrl.trim(), respect_robots_txt: respectRobots },
      })
      setAssessment(res)
      if (
        res.recommended_method === 'api_json' ||
        res.recommended_method === 'html_static' ||
        res.recommended_method === 'playwright_dynamic'
      ) {
        setMethod(res.recommended_method)
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : (e as Error).message)
    } finally {
      setAssessing(false)
    }
  }

  async function handleValidate() {
    setError(null)
    setValidating(true)
    try {
      const payload = buildPayload()
      const res = await apiRequest<{ valid: boolean; errors: string[]; warnings: string[] }>(
        '/api/sources/validate',
        { method: 'POST', body: payload }
      )
      setValidationResult(res)
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : (e as Error).message)
    } finally {
      setValidating(false)
    }
  }

  async function handleTestExtract() {
    setError(null)
    setTesting(true)
    try {
      const payload = buildPayload()
      const res = await apiRequest<TestExtractionResponse>('/api/sources/test-extract', {
        method: 'POST',
        body: {
          base_url: payload.base_url,
          extraction_method: payload.extraction_method,
          timeout_seconds: payload.timeout_seconds,
          rate_limit_rps: payload.rate_limit_rps,
          respect_robots_txt: payload.respect_robots_txt,
          default_categories: payload.default_categories,
          config: payload.config,
          preview_limit: 5,
        },
      })
      setTestResult(res)
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : (e as Error).message)
    } finally {
      setTesting(false)
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setSaving(true)
    try {
      const payload = buildPayload()
      if (source) {
        await apiRequest(`/api/sources/${source.id}`, { method: 'PUT', body: payload })
      } else {
        await apiRequest('/api/sources', { method: 'POST', body: payload })
      }
      onSaved()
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
      className="m-auto max-h-[92vh] w-full max-w-4xl overflow-y-auto rounded-xl border border-zinc-200 bg-white p-0 text-zinc-900 shadow-xl"
    >
      <form onSubmit={handleSubmit} className="divide-y divide-zinc-200">
        <div className="flex items-center justify-between px-6 py-4">
          <h1 id={titleId} className="text-base font-semibold text-zinc-900">
            {source ? `Edit source: ${source.name}` : 'Configure monitored source'}
          </h1>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md px-2.5 py-1 text-sm text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900"
          >
            Close
          </button>
        </div>

        <div className="space-y-6 p-6">
          {error ? (
            <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
              {error}
            </div>
          ) : null}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="src-name" className="block text-sm font-medium text-zinc-700">
                Source name
              </label>
              <input
                id="src-name"
                name="name"
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900"
                placeholder="Federal Register API"
              />
            </div>

            <div>
              <label htmlFor="src-method" className="block text-sm font-medium text-zinc-700">
                Extraction strategy (HTTP-first)
              </label>
              <select
                id="src-method"
                name="extraction_method"
                value={method}
                onChange={(e) => setMethod(e.target.value as typeof method)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900"
              >
                <option value="api_json">API / JSON / AJAX endpoint (Priority 1–2)</option>
                <option value="html_static">Server-rendered HTML table or list (Priority 3)</option>
                <option value="playwright_dynamic">Playwright dynamic JS browser (Priority 4)</option>
              </select>
            </div>
          </div>

          <div>
            <label htmlFor="src-url" className="block text-sm font-medium text-zinc-700">
              Target URL
            </label>
            <div className="mt-1.5 flex flex-col gap-2 sm:flex-row">
              <input
                id="src-url"
                name="base_url"
                type="url"
                required
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                className="flex-1 rounded-lg border border-zinc-300 bg-white px-3 py-2 font-mono text-sm text-zinc-900"
                placeholder="https://example.org/api/listings"
              />
              <button
                type="button"
                disabled={assessing}
                onClick={() => void handleAssess()}
                className="rounded-lg border border-zinc-300 bg-white px-4 py-2 text-sm font-medium text-zinc-700 transition-colors hover:bg-zinc-50 disabled:opacity-50"
              >
                {assessing ? 'Assessing...' : 'Assess capability'}
              </button>
            </div>
          </div>

          {assessment ? (
            <div className="rounded-lg border border-zinc-200 bg-zinc-50 p-4 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <StatusBadge
                  status={assessment.reachable ? 'healthy' : 'failed'}
                  label={assessment.reachable ? 'Reachable' : 'Blocked or unreachable'}
                />
                <span className="font-mono text-xs text-zinc-500">
                  HTTP {assessment.http_status ?? '—'} · robots.txt:{' '}
                  {assessment.robots_allowed === null
                    ? 'unknown'
                    : assessment.robots_allowed
                      ? 'allowed'
                      : 'disallowed'}
                </span>
              </div>
              {assessment.recommended_method ? (
                <p className="mt-2 text-zinc-700">
                  Recommended strategy:{' '}
                  <span className="font-mono font-medium text-teal-800">
                    {assessment.recommended_method}
                  </span>
                </p>
              ) : null}
              {assessment.block_reason ? (
                <p className="mt-2 text-red-700">Reason: {assessment.block_reason}</p>
              ) : null}
              {assessment.suggested_alternatives.length > 0 ? (
                <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-zinc-600">
                  {assessment.suggested_alternatives.map((alt, i) => (
                    <li key={i}>{alt}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label htmlFor="src-sched-type" className="block text-sm font-medium text-zinc-700">
                Schedule type
              </label>
              <select
                id="src-sched-type"
                value={scheduleType}
                onChange={(e) => setScheduleType(e.target.value as 'interval' | 'cron')}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900"
              >
                <option value="interval">Fixed interval</option>
                <option value="cron">Cron expression (UTC)</option>
              </select>
            </div>

            {scheduleType === 'interval' ? (
              <div>
                <label htmlFor="src-interval" className="block text-sm font-medium text-zinc-700">
                  Interval (seconds)
                </label>
                <input
                  id="src-interval"
                  type="number"
                  min={30}
                  value={intervalSeconds}
                  onChange={(e) => setIntervalSeconds(Number(e.target.value))}
                  className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 font-mono text-sm tabular-nums"
                />
              </div>
            ) : (
              <div>
                <label htmlFor="src-cron" className="block text-sm font-medium text-zinc-700">
                  Cron expression
                </label>
                <input
                  id="src-cron"
                  type="text"
                  value={cronExpression}
                  onChange={(e) => setCronExpression(e.target.value)}
                  className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 font-mono text-sm"
                  placeholder="*/15 * * * *"
                />
              </div>
            )}

            <div>
              <label htmlFor="src-rps" className="block text-sm font-medium text-zinc-700">
                Rate limit (req/sec)
              </label>
              <input
                id="src-rps"
                type="number"
                step="0.5"
                min={0.1}
                max={50}
                value={rateLimitRps}
                onChange={(e) => setRateLimitRps(Number(e.target.value))}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 font-mono text-sm tabular-nums"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label htmlFor="src-timeout" className="block text-sm font-medium text-zinc-700">
                Timeout (seconds)
              </label>
              <input
                id="src-timeout"
                type="number"
                min={3}
                max={300}
                value={timeoutSeconds}
                onChange={(e) => setTimeoutSeconds(Number(e.target.value))}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 font-mono text-sm tabular-nums"
              />
            </div>
            <div>
              <label htmlFor="src-retries" className="block text-sm font-medium text-zinc-700">
                Max retries
              </label>
              <input
                id="src-retries"
                type="number"
                min={0}
                max={10}
                value={maxRetries}
                onChange={(e) => setMaxRetries(Number(e.target.value))}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 font-mono text-sm tabular-nums"
              />
            </div>
            <div>
              <label htmlFor="src-missing" className="block text-sm font-medium text-zinc-700">
                Missing threshold (runs)
              </label>
              <input
                id="src-missing"
                type="number"
                min={1}
                max={20}
                value={missingThreshold}
                onChange={(e) => setMissingThreshold(Number(e.target.value))}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 font-mono text-sm tabular-nums"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="src-cats" className="block text-sm font-medium text-zinc-700">
                Default categories (comma separated)
              </label>
              <input
                id="src-cats"
                type="text"
                value={defaultCategories}
                onChange={(e) => setDefaultCategories(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm"
                placeholder="Security, Advisories"
              />
            </div>
            <div>
              <label htmlFor="src-volatile" className="block text-sm font-medium text-zinc-700">
                Volatile fields excluded from hash
              </label>
              <input
                id="src-volatile"
                type="text"
                value={volatileFields}
                onChange={(e) => setVolatileFields(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 font-mono text-sm"
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-6">
            <label className="inline-flex items-center gap-2 text-sm text-zinc-700">
              <input
                type="checkbox"
                checked={isEnabled}
                onChange={(e) => setIsEnabled(e.target.checked)}
                className="h-4 w-4 accent-teal-700"
              />
              Enable scheduled collection
            </label>
            <label className="inline-flex items-center gap-2 text-sm text-zinc-700">
              <input
                type="checkbox"
                checked={respectRobots}
                onChange={(e) => setRespectRobots(e.target.checked)}
                className="h-4 w-4 accent-teal-700"
              />
              Respect robots.txt
            </label>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div>
              <label htmlFor="cfg-adapter" className="block text-sm font-medium text-zinc-700">
                Adapter config (JSON)
              </label>
              <textarea
                id="cfg-adapter"
                rows={4}
                spellCheck={false}
                value={adapterConfigJson}
                onChange={(e) => setAdapterConfigJson(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-zinc-50 p-2.5 font-mono text-xs"
              />
            </div>
            <div>
              <label htmlFor="cfg-identity" className="block text-sm font-medium text-zinc-700">
                Stable identity config (JSON, never row position)
              </label>
              <textarea
                id="cfg-identity"
                rows={4}
                spellCheck={false}
                value={identityConfigJson}
                onChange={(e) => setIdentityConfigJson(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-zinc-50 p-2.5 font-mono text-xs"
              />
            </div>
            <div className="lg:col-span-2">
              <label htmlFor="cfg-fields" className="block text-sm font-medium text-zinc-700">
                Field mappings (JSON)
              </label>
              <textarea
                id="cfg-fields"
                rows={7}
                spellCheck={false}
                value={fieldMappingsJson}
                onChange={(e) => setFieldMappingsJson(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-zinc-50 p-2.5 font-mono text-xs"
              />
            </div>
            <div>
              <label htmlFor="cfg-pagination" className="block text-sm font-medium text-zinc-700">
                Pagination config (JSON)
              </label>
              <textarea
                id="cfg-pagination"
                rows={4}
                spellCheck={false}
                value={paginationConfigJson}
                onChange={(e) => setPaginationConfigJson(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-zinc-50 p-2.5 font-mono text-xs"
              />
            </div>
            <div>
              <label htmlFor="cfg-detail" className="block text-sm font-medium text-zinc-700">
                Detail page enrichment (JSON)
              </label>
              <textarea
                id="cfg-detail"
                rows={4}
                spellCheck={false}
                value={detailConfigJson}
                onChange={(e) => setDetailConfigJson(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-zinc-50 p-2.5 font-mono text-xs"
              />
            </div>
            <div>
              <label htmlFor="cfg-filter" className="block text-sm font-medium text-zinc-700">
                Include / exclude filters (JSON)
              </label>
              <textarea
                id="cfg-filter"
                rows={3}
                spellCheck={false}
                value={filterConfigJson}
                onChange={(e) => setFilterConfigJson(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-zinc-50 p-2.5 font-mono text-xs"
              />
            </div>
            <div>
              <label htmlFor="cfg-cat-rules" className="block text-sm font-medium text-zinc-700">
                Category mapping rules (JSON array)
              </label>
              <textarea
                id="cfg-cat-rules"
                rows={3}
                spellCheck={false}
                value={categoryRulesJson}
                onChange={(e) => setCategoryRulesJson(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-zinc-50 p-2.5 font-mono text-xs"
              />
            </div>
          </div>

          {validationResult ? (
            <div
              role="status"
              className={`rounded-lg border p-3 text-sm ${
                validationResult.valid
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                  : 'border-red-200 bg-red-50 text-red-900'
              }`}
            >
              <p className="font-medium">
                {validationResult.valid ? 'Configuration is valid' : 'Configuration has errors'}
              </p>
              {validationResult.errors.map((e, idx) => (
                <p key={idx} className="mt-1 text-xs">
                  Error: {e}
                </p>
              ))}
              {validationResult.warnings.map((w, idx) => (
                <p key={idx} className="mt-1 text-xs text-amber-800">
                  Warning: {w}
                </p>
              ))}
            </div>
          ) : null}

          {testResult ? (
            <div className="rounded-lg border border-zinc-200 bg-zinc-50 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <StatusBadge
                  status={testResult.success ? 'succeeded' : 'failed'}
                  label={
                    testResult.success
                      ? `Preview: ${testResult.valid_count} valid / ${testResult.extracted_count} extracted (${testResult.duration_ms} ms)`
                      : `Test extraction failed (${testResult.error_category ?? 'error'})`
                  }
                />
                <span className="font-mono text-xs text-zinc-500">
                  Schema health: {Math.round(testResult.schema_health_score * 100)}%
                </span>
              </div>
              {testResult.error ? (
                <p className="mt-2 text-sm text-red-700">{testResult.error}</p>
              ) : null}
              {testResult.preview_records.length > 0 ? (
                <div className="mt-3 space-y-2">
                  {testResult.preview_records.map((rec, i) => (
                    <div
                      key={i}
                      className="rounded-md border border-zinc-200 bg-white p-3 text-xs"
                    >
                      <p className="font-medium text-zinc-900">{String(rec.title ?? 'Untitled')}</p>
                      <p className="mt-0.5 font-mono text-zinc-500">
                        ID: {String(rec.external_id)} · Hash: {String(rec.content_hash)}
                      </p>
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 bg-zinc-50 px-6 py-4">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={validating}
              onClick={() => void handleValidate()}
              className="rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-700 transition-colors hover:bg-zinc-100 disabled:opacity-50"
            >
              {validating ? 'Validating...' : 'Validate config'}
            </button>
            <button
              type="button"
              disabled={testing}
              onClick={() => void handleTestExtract()}
              className="rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-700 transition-colors hover:bg-zinc-100 disabled:opacity-50"
            >
              {testing ? 'Testing...' : 'Test extraction'}
            </button>
          </div>
          <div className="flex items-center gap-2">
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
              {saving ? 'Saving...' : source ? 'Save changes' : 'Create source'}
            </button>
          </div>
        </div>
      </form>
    </dialog>
  )
}

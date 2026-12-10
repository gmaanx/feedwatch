export interface User {
  id: string
  username: string
  email: string
  is_active: boolean
  is_admin: boolean
  created_at: string
  last_login_at: string | null
}

export interface TokenResponse {
  access_token: string
  token_type: string
  expires_at: string
  user: User
}

export interface SourceConfigPayload {
  adapter_config: Record<string, unknown>
  field_mappings: Record<string, unknown>
  identity_config: Record<string, unknown>
  pagination_config: Record<string, unknown>
  detail_config: Record<string, unknown>
  filter_config: Record<string, unknown>
  category_rules: Array<Record<string, unknown>>
  volatile_fields: string[]
  notes: string
}

export interface SourceConfigResponse extends SourceConfigPayload {
  id: string
  source_id: string
  version: number
  is_active: boolean
  created_at: string
}

export interface Source {
  id: string
  name: string
  slug: string
  base_url: string
  description: string
  extraction_method: 'api_json' | 'html_static' | 'playwright_dynamic'
  is_enabled: boolean
  is_paused: boolean
  schedule_type: 'interval' | 'cron'
  interval_seconds: number
  cron_expression: string | null
  timeout_seconds: number
  max_retries: number
  rate_limit_rps: number
  missing_threshold_runs: number
  respect_robots_txt: boolean
  default_categories: string[]
  last_run_at: string | null
  last_success_at: string | null
  next_run_at: string | null
  backoff_until: string | null
  consecutive_failures: number
  last_extracted_count: number | null
  schema_health_score: number
  created_at: string
  updated_at: string
  active_config: SourceConfigResponse | null
  record_count: number
}

export interface AssessResponse {
  url: string
  reachable: boolean
  http_status: number | null
  content_type: string | null
  robots_allowed: boolean | null
  recommended_method: string | null
  detected_capabilities: string[]
  block_reason: string | null
  suggested_alternatives: string[]
  discovered_feeds: string[]
  details: Record<string, unknown>
}

export interface TestExtractionResponse {
  success: boolean
  pages_fetched: number
  extracted_count: number
  valid_count: number
  invalid_count: number
  duplicate_count: number
  filtered_count: number
  schema_health_score: number
  duration_ms: number
  warnings: string[]
  error: string | null
  error_category: string | null
  preview_records: Array<Record<string, unknown>>
  quarantine_samples: Array<Record<string, unknown>>
}

export interface Category {
  id: string
  name: string
  slug: string
  description: string
  record_count: number
}

export interface RecordItem {
  id: string
  source_id: string
  source_name: string
  external_id: string
  canonical_url: string | null
  title: string
  summary: string | null
  published_at: string | null
  content_hash: string
  rss_guid: string
  version_count: number
  first_seen_at: string
  last_seen_at: string
  last_changed_at: string
  is_missing: boolean
  missing_since: string | null
  categories: string[]
}

export interface RecordVersion {
  id: string
  record_id: string
  run_id: string | null
  version_number: number
  content_hash: string
  title: string
  summary: string | null
  canonical_url: string | null
  normalized_data: Record<string, unknown>
  diff_from_previous: Record<string, { change: string; old: unknown; new: unknown }> | null
  created_at: string
}

export interface RecordDetail extends RecordItem {
  normalized_data: Record<string, unknown>
  raw_data: Record<string, unknown>
  consecutive_missing_runs: number
  versions: RecordVersion[]
}

export interface PaginatedRecords {
  items: RecordItem[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface VersionDiffResponse {
  record_id: string
  from_version: number
  to_version: number
  diff: Record<string, { change: string; old: unknown; new: unknown }>
}

export interface RssFeed {
  id: string
  name: string
  slug: string
  title: string
  description: string
  site_url: string | null
  source_id: string | null
  source_name: string | null
  category_id: string | null
  category_name: string | null
  filter_rules: Record<string, unknown>
  item_limit: number
  update_policy: 'keep_original' | 'bump_pubdate' | 'new_entry_on_update'
  include_missing: boolean
  is_enabled: boolean
  is_private: boolean
  access_token_prefix: string | null
  cache_version: number
  last_built_at: string | null
  feed_url: string
  created_at: string
  updated_at: string
  plaintext_token?: string | null
}

export interface RssPreview {
  feed_id: string
  slug: string
  item_count: number
  etag: string
  last_modified: string
  validation: {
    valid: boolean
    errors: string[]
    warnings: string[]
    item_count: number
  }
  items: Array<{
    record_id: string
    title: string
    link: string
    guid: string
    pub_date: string
    summary: string | null
    categories: string[]
    version_count: number
  }>
  raw_xml: string
}

export interface CollectionRun {
  id: string
  source_id: string
  source_name: string
  correlation_id: string
  trigger_type: string
  status: string
  started_at: string
  finished_at: string | null
  duration_ms: number | null
  is_partial: boolean
  pages_fetched: number
  extracted_count: number
  new_count: number
  updated_count: number
  unchanged_count: number
  duplicate_count: number
  invalid_count: number
  filtered_count: number
  missing_marked_count: number
  retry_count: number
  schema_health_score: number | null
  error_category: string | null
  error_summary: string | null
  metadata_json: Record<string, unknown>
}

export interface CollectionError {
  id: string
  source_id: string | null
  source_name: string | null
  run_id: string | null
  correlation_id: string
  severity: string
  category: string
  message: string
  details: Record<string, unknown>
  retry_attempt: number
  created_at: string
  resolved_at: string | null
}

export interface QuarantinedRecord {
  id: string
  source_id: string
  source_name: string
  run_id: string | null
  external_id_candidate: string | null
  raw_payload: Record<string, unknown>
  validation_errors: string[]
  created_at: string
}

export interface OverviewData {
  active_sources: number
  total_sources: number
  paused_sources: number
  healthy_sources: number
  degraded_sources: number
  total_records: number
  new_records_24h: number
  updated_records_24h: number
  quarantined_records_24h: number
  total_feeds: number
  collection_success_rate: number
  recent_runs: CollectionRun[]
  upcoming_jobs: Array<{
    source_id: string
    source_name: string
    extraction_method: string
    schedule_type: string
    interval_seconds: number
    cron_expression: string | null
    next_run_at: string | null
    last_run_at: string | null
    consecutive_failures: number
  }>
  activity_series: Array<{
    date: string
    runs: number
    succeeded: number
    failed: number
    new_records: number
    updated_records: number
  }>
  scheduler_healthy: boolean
  data_mode: string
}

export interface SchedulerStatus {
  healthy: boolean
  active_worker_count: number
  workers: Array<{
    worker_id: string
    hostname: string
    status: string
    started_at: string
    last_heartbeat_at: string
    is_fresh: boolean
    active_jobs: number
    jobs_executed_total: number
    last_error: string | null
  }>
  running_jobs: Array<{
    run_id: string
    source_id: string
    source_name: string
    started_at: string
    trigger_type: string
    correlation_id: string
  }>
  scheduled_sources: Array<{
    id: string
    name: string
    extraction_method: string
    is_enabled: boolean
    is_paused: boolean
    schedule_type: string
    interval_seconds: number
    cron_expression: string | null
    last_run_at: string | null
    next_run_at: string | null
    backoff_until: string | null
    consecutive_failures: number
  }>
}

export interface SystemSettings {
  retention: {
    max_run_days: number
    max_error_days: number
    max_quarantine_days: number
    max_versions_per_record: number
  }
  alerting: {
    webhook_url: string
    has_webhook_secret: boolean
    min_severity: 'info' | 'warning' | 'error' | 'critical'
  }
  app_env: string
  app_base_url: string
  allow_local_fixture_hosts: boolean
}

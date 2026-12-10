"""Controlled Integration Fixture Server (Demonstration Mode A).

Provides deterministic endpoints covering:
- Paginated AJAX/JSON API (/api/listings, /api/listings/{id})
- Server-rendered HTML dynamic tables with pagination (/static/table)
- JavaScript/AJAX hydrated dynamic table with Next button (/dynamic/table)
- Infinite-scroll dynamic listing (/dynamic/scroll)
- HTML detail pages (/listings/{id})
- Simulated access controls (/robots.txt, /private-disallowed, /blocked/403, /blocked/captcha)
- Transient 503 failure injection (/flaky)
- SSRF redirect trap (/redirect-ssrf)
- Live state mutation hooks for testing new, updated, reordered, duplicate, invalid, missing,
  and partial-scrape failure scenarios.
"""

from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html import escape
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse


def default_fixture_items() -> list[dict[str, Any]]:
    return [
        {
            "id": "REC-1001",
            "title": "PostgreSQL 16.8 Security & Maintenance Release",
            "category": "Database",
            "status": "Published",
            "severity": "High",
            "price": 0.0,
            "published_at": "2026-11-01T09:00:00+02:00",
            "summary": "Important patches for query planner and authentication handling.",
            "author": "Release Engineering",
            "region": "Global",
            "full_body": "PostgreSQL 16.8 resolves two CVE issues and improves planner stability under concurrent upserts.",
        },
        {
            "id": "REC-1002",
            "title": "EU Data Act Cloud Interoperability Guidance",
            "category": "Compliance",
            "status": "Published",
            "severity": "Medium",
            "price": 120.5,
            "published_at": "2026-11-03T14:30:00Z",
            "summary": "Updated portability checklist for multi-cloud database services.",
            "author": "Policy Desk",
            "region": "EU",
            "full_body": "Guidance clarifies data export timelines, API compatibility obligations, and switching notice periods.",
        },
        {
            "id": "REC-1003",
            "title": "TLS 1.3 Certificate Lifetime Reduction Notice",
            "category": "Security",
            "status": "Published",
            "severity": "Critical",
            "price": 0.0,
            "published_at": "2026-11-05T16:15:00-05:00",
            "summary": "Automated certificate renewal schedules must adapt to shorter validity windows.",
            "author": "PKI Operations",
            "region": "Global",
            "full_body": "Industry root programs will shorten public TLS leaf certificate lifetimes progressively over 2026-2028.",
        },
        {
            "id": "REC-1004",
            "title": "HTTP/3 Load Balancer Connection Draining Advisory",
            "category": "Infrastructure",
            "status": "Draft",
            "severity": "Low",
            "price": 49.99,
            "published_at": "2026-11-06T08:00:00Z",
            "summary": "Best practices for graceful QUIC shutdown without dropping in-flight streams.",
            "author": "Network Team",
            "region": "US",
            "full_body": "Configure GOAWAY frame grace intervals and connection migration rules before rolling upgrades.",
        },
        {
            "id": "REC-1005",
            "title": "Python 3.12 Asyncio TaskGroup Performance Notes",
            "category": "Engineering",
            "status": "Published",
            "severity": "Low",
            "price": 0.0,
            "published_at": "2026-11-08T11:45:00Z",
            "summary": "Benchmarks on bounded concurrency and cancellation semantics.",
            "author": "Runtime Group",
            "region": "Global",
            "full_body": "Structured concurrency with bounded semaphores avoids unbounded task queues under high scrape throughput.",
        },
    ]


@dataclass
class FixtureState:
    items: list[dict[str, Any]] = field(default_factory=default_fixture_items)
    fail_page_number: int | None = None
    flaky_failures_remaining: int = 2
    flaky_calls: int = 0
    inject_duplicate_id: str | None = None
    inject_invalid_row: bool = False

    def reset(self) -> None:
        self.items = default_fixture_items()
        self.fail_page_number = None
        self.flaky_failures_remaining = 2
        self.flaky_calls = 0
        self.inject_duplicate_id = None
        self.inject_invalid_row = False

    def effective_items(self) -> list[dict[str, Any]]:
        out = deepcopy(self.items)
        if self.inject_duplicate_id:
            for item in out:
                if item["id"] == self.inject_duplicate_id:
                    out.append(deepcopy(item))
                    break
        if self.inject_invalid_row:
            out.append(
                {
                    "id": "REC-INVALID",
                    "title": "",  # Violates required non-empty title
                    "category": "Broken",
                    "status": "Invalid",
                    "severity": "Low",
                    "price": "not-a-number",
                    "published_at": "not-a-date",
                    "summary": "Malformed row for quarantine testing",
                }
            )
        return out


def create_demo_fixture_app(state: FixtureState | None = None) -> tuple[FastAPI, FixtureState]:
    fixture_state = state or FixtureState()
    app = FastAPI(title="FeedWatch Controlled Integration Fixture")

    @app.get("/robots.txt", response_class=PlainTextResponse)
    async def robots_txt() -> str:
        return "User-agent: *\nAllow: /\nDisallow: /private-disallowed\n"

    @app.get("/private-disallowed", response_class=HTMLResponse)
    async def private_disallowed() -> str:
        return "<html><body><h1>Disallowed by robots.txt</h1></body></html>"

    @app.get("/blocked/403")
    async def blocked_403() -> Response:
        return JSONResponse({"detail": "Forbidden"}, status_code=403)

    @app.get("/blocked/captcha", response_class=HTMLResponse)
    async def blocked_captcha() -> str:
        return (
            "<html><body><h1>Attention Required</h1>"
            "<div class='g-recaptcha'>Please verify you are human to continue.</div>"
            "</body></html>"
        )

    @app.get("/redirect-ssrf")
    async def redirect_ssrf() -> RedirectResponse:
        return RedirectResponse(url="http://169.254.169.254/latest/meta-data/", status_code=302)

    @app.get("/flaky")
    async def flaky_endpoint() -> Response:
        fixture_state.flaky_calls += 1
        if fixture_state.flaky_failures_remaining > 0:
            fixture_state.flaky_failures_remaining -= 1
            return JSONResponse(
                {"error": "temporary overload"},
                status_code=503,
                headers={"Retry-After": "0.1"},
            )
        return JSONResponse(
            {
                "items": fixture_state.effective_items()[:2],
                "fetched_at": datetime.now(UTC).isoformat(),
            }
        )

    @app.get("/api/listings")
    async def api_listings(
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=3, ge=1, le=50),
    ) -> JSONResponse:
        if fixture_state.fail_page_number is not None and page == fixture_state.fail_page_number:
            raise HTTPException(status_code=503, detail=f"Simulated outage on page {page}")

        all_items = fixture_state.effective_items()
        start = (page - 1) * page_size
        end = start + page_size
        chunk = all_items[start:end]
        total_pages = max(1, (len(all_items) + page_size - 1) // page_size)
        now_iso = datetime.now(UTC).isoformat()

        enriched = []
        for item in chunk:
            rec = deepcopy(item)
            rec["url"] = f"/listings/{rec['id']}?utm_source=fixture#top"
            rec["detail_api_url"] = f"/api/listings/{rec['id']}"
            rec["scraped_epoch_volatile"] = now_iso
            enriched.append(rec)

        return JSONResponse(
            {
                "page": page,
                "page_size": page_size,
                "total": len(all_items),
                "total_pages": total_pages,
                "has_more": page < total_pages,
                "next_cursor": str(page + 1) if page < total_pages else None,
                "items": enriched,
            }
        )

    @app.get("/api/listings/{item_id}")
    async def api_listing_detail(item_id: str) -> JSONResponse:
        for item in fixture_state.items:
            if item["id"] == item_id:
                return JSONResponse(
                    {
                        "id": item["id"],
                        "author": item.get("author", "Unknown"),
                        "region": item.get("region", "Global"),
                        "full_body": item.get("full_body", ""),
                    }
                )
        raise HTTPException(status_code=404, detail="Not found")

    @app.get("/static/table", response_class=HTMLResponse)
    async def static_table(
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=3, ge=1, le=50),
    ) -> HTMLResponse:
        if fixture_state.fail_page_number is not None and page == fixture_state.fail_page_number:
            raise HTTPException(status_code=503, detail=f"Simulated static outage on page {page}")

        all_items = fixture_state.effective_items()
        start = (page - 1) * page_size
        end = start + page_size
        chunk = all_items[start:end]
        total_pages = max(1, (len(all_items) + page_size - 1) // page_size)

        rows_html = []
        for item in chunk:
            rows_html.append(
                f"<tr data-record-id='{escape(str(item['id']))}'>"
                f"<td class='col-id'>{escape(str(item['id']))}</td>"
                f"<td class='col-title'><a href='/listings/{escape(str(item['id']))}'>{escape(str(item['title']))}</a></td>"
                f"<td class='col-category'>{escape(str(item.get('category', '')))}</td>"
                f"<td class='col-status'>{escape(str(item.get('status', '')))}</td>"
                f"<td class='col-date'>{escape(str(item.get('published_at', '')))}</td>"
                f"<td class='col-summary'>{escape(str(item.get('summary', '')))}</td>"
                f"</tr>"
            )

        next_link = (
            f"<a class='next-page' rel='next' href='/static/table?page={page + 1}&page_size={page_size}'>Next</a>"
            if page < total_pages
            else ""
        )

        html = f"""<!doctype html>
<html>
<head><title>FeedWatch Fixture Static Table</title></head>
<body>
  <h1>Regulatory & Engineering Notices</h1>
  <table id="notices-table">
    <thead>
      <tr>
        <th>Record ID</th>
        <th>Title</th>
        <th>Category</th>
        <th>Status</th>
        <th>Published At</th>
        <th>Summary</th>
      </tr>
    </thead>
    <tbody>
      {"".join(rows_html)}
    </tbody>
  </table>
  <nav class="pagination">{next_link}</nav>
</body>
</html>"""
        return HTMLResponse(html)

    @app.get("/dynamic/table", response_class=HTMLResponse)
    async def dynamic_table() -> HTMLResponse:
        html = """<!doctype html>
<html>
<head><title>FeedWatch Dynamic AJAX Table</title></head>
<body>
  <div id="app">
    <h1>Dynamic AJAX Notices</h1>
    <table id="dynamic-notices">
      <thead>
        <tr>
          <th>Record ID</th>
          <th>Title</th>
          <th>Category</th>
          <th>Status</th>
          <th>Published At</th>
          <th>Summary</th>
        </tr>
      </thead>
      <tbody id="table-body"></tbody>
    </table>
    <button id="next-btn" class="next-page" style="display:none">Next Page</button>
  </div>
  <script>
    let currentPage = 1;
    async function loadPage(page) {
      const res = await fetch(`/api/listings?page=${page}&page_size=3`);
      const data = await res.json();
      const tbody = document.getElementById('table-body');
      tbody.innerHTML = '';
      for (const item of data.items) {
        const tr = document.createElement('tr');
        tr.setAttribute('data-record-id', item.id);
        tr.innerHTML = `
          <td class="col-id">${item.id}</td>
          <td class="col-title"><a href="${item.url}">${item.title}</a></td>
          <td class="col-category">${item.category}</td>
          <td class="col-status">${item.status}</td>
          <td class="col-date">${item.published_at}</td>
          <td class="col-summary">${item.summary}</td>
        `;
        tbody.appendChild(tr);
      }
      tbody.setAttribute('data-loaded-page', String(page));
      const nextBtn = document.getElementById('next-btn');
      if (data.has_more) {
        nextBtn.style.display = 'inline-block';
        nextBtn.disabled = false;
      } else {
        nextBtn.style.display = 'none';
        nextBtn.disabled = true;
      }
    }
    document.getElementById('next-btn').addEventListener('click', () => {
      currentPage += 1;
      loadPage(currentPage);
    });
    loadPage(1);
  </script>
</body>
</html>"""
        return HTMLResponse(html)

    @app.get("/dynamic/scroll", response_class=HTMLResponse)
    async def dynamic_scroll() -> HTMLResponse:
        html = """<!doctype html>
<html>
<head><title>FeedWatch Dynamic Infinite Scroll</title></head>
<body style="min-height: 1600px;">
  <div id="root">
    <h1>Infinite Scroll Listings</h1>
    <ul id="scroll-list"></ul>
  </div>
  <script>
    let page = 1;
    let loading = false;
    let hasMore = true;
    async function loadMore() {
      if (loading || !hasMore) return;
      loading = true;
      const res = await fetch(`/api/listings?page=${page}&page_size=2`);
      const data = await res.json();
      const list = document.getElementById('scroll-list');
      for (const item of data.items) {
        const li = document.createElement('li');
        li.className = 'listing-card';
        li.style.height = '420px';
        li.innerHTML = `
          <span class="rec-id">${item.id}</span>
          <a class="rec-title" href="${item.url}">${item.title}</a>
          <span class="rec-category">${item.category}</span>
          <span class="rec-date">${item.published_at}</span>
          <p class="rec-summary">${item.summary}</p>
        `;
        list.appendChild(li);
      }
      hasMore = data.has_more;
      page += 1;
      loading = false;
    }
    window.addEventListener('scroll', () => {
      if ((window.innerHeight + window.scrollY) >= document.body.offsetHeight - 200) {
        loadMore();
      }
    });
    loadMore();
  </script>
</body>
</html>"""
        return HTMLResponse(html)

    @app.get("/listings/{item_id}", response_class=HTMLResponse)
    async def listing_detail_html(item_id: str) -> HTMLResponse:
        for item in fixture_state.items:
            if item["id"] == item_id:
                return HTMLResponse(
                    f"""<!doctype html>
<html>
<head><title>{escape(str(item['title']))}</title></head>
<body>
  <article>
    <h1>{escape(str(item['title']))}</h1>
    <span class="author">{escape(str(item.get('author', 'Unknown')))}</span>
    <span class="region">{escape(str(item.get('region', 'Global')))}</span>
    <div class="full-body">{escape(str(item.get('full_body', '')))}</div>
  </article>
</body>
</html>"""
                )
        raise HTTPException(status_code=404, detail="Listing not found")

    return app, fixture_state

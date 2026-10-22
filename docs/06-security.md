# Security & Multi-Tenancy

This is a multi-tenant SaaS product handling customer data (often commercially
sensitive sales figures). A cross-tenant leak is existential for the company. The
controls below are designed so that a *single* mistake in application code is not
enough to leak data across tenants.

## 1. Threat model

| # | Threat | Impact | Mitigation |
| --- | --- | --- | --- |
| T1 | Broken tenant isolation (IDOR) | **Critical** — competitor's data | Tenant scoping in the repository layer + RLS + tests (§3) |
| T2 | SQL injection via the query layer | High | No client SQL; identifier allowlist; parameter binding (§4) |
| T3 | Malicious Excel file | High | Signature check, zip-bomb guard, size caps, no macro execution (§5) |
| T4 | Stored XSS via cell contents | High | React escaping, no `dangerouslySetInnerHTML`, ECharts richText tooltips, CSP (§7) |
| T5 | CSV/Excel formula injection on export | Medium | Escape leading `= + - @` with `'` (§8) |
| T6 | Session hijacking / fixation | High | HttpOnly+Secure+SameSite cookies, rotation, CSRF tokens (§2) |
| T7 | Credential stuffing / brute force | Medium | Rate limits, Argon2id, lockout, MFA-ready (§9) |
| T8 | Resource exhaustion / DoS | Medium | Upload caps, query timeouts, concurrency limits, rate limits (§6) |
| T9 | Secret exposure | Critical | No secrets in code, env/secret manager, no secrets in logs, S3 not public (§10) |
| T10 | SSRF | Medium | No user-supplied URLs are ever fetched by the server (§5) |
| T11 | Data deletion failure (GDPR erasure) | High | Soft-delete + verified hard purge + audit (§11) |
| T12 | Supply-chain / dependency compromise | Medium | Pinned versions, lockfiles, Dependabot, SBOM (§12) |

## 2. Authentication & session management

### Password hashing

**Argon2id** via `argon2-cffi`.

```
time_cost = 3
memory_cost = 65536   # 64 MiB
parallelism = 4
hash_len = 32
salt_len = 16
```

Calibrate `memory_cost` at deploy time against the target hardware so that a hash
takes ~100-150 ms. Rehash on next successful login if the parameters change.

### Sessions

- Session id: 32 random bytes, base64url, stored **hashed** (SHA-256) in Postgres.
  A database leak therefore doesn't yield usable session cookies.
- Cookie: `HttpOnly; Secure; SameSite=Lax; Path=/`.
- Idle timeout 14 days, absolute timeout 90 days.
- Rotated on: login, logout, password change, role change, workspace switch.
- On session creation, record IP + User-Agent; show them in the user's security
  settings with a "revoke" action.

### CSRF

Double-submit cookie:
- A random `csrf_token` is set as a **readable** cookie and also embedded in the
  HTML (via a `<meta>` tag or the API bootstrap payload).
- Every mutating request must send it in the `X-CSRF-Token` header.
- The server compares it to the session's stored token (constant-time).
- Additionally, `Origin`/`Referer` are checked against the allowed origins.

### MFA

Not in the MVP, but designed for: the `users` table will carry a `mfa_secret` and a
`mfa_required` flag on the tenant, enforced at login. Enforce MFA for owners/admins
on the Business plan from the start — a support/admin tool with no MFA is a liability.

### Login hardening

- Rate limit: 5 failed attempts per email per 15 minutes, 20 per IP per 15 minutes.
- Unknown email → still run a dummy Argon2id verification so the response time is
  indistinguishable.
- Generic error message: "Invalid email or password."
- Progressive delay on repeated failures.
- Notify the user by email on a successful login from a new device, and on password
  change.

## 3. Tenant isolation — defence in depth

Four independent layers. Any single one failing must not leak data.

### Layer 1 — Repository scoping (application code)

Every DB access goes through a repository function that takes the tenant id from the
session context and adds it to the WHERE clause. The API layer never has access to a
raw ORM session without a tenant filter.

```python
async def get_dataset(session: Session, tenant_id: UUID, dataset_id: UUID) -> Dataset:
    ds = await session.scalar(
        select(Dataset).where(Dataset.id == dataset_id, Dataset.tenant_id == tenant_id)
    )
    if ds is None:
        raise NotFound("Dataset")
    return ds
```

`tenant_id` is a **required** parameter of every repository function — it is not
optional and not defaulted, so forgetting it is a type error, not a silent bug.

### Layer 2 — PostgreSQL Row-Level Security

Belt and braces at the database level:

```sql
ALTER TABLE datasets ENABLE ROW LEVEL SECURITY;
ALTER TABLE dashboards ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_datasets ON datasets
    USING (tenant_id = current_setting('app.tenant_id')::uuid);
```

The API sets `app.tenant_id` at the start of each transaction (from the session, not
the request body). Even a hand-written `SELECT * FROM datasets` in a debugging
session returns only the current tenant's rows.

The app role is **not** the table owner — otherwise RLS is bypassed. A separate
migration role owns the tables.

### Layer 3 — Storage prefixes

S3 keys are always `tenants/{tenant_id}/...`. The server constructs the prefix from
the session's tenant id; the client never supplies a path. The presigned upload URL
is scoped to exactly one object key under the tenant's prefix.

Where the platform supports it, use per-tenant IAM credentials or a signed-prefix
helper so that even a server-side bug cannot read another tenant's prefix.

### Layer 4 — Cache namespacing

Redis keys are prefixed with the tenant id: `q:{tenant_id}:{hash}`, and the cache
lookup path always includes the tenant id in the key computation. A hash collision
across tenants is therefore impossible — the tenant id is part of the key, not a
field inside the value.

### Testing this

Isolation is tested, not assumed:

```python
@pytest.mark.asyncio
async def test_dataset_not_visible_across_tenants(...):
    ds = await create_dataset(tenant_a, ...)
    # tenant B asking for it
    with pytest.raises(NotFound):
        await get_dataset(session_b, tenant_b.id, ds.id)
```

A parametrized test suite runs **every** tenant-scoped endpoint against a second
tenant's identifiers and asserts `404`. This test suite is a release blocker.

## 4. Query layer safety

Covered in detail in `03-query-layer.md`; the security summary:

- The client never sends SQL, a table name, or a storage path.
- Column identifiers are resolved from the server's own catalog via stable keys.
  Physical Parquet column names are generated at ingest as `col_0000`, `col_0001`, …
  and validated against `^[A-Za-z_][A-Za-z0-9_]*$` before quoting.
- All values are bound as query parameters.
- The FROM clause is a single server-constructed Parquet glob.
- DuckDB runs with `enable_external_access` enabled (needed for S3 reads) but the
  application never exposes a path. Where possible, use a restricted DuckDB
  configuration with `allowed_directories` pointed at the tenant prefix only.
- Query timeouts, memory limits, thread caps, and row caps are enforced.
- No `COPY`, no `ATTACH` from user input, no file writes.

## 5. File upload hardening

| Control | Implementation |
| --- | --- |
| Size limit | Enforced at the presigned-upload init (by plan) **and** by the S3 bucket policy (so an oversized PUT is rejected even if our check is bypassed) |
| Type validation | Magic bytes, not extension. `.xlsx/.xlsm/.xlsb` → ZIP (`PK`); `.xls` → `D0CF11E0A1B11AE1`; `.ods` → ZIP with `mimetype` = `application/vnd.oasis.opendocument.spreadsheet` |
| Zip bomb | Read the ZIP central directory; reject if the uncompressed total exceeds a cap or the compression ratio exceeds ~100x. Check **before** extracting |
| Entry count | Cap at 5,000 entries |
| Password protected | Detect the `EncryptedPackage` marker → fail with `PASSWORD_PROTECTED` |
| Macros | Never executed. `.xlsm` is read for cell values only. No Excel/COM/LibreOffice invocation anywhere in the stack |
| Path traversal | We never use the client's filename to build a path; the object key is a UUID we generate. The original filename is stored as metadata only |
| SSRF | The server never fetches a URL supplied by the user. If a "import from URL" feature is ever added, it goes through a hardened fetcher (no private IP ranges, DNS rebinding protection, size cap) |
| Malware | ClamAV scan hook (optional, on the paid tiers). Files are not executable and are only parsed by calamine, which does not execute anything |
| Content sniffing | The `Content-Type` on the presigned PUT is fixed to `application/octet-stream` and the object's content type is set server-side; we never trust the browser's claim |
| Lifecycle | Raw sources are not served to users directly; previews are rendered server-side |

## 6. Resource limits & abuse prevention

| Resource | Limit |
| --- | --- |
| Login attempts | 5 / email / 15 min; 20 / IP / 15 min |
| Upload init | 10 / hour / workspace |
| Upload size | By plan (20 MB – 2 GB) |
| Concurrent ingest jobs | 2 / workspace; 20 / platform |
| Query rate | 60 / min / user; 600 / min / workspace |
| Query duration | 30 s |
| Query concurrency | 5 / workspace |
| Rows returned | 5,000 |
| Groups returned | 1,000 |
| Filters per query | 20 |
| Public share links | By plan (0 / 3 / unlimited) |
| Widgets per dashboard | 50 |
| Dashboards per workspace | 50 (free) → unlimited |
| Dashboard name length | 120 chars |
| Rate-limit headers | `Retry-After`, `X-RateLimit-*` |

Rate limiting uses Redis with a sliding window, keyed by
`{tenant_id}:{user_id}:{route_class}`.

## 7. Web security headers

```
Content-Security-Policy:
  default-src 'self';
  script-src 'self';
  style-src 'self' 'unsafe-inline';   /* ECharts inline styles */
  img-src 'self' data: blob:;
  connect-src 'self';
  font-src 'self';
  frame-ancestors 'none';
  base-uri 'none';
  form-action 'self';
  object-src 'none';

Strict-Transport-Security: max-age=63072000; includeSubDomains; preload
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: strict-origin-when-cross-origin
Cross-Origin-Opener-Policy: same-origin
Cross-Origin-Resource-Policy: same-origin
Permissions-Policy: geolocation=(), microphone=(), camera=()
```

### XSS posture

- React escapes by default. **No `dangerouslySetInnerHTML` anywhere** — this is a
  lint rule (eslint-plugin-react `react/no-danger` set to `error`).
- ECharts tooltips default to `renderMode: 'richText'` (canvas text), which never
  touches the DOM as HTML. If `renderMode: 'html'` is enabled, all interpolated
  values are HTML-escaped first.
- User-supplied strings are never used to build CSS selectors or inline style
  objects without sanitisation.
- `sanitize-html` runs on any user-authored rich text (dashboard descriptions).

## 8. Export safety

### CSV formula injection

A cell whose value begins with `=`, `+`, `-`, `@`, tab, or CR is executable in Excel
when the file is opened. Every exported CSV prefixes such values with `'` and
quotes the field.

```
Revenue,Note
1234,"'=cmd|'/c calc'!A1"
```

The same applies to any value we write into a generated `.xlsx` export.

### PDF/PNG exports

Rendered server-side from the dashboard config using a headless browser. The
renderer runs in a **sandboxed container** with no network access, a read-only
filesystem, a non-root user, CPU/memory limits, and a hard timeout. A malicious
dashboard config must not be able to escape it.

## 9. Secrets & credentials

- All secrets come from the environment / a secret manager (AWS Secrets Manager,
  Vault, or `.env` in dev only). **Never committed.** A `.env.example` documents the
  required variables.
- Log scrubbing: a filter that redacts `password`, `token`, `secret`,
  `authorization`, `cookie`, `stripe_key` from all log records.
- Database credentials are read-only for the API; migrations use a separate role.
- Stripe keys are restricted by the webhook's signing secret; the API key is scoped.
- S3 buckets are private with no public access; access is via presigned URLs.
- Pre-commit hooks: `gitleaks` for secret scanning.

## 10. Audit logging

Audited events (written to `audit_log`, retained 400 days):

| Event | Payload |
| --- | --- |
| `auth.login` / `auth.login_failed` | email, ip, ua, reason |
| `auth.logout` | session id |
| `member.invite` / `member.remove` / `member.role_change` | target user, old role, new role |
| `dataset.upload` / `dataset.delete` / `dataset.restore` / `dataset.export` | dataset id, filename, size |
| `dashboard.create` / `dashboard.update` / `dashboard.delete` | dashboard id, name, version |
| `dashboard.share` / `dashboard.revoke_share` | dashboard id, visibility, expiry |
| `template.publish` | template id, dashboard id |
| `billing.plan_change` | old plan, new plan, stripe event id |
| `workspace.delete` | workspace id |
| `admin.impersonate` | target tenant, duration |

Audit entries are **append-only** — no update or delete path exists in the
application, and the role that writes them cannot be granted to workspace admins.

## 11. Data lifecycle & deletion

| Request | Flow |
| --- | --- |
| Delete a dataset | Soft delete (`deleted_at`), hidden from the UI, S3 retained 7 days, restore available |
| Delete a dashboard | Soft delete, purged after 30 days |
| Delete a workspace | Soft delete → 30-day grace → background purge job: Postgres rows (cascade), all S3 objects under the tenant prefix, all Redis keys, then a hard delete |

The purge job is idempotent and retries on failure. A `deletion_requests` table
records every erasure request with a completion status, so "we deleted your data" is
verifiable rather than promised.

## 12. Supply chain

- Lockfiles committed (`uv.lock` / `package-lock.json`); CI installs with `--frozen`.
- `pip-audit` / `npm audit` in CI; Dependabot for updates.
- Docker images built from pinned base-image digests, scanned with Trivy.
- SBOM generated per release.
- Minimal images — the API image contains no compiler toolchain at runtime.

## 13. Compliance posture (what we can honestly claim)

| Standard | Status for MVP |
| --- | --- |
| GDPR | Erasure flow implemented; DPA + sub-processors list published; EU data residency available |
| SOC 2 Type I | Not at launch — Type II requires 3 months of evidence |
| ISO 27001 | Not at launch; the control set in this doc is the seed |
| PCI | Not applicable (no card data touches us; Stripe handles it) |
| HIPAA | Not at launch — would require a BAA and stricter controls; explicitly out of scope for beta |
| CCPA | Covered by the same erasure/access flows |

Be careful with marketing claims here. "SOC 2 compliant" before an audit is a legal
risk, not a feature.

## 14. Pre-launch security checklist

- [ ] Cross-tenant isolation test suite green and run on every PR
- [ ] RLS enabled and verified with the app role (not the owner role)
- [ ] Presigned upload scoped to a single key under the tenant prefix
- [ ] Zip-bomb and size guards tested with real malicious samples
- [ ] CSP applied with no `unsafe-eval`; zero `dangerouslySetInnerHTML`
- [ ] Secret scanning clean; no secrets in the repo or in logs
- [ ] Rate limits verified for every expensive endpoint
- [ ] CSV export formula injection escaping tested
- [ ] Admin impersonation is audited, read-only, and time-boxed
- [ ] Erase-workspace flow verified end to end, including S3 and Redis
- [ ] Backups encrypted, and a restore has actually been tested
- [ ] Dependency audit clean
- [ ] An external pentest before launch (budget for it)

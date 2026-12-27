# Hosted Relay operations

One PostgreSQL database serves one event. The FastAPI service serves the shared HTML client, public JSON API, protected staff API, QR code and live event stream. A separate worker uses a PostgreSQL session lock so that only one process handles AI and cleanup at a time. Deploy both services from the same revision. The SQLite launcher is a separate local preview. This release starts a fresh hosted event and does not import SQLite files.

## Before launch

1. Pick the exact public HTTPS origin, for example `https://qa.example.org`. Register a confidential OpenID Connect web application using authorization code flow and PKCE. Allow the exact callback `https://qa.example.org/auth/callback`. Use a provider with a stable HTTPS issuer, discovery, signed ID tokens and the `openid` scope. Require MFA through that provider.
2. Map the provider's stable subject identifiers for this client to roles in `STAFF_ROLES`, for example `{"subject-1":"organizer","subject-2":"moderator"}`. No email or domain auto-enrollment. Unlisted subjects cannot sign in. Restart the web service after changes. Revoke existing sessions when removing or reassigning access.
3. Generate a random session secret with at least 32 bytes of entropy, separate from the database password and OAuth client secret. Store secrets outside Git. Never share the local preview's organizer URL for a hosted event.
4. Set an approved data region, participant notice, retention deadline and budget. Test the exact website embed with third-party cookies disabled. Only the public feed is intended for embedding. Visible questions and attendee names are public to anyone with the link.

## Docker Compose

Copy `.env.example` to the ignored `.env` and supply actual values. Use a random URL-safe password for PostgreSQL. Keep the JSON mapping in single quotes in the dotenv file. The database is internal. Port 8000 binds to loopback only.

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps -a
docker compose logs --tail=50 migrate worker web
```

The migration service exits successfully before the web service and worker start. Each numbered SQL file runs once using an advisory transaction lock. PostgreSQL must support pgvector. Use a direct connection for the worker because its lock is session-scoped. Compose is a single-machine rehearsal configuration. Its bootstrap account owns the database. Use private networking and separate restricted runtime credentials for a managed rollout.

Place a TLS proxy in front of loopback port 8000, preserve the Host header, turn off response buffering for /events and permit long connections. Strip untrusted forwarding headers. The container ignores proxy headers by default, so the write limit applies to the proxy address. Set a realistic aggregate limit and apply per-IP limits and connection limits at the trusted edge. Do not log query strings on /auth/callback. Never expose the database or the local Python preview. Use `docker compose down` to stop without deleting the database volume.

## Managed deployment

The optional [Render Blueprint](../render.yaml) proposes paid services in Oregon with automatic deployments disabled. Review region, costs, resource names and plan availability before creating resources. Use a dedicated database, configure the chosen custom domain and fill the web secrets. Use plain JSON for STAFF_ROLES in the dashboard. The configured domain must match RELAY_URL and the incoming Host header, including for readiness probes. Verify the platform health probe and domain before routing attendees. Enable the vector extension using a privileged migration account. Set up automated encrypted backups and rehearse restore. See [Blueprint reference](https://render.com/docs/blueprint-spec) and [extension support](https://render.com/docs/postgresql-extensions).

For a manually managed installation, install `requirements-hosted.txt` with Python 3.13. Run `python storage.py` with the migration connection. Start `uvicorn hosted:create_app --factory --no-access-log --no-proxy-headers` behind the proxy and `python worker.py` as a separately supervised service. Supply DATABASE_URL to both. Runtime roles require schema usage, DML on application tables and sequence usage. Retention cleanup needs TRUNCATE on the event data tables. Restrict migration and backup privileges separately.

## Settings

| Setting | Service and behavior |
|---|---|
| RELAY_URL, SESSION_SECRET, OIDC_ISSUER, OIDC_CLIENT_ID, OIDC_CLIENT_SECRET, STAFF_ROLES | Required on web. Staff visit /host. Local bearer keys are ignored in hosted mode. |
| EMBED_ORIGINS | Space-separated HTTPS origins allowed to frame /embed. Defaults to same-origin only. |
| WRITE_LIMIT | Web writes per client address per minute. Default 300. Configure edge protection for reads and sign-in. |
| RELAY_AI | Set to 1 on both services only after approving processing. Default 0. Use 0 on both to pause external processing. The worker still handles maintenance. |
| OPENAI_API_KEY | Worker only. Configure before enabling AI. Local-only submissions stay ineligible. |
| AI_CALL_LIMIT | Worker cap on attempted provider requests across this event, including embeddings and retries. Default 1000. This is a request count, not a dollar limit. Monitor provider costs separately. |
| PURGE_AT | Optional worker deadline in ISO 8601 with UTC offset. When reached, the next maintenance cycle permanently clears submissions, embeddings, jobs, groups, sessions, audit records and rate buckets, resets the title and closes this event. No deadline means no automatic deletion. Only configure after approval. External backups, identity-provider logs and downloaded exports have separate retention schedules. |

## Verification and operations

- Check /healthz for process health and /readyz for database connectivity. Alert on sustained failures. Check the worker heartbeat in the AI panel and monitor the runtime row even if AI is off. Maintenance runs about every 30 seconds between jobs. A long model request or stopped worker can delay cleanup.
- Sign in as an organizer and as a moderator. Verify that only organizers can change settings or trigger AI retries. Check that signing out invalidates the local session. Provider single sign-on is independent. Staff sessions expire after eight hours. The server checks the configured role on each staff request.
- Submit from two independent devices, including the actual embed. Check that votes, hidden items and category changes propagate. The SSE stream contains only a change counter. Clients refresh the authorized snapshot after a change and fall back to polling. Participant voting is browser based.
- Run the full test suite with `TEST_DATABASE_URL` pointing at an **empty disposable** PostgreSQL database. The hosted tests create and clear tables. They refuse a database with an existing settings table. Run `python -m unittest discover -s tests -v`. The suite uses a synthetic signed OIDC identity and mock AI transport. Rehearse real sign-in, model quality, provider outages, load and restore before an event.
- Monitor without logging question bodies, OAuth codes, credentials or cookies. Suggested operator queries follow.

```sql
SELECT heartbeat, ai_enabled, calls, expired FROM runtime;
SELECT kind, count(*), min(due), count(*) FILTER (WHERE tries>=3) AS failed
FROM jobs GROUP BY kind;
SELECT created, subject, operation, question, action FROM audit ORDER BY created DESC LIMIT 20;
```

## Backup and recovery

Use the database provider's encrypted backups or run pg_dump in custom format to protected storage outside this repository. Restore into a separate empty database with pgvector available. Before exposing a restore, invalidate staff sessions, verify the retention deadline and ensure already deleted data cannot reappear. Keep external AI disabled until pending jobs are reviewed. Compare question totals, grouped requests and audit history. For rollback, stop writes and the worker, switch both services to a compatible release and verify readiness before resuming. Do not run an older schema against newer code.

## Continuous integration

[ci/verify.yml](../ci/verify.yml) is an inactive GitHub Actions template. The publishing token lacks workflow permissions. A maintainer with workflow access can activate it by moving the file to `.github/workflows/verify.yml` after review. It starts pgvector on PostgreSQL 17, runs the Python suite against a disposable database and builds the hosted image. Until activated, run the tests and image build locally.

## Feature completion and pilot configuration

The hosted application includes group answers, theme filters, frequency sorting, moderator summary edits, multilingual model instructions and theme sentiment labels. AI summary edits are preserved until the underlying questions change or an organizer regenerates the report. Sentiment represents the model's interpretation of a theme's supporting questions.

The existing event links and iframe work for hybrid meetings. Share the link in Zoom or Teams chat, or display the QR code on a meeting slide. Native Zoom/Teams apps require platform-specific app registration and authorization and are not part of this build. To run multiple events in parallel, deploy isolated Relay instances with separate databases, domains and staff access mappings. A shared multi-event organizer dashboard is not implemented.

Before a live event, configure the identity and AI services, review the model output against organizer-labeled examples, validate the real website embed, and test the agreed peak load. See the pilot acceptance criteria in the project scope. The hosted build and test fixtures can run without a paid model.

## Multi-event release
The staff directory at /dashboard creates and lists event rooms. PostgreSQL schema isolation preserves the original default event and gives each room its own questions, votes, job queue, groups and analysis. Staff roles are deployment-wide and intended for a single organizing team. The worker cycles through rooms. PURGE_AT currently applies to the default room only. Configure a separate retention procedure for additional rooms before collecting attendee data.

For Render, connect the repository and use render.yaml as a Blueprint. Add optional integration variables from .env.example to the web or worker service as described in the meeting integration guide. Configure a valid domain, approved OIDC app, staff role map and OpenAI key before enabling AI. Run python live_ai_check.py with the approved API key to verify a small synthetic sample. This uses five provider requests at most. Deployment and real provider evaluation require active accounts.

## Free Render demonstration

Create a separate Blueprint from render-demo.yaml. It provisions exactly one free web service and one free PostgreSQL 17 instance. The demo start script runs migrations before starting the web server and a colocated worker. The generated DEMO_ACCESS_KEY is stored in Render environment variables; use it at /login to open the organizer dashboard. The regular Google OIDC path remains available in the production configuration.

AI is off until OPENAI_API_KEY is configured and RELAY_AI=1 is set. The free demo can sleep between requests; background work may be delayed. The database expires after 30 days. Use synthetic rehearsal questions and export before expiration. This is a demo environment.

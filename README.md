# Relay | Live event Q&A

Relay lets in-person and remote attendees submit questions and vote in the same feed. Organizers can review categories, moderate submissions and publish answers.

**Phase 1 pilot** — The Python and SQLite app now includes optional OpenAI processing, duplicate review, linked theme summaries and CSV exports. The architecture document describes the longer-term deployment target.

- [Phase 1 scope and acceptance criteria](docs/Project-Scope.md)
- [Architecture and AI integration](docs/Relay-Architecture.html) — open the downloaded HTML file in a browser.

## Run locally

Use Python 3.10+ from the repository root.

```sh
python -m pip install -r requirements.txt
python server.py --open
```

Run the API checks with `python -m unittest discover -s tests -v`. The tests use a temporary database.


## Try it on Windows

1. Extract the ZIP if needed. Double-click **Start Relay.cmd**. Python 3.10+ is required. Keep the console open while running.
2. In **Event settings**, give the event a name. Choose **Share event** and open the audience view in a second tab. The organizer link in the console is private and changes on restart.
3. Submit a question such as “Where can I download the slides?” Choose In person or Virtual. The dashboard refreshes about every 2.5 seconds.
4. Click a category to filter, or change a question's category using its dropdown. Answer in writing or mark a spoken answer as answered. Reopening clears the written answer. Hide removes an item from the audience feed and statistics. It can be restored from Hidden.
5. Stop the server with Ctrl+C. Data stays in conference.sqlite next to server.py. For a new event, stop Relay and move that database to a private archive first. Never distribute your populated app folder.

## On the same trusted network

Stop the preview, then double-click **Start on WiFi.cmd**. Share only the attendee link or QR from Share event. LAN mode listens on all network interfaces using plain HTTP. Only use on a trusted private network. If prompted, allow Python on private networks only. Guest Wi-Fi may block communication between devices. If automatic address selection chooses the wrong network adapter, set RELAY_URL to the correct address including the port before launching. Test from a phone.

QR codes require Segno, installed on the original computer. On another machine install with `python -m pip install segno==1.6.6`. The link works without it.

## Remote attendees and website embedding

Local addresses are unreachable from the wider internet. For a small hosted pilot, run a single instance behind a managed HTTPS reverse proxy on a dedicated domain. The included Dockerfile expects a writable persistent volume mounted at /data. Set RELAY_URL to the public HTTPS origin, RELAY_KEY to a long random URL-safe secret stored privately, and route traffic to port 8765 (or set PORT). Use the public origin followed by /host#YOUR_SECRET for organizers. Keep console logs private because they contain the organizer link. Use / for attendees and /embed inside an iframe. Share event generates the HTML. The parent site must allow that iframe origin. Only serve over HTTPS for remote use.

Before a public rollout, add access controls and rate limiting at the proxy, review privacy and retention, and load-test with the expected crowd. The prototype uses Python's built-in HTTP server and polls the full feed. It is designed for small trials. Behind a proxy, the basic 120 writes per minute limit may apply across all visitors together. Anyone with the audience link can read and post immediately. Moderation happens after posting. Names are optional and unverified. Voting uses a browser identifier and cannot prevent determined repeat voting.

## Turn on AI for a test event

Local mode is the default. It uses English keywords, repeated terms and exact matches. In AI mode, submitted question text goes to OpenAI and can incur API costs. Use a project with appropriate access and monitor usage. Configure OPENAI_API_KEY in a server-side secret manager or environment, never in HTML or a committed file. Then launch from PowerShell in the same environment.

```powershell
$env:RELAY_AI = "1"
python server.py --open
```

The dashboard shows **AI enabled** when the provider is configured. A missing key leaves the app in local mode. Before a real event, submit synthetic questions and verify results. Stop and restart with RELAY_AI set to 0 to disable processing. Pending work from eligible submissions resumes when re-enabled.

- Only submissions made with the AI notice active are eligible. Existing and local-only questions stay local. Display names and visitor IDs are excluded from API payloads. Basic email and number masking cannot catch all personal details. The notice is informational. Determine any consent requirements before use.
- Each submission gets an immediate local category. The worker requests classification from GPT-5.4 nano. Uncertain results use General. Manual category changes take precedence.
- The worker compares text-embedding-3-small vectors in SQLite and asks GPT-5.4 mini to check the five closest candidates. Confirm or reject suggested pairs, or split a question out. Hiding a grouped question removes it from its group. Answer each submission individually.
- Summaries use GPT-5.4 mini on batches of up to 60 eligible questions. Inspect cited IDs before sharing. Findings from different batches may overlap. New submissions trigger a refresh, normally at most once per minute. Moderation invalidates old summaries. Resume failed work with Retry failed tasks after addressing the provider error.
- Use All visible CSV or Unanswered CSV to export the dashboard snapshot. The summary download contains the AI draft and evidence IDs.

## Pilot boundaries

Run one server process per database. The durable SQLite queue has a single background thread and three attempts per job. This first increment retains polling and SQLite. PostgreSQL, SSE, staff sign-in, budget enforcement, automatic retention cleanup, representative model evaluation and production load testing remain outstanding. Do not expose this development server directly to the public internet.

The OpenAI SDK uses [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) and [embeddings](https://developers.openai.com/api/docs/guides/embeddings). Responses requests set store to false. Review [provider data controls](https://developers.openai.com/api/docs/guides/your-data) before collecting questions.

# Relay | Live event Q&A

Relay lets in-person and remote attendees submit questions and vote in the same feed. Organizers can review categories, moderate submissions and publish answers.

**Hosted Phase 1** runs FastAPI, PostgreSQL with pgvector, staff OpenID Connect sign-in, live updates and a separate AI worker. The local SQLite preview remains available for offline use.

- [Meeting integrations](docs/Meeting-Integrations.md)
- [Hosted setup, configuration and operations](docs/Operations.md)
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

For remote access use the [hosted service](docs/Operations.md). Share the event's public HTTPS URL, or allow the event website through EMBED_ORIGINS and embed /embed. Staff use /host with their identity provider.

## Turn on AI for a local test event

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

The SQLite preview uses one process, polling and a local organizer link. Use the hosted service for staff sign-in and live updates. Both modes support optional AI, linked summaries, moderator review and CSV exports. Real provider quality, production traffic and deployment readiness still need validation for your event.

The OpenAI SDK uses [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) and [embeddings](https://developers.openai.com/api/docs/guides/embeddings). Responses requests set store to false. Review [provider data controls](https://developers.openai.com/api/docs/guides/your-data) before collecting questions.

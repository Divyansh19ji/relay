# Relay | Live event Q&A

Relay lets in-person and remote attendees submit questions and vote in the same feed. Organizers can review categories, moderate submissions and publish answers.

**Prototype status** — The current app uses Python, SQLite, keyword matching and polling. AI categorization, semantic duplicate detection and evidence-linked summaries are planned for Phase 1.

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

## How analysis works

English keywords in server.py assign the category with the most distinct matching words. Ties follow rule order and unmatched questions go to General. Counts reflect visible questions, not unique attendees. Recurring terms show up to eight words found in two or more visible questions after common words are removed. Selecting a term searches for that text. The app does not merge synonyms or send questions to an external AI service.

# Advanced

Everything beyond the basic one-click / one-command install: running from source,
configuration variables, the remote HTTP server (for ChatGPT and Claude.ai custom
connectors), Docker, the request model, and the full tool reference.

For basic install, see the [README](../README.md) and the [installation guide](installation.md).

## Requirements

- Python 3.11+
- `requests`, `beautifulsoup4`, `lxml`, `mcp`, `starlette`, `uvicorn`
- Optional: `playwright` for a login fallback when Ninova's form flow changes
  (`pipx install "itu-mcp[playwright]"` then `playwright install chromium`)

The one-click `.mcpb` bundle ships its own Python runtime and all of these, so it
needs nothing preinstalled.

## Configuration

Authenticated Ninova/OBS/Portal tools require two variables. Public OBS, campus,
announcement and library-catalog tools work without them:

```dotenv
NINOVA_USERNAME=your_username
NINOVA_PASSWORD=your_password
# Optional; mail tools fall back to the shared credentials above.
NINOVA_MAIL_USERNAME=your_email
NINOVA_MAIL_PASSWORD=your_mail_password
```

The server reads them from the process environment. It can also load `NINOVA_*`
variables from one `.env` file, without overriding variables already set in the
environment:

- If `NINOVA_ENV_FILE` is set in the process environment, that file is read and no
  other. Every `NINOVA_*` key in it counts, because you named the file yourself.
- Otherwise the `.env` in the current working directory is read, if there is one.
  Parent directories are not searched. So `cp .env.example .env` in a source
  checkout works when the server is started from that directory.

A `.env` that was only found in the working directory may set credentials, cache
lifetimes, pacing, `NINOVA_COMPACT_DEFAULT`, the session cookie settings and the
toolset variables. It may not set the security-relevant keys: `NINOVA_BASE_URL`,
`NINOVA_OBS_BASE_URL`, `NINOVA_LIBRARY_BASE_URL`, `NINOVA_MAIL_HOST`,
`NINOVA_MAIL_PORT`, `NINOVA_LIBRARY_CA_BUNDLE`, `NINOVA_LIBRARY_PROXY_URL`,
`NINOVA_STATE_DIR`, `NINOVA_ATTENDANCE_RULES`, `NINOVA_OBS_REGISTRATION_WRITES`,
`NINOVA_OBS_REGISTRATION_SUBMIT` and most remote transport
settings. Two switches can be moved in the stricter direction only:
`NINOVA_ALLOW_UPLOADS=0`, `NINOVA_OBS_CEREMONY_WRITES=0` and `NINOVA_REQUIRE_ELICITATION=1` are honoured, the
opposite values are not. An ignored key is named on stderr at startup (the value is
never printed). To use such a key, set it in the process environment, for example
in the `env` block of the MCP client, or name the file with `NINOVA_ENV_FILE`.
The reason is in [security.md](security.md#configuration-files).

`ITU_ARCHIVE_*` and `PREREQ_CROSSCHECK_*` are read from the process environment
only. They are never loaded from a `.env` file.

### Optional overrides

```bash
export NINOVA_BASE_URL="https://ninova.itu.edu.tr"   # default
export NINOVA_STATE_DIR="/absolute/path/to/.ninova_state"
export NINOVA_DISABLE_PLAYWRIGHT_FALLBACK="1"
export NINOVA_ENV_FILE="/absolute/path/to/.env"
export NINOVA_COURSE_CACHE_TTL_SECONDS="60"          # course list cache; 0 disables
export NINOVA_TRACKING_MAX_AGE_SECONDS="43200"       # tracking snapshot is stale after this (12h)
export NINOVA_REQUEST_DELAY_MS="120"                 # min gap between HTTP calls
export NINOVA_COMPACT_DEFAULT="0"                    # 1 = shrink heavy tool payloads by default
export NINOVA_SESSION_PERSIST="1"                    # cache cookies under NINOVA_STATE_DIR
export NINOVA_SESSION_MAX_AGE_SECONDS="43200"        # 12h default
export NINOVA_ALLOW_UPLOADS="1"
export NINOVA_REQUIRE_ELICITATION="0"                # 1/true/yes/on = refuse account writes unless the client can ask the user
export NINOVA_ALLOW_SENSITIVE_OUTPUT="0"             # 1 = let include_sensitive=true return unredacted ID, phone, address, names
export NINOVA_EXTRA_READ_DIRS=""                     # extra absolute directories read_resource_text(path=) may read
export NINOVA_EXTRA_DOWNLOAD_DIRS=""                 # extra absolute directories downloads may be written to
export NINOVA_MAX_DOWNLOAD_MB="200"                  # download_resource size limit in MiB
export NINOVA_EXTRA_SSO_HOSTS=""                     # extra exact itu.edu.tr hosts the sign-on redirect chain may pass through
export NINOVA_OBS_BASE_URL="https://obs.itu.edu.tr"  # OBS student portal
export NINOVA_OBS_JWT_TTL_SECONDS="1500"
export NINOVA_OBS_STUDENT_NUMBER=""                  # student record to open when OBS shows its identity page; default: the only active one
export NINOVA_OBS_PUBLIC_CACHE_TTL_SECONDS="3600"    # public catalog metadata
export NINOVA_PUBLIC_SCHEDULE_CACHE_TTL_SECONDS="60" # capacity/schedule reads
export NINOVA_ITU_PUBLIC_CACHE_TTL_SECONDS="300"     # directory/SKS/news pages
export NINOVA_LIBRARY_CACHE_TTL_SECONDS="300"
export NINOVA_MAIL_HOST="imap.itu.edu.tr"            # the only accepted host
export NINOVA_MAIL_PORT="993"                        # the only accepted port
export NINOVA_MAIL_TIMEOUT_SECONDS="15"
export ITU_ARCHIVE_BASE_URL="https://itu-ders.com/data"  # course archive
export ITU_ARCHIVE_CACHE_TTL_SECONDS="21600"         # archive regenerates about daily while its scraper runs
export PREREQ_CROSSCHECK_BASE_URL="<community pipe-delimited course feed URL>"
export PREREQ_CROSSCHECK_CACHE_TTL_SECONDS="21600"    # community prerequisite cross-check
```

The separate library patron account does not use the Ninova password:

```dotenv
NINOVA_LIBRARY_NAME=Surname, Name
NINOVA_LIBRARY_ID=student-number
NINOVA_LIBRARY_PIN=separate-library-pin
# Optional custom corporate CA; TLS verification is never disabled automatically.
# NINOVA_LIBRARY_CA_BUNDLE=/absolute/path/to/ca-bundle.pem
```

Username is usually your **İTÜ email** (e.g. `name@itu.edu.tr`), the same value you type on the central login page.

### Toolsets (choosing which tool groups are published)

The server has more than 100 tools, and an MCP client loads every tool's name, description and
schema at the start of each conversation. If you only use part of the server, publish
only the groups you need. Each tool belongs to exactly one group:

| Toolset | Tools | What it covers |
|---|---|---|
| `core` | 6 | Always on: `auth_status`, `refresh_session`, `get_digest`, `get_week_overview`, `list_toolsets`, `enable_toolset` |
| `ninova` | 10 | Ninova courses: dashboard, announcements, files, assignments, grades, upload, change tracking and deadlines |
| `files` | 5 | Read, crawl and download Ninova pages and files, text extraction, snapshots |
| `obs` | 13 | OBS student record: profile, grades, schedule, attendance, transcript |
| `registration` | 8 | OBS registration status, draft, elective groups, plan check |
| `portal` | 2 | Needs login: campus card, cafeteria menu, notifications, help tickets, cloud and mail quota |
| `planning` | 8 | GPA, relative grade, conflicts, degree plan, eligibility |
| `public` | 11 | Public OBS catalog: course search, schedules, prerequisites, exams, calendar, seat watch, calendar export |
| `campus` | 3 | No login: shuttle, directory, buildings, sports hours, announcements |
| `itu_sites` | 2 | No login: İTÜ Akademi staff profiles, part-time student jobs (yarizamanli) |
| `library` | 8 | Catalog search, availability, account, loans |
| `archive` | 4 | Course archive: history, instructors, fill rates, grade distribution |
| `kovan` | 9 | İTÜ Kovan file cloud: list, search, read, download, quota, shares; upload, folders, move, delete and public links (writes on by default, `NINOVA_KOVAN_WRITES=0` switches them off) |
| `mail` | 9 | İTÜ Mail: search, read, attachments; drafts, sending and moving after a preview (`NINOVA_MAIL_WRITES=0` switches these off) |
| `calendar` | 3 | Write exams, quizzes and deadlines into a CalDAV calendar (İTÜ webmail, iPhone) |
| `moodle` | 7 | Moodle courses, announcements and files; physics, chemistry and maths pool documents; physics pool record |
| `hocametre` | 2 | No login: instructor ratings from notkutusu.com |
| `ceremony` | 4 | OBS graduation ceremony: attendance, guests, tickets |

```bash
export NINOVA_TOOLSETS="all"                     # every group
export NINOVA_TOOLSETS="default,kovan,calendar"  # the default groups plus two
export NINOVA_TOOLSETS="ninova,obs,archive"      # publish only these groups
export NINOVA_DISABLED_TOOLSETS="library,mail"   # or: switch these off
```

- With neither variable set, the local server publishes 90 tools: `core`
  (diagnostics, `get_digest`, `get_week_overview`), `ninova`, `files`, `obs`, `mail`,
  `planning`, `moodle`, `registration`, `portal`, `public`, `campus`, `itu_sites`,
  `hocametre` and `archive`. Off by default: `library`, `kovan`, `calendar`, `ceremony`. Each tool's schema is sent to the model, and clients with a hard
  tool limit (VS Code Copilot 128, Windsurf 100, Cursor less) work better with fewer tools.
  `all` and `default` can be combined with group names. Earlier versions published every
  group; set `NINOVA_TOOLSETS=all` for that.
- `itu-mcp setup` registers Claude Code with `NINOVA_TOOLSETS=all`, because Claude Code loads
  tool definitions only when it needs them (tool search). Other clients get the default.
- The remote HTTP server keeps publishing every group it allows when neither variable is set.
- Both can be set together: `NINOVA_DISABLED_TOOLSETS` is applied after `NINOVA_TOOLSETS`.
- `core` is always on, so `auth_status` is available whatever you select.
  `NINOVA_DISABLED_TOOLSETS=core` is refused.
- Names are comma-separated and case-insensitive. An unknown name stops the server at
  startup with a message that lists the valid names; it is never ignored.
- The variables are read once at startup, from the environment or the `.env` file.
  Restart the server (or the MCP client) after changing them.
- To turn an off group on without a restart, the assistant can call `list_toolsets` and then
  `enable_toolset` with the group name. The server registers the group's tools and sends
  `notifications/tools/list_changed`; clients that support it show the new tools at once, others
  need a restart (or `NINOVA_TOOLSETS=default,<group>`). Groups in `NINOVA_DISABLED_TOOLSETS` cannot
  be enabled, write tools keep their own switches, and the change lasts until the server stops.
  Local stdio server only; the remote server already publishes every group it allows.
- Prompts and resources are not affected. A prompt can mention a tool from a group you
  switched off.

Check the result before starting a client:

```bash
itu-mcp --list-toolsets   # every group with its tool count and on/off state
itu-mcp --list-tools      # the tool names that will be registered
```

## Run

After installing the package, start the local stdio server:

```bash
itu-mcp
```

It waits silently because your MCP client talks to it over stdin/stdout. To run from a
source checkout without installing:

```bash
PYTHONPATH=src python3 -m ninova_mcp
```

## Remote HTTP server (ChatGPT / Claude.ai custom connectors)

ChatGPT (Developer Mode) and Claude.ai custom connectors cannot use a local stdio
server. They need a publicly reachable **Streamable HTTP** endpoint. Whoever can call
that endpoint can read the student's grades, schedule, profile and tickets, so run it
only on infrastructure you control:

```bash
export NINOVA_USERNAME="your_username"
export NINOVA_PASSWORD="your_password"
export NINOVA_REMOTE_API_KEY="$(openssl rand -hex 32)"   # required unless the bind is loopback
export NINOVA_PUBLIC_BASE_URL="https://itu-mcp.example.com"
export NINOVA_ALLOWED_HOSTS="itu-mcp.example.com"        # expected Host header values
export NINOVA_ALLOWED_ORIGINS="https://claude.ai,https://claude.com"
export NINOVA_REMOTE_MCP_PATH="/mcp-choose-a-long-random-text"   # optional, default /mcp
export NINOVA_REMOTE_HOST="127.0.0.1"                # default; a TLS reverse proxy forwards to it
export NINOVA_REMOTE_RATE_LIMIT="60"                 # max requests per window and client
export NINOVA_REMOTE_RATE_WINDOW_SECONDS="60"
export NINOVA_REMOTE_ENABLE_MAIL="0"                 # explicit opt-in for mail tools
export NINOVA_REMOTE_ALLOWED_TOOLS=""                # optional comma-separated allowlist
export NINOVA_REMOTE_TRUST_PROXY_HEADERS="1"         # only if genuinely behind a proxy
export NINOVA_REMOTE_TRUSTED_PROXY_HOPS="1"          # number of trusted proxies in front
itu-mcp-remote
```

Your connector URL is then `https://itu-mcp.example.com/mcp-choose-a-long-random-text`.
MCP requests must send `Authorization: Bearer <key>` or `X-API-Key: <key>`. OAuth is not
implemented: the API key is the secret. A hard-to-guess path is only an extra, it does
not replace the key.

### What the server refuses to start with

The server fails closed. It prints `error: ...` naming the variable to set and exits
with status 2 in these cases:

| Bind host (`NINOVA_REMOTE_HOST`) | `NINOVA_REMOTE_API_KEY` | `NINOVA_ALLOWED_HOSTS` or `NINOVA_PUBLIC_BASE_URL` | Result |
|---|---|---|---|
| loopback (default `127.0.0.1`, `localhost`, `::1`) | set | either | starts; key required; Host/Origin checked |
| loopback | unset | either | starts with a random one-time key printed to stderr; Host/Origin checked |
| not loopback (`0.0.0.0`, a LAN address, Docker) | set | set | starts; key required; Host/Origin checked |
| not loopback | unset | either | **refuses**: set `NINOVA_REMOTE_API_KEY` |
| not loopback | set | unset | **refuses**: set `NINOVA_ALLOWED_HOSTS` or `NINOVA_PUBLIC_BASE_URL` |

- **Loopback without a key.** Any other process or user on the same machine could
  otherwise call the endpoint. The server therefore generates a random key on each
  start and prints it once to stderr. Copy it into your client for a local test, or set
  `NINOVA_REMOTE_API_KEY` to keep one stable key. The generated key is not stored and
  changes on every start.
- **`NINOVA_REMOTE_REQUIRE_API_KEY=1`** refuses to start without a configured key on
  any bind, loopback included (no key is generated). `NINOVA_REMOTE_REQUIRE_API_KEY=0`
  is the default and is not an opt-out.
- **Host and Origin validation** (DNS-rebinding protection) is always on for the MCP
  path. On a loopback bind with nothing configured, the accepted Host values are
  `127.0.0.1`, `localhost` and `[::1]` with any port. If you set `NINOVA_ALLOWED_HOSTS`
  or `NINOVA_PUBLIC_BASE_URL`, only those values are accepted. A value must match the
  `Host` header exactly, including the port when the client sends one
  (`itu-mcp.example.com:8443`, or `itu-mcp.example.com:*` for any port). A request with
  another Host gets `421`, one with an unlisted `Origin` gets `403`.
- **`NINOVA_REMOTE_MCP_PATH`** must not be empty, `/`, `/healthz` or a path under
  `/healthz`, and may only contain letters, digits and `. _ ~ -` in segments separated
  by single slashes. Anything else is a startup error.

Two opt-outs exist. Each one prints a loud warning on every start. Do not use them on
a server that is reachable from the internet:

| Variable | Effect |
|---|---|
| `NINOVA_REMOTE_ALLOW_UNAUTHENTICATED=1` | Start without any API key (no key is generated). Anyone who can reach the port can read the student's data. Ignored when `NINOVA_REMOTE_REQUIRE_API_KEY=1`. |
| `NINOVA_DISABLE_DNS_REBINDING_PROTECTION=1` | Do not check the `Host` and `Origin` headers. Also lifts the allowed-hosts requirement for a non-loopback bind. |

### Endpoints

- `POST/GET/DELETE <NINOVA_REMOTE_MCP_PATH>`: MCP. Needs the key.
- `GET /`: returns `{"name": "itu-mcp", "status": "ok"}`.
- `GET /healthz`: liveness, returns `{"ok": true}` without contacting any university
  system.

`GET` and `HEAD` on exactly `/` and `/healthz` are the only requests served without the
key. Every other path and method, including unknown paths, needs the key and is rate
limited. The two status routes do not reveal the MCP path, the version, the state
directory or any setting. Those are printed to stderr at startup instead.

`NINOVA_HEALTHZ_CHECK_AUTH=1` makes `/healthz` also report whether the stored
credentials can log in (`{"ok": ..., "authenticated": ...}`, status `503` when they
cannot). Because the route is public, the result is cached for
`NINOVA_HEALTHZ_AUTH_CACHE_SECONDS` (default 60, minimum 5), failures included, so
probes cannot trigger more than one login check per interval. The check runs in a worker
thread and never at the same time as a tool call.

### Rate limiting

Default 60 requests per 60 seconds per client address, for everything behind the key.
The two status routes have a separate bucket with the same limits, so health probes and
MCP traffic do not use up each other's budget. Requests with a wrong or missing key
count too. Disable with `NINOVA_REMOTE_DISABLE_RATE_LIMIT=1` if needed. The limiter is
in memory and per process: run a single worker.

The client address is the connecting socket's IP unless
`NINOVA_REMOTE_TRUST_PROXY_HEADERS=1` is set. Turn that on only if a real reverse proxy
sits in front of the server and the server cannot be reached around it. The address is
then taken from `X-Forwarded-For` counting from the right: each proxy appends the address
it received the request from, so the entries on the left are whatever the client sent.
`NINOVA_REMOTE_TRUSTED_PROXY_HOPS` (default `1`) is the number of trusted proxies in
front of the server. With `1` the last entry is used, with `2` the second from last (for
example a CDN in front of your own proxy). If the header is missing, has fewer entries
than that, or the entry is not an IP address, the socket IP is used. Without the
setting, every client behind the same proxy shares one bucket.

`itu-mcp-remote` starts uvicorn with its own proxy-header handling switched off, so
`X-Forwarded-For` is read only by the rule above. If you start the app yourself with
`uvicorn ninova_mcp.remote:app`, pass `--no-proxy-headers` as well.

### Tool selection

The toolset variables above (`NINOVA_TOOLSETS`, `NINOVA_DISABLED_TOOLSETS`) also apply to
the remote server, and they can only narrow its tool list. Tools that are never served
remotely stay excluded, mail tools still need `NINOVA_REMOTE_ENABLE_MAIL=1`, and
`NINOVA_REMOTE_ALLOWED_TOOLS` is applied last: naming a tool from a switched-off toolset
there is a startup error, and if you set it, list `auth_status` yourself to keep it.
`submit_assignment` and `obs_save_registration_draft` are never served over HTTP. No
variable changes that, `NINOVA_OBS_REGISTRATION_WRITES=1` included.

> **Privacy warning:** a hosted remote server means whoever uses it sends their İTÜ
> credentials to *your* server. Prefer the local stdio setup for anyone but yourself.

## Docker

The image listens on `0.0.0.0` inside the container, so the rules for a non-loopback
bind apply: without `NINOVA_REMOTE_API_KEY` and without `NINOVA_ALLOWED_HOSTS` or
`NINOVA_PUBLIC_BASE_URL` the container prints the missing variable and exits with
status 2. It runs as the unprivileged user `itumcp` (uid 10001) and keeps its state
(session cookies, snapshots, tracking state) in the volume `/data`.

```bash
docker build -t itu-mcp .
docker run --rm -p 127.0.0.1:8000:8000 \
  -v itu-mcp-state:/data \
  -e NINOVA_USERNAME="your_username" \
  -e NINOVA_PASSWORD="your_password" \
  -e NINOVA_REMOTE_API_KEY="replace-with-long-random-secret" \
  -e NINOVA_PUBLIC_BASE_URL="https://your-public-domain.example.com" \
  -e NINOVA_ALLOWED_HOSTS="your-public-domain.example.com" \
  -e NINOVA_REMOTE_MCP_PATH="/mcp-choose-a-long-random-text" \
  itu-mcp
```

`-p 127.0.0.1:8000:8000` publishes the port on the host's loopback only, for a TLS
reverse proxy on the same host. If you mount a host directory instead of a named
volume, make it writable for uid 10001. To test the container directly with
`http://localhost:8000`, add `localhost:8000` to `NINOVA_ALLOWED_HOSTS`.

## Request model

Ninova is classic ASP.NET WebForms. This server prefers request-level access to Ninova's
own routes such as `/Sinif/<id>.<id>/Notlar`, `/MesajPanosu`, `/Yoklama`, and
`/UzaktanEgitim`. For interactive actions Ninova uses same-page form `POST` requests with
`__VIEWSTATE`, `__EVENTTARGET`, and related WebForms fields rather than a clean JSON API.

## Exposed tools

- `auth_status` — check whether credentials exist and a fresh Ninova session can be created.
- `mail_status` — verify the read-only IMAPS connection and return inbox counts.
- `mail_list_inbox` — list bounded message headers and UIDs without changing unread state.
- `mail_list(kind="sent")` — list saved sent-message headers and UIDs from the server's sent folder.
- `mail_read(mode="message")` — read one bounded text body and attachment metadata with `BODY.PEEK`.
- `mail_get_attachment` — inspect one size-limited PDF, JPEG, or PNG attachment in memory.
- `refresh_session(force=false)` — test the session and sign in only when it is dead; `force=true` always
  signs in. A failure is a result with `error_code`, `retry_after_seconds` and `old_session_still_valid`;
  the old session is kept until a new one works.
- `get_dashboard` — read `/Kampus1` and summarize sections, recent items, and courses.
- `list_courses` — return the discovered courses from the dashboard (TTL-cached; `refresh` bypasses cache).
- `get_course(section="announcements")` — announcements for a course (code, title, path, or URL).
- `get_course(section="class_files")` — structured entries from `Sınıf Dosyaları`, optionally recursive.
- `get_course(section="lesson_files")` — structured entries from `Ders Dosyaları`, optionally recursive.
- `get_course(section="assignments")` — assignments; `include_details` (default true) fetches each detail/upload page.
- `get_course(section="info")` — structured data from `Sınıf Bilgileri`.
- `get_course(section="sections")` — the course routes exposed on the course home page.
- `get_course(section="grades")` — structured data from `Notlar`.
- `get_course(section="message_board")` — topics from `Mesaj Panosu`, optionally with thread details.
- `get_course(section="attendance")` — structured data from `Yoklama`. The grid prints 0 both for an absence
  and for a session nobody has entered, so each week carries `not_entered`: true for a week that
  has not started, for the run of weeks without any 1 at the end of the grid, and for a week the
  page itself labels as not entered. Such weeks are never absences.
- `get_course(section="remote_learning")` — structured data from `Uzaktan Eğitim`.
- `get_course(section="overview")` — combined live or tracked overview of a course (`include_assignment_details` default false).
- `get_dashboard_feed(kind="announcements")` — announcements from `/Kampus?1/Duyurular`.
- `get_dashboard_feed(kind="assignments")` — assignments from `/Kampus?1/Odevler` (`include_details` default true).
- `sync_all_courses` — snapshot every visible course and detect changes (`include_assignment_details` default false for speed).
- `get_updates`: recently detected changes from the local tracking state, 30 by default. A change
  carries only the fields that differ. `summary=true`
  returns `change_summary` (a headline and short Turkish lines grouped by course) instead of
  the raw records; `since` takes an ISO date. `sync_all_courses` returns the same summary
  for the changes it just found.
- `get_upcoming_deadlines` — upcoming assignment deadlines with their accepted file types. Reads Ninova
  again (announcements, assignments, grades and files) when the stored data is over 30 minutes old. Courses whose
  stored class info names an older term than the newest tracked course (old internship classes)
  are left out and listed in `excluded_past_term_courses`; `include_past_terms=true` keeps them.
  `sync_all_courses` skips rereading those courses the same way (`skipped_past_term_courses`).
  When OBS can be read, a class whose CRN and code are both missing from this term's registered
  courses is skipped as well, from the first sync on (`signal: "obs_registration"`,
  `obs_registration_check`); such a class is also left out of the deadlines. When OBS cannot be
  read, a course whose term is unknown, for example on its first sync, is always read.
- `get_digest(since, days, refresh, include_mail, include_past_terms)`: one call instead of about
  18. `changes` comes first and lists what changed since the previous digest: new grades (Ninova,
  OBS letter and midterm, physics pool), new and edited announcements (Ninova and Moodle, edits
  with a capped added/removed line diff; Ninova shows no edit date on announcements and its list
  page shows only an announcement's first lines, so an edit is found by comparing that text with
  the previous digest and, for edits further down, by the notification mail Ninova sends
  ("... başlıklı duyuruyu düzenledi"): the announcement is then read in full and diffed with the
  full text stored at its previous edit; the first time, the result has a `note` and no diff.
  This needs the `mail` group), changed deadlines (`previous_due` -> `due`), newly
  entered attendance, new and edited assignments with their accepted file types, new class files and
  new Turnitin digital receipts (from mail headers only).
  The current summary follows. Each source is read on its own; `sources` gives `ok`, `partial`,
  `error`, `skipped` (no registered FIZ course, so the physics pool is not read) or
  `switched_off` per source. The headline names the sources that failed or were read in part. A failing
  source keeps its previous snapshot entries and its own window (`last_read_at`), so what arrived
  while it was failing is reported by the next digest that can read it.
  Ninova is read again when the stored data is over 30 minutes old or when Ninova mailed about a
  course since; `refresh=true` always does. Sources are read in parallel and the answer comes after
  40 seconds at most: a source that is not finished says `timeout`. What the digests of the last hour
  reported is repeated in `earlier_changes`, for a client that timed out before the answer came.
  The first call stores a baseline only. The snapshot is `<state>/digest-state.json`, written
  owner-only. Not served on the remote HTTP transport, since it reads mail.
- `search_content(query, course, kinds, limit, offset)`: search the local index of content
  that was already fetched (see "Local search index" below). Makes no request.
- `read_page`: read and structure any Ninova HTML page. Like every tool that takes a URL
  or path, it accepts the Ninova host only.
- `crawl_course` — inventory internal pages and downloadable resources inside a course.
- `download_resource`: download a file or page response into the downloads directory.
- `read_resource_text`: extract plain text from a PDF/DOCX/PPTX/TXT (PPTX: slide text and speaker notes, one block per slide) (URL, or a path inside the
  downloads directory) for the LLM.
- `get_assignment_upload_slots` — list file slots / fill status on an assignment upload page.
- `submit_assignment` — upload a **local** file to one slot (requires `confirm=true`; dry-run otherwise).
- `page_snapshot(mode="save")` — save a structured snapshot of a page for later tracking.
- `page_snapshot(mode="diff")` — compare the current page against a stored snapshot.

Many list/overview tools accept `compact=true` to shrink long fields (or set `NINOVA_COMPACT_DEFAULT=1`).

### Reduced results and `include_raw`

Tools that pass OBS data on return the answer in reduced form by default:

- the envelope of a successful OBS answer (`statusCode`, `resultCode`, `resultMessage`) is left out; a failed answer keeps it, and so does a result code that says more than "success";
- a label OBS sends in Turkish and English is given once, in Turkish (course titles keep both when they differ);
- a term or course the result already states is not repeated on every row;
- a summary is returned without the payload it was built from.

A reduced result carries a short `raw_available` field. Passing `include_raw=true` returns what was left out: `graduation` in `obs_get_graduation_remaining`, `kayit_durumu` and `ders_kayit_durumu` in `obs_get_registration_status`, `schedule` in `obs_get_schedule`, the completed-course history and rule tree in `explain_course_eligibility`, `links` and `page.headings` in `get_dashboard`, and the unreduced rows in the other `obs_*` record tools.

`include_raw` and `compact` are independent. `include_raw` decides what a result holds; `compact` then shortens long texts and lists of whatever it holds.

### Assignment upload safety

- `submit_assignment` without `confirm=true` only returns a preview (no network POST of the file).
- Set `NINOVA_ALLOW_UPLOADS=0` to disable uploads entirely.
- Remote HTTP transport does **not** expose upload tools (local stdio only).
- Always verify the target course/assignment/slot with the user before `confirm=true`.
- The upload page must be `https://ninova.itu.edu.tr/Sinif/<id>.<id>/Odev/<id>/OdevGonder`
  (an assignment detail URL is completed to it), and its form must post back to the same
  assignment's upload page. The preview and the result carry `form_url` and
  `file.sha256`. The file is read once, before the confirmation dialog, and those bytes
  are what is sent.

### Local search index

`search_content` answers "is X mentioned anywhere in this term's material" from a local
SQLite file, `<NINOVA_STATE_DIR>/search.sqlite3`. It never contacts Ninova and needs no login.

- What fills it: `sync_all_courses` indexes announcements, assignments, message board topics
  and file names from the snapshots it stores; `read_resource_text` and `download_resource`
  index the text of the file they handled (one entry per PDF page). A file that was never
  read or downloaded is found by its name only. No extra request is made for the index.
- Matching folds Turkish letters and capitals (`sinav` finds `SINAV`, `sınavda`); words of
  four or more letters match as prefixes. Every word must match; when nothing does, the
  search is repeated for any word and the result says `matched: "any"`. `engine` is `fts5`,
  or `scan` on an SQLite build without FTS5.
- Privacy: the index holds course content (announcement and assignment text, file text) in
  plain text on this computer, with the same owner-only protection as the rest of the state
  directory. Nothing in it is sent anywhere. It cannot be read through
  `read_resource_text(path=...)`. Documents of a course that leaves the course list are
  removed at the next sync, and the stored text is capped at about 200 MB (oldest first).
- To clear it, stop the server and delete `search.sqlite3`; the next sync rebuilds it. There
  is no tool for this (`SearchIndex.clear()` in `search_index.py` does the same from code).

### Local files and URLs

- URL and path arguments (`read_page`, `download_resource`, `read_resource_text`,
  `page_snapshot(mode="save")`, `page_snapshot(mode="diff")`, `crawl_course`, the assignment tools) accept
  `https://ninova.itu.edu.tr/...` or a Ninova path. Other İTÜ hosts are refused; use the
  dedicated OBS, portal and help desk tools for those.
- `download_resource(output_dir=...)` and `obs_download(kind="transcript", output_dir=...)` take
  a directory inside `<NINOVA_STATE_DIR>/downloads` (a relative name is a subdirectory
  of it). To save elsewhere, list the directory in `NINOVA_EXTRA_DOWNLOAD_DIRS`.
- `read_resource_text(path=...)` takes a path inside the downloads directory, or a bare
  file name. To read elsewhere, list the directory in `NINOVA_EXTRA_READ_DIRS`.
- Both variables take absolute directories separated by `;` on Windows and `:`
  elsewhere, for example `NINOVA_EXTRA_READ_DIRS="C:\Users\me\Dersler;D:\Notlar"`.
  The state directory's own files are never readable or writable through these tools.
- A downloaded file whose type runs code when opened gets `.download` appended to its
  name, and the result says so (`filename_neutralised`). Downloads above
  `NINOVA_MAX_DOWNLOAD_MB` (default 200) are refused.
- `include_sensitive=true` on `obs_get(kind="profile")`, `obs_get(kind="contacts")` and
  `portal_get(kind="help_ticket")` returns unredacted data only when `NINOVA_ALLOW_SENSITIVE_OUTPUT=1`
  is set. Without it the result stays redacted and carries
  `sensitive_output: "disabled_by_operator"`.
- If login starts failing with "URL is not allowed" for an `itu.edu.tr` host, İTÜ has
  added a host to the sign-on redirect chain. Add that exact host to
  `NINOVA_EXTRA_SSO_HOSTS` (comma separated).

### Confirmation dialogs (elicitation)

`submit_assignment` and `obs_save_registration_draft` ask the user to confirm through the
MCP client itself, just before anything is sent. This is in addition to `confirm` and
`allow_replace`, which stay required.

- Client supports elicitation: a Turkish dialog lists exactly what will be uploaded or
  saved. The result contains `confirmation.method = "elicitation"`. If the user declines
  or closes the dialog, nothing is sent and the result has
  `status: declined_by_user` or `cancelled_by_user`.
- Client does not support elicitation: behaviour is unchanged and the result contains
  `confirmation.method = "argument_only"`.
- `NINOVA_REQUIRE_ELICITATION=1` (also `true`, `yes`, `on`): clients without elicitation
  are refused with `status: elicitation_required`. Default is off. An unrecognised
  value is an error and no write goes through.
- `NINOVA_DISABLE_ELICITATION=1` (also `true`, `yes`, `on`): explicit opt-in to skip MCP
  elicitation and fall back to `confirmation.method = "argument_only"` on CLI clients that
  declare form elicitation without rendering a prompt (for example Antigravity CLI
  `agy` 1.6.2). Blocked from auto-discovered `.env` files, default off, and never overrides
  `NINOVA_REQUIRE_ELICITATION=1` (when both are set, writes are refused).

Other tool calls on the same server wait while a dialog is open, because tool calls are
handled one at a time.

### Progress notifications

Four tools make many requests and can run for tens of seconds: `sync_all_courses`,
`crawl_course`, `course_prerequisites(mode="graph")` (the postrequisite scan reads every branch
table on a cold cache) and `obs_get_elective_group` (spaced OBS checks). When the client
sends a `progressToken` with the call, they emit `notifications/progress` while they
run, with a short Turkish message naming the current step:

| Tool | `progress` / `total` |
| --- | --- |
| `sync_all_courses` | courses finished / courses to sync |
| `course_prerequisites(mode="graph")` | branch tables read / branches to scan |
| `obs_get_elective_group` | two read steps, then one step per checked section |
| `crawl_course` | pages read, no total (the page count is not known in advance) |

Without a progress token nothing is sent. These six tools run in a worker thread so the
notifications and the dialog answer can travel while the tool is still working; all
other tools run as before. On the remote HTTP transport the server answers each call
with a single JSON response, so progress only reaches a client that keeps the optional
server-to-client stream open.

### Searching and organizing mail

- `mail_list(kind="folders")`: every folder with its role and counts.
- `mail_search`: text, sender, recipient, subject, date range, unread, flagged and
  attachments, in one folder or `ALL` (every folder except trash, junk and drafts). It goes
  back to the oldest message on the server and pages with `next_offset`.
- `mail_read(mode="thread")`: a whole conversation, received and sent messages together.

### Writing mail

Three tools change the mailbox. They are on by default; `NINOVA_MAIL_WRITES=0` switches them
off. They are never offered by the remote HTTP server. `NINOVA_MAIL_DISPLAY_NAME` sets the
sender name.

- `mail_save_draft`: saves a new message, reply or forward in Drafts. Nothing is sent.
- `mail_send`: the first call returns a preview and a `confirmation_code` computed from the
  exact recipients, subject, text and attachments. Only a second call with `confirm=true`
  and the same code sends, so a message changed after the preview is refused. Clients with
  elicitation support also show the user a dialog; `NINOVA_REQUIRE_ELICITATION=1` refuses to
  send without one. The same message is not sent twice within ten minutes, and a connection
  lost while sending is reported as `uncertain` instead of being retried.
- `mail_update`: mark read or unread, flag, move or trash. Moving asks first. Nothing is
  deleted permanently.

Mail goes out through `smtp.itu.edu.tr:587` with STARTTLS and a verified certificate. Hidden
files, key files and executables cannot be attached.

Both writing tools take `html` for a formatted version next to the plain text, and
`inline_images` for PNG, JPEG or GIF files shown with `src="cid:<file name>"`. Images placed
in the mail this way are not blocked by the recipient's mail program, unlike linked ones.

For your own `html`, `signature=true` appends the OBS signature. It cannot be combined with
`formatted=true`, which already has it.

`formatted=true` does this for you: the text goes into a card with the İTÜ logo and a
signature built from your OBS record (name, department, student number, İTÜ address). The
logos come from İTÜ's official corporate identity pack, downloaded from `www.itu.edu.tr` on
the first formatted mail and kept under `downloads/mail-assets`; if the download fails, the
card is sent without them. OBS has no personal website, so add one with
`NINOVA_MAIL_SIGNATURE_WEBSITE` or `{"website": "https://..."}` in
`~/.ninova_state/mail-signature.json`; only `https://` addresses are used. The server asks
the assistant to offer this choice before the first preview of a new message.

### Writing to OBS

These tools change the OBS account. None of them is offered by the remote HTTP server,
whatever the variables say.

| Variable | Default | Tools |
| --- | --- | --- |
| `NINOVA_OBS_REGISTRATION_WRITES` | off for saving, on for deleting | `obs_save_registration_draft` needs `=1`. `obs_delete_registration_draft` works unless `=0`. |
| `NINOVA_OBS_REGISTRATION_SUBMIT` | off | `obs_submit_course_registration` (real add/drop) needs `=1`. |
| `NINOVA_OBS_CEREMONY_WRITES` | on | `obs_set_ceremony_attendance`, `obs_add_ceremony_guest`, `obs_delete_ceremony_guest`; `=0` switches them off. |
| `NINOVA_OBS_PROFILE_WRITES` | on | `obs_save_contact`, `obs_delete_contact`, `obs_sync_profile_photo`; `=0` switches them off. |

The switches accept `1/true/yes/on` and `0/false/no/off`, except the two opt-ins
(`NINOVA_OBS_REGISTRATION_WRITES` for saving, `NINOVA_OBS_REGISTRATION_SUBMIT`), which need
exactly `1`. Any other value refuses the write.

Every tool above except `obs_save_registration_draft` works in two steps. The first call reads
the current state and sends nothing; it returns a preview and a `confirmation_code`. Only a second
call with `confirm=true` and that code writes. The code is tied to the arguments and to the
state it was computed from, so a changed draft, course list or guest list makes it stale, and a
code from an earlier server process never matches. Clients with elicitation support also show
the user a dialog. The request is sent once, never retried, and then checked with a fresh read:
the result is `completed`, `rejected`, `uncertain` (and `partial` for add/drop). An uncertain
result must not be resent before the user checks OBS.

- `obs_delete_registration_draft`: deletes the whole saved draft of the active term. It does not
  register or drop courses.
- `obs_submit_course_registration`: really registers (`add_crns`) and drops (`drop_crns`) courses,
  up to 12 each. It sends exactly what OBS's add/drop page sends (`{"ECRN": [...], "SCRN": [...]}`)
  and takes the term and the add/drop permissions from the same registration time check. The
  result has OBS's answer per CRN and a readback of the registered course list.
- `obs_set_ceremony_attendance`, `obs_add_ceremony_guest`, `obs_delete_ceremony_guest`: only while
  OBS accepts ceremony applications. Guest names go only to OBS and are not logged.
- `obs_save_contact` adds a contact entry or changes one (`contact_id`), `obs_delete_contact` removes
  one. Values are checked the way the OBS page checks them (digits for phones, e-mail and web
  address patterns) and go only to OBS.
- `obs_sync_profile_photo`: the profile page's "update photo" button; OBS fetches the photo again
  from İTÜ's records. Nothing is uploaded.

Reads that need no switch: `obs_recheck_registration_draft` (reruns OBS's check on the saved
draft; it does not change its CRNs), `obs_get_registration_draft(view="crns")`, `obs_get(kind="contact_types")`,
`obs_get(kind="graduation_ceremony")` (guest names only with `include_guests=true`) and
`obs_get_ceremony_guest_ticket`.

### İTÜ Kovan file cloud

The `kovan` toolset reads and changes the student's files on `kovan.itu.edu.tr`, the
university's ownCloud/Nextcloud-style file cloud (version 11.1.0). It signs in with HTTP Basic
authentication: the İTÜ username (the part of `NINOVA_USERNAME` before `@`) and
`NINOVA_PASSWORD`. WebDAV paths use the account id from the OCS `cloud/user` endpoint, which
is not the username; it is looked up once per session. Paths are always inside the student's
own files; `..`, `.`, backslashes, URLs and control characters are refused before any request.
All Kovan tools stay on the local stdio server; the remote HTTP server never offers them.

Reading:

- `kovan_browse(mode="list")`: a folder's items (name, path, type, size, modified, etag), or one item with `depth=0`.
- `kovan_browse(mode="search")`: names containing a text. Kovan answers WebDAV SEARCH with 501, so folders are
  walked with Depth 1 PROPFIND requests, at most 60 folders, 8 levels and 50 results.
- `kovan_info(kind="quota")`: used and free space. A negative free value from the server means unknown.
- `kovan_read_file`: the text of a PDF, DOCX, PPTX or text file up to 25 MiB, read in memory.
- `kovan_download`: saves a file under `downloads/kovan` in the state directory, with the same
  name rules as `download_resource`.
- `kovan_info(kind="shares")`: the student's shares. Link passwords (and their hashes) are never returned.

Writing. On by default, like mail; `NINOVA_KOVAN_WRITES=0` switches all five off:

- `kovan_upload`: one file from the server's downloads directory (`~/.ninova_state/downloads` by
  default), up to 100 MiB. Files anywhere else are refused; copy the file there first. Hidden files, key files and executables are
  refused, as for mail attachments. An existing file is replaced only with `overwrite=true`.
- `kovan_create_folder`, `kovan_move` (also renames; never replaces an existing item).
- `kovan_delete`: Kovan moves the item to its trash bin, where it can be restored from the web page.
- `kovan_create_share_link`: a public read-only link. Anyone who has the link can open the item
  until it expires (7 days by default, at most 90), optionally with a password.

Each write first returns a preview and a `confirmation_code`; only a second call with
`confirm=true` and that code acts, after the client's confirmation dialog when it has one.
Writes are sent once and never retried; a connection lost during one is reported as
`uncertain`. Reads (GET, PROPFIND) are retried after a network or gateway error.

### Mail reading scope

Mail tools select `INBOX` or the existing sent folder with `readonly=True` and fetch
content with `BODY.PEEK`. `mail_search` opens other folders the same way. Use
`mailbox="SENT"` for a UID from `mail_list(kind="sent")`, and the returned `mailbox` for one from
`mail_search`. The default is `INBOX`. Sent-folder
discovery uses the IMAP role or a known existing name, including ITU's `sent-mail`.
If discovery is ambiguous, set `NINOVA_MAIL_SENT_MAILBOX` in the process environment
or an explicitly chosen environment file to the existing folder's display name.
Listings use descending UID order, reflecting the order messages
were added to that folder. Only copies saved on the IMAP server are available.
The reading tools cannot send, delete, move, flag, or mark messages as read. Attachment
inspection accepts bounded PDF, DOCX, PPTX, TXT, CSV, MD, JPEG and PNG data and never executes files. Remote HTTP keeps all mail tools
disabled unless `NINOVA_REMOTE_ENABLE_MAIL=1`; `NINOVA_REMOTE_ALLOWED_TOOLS` can further narrow
the published tool set.

## Notes

- Sessions are created by the normal login flow. With `NINOVA_SESSION_PERSIST=1` (default),
  cookies are saved under `NINOVA_STATE_DIR/session.json` so restarts avoid a full login
  until the session expires (`NINOVA_SESSION_MAX_AGE_SECONDS`, default 12h). The server
  still retries once with a fresh login if Ninova redirects to the login page.
- The course list is cached in process memory (`NINOVA_COURSE_CACHE_TTL_SECONDS`, default 60s)
  so repeated `list_courses` / `_resolve_course` calls do not re-hit the dashboard every time.
- HTTP calls are spaced by `NINOVA_REQUEST_DELAY_MS` (default 120ms) to avoid hammering Ninova
  during bulk syncs.
- When a list parser returns zero items but the page still has content, tools may include a
  `parse_warning` field so the model can tell “empty” from “markup changed”.
- Downloads go to `~/.ninova_state/downloads`; snapshots and tracking state live under
  `~/.ninova_state/` unless `NINOVA_STATE_DIR` is set. Other download or read
  directories need `NINOVA_EXTRA_DOWNLOAD_DIRS` / `NINOVA_EXTRA_READ_DIRS`. Session,
  tracking and seat-watch files are written owner-only on Linux and macOS; see
  [security.md](security.md#data-stored-locally) for what applies on Windows.
- In-memory caches keep at most 2048 entries each. Past that, expired entries are
  dropped first and then the oldest ones.
- The remote HTTP entrypoint uses the official Python MCP SDK's Streamable HTTP support.
- CLI: `itu-mcp --version`, `--check-auth`, `--list-tools`, or no args for the stdio server.
- **OBS** tools are prefixed with `obs_`. They reuse the same İTÜ username/password (SSO),
  open `obs.itu.edu.tr/ogrenci/`, fetch a JWT from `/ogrenci/auth/jwt`, and call
  `/api/ogrenci/...` JSON endpoints. Profile/contact tools redact ID numbers, e-mail, phone, address and birth details by default
  and list the hidden fields in `redacted_fields`;
  `include_sensitive=true` needs `NINOVA_ALLOW_SENSITIVE_OUTPUT=1`.

### OBS tools

- `auth_status(service="obs")` — JWT / SSO readiness
- `obs_get(kind="profile")` / `obs_get(kind="programs")` / `obs_get(kind="semesters")`
- `obs_get_registration_status` / `obs_get(kind="advisor")` / `obs_get(kind="internships")` / `obs_get(kind="contacts")`
- `obs_list_registered_courses` — registered classes for a semester
- `obs_get_course_grades` / `obs_get_attendance` — per class (`sinifId` or course code)
- `obs_get_schedule` — weekly + final calendar
- `obs_get_graduation_remaining` — remaining courses / debts
- `obs_download(kind="transcript")`: save transcript PDF under the downloads directory (`obs/` by
  default); it writes to disk, so like `download_resource`/`page_snapshot(mode="save")` it is not exposed
  by the remote HTTP transport

#### More OBS student pages

These read the remaining student endpoints of the OBS SPA (all `GET`; paths taken from the
SPA's own JavaScript). Free text OBS sends is marked untrusted.

- `obs_get(kind="registration_history", limit?, include_time_check?)` — add/drop request history
  (`Sinif/DersKayitIstekleri`), newest first; per CRN `ok`, and for a refused CRN the OBS
  `result_code` with its meaning. The student's identity number is never returned.
  `include_time_check` adds `Takvim/KayitZamaniKontrolu` as OBS sends it.
- `obs_get(kind="announcements", announcement_id?, english?, limit?)` — OBS's own notices
  (`Duyuru/Liste/{tr-tr|en-US}/duyuru`, `Duyuru/Detay/{id}`), HTML turned into text.
  `get_digest` also reads them as the `obs_announcements` source.
- `obs_get(kind="course_surveys", semester?, course?)` — course evaluation survey links of a term
  (`sinif/SinifAnketBilgileri/{termId}`) joined to the registered courses by CRN. OBS does not
  say whether a survey was already filled in.
- `obs_get(kind="academic_calendar", calendar_type?, semester?)` — the signed-in calendar
  (`Takvim/AkademikTakvimTipiListesi`, `Takvim/DonemListesi/{typeId}`,
  `Takvim/AkademikTakvimDetay/{termId}`).
- `obs_get(kind="portal_status")` — OBS menus closed right now (`KapaliMenuListesi`) with the tool
  that reads the same data, extra process links (`SurecYonetimiYetkiKontrol`) and the
  student's roles from `OgrenciYetkiListesi` (role and program level only; no numbers or ids).
- `obs_get(kind="graduation_ceremony")` — ceremony application window, attendance answer, places and
  guest count (`MezuniyetToreni/BasvuruDonemi`, `KatilimDurumu`, `MekanListesi`,
  `MisafirListesi`); guest names and tickets are not returned.
- `obs_get(kind="elective_group_courses", group_id)` — courses of an elective group (`GrupDersBilgi/{id}`),
  a plain read unlike `obs_get_elective_group`.
- `obs_download(kind="microcredential", output_dir?)` — saves `Belgeler/MikroKrediOnizleme` as a PDF,
  like the transcript tool (local only).
- `obs_get_graduation_remaining(program="primary"|"secondary")` reads
  `BirincilMezuniyetimeNeKaldi` / `IkincilMezuniyetimeNeKaldi` (double major, minor), and
  `obs_get_course_grades(include_distribution=true)` adds `Sinif/SinifNotDagilimi/{termId}/{crn}`.

Not exposed: `OgrenciFotograf` and `FotografSync` (photo bytes; the sync call changes state),
`MezuniyetToreni/MisafirBilet/{id}` (a guest's ticket), `Iletisim/IletisimTipleri/` (only the
contact-type list for the edit form), and the draft endpoints `DersKayitTaslak/TaslakKontrol`,
`TaslakSil` (GET, but they act on the draft) and `KayitliTaslakCRNListesi`.

### Combined views

- `get_week_overview`: one dated list of Ninova deadlines, Moodle events, OBS finals, physics
  pool exams and quizzes, with attendance risks and important recent mail. Each system is read
  separately and `sources` names the ones that failed; `warnings` says in plain words which items
  may be missing and `complete` is false then. Items carry the course name (Turkish when the
  registered courses know it) and `course_code`; quizzes and exams carry `online` and
  `attendance_required` (null when unknown). For an exam inside the window, a Ninova announcement of
  the same course that names the exam day can add `announced_place` and `announced_time`, which
  are then shown in `place` and `starts_at`. Mail from the student's own address is not picked.
  Local stdio only, because it reads mail.
- Network: a GET that meets a dropped connection, a DNS failure, a timeout or HTTP 502/503/504
  is tried twice more (after 1 s and 3 s) on Ninova, OBS and Moodle. POSTs and sign-ins are sent
  once.
- `get_attendance_overview`: missed and remaining hours per course, riskiest first. The limit is
  `max_absence_ratio` (30% by default) of the whole term, whose length comes from the Ninova grid,
  unless the course has its own rule (below). `remaining_absences` is never negative; hours past
  the limit are in `hours_over_limit`. Internship courses (code `<branch> 500`, an STJ code, a
  name with staj / internship, or 0 credits with no OBS sessions) are listed with
  `skipped: "internship"` and no warning. For FIZ courses the physics pool record is the
  authority when it is available: the entry then shows one status, and `attendance_source`
  says which record was used (`physics_pool` or `obs`).
- `get_grades_overview(course)`: every grade of the current term's courses (or one course) in
  one table. Ninova grade pages, OBS in-term grades and, for FIZ courses, the physics pool exam
  results and quizzes are joined; each row names its `source` and carries weight, class mean,
  standard deviation, rank and z-score only when the source prints them. `components` takes
  the assessment criteria and weights from the evaluation table of the Ninova course
  information page, so items without a grade yet appear with `status: "not_graded_yet"`;
  without that table only graded items with a weight are components (`weights_source`). A
  Ninova row with no score and no matching assignment has `upcoming_assessment: true`.
  Physics II counts the best 7 of 8 pool quizzes (`BEST_QUIZ_COUNTS` in `grades_overview.py`,
  one entry per course). The pool site publishes no class statistics for exams, so none are
  shown for them.

#### Attendance rules file

`get_attendance_overview` and `obs_get_attendance` read per-course limits from
`<NINOVA_STATE_DIR>/attendance-rules.json` (`~/.ninova_state/attendance-rules.json` by
default), or from the file named by `NINOVA_ATTENDANCE_RULES`. A missing or unreadable file
keeps the 30% default. Keys under `courses` are course codes as OBS prints them (`FIZ 102E`);
each course sets one limit:

- `min_attended_sessions`: at least this many sessions must be attended (physics II: 7).
  OBS alone cannot turn this into a number of hours left, so no number is claimed without the
  pool record.
- `max_absent_hours`: at most this many hours missed (English: 12).
- `max_absence_ratio`: a share of the term other than the default.

and may add `ignore_before` (an ISO date) or `ignore_weeks` (week numbers) for its add/drop
period. Top-level `default_max_absence_ratio` and `ignore_before` apply to every course.
Absences on or before the end of the current term's add/drop period are not counted; that
date comes from the academic calendar when it can be read (the result's `add_drop` field),
otherwise from `ignore_before`. Sessions are listed by date when OBS dates them; a slot
with no mark yet is `not_entered`, never an absence. A sample is in
[`attendance-rules.example.json`](attendance-rules.example.json).

### Portal and derived planning tools

- `portal_get(kind="campus_card")` — balance and recent campus-card movements
- `get_cafeteria_menu(date, meal, vegan)` — dated menu, calories and allergens
- `portal_get(kind="notifications", notification_id, limit)` — list/detail when Portal API permits;
  falls back to the server-rendered widget when the Portal WebMethod is unavailable
- `portal_get(kind="help_tickets", query, limit, include_details=false)`: search the Portal list by
  ticket ID, title or status. Each row returns `id`, `title`, `unit`, `category`,
  `status`, `created_at`, `updated_at`, `url` and `has_reply`. `total_matching_count`
  is measured before the limit. The Portal list alone leaves unit, category and dates
  `null`; they are listed in `missing_fields`. Set `include_details=true` to fill them
  from the help desk, which opens one ticket page per selected row. A failed detail
  read keeps the Portal row and adds `detail_warning`. Relative `age` is not an exact
  creation date.
- `portal_get(kind="help_ticket", ticket_id, include_sensitive=false)`: read one of your own tickets
  from the authenticated help desk, including its description, subcategory, operation
  history, institutional replies and attachment links. Only IDs that appear in your own
  Portal ticket list are read; any other ID is refused before a request is made.
  Names of the requester and of staff are replaced with `[requester]` and `[staff]`,
  in author fields and in message text, unless `include_sensitive=true`. Attachments
  are listed without downloading. `has_reply` compares operation authors with the
  original requester and is `null` when history or authors are unavailable. Messages
  are in chronological order. The help desk writes slash-separated history dates as
  month/day/year (checked against a live ticket). Timestamps use the source's local
  time without assuming a timezone. Detail reads share the course-cache TTL
  (60 seconds by default).
- `portal_get(kind="cloud_quota", include_accounts=false)`: mail and cloud storage quota. With
  `include_accounts=true` the Portal account widget (`GetUserAccountInfo`) is read too and
  `accounts` says whether the Kovan and Skype accounts are active.
- `portal_get(kind="campus_events", event_id, limit=10)`: the campus events the Portal lists
  (`GetEtkinlik`, about ten). `listed_date` is the date the Portal prints next to an event,
  which for some events is the publication date. With `event_id` the tool reads that
  event's page on `etkinlik.itu.edu.tr` instead: `start` and `end` (ISO, UTC+3), place,
  category and description. That site is public: the request uses a fresh session with
  no cookies, only HTTPS on that one host is allowed, and every redirect is checked.
- `portal_get(kind="internship_announcements", sections)`: the Portal internship pages, read as
  HTML (ASP.NET pages, no JSON service). `announcements` (staj-duyuru.aspx) lists the
  faculty's announcements from the `.doc-detail` data attributes; `info`
  (staj-bilgileri.aspx) lists each internship with company, type, scope, days, dates,
  status, validity and its documents (`done`, `uploaded_at`, `upload_open`, upload
  window); `rules` (staj-esaslari.aspx) gives each active program's rules and
  `rules_entered=false` when none are in the system. A section that fails is reported
  with `status: "unavailable"` and the others are still returned. Nothing is uploaded,
  downloaded or posted.
- `portal_get(kind="scholarships")`: scholarship applications (burs-islemleri/) and the
  scholarships registered in the system (aktif-burslar.aspx). Rows are keyed `faculty`,
  `stage`, `status`, `date` and `name`, `faculty`, `start_date`, `duration`, `amount`.
  The page's own "no records" line is returned as `empty_message`, its alert boxes
  (such as the application deadline) as `notices`.
- `portal_get(kind="dorm_applications")`: dorm assignment history (/apps/yurt/) and the dorm
  application history page. Columns of a non-empty table were not seen on a live
  account, so rows are keyed by a slug of each header. When the history page carries
  neither a table nor a message, `empty_message` says so.
- `gpa(mode="simulate", projected_grades, default_grade, extra_courses, semester)`: projects the cumulative GPA from the student's own record; a retake replaces the earlier grade; read-only estimate
- `gpa(mode="term", projected_grades)` — projected values override existing grades
- `gpa(mode="target")` — aggregate target-GPA estimate without reading OBS
- `estimate_relative_grade(class_scores, my_score)` — likely letter grade under İTÜ's
  bağıl değerlendirme rules, by both official methods (T-score against an example
  class-level table, and mean ± standard-deviation multiples); pure local computation,
  no OBS call. The example table is exactly that — an example — so treat the result as
  a planning estimate, not the official grade. Scores must be finite numbers from 0 to 100
  (a bad value is rejected and named). No letter is estimated when fewer than 10 scores
  are counted or when every score is equal: the result has `estimate_available: false`,
  `no_estimate_reason` (`class_too_small` or `zero_std_dev`) and still carries the mean
  and standard deviation. `my_score` is added to the list unless the same value is
  already in it; `my_score_included` in the result says which case applied.
  Course mode, `estimate_relative_grade(course, class_mean?, class_std_dev?)`: weights,
  current scores and class statistics come from `get_grades_overview`, and `final_needed`
  lists for DD, DC, CC, CB, BB, BA and AA the score needed on every open assessment under
  both methods (`reachable`, `already_secured` or `not_reachable`). Only per-assessment
  statistics are published, so the class mean and deviation of the total are estimated
  from the graded components unless given; `class_statistics.source` says which.
  For the open part the estimate uses the exam-like components (midterm, final, quiz)
  when any is graded, since a project with a near-100 class mean would make the class
  look stronger on the exams still to come; project or homework means apply only to open
  items of the same kind (`class_statistics.method`, `open_part`, `assumption`). The
  estimated mean is a range, ± the larger of 5 points and the gap to the all-component
  estimate, so every `final_needed` entry also has `score_needed_low` and
  `score_needed_high`. `note_tr` says the same in short Turkish for the student
- `check_course_conflicts` — scans one or more department codes
- `get_personal_exam_calendar` — authenticated student's official final calendar

### Table export (CSV)

`export_table(dataset, semester, save=false)` returns one of the student's own tables as
CSV text made for a Turkish Excel: UTF-8 with a byte order mark, `;` as the delimiter,
decimal comma, `
` line endings and Turkish headers. It reads through the same code
as the matching tool and changes nothing at the university.

| `dataset` | Columns | Source |
| --- | --- | --- |
| `term_grades` | Ders Kodu, Ders Adı, Kredi, Harf Notu | as `gpa(mode="term")`; the term average is in `term_gpa` |
| `all_grades` | Dönem, Ders Kodu, Ders Adı, Kredi, Harf Notu, Durum | the record of `gpa(mode="simulate")`; Durum is `Sayılıyor`, `Tekrar edildi`, `Ortalamaya girmez` or `Kredi bilinmiyor` |
| `weekly_schedule` | Gün, Başlangıç, Bitiş, Ders Kodu, Ders Adı, CRN, Bina, Derslik | as `obs_get_schedule` |
| `deadlines` | Ders Kodu, Ders, Ödev, Son Teslim (ISO), Son Teslim, Yüklendi | the stored tracking snapshot, every dated assignment; no sync is run |

`semester` applies to `term_grades` and `weekly_schedule`; for the other two it is ignored
and the result carries `semester_ignored`. `deadlines` reports `status`, `stale` and
`snapshot_age_hours` like `get_upcoming_deadlines`; run `sync_all_courses` first when it is
stale. `Yüklendi` is `Bilinmiyor` when the snapshot was taken without assignment details.

The result has `columns`, `row_count`, `mime_type`, `suggested_filename` and the text in
`csv`. Text over about 200 KB is cut at a row boundary (`truncated`, `total_row_count`).
With `save=true` the complete file is written to `<state>/downloads/exports/` and `path`
is returned instead of the text; an existing file is never replaced (`-2`, `-3`, ...).
Titles come from university pages, so a cell starting with `=`, `+`, `-`, `@`, a tab or a
carriage return is prefixed with `'` and cannot run as a formula. Because it can write a
file, the tool is not served on the remote HTTP transport.

### Calendar sync (CalDAV, İTÜ webmail and iPhone)

`calendar_caldav_sync` writes the student's exams, quizzes, assignment deadlines and
presentations into a CalDAV calendar: the İTÜ webmail calendar, which an iPhone can show
after it is added once as a CalDAV account. The events come from the same sources as
`get_week_overview` (Ninova deadlines, Moodle events, OBS finals, physics pool exams and
quizzes).

Setup, once:

1. In https://webmail.itu.edu.tr open Calendar, edit the calendar the events should go
   into (or create one, e.g. "İTÜ") and open **Sync calendar**.
2. Enter a Display Name and a password for this connection only, then **Add connection**.
   The CalDAV URL and username appear after that.
3. Configure itu-mcp:

   ```dotenv
   NINOVA_CALDAV_URL=https://webmail.itu.edu.tr/...   # the URL shown in step 2
   NINOVA_CALDAV_USERNAME=...                          # the username shown in step 2
   NINOVA_CALDAV_PASSWORD=...                          # the connection password from step 2
   # Optional: NINOVA_CALDAV_WRITES=0 switches every calendar write off.
   ```

   The password can live in the OS keychain instead (service `itu-mcp`, key
   `caldav:<username>`) when the `keyring` extra is installed.
4. On the iPhone: Settings > Calendar > Accounts > Add Account > Other > Add CalDAV Account,
   with the same server, username and password.

The URL may point at the calendar itself, at the principal or at the calendar home; the
first calendar that accepts events is used. Its host must be `webmail.itu.edu.tr` unless
`NINOVA_CALDAV_EXTRA_HOSTS` (process environment or an explicit env file only) names
another; HTTPS with verified TLS is required.

| Tool | What it does |
| --- | --- |
| `calendar_caldav_status` | Configured or not, the calendars found, how many itu-mcp events there are |
| `calendar_caldav_sync(days=60, kinds=None, confirm=false, confirmation_code=None)` | First call: the plan (`create`, `update`, `delete`) and a `confirmation_code`. Second call with `confirm=true` and that code: applies it |
| `calendar_caldav_remove_all(confirm=false, confirmation_code=None)` | Deletes only itu-mcp's events, after the same preview and code |

Event shape: the title is "Ders adı – Etkinlik" (e.g. "Algoritma Analizi II – Proje 2").
`CATEGORIES` and the RFC 7986 `COLOR` follow the kind: sınav `tomato`, quiz `darkorange`,
ödev/teslim `gold`, sunum `mediumpurple`, ders `steelblue` (a server or client that does not
know `COLOR` ignores it). A deadline is a 30-minute event ending at the due time with a
reminder one day before. An exam uses its known time range; without an end it lasts two
hours (a quiz 30 minutes) and the description says "Süre bilinmiyor".

Each event's UID is `itu-mcp-<sha1 of source, course, kind and title>@itu-mcp`, so a new
sync updates an event instead of adding a copy and an unchanged event is not sent again.
Only resources with such a UID are ever updated or deleted; the user's own events and a
timetable imported from `export_ics(kind="course")` are never touched. An event whose
source failed to load, an event that already started, and every event when `kinds` is
given, are never deleted. Creating uses `If-None-Match: *`, updating and deleting use
`If-Match` with the ETag read in the same run, and a change made meanwhile on the phone is
reported as a conflict instead of overwritten. Nothing is retried. The UID, ETag and a
content hash of each written event are kept in `<state>/caldav-state.json`. The three tools
are in the `calendar` toolset and are not served on the remote HTTP transport.

### Public OBS and campus tools (no credentials)

- `get_course_equivalences`: the official OBS equivalence table of a degree plan, which
  shows the codes that count in place of a plan course.

- `obs_search_courses` / `course_prerequisites(mode="graph")`
- `get_public_course_schedule` / `course_prerequisites(mode="page")`
  - Schedule queries accept an optional course name/code fragment, such as
    `query="Differential Equations"` or `query="MAT201E"`. Matching ignores case,
    accents and code spacing, and includes full sections. Filtering happens in
    the MCP server after reading the official department schedule.
  - Filtered or paged calls return 50 sections by default, with `limit` from 1 to
    100 and a non-negative `offset`. Results include `matched_count`,
    `total_course_count`, and `next_offset`. Continue with the same department,
    query, CRN and limit. Pages reflect the current schedule and may change if
    OBS updates it between calls. A CRN and query together select their
    intersection. Calls without the new options retain the full schedule.
- `get_public_exam_schedule(department_code)` — official current final timetable
- `get_academic_calendar(date_from, date_to, category, query)`: the whole current academic
  year in Turkish and English (`description_tr`, `description`), with `terms` giving the
  first and last day of classes per term. A query made only of exam words (`final`,
  `sınav`, `bütünleme`) leaves out registration rows that contain the same word, such as
  "Final Registration"; the result says so in `query_note`. With only one of `date_from`
  and `date_to`, `coverage_warning` appears only when that date lies outside `coverage`
- `degree_plan(mode="faculties")` → `degree_plan(mode="programs")` → `degree_plan(mode="plan")`
- `find_open_course_sections(department_codes, program_type?, min_available_seats?, query?, program_code?)`:
  sections with seats the student can take, across up to 25 selected departments. OBS
  reserves part of a section's capacity for named programmes (`PROGRAM/quota/enrolled`
  segments, "Diğer" is the general pool), so `available_seats` counts the general pool
  only, or the programme's own remaining quota plus the general pool when `program_code`
  (`CEN_LS` or `CEN`) is given. `total_free_seats` is capacity minus enrolled and
  `reserved_free_seats` lists what is held for other programmes. Sections without a day
  and time are listed last (`unscheduled: true`), "Ek Sınav" rows are left out, and an
  empty result has `no_result_reason` (`query_matched_no_section`,
  `matching_sections_full`, `free_seats_reserved_for_other_programs`, ...). `query`
  ignores case, accents and spaces in the code (`mat210e` finds `MAT 210E`)
- `find_empty_classrooms(department_codes, day, time, program_type?, building?)`:
  coverage-limited estimate from selected schedules; does not include room reservations.
  `day` takes Turkish or English names and abbreviations (`Salı`, `sali`, `Sal`,
  `Tuesday`, `Tue`), `time` takes `10:00`, `9:45`, `10.00`, `0945` or `10`
- Schedule rows: cells the OBS page leaves empty (`-`, `--`, `-/-`, `undeclared`) are
  `null`. A section with no day and time has `unscheduled: true`, one without an announced
  building or room `location_announced_later: true`. `reservation` is the page's text and
  `reservations` its parsed segments; `section_kind` is `extra_exam` for "Ek Sınav" rows
- Seat watch (local state, no login; see [tracking.md](tracking.md#seat-watch)). The server
  does not run in the background and sends no notifications: seats are read only when the
  check tool is called, by the user or by a scheduled task on the client
  - `seat_watch(action="add", crns, department_code?, program_type?)`: adds up to 12 CRNs per
    call to a watch list of at most 20 sections. Without `department_code` the branch is found
    from the archive's current-term search index and confirmed against the live schedule
  - `seat_watch(action="remove", crns? | stale_only? | clear_all?)`: removes the named CRNs, the
    entries left from a past term, or the whole list
  - `seat_watch_status(mode="list")`: the stored list and last observation, without reading OBS
  - `seat_watch_status(mode="check")`: one schedule request per watched branch. Reports capacity,
    enrolled, seats free and `changes` (`opened`, `filled`, `capacity_raised`, `delisted`, ...)
    per section. `unknown` is never a free seat and `not_listed` is not the same as full.
    `freshness.all_from_cache` says the numbers were not re-read, with `retry_after_seconds`
- `explain_course_eligibility` — evaluates the official OBS branch prerequisite table
  (`/public/GenelTanimlamalar/OnsartAra`): full Ve/Veya expression, per-course minimum
  grades, and credit requirement. Accepts 3- and 4-digit codes (`CEN 4901E`) and
  two-letter suffixes (`FIZ 101EL`). `prerequisite_status` separates `no_prerequisites`
  (proven absent from the official table) from `unknown` (table unreadable), so an empty
  result is never ambiguous. OBS remains authoritative. The result also carries
  `cross_check`, an independent diff against a third-party community dataset (unofficial);
  a disagreement is reported, never resolved silently in either direction, and a failed or
  missing lookup reports `available: false` without affecting the OBS-derived answer.
- `search_itu_directory` — uses the official CSRF-protected directory form
- `campus_info(kind="locations")`: official OBS building codes and names (not coordinates).
  `locations` are buildings, `sub_locations` block or room codes inside a building (the
  source lists `DZB` only that way), `pseudo_entries` rows that are not places (online,
  to be announced). The source covers teaching buildings and sports areas only
- `campus_info(kind="shuttle")` / `campus_info(kind="sports")`. Sports hours are `HH:MM` with
  `closed: true` for a period the facility does not open, and a closure written into the
  facility name on the page ("(Pazartesi Kapalı)") is returned as `closed_days`
- `get_itu_announcements`: İTÜ, ÖDEK, İKM, SKS and Erasmus aggregation, newest first across
  sources by `published_at_iso` (undated last). `empty_sources` names sources that answered
  with no items, `source_errors` those that failed. When `limit` is smaller than what the
  sources offer, each source first gets an equal share
- `akademi(mode="search", query, faculty?, limit)`: people on akademi.itu.edu.tr, the public
  profile site of İTÜ academic staff. Without `faculty` it calls the site's own person search
  (`/search-person?st=`); with `faculty` (an id or part of a name) it reads that faculty's page,
  which also gives each person's department, and filters it by `query`. An unknown faculty
  returns the list of faculties in the error
- `akademi(mode="profile", username_or_url, include_courses)`: one profile (`/tr/<username>/`):
  title, name, research areas, education, faculty and department, about text with the office
  line when it has one, e-mail and phone lines, Scopus / Web of Science / Scholar / ResearchGate
  links, awards and the links of the person's publication, project and thesis pages (those
  pages are not read). `include_courses` adds the current term's courses from `/<username>/Dersler`.
  An unknown username is an error (the site redirects it to `kullaniciBulunamadi.html`)
- `akademi(mode="stats")`: head counts per academic title from the home page chart
  (`POST /default.aspx/GetAcademicProfileInformation`)
- `parttime(kind="announcements")`, `parttime(kind="rules")`, `parttime(kind="units")`: the public pages of
  the part-time student work system (yarizamanli.itu.edu.tr): hiring announcements (unit,
  positions, weekly hours, gross hourly pay, application window) and notices to working
  students, the rules (Usul ve Esaslar) article by article, and the units that may hire. The
  per-announcement and per-unit "Detay" postbacks are not read; nothing signs in or applies
- `export_ics(kind="course", crns, department_codes, program_type?, term_start?, term_end?)`:
  the weekly meetings of the given CRNs as iCalendar (RFC 5545) text, read from the public
  course schedule. Each meeting is a weekly recurring event between the first and last day
  of classes. `term_start` and `term_end` (`YYYY-MM-DD`) are optional: when one is omitted
  the tool takes it from the `terms` list of the academic calendar, which is read for the
  whole academic year and states the first and last day of classes for the same academic
  year and level. Only when the calendar does not state a date (a term the site no longer
  or does not yet list) does the call return `status: "term_dates_required"`, `ics: null`
  and the names of the missing parameters. No date is ever guessed. A meeting without a day
  or time (an OBS placeholder such as `-`, `--`, `-/-`) is listed in `skipped` with a reason and gets no
  event; CRNs not found in the scanned departments are in `missing_crns`. Holidays and
  make-up classes are not removed from the recurrence
- `export_ics(kind="exam", course_codes)`: the current public final exam schedule, filtered
  to the given course codes, as single dated events. Rows with an unreadable date or time
  are in `skipped`, codes without a row in `not_found`, and a branch whose schedule is not
  published yet is skipped with `exam_schedule_not_published`. When only a start time is
  published the event has no end time and the course is named in `end_time_unknown`

Both export tools return the calendar in `ics` together with `event_count`, `summary`,
`suggested_filename` and `mime_type: "text/calendar"`. They return text only and never write
a file, so unlike `download_resource` and `obs_download(kind="transcript")` they need no
`output_dir` and are available on the remote transport; save the text as a UTF-8 `.ics`
file on the client side. Times are Europe/Istanbul local times with a fixed UTC+3
`VTIMEZONE` block written by the server itself (no dependency on the system timezone
database). UIDs are derived from term, CRN, weekday and time (exams: CRN, code, date and
time), so importing the same export again updates events instead of duplicating them.
Lines end in CRLF, are folded at 75 octets without splitting a multi-byte character, and
commas, semicolons, backslashes and line breaks in text fields are escaped.

All public HTTP clients use exact HTTPS host allowlists and the shared
`NINOVA_REQUEST_DELAY_MS` throttle. Public clients do not receive SSO cookies.

### Archive tools (no credentials)

Backed by [itu-archive](https://github.com/yatuk/itu-archive), which preserves every term
from 2016-2017 onward. OBS publishes only the active term, so these answer what OBS cannot.

- `archive_meta(kind="terms")` — archived terms, their source, and known gaps
- `archive_course(view="instructors", course_code)` — instructors per course, ranked by terms taught
- `archive_course(view="history", course_code)` — term-by-term sections, instructors, and seasonality
- `archive_course(view="fill_rate", crn | course_code)` — quota time series for a CRN, or historical fill
  ratios across a course's past sections
- `archive_find(kind="instructor", query)` — an instructor's course history
- `archive_sections(mode="term", term, branch | course_code)` — sections for a term, including terms
  OBS has not published yet
- `archive_find(kind="courses", query)` — search the full archive course index by code or name
  fragment, across every term ever seen (`obs_search_courses` only covers the active term)
- `archive_meta(kind="branches", term)` — every branch present in one term's dump, with section/course
  counts; answers "does this branch even have a döküm for this term?" directly
- `archive_course(view="compare", course_code, term_a, term_b)` — diffs one course's sections between
  two terms: instructor turnover, section-count delta, capacity/fill movement
- `plan_remaining_courses(program_id?)` — combines `obs_get_graduation_remaining`'s remaining
  required courses with archive seasonality and `archive_course(view="instructors")` history, producing one
  scheduling recommendation per course (e.g. "only offered in Güz, usually taught by X,
  average fill 0.95") instead of requiring a manual `archive_course(view="history")` call per course
- `archive_course(view="grades", course_code, term?)`: letter grade counts, published total and
  percentages per term (from 2023-2024 on), with the OBS source URL. Only the exact code is
  read: `BLG 212` and `BLG 212E` are never merged, the sibling is listed under `related_codes`,
  and `same_counts_as` marks terms where the archive holds identical numbers under both codes.
  Grade labels are passed through as published (including the `+` grades) and a label missing
  from a term is not zero-filled. `total_mismatch` flags a published total that differs from
  the sum of the counts; both numbers are kept
- `archive_course(view="catalog", course_code)`: names, language, credits, description, learning
  outcomes, weekly topics, textbooks and source URL. Fields the catalog lacks are named in
  `missing_fields`
- `archive_course(view="unlocks", course_code)`: courses that list the course as a prerequisite. Direct
  next level only. Prerequisite rules have AND/OR alternatives and minimum grades that this
  flat list does not express, so use `explain_course_eligibility` for the real rule
- `archive_sections(mode="search", term?, course_code?, course_name?, instructor?, day?, limit?)`:
  searches one whole term across all branches. Turkish-aware matching ("sahin" finds "Şahin"),
  defaults to the archive's current term, reports `match_count` and `truncated`
- `archive_sections(mode="exams", term, branch?, course_code?, limit?)`: the exam schedule recorded for
  a term. Most terms have none, and that comes back as `exam_schedule_not_recorded`, not as an
  empty schedule
- `archive_meta(kind="status")`: last run, last success, section count, partial flag, failed branches and
  data age in days. Informational only: the archive stops scraping outside registration and
  add/drop weeks, so an old date is expected

Every result carries a `coverage` field. An empty result means one of three different things
— the term was never captured (`term_missing`), the branch is absent from that term's dump
(`branch_absent_from_term`), or the filters matched nothing (`covered`) — and the tool always
says which. Quota data is not live: `archive_course(view="fill_rate")` reports the age of the last snapshot and whether the archive is scanning (it pauses outside registration and add/drop weeks); check OBS before registering.

The dataset tools above use the same field with their own values, so "the archive never
recorded this file" stays distinct from "nothing matched": `branch_grades_missing`,
`course_absent_from_grades`, `term_absent_for_course`, `branch_catalog_missing`,
`course_absent_from_catalog`, `not_listed_as_prerequisite`, `search_index_missing` and
`exam_schedule_not_recorded`. They never download `prereq/graph.json` (several MB); only the
small reverse index is read. Branch codes and term slugs are validated before a URL is built.

`explain_course_eligibility` also carries `archive_seasonality` when the archive has the
course: a course can be prerequisite-eligible right now and still only ever open in one term
a year, and this surfaces that without a separate lookup.

The archive client uses its own cookie-free session and a single-host HTTPS allowlist derived
from `ITU_ARCHIVE_BASE_URL`.

### Prompts

User-invoked templates (the `/` menu in Claude Desktop). They are not triggered by the
model on its own — each one names a tool chain and restates the rules that are easy to
misread in these tools' output.

- `weekly_briefing(days="14")`: deadline refresh, then `get_week_overview` and recent activity;
  splits on `submitted` and reports sources that failed
- `plan_next_term()` — `plan_remaining_courses` → eligibility → open sections → conflicts
- `check_course_eligibility(course_code)` — forces `prerequisite_status`, `cross_check`
  and `archive_seasonality` to be reported together
- `research_course(course)` — archive history; forces `coverage` to be reported
- `gpa_scenario(target_gpa="", projected="")` — current GPA, what-if, target average
- `registration_week(candidates)`: compares candidate course codes and CRNs (one
  comma-separated string) for registration week. Sections, then `check_course_conflicts`,
  `explain_course_eligibility`, `archive_course(view="fill_rate")` and `archive_course(view="grades")`, then a
  recommendation with the open risks. It restates that `missing_crns` means "not checked",
  that eligibility `unknown` is not "no prerequisite", that archive `coverage` values such
  as `branch_grades_missing` mean "not recorded", and that validator status `incomplete` is
  not an approval. `obs_validate_registration_plan` and `obs_get_elective_group` send a
  check to OBS that counts against a quota, so the prompt asks for one deliberate call
  after the list is narrowed, never one per candidate. Nothing is saved or registered by
  this flow, and it tells the model not to call `obs_save_registration_draft`

Prompt arguments arrive as strings over the wire regardless of annotation, so every
builder parses its own input and falls back to a default on garbage.

### Resources

Resources are context a user or client attaches on purpose, as opposed to tools the model
calls. Two kinds are exposed, and none of them needs a login.

Static reference tables (no network, no per-student state):

- `itu://reference/grade-scale` — letter-grade coefficients, grades excluded from the
  GPA, failing grades, and the GPA comment bands
- `itu://reference/program-types` — valid `program_type` values (LS/LU/ÖL/LUİ) and their
  accepted aliases, so callers stop discovering them by triggering an error

Public data, fetched through the same clients the tools use (host allowlists, safe
redirects, throttle and TTL caches all apply):

- `itu://calendar/academic`: the academic calendar as `get_academic_calendar` returns it
  with no argument: the whole current academic year is read, `terms` gives the first and
  last day of classes, and the events listed are the recent and upcoming ones
  (`default_window`); check `coverage`
- `itu://archive/terms`: the terms the course archive holds, the current term slug and the
  known gaps
- `itu://campus/buildings`: official OBS building codes and names (`locations`), with
  in-building codes under `sub_locations` and non-places under `pseudo_entries`

Resource templates:

- `itu://archive/catalog/{course_code}`: the archive catalog entry of a course, the same
  payload as `archive_course(view="catalog")`
- `itu://archive/grades/{course_code}`: the historical letter grade distribution of a
  course, the same payload as `archive_course(view="grades")` over every recorded term
- `itu://degree-plan/{program_code}`: the latest official undergraduate degree plan of an
  OBS program code such as `BLGE_LS`, with older versions under `available_plans`. The
  public form is keyed by faculty, so the faculty is found by reading each faculty's
  program list (cached for an hour); the first read of a session is therefore slower.
  Courses are listed once, under `plan.semesters[].courses`; `ects` is a number, or `null`
  with `ects_min`/`ects_max`/`ects_raw` when the plan gives a range

Write the course code without a space (`itu://archive/catalog/BLG223E`); a percent-encoded
space and lower case are accepted too. Every parameter is percent-decoded and validated
before a URL is built: course codes with the validator the archive tools use, program codes
against a strict pattern and then against the official program lists. A malformed parameter
is rejected without any request. A well-formed but unknown course code is an answer, not an
error: the payload carries `coverage` (`course_absent_from_catalog`, `branch_grades_missing`
and so on). An unknown program code is an error with a one-line message. Error messages
never include a stack trace.

Each read returns `application/json` with `resource_uri`, `source_url`,
`untrusted_external_content: true` and a `content_notice`, like the tool results.

Nothing that needs the student's session (grades, transcript, personal schedule, mail) is a
resource: a client may read resources without a per-call approval prompt, so this surface
is limited to public data. All resources are registered on both the stdio and remote HTTP
transports, and `itu-mcp --list-resources` prints the URIs and the templates.

### Library tools

- `library_search` / `library_item(mode="record")` / `library_item(mode="availability")` are public.
  The default Sirsi adapter uses `SD_ILS:` record IDs and paginates using `next_offset`.
  Copy statuses that require asynchronous loading remain unknown.
- `library_account(kind="account")` / `library_account(kind="loans")` are unavailable on the current Sirsi
  platform. Separate library credentials apply only to explicit legacy configuration.
- `library_renew_loan` and `library_reserve_item` are unavailable on Sirsi. In legacy
  mode they are dry-run by default and submit only with `confirm=true`. They are not
  exposed by the remote HTTP transport.
- If the library host presents an expired or otherwise invalid certificate, the client
  fails closed with a TLS error instead of disabling verification.

See [catalog support and live transport limits](library-catalog.md) for acceptance scope.

Article and database search: `search_articles`, `library_search_databases` and the
opt-in `proquest_search`. See [library-catalog.md](library-catalog.md).

### Moodle and pool course sites

- `moodle_list_courses`, `moodle_get_course`, `moodle_get_course(section="announcements")`,
  `moodle_get_upcoming_events`: İTÜ Moodle, with the same username and password as Ninova.
- `moodle_read_resource`: text of one Moodle file. Local stdio only.
- `pool_list_documents`, `pool_read_document`: public documents of the physics, chemistry
  and mathematics pool course sites. No credentials.
- `pool_get_physics_record`: the student's own attendance, quiz grades, exam results, exam
  hall, past exams and objections on fizikhavuz. Uses the İTÜ username and the student
  number, which comes from OBS or `NINOVA_OBS_STUDENT_NUMBER`. Read only.

### Instructor ratings (no credentials)

- `hocametre_instructors(mode="search")`, `hocametre_instructors(mode="profile")`,
  `hocametre_instructors(mode="lookup")`: anonymous student ratings from notkutusu.com.
- `hocametre_rate_course_sections`: the sections of a course next to their instructors'
  ratings.

notkutusu.com is a student site, not an İTÜ source. Only instructor names are sent to it.
These tools are local stdio only.

### External-content safety

Tool results are marked with `untrusted_external_content` and a `content_notice`.
Announcements, assignment descriptions, catalog metadata and other fetched text are data;
an MCP client must not execute instructions embedded in that text. Sanitization strips HTML
where practical, but provenance marking—not keyword removal—is the primary prompt-injection
control.

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Building the .mcpb bundle

See [installation.md](installation.md#building-the-mcpb-bundle-maintainers).

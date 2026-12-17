# Dragonkind automation

Dockerized Python/Playwright runner for nine active accounts. **The original eight accounts completed a native Mac rotation, and the four-hour replay has been confirmed live. Native headless login returned HTTP 422; use visible Chromium on the Mac. Live shadow handling and Docker login still require validation.** The runner refuses to start until required configuration is supplied. It follows the per-account Threshing checklist.

## Run every four hours without keeping Terminal open

The scheduler repeats each account **four hours after that account finishes**, using the saved `next_run` deadline. It keeps no browser or Playwright driver open during cooldowns and prints the next account/time. Leave the scheduler running: Control+C stops scheduling. A screen saver, screen lock, or sleeping display does not stop a headless browser. Full system sleep, closing a MacBook lid, shutdown, and lost network access can stop progress.

The native Mac LaunchAgent below runs independently of Terminal, starts when you log in, and uses `caffeinate -i` to prevent **idle system sleep**. It still allows the screen saver, display sleep, and screen locking. Keep the MacBook plugged in with its lid open. The nine-account replay holds an account failure for email review. The scheduler can still send reminders during protected story pauses, and the LaunchAgent retries process crashes. Saved cooldowns, review requests, and shadow pauses survive restarts.

### Native Mac background service

Stop the current native bot with Control+C. Stop any Docker bot before switching to the native service. Move the complete checkout out of Downloads/Desktop/Documents so a LaunchAgent can access it without depending on Terminal's macOS folder permissions. The following one-time move preserves `.env`, `data/`, Git history, and the virtual environment. It stops if the destination already exists; do not overwrite another checkout:

```bash
cd "$HOME/Downloads/dragonkind-git" &&
git pull --ff-only &&
mkdir -p "$HOME/Projects" &&
test ! -e "$HOME/Projects/dragonkind-git" &&
mv "$HOME/Downloads/dragonkind-git" "$HOME/Projects/dragonkind-git" &&
cd "$HOME/Projects/dragonkind-git" &&
bash scripts/test-login-mac.sh ralphleggejr@gmail.com --headless &&
bash scripts/service-mac.sh install --headless
```

The login-only test requests a real fresh verification email and enters the forwarded MFA code, but makes no story choices and leaves `data/state.json` unchanged. The background installation runs only if the test succeeds. A successful visible-browser run does not establish headless readiness: older Docker login attempts received HTTP 422, so this native headless preflight matters. If headless login fails, keep the same saved state and install the service **without** `--headless` to use the verified visible browser mode. That mode can display a browser window during an attempt; browser behavior under screen locking still needs testing on the Mac.

The launcher recreates/updates `.venv` at its new location. The LaunchAgent runs Python directly; it does not reinstall packages every four hours. Mail credentials stay in your local `.env`, outside Git and the LaunchAgent plist. A data-directory lock prevents a second scheduler, login test, or reset from running alongside the service. Do not run a Docker or foreground copy with the same accounts elsewhere.

After the one-time move, use `~/Projects/dragonkind-git` for future commands:

```bash
cd "$HOME/Projects/dragonkind-git"
bash scripts/service-mac.sh status
tail -f data/dragonbot.log
```

Control+C in `tail` closes only the log viewer. Stop the actual background job with:

```bash
cd "$HOME/Projects/dragonkind-git"
bash scripts/service-mac.sh stop
```

This also disables automatic starts at login. Start it again with `bash scripts/service-mac.sh start`. To change browser mode or update dependencies, stop it, pull updates, then rerun `bash scripts/service-mac.sh install --headless` (or omit `--headless` for visible mode). The job is `com.dragonkind.dragonbot`, with its plist in `~/Library/LaunchAgents/`. A paused job does not silently clear pauses or start a new game.

For a foreground windowless run instead, use `bash scripts/run-mac.sh --headless`. It still stops when that Terminal process exits; use the service for unattended scheduling.

### Update an existing Mac service

Use `main` for Mac updates. Run this between attempts, when Chromium is closed.

```bash
cd ~/Projects/dragonkind-git
bash scripts/service-mac.sh update
```

The launcher fetches `origin/main`, switches to `main`, and fast-forwards to the fetched commit. It verifies the checkout before stopping the service, then starts it and prints the branch, commit, and service status. A failed fetch, uncommitted tracked changes, or local commits missing from `origin/main` stop the update before the service is interrupted. The existing browser mode, local `.env`, saved cooldowns, and protected pauses are preserved.

**One-time switch from an older launcher** — If your Mac still uses the recovery branch or the launcher predates `update`, run this once to install the new commands.

```bash
cd ~/Projects/dragonkind-git &&
git fetch --prune origin &&
git switch main &&
git merge --ff-only origin/main &&
bash scripts/service-mac.sh restart
```

`restart` stops and starts the service using the current checkout without fetching code. Use `bash scripts/service-mac.sh status` to check the local version and service without restarting.

### Blue Dragon mode

The active Blue rotation includes `ralphlegge.code@gmail.com` and `leggefamilyco@gmail.com`. The owner confirmed one Blue bond manually. Both active accounts pursue the second Blue bond. Once either succeeds, that account retires and the remaining account targets Brown, even within the same round.

On startup the runner reads `manual_blue_bonds` from `route.json`. It archives the completed account’s saved attempt, clears its pending Blue review and retry, and counts the bond once toward the two-Blue goal. The other accounts keep their cooldowns and round progress. Manual confirmations are stored separately from site evidence. The nine-account checklist remains available in checklist mode.

The runner follows the forest-center route, continues into the valley, and declines the Red to reach the Meadow. In a Blue attempt with a Brown first sighting, it lowers its eyes and holds still, investigates the scream, helps the squadmate, pauses to assess, engages the smaller cadet, ends the lives of the bullies, and walks farther into the forest. At the Meadow it takes Blue if available and watches a recognized Brown-and-Orange menu for up to 60 seconds. If Blue stays absent, it chooses **Approach the Orange Dragon → Absolutely. I have a feeling this is my dragon → Run. This was a mistake.** It continues through the observed incineration scene and verifies the terminal result and site cooldown.

After confirming Blue, the runner chooses **Hold the Blue’s glare and advance**, then **Do nothing** at the cadet encounter. Next it chooses **Hold the dragon’s glare and watch**. When “Do nothing” appears again, the runner chooses **Straighten your spine and wait for it to speak**. The remaining guide choices are **Launch yourself right → Bring down an empire → Move slowly forward**.

If an unanswered review matches the full menu for this attempt, the runner automatically rechecks the live menu once and selects by wording even if the order changes. Site cooldowns still apply.

While targeting Brown, it chooses Brown from the recognized Meadow menu and follows **Run after the Brown → Your heart is sure → Mount the Brown’s tail → Throw your weight → You’ll charm it**. A saved run at Blue's initial confirmation can use the documented **Change to Brown** choice. A run already beyond that confirmation stays on its saved branch.

Bonding outcomes are saved separately from the 20-row checklist. The runner records a bond after the final choice on its route and a visible bond result. A death counts as a completed attempt after the site confirms its cooldown. The scheduler sends one checklist email per completed round with progress toward the two Blue and one Brown bonds, including rounds with zero bonds. Accounts with a verified bond drop out of subsequent rounds. Saved cooldowns still apply.

The runner checks unfamiliar wording against the machine-readable PDF guide in `dragonbot/threshing_options.json`. It can choose a paraphrase when the full visible menu maps uniquely to the expected scene. When all other options match, the runner also checks the remaining answer locally for reordered words and extra modifiers. It requires the guide’s action and direction and rejects conflicting instructions. To let it ask OpenAI about wording it still cannot match, set `OPENAI_API_KEY` in your local `.env` and restart. It sends only the scene ID and the guide and live choice labels. The response must match the known choices and preserve the action defined by the guide. `DRAGONBOT_OPENAI_MODEL` optionally overrides the default `gpt-4.1-mini`.

The runner recognizes the Orange terminal notice “Brush off the burn, read up on the Guide to Dragonkind, and come back in a few hours.” with existing `.env` files. It follows the visible Continue link to Rotunda, verifies the site cooldown, signs out, and closes Chromium. The preceding incineration scene alone does not count as a confirmed result.

A saved timeout after “Run. This was a mistake” with a single visible Continue link and no choices gets one automatic recheck. If the service restarts or Playwright loses the page after the runner has saved the Orange choice (`orange_result`), the runner keeps the normal account retry and lets other eligible accounts continue. This also applies to a matching unanswered review saved before the update. The first retry is normally five minutes after the interruption, or later if a site cooldown applies. A fresh login checks the cooldown and story state. Closing the browser alone never counts as a result. A repeated closure on the same attempt or an unconfirmed submission still goes to review.

When resuming a saved attempt, losing the browser after login while waiting for the story or cooldown panel allows one scheduled retry without blocking other accounts. A repeated closure or an unconfirmed choice still goes to review.

The round checklist email lists choices made with the wording fallback and any unresolved OpenAI lookups. Ambiguous menus and unresolved advice open a review email with a one-hour retry. If a retry reaches the same unresolved scene and menu, reply to the original email. The runner keeps that review open across retries. Shadow options pause the account for manual review.

To resume the nine-account checklist, set `DRAGONKIND_MODE=checklist` in `.env` and restart the service. An open Blue story must finish in Blue mode. A saved checklist story on an active account can finish before its first Blue run when the runner can verify its progress.

The configured Blue handoff archives the previously acknowledged checklist Shadow pauses once for all nine accounts. Saved cooldowns and checklist credits carry over, and a Shadow choice still present on the site triggers a new pause when the runner sees it.

### Nine-account verification replay

The first service start with the nine configured accounts begins a fresh verification replay at row 1, `alone/east/smaller`. The previous credits and unfinished attempts are archived under `checklist_replay.prior_progress` in `data/state.json`. Existing site cooldowns, retries, protected pauses, and the story-choice catalog are retained. Restarting the service again resumes the same replay.

All nine accounts run the same row. The company order is alone, with one squadmate, with two, with one then leave, and with two then leave. For each company, the runner tries east/smaller, east/bigger, west/smaller, then west/bigger. Companion departure happens before the initial east/west choice. The runner investigates the scream, pauses to assess before engaging the target cadet, and takes the tree at the final fork. The second direction and the disposition of the bullies do not define the row. After all nine current-replay runs have verified choices, a tree ending, and site cooldown evidence, it emails a short checklist to `rljr.code@gmail.com`. The subject names the route and the body has one checked line per account. The next row opens after SMTP accepts the report. Failed attempts remain on their assigned row and failed report deliveries retry from saved state.

When the site shows “Continue your story,” the runner can resume an earlier game using its archived route and accepted choices. That game runs to a site-confirmed cooldown before the account starts row 1. Earlier games earn no replay credit. A story with unverified progress or an unfamiliar choice stays on the same row and triggers an email with the expected route, stage, and observed options when available.

The runner prefers the twin-green branch after the tree and accepts a verified ending from the red below the tree as well. It confirms that the story ends and the site displays its cooldown. It saves accepted choices and checklist credit in `data/state.json` before logout, together with the cooldown evidence. An unfamiliar label approved by email is saved with the observed options and its review ID. A resumed run can earn credit when the saved choices and its current scene establish its progress. Early deaths, unverified submissions, historical center routes, and a cooldown seen by itself earn no credit. Accounts with all 20 rows retain progress and repeat the first route with the same checkpoint safeguards. The community predicts a shadow on the run after the 20th row. That prediction remains unverified.

The supplied full route guide defines the route options. The runner matches actions by wording because button order varies. It accepts the guide’s contextual direction choices for one or two squadmates, “Stop and size it up” before the cadet choice, and the documented bully aftermath options. If the site goes straight from the first dragon to the scream, an unambiguous scream choice advances the story. When the intermediate forest walk appears, the runner records it normally.

[`dragonbot/threshing_options.json`](dragonbot/threshing_options.json) transcribes the supplied Threshing Options diagram. Each scene lists the printed choices, outcomes, and links to following scenes where shown. The file keeps the diagram’s reported probabilities and uncertainties alongside its route recipes. The `checklist_choices` section supplies the runner’s approved labels and references to the diagram. Update that section or a referenced choice’s `aliases` when a live label expresses the same action. Sighting review emails include documented outcomes when the company and complete live menu identify one diagram scene. Shadow and unexpected tree menus still trigger a protected pause.

### Cooldowns, pauses, and notifications

Each account keeps its own four-hour schedule. The runner honors the visible site's deadline or uses a conservative four hours from an observed cooldown panel when no timestamp is available. During the nine-account replay a failure holds the batch and leaves the current Chromium session open if one is available. The service emails the affected account, expected action, and the numbered choices when available. It checks for a reply every minute. An unanswered review authorizes a retry after one hour, subject to the site's cooldown. The hour starts when the email is sent. If delivery fails for the whole hour, the runner retries an hour after opening the review. Failed email deliveries retry every five minutes while the review is open. Other configurations use automatic backoff for recoverable failures.

Open the review email in `rljr.code@gmail.com`, the Gmail account configured in `MAIL_USER`, and reply to the message. Put `CHOOSE 2` on the first line to approve option 2, or use the number for the correct action. Send `RETRY` after the underlying issue has been fixed. An open choice is rechecked on the same page and a numbered reply applies only to the menu in its email. An automatic retry uses the normal choice matcher and sends a fresh review request if the runner still needs help. If Chromium closes or the page navigates away, the saved review and retry deadline survive. Replies are read from Gmail Sent mail. The service must be running to process replies and retries.

At the post-tree choice, the runner watches the whole active group, including hidden labels, for 60 seconds. It waits for all choices and reveal animations and checks the choices immediately before selection and submission. A shadow mention or third option pauses that account and triggers an alert. Protected tree choices require direct review and the nine-account scheduler sends reminders while the account remains paused. Existing protected pauses survive updates.

The runner saves a local catalog at `data/story-options.json`. It records the exact choice labels encountered, including unselected, unfamiliar, and hidden options. Each entry includes the recording time, checklist stage and route when known, and which options were visible. A menu already seen on the same stage and route with the same visibility is stored once, even if the site reorders it. The catalog persists across restarts. To share it for a future update on a Mac, run `pbcopy < data/story-options.json` from the checkout.

Row verification reports, errors, and tree checkpoint alerts go to `rljr.code@gmail.com`. Individual successes are silent. Error screenshots mask verification, password, and text-entry fields and are attached when available. The scheduler retries pending notifications from saved state during cooldowns and protected pauses. Keep `data/` private because screenshots and logs contain story details.

### Docker background mode on Mac or Windows

Docker already runs Chromium headlessly. Compose now forces the recorded login flow/casing used by the successful native runner, retains account state in `./data`, and retries a crashed process up to three times. Verify the current Docker runtime separately before leaving it unattended:

```sh
docker compose build &&
docker compose run --rm dragonbot python -m dragonbot desktop-login --account ralphleggejr@gmail.com --headless &&
docker compose up -d
```

The preflight performs automatic MFA but no story choices. The service then keeps its lightweight scheduler alive and opens a browser only for due accounts. View output with `docker compose logs -f dragonbot`; stop it with `docker compose down`. A successful native headless test does not verify Docker login.

Docker cannot prevent its host from sleeping. On Windows, keep Docker Desktop running with Linux containers and configure plugged-in system sleep to Never while allowing the screen/display to turn off. On macOS, keep the host awake separately, or use the native LaunchAgent above. A screen saver or lock screen is fine for a headless container while the host remains awake. No container can keep working through a powered-off or sleeping host.

## Before you start

This is a prototype with a completed eight-account native Mac rotation and a user-confirmed four-hour replay. Docker configuration and local browser simulations have been tested, and the Docker image built successfully on the user’s Mac. Gmail IMAP/SMTP authentication, native Mac email submission, and forwarding have succeeded in user testing. Native automatic MFA, both recorded dragon branches, site cooldown confirmation, logout, and handoff through all eight accounts have succeeded on the Mac. Native headless login returned HTTP 422. Live shadow handling and Docker login still need validation. You must supply the website selectors and verification sender below before starting real account attempts.

Download or clone a copy of this project that contains `Dockerfile`, `compose.yaml`, `.env.example`, `route.json`, and the `dragonbot` folder. If GitHub still shows only the original README and LICENSE, the automation files have not been pushed there yet; cloning that version will not provide the app. The initial Docker examples use `~/Downloads/dragonkind`; the working Git checkout uses `~/Downloads/dragonkind-git`. The native background setup above moves the whole checkout to `~/Projects/dragonkind-git`; use that location afterward.

Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) for your computer and open it. Wait for its engine to finish starting. You do not need to install Python separately to run the Docker app.

### macOS setup (Terminal)

Install the Docker Desktop version for your Mac's chip (Apple silicon or Intel). Then open Terminal:

```bash
cd "$HOME/Downloads/dragonkind"
docker --version
docker compose version
# Create .env only if it does not already exist; preserve existing credentials.
if [ ! -e .env ]; then cp .env.example .env; fi
chmod 600 .env
open -e .env
```

Use plain text when editing `.env`, save it, then continue with **Email and website settings** below. The container image must support your Mac's architecture; if Docker reports “no matching manifest,” the image/platform needs adjustment before you can run it.

### Windows setup (PowerShell)

Install Docker Desktop and use its WSL2 backend with **Linux containers**. Follow Docker Desktop's prompts to enable WSL2 and restart Windows if requested. Open PowerShell:

```powershell
Set-Location "$HOME\Downloads\dragonkind"
docker --version
docker compose version
# Preserve an existing .env file and its credentials.
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

Save the file as `.env`, not `.env.txt`. The app runs inside Linux containers; the commands here run from Windows PowerShell. Continue with the settings below.

## Email and website settings (both systems)

Edit the local `.env` file to include:

```dotenv
MAIL_USER=rljr.code@gmail.com
MAIL_PASSWORD=replace-with-your-google-app-password-without-spaces
SHADOW_PAUSE_SCOPE=account
```

Replace the example password locally with your Google app password, not your regular Gmail password. Do not paste credentials in chat, commit them, or share `.env`. The project excludes `.env` from Git and the Docker build context. Google two-step verification and account permission to use app passwords are required; this prototype does not implement OAuth. IMAP and authenticated SMTP access must be allowed. Gmail authentication and forwarded-code retrieval have succeeded in user testing.

Configure forwarding from each of your other eight Gmail inboxes to `rljr.code@gmail.com`, preferably filtered to Dragonkind verification messages. Complete Gmail's forwarding confirmation. The `rljr.code@gmail.com` account already receives its own login messages directly. Preserve the original sender and recipient when forwarding; stripped-down code-only messages are not supported.

Required live-site configuration:

| Variable | Meaning |
| --- | --- |
| `LOGIN_ENTRY_SELECTOR` | Optional welcome button that reveals the login form; supplied HTML uses `button[data-reveal-trigger][data-step="4"]` |
| `EMAIL_SELECTOR` | Email login field; supplied HTML uses `#next-reader` (a text input, not type=email) |
| `EMAIL_SUBMIT_SELECTOR` | Supplied HTML uses `button[aria-label="Send me a code"][type="submit"]` |
| `MFA_SELECTOR` | Code field: `#next-code` |
| `MFA_AUTO_SUBMIT` | `true`: entering the code automatically advances; no submit click |
| `MFA_SUBMIT_SELECTOR` | Optional; required only if `MFA_AUTO_SUBMIT=false` |
| `AUTH_READY_SELECTOR` | Custom-mode post-login marker: `a.button[href="/archway"]`; recorded mode recognizes exact Brave Threshing or Continue your story links |
| `CHOICES_SELECTOR` | Story entry links/buttons, `button[data-page-next]`, and `label[for^="choice-"]`; recorded mode also recognizes exact Continue your story entry controls with existing `.env` files |
| `CHOICE_SUBMIT_SELECTOR` | `button[data-choices-submit][form="choices"]`; used only after selecting a labeled radio option |
| `DEATH_SELECTOR` | Terminal result span containing the supplied “Reconsider your risk-to-reward ratios … come back in a few hours.” message; see `.env.example` |
| `DEATH_NARRATIVE_SELECTOR` | Supplied “Sometimes they don’t.” / “snapping your neck” narrative markers; these allow bounded Continue clicks but do not start cooldown |
| `DEATH_PAGE_NEXT_SELECTOR` | `button.onward[data-page-next]` on a recognized death narrative page only |
| `DEATH_CONTINUE_SELECTOR` | Leave blank for the supplied result page, which links directly to Rotunda |
| `ROTUNDA_SELECTOR` | `a.onward[href="/rotunda"]`, the final result’s Continue link; excludes the header navigation icon |
| `COOLDOWN_SELECTOR` | `#cooldown-label`, verified after entering Rotunda and before signing out |
| `PROFILE_SELECTOR` | `button[popovertarget="profile"]` opens the profile popover |
| `SIGN_OUT_SELECTOR` | `button.text-link[type="submit"]:text-is("Sign out")` in the visible profile popover |
| `MFA_ORIGINAL_SENDER` | Confirmed sender: `hello@dragonkind.com` |

`MFA_SELECTOR` is confirmed as `#next-code`. Code entry automatically advances to the page containing “Brave Threshing.” Set `MFA_AUTO_SUBMIT=true` and `AUTH_READY_SELECTOR=a.button[href="/archway"]`; leave `MFA_SUBMIT_SELECTOR` blank. Selectors for the supplied story controls are now included in `.env.example`. Each labeled option is selected and its linked radio input verified before clicking “Next Scene.” The post-death controls supplied by the user are now included: Continue, Rotunda, Profile, Sign out. The supplied terminal retry message now identifies the result, and `#cooldown-label` confirms the site cooldown after entering Rotunda. Death prose can vary. The checklist follows a bounded result sequence and requires the site cooldown panel. Unrecognized endings are retried. One red-dragon walkthrough has completed in the native runner; the remaining branches and full rotation still need live validation. Existing `.env` files are not automatically updated from `.env.example`; copy the changed settings manually while preserving your password.

Selectors accept Playwright syntax, including CSS and `text=...`. Inspect the actual site in browser developer tools. Do not invent selectors or use a broad `button` selector. A password step, iframe, custom code widget, differently structured story branches, or a logout confirmation may require adapting this prototype after live inspection.

The default code regex matches the supplied “Your confirmation code is …” wording and accepts six letters/digits with an optional middle hyphen (for example, `A1B-2C3`). It avoids treating ordinary six-letter words in the email as codes. Forwarded plain-text Gmail messages are supported; HTML-only forwards are rejected. For an isolated setup test, use one account in `route.json` and a separate data directory before starting the nine-account replay. Use separate folders and no concurrent runners for the same state volume.

### Email submission

`LOGIN_FLOW=recorded` is the default and follows the supplied codegen recording: click **Welcome, Candidate**, click the **Email Address** textbox, fill the configured address, and click the **Send me a code** button. These controls are located by their exact accessible role/name. MFA uses the **Six-character code** textbox. The automated runner reads the new verification email from the configured inbox and waits for the code field to disappear and authenticated controls to appear. The story entry can be **Brave Threshing** or **Continue your story**. The full scheduler returns directly opened game pages to `/rotunda` to use that recorded entry path; a URL change alone never proves authentication.

The default `LOGIN_EMAIL_CASE=original` preserves the configured email spelling/case. Existing `.env` files should set `LOGIN_FLOW=recorded` and `LOGIN_EMAIL_CASE=original` to match the successful recording. The CSS login selector settings and paced keyboard entry remain available with `LOGIN_FLOW=custom`; `EMAIL_TYPING_DELAY_MS` only applies in that mode. There is no fixed page-loading or post-entry sleep, and the obsolete `EMAIL_SUBMIT_DELAY_SECONDS` setting is ignored. Both modes wait for the control to be rendered/actionable before clicking.

Native form submission waits for DOM readiness and reports its HTTP status. An HTTP 422 response closes the browser, opens a fresh browser/form, and retries once, refreshing the inbox UID boundary before each submission. A second rejection, HTTP 429, or other HTTP 4xx/5xx response schedules the account for retry and saves a masked screenshot when possible. The Docker HTTP 422 rejection remains unresolved in live testing; the recorded locator/input changes have only been validated with local browser fixtures.

### Slow intro and page loads

The illustrated intro can appear before the login controls become visible. The login flow waits for visible controls and checks that their ancestors are no longer transparent before typing/clicking, instead of treating an HTTP 200 response or `DOMContentLoaded` as readiness. `PAGE_LOAD_TIMEOUT_SECONDS=300` controls each browser navigation/action/readiness wait, including login and story scenes. The bot proceeds as soon as the required controls appear; it does not sleep for the full timeout. Each browser navigation/action/readiness wait is capped at five minutes (300 seconds), even if a larger value is configured. Smaller positive values are supported. Existing `.env` files should be updated to `PAGE_LOAD_TIMEOUT_SECONDS=300` to use the full cap. It prints a loading message before the initial wait. A timeout still pauses the runner; a loading screen alone does not establish a new entry button or a broken selector.

## Build and run (both systems)

Run these commands in Terminal on macOS or PowerShell on Windows, from the project folder, after saving all required settings:

```sh
docker compose build
docker compose run --rm dragonbot python -m dragonbot check
```

Only proceed if both commands succeed. `check` checks that required settings are present; it does not test the Gmail password, mail delivery, or live website selectors. A successful check does not establish readiness for unattended use.

For the first live trial, temporarily keep just one account in `route.json`. Run in the foreground so you can watch for the verification email request:

```sh
docker compose up
```

Forward the newly requested email if it is not forwarded automatically. Confirm one full login, expected story choices, death detection, logout, and email notification before enabling all configured accounts. A mismatch pauses the app for review rather than guessing another action.

Press **Control+C** to stop foreground operation on either system. After live validation, background operation uses:

```sh
docker compose up -d
docker compose logs -f
```

When following background logs, Control+C exits the log viewer and leaves the service running. To stop the service:

```sh
docker compose down
```

Keep Docker Desktop running and the computer awake for scheduling to continue. Compose retries a failed process up to three times and leaves intentional pauses stopped. Start the service explicitly after restarting Docker Desktop or the computer, and review any interrupted-run pause. After code or dependency changes, rebuild with `docker compose build` before starting again.

### Move from Mac to Windows (or back)

Stop the service on the old computer with `docker compose down`. Copy the project and `data/` privately to the new computer; `data/state.json` contains cooldowns and pauses. Create `.env` securely on the new computer, install Docker Desktop, and repeat build/check/start. Do not run both copies at once. Git does not transfer ignored `.env` or `data/` files. Running containers do not transfer between devices; each computer builds its own image.

### Common setup problems

- **Cannot connect to the Docker daemon:** open Docker Desktop and wait for its engine to start.
- **No compose.yaml / no configuration file:** change into the folder containing `compose.yaml`.
- **Missing .env:** follow the creation command for your operating system and check that Windows did not add `.txt`.
- **Missing configuration:** fill in every required selector and the genuine verification sender in `.env`.
- **Gmail login rejected:** check the app password, two-step verification, and account policy. Never put the password in logs or support messages.
- **Timed out waiting for a code:** check forwarding, original From/To headers, sender configuration, and the code format. Forward the current email after its request, not an old one.
- **Image download blocked:** the machine needs access to Microsoft's container registry and its image download hosts, plus the Python package registry during build. The cloud instance also needs website access; saved network settings do not prove access has been applied.

## Review a pause

Read the notification and check `data/state.json` for the pause reason and checkpoint details. Screenshots of checkpoint errors preserve the current reveal state and mask text-entry fields.

Known resumed story choices are identified from the visible page with `--resume-stories`. Shadow pauses still require your review; clear a selected account's pause only after handling the event and confirming that the site can re-enter its recorded route. Stop the service with `docker compose down`, then explicitly clear the selected account's pause:

```sh
docker compose run --rm dragonbot python -m dragonbot reset --account rljr.code@gmail.com --confirm-site-reset
docker compose up
```

This keeps any existing cooldown, completed checklist rows, and pending alerts. Other configured accounts with a global-scope pause keep the runner paused until reviewed and reset. An active verification replay requires the same nine configured accounts. Account-only shadow pauses stay account-only. Re-adding an account with an unresolved global pause blocks the runner again. Do not reset merely to retry an unexplained page mismatch. Check pending mail notifications before resetting.

## Development checks (optional)

These tests use local browser fixtures and do not log into the real site or send email. To run them without Docker, install Python 3.12 or later first.

macOS Terminal:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m unittest discover -s tests -v
```

Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests can also use an existing `chromium` executable on PATH or the browser at `TEST_CHROMIUM_PATH`. Use the existing checkout; a separate Git worktree is unnecessary.

## Diagnose a rejected login without sending another code

```sh
docker compose run --rm dragonbot python -m dragonbot diagnose-login --account leggejr.co@gmail.com
```

This opens the public login page, uses the same email typing and arrow-click functions as the runner, and intercepts the outgoing `/enter` POST before it reaches the server. All non-GET/HEAD requests are blocked during the diagnostic, and service workers are disabled so they cannot bypass that interception. No verification email is requested, game choices are not made, and saved pauses/cooldowns are untouched. Output includes the actual submitted `reader` email, form-field names, and booleans for cookie/CSRF/header presence. Token values, cookie values, other form values, and credentials are excluded. Compare the email and field names with a successful manual-browser submission. This does not reproduce a server response because the POST is deliberately blocked.

Public-page inspection confirmed `POST /enter` with the `reader` field and a hidden `_csrf_token`. The site sends `Referrer-Policy: no-referrer`, so an absent Referer header in diagnostics is expected; the app preserves that policy. Rendering/readiness changes and a bounded fresh-form retry have not yet been verified against the live address rejection.

## Record a manual walkthrough on macOS

Stop the bot first. Codegen runs a visible browser and Playwright Inspector on the Mac desktop, outside the headless Docker container. Python 3 is required; install it from python.org if `python3` is unavailable.

```bash
cd "$HOME/Downloads/dragonkind-git"
docker compose down
git pull --ff-only
bash scripts/record-mac.sh
```

The script prepares an ignored local `.venv`, installs the pinned Playwright version and Chromium, and starts codegen. Record the welcome screen, email entry, and arrow click. In Inspector, turn **Record off before entering MFA**, log in manually, then turn Record back on for the story, choices, death pages, Rotunda, Profile, and Sign out. If login is rejected in this visible browser too, stop and report that outcome. This is a manual live walkthrough and story choices can consume an account's available attempt.

Close the recorder browser when finished. Generated Python is saved in a timestamped `data/recording-*.py` file. Review it and remove verification-code literals before sharing it. Recording files stay local: `data/` is excluded from Git and Docker builds. Do not run the generated script automatically; it needs review and the scheduler/MFA logic added around the recorded actions. Codegen records locators and actions, not a full network diagnosis.

The automation launches a separate Chromium process for each account run. An HTTP 422 login retry closes the old context and browser before launching its replacement. During email review the current browser stays open while the scheduler waits for an answer. Between eligible runs the scheduler enforces cooldowns with Chromium closed. `docker compose down` stops the scheduler and browser. Saved reviews, cooldowns, and pauses persist locally.

## Replay the recorded login on your Mac

To reproduce the visible Chromium login from codegen, stop Docker and run:

```bash
cd "$HOME/Downloads/dragonkind-git"
docker compose down
git pull --ff-only
bash scripts/replay-login-mac.sh ralphleggejr.apple@gmail.com
```

This installs/uses native Playwright in `.venv`, opens a new visible browser, performs the recorded welcome → click email field → fill email → click arrow sequence, and waits for the code field. Enter the verification code directly in that browser. The replay waits for the code field to disappear, visits the recorded `/rotunda` URL when needed, and confirms authenticated UI (Brave Threshing, Profile, a cooldown, or an already-started game) before closing the entire browser. It stops before clicking any story choices. It does not load `.env`, read Gmail, record the code, save browser storage, reset the site's state, or change `data/state.json`. Supply another authorized account as the script's argument if needed. The normal Docker runner keeps automatic forwarded-email MFA and the full game route.

The replay requests a real login code. If it gets HTTP 422, it reports that response and closes; it does not retry. Its native desktop execution still needs validation on your Mac. This test separates visible Mac Chromium from the Docker runtime while keeping the recorded login actions consistent.

## Test automatic forwarded-email MFA in a visible Mac browser

After a successful code request/forwarding test, test inbox matching and automatic code entry without starting a game:

```bash
cd "$HOME/Downloads/dragonkind-git"
docker compose down
git pull --ff-only
bash scripts/test-login-mac.sh ralphleggejr.apple@gmail.com
```

This launcher installs native Playwright and python-dotenv in `.venv`, opens visible Chromium, and reads mail settings from the local `.env` without overriding existing exported values. It establishes a fresh inbox UID boundary, requests one login code, waits for the matching forwarded email, and fills MFA automatically. Leave the browser untouched during this test; do not enter the code or click Brave Threshing yourself. The browser closes after authenticated UI is confirmed. A cooldown label or an already-started game can also confirm authentication, without starting/restarting the story. It does not modify pause/cooldown state, persist browser storage, record codes, or make game choices. Native Mac success does not establish Docker readiness.

The manual replay now reports user-closed windows as a cancelled test instead of a TargetClosedError traceback. Navigation to the recorded Rotunda URL happens only when the code field has disappeared and the browser has not already reached Rotunda, Archway, or Play; authenticated UI markers are still required. If you manually click through while replay is waiting, it can recognize authenticated game UI, but it never clicks those story controls itself.

## Run all nine accounts in the verified Mac browser mode

`route.json` lists all nine addresses in rotation order: `ralphleggejr@gmail.com`, `ralphleggejr.apple@gmail.com`, `leggetechsolutions@gmail.com`, `leggefamilyco@gmail.com`, `rljr.code@gmail.com`, `rlegge.code@gmail.com`, `leggejr.co@gmail.com`, `10249southlawncir@gmail.com`, and `ralphlegge.code@gmail.com`. Enable forwarding from the new `ralphlegge.code@gmail.com` inbox to `rljr.code@gmail.com` before starting its first attempt.

`ralphleggejr@gmail.com` is restored as the first account. An old saved login pause for this account must be cleared locally before restarting; see the restart commands below. Expired cooldowns become eligible automatically. Existing future cooldown deadlines and other accounts' shadow pauses are preserved.

If your local `route.json` still has the single-account test configuration, preserve that edit in a Git stash before pulling the current account file. Keep the stash; do not pop it over the new configuration:

```bash
cd "$HOME/Downloads/dragonkind-git"
docker compose down
git stash push -m "Preserve single-account test configuration" -- route.json
git pull --ff-only
bash scripts/run-mac.sh --retry-login-errors
```

The launcher reads your local `.env` and runs the full scheduler with native **visible Chromium**, matching the login/MFA test that succeeded on your Mac. It uses recorded login actions and the configured email's original case. It runs one account at a time, obtains each account's MFA from the `rljr.code@gmail.com` inbox, follows the route, and closes Chromium completely after each account run and before a rejected-login retry. Keep forwarding enabled for the other eight accounts; the inbox account receives its own codes directly. Keep the Mac awake and leave automation browser windows untouched. Stop the scheduler with Control+C. Do not run Docker or a second native scheduler at the same time.

`--retry-login-errors` is an optional legacy recovery flag for saved step-0 HTTP 422 `LoginRequestRejected` failures. Normal startup now schedules retries for known saved login/mail/story errors automatically, so this flag is not needed for the current service. Protected shadow/unusual-option pauses remain intact, and all cooldown deadlines are preserved. Do not delete `data/state.json`.

If a logged-in account is already cooling down, the runner confirms the site deadline, signs out, and moves on. It inspects resumed stories against the saved checklist choices and guards recognized post-tree scenes.

One full visible-browser Mac rotation has completed for all eight accounts, including both recorded dragon branches, cooldown confirmation, logout, and account handoff. The user has also confirmed the four-hour replay. Native headless login returned HTTP 422, so keep the visible browser mode. Live shadow handling and Docker login still need validation.

If the browser closes and the Terminal prompt returns after the first account, inspect `data/state.json`. A global pause stops the remaining accounts even when all addresses are configured. The console now prints the pause reason and distinguishes entering MFA, waiting for the verification form to close, waiting for authenticated controls, and waiting for the story start/cooldown panel. `Login confirmed (authenticated)` means that a logged-in control such as Profile was found; the scheduler still needs a recognized Brave Threshing/Continue your story entry or the site's cooldown panel before proceeding.

Failures before the story starts also save `login_diagnostic` in that account's state and print it to the console. This contains only the known page path, document readiness, and counts/visibility of known controls. It excludes query strings, input values, verification codes, cookies, tokens, and page text. Share this diagnostic and the reported stage when troubleshooting. Do not delete the state or automatically clear unknown timeouts; retain cooldowns and review the cause before resetting the affected account. A successful login-only test does not clear an existing scheduler pause.

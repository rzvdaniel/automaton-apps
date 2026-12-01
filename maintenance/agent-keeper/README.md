# Agent Keeper

Starts the next agent issue itself and shows the queue. The **Pick up** Action runs every 10 minutes (turn it on, off or run it from Studio's **Actions** tab, like any Action): it does nothing while an `agent-issue.yml` run is queued or running (or an old `agent:go` issue is open), skips cards labelled `agent:failed`, sends cards with `needs-shape` or no **Done when** back to Inbox, dispatches `agent-issue.yml` in automaton for the card's repository (`repo` and `number` inputs, no label) and moves the card to **Running**. The run that ends and starts a pass through `agent-board.sh kick` sends its id as `ignore_run` in the Action input; that run does not count as busy. It skips a Ready card whose own pull request is already merged, without moving or commenting, unless a "next round" comment from rzvdaniel or rzvdaniel-bot is newer than the merge. Pick up moves a card only from **Ready for agents** to **Running** (and a card that fails the shape check to Inbox); the `agent-issue.yml` run moves its card by its own `agent/<N>-` pull request (merged: Done; otherwise Inbox with the failing gate lines), and skips while no runner labelled `agent` is registered. It also moves an Inbox card labelled `queue-when-unblocked` to the bottom of **Ready for agents** once every issue blocking it (GitHub's issue dependencies, any repository) is done (closed as completed, closed by a merged pull request, or its card is in Verify or Done): it comments "Unblocked by …; queued." and removes the label. A blocker closed as not planned gets one comment and the card stays in Inbox. It needs no host access, only GitHub (the secret `AGENT_GH_TOKEN`).

The page has three tabs, built from the v3 mock (`design/mocks/agent-keeper.html`):

- **Queue** fills the window. A strip shows Pick-up (next and last run, token health), Running now (issue, tool and model, pull request, steps up to the merge gate) and Needs you (**Read run**, **Run again**). Below, Next up and Recent runs share the height and scroll inside. The Pick-up card has **Run now** (administrators): the same pass as the schedule, one at a time, with its result line ("Picked …" or why not). Next up shows the pull request state: `PR open`, `PR merged` (the issue stays open and waits for the rest, for example when the PR says `Part of`) or `PR closed`. Recent runs are tagged Gemini or Claude ("fell back to Claude" when it did) with a per-tool summary (runs, median time, pull requests); they include runs of issues that left the board or closed, read from the repositories' last 8 days of "Agent run:" comments (up to 3 calls per repository, plus one GraphQL call every 10 minutes for their pull requests).
- **Machine** (the page scrolls): tiles for the runner, each disk and today's agent runs; one card per agent tool found on the machine (runs and agent time today, busy time in the last 5 hours and this week); Agent tools with what each is used for; the GitHub runner. Refreshed every 5 minutes while the page is open.
- **Setup**: the agent tool and model per role (read from the settings), board and pick-up health, this machine (set up again) and Remove from GitHub.

**Where the run numbers come from.** The implementer step of `agent-issue.yml` comments one line on the issue: `Agent run: tool claude, model sonnet, 12 min, fallback: no, exit 0.` (automaton#1866). The app reads those lines from the board cards' recent comments (the last 30 per card), so the tags, the per-tool summary and the Machine usage cover the runs they still show. A run counts as successful when its exit is 0 and its run opened a pull request. The tools do not report plan limits, so no limit is shown.

**Runs at once** (`AGENT_PARALLEL`, 1 or 2, default 1): with 2, Set up also registers a second runner service (`actions-runner-2`, its own work folder) and Pick up starts a second card only when the running one is in another area (an `area:<name>` label; cards in other repositories are their own area; a card with no known area never runs beside another). The test-server lock between runs and re-requesting reviews on PRs the merge gate blocks are workflow-side and not part of this app. With several tools in `AGENT_POOL` the second card goes to a tool that runs no card (Pick up notes the tool in a comment, `Agent Keeper started this card on <tool>`); if every tool that is not limited is busy, nothing is picked and the message says so. A pool of one tool still runs two cards on it. Set back to 1, Set up stops the second runner and removes its service; Remove (with a removal token) unregisters it.

**Pick now.** `POST /api/pick-now` with `Authorization: Bearer <token>` runs the same pass as the Pick up Action, so the end of an agent run can start the next card at once (a workflow step with `if: always()` that only warns when the call fails). On Setup an administrator presses **Create token**; the token is shown once, only its SHA-256 is saved, it is never logged, and a new one replaces the old. A wrong or missing token gets 401 after a 2-second delay; a pass already running gets 409. The 10-minute schedule stays as the safety net. The app declares `/api/pick-now` open (`openPaths`), so CI can reach it on the app's private address without signing in to Automaton while the rest of the app stays behind Studio's login; standalone, expose that one path and keep the rest behind your login.

Turns a machine that only has an Automaton Runner into a GitHub Actions agent machine, with no SSH. From one page it installs Claude Code, gh, git, Docker and the build tools, registers the machine as a self-hosted GitHub Actions runner with the `agent` label and runs it as a service.

**It runs commands as root on the machine.** It does that through the platform permission `runner:host-exec` (and `server:read`, only so the Verify Action can read the installed server version), which works only when a system administrator has:

1. turned on host access for the server (Studio, an app's **Admin** tab, setting `HostExec.Enabled`, off by default);
2. made the app's owner a system administrator;
3. approved this app for the machine: `automaton permissions approve <app> runner:host-exec --runner <machine>`.

Anyone who can change this app's code or settings controls that machine. A new deploy or catalog update suspends the approval until an administrator approves again.

## Install and set up

1. Install the Machine Management Runner on the machine (that is the only command you ever run by hand there).
2. Install **Agent Keeper** from **Apps -> Catalog** and fill in the settings below (`AGENT_MACHINE_ID` is the machine's id in Studio, Runners).
3. A system administrator approves `runner:host-exec` for that machine (above).
4. Open the app's page. In GitHub open the repository's **Settings -> Actions -> Runners -> New self-hosted runner** and copy the registration token. Paste it into **Set up** and press the button. The token is valid for one hour.

| Page action | What it does |
| --- | --- |
| **Set up** | Installs what is missing (tools, user, runner software), registers the runner, installs and starts its service. Run it again safely: it changes nothing that is already done, and it needs no token once the machine is registered. |
| **Remove** | Stops the service, unregisters the runner on GitHub (needs a removal token from the runner's page on GitHub) and removes the service. The tools stay. Set up brings it back. |
| **Update tools** | Upgrades gh, git, Docker (when installed with apt) and Claude Code. |
| **Refresh status** | Reads the runner service (running, idle or busy, current job), the tool versions and the disk. |

An administrator starts every host run on the page, because the platform requires the viewer token of the system administrator who starts a host command. For the same reason the machine status refreshes only while an administrator has the page open, and the Actions Pick up and Verify use GitHub (and, for Verify, the server's health) and no host. Press **Update tools** now and then. **Run again** also needs an administrator.

## What to know before you use it

- **Pinned downloads.** Set up installs a runner version and Claude Code version pinned in `scripts/setup.sh`, with the runner's SHA-256 pinned per CPU type (x64, arm64), so a changed release on GitHub is not installed unnoticed. Newer versions are a pull request that changes those lines. Claude Code's installer script itself is still fetched from claude.ai over TLS and verifies the pinned version's own checksum. The runner updates itself later as GitHub requires.
- **`--replace`.** Set up registers with `--replace`, so it takes over an existing runner with the same name in that repository or organisation. Use a unique `AGENT_RUNNER_NAME`.
- **What Remove leaves behind.** Remove unregisters the runner (its credentials are deleted) and removes the service. It keeps the runner folder `~<user>/actions-runner`, including `_work` with checked-out code and job leftovers, the user, and the installed tools. Delete those by hand if you want them gone.

## No secrets stored

- The registration or removal token is typed into the page, travels to the script on standard input (never in the script text, arguments or logs of this app), is used once and is never saved. The platform masks any output line that repeats it, and the app removes it from the output it keeps.
- `CLAUDE_CODE_OAUTH_TOKEN` lives only in the repository's GitHub secrets, which you add once under **Settings -> Secrets and variables -> Actions**. This app never reads it.
- `AGENT_GH_TOKEN` is this app's secret (Studio, the app's secrets): it reads and moves cards on the board, labels issues and starts `agent-issue.yml`. It is sent only to api.github.com and never shown or logged.
- The Queue and Setup tabs show a red line when a classic token lacks the project, repo or workflow scope (read from GitHub's `X-OAuth-Scopes` header, once an hour) or when no token is saved. Fine-grained tokens send no such header, so they are not checked.
- The app keeps only the last log of each action and the last status in its data folder. The page shows the most recent of them, collapsed to one status line that opens on click.

| Name | Kind | Meaning |
| --- | --- | --- |
| `AUTOMATON_API_URL` | provided by the server | Address of this server's API; nothing to enter. |
| `API_BASE_URL` | setting, optional | Older override, used only when `AUTOMATON_API_URL` is not set. |
| `AGENT_MACHINE_ID` | setting, required | The machine's id (GUID) from Studio, Runners. |
| `AGENT_REPO` | setting, required | `owner/repo` (or an organisation name) the runner registers to. |
| `AGENT_RUNNER_NAME` | setting | The runner's name on GitHub, default `agent-keeper`. |
| `AGENT_RUNNER_LABELS` | setting | Comma-separated labels, default `agent`. |
| `AGENT_RUNNER_USER` | setting | The unprivileged user that runs the service, default `agent`; created if it does not exist. |
| `AGENT_BOARD` | setting | The project board as `owner/number`, default `rzvdaniel/17`. |
| `AGENT_REPOS` | setting | Repositories whose Ready cards are picked, default `automaton automaton-apps automaton-monster`. |
| `AGENT_PARALLEL` | setting | Runs at once, `1` (default) or `2`. |
| `AGENT_POOL` | setting | The agents in order of preference, each `tool:model/reviewtool:reviewmodel` (`claude`, `agy` or `muse`; Muse models start with `muse-`): the first pair implements, the second does the review, the security pass and release verification. For example `muse:muse-spark-1.3-contributor/claude:opus claude:sonnet/claude:opus`: a card starts on Muse, reviewed by Claude Opus, and on Claude Sonnet when Muse is limited. Default `claude:sonnet/claude:opus`; the old `tool:model:strong` still works. A card starts on the first entry with quota left, passed to `agent-issue.yml` as `agent_cli`, `agent_model`, `review_cli`, `review_model`. One entry is enough. |
| `AGENT_FINISH_RUNNER` | setting | The runner label of the finish step; empty or `ubuntu-latest` means GitHub-hosted, where only `claude` is installed. A review tool other than `claude` on hosted runners is refused: no card starts and the Machine tab says why. |
| Agent limits | kept on GitHub | When a failed run's note says Claude Code hit its usage limit, Pick up saves when it ends in the repository variable `AGENT_LIMITS` of the `automaton` repository and skips that agent until then; a card whose run failed on a limit goes back to Ready. The page shows each agent as available or limited until a time. Claude Code and Muse Code have an adapter; other tools are always available. Clock times in Claude Code's message are read as UTC, and Muse Code's "resets in 2h 10m" counts from now (one hour when it cannot be read); a note that names its tool (`tool muse`) is read for that tool; only a note written by the workflow's own login counts, and no limit lasts more than a week. The old `AGENT_*` repository variables Agent Keeper used to write on GitHub are no longer written or read by it; delete them (they only matter if `agent-issue.yml` refuses the new inputs). |
| `VERIFY_ENABLED` | setting | Default `true`. Set to `false` to stop scheduled release verification and show "Verification off" in the Queue. |
| pick-now token | generated on Setup | Bearer token for `/api/pick-now`; only its hash is kept in `data/state.json`. |
| `AGENT_GH_TOKEN` | secret | GitHub token with the project, repo and workflow scopes. |
| `AGENT_DOCKER_ACCESS` | setting | Default `false`. `true` adds the runner user to the `docker` group. **Warning: membership in the docker group is root on the host** (a container can mount `/` and run privileged), and the runner runs jobs from any branch or pull request that targets it. Leave it off unless you accept that; otherwise use rootless Docker. Turning it off later does not remove an existing membership. |

The runner's state on the page comes from the machine's runner service. GitHub's own view is under the repository's **Settings -> Actions -> Runners**.

## Muse Code (`muse`)

A Muse model id ending in `-contributor` (`muse-spark-1.3-contributor`, `muse-spark-1.2-contributor`) runs with contributor mode on, which is cheaper but shares the content with Meta, so use it only for public repositories; the owner's pool is `muse:muse-spark-1.3-contributor/claude:opus claude:sonnet/claude:opus` (the review model is used for release verification, never contributor).

Installing Muse Code and signing in are owner steps, on the machine as the runner user (`AGENT_RUNNER_USER`): install it with Meta's installer (it puts `~/.local/bin/muse`), then run `muse login`. Everything else is Set up: when `AGENT_POOL` has `muse`, it writes and loads `/etc/apparmor.d/muse`, which Ubuntu 24.04 needs because it blocks the user namespace Muse's shell sandbox uses ("bubblewrap loopback setup not permitted"). Set up says if Muse Code is not installed yet, and runs again safely. The page lists Muse Code under Agent tools once `muse --version` answers.

## Watch a run live and stop it

On the Queue tab, **Running now** shows the real step of the run and a **Watch live** button (administrators). The panel shows the
last 200 lines of the agent's output (new lines within about 3 seconds), the files changed, the test runs and progress chips, with a
Follow toggle. **Stop run** cancels the GitHub Actions run and puts the card back in Ready for agents with a comment.

GitHub serves a job's log only after it ends, so the app reads two files on the machine through `runner:host-exec`, written by
`agent-run.sh` under the runner user's `~/agent-runs/`: `<run id>.log` (the output; a line may start with `HH:MM:SS `, commands
start with `$`) and `<run id>.json` (`step` as picked, implement, pr, review or gate; `tool`, `model`, `reviewTool`, `files`, `added`,
`removed`, `testsPassed`, `testsRunning`, `limitMinutes`, `startedAt`). Tokens, `ghp_`/`gho_`/`ghs_` values, bearer values and the
app's own secrets are masked before the page sees a line. Writing the files in `agent-run.sh` is a change in rzvdaniel/automaton.

## Run it on its own

The page and its scripts work only through an Automaton Runner, and the Pick up and Verify Actions run only in Automaton (Verify reads the installed version with the app's `server:read` key, `APP_AUTOMATON_API_KEY`; `actions/verify/board.py` is a copy of `actions/pick/board.py`, because each Action runs from its own folder). Run on its own, the app starts and shows the queue (give it `AGENT_GH_TOKEN`) but cannot change any machine. Run it with a compose file of the `python:3.12-slim` image running `python main.py` from the built `dist` folder, port 8080, the variables above, and a volume on `/app/data` (`AUTOMATON_APP_DATA_DIR`) for the last results; keep it behind your own login. Its tests need only Python 3.12:

```sh
cd maintenance/agent-keeper && python -m unittest discover -p 'test_*.py' && (cd actions/pick && python -m unittest discover -p 'test_*.py')
```

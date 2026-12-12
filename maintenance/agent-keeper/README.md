# Agent Keeper

Set it up once and it picks cards from the board by itself; the board is the one place that shows the work. The **Pick up** Action runs every 10 minutes (and the workflow's `kick` starts a pass when a run ends): it starts a card only while fewer than **Runs at once** open cards are in **Running** (the board is the lock: a card left in Running, even with no run, holds the slot until it is moved; an old `agent:go` issue also counts) and no `verify-release.yml` run is active (it uses the same workflow concurrency group `agent` as agent runs, and GitHub cancels all but one waiting job), skips cards labelled `agent:failed`, sends cards with `needs-shape` or no **Done when** back to Inbox, dispatches `agent-issue.yml` in automaton for the card's repository and moves the card to **Running**. It skips a Ready card whose own pull request is already merged, unless a "next round" comment from rzvdaniel or rzvdaniel-bot is newer than the merge, and moves an Inbox card labelled `queue-when-unblocked` to the bottom of **Ready for agents** once every issue blocking it is done. The run's own `Agent run:` comment on each issue stays (it is also the usage-limit note). Read waiting, running and failed cards on the board; a failed card goes back by moving it to Ready; a run is cancelled on GitHub; The **Nightly check** Action runs at 02:00 UTC and dispatches `release-install-check.yml` in automaton with `depth: full` and `mode: all` for the newest server release; it does nothing when that release already has a passed or running full run, and a night missed while the app was stopped is started on the next start. The last dispatch is kept in the repository variable `AGENT_NIGHTLY` and the Machine page shows its release, result and run link. **Run now** stays available as the Pick up Action in Studio's Actions tab. It needs no host access for this, only GitHub (the secret `AGENT_GH_TOKEN`).

The page has two tabs:

- **Machine** (default, read-only; an old `#queue` address opens it): the runner, the disks and the tool versions, one card per agent of the pool (available, limited until a time, or working, with its role), and one picker line: "Pick up: last pass 21:10, token ok" or "Pick up: GitHub token rejected". Below it the page says why nothing is picked: "Waiting for the release check of 0.2.234, started 18:10" while a release check runs, otherwise the last reason a pick-now pass kept (usage limit, a card in Running, runner not set up) with its time, and how long the last release checks took. Refreshed every 5 minutes while an administrator has the page open.
  The page also lists "Waiting for you": each card the keeper paused (ticket not ready, merged PR skipped, blocker not planned, 2 fix rounds) with its link and the comment's `Waiting for:` and `To continue:` lines, oldest first. A card leaves the list once the owner or bot comments again, or it moves out of Inbox/Ready.
- **Setup**: Set up, Remove, Update tools, the pick-now token, and the pool and board settings (read from the settings).

The page reads `/api/agents` (the pool with `limitedUntil`, one GitHub request) and `/api/picker` (the last `agent-issue.yml` run start and whether GitHub accepts the token for the board, at most two requests), each kept for 30 seconds.

**Runs at once** (`AGENT_PARALLEL`, 1 or 2, default 1): with 2, Set up also registers a second runner service (`actions-runner-2`, its own work folder) and Pick up starts a second card only when the running one is in another area (an `area:<name>` label; cards in other repositories are their own area; a card with no known area never runs beside another). The test-server lock between runs and re-requesting reviews on PRs the merge gate blocks are workflow-side and not part of this app. With several tools in `AGENT_POOL` the second card goes to a tool that runs no card (Pick up notes the tool in a comment, `Agent Keeper started this card on <tool>`); if every tool that is not limited is busy, nothing is picked and the message says so. A pool of one tool still runs two cards on it. Set back to 1, Set up stops the second runner and removes its service; Remove (with a removal token) unregisters it.

**Pick now.** `POST /api/pick-now` with `Authorization: Bearer <token>` runs the same pass as the Pick up Action, so the end of an agent run can start the next card at once (a workflow step with `if: always()` that only warns when the call fails). On Setup an administrator presses **Create token**; the token is shown once, only its SHA-256 is saved, it is never logged, and a new one replaces the old. A wrong or missing token gets 401 after a 2-second delay; a pass already running gets 409. The 10-minute schedule stays as the safety net. The app declares `/api/pick-now` open (`openPaths`), so CI can reach it on the app's private address without signing in to Automaton while the rest of the app stays behind Studio's login; standalone, expose that one path and keep the rest behind your login.

Turns a machine that only has an Automaton Runner into a GitHub Actions agent machine, with no SSH. From one page it installs Claude Code, gh, git, Docker and the build tools, registers the machine as a self-hosted GitHub Actions runner with the `agent` label and runs it as a service.

**It runs commands as root on the machine.** It does that through the platform permission `runner:host-exec`, which works only when a system administrator has:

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

An administrator starts every host run on the page, because the platform requires the viewer token of the system administrator who starts a host command. For the same reason the machine status refreshes only while an administrator has the page open, and the Pick up Action uses GitHub and no host. Press **Update tools** now and then.

## What to know before you use it

- **Pinned downloads.** Set up installs a runner version and Claude Code version pinned in `scripts/setup.sh`, with the runner's SHA-256 pinned per CPU type (x64, arm64), so a changed release on GitHub is not installed unnoticed. Newer versions are a pull request that changes those lines. Claude Code's installer script itself is still fetched from claude.ai over TLS and verifies the pinned version's own checksum. The runner updates itself later as GitHub requires.
- **`--replace`.** Set up registers with `--replace`, so it takes over an existing runner with the same name in that repository or organisation. Use a unique `AGENT_RUNNER_NAME`.
- **What Remove leaves behind.** Remove unregisters the runner (its credentials are deleted) and removes the service. It keeps the runner folder `~<user>/actions-runner`, including `_work` with checked-out code and job leftovers, the user, and the installed tools. Delete those by hand if you want them gone.

## No secrets stored

- The registration or removal token is typed into the page, travels to the script on standard input (never in the script text, arguments or logs of this app), is used once and is never saved. The platform masks any output line that repeats it, and the app removes it from the output it keeps.
- `CLAUDE_CODE_OAUTH_TOKEN` lives only in the repository's GitHub secrets, which you add once under **Settings -> Secrets and variables -> Actions**. This app never reads it.
- `AGENT_GH_TOKEN` is this app's secret (Studio, the app's secrets): it reads and moves cards on the board, labels issues and starts `agent-issue.yml`. It is sent only to api.github.com and never shown or logged.
- The Machine and Setup tabs show a red line when a classic token lacks the project, repo or workflow scope (read from GitHub's `X-OAuth-Scopes` header, once an hour) or when no token is saved. Fine-grained tokens send no such header, so they are not checked.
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
| `AGENT_POOL` | setting | The agents in order of preference, each `tool:model/reviewtool:reviewmodel` (`claude`, `agy` or `muse`; Muse models start with `muse-`): the first pair implements, the second does the review, and the security pass. For example `muse:muse-spark-1.3-contributor/claude:opus claude:sonnet/claude:opus`: a card starts on Muse, reviewed by Claude Opus, and on Claude Sonnet when Muse is limited. Default `claude:sonnet/claude:opus`; the old `tool:model:strong` still works. A card starts on the first entry with quota left, passed to `agent-issue.yml` as `agent_cli`, `agent_model`, `review_cli`, `review_model`. One entry is enough. |
| Agent limits | kept on GitHub | When a failed run's note says Claude Code hit its usage limit, Pick up saves when it ends in the repository variable `AGENT_LIMITS` of the `automaton` repository and skips that agent until then; a card whose run failed on a limit goes back to Ready. The page shows each agent as available or limited until a time. Claude Code and Muse Code have an adapter; other tools are always available. Clock times in Claude Code's message are read as UTC, and Muse Code's "resets in 2h 10m" counts from now (one hour when it cannot be read); a note that names its tool (`tool muse`) is read for that tool; only a note written by the workflow's own login counts, and no limit lasts more than a week. The old `AGENT_*` repository variables Agent Keeper used to write on GitHub are no longer written or read by it; delete them (they only matter if `agent-issue.yml` refuses the new inputs). |
| pick-now token | generated on Setup | Bearer token for `/api/pick-now`; only its hash is kept in `data/state.json`. |
| `AGENT_GH_TOKEN` | secret | GitHub token with the project, repo and workflow scopes. |
| `AGENT_DOCKER_ACCESS` | setting | Default `false`. `true` adds the runner user to the `docker` group. **Warning: membership in the docker group is root on the host** (a container can mount `/` and run privileged), and the runner runs jobs from any branch or pull request that targets it. Leave it off unless you accept that; otherwise use rootless Docker. Turning it off later does not remove an existing membership. |

The runner's state on the page comes from the machine's runner service. GitHub's own view is under the repository's **Settings -> Actions -> Runners**.

## Muse Code (`muse`)

A Muse model id ending in `-contributor` (`muse-spark-1.3-contributor`, `muse-spark-1.2-contributor`) runs with contributor mode on, which is cheaper but shares the content with Meta, so use it only for public repositories; the owner's pool is `muse:muse-spark-1.3-contributor/claude:opus claude:sonnet/claude:opus`.

Installing Muse Code and signing in are owner steps, on the machine as the runner user (`AGENT_RUNNER_USER`): install it with Meta's installer (it puts `~/.local/bin/muse`), then run `muse login`. Everything else is Set up: when `AGENT_POOL` has `muse`, it writes and loads `/etc/apparmor.d/muse`, which Ubuntu 24.04 needs because it blocks the user namespace Muse's shell sandbox uses ("bubblewrap loopback setup not permitted"). Set up says if Muse Code is not installed yet, and runs again safely. The page lists Muse Code under Agent tools once `muse --version` answers.

## Run it on its own

The page and its scripts work only through an Automaton Runner, and the Pick up Action runs only in Automaton. Run on its own, the app starts and shows the agents and the picker line (give it `AGENT_GH_TOKEN`) but cannot change any machine. Run it with a compose file of the `python:3.12-slim` image running `python main.py` from the built `dist` folder, port 8080, the variables above, and a volume on `/app/data` (`AUTOMATON_APP_DATA_DIR`) for the last results; keep it behind your own login. Its tests need only Python 3.12:

```sh
cd maintenance/agent-keeper && python -m unittest discover -p 'test_*.py' && (cd actions/pick && python -m unittest discover -p 'test_*.py')
```

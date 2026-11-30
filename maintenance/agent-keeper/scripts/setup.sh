# Installs the tools and registers this machine as a GitHub Actions runner. Safe to run again: it only adds what is missing.
# Line 1 of stdin is the runner registration token; it is needed only while the runner is not registered yet.
IFS= read -r AK_TOKEN || AK_TOKEN=""

# Pinned versions: change them in a pull request. Runner checksums are from the GitHub release page of actions/runner.
RUNNER_VERSION=2.338.2
RUNNER_SHA_X64=baebf204307bac6193480852732f0aba2ae97b6c5597c244f4d5558390147c40
RUNNER_SHA_ARM64=670adb2f268fe21dcbb58b3db0e0aa9d5b3bddfe2c651481336e561ff86de945
CLAUDE_CODE_VERSION=2.1.330

log "packages"
missing=""
for p in git curl jq ca-certificates build-essential unzip python3 sudo; do
  dpkg -s "$p" >/dev/null 2>&1 || missing="$missing $p"
done
if [ -n "$missing" ]; then apt-get update -qq; apt-get install -y -qq $missing >/dev/null; fi
if ! have docker; then apt-get update -qq; apt-get install -y -qq docker.io >/dev/null; fi
if ! have gh; then
  mkdir -p -m 755 /etc/apt/keyrings
  curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg
  chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list
  apt-get update -qq
  apt-get install -y -qq gh >/dev/null
fi

log "user $AK_USER"
id -u "$AK_USER" >/dev/null 2>&1 || useradd -m -s /bin/bash "$AK_USER"
AK_HOME="$(getent passwd "$AK_USER" | cut -d: -f6)"
RUNNER_DIR="$AK_HOME/actions-runner"
# Membership in the docker group is root on this machine (a container can mount / and run privileged), and the runner runs
# jobs from any branch or PR that targets it. So it is added only when the setting AGENT_DOCKER_ACCESS is "true".
if [ "${AK_DOCKER:-false}" = "true" ]; then
  if getent group docker >/dev/null 2>&1; then usermod -aG docker "$AK_USER"; echo "WARNING: $AK_USER is in the docker group: its jobs can become root on this machine"; fi
else
  echo "docker access for $AK_USER: off"
fi

log "Claude Code"
if [ ! -x "$AK_HOME/.local/bin/claude" ]; then as_user "curl -fsSL https://claude.ai/install.sh | bash -s -- $CLAUDE_CODE_VERSION"; fi

# Muse Code (owner steps: install it as $AK_USER and run `muse login`): Ubuntu 24.04 stops its bubblewrap sandbox from creating a user
# namespace ("bubblewrap loopback setup not permitted"), so an AppArmor profile for its binary allows userns. Only when the pool has muse.
if [ "${AK_MUSE:-false}" = "true" ]; then
  log "Muse Code sandbox (AppArmor)"
  if have apparmor_parser && [ -d /etc/apparmor.d ]; then
    profile="$(mktemp)"
    printf 'abi <abi/4.0>,\ninclude <tunables/global>\nprofile muse %s/.local/bin/muse-bin-* flags=(unconfined) {\n  userns,\n  include if exists <local/muse>\n}\n' "$AK_HOME" > "$profile"
    if cmp -s "$profile" /etc/apparmor.d/muse; then
      echo "profile already in place"
    else
      install -m 644 "$profile" /etc/apparmor.d/muse && apparmor_parser -r /etc/apparmor.d/muse && echo "profile installed and loaded"         || echo "WARNING: could not load the Muse AppArmor profile; muse runs may fail with 'bubblewrap loopback setup not permitted'"
    fi
    rm -f "$profile"
  else
    echo "AppArmor is not on this machine; nothing to install"
  fi
  [ -x "$AK_HOME/.local/bin/muse" ] || echo "Muse Code is not installed for $AK_USER yet: install it and run muse login as that user (owner steps)"
fi

log "runner software"
if [ ! -x "$RUNNER_DIR/config.sh" ]; then
  case "$(uname -m)" in x86_64) arch=x64 ;; aarch64) arch=arm64 ;; *) echo "ERROR: unsupported CPU $(uname -m)"; exit 2 ;; esac
  version="$RUNNER_VERSION"
  case "$arch" in x64) sha="$RUNNER_SHA_X64" ;; arm64) sha="$RUNNER_SHA_ARM64" ;; esac
  tmp="$(mktemp -d)"
  curl -fsSL -o "$tmp/runner.tar.gz" "https://github.com/actions/runner/releases/download/v$version/actions-runner-linux-$arch-$version.tar.gz"
  echo "$sha  $tmp/runner.tar.gz" | sha256sum -c - >/dev/null || { echo "ERROR: runner checksum does not match"; rm -rf "$tmp"; exit 2; }
  mkdir -p "$RUNNER_DIR"
  tar -xzf "$tmp/runner.tar.gz" -C "$RUNNER_DIR"
  rm -rf "$tmp"
  chown -R "$AK_USER:$AK_USER" "$RUNNER_DIR"
  "$RUNNER_DIR/bin/installdependencies.sh" >/dev/null 2>&1 || true
fi

log "register"
if [ -f "$RUNNER_DIR/.runner" ]; then
  echo "already registered"
else
  [ -n "$AK_TOKEN" ] || { echo "ERROR: this machine is not registered yet; enter a runner registration token"; exit 2; }
  export ACTIONS_RUNNER_INPUT_TOKEN="$AK_TOKEN"
  (cd "$RUNNER_DIR" && runuser -u "$AK_USER" -- env HOME="$AK_HOME" ./config.sh --unattended --url "$AK_URL" --name "$AK_NAME" --labels "$AK_LABELS" --replace) >/dev/null
  unset ACTIONS_RUNNER_INPUT_TOKEN
  echo "registered"
fi

log "service"
if [ -z "$(service_name)" ]; then (cd "$RUNNER_DIR" && ./svc.sh install "$AK_USER") >/dev/null; fi
svc="$(service_name)"
if systemctl is-active --quiet "$svc"; then echo "running"; else (cd "$RUNNER_DIR" && ./svc.sh start) >/dev/null; echo "started"; fi

# "Runs at once" 2: a second runner service with its own work folder, so two agent issues can run side by side.
if [ "${AK_PARALLEL:-1}" = "2" ]; then
  log "second runner"
  RUNNER_DIR2="$AK_HOME/actions-runner-2"
  if [ ! -x "$RUNNER_DIR2/config.sh" ]; then
    mkdir -p "$RUNNER_DIR2"
    (cd "$RUNNER_DIR" && tar -cf - --exclude=./.runner --exclude=./.runner_migrated --exclude=./.credentials --exclude=./.credentials_rsaparams --exclude=./.service --exclude=./_work --exclude=./_diag .) | tar -xf - -C "$RUNNER_DIR2"
    chown -R "$AK_USER:$AK_USER" "$RUNNER_DIR2"
  fi
  if [ -f "$RUNNER_DIR2/.runner" ]; then
    echo "already registered"
  else
    [ -n "$AK_TOKEN" ] || { echo "ERROR: the second runner is not registered yet; enter a runner registration token"; exit 2; }
    export ACTIONS_RUNNER_INPUT_TOKEN="$AK_TOKEN"
    (cd "$RUNNER_DIR2" && runuser -u "$AK_USER" -- env HOME="$AK_HOME" ./config.sh --unattended --url "$AK_URL" --name "$AK_NAME-2" --labels "$AK_LABELS" --replace) >/dev/null
    unset ACTIONS_RUNNER_INPUT_TOKEN
    echo "registered"
  fi
  if [ ! -f "$RUNNER_DIR2/.service" ]; then (cd "$RUNNER_DIR2" && ./svc.sh install "$AK_USER") >/dev/null; fi
  svc2="$(tr -d '\r\n' < "$RUNNER_DIR2/.service")"
  if systemctl is-active --quiet "$svc2"; then echo "running"; else (cd "$RUNNER_DIR2" && ./svc.sh start) >/dev/null; echo "started"; fi
fi
# Back to 1: the second runner stops and its service goes, so only one runner is online. It is unregistered from GitHub when the token
# allows it (a registration token does not; Remove, with a removal token, unregisters it for good); its folder stays for a later 2.
if [ "${AK_PARALLEL:-1}" != "2" ] && [ -d "$AK_HOME/actions-runner-2" ]; then
  log "second runner off"
  RUNNER_DIR2="$AK_HOME/actions-runner-2"
  if [ -f "$RUNNER_DIR2/.service" ]; then (cd "$RUNNER_DIR2" && { ./svc.sh stop || true; ./svc.sh uninstall || true; }) >/dev/null 2>&1; fi
  if [ -f "$RUNNER_DIR2/.runner" ] && [ -n "$AK_TOKEN" ]; then
    export ACTIONS_RUNNER_INPUT_TOKEN="$AK_TOKEN"
    (cd "$RUNNER_DIR2" && runuser -u "$AK_USER" -- env HOME="$AK_HOME" ./config.sh remove --unattended) >/dev/null 2>&1 || true
    unset ACTIONS_RUNNER_INPUT_TOKEN
  fi
  echo "stopped"
fi
unset AK_TOKEN
echo "done"

# Vaultwarden

Self-hosted Bitwarden-compatible password manager packaged from the upstream `vaultwarden/server` container image (`1.33.2`, AGPL-3.0). Uses the upstream image (Strategy A) because compiling the Rust server and Angular web vault exceeds a small Runner's memory and build timeout.

## Inside Automaton

1. Install **Vaultwarden** from **Apps -> Catalog**.
2. Keep `SIGNUPS_ALLOWED` set to `false` (the default) so strangers cannot register.
3. Set the optional `ADMIN_TOKEN` secret to enable `/admin` and invite team members, or temporarily set `SIGNUPS_ALLOWED=true` while creating your first account and turn it back to `false`.
4. Connect any official Bitwarden browser extension, desktop app, or mobile app to your app's HTTPS address.

All vault data (SQLite database, RSA keys, attachments) is stored in Automaton's durable app data directory (`$AUTOMATON_APP_DATA_DIR/vaultwarden`).

## Run it on its own

```yaml
services:
  vaultwarden:
    image: vaultwarden/server@sha256:87edb99945da91bd7504ac1435495595af2e89ad2c7adc151ae5bf091ec8baf2
    user: "1000:1000"
    ports:
      - "8080:8080"
    environment:
      DOMAIN: "https://vault.example.com"
      ROCKET_PORT: "8080"
      SIGNUPS_ALLOWED: "false"
      ADMIN_TOKEN: "replace-with-argon2-or-long-random-token"
    volumes:
      - ./data:/data
```

| Environment variable | Description |
| --- | --- |
| `DOMAIN` | Full public HTTPS URL of the vault (no trailing slash). |
| `SIGNUPS_ALLOWED` | Whether open registration is enabled (`false` by default). |
| `ADMIN_TOKEN` | Optional secret enabling the `/admin` panel (for inviting users and configuring SMTP). |

Data volume: `/data` (when run directly) or `$AUTOMATON_APP_DATA_DIR/vaultwarden` (via `run.sh`).

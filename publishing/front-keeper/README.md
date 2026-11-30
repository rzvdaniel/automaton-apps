# Front Keeper

An organization's own page of the apps its Automaton server publishes, under its own name, logo and colour. It shows a grid of cards (icon, name, summary, category) with search and category chips, and a detail page per app (screenshots, description, an **Open** button to the app's public address). Light and dark follow the visitor's system; at phone width the cards stack in one column.

It only reads the server's public listing (`GET /api/public/marketplace/apps`), so publishing and `automaton listing ...` stay as they are. It does not replace the built-in store page.

## Public or private

Inside Automaton, Automaton's own sign-in sits in front. Leave the app private and visitors must sign in (the page answers 401 without a session); make it public (app access) and anyone can open it. Install a second copy for the other audience. The app has no login of its own and trusts no headers; it lists only apps that are already public.

## Settings

| Setting | Description |
| --- | --- |
| `TITLE` | Page title, for example "Acme apps". |
| `LOGO_URL` | Optional https address of your logo. |
| `INTRO` | Optional short line under the title. |
| `ACCENT_COLOR` | Brand colour as hex, for example `#0f766e`; anything else falls back to the default. |
| `CATEGORIES` | Optional, comma-separated: show only these categories. |
| `API_BASE_URL` | Server whose apps are listed. Empty inside Automaton (this server); required outside. |

Changes show after a reload.

## Run it on its own

It needs `main.py`, `store.py`, `index.html`, `front-keeper.css`, `front-keeper.js` and `ui/`. Standalone it has no sign-in: put it behind your own reverse proxy if the page must be private.

```yaml
services:
  front-keeper:
    image: python:3.12-slim
    working_dir: /app
    command: python main.py
    user: "1000:1000"
    volumes:
      - ./front-keeper:/app:ro
      - front-keeper-data:/app/data
    environment:
      API_BASE_URL: https://api.example.com
      TITLE: Acme apps
      ACCENT_COLOR: "#0f766e"
      AUTOMATON_PORT: "8080"
    ports:
      - "8080:8080"
volumes:
  front-keeper-data:
```

`AUTOMATON_PORT` is the port (default 8080). The data volume (`AUTOMATON_APP_DATA_DIR`, default `data`) is kept for the platform's contract; the app stores nothing in it. The list is cached for a minute, and the last good list is shown if the server cannot be reached.

## Tests

```sh
sh test.sh
```

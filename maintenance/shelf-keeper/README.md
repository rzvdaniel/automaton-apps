# Shelf Keeper

An optional page of the apps people can install from the catalogs you choose. It shows a hero with your title and intro, a search box with the biggest categories as pills (the rest under More), three-column cards where the whole card is the link, and a Show more button after 24 apps (the address keeps it, `?show=48`). Each app page shows icon, name, author, summary, screenshots, About (the description), tags and a facts card with the permissions it asks for and a source link. It never shows the app's README or docs. Light and dark follow the visitor's system; at phone width the cards stack in one column. Permissions show on the detail page, not on the cards, and there is no "Recommended" section.

Installing is out of scope: people install from Studio's Catalog. Shelf Keeper only lets your teams browse an approved list without opening Studio.

## Data

Each configured catalog's `catalog.json` is read live from `raw.githubusercontent.com` (cached for five minutes). A new catalog app therefore appears without any rebuild. Two catalogs are merged and sorted by name; if one cannot be read the other is still shown, and the last good list is kept if all fail. Only public GitHub repositories work.

## Public or private

Inside Automaton, Automaton's own sign-in sits in front. Leave the app private and visitors must sign in; make it public (app access) and anyone can open it. The app has no login of its own and trusts no headers.

## Settings

| Setting | Description |
| --- | --- |
| `CATALOGS` | Catalogs as `owner/repo` or `owner/repo@branch`, comma-separated. Default `rzvdaniel/automaton-apps`. |
| `TITLE` | Page title, for example "Acme approved apps". |
| `INTRO` | Optional short line under the title. |
| `LOGO_URL` | Optional https address of a logo shown above the title. |
| `ACCENT_COLOR` | Brand colour as hex, for example `#0f766e`; anything else falls back to the default. |

Changes show after a reload.

## Run it on its own

It needs `main.py`, `store.py`, `index.html`, `shelf-keeper.css`, `shelf-keeper.js` and `ui/`. Standalone it has no sign-in: put it behind your own reverse proxy if the page must be private.

```yaml
services:
  shelf-keeper:
    image: python:3.12-slim
    working_dir: /app
    command: python main.py
    user: "1000:1000"
    volumes:
      - ./shelf-keeper:/app:ro
      - shelf-keeper-data:/app/data
    environment:
      CATALOGS: rzvdaniel/automaton-apps,acme/automaton-apps
      TITLE: Acme approved apps
      ACCENT_COLOR: "#0f766e"
      AUTOMATON_PORT: "8080"
    ports:
      - "8080:8080"
volumes:
  shelf-keeper-data:
```

`AUTOMATON_PORT` is the port (default 8080). The data volume (`AUTOMATON_APP_DATA_DIR`, default `data`) is kept for the platform's contract; the app stores nothing in it.

## Tests

```sh
sh test.sh
```

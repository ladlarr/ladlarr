# Ladlarr

An *arr-style app for recipes. Search established recipe sites, filter by how
long a recipe takes and what equipment it needs, preview it, and send it to
your recipe manager with one click. Ladlarr remembers every recipe it sends,
so nothing is imported twice.

![Search results for pasta, filtered to recipes ready in 45 minutes or less](docs/screenshots/search.png)

- **Search several sites at once.** Each site is an *indexer*: a small YAML
  file that says how to find recipes there and which details the site publishes.
- **Filter by time.** Use "ready in", maximum prep and maximum cook time.
  These come from the site's own schema.org data and are never computed:
  Ladlarr does not add prep and cook to invent a total. A recipe whose site
  gives no time is hidden while a time filter is on, unless you ask to see it.
- **Filter by equipment.** Equipment comes from the site's own list where one
  exists (schema.org `tool`, or HelloFresh's utensils). Otherwise Ladlarr
  detects it from the instructions and labels it *detected*, not *listed*.
  Tick off what you own in **My kitchen** to flag or hide recipes that need
  anything else. "A food processor or blender" only needs one of them, and
  optional equipment never counts against a recipe.
- **Components.** Find the parts of a recipe on their own: the ragù inside a
  lasagna, the pie crust, the cookie dough. A component is a named section of
  a recipe ("For the sauce", "Make the crust"), or a whole recipe that is
  itself a base (a recipe for pizza dough). Each one has its own ingredients,
  steps, equipment and the times written in its steps. Ingredients come from
  the site's own ingredient groups where it publishes them; otherwise they
  are detected from the steps and labelled *detected*. A part's total time is
  always labelled *estimated*, since sites only time whole recipes. Send a
  part to Mealie as a recipe of its own, "Ragù (from Lasagna Bolognese)".
- **Honest about gaps.** When a site does not publish a field, the preview
  says so rather than leaving a blank, and the filters say which sites can
  answer them.
- **Send to Mealie.** Times, yield, nutrition, tags, categories and tools all
  go across, plus a note on what was detected. The photo is uploaded if Mealie
  doesn't fetch it itself. Recipes that are already in Mealie (matched on
  source URL) are linked rather than duplicated.
- **A good citizen.** Ladlarr reads robots.txt before every request, sends one
  request at a time to each site with a delay of at least two seconds, and
  honours `Crawl-delay` and `Retry-After`. It stores links and structured
  recipe data only, never copies of pages. Paywalled recipes are stored as a
  link plus metadata.
- **Looks like the rest of your stack.** The layout follows Sonarr, Radarr
  and Prowlarr: the same header, sidebar, toolbar, settings forms and
  modals. It has a light and a dark theme, and by default follows your
  device's setting (Settings → General → Theme).

| Preview | Activity |
|---|---|
| ![Recipe preview](docs/screenshots/preview.png) | ![Activity log](docs/screenshots/activity.png) |
| **Components** | **A component** |
| ![Components index, searching for dough](docs/screenshots/components.png) | ![One component with its ingredients, steps and times](docs/screenshots/component.png) |
| **Indexers** | **My kitchen** |
| ![Indexers](docs/screenshots/indexers.png) | ![My kitchen](docs/screenshots/kitchen.png) |

## Sites

| Indexer | How it searches | Notable data |
|---|---|---|
| **HelloFresh** (US) | Recipe names from the sitemap | Utensils listed per recipe, difficulty, allergens, nutrition. Ready-to-eat meals are skipped. |
| **Bon Appétit** | Recipe names from the sitemap | Ratings, keywords, total time (often written as text) |
| **Leite's Culinaria** | The site's own WordPress search | Prep, cook and total time, cuisine, nutrition, ratings |
| **King Arthur Baking** | Recipe names from the sitemap (`…-recipe` pages only) | Prep, bake and total time, ratings, nutrition; ingredient groups and named steps, so most recipes split into components |

Components use a site's ingredient groups when its pages mark them up
(WP Recipe Maker, Tasty Recipes, Condé Nast's ingredient lists and King
Arthur's ingredient sections are read today).

Ladlarr only adds a site it can read politely. Several popular sites can't be
added:

- **Blue Apron** answers every request, robots.txt included, with 403.
- **Dinnerly** and **Marley Spoon** disallow crawlers in robots.txt.
- **Serious Eats**, **NYT Cooking**, **Food Network** and others block
  non-browser clients outright.

Ladlarr does not work around any of that.

## Install

### Docker (recommended)

Images for `amd64` and `arm64` are published to
`ghcr.io/ladlarr/ladlarr`: `latest` is the newest release, `0.1.0`/`0.1`
pin one, and `edge` follows the main branch.

```sh
mkdir -p ladlarr/config && cd ladlarr
docker run -d --name ladlarr --restart unless-stopped \
  -p 5252:5252 -v "$PWD/config:/config" --user "$(id -u):$(id -g)" \
  ghcr.io/ladlarr/ladlarr:latest
```

Open `http://<host>:5252`. The first visit asks you to create the login.

Or with Compose, using
[`docker-compose.example.yml`](docker-compose.example.yml):

```sh
mkdir -p ladlarr/config && cd ladlarr
curl -fsSLo docker-compose.yml https://raw.githubusercontent.com/ladlarr/ladlarr/main/docker-compose.example.yml
docker compose up -d
```

`config/` holds the database (`ladlarr.db`) and any custom indexer
definitions. The container runs as UID 1000 by default; set `user:` in the
compose file (or `--user`) to whoever owns `config/` on the host. To build the
image yourself instead, clone the repository and run `docker build -t ladlarr .`.

### From source

Needs Python 3.12+ and Node 20+.

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
(cd frontend && npm ci && npm run build)   # builds the UI into backend/ladlarr/static
LADLARR__DATA_DIR=./config ladlarr serve
```

For UI work, run `npm run dev` in `frontend/`. Vite proxies `/api` to
`127.0.0.1:5252`.

## Connect Mealie

1. In Mealie, open your profile, go to **API Tokens**, and create a token.
2. In Ladlarr, open **Settings → Recipe Hosts**, press **+** and pick **Mealie**. Enter the URL
   Ladlarr can reach Mealie on, plus the token, then press **Test**.
3. Optional settings:
   - a *public URL* for "open in Mealie" links, if users reach Mealie on a
     different address;
   - default tags and categories;
   - whether to add the site name, cuisine and diet as tags;
   - whether detected equipment becomes Mealie tools.

Tokens are stored in Ladlarr's database and are never returned by the API in
full.

## Configuration

Hosts, indexers and your kitchen are set in the web UI. The environment only
covers what has to be known before the UI starts:

| Variable | Default | |
|---|---|---|
| `LADLARR__DATA_DIR` | `/config` | Database and custom definitions |
| `LADLARR__SERVER__PORT` | `5252` | |
| `LADLARR__SERVER__BINDADDRESS` | `0.0.0.0` | |
| `LADLARR__AUTH__METHOD` | `forms` | `forms` = Ladlarr's login page. `external` = trust a reverse proxy that already authenticates users (Authelia, Authentik, …). Only use `external` if nothing can reach Ladlarr except through that proxy. |
| `LADLARR__AUTH__APIKEY` | generated | Fix the API key instead of generating one on first run |
| `LADLARR__FETCH__CONTACT` | — | Contact added to the User-Agent so site owners can reach you |
| `LADLARR__FETCH__RECIPETTLDAYS` | `30` | Days before a stored recipe is re-checked with its site |
| `LADLARR__LOG__LEVEL` | `info` | |

## API

The REST API follows *arr conventions:

- It lives under `/api/v1`.
- Authenticate with an `X-Api-Key` header or `?apikey=`. The key is under
  **Settings → General**.
- JSON is camelCase, and lists are paged as
  `{page, pageSize, totalRecords, records}`.
- Interactive docs are at `/api/docs`. `GET /ping` needs no key.

```sh
KEY=...   # Settings → General
# start a search across every enabled indexer
curl -s -X POST -H "X-Api-Key: $KEY" -H 'Content-Type: application/json' \
     -d '{"query": "chicken thighs"}' http://localhost:5252/api/v1/search
# → {"id": "91018e0606da", "status": "running", ...}

# poll it, filtered to recipes ready in 45 minutes that need nothing you don't own
curl -s -H "X-Api-Key: $KEY" \
  "http://localhost:5252/api/v1/search/91018e0606da?maxTotal=45&kitchen=hide"

# send recipe 17 to host 1 (201 = created, 200 = it was already there)
curl -s -X POST -H "X-Api-Key: $KEY" -H 'Content-Type: application/json' \
     -d '{"hostId": 1}' http://localhost:5252/api/v1/recipe/17/send
```

**Filter parameters** work on `/search/{id}` and on `/recipe` (everything
stored so far):

- **Text and sites:** `query`, `indexerIds`
- **Time:** `maxTotal`, `maxPrep`, `maxCook`, `includeUnknownTime`
- **Equipment:** `equipment` (must use all), `excludeEquipment`,
  `kitchen=off|flag|hide`
- **Labels:** `cuisine`, `category`, `diet`
- **Ratings and size:** `minRating`, `minReviews`, `minServings`,
  `maxServings`
- **Visibility:** `hidePaywalled`, `hideSent`
- **Order and paging:** `sort=relevance|rating|total_time|newest|title`,
  `page`, `pageSize`

List parameters take repeats or commas. Equipment ids come from
`GET /api/v1/equipment`.

**Components** have their own endpoints:

- `GET /api/v1/component` lists them, with `query`, `indexerIds`,
  `maxMinutes`, `includeUnknownTime`, `kind=any|section|recipe`,
  `equipment`, `excludeEquipment`, `kitchen=off|flag|hide`,
  `sort=relevance|time|name|newest`, `page` and `pageSize`. `maxMinutes`
  filters on the estimated time. The response adds `index` with counts.
- `GET /api/v1/component/{id}` returns one, with steps and time hints.
- `POST /api/v1/component/{id}/send` with `{"hostId": 1}` sends it to a host.
  A whole-recipe component sends the recipe itself.

`GET /api/v1/recipe/{id}` also lists the recipe's components and its
ingredient groups.

## Adding a site

A site is one YAML file, plus a Python enricher only if the site keeps useful
data outside its JSON-LD. See **[docs/adding-an-indexer.md](docs/adding-an-indexer.md)**.
In short:

```yaml
# config/definitions/examplekitchen.yml  (file name = id)
id: examplekitchen
name: Example Kitchen
base_url: https://www.examplekitchen.com
search:
  strategy: wordpress            # or: catalog (match recipe names from the sitemap)
  url_pattern: '^https://www\.examplekitchen\.com/recipes/[a-z0-9-]+/$'
fields: [prep_time, cook_time, total_time, yield, image, author]
partial_fields: [nutrition]
```

Then check that it does what it claims against real recipes:

```sh
ladlarr check-indexer examplekitchen --definitions config/definitions --sample 20
```

## Development

```sh
pytest -q                                   # unit + API tests (no network)
LADLARR_TEST_MEALIE=docker pytest -m mealie # against a throwaway Mealie container
(cd frontend && npm run typecheck)
```

The unit tests use a fake web and a fake Mealie that reproduces Mealie's real
quirks: it rejects JSON-LD without `@context`, and it returns a misleading
"Recipe already exists" error for organizers that lack a `groupId`. The
`mealie` marker runs the full send path against a real Mealie.

README screenshots come from `scripts/screenshots.py` (Playwright,
`--theme dark|light`; `--part-query` picks the Components search and
`--only` retakes a subset). Point it at a test instance: the Hosts screenshot
shows your recipe manager's address.

## Status

This is the MVP: search, the time and equipment filters, preview, the
Components index, and sending to Mealie. Planned next:

- **Watchlists:** follow a site, author or tag, with matches going to review
  or straight to the host.
- **A Tandoor host.** The host interface in `backend/ladlarr/hosts/base.py`
  is built for it.
- **More sites.**

## License

[MIT](LICENSE).

The interface is styled after the *arr apps but shares no code or
stylesheets with them. It bundles [Roboto](https://fonts.google.com/specimen/Roboto)
(SIL Open Font License 1.1, via Fontsource) and icons from
[Font Awesome Free](https://fontawesome.com) (icons CC BY 4.0, code MIT).

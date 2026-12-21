# Adding an indexer

An indexer is one site. It is a YAML file that tells Ladlarr two things:

- how to find recipe links on the site;
- which recipe details the site actually publishes.

Ladlarr reads each recipe itself, from the page's schema.org JSON-LD, with
[recipe-scrapers](https://github.com/hhursev/recipe-scrapers) as a fallback.
Most sites therefore need no code at all.

Built-in definitions live in `backend/ladlarr/indexers/definitions/`. Your own
go in `<data dir>/definitions/` (`/config/definitions/` in Docker) and are
picked up on restart. A file of yours with the same id as a built-in replaces
it.

## Before you start: can the site be indexed?

Ladlarr reads robots.txt before every request and will not fetch anything it
disallows. Check these four things first:

1. **robots.txt** at `https://<site>/robots.txt`. If it disallows everyone
   (`User-agent: *` / `Disallow: /`), the site cannot be added. That is the
   site's decision.
2. **Recipe data.** View the source of a recipe page and look for
   `<script type="application/ld+json">` containing `"@type": "Recipe"`. If
   it's missing, recipe-scrapers may still cope, but check with
   `check-indexer` (below).
3. **A way to find recipes.** You need one of:
   - **WordPress search:** `https://<site>/wp-json/wp/v2/posts?search=soup`
     returns JSON, and robots.txt allows `/wp-json/`;
   - **a sitemap:** robots.txt usually names it (`Sitemap: …`), and recipe
     pages have recognisable URLs.
4. **The paywall.** If the JSON-LD says `"isAccessibleForFree": false`,
   Ladlarr stores only the link and metadata for that recipe, by design.

## The file

The file name must be `<id>.yml`.

```yaml
id: examplekitchen               # lowercase letters, digits, - and _
name: Example Kitchen
description: Weeknight recipes from the Example Kitchen test team.
base_url: https://www.examplekitchen.com   # scheme + host, no path
language: en-US
rate_limit_seconds: 2            # at least 1; users can raise it, not lower it

search:
  strategy: wordpress            # or: catalog
  per_page: 20                   # wordpress only, 1-50
  post_type: posts               # wordpress only; some sites use "recipe"
  # Only links matching this are treated as recipes (skips essays, roundups).
  url_pattern: '^https://www\.examplekitchen\.com/recipes/[a-z0-9-]+/$'

# What the site publishes for MOST recipes (at least half)...
fields: [prep_time, cook_time, total_time, yield, cuisine, image, author, rating]
# ...and what it publishes for only SOME (at least one in ten).
partial_fields: [nutrition, equipment_listed]

notes: >
  Anything a user should know: what is not published, and why.
```

### Search strategies

**`wordpress`** uses the site's own search,
`/wp-json/wp/v2/<post_type>?search=…`. Results are as good as the site's
search, which matches body text as well as titles. Ladlarr ranks the results
by title match, so a recipe that only mentions your query in passing sinks to
the bottom. Use `url_pattern` to keep non-recipe posts out.

**`catalog`** is for sites without a usable search, or whose search robots.txt
disallows. Ladlarr reads the sitemap into a local list of recipe links and
matches your query against the recipe *name* taken from each URL. It needs a
`catalog:` section:

```yaml
search:
  strategy: catalog
catalog:
  sitemaps: [https://www.examplekitchen.com/sitemap.xml]   # a sitemap or sitemap index
  url_pattern: '^https://www\.examplekitchen\.com/recipe/[a-z0-9-]+$'
  # Pull the recipe's name out of the URL. Needs a (?P<slug>...) group;
  # hyphens become spaces. Default: the last path segment.
  slug_pattern: '/recipe/(?P<slug>[a-z0-9-]+)$'
  refresh_hours: 24              # how often to re-read the sitemaps (min 1)
  max_sitemaps: 200              # cap on sitemap files read per refresh
```

Catalogue refreshes are cheap after the first one:

- A child sitemap whose `<lastmod>` hasn't changed is not fetched again.
- Unchanged files get a `304` through conditional requests.
- Links robots.txt disallows are never added.

Recipes whose URL has no name in it (`/recipe/12345`) won't match a search, so
`catalog` suits sites with descriptive URLs.

### Field names

Declare only what the site actually publishes. The UI only offers a filter
for a site if that site declares the field, and it labels everything else
"site doesn't publish this".

| Field | From the JSON-LD |
|---|---|
| `prep_time`, `cook_time`, `total_time` | `prepTime`, `cookTime`, `totalTime` (ISO 8601, or plain English such as "1 hour 45 minutes") |
| `yield` | `recipeYield` |
| `cuisine`, `category`, `keywords` | `recipeCuisine`, `recipeCategory`, `keywords` |
| `diet` | `suitableForDiet` |
| `nutrition` | `nutrition` |
| `rating` | `aggregateRating` |
| `author`, `image`, `published` | `author`, `image`, `datePublished` |
| `equipment_listed` | `tool`, or an enricher (below) |

Some rules Ladlarr applies to every site, so that it never guesses:

- **Total time is never computed.** It is not taken as prep + cook.
- **A total of 0 counts as missing.** A cook time of 0 is kept, because
  no-cook recipes exist.
- **A bare number with no unit is missing.**
- **Times with conditions or ranges are kept as text.** For example "2 hours
  (plus 6 hours chilling)" or "1–2 hours": the site's wording is shown, but
  the time is not used for filtering.

### Site-specific data: extras and enrichers

Some sites keep useful data outside the JSON-LD. HelloFresh, for example,
keeps utensils, difficulty and allergens in its page data. For those, write
an **enricher**: a Python function that receives the parsed page and the
recipe and returns the recipe. It can also return `None` when the page turns
out not to be a recipe.

```python
# backend/ladlarr/indexers/extractors/examplekitchen.py
from bs4 import BeautifulSoup
from ...models import RecipeData

def enrich(soup: BeautifulSoup, data: RecipeData) -> RecipeData | None:
    level = soup.select_one("[data-skill-level]")
    if level:
        data.extras["skill"] = level["data-skill-level"]
    return data
```

Register it in `backend/ladlarr/indexers/extractors/__init__.py`
(`ENRICHERS = {"examplekitchen": examplekitchen.enrich, ...}`), and reference
it and label its extras in the definition:

```yaml
enricher: examplekitchen
fields: [..., extras.skill]
extras:
  skill: Skill level
```

Enrichers are code, so they ship with Ladlarr rather than in
`/config/definitions`. Contributions are welcome. `hellofresh.py` is a
complete example.

### Components and ingredient groups

The Components index splits a recipe at its named steps (schema.org
`HowToSection`, or a lead-in like "To make the crust:"). It gives each part
its own ingredients when the page groups them under headings. JSON-LD has no
place for those groups, so they are read from the page markup. Readers for WP
Recipe Maker, Tasty Recipes, Condé Nast and King Arthur are in
`backend/ladlarr/extract/groups.py`. If your site groups its ingredients some
other way, add a reader there: a function that takes the parsed page and
returns a list of `IngredientGroup(name, items)`. Without one, a part's
ingredients are detected from its steps and labelled *detected*.

## Check it

`check-indexer` runs your definition against real recipes, using a scratch
database so your library is untouched. It reports how many sampled recipes
had each field:

```sh
ladlarr check-indexer examplekitchen --definitions /path/to/definitions --sample 20
# in Docker:
docker exec ladlarr ladlarr check-indexer examplekitchen --definitions /config/definitions --sample 20
```

```
== Example Kitchen (examplekitchen) — wordpress search, 2s between requests
   sampled 20 links: 19 recipes, 1 not recipes, 0 errors, 0 paywalled, 17 with detected equipment
   declared  author                  19/19
   declared  cook_time                2/19
             diet                    15/19
   partial   nutrition                6/19
   declared  total_time              18/19
   FAIL  cook_time is declared but present in only 11% of recipes
   note  diet is present in 79% of recipes; consider adding it to partial_fields
   no recipe data: https://www.examplekitchen.com/recipes/holiday-menu/
```

A declared field must be present in at least half the sampled recipes, and a
partial field in at least one in ten.

Fix what it flags:

- move a field between `fields` and `partial_fields`;
- tighten `url_pattern` if "not recipes" is high;
- raise `rate_limit_seconds` if the site asks you to slow down.

Run it with a couple of different `--query` values for a `wordpress` site. A
catalogue sample is random by default.

When it's clean, open **Settings → Indexers** in the UI and press **Test**.

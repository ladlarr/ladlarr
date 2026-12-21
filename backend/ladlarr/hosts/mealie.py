"""Mealie (https://mealie.io), through its REST API.

Import path, in order:

1. Ask Mealie whether a recipe with this source URL already exists
   (``orgURL``). If so, link to it and change nothing.
2. Create the recipe from its schema.org JSON-LD
   (``POST /api/recipes/create/html-or-json``), so Mealie parses
   ingredients, steps, yield and nutrition with its own importer and never
   has to fetch the page itself.
3. Put back what that endpoint drops: Mealie 3.x stores prep/cook/total
   time as null on this path. Cook time goes in ``performTime``, the field
   Mealie's UI reads.
4. Attach tools, tags and categories. Organizer objects are sent WHOLE
   (with ``groupId``): a stripped ``{id, name, slug}`` makes Mealie fail
   with a misleading "Recipe already exists".
5. Upload the photo if Mealie could not download it.

Paywalled recipes carry no ingredients or steps, so they are created as a
named stub that links to the source.
"""
from __future__ import annotations

import json
from typing import Any

import httpx

from ..extract import equipment as eq
from ..extract.durations import human
from ..extract.fallback import to_jsonld
from ..models import RecipeData
from .base import HostError, PushOptions, RecipeHost, RemoteRef, SettingField

NOTE_TITLE = "From Ladlarr"


class MealieHost(RecipeHost):
    kind = "mealie"
    display_name = "Mealie"
    capabilities = frozenset({"times", "tags", "categories", "tools", "nutrition", "notes", "image"})
    settings_schema = (
        SettingField("url", "Mealie URL", "url", required=True,
                     help="The address Ladlarr uses to reach Mealie, e.g. http://mealie:9000 on a shared Docker network."),
        SettingField("public_url", "Public URL", "url",
                     help="Optional. Used for links in Ladlarr when it differs from the URL above."),
        SettingField("api_token", "API token", "password", required=True,
                     help="In Mealie: your profile → API Tokens → Generate."),
        SettingField("default_tags", "Tags for every import", "tags", default=[]),
        SettingField("default_categories", "Categories for every import", "tags", default=[]),
        SettingField("tag_site", "Tag with the site name", "bool", default=True),
        SettingField("tag_cuisine", "Add the cuisine as a tag", "bool", default=True),
        SettingField("tag_diet", "Add diet labels as tags", "bool", default=True),
        SettingField("use_categories", "Use the site's recipe categories", "bool", default=True),
        SettingField("equipment_as_tools", "Send equipment as Mealie tools", "bool", default=True),
        SettingField("include_detected", "Include detected equipment, not only listed", "bool", default=True),
    )

    def __init__(self, settings: dict[str, Any], client: httpx.AsyncClient):
        super().__init__(settings, client)
        self._group_slug: str | None = None

    # ------------------------------------------------------------ transport

    async def _call(self, method: str, path: str, *, body: Any = None, files: Any = None, data: Any = None,
                    timeout: float = 60.0) -> Any:
        url = self.settings["url"] + path
        headers = {"Authorization": f"Bearer {self.settings['api_token']}", "Accept": "application/json"}
        try:
            resp = await self.client.request(method, url, headers=headers, json=body, files=files, data=data, timeout=timeout)
        except httpx.HTTPError as exc:
            raise HostError(f"Could not reach Mealie at {self.settings['url']}: {type(exc).__name__}") from exc
        if resp.status_code == 401:
            raise HostError("Mealie rejected the API token (401)")
        try:
            payload = resp.json() if resp.content else None
        except ValueError:
            payload = None
        if resp.status_code >= 400:
            detail = payload.get("detail") if isinstance(payload, dict) else None
            if isinstance(detail, dict):
                detail = detail.get("message") or json.dumps(detail)[:200]
            raise HostError(f"Mealie {method} {path.split('?')[0]} → {resp.status_code}" + (f": {detail}" if detail else ""))
        return payload

    # ------------------------------------------------------------ interface

    async def test(self) -> dict[str, Any]:
        about = await self._call("GET", "/api/app/about")
        me = await self._call("GET", "/api/users/self")
        self._group_slug = me.get("groupSlug")
        return {"version": about.get("version"), "user": me.get("username"), "group": me.get("groupSlug"),
                "household": me.get("householdSlug")}

    def recipe_link(self, slug: str) -> str | None:
        base = self.settings.get("public_url") or self.settings["url"]
        return f"{base}/g/{self._group_slug}/r/{slug}" if self._group_slug else f"{base}/"

    async def _ensure_group(self) -> None:
        if self._group_slug is None:
            me = await self._call("GET", "/api/users/self")
            self._group_slug = me.get("groupSlug")

    async def find_by_source_url(self, url: str) -> RemoteRef | None:
        await self._ensure_group()
        bare = url.rstrip("/")
        variants = dict.fromkeys([url, bare, bare + "/"])
        clause = " OR ".join(f'orgURL = "{v}"' for v in variants if '"' not in v)
        if not clause:
            return None
        result = await self._call("GET", "/api/recipes?" + str(httpx.QueryParams({"perPage": 1, "queryFilter": clause})))
        items = (result or {}).get("items") or []
        if not items:
            return None
        slug = items[0]["slug"]
        return RemoteRef(remote_id=slug, url=self.recipe_link(slug), linked=True)

    async def push(self, recipe: RecipeData, options: PushOptions) -> RemoteRef:
        await self._ensure_group()
        notes: list[str] = []
        if recipe.paywalled or not (recipe.ingredients or recipe.instructions):
            created = await self._call("POST", "/api/recipes", body={"name": recipe.title})
            notes.append("Created as a link-only entry: the site does not publish this recipe's text for free.")
        else:
            ld = dict(recipe.jsonld or to_jsonld(recipe))
            # A recipe taken out of an @graph has no @context of its own (it
            # lived on the graph), and Mealie rejects a node without one as
            # BAD_RECIPE_DATA. Yoast/WPRM sites all publish it that way.
            ld.setdefault("@context", "https://schema.org")
            ld.setdefault("url", recipe.url)
            created = await self._call("POST", "/api/recipes/create/html-or-json", timeout=120.0, body={
                "data": json.dumps(ld), "url": recipe.url, "includeTags": False, "includeCategories": False,
            })
        slug = created if isinstance(created, str) else (created or {}).get("slug")
        if not slug:
            raise HostError("Mealie created the recipe but returned no slug")

        full = await self._call("GET", f"/api/recipes/{slug}")
        if not full.get("image") and recipe.image_url and options.load_image:
            if await self._upload_image(slug, recipe.image_url, options):
                notes.append("Photo uploaded by Ladlarr.")
        await self._call("PATCH", f"/api/recipes/{slug}", body=await self._patch(recipe, full, options))
        return RemoteRef(remote_id=slug, url=self.recipe_link(slug), notes=notes)

    # ------------------------------------------------------------ details

    async def _upload_image(self, slug: str, image_url: str, options: PushOptions) -> bool:
        try:
            loaded = await options.load_image(image_url)
        except Exception:
            return False
        if not loaded:
            return False
        content, ctype = loaded
        ext = {"image/png": "png", "image/webp": "webp", "image/gif": "gif", "image/avif": "avif"}.get(ctype.split(";")[0], "jpg")
        try:
            await self._call("PUT", f"/api/recipes/{slug}/image", files={"image": (f"image.{ext}", content, ctype)},
                             data={"extension": ext})
        except HostError:
            return False
        return True

    async def _organizers(self, kind: str, names: list[str]) -> list[dict[str, Any]]:
        """Existing Mealie organizer objects for these names, creating any
        that are missing. Returned whole, as Mealie requires."""
        out: list[dict[str, Any]] = []
        for name in dict.fromkeys(n.strip() for n in names if n and n.strip()):
            found = await self._call("GET", f"/api/organizers/{kind}?" + str(httpx.QueryParams({"search": name, "perPage": 100})))
            hit = next((x for x in (found or {}).get("items", []) if str(x.get("name", "")).lower() == name.lower()), None)
            out.append(hit or await self._call("POST", f"/api/organizers/{kind}", body={"name": name}))
        return out

    async def _patch(self, recipe: RecipeData, full: dict[str, Any], options: PushOptions) -> dict[str, Any]:
        s = self.settings
        patch: dict[str, Any] = {}
        if not full.get("orgURL"):
            patch["orgURL"] = recipe.url
        if recipe.paywalled and not full.get("description"):
            patch["description"] = (recipe.description + "\n\n" if recipe.description else "") + f"Full recipe: {recipe.url}"
        for field, minutes in (("totalTime", recipe.total_minutes), ("prepTime", recipe.prep_minutes),
                               ("performTime", recipe.cook_minutes)):
            if not full.get(field) and minutes:
                patch[field] = human(minutes)

        tags = list(s.get("default_tags") or []) + list(options.tags)
        if s.get("tag_site"):
            tags.append(options.site_name)
        if s.get("tag_cuisine"):
            tags.extend(recipe.cuisine)
        if s.get("tag_diet"):
            tags.extend(recipe.diet)
        if tags:
            have = {t["id"] for t in full.get("tags") or []}
            patch["tags"] = (full.get("tags") or []) + [t for t in await self._organizers("tags", tags) if t["id"] not in have]

        categories = list(s.get("default_categories") or []) + (recipe.category if s.get("use_categories") else [])
        if categories:
            have = {c["id"] for c in full.get("recipeCategory") or []}
            patch["recipeCategory"] = (full.get("recipeCategory") or []) + [
                c for c in await self._organizers("categories", categories) if c["id"] not in have]

        if s.get("equipment_as_tools"):
            names = []
            for hit in recipe.equipment:
                if hit.source == "detected" and not s.get("include_detected"):
                    continue
                # Use Ladlarr's name for known items so Mealie's tool list
                # does not fill with "Large Pan" / "large pan" / "Skillets".
                names.append(eq.BY_ID[hit.equipment_id].name if hit.equipment_id in eq.BY_ID else hit.name)
            if names:
                have = {t["id"] for t in full.get("tools") or []}
                patch["tools"] = (full.get("tools") or []) + [t for t in await self._organizers("tools", names) if t["id"] not in have]

        note = self._note(recipe, options)
        if note:
            existing = [n for n in full.get("notes") or [] if n.get("title") != NOTE_TITLE]
            patch["notes"] = existing + [{"title": NOTE_TITLE, "text": note}]
        return patch

    @staticmethod
    def _note(recipe: RecipeData, options: PushOptions) -> str:
        lines = [f"Imported from {options.site_name}: {recipe.url}"] if not options.note_lines else []
        lines.extend(options.note_lines)
        detected = [h for h in recipe.equipment if h.source == "detected"]
        if detected:
            parts = [h.name + (" (optional)" if h.optional else "") for h in detected]
            lines.append("Equipment detected from the instructions (not listed by the site): " + ", ".join(parts) + ".")
        allergens = recipe.extras.get("allergens")
        if allergens:
            lines.append(f"Allergens listed by {options.site_name}: " + ", ".join(allergens) + ".")
        if recipe.extras.get("difficulty"):
            lines.append(f"Difficulty on {options.site_name}'s 1-3 scale: {recipe.extras['difficulty']}.")
        return "\n".join(lines)

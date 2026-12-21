"""Equipment: what a recipe needs, and whether the site said so.

Two sources:

* **listed** — the site published it (schema.org ``tool``, or a site's own
  utensils list such as HelloFresh's). Mapped onto the vocabulary below
  where a pattern matches; kept by its own name where none does.
* **detected** — matched in the recipe title or instructions. Always shown
  with the sentence it came from, because text matching can be wrong.

Detection skips negated mentions ("no stand mixer needed"), groups
alternatives ("a food processor or blender") so owning either satisfies the
recipe, and marks a mention optional when the text says so.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..models import EquipmentHit


@dataclass(frozen=True)
class Item:
    id: str
    name: str
    kind: str  # appliance | cookware | bakeware | tool
    patterns: tuple[str, ...]
    basic: bool = False      # assumed owned in a new kitchen
    detect: bool = True      # match in instructions (False: listed-mapping only)
    regex: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        alternation = "|".join(f"(?:{p})" for p in self.patterns)
        object.__setattr__(self, "regex", re.compile(rf"\b(?:{alternation})(?:e?s)?\b", re.IGNORECASE))


def _i(id: str, name: str, kind: str, *patterns: str, basic: bool = False, detect: bool = True) -> Item:
    return Item(id, name, kind, patterns, basic, detect)


VOCABULARY: tuple[Item, ...] = (
    # appliances
    _i("air_fryer", "Air fryer", "appliance", r"air[\s-]?fryer"),
    _i("stand_mixer", "Stand mixer", "appliance", r"stand[\s-]mixer", r"kitchenaid(?: mixer)?"),
    _i("hand_mixer", "Hand mixer", "appliance", r"hand[\s-]mixer", r"electric (?:hand )?mixer", r"electric beaters?"),
    _i("food_processor", "Food processor", "appliance", r"food[\s-]processor", r"mini[\s-]?chopper"),
    _i("immersion_blender", "Immersion blender", "appliance", r"immersion blender", r"stick blender", r"hand blender"),
    _i("blender", "Blender", "appliance", r"(?:high[\s-]speed |countertop )?blender"),
    _i("slow_cooker", "Slow cooker", "appliance", r"slow[\s-]?cooker", r"crock[\s-]?pot"),
    _i("pressure_cooker", "Pressure cooker / Instant Pot", "appliance", r"pressure[\s-]?cooker", r"instant[\s-]?pot", r"multi[\s-]?cooker"),
    _i("rice_cooker", "Rice cooker", "appliance", r"rice[\s-]cooker"),
    _i("sous_vide", "Sous vide circulator", "appliance", r"sous[\s-]vide", r"immersion circulator"),
    _i("deep_fryer", "Deep fryer", "appliance", r"deep[\s-]fryer"),
    _i("grill", "Outdoor grill", "appliance", r"(?:gas|charcoal|outdoor|kettle) grill", r"(?:on|onto|off|over) the grill",
       r"grill grates?", r"(?:preheat|heat|light|prepare) (?:a|the|your) grill"),
    _i("smoker", "Smoker", "appliance", r"smoker"),
    _i("waffle_iron", "Waffle iron", "appliance", r"waffle (?:iron|maker)"),
    _i("ice_cream_maker", "Ice cream maker", "appliance", r"ice[\s-]cream (?:maker|machine)"),
    _i("pasta_machine", "Pasta machine", "appliance", r"pasta (?:machine|maker|roller)"),
    _i("spice_grinder", "Spice grinder", "appliance", r"spice grinder", r"coffee grinder"),
    _i("bread_machine", "Bread machine", "appliance", r"bread (?:machine|maker)"),
    _i("dehydrator", "Dehydrator", "appliance", r"dehydrator"),
    _i("microwave", "Microwave", "appliance", r"microwave", basic=True),
    # cookware
    _i("dutch_oven", "Dutch oven", "cookware", r"dutch oven", r"cocotte"),
    _i("cast_iron_skillet", "Cast-iron skillet", "cookware", r"cast[\s-]iron (?:skillet|pan|frying pan)"),
    _i("wok", "Wok", "cookware", r"wok"),
    _i("grill_pan", "Grill pan", "cookware", r"grill pan", r"griddle pan"),
    _i("griddle", "Griddle", "cookware", r"griddle"),
    _i("roasting_pan", "Roasting pan", "cookware", r"roasting (?:pan|tin|tray)"),
    _i("steamer", "Steamer", "cookware", r"bamboo steamer", r"steamer basket", r"steamer"),
    _i("skillet", "Skillet / frying pan", "cookware", r"skillet", r"fry(?:ing)? pan", r"saut[eé] pan",
       r"(?:large|medium|small|nonstick|non-stick) pan", basic=True),
    _i("saucepan", "Saucepan", "cookware", r"sauce ?pan", r"(?:small|medium) pot", basic=True),
    _i("stockpot", "Large pot / stockpot", "cookware", r"stock ?pot", r"large pot", r"soup pot", basic=True),
    # bakeware
    _i("sheet_pan", "Sheet pan / baking sheet", "bakeware", r"rimmed baking sheet", r"(?:sheet|baking|cookie) (?:pan|sheet|tray)",
       basic=True),
    _i("baking_dish", "Baking dish", "bakeware", r"baking dish", r"casserole dish", r"(?:9x13|9 x 13|13x9|13 x 9)(?:[\s-]inch)? (?:pan|dish)",
       basic=True),
    _i("loaf_pan", "Loaf pan", "bakeware", r"loaf (?:pan|tin)"),
    _i("muffin_tin", "Muffin tin", "bakeware", r"muffin (?:tin|pan|tray)", r"cupcake (?:tin|pan)"),
    _i("springform_pan", "Springform pan", "bakeware", r"springform(?: pan| tin)?"),
    _i("bundt_pan", "Bundt pan", "bakeware", r"bundt (?:pan|tin)"),
    _i("tart_pan", "Tart pan", "bakeware", r"tart (?:pan|tin)"),
    _i("pie_dish", "Pie dish", "bakeware", r"pie (?:dish|plate|pan|tin)"),
    _i("cake_pan", "Cake pan", "bakeware", r"cake (?:pan|tin)", r"\d+[\s-]?inch (?:round|square) (?:cake )?(?:pan|tin)"),
    _i("ramekins", "Ramekins", "bakeware", r"ramekin"),
    _i("cooling_rack", "Cooling rack", "bakeware", r"(?:cooling|wire) rack"),
    _i("pizza_stone", "Pizza stone / steel", "bakeware", r"pizza (?:stone|steel)", r"baking (?:stone|steel)"),
    # tools
    _i("thermometer", "Thermometer", "tool", r"(?:instant[\s-]read |meat |candy |deep[\s-]fry |probe |digital )?thermometer"),
    _i("kitchen_scale", "Kitchen scale", "tool", r"(?:kitchen|digital) scale"),
    _i("mandoline", "Mandoline", "tool", r"mandoline", r"mandolin slicer"),
    _i("microplane", "Microplane / zester", "tool", r"microplane", r"(?:rasp|fine) grater", r"zester"),
    _i("box_grater", "Box grater", "tool", r"box grater", r"grater", basic=True),
    _i("mortar_pestle", "Mortar and pestle", "tool", r"mortar and pestle", r"pestle and mortar", r"mortar"),
    _i("rolling_pin", "Rolling pin", "tool", r"rolling pin"),
    _i("pastry_brush", "Pastry brush", "tool", r"pastry brush"),
    _i("piping_bag", "Piping bag", "tool", r"piping bag", r"pastry bag"),
    _i("kitchen_torch", "Kitchen torch", "tool", r"(?:kitchen|blow|cooking|culinary) ?torch"),
    _i("fine_mesh_sieve", "Fine-mesh sieve", "tool", r"fine[\s-]mesh (?:sieve|strainer)", r"sieve"),
    _i("colander", "Colander", "tool", r"colander", r"strainer", basic=True),
    _i("cheesecloth", "Cheesecloth", "tool", r"cheesecloth"),
    _i("kitchen_twine", "Kitchen twine", "tool", r"(?:kitchen|butcher'?s?) twine"),
    _i("salad_spinner", "Salad spinner", "tool", r"salad spinner"),
    _i("potato_ricer", "Potato ricer", "tool", r"(?:potato )?ricer"),
    _i("skewers", "Skewers", "tool", r"skewer"),
    _i("mixing_bowl", "Mixing bowls", "tool", r"mixing bowl", r"(?:large|medium|small) bowl", basic=True),
    _i("whisk", "Whisk", "tool", r"whisk", basic=True, detect=False),
    _i("tongs", "Tongs", "tool", r"tongs", basic=True, detect=False),
    _i("knife_board", "Knife and cutting board", "tool", r"(?:chef'?s )?knife", r"cutting board", basic=True, detect=False),
    _i("paper_towels", "Paper towels", "tool", r"paper towel", basic=True, detect=False),
    _i("peeler", "Vegetable peeler", "tool", r"(?:vegetable )?peeler", basic=True, detect=False),
)

# Bump whenever VOCABULARY or the detection rules change. Stored recipes keep
# everything detection reads (title, instructions, the site's own list), so
# Core re-derives their equipment at startup instead of waiting for a re-fetch.
DETECTION_VERSION = 3

BY_ID: dict[str, Item] = {item.id: item for item in VOCABULARY}
BASIC_IDS: tuple[str, ...] = tuple(item.id for item in VOCABULARY if item.basic)

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(])")
_NEGATION = re.compile(
    r"\b(?:no|without|don't need|do not need|don't have|instead of|not|never|skip)\s+(?:an?\s+|the\s+|your\s+|any\s+)?(?:[\w-]+\s+)?$",
    re.IGNORECASE,
)
# "A or B", "A (10-inch) or B", "A/B": either one will do.
_ALTERNATIVE_GAP = re.compile(r"^\s*(?:\([^)]*\))?\s*,?\s*(?:or|/)\s+(?:an?\s+|the\s+|your\s+|even\s+a\s+)?(?:[\w-]+\s+)?$", re.IGNORECASE)
# "a large pot (like a Dutch oven)", "a heavy skillet, such as cast iron",
# "preferably a ...": the second is an EXAMPLE of the first. The first is what
# the recipe needs; the example is optional.
_EXAMPLE_GAP = re.compile(
    r"^\s*[(,]?\s*(?:like|such as|preferably|ideally|e\.g\.,?)\s+(?:an?\s+|the\s+|your\s+)?(?:[\w-]+\s+)?$",
    re.IGNORECASE,
)
_OPTIONAL_AFTER = re.compile(r"^[^.;]{0,25}?(?:\(optional\)|,? or by hand|, if you have one|, if using)", re.IGNORECASE)
_OPTIONAL_BEFORE = re.compile(
    r"(?:if you (?:have|own|are using) (?:an?|one)|if (?:you(?:'re| are) )?using (?:an?|the|your)|optionally,? (?:use )?(?:an?|the)?)"
    r"\s*(?:[\w-]+\s+)?$",
    re.IGNORECASE,
)


@dataclass
class _Match:
    start: int
    end: int
    item: Item


def _matches(sentence: str) -> list[_Match]:
    found = [_Match(m.start(), m.end(), item) for item in VOCABULARY if item.detect for m in item.regex.finditer(sentence)]
    # Longest match wins at each position; overlapping shorter ones are
    # dropped ("immersion blender" is not also a "blender").
    found.sort(key=lambda m: (m.start, -(m.end - m.start)))
    chosen: list[_Match] = []
    for match in found:
        if chosen and match.start < chosen[-1].end:
            continue
        chosen.append(match)
    return chosen


def detect(title: str, instructions: list[str]) -> list[EquipmentHit]:
    hits: dict[str, EquipmentHit] = {}
    group_counter = 0
    sources: list[tuple[str, str]] = [("title", title)] if title else []
    for step in instructions:
        sources.extend(("step", s) for s in _SENTENCE.split(step) if s.strip())

    for kind, sentence in sources:
        matches = [m for m in _matches(sentence) if not _NEGATION.search(sentence[max(0, m.start - 40):m.start])]
        groups: list[int | None] = [None] * len(matches)
        for i in range(1, len(matches)):
            if _ALTERNATIVE_GAP.match(sentence[matches[i - 1].end:matches[i].start]):
                if groups[i - 1] is None:
                    group_counter += 1
                    groups[i - 1] = group_counter
                groups[i] = groups[i - 1]
        examples = [i > 0 and bool(_EXAMPLE_GAP.match(sentence[matches[i - 1].end:matches[i].start]))
                    for i in range(len(matches))]
        for match, group, example in zip(matches, groups, examples):
            optional = example or bool(
                _OPTIONAL_AFTER.match(sentence[match.end:]) or _OPTIONAL_BEFORE.search(sentence[max(0, match.start - 50):match.start])
            )
            evidence = f'Recipe title: "{sentence.strip()}"' if kind == "title" else sentence.strip()
            existing = hits.get(match.item.id)
            if existing is None:
                hits[match.item.id] = EquipmentHit(
                    name=match.item.name, equipment_id=match.item.id, source="detected",
                    optional=optional, alt_group=group, evidence=evidence[:400],
                )
            elif existing.optional and not optional:
                # A firm mention elsewhere outranks an optional/alternative one.
                hits[match.item.id] = existing.model_copy(update={"optional": False, "alt_group": group, "evidence": evidence[:400]})
            elif existing.alt_group is not None and group is None and not optional:
                hits[match.item.id] = existing.model_copy(update={"alt_group": None, "evidence": evidence[:400]})
    return list(hits.values())


def map_listed(name: str) -> str | None:
    """The vocabulary id for an item a site listed, if one matches."""
    best: tuple[int, str] | None = None
    for item in VOCABULARY:
        for match in item.regex.finditer(name):
            length = match.end() - match.start()
            if best is None or length > best[0]:
                best = (length, item.id)
    return best[1] if best else None


def combine(listed: list[str], title: str, instructions: list[str], site_name: str) -> list[EquipmentHit]:
    """Listed items first; detected items only for things not already listed."""
    out: list[EquipmentHit] = []
    listed_ids: set[str] = set()
    names: set[str] = set()
    for raw in listed:
        name = raw.strip()
        if not name or name.lower() in names:
            continue
        names.add(name.lower())
        equipment_id = map_listed(name)
        if equipment_id:
            listed_ids.add(equipment_id)
        out.append(EquipmentHit(name=name, equipment_id=equipment_id, source="listed", evidence=f"Listed by {site_name}"))
    for hit in detect(title, instructions):
        if hit.equipment_id in listed_ids or hit.name.lower() in names:
            continue
        out.append(hit)
    return out


def missing(hits: list[EquipmentHit], owned: set[str]) -> list[EquipmentHit]:
    """Required equipment the kitchen lacks. Unmapped listed items are not
    judged (Ladlarr cannot know what they are); optional mentions never
    count; a group of alternatives is satisfied by owning any one."""
    groups_ok = {h.alt_group for h in hits if h.alt_group is not None and h.equipment_id in owned}
    out = []
    for hit in hits:
        if hit.equipment_id is None or hit.optional or hit.equipment_id in owned:
            continue
        if hit.alt_group is not None and hit.alt_group in groups_ok:
            continue
        out.append(hit)
    return out

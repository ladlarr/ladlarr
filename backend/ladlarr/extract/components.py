"""Components: the parts of a recipe you could make on their own.

A lasagna's ragù, a pie's crust, the cookie dough in a frozen pie. Cooks
who build dishes out of parts want to look those up directly — "what goes
in a ragù and how long does it take" — without wading through every
lasagna. Two things count as a component:

* a named section of a recipe ("Make the sweet cookie dough" becomes
  **Sweet cookie dough**). Sections that are only a process — Bake, Chill,
  Assemble, Serve — are not parts. When a process names a part that
  already exists ("Roll the dough", "Chill the base") its steps join that
  part, because the time it takes is part of making it.
* a whole recipe that is itself a base: a pie crust, a stock, a caramel
  sauce.

Everything is derived from data already stored for the recipe, so it can be
re-derived at any time without asking a site for anything. A component's
ingredients come from the site's own ingredient group when the page has
one; otherwise they are matched from the steps and labelled *detected*. A
component's time is the sum of the durations written in its steps,
labelled *estimated* — nothing is invented to fill a gap.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from fractions import Fraction

from ..models import Component, IngredientGroup, Instruction, TimeHint
from . import equipment as eq
from .groups import group_key

# Bump when the rules below change: stored components are re-derived.
COMPONENT_VERSION = 4

# Words that make a section (or a whole recipe) a buildable part.
BASE_TERMS = frozenset("""
    dough crust pastry sauce ragu ragù marinara bolognese gravy stock broth ganache frosting icing glaze
    buttercream curd custard caramel filling topping crumble streusel brittle praline jam compote syrup
    coulis vinaigrette dressing marinade brine rub pesto salsa chutney relish aioli mayonnaise mayo butter
    batter meringue mousse base purée puree paste roux béchamel bechamel hollandaise velouté veloute
    chimichurri gremolata sofrito soffritto mirepoix demi-glace jus reduction spread drizzle
    """.split())
BASE_PHRASES = frozenset({
    "pastry cream", "whipped cream", "tart shell", "pie shell", "spice blend", "spice mix", "simple syrup",
    "sponge cake", "cake layers", "pie crust", "pie dough", "pizza dough",
})
# A whole recipe titled "Spaghetti Bolognese" is a dish, not a sauce.
_TITLE_EXCLUDE = frozenset({"bolognese", "butter", "base", "topping", "filling", "spread"})

MAKE_VERBS = frozenset("make prepare prep build mix start cook".split())
PROCESS_VERBS = frozenset("""
    assemble bake serve chill churn fill roll freeze rest cool slice cut shape form garnish plate finish
    decorate add divide portion transfer refrigerate store pipe scoop arrange layer stack fry grill broil
    reheat unmold invert dust sprinkle
    """.split())
OTHER_VERBS = frozenset("""
    toast infuse strain brown caramelize caramelise candy pickle roast temper whip beat combine blend
    season marinate sear saute sauté poach steam boil simmer reduce soak proof knead press grind chop
    dice heat melt line grease preheat blanch braise stew render steep
    """.split())
# Words that are verbs only when followed by "the"/"a" ("Glaze the cookies")
# and nouns otherwise ("Glaze and assembly").
AMBIGUOUS = frozenset("glaze cream ice frost top dress drizzle cure rub crumble brine".split())
VERBS = MAKE_VERBS | PROCESS_VERBS | OTHER_VERBS | AMBIGUOUS
ARTICLES = frozenset("the a an your some".split())
PARTICIPLE = {"toast": "Toasted", "brown": "Browned", "infuse": "Infused", "candy": "Candied", "pickle": "Pickled",
              "roast": "Roasted", "whip": "Whipped", "caramelize": "Caramelized", "caramelise": "Caramelised",
              "temper": "Tempered", "poach": "Poached", "blanch": "Blanched", "braise": "Braised"}
_TAIL = re.compile(r"\s*(?:,|\band\b|&)\s*(?:the\s+)?(?:assembly|assemble|serve|serving|to serve|finish|finishing|bake|baking)\s*$", re.I)
_CUT_OBJECT = re.compile(r"\s+(?:with|for|in|into|on|over|from|until|using)\s+.*$", re.I)
_CUT_TITLE = re.compile(r"\s+(?:with|on|over|in|inside|under|topped|served)\s+.*$|\s*[|:].*$", re.I)
_PAREN = re.compile(r"\([^)]*\)")
_WORD = re.compile(r"[^\W\d_]+(?:[-'][^\W\d_]+)*")


def _stem(word: str) -> str:
    word = word.lower()
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes", "oes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
        return word[:-1]
    return word


def _tokens(text: str) -> list[str]:
    return [_stem(w) for w in _WORD.findall(_PAREN.sub(" ", text.lower()))]


def _has_base(tokens: list[str]) -> bool:
    if any(t in BASE_TERMS for t in tokens):
        return True
    return any(f"{a} {b}" in BASE_PHRASES for a, b in zip(tokens, tokens[1:]))


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "part"


# ---------------------------------------------------------------- headings

@dataclass
class Heading:
    text: str
    kind: str          # make | process | other | noun
    verbs: list[str]
    object: str        # what the section makes, as written ("sweet cookie dough")

    @property
    def head(self) -> str | None:
        """The object's head noun, stemmed: 'milk with ginger' -> 'milk'."""
        words = _tokens(_CUT_OBJECT.sub("", self.object))
        return words[-1] if words else None


def parse_heading(text: str) -> Heading:
    raw = re.sub(r"^\s*(?:step\s*\d+\s*[:.)-]\s*|\d+\s*[:.)]\s*)", "", text or "", flags=re.I)
    raw = _FOR_THE_RE.sub("", raw).strip().rstrip(":.").strip()
    raw = _TAIL.sub("", raw).strip()
    words = raw.split()
    verbs: list[str] = []
    i = 0
    while i < len(words):
        w = words[i].lower().strip(",")
        if w in ("and", "&", "then") and verbs:
            i += 1
            continue
        if w not in VERBS:
            break
        nxt = words[i + 1].lower().strip(",") if i + 1 < len(words) else ""
        if w in AMBIGUOUS and nxt not in ARTICLES and not verbs:
            break  # "Glaze", "Cream cheese filling": the thing, not the action
        verbs.append(w)
        i += 1
    rest = words[i:]
    if verbs and rest and rest[0].lower() in ARTICLES:
        rest = rest[1:]
    obj = " ".join(rest).strip(" ,")
    obj = _TAIL.sub("", obj).strip()
    if not verbs:
        kind = "noun"
    elif any(v in MAKE_VERBS for v in verbs):
        kind = "make"
    elif all(v in PROCESS_VERBS for v in verbs):
        kind = "process"
    else:
        kind = "other"
    return Heading(text=clean_heading(text), kind=kind, verbs=verbs, object=obj)


_FOR_THE_RE = re.compile(r"^\s*for\s+(?:the\s+)?", re.I)


def clean_heading(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().rstrip(":").strip()


# ---------------------------------------------------------------- times

_NUM = r"(?:\d+(?:\.\d+)?(?:\s+\d+/\d+)?|\d+/\d+|[½¼¾⅓⅔]|an?|one|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty|thirty|forty-five|forty|half an?)"
_DURATION = re.compile(
    rf"(?P<qual>\b(?:at\s+least|up\s+to|about|around|approximately|roughly|another|additional|more|every|each|after|within)\s+)?"
    rf"(?P<a>{_NUM})(?:\s*(?:-|–|—|to|or)\s*(?P<b>{_NUM}))?\s*(?:more\s+|additional\s+)?"
    r"(?P<unit>hours?|hrs?|minutes?|mins?|seconds?|secs?|days?)\b"
    r"(?P<night>\s*(?:,\s*)?or\s+(?:up\s+to\s+)?overnight)?",
    re.I,
)
_OVERNIGHT = re.compile(r"\bovernight\b", re.I)
_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
          "forty-five": 45, "half a": 0.5, "half an": 0.5}
_UNIT = {"h": 60, "m": 1, "s": 1 / 60, "d": 1440}
_SHORT = {"h": "hr", "m": "min", "s": "sec", "d": "day"}
TIME_VERBS = frozenset("""
    simmer bake chill rest refrigerate freeze cook boil roast rise proof marinate steep infuse cool braise
    stew reduce whisk beat knead mix sear brown fry saute sauté toast soak set churn steam grill broil poach
    blend process stir caramelize caramelise melt heat microwave cure dry age macerate
    """.split())
OVERNIGHT_MINUTES = 8 * 60
# A sentence about keeping or storing the result: its durations are shelf
# life, not making time ("The cookies keep for 3 days").
_STORAGE = re.compile(r"\b(?:store|stored|storing|keep|keeps|kept|airtight|ahead|leftovers?|will last|lasts?|freezer bag|make-ahead)\b", re.I)


def _num(text: str) -> float:
    text = text.strip().lower()
    if text in _WORDS:
        return float(_WORDS[text])
    if text in "½¼¾⅓⅔" and len(text) == 1:
        return {"½": .5, "¼": .25, "¾": .75, "⅓": 1 / 3, "⅔": 2 / 3}[text]
    total = 0.0
    for part in text.split():
        total += float(Fraction(part)) if "/" in part else float(part)
    return total


def _fmt(value: float) -> str:
    return str(int(value)) if value == int(value) else f"{value:g}"


def _verb_before(sentence: str, start: int) -> str | None:
    words = re.findall(r"[a-zé]+", sentence[:start].lower())
    for word in reversed(words[-12:]):
        if word in TIME_VERBS:
            return word
        stem = re.sub(r"(?:ing|ed|s)$", "", word)
        for candidate in (stem, stem + "e"):
            if candidate in TIME_VERBS:
                return candidate
    return None


def time_hints(steps: list[str]) -> list[TimeHint]:
    """Durations written in the steps, each with the verb it belongs to."""
    out: list[TimeHint] = []
    for step in steps:
        for sentence in re.split(r"(?<=[.!?;])\s+", step):
            taken: list[tuple[int, int]] = []
            storage = bool(_STORAGE.search(sentence))
            for m in _DURATION.finditer(sentence):
                unit = m.group("unit").lower()[0]
                qual = (m.group("qual") or "").strip().lower()
                if qual in ("every", "each", "after", "within"):
                    continue  # "stirring every 15 minutes" is not a duration of its own
                a = _num(m.group("a"))
                b = _num(m.group("b")) if m.group("b") else None
                if a <= 0 or (b is not None and b < a):
                    continue
                verb = _verb_before(sentence, m.start())
                span = f"{_fmt(a)}–{_fmt(b)}" if b is not None else _fmt(a)
                plural = "s" if unit == "d" and (b or a) != 1 else ""
                text = f"{span} {_SHORT[unit]}{plural}"
                if qual in ("at least", "up to", "about", "around", "approximately", "roughly"):
                    text = f"{qual} {text}"
                elif qual in ("another", "additional", "more"):
                    text = f"{text} more"
                if m.group("night"):
                    text += " or overnight"
                if qual == "up to" or storage or (unit == "d" and qual != "at least"):
                    minutes = None  # shelf life ("keeps for up to 3 days"), not making time
                else:
                    minutes = round((b if b is not None and qual != "at least" else a) * _UNIT[unit]) or None
                out.append(TimeHint(verb=verb, text=text, minutes=minutes))
                taken.append((m.start(), m.end()))
            for m in _OVERNIGHT.finditer(sentence):
                if any(s <= m.start() < e for s, e in taken):
                    continue
                # "Rest at least 30 minutes, or overnight": the sentence already
                # gave a time, so overnight is the alternative, shown but not counted.
                alternative = bool(taken)
                out.append(TimeHint(verb=_verb_before(sentence, m.start()), text="overnight",
                                    minutes=None if storage or alternative else OVERNIGHT_MINUTES))
    return out


def estimate(hints: list[TimeHint]) -> int | None:
    counted = [h.minutes for h in hints if h.minutes]
    return sum(counted) if counted else None


def describe_times(hints: list[TimeHint]) -> str:
    return " · ".join(f"{h.verb} {h.text}" if h.verb else h.text for h in hints)


# ---------------------------------------------------------------- ingredients

_QTY = re.compile(r"^[\d\s½¼¾⅓⅔⅛/.,–-]+")
_UNITS = frozenset("""
    cup cups c tbsp tbs tablespoon tablespoons tsp teaspoon teaspoons oz ounce ounces lb lbs pound pounds g gram grams
    kg ml l liter liters litre litres pinch pinches dash dashes stick sticks clove cloves can cans package packages
    pkg jar jars bunch bunches sprig sprigs slice slices piece pieces large medium small whole quart quarts pint pints
    handful heaping level scant
    """.split())
_PREP = frozenset("""
    chopped minced diced sliced softened melted cold room temperature divided plus more for serving finely roughly
    coarsely thinly fresh freshly ground grated peeled cut into packed lightly firmly sifted beaten cubed
    optional about or and to taste at preferably such as unsalted salted kosher fine
    """.split())


def ingredient_terms(line: str) -> list[str]:
    """What to look for in the steps to tell whether a line is used there:
    '1 cup (125 g) all-purpose flour, sifted' -> ['all-purpose flour', 'flour']."""
    text = _PAREN.sub(" ", line.lower()).split(",")[0]
    text = _QTY.sub("", text.strip())
    words = [w for w in re.findall(r"[a-zé]+(?:-[a-zé]+)*", text) if w not in _UNITS]
    while words and words[0] in _PREP:
        words.pop(0)
    words = [w for w in words if w not in _PREP] or words
    if not words:
        return []
    terms = []
    if len(words) >= 2:
        terms.append(f"{words[-2]} {words[-1]}")
    terms.append(words[-1])
    return terms


def _mentions(text: str, term: str) -> bool:
    words = term.split()
    stem = _stem(words[-1])
    last = re.escape(stem[:-1]) + "(?:y|ies)" if stem.endswith("y") else re.escape(stem) + "(?:s|es)?"
    prefix = "".join(re.escape(w) + r"\s+" for w in words[:-1])
    return re.search(rf"\b{prefix}{last}\b", text, re.I) is not None


def detect_ingredients(ingredients: list[str], steps: list[str]) -> list[str]:
    text = " ".join(steps)
    out = []
    for line in ingredients:
        terms = ingredient_terms(line)
        if terms and any(_mentions(text, t) for t in terms):
            out.append(line)
    return out


# ---------------------------------------------------------------- deriving

@dataclass
class _Draft:
    name: str
    head: str | None
    tokens: set[str]
    headings: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    group_hints: list[str] = field(default_factory=list)


_LEAD_IN = re.compile(r"^\s*(?:to\s+)?(?P<heading>(?:make|prepare|prep|assemble|cook|build|mix)\s+(?:the\s+)?[^:.!?]{2,40}?)\s*:\s*", re.I)


def infer_sections(instructions: list[Instruction], title: str) -> list[Instruction]:
    """Sections for a recipe whose site writes them inline, as King Arthur
    does: "To make the crust: Put the flour in a bowl…". A step that bakes,
    serves or otherwise handles the finished dish ("Bake the pie…") ends the
    current section, so the filling does not absorb the baking time."""
    if any(step.section for step in instructions):
        return instructions
    title_words = _title_head(title)
    title_head = title_words[-1] if title_words else None
    current: str | None = None
    out = []
    found = False
    for step in instructions:
        lead = _LEAD_IN.match(step.text)
        if lead:
            current = lead.group("heading")[:1].upper() + lead.group("heading")[1:]
            found = True
        elif current is not None:
            first = parse_heading(" ".join(step.text.split()[:6]))
            if first.kind == "process" and title_head and title_head in _tokens(first.object)[:3]:
                current = None
        out.append(Instruction(text=step.text, section=current))
    return out if found else instructions


def _sections(instructions: list[Instruction]) -> list[tuple[str, list[str]]]:
    out: list[tuple[str, list[str]]] = []
    for step in instructions:
        if not step.section:
            continue
        if out and out[-1][0] == step.section:
            out[-1][1].append(step.text)
        else:
            out.append((step.section, [step.text]))
    return out


def _title_head(title: str) -> list[str]:
    return _tokens(_CUT_TITLE.sub("", title))


def is_base_recipe(title: str) -> bool:
    words = _title_head(title)
    if not words:
        return False
    if len(words) >= 2 and f"{words[-2]} {words[-1]}" in BASE_PHRASES:
        return True
    raw = _WORD.findall(_PAREN.sub(" ", _CUT_TITLE.sub("", title).lower()))
    if raw and raw[-1] != words[-1] and raw[-1] not in ("molasses",):
        return False  # a plural names the dish ("Poppy Seed Pastries"), not a base
    return words[-1] in BASE_TERMS and words[-1] not in _TITLE_EXCLUDE


def _display(heading: Heading) -> str:
    obj = heading.object
    if heading.kind == "other" and len(heading.verbs) == 1 and heading.verbs[0] in PARTICIPLE:
        obj = f"{PARTICIPLE[heading.verbs[0]]} {obj}"
    obj = obj.strip()
    return obj[:1].upper() + obj[1:]


def _match_group(draft: _Draft, groups: list[IngredientGroup], used: set[int]) -> int | None:
    best: tuple[int, int] | None = None
    for i, group in enumerate(groups):
        if i in used or not group.name:
            continue
        words = _tokens(group_key(group.name))
        if not words:
            continue
        score = 0
        if draft.head and words[-1] == draft.head:
            score += 3
        score += len(draft.tokens & set(words))
        for hint in draft.group_hints:
            if group_key(group.name) == hint:
                score += 10
        if score > 0 and (best is None or score > best[0]):
            best = (score, i)
    return best[1] if best else None


def derive(title: str, ingredients: list[str], instructions: list[Instruction],
           groups: list[IngredientGroup] | None = None, total_minutes: int | None = None) -> list[Component]:
    """The components of a stored recipe."""
    groups = groups or []
    title_words = _title_head(title)
    title_head = title_words[-1] if title_words else None
    drafts: list[_Draft] = []

    def find(heading: Heading) -> _Draft | None:
        if heading.head is None:
            return None
        for draft in drafts:
            if draft.head == heading.head:
                return draft
        return None

    for text, steps in _sections(infer_sections(instructions, title)):
        heading = parse_heading(text)
        if not heading.object:
            continue  # "Serve", "Assemble and bake"
        target = find(heading)
        obj_tokens = _tokens(heading.object)
        if target is not None:
            target.headings.append(heading.text)
            target.steps.extend(steps)
            target.group_hints.append(group_key(heading.object))
            continue
        if heading.kind == "process":
            continue  # "Bake the hamantaschen", "Assemble the tart"
        if heading.head == title_head and not _has_base(obj_tokens):
            continue  # the dish itself: "Make the chocolate chunk cookies"
        drafts.append(_Draft(name=_display(heading), head=heading.head, tokens=set(obj_tokens),
                             headings=[heading.text], steps=list(steps), group_hints=[group_key(heading.object)]))

    used: set[int] = set()
    out: list[Component] = []
    if is_base_recipe(title) and ingredients and instructions:
        steps = [s.text for s in instructions]
        hints = time_hints(steps)
        out.append(Component(
            key="recipe", name=title, kind="recipe", headings=[], steps=steps, ingredients=list(ingredients),
            ingredients_source="site" if ingredients else "none", times=hints,
            est_minutes=total_minutes if total_minutes else estimate(hints),
            time_source="site" if total_minutes else ("estimated" if estimate(hints) else None),
            equipment=eq.detect("", steps),
        ))
        title_key = slug(title)
        # A section that is most of a base recipe is that base again
        # ("Make the dough" in a pie crust recipe), not a part of it.
        drafts = [d for d in drafts if slug(d.name) != title_key and d.head != title_head
                  and len(d.steps) * 2 < len(instructions)]

    seen: set[str] = {c.key for c in out}
    for draft in drafts:
        index = _match_group(draft, groups, used)
        if index is not None:
            used.add(index)
            lines, source = list(groups[index].items), "site"
        else:
            lines = detect_ingredients(ingredients, draft.steps)
            source = "detected" if lines else "none"
        hints = time_hints(draft.steps)
        est = estimate(hints)
        key = slug(draft.name)
        n = 2
        while key in seen:
            key, n = f"{slug(draft.name)}-{n}", n + 1
        seen.add(key)
        out.append(Component(
            key=key, name=draft.name, kind="section", headings=draft.headings, steps=draft.steps, ingredients=lines,
            ingredients_source=source, times=hints, est_minutes=est, time_source="estimated" if est else None,
            equipment=eq.detect("", draft.steps),
        ))
    return out

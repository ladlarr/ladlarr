from ladlarr.robots import from_response, parse

BA = """
User-agent: *
Disallow: /*?
Allow: /*?page
Allow: /*.xml?
Disallow: /search
Disallow: */c_limit/

User-agent: CCBot
User-agent: GPTBot
Disallow: /
"""


def test_wildcards_and_longest_match():
    p = parse(BA)
    assert p.allowed("https://x.com/recipe/rib-roast")
    assert not p.allowed("https://x.com/recipe/rib-roast?utm=1")
    assert p.allowed("https://x.com/recipes?page=2")          # longer Allow beats Disallow /*?
    assert p.allowed("https://x.com/sitemap.xml?year=2024")
    assert not p.allowed("https://x.com/search")
    assert not p.allowed("https://x.com/search/chicken")
    assert not p.allowed("https://x.com/a/c_limit/b.jpg")
    assert p.allowed("https://x.com/robots.txt")


def test_named_groups_do_not_apply_to_us():
    p = parse(BA)
    assert p.allowed("https://x.com/anything")
    assert not parse(BA, agent="gptbot").allowed("https://x.com/anything")


def test_our_own_group_replaces_star():
    p = parse("User-agent: *\nDisallow: /\n\nUser-agent: Ladlarr\nAllow: /recipes/\nDisallow: /\nCrawl-delay: 5\n")
    assert p.allowed("https://x.com/recipes/a") and not p.allowed("https://x.com/other")
    assert p.crawl_delay == 5


def test_end_anchor_and_tie_goes_to_allow():
    p = parse("User-agent: *\nDisallow: /*.php$\nDisallow: /a\nAllow: /a\n")
    assert not p.allowed("https://x.com/index.php") and p.allowed("https://x.com/index.php?x=1")
    assert p.allowed("https://x.com/a")


def test_woks_of_life_style_wp_json_disallow():
    p = parse("User-agent: *\nDisallow: /wp-json/\nDisallow: /?s=\nDisallow: /search/\n")
    assert not p.allowed("https://w.com/wp-json/wp/v2/posts?search=chicken")
    assert not p.allowed("https://w.com/?s=chicken")
    assert p.allowed("https://w.com/panko-chicken/")


def test_empty_disallow_allows_everything():
    assert parse("User-agent: *\nDisallow:\n").allowed("https://x.com/a")


def test_status_handling():
    assert from_response(404, "").allowed("https://x.com/a")          # no robots.txt: no rules
    assert not from_response(403, "").allowed("https://x.com/a")      # refused: stay out
    assert not from_response(500, "").allowed("https://x.com/a")      # unavailable: stay out
    assert not from_response(0, "").allowed("https://x.com/a")

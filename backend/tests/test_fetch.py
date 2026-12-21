import httpx
import pytest

from ladlarr.fetch import Blocked, FetchError


async def test_robots_disallow_blocks_and_is_fetched_once(core, web):
    web.add("https://wp.test/recipes/a", "<html>a</html>")
    with pytest.raises(Blocked):
        await core.fetcher.get("https://wp.test/private/x", rate_limit=2)
    await core.fetcher.get("https://wp.test/recipes/a", rate_limit=2)
    assert web.count("https://wp.test/robots.txt") == 1
    assert web.count("https://wp.test/private/") == 0      # never requested


async def test_requests_to_one_site_are_spaced(core, web, fake_time):
    for p in ("a", "b", "c"):
        web.add(f"https://wp.test/recipes/{p}", "x")
    web.add("https://cat.test/recipe/z", "x")
    await core.fetcher.get("https://wp.test/recipes/a", rate_limit=2)
    start = fake_time.now
    await core.fetcher.get("https://wp.test/recipes/b", rate_limit=2)
    await core.fetcher.get("https://wp.test/recipes/c", rate_limit=2)
    assert fake_time.now - start >= 4                      # two gaps of 2s
    before = fake_time.now
    await core.fetcher.get("https://cat.test/recipe/z", rate_limit=2)   # another site: robots first, no wait on wp.test's clock
    assert fake_time.now - before < 2.0 + 0.001


async def test_minimum_interval_cannot_be_lowered(core, web, fake_time):
    web.add("https://wp.test/recipes/a", "x")
    web.add("https://wp.test/recipes/b", "x")
    await core.fetcher.get("https://wp.test/recipes/a", rate_limit=0.01)
    t = fake_time.now
    await core.fetcher.get("https://wp.test/recipes/b", rate_limit=0.01)
    assert fake_time.now - t >= 1.0


async def test_crawl_delay_wins_over_rate_limit(core, web, fake_time):
    web.add("https://wp.test/robots.txt", "User-agent: *\nCrawl-delay: 10\n")
    web.add("https://wp.test/recipes/a", "x")
    web.add("https://wp.test/recipes/b", "x")
    await core.fetcher.get("https://wp.test/recipes/a", rate_limit=2)
    t = fake_time.now
    await core.fetcher.get("https://wp.test/recipes/b", rate_limit=2)
    assert fake_time.now - t >= 10


async def test_429_backs_off_for_retry_after(core, web, fake_time):
    web.add("https://wp.test/recipes/a", (429, "slow down", {"Retry-After": "300"}))
    web.add("https://wp.test/recipes/b", "x")
    with pytest.raises(FetchError) as err:
        await core.fetcher.get("https://wp.test/recipes/a", rate_limit=2)
    assert err.value.status == 429
    t = fake_time.now
    await core.fetcher.get("https://wp.test/recipes/b", rate_limit=2)
    assert fake_time.now - t >= 299


async def test_conditional_get_returns_none_on_304(core, web):
    def page(request: httpx.Request) -> httpx.Response:
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, text="body", headers={"ETag": '"v1"'})
    web.add("https://wp.test/recipes/a", page)
    first = await core.fetcher.get("https://wp.test/recipes/a", rate_limit=2, conditional=True)
    assert first.text == "body"
    assert await core.fetcher.get("https://wp.test/recipes/a", rate_limit=2, conditional=True) is None


async def test_refused_robots_means_stay_out(core, web):
    web.add("https://wp.test/robots.txt", (403, "no", {}))
    web.add("https://wp.test/recipes/a", "x")
    with pytest.raises(Blocked):
        await core.fetcher.get("https://wp.test/recipes/a", rate_limit=2)


async def test_user_agent_identifies_ladlarr(core, web):
    web.add("https://wp.test/recipes/a", "x")
    await core.fetcher.get("https://wp.test/recipes/a", rate_limit=2)
    assert all(r.headers["user-agent"].startswith("Ladlarr/") for r in web.requests)

# Security

Please report security problems privately, through GitHub's
**Report a vulnerability** button on the repository's **Security** tab,
rather than in a public issue.

Ladlarr stores your recipe manager's API token in its database, so a few
things are worth knowing when you deploy it:

- With `LADLARR__AUTH__METHOD=external`, Ladlarr trusts whatever reverse proxy
  sits in front of it and has no login of its own. Make sure nothing can reach
  its port except through that proxy (for example, publish it on `127.0.0.1`
  only).
- The API key in **Settings → General** gives full access, including sending
  recipes to your hosts. Treat it like a password.

---
id: use-a-normal-signed-out-browser-for-public-pages-when-automa
kind: pattern
title: Use a normal signed-out browser for public pages when automation is blocked
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When an automated or headless browser runs into a bot check on a site, do not try to defeat or evade the check. Instead, open the page in an ordinary signed-out browser tab, the same way any visitor would. This works for pages the site already shows to anonymous guests, such as public listings or search results.

How to apply:
1. Recognize the signal. A challenge page, a CAPTCHA, or a sudden block that appears only for the automated client means the site does not want automated access. Stop that path rather than escalating with spoofing, proxies, or challenge solvers.
2. Check whether the content is public. If a signed-out visitor can see it, view it in a regular browser tab at a human pace.
3. Stay within the site's rules. Read the terms of use and robots policy. Keep the request volume low, avoid bulk harvesting, and gather only what you actually need.
4. Use one approach across sites. The same move tends to work on many venues that block automation, so make it the default fallback instead of building a custom workaround for each site.
5. Know where it stops. This approach does nothing for content that sits behind a login. For that, use a sanctioned route: an official API, a partner or data feed, an export, or explicit permission from the site owner. Do not automate credentialed sessions against a site that blocks bots.

Why it works: bot defenses are aimed at automated clients, not at ordinary anonymous visitors. Treating the block as a boundary keeps the work reliable and low-maintenance, and it avoids turning a data-access problem into an evasion arms race.

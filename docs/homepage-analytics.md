# Homepage analytics

The homepage (`site/index.html`, `site/app.js`) and the About page (`site/about.html`) load the same Umami website tracker as detail pages, with the same tag options: `data-domains="openknowledgegraphs.com"`, `data-before-send="okgBeforeSend"`, `data-performance="true"` and `data-errors="true"`. The shared helper `site/analytics.js` loads first, because the tracker looks up `okgBeforeSend` on `window` when it starts. See [detail-page analytics](detail-page-analytics.md) for what the helper does: it replaces a non-empty `q` value with `_` in the page URL, in same-site referrers and in error messages and stacks, and cuts error stacks to 2,000 characters.

`app.js` sends its events through `window.okgTrack` from the helper. If the helper failed to load, it calls `umami.track` directly. Blocked or failing analytics never stop the page from working.

## Automatic data

| Data | Notes |
|---|---|
| Pageview | Sent by the tracker on load and on every history change. Filter, sort, tab, search and page changes update the URL, so each one is also a pageview ("SPA state pageviews"). The `q` value in the URL and same-site referrer is sent as `_`. |
| Web Vitals | From `data-performance`. Whether Umami Cloud shows them is unverified. |
| Errors | From `data-errors`. Uncaught script errors, cleaned by `okgBeforeSend`. |

## Events

| Event | When | Properties |
|---|---|---|
| `search_query` | The search box settles after typing (debounced input; submitting the form doesn't send one). Repeating the same tracked text on the same tab isn't re-sent. | `tab`; `query`: the text in lower case, whitespace collapsed, characters other than `a-z 0-9 space _ -` removed, at most 64 characters, or `[redacted]` (see below); `queryLength`: length of the cleaned text, left out when `query` is `[redacted]`; `resultsBucket`: `0`, `1-9`, `10-49` or `50+` matching records on the tab, omitted while the tab's data hasn't loaded. |
| `featured_impression` | A featured card is at least half visible for one continuous second while the page is visible. At most once per card per page load. | `qid`, `kind` (`resource` or `software`), `position` (1-based among the cards actually rendered), `category` (the item's category, or `none`), `badge` (`popular`, `metadata`, `release` or `none`). |
| `featured_click` | Click, or middle click, on a featured card. It goes to the detail page, or to Wikidata when the item has none; no `outbound_link_click` is added. | Same as `featured_impression`. |
| `outbound_link_click` | Click on an external link in a catalog row or card. | `tab`, `linkType`, `destinationHost`, `resourceTitle` (at most 120 characters). |
| `tab_switch` | Catalog tab change. | `fromTab`, `toTab`. |
| `sort_change` | Sort change. | `tab`, `sort`, `order`, `previousSort`, `previousOrder`. |
| `category_filter` | Category filter change. | `tab`, `category`, `categoryLabel`. |
| `resource_type_filter` | Resource type filter change. | `tab`, `resourceType`. |
| `software_type_filter` | Software type filter change. | `tab`, `softwareType`, `softwareTypeLabel`. |
| `job_freshness_filter` | "Include unconfirmed jobs" toggle. | `tab`, `includeUnconfirmed`. |

### Search text redaction

`query` is `[redacted]` when the typed text contains an email address, a web address (`http://`, `https://` or `www.`), or five or more digits in a row. The digit check runs on both the typed and the cleaned text, because removing punctuation can join shorter runs (`12.345` becomes `12345`). It is also `[redacted]` when the typed text has seven or more digits in a run where each pair of neighbouring digits is separated by nothing or by up to two of: space, hyphen, dot, slash, parenthesis. That covers phone numbers such as `555 123 4567` or `(555) 123-4567`. Searches for five-digit standard numbers, Wikidata IDs and year ranges such as `2020 2021` are therefore also redacted; the maintainers chose privacy over that lost search signal. Shorter numbers such as `639-3` or `2.0.1` are kept.

### Featured impressions

One `IntersectionObserver` with `threshold: 0.5` watches the featured cards. A card's one-second timer starts when it is at least half visible and the page is visible. It is cancelled when the card drops below half or the page is hidden, and restarts when both hold again. A per-page-load set keyed `kind:qid` stops repeats; a re-render forgets the old card elements and observes the new ones. Browsers without `IntersectionObserver` send no impressions; clicks still send. A click can arrive without an impression (a click within the first second).

## Release

`index.html` references `analytics.js?v=<hash>`. `analytics.js` is not a homepage asset: it ships only with a full catalog publication. A homepage-only release (`scripts/homepage_release.py stage`) therefore rewrites the `analytics.js?v=` reference in `index.html` and `about.html` to the hash of the deployed copy, and refuses to stage if a page references `analytics.js` while the baseline has none.

## Local checks

With `data-domains` set, a local build sends nothing. To check events in the network panel, add `localhost` to `data-domains` locally and never commit it, or check on the live site after release. The tracker sends nothing from a browser where `localStorage['umami.disabled']` is set.

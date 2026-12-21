# Homepage analytics

The homepage (`site/index.html`, `site/app.js`) and the About page (`site/about.html`) load the same Umami website tracker as detail pages, with the same tag options: `data-domains="openknowledgegraphs.com"`, `data-before-send="okgBeforeSend"`, `data-performance="true"` and `data-errors="true"`. The shared helper `site/analytics.js` loads first, because the tracker looks up `okgBeforeSend` on `window` when it starts. See [detail-page analytics](detail-page-analytics.md) for what the helper does: it replaces a non-empty `q` value with `_` in the page URL, in same-site referrers and in error messages and stacks, and cuts error stacks to 2,000 characters.

`app.js` sends its events through `window.okgTrack` from the helper. Both pages also define a small inline `okgBeforeSend` before the tracker tag. It replaces `q` values with `_` in `url`, `referrer`, `message` and `stack`, so the masking holds even if `analytics.js` fails to load. When `analytics.js` loads it replaces the stub. If `okgTrack` is missing, `app.js` calls `umami.track` directly only while an `okgBeforeSend` function exists; otherwise it sends nothing. Blocked or failing analytics never stop the page from working.

## Automatic data

| Data | Notes |
|---|---|
| Pageview | Sent by the tracker on load and on every history change. Filter, sort, tab, search and page changes update the URL, so each one is also a pageview ("SPA state pageviews"). The `q` value in the URL and same-site referrer is sent as `_`. |
| Web Vitals | From `data-performance`. Whether Umami Cloud shows them is unverified. |
| Errors | From `data-errors`. Uncaught script errors, cleaned by `okgBeforeSend`. |

## Events

| Event | When | Properties |
|---|---|---|
| `search_query` | The search box settles after typing (debounced input; submitting the form doesn't send one). Repeating the same tracked text on the same tab isn't re-sent. | `tab`; `query`: the text in lower case, whitespace collapsed, characters other than `a-z 0-9 space _ -` removed, at most 64 characters, or `[redacted]` (see below); `queryLength`: length of the cleaned text, left out when `query` is `[redacted]`; `resultsBucket`: `0`, `1-9`, `10-49` or `50+` matching records on the tab, omitted unless the tab's data has loaded. |
| `featured_impression` | A featured card is at least half visible for one continuous second while the page is visible. At most once per card per page load. | `qid`, `kind` (`resource` or `software`), `position` (1-based among the cards actually rendered), `category` (the item's category, or `none`), `badge` (`popular`, `metadata`, `release` or `none`). |
| `featured_click` | Click, or middle click, on a featured card. It goes to the detail page, or to Wikidata when the item has none; no `outbound_link_click` is added. | Same as `featured_impression`. |
| `outbound_link_click` | Click on an external link in a catalog row or card. | `tab`, `linkType`, `destinationHost`, `resourceTitle` (at most 120 characters), `qid` (the record's Wikidata ID on resource and software links; left out on job and source-attribution links). |
| `search_result_click` | Click, or middle click, on the title link of a resource or software row or card, which goes to its detail page. Sent whether or not a search is active. Records without a detail page have no title link, and job rows have none, so they send no event. | `tab`, `qid`, `resultRank` (1-based place among all matching records, across pages), `resultsBucket` (`0`, `1-9`, `10-49` or `50+` matching records when the results were shown). |
| `download_click` | Click, or middle click, on a link to a published data file (`./data/...` or `../data/...`), such as the footer TTL links. | `file` (the path inside the data folder, without query or fragment, e.g. `jobs/jobs.ttl`), `format` (the file extension, or `none`). |
| `pagination` | The previous or next page button changes the page. Page resets caused by filter, sort, tab or search changes, and back/forward navigation, send no event. | `tab`, `page` (the new page number). |
| `tab_switch` | Catalog tab change. | `fromTab`, `toTab`. |
| `sort_change` | Sort change. | `tab`, `sort`, `order`, `previousSort`, `previousOrder`. |
| `category_filter` | Category filter change. | `tab`, `category`, `categoryLabel`. |
| `resource_type_filter` | Resource type filter change. | `tab`, `resourceType`. |
| `software_type_filter` | Software type filter change. | `tab`, `softwareType`, `softwareTypeLabel`. |
| `job_freshness_filter` | "Include unconfirmed jobs" toggle. | `tab`, `includeUnconfirmed`. |

### Search text redaction

Whitespace of any kind (including tabs and no-break spaces) is collapsed to single spaces before these checks. `query` is `[redacted]` when the typed text:

- contains `@` anywhere (email addresses, including spaced or host-less ones);
- contains `http://`, `https://` or `www.`;
- has five or more digits in a row, in the typed or the cleaned text (removing punctuation can join shorter runs: `12.345` becomes `12345`);
- has seven or more digits in a run where neighbouring digits are joined directly or by up to three spaces, dots, underscores, slashes, parentheses, hyphens or dashes (U+2010 to U+2015), in the typed or the cleaned text. This covers phone numbers such as `555 123 4567`, `(555) 123-4567` or `555 - 123 - 4567`.

Five-digit standard numbers, Wikidata IDs and year ranges such as `2020 2021` are therefore also redacted. Shorter numbers such as `639-3`, `2.0.1` or `1 - 2 - 3 - 4` are kept.

Known gaps: digits split by letters (`555x123x4567`) are not redacted, and bare domains without `www.` (`schema.org`) are not redacted, so that searches for them keep working.

`resultsBucket` replaces the raw `resultCount` proposed in the analytics spec (B3), on both `search_query` and `search_result_click`.

The spec's `shared_tag_filter` event is not sent: the homepage has no tools, activities or domains filter control. Shared tags are read only from URL parameters.

### Featured impressions

One `IntersectionObserver` with `threshold: 0.5` watches the featured cards. A card's one-second timer starts when it is at least half visible and the page is visible. It is cancelled when the card drops below half or the page is hidden, and restarts when both hold again. A per-page-load set keyed `kind:qid` stops repeats; a re-render forgets the old card elements and observes the new ones. Browsers without `IntersectionObserver` send no impressions; clicks still send. A click can arrive without an impression (a click within the first second).

## Release

`index.html` references `analytics.js?v=<hash>`. `analytics.js` is not a homepage asset: it ships only with a full catalog publication. A homepage-only release (`scripts/homepage_release.py stage`) therefore rewrites the `analytics.js?v=` reference in `index.html` and `about.html` to the hash of the deployed copy, and refuses to stage if a page references `analytics.js` while the baseline has none.

## Local checks

With `data-domains` set, a local build sends nothing. To check events in the network panel, add `localhost` to `data-domains` locally and never commit it, or check on the live site after release. The tracker sends nothing from a browser where `localStorage['umami.disabled']` is set.

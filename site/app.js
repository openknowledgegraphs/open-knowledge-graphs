(function () {
  "use strict";

  const unified = Boolean(document.getElementById("tab-all"));
  const jobsBoard = window.location.pathname === "/jobs/" || window.location.pathname === "/jobs/index.html";
  const workplaceModes = ["remote", "hybrid", "onsite"];
  const DATA_PATHS = {
    ontologies: ["./data/ontologies.json", "../data/ontologies.json"],
    software: ["./data/software.json", "../data/software.json"],
    controlledVocabularies: [
      "./data/controlled_vocabularies.json",
      "../data/controlled_vocabularies.json",
    ],
    pageQids: ["./data/page_qids.json", "../data/page_qids.json"],
    manifest: ["./data/manifest.json", "../data/manifest.json"],
    jobs: ["./data/jobs/jobs.json", "../data/jobs/jobs.json"],
    events: ["./data/catalog-events.json", "../data/catalog-events.json"],
  };

  let homepageHealth = {};
  let historicalResources = {};

  function hasUsableHomepage(item) {
    const qid = (item.wikidataId || "").split("/").pop();
    const historical = historicalResources[qid];
    if (historical && (item.homepage || "").trim() === historical.homepage) return false;
    return Boolean(item.homepage) && homepageHealth[item.homepage.trim()]?.status !== "unavailable";
  }

  let tagIndex = null;
  let tagSelections = {tools: [], activities: [], domains: []};

  const DEFAULT_STATE = {
    tab: unified ? "all" : "ontologies",
    q: "",
    category: "all",
    softwareType: "all",
    resourceType: "all",
    includeUnconfirmed: false,
    page: 1,
  };

  // A posting is unconfirmed when its source has not re-listed it for longer
  // than this. lastSeenAt is the last successful source run that included the
  // posting, so a source that stops refreshing ages its postings out of the
  // default view. Hiding is separate from retiring: the records stay in
  // jobs.json and appear when "Include unconfirmed postings" is on.
  const JOB_UNCONFIRMED_AFTER_DAYS = 14;

  function isUnconfirmedJob(record, now = new Date()) {
    const lastSeen = Date.parse(record.lastSeenAt || "");
    if (!Number.isFinite(lastSeen)) return false;
    return now.getTime() - lastSeen > JOB_UNCONFIRMED_AFTER_DAYS * 86400000;
  }

  let RESOURCE_TYPE_IDS = new Set(["all"]);

  let CATEGORY_OPTIONS = [{ id: "all", label: "All" }];
  let CATEGORY_IDS = new Set(["all"]);
  let CATEGORY_ID_TO_LABEL = new Map([["all", "All"]]);

  let SOFTWARE_TYPE_OPTIONS = [{ id: "all", label: "All" }];
  let SOFTWARE_TYPE_IDS = new Set(["all"]);
  let SOFTWARE_TYPE_ID_TO_LABEL = new Map([["all", "All"]]);

  const TAB_DEFAULT_SORT = {
    all: { sort: "documentationScore", order: "desc" },
    datasets: { sort: "documentationScore", order: "desc" },
    ontologies: { sort: "documentationScore", order: "desc" },
    software: { sort: "releaseDate", order: "desc" },
    jobs: { sort: "firstSeenAt", order: "desc" },
  };

  const tabSorts = new Map();
  const SORT_LABELS = {
    title: "Title", uses: "Uses", types: "Resource type", licenses: "License", partOf: "Parent project",
    activityScore: "Activity score", documentationScore: "Metadata completeness", releaseDate: "Latest release",
    latestVersion: "Latest version", employer: "Employer", location: "Location",
    remote: "Workplace", firstSeenAt: "Added to OKG", datePosted: "Date posted",
    salary: "Salary", relevance: "Relevance",
  };

  const SORT_FIELDS = {
    all: new Set(["title", "types", "licenses", "partOf", "releaseDate", "documentationScore"]),
    datasets: new Set(["title", "types", "uses", "licenses", "releaseDate", "documentationScore"]),
    ontologies: new Set(["title", "types", "licenses", "partOf", "documentationScore", "releaseDate"]),
    software: new Set(["title", "licenses", "latestVersion", "releaseDate"]),
    jobs: new Set(["title", "employer", "location", "remote", "firstSeenAt", "datePosted", "salary"]),
  };

  // Optional static snapshot. Only the score for each catalog identity is needed.
  const activity = unified ? document.getElementById("activity-ranking") : null;
  const scores = activity ? JSON.parse(activity.textContent) : null;
  if (scores) {
    for (const tab of ["all", "ontologies", "datasets", "software"]) {
      SORT_FIELDS[tab].add("activityScore");
      TAB_DEFAULT_SORT[tab] = { sort: "activityScore", order: "desc" };
    }
  }

  const TABLE_BODY_IDS = {
    all: "all-table-body",
    datasets: "datasets-table-body",
    ontologies: "ontologies-table-body",
    software: "software-table-body",
    jobs: "jobs-table-body",
  };

  const CARD_CONTAINER_IDS = {
    all: "all-cards",
    datasets: "datasets-cards",
    ontologies: "ontologies-cards",
    software: "software-cards",
    jobs: "jobs-cards",
  };

  const COLUMN_COUNTS = {
    all: 7,
    datasets: 7,
    ontologies: 7,
    software: 6,
    jobs: 8,
  };

  const PANEL_IDS = {
    all: "panel-all",
    datasets: "panel-datasets",
    ontologies: "panel-ontologies",
    software: "panel-software",
    jobs: "panel-jobs",
  };

  const TAB_IDS = {
    all: "tab-all",
    datasets: "tab-datasets",
    ontologies: "tab-ontologies",
    software: "tab-software",
    jobs: "tab-jobs",
  };

  const TAB_ORDER = unified ? ["all", "ontologies", "software", "datasets"] : ["ontologies", "software", "jobs"];
  const PAGE_SIZE = 50;
  const RESPONSIVE_QUERY = "(max-width: 760px)";
  const SEARCH_DEBOUNCE_MS = 180;
  const MAX_TRACKED_QUERY_LENGTH = 64;

  const dom = {
    searchInput: document.getElementById("catalog-search"),
    resultsMeta: document.getElementById("results-meta"),
    pagination: document.getElementById("catalog-pagination"),
    previousPage: document.getElementById("previous-page"),
    nextPage: document.getElementById("next-page"),
    pageStatus: document.getElementById("page-status"),
    freshness: document.getElementById("catalog-freshness"),
    generationId: document.getElementById("generation-id"),
    lastUpdated: document.getElementById("last-updated"),
    tabs: Array.from(document.querySelectorAll('[role="tab"]')),
    panels: Array.from(document.querySelectorAll('[role="tabpanel"]')),
    sortButtons: Array.from(document.querySelectorAll(".sort-button")),
    categoryFilters: document.getElementById("ontology-category-filters"),
    categorySelect: document.getElementById("catalog-category"),
    resourceTypeFilters: document.getElementById("resource-type-filters"),
    resourceTypeSelect: document.getElementById("catalog-resource-type"),
    softwareTypeFilters: document.getElementById("software-type-filters"),
    softwareTypeSelect: document.getElementById("catalog-software-type"),
    jobFreshnessFilters: document.getElementById("job-freshness-filters"),
    includeUnconfirmedJobs: document.getElementById("include-unconfirmed-jobs"),
    unconfirmedJobsNote: document.getElementById("unconfirmed-jobs-note"),
    ontologiesTtlLink: document.querySelector('a[href$="ontologies.ttl"]'),
    softwareTtlLink: document.querySelector('a[href$="software.ttl"]'),
  };

  const store = {
    ontologies: [],
    software: [],
    jobs: [],
    loadStatus: { ontologies: "loading", software: "loading", jobs: "loading" },
    pageSlugs: { resource: {}, software: {} },
    manifest: null,
  };

  const responsiveMedia =
    typeof window.matchMedia === "function"
      ? window.matchMedia(RESPONSIVE_QUERY)
      : { matches: false };

  function licenseDisplayName(label) {
    return label === "Expat license" ? "MIT License" : label;
  }

  const CC_TERMS = { Attribution: "BY", ShareAlike: "SA", NonCommercial: "NC", NoDerivatives: "ND", NoDerivs: "ND" };
  const CC_LABEL = /^Creative Commons ((?:Attribution|ShareAlike|NonCommercial|NoDerivatives|NoDerivs)(?:-(?:Attribution|ShareAlike|NonCommercial|NoDerivatives|NoDerivs))*)(?: (\d\.\d))?(?: (?:International|Unported|Generic))?$/;

  // "Creative Commons Attribution 4.0 International" -> "CC BY 4.0". Ported
  // (jurisdiction) and other labels keep their full Wikidata name.
  function shortLicenseName(label) {
    const display = licenseDisplayName(label);
    if (display === "Creative Commons CC0 License") return "CC0";
    const match = CC_LABEL.exec(display);
    if (!match) return display;
    return ["CC", match[1].split("-").map(term => CC_TERMS[term]).join("-"), match[2]].filter(Boolean).join(" ");
  }

  function fillLicenseCell(cell, licenses) {
    cell.textContent = licenses.length ? licenses.map(shortLicenseName).join(", ") : "—";
    const full = licenses.map(licenseDisplayName).join(", ");
    if (full !== cell.textContent && licenses.length) cell.title = full;
  }

  function normalizeVocabularyOptions(rawEntries) {
    const options = [{ id: "all", label: "All" }];
    const seenIds = new Set(["all"]);
    const seenLabels = new Set(["All"]);
    if (!Array.isArray(rawEntries)) {
      return options;
    }
    rawEntries.forEach((entry) => {
      const id = typeof entry?.id === "string" ? entry.id.trim() : "";
      const label = typeof entry?.label === "string" ? entry.label.trim() : "";
      if (!id || !label || seenIds.has(id) || seenLabels.has(label)) {
        return;
      }
      seenIds.add(id);
      seenLabels.add(label);
      options.push({ id, label, iri: entry.iri, broader: entry.broader || [] });
    });
    return options;
  }

  function renderFilterOptions(select, options, allLabel) {
    if (!select) return;
    select.replaceChildren();
    options.forEach(entry => {
      const option = document.createElement("option");
      option.value = entry.id;
      option.textContent = entry.id === "all" ? allLabel : entry.label;
      select.appendChild(option);
    });
  }

  const sourceTypes = new Set(["KnowledgeGraph", "Dataset", "StructuredKnowledgeSource", "BenchmarkDataset", "Database", "Registry"]);
  function configureResourceTypes(tab = "ontologies") {
    const types = [...new Set(store[tab].flatMap(item => item.types))]
      .filter(type => tab === "all" || sourceTypes.has(type) === (tab === "datasets")).sort();
    RESOURCE_TYPE_IDS = new Set(["all", ...types]);
    renderFilterOptions(dom.resourceTypeSelect,
      [{ id: "all", label: "All resource types" }, ...types.map(type => ({
        id: type, label: type.replace(/([a-z])([A-Z])/g, "$1 $2")
      }))], "All resource types");
    if (dom.resourceTypeSelect) dom.resourceTypeSelect.disabled = store.loadStatus.ontologies !== "ready";
  }

  function configureControlledVocabularies(payload) {
    CATEGORY_OPTIONS = normalizeVocabularyOptions(payload?.categories);
    SOFTWARE_TYPE_OPTIONS = normalizeVocabularyOptions(payload?.softwareTypes);
    CATEGORY_IDS = new Set(CATEGORY_OPTIONS.map(entry => entry.id));
    CATEGORY_ID_TO_LABEL = new Map(CATEGORY_OPTIONS.map(entry => [entry.id, entry.label]));
    SOFTWARE_TYPE_IDS = new Set(SOFTWARE_TYPE_OPTIONS.map(entry => entry.id));
    SOFTWARE_TYPE_ID_TO_LABEL = new Map(SOFTWARE_TYPE_OPTIONS.map(entry => [entry.id, entry.label]));
    renderFilterOptions(dom.categorySelect, CATEGORY_OPTIONS, "All categories");
    renderFilterOptions(dom.softwareTypeSelect, SOFTWARE_TYPE_OPTIONS, "All software types");
  }

  function setFilterAvailability(available) {
    [dom.categorySelect, dom.softwareTypeSelect].forEach(select => {
      if (!select) return;
      select.disabled = !available;
      select.title = available ? "" : "Filters are unavailable for this catalog generation.";
    });
  }

  let catalogBrowsing = new URLSearchParams(window.location.search).has("tab") || window.location.hash === "#catalog-results";
  let state = normalizeState(parseStateFromUrl());
  let lastTrackedSearchSignature = "";

  function debounce(fn, waitMs) {
    let timeoutId;
    return (...args) => {
      window.clearTimeout(timeoutId);
      timeoutId = window.setTimeout(() => fn(...args), waitMs);
    };
  }

  function trackAnalyticsEvent(eventName, payload = {}) {
    if (typeof eventName !== "string" || !eventName) {
      return;
    }
    // Prefer the shared helper (analytics.js). Without it, call the tracker directly only
    // while a before-send filter (the inline stub in the page) is in place to mask q values.
    if (typeof window.okgTrack === "function") {
      window.okgTrack(eventName, payload);
      return;
    }
    if (typeof window.okgBeforeSend !== "function"
      || !window.umami || typeof window.umami.track !== "function") {
      return;
    }
    try {
      window.umami.track(eventName, payload);
    } catch (error) {
      console.warn("Analytics event failed", error);
    }
  }

  function sanitizeSearchQuery(rawValue) {
    if (typeof rawValue !== "string") {
      return "";
    }
    return rawValue
      .trim()
      .toLowerCase()
      .replace(/\s+/g, " ")
      .replace(/[^a-z0-9 _-]/g, "")
      .slice(0, MAX_TRACKED_QUERY_LENGTH);
  }

  function isPotentiallySensitiveQuery(rawValue) {
    if (typeof rawValue !== "string") {
      return false;
    }
    // Collapse every kind of whitespace (tabs, no-break spaces) before testing.
    const value = rawValue.replace(/\s+/g, " ").trim().toLowerCase();
    if (!value) {
      return false;
    }
    const sanitized = sanitizeSearchQuery(value);
    // Any "@" covers email addresses, including spaced or host-less ones.
    const urlPattern = /\bhttps?:\/\/|\bwww\./;
    // Five or more digits in a row look like a phone, account or ID number. Check the
    // sanitized text too: removing punctuation can join shorter runs ("12.345").
    const longNumberPattern = /\d{5,}/;
    // Seven or more digits separated by up to three spaces, dots, underscores, slashes,
    // parentheses or hyphens/dashes look like a phone number ("(555) 123-4567").
    const separatedNumberPattern = /\d(?:[\s._\/()\-\u2010-\u2015]{0,3}\d){6,}/;
    return value.includes("@") || urlPattern.test(value)
      || longNumberPattern.test(value) || longNumberPattern.test(sanitized)
      || separatedNumberPattern.test(value) || separatedNumberPattern.test(sanitized);
  }

  function resultsBucket(count) {
    if (count === 0) return "0";
    if (count < 10) return "1-9";
    if (count < 50) return "10-49";
    return "50+";
  }

  function trackSearchQuery(rawValue) {
    const sanitized = sanitizeSearchQuery(rawValue);
    if (!sanitized) {
      lastTrackedSearchSignature = "";
      return;
    }

    const safeQuery = isPotentiallySensitiveQuery(rawValue) ? "[redacted]" : sanitized;
    const signature = `${state.tab}|${safeQuery}`;
    if (signature === lastTrackedSearchSignature) {
      return;
    }

    lastTrackedSearchSignature = signature;
    const payload = { tab: state.tab, query: safeQuery };
    // The length of redacted text could hint at what it was, so it is left out.
    if (safeQuery !== "[redacted]") payload.queryLength = sanitized.length;
    // A coarse result range, only when the tab's data has loaded.
    if (store.loadStatus[state.tab] === "ready") {
      payload.resultsBucket = resultsBucket(getActiveItems().length);
    }
    trackAnalyticsEvent("search_query", payload);
  }

  function extractHost(value) {
    if (typeof value !== "string" || !value) {
      return "";
    }
    try {
      return new URL(value, window.location.href).hostname;
    } catch (error) {
      return "";
    }
  }

  // A link to a published data file (./data/... or ../data/...): the path inside the
  // data folder and its extension. Query strings and fragments are not included.
  function downloadDetails(link) {
    if (!link) return null;
    const href = String(link.getAttribute("href") || "");
    const match = href.match(/^(?:\.\.?\/)?data\/([^?#]+)/);
    if (!match) return null;
    const file = match[1];
    const extension = file.includes(".") ? file.split(".").pop().toLowerCase() : "";
    return { file, format: extension || "none" };
  }

  function isValidTab(tab) {
    return TAB_ORDER.includes(tab);
  }

  function isValidOrder(order) {
    return order === "asc" || order === "desc";
  }

  function isSortAllowed(tab, sort) {
    const allowed = SORT_FIELDS[tab];
    return allowed ? sort === "relevance" || allowed.has(sort) : false;
  }

  function isValidCategoryId(categoryId) {
    return typeof categoryId === "string" && CATEGORY_IDS.has(categoryId);
  }

  function isValidSoftwareTypeId(softwareTypeId) {
    return typeof softwareTypeId === "string" && SOFTWARE_TYPE_IDS.has(softwareTypeId);
  }

  function clearRetiredCapabilityParameter() {
    const arrival = new URL(window.location.href);
    if (arrival.searchParams.has("capability")) {
      arrival.searchParams.delete("capability");
      window.history.replaceState(null, "", arrival.pathname + arrival.search + arrival.hash);
    }
  }

  function parseStateFromUrl() {
    const params = new URLSearchParams(window.location.search);
    return {
      tab: jobsBoard ? "jobs" : params.get("tab"),
      workplace: params.get("workplace"),
      q: params.get("q"),
      category: params.get("category"),
      softwareType: params.get("softwareType"),
      resourceType: params.get("resourceType"),
      unconfirmed: params.get("unconfirmed"),
      sort: params.get("sort"),
      order: params.get("order"),
      page: params.get("page"),
    };
  }

  function normalizeState(rawState) {
    const normalizedTab = isValidTab(rawState.tab) ? rawState.tab : DEFAULT_STATE.tab;
    const tabDefaults = TAB_DEFAULT_SORT[normalizedTab];
    const requestedSort = typeof rawState.sort === "string" ? rawState.sort : "";
    const requestedOrder = typeof rawState.order === "string" ? rawState.order : "";
    const requestedPage = Number.parseInt(String(rawState.page || ""), 10);

    const normalized = {
      tab: normalizedTab,
      workplace: jobsBoard && workplaceModes.includes(rawState.workplace) ? rawState.workplace : "all",
      q: String(rawState.q || ""),
      category: isValidCategoryId(rawState.category)
        ? rawState.category
        : DEFAULT_STATE.category,
      softwareType: isValidSoftwareTypeId(rawState.softwareType)
        ? rawState.softwareType
        : DEFAULT_STATE.softwareType,
      resourceType: RESOURCE_TYPE_IDS.has(rawState.resourceType) ? rawState.resourceType : "all",
      includeUnconfirmed: rawState.includeUnconfirmed === true || rawState.unconfirmed === "include",
      sort: requestedSort,
      order: requestedOrder,
      page: Number.isInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1,
    };

    if (!normalized.sort || !isSortAllowed(normalized.tab, normalized.sort) ||
        (normalized.sort === "relevance" && !normalized.q.trim())) {
      normalized.sort = normalized.q.trim() ? "relevance" : tabDefaults.sort;
      normalized.order = normalized.q.trim() ? "desc" : tabDefaults.order;
    } else if (!isValidOrder(normalized.order)) {
      normalized.order = "asc";
    }

    if (normalized.sort === "relevance") normalized.order = "desc";
    return normalized;
  }

  function updateUrlFromState(historyAction = "replace") {
    const params = new URLSearchParams();
    if (!jobsBoard) params.set("tab", state.tab);
    if (state.workplace !== "all") params.set("workplace", state.workplace);
    params.set("q", state.q);
    params.set("category", state.category);
    params.set("softwareType", state.softwareType);
    if (state.resourceType !== "all") params.set("resourceType", state.resourceType);
    if (state.includeUnconfirmed) params.set("unconfirmed", "include");
    params.set("sort", state.sort);
    params.set("order", state.order);
    params.set("page", String(state.page));

    for (const dim of ["tools", "activities", "domains"]) for (const id of tagSelections[dim]) params.append(dim, id);
    const nextQuery = params.toString();
    const nextUrl = nextQuery
      ? `${window.location.pathname}?${nextQuery}`
      : window.location.pathname;
    const method = historyAction === "push" ? "pushState" : "replaceState";
    window.history[method]({}, "", nextUrl);
  }

  async function fetchJsonWithFallback(paths, options = {}) {
    let lastError = null;

    for (const path of paths) {
      try {
        const response = await window.fetch(path, {
          ...options,
          headers: { Accept: "application/json" },
        });
        if (!response.ok) {
          lastError = new Error(`Request failed (${response.status}) for ${path}`);
          continue;
        }
        return { path, payload: await response.json() };
      } catch (error) {
        lastError = error;
      }
    }

    throw lastError || new Error("Unable to fetch JSON payload");
  }

  function updateTtlLinksFromJsonPath(jsonPath) {
    const fromSiteFolder = jsonPath.startsWith("../");
    const prefix = fromSiteFolder ? "../data/" : "./data/";
    if (dom.ontologiesTtlLink) {
      dom.ontologiesTtlLink.setAttribute("href", `${prefix}ontologies.ttl`);
    }
    if (dom.softwareTtlLink) {
      dom.softwareTtlLink.setAttribute("href", `${prefix}software.ttl`);
    }
  }

  function normalizeItem(item) {
    const safeItem = { ...item };
    safeItem.types = Array.isArray(item.types) ? item.types : [];
    safeItem.evaluatesCapabilities = Array.isArray(item.evaluatesCapabilities)
      ? item.evaluatesCapabilities.filter(c => c && typeof c.id === "string" && typeof c.label === "string") : [];
    safeItem.licenses = Array.isArray(item.licenses) ? item.licenses : [];
    safeItem.programmingLanguages = Array.isArray(item.programmingLanguages)
      ? item.programmingLanguages
      : [];
    safeItem.creators = Array.isArray(item.creators) ? item.creators : [];
    safeItem.relatedTools = Array.isArray(item.relatedTools) ? item.relatedTools : [];
    safeItem.category = typeof item.category === "string" ? item.category.trim() : "";
    safeItem.softwareType =
      typeof item.softwareType === "string" ? item.softwareType.trim() : "";
    safeItem._searchText = buildSearchText(safeItem);
    return safeItem;
  }

  function getDetailPageUrl(item, tab) {
    const dataset = tab === "software" ? "software" : "resource";
    const qid = (item.wikidataId || "").split("/").pop();
    const slug = qid && store.pageSlugs[dataset][qid];
    if (!slug) return null;
    return `./${dataset}/${slug}/`;
  }

  function buildSearchText(item) {
    const creatorValues = item.creators.flatMap((creator) =>
      creator && typeof creator === "object"
        ? [creator.name, creator.wikidataId]
        : [creator]
    );
    const relatedValues = item.relatedTools.flatMap((related) =>
      related && typeof related === "object"
        ? [related.title, related.canonicalUrl]
        : [related]
    );
    const parts = [
      item.title,
      ...(Array.isArray(item.aliases) ? item.aliases : []),
      item.description,
      item.wikidataId,
      item.canonicalUrl,
      item.homepage,
      item.sourceRepo,
      item.namespaceURI,
      item.partOf,
      item.category,
      item.softwareType,
      ...item.evaluatesCapabilities.map(c => c.label),
      item.latestVersion,
      item.releaseDate,
      ...(Array.isArray(item.types) ? item.types : []),
      ...(Array.isArray(item.licenses) ? item.licenses.flatMap(label => [label, shortLicenseName(label)]) : []),
      ...item.programmingLanguages,
      ...creatorValues,
      ...(unified ? [] : relatedValues),
    ];
    parts.push(...["tools", "activities", "domains"].flatMap(dim => (item.sharedTags?.[dim] || []).map(tag => tag.label)));
    // Shared hostnames otherwise make "knowledge graph" and "Wikidata" match every record.
    return parts
      .map(value => unified && typeof value === "string"
        ? value.replace(/^https?:\/\/(?:www\.)?(?:openknowledgegraphs\.com|wikidata\.org)\/(?:resource|software|entity|wiki)\//i, "")
        : value)
      .filter((value) => typeof value === "string" && value.trim())
      .join(" ")
      .toLowerCase();
  }

  // remote is true / false / undefined and each means something different --
  // Himalayas/Jobicy/Remotive are remote-only boards (always true), Arbeitnow
  // reports a real remote/on-site flag, and Jooble only ever sets remote:true
  // when its location field literally says "Remote" and otherwise leaves it
  // unset. Never collapse false and undefined into one label.
  function jobRemoteLabel(item) {
    if (item.workplaceMode === "remote") return "Remote available";
    if (item.workplaceMode === "hybrid") return "Hybrid";
    if (item.workplaceMode === "onsite") return "On-site";
    return "Not reported";
  }

  // true (Remote available) sorts before false (On-site), which sorts before
  // undefined (not reported) -- an explicit "no" is still more informative
  // than no answer at all.
  function jobRemoteRank(item) {
    return { remote: 0, hybrid: 1, onsite: 2, unknown: 3 }[item.workplaceMode] ?? 3;
  }

  function jobSalaryLabel(item) {
    const value = item.combinedCompensation;
    if (value && typeof value === "object") {
      const formatter = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
      return `${value.currency} ${formatter.format(value.minValue)}–${formatter.format(value.maxValue)} annual combined compensation (base salary + target variable incentive)`;
    }
    return item.salary || "—";
  }

  // Normalizes a structured baseSalary to an annual-equivalent midpoint so
  // postings quoted on different cadences (annual vs monthly, etc.) rank
  // sensibly against each other. Does not attempt currency conversion --
  // every source observed so far reports USD only; a mixed-currency ranking
  // would need live FX rates, which is out of scope here.
  const SALARY_ANNUALIZE_MULTIPLIER = {
    annual: 1,
    yearly: 1,
    monthly: 12,
    weekly: 52,
    daily: 260,
    hourly: 2080,
  };

  function jobSalaryRank(item) {
    const baseSalary = item.combinedCompensation || item.baseSalary;
    if (!baseSalary || typeof baseSalary !== "object") {
      return null;
    }
    const min = Number(baseSalary.minValue);
    const max = Number(baseSalary.maxValue);
    const values = [min, max].filter((value) => Number.isFinite(value));
    if (!values.length) {
      return null;
    }
    const midpoint = values.reduce((sum, value) => sum + value, 0) / values.length;
    const unit = typeof baseSalary.unitText === "string" ? baseSalary.unitText.toLowerCase() : "";
    const multiplier = SALARY_ANNUALIZE_MULTIPLIER[unit] ?? 1;
    return midpoint * multiplier;
  }

  // Temporary visibility hold (2026-12-15): Jooble job pages reject direct
  // visits even when the same job opens from Jooble's own search results.
  // Keep source records intact; remove this hold once external access works.
  // Check the destination so a separate employer/other-board listing survives.
  function isTemporarilyHiddenJob(record) {
    const host = extractHost(record.canonicalUrl);
    return host === "jooble.org" || host.endsWith(".jooble.org");
  }

  function normalizeJobItem(record) {
    const safeItem = { ...record };
    safeItem.catalogMentions = Array.isArray(record.catalogMentions)
      ? record.catalogMentions.filter(
          (mention) =>
            mention &&
            typeof mention === "object" &&
            typeof mention.title === "string" &&
            mention.title.trim() &&
            typeof mention.matchedPhrase === "string" &&
            mention.matchedPhrase.trim() &&
            typeof mention.canonicalUrl === "string" &&
            mention.canonicalUrl.trim()
        )
      : [];
    safeItem.workplaceMode = ["remote", "hybrid", "onsite", "unknown"].includes(record.workplaceMode)
      ? record.workplaceMode
      : record.remote === true ? "remote"
      : record.remote === false && Object.prototype.hasOwnProperty.call(record, "remote") ? "onsite"
      : "unknown";
    safeItem.jobTags = Array.isArray(record.jobTags)
      ? record.jobTags.filter((tag) => tag && typeof tag.label === "string" && typeof tag.matchedPhrase === "string")
      : [];
    safeItem.unconfirmed = isUnconfirmedJob(record);
    safeItem._searchText = buildJobSearchText(safeItem);
    return safeItem;
  }

  function buildJobSearchText(item) {
    const parts = [
      item.title,
      item.description,
      item.hiringOrganization,
      item.location,
      item.sourceName,
      item.salary,
    ];
    parts.push(...["tools", "activities", "domains"].flatMap(dim => (item.sharedTags?.[dim] || []).map(tag => tag.label)));
    return parts
      .filter((value) => typeof value === "string" && value.trim())
      .join(" ")
      .toLowerCase();
  }

  function formatDate(dateInput) {
    if (!dateInput) {
      return "";
    }
    if (/^\d{4}$/.test(dateInput)) return dateInput;
    if (/^\d{4}-\d{2}$/.test(dateInput)) {
      return new Date(`${dateInput}-01T00:00:00Z`).toLocaleDateString(undefined, {
        year: "numeric", month: "short", timeZone: "UTC",
      });
    }
    const parsed = new Date(dateInput);
    if (Number.isNaN(parsed.getTime())) {
      return String(dateInput);
    }
    return parsed.toLocaleDateString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
      timeZone: "UTC",
    });
  }

  function formatDateTime(dateInput) {
    const parsed = new Date(dateInput);
    if (Number.isNaN(parsed.getTime())) {
      return String(dateInput);
    }
    return parsed.toLocaleString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function setFreshnessMetadata(manifest) {
    const generationId = typeof manifest?.generationId === "string" ? manifest.generationId : "";
    const sourceRetrievedAt =
      typeof manifest?.sourceRetrievedAt === "string" ? manifest.sourceRetrievedAt : "";
    if (!generationId || !sourceRetrievedAt || Number.isNaN(Date.parse(sourceRetrievedAt))) {
      store.manifest = null;
      if (dom.freshness) {
        dom.freshness.hidden = true;
      }
      return;
    }
    store.manifest = { generationId, sourceRetrievedAt };
    if (dom.generationId) {
      dom.generationId.textContent = generationId;
    }
    if (dom.lastUpdated) {
      dom.lastUpdated.textContent = formatDateTime(sourceRetrievedAt);
      dom.lastUpdated.setAttribute("datetime", sourceRetrievedAt);
    }
    if (dom.freshness) {
      dom.freshness.hidden = false;
    }
  }

  function itemSortValue(item, key) {
    if (key === "documentationScore") {
      const hasHomepage = item.homepage ? 2 : 0;
      const hasSourceRepo = item.sourceRepo ? 2 : 0;
      const hasLicense = Array.isArray(item.licenses) && item.licenses.length ? 1 : 0;
      return hasHomepage + hasSourceRepo + hasLicense;
    }
    if (key === "activityScore") return item._activity ?? null;
    if (key === "uses") return item._uses.join(", ");
    if (key === "types") {
      return Array.isArray(item.types) && item.types.length ? item.types.join(", ") : "";
    }
    if (key === "licenses") {
      return Array.isArray(item.licenses) && item.licenses.length ? item.licenses.map(licenseDisplayName).join(", ") : "";
    }
    if (key === "employer") {
      return item.hiringOrganization || "";
    }
    if (key === "remote") {
      return jobRemoteRank(item);
    }
    if (key === "salary") {
      const rank = jobSalaryRank(item);
      return rank === null ? "" : rank;
    }
    return item[key] || "";
  }

  function isMissingSortValue(value) {
    if (Array.isArray(value)) {
      return value.length === 0;
    }
    return value === null || value === undefined || String(value).trim() === "";
  }

  function compareValues(aValue, bValue, key) {
    if (key === "activityScore" || key === "documentationScore" || key === "remote" || key === "salary") {
      return Number(aValue) - Number(bValue);
    }
    if (key === "releaseDate" || key === "datePosted" || key === "firstSeenAt") {
      const aTime = Date.parse(String(aValue));
      const bTime = Date.parse(String(bValue));
      return aTime - bTime;
    }

    return String(aValue).localeCompare(String(bValue), undefined, {
      numeric: true,
      sensitivity: "base",
    });
  }

  function normalizedSearchText(value) {
    return String(value || "").toLowerCase().trim().replace(/\s+/g, " ");
  }

  function searchRelevance(item, query) {
    const terms = query.split(" ");
    const names = [item.title, ...(Array.isArray(item.aliases) ? item.aliases : [])]
      .map(normalizedSearchText).filter(Boolean);
    if (names.some(name => name === query)) return 5;
    if (names.some(name => name.includes(query))) return 4;
    if (names.some(name => terms.every(term => name.includes(term)))) return 3;
    const description = normalizedSearchText(item.description);
    if (terms.every(term => description.includes(term))) return 2;
    return 1; // Matches in other indexed metadata remain discoverable.
  }

  function searchState(rawValue) {
    if (unified) return { ...DEFAULT_STATE, q: rawValue };
    return { ...state, q: rawValue, sort: "relevance", order: "desc", page: 1 };
  }

  function sortItems(items) {
    const sorted = [...items];
    const { sort, order } = state;

    if (sort === "relevance") {
      const query = normalizedSearchText(state.q);
      const scores = new Map(items.map(item => [item, searchRelevance(item, query)]));
      return sorted.sort((a, b) => scores.get(b) - scores.get(a) ||
        String(a.title).localeCompare(String(b.title), undefined, { numeric: true, sensitivity: "base" }) ||
        String(a.wikidataId || a.id || a.canonicalUrl || "").localeCompare(
          String(b.wikidataId || b.id || b.canonicalUrl || "")));
    }

    sorted.sort((a, b) => {
      const aValue = itemSortValue(a, sort);
      const bValue = itemSortValue(b, sort);
      const aMissing = isMissingSortValue(aValue);
      const bMissing = isMissingSortValue(bValue);

      if (aMissing && bMissing) {
        return String(a.title).localeCompare(String(b.title), undefined, {
          numeric: true,
          sensitivity: "base",
        });
      }
      if (aMissing) {
        return 1;
      }
      if (bMissing) {
        return -1;
      }

      const compared = compareValues(aValue, bValue, sort);
      if (compared === 0) {
        return String(a.title).localeCompare(String(b.title), undefined, {
          numeric: true,
          sensitivity: "base",
        });
      }
      return order === "desc" ? -compared : compared;
    });

    return sorted;
  }

  function filterItems(allItems, tab = state.tab) {
    const items = state.tab === "jobs" && !state.includeUnconfirmed
      ? allItems.filter((item) => !item.unconfirmed)
      : allItems;
    const categoryFiltered =
      ["all", "ontologies", "datasets"].includes(tab) && tab === state.tab && state.category !== DEFAULT_STATE.category
        ? items.filter((item) => {
            if (tagIndex && item.sharedTags) {
              const term = [...tagIndex.values()].find(t => t.dimension === "domains" && t.slug === state.category);
              return term ? globalThis.OKGTags.matches(item, {domains: [term.id]}, tagIndex) : false;
            }
            return item.category === CATEGORY_ID_TO_LABEL.get(state.category);
          })
        : items;

    const softwareTypeFiltered =
      tab === "software" && tab === state.tab && state.softwareType !== DEFAULT_STATE.softwareType
        ? categoryFiltered.filter(
            (item) => item.softwareType === SOFTWARE_TYPE_ID_TO_LABEL.get(state.softwareType)
          )
        : categoryFiltered;

    const resourceTypeFiltered = ["all", "ontologies", "datasets"].includes(tab) && tab === state.tab && state.resourceType !== "all"
      ? softwareTypeFiltered.filter(item => item.types.includes(state.resourceType))
      : softwareTypeFiltered;
    if (!state.q) {
      return resourceTypeFiltered;
    }
    const tokens = state.q.toLowerCase().split(/\s+/).filter(Boolean);
    if (!tokens.length) {
      return resourceTypeFiltered;
    }
    return resourceTypeFiltered.filter((item) =>
      tokens.every((token) => item._searchText.includes(token))
    );
  }

  function getActiveItems() {
    const active = store[state.tab] || [];
    const selected = jobsBoard && state.workplace !== "all"
      ? active.filter(item => item.workplaceMode === state.workplace)
      : active;
    return sortItems(filterItems(selected));
  }

  function paginateItems(items) {
    const totalPages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
    const page = Math.min(state.page, totalPages);
    if (page !== state.page) {
      state.page = page;
      updateUrlFromState("replace");
    }
    const start = (page - 1) * PAGE_SIZE;
    return {
      items: items.slice(start, start + PAGE_SIZE),
      page,
      totalPages,
      start,
    };
  }

  function isCardView() {
    return Boolean(responsiveMedia.matches);
  }

  function hasActiveCategoryFilter() {
    return ["all", "ontologies", "datasets"].includes(state.tab) && state.category !== DEFAULT_STATE.category;
  }

  function hasActiveSoftwareTypeFilter() {
    return state.tab === "software" && state.softwareType !== DEFAULT_STATE.softwareType;
  }

  function clearChildren(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function createLink(href, text, analyticsData) {
    const link = document.createElement("a");
    link.href = href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = text;
    if (analyticsData && typeof analyticsData === "object") {
      link.dataset.trackOutbound = "true";
      if (typeof analyticsData.linkType === "string" && analyticsData.linkType) {
        link.dataset.linkType = analyticsData.linkType;
      }
      if (
        typeof analyticsData.resourceTitle === "string" &&
        analyticsData.resourceTitle
      ) {
        link.dataset.resourceTitle = analyticsData.resourceTitle;
      }
      if (typeof analyticsData.tab === "string" && analyticsData.tab) {
        link.dataset.tab = analyticsData.tab;
      }
      if (typeof analyticsData.qid === "string" && analyticsData.qid) {
        link.dataset.qid = analyticsData.qid;
      }
    }
    return link;
  }

  // The bare Wikidata ID ("Q123") of a resource or software record, or "".
  function itemQid(item) {
    const qid = String(item?.wikidataId || "").split("/").pop();
    return /^Q\d+$/.test(qid) ? qid : "";
  }

  // Title link to a record's detail page. Rank and result bucket are fixed when the
  // results are rendered, so a click reports what was on screen.
  function createResultTitleLink(item, href, tab, resultRank, resultCount) {
    const link = document.createElement("a");
    link.href = href;
    link.textContent = item.title;
    const qid = itemQid(item);
    if (qid && Number.isInteger(resultRank) && Number.isInteger(resultCount)) {
      link.dataset.resultClick = "true";
      link.dataset.qid = qid;
      link.dataset.tab = tab;
      link.dataset.resultRank = String(resultRank);
      link.dataset.resultsBucket = resultsBucket(resultCount);
    }
    return link;
  }

  function renderNoResultsTableRow(columnCount, message) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.className = "placeholder-cell";
    cell.colSpan = columnCount;
    cell.textContent = message;
    row.appendChild(cell);
    return row;
  }

  function appendAlternateLink(container, item, result) {
    if (!item._also) return;
    const other = item._also;
    const url = getDetailPageUrl(other, other._tab);
    if (!url) return;
    const link = createResultTitleLink(other, url, other._tab, result.rank, result.count);
    link.textContent = "Software page";
    container.appendChild(document.createElement("br"));
    container.appendChild(link);
  }

  function typeText(item) {
    return item.types.map(type => type.replace(/([a-z])([A-Z])/g, "$1 $2")).join(", ");
  }

  function renderOntologyRow(item, result = {}) {
    const row = document.createElement("tr");
    row.dataset.record = "true";

    const titleCell = document.createElement("td");
    const tab = item._tab || "ontologies";
    const detailUrl = getDetailPageUrl(item, tab);
    if (detailUrl) {
      titleCell.appendChild(
        createResultTitleLink(item, detailUrl, tab, result.rank, result.count)
      );
    } else {
      titleCell.textContent = item.title;
    }
    appendAlternateLink(titleCell, item, result);
    row.appendChild(titleCell);

    const descriptionCell = document.createElement("td");
    descriptionCell.className = "description-cell";
    descriptionCell.textContent = item.description || "—";
    row.appendChild(descriptionCell);

    const typeCell = document.createElement("td");
    typeCell.textContent = typeText(item);
    row.appendChild(typeCell);

    if (state.tab === "datasets") {
      const usesCell = document.createElement("td");
      usesCell.textContent = item._uses.join(", ") || "—";
      row.appendChild(usesCell);
    }

    const licenseCell = document.createElement("td");
    fillLicenseCell(licenseCell, item.licenses);
    row.appendChild(licenseCell);

    if (state.tab !== "datasets") {
      const partOfCell = document.createElement("td");
      partOfCell.textContent = item.partOf || "—";
      row.appendChild(partOfCell);
    }

    const releaseCell = document.createElement("td");
    releaseCell.textContent = [softwareVersionText(item), item.releaseDate ? formatDate(item.releaseDate) : ""].filter(Boolean).join(" · ") || "—";
    row.appendChild(releaseCell);

    const linksCell = document.createElement("td");
    linksCell.className = "link-cell";
    linksCell.appendChild(
      createLink(item.wikidataId, "Wikidata", {
        linkType: "wikidata",
        resourceTitle: item.title,
        tab,
        qid: itemQid(item),
      })
    );
    if (hasUsableHomepage(item)) {
      const separator = document.createElement("span");
      separator.textContent = " | ";
      linksCell.appendChild(separator);
      linksCell.appendChild(
        createLink(item.homepage, "Website", {
          linkType: "homepage",
          resourceTitle: item.title,
          tab,
          qid: itemQid(item),
        })
      );
    }
    if (item.sourceRepo) {
      const separator = document.createElement("span");
      separator.textContent = " | ";
      linksCell.appendChild(separator);
      linksCell.appendChild(
        createLink(item.sourceRepo, "Source", {
          linkType: "source_repo",
          resourceTitle: item.title,
          tab,
          qid: itemQid(item),
        })
      );
    }
    row.appendChild(linksCell);

    return row;
  }

  function softwareVersionText(item) {
    if (!item.latestVersion) return "";
    return `${item.latestVersion}${item.releaseStatus === "prerelease" ? " (prerelease)" : ""}`;
  }

  function renderSoftwareRow(item, result = {}) {
    const row = document.createElement("tr");
    row.dataset.record = "true";

    const titleCell = document.createElement("td");
    const detailUrl = getDetailPageUrl(item, "software");
    if (detailUrl) {
      titleCell.appendChild(
        createResultTitleLink(item, detailUrl, "software", result.rank, result.count)
      );
    } else {
      titleCell.textContent = item.title;
    }
    row.appendChild(titleCell);

    const descriptionCell = document.createElement("td");
    descriptionCell.className = "description-cell";
    descriptionCell.textContent = item.description || "—";
    row.appendChild(descriptionCell);

    const licenseCell = document.createElement("td");
    fillLicenseCell(licenseCell, item.licenses);
    row.appendChild(licenseCell);

    const versionCell = document.createElement("td");
    versionCell.textContent = softwareVersionText(item) || "—";
    row.appendChild(versionCell);

    const dateCell = document.createElement("td");
    dateCell.textContent = item.releaseDate ? formatDate(item.releaseDate) : "—";
    row.appendChild(dateCell);

    const linksCell = document.createElement("td");
    linksCell.className = "link-cell";
    linksCell.appendChild(
      createLink(item.wikidataId, "Wikidata", {
        linkType: "wikidata",
        resourceTitle: item.title,
        tab: "software",
        qid: itemQid(item),
      })
    );
    if (hasUsableHomepage(item)) {
      const separator = document.createElement("span");
      separator.textContent = " | ";
      linksCell.appendChild(separator);
      linksCell.appendChild(
        createLink(item.homepage, "Website", {
          linkType: "homepage",
          resourceTitle: item.title,
          tab: "software",
          qid: itemQid(item),
        })
      );
    }
    if (item.sourceRepo) {
      const separator = document.createElement("span");
      separator.textContent = " | ";
      linksCell.appendChild(separator);
      linksCell.appendChild(
        createLink(item.sourceRepo, "Source", {
          linkType: "source_repo",
          resourceTitle: item.title,
          tab: "software",
          qid: itemQid(item),
        })
      );
    }
    row.appendChild(linksCell);

    return row;
  }

  function renderJobRow(item) {
    const row = document.createElement("tr");
    row.dataset.record = "true";

    const titleCell = document.createElement("td");
    titleCell.className = "job-title-cell";
    const titleText = document.createElement("span");
    titleText.className = "job-title-text";
    titleText.textContent = item.title;
    titleCell.appendChild(titleText);
    if (item.requisitionStatus === "unresolved-duplicate-candidate" || item.requisitionScope === "reviewed-remote") {
      const provenance = document.createElement("small");
      provenance.className = "job-provenance";
      provenance.textContent = item.requisitionStatus === "unresolved-duplicate-candidate"
        ? "May repeat another ad; distinct opening unverified"
        : `One employer requisition · ${item.sourceOccurrenceCount || 1} source ads retained`;
      titleCell.appendChild(provenance);
    }
    if (item.unconfirmed) {
      const unconfirmed = document.createElement("small");
      unconfirmed.className = "job-provenance job-unconfirmed";
      unconfirmed.textContent = unconfirmedJobText(item);
      titleCell.appendChild(unconfirmed);
    }
    appendJobCatalogMentions(titleCell, item);
    appendJobTags(titleCell, item);
    row.appendChild(titleCell);

    const employerCell = document.createElement("td");
    employerCell.textContent = item.hiringOrganization || "—";
    row.appendChild(employerCell);

    const locationCell = document.createElement("td");
    locationCell.textContent = item.location || "—";
    row.appendChild(locationCell);

    const remoteCell = document.createElement("td");
    remoteCell.textContent = jobRemoteLabel(item);
    row.appendChild(remoteCell);

    const addedCell = document.createElement("td");
    addedCell.textContent = item.firstSeenAt ? formatDate(item.firstSeenAt) : "—";
    row.appendChild(addedCell);

    const postedCell = document.createElement("td");
    postedCell.textContent = item.datePosted ? formatDate(item.datePosted) : "—";
    if (!item.datePosted && item.sourceListedDate) {
      const listed = document.createElement("small");
      listed.className = "job-provenance";
      listed.textContent = `Aggregator listed ${formatDate(item.sourceListedDate)}`;
      postedCell.appendChild(listed);
    }
    row.appendChild(postedCell);

    const salaryCell = document.createElement("td");
    salaryCell.textContent = jobSalaryLabel(item);
    row.appendChild(salaryCell);

    const linksCell = document.createElement("td");
    linksCell.className = "link-cell";
    if (item.canonicalUrl) {
      linksCell.appendChild(
        createLink(item.canonicalUrl, "View posting", {
          linkType: "job_posting",
          resourceTitle: item.title,
          tab: "jobs",
        })
      );
      // For most sources canonicalUrl is always validated against the
      // source's own allowed host, so a separate attribution link would be
      // redundant. Arbeitnow is the one exception: its feed sometimes
      // supplies the employer's own listing URL instead of an arbeitnow.com
      // one (see the comment on canonical_url in arbeitnow_adapter.py), and
      // Arbeitnow's API terms require a link back to arbeitnow.com
      // regardless of where the posting itself links. Show a fallback
      // attribution link whenever the posting link doesn't already satisfy
      // that -- verified against real data: this affects roughly 1 in 300
      // current Arbeitnow postings, but it is a real per-source contractual
      // requirement, not a hypothetical.
      const canonicalHost = extractHost(item.canonicalUrl);
      const attributionHost = extractHost(item.sourceAttributionUrl);
      if (
        item.sourceAttributionUrl &&
        canonicalHost &&
        attributionHost &&
        canonicalHost !== attributionHost
      ) {
        const separator = document.createElement("span");
        separator.textContent = " | ";
        linksCell.appendChild(separator);
        linksCell.appendChild(
          createLink(
            item.sourceAttributionUrl,
            `Source: ${item.sourceName || "original board"}`,
            {
              linkType: "source_attribution",
              resourceTitle: item.title,
              tab: "jobs",
            }
          )
        );
      }
    } else {
      linksCell.textContent = "—";
    }
    row.appendChild(linksCell);

    return row;
  }

  function appendJobCatalogMentions(container, item) {
    if (item.sharedTags && globalThis.OKGTags) { globalThis.OKGTags.tagChips(container, item, document, new Set(Object.entries(store.pageSlugs).flatMap(([dataset, slugs]) => Object.values(slugs).map(slug => `https://openknowledgegraphs.com/${dataset}/${slug}/`)))); return; }
    if (!item.catalogMentions.length) {
      return;
    }
    const list = document.createElement("ul");
    list.className = "catalog-mentions";
    list.setAttribute("aria-label", "Catalog resources mentioned in this posting");
    item.catalogMentions.forEach((mention) => {
      const listItem = document.createElement("li");
      listItem.className = "catalog-mention-chip";
      const link = document.createElement("a");
      link.href = mention.canonicalUrl;
      link.textContent = mention.matchedPhrase;
      const typeLabel = mention.dataset === "software" ? "software" : "resource";
      const accessibleName =
        mention.matchedPhrase === mention.title
          ? `${mention.title}, ${typeLabel} catalog page`
          : `${mention.matchedPhrase}, ${mention.title}, ${typeLabel} catalog page`;
      link.setAttribute("aria-label", accessibleName);
      link.title = `${mention.title} — ${typeLabel} catalog page`;
      listItem.appendChild(link);
      list.appendChild(listItem);
    });
    container.appendChild(list);
  }

  function appendJobTags(container, item) {
    if (item.sharedTags && globalThis.OKGTags) return;
    const linkedTags = item.jobTags.filter(tag => tag.relatedCatalogPage);
    if (!linkedTags.length) return;
    const list = document.createElement("ul");
    list.className = "catalog-mentions";
    list.setAttribute("aria-label", "Job language tags");
    linkedTags.forEach((tag) => {
      const entry = document.createElement("li");
      entry.className = "catalog-mention-chip";
      if (tag.relatedCatalogPage) {
        const link = document.createElement("a");
        link.href = tag.relatedCatalogPage;
        link.textContent = tag.label;
        entry.appendChild(link);
      }
      list.appendChild(entry);
    });
    container.appendChild(list);
  }

  function appendCardMetaLine(card, label, value) {
    if (!value) {
      return;
    }
    const line = document.createElement("p");
    line.className = "card-row";
    const strong = document.createElement("strong");
    strong.textContent = `${label}: `;
    line.appendChild(strong);
    line.appendChild(document.createTextNode(value));
    card.appendChild(line);
  }

  function appendCardDescription(card, value) {
    if (!value) {
      return;
    }
    const description = document.createElement("p");
    description.className = "card-description";
    description.textContent = value;
    card.appendChild(description);
  }

  function renderOntologyCard(item, result = {}) {
    const card = document.createElement("article");
    card.className = "card";
    card.dataset.record = "true";

    const title = document.createElement("h3");
    const tab = item._tab || "ontologies";
    const detailUrl = getDetailPageUrl(item, tab);
    if (detailUrl) {
      title.appendChild(
        createResultTitleLink(item, detailUrl, tab, result.rank, result.count)
      );
    } else {
      title.textContent = item.title;
    }
    appendAlternateLink(title, item, result);
    card.appendChild(title);
    appendCardDescription(card, item.description || "");

    appendCardMetaLine(card, "Type", typeText(item));
    appendCardMetaLine(
      card,
      "License",
      item.licenses.length ? item.licenses.map(licenseDisplayName).join(", ") : ""
    );
    if (state.tab === "datasets") appendCardMetaLine(card, "Uses", item._uses.join(", "));
    else appendCardMetaLine(card, "Part Of", item.partOf || "");
    appendCardMetaLine(card, "Version", softwareVersionText(item));
    appendCardMetaLine(card, "Released", item.releaseDate ? formatDate(item.releaseDate) : "");

    const links = document.createElement("p");
    links.className = "card-links";
    links.appendChild(
      createLink(item.wikidataId, "Wikidata", {
        linkType: "wikidata",
        resourceTitle: item.title,
        tab,
        qid: itemQid(item),
      })
    );
    if (hasUsableHomepage(item)) {
      links.appendChild(document.createTextNode(" | "));
      links.appendChild(
        createLink(item.homepage, "Website", {
          linkType: "homepage",
          resourceTitle: item.title,
          tab,
          qid: itemQid(item),
        })
      );
    }
    if (item.sourceRepo) {
      links.appendChild(document.createTextNode(" | "));
      links.appendChild(
        createLink(item.sourceRepo, "Source", {
          linkType: "source_repo",
          resourceTitle: item.title,
          tab,
          qid: itemQid(item),
        })
      );
    }
    card.appendChild(links);

    return card;
  }

  function renderSoftwareCard(item, result = {}) {
    const card = document.createElement("article");
    card.className = "card";
    card.dataset.record = "true";

    const title = document.createElement("h3");
    const detailUrl = getDetailPageUrl(item, "software");
    if (detailUrl) {
      title.appendChild(
        createResultTitleLink(item, detailUrl, "software", result.rank, result.count)
      );
    } else {
      title.textContent = item.title;
    }
    card.appendChild(title);
    appendCardDescription(card, item.description || "");

    appendCardMetaLine(
      card,
      "License",
      item.licenses.length ? item.licenses.map(licenseDisplayName).join(", ") : ""
    );
    appendCardMetaLine(card, "Version", softwareVersionText(item));
    appendCardMetaLine(
      card,
      "Release Date",
      item.releaseDate ? formatDate(item.releaseDate) : ""
    );

    const links = document.createElement("p");
    links.className = "card-links";
    links.appendChild(
      createLink(item.wikidataId, "Wikidata", {
        linkType: "wikidata",
        resourceTitle: item.title,
        tab: "software",
        qid: itemQid(item),
      })
    );
    if (hasUsableHomepage(item)) {
      links.appendChild(document.createTextNode(" | "));
      links.appendChild(
        createLink(item.homepage, "Website", {
          linkType: "homepage",
          resourceTitle: item.title,
          tab: "software",
          qid: itemQid(item),
        })
      );
    }
    if (item.sourceRepo) {
      links.appendChild(document.createTextNode(" | "));
      links.appendChild(
        createLink(item.sourceRepo, "Source", {
          linkType: "source_repo",
          resourceTitle: item.title,
          tab: "software",
          qid: itemQid(item),
        })
      );
    }
    card.appendChild(links);

    return card;
  }

  function unconfirmedJobText(item) {
    return `Not confirmed by its source since ${formatDate(item.lastSeenAt)}; it may have closed`;
  }

  function renderJobCard(item) {
    const card = document.createElement("article");
    card.className = "card";
    card.dataset.record = "true";

    const title = document.createElement("h3");
    title.textContent = item.title;
    card.appendChild(title);
    if (item.requisitionStatus === "unresolved-duplicate-candidate") {
      appendCardMetaLine(card, "Posting identity", "May repeat another ad; distinct opening unverified");
    } else if (item.requisitionScope === "reviewed-remote") {
      appendCardMetaLine(card, "Posting identity", `One employer requisition · ${item.sourceOccurrenceCount || 1} source ads retained`);
    }
    if (!item.datePosted && item.sourceListedDate) {
      appendCardMetaLine(card, "Aggregator listed", formatDate(item.sourceListedDate));
    }
    if (item.unconfirmed) {
      appendCardMetaLine(card, "Unconfirmed", unconfirmedJobText(item));
    }
    appendJobCatalogMentions(card, item);
    appendJobTags(card, item);

    appendCardMetaLine(card, "Employer", item.hiringOrganization || "");
    appendCardMetaLine(card, "Location", item.location || "");
    appendCardMetaLine(card, "Workplace", jobRemoteLabel(item));
    appendCardMetaLine(card, "Added to OKG", item.firstSeenAt ? formatDate(item.firstSeenAt) : "");
    appendCardMetaLine(
      card,
      "Posted",
      item.datePosted ? formatDate(item.datePosted) : ""
    );
    appendCardMetaLine(card, "Salary", jobSalaryLabel(item));

    const links = document.createElement("p");
    links.className = "card-links";
    if (item.canonicalUrl) {
      links.appendChild(
        createLink(item.canonicalUrl, "View posting", {
          linkType: "job_posting",
          resourceTitle: item.title,
          tab: "jobs",
        })
      );
      // See the matching comment in renderJobRow: Arbeitnow is the one
      // source whose canonicalUrl can point off arbeitnow.com, so it needs
      // a separate attribution link to satisfy its API terms.
      const canonicalHost = extractHost(item.canonicalUrl);
      const attributionHost = extractHost(item.sourceAttributionUrl);
      if (
        item.sourceAttributionUrl &&
        canonicalHost &&
        attributionHost &&
        canonicalHost !== attributionHost
      ) {
        links.appendChild(document.createTextNode(" | "));
        links.appendChild(
          createLink(
            item.sourceAttributionUrl,
            `Source: ${item.sourceName || "original board"}`,
            {
              linkType: "source_attribution",
              resourceTitle: item.title,
              tab: "jobs",
            }
          )
        );
      }
      card.appendChild(links);
    }

    return card;
  }

  function renderTable(items, start = 0, resultCount = items.length) {
    const tableBody = document.getElementById(TABLE_BODY_IDS[state.tab]);
    if (!tableBody) {
      return;
    }
    clearChildren(tableBody);

    if (items.length === 0) {
      const noResultsMessage =
        jobsBoard ? "No jobs match these filters. Try All jobs or change your search."
          : state.q || hasActiveCategoryFilter()
          ? "No matching resources for the current filters."
          : state.tab === "jobs"
          ? "No KG job postings are available right now."
          : "No resources available.";
      tableBody.appendChild(
        renderNoResultsTableRow(
          COLUMN_COUNTS[state.tab] || 6,
          noResultsMessage
        )
      );
      return;
    }

    const rowRenderer =
      ["all", "ontologies", "datasets"].includes(state.tab)
        ? renderOntologyRow
        : state.tab === "jobs"
        ? renderJobRow
        : renderSoftwareRow;
    items.forEach((item, index) => {
      tableBody.appendChild(rowRenderer(item, { rank: start + index + 1, count: resultCount }));
    });
  }

  function renderCards(items, start = 0, resultCount = items.length) {
    const cardContainer = document.getElementById(CARD_CONTAINER_IDS[state.tab]);
    if (!cardContainer) {
      return;
    }

    clearChildren(cardContainer);

    if (items.length === 0) {
      const placeholder = document.createElement("article");
      placeholder.className = "card card-placeholder";
      const heading = document.createElement("h3");
      heading.textContent =
        jobsBoard ? "No jobs match these filters. Try All jobs or change your search."
          : state.q || hasActiveCategoryFilter()
          ? "No matching resources for the current filters."
          : "No resources available.";
      placeholder.appendChild(heading);
      cardContainer.appendChild(placeholder);
      return;
    }

    const cardRenderer =
      ["all", "ontologies", "datasets"].includes(state.tab)
        ? renderOntologyCard
        : state.tab === "jobs"
        ? renderJobCard
        : renderSoftwareCard;
    items.forEach((item, index) => {
      cardContainer.appendChild(cardRenderer(item, { rank: start + index + 1, count: resultCount }));
    });
  }

  function clearAllPresentations() {
    TAB_ORDER.forEach((tabName) => {
      const tableBody = document.getElementById(TABLE_BODY_IDS[tabName]);
      const cardContainer = document.getElementById(CARD_CONTAINER_IDS[tabName]);
      if (tableBody) {
        clearChildren(tableBody);
      }
      if (cardContainer) {
        clearChildren(cardContainer);
      }
    });
  }

  function updateResultsMeta(pageInfo, matchingCount, totalCount) {
    const label =
      state.tab === "all" ? "catalog entries" :
      state.tab === "datasets" ? "datasets and knowledge graphs" :
      state.tab === "ontologies"
        ? "resources"
        : state.tab === "jobs"
        ? "job postings"
        : "software entries";
    const firstShown = matchingCount ? pageInfo.start + 1 : 0;
    const lastShown = pageInfo.start + pageInfo.items.length;
    const rangeText =
      firstShown === lastShown
        ? firstShown.toLocaleString()
        : `${firstShown.toLocaleString()}–${lastShown.toLocaleString()}`;
    const matchingText = matchingCount.toLocaleString();
    const totalText = totalCount.toLocaleString();
    const queryText = state.q ? ` for "${state.q}"` : "";
    const categoryText =
      hasActiveCategoryFilter() && CATEGORY_ID_TO_LABEL.has(state.category)
        ? ` in ${CATEGORY_ID_TO_LABEL.get(state.category)}`
        : hasActiveSoftwareTypeFilter() && SOFTWARE_TYPE_ID_TO_LABEL.has(state.softwareType)
        ? ` in ${SOFTWARE_TYPE_ID_TO_LABEL.get(state.softwareType)}`
        : "";
    const catalogText = matchingCount === totalCount ? "" : ` (${totalText} total)`;
    dom.resultsMeta.textContent = `Showing ${rangeText} of ${matchingText} ${label}${categoryText}${queryText}${catalogText}.`;
  }

  function updatePagination(pageInfo, matchingCount) {
    if (!dom.pagination || !dom.previousPage || !dom.nextPage || !dom.pageStatus) {
      return;
    }
    dom.pagination.hidden = matchingCount === 0;
    dom.previousPage.disabled = pageInfo.page <= 1;
    dom.nextPage.disabled = pageInfo.page >= pageInfo.totalPages;
    dom.pageStatus.textContent = `Page ${pageInfo.page.toLocaleString()} of ${pageInfo.totalPages.toLocaleString()}`;
  }

  function updateTabUi() {
    for (const button of document.querySelectorAll("[data-mode]")) {
      const selected = button.dataset.mode === state.workplace;
      button.classList.toggle("is-active", selected);
      button.setAttribute("aria-pressed", String(selected));
    }
    TAB_ORDER.forEach((tabName) => {
      const tabButton = document.getElementById(TAB_IDS[tabName]);
      const panel = document.getElementById(PANEL_IDS[tabName]);
      const isActive = tabName === state.tab;

      if (!tabButton || !panel) {
        return;
      }

      const count = document.getElementById("count-" + tabName);
      if (count) count.textContent = store.loadStatus[tabName] === "ready"
        ? filterItems(store[tabName], tabName).length.toLocaleString() : "—";
      tabButton.classList.toggle("is-active", isActive);
      tabButton.setAttribute("aria-selected", isActive ? "true" : "false");
      tabButton.setAttribute("tabindex", isActive ? "0" : "-1");
      panel.hidden = !isActive;
    });
  }

  function updateCategoryUi() {
    const isResourceTab = ["all", "ontologies", "datasets"].includes(state.tab);
    if (dom.categoryFilters) dom.categoryFilters.hidden = !isResourceTab;
    if (dom.resourceTypeFilters) dom.resourceTypeFilters.hidden = !isResourceTab;
    if (dom.categorySelect) dom.categorySelect.value = state.category;
    if (dom.resourceTypeSelect) dom.resourceTypeSelect.value = state.resourceType;
  }

  function updateSoftwareTypeUi() {
    if (dom.softwareTypeFilters) dom.softwareTypeFilters.hidden = state.tab !== "software";
    if (dom.softwareTypeSelect) dom.softwareTypeSelect.value = state.softwareType;
  }

  function updateJobFreshnessUi() {
    const isJobsTab = state.tab === "jobs";
    if (dom.jobFreshnessFilters) {
      dom.jobFreshnessFilters.hidden = !isJobsTab;
    }
    if (dom.includeUnconfirmedJobs) {
      dom.includeUnconfirmedJobs.checked = state.includeUnconfirmed;
    }
    if (dom.unconfirmedJobsNote) {
      const count = store.jobs.filter((item) => item.unconfirmed).length;
      const one = count === 1;
      const hidden = state.includeUnconfirmed ? "" : one ? " and is hidden" : " and are hidden";
      dom.unconfirmedJobsNote.textContent = count
        ? `${count.toLocaleString()} ${one ? "posting has" : "postings have"} not been confirmed by ${one ? "its" : "their"} source in the last ${JOB_UNCONFIRMED_AFTER_DAYS} days${hidden}.`
        : "";
    }
  }

  function updateSortUi() {
    const button = document.getElementById("activity-sort");
    if (scores && button) {
      const active = state.sort === "activityScore";
      button.hidden = false;
      button.textContent = "Activity score " + (active ? (state.order === "desc" ? "↓" : "↑") : "↕");
      button.setAttribute("aria-pressed", String(active));
    }
    dom.sortButtons.forEach((button) => {
      const panel = button.closest("[data-panel]");
      if (!panel) {
        return;
      }
      const isPanelActive = panel.getAttribute("data-panel") === state.tab;
      const isActiveSort = isPanelActive && button.dataset.sort === state.sort;
      const header = button.closest("th");

      button.classList.toggle("is-active", isActiveSort);

      if (isActiveSort) {
        button.dataset.order = state.order;
        if (header) {
          header.setAttribute(
            "aria-sort",
            state.order === "asc" ? "ascending" : "descending"
          );
        }
      } else {
        button.removeAttribute("data-order");
        if (header) {
          header.setAttribute("aria-sort", "none");
        }
      }
    });
  }

  function shouldRenderCards() {
    return isCardView();
  }

  function splitCatalog() {
    const records = store.ontologies;
    // Old snapshots lack the section. Preserve all original types for All and search.
    const isDataset = item => item.catalogSection ? item.catalogSection === "datasets" :
      item.types.some(type => sourceTypes.has(type)) &&
      !item.types.some(type => ["ConceptualStructure", "Ontology", "ControlledVocabulary", "Taxonomy", "Thesaurus", "CodeList", "Schema"].includes(type));
    store.datasets = records.filter(isDataset);
    store.ontologies = records.filter(item => !isDataset(item));
    store.loadStatus.datasets = store.loadStatus.ontologies;
    store.loadStatus.all = [store.loadStatus.ontologies, store.loadStatus.software].includes("ready") ? "ready" : "error";

    const titles = new Map([...store.software, ...records].map(item => [itemQid(item), item.title]));
    const combined = new Map();
    for (const tab of ["ontologies", "datasets", "software"]) {
      for (const item of store[tab]) {
        const key = itemQid(item) || item;
        item._tab = tab;
        const score = scores?.[tab === "software" ? "Software" : "Resource"]?.[key];
        if (Number.isFinite(score)) item._activity = score;
        item._uses = (Array.isArray(item.uses) ? item.uses : [])
          .map(edge => titles.get(String(edge.id || "").split("/").pop())).filter(Boolean);
        const types = item.types.map(type => type.replace(/([a-z])([A-Z])/g, "$1 $2"));
        item._searchText += " " + [...types, ...item._uses].join(" ").toLowerCase();
        const existing = combined.get(key);
        if (existing) {
          combined.set(key, { ...existing, _also: item,
            _activity: (item._activity ?? -1) > (existing._activity ?? -1) ? item._activity : existing._activity,
            types: [...new Set([...existing.types, ...item.types])],
            _searchText: existing._searchText + " " + item._searchText });
        } else {
          combined.set(key, item);
        }
      }
    }
    store.all = [...combined.values()];
  }

  function render() {
    clearAllPresentations();
    updateTabUi();
    updateCategoryUi();
    updateSoftwareTypeUi();
    updateJobFreshnessUi();
    updateSortUi();

    const allItems = store[state.tab] || [];
    if (store.loadStatus[state.tab] === "error") {
      const message =
        ["datasets", "all"].includes(state.tab) ? "Catalog data unavailable. Please try again later." :
        state.tab === "ontologies"
          ? "Unable to load ontologies and vocabularies. The rest of the catalog remains available."
          : state.tab === "jobs"
          ? "Unable to load KG job postings. The rest of the catalog remains available."
          : "Unable to load software. The rest of the catalog remains available.";
      if (shouldRenderCards()) {
        renderCards([]);
      } else {
        renderTable([]);
      }
      dom.resultsMeta.textContent = message;
      if (dom.pagination) {
        dom.pagination.hidden = true;
      }
      return;
    }

    const matchingItems = getActiveItems();
    const pageInfo = paginateItems(matchingItems);
    if (shouldRenderCards()) {
      renderCards(pageInfo.items, pageInfo.start, matchingItems.length);
    } else {
      renderTable(pageInfo.items, pageInfo.start, matchingItems.length);
    }
    updateResultsMeta(pageInfo, matchingItems.length, allItems.length);
    updatePagination(pageInfo, matchingItems.length);
  }

  function setLoadingState() {
    dom.resultsMeta.textContent = "Loading catalog data...";
  }

  function syncSearchInput() {
    const activity = document.getElementById("recent-activity");
    if (activity) activity.hidden = catalogBrowsing || Boolean(state.q.trim());
    if (dom.searchInput) {
      dom.searchInput.value = state.q;
    }
  }

  function applyState(nextState, historyAction = "push") {
    if (unified && state.tab !== nextState.tab && ["all", "ontologies", "datasets"].includes(nextState.tab)) {
      configureResourceTypes(nextState.tab);
    }
    state = normalizeState(nextState);
    tabSorts.set(state.tab, { sort: state.sort, order: state.order, q: state.q.trim() });
    syncSearchInput();
    if (historyAction !== "none") {
      updateUrlFromState(historyAction);
    }
    render();
  }

  function toggleSort(sortKey) {
    const nextState = { ...state, page: 1 };
    const previousSort = state.sort;
    const previousOrder = state.order;
    if (nextState.sort === sortKey) {
      nextState.order = nextState.order === "asc" ? "desc" : "asc";
    } else {
      nextState.sort = sortKey;
      nextState.order = sortKey === "activityScore" ? "desc" : "asc";
    }
    const normalizedNextState = normalizeState(nextState);
    applyState(normalizedNextState);
    trackAnalyticsEvent("sort_change", {
      tab: normalizedNextState.tab,
      sort: normalizedNextState.sort,
      order: normalizedNextState.order,
      previousSort,
      previousOrder,
    });
  }

  function switchTab(nextTab) {
    if (!isValidTab(nextTab)) return;
    const destination = document.getElementById(TAB_IDS[nextTab])?.dataset.destination;
    if (destination) {
      const url = new URL(destination, window.location.href);
      if (state.q) url.searchParams.set("q", state.q);
      window.location.assign(url.href);
      return;
    }
    catalogBrowsing = true;
    syncSearchInput();
    if (nextTab === state.tab) return;
    const previousTab = state.tab;
    const remembered = tabSorts.get(nextTab);
    const sorting = remembered && remembered.q === state.q.trim()
      ? remembered
      : state.q.trim() ? { sort: "relevance", order: "desc" } : TAB_DEFAULT_SORT[nextTab];
    const nextState = { ...(unified ? DEFAULT_STATE : state), q: state.q, tab: nextTab, sort: sorting.sort, order: sorting.order, page: 1 };
    applyState(nextState);
    trackAnalyticsEvent("tab_switch", {
      fromTab: previousTab,
      toTab: nextTab,
    });
  }

  function moveTabFocus(currentTab, direction) {
    const currentIndex = TAB_ORDER.indexOf(currentTab);
    if (currentIndex === -1) {
      return;
    }
    const nextIndex = (currentIndex + direction + TAB_ORDER.length) % TAB_ORDER.length;
    const nextTab = TAB_ORDER[nextIndex];
    switchTab(nextTab);
    const targetButton = document.getElementById(TAB_IDS[nextTab]);
    if (targetButton) {
      targetButton.focus();
    }
  }

  function bindEvents() {
    if (scores) document.getElementById("activity-sort")?.addEventListener("click", () => toggleSort("activityScore"));
    for (const button of document.querySelectorAll("[data-mode]")) {
      button.addEventListener("click", () => {
        if (state.workplace !== button.dataset.mode) {
          applyState({ ...state, workplace: button.dataset.mode, page: 1 });
        }
      });
    }
    dom.tabs.forEach((tabButton) => {
      tabButton.addEventListener("click", () => {
        const nextTab = tabButton.dataset.tab;
        if (nextTab) {
          switchTab(nextTab);
        }
      });

      tabButton.addEventListener("keydown", (event) => {
        const currentTab = tabButton.dataset.tab;
        if (!currentTab) {
          return;
        }

        if (event.key === "ArrowRight") {
          event.preventDefault();
          moveTabFocus(currentTab, 1);
          return;
        }
        if (event.key === "ArrowLeft") {
          event.preventDefault();
          moveTabFocus(currentTab, -1);
          return;
        }
        if (event.key === "Home") {
          event.preventDefault();
          switchTab(TAB_ORDER[0]);
          const first = document.getElementById(TAB_IDS[TAB_ORDER[0]]);
          if (first) {
            first.focus();
          }
          return;
        }
        if (event.key === "End") {
          event.preventDefault();
          const lastTab = TAB_ORDER[TAB_ORDER.length - 1];
          switchTab(lastTab);
          const last = document.getElementById(TAB_IDS[lastTab]);
          if (last) {
            last.focus();
          }
        }
      });
    });

    dom.sortButtons.forEach((button) => {
      button.addEventListener("click", () => {
        const sortKey = button.dataset.sort;
        const panel = button.closest("[data-panel]");
        if (!sortKey || !panel) {
          return;
        }
        const panelTab = panel.getAttribute("data-panel");
        if (panelTab !== state.tab) {
          return;
        }
        if (!isSortAllowed(state.tab, sortKey)) {
          return;
        }
        toggleSort(sortKey);
      });
    });

    dom.categorySelect?.addEventListener("change", () => {
      const category = dom.categorySelect.value;
      if (!isValidCategoryId(category)) return;
      applyState({ ...state, category, page: 1 });
      trackAnalyticsEvent("category_filter", { tab: state.tab, category,
        categoryLabel: CATEGORY_ID_TO_LABEL.get(category) || "Unknown" });
    });
    dom.resourceTypeSelect?.addEventListener("change", () => {
      const resourceType = dom.resourceTypeSelect.value;
      if (!RESOURCE_TYPE_IDS.has(resourceType)) return;
      applyState({ ...state, resourceType, page: 1 });
      trackAnalyticsEvent("resource_type_filter", { tab: state.tab, resourceType });
    });
    dom.softwareTypeSelect?.addEventListener("change", () => {
      const softwareType = dom.softwareTypeSelect.value;
      if (!isValidSoftwareTypeId(softwareType)) return;
      applyState({ ...state, softwareType, page: 1 });
      trackAnalyticsEvent("software_type_filter", { tab: state.tab, softwareType,
        softwareTypeLabel: SOFTWARE_TYPE_ID_TO_LABEL.get(softwareType) || "Unknown" });
    });

    if (dom.includeUnconfirmedJobs) {
      dom.includeUnconfirmedJobs.addEventListener("change", (event) => {
        const includeUnconfirmed = Boolean(event.target.checked);
        if (includeUnconfirmed === state.includeUnconfirmed) {
          return;
        }
        applyState({ ...state, includeUnconfirmed, page: 1 });
        trackAnalyticsEvent("job_freshness_filter", { tab: state.tab, includeUnconfirmed });
      });
    }

    const searchForm = document.getElementById("catalog-search-form");
    if (searchForm) {
      searchForm.addEventListener("submit", (event) => {
        event.preventDefault();
        applyState(searchState(dom.searchInput.value));
        document.getElementById("catalog-results")?.scrollIntoView({ block: "start" });
      });
    }

    if (dom.searchInput) {
      const debounced = debounce((rawValue) => {
        applyState(searchState(rawValue));
        trackSearchQuery(rawValue);
      }, SEARCH_DEBOUNCE_MS);

      dom.searchInput.addEventListener("input", (event) => {
        const target = event.target;
        debounced(target.value);
      });
    }

    if (dom.previousPage) {
      dom.previousPage.addEventListener("click", () => {
        if (state.page > 1) {
          applyState({ ...state, page: state.page - 1 });
          trackAnalyticsEvent("pagination", { tab: state.tab, page: state.page });
        }
      });
    }

    if (dom.nextPage) {
      dom.nextPage.addEventListener("click", () => {
        const matchingCount = getActiveItems().length;
        const totalPages = Math.max(1, Math.ceil(matchingCount / PAGE_SIZE));
        if (state.page < totalPages) {
          applyState({ ...state, page: state.page + 1 });
          trackAnalyticsEvent("pagination", { tab: state.tab, page: state.page });
        }
      });
    }

    document.addEventListener("click", (event) => {
      const target = event.target;
      if (!(target instanceof Element)) {
        return;
      }

      const link = target.closest('a[data-track-outbound="true"]');
      if (!link) {
        return;
      }

      const href = link.getAttribute("href") || "";
      if (!/^https?:\/\//i.test(href)) {
        return;
      }

      const payload = {
        tab: link.dataset.tab || state.tab,
        linkType: link.dataset.linkType || "external",
        destinationHost: extractHost(href),
        resourceTitle: (link.dataset.resourceTitle || "").slice(0, 120),
      };
      if (link.dataset.qid) payload.qid = link.dataset.qid;
      trackAnalyticsEvent("outbound_link_click", payload);
    });

    // Result title clicks and data file downloads, including middle clicks.
    const trackLinkClick = (event) => {
      try {
        if (event.type === "auxclick" && event.button !== 1) return;
        const target = event.target;
        if (!(target instanceof Element)) return;
        const resultLink = target.closest('a[data-result-click="true"]');
        if (resultLink) {
          trackAnalyticsEvent("search_result_click", {
            tab: resultLink.dataset.tab,
            qid: resultLink.dataset.qid,
            resultRank: Number(resultLink.dataset.resultRank),
            resultsBucket: resultLink.dataset.resultsBucket,
          });
          return;
        }
        const download = downloadDetails(target.closest("a[href]"));
        if (download) trackAnalyticsEvent("download_click", download);
      } catch (error) {
        console.warn("Analytics event failed", error);
      }
    };
    document.addEventListener("click", trackLinkClick);
    document.addEventListener("auxclick", trackLinkClick);

    window.addEventListener("popstate", () => {
      catalogBrowsing = new URLSearchParams(window.location.search).has("tab") || window.location.hash === "#catalog-results";
      if (tagIndex) {
        tagSelections = globalThis.OKGTags.selections(new URLSearchParams(window.location.search));
        for (const dim of globalThis.OKGTags.dimensions) {
          const select = document.getElementById(`shared-${dim}`);
          if (select) for (const option of select.options) option.selected = tagSelections[dim].includes(option.value);
        }
      }
      applyState(parseStateFromUrl(), "none");
      clearRetiredCapabilityParameter();
    });

    const rebuildResponsivePresentation = () => render();
    if (typeof responsiveMedia.addEventListener === "function") {
      responsiveMedia.addEventListener("change", rebuildResponsivePresentation);
    } else if (typeof responsiveMedia.addListener === "function") {
      responsiveMedia.addListener(rebuildResponsivePresentation);
    }
  }

  // Rank by the supported date, never the time OKG fetched an event.
  // Coarse dates enter the window only once their full period has elapsed.
  function activityDateEnd(value) {
    if (typeof value !== "string" || !/^\d{4}(-\d{2})?(-\d{2})?$/.test(value)) return NaN;
    const parts = value.split("-").map(Number);
    const [year, month = 12, day] = parts;
    if (month < 1 || month > 12) return NaN;
    const end = day === undefined
      ? Date.UTC(year, month, 0)
      : Date.UTC(year, month - 1, day);
    if (day !== undefined && new Date(end).toISOString().slice(0, 10) !== value) return NaN;
    return end;
  }

  function selectRecentActivity(entries, now = new Date()) {
    const today = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
    const cutoff = today - 90 * 86400000;
    const seen = new Set();
    return entries.filter((entry) => {
      const date = activityDateEnd(entry.date);
      return entry.eligible === true && entry.title && entry.identity &&
        /^https?:\/\//.test(entry.url || "") && date >= cutoff && date <= today;
    }).sort((a, b) => activityDateEnd(b.date) - activityDateEnd(a.date) ||
      a.identity.localeCompare(b.identity) || a.type.localeCompare(b.type))
      .filter((entry) => {
        if (seen.has(entry.identity)) return false;
        seen.add(entry.identity);
        return true;
      }).slice(0, 5);
  }

  // Editorial selections are independent of catalog refreshes.
  let featured = { datasets: [], resources: [], software: [] };
  const FEATURED_BADGES = {
    popular: ["popular", "↗", "Popular"],
    metadata: ["metadata", "✎", "Metadata updated"],
    release: ["release", "✦", "New release"],
  };

  // Featured-card analytics. An impression is a card at least half visible for one
  // continuous second while the page is visible, sent once per card per page load.
  const FEATURED_VISIBLE_RATIO = 0.5;
  const FEATURED_DWELL_MS = 1000;
  const featuredImpressionsSent = new Set();
  const featuredTimers = new Map();
  const featuredInView = new Set();
  let featuredObserver = null;

  function featuredPayload(link) {
    return {
      qid: link.dataset.qid,
      kind: link.dataset.featuredKind,
      position: Number(link.dataset.featuredPosition),
      category: link.dataset.featuredCategory,
      badge: link.dataset.featuredBadge,
    };
  }

  function featuredKey(link) {
    return `${link.dataset.featuredKind}:${link.dataset.qid}`;
  }

  function pageIsVisible() {
    return document.visibilityState !== "hidden";
  }

  function stopFeaturedTimer(link) {
    if (!featuredTimers.has(link)) return;
    window.clearTimeout(featuredTimers.get(link));
    featuredTimers.delete(link);
  }

  function startFeaturedTimer(link) {
    if (featuredTimers.has(link) || featuredImpressionsSent.has(featuredKey(link))) return;
    featuredTimers.set(link, window.setTimeout(() => {
      featuredTimers.delete(link);
      featuredInView.delete(link);
      if (featuredObserver) featuredObserver.unobserve(link);
      if (featuredImpressionsSent.has(featuredKey(link))) return;
      featuredImpressionsSent.add(featuredKey(link));
      trackAnalyticsEvent("featured_impression", featuredPayload(link));
    }, FEATURED_DWELL_MS));
  }

  function getFeaturedObserver() {
    if (featuredObserver || typeof window.IntersectionObserver !== "function") return featuredObserver;
    try {
      featuredObserver = new window.IntersectionObserver((entries) => {
        for (const entry of entries) {
          const link = entry.target;
          if (entry.isIntersecting && entry.intersectionRatio >= FEATURED_VISIBLE_RATIO) {
            featuredInView.add(link);
            if (pageIsVisible()) startFeaturedTimer(link);
          } else {
            featuredInView.delete(link);
            stopFeaturedTimer(link);
          }
        }
      }, { threshold: FEATURED_VISIBLE_RATIO });
    } catch (_) {
      return null;
    }
    document.addEventListener("visibilitychange", () => {
      for (const link of featuredInView) {
        if (pageIsVisible()) startFeaturedTimer(link);
        else stopFeaturedTimer(link);
      }
    });
    return featuredObserver;
  }

  function forgetFeaturedCards(list) {
    for (const link of list.querySelectorAll("a[data-featured-kind]")) {
      stopFeaturedTimer(link);
      featuredInView.delete(link);
      if (featuredObserver) featuredObserver.unobserve(link);
    }
  }

  function trackFeaturedClick(event) {
    if (event.type === "auxclick" && event.button !== 1) return;
    trackAnalyticsEvent("featured_click", featuredPayload(event.currentTarget || event.target));
  }

  function renderFeaturedEntries(list, tab) {
    const software = tab === "software";
    const selections = tab === "datasets" ? featured.datasets : software ? featured.software : featured.resources;
    const records = new Map(store[tab].map((item) =>
      [(item.wikidataId || "").split("/").pop(), item]));
    forgetFeaturedCards(list);
    list.textContent = "";
    const observer = getFeaturedObserver();
    let position = 0;
    for (const selection of selections) {
      const qid = selection.qid;
      const item = records.get(qid);
      if (!item) continue;
      position += 1;
      const li = document.createElement("li");
      const link = document.createElement("a");
      link.href = getDetailPageUrl(item, tab) || `https://www.wikidata.org/wiki/${qid}`;
      link.className = "activity-item";
      link.dataset.qid = qid;
      link.dataset.featuredKind = tab === "datasets" ? "dataset" : software ? "software" : "resource";
      link.dataset.featuredPosition = String(position);
      link.dataset.featuredCategory = item.category || "none";
      link.dataset.featuredBadge = Object.hasOwn(FEATURED_BADGES, selection.badge) ? selection.badge : "none";
      link.addEventListener("click", trackFeaturedClick);
      link.addEventListener("auxclick", trackFeaturedClick);
      const title = document.createElement("span");
      title.className = "activity-title";
      title.textContent = item.title;
      link.appendChild(title);
      if (software) {
        const metadata = document.createElement("div");
        metadata.className = "activity-meta";
        if (item.latestVersion) {
          const version = document.createElement("p");
          version.className = "card-description";
          version.textContent = softwareVersionText(item);
          metadata.appendChild(version);
        }
        if (item.releaseDate && !Number.isNaN(activityDateEnd(item.releaseDate))) {
          const date = document.createElement("p");
          date.className = "card-description";
          date.appendChild(document.createTextNode("Released "));
          const time = document.createElement("time");
          time.setAttribute("datetime", item.releaseDate);
          time.textContent = formatDate(item.releaseDate);
          date.appendChild(time);
          metadata.appendChild(date);
        }
        link.appendChild(metadata);
      } else if (item.description) {
        const description = document.createElement("p");
        description.className = "card-description";
        description.textContent = item.description;
        link.appendChild(description);
      }
      const badge = tab !== "datasets" && FEATURED_BADGES[selection.badge];
      if (badge) {
        const signals = document.createElement("div");
        signals.className = "activity-signals";
        const label = document.createElement("span");
        label.className = `activity-signal activity-signal-${badge[0]}`;
        const symbol = document.createElement("span");
        symbol.setAttribute("aria-hidden", "true");
        symbol.textContent = badge[1];
        label.appendChild(symbol);
        label.appendChild(document.createTextNode(` ${badge[2]}`));
        signals.appendChild(label);
        link.appendChild(signals);
      }
      li.appendChild(link);
      list.appendChild(li);
      if (observer && !featuredImpressionsSent.has(featuredKey(link))) observer.observe(link);
    }
    if (!list.children.length) {
      const empty = document.createElement("li");
      empty.className = "card-description";
      empty.textContent = `Featured ${software ? "software" : "resources"} are temporarily unavailable.`;
      list.appendChild(empty);
    }
  }

  function renderRecentActivity(eventsResult) {
    const events = eventsResult.status === "fulfilled" && Array.isArray(eventsResult.value.payload?.events)
      ? eventsResult.value.payload.events : null;
    for (const tab of TAB_ORDER) {
      const list = document.getElementById(`new-${tab}`);
      if (!list) continue;
      if (tab === "ontologies" || tab === "software" || tab === "datasets") {
        renderFeaturedEntries(list, tab);
        continue;
      }
      const jobs = tab === "jobs";
      const kind = tab === "software" ? "software" : "resource";
      const available = store.loadStatus[tab] === "ready" && (jobs || tab === "software" || events !== null);
      const records = new Map(store[tab].map((item) => [(item.wikidataId || "").split("/").pop(), item]));
      // Software still has legacy version/date projections without ledger events.
      // Display those same catalog release dates without inventing history events.
      // Never override an explicit ineligible event or structured release evidence.
      const releaseEvents = [...(events || [])];
      if (tab === "software") {
        const recorded = new Set(releaseEvents.filter((event) => event.kind === "software" && event.type === "release")
          .map((event) => (event.wikidataId || "").split("/").pop()));
        for (const item of store.software) {
          const qid = (item.wikidataId || "").split("/").pop();
          if (!recorded.has(qid) && !item.latestRelease && item.latestVersion && item.releaseDate) {
            releaseEvents.push({ kind: "software", type: "release", eligible: true,
              identity: `software/${qid}`, wikidataId: item.wikidataId,
              date: item.releaseDate, release: { version: item.latestVersion } });
          }
        }
      }
      const candidates = jobs ? store.jobs.map((job) => ({
        identity: job.canonicalUrl || job.id,
        title: job.title,
        url: job.canonicalUrl,
        date: job.datePosted,
        type: "job",
        eligible: job.classification === "qualified" && job.active !== false && !job.unconfirmed,
        context: [job.hiringOrganization, job.location].filter(Boolean).join(" · "),
      })) : releaseEvents.filter((event) => event.kind === kind &&
        event.type === "release" && records.has((event.wikidataId || "").split("/").pop()))
        .map((event) => {
          const item = records.get((event.wikidataId || "").split("/").pop());
          const qid = (item.wikidataId || "").split("/").pop();
          return { ...event, title: item.title,
            url: /^Q\d+$/.test(qid) ? `https://www.wikidata.org/wiki/${qid}` : "",
            detailUrl: getDetailPageUrl(item, tab),
            context: event.release?.version || item.latestVersion || "",
          };
        });
      const selected = selectRecentActivity(candidates);
      list.textContent = "";
      for (const entry of selected) {
        const li = document.createElement("li");
        const link = document.createElement("a");
        link.href = entry.detailUrl || entry.url;
        link.textContent = entry.title;
        link.className = "activity-item";
        link.title = entry.title;
        const title = document.createElement("span");
        title.className = "activity-title";
        title.textContent = entry.title;
        link.textContent = "";
        link.appendChild(title);
        li.appendChild(link);
        const metadata = document.createElement("div");
        metadata.className = "activity-meta";
        link.appendChild(metadata);
        if (entry.context) {
          const context = document.createElement("p");
          context.className = "card-description";
          context.textContent = entry.context;
          metadata.appendChild(context);
        }
        const date = document.createElement("p");
        date.className = "card-description";
        const label = entry.type === "job" ? "Posted" : "Released";
        date.appendChild(document.createTextNode(`${label} `));
        const time = document.createElement("time");
        time.setAttribute("datetime", entry.date);
        time.textContent = formatDate(entry.date);
        date.appendChild(time);
        metadata.appendChild(date);
        list.appendChild(li);
      }
      if (!selected.length) {
        const empty = document.createElement("li");
        empty.className = "card-description";
        empty.textContent = available ? "No recent activity in the past 90 days." : "Recent activity is temporarily unavailable.";
        list.appendChild(empty);
      }
    }
  }

  function setJobs(jobsResult) {
    // jobs.json is a bare array of records (all classifications), not the
    // {items, generatedAt} shape ontologies/software use, so it needs its
    // own handling rather than joining the generic per-tab loop above.
    if (jobsResult.status === "fulfilled" && Array.isArray(jobsResult.value.payload)) {
      store.jobs = jobsResult.value.payload
        .filter((record) => !isTemporarilyHiddenJob(record))
        .filter((record) => record.active !== false && (!record.validThrough || record.validThrough.slice(0, 10) >= new Date().toISOString().slice(0, 10)) && (record.classification === "qualified" || record.classification === "review"))
        .map(normalizeJobItem);
      store.loadStatus.jobs = "ready";
    } else {
      store.jobs = [];
      store.loadStatus.jobs = "error";
      console.warn("jobs catalog unavailable", jobsResult.reason || "Invalid payload");
    }
  }

  async function init() {
    setLoadingState();
    if (jobsBoard) {
      const [jobsResult] = await Promise.allSettled([
        fetchJsonWithFallback(["/data/jobs/jobs.json"], { cache: "no-cache" }),
      ]);
      setJobs(jobsResult);
      bindEvents();
      applyState(state, "none");
      return;
    }

    const [ontologyResult, softwareResult, vocabularyResult, qidResult, manifestResult, jobsResult, eventsResult, featuredResult] =
      await Promise.allSettled([
        fetchJsonWithFallback(DATA_PATHS.ontologies),
        fetchJsonWithFallback(DATA_PATHS.software),
        fetchJsonWithFallback(DATA_PATHS.controlledVocabularies),
        fetchJsonWithFallback(DATA_PATHS.pageQids),
        fetchJsonWithFallback(DATA_PATHS.manifest),
        // Jobs refresh independently of the catalog generation. Revalidate
        // its ETag on every page load so a previously cached snapshot cannot
        // survive a successful jobs publication.
        unified ? null : fetchJsonWithFallback(DATA_PATHS.jobs, { cache: "no-cache" }),
        unified ? { payload: null } : fetchJsonWithFallback(DATA_PATHS.events),
        fetchJsonWithFallback(["./featured.json"], { cache: "no-cache" }),
      ]);

    if (featuredResult.status === "fulfilled") {
      const config = featuredResult.value.payload;
      for (const kind of ["resources", "software", "datasets"]) {
        featured[kind] = Array.isArray(config?.[kind])
          ? config[kind].filter(entry => /^Q[1-9][0-9]*$/.test(entry?.qid)).slice(0, 5) : [];
      }
    }

    if (vocabularyResult.status === "fulfilled") {
      configureControlledVocabularies(vocabularyResult.value.payload);
      setFilterAvailability(true);
    } else {
      configureControlledVocabularies({ categories: [], softwareTypes: [] });
      setFilterAvailability(false);
      console.warn("Controlled vocabularies unavailable", vocabularyResult.reason);
    }

    for (const [tabName, result] of [
      ["ontologies", ontologyResult],
      ["software", softwareResult],
    ]) {
      if (result.status === "fulfilled" && Array.isArray(result.value.payload?.items)) {
        store[tabName] = result.value.payload.items.map(normalizeItem);
        store.loadStatus[tabName] = "ready";
      } else {
        store[tabName] = [];
        store.loadStatus[tabName] = "error";
        console.warn(`${tabName} catalog unavailable`, result.reason || "Invalid payload");
      }
    }

    if (unified) splitCatalog();
    configureResourceTypes(unified && state.tab !== "software" ? state.tab : "ontologies");

    const pathSource =
      ontologyResult.status === "fulfilled"
        ? ontologyResult.value.path
        : softwareResult.status === "fulfilled"
        ? softwareResult.value.path
        : null;
    if (pathSource) {
      updateTtlLinksFromJsonPath(pathSource);
    }

    if (qidResult.status === "fulfilled") {
      const slugs = qidResult.value.payload;
      homepageHealth = slugs?.homepageHealth || {};
      historicalResources = slugs?.historicalResources || {};
      store.pageSlugs.resource = slugs?.resource || {};
      store.pageSlugs.software = slugs?.software || {};
    } else {
      console.warn("Detail-page registry unavailable", qidResult.reason);
    }

    if (manifestResult.status === "fulfilled") {
      setFreshnessMetadata(manifestResult.value.payload);
    } else {
      setFreshnessMetadata(null);
      console.warn("Catalog freshness metadata unavailable", manifestResult.reason);
    }

    if (!unified) setJobs(jobsResult);
    renderRecentActivity(eventsResult);

    if (globalThis.OKGTags) {
      try {
        const result = await fetchJsonWithFallback(["./data/tag-vocabularies.json", "../data/tag-vocabularies.json"]);
        tagIndex = globalThis.OKGTags.termIndex(result.payload);
        tagSelections = globalThis.OKGTags.selections(new URLSearchParams(window.location.search));
      } catch (error) { console.warn("Shared tag filters unavailable", error); }
    }
    state = normalizeState(parseStateFromUrl());
    bindEvents();
    // Render without rewriting the arrival URL: Umami counts history changes
    // as pageviews. User interactions still update the URL normally.
    applyState(state, "none");
    clearRetiredCapabilityParameter();
  }

  init();
})();

// Homepage theme and entry are separate from catalog filtering and ranking.
(() => {
  const button = document.querySelector('.theme-toggle');
  if (!button) return;
  function showTheme() {
    const light = document.documentElement.dataset.theme === 'light';
    button.textContent = light ? 'Dark mode' : 'Light mode';
    button.setAttribute('aria-pressed', String(light));
  }
  button.addEventListener('click', () => {
    const theme = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem('okg-theme', theme); } catch (_) { /* Session-only theme. */ }
    showTheme();
    window.dispatchEvent(new Event('okg-theme-change'));
  });
  showTheme();
  const catalog = document.getElementById('catalog');
  const observer = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting)) {
      try { localStorage.setItem('okg-catalog-visited', 'true'); } catch (_) { /* Optional preference. */ }
      observer.disconnect();
    }
  });
  observer.observe(catalog.querySelector('.site-header'));
})();

(() => {
// Deterministic illustrative network, not a representation of catalog records.
const canvas=document.getElementById('network');
if (!canvas) return;
const ctx=canvas.getContext('2d');
if (!ctx) return;
let seed=47;const rand=()=>{seed=(Math.imul(1664525,seed)+1013904223)>>>0;return seed/4294967296};const normal=()=>Math.sqrt(-2*Math.log(Math.max(rand(),.0001)))*Math.cos(2*Math.PI*rand());const unit=v=>{const m=Math.hypot(...v);return v.map(x=>x/m)};
const centers=Array.from({length:17},()=>unit([normal(),normal(),normal()]));const nodes=Array.from({length:1600},(_,i)=>{const c=centers[i%17],spread=i<850?.085:.42;return {p:i<1000?unit(c.map(x=>x+normal()*spread)):unit([normal(),normal(),normal()]),size:i%37===0?2.8:.5+rand()*1.25,green:i%17<6}});
const edges=[];for(let i=0;i<nodes.length;i++){let added=0;for(let j=i+1;j<nodes.length;j++){const d=Math.hypot(...nodes[i].p.map((x,k)=>x-nodes[j].p[k]));if((d<.13&&rand()<.33)||(d<.9&&rand()<.002)){edges.push([i,j]);if(++added>7)break}}}
let rotation=.52;
function draw(){const light=document.documentElement.dataset.theme==='light';const box=canvas.getBoundingClientRect(),dpr=Math.min(devicePixelRatio||1,2);const pixels=Math.round(box.width*dpr);if(canvas.width!==pixels||canvas.height!==pixels){canvas.width=pixels;canvas.height=pixels}ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,box.width,box.height);const w=box.width,r=w*.455,angle=rotation,tilt=-.15;const pts=nodes.map(n=>{let [x,y,z]=n.p;const X=x*Math.cos(angle)+z*Math.sin(angle),Z=z*Math.cos(angle)-x*Math.sin(angle);return {x:w/2+(X*Math.cos(tilt)-y*Math.sin(tilt))*r,y:w/2+(X*Math.sin(tilt)+y*Math.cos(tilt))*r,z:Z,n}});
for(const [a,b] of edges){const p=pts[a],q=pts[b],front=(p.z+q.z)/2;ctx.strokeStyle=`rgba(${light?'62,82,66':'211,207,180'},${.04+(front+1)*.085})`;ctx.lineWidth=.45;ctx.beginPath();ctx.moveTo(p.x,p.y);ctx.lineTo(q.x,q.y);ctx.stroke()}
pts.sort((a,b)=>a.z-b.z).forEach(p=>{ctx.globalAlpha=.27+(p.z+1)*.34;ctx.fillStyle=light?(p.n.green?'#547353':'#394b40'):(p.n.green?'#a5b3a0':'#e1dac0');ctx.beginPath();ctx.arc(p.x,p.y,p.n.size*(.65+(p.z+1)*.23),0,Math.PI*2);ctx.fill()});ctx.globalAlpha=1}
window.addEventListener('okg-theme-change',draw);
new ResizeObserver(draw).observe(canvas.parentElement);draw();
const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
let animationId=0,lastTick=0,globeVisible=true;
function animate(now){animationId=0;if(lastTick)rotation+=Math.min(now-lastTick,100)*Math.PI*2/90000;lastTick=now;draw();animationId=requestAnimationFrame(animate)}
function updateAnimation(){cancelAnimationFrame(animationId);animationId=0;lastTick=0;if(!reducedMotion.matches&&!document.hidden&&globeVisible)animationId=requestAnimationFrame(animate)}
new IntersectionObserver(entries=>{globeVisible=entries[0].isIntersecting;updateAnimation()}).observe(canvas);
reducedMotion.addEventListener('change',updateAnimation);
document.addEventListener('visibilitychange',updateAnimation);
updateAnimation();

})();

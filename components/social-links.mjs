import routes from "../engine/social_routes.json" with { type: "json" };

// Fixed platform routes. These strings are anchors only and are never fetched by PublicScope.
const platforms = [
  ["Instagram", "https://www.instagram.com/", "https://www.instagram.com/explore/search/keyword/", "q"],
  ["TikTok", "https://www.tiktok.com/@", "https://www.tiktok.com/search/user", "q"],
  ["X", "https://x.com/", "https://x.com/search", "q", "f", "user"],
  ["LinkedIn", "https://www.linkedin.com/in/", "https://www.linkedin.com/search/results/people/", "keywords"],
  ["Facebook", "https://www.facebook.com/", "https://www.facebook.com/search/people/", "q"],
  ["YouTube", "https://www.youtube.com/@", "https://www.youtube.com/results", "search_query", "sp", "EgIQAg=="],
  ["Reddit", "https://www.reddit.com/user/", "https://www.reddit.com/search/", "q", "type", "user"],
];

function nativeSearch(route, terms, override) {
  if (!terms) return "";
  const [, , endpoint, parameter, filter, value] = route;
  const url = new URL(endpoint);
  url.searchParams.set(parameter, terms);
  const [key, setting] = override || [filter, value];
  if (key) url.searchParams.set(key, setting);
  return url.href;
}

export function socialLinks(handle, name, city, state = "", topic = "") {
  const publicHandle = handle.trim().replace(/^@/, "");
  const safeHandle = /^[a-z\d][a-z\d._-]{0,38}$/i.test(publicHandle) ? publicHandle : "";
  const subject = literal(name);
  const locality = literal(city) || literal(state);
  const nameTerms = subject ? [subject, locality].filter(Boolean).join(" ") : "";
  const topicTerms = [nameTerms || (safeHandle && `@${safeHandle}`), literal(topic)].filter(Boolean).join(" ");
  return platforms.map(route => {
    const [platform, profilePrefix] = route;
    return {
      platform,
      profile: safeHandle ? profilePrefix + encodeURIComponent(safeHandle) : "",
      byHandle: safeHandle ? nativeSearch(route, "@" + safeHandle) : "",
      byName: nativeSearch(route, platform === "TikTok" ? subject : nameTerms),
      topic: platform === "YouTube" ? nativeSearch(route, topicTerms, []) :
        platform === "Reddit" ? nativeSearch(route, topicTerms, ["type", "link"]) : "",
    };
  });
}

const newsRoutes = [
  ["WUSF", "https://www.wusf.org/search", "q"], ["WLRN", "https://www.wlrn.org/search", "q"],
  ["Sun Sentinel", "https://www.sun-sentinel.com/", "s"], ["Palm Beach Post", "https://www.palmbeachpost.com/search/", "q"],
  ["Miami Herald", "https://www.miamiherald.com/search/", "q"], ["Tampa Bay Times", "https://www.tampabay.com/search/", "q"],
];

function queryLink(endpoint, parameter, terms) {
  const url = new URL(endpoint);
  url.searchParams.set(parameter, terms);
  return url.href;
}

export function publicPhoneDigits(value) {
  const text = String(value || "").trim();
  return /^(?:\+?1[ .-]?)?(?:[2-9][0-9]{2}|\([2-9][0-9]{2}\))[ .-]?[2-9][0-9]{2}[ .-]?[0-9]{4}$/.test(text)
    ? text.replace(/\D/g, "").slice(-10) : "";
}

export function officialProfessionLinks(name, city) {
  const parts = literal(name).split(" ").filter(Boolean);
  const locality = literal(city);
  const bar = new URL("https://www.floridabar.org/directories/find-mbr/");
  if (parts.length > 1) bar.searchParams.set("fName", parts[0]);
  if (parts.length) bar.searchParams.set("lName", parts.at(-1));
  if (locality) bar.searchParams.set("cName", locality);
  return [
    ["Florida Bar Member Lookup", bar.href],
    ["Florida DOH Practitioner Lookup", "https://mqa-internet.doh.state.fl.us/MQASearchServices/HealthCareProviders"],
    ["Florida DFS Licensee Search", "https://licenseesearch.fldfs.com/"],
    ["Florida OFR Verify a License", "https://flofr.gov/divisions-offices/division-of-consumer-finance/frequently-asked-questions"],
    ["Florida Educator Certification", "https://flcertify.fldoe.org/datamart/"],
    ["Florida DBPR License Search", "https://www.myfloridalicense.com/portalsearches/VerifyLicensee/"],
    ["Florida County Property Rolls", "https://www.floridarevenue.com/property/Pages/DataPortal_RequestAssessmentRollGISData.aspx"],
  ];
}

export function officialPortalLinks(evaluations) {
  const urls = new Map();
  for (const row of evaluations) {
    if (row.portal_in_batch && row.lookup_url && !urls.has(row.lookup_url)) {
      urls.set(row.lookup_url, { provider: row.provider, url: row.lookup_url });
    }
  }
  return [...urls.values()];
}

export function socialShortcuts(name, handle, city) {
  return socialLinks(handle, name, city).flatMap(row => {
    const url = row.byName || row.byHandle;
    if (!url) return [];
    const params = new URL(url).searchParams;
    return [{ label: row.platform, terms: params.get("q") || params.get("keywords") || params.get("search_query"), url }];
  });
}

export function indexShortcuts(name, city, county = "") {
  const subject = literal(name) || literal(city || county);
  const locality = literal(city || county);
  if (!subject) return [];
  const parts = locality && locality.toLowerCase() !== subject.toLowerCase() ? [subject, locality] : [subject];
  const plain = parts.join(" ");
  const quoted = parts.map(part => `"${part}"`).join(" ");
  const google = "https://www.google.com/search";
  const sunbiz = "https://search.sunbiz.org/Inquiry/CorporationSearch/SearchResults?inquiryType=EntityName";
  const palmBeach = county.toLowerCase() === "palm beach";
  const clerk = palmBeach ? "https://www.mypalmbeachclerk.com/records/search-records" : "https://www.flclerks.com/page/PublicRecords";
  return [
    { label: "Google Search", terms: plain, url: queryLink(google, "q", plain) },
    { label: "Exact phrase", terms: quoted, url: queryLink(google, "q", quoted) },
    ...newsRoutes.map(([label, endpoint, param]) => ({ label, terms: plain, url: queryLink(endpoint, param, plain) })),
    { label: "Sunbiz business search", terms: subject, url: queryLink(sunbiz, "searchTerm", subject) },
    { label: "County recorded documents", terms: "", url: clerk },
    ...officialProfessionLinks(name, city).map(([label, url]) => ({ label, terms: "", url })),
    ...(palmBeach ? [{ label: "Palm Beach Property Appraiser", terms: "", url: "https://pbcpao.gov/PropertySearch" }] : []),
    ...socialShortcuts(subject.startsWith("@") ? "" : subject, subject.startsWith("@") ? subject : "", locality),
    ...[["Threads", "https://www.threads.net/search"], ["Bluesky", "https://bsky.app/search"]].map(([label, endpoint]) =>
      ({ label, terms: plain, url: queryLink(endpoint, "q", plain) })),
  ];
}

export function publicTags(city, handle, keyword) {
  const tags = [city, handle, keyword].map(value => literal(value).normalize("NFKC").toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}_]/gu, "").slice(0, 60)).filter(Boolean);
  return [...new Set(tags)].map(tag => {
    const path = encodeURIComponent(tag);
    return { tag, links: [
      ["TikTok", `https://www.tiktok.com/tag/${path}`],
      ["Instagram", `https://www.instagram.com/explore/tags/${path}/`],
      ["YouTube", `https://www.youtube.com/hashtag/${path}`],
      ["X", `https://x.com/search?q=%23${path}&src=typed_query`],
      ["Threads", `https://www.threads.net/search?q=%23${path}`],
      ["Bluesky", `https://bsky.app/search?q=%23${path}`],
    ] };
  });
}

const reserved = new Set(routes.reserved);
const profileRoutes = routes.profiles.map(([platform, host, prefix, grammar, casing, extra]) => ({
  platform, host, prefix, grammar: new RegExp(`^(?:${grammar})$`), casing,
  extra: extra ? new RegExp(`^${extra}$`) : null,
}));
export const socialPlatforms = [...profileRoutes.map(row => row.platform), ...routes.hubs.map(row => row[0])];
const strictUrl = /^https:\/\/[a-z0-9.-]+\/[A-Za-z0-9@._/-]*$/;

function validSlug(platform, handle) {
  return platform.grammar.test(handle) && !reserved.has(handle.toLowerCase()) &&
    (platform.platform !== "GitHub" || handle.length <= 39);
}

export function profileCandidate(value) {
  if (!strictUrl.test(value)) return null;
  const url = new URL(value);
  const route = profileRoutes.find(row => row.host === url.hostname);
  if (!route || /(?:^|\/)\.{1,2}(?:\/|$)/.test(value)) return null;
  const path = url.pathname.replace(/\/$/, "");
  const slug = path.startsWith(route.prefix) && path.slice(route.prefix.length);
  const alternate = route.extra?.exec(path)?.[1];
  if (!(slug && validSlug(route, slug) || alternate)) return null;
  const key = alternate || (route.casing === "exact" ? slug : slug.toLowerCase());
  return { platform: route.platform, key: `${route.platform}:${key}`, url: value };
}

export function hubTargets(hub, pasted) {
  const entries = pasted.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  const url = strictUrl.test(hub) ? new URL(hub) : null;
  const known = url && (/^(?:linktr\.ee|beacons\.ai)$/.test(url.hostname) &&
    /^\/[A-Za-z0-9_-]{1,80}\/?$/.test(url.pathname) && !reserved.has(url.pathname.split("/")[1].toLowerCase()) ||
    /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.carrd\.co$/.test(url.hostname) && url.pathname === "/");
  if (!known) return { items: [], rejected: entries.length, error: "Use an approved Linktree, Beacons or Carrd page." };
  const unique = new Map();
  let rejected = 0;
  for (const text of entries.slice(0, 25)) {
    const item = profileCandidate(text);
    if (!item) rejected += 1;
    else if (!unique.has(item.key)) unique.set(item.key, item);
  }
  return { items: [...unique.values()], rejected, overflow: Math.max(0, entries.length - 25) };
}

function literal(value) {
  const text = String(value || "").normalize("NFKC");
  if (/\b(?:\d{1,6}\s+[^\d\n]{1,55}\b(?:street|st|avenue|ave|road|rd|lane|ln|drive|dr|way|boulevard|blvd)|P\.?\s*O\.?\s+BOX)\b/i.test(text)) return "";
  return text.replace(/\b(?:site|before|after|inurl|filetype):\S*/gi, " ")
    .replace(/[^@\p{L}\p{M}\p{N} .,'’&-]/gu, " ").trim().replace(/\s+/g, " ").slice(0, 100);
}

export function handleVariants({ name, handle, city, areaCode, year }, platform) {
  const route = profileRoutes.find(row => row.platform === platform);
  const given = literal(name).normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase()
    .split(/\s+/).map(part => part.replace(/[^a-z]/g, "")).filter(Boolean);
  const first = given[0], last = given.at(-1);
  const bases = first && given.length > 1 ? [first + last, first + "." + last, first + "_" + last,
    first[0] + last, last + first, given.join("")] : [];
  const explicit = String(handle || "").trim().replace(/^@/, "");
  const suffixes = [literal(city).toLowerCase().replace(/[^a-z]/g, "").slice(0, 12),
    /^[2-9][0-9]{2}$/.test(areaCode) ? areaCode : ""].filter(Boolean);
  const localYear = /^(19|20)[0-9]{2}$/.test(year) ? [...new Set(bases)].map(base => base + year) : [];
  if (!route) return { outbound: [], localYear: [] };
  const generated = platform === "Gravatar" ? [] : [...bases, ...suffixes.flatMap(suffix => bases.map(base => base + suffix))];
  const candidates = [explicit, ...generated].filter(value => validSlug(route, value) && !/(?:19|20)[0-9]{2}$/.test(value));
  const unique = new Map();
  for (const candidate of candidates) {
    const key = route.casing === "exact" ? candidate : candidate.toLowerCase();
    if (!unique.has(key)) unique.set(key, candidate);
  }
  return { outbound: [...unique.values()].slice(0, 24), localYear: localYear.filter(slug => validSlug(route, slug)) };
}

export function discoveryVectors(context, platform) {
  const route = profileRoutes.find(row => row.platform === platform);
  const variants = handleVariants(context, platform).outbound;
  const cleanHandle = literal(context.handle).replace(/^@/, "");
  const exactHandle = !/(?:19|20)[0-9]{2}$/.test(cleanHandle) ? cleanHandle : "";
  const name = literal(context.name).replace(/(?:^|\s)(?:19|20)[0-9]{2}(?=\s|$)/g, "").trim() ||
    (exactHandle ? "@" + exactHandle : "");
  const subject = name;
  const native = platforms.find(row => row[0] === platform);
  const link = (label, qualifier, suffix = "", news = false) => {
    if (!subject || !qualifier && !suffix && !news && label !== "Public social index") return { label, url: "" };
    const terms = literal(qualifier);
    if (qualifier && !terms) return { label, url: "" };
    const query = [subject, terms, suffix].filter(Boolean).join(" ");
    if (news) return { label, url: queryLink(newsRoutes[0][1], "q", query) };
    if (native && !suffix) return { label, url: nativeSearch(native, query) };
    if (platform === "Threads") return { label, url: queryLink("https://www.threads.net/search", "q", query) };
    if (platform === "Bluesky") return { label, url: queryLink("https://bsky.app/search", "q", query) };
    return { label, url: queryLink("https://www.google.com/search", "q", query) };
  };
  const from = /^\d{4}-\d{2}-\d{2}$/.test(context.from || "") ? context.from : "";
  const to = /^\d{4}-\d{2}-\d{2}$/.test(context.to || "") ? context.to : "";
  const temporal = from && to && from < to ? `after:${from} before:${to}` : "";
  return {
    vectors: [link("City", context.city), link("Neighborhood", context.neighborhood),
      link("ZIP", /^\d{5}$/.test(context.zip) ? context.zip : ""), link("County", context.county),
      link("Employer, LLC or license", context.keyword), link("Florida news", "", "", true),
      link("Public social index", ""), link("Date window", "", temporal)],
    direct: route ? variants.map(handle => ({ handle, url: `https://${route.host}${route.prefix}${handle}` })) : [],
  };
}

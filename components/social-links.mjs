import routes from "../engine/social_routes.json" with { type: "json" };

// Fixed platform routes. These strings are anchors only and are never fetched by PublicScope.
const platforms = [
  ["Instagram", "https://www.instagram.com/", "https://www.instagram.com/explore/search/keyword/", "q"],
  ["TikTok", "https://www.tiktok.com/@", "https://www.tiktok.com/search", "q"],
  ["X", "https://x.com/", "https://x.com/search", "q"],
  ["LinkedIn", "https://www.linkedin.com/in/", "https://www.linkedin.com/search/results/people/", "keywords"],
  ["Facebook", "https://www.facebook.com/", "https://www.facebook.com/search/people/", "q"],
  ["YouTube", "https://www.youtube.com/@", "https://www.youtube.com/results", "search_query"],
  ["Reddit", "https://www.reddit.com/user/", "https://www.reddit.com/search/", "q"],
];

export function socialLinks(handle, name, city, state) {
  const publicHandle = handle.trim().replace(/^@/, "");
  const safeHandle = /^[a-z\d][a-z\d._-]{0,38}$/i.test(publicHandle) ? publicHandle : "";
  const nameTerms = name.trim() ? [name.trim(), city.trim(), state.trim()].filter(Boolean).join(" ") : "";
  return platforms.map(([platform, profilePrefix, searchEndpoint, parameter]) => {
    const search = terms => {
      if (!terms) return "";
      const url = new URL(searchEndpoint);
      url.searchParams.set(parameter, terms);
      if (platform === "Reddit") url.searchParams.set("type", "users");
      return url.href;
    };
    return {
      platform,
      profile: safeHandle ? profilePrefix + encodeURIComponent(safeHandle) : "",
      byHandle: safeHandle ? search("@" + safeHandle) : "",
      byName: search(nameTerms),
    };
  });
}

const indexSites = [
  ["LinkedIn", "linkedin.com"], ["Instagram", "instagram.com"], ["X", "x.com"],
  ["Facebook", "facebook.com"], ["YouTube", "youtube.com"],
  ["TikTok", "tiktok.com"], ["Reddit", "reddit.com"],
];

export function socialShortcuts(name, handle, city) {
  return indexShortcuts(name || (handle ? "@" + handle.replace(/^@/, "") : ""), city)
    .filter(link => indexSites.some(([platform]) => link.label === platform));
}

export function indexShortcuts(name, city, county = "") {
  const phrase = value => value.normalize("NFKC").replace(/\b(?:site|inurl|intitle|filetype|related|cache):\S*/gi, " ")
    .replace(/[^\p{L}\p{M}\p{N} .,'’&/-]/gu, " ")
    .trim().split(/\s+/).filter(Boolean).join(" ");
  const subject = (/^@[a-z\d][a-z\d._-]{0,38}$/i.test(name) ? name : phrase(name)) || phrase(city || county);
  const locality = phrase(city || county);
  if (!subject) return [];
  const quoted = locality && locality.toLowerCase() !== subject.toLowerCase() ? `"${subject}" "${locality}"` : `"${subject}"`;
  return [["Local news", "site:wusf.org"], ["South Florida local news", "site:wlrn.org"],
    ["Sunbiz business search", "site:search.sunbiz.org"], ["County clerk directory", "site:flclerks.com"],
    ["County recorded documents", `site:${county.toLowerCase() === "palm beach" ? "mypalmbeachclerk.com" :
      locality.toLowerCase().includes("miami") ? "miamidadeclerk.gov" :
      county.toLowerCase() === "broward" || locality.toLowerCase().includes("fort lauderdale") ? "browardclerk.org" :
      "myfloridacounty.com"}`],
    ...indexSites.map(([label, domain]) => [label, `site:${domain}`])].map(([label, filter]) => {
    const terms = `${quoted} ${filter}`;
    const url = new URL("https://duckduckgo.com/");
    url.searchParams.set("q", terms);
    return { label, terms, url: url.href };
  });
}

const reserved = new Set(routes.reserved);
const profileRoutes = routes.profiles.map(([platform, host, prefix, grammar, casing, extra]) => ({
  platform, host, prefix, grammar: new RegExp(`^(?:${grammar})$`), casing,
  extra: extra ? new RegExp(`^${extra}$`) : null,
}));
export const socialPlatforms = [...profileRoutes.map(row => row.platform), ...routes.hubs.map(row => row[0])];
const localNews = ["sun-sentinel.com", "palmbeachpost.com", "miamiherald.com", "tampabay.com", "orlandosentinel.com"];
const filteredSites = { LinkedIn: "linkedin.com/in", Instagram: "instagram.com", TikTok: "tiktok.com",
  X: "x.com", Facebook: "facebook.com", YouTube: "youtube.com/@", Reddit: "reddit.com/user" };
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
  const hub = routes.hubs.find(row => row[0] === platform);
  const variants = handleVariants(context, platform).outbound;
  const cleanHandle = literal(context.handle).replace(/^@/, "");
  const exactHandle = !/(?:19|20)[0-9]{2}$/.test(cleanHandle) ? cleanHandle : "";
  const name = literal(context.name).replace(/(?:^|\s)(?:19|20)[0-9]{2}(?=\s|$)/g, "").trim() ||
    (exactHandle ? "@" + exactHandle : "");
  const site = filteredSites[platform] || route?.host || hub?.[1];
  const subject = name ? `"${name}"` : "";
  const link = (label, qualifier, filter = "") => {
    if (!subject || !qualifier && !filter) return { label, url: "" };
    const terms = literal(qualifier);
    if (qualifier && !terms) return { label, url: "" };
    const query = [subject, terms ? `"${terms}"` : "", filter].filter(Boolean).join(" ");
    const url = new URL("https://www.google.com/search");
    url.searchParams.set("q", query);
    return { label, url: url.href };
  };
  const scope = site ? "site:" + site : "";
  const news = localNews.includes(context.newsSite) ? context.newsSite : localNews[0];
  const from = /^\d{4}-\d{2}-\d{2}$/.test(context.from || "") ? context.from : "";
  const to = /^\d{4}-\d{2}-\d{2}$/.test(context.to || "") ? context.to : "";
  const temporal = from && to && from < to ? `after:${from} before:${to}` : "";
  return {
    vectors: [link("City", context.city, context.city ? scope : ""),
      link("Neighborhood", context.neighborhood, context.neighborhood ? scope : ""),
      link("ZIP", /^\d{5}$/.test(context.zip) ? context.zip : "", /^\d{5}$/.test(context.zip) ? scope : ""),
      link("County", context.county, context.county ? scope : ""),
      link("Employer, LLC or license", context.keyword, context.keyword ? scope : ""),
      link("Florida news", "", "site:" + news),
      link("Public social index", "", scope),
      link("Date window", "", temporal ? [scope, temporal].filter(Boolean).join(" ") : "")],
    direct: route ? variants.map(handle => ({ handle, url: `https://${route.host}${route.prefix}${handle}` })) : [],
  };
}

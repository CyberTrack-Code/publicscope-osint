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

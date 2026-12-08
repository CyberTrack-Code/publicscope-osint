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

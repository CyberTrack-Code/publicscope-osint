const acronyms = new Set([
  "FL", "LLC", "INC", "LLP", "PLLC", "DBPR", "ZIP", "CMS", "NPI", "FIPS", "SEC", "DBA", "ORCID", "GIS",
]);

export function titleCaseQuery(value) {
  return value.replace(/@[\p{L}\p{N}_.-]+|[\p{L}\p{M}\p{N}]+/gu, word => {
    if (word.startsWith("@")) return word.toLowerCase();
    const upper = word.toUpperCase();
    if (acronyms.has(upper)) return upper;
    const [first, ...rest] = word;
    return first.toUpperCase() + rest.join("");
  });
}

export function formatQueryField(field, value) {
  if (field === "state" || field === "middle") return value.toUpperCase();
  if (field === "handle") return value.toLowerCase();
  return ["query", "first_name", "last_name", "full_name", "city", "county", "locality", "keyword"].includes(field)
    ? titleCaseQuery(value) : value;
}

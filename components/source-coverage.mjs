export function wasSearched({ status, count }) {
  return ["ok", "empty", "cached"].includes(status) || status === "capped" && count > 0;
}

export function isActiveSource(row) {
  return wasSearched(row) || Boolean(row.lookup_url);
}

const receiptKey = row => JSON.stringify([row.provider, row.url]);

export function supplementalCoverage(rows, evaluations) {
  const seen = new Set(evaluations.flatMap(row => (row.receipts ?? []).map(receiptKey)));
  return rows.filter(row => {
    const key = receiptKey(row);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export function combineEvaluations(evaluations, tavily) {
  if (!tavily) return evaluations;
  const knownStatuses = ["ok", "empty", "blocked", "rate-limited", "unavailable", "policy disabled", "skipped"];
  const status = knownStatuses.includes(tavily.status) ? tavily.status :
    tavily.status === "partial" ? "capped" : "skipped";
  return evaluations.map(row => row.provider === "Tavily" ? {
    ...row, status, count: tavily.leads?.length ?? 0,
    detail: tavily.detail || (status === "empty" ? "Tavily returned no leads." :
      status === "ok" ? "Tavily returned leads for the live search." :
      tavily.status === "searching" ? "The Tavily search is still running." : row.detail),
  } : row);
}

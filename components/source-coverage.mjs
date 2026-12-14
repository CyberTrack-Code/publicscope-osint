export function wasSearched({ status, count }) {
  return ["ok", "empty", "cached"].includes(status) || status === "capped" && count > 0;
}

export function combineEvaluations(evaluations, tavily) {
  if (!tavily) return evaluations;
  const knownStatuses = ["ok", "empty", "blocked", "rate-limited", "unavailable", "policy disabled", "skipped"];
  const status = knownStatuses.includes(tavily.status) ? tavily.status :
    tavily.status === "partial" ? "capped" : "skipped";
  return evaluations.map(row => row.provider === "Tavily" ? {
    ...row, status, count: tavily.leads?.length ?? 0,
    detail: tavily.detail || (status === "empty" ? "Tavily returned no leads." :
      status === "ok" ? "Tavily returned leads for the consented preview." :
      tavily.status === "searching" ? "The consented Tavily search is still running." : row.detail),
  } : row);
}

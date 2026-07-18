export async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `请求失败 (${response.status})`);
  }
  return data;
}

export function routeSearchParams(form, offset = 0, limit = 40) {
  const params = new URLSearchParams();
  const fields = [
    "start", "end", "date", "earliest", "max_transfers",
    "min_transfer", "max_transfer", "max_total_hours", "ai_prompt"
  ];
  for (const field of fields) {
    const value = form[field];
    if (value !== undefined && value !== null && value !== "") {
      params.set(field, value);
    }
  }
  params.set("offset", String(offset));
  params.set("limit", String(limit));
  for (const name of ["start_station_filter", "end_station_filter"]) {
    const values = form[name] || [];
    if (form[`${name}_present`] || values.length) {
      params.set(`${name}_present`, "1");
    }
    values.forEach((value) => params.append(name, value));
  }
  return params;
}

export function routeClientKey(route, fallback = "route") {
  const legs = route.legs || [];
  const chain = legs.map((leg) => [
    leg.train_identity || leg.train_code,
    leg.from_station,
    leg.to_station,
    leg.depart_time
  ].join(":"));
  return `${fallback}:${route.depart_abs || 0}:${chain.join("|")}`;
}

import { requestJson, routeClientKey } from "./api.js";

function ticketBatches(tasks) {
  const batches = [];
  let current = [];
  let legs = 0;
  for (const task of tasks) {
    const taskLegs = task.variant.legs?.length || 0;
    if (current.length && (current.length >= 10 || legs + taskLegs > 20)) {
      batches.push(current);
      current = [];
      legs = 0;
    }
    current.push(task);
    legs += taskLegs;
  }
  if (current.length) batches.push(current);
  return batches;
}

function lowestPrice(items) {
  return [...items].sort((left, right) => {
    const a = left.ticket.total_price_cents;
    const b = right.ticket.total_price_cents;
    if (a == null) return 1;
    if (b == null) return -1;
    return a - b;
  })[0]?.ticket || null;
}

export async function scanTicketAvailability(routes, departDate, signal, onProgress) {
  const groups = routes.map((route, groupIndex) => {
    const variants = route.booking_variants?.length
      ? route.booking_variants
      : [{ variant_index: 1, legs: route.detail_payload?.legs || route.legs || [] }];
    return {
      key: routeClientKey(route, `group-${groupIndex}`),
      groupIndex,
      route,
      variants,
      remaining: variants.length,
      available: [],
      emitted: false
    };
  });
  const tasks = groups.flatMap((group) => group.variants.map((variant, variantIndex) => ({
    group,
    variant,
    routeId: `r-${group.groupIndex}-${variantIndex}`
  })));
  const batches = ticketBatches(tasks);
  const entries = [];
  let completed = 0;

  try {
    for (const batch of batches) {
      const data = await requestJson("/api/tickets", {
        method: "POST",
        signal,
        body: JSON.stringify({
          depart_date: departDate,
          available_only: true,
          routes: batch.map((task) => ({ route_id: task.routeId, legs: task.variant.legs }))
        })
      });
      const tickets = new Map((data.routes || []).map((ticket) => [ticket.route_id, ticket]));
      for (const task of batch) {
        const ticket = tickets.get(task.routeId);
        if (ticket?.status === "available") {
          task.group.available.push({ variant: task.variant, ticket });
        }
        task.group.remaining -= 1;
        completed += 1;
        if (task.group.remaining === 0 && task.group.available.length && !task.group.emitted) {
          task.group.emitted = true;
          entries.push({
            key: task.group.key,
            order: task.group.groupIndex,
            route: task.group.route,
            availableVariants: task.group.available,
            bestTicket: lowestPrice(task.group.available)
          });
        }
      }
      entries.sort((a, b) => a.order - b.order);
      onProgress?.([...entries], completed, tasks.length);
    }
    return { entries, error: "" };
  } catch (error) {
    if (error.name === "AbortError") throw error;
    return {
      entries: groups.map((group) => ({
        key: group.key,
        order: group.groupIndex,
        route: group.route,
        availableVariants: [],
        bestTicket: null,
        ticketUnavailable: true
      })),
      error: error.message || "实时票务暂不可用"
    };
  }
}

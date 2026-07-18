import { afterEach, describe, expect, it, vi } from "vitest";

import { scanTicketAvailability } from "./tickets.js";

const leg = {
  train_code: "G1",
  train_code_aliases: ["G1"],
  train_identity: "train_no:240000G1010A",
  from_station: "上海虹桥",
  to_station: "北京南",
  depart_time: "08:00",
  departure_day_offset: 0
};

afterEach(() => vi.unstubAllGlobals());

describe("ticket availability scanning", () => {
  it("releases only groups with a fully available booking variant", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        routes: [
          { route_id: "r-0-0", status: "available", total_price_cents: 55300, total_price_text: "¥553", legs: [] },
          { route_id: "r-1-0", status: "unavailable", total_price_cents: null, total_price_text: "", legs: [] }
        ]
      })
    }));
    const routes = [
      { depart_abs: 480, legs: [leg], booking_variants: [{ variant_index: 1, legs: [leg] }] },
      { depart_abs: 540, legs: [{ ...leg, train_code: "G3" }], booking_variants: [{ variant_index: 1, legs: [{ ...leg, train_code: "G3" }] }] }
    ];

    const result = await scanTicketAvailability(routes, "2026-07-17", undefined);

    expect(result.error).toBe("");
    expect(result.entries).toHaveLength(1);
    expect(result.entries[0].bestTicket.total_price_cents).toBe(55300);
  });

  it("keeps timetable routes visible when live ticket service fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: false,
      status: 503,
      json: async () => ({ error: "实时票务暂不可用" })
    }));
    const routes = [{ depart_abs: 480, legs: [leg], booking_variants: [{ variant_index: 1, legs: [leg] }] }];

    const result = await scanTicketAvailability(routes, "2026-07-17", undefined);

    expect(result.error).toContain("实时票务暂不可用");
    expect(result.entries[0].ticketUnavailable).toBe(true);
  });
});

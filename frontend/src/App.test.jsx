import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { App } from "./App.jsx";
import { RouteCard } from "./components/RouteCard.jsx";
import { RouteDetail } from "./components/RouteDetail.jsx";
import { formatPinyin, stationPickerMode } from "./components/StationInput.jsx";

const urls = { home: "/", results: "/results", login: "/login?next=/", register: "/register?next=/", logout: "/logout", adminUsers: "/admin/users" };
const form = {
  start: "上海", end: "北京", date: "2026-07-17", earliest: "08:00",
  max_transfers: 2, min_transfer: 20, max_transfer: 240,
  max_total_hours: 48, ai_prompt: "", start_station_filter: [], end_station_filter: []
};

function render(pageBootstrap) {
  return renderToStaticMarkup(<App bootstrap={{ urls, ...pageBootstrap }} />);
}

describe("TrainSeek React pages", () => {
  it("capitalizes only the first letter of station pinyin", () => {
    expect(formatPinyin("shanghaihongqiao")).toBe("Shanghaihongqiao");
    expect(formatPinyin("Beijing")).toBe("Beijing");
    expect(formatPinyin("")).toBe("");
  });

  it("opens the city picker for an existing route and switches to station matches while typing", () => {
    expect(stationPickerMode("focus", "北京")).toBe("cities");
    expect(stationPickerMode("change", "北京")).toBe("matches");
    expect(stationPickerMode("change", "")).toBe("cities");
  });

  it("renders the complete React search experience on the home page", () => {
    const html = render({ page: "home", currentUser: null, isAdmin: false, dates: ["2026-07-17"], error: null, form });
    expect(html).toContain("TrainSeek");
    expect(html).toContain("火车票查询");
    expect(html).not.toContain("直达与同站换乘统一比较");
    expect(html).not.toContain("home-capabilities");
    expect(html).toContain('class="search-form"');
    expect(html).toContain('name="start"');
    expect(html).toContain('role="combobox"');
    expect(html).toContain("清空出发地");
    expect(html).toContain("AI行程助手");
    expect(html).toContain("登录后可使用自然语言筛选");
  });

  it("renders a React-owned results loading state without server HTML", () => {
    const html = render({ page: "results", currentUser: { username: "tester" }, isAdmin: false, dates: ["2026-07-17"], form, error: null, autoloadResults: true });
    expect(html).toContain('class="search-form is-results is-busy"');
    expect(html).toContain("上海");
    expect(html).toContain("北京");
    expect(html).toContain("正在组合可行路线");
    expect(html).not.toContain("dangerouslySetInnerHTML");
  });

  it("renders authentication and responsive administration views", () => {
    const authHtml = render({ page: "auth", mode: "register", error: null, nextUrl: "/results" });
    expect(authHtml).toContain("创建账号");
    expect(authHtml).toContain("注册并登录");
    const loginHtml = render({ page: "auth", mode: "login", error: null, nextUrl: "/results" });
    expect(loginHtml).not.toContain("继续使用 AI行程助手和账户功能");
    const adminHtml = render({
      page: "adminUsers", currentUser: { username: "admin" }, isAdmin: true, message: null,
      users: [{ id: 1, username: "admin", role: "admin", is_active: true, created_at: "2026-07-15 10:00", last_login_at: null }]
    });
    expect(adminHtml).toContain("用户管理");
    expect(adminHtml).toContain('data-label="账号"');
    expect(adminHtml).toContain("受保护");
  });

  it("renders a structured route card with ticket and detail controls", () => {
    const route = {
      depart_time_main: "08:00", arrive_time_main: "12:30", total_text: "4小时30分", transfers: 0,
      transfer_summary: [], detail_payload: { legs: [] },
      legs: [{ train_code: "G1", train_code_alias_text: "G1", from_station: "上海虹桥", to_station: "北京南" }]
    };
    const ticket = { total_price_text: "¥553", legs: [] };
    const html = renderToStaticMarkup(<RouteCard departDate="2026-07-17" entry={{ route, availableVariants: [{ variant: { variant_index: 1 }, ticket }], bestTicket: ticket }} />);
    expect(html).toContain("全程有票");
    expect(html).toContain("上海虹桥");
    expect(html).toContain("北京南");
    expect(html).toContain("详情");
    expect(html).toContain("route-overview-button");
    expect(html).toContain("lucide-arrow-right");
    expect(html).toContain('aria-expanded="false"');
  });

  it("keeps stop time and station columns aligned at route endpoints", () => {
    const html = renderToStaticMarkup(<RouteDetail detail={{
      stops: [{
        station_name: "上海虹桥", start_time: "14:00", arrive_time: "14:00",
        is_first: true, is_route_start: true, leg_color: "#1687ff"
      }]
    }} />);
    expect(html).toContain('class="is-placeholder"');
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain("上车站");
  });

  it("does not load the legacy interaction script or server fragments", () => {
    const main = readFileSync(new URL("./main.jsx", import.meta.url), "utf8");
    const results = readFileSync(new URL("./pages/ResultsPage.jsx", import.meta.url), "utf8");
    expect(main).not.toContain("trainseek.js");
    expect(main).not.toContain("loadLegacyInteractions");
    expect(results).not.toContain("dangerouslySetInnerHTML");
    expect(results).toContain("/api/search");
  });
});

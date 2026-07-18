import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { App } from "./App.jsx";

const urls = {
  home: "/",
  results: "/results",
  login: "/login?next=/",
  register: "/register?next=/",
  logout: "/logout",
  adminUsers: "/admin/users"
};

const form = {
  start: "上海",
  end: "北京",
  date: "2026-07-17",
  earliest: "08:00",
  max_transfers: 2,
  min_transfer: 20,
  max_transfer: 240,
  max_total_hours: 48,
  ai_prompt: ""
};

function render(pageBootstrap) {
  return renderToStaticMarkup(<App bootstrap={{ urls, ...pageBootstrap }} />);
}

function attributeNames(markup, pattern) {
  return new Set([...markup.matchAll(pattern)].map((match) => match[1]));
}

function classNames(markup) {
  const names = new Set();
  const staticMarkup = markup
    .replace(/{%[^%]*%}/g, " ")
    .replace(/{{[^}]*}}/g, " ");
  for (const match of staticMarkup.matchAll(/class="([^"]+)"/g)) {
    for (const name of match[1].split(/\s+/)) {
      if (/^[A-Za-z][A-Za-z0-9_-]*$/.test(name)) {
        names.add(name);
      }
    }
  }
  return names;
}

function expectTemplateHooks(templateName, renderedMarkup, bodyClass = "") {
  const template = readFileSync(
    new URL(`../../templates/${templateName}`, import.meta.url),
    "utf8"
  );
  const renderedClasses = classNames(`<body class="${bodyClass}">${renderedMarkup}</body>`);
  const renderedDataHooks = attributeNames(renderedMarkup, /\s(data-[a-z0-9-]+)/g);

  for (const className of classNames(template)) {
    expect(renderedClasses, `${templateName} class ${className}`).toContain(className);
  }
  for (const dataHook of attributeNames(template, /\s(data-[a-z0-9-]+)/g)) {
    expect(renderedDataHooks, `${templateName} hook ${dataHook}`).toContain(dataHook);
  }
}

describe("TrainSeek React pages", () => {
  it("keeps the home form content and DOM hooks", () => {
    const html = render({
      page: "home",
      currentUser: null,
      isAdmin: false,
      dates: ["2026-07-17"],
      error: null,
      form
    });

    expect(html).toContain("TrainSeek");
    expect(html).toContain("火车票路线查询");
    expect(html).toContain('class="home-ticket-form js-route-form"');
    expect(html).toContain("data-station-picker");
    expect(html).toContain("未登录也可以查询火车票");
  });

  it("keeps the results layout and server-rendered fragments", () => {
    const html = render({
      page: "results",
      currentUser: { username: "tester" },
      isAdmin: false,
      dates: ["2026-07-17"],
      form,
      stationControlsHtml: '<section class="result-summary-controls">站点</section>',
      dynamicHtml: '<section class="result-loading-shell">正在查询路线</section>',
      autoloadResults: true
    });

    expect(html).toContain('id="resultQueryForm"');
    expect(html).toContain("上海");
    expect(html).toContain("北京");
    expect(html).toContain("正在查询路线");
    expect(html).toContain('data-auto-load-results="1"');
  });

  it("keeps the authentication copy", () => {
    const html = render({
      page: "auth",
      mode: "register",
      error: null,
      nextUrl: "/results"
    });

    expect(html).toContain("注册账号");
    expect(html).toContain("注册并登录");
    expect(html).toContain("已有账号？");
  });

  it("keeps the admin table content", () => {
    const html = render({
      page: "adminUsers",
      message: null,
      users: [{
        id: 1,
        username: "admin",
        role: "admin",
        is_active: true,
        created_at: "2026-07-15 10:00",
        last_login_at: null,
        toggle_url: "/admin/users/1/toggle"
      }]
    });

    expect(html).toContain("用户管理");
    expect(html).toContain("密码不会在后台展示");
    expect(html).toContain("不可禁用");
  });

  it("preserves every static CSS class and data hook from the full-page templates", () => {
    const anonymousHome = render({
      page: "home",
      currentUser: null,
      isAdmin: false,
      dates: ["2026-07-17"],
      error: "提示",
      form
    });
    const signedInHome = render({
      page: "home",
      currentUser: { username: "admin" },
      isAdmin: true,
      dates: ["2026-07-17"],
      error: null,
      form
    });
    expectTemplateHooks("index.html", anonymousHome + signedInHome, "home-body");

    const resultBase = {
      page: "results",
      dates: ["2026-07-17"],
      form,
      stationControlsHtml: "",
      dynamicHtml: '<section class="notice">提示</section>',
      autoloadResults: true
    };
    const anonymousResults = render({ ...resultBase, currentUser: null, isAdmin: false });
    const signedInResults = render({
      ...resultBase,
      currentUser: { username: "admin" },
      isAdmin: true
    });
    expectTemplateHooks("results.html", anonymousResults + signedInResults, "results-body");

    const authPages = render({
      page: "auth",
      mode: "login",
      error: "提示",
      nextUrl: "/"
    }) + render({
      page: "auth",
      mode: "register",
      error: null,
      nextUrl: "/"
    });
    expectTemplateHooks("auth.html", authPages);

    const adminPage = render({
      page: "adminUsers",
      message: "提示",
      users: [
        {
          id: 1,
          username: "admin",
          role: "admin",
          is_active: true,
          created_at: null,
          last_login_at: null,
          toggle_url: "/admin/users/1/toggle"
        },
        {
          id: 2,
          username: "user",
          role: "user",
          is_active: false,
          created_at: null,
          last_login_at: null,
          toggle_url: "/admin/users/2/toggle"
        }
      ]
    });
    expectTemplateHooks("admin_users.html", adminPage);
  });
});

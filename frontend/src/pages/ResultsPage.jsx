import { ArrowLeft, ArrowRight, CalendarDays, CircleAlert, LoaderCircle, RefreshCw, Sparkles, TrainFront } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { AppHeader } from "../components/AppHeader.jsx";
import { RouteCard } from "../components/RouteCard.jsx";
import { SearchForm } from "../components/SearchForm.jsx";
import { StationFilters } from "../components/StationFilters.jsx";
import { requestJson, routeSearchParams } from "../lib/api.js";
import { scanTicketAvailability } from "../lib/tickets.js";

const PAGE_SIZE = 10;
const CANDIDATE_SIZE = 40;
const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

function weekday(dateText) {
  return WEEKDAYS[new Date(`${dateText}T00:00:00`).getDay()];
}

function mergeEntries(existing, incoming) {
  const map = new Map(existing.map((entry) => [entry.key, entry]));
  incoming.forEach((entry) => map.set(entry.key, entry));
  return [...map.values()];
}

export function ResultsPage({ bootstrap }) {
  const { autoloadResults, currentUser, dates, error: bootstrapError, form: initialForm, isAdmin, urls } = bootstrap;
  const [form, setForm] = useState(initialForm);
  const [result, setResult] = useState(null);
  const [entries, setEntries] = useState([]);
  const [visibleCount, setVisibleCount] = useState(PAGE_SIZE);
  const [phase, setPhase] = useState(autoloadResults ? "searching" : "idle");
  const [error, setError] = useState(bootstrapError || "");
  const [ticketError, setTicketError] = useState("");
  const [scanProgress, setScanProgress] = useState({ done: 0, total: 0 });
  const [lastPage, setLastPage] = useState(null);
  const abortRef = useRef(null);
  const dateRailRef = useRef(null);

  const scanPage = useCallback(async (page, signal, baseEntries = []) => {
    if (!page.routes?.length) return { entries: baseEntries, ticketError: "" };
    setPhase("tickets");
    const scanned = await scanTicketAvailability(
      page.routes,
      page.depart_date,
      signal,
      (partial, done, total) => {
        setScanProgress({ done, total });
        setEntries(mergeEntries(baseEntries, partial));
      }
    );
    const merged = mergeEntries(baseEntries, scanned.entries);
    setEntries(merged);
    if (scanned.error) setTicketError(scanned.error);
    return { entries: merged, ticketError: scanned.error };
  }, []);

  const fetchMoreCandidates = useCallback(async (page, activeForm, signal) => {
    const params = routeSearchParams(activeForm, page.returned_count || 0, CANDIDATE_SIZE);
    params.set("search_id", page.search_id || "");
    return requestJson(`/api/search_more?${params}`, { signal });
  }, []);

  const search = useCallback(async (nextForm, updateUrl = true) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setForm(nextForm);
    setEntries([]);
    setResult(null);
    setLastPage(null);
    setVisibleCount(PAGE_SIZE);
    setError("");
    setTicketError("");
    setScanProgress({ done: 0, total: 0 });
    setPhase("searching");

    const params = routeSearchParams(nextForm, 0, CANDIDATE_SIZE);
    if (updateUrl) window.history.replaceState({}, "", `${urls.results}?${params}`);
    try {
      let page = await requestJson(`/api/search?${params}`, { signal: controller.signal });
      setResult(page);
      let collected = [];
      while (!controller.signal.aborted) {
        const scanned = await scanPage(page, controller.signal, collected);
        collected = scanned.entries;
        setLastPage(page);
        if (collected.length >= PAGE_SIZE || !page.has_more || scanned.ticketError) break;
        page = await fetchMoreCandidates(page, nextForm, controller.signal);
      }
      if (!controller.signal.aborted) setPhase("ready");
    } catch (requestError) {
      if (requestError.name !== "AbortError") {
        setError(requestError.message);
        setPhase("error");
      }
    }
  }, [fetchMoreCandidates, scanPage, urls.results]);

  useEffect(() => {
    if (autoloadResults) search(initialForm, false);
    return () => abortRef.current?.abort();
  }, []); // Initial bootstrap query runs once.

  useEffect(() => {
    const activeDate = dateRailRef.current?.querySelector(`[data-date="${form.date}"]`);
    activeDate?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
  }, [form.date]);

  async function loadMore() {
    const target = visibleCount + PAGE_SIZE;
    if (entries.length >= target || !lastPage?.has_more) {
      setVisibleCount(target);
      return;
    }
    const controller = abortRef.current || new AbortController();
    setPhase("tickets");
    try {
      let page = lastPage;
      let collected = entries;
      while (collected.length < target && page.has_more) {
        page = await fetchMoreCandidates(page, form, controller.signal);
        const scanned = await scanPage(page, controller.signal, collected);
        collected = scanned.entries;
        setLastPage(page);
        if (scanned.ticketError) break;
      }
      setVisibleCount(target);
      setPhase("ready");
    } catch (requestError) {
      if (requestError.name !== "AbortError") {
        setTicketError(requestError.message);
        setPhase("ready");
      }
    }
  }

  const shown = entries.slice(0, visibleCount);
  const canLoadMore = entries.length > visibleCount || lastPage?.has_more;

  return (
    <>
      <AppHeader currentUser={currentUser} isAdmin={isAdmin} urls={urls} compact />
      <main className="results-layout">
        <section className="results-query-bar">
          <a className="back-button" href={urls.home} title="返回首页" aria-label="返回首页"><ArrowLeft size={19} /></a>
          <div className="query-heading">
            <strong>{form.start || "出发地"}<ArrowRight size={18} aria-hidden="true" />{form.end || "目的地"}</strong>
            <span>{form.date || "选择日期"}</span>
          </div>
          <SearchForm initialForm={form} dates={dates} currentUser={currentUser} onSubmit={search} mode="results" busy={phase === "searching"} />
        </section>

        <nav className="date-rail" ref={dateRailRef} aria-label="选择出行日期">
          {dates.map((date) => (
            <button className={form.date === date ? "is-active" : ""} type="button" key={date} data-date={date} aria-current={form.date === date ? "date" : undefined} onClick={() => search({ ...form, date })}>
              <CalendarDays size={15} /><span>{date.slice(5)}</span><em>{weekday(date)}</em>
            </button>
          ))}
        </nav>

        {result ? <StationFilters result={result} form={form} onApply={search} /> : null}

        <section className={`result-content is-${phase}`}>
          <header className="result-toolbar" aria-live="polite">
            <div>
              <strong>{phase === "searching" ? "正在计算路线" : `${shown.length} 条可购路线`}</strong>
              <span>{result ? `已生成 ${result.total_found || 0} 组候选方案` : "路线、换乘和实时余票会依次完成"}</span>
            </div>
            {result?.applied_filters?.length ? <span className="ai-applied"><Sparkles size={15} />AI 已应用 {result.applied_filters.length} 项偏好</span> : null}
          </header>

          {phase === "tickets" && scanProgress.total ? (
            <div className="scan-progress" role="progressbar" aria-label="实时余票核验进度" aria-valuemin="0" aria-valuemax={scanProgress.total} aria-valuenow={scanProgress.done}>
              <i style={{ width: `${Math.min(100, (scanProgress.done / scanProgress.total) * 100)}%` }}></i>
            </div>
          ) : null}

          {ticketError ? <div className="inline-alert"><CircleAlert size={17} /><span>{ticketError}，当前展示时刻表方案，余票以购票时为准。</span></div> : null}
          {error ? <div className="empty-state is-error"><CircleAlert size={28} /><strong>查询没有完成</strong><span>{error}</span><button type="button" onClick={() => search(form)}><RefreshCw size={16} />重新查询</button></div> : null}

          {(phase === "searching" || phase === "tickets") && !shown.length ? (
            <div className="loading-state">
              <LoaderCircle className="spin" size={28} />
              <strong>{phase === "searching" ? "正在组合可行路线" : "正在核验实时余票"}</strong>
              <span>{phase === "tickets" && scanProgress.total ? `${scanProgress.done} / ${scanProgress.total} 个乘车方案` : "通常只需要几秒"}</span>
              <div className="skeleton-list"><i></i><i></i><i></i></div>
            </div>
          ) : null}

          {shown.length ? <div className="route-card-list" aria-live="polite">{shown.map((entry, index) => <RouteCard key={entry.key} entry={entry} departDate={result?.depart_date || form.date} index={index} />)}</div> : null}

          {phase === "ready" && !shown.length && !error ? (
            <div className="empty-state"><TrainFront size={30} /><strong>没有找到全程可购的路线</strong><span>可以放宽换乘次数、等待时间或出发站范围后重试。</span></div>
          ) : null}

          {shown.length && canLoadMore ? <button className="load-more" type="button" onClick={loadMore} disabled={phase === "tickets"}>{phase === "tickets" ? <><LoaderCircle className="spin" size={17} />正在准备</> : "显示更多路线"}</button> : null}
        </section>
      </main>
    </>
  );
}

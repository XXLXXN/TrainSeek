import { TimePickerLayer } from "../components/Pickers.jsx";
import { ResultSessionActions } from "../components/SessionActions.jsx";

const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

function weekday(dateText) {
  return WEEKDAYS[new Date(`${dateText}T00:00:00`).getDay()];
}

export function ResultsPage({ bootstrap }) {
  const {
    autoloadResults,
    currentUser,
    dates,
    dynamicHtml,
    form,
    isAdmin,
    stationControlsHtml,
    urls
  } = bootstrap;

  return (
    <>
      <header className="result-topbar">
        <a className="back-link" href={urls.home} aria-label="返回首页">‹</a>
        <div className="result-title">
          <strong className="result-route-title">
            <span data-result-title-start>{form.start || "出发地"}</span>
            <button className="result-route-swap" type="button" data-result-swap-stations aria-label="交换出发地和目的地">⇄</button>
            <span data-result-title-end>{form.end || "目的地"}</span>
          </strong>
          <span>火车票查询</span>
        </div>
        <ResultSessionActions currentUser={currentUser} isAdmin={isAdmin} urls={urls} />
      </header>

      <main className="results-page">
        <form className="result-query-form js-route-form is-filter-collapsed" id="resultQueryForm" method="get" action={urls.results}>
          <input type="hidden" name="start" defaultValue={form.start} />
          <input type="hidden" name="end" defaultValue={form.end} />
          <input type="hidden" name="date" defaultValue={form.date} data-date-input />
          <input type="hidden" name="max_total_hours" defaultValue={form.max_total_hours} />
          <input type="hidden" name="limit" defaultValue="40" />
          <input type="hidden" name="offset" defaultValue="0" data-route-offset-input />
          <input type="hidden" name="search_id" defaultValue="" data-search-id-input />
          <input type="hidden" name="start_station_filter_present" defaultValue="1" />
          <input type="hidden" name="end_station_filter_present" defaultValue="1" />

          <div className="date-strip-shell">
            <button className="date-nav date-nav-prev" type="button" data-date-scroll="-1" aria-label="查看前面的日期">‹</button>
            <section className="date-strip" aria-label="选择出行日期">
              {dates.map((date) => (
                <button
                  key={date}
                  type="button"
                  className={`date-pill ${form.date === date ? "is-active" : ""}`}
                  data-date-option={date}
                >
                  <em>{weekday(date)}</em>
                  <span>{date.slice(5)}</span>
                </button>
              ))}
            </section>
            <button className="date-nav date-nav-next" type="button" data-date-scroll="1" aria-label="查看后面的日期">›</button>
          </div>

          <div className="result-filter-content" data-result-filter-content>
            <div className="result-advanced-grid">
              <label>
                <span>最早出发</span>
                <input name="earliest" type="hidden" defaultValue={form.earliest} data-earliest-input />
                <button className="time-trigger" type="button" data-time-open>
                  <strong data-selected-time-text>{form.earliest}</strong>
                  <i></i>
                </button>
              </label>
              <label>
                <span>最大换乘次数</span>
                <input name="max_transfers" type="number" min="0" max="4" defaultValue={form.max_transfers} />
              </label>
              <label>
                <span>最短换乘等待</span>
                <input name="min_transfer" type="number" min="0" max="720" defaultValue={form.min_transfer} />
              </label>
              <label>
                <span>最长换乘等待</span>
                <input name="max_transfer" type="number" min="0" max="1440" defaultValue={form.max_transfer} />
              </label>
            </div>

            <div data-station-controls dangerouslySetInnerHTML={{ __html: stationControlsHtml }}></div>

            <section className="result-ai-panel">
              <label>
                <span>AI 助手查询</span>
                <textarea
                  name="ai_prompt"
                  rows="3"
                  placeholder={currentUser ? "例如：到达不晚于20点，只坐动车，不从北京站换乘。" : "登录后可使用 AI 助手筛选路线。"}
                  disabled={!currentUser}
                  defaultValue={currentUser ? form.ai_prompt : ""}
                ></textarea>
              </label>
              {!currentUser ? (
                <p className="form-hint ai-login-hint">未登录时只展示普通查询结果；登录后可使用 AI 助手继续筛选。</p>
              ) : null}
              <p className="form-hint" data-time-guard-message hidden></p>
              <button className="result-ai-submit" type="submit">重新查询</button>
            </section>
          </div>

          <div className="result-filter-toggle-row">
            <button className="result-filter-toggle" type="button" data-result-filter-toggle aria-expanded="false">
              <span data-result-filter-toggle-text>展开筛选</span>
            </button>
          </div>

          <TimePickerLayer />
        </form>

        <div
          className="result-dynamic"
          data-result-dynamic
          data-auto-load-results={autoloadResults ? "1" : "0"}
          dangerouslySetInnerHTML={{ __html: dynamicHtml }}
        ></div>
      </main>
    </>
  );
}

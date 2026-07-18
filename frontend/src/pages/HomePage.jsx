import { CalendarLayer, TimePickerLayer } from "../components/Pickers.jsx";
import { HomeSessionActions } from "../components/SessionActions.jsx";

export function HomePage({ bootstrap }) {
  const { currentUser, dates, error, form, isAdmin, urls } = bootstrap;

  return (
    <>
      <header className="topbar app-topbar">
        <a className="brand" href={urls.home}>TrainSeek</a>
        <span>火车票路线查询</span>
        <HomeSessionActions currentUser={currentUser} isAdmin={isAdmin} urls={urls} />
      </header>

      <main className="home-page">
        <section className="ticket-card">
          <div className="ticket-card-head">
            <span>火车票</span>
          </div>

          {error ? <div className="notice">{error}</div> : null}

          <form
            className="home-ticket-form js-route-form"
            method="get"
            action={urls.results}
            data-available-dates={JSON.stringify(dates)}
          >
            <div className="home-stations">
              <label className="home-station-field">
                <span>出发地</span>
                <span className="station-picker" data-station-picker>
                  <input name="start" defaultValue={form.start} autoComplete="off" required />
                  <span className="station-panel" hidden></span>
                </span>
              </label>
              <button className="station-swap" type="button" data-swap-stations aria-label="交换出发地和目的地">⇄</button>
              <label className="home-station-field">
                <span>目的地</span>
                <span className="station-picker" data-station-picker>
                  <input name="end" defaultValue={form.end} autoComplete="off" required />
                  <span className="station-panel" hidden></span>
                </span>
              </label>
            </div>

            <label className="home-date-field">
              <span>出行日期</span>
              <input name="date" type="hidden" defaultValue={form.date} data-date-input />
              <button className="calendar-trigger" type="button" data-calendar-open>
                <strong data-selected-date-text>{form.date ? form.date.slice(5) : "请选择日期"}</strong>
                <span>选择日期</span>
              </button>
            </label>

            <div className="home-advanced-grid">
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
            <input type="hidden" name="limit" defaultValue="40" />

            <label className="home-ai-field">
              <span>AI 助手查询</span>
              <textarea
                name="ai_prompt"
                rows="3"
                placeholder={currentUser ? "例如：今天出发，到达不晚于20点，只坐动车，不从北京站换乘。" : "登录后可使用 AI 助手筛选路线。"}
                disabled={!currentUser}
                defaultValue={currentUser ? form.ai_prompt : ""}
              ></textarea>
            </label>
            {!currentUser ? (
              <p className="form-hint ai-login-hint">未登录也可以查询火车票；登录后可使用 AI 助手理解你的自然语言需求。</p>
            ) : null}

            <input name="max_total_hours" type="hidden" defaultValue={form.max_total_hours} />
            <p className="form-hint" data-time-guard-message hidden></p>

            <button className="primary-search-button" type="submit">火车票查询</button>

            <CalendarLayer />
            <TimePickerLayer />
          </form>
        </section>
      </main>
    </>
  );
}

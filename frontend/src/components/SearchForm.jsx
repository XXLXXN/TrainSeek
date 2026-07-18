import { ArrowRightLeft, Bot, CalendarDays, ChevronDown, ChevronUp, Clock3, LoaderCircle, Search, SlidersHorizontal } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { StationInput } from "./StationInput.jsx";

export function SearchForm({ initialForm, currentUser, dates = [], onSubmit, mode = "home", busy = false }) {
  const [form, setForm] = useState({ ...initialForm });
  const [advanced, setAdvanced] = useState(mode === "home");
  const [swapping, setSwapping] = useState(false);
  const swapTimer = useRef(null);

  useEffect(() => setForm({ ...initialForm }), [initialForm]);
  useEffect(() => () => window.clearTimeout(swapTimer.current), []);

  function update(name, value) {
    setForm((current) => ({ ...current, [name]: value }));
  }

  function swap() {
    setForm((current) => ({ ...current, start: current.end, end: current.start }));
    setSwapping(false);
    window.requestAnimationFrame(() => setSwapping(true));
    window.clearTimeout(swapTimer.current);
    swapTimer.current = window.setTimeout(() => setSwapping(false), 320);
  }

  function submit(event) {
    event.preventDefault();
    onSubmit(form);
  }

  return (
    <form className={["search-form", mode === "results" && "is-results", busy && "is-busy"].filter(Boolean).join(" ")} onSubmit={submit} aria-busy={busy}>
      <div className="search-main-fields">
        <StationInput label="出发地" name="start" value={form.start || ""} onChange={update} placeholder="城市或车站" />
        <button className={["swap-button", swapping && "is-swapping"].filter(Boolean).join(" ")} type="button" onClick={swap} title="交换出发地和目的地" aria-label="交换出发地和目的地">
          <ArrowRightLeft size={18} />
        </button>
        <StationInput label="目的地" name="end" value={form.end || ""} onChange={update} placeholder="城市或车站" />
        <label className="field date-field">
          <span className="field-label">出行日期</span>
          <span className="input-shell"><CalendarDays size={17} /><input type="date" min={dates[0]} max={dates[dates.length - 1]} value={form.date || ""} onChange={(e) => update("date", e.target.value)} required /></span>
        </label>
        <button className="search-submit" type="submit" disabled={busy}>
          {busy ? <LoaderCircle className="spin" size={18} /> : <Search size={18} />}{busy ? "查询中" : "查询"}
        </button>
      </div>

      <button className="advanced-toggle" type="button" onClick={() => setAdvanced((value) => !value)} aria-expanded={advanced}>
        <SlidersHorizontal size={16} />筛选条件{advanced ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
      </button>

      {advanced ? (
        <div className="advanced-fields">
          <label className="field">
            <span className="field-label">最早出发</span>
            <span className="input-shell"><Clock3 size={17} /><input type="time" value={form.earliest || "00:00"} onChange={(e) => update("earliest", e.target.value)} /></span>
          </label>
          <label className="field"><span className="field-label">最多换乘</span><input type="number" min="0" max="4" value={form.max_transfers} onChange={(e) => update("max_transfers", e.target.value)} /></label>
          <label className="field"><span className="field-label">最短换乘/分钟</span><input type="number" min="0" max="720" value={form.min_transfer} onChange={(e) => update("min_transfer", e.target.value)} /></label>
          <label className="field"><span className="field-label">最长换乘/分钟</span><input type="number" min="0" max="1440" value={form.max_transfer} onChange={(e) => update("max_transfer", e.target.value)} /></label>
          <label className="field ai-field">
            <span className="field-label"><Bot size={16} />AI行程助手</span>
            <textarea
              rows="2"
              value={currentUser ? form.ai_prompt || "" : ""}
              onChange={(e) => update("ai_prompt", e.target.value)}
              disabled={!currentUser}
              placeholder={currentUser ? "例如：20点前到达，只坐高铁，尽量少换乘" : "登录后可使用自然语言筛选"}
            />
          </label>
        </div>
      ) : null}
    </form>
  );
}

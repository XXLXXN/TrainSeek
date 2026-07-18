import { LoaderCircle, MapPin, Search, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import { requestJson } from "../lib/api.js";

export function formatPinyin(value) {
  const text = String(value || "").trim();
  return text ? text[0].toUpperCase() + text.slice(1) : "";
}

export function stationPickerMode(action, value) {
  if (action === "focus") return "cities";
  return String(value || "").trim() ? "matches" : "cities";
}

export function StationInput({ label, name, value, onChange, placeholder }) {
  const [open, setOpen] = useState(false);
  const [pickerMode, setPickerMode] = useState("cities");
  const [items, setItems] = useState([]);
  const [hotCities, setHotCities] = useState([]);
  const [loading, setLoading] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const inputId = useId();
  const listId = `${inputId}-options`;
  const timer = useRef(null);
  const wrapper = useRef(null);
  const inputRef = useRef(null);
  const requestRef = useRef(null);
  const showingCities = pickerMode === "cities";
  const options = showingCities
    ? hotCities.map((item) => ({ value: item.city_name, meta: formatPinyin(item.station_pinyin) }))
    : items.map((item) => ({ value: item.station_name, meta: formatPinyin(item.station_pinyin) || item.city_name }));

  useEffect(() => {
    const close = (event) => {
      if (!wrapper.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, []);

  useEffect(() => () => {
    window.clearTimeout(timer.current);
    requestRef.current?.abort();
  }, []);

  useEffect(() => setActiveIndex(-1), [value, items, hotCities, pickerMode]);

  async function load(query) {
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setLoading(true);
    try {
      const suffix = query ? `?q=${encodeURIComponent(query)}&limit=12` : "";
      const data = await requestJson(`/api/stations${suffix}`, { signal: controller.signal });
      setItems(data.station_items || []);
      if (!query) setHotCities(data.hot_cities || []);
    } catch (error) {
      if (error.name !== "AbortError") setItems([]);
    } finally {
      if (requestRef.current === controller) setLoading(false);
    }
  }

  function update(nextValue) {
    onChange(name, nextValue);
    setOpen(true);
    setPickerMode(stationPickerMode("change", nextValue));
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => load(nextValue.trim()), 140);
  }

  function select(nextValue) {
    onChange(name, nextValue);
    setOpen(false);
    setPickerMode("matches");
    setActiveIndex(-1);
  }

  function focus() {
    setOpen(true);
    setPickerMode(stationPickerMode("focus", value));
    load("");
    inputRef.current?.select();
  }

  function handleKeyDown(event) {
    if (event.key === "Escape") {
      setOpen(false);
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) setOpen(true);
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActiveIndex((current) => {
        if (!options.length) return -1;
        return (current + step + options.length) % options.length;
      });
      return;
    }
    if (event.key === "Enter" && open && activeIndex >= 0 && options[activeIndex]) {
      event.preventDefault();
      select(options[activeIndex].value);
    }
  }

  return (
    <div className={["field", "station-field", open && "is-open"].filter(Boolean).join(" ")} ref={wrapper}>
      <label className="field-label" htmlFor={inputId}>{label}</label>
      <span className="input-shell">
        <MapPin size={17} />
        <input
          ref={inputRef}
          id={inputId}
          name={name}
          value={value}
          onChange={(event) => update(event.target.value)}
          onFocus={focus}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          autoComplete="off"
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={open}
          aria-controls={listId}
          aria-activedescendant={activeIndex >= 0 ? `${listId}-${activeIndex}` : undefined}
          required
        />
        {loading ? <LoaderCircle className="station-input-spinner spin" size={16} /> : null}
        {value && !loading ? (
          <button className="input-clear" type="button" onPointerDown={(event) => event.preventDefault()} onClick={() => { update(""); inputRef.current?.focus(); }} title={`清空${label}`} aria-label={`清空${label}`}>
            <X size={14} />
          </button>
        ) : null}
      </span>
      {open ? (
        <div className="station-popover" id={listId} role="listbox" aria-label={`${label}选项`}>
          <div className="popover-title"><Search size={15} />{showingCities ? "热门城市" : "匹配车站"}</div>
          {loading && !options.length ? <div className="popover-empty">正在查找...</div> : null}
          {!loading && !showingCities ? (
            <div className="station-options">
              {options.map((item, index) => (
                <button
                  id={`${listId}-${index}`}
                  className={activeIndex === index ? "is-active" : ""}
                  key={item.value}
                  type="button"
                  role="option"
                  aria-selected={activeIndex === index}
                  onPointerDown={(event) => event.preventDefault()}
                  onPointerEnter={() => setActiveIndex(index)}
                  onClick={() => select(item.value)}
                >
                  <strong>{item.value}</strong><span>{item.meta}</span>
                </button>
              ))}
              {!options.length ? <div className="popover-empty">没有匹配的车站</div> : null}
            </div>
          ) : null}
          {!loading && showingCities ? (
            <div className="hot-stations">
              {options.map((item, index) => (
                <button
                  id={`${listId}-${index}`}
                  className={activeIndex === index ? "is-active" : ""}
                  key={item.value}
                  type="button"
                  role="option"
                  aria-selected={activeIndex === index}
                  onPointerDown={(event) => event.preventDefault()}
                  onPointerEnter={() => setActiveIndex(index)}
                  onClick={() => select(item.value)}
                >
                  <strong>{item.value}</strong>{item.meta ? <span>{item.meta}</span> : null}
                </button>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

import { Check, MapPin, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";

function StationGroup({ title, stations, selected, onChange }) {
  const allSelected = stations.length > 0 && selected.length === stations.length;
  function toggleAll() {
    onChange(allSelected ? [] : stations);
  }
  function toggle(station) {
    onChange(selected.includes(station) ? selected.filter((item) => item !== station) : [...selected, station]);
  }
  return (
    <section className="station-filter-group">
      <header>
        <strong><MapPin size={15} />{title}<em>{selected.length}/{stations.length}</em></strong>
        <button type="button" onClick={toggleAll}>{allSelected ? "清空" : "全选"}</button>
      </header>
      <div className="station-chip-list">
        {stations.map((station) => (
          <button className={selected.includes(station) ? "is-selected" : ""} type="button" key={station} aria-pressed={selected.includes(station)} onClick={() => toggle(station)}>
            {selected.includes(station) ? <Check size={13} /> : null}{station}
          </button>
        ))}
      </div>
    </section>
  );
}

export function StationFilters({ result, form, onApply }) {
  const [start, setStart] = useState(result.start_stations || []);
  const [end, setEnd] = useState(result.end_stations || []);

  useEffect(() => {
    setStart(result.start_stations || []);
    setEnd(result.end_stations || []);
  }, [result]);

  const sameSelection = (left, right) => [...left].sort().join("|") === [...right].sort().join("|");
  const dirty = !sameSelection(start, result.start_stations || []) || !sameSelection(end, result.end_stations || []);

  if ((result.all_start_stations?.length || 0) < 2 && (result.all_end_stations?.length || 0) < 2) return null;

  return (
    <aside className="station-filters">
      <StationGroup title="出发站范围" stations={result.all_start_stations || []} selected={start} onChange={setStart} />
      <StationGroup title="到达站范围" stations={result.all_end_stations || []} selected={end} onChange={setEnd} />
      <button className="apply-stations" type="button" disabled={!dirty} onClick={() => onApply({
        ...form,
        start_station_filter: start,
        end_station_filter: end,
        start_station_filter_present: true,
        end_station_filter_present: true
      })}>
        <RotateCcw size={15} />{dirty ? "应用车站范围" : "车站范围已应用"}
      </button>
    </aside>
  );
}

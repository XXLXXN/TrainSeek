export function TimePickerLayer() {
  return (
    <div className="time-layer" data-time-layer hidden>
      <div className="time-backdrop" data-time-close></div>
      <section className="time-sheet" role="dialog" aria-modal="true" aria-label="选择时间">
        <h2>选择时间</h2>
        <div className="time-picker" data-time-picker></div>
        <button className="time-confirm" type="button" data-time-close>完成</button>
      </section>
    </div>
  );
}

export function CalendarLayer() {
  return (
    <div className="calendar-layer" data-calendar-layer hidden>
      <div className="calendar-backdrop" data-calendar-close></div>
      <section className="calendar-sheet" role="dialog" aria-modal="true" aria-label="选择日期">
        <button className="calendar-close" type="button" data-calendar-close aria-label="关闭日期选择">×</button>
        <h2>选择日期</h2>
        <div className="calendar-weekdays">
          <span>日</span><span>一</span><span>二</span><span>三</span><span>四</span><span>五</span><span>六</span>
        </div>
        <div className="calendar-months" data-calendar-months></div>
      </section>
    </div>
  );
}

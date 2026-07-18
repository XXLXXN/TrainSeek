import { ArrowRight, Clock3, MapPin } from "lucide-react";

export function RouteDetail({ detail }) {
  if (!detail?.stops?.length) {
    return <div className="detail-message">暂无完整停靠明细</div>;
  }

  return (
    <section className="route-map" aria-label="完整运行路线">
      <div className="route-map-legend">
        {detail.leg_labels?.map((leg, index) => (
          <span key={`${leg.train_code}-${index}`} style={{ "--route-color": leg.color }}>
            <i></i><strong>{leg.train_code}</strong><em><span>{leg.from_station}</span><ArrowRight size={12} aria-hidden="true" /><span>{leg.to_station}</span></em>
          </span>
        ))}
      </div>
      <div className="stop-list">
        {detail.stops.map((stop, index) => (
          <div
            className={[
              "stop-row",
              stop.is_transfer && "is-transfer",
              stop.is_first && "is-first",
              stop.is_last && "is-last",
              (stop.is_route_start || stop.is_route_end) && "is-endpoint"
            ].filter(Boolean).join(" ")}
            key={`${stop.station_name}-${index}`}
          >
            <div className="stop-track" style={{ "--route-color": stop.leg_color }}>
              <i></i><span></span>
            </div>
            <div className="stop-time">
              <strong>{stop.start_time || stop.arrive_time || "--"}</strong>
              {stop.arrive_time && stop.start_time && stop.arrive_time !== stop.start_time ? (
                <span>到 {stop.arrive_time}</span>
              ) : (
                <span className="is-placeholder" aria-hidden="true">&nbsp;</span>
              )}
            </div>
            <div className="stop-name">
              <strong><MapPin size={15} />{stop.station_name}</strong>
              <span>
                {stop.is_transfer ? `换乘等待 ${stop.transfer_after_text}` : null}
                {stop.is_route_start ? "上车站" : null}
                {stop.is_route_end ? "下车站" : null}
                {!stop.is_transfer && !stop.is_route_start && !stop.is_route_end && stop.stop_text ? `停靠 ${stop.stop_text}` : null}
              </span>
            </div>
            {index > 0 && stop.run_from_previous_text ? <span className="run-time"><Clock3 size={13} />{stop.run_from_previous_text}</span> : null}
          </div>
        ))}
      </div>
    </section>
  );
}

export function TicketVariant({ item, best = false }) {
  const { variant, ticket } = item;
  return (
    <article className={`ticket-variant ${best ? "is-best" : ""}`}>
      <header>
        <div>
          <strong>{best ? "最低价方案" : `备选方案 ${variant.variant_index}`}</strong>
          <span>{variant.transfer_text || "直达"}{variant.wait_summary ? ` · ${variant.wait_summary}` : ""}</span>
        </div>
        <strong className="variant-price">{ticket.total_price_text || "价格待定"}</strong>
      </header>
      <div className="ticket-leg-list">
        {ticket.legs?.map((leg, index) => (
          <div className="ticket-leg" key={`${leg.sellable_train_code}-${index}`}>
            <div className="ticket-leg-title">
              <span>{index + 1}</span>
              <strong>{leg.sellable_train_code || leg.train_code_aliases?.[0] || "车次待定"}</strong>
              <em><span>{leg.from_station}</span><ArrowRight size={12} aria-hidden="true" /><span>{leg.to_station}</span></em>
              <b>{leg.status_text}</b>
            </div>
            <div className="seat-list">
              {(leg.seats || []).filter((seat) => seat.state === "available").slice(0, 5).map((seat) => (
                <span key={seat.seat_key}>
                  <strong>{seat.seat_name}</strong>
                  <em>{seat.inventory}</em>
                  <b>{seat.price_text || "--"}</b>
                </span>
              ))}
              {!leg.seats?.some((seat) => seat.state === "available") ? <span className="seat-empty">暂无可选席别</span> : null}
            </div>
          </div>
        ))}
      </div>
    </article>
  );
}

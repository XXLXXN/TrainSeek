import { ArrowRight, ChevronDown, CircleCheck, Clock3, RefreshCw, Route, TrainFront, TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { requestJson } from "../lib/api.js";
import { RouteDetail, TicketVariant } from "./RouteDetail.jsx";

export function RouteCard({ entry, departDate, index = 0 }) {
  const { route, availableVariants = [], bestTicket, ticketUnavailable } = entry;
  const [expanded, setExpanded] = useState(false);
  const [detail, setDetail] = useState(null);
  const [detailError, setDetailError] = useState("");
  const [detailLoading, setDetailLoading] = useState(false);
  const detailRequest = useRef(null);
  const legs = route.legs || [];
  const first = legs[0] || {};
  const last = legs[legs.length - 1] || {};

  useEffect(() => () => detailRequest.current?.abort(), []);

  async function loadDetail() {
    detailRequest.current?.abort();
    const controller = new AbortController();
    detailRequest.current = controller;
    setDetailLoading(true);
    setDetailError("");
    try {
      const data = await requestJson("/api/route_detail", {
        method: "POST",
        signal: controller.signal,
        body: JSON.stringify({ depart_date: departDate, route: route.detail_payload })
      });
      setDetail(data.detail);
    } catch (error) {
      if (error.name !== "AbortError") setDetailError(error.message);
    } finally {
      if (detailRequest.current === controller) setDetailLoading(false);
    }
  }

  function toggle() {
    const next = !expanded;
    setExpanded(next);
    if (next && !detail && !detailLoading) loadDetail();
  }

  return (
    <article className={`route-result-card ${expanded ? "is-expanded" : ""}`} style={{ "--card-index": Math.min(index, 10) }}>
      <button className="route-overview-button" type="button" onClick={toggle} aria-expanded={expanded} aria-label={`${first.from_station}到${last.to_station}，${expanded ? "收起" : "展开"}路线详情`}>
        <div className="route-card-topline">
          <span className={`route-kind ${route.transfers ? "is-transfer" : "is-direct"}`}>
            {route.transfers ? <Route size={14} /> : <TrainFront size={14} />}
            {route.transfers ? `${route.transfers} 次换乘` : "直达"}
          </span>
          <span className="train-chain">{legs.map((leg) => leg.train_code_alias_text || leg.train_code).join(" / ")}</span>
          {ticketUnavailable ? (
            <span className="ticket-state is-unknown"><TriangleAlert size={14} />实时票务暂不可用</span>
          ) : (
            <span className="ticket-state"><CircleCheck size={14} />全程有票</span>
          )}
        </div>

        <div className="route-card-main">
          <div className="route-endpoint">
            <strong>{route.depart_time_main}</strong>
            <span>{first.from_station}</span>
            {route.depart_day_text ? <em>{route.depart_day_text}</em> : null}
          </div>
          <div className="route-journey">
            <span><Clock3 size={14} />{route.total_text}</span>
            <div className="journey-line"><i></i><ArrowRight className="journey-arrow" size={14} aria-hidden="true" /><b></b></div>
            <em>{route.transfer_summary?.length ? route.transfer_summary.map((item) => `${item.station} ${item.wait_text}`).join(" · ") : "全程无需换乘"}</em>
          </div>
          <div className="route-endpoint is-arrival">
            <strong>{route.arrive_time_main}</strong>
            <span>{last.to_station}</span>
            {route.arrive_day_text ? <em>{route.arrive_day_text}</em> : null}
          </div>
          <div className="route-price">
            {bestTicket?.total_price_text ? <strong><small>¥</small>{bestTicket.total_price_text.replace(/^¥/, "")}</strong> : <strong className="price-pending">--</strong>}
            <span>{availableVariants.length > 1 ? `${availableVariants.length} 个可购方案` : ticketUnavailable ? "以购票时为准" : "最低总价"}</span>
          </div>
        </div>
      </button>

      <div className="leg-summary">
        {legs.map((leg, index) => (
          <span key={`${leg.train_code}-${index}`}>
            <i>{index + 1}</i>
            <strong>{leg.train_code_alias_text || leg.train_code}</strong>
            <em><span>{leg.from_station}</span><ArrowRight size={12} aria-hidden="true" /><span>{leg.to_station}</span></em>
          </span>
        ))}
        <button className="detail-button" type="button" onClick={toggle} aria-expanded={expanded}>
          <ChevronDown className="detail-chevron" size={16} />{expanded ? "收起" : "详情"}
        </button>
      </div>

      {expanded ? (
        <div className="route-card-detail">
          {availableVariants.length ? (
            <section className="variant-section">
              <h3>可购方案与席别</h3>
              {availableVariants.map((item, index) => <TicketVariant key={item.variant.variant_index || index} item={item} best={item.ticket === bestTicket} />)}
            </section>
          ) : null}
          <section className="map-section">
            <h3>完整停靠路线</h3>
            {detailLoading ? <div className="detail-loading" aria-label="正在加载停靠信息"><i></i><i></i><i></i></div> : null}
            {detailError ? <div className="detail-message is-error"><span>{detailError}</span><button type="button" onClick={loadDetail}><RefreshCw size={14} />重试</button></div> : null}
            {detail ? <RouteDetail detail={detail} /> : null}
          </section>
        </div>
      ) : null}
    </article>
  );
}

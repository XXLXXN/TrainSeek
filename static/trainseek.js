(function () {
  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function toDateText(date) {
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
  }

  function currentTimeText(now) {
    return pad(now.getHours()) + ":" + pad(now.getMinutes());
  }

  function parseLocalDate(text) {
    var parts = String(text || "").split("-").map(Number);
    if (parts.length !== 3 || parts.some(function (item) { return !item; })) {
      return null;
    }
    return new Date(parts[0], parts[1] - 1, parts[2]);
  }

  function syncEarliestGuard(form) {
    var dateInput = form.querySelector("[data-date-input]");
    var earliestInput = form.querySelector("[data-earliest-input]");
    var hint = form.querySelector("[data-time-guard-message]");
    if (!dateInput || !earliestInput) {
      return;
    }
    var now = new Date();
    var today = toDateText(now);
    var current = currentTimeText(now);
    if (dateInput.value && dateInput.value < today) {
      dateInput.value = today;
    }
    if (dateInput.value === today) {
      if (!earliestInput.value || earliestInput.value < current) {
        earliestInput.value = current;
        updateSelectedTimeText(form);
      }
      if (hint) {
        hint.textContent = "今天出行时，最早出发不能早于当前时间。";
        hint.hidden = false;
      }
    } else if (hint) {
      hint.textContent = "";
      hint.hidden = true;
    }
  }

  function updateSelectedDateText(form) {
    var dateInput = form.querySelector("[data-date-input]");
    var selectedText = form.querySelector("[data-selected-date-text]");
    if (dateInput && selectedText) {
      selectedText.textContent = dateInput.value ? dateInput.value.slice(5) : "请选择日期";
    }
  }

  function updateSelectedTimeText(form) {
    var earliestInput = form.querySelector("[data-earliest-input]");
    var selectedText = form.querySelector("[data-selected-time-text]");
    if (earliestInput && selectedText) {
      selectedText.textContent = earliestInput.value || "00:00";
    }
  }

  function setupTimePicker(form) {
    var layer = form.querySelector("[data-time-layer]");
    var picker = form.querySelector("[data-time-picker]");
    var openButton = form.querySelector("[data-time-open]");
    var earliestInput = form.querySelector("[data-earliest-input]");
    if (!layer || !picker || !openButton || !earliestInput) {
      return;
    }

    function parts() {
      var text = earliestInput.value || "00:00";
      var pieces = text.split(":");
      return {
        hour: Math.max(0, Math.min(23, parseInt(pieces[0] || "0", 10) || 0)),
        minute: Math.max(0, Math.min(59, parseInt(pieces[1] || "0", 10) || 0))
      };
    }

    function setTime(hour, minute) {
      earliestInput.value = pad(hour) + ":" + pad(minute);
      updateSelectedTimeText(form);
      syncEarliestGuard(form);
      renderTimePicker();
    }

    function renderColumn(type, max, selected) {
      var html = '<div class="time-column" data-time-column="' + type + '">';
      for (var value = 0; value <= max; value += 1) {
        html += '<button type="button" class="time-option' + (value === selected ? " is-selected" : "") + '" data-time-type="' + type + '" data-time-value="' + value + '">';
        html += '<strong>' + pad(value) + '</strong><span>' + (type === "hour" ? "\u70b9" : "\u5206") + '</span>';
        html += '</button>';
      }
      html += '</div>';
      return html;
    }

    function scrollSelectedIntoView() {
      picker.querySelectorAll(".time-option.is-selected").forEach(function (button) {
        button.scrollIntoView({ block: "center" });
      });
    }

    function renderTimePicker() {
      var current = parts();
      picker.innerHTML = renderColumn("hour", 23, current.hour) + renderColumn("minute", 59, current.minute);
      picker.querySelectorAll("[data-time-value]").forEach(function (button) {
        button.addEventListener("click", function () {
          var currentParts = parts();
          var value = parseInt(button.getAttribute("data-time-value"), 10);
          if (button.getAttribute("data-time-type") === "hour") {
            setTime(value, currentParts.minute);
          } else {
            setTime(currentParts.hour, value);
          }
        });
      });
      window.setTimeout(scrollSelectedIntoView, 0);
    }

    openButton.addEventListener("click", function () {
      renderTimePicker();
      layer.hidden = false;
    });
    layer.querySelectorAll("[data-time-close]").forEach(function (button) {
      button.addEventListener("click", function () {
        layer.hidden = true;
      });
    });
    updateSelectedTimeText(form);
  }

  function addMonths(date, offset) {
    return new Date(date.getFullYear(), date.getMonth() + offset, 1);
  }

  function monthTitle(date) {
    return date.getFullYear() + "年" + (date.getMonth() + 1) + "月";
  }

  function dateStatusText(dateText, todayText, availableSet) {
    if (!availableSet.has(dateText)) {
      return "";
    }
    if (dateText === todayText) {
      return "今天";
    }
    return "预约";
  }

  function setupCalendar(form) {
    var layer = form.querySelector("[data-calendar-layer]");
    var monthsTarget = form.querySelector("[data-calendar-months]");
    var dateInput = form.querySelector("[data-date-input]");
    var openButton = form.querySelector("[data-calendar-open]");
    if (!layer || !monthsTarget || !dateInput || !openButton) {
      return;
    }

    var availableDates = [];
    try {
      availableDates = JSON.parse(form.getAttribute("data-available-dates") || "[]");
    } catch (error) {
      availableDates = [];
    }
    var availableSet = new Set(availableDates);
    var today = new Date();
    var todayText = toDateText(today);
    var selected = parseLocalDate(dateInput.value) || today;
    var startMonth = new Date(today.getFullYear(), today.getMonth(), 1);
    var lastAvailable = parseLocalDate(availableDates[availableDates.length - 1]);
    var monthCount = 2;
    if (lastAvailable) {
      monthCount = Math.max(
        2,
        (lastAvailable.getFullYear() - startMonth.getFullYear()) * 12 + lastAvailable.getMonth() - startMonth.getMonth() + 1
      );
    }

    function renderCalendar() {
      var html = "";
      for (var index = 0; index < monthCount; index += 1) {
        var month = addMonths(startMonth, index);
        var first = new Date(month.getFullYear(), month.getMonth(), 1);
        var daysInMonth = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
        html += '<section class="calendar-month"><h3>' + monthTitle(month) + '</h3><div class="calendar-grid">';
        for (var blank = 0; blank < first.getDay(); blank += 1) {
          html += '<span class="calendar-day is-blank"></span>';
        }
        for (var day = 1; day <= daysInMonth; day += 1) {
          var date = new Date(month.getFullYear(), month.getMonth(), day);
          var dateText = toDateText(date);
          var enabled = availableSet.has(dateText);
          var selectedClass = dateText === dateInput.value ? " is-selected" : "";
          var disabledClass = enabled ? "" : " is-disabled";
          var status = dateStatusText(dateText, todayText, availableSet);
          html += '<button type="button" class="calendar-day' + selectedClass + disabledClass + '" data-calendar-date="' + dateText + '"' + (enabled ? "" : " disabled") + '>';
          html += '<strong>' + day + '</strong>';
          html += '<span>' + status + '</span>';
          html += '</button>';
        }
        html += '</div></section>';
      }
      monthsTarget.innerHTML = html;
      monthsTarget.querySelectorAll("[data-calendar-date]").forEach(function (button) {
        button.addEventListener("click", function () {
          dateInput.value = button.getAttribute("data-calendar-date");
          syncEarliestGuard(form);
          updateSelectedDateText(form);
          renderCalendar();
          layer.hidden = true;
        });
      });
    }

    openButton.addEventListener("click", function () {
      renderCalendar();
      layer.hidden = false;
    });
    layer.querySelectorAll("[data-calendar-close]").forEach(function (button) {
      button.addEventListener("click", function () {
        layer.hidden = true;
      });
    });
    updateSelectedDateText(form);
    renderCalendar();
  }

  function syncResultTopbarHeight() {
    var body = document.body;
    var topbar = document.querySelector(".result-topbar");
    if (!body || !topbar) {
      return;
    }
    var height = Math.ceil(topbar.getBoundingClientRect().height);
    if (height > 0) {
      body.style.setProperty("--result-topbar-height", height + "px");
    }
  }

  syncResultTopbarHeight();
  window.addEventListener("resize", syncResultTopbarHeight);
  window.addEventListener("load", syncResultTopbarHeight, { once: true });
  [80, 240, 600].forEach(function (delay) {
    window.setTimeout(syncResultTopbarHeight, delay);
  });

  var LAST_ROUTE_STATIONS_KEY = "trainseek:last-route-stations";

  function isHomeRouteForm(form) {
    return document.body.classList.contains("home-body") && form.classList.contains("home-ticket-form");
  }

  function saveLastRouteStations(form) {
    if (!form || !window.localStorage) {
      return;
    }
    var start = form.querySelector('input[name="start"]');
    var end = form.querySelector('input[name="end"]');
    var startValue = start && start.value ? start.value.trim() : "";
    var endValue = end && end.value ? end.value.trim() : "";
    if (!startValue || !endValue) {
      return;
    }
    try {
      localStorage.setItem(LAST_ROUTE_STATIONS_KEY, JSON.stringify({
        start: startValue,
        end: endValue
      }));
    } catch (error) {
      // Ignore private-mode or storage quota failures.
    }
  }

  function restoreLastRouteStations(form) {
    if (!isHomeRouteForm(form) || !window.localStorage) {
      return;
    }
    var start = form.querySelector('input[name="start"]');
    var end = form.querySelector('input[name="end"]');
    if (!start || !end || start.value.trim() || end.value.trim()) {
      return;
    }
    try {
      var saved = JSON.parse(localStorage.getItem(LAST_ROUTE_STATIONS_KEY) || "{}");
      if (saved.start) {
        start.value = saved.start;
      }
      if (saved.end) {
        end.value = saved.end;
      }
    } catch (error) {
      localStorage.removeItem(LAST_ROUTE_STATIONS_KEY);
    }
  }

  document.querySelectorAll(".js-route-form").forEach(function (form) {
    restoreLastRouteStations(form);
    syncEarliestGuard(form);
    updateSelectedDateText(form);
    updateSelectedTimeText(form);
    setupCalendar(form);
    setupTimePicker(form);
    form.addEventListener("submit", function (event) {
      setRouteOffset(form, 0);
      setSearchId(form, "");
      saveLastRouteStations(form);
      syncEarliestGuard(form);
      if (form.id === "resultQueryForm" && window.fetch) {
        event.preventDefault();
        refreshResultFragment(form, {
          updateStationControls: form.getAttribute("data-station-filters-dirty") === "1"
        }).then(function () {
          form.removeAttribute("data-station-filters-dirty");
        }).catch(function () {
          HTMLFormElement.prototype.submit.call(form);
        });
      }
    });
    form.querySelectorAll("[data-date-input]").forEach(function (input) {
      input.addEventListener("change", function () {
        syncEarliestGuard(form);
        updateSelectedDateText(form);
      });
    });
  });

  function autoGrowTextarea(textarea) {
    textarea.style.height = "auto";
    textarea.style.height = textarea.scrollHeight + "px";
  }

  document.querySelectorAll("textarea").forEach(function (textarea) {
    autoGrowTextarea(textarea);
    textarea.addEventListener("input", function () {
      autoGrowTextarea(textarea);
    });
  });

  document.querySelectorAll("[data-swap-stations]").forEach(function (button) {
    button.addEventListener("click", function () {
      var form = button.closest("form");
      if (!form) {
        return;
      }
      var start = form.querySelector('input[name="start"]');
      var end = form.querySelector('input[name="end"]');
      if (!start || !end) {
        return;
      }
      var value = start.value;
      start.value = end.value;
      end.value = value;
      saveLastRouteStations(form);
    });
  });

  document.querySelectorAll("[data-result-swap-stations]").forEach(function (button) {
    button.addEventListener("click", function () {
      var form = document.getElementById("resultQueryForm");
      if (!form || !window.URLSearchParams || !window.fetch) {
        return;
      }
      var start = form.querySelector('input[name="start"]');
      var end = form.querySelector('input[name="end"]');
      if (!start || !end) {
        return;
      }
      var oldStart = start.value;
      start.value = end.value;
      end.value = oldStart;
      setRouteOffset(form, 0);
      setSearchId(form, "");
      saveLastRouteStations(form);
      setStationFilterPresence(form, "");
      form.querySelectorAll('input[name="start_station_filter"], input[name="end_station_filter"]').forEach(function (input) {
        input.checked = false;
      });

      var startTitle = document.querySelector("[data-result-title-start]");
      var endTitle = document.querySelector("[data-result-title-end]");
      if (startTitle) {
        startTitle.textContent = start.value || "出发地";
      }
      if (endTitle) {
        endTitle.textContent = end.value || "目的地";
      }

      refreshResultFragment(form, { updateStationControls: true }).then(function () {
        setStationFilterPresence(form, "1");
      }).catch(function () {
        form.submit();
      });
    });
  });

  function routeFormQuery(form) {
    var data = new FormData(form);
    if (!data.get("start_station_filter_present")) {
      data.delete("start_station_filter_present");
      data.delete("start_station_filter");
    }
    if (!data.get("end_station_filter_present")) {
      data.delete("end_station_filter_present");
      data.delete("end_station_filter");
    }
    return new URLSearchParams(data).toString();
  }

  function setStationFilterPresence(form, value) {
    ["start_station_filter_present", "end_station_filter_present"].forEach(function (name) {
      var input = form && form.querySelector('input[name="' + name + '"]');
      if (input) {
        input.value = value;
      }
    });
  }

  function setRouteOffset(form, offset) {
    var input = form && form.querySelector("[data-route-offset-input]");
    if (input) {
      input.value = String(Math.max(0, Number(offset) || 0));
    }
  }

  function setSearchId(form, searchId) {
    var input = form && form.querySelector("[data-search-id-input]");
    if (input) {
      input.value = searchId || "";
    }
  }

  // Purchasable-route module: candidate routes are verified in small serial
  // live-ticket batches before any route card is released to the user.
  var TICKET_BATCH_SIZE = 10;
  var TICKET_BATCH_MAX_LEGS = 8;
  var TICKET_BATCH_TIMEOUT_MS = 20000;
  var INITIAL_ROUTE_RELEASE_MS = 5000;
  var availabilityDiscovery = null;
  var availabilityGeneration = 0;
  var AVAILABLE_ROUTE_PAGE_SIZE = 10;

  function ticketTravelDate() {
    var form = document.getElementById("resultQueryForm");
    var input = form && form.querySelector("[data-date-input]");
    return input ? input.value : "";
  }

  function setTicketSummary(card, text, status) {
    var summary = card && card.querySelector("[data-ticket-summary]");
    var priceBlock = card && card.querySelector("[data-ticket-price-block]");
    if (!summary || !priceBlock) {
      return;
    }
    var statusClasses = ["is-loading", "is-available", "is-partial", "is-waitlist", "is-unavailable", "is-not_on_sale", "is-not_found", "is-unknown"];
    statusClasses.forEach(function (className) {
      summary.classList.remove(className);
      priceBlock.classList.remove(className);
    });
    var statusClass = "is-" + (status || "unknown");
    summary.classList.add(statusClass);
    priceBlock.classList.add(statusClass);
    var price = priceBlock.querySelector("[data-ticket-total-price]");
    var suffix = priceBlock.querySelector("[data-ticket-price-suffix]");
    var note = priceBlock.querySelector("[data-ticket-price-note]");
    if (price) {
      price.textContent = "--";
    }
    if (suffix) {
      suffix.textContent = "";
    }
    if (note) {
      note.textContent = text;
    }
    if (status === "loading" && summary.querySelector(".ticket-segment-summary")) {
      summary.querySelectorAll(".ticket-segment-summary em").forEach(function (item) {
        item.textContent = text === "余票待查询" ? "待查询" : "查询中";
      });
      return;
    }
    while (summary.firstChild) {
      summary.removeChild(summary.firstChild);
    }
    appendTextElement(summary, "span", text, "ticket-summary-placeholder");
  }

  function preferredTicketSeat(leg) {
    var seats = Array.isArray(leg && leg.seats) ? leg.seats.slice() : [];
    var seatPriority = [
      "second_class", "hard_seat", "soft_seat", "first_class",
      "hard_sleeper", "soft_sleeper", "business_class",
      "premium_class", "premium_soft_sleeper", "moving_sleeper",
      "no_seat", "other"
    ];
    var statePriority = { available: 0, waitlist: 1, unknown: 2, unavailable: 3 };
    seats.sort(function (left, right) {
      var leftState = Object.prototype.hasOwnProperty.call(statePriority, left.state) ? statePriority[left.state] : 2;
      var rightState = Object.prototype.hasOwnProperty.call(statePriority, right.state) ? statePriority[right.state] : 2;
      if (leftState !== rightState) {
        return leftState - rightState;
      }
      var leftSeat = seatPriority.indexOf(left.seat_key);
      var rightSeat = seatPriority.indexOf(right.seat_key);
      return (leftSeat < 0 ? 99 : leftSeat) - (rightSeat < 0 ? 99 : rightSeat);
    });
    return seats[0] || null;
  }

  function renderTicketCardSummary(card, result) {
    var summary = card && card.querySelector("[data-ticket-summary]");
    var priceBlock = card && card.querySelector("[data-ticket-price-block]");
    if (!summary || !priceBlock || !result) {
      return;
    }
    setTicketSummary(card, result.status_text || "票务暂不可用", result.status || "unknown");
    var price = priceBlock.querySelector("[data-ticket-total-price]");
    var suffix = priceBlock.querySelector("[data-ticket-price-suffix]");
    var note = priceBlock.querySelector("[data-ticket-price-note]");
    if (price && result.total_price_text) {
      price.textContent = result.total_price_text;
    }
    if (suffix) {
      suffix.textContent = result.total_price_text ? "起" : "";
    }
    if (note) {
      note.textContent = compactTicketStatus(result);
    }

    while (summary.firstChild) {
      summary.removeChild(summary.firstChild);
    }
    var legs = Array.isArray(result.legs) ? result.legs : [];
    if (!legs.length) {
      appendTextElement(summary, "span", result.status_text || "票务暂不可用", "ticket-summary-placeholder");
      return;
    }
    legs.forEach(function (leg, index) {
      var segment = document.createElement("span");
      segment.className = "ticket-segment-summary is-" + (leg.status || "unknown");
      appendTextElement(segment, "i", String(index + 1), "ticket-segment-index");
      appendTextElement(segment, "strong", leg.sellable_train_code || leg.train_code || "未匹配");
      var seat = preferredTicketSeat(leg);
      if (seat) {
        appendTextElement(segment, "span", seat.seat_name || "席别");
        appendTextElement(segment, "em", ticketInventoryText(seat.inventory));
      } else {
        appendTextElement(segment, "em", leg.status_text || "票务暂不可用");
      }
      summary.appendChild(segment);
    });
  }

  function ticketInventoryText(value) {
    var text = String(value || "--");
    if (text === "有") {
      return "有票";
    }
    if (text === "无") {
      return "无票";
    }
    return /^\d+$/.test(text) ? text + "张" : text;
  }

  function compactTicketStatus(result) {
    var statusText = {
      available: "全程有票",
      partial: "部分无票",
      waitlist: "可候补",
      unavailable: "无票",
      not_on_sale: "未开售",
      not_found: "暂无可售",
      unknown: "票务未知"
    };
    return statusText[result && result.status] || (result && result.status_text) || "票务暂不可用";
  }

  function appendTextElement(parent, tagName, text, className) {
    var element = document.createElement(tagName);
    if (className) {
      element.className = className;
    }
    element.textContent = text;
    parent.appendChild(element);
    return element;
  }

  function ticketVariantPriceText(ticket) {
    return ticket && ticket.total_price_text ? ticket.total_price_text : "价格获取中";
  }

  function ticketVariantRouteText(variant, ticket) {
    var variantLegs = Array.isArray(variant && variant.legs) ? variant.legs : [];
    var ticketLegs = Array.isArray(ticket && ticket.legs) ? ticket.legs : [];
    return variantLegs.map(function (leg, index) {
      var ticketLeg = ticketLegs[index] || {};
      var code = ticketLeg.sellable_train_code || ticketLeg.train_code || leg.train_code_alias_text || leg.train_code || "未匹配车次";
      return code + " " + (leg.from_station || ticketLeg.from_station || "") + " → " + (leg.to_station || ticketLeg.to_station || "");
    }).join("　/　");
  }

  function appendTicketVariantLeg(parent, variantLeg, ticketLeg, index, transfer) {
    if (index > 0 && transfer) {
      var transferRow = document.createElement("div");
      transferRow.className = "ticket-variant-transfer";
      appendTextElement(transferRow, "strong", transfer.station || variantLeg.from_station || "换乘站");
      appendTextElement(transferRow, "span", transfer.wait_text ? "换乘等待 " + transfer.wait_text : "同站换乘");
      parent.appendChild(transferRow);
    }

    var row = document.createElement("div");
    row.className = "ticket-leg-row";
    var heading = document.createElement("div");
    heading.className = "ticket-leg-heading";
    var sellableCode = ticketLeg.sellable_train_code || ticketLeg.train_code || variantLeg.train_code_alias_text || variantLeg.train_code || "未匹配车次";
    appendTextElement(heading, "strong", sellableCode);
    appendTextElement(
      heading,
      "span",
      (variantLeg.from_station || ticketLeg.from_station || "") + " → " +
        (variantLeg.to_station || ticketLeg.to_station || "") +
        (ticketLeg.travel_date ? " · " + ticketLeg.travel_date.slice(5) : "")
    );
    row.appendChild(heading);

    var seats = document.createElement("div");
    seats.className = "ticket-seat-list";
    if (Array.isArray(ticketLeg.seats) && ticketLeg.seats.length) {
      ticketLeg.seats.forEach(function (seat) {
        var item = document.createElement("span");
        item.className = "ticket-seat-item is-" + (seat.state || "unknown");
        appendTextElement(item, "strong", seat.seat_name || "席别");
        appendTextElement(item, "span", ticketInventoryText(seat.inventory));
        if (seat.price_text) {
          appendTextElement(item, "em", seat.price_text);
        }
        seats.appendChild(item);
      });
    } else {
      appendTextElement(seats, "span", ticketLeg.status_text || "票价获取中", "ticket-seat-empty");
    }
    row.appendChild(seats);
    parent.appendChild(row);
  }

  function renderRouteTicketDetail(card) {
    var detail = card && card.querySelector("[data-route-detail]");
    var result = card && card._ticketData;
    if (!detail || !result || detail.getAttribute("data-loaded") !== "1") {
      return;
    }
    var previous = detail.querySelector(".route-ticket-detail");
    if (previous) {
      previous.remove();
    }

    var section = document.createElement("section");
    section.className = "route-ticket-detail";
    var header = document.createElement("header");
    appendTextElement(header, "strong", "可购换乘方案");
    var queriedTime = String(result.queried_at || "").slice(11, 16);
    appendTextElement(header, "span", "12306" + (queriedTime ? " · " + queriedTime : ""));
    section.appendChild(header);

    var availableVariants = Array.isArray(card._availableTicketVariants) && card._availableTicketVariants.length
      ? card._availableTicketVariants
      : [{ variant: { variant_index: 1, legs: result.legs || [], transfers: [] }, ticket: result }];
    availableVariants.forEach(function (entry, variantIndex) {
      var variant = entry.variant || {};
      var ticket = entry.ticket || {};
      var variantBlock = document.createElement("article");
      variantBlock.className = "ticket-variant-block" + (variantIndex === 0 ? " is-lowest" : "");

      var variantHead = document.createElement("div");
      variantHead.className = "ticket-variant-head";
      appendTextElement(variantHead, "strong", "方案 " + (variantIndex + 1));
      if (variantIndex === 0 && availableVariants.length > 1) {
        appendTextElement(variantHead, "span", "最低价", "ticket-lowest-badge");
      }
      appendTextElement(variantHead, "em", ticketVariantPriceText(ticket));
      variantBlock.appendChild(variantHead);

      appendTextElement(variantBlock, "p", ticketVariantRouteText(variant, ticket), "ticket-variant-route");
      var variantLegs = Array.isArray(variant.legs) && variant.legs.length ? variant.legs : (ticket.legs || []);
      var ticketLegs = Array.isArray(ticket.legs) ? ticket.legs : [];
      var transfers = Array.isArray(variant.transfers) ? variant.transfers : [];
      variantLegs.forEach(function (variantLeg, legIndex) {
        appendTicketVariantLeg(variantBlock, variantLeg || {}, ticketLegs[legIndex] || {}, legIndex, transfers[legIndex - 1]);
      });
      section.appendChild(variantBlock);
    });
    appendTextElement(section, "p", "余票与票价以12306提交订单时为准。", "ticket-source-note");
    detail.insertBefore(section, detail.firstChild);
  }

  // Purchasable-route discovery module:
  // Candidate timetable cards stay detached from the DOM. The browser submits
  // grouped booking variants in small live-ticket batches and only releases a
  // card when at least one variant is fully available.
  function stopAvailableRouteDiscovery() {
    availabilityGeneration += 1;
    if (availabilityDiscovery) {
      availabilityDiscovery.stopped = true;
      if (availabilityDiscovery.slowTimer) {
        window.clearTimeout(availabilityDiscovery.slowTimer);
      }
      if (availabilityDiscovery.controller) {
        availabilityDiscovery.controller.abort();
      }
    }
    availabilityDiscovery = null;
  }

  function availabilityElements(state) {
    return {
      statusShell: state.dynamic.querySelector("[data-result-list-status]"),
      status: state.dynamic.querySelector("[data-availability-status]"),
      more: state.dynamic.querySelector("[data-available-more]"),
      loading: state.dynamic.querySelector("[data-availability-loading]"),
      done: state.dynamic.querySelector("[data-availability-done]")
    };
  }

  function updateAvailabilityControls(state) {
    if (!state || state.stopped) {
      return;
    }
    var elements = availabilityElements(state);
    if (!state.initialShown) {
      if (elements.statusShell) {
        elements.statusShell.hidden = false;
      }
      if (elements.status) {
        elements.status.textContent = state.serviceError || (state.slow ? "12306响应较慢，仍在查询" : "正在查找全程有票路线");
      }
      if (elements.more) {
        elements.more.hidden = true;
      }
      if (elements.loading) {
        elements.loading.hidden = Boolean(state.serviceError);
      }
      if (elements.done) {
        elements.done.hidden = true;
      }
      return;
    }

    if (elements.statusShell) {
      elements.statusShell.hidden = true;
    }
    if (state.serviceError) {
      if (elements.more) {
        elements.more.hidden = true;
      }
      if (elements.loading) {
        elements.loading.hidden = false;
        elements.loading.textContent = state.serviceError;
      }
      if (elements.done) {
        elements.done.hidden = true;
      }
      return;
    }

    var completelyDone = state.exhausted && state.readyCards.length === 0;
    if (elements.done) {
      elements.done.hidden = !completelyDone;
    }
    if (elements.more) {
      elements.more.hidden = completelyDone || state.userRequested;
      elements.more.disabled = false;
      elements.more.textContent = "展开更多";
    }
    if (elements.loading) {
      elements.loading.hidden = !state.userRequested;
      elements.loading.textContent = "正在获取实时余票与票价...";
    }
  }

  function parseAvailabilityGroup(card, state) {
    var script = card && card.querySelector(".route-payload");
    if (!script) {
      return null;
    }
    try {
      var payload = JSON.parse(script.textContent || "{}");
      var variants = Array.isArray(payload.booking_variants) && payload.booking_variants.length
        ? payload.booking_variants
        : [{ variant_index: 1, legs: payload.legs || [], transfers: [] }];
      variants = variants.filter(function (variant) {
        return variant && Array.isArray(variant.legs) && variant.legs.length;
      });
      if (!variants.length) {
        return null;
      }
      state.groupCounter += 1;
      return {
        order: state.groupCounter,
        card: card,
        payload: payload,
        variants: variants,
        nextVariantIndex: 0,
        results: [],
        allScheduled: false,
        finalized: false
      };
    } catch (error) {
      return null;
    }
  }

  function availabilityCandidateQuery(state) {
    var params = new URLSearchParams(routeFormQuery(state.form));
    params.set("offset", String(state.candidateOffset));
    params.set("search_id", state.searchId || "");
    return params.toString();
  }

  function fetchMoreAvailabilityCandidates(state) {
    if (!state.hasMoreCandidates || state.stopped) {
      return Promise.resolve(false);
    }
    var controller = window.AbortController ? new AbortController() : null;
    state.controller = controller;
    return fetch("/api/search_more?" + availabilityCandidateQuery(state), {
      headers: { "X-Requested-With": "fetch" },
      signal: controller ? controller.signal : undefined
    })
      .then(function (response) {
        return response.json().then(function (data) {
          if (!response.ok || !data.ok) {
            throw new Error(data.error || "candidate loading failed");
          }
          return data;
        });
      })
      .then(function (data) {
        if (state.stopped || state.generation !== availabilityGeneration) {
          return false;
        }
        var template = document.createElement("template");
        template.innerHTML = data.html || "";
        var cards = Array.from(template.content.querySelectorAll(".route-card"));
        cards.forEach(function (card) {
          state.candidateCards.push(card);
        });
        state.candidateOffset = Number(data.returned_count) || (state.candidateOffset + cards.length);
        state.hasMoreCandidates = Boolean(data.has_more);
        if (data.search_id) {
          state.searchId = data.search_id;
          setSearchId(state.form, data.search_id);
        }
        if (!cards.length && !state.hasMoreCandidates) {
          state.exhausted = true;
        }
        return cards.length > 0;
      })
      .finally(function () {
        if (state.controller === controller) {
          state.controller = null;
        }
      });
  }

  function nextAvailabilityVariantBatch(state) {
    var tasks = [];
    var batchLegCount = 0;

    function fillTasks() {
      while (tasks.length < TICKET_BATCH_SIZE && !state.stopped) {
        if (!state.activeGroup) {
          var card = state.candidateCards.shift();
          if (!card) {
            break;
          }
          state.activeGroup = parseAvailabilityGroup(card, state);
          if (!state.activeGroup) {
            continue;
          }
          state.groupsInProgress.push(state.activeGroup);
        }
        var group = state.activeGroup;
        while (group.nextVariantIndex < group.variants.length && tasks.length < TICKET_BATCH_SIZE) {
          var variantIndex = group.nextVariantIndex;
          var variant = group.variants[variantIndex];
          var variantLegCount = Math.max(1, Array.isArray(variant.legs) ? variant.legs.length : 0);
          if (tasks.length && batchLegCount + variantLegCount > TICKET_BATCH_MAX_LEGS) {
            return tasks;
          }
          group.nextVariantIndex += 1;
          batchLegCount += variantLegCount;
          tasks.push({
            group: group,
            variant: variant,
            route_id: "av-" + state.generation + "-" + group.order + "-" + (variantIndex + 1),
            legs: variant.legs
          });
        }
        if (group.nextVariantIndex >= group.variants.length) {
          group.allScheduled = true;
          state.activeGroup = null;
        }
      }
      return tasks;
    }

    fillTasks();
    if (tasks.length || state.stopped) {
      return Promise.resolve(tasks);
    }
    if (!state.hasMoreCandidates) {
      state.exhausted = true;
      return Promise.resolve(tasks);
    }
    return fetchMoreAvailabilityCandidates(state).then(function () {
      return fillTasks();
    });
  }

  function availabilityVariantSort(left, right) {
    var leftPrice = left.ticket.total_price_cents;
    var rightPrice = right.ticket.total_price_cents;
    if (leftPrice == null && rightPrice != null) {
      return 1;
    }
    if (leftPrice != null && rightPrice == null) {
      return -1;
    }
    if (leftPrice != null && rightPrice != null && leftPrice !== rightPrice) {
      return leftPrice - rightPrice;
    }
    return Number(left.variant.variant_index || 0) - Number(right.variant.variant_index || 0);
  }

  function hydrateAvailableRouteCard(group, availableVariants) {
    availableVariants.sort(availabilityVariantSort);
    var selected = availableVariants[0];
    var card = group.card;
    var ticketResult = selected.ticket;
    card._ticketData = ticketResult;
    card._availableTicketVariants = availableVariants;
    card.setAttribute("data-ticket-state", "loaded");
    card.removeAttribute("data-availability-candidate");
    renderTicketCardSummary(card, ticketResult);

    var payload = group.payload;
    payload.legs = selected.variant.legs;
    payload.booking_variants = availableVariants.map(function (entry, index) {
      return Object.assign({}, entry.variant, {
        variant_index: index + 1,
        total_price_text: entry.ticket.total_price_text || "",
        ticket_status: "available",
        sellable_train_codes: (entry.ticket.legs || []).map(function (leg) {
          return leg.sellable_train_code || leg.train_code || "";
        })
      });
    });
    var script = card.querySelector(".route-payload");
    if (script) {
      script.textContent = JSON.stringify(payload);
    }

    var waits = card.querySelector(".route-transfer-waits");
    if (waits) {
      while (waits.firstChild) {
        waits.removeChild(waits.firstChild);
      }
      var transfers = selected.variant.transfers || [];
      if (transfers.length) {
        transfers.forEach(function (transfer) {
          appendTextElement(waits, "span", "停" + (transfer.wait_text || ""));
        });
      } else {
        appendTextElement(waits, "span", "直达");
      }
    }
    var cue = card.querySelector(".route-variant-cue");
    if (cue) {
      cue.hidden = availableVariants.length <= 1;
      cue.textContent = "含 " + availableVariants.length + " 个可购方案";
    }
    return card;
  }

  function finalizeAvailabilityGroups(state) {
    var remaining = [];
    state.groupsInProgress
      .sort(function (left, right) { return left.order - right.order; })
      .forEach(function (group) {
        if (!group.allScheduled || group.results.length < group.variants.length) {
          remaining.push(group);
          return;
        }
        group.finalized = true;
        var availableVariants = group.results.filter(function (entry) {
          return entry.ticket && entry.ticket.status === "available";
        });
        if (availableVariants.length) {
          state.readyCards.push(hydrateAvailableRouteCard(group, availableVariants));
        }
      });
    state.groupsInProgress = remaining;
  }

  function queryAvailabilityVariantBatch(state, tasks) {
    var controller = window.AbortController ? new AbortController() : null;
    var requestTimedOut = false;
    var timeoutId = controller ? window.setTimeout(function () {
      requestTimedOut = true;
      controller.abort();
    }, TICKET_BATCH_TIMEOUT_MS) : null;
    state.controller = controller;
    return fetch("/api/tickets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      cache: "no-store",
      signal: controller ? controller.signal : undefined,
      body: JSON.stringify({
        depart_date: ticketTravelDate(),
        available_only: true,
        routes: tasks.map(function (task) {
          return { route_id: task.route_id, legs: task.legs };
        })
      })
    })
      .then(function (response) {
        return response.json().then(function (data) {
          if (!response.ok) {
            throw new Error(data.error || "ticket availability failed");
          }
          return data;
        });
      })
      .then(function (data) {
        var byId = {};
        (data.routes || []).forEach(function (ticket) {
          ticket.queried_at = data.queried_at || "";
          byId[ticket.route_id] = ticket;
        });
        var failedCount = 0;
        tasks.forEach(function (task) {
          var ticket = byId[task.route_id] || { status: "unknown", status_text: "票务暂不可用", legs: [] };
          if (ticket.status === "unknown") {
            failedCount += 1;
          }
          task.group.results.push({ variant: task.variant, ticket: ticket });
        });
        state.failedBatches = failedCount === tasks.length ? state.failedBatches + 1 : 0;
        if (state.failedBatches >= 2) {
          state.serviceError = "实时余票服务暂不可用";
        }
        finalizeAvailabilityGroups(state);
      })
      .catch(function (error) {
        if (requestTimedOut) {
          var timeoutError = new Error("12306 ticket request timed out");
          timeoutError.name = "TicketTimeoutError";
          throw timeoutError;
        }
        throw error;
      })
      .finally(function () {
        if (timeoutId) {
          window.clearTimeout(timeoutId);
        }
        if (state.controller === controller) {
          state.controller = null;
        }
      });
  }

  function appendAvailableRoutePage(state) {
    var cards = state.readyCards.splice(0, AVAILABLE_ROUTE_PAGE_SIZE);
    cards.forEach(function (card) {
      card.hidden = false;
      state.list.appendChild(card);
    });
    if (cards.length) {
      state.initialShown = true;
      state.userRequested = false;
      if (state.slowTimer) {
        window.clearTimeout(state.slowTimer);
        state.slowTimer = null;
      }
    }
    updateAvailabilityControls(state);
    if (!state.exhausted && !state.serviceError && !document.hidden) {
      window.setTimeout(function () { fillAvailableRouteBuffer(state); }, 0);
    }
  }

  function settleAvailabilityDiscovery(state) {
    if (state.stopped || state.generation !== availabilityGeneration) {
      return;
    }
    var bufferReady = state.readyCards.length >= AVAILABLE_ROUTE_PAGE_SIZE;
    var initialWaitExpired = Date.now() - state.startedAt >= INITIAL_ROUTE_RELEASE_MS;
    var partialInitialReady = initialWaitExpired && state.readyCards.length > 0;
    if (!state.initialShown && (bufferReady || partialInitialReady || state.exhausted || state.serviceError)) {
      if (state.readyCards.length) {
        appendAvailableRoutePage(state);
      } else {
        state.initialShown = false;
        state.serviceError = state.serviceError || "当前没有全程有票路线";
        updateAvailabilityControls(state);
      }
      return;
    }
    if (state.initialShown && state.userRequested && (bufferReady || state.exhausted || state.serviceError)) {
      if (state.readyCards.length) {
        appendAvailableRoutePage(state);
      } else {
        state.userRequested = false;
        updateAvailabilityControls(state);
      }
      return;
    }
    updateAvailabilityControls(state);
  }

  function fillAvailableRouteBuffer(state) {
    if (!state || state.stopped || state.scanning || state.serviceError || document.hidden || state.readyCards.length >= AVAILABLE_ROUTE_PAGE_SIZE) {
      updateAvailabilityControls(state);
      return;
    }
    state.scanning = true;

    function scanNext() {
      if (state.stopped || state.generation !== availabilityGeneration || state.serviceError || document.hidden || state.readyCards.length >= AVAILABLE_ROUTE_PAGE_SIZE) {
        return Promise.resolve();
      }
      return nextAvailabilityVariantBatch(state).then(function (tasks) {
        if (!tasks.length) {
          state.exhausted = true;
          return;
        }
        return queryAvailabilityVariantBatch(state, tasks).then(scanNext);
      });
    }

    scanNext()
      .catch(function (error) {
        if (error && error.name === "TicketTimeoutError") {
          state.serviceError = "12306响应超时，请重新查询";
        } else if (!error || error.name !== "AbortError") {
          state.serviceError = "实时余票服务暂不可用";
        }
      })
      .finally(function () {
        state.scanning = false;
        settleAvailabilityDiscovery(state);
      });
  }

  function startAvailableRouteDiscovery(form, data) {
    var dynamic = document.querySelector("[data-result-dynamic]");
    var list = dynamic && dynamic.querySelector("[data-route-list]");
    if (!dynamic || !list) {
      return;
    }
    stopAvailableRouteDiscovery();
    var initialCards = Array.from(list.querySelectorAll(".route-card"));
    initialCards.forEach(function (card) { card.remove(); });
    var state = {
      generation: availabilityGeneration,
      startedAt: Date.now(),
      stopped: false,
      form: form,
      dynamic: dynamic,
      list: list,
      searchId: data.search_id || "",
      candidateCards: initialCards,
      candidateOffset: Number(data.returned_count) || initialCards.length,
      hasMoreCandidates: Boolean(data.has_more),
      exhausted: !data.has_more && initialCards.length === 0,
      activeGroup: null,
      groupsInProgress: [],
      readyCards: [],
      groupCounter: 0,
      scanning: false,
      initialShown: false,
      userRequested: false,
      serviceError: "",
      failedBatches: 0,
      slow: false,
      slowTimer: null,
      controller: null
    };
    availabilityDiscovery = state;
    state.slowTimer = window.setTimeout(function () {
      if (!state.stopped && !state.initialShown && state.generation === availabilityGeneration) {
        state.slow = true;
        updateAvailabilityControls(state);
      }
    }, INITIAL_ROUTE_RELEASE_MS);
    updateAvailabilityControls(state);
    fillAvailableRouteBuffer(state);
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-available-more]");
    if (!button || !availabilityDiscovery) {
      return;
    }
    var state = availabilityDiscovery;
    state.userRequested = true;
    if (state.readyCards.length >= AVAILABLE_ROUTE_PAGE_SIZE || state.exhausted) {
      appendAvailableRoutePage(state);
    } else {
      updateAvailabilityControls(state);
      fillAvailableRouteBuffer(state);
    }
  });

  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && availabilityDiscovery) {
      fillAvailableRouteBuffer(availabilityDiscovery);
    }
  });

  function refreshResultFragment(form, options) {
    var dynamic = document.querySelector("[data-result-dynamic]");
    if (!dynamic || !window.fetch || !window.URLSearchParams || !window.FormData) {
      return Promise.reject(new Error("fragment refresh unavailable"));
    }
    var settings = options || {};
    syncEarliestGuard(form);
    var query = routeFormQuery(form);
    stopAvailableRouteDiscovery();
    dynamic.classList.add("is-loading");
    return fetch("/api/search_fragment?" + query, {
      headers: { "X-Requested-With": "fetch" }
    })
      .then(function (response) {
        return response.json().then(function (data) {
          data.httpOk = response.ok;
          return data;
        });
      })
      .then(function (data) {
        if (data.html) {
          dynamic.innerHTML = data.html;
        }
        if (settings.updateStationControls && data.station_controls_html) {
          var stationControls = document.querySelector("[data-station-controls]");
          if (stationControls) {
            stationControls.innerHTML = data.station_controls_html;
            syncAllStationSelectAll();
            setStationFilterPresence(form, "1");
          }
        }
        if (typeof data.search_id !== "undefined") {
          setSearchId(form, data.search_id);
        }
        startAvailableRouteDiscovery(form, data);
        if (window.history && window.history.pushState) {
          history.pushState(null, "", (form.getAttribute("action") || "/results") + "?" + query);
        }
        return data;
      })
      .finally(function () {
        dynamic.classList.remove("is-loading");
      });
  }

  function autoLoadResultsIfNeeded() {
    var dynamic = document.querySelector("[data-result-dynamic][data-auto-load-results='1']");
    var form = document.getElementById("resultQueryForm");
    if (!dynamic || !form) {
      return;
    }
    dynamic.setAttribute("data-auto-load-results", "0");
    setRouteOffset(form, 0);
    refreshResultFragment(form).catch(function () {
      dynamic.innerHTML = '<section class="notice">路线加载失败，请点击重新查询。</section>';
    });
  }

  autoLoadResultsIfNeeded();

  document.querySelectorAll("[data-date-option]").forEach(function (button) {
    button.addEventListener("click", function () {
      var form = button.closest("form");
      var dateInput = form && form.querySelector("[data-date-input]");
      if (!form || !dateInput) {
        return;
      }
      dateInput.value = button.getAttribute("data-date-option");
      setRouteOffset(form, 0);
      setSearchId(form, "");
      document.querySelectorAll("[data-date-option]").forEach(function (item) {
        item.classList.toggle("is-active", item === button);
      });
      refreshResultFragment(form).catch(function () {
        form.submit();
      });
      var strip = button.closest(".date-strip");
      if (strip) {
        centerActiveDatePill(strip, "smooth");
      }
    });
  });

  function centerActiveDatePill(strip, behavior) {
    var active = strip && strip.querySelector(".date-pill.is-active");
    if (!strip || !active) {
      return;
    }
    var stripRect = strip.getBoundingClientRect();
    var activeRect = active.getBoundingClientRect();
    var targetLeft = strip.scrollLeft + (activeRect.left + activeRect.width / 2) - (stripRect.left + stripRect.width / 2);
    strip.scrollTo({
      left: Math.max(0, targetLeft),
      behavior: behavior || "auto"
    });
  }

  document.querySelectorAll(".date-strip").forEach(function (strip) {
    centerActiveDatePill(strip, "auto");
    [0, 80, 240].forEach(function (delay) {
      window.setTimeout(function () {
        centerActiveDatePill(strip, "auto");
      }, delay);
    });
    window.addEventListener("load", function () {
      centerActiveDatePill(strip, "auto");
    }, { once: true });
    strip.addEventListener("wheel", function (event) {
      if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) {
        return;
      }
      strip.scrollLeft += event.deltaY;
      event.preventDefault();
    }, { passive: false });
  });

  document.querySelectorAll("[data-date-scroll]").forEach(function (button) {
    button.addEventListener("click", function () {
      var shell = button.closest(".date-strip-shell");
      var strip = shell && shell.querySelector(".date-strip");
      if (!strip) {
        return;
      }
      var direction = Number(button.getAttribute("data-date-scroll")) || 1;
      strip.scrollBy({
        left: strip.clientWidth * 0.72 * direction,
        behavior: "smooth"
      });
    });
  });

  document.querySelectorAll("[data-result-filter-toggle]").forEach(function (button) {
    var initialForm = button.closest(".result-query-form");
    var initialText = button.querySelector("[data-result-filter-toggle-text]");
    var initialCollapsed = initialForm && initialForm.classList.contains("is-filter-collapsed");
    button.setAttribute("aria-expanded", initialCollapsed ? "false" : "true");
    if (initialText) {
      initialText.textContent = initialCollapsed ? "展开筛选" : "收起筛选";
    }
    button.addEventListener("click", function () {
      var form = button.closest(".result-query-form");
      var text = button.querySelector("[data-result-filter-toggle-text]");
      if (!form) {
        return;
      }
      var collapsed = form.classList.toggle("is-filter-collapsed");
      button.setAttribute("aria-expanded", collapsed ? "false" : "true");
      if (text) {
        text.textContent = collapsed ? "展开筛选" : "收起筛选";
      }
    });
  });

  document.querySelectorAll("[data-auto-submit]").forEach(function (control) {
    control.addEventListener("change", function () {
      var formId = control.getAttribute("form");
      var form = formId ? document.getElementById(formId) : control.closest("form");
      if (form) {
        form.submit();
      }
    });
  });

  document.querySelectorAll("[data-route-limit-open]").forEach(function (button) {
    button.addEventListener("click", function () {
      var card = button.closest(".route-limit-card");
      var menu = card && card.querySelector("[data-route-limit-menu]");
      if (!menu) {
        return;
      }
      menu.hidden = !menu.hidden;
    });
  });

  document.querySelectorAll("[data-route-limit-value]").forEach(function (button) {
    button.addEventListener("click", function () {
      var card = button.closest(".route-limit-card");
      var input = card && card.querySelector("[data-route-limit-input]");
      var text = card && card.querySelector("[data-route-limit-text]");
      var menu = card && card.querySelector("[data-route-limit-menu]");
      var value = button.getAttribute("data-route-limit-value");
      var formId = input && input.getAttribute("form");
      var form = formId ? document.getElementById(formId) : button.closest("form");
      if (!input || !value) {
        return;
      }
      input.value = value;
      if (text) {
        text.textContent = value === "all" ? "全部" : value + "条";
      }
      if (menu) {
        menu.hidden = true;
      }
      if (form) {
        refreshResultFragment(form).catch(function () {
          form.submit();
        });
      }
    });
  });

  document.addEventListener("click", function (event) {
    var button = event.target.closest(".route-toggle");
    if (!button) {
      return;
    }
    var card = button.closest(".route-card");
    if (!card) {
      return;
    }
    var expanded = button.getAttribute("aria-expanded") === "true";
    button.setAttribute("aria-expanded", expanded ? "false" : "true");
    card.classList.toggle("is-open", !expanded);
    if (!expanded) {
      loadRouteDetail(card);
    }
  });

  function loadRouteDetail(card) {
    var detail = card && card.querySelector("[data-route-detail]");
    var payloadScript = card && card.querySelector(".route-payload");
    var form = document.getElementById("resultQueryForm");
    var dateInput = form && form.querySelector("[data-date-input]");
    if (!detail || !payloadScript || detail.getAttribute("data-loaded") === "1" || detail.getAttribute("data-loading") === "1") {
      return;
    }
    var route;
    try {
      route = JSON.parse(payloadScript.textContent || "{}");
    } catch (error) {
      detail.innerHTML = '<p class="detail-empty">路线详情数据解析失败。</p>';
      return;
    }
    detail.setAttribute("data-loading", "1");
    detail.innerHTML = '<p class="detail-empty">正在加载详细运行路线图...</p>';
    fetch("/api/route_detail", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        depart_date: dateInput ? dateInput.value : "",
        route: route
      })
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) {
          throw new Error(data.error || "route detail failed");
        }
        detail.innerHTML = data.html || '<p class="detail-empty">暂无该路线完整停靠明细。</p>';
        detail.setAttribute("data-loaded", "1");
        renderRouteTicketDetail(card);
      })
      .catch(function () {
        detail.innerHTML = '<p class="detail-empty">详情加载失败，请稍后再试。</p>';
      })
      .finally(function () {
        detail.removeAttribute("data-loading");
      });
  }

  function syncStationSelectAll(panel) {
    var selectAll = panel.querySelector("[data-station-select-all]");
    var checks = Array.from(panel.querySelectorAll(".station-check-grid input[type='checkbox']"));
    if (!selectAll || !checks.length) {
      return;
    }
    var checkedCount = checks.filter(function (input) {
      return input.checked;
    }).length;
    selectAll.checked = checkedCount === checks.length;
    selectAll.indeterminate = checkedCount > 0 && checkedCount < checks.length;
  }

  function syncAllStationSelectAll() {
    document.querySelectorAll("[data-station-panel]").forEach(function (panel) {
      syncStationSelectAll(panel);
    });
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-station-panel-toggle]");
    if (!button) {
      return;
    }
    var target = button.getAttribute("data-station-panel-toggle");
    var panel = document.querySelector('[data-station-panel="' + target + '"]');
    if (!panel) {
      return;
    }
    var shouldOpen = panel.hidden;
    document.querySelectorAll("[data-station-panel]").forEach(function (item) {
      item.hidden = true;
    });
    document.querySelectorAll("[data-station-panel-toggle]").forEach(function (item) {
      item.classList.remove("is-active");
    });
    panel.hidden = !shouldOpen;
    button.classList.toggle("is-active", shouldOpen);
  });

  document.addEventListener("change", function (event) {
    var selectAll = event.target.closest("[data-station-select-all]");
    if (selectAll) {
      var panel = selectAll.closest("[data-station-panel]");
      var checks = Array.from(panel.querySelectorAll(".station-check-grid input[type='checkbox']"));
      checks.forEach(function (input) {
        input.checked = selectAll.checked;
      });
      selectAll.indeterminate = false;
      var changed = checks[0];
      var changedFormId = changed && changed.getAttribute("form");
      var changedForm = changedFormId ? document.getElementById(changedFormId) : selectAll.closest("form");
      if (changedForm) {
        changedForm.setAttribute("data-station-filters-dirty", "1");
      }
      return;
    }

    var stationCheck = event.target.closest(".station-check-grid input[type='checkbox']");
    if (stationCheck) {
      var stationPanel = stationCheck.closest("[data-station-panel]");
      if (stationPanel) {
        syncStationSelectAll(stationPanel);
      }
      var formId = stationCheck.getAttribute("form");
      var form = formId ? document.getElementById(formId) : stationCheck.closest("form");
      if (form) {
        form.setAttribute("data-station-filters-dirty", "1");
      }
    }
  });

  syncAllStationSelectAll();

  document.querySelectorAll("[data-station-panel]").forEach(function (panel) {
    var selectAll = panel.querySelector("[data-station-select-all]");
    var checks = Array.from(panel.querySelectorAll(".station-check-grid input[type='checkbox']"));
    if (!selectAll || !checks.length) {
      return;
    }
    syncStationSelectAll(panel);
  });

  var pickers = document.querySelectorAll("[data-station-picker]");
  if (!pickers.length) {
    return;
  }

  var stationDirectory = null;
  var hotCities = [];
  var tabLetters = {
    "热门": [],
    "ABCDE": ["A", "B", "C", "D", "E"],
    "FGHIJ": ["F", "G", "H", "I", "J"],
    "KLMNO": ["K", "L", "M", "N", "O"],
    "PQRST": ["P", "Q", "R", "S", "T"],
    "UVWXYZ": ["U", "V", "W", "X", "Y", "Z"]
  };

  function closeOtherPanels(currentPanel) {
    pickers.forEach(function (picker) {
      var panel = picker.querySelector(".station-panel");
      if (panel !== currentPanel) {
        panel.hidden = true;
      }
    });
  }

  function stationButton(value, label, meta) {
    return '<button type="button" data-station-value="' + value + '">' +
      '<span>' + label + '</span>' +
      (meta ? '<em>' + meta + '</em>' : "") +
      '</button>';
  }

  function bindStationPanelButtons(panel, input) {
    panel.querySelectorAll("[data-station-tab], [data-station-value]").forEach(function (button) {
      button.addEventListener("pointerdown", function (event) {
        event.preventDefault();
        event.stopPropagation();
      });
    });
    panel.querySelectorAll("[data-station-tab]").forEach(function (tabButton) {
      tabButton.addEventListener("click", function (event) {
        event.stopPropagation();
        panel.setAttribute("data-active-tab", tabButton.getAttribute("data-station-tab"));
        renderDirectory(panel, input);
      });
    });
    panel.querySelectorAll("[data-station-value]").forEach(function (button) {
      button.addEventListener("click", function (event) {
        event.stopPropagation();
        input.value = button.getAttribute("data-station-value");
        panel.hidden = true;
      });
    });
  }

  function renderDirectory(panel, input) {
    var activeTab = panel.getAttribute("data-active-tab") || "热门";
    var tabs = Object.keys(tabLetters);
    var body = "";
    if (activeTab === "热门") {
      body = '<div class="station-hot-grid">' + hotCities.map(function (item) {
        return stationButton(item.city_name, item.city_name, "");
      }).join("") + '</div>';
    } else {
      body = '<div class="station-directory-grid">' + tabLetters[activeTab].map(function (letter) {
        var items = (stationDirectory && stationDirectory[letter]) || [];
        if (!items.length) {
          return "";
        }
        return '<div class="station-letter-group"><strong>' + letter + '</strong><div>' +
          items.map(function (item) {
            return stationButton(item.station_name, item.station_name, "");
          }).join("") +
          '</div></div>';
      }).join("") + '</div>';
    }
    panel.innerHTML = [
      '<div class="station-panel-title">可按拼音首字母选择车站</div>',
      '<div class="station-tabs">',
      tabs.map(function (tab) {
        return '<button type="button" class="' + (tab === activeTab ? "is-active" : "") + '" data-station-tab="' + tab + '">' + tab + '</button>';
      }).join(""),
      '</div>',
      body
    ].join("");
    panel.hidden = false;
    bindStationPanelButtons(panel, input);
  }

  function renderMatches(panel, input, query, items) {
    var rows = items.map(function (item) {
      var meta = item.station_pinyin || item.station_short_pinyin || item.city_name || "";
      return '<button type="button" class="station-match" data-station-value="' + item.station_name + '">' +
        '<span>' + item.station_name + '</span>' +
        '<em>' + meta + '</em>' +
        '</button>';
    });
    panel.innerHTML = [
      '<div class="station-panel-title">按“<strong>' + query + '</strong>”搜索：</div>',
      rows.join("") || '<div class="station-empty">没有匹配到以该内容开头的车站</div>'
    ].join("");
    panel.hidden = false;
    bindStationPanelButtons(panel, input);
  }

  function fetchStations(input, panel) {
    var query = input.value.trim();
    closeOtherPanels(panel);
    if (!query) {
      if (stationDirectory) {
        renderDirectory(panel, input);
        return;
      }
      fetch("/api/stations")
        .then(function (response) { return response.json(); })
        .then(function (data) {
          hotCities = data.hot_cities || [];
          stationDirectory = data.station_directory || {};
          renderDirectory(panel, input);
        });
      return;
    }
    fetch("/api/stations?q=" + encodeURIComponent(query) + "&limit=12")
      .then(function (response) { return response.json(); })
      .then(function (data) {
        renderMatches(panel, input, query, data.station_items || []);
      });
  }

  pickers.forEach(function (picker) {
    var input = picker.querySelector("input");
    var panel = picker.querySelector(".station-panel");
    var timer = null;
    if (!input || !panel) {
      return;
    }
    input.addEventListener("focus", function () {
      fetchStations(input, panel);
    });
    input.addEventListener("input", function () {
      window.clearTimeout(timer);
      timer = window.setTimeout(function () {
        fetchStations(input, panel);
      }, 120);
    });
  });

  document.addEventListener("click", function (event) {
    if (event.target.closest("[data-station-picker]") || event.target.closest("[data-calendar-layer]") || event.target.closest("[data-time-layer]")) {
      return;
    }
    pickers.forEach(function (picker) {
      var panel = picker.querySelector(".station-panel");
      if (panel) {
        panel.hidden = true;
      }
    });
  });
})();

(function () {
  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function money(n, sym) {
    const val = Number(n || 0);
    const abs = Math.abs(val).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    return (val < 0 ? "−" : "") + sym + abs;
  }

  function shortMoney(n, sym) {
    const val = Number(n || 0);
    const abs = Math.abs(val).toLocaleString("en-US", { maximumFractionDigits: 0 });
    return (val < 0 ? "−" : "") + sym + abs;
  }

  function getCsrf() {
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function ensureTip() {
    let tip = document.getElementById("sc-tip");
    if (!tip) {
      tip = document.createElement("div");
      tip.id = "sc-tip";
      tip.className = "sc-tip";
      tip.hidden = true;
      document.body.appendChild(tip);
    }
    return tip;
  }

  function showTip(text, x, y) {
    const tip = ensureTip();
    tip.textContent = text;
    tip.hidden = false;
    tip.style.left = Math.min(x + 12, window.innerWidth - 190) + "px";
    tip.style.top = Math.min(y + 12, window.innerHeight - 80) + "px";
  }

  document.addEventListener("mousemove", (e) => {
    const t = e.target && e.target.closest ? e.target.closest("[data-sc-tip]") : null;
    if (!t) {
      const tip = document.getElementById("sc-tip");
      if (tip) tip.hidden = true;
      return;
    }
    showTip(t.getAttribute("data-sc-tip"), e.clientX, e.clientY);
  });

  document.addEventListener("click", (e) => {
    const t = e.target && e.target.closest ? e.target.closest("[data-sc-tip]") : null;
    if (t && window.matchMedia("(pointer: coarse)").matches) {
      showTip(t.getAttribute("data-sc-tip"), e.clientX || 40, e.clientY || 40);
    }
  });

  function sparkSvg(vals, colorVar) {
    if (!vals || vals.length < 2) {
      vals = [0, 0];
    }
    const max = Math.max(...vals);
    const min = Math.min(...vals);
    const span = max - min || 1;
    const pts = vals
      .map((v, i) => `${(i * 100) / (vals.length - 1)},${24 - ((v - min) / span) * 20}`)
      .join(" ");
    return `<svg viewBox="0 0 100 26" preserveAspectRatio="none" class="w-full h-7 mt-2" aria-hidden="true">
      <polyline fill="none" stroke="var(${colorVar})" stroke-width="2" vector-effect="non-scaling-stroke" points="${pts}" />
    </svg>`;
  }

  function changeHtml(change, periodLabel) {
    if (!change) return "";
    if (change.is_new) {
      return `<span class="sc-up">★ New</span> <span class="sc-mute">vs ${esc(periodLabel)}</span>`;
    }
    const cls = change.direction === "up" ? "sc-up" : change.direction === "down" ? "sc-down" : "sc-mute";
    const arrow = change.direction === "up" ? "▲ " : change.direction === "down" ? "▼ " : "";
    return `<span class="${cls}">${arrow}${esc(change.label)}</span> <span class="sc-mute">vs ${esc(periodLabel)}</span>`;
  }

  function donutSvg(data, label, fmtFn) {
    const total = data.reduce((a, d) => a + Number(d.value || 0), 0);
    if (total <= 0) {
      return `<div class="sc-mute text-[13px] py-4">No data in this period</div>`;
    }
    let offset = 0;
    const arcs = data
      .filter((d) => d.value > 0)
      .map((d) => {
        const pct = (d.value / total) * 100;
        const dash = Math.max(pct - 0.8, 0.4);
        const arc = `<circle r="42" cx="60" cy="60" fill="none" stroke="var(--sc-${esc(d.color_key)})" stroke-width="18" pathLength="100" stroke-dasharray="${dash.toFixed(2)} ${(100 - dash).toFixed(2)}" stroke-dashoffset="${(25 - offset).toFixed(2)}" data-sc-tip="${esc(d.label)}: ${esc(fmtFn(d.value))} (${pct.toFixed(1)}%)" />`;
        offset += pct;
        return arc;
      })
      .join("");
    const legend = data
      .filter((d) => d.value > 0)
      .map(
        (d) => `<li class="flex items-center justify-between gap-2 text-[12px] py-1">
          <span class="flex items-center truncate"><i class="sc-dot" style="background:var(--sc-${esc(d.color_key)})"></i>${esc(d.label)}</span>
          <b class="tabular-nums shrink-0">${esc(fmtFn(d.value))}</b>
        </li>`
      )
      .join("");
    return `<div class="flex flex-wrap items-center gap-5 mt-3">
      <svg viewBox="0 0 120 120" class="w-32 h-32 shrink-0" role="img" aria-label="${esc(label)}">
        ${arcs}
        <text x="60" y="64" text-anchor="middle" style="font-size:13px;font-weight:800;fill:var(--sc-ink)">${esc(fmtFn(total))}</text>
      </svg>
      <ul class="flex-1 min-w-[140px] list-none p-0">${legend}</ul>
    </div>`;
  }

  function dataTableDetails(headers, rows) {
    const th = headers.map((h) => `<th>${esc(h)}</th>`).join("");
    const tr = rows
      .map((r) => `<tr>${r.map((cell) => `<td class="tabular-nums">${esc(cell)}</td>`).join("")}</tr>`)
      .join("");
    return `<details class="mt-3 text-[12px]">
      <summary class="cursor-pointer sc-mute font-semibold">View data as table</summary>
      <div class="overflow-x-auto mt-2"><table class="sc-table"><thead><tr>${th}</tr></thead><tbody>${tr}</tbody></table></div>
    </details>`;
  }

  function trendSvg(points, sym) {
    if (!points || !points.length) {
      return `<div class="sc-mute text-[13px] py-10 text-center">No sales in this period</div>`;
    }
    const vals = points.flatMap((p) => [p.gross, p.net, 0]);
    const maxV = Math.max(...vals, 100);
    const minV = Math.min(...vals, 0);
    const range = maxV - minV || 1;
    const padL = 56;
    const w = 640;
    const h = 220;
    const plotW = w - padL - 12;
    const plotH = 180;
    const top = 14;
    const xAt = (i) => padL + (points.length === 1 ? plotW / 2 : (i * plotW) / (points.length - 1));
    const yAt = (v) => top + plotH - ((v - minV) / range) * plotH;
    const yZero = yAt(0);

    let grid = "";
    for (let k = 0; k <= 4; k++) {
      const v = minV + (range * k) / 4;
      const y = yAt(v);
      grid += `<line x1="${padL}" x2="${w - 12}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}" stroke="var(--sc-line)" />`;
      grid += `<text x="${padL - 6}" y="${(y + 4).toFixed(1)}" text-anchor="end" style="fill:var(--sc-mute);font-size:10px">${esc(shortMoney(v, sym))}</text>`;
    }
    const grossPts = points.map((p, i) => `${xAt(i).toFixed(1)},${yAt(p.gross).toFixed(1)}`).join(" ");
    const netPts = points.map((p, i) => `${xAt(i).toFixed(1)},${yAt(p.net).toFixed(1)}`).join(" ");
    const areaPts = `${xAt(0).toFixed(1)},${yZero.toFixed(1)} ${grossPts} ${xAt(points.length - 1).toFixed(1)},${yZero.toFixed(1)}`;
    const step = points.length > 1 ? plotW / (points.length - 1) : plotW;
    const labelEvery = Math.max(1, Math.ceil(points.length / 7));

    const hits = points
      .map((p, i) => {
        const lbl = i % labelEvery === 0 || i === points.length - 1
          ? `<text x="${xAt(i).toFixed(1)}" y="${h - 4}" text-anchor="middle" style="fill:var(--sc-mute);font-size:10px">${esc(p.label)}</text>`
          : "";
        return `<rect x="${(xAt(i) - step / 2).toFixed(1)}" y="${top}" width="${step.toFixed(1)}" height="${plotH}" fill="transparent" data-sc-tip="${esc(p.label)}\nGross: ${esc(money(p.gross, sym))}\nNet: ${esc(money(p.net, sym))}" />${lbl}`;
      })
      .join("");

    return `<svg viewBox="0 0 ${w} ${h}" class="w-full" role="img" aria-label="Gross sales and net earnings trend">
      ${grid}
      <line x1="${padL}" x2="${w - 12}" y1="${yZero.toFixed(1)}" y2="${yZero.toFixed(1)}" stroke="var(--sc-mute)" stroke-dasharray="3 3" opacity="0.5" />
      <polygon points="${areaPts}" fill="var(--sc-s1)" opacity="0.12" />
      <polyline points="${grossPts}" fill="none" stroke="var(--sc-s1)" stroke-width="2.5" />
      <polyline points="${netPts}" fill="none" stroke="var(--sc-s2)" stroke-width="2.5" />
      ${hits}
    </svg>`;
  }

  function waterfallHtml(rows, sym) {
    const gross = rows[0] ? Math.max(Math.abs(rows[0].amount), 1) : 1;
    const maxScale = Math.max(
      gross,
      ...rows.map((r) => Math.abs(r.amount)),
      1
    );
    let running = 0;
    return rows
      .map((r) => {
        let left = 0;
        let width = (Math.abs(r.amount) / maxScale) * 100;
        let color = "var(--sc-s1)";
        if (r.kind === "total") {
          running = r.amount;
          left = 0;
          color = "var(--sc-s1)";
        } else if (r.kind === "delta") {
          const next = running + r.amount;
          const lo = Math.max(0, Math.min(running, next));
          const hi = Math.max(running, next);
          left = Math.min(100, (lo / maxScale) * 100);
          width = Math.max(0, ((hi - lo) / maxScale) * 100);
          running = next;
          color = "var(--sc-s3)";
        } else {
          left = 0;
          color = r.amount < 0 ? "var(--sc-crit)" : "var(--sc-s2)";
        }
        return `<div class="sc-bar-row mt-3" style="grid-template-columns:96px minmax(0,1fr) 86px">
          <span class="truncate">${esc(r.label)}</span>
          <div class="sc-track" data-sc-tip="${esc(r.label)}: ${esc(money(r.amount, sym))}">
            <i style="left:${left.toFixed(1)}%;width:${Math.max(width, r.amount !== 0 ? 1 : 0).toFixed(1)}%;background:${color}"></i>
          </div>
          <b class="text-right tabular-nums">${esc(shortMoney(r.amount, sym))}</b>
        </div>`;
      })
      .join("");
  }

  function horizBarsHtml(items, sym) {
    if (!items || !items.length) {
      return `<div class="sc-mute text-[13px] py-6 text-center">No sales in this period</div>`;
    }
    const maxV = Math.max(...items.map((d) => Number(d.value || 0)), 1);
    return items
      .map(
        (d) => `<div class="sc-bar-row mt-3">
          <span class="truncate" title="${esc(d.title || d.label)}">${esc(d.title || d.label)}</span>
          <div class="sc-track" data-sc-tip="${esc(d.title || d.label)}: ${esc(money(d.value, sym))}">
            <i style="left:0;width:${((Number(d.value || 0) / maxV) * 100).toFixed(1)}%;background:var(--sc-${esc(d.color_key || "s1")})"></i>
          </div>
          <b class="text-right tabular-nums">${esc(shortMoney(d.value, sym))}</b>
        </div>`
      )
      .join("");
  }

  function stockBadge(status, label) {
    const color = status === "out" ? "var(--sc-crit)" : status === "low" ? "var(--sc-warn)" : "var(--sc-good)";
    return `<span class="inline-flex items-center whitespace-nowrap text-[12px] font-semibold">
      <i class="sc-dot" style="background:${color};border-radius:999px"></i>${esc(label)}
    </span>`;
  }

  // Dashboard Controller
  function initDashboard(root) {
    const apiUrl = root.getAttribute("data-api-url");
    let state = { range: root.getAttribute("data-initial-range") || "30d", granularity: "" };
    let lastData = null;

    function render(data) {
      lastData = data;
      const sym = data.currency_symbol || "৳";

      // KPIs
      const k = data.kpis;
      document.getElementById("sc-kpis").innerHTML = [
        ["Net earnings", money(k.net_earnings.value, sym), k.net_earnings.change, k.net_earnings.spark, "--sc-s2", "Not profit — cost not tracked"],
        ["Gross sales", money(k.gross_sales.value, sym), k.gross_sales.change, k.gross_sales.spark, "--sc-s1", ""],
        ["Orders", String(k.orders.value), k.orders.change, k.orders.spark, "--sc-s4", ""],
        ["Average order value", money(k.aov.value, sym), k.aov.change, k.aov.spark, "--sc-s5", ""],
      ]
        .map(
          ([title, val, ch, spark, cv, note]) => `<div class="sc-card sc-c3">
            <span class="sc-mute text-[13px] font-semibold">${esc(title)}</span>
            <div class="text-[28px] font-extrabold tabular-nums mt-1">${esc(val)}</div>
            <div class="text-[12px] mt-0.5">${changeHtml(ch, data.period_label)}</div>
            ${note ? `<div class="text-[11px] sc-mute mt-0.5">${esc(note)}</div>` : ""}
            ${sparkSvg(spark, cv)}
          </div>`
        )
        .join("");

      // Chips
      document.getElementById("sc-chips").innerHTML = data.chips
        .map(
          (c) => `<a href="${esc(c.url)}" class="sc-chip">
            <span class="material-symbols-outlined text-[16px]" aria-hidden="true">${esc(c.icon)}</span>
            <span>${esc(c.label)}</span>
          </a>`
        )
        .join("");

      // Granularity buttons
      const allowed = data.allowed_granularities || ["daily"];
      document.querySelectorAll("[data-sc-gran]").forEach((btn) => {
        const g = btn.getAttribute("data-sc-gran");
        btn.disabled = !allowed.includes(g);
        btn.setAttribute("aria-pressed", g === data.granularity ? "true" : "false");
      });

      // Trend chart + table
      document.getElementById("sc-trend").innerHTML = trendSvg(data.trend, sym);
      document.getElementById("sc-trend-table").innerHTML = dataTableDetails(
        ["Period", "Gross sales", "Net earnings", "Orders"],
        data.trend.map((p) => [p.label, money(p.gross, sym), money(p.net, sym), p.orders])
      );

      // Waterfall + table
      document.getElementById("sc-waterfall").innerHTML =
        waterfallHtml(data.waterfall, sym) +
        dataTableDetails(
          ["Item", "Amount"],
          data.waterfall.map((r) => [r.label, money(r.amount, sym)])
        );

      // Donuts
      document.getElementById("sc-cat-donut").innerHTML =
        donutSvg(data.category_donut, "Sales by category", (v) => shortMoney(v, sym)) +
        dataTableDetails(
          ["Category", "Gross sales"],
          data.category_donut.map((d) => [d.label, money(d.value, sym)])
        );
      document.getElementById("sc-status-donut").innerHTML =
        donutSvg(data.status_donut, "Order status", (v) => String(v)) +
        dataTableDetails(
          ["Status", "Orders"],
          data.status_donut.map((d) => [d.label, d.value])
        );
      document.getElementById("sc-health-donut").innerHTML =
        donutSvg(data.stock_health_donut, "Stock health", (v) => String(v)) +
        dataTableDetails(
          ["Status", "Products"],
          data.stock_health_donut.map((d) => [d.label, d.value])
        );

      // Top 5 products
      document.getElementById("sc-top-products").innerHTML =
        horizBarsHtml(data.top_products, sym) +
        dataTableDetails(
          ["Product", "Units", "Gross sales"],
          data.top_products.map((p) => [p.title, p.qty, money(p.value, sym)])
        );

      // Restock soon table
      const soonEl = document.getElementById("sc-restock-soon");
      if (!data.restock_soon.length) {
        soonEl.innerHTML = `<p class="sc-mute text-[13px] py-4">All active products are well stocked.</p>`;
      } else {
        soonEl.innerHTML = `<table class="sc-table"><thead><tr><th>Product</th><th>Stock</th><th>Lasts about</th><th>Status</th></tr></thead><tbody>${data.restock_soon
          .map(
            (r) => `<tr>
              <td><a href="${esc(r.edit_url)}" class="hover:underline font-medium">${esc(r.title)}</a></td>
              <td class="tabular-nums">${r.stock}</td>
              <td>${esc(r.days_left_label)}</td>
              <td>${stockBadge(r.stock_status, r.stock_status_label)}</td>
            </tr>`
          )
          .join("")}</tbody></table>`;
      }

      // Recent orders table
      const recEl = document.getElementById("sc-recent-orders");
      if (!data.recent_orders.length) {
        recEl.innerHTML = `<p class="sc-mute text-[13px] py-4">No orders yet.</p>`;
      } else {
        recEl.innerHTML = `<table class="sc-table"><thead><tr><th>Product</th><th>Buyer</th><th>Date</th><th>Status</th><th>Amount</th></tr></thead><tbody>${data.recent_orders
          .map(
            (o) => `<tr>
              <td><a href="${esc(o.url)}" class="hover:underline font-medium">${esc(o.product)}</a></td>
              <td>${esc(o.buyer)}</td>
              <td>${esc(o.date)}</td>
              <td>${esc(o.status_label)}</td>
              <td class="tabular-nums font-semibold">${esc(money(o.amount, sym))}</td>
            </tr>`
          )
          .join("")}</tbody></table>`;
      }
    }

    async function load() {
      const errBox = document.getElementById("sc-error");
      errBox.hidden = true;
      const qs = new URLSearchParams({ range: state.range });
      if (state.granularity) qs.set("granularity", state.granularity);
      try {
        const res = await fetch(`${apiUrl}?${qs.toString()}`, { headers: { Accept: "application/json" } });
        if (!res.ok) throw new Error(`Request failed (${res.status})`);
        const data = await res.json();
        state.granularity = data.granularity;
        render(data);
      } catch (err) {
        errBox.hidden = false;
        errBox.querySelector("[data-sc-err-msg]").textContent = err.message || "Unable to load dashboard data.";
      }
    }

    document.querySelectorAll("[data-sc-range]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.range = btn.getAttribute("data-sc-range");
        state.granularity = "";
        document.querySelectorAll("[data-sc-range]").forEach((b) =>
          b.setAttribute("aria-pressed", b === btn ? "true" : "false")
        );
        load();
      });
    });

    document.querySelectorAll("[data-sc-gran]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.disabled) return;
        state.granularity = btn.getAttribute("data-sc-gran");
        load();
      });
    });

    const retryBtn = document.getElementById("sc-retry");
    if (retryBtn) retryBtn.addEventListener("click", load);

    // Redraw cleanly on light/dark theme toggle
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (lastData) setTimeout(() => render(lastData), 0);
      });
    });

    load();
  }

  // Inventory Controller
  function initInventory(root) {
    const apiUrl = root.getAttribute("data-api-url");
    let state = { filter: root.getAttribute("data-initial-filter") || "", q: "", page: 1 };
    let lastData = null;

    function render(data) {
      lastData = data;
      const sym = data.currency_symbol || "৳";
      const k = data.kpis;
      document.getElementById("sc-ikpis").innerHTML = [
        ["Products", String(k.products), "Active listings"],
        ["Units in stock", String(k.total_units), "Across all products"],
        ["Stock value", money(k.stock_value, sym), "At selling price"],
        ["Need restock", String(k.need_restock), `${k.low_stock} low, ${k.out_of_stock} out`],
      ]
        .map(
          ([t, v, s]) => `<div class="sc-card sc-c3">
            <span class="sc-mute text-[13px] font-semibold">${esc(t)}</span>
            <div class="text-[28px] font-extrabold tabular-nums mt-1">${esc(v)}</div>
            <div class="text-[12px] sc-mute mt-0.5">${esc(s)}</div>
          </div>`
        )
        .join("");

      document.getElementById("sc-inv-health").innerHTML =
        donutSvg(data.health_donut, "Stock health", (v) => String(v)) +
        dataTableDetails(
          ["Status", "Products"],
          data.health_donut.map((d) => [d.label, d.value])
        );
      document.getElementById("sc-inv-val").innerHTML =
        horizBarsHtml(data.stock_value_by_category, sym) +
        dataTableDetails(
          ["Category", "Stock value"],
          data.stock_value_by_category.map((d) => [d.label, money(d.value, sym)])
        );

      const maxStock = Math.max(data.max_stock || 1, 1);
      const tbody = document.getElementById("sc-inv-table");
      if (!data.items.length) {
        tbody.innerHTML = `<tr><td colspan="6" class="py-8 text-center sc-mute">No products match this filter.</td></tr>`;
      } else {
        tbody.innerHTML = data.items
          .map((p) => {
            const fillPct = Math.min(100, (p.stock / maxStock) * 100);
            const markPct = Math.min(100, (p.low_stock_limit / maxStock) * 100);
            const barColor = p.stock_status === "out" ? "var(--sc-crit)" : p.stock_status === "low" ? "var(--sc-warn)" : "var(--sc-s1)";
            const toggleStatus = p.product_status === "published" ? "unpublished" : "published";
            const toggleLabel = p.product_status === "published" ? "Unpublish" : "Publish";
            return `<tr>
              <td>
                <a href="${esc(p.edit_url)}" class="font-semibold hover:underline block">${esc(p.title)}</a>
                <span class="text-[11px] sc-mute">${esc(p.category)} · ${esc(p.product_status_label)}</span>
              </td>
              <td style="min-width:170px">
                <div class="sc-track" data-sc-tip="${p.stock} units (low-stock limit: ${p.low_stock_limit})">
                  <i style="left:0;width:${fillPct.toFixed(1)}%;background:${barColor}"></i>
                  <i style="left:${markPct.toFixed(1)}%;width:2px;background:var(--sc-ink)"></i>
                </div>
                <span class="text-[11px] sc-mute tabular-nums">${p.stock} units</span>
              </td>
              <td class="tabular-nums">${p.sold_30d}</td>
              <td>${esc(p.days_left_label)}</td>
              <td>${stockBadge(p.stock_status, p.stock_status_label)}</td>
              <td>
                <div class="flex flex-wrap items-center gap-1.5">
                  <form data-stock-form="${p.id}" class="inline-flex items-center gap-1">
                    <input type="number" name="stock" min="0" value="${p.stock}" aria-label="Stock for ${esc(p.title)}" class="w-16 rounded border px-1.5 py-1 text-[12px] tabular-nums" style="background:var(--sc-page);border-color:var(--sc-line);color:var(--sc-ink)">
                    <button type="submit" class="sc-chip" style="padding:4px 10px;font-size:12px">Update</button>
                  </form>
                  <a href="${esc(p.edit_url)}" class="text-[12px] font-semibold hover:underline" style="color:var(--sc-active-text)">Edit</a>
                  <form action="${esc(p.status_url)}" method="post" class="inline">
                    <input type="hidden" name="csrfmiddlewaretoken" value="${esc(getCsrf())}">
                    <input type="hidden" name="status" value="${toggleStatus}">
                    <button type="submit" class="text-[12px] font-semibold sc-mute hover:underline">${toggleLabel}</button>
                  </form>
                  <form action="${esc(p.status_url)}" method="post" class="inline">
                    <input type="hidden" name="csrfmiddlewaretoken" value="${esc(getCsrf())}">
                    <input type="hidden" name="status" value="archived">
                    <button type="submit" class="text-[12px] font-semibold hover:underline" style="color:var(--sc-crit)">Archive</button>
                  </form>
                </div>
              </td>
            </tr>`;
          })
          .join("");

        tbody.querySelectorAll("[data-stock-form]").forEach((form) => {
          form.addEventListener("submit", async (e) => {
            e.preventDefault();
            const pid = form.getAttribute("data-stock-form");
            const fd = new FormData(form);
            fd.set("csrfmiddlewaretoken", getCsrf());
            const res = await fetch(`/seller/inventory/${pid}/stock/`, {
              method: "POST",
              body: fd,
              headers: { "X-CSRFToken": getCsrf() },
            });
            if (res.ok) {
              load();
            } else {
              const err = await res.json().catch(() => ({}));
              alert(err.error || "Unable to update stock.");
            }
          });
        });
      }

      // Pagination
      const pg = data.pagination;
      document.getElementById("sc-inv-meta").textContent =
        `Showing ${data.items.length} of ${pg.total} product(s). The mark on each bar is the low-stock limit.`;
      const pgEl = document.getElementById("sc-inv-pages");
      pgEl.innerHTML = pg.num_pages > 1
        ? `<button type="button" class="sc-chip" data-pg="${pg.page - 1}" ${pg.has_previous ? "" : "disabled"}>Previous</button>
           <span class="text-[12px] sc-mute px-2">Page ${pg.page} of ${pg.num_pages}</span>
           <button type="button" class="sc-chip" data-pg="${pg.page + 1}" ${pg.has_next ? "" : "disabled"}>Next</button>`
        : "";
      pgEl.querySelectorAll("[data-pg]").forEach((b) => {
        b.addEventListener("click", () => {
          state.page = Number(b.getAttribute("data-pg"));
          load();
        });
      });
    }

    async function load() {
      const errBox = document.getElementById("sc-error");
      errBox.hidden = true;
      const qs = new URLSearchParams({ filter: state.filter, q: state.q, page: String(state.page) });
      try {
        const res = await fetch(`${apiUrl}?${qs.toString()}`, { headers: { Accept: "application/json" } });
        if (!res.ok) throw new Error(`Request failed (${res.status})`);
        render(await res.json());
      } catch (err) {
        errBox.hidden = false;
        errBox.querySelector("[data-sc-err-msg]").textContent = err.message || "Unable to load inventory.";
      }
    }

    document.querySelectorAll("[data-sc-filter]").forEach((btn) => {
      const f = btn.getAttribute("data-sc-filter");
      btn.setAttribute("aria-pressed", f === state.filter ? "true" : "false");
      btn.addEventListener("click", () => {
        state.filter = f;
        state.page = 1;
        document.querySelectorAll("[data-sc-filter]").forEach((b) =>
          b.setAttribute("aria-pressed", b === btn ? "true" : "false")
        );
        load();
      });
    });

    const searchInput = document.getElementById("sc-inv-search");
    if (searchInput) {
      let timer;
      searchInput.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(() => {
          state.q = searchInput.value;
          state.page = 1;
          load();
        }, 220);
      });
    }

    const retryBtn = document.getElementById("sc-retry");
    if (retryBtn) retryBtn.addEventListener("click", load);

    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (lastData) setTimeout(() => render(lastData), 0);
      });
    });

    load();
  }

  document.addEventListener("DOMContentLoaded", () => {
    const dash = document.getElementById("sc-dashboard-app");
    if (dash) initDashboard(dash);
    const inv = document.getElementById("sc-inventory-app");
    if (inv) initInventory(inv);
  });
})();

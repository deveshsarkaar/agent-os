/* Medical Store pack · UI preview (Aarogya Medicos). Static demo data only; no API calls. */
(function () {
  "use strict";

  var DATA = {
    retail: {
      title: "Retail medical store ka AI counter",
      sub: "WhatsApp par prescription photo, refill reminder, expiry alert aur udhaar — ek hi jagah.",
      kpis: [
        { value: "12", label: "Aaj ke orders (WhatsApp + counter)", cls: "k-green" },
        { value: "8", label: "Refill due is hafte" },
        { value: "5", label: "Near-expiry batches", cls: "k-gold" },
        { value: "₹18,400", label: "Udhaar outstanding", cls: "k-red" }
      ],
      ordersTitle: "WhatsApp order queue",
      ordersNote: "Prescription photo padhi jaati hai; sale se pehle pharmacist approve karta hai",
      orders: [
        { id: "ORD-1042", who: "Ramesh Sharma", meta: "Prescription photo · 2 min ago", items: "Amlodipine 5mg ×30, Metformin 500mg ×60", amt: "₹412", tag: "Pharmacist approval pending", tagClass: "warn" },
        { id: "ORD-1041", who: "Sunita Devi", meta: "Text order · 8 min ago", items: "Thyrox 50mcg ×30", amt: "₹198", tag: "Stock matched", tagClass: "" },
        { id: "ORD-1040", who: "Imran Ali", meta: "Refill due · 25 min ago", items: "Telma 40mg ×30", amt: "₹176", tag: "Reminder sent", tagClass: "" }
      ],
      refillTitle: "Refill reminders",
      refill: {
        cols: ["Customer", "Dawai", "Pichhli baar", "Due"],
        rows: [
          ["Ramesh Sharma", "Amlodipine 5mg + Metformin 500mg", "2 Dec", "2 din me"],
          ["Sunita Devi", "Thyrox 50mcg", "5 Dec", "5 din me"],
          ["Mohan Lal", "Telma 40mg + Rosuvas 10mg", "8 Dec", "8 din me"],
          ["Kamla Devi", "Insulin cartridge", "10 Dec", "10 din me"]
        ]
      },
      expiry: {
        cols: ["Dawai (batch)", "Qty", "Expiry", "Bache din"],
        rows: [
          ["Cetzine 10mg (C24A)", "18 strip", "24 Jan 2027", { text: "24 din", cls: "danger" }],
          ["Azithral 500 (AZ-889)", "9 strip", "2 Feb 2027", { text: "33 din", cls: "gold" }],
          ["ORS sachet (OR-11)", "40 pcs", "19 Feb 2027", { text: "50 din", cls: "gold" }]
        ]
      },
      low: {
        cols: ["Low stock", "Bacha hai", "Roz ka average"],
        rows: [
          ["Amlodipine 5mg", "12 strip", "6 strip / din"],
          ["Metformin 500mg", "8 strip", "5 strip / din"]
        ]
      },
      purchaseTitle: "Wholesaler ko purchase suggestion",
      purchase: {
        cols: ["Dawai", "Qty", "Andaaza"],
        rows: [
          ["Amlodipine 5mg", "30 strip", "₹1,050"],
          ["Metformin 500mg", "30 strip", "₹1,380"],
          ["Telma 40mg", "20 strip", "₹1,760"]
        ]
      },
      ledgerTitle: "Udhaar aur payments",
      ledger: {
        cols: ["Customer", "Bakaya", "Kab se"],
        rows: [
          ["Ramesh Sharma", { text: "₹412", cls: "danger" }, "12 din"],
          ["Sunita Devi", { text: "₹198", cls: "danger" }, "6 din"],
          ["Imran Ali", { text: "₹340", cls: "danger" }, "3 din"]
        ]
      },
      agents: [
        ["Nisha", "Counter desk — WhatsApp order, price aur availability"],
        ["Arjun", "Prescription reader — photo se dawai, strength, quantity"],
        ["Pooja", "Refill coordinator — due list aur reminder"],
        ["Vikram", "Stock & expiry — near-expiry aur low stock"],
        ["Ritu", "Purchase — wholesaler ko order suggestion"],
        ["Sana", "Udhaar ledger — outstanding aur payment reminder"]
      ]
    },
    wholesale: {
      title: "Pharma wholesaler ka order desk",
      sub: "Retailers ke WhatsApp order, credit check, dispatch aur outstanding — seedha warehouse se.",
      kpis: [
        { value: "23", label: "Aaj ke retailer orders", cls: "k-green" },
        { value: "3", label: "Credit hold", cls: "k-gold" },
        { value: "9", label: "Dispatch ready" },
        { value: "₹2.4 L", label: "Outstanding", cls: "k-red" }
      ],
      ordersTitle: "Retailer order queue",
      ordersNote: "Text ya voice note se order entry; stock aur credit check ke baad confirm",
      orders: [
        { id: "PO-2201", who: "Verma Medicos, Dewas", meta: "WhatsApp text · 5 min ago", items: "6 items · 42 strip", amt: "₹8,640", tag: "Credit ok · 18 din", tagClass: "" },
        { id: "PO-2200", who: "Shree Krishna Pharma, Indore", meta: "Voice note · 12 min ago", items: "11 items · 120 strip", amt: "₹21,300", tag: "Credit hold · limit cross", tagClass: "hot" },
        { id: "PO-2199", who: "Jai Ambe Medical, Ujjain", meta: "WhatsApp text · 26 min ago", items: "3 items · 18 strip", amt: "₹4,120", tag: "Dispatch ready", tagClass: "" }
      ],
      refillTitle: "Retailers due for reorder",
      refill: {
        cols: ["Retailer", "Pichhla order", "Cycle", "Due"],
        rows: [
          ["Verma Medicos, Dewas", "4 Dec", "7 din", "Kal"],
          ["Jai Ambe Medical, Ujjain", "6 Dec", "10 din", "2 din me"],
          ["Shree Krishna Pharma, Indore", "9 Dec", "12 din", "5 din me"]
        ]
      },
      expiry: {
        cols: ["Dawai (batch)", "Qty", "Expiry", "Bache din"],
        rows: [
          ["Cetzine 10mg (C24A)", "40 strip", "24 Jan 2027", { text: "24 din", cls: "danger" }],
          ["Azithral 500 (AZ-889)", "22 strip", "2 Feb 2027", { text: "33 din", cls: "gold" }],
          ["ORS sachet (OR-11)", "150 pcs", "19 Feb 2027", { text: "50 din", cls: "gold" }]
        ]
      },
      low: {
        cols: ["Low stock (warehouse)", "Bacha hai", "Roz ka average"],
        rows: [
          ["Amlodipine 5mg", "25 strip", "18 strip / din"],
          ["Metformin 500mg", "18 strip", "15 strip / din"]
        ]
      },
      purchaseTitle: "Company / C&F se purchase",
      purchase: {
        cols: ["Dawai", "Qty", "Andaaza"],
        rows: [
          ["Amlodipine 5mg", "200 strip", "₹7,000"],
          ["Metformin 500mg", "200 strip", "₹9,200"],
          ["Telma 40mg", "120 strip", "₹10,560"]
        ]
      },
      ledgerTitle: "Retailer outstanding",
      ledger: {
        cols: ["Retailer", "Bakaya", "Kab se"],
        rows: [
          ["Shree Krishna Pharma, Indore", { text: "₹86,400", cls: "danger" }, "21 din"],
          ["Verma Medicos, Dewas", { text: "₹18,640", cls: "danger" }, "11 din"],
          ["Jai Ambe Medical, Ujjain", { text: "₹9,120", cls: "danger" }, "5 din"]
        ]
      },
      agents: [
        ["Nisha", "Order intake — retailer ke text / voice note se order entry"],
        ["Arjun", "Voice note reader — Hinglish order ko line items me"],
        ["Pooja", "Credit check — limit, din, hold"],
        ["Vikram", "Stock & expiry — warehouse batch aur near-expiry"],
        ["Ritu", "Dispatch — invoice, delivery note, dispatch update"],
        ["Sana", "Outstanding — ledger aur payment reminder"]
      ]
    }
  };

  var state = { mode: "retail" };

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function kpiHtml(list) {
    return list.map(function (k) {
      return '<div class="ms-kpi ' + esc(k.cls || "") + '"><b>' + esc(k.value) + '</b><span>' + esc(k.label) + '</span></div>';
    }).join("");
  }

  function tableHtml(spec) {
    if (!spec) return "";
    var h = '<table class="ms-table"><thead><tr>' + spec.cols.map(function (c) { return "<th>" + esc(c) + "</th>"; }).join("") + "</tr></thead><tbody>";
    spec.rows.forEach(function (r) {
      h += "<tr>" + r.map(function (c) {
        if (c && typeof c === "object") return '<td class="num ' + esc(c.cls || "") + '">' + esc(c.text) + "</td>";
        return "<td>" + esc(c) + "</td>";
      }).join("") + "</tr>";
    });
    return h + "</tbody></table>";
  }

  function ordersHtml(list) {
    return list.map(function (o) {
      return '<div class="ms-card"><div><div class="who">' + esc(o.who) + '</div><div class="meta">' + esc(o.id) + " · " + esc(o.meta) + '</div><div class="items">' + esc(o.items) + '</div></div>' +
        '<div style="display:grid;gap:6px;justify-items:end"><div class="amt">' + esc(o.amt) + '</div><span class="ms-tag ' + esc(o.tagClass || "") + '">' + esc(o.tag) + "</span></div></div>";
    }).join("");
  }

  function agentsHtml(list) {
    return list.map(function (a) {
      return '<div class="ms-agent"><b>' + esc(a[0]) + "</b><span>" + esc(a[1]) + "</span></div>";
    }).join("");
  }

  function render() {
    var d = DATA[state.mode];
    if (!d) return;
    document.getElementById("msTitle").textContent = d.title;
    document.getElementById("msSub").textContent = d.sub;
    document.getElementById("msKpis").innerHTML = kpiHtml(d.kpis);
    document.getElementById("msOrdersTitle").textContent = d.ordersTitle;
    document.getElementById("msOrdersNote").textContent = d.ordersNote;
    document.getElementById("msOrders").innerHTML = ordersHtml(d.orders);
    document.getElementById("msRefill").innerHTML = tableHtml(d.refill);
    document.getElementById("msExpiry").innerHTML = tableHtml(d.expiry);
    document.getElementById("msLow").innerHTML = tableHtml(d.low);
    document.getElementById("msPurchaseTitle").textContent = d.purchaseTitle;
    document.getElementById("msPurchase").innerHTML = tableHtml(d.purchase);
    document.getElementById("msLedger").innerHTML = tableHtml(d.ledger);
    document.getElementById("msAgents").innerHTML = agentsHtml(d.agents);

    var refillHead = document.querySelector('[data-panel="refill"] h2');
    if (refillHead) refillHead.textContent = d.refillTitle;
    var ledgerHead = document.querySelector('[data-panel="ledger"] h2');
    if (ledgerHead) ledgerHead.textContent = d.ledgerTitle;

    var modeBtns = document.querySelectorAll(".ms-mode-btn");
    for (var i = 0; i < modeBtns.length; i++) {
      var on = modeBtns[i].getAttribute("data-mode") === state.mode;
      modeBtns[i].classList.toggle("on", on);
      modeBtns[i].setAttribute("aria-pressed", on ? "true" : "false");
    }
  }

  function selectTab(name) {
    var tabs = document.querySelectorAll(".ms-tab");
    for (var i = 0; i < tabs.length; i++) {
      var on = tabs[i].getAttribute("data-tab") === name;
      tabs[i].classList.toggle("on", on);
      tabs[i].setAttribute("aria-selected", on ? "true" : "false");
    }
    var panels = document.querySelectorAll(".ms-panel");
    for (var j = 0; j < panels.length; j++) {
      panels[j].hidden = panels[j].getAttribute("data-panel") !== name;
    }
  }

  function bind() {
    var modeBtns = document.querySelectorAll(".ms-mode-btn");
    for (var i = 0; i < modeBtns.length; i++) {
      modeBtns[i].addEventListener("click", function () {
        var m = this.getAttribute("data-mode");
        if (m && DATA[m]) { state.mode = m; render(); }
      });
    }
    var tabs = document.querySelectorAll(".ms-tab");
    for (var j = 0; j < tabs.length; j++) {
      tabs[j].addEventListener("click", function () {
        selectTab(this.getAttribute("data-tab"));
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () { bind(); render(); selectTab("orders"); });
  } else {
    bind(); render(); selectTab("orders");
  }
})();
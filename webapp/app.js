// Mini App logic. Talks to the API service (same origin) when opened inside
// Telegram; falls back to a static read-only catalog in a plain browser.
(function () {
  "use strict";

  const tg = window.Telegram ? window.Telegram.WebApp : null;
  if (tg) { tg.ready(); tg.expand(); }
  const INIT = tg ? tg.initData : "";
  const ONLINE = !!INIT; // API calls possible only with valid initData

  const CART_KEY = "cc_cart";
  let CAT = null;             // catalog {currency, categories, products}
  let CUR = "EUR";
  let balance = 0;

  let activeCat = "all", availOnly = false, sortMode = "default", shopQuery = "";

  const $ = (id) => document.getElementById(id);
  const euro = (c) => (c / 100).toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " €";
  const loadCart = () => JSON.parse(localStorage.getItem(CART_KEY) || "{}");
  const saveCart = (c) => localStorage.setItem(CART_KEY, JSON.stringify(c));
  const pById = (id) => CAT.products.find((p) => p.id === id);

  async function api(path, body) {
    const res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.assign({ initData: INIT }, body || {})),
    });
    const data = await res.json().catch(() => ({}));
    return { status: res.status, data };
  }

  // ---- boot ----
  async function boot() {
    try {
      const r = await fetch("/api/catalog");
      CAT = await r.json();
    } catch (e) {
      CAT = window.CATALOG; // static fallback
    }
    if (!CAT) CAT = { currency: "EUR", categories: [], products: [] };
    CUR = CAT.currency || "EUR";
    wire();
    renderShop();
    updateCartDot();
    if (ONLINE) await refreshMe();
  }

  async function refreshMe() {
    const { status, data } = await api("/api/me");
    if (status === 200) {
      balance = data.balance || 0;
      CUR = data.currency || CUR;
      renderWallet(data);
      renderOrders(data.orders || []);
    }
    updateCartDot();
  }

  // ---- catalog ----
  function filtered(query) {
    let list = CAT.products.slice();
    if (activeCat !== "all") list = list.filter((p) => p.cat === activeCat);
    if (availOnly) list = list.filter((p) => p.stock);
    const q = (query || "").trim().toLowerCase();
    if (q) list = list.filter((p) => (p.name + " " + p.desc).toLowerCase().includes(q));
    if (sortMode === "price-asc") list.sort((a, b) => a.price - b.price);
    else if (sortMode === "price-desc") list.sort((a, b) => b.price - a.price);
    else if (sortMode === "name") list.sort((a, b) => a.name.localeCompare(b.name));
    return list;
  }

  function card(p) {
    const el = document.createElement("div");
    el.className = "card";
    const icon = (CAT.categories.find((c) => c.id === p.cat) || {}).icon || "📦";
    el.innerHTML = `
      <div class="thumb">${icon}</div>
      <div class="body">
        <div class="name">${esc(p.name)}</div>
        <div class="desc">${esc(p.desc)}</div>
        <div class="foot">
          <span class="price">${euro(p.price)}</span>
          ${p.stock ? `<button class="add">+ Panier</button>` : `<span class="oos">Rupture</span>`}
        </div>
      </div>`;
    const b = el.querySelector(".add");
    if (b) b.addEventListener("click", () => addToCart(p.id));
    return el;
  }

  function renderShop() {
    $("catalog-count").textContent = CAT.products.length + " produits";
    $("avail-label").textContent = availOnly ? "En stock" : "Tout";
    const chips = $("chips");
    chips.innerHTML = "";
    chips.appendChild(chip("all", "▦ Tout", CAT.products.length));
    CAT.categories.forEach((c) =>
      chips.appendChild(chip(c.id, `${c.icon} ${c.name}`, CAT.products.filter((p) => p.cat === c.id).length)));
    const grid = $("grid");
    grid.innerHTML = "";
    const list = filtered(shopQuery);
    if (!list.length) { grid.innerHTML = `<p class="empty">Aucun produit.</p>`; return; }
    list.forEach((p) => grid.appendChild(card(p)));
  }
  function chip(id, label, count) {
    const b = document.createElement("div");
    b.className = "chip" + (activeCat === id ? " active" : "");
    b.innerHTML = `${esc(label)} <span class="count">${count}</span>`;
    b.addEventListener("click", () => { activeCat = id; renderShop(); });
    return b;
  }
  function renderSearch() {
    const grid = $("search-grid"); grid.innerHTML = "";
    const q = $("page-search").value.trim().toLowerCase();
    if (!q) { grid.innerHTML = `<p class="empty">Tape pour chercher.</p>`; return; }
    const list = CAT.products.filter((p) => (p.name + " " + p.desc).toLowerCase().includes(q));
    if (!list.length) { grid.innerHTML = `<p class="empty">Aucun résultat.</p>`; return; }
    list.forEach((p) => grid.appendChild(card(p)));
  }

  // ---- cart (selection client-side; pricing/payment server-side) ----
  function lines() {
    const cart = loadCart();
    return Object.keys(cart).map((id) => { const p = pById(id); return p ? { p, qty: cart[id] } : null; }).filter(Boolean);
  }
  function cartTotal() { return lines().reduce((s, l) => s + l.p.price * l.qty, 0); }
  function cartCount() { return Object.values(loadCart()).reduce((s, q) => s + q, 0); }
  function addToCart(id) {
    const cart = loadCart(); cart[id] = (cart[id] || 0) + 1; saveCart(cart);
    updateCartDot();
    if (tg && tg.HapticFeedback) tg.HapticFeedback.impactOccurred("light");
    toast("Ajouté au panier");
  }
  function setQty(id, q) {
    const cart = loadCart(); if (q <= 0) delete cart[id]; else cart[id] = q; saveCart(cart);
    updateCartDot(); renderCart();
  }
  function updateCartDot() {
    const dot = $("cart-dot"), n = cartCount();
    dot.textContent = n; dot.classList.toggle("hidden", n === 0);
    $("wallet-pill-amount").textContent = euro(ONLINE ? balance : cartTotal());
  }

  function renderCart() {
    const list = $("cart-list"), ls = lines();
    list.innerHTML = "";
    if (!ls.length) {
      list.innerHTML = `<p class="empty">Votre panier est vide.</p>`;
      $("cart-footer").classList.add("hidden"); return;
    }
    ls.forEach(({ p, qty }) => {
      const row = document.createElement("div");
      row.className = "row";
      row.innerHTML = `
        <div class="grow"><div class="name">${esc(p.name)}</div>
          <div class="sub">${euro(p.price)} × ${qty} = ${euro(p.price * qty)}</div></div>
        <div class="qty"><button data-a="dec">−</button><span>${qty}</span><button data-a="inc">+</button></div>`;
      row.querySelector('[data-a="dec"]').addEventListener("click", () => setQty(p.id, qty - 1));
      row.querySelector('[data-a="inc"]').addEventListener("click", () => setQty(p.id, qty + 1));
      list.appendChild(row);
    });
    const total = cartTotal();
    $("cart-total").textContent = euro(total);
    const btn = $("checkout-btn");
    if (ONLINE) {
      btn.textContent = balance >= total
        ? `Payer ${euro(total)} avec le solde`
        : `Recharger ${euro(total - balance)} et payer`;
    } else {
      btn.textContent = "Commander";
    }
    $("cart-footer").classList.remove("hidden");
  }

  async function checkout() {
    const ls = lines();
    if (!ls.length) return;
    if (!ONLINE) { // browser demo, no backend
      alert("Ouvre la boutique depuis Telegram pour payer.");
      return;
    }
    const items = ls.map((l) => ({ id: l.p.id, qty: l.qty }));
    const { status, data } = await api("/api/checkout", { items });
    if (status === 200) {
      saveCart({}); balance = data.balance; updateCartDot(); renderCart();
      await refreshMe();
      toast("Commande payée ✅");
      showView("orders");
    } else if (status === 402) {
      // not enough balance: top up the missing amount, then user pays again
      showView("wallet");
      promptTopup(data.missing);
      toast(`Solde insuffisant : +${euro(data.missing)}`);
    } else {
      toast("Erreur au paiement");
    }
  }

  // ---- wallet ----
  function renderWallet(me) {
    $("wallet-balance").textContent = euro(balance);
    const h = $("wallet-history");
    if (h && me && me.history) {
      h.innerHTML = "";
      me.history.forEach((t) => {
        const row = document.createElement("div");
        row.className = "row";
        const sign = t.amount >= 0 ? "+" : "−";
        const label = { topup: "Recharge", spend: "Achat", bonus: "Bonus", refund: "Remboursement" }[t.kind] || t.kind;
        row.innerHTML = `<div class="grow"><div class="name">${label}</div>
          <div class="sub">${new Date(t.created_at * 1000).toLocaleString("fr-FR")}</div></div>
          <div class="price">${sign}${euro(Math.abs(t.amount))}</div>`;
        h.appendChild(row);
      });
    }
  }

  function promptTopup(amountCents) {
    const input = $("topup-amount");
    if (input && amountCents) input.value = (Math.ceil(amountCents / 100)).toString();
  }

  async function doTopup(method) {
    if (!ONLINE) { alert("Ouvre depuis Telegram."); return; }
    const euros = parseFloat(($("topup-amount").value || "0").replace(",", "."));
    const amount = Math.round(euros * 100);
    if (!amount || amount < 100) { toast("Montant min 1,00 €"); return; }
    const { status, data } = await api("/api/topup", { amount, method });
    if (status === 200 && data.method === "card" && data.invoice_link) {
      if (tg && tg.openInvoice) {
        tg.openInvoice(data.invoice_link, (s) => { if (s === "paid") setTimeout(refreshMe, 1500); });
      } else {
        window.open(data.invoice_link, "_blank");
      }
    } else if (status === 200 && data.method === "crypto") {
      showCryptoPay(data);
    } else if (data.error === "card_unavailable") {
      toast("Paiement carte pas encore activé");
    } else if (data.error === "crypto_unconfigured" || data.error === "coin_unavailable") {
      toast("Cette crypto n'est pas encore activée");
    } else if (data.error === "price_unavailable") {
      toast("Cours indisponible, réessaie");
    } else if (data.error && data.error.indexOf("paypal") === 0) {
      toast("PayPal pas encore configuré");
    } else {
      toast("Recharge indisponible");
    }
  }

  let cryptoPoll = null;
  function showCryptoPay(d) {
    if (cryptoPoll) { clearInterval(cryptoPoll); cryptoPoll = null; }
    let ov = $("__crypto");
    if (!ov) {
      ov = document.createElement("div");
      ov.id = "__crypto";
      ov.style.cssText = "position:fixed;inset:0;z-index:200;background:rgba(5,4,10,.92);display:flex;align-items:center;justify-content:center;padding:20px";
      document.body.appendChild(ov);
    }
    const coin = (d.coin || "").toUpperCase();
    ov.innerHTML = `
      <div style="background:var(--card);border:1px solid var(--line);border-radius:18px;padding:22px;max-width:360px;width:100%">
        <div style="font-weight:800;font-size:18px;margin-bottom:4px">Payer en ${esc(coin)}</div>
        <div style="color:var(--muted);font-size:13px;margin-bottom:14px">Envoie le montant EXACT à cette adresse. Le solde est crédité après ${d.confirmations_required} confirmation(s).</div>
        <div style="color:var(--accent-2);font-weight:800;font-size:20px;margin-bottom:2px">${esc(d.amount_crypto)} ${esc(coin)}</div>
        <div style="color:var(--muted);font-size:11px;margin-bottom:10px">Montant exact (unique à ta recharge)</div>
        <div style="background:var(--card-2);border:1px solid var(--line);border-radius:10px;padding:10px;word-break:break-all;font-family:monospace;font-size:13px">${esc(d.address)}</div>
        <div style="display:flex;gap:8px;margin-top:8px">
          <button id="__ccopy" style="flex:1;border:0;background:var(--accent);color:#fff;font-weight:700;border-radius:10px;padding:10px;cursor:pointer">Copier l'adresse</button>
        </div>
        <div id="__cstatus" style="margin-top:12px;text-align:center;color:var(--muted);font-size:13px">En attente du paiement…</div>
        <button id="__cclose" style="width:100%;margin-top:12px;border:1px solid var(--line);background:transparent;color:var(--txt);border-radius:10px;padding:10px;cursor:pointer">Fermer</button>
      </div>`;
    ov.querySelector("#__ccopy").addEventListener("click", () => {
      navigator.clipboard && navigator.clipboard.writeText(d.address);
      toast("Adresse copiée");
    });
    const close = () => { ov.remove(); if (cryptoPoll) clearInterval(cryptoPoll); cryptoPoll = null; };
    ov.querySelector("#__cclose").addEventListener("click", close);
    // Poll confirmation status.
    cryptoPoll = setInterval(async () => {
      const { status, data } = await api("/api/topup/status", { topup_id: d.topup_id });
      if (status !== 200) return;
      const el = $("__cstatus");
      if (data.status === "confirmed") {
        if (el) el.innerHTML = "✅ Paiement confirmé, solde crédité.";
        balance = data.balance; updateCartDot(); refreshMe();
        clearInterval(cryptoPoll); cryptoPoll = null;
        setTimeout(close, 2500);
      } else if (data.status === "expired") {
        if (el) el.textContent = "⛔ Expiré. Relance une recharge.";
        clearInterval(cryptoPoll); cryptoPoll = null;
      }
    }, 15000);
  }

  // ---- orders ----
  function renderOrders(orders) {
    const list = $("orders-list");
    list.innerHTML = "";
    if (!orders || !orders.length) { list.innerHTML = `<p class="empty">Aucune commande.</p>`; return; }
    orders.forEach((o) => {
      const row = document.createElement("div");
      row.className = "row";
      row.innerHTML = `<div class="grow"><div class="name">Commande #${o.id} • ${euro(o.total)}</div>
        <div class="sub">${new Date(o.created_at * 1000).toLocaleString("fr-FR")} • ${esc(o.status)}</div></div>`;
      list.appendChild(row);
    });
  }

  // ---- nav / misc ----
  function showView(v) {
    document.querySelectorAll(".view").forEach((x) => x.classList.add("hidden"));
    $("view-" + v).classList.remove("hidden");
    document.querySelectorAll(".nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === v));
    if (v === "cart") renderCart();
    if ((v === "orders" || v === "wallet") && ONLINE) refreshMe();
    window.scrollTo(0, 0);
  }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  let tt;
  function toast(m) {
    let t = $("__toast");
    if (!t) {
      t = document.createElement("div"); t.id = "__toast";
      t.style.cssText = "position:fixed;left:50%;bottom:96px;transform:translateX(-50%);background:#1a1530;border:1px solid #241d3d;color:#fff;padding:10px 16px;border-radius:999px;z-index:99;font-size:14px;transition:.2s;opacity:0;";
      document.body.appendChild(t);
    }
    t.textContent = m; t.style.opacity = "1";
    clearTimeout(tt); tt = setTimeout(() => (t.style.opacity = "0"), 1500);
  }

  function wire() {
    document.querySelectorAll(".nav button").forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));
    $("avail-toggle").addEventListener("change", (e) => { availOnly = e.target.checked; renderShop(); });
    $("sort-select").addEventListener("change", (e) => { sortMode = e.target.value; renderShop(); });
    $("shop-search").addEventListener("input", (e) => { shopQuery = e.target.value; renderShop(); });
    $("page-search").addEventListener("input", renderSearch);
    $("checkout-btn").addEventListener("click", checkout);
    document.querySelectorAll("[data-topup]").forEach((b) =>
      b.addEventListener("click", () => doTopup(b.dataset.topup)));
  }

  boot();
})();

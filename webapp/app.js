// Mini App logic: catalog browse, cart, orders, checkout via Telegram.WebApp.
(function () {
  "use strict";

  const tg = window.Telegram ? window.Telegram.WebApp : null;
  if (tg) { tg.ready(); tg.expand(); }

  const C = window.CATALOG;
  const CART_KEY = "cc_cart";
  const ORDERS_KEY = "cc_orders";

  let activeCat = "all";
  let availOnly = false;
  let sortMode = "default";
  let shopQuery = "";

  // ---- helpers ----
  const euro = (cents) =>
    (cents / 100).toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " €";
  const $ = (id) => document.getElementById(id);
  const loadCart = () => JSON.parse(localStorage.getItem(CART_KEY) || "{}");
  const saveCart = (c) => localStorage.setItem(CART_KEY, JSON.stringify(c));
  const loadOrders = () => JSON.parse(localStorage.getItem(ORDERS_KEY) || "[]");
  const productById = (id) => C.products.find((p) => p.id === id);

  // ---- catalog rendering ----
  function filteredProducts(query) {
    let list = C.products.slice();
    if (activeCat !== "all") list = list.filter((p) => p.cat === activeCat);
    if (availOnly) list = list.filter((p) => p.stock);
    const q = (query || "").trim().toLowerCase();
    if (q) list = list.filter((p) => (p.name + " " + p.desc).toLowerCase().includes(q));
    if (sortMode === "price-asc") list.sort((a, b) => a.price - b.price);
    else if (sortMode === "price-desc") list.sort((a, b) => b.price - a.price);
    else if (sortMode === "name") list.sort((a, b) => a.name.localeCompare(b.name));
    return list;
  }

  function productCard(p) {
    const el = document.createElement("div");
    el.className = "card";
    const catIcon = (C.categories.find((c) => c.id === p.cat) || {}).icon || "📦";
    el.innerHTML = `
      <div class="thumb">${catIcon}</div>
      <div class="body">
        <div class="name">${esc(p.name)}</div>
        <div class="desc">${esc(p.desc)}</div>
        <div class="foot">
          <span class="price">${euro(p.price)}</span>
          ${p.stock
            ? `<button class="add">+ Panier</button>`
            : `<span class="oos">Rupture</span>`}
        </div>
      </div>`;
    const btn = el.querySelector(".add");
    if (btn) btn.addEventListener("click", () => addToCart(p.id));
    return el;
  }

  function renderShop() {
    $("catalog-count").textContent = C.products.length + " produits";
    $("avail-label").textContent = availOnly ? "En stock" : "Tout";

    const chips = $("chips");
    chips.innerHTML = "";
    const all = chipEl("all", "▦ Tout", C.products.length);
    chips.appendChild(all);
    C.categories.forEach((c) => {
      const n = C.products.filter((p) => p.cat === c.id).length;
      chips.appendChild(chipEl(c.id, `${c.icon} ${c.name}`, n));
    });

    const grid = $("grid");
    grid.innerHTML = "";
    const list = filteredProducts(shopQuery);
    if (!list.length) { grid.innerHTML = `<p class="empty">Aucun produit.</p>`; return; }
    list.forEach((p) => grid.appendChild(productCard(p)));
  }

  function chipEl(id, label, count) {
    const b = document.createElement("div");
    b.className = "chip" + (activeCat === id ? " active" : "");
    b.innerHTML = `${esc(label)} <span class="count">${count}</span>`;
    b.addEventListener("click", () => { activeCat = id; renderShop(); });
    return b;
  }

  function renderSearch() {
    const grid = $("search-grid");
    grid.innerHTML = "";
    const q = $("page-search").value.trim().toLowerCase();
    if (!q) { grid.innerHTML = `<p class="empty">Tape pour chercher.</p>`; return; }
    const list = C.products.filter((p) => (p.name + " " + p.desc).toLowerCase().includes(q));
    if (!list.length) { grid.innerHTML = `<p class="empty">Aucun résultat.</p>`; return; }
    list.forEach((p) => grid.appendChild(productCard(p)));
  }

  // ---- cart ----
  function cartLines() {
    const cart = loadCart();
    return Object.keys(cart)
      .map((id) => { const p = productById(id); return p ? { p, qty: cart[id] } : null; })
      .filter(Boolean);
  }
  function cartTotal() {
    return cartLines().reduce((s, l) => s + l.p.price * l.qty, 0);
  }
  function cartCount() {
    const cart = loadCart();
    return Object.values(cart).reduce((s, q) => s + q, 0);
  }
  function addToCart(id) {
    const cart = loadCart();
    cart[id] = (cart[id] || 0) + 1;
    saveCart(cart);
    updateCartDot();
    if (tg && tg.HapticFeedback) tg.HapticFeedback.impactOccurred("light");
    toast("Ajouté au panier");
  }
  function setQty(id, qty) {
    const cart = loadCart();
    if (qty <= 0) delete cart[id]; else cart[id] = qty;
    saveCart(cart);
    updateCartDot();
    renderCart();
  }
  function updateCartDot() {
    const dot = $("cart-dot");
    const n = cartCount();
    dot.textContent = n;
    dot.classList.toggle("hidden", n === 0);
    $("wallet-pill-amount").textContent = euro(cartTotal());
  }

  function renderCart() {
    const list = $("cart-list");
    const lines = cartLines();
    list.innerHTML = "";
    if (!lines.length) {
      list.innerHTML = `<p class="empty">Votre panier est vide.</p>`;
      $("cart-footer").classList.add("hidden");
      return;
    }
    lines.forEach(({ p, qty }) => {
      const row = document.createElement("div");
      row.className = "row";
      row.innerHTML = `
        <div class="grow">
          <div class="name">${esc(p.name)}</div>
          <div class="sub">${euro(p.price)} × ${qty} = ${euro(p.price * qty)}</div>
        </div>
        <div class="qty">
          <button data-a="dec">−</button>
          <span>${qty}</span>
          <button data-a="inc">+</button>
        </div>`;
      row.querySelector('[data-a="dec"]').addEventListener("click", () => setQty(p.id, qty - 1));
      row.querySelector('[data-a="inc"]').addEventListener("click", () => setQty(p.id, qty + 1));
      list.appendChild(row);
    });
    $("cart-total").textContent = euro(cartTotal());
    $("cart-footer").classList.remove("hidden");
  }

  function checkout() {
    const lines = cartLines();
    if (!lines.length) return;
    const order = {
      type: "order",
      createdAt: Date.now(),
      currency: C.currency,
      total: cartTotal(),
      items: lines.map((l) => ({ id: l.p.id, name: l.p.name, price: l.p.price, qty: l.qty })),
    };
    // persist locally for the "Commandes" tab
    const orders = loadOrders();
    orders.unshift({ ...order, status: "envoyée" });
    localStorage.setItem(ORDERS_KEY, JSON.stringify(orders.slice(0, 50)));

    // hand the order to the bot
    if (tg) {
      tg.sendData(JSON.stringify(order));
      tg.close();
    } else {
      alert("Commande (démo) : " + euro(order.total));
    }
    saveCart({});
    updateCartDot();
    renderCart();
    renderOrders();
  }

  function renderOrders() {
    const list = $("orders-list");
    const orders = loadOrders();
    list.innerHTML = "";
    if (!orders.length) { list.innerHTML = `<p class="empty">Aucune commande.</p>`; return; }
    orders.forEach((o, i) => {
      const when = new Date(o.createdAt).toLocaleString("fr-FR");
      const row = document.createElement("div");
      row.className = "row";
      row.innerHTML = `
        <div class="grow">
          <div class="name">Commande #${orders.length - i} • ${euro(o.total)}</div>
          <div class="sub">${when} • ${o.items.length} article(s) • ${esc(o.status)}</div>
        </div>`;
      list.appendChild(row);
    });
  }

  // ---- navigation ----
  function showView(view) {
    document.querySelectorAll(".view").forEach((v) => v.classList.add("hidden"));
    $("view-" + view).classList.remove("hidden");
    document.querySelectorAll(".nav button").forEach((b) =>
      b.classList.toggle("active", b.dataset.view === view));
    if (view === "cart") renderCart();
    if (view === "orders") renderOrders();
    if (view === "wallet") $("wallet-balance").textContent = "0,00 €";
    window.scrollTo(0, 0);
  }

  // ---- misc ----
  function esc(s) {
    return String(s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  let toastTimer;
  function toast(msg) {
    let t = $("__toast");
    if (!t) {
      t = document.createElement("div");
      t.id = "__toast";
      t.style.cssText =
        "position:fixed;left:50%;bottom:96px;transform:translateX(-50%);background:#1a1530;" +
        "border:1px solid #241d3d;color:#fff;padding:10px 16px;border-radius:999px;" +
        "z-index:99;font-size:14px;transition:.2s;opacity:0;";
      document.body.appendChild(t);
    }
    t.textContent = msg;
    t.style.opacity = "1";
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (t.style.opacity = "0"), 1400);
  }

  // ---- wire up ----
  document.querySelectorAll(".nav button").forEach((b) =>
    b.addEventListener("click", () => showView(b.dataset.view)));
  $("avail-toggle").addEventListener("change", (e) => { availOnly = e.target.checked; renderShop(); });
  $("sort-select").addEventListener("change", (e) => { sortMode = e.target.value; renderShop(); });
  $("shop-search").addEventListener("input", (e) => { shopQuery = e.target.value; renderShop(); });
  $("page-search").addEventListener("input", renderSearch);
  $("checkout-btn").addEventListener("click", checkout);

  renderShop();
  updateCartDot();
})();

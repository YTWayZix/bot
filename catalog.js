// Catalogue de démonstration — produits/services LÉGITIMES centercloud.
// Prix en centimes. Remplacez librement par votre vrai catalogue.
window.CATALOG = {
  currency: "EUR",
  categories: [
    { id: "sites", name: "Sites web", icon: "🌐" },
    { id: "design", name: "Design", icon: "🎨" },
    { id: "saas", name: "SaaS & apps", icon: "⚙️" },
    { id: "services", name: "Services", icon: "🧩" },
  ],
  products: [
    { id: "site-vitrine", cat: "sites", name: "Site vitrine", desc: "Site 1 à 5 pages, responsive, SEO de base.", price: 49900, stock: true },
    { id: "site-ecommerce", cat: "sites", name: "Boutique e-commerce", desc: "Catalogue, panier, paiement, back-office.", price: 129900, stock: true },
    { id: "landing", cat: "sites", name: "Landing page", desc: "Page de conversion optimisée.", price: 24900, stock: true },
    { id: "logo", cat: "design", name: "Logo + charte", desc: "Logo vectoriel et mini charte graphique.", price: 19900, stock: true },
    { id: "maquette", cat: "design", name: "Maquette UI (Figma)", desc: "Maquette haute-fidélité, 5 écrans.", price: 34900, stock: true },
    { id: "banniere", cat: "design", name: "Pack bannières", desc: "Visuels réseaux sociaux, 10 formats.", price: 9900, stock: true },
    { id: "mvp-saas", cat: "saas", name: "MVP SaaS", desc: "Appli web MVP, auth + base de données.", price: 299900, stock: true },
    { id: "bot-telegram", cat: "saas", name: "Bot Telegram", desc: "Bot sur mesure (commandes, paiement).", price: 79900, stock: true },
    { id: "integration-api", cat: "saas", name: "Intégration API", desc: "Connexion à une API tierce.", price: 39900, stock: false },
    { id: "maintenance", cat: "services", name: "Maintenance mensuelle", desc: "Mises à jour, sauvegardes, support.", price: 5900, stock: true },
    { id: "audit-seo", cat: "services", name: "Audit SEO", desc: "Analyse + plan d'action référencement.", price: 14900, stock: true },
    { id: "hebergement", cat: "services", name: "Hébergement + nom de domaine", desc: "Mise en ligne, domaine 1 an.", price: 7900, stock: true },
  ],
};

(()=> {
 const key = "vortex_cerebro_tarjetas_cerradas_v1";
 let saved = {};
 try { saved = JSON.parse(localStorage.getItem(key) || "{}") || {}; } catch (_) { saved = {}; }
 const cards = [
  [".cerebro-metricas", "Indicadores del Cerebro"],
  [".cerebro-comparacion", "Comparación de precisión"],
  [".cerebro-proteccion", "Protección del Cerebro"],
  [".cerebro-tarjetas-cabecera", "Tarjetas experimentales"],
  [".cerebro-agenda-bloque", "Tarjetas de partidos"]
 ];
 let index = 0;
 cards.forEach(([selector, label]) => {
  document.querySelectorAll("#panelCerebro " + selector).forEach(card => {
   if (card.querySelector(":scope > .cerebro-card-toggle")) return;
   const id = "card_" + (index++);
   const button = document.createElement("button");
   button.type = "button";
   button.className = "cerebro-card-toggle";
   card.dataset.cerebroCardId = id;
   card.dataset.cerebroCollapsed = String(saved[id] === true);
   const paint = () => {
    const closed = card.dataset.cerebroCollapsed === "true";
    button.textContent = (closed ? "＋ Abrir · " : "－ Cerrar · ") + label;
    button.setAttribute("aria-expanded", String(!closed));
   };
   button.addEventListener("click", () => {
    const next = card.dataset.cerebroCollapsed !== "true";
    card.dataset.cerebroCollapsed = String(next);
    saved[id] = next;
    try { localStorage.setItem(key, JSON.stringify(saved)); } catch (_) {}
    paint();
   });
   card.insertBefore(button, card.firstChild);
   paint();
  });
 });
})();

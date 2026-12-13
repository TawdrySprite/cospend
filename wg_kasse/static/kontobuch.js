// Abhakliste: jeder Klick wird sofort gespeichert (ohne Neuladen der Seite)
const nurOffene = document.getElementById("nuroffene");
function zaehlen() {
  const alle = document.querySelectorAll("#kontobuch input.haken");
  const an = document.querySelectorAll("#kontobuch input.haken:checked");
  document.getElementById("anzahl-abgehakt").textContent = an.length;
  alle.forEach(h => {
    const zeile = h.closest("tr");
    zeile.className = h.checked ? "abgehakt" : "offen";
    zeile.hidden = nurOffene.checked && h.checked;
  });
}
document.querySelectorAll("#kontobuch input.haken").forEach(h => h.addEventListener("change", async () => {
  const daten = new FormData();
  daten.append("tabelle", h.dataset.tabelle);
  daten.append("nr", h.dataset.nr); daten.append("an", h.checked ? "1" : "0");
  const antwort = await fetch(document.getElementById("kontobuch").dataset.hakenUrl, {method: "POST", body: daten});
  if (!antwort.ok) { h.checked = !h.checked; alert((await antwort.json()).fehler || "Nicht gespeichert."); }
  zaehlen();
}));
nurOffene.addEventListener("change", zaehlen);

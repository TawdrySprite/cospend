/* Bedienung der Eingabetabelle (id="eingabe"): Tab, neue Zeilen, Summe, Entwurf im Browser. */
function bearbeiten(nr, an) {
  document.getElementById("anzeige-" + nr).hidden = an;
  const zeile = document.getElementById("bearbeiten-" + nr);
  zeile.hidden = !an;
  if (an) zeile.querySelector("input, select").focus();
}
const tabelle = document.getElementById("eingabe");
if (tabelle) {
  const form = document.getElementById("eingabeformular");
  const koerper = tabelle.tBodies[0];
  const entwurfSchluessel = tabelle.dataset.entwurf;
  // Werte einer Zeile: alle Eingabefelder AUSSER den Kästchen (ein Kästchen hat immer den Wert "on";
  // sein Zustand steht im versteckten Feld daneben: "ja" oder leer).
  const FELDER = "input:not([type=checkbox]), select";
  function hakenAbgleichen() {
    koerper.querySelectorAll("input.haken").forEach(k => { k.checked = k.previousElementSibling.value === "ja"; });
  }

  // --- Entwurf: nicht gespeicherte Zeilen im Browser merken --------------------
  function zeilenLesen() {
    return [...koerper.rows].map(tr => [...tr.querySelectorAll(FELDER)].map(f => f.value))
                            .filter(werte => werte.some(w => w.trim() !== ""));
  }
  function entwurfSpeichern() {
    try {
      const zeilen = zeilenLesen();
      if (zeilen.length) localStorage.setItem(entwurfSchluessel, JSON.stringify(zeilen));
      else localStorage.removeItem(entwurfSchluessel);
    } catch (e) { /* Browser erlaubt keinen Speicher – dann eben ohne Entwurf */ }
  }
  function entwurfLaden() {
    try { return JSON.parse(localStorage.getItem(entwurfSchluessel) || "[]"); } catch (e) { return []; }
  }
  function entwurfLoeschen() {
    try { localStorage.removeItem(entwurfSchluessel); } catch (e) {}
  }

  function nummerieren() { [...koerper.rows].forEach((tr, i) => tr.cells[0].textContent = i + 1); }
  function neueZeile() {
    const tr = document.getElementById("vorlage").content.firstElementChild.cloneNode(true);
    koerper.appendChild(tr); nummerieren(); return tr;
  }
  function zahl(text) {              // "1.234,56" oder "12.5" -> Zahl (nur für die Summenanzeige)
    text = text.replace(/[€\s]/g, "");
    if (text.includes(",")) text = text.replace(/\./g, "").replace(",", ".");
    const z = parseFloat(text); return isNaN(z) ? 0 : z;
  }
  function summeZeigen() {
    const anzeige = document.getElementById("summe");
    if (!anzeige) return;                                   // Tabelle ohne Betragsspalte
    const s = [...koerper.querySelectorAll("input.betrag")].reduce((a, e) => a + zahl(e.value), 0);
    anzeige.textContent = s.toLocaleString("de-DE", {minimumFractionDigits: 2, maximumFractionDigits: 2}) + " €";
  }
  // Unten steht immer eine leere Zeile: Sobald in der letzten Zeile etwas eingetragen wird, kommt eine neue dazu.
  function zeileBeiBedarf() {
    const letzte = koerper.rows[koerper.rows.length - 1];
    if (letzte && [...letzte.querySelectorAll(FELDER)].some(f => f.value.trim() !== "")) {
      neueZeile(); kmVorschlagen();
    }
  }
  tabelle.addEventListener("input", () => zeileBeiBedarf());
  tabelle.addEventListener("change", () => zeileBeiBedarf());

  // --- Fahrtenbuch: "Für wen"-Spalten -------------------------------------------
  // "+" ganz rechts hängt eine Spalte an – aber nur, wenn höchstens eine "Für wen"-Spalte noch leer ist.
  // Zusätzliche Spalten (ab der 6.) haben ein "×" zum Entfernen, solange sie leer sind.
  const GRUNDSPALTEN = 5;
  const vorlageZeile = document.getElementById("vorlage").content.firstElementChild;
  const letzteFuerWen = () => [...vorlageZeile.querySelectorAll("select")].filter(s => /^m\d+$/.test(s.name)).pop();
  const alleZeilen = () => [tabelle.tHead.rows[0], ...koerper.rows, tabelle.tFoot.rows[0], vorlageZeile];
  const fuerWenIndizes = () => [...vorlageZeile.cells].map((td, i) => td.querySelector("select[name^=m]") &&
                                  /^m\d+$/.test(td.querySelector("select").name) ? i : -1).filter(i => i >= 0);
  const spalteLeer = i => [...koerper.rows].every(tr => !tr.cells[i].querySelector("select").value);
  const spaltenKnopf = document.getElementById("neuespalte");

  function spalteHinzu() {
    const letzte = letzteFuerWen();
    const index = [...vorlageZeile.cells].indexOf(letzte.closest("td"));
    const n = parseInt(letzte.name.slice(1)) + 1;
    alleZeilen().forEach(tr => {
      const neu = tr.cells[index].cloneNode(true);
      neu.querySelectorAll("select").forEach(s => { s.name = "m" + n; s.value = ""; });
      tr.cells[index].after(neu);
    });
    spaltenPruefen();
  }
  function spalteEntfernen(i) {
    alleZeilen().forEach(tr => tr.cells[i].remove());
    spaltenPruefen(); entwurfSpeichern();
  }
  function spaltenPruefen() {                        // Überschriften, "×" und "+" auf den aktuellen Stand bringen
    if (!spaltenKnopf) return;
    const indizes = fuerWenIndizes();
    const kopf = tabelle.tHead.rows[0];
    indizes.forEach((i, nr) => {
      const th = kopf.cells[i];
      th.textContent = "Für wen " + (nr + 1);
      if (nr >= GRUNDSPALTEN && spalteLeer(i)) {
        const weg = document.createElement("button");
        weg.type = "button"; weg.className = "klein spalteweg"; weg.textContent = "×"; weg.title = "leere Spalte entfernen";
        weg.onclick = () => spalteEntfernen(i);
        th.append(" ", weg);
      }
    });
    const leere = indizes.filter(spalteLeer).length;
    spaltenKnopf.disabled = leere >= 2;
    spaltenKnopf.title = leere >= 2 ? "Es gibt noch leere „Für wen“-Spalten" : "weitere „Für wen“-Spalte";
  }
  function leereZusatzspaltenWeg() {                 // von rechts nach links, damit die Indizes stimmen
    if (!spaltenKnopf) return;
    fuerWenIndizes().slice(GRUNDSPALTEN).reverse().filter(spalteLeer)
      .forEach(i => alleZeilen().forEach(tr => tr.cells[i].remove()));
    spaltenPruefen();
  }
  if (spaltenKnopf) {
    spaltenKnopf.onclick = () => { spalteHinzu(); entwurfSpeichern(); };
    tabelle.addEventListener("change", spaltenPruefen);
  }

  // --- Fahrtenbuch: km-Stand Anfang = Ende der vorigen Fahrt (nur Anzeige) -------
  const letzterKm = document.getElementById("letzterkm");
  function kmVorschlagen() {
    if (!letzterKm) return;
    let vorher = letzterKm.dataset.km;
    [...koerper.rows].forEach(tr => {
      const anfang = tr.querySelector(".km-anfang"), ende = tr.querySelector("input[name=km_ende]");
      if (!anfang || !ende) return;
      anfang.textContent = vorher;
      vorher = /^\d+$/.test(ende.value.trim()) ? ende.value.trim() : "";   // nur die nächste Zeile bekommt einen Vorschlag
    });
  }
  tabelle.addEventListener("input", kmVorschlagen);

  tabelle.addEventListener("input", () => { summeZeigen(); entwurfSpeichern(); });
  tabelle.addEventListener("change", entwurfSpeichern);
  tabelle.addEventListener("keydown", e => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); form.requestSubmit(); return; }
    if (e.key === "Enter") {                                        // Enter speichert nicht versehentlich,
      e.preventDefault();                                           // drückt aber einen Knopf
      if (e.target.tagName === "BUTTON") e.target.click();
      return;
    }
    if (e.key === "Tab" && !e.shiftKey) {
      const felder = [...koerper.querySelectorAll("input, select, button")].filter(f => f.type !== "hidden");
      if (e.target === felder[felder.length - 1]) {
        e.preventDefault(); neueZeile().querySelector("input,select").focus();
      }
    }
  });
  // Beim Öffnen der Seite:
  if (tabelle.dataset.gespeichert === "1") {
    entwurfLoeschen();                                   // gerade erfolgreich gespeichert
    const adresse = new URL(location.href);              // Merkmal aus der Adresse entfernen,
    adresse.searchParams.delete("gespeichert");          // damit ein späteres Neuladen keinen
    history.replaceState(null, "", adresse);             // neuen Entwurf löscht
  } else if (zeilenLesen().length) {
    entwurfSpeichern();                                  // Seite mit Fehlern: Zeilen sofort sichern
  } else {
    const entwurf = entwurfLaden();                      // leere Tabelle: Entwurf zurückholen
    if (entwurf.length) {
      while (koerper.rows.length < entwurf.length + 3) neueZeile();
      const felderJeZeile = () => koerper.rows[0].querySelectorAll(FELDER).length;
      const breiteste = Math.max(...entwurf.map(w => w.length));
      while (letzteFuerWen() && felderJeZeile() < breiteste) spalteHinzu();   // Entwurf hatte mehr "Für wen"-Spalten
      entwurf.forEach((werte, i) => {
        [...koerper.rows[i].querySelectorAll(FELDER)].forEach((f, j) => { f.value = werte[j] ?? ""; });
      });
      leereZusatzspaltenWeg();                           // leer gebliebene Zusatzspalten nicht mitschleppen
      hakenAbgleichen();
      document.getElementById("entwurfhinweis").hidden = false;
    }
  }
  document.getElementById("entwurfverwerfen").onclick = () => {
    if (!confirm("Entwurf wirklich verwerfen? Die nicht gespeicherten Zeilen gehen verloren.")) return;
    entwurfLoeschen();
    koerper.querySelectorAll(FELDER).forEach(f => { f.value = ""; });
    leereZusatzspaltenWeg();
    hakenAbgleichen();
    document.getElementById("entwurfhinweis").hidden = true;
    summeZeigen();
  };
  summeZeigen();
  kmVorschlagen();
  if (spaltenKnopf) {                                    // leere Zusatzspalten (z. B. nach Fehlern) weg
    leereZusatzspaltenWeg();
    if (zeilenLesen().length && tabelle.dataset.gespeichert !== "1") entwurfSpeichern();
  }
  zeileBeiBedarf();                                     // … und unten wieder eine leere Zeile
  const erstesFeld = koerper.querySelector("tr.fehler input, tr.fehler select") || koerper.querySelector("input, select");
  if (erstesFeld) erstesFeld.focus();
}

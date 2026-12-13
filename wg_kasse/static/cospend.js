// CoSpend – kleine Hilfen für alle Seiten (eingebunden in templates/base.html)

// Fragt vor dem Stornieren/Löschen nach dem Grund und schreibt ihn ins Formular (Feld „grund“).
function grundFragen(form, was) {
  const grund = prompt("Warum wird dieser Eintrag " + was + "? (steht im Protokoll)");
  if (!grund) return false;
  form.grund.value = grund;
  return true;
}

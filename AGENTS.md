# Architektur zuerst

Bei Vision, Architektur und Weiterentwicklung ist die Reihenfolge verbindlich.

1. Formuliere die größtmögliche sinnvolle Fähigkeit des Gesamtsystems. Benenne die bisherige Grenze und was nach ihrem Wegfall möglich wird.
2. Entwirf und baue zuerst die tragende Architektur. Lege fest, welche Begriffe, Verträge, Datenflüsse, Zustände, Rechte und Ausführungswege allgemein sind und was ausschließlich in einen Adapter gehört.
3. Belege die Allgemeinheit am laufenden Kern. Entferne gedanklich und praktisch den ersten Anwendungsfall. Die zentrale Fähigkeit muss danach weiterhin funktionieren. Weise am Kern nach, wie ein neuer Anwendungsbereich ohne Änderungen an der Architektur hinzukommt.
4. Erst dann folgen konkrete Produkte, Integrationen und fachliche Abnahmen. Geschäftsvorfälle, Einzelwerte, Modellvergleiche und Sonderfälle erst bearbeiten, wenn diese Phase erreicht ist oder sie die Architektur tatsächlich blockieren oder widerlegen. Explizite Detailaufträge bleiben Detailaufträge.
5. Berichte Fortschritt anhand neu geschaffener allgemeiner Fähigkeiten und offener Architekturfragen. Wenn der Auftrag als zu klein gedacht korrigiert wird, beende die Detailarbeit sofort, überprüfe das Grundprinzip und ändere die tatsächliche Arbeitsrichtung.

## Transcend

Die Architektur muss sich ohne den ersten Anwendungsfall bauen, erklären und ausführen lassen. Das Paket transcend/ ist der allgemeine Kern. Es kennt Programme, Verträge, Daten, Zustandsübergänge, Rechte und Belege. Ein fremdes System wird ausschließlich über einen Vertrag und einen Adapter angeschlossen.

Shopware und Ecommerce Extensions sind der erste Integrationsfall. Sie geben weder die Sprache noch die primitiven Operationen, das Paketformat oder die Roadmap des Kerns vor. Beginne die Arbeit mit STRATEGY.md. Bei Änderungen am Kern zuerst den isolierten Architekturtest mit `python3 tests/test_transcend_kernel.py` ausführen. Gib an, welche allgemeine Fähigkeit jetzt existiert, was noch Annahme ist und welche Grenze bleibt.

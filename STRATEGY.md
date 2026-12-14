# Transcend · Architektur und Strategie

## Das Ziel

Software entsteht im Moment des Bedarfs. Menschen und Agenten können eine Fähigkeit aus einer bestehenden Anwendung übernehmen, mit anderen Fähigkeiten verbinden, ihr Verhalten ändern und das Ergebnis als eigene Anwendung weitergeben. Jede dieser Operationen muss auch dann funktionieren, wenn das ursprüngliche Modell, der Autor und die erste Benutzeroberfläche verschwinden.

Das Produkt ist ein offenes, ausführbares Anwendungsmodell. Ein Leser kann verstehen, wie die Anwendung Daten verarbeitet, welche Änderungen sie vorschlägt, welche Außenwelt sie benötigt und mit welchen Berechtigungen sie laufen könnte. Ein zweiter Host kann dieselbe Version ausführen. Das ist der Anspruch, an dem die Architektur gemessen wird.

## Die fundamentale Entscheidung

Die kleinste Einheit ist ein typisierter Zustandsübergang. Auch ein bestehendes Programm kann einen solchen Übergang über einen Adapter anbieten. Eine Anwendung entsteht durch die Komposition dieser Übergänge. Aufruf, Beobachtung und Änderung sind getrennte Operationen. Die Maschine kann einen fehlenden Teil der Welt als offene Anforderung zurückgeben.

```mermaid
flowchart TD
    A["Mensch oder Agent"] --> E["Strukturelle Änderung"]
    B["Bestehende Software"] --> I["Import und Verträge"]
    I --> G["Anwendungsgraph"]
    E --> G
    G --> C["Typprüfung und Abhängigkeiten"]
    C --> V["Unveränderliche Version"]
    V --> D["Werkzeuge und Ansichten"]
    V --> R["Ausführung"]
    H["Host und Rechte"] --> R
    R --> Q["Offene Leseanforderung"]
    Q --> H
    R --> P["Vorschlag mit Nachweisen"]
    P --> T["Autorisierte Transaktion"]
    T --> J["Zustand und Journal"]
    T --> O["Ausstehende Außenwirkungen"]
    J --> R
```

Jede Version hat drei voneinander getrennte Identitäten. Der Inhalt bestimmt die Programmversion. Der Betreiber bestimmt die Bindung an Dienste und Rechte. Die laufende Instanz besitzt Zustand und Historie. Änderungen an einer Ebene dürfen die anderen nicht stillschweigend umschreiben.

## Reihenfolge

1. Einen Kern schaffen, der Programme erzeugen, zusammensetzen, prüfen, ausführen, ändern und übertragen kann. Er muss ohne installierte Fachanwendungen, Sprachmodelle, Netzwerk und produktive Daten nachweisbar laufen.
2. Dieselbe Repräsentation für interaktive Oberflächen, menschliche Entwickler und Agenten öffnen. Der Agent liest nur den benötigten Ausschnitt, schlägt eine Änderung vor und erhält die betroffenen Verträge, Rechte und Konsequenzen zurück.
3. Bestehende Software über abgestufte Ausführung einbinden. Der Anbieter kann eine Fähigkeit selbst betreiben, als ausführbares Modul liefern oder ihre Übersetzung mit unabhängigen Belegen freigeben. Fehlende Abhängigkeiten bleiben sichtbar.
4. Erst dann den ersten Fachbereich anschließen. Shopware dient als erster Host für Erweiterungen. Seine Fachbegriffe bleiben im Profil.
5. Die Spezifikation erst nach einem zweiten unabhängig entwickelten Empfänger und reproduzierbaren Konformitätstests zur Standardisierung vorschlagen.

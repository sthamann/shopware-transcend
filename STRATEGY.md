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

## Der strategische Hebel

Heute muss ein Agent für eine neue Aufgabe häufig zwischen vorhandenen Schnittstellen und neuem Quellcode wählen. Wir wollen eine dritte Möglichkeit schaffen. Der Agent baut genau die fehlende Anwendung aus vorhandenen Fähigkeiten und den Regeln des Nutzers. Sie kann nur für eine Sitzung existieren, später als dauerhafte Anwendung übernommen werden oder selbst wieder eine Fähigkeit für die nächste Anwendung liefern. Erzeugen und Virtualisieren laufen im selben Modell zusammen.

Die zentrale Produkteigenschaft ist, dass **das Ergebnis wieder als Baustein verwendbar ist**. Dafür müssen alle Werkzeuge dasselbe Programm bearbeiten. Eine erzeugte App lässt sich öffnen, untersuchen, teilen, in eine größere App einbauen und als eigene Version weiterentwickeln. Ein Modellwechsel darf keine Neugenerierung verlangen. Eine Änderung am Modell darf keine laufende Version verändern.

Das eröffnet drei eigenständige Produkte mit gemeinsamer Technik.

| Produkt | Wer gewinnt was? | Strategische Entscheidung |
| --- | --- | --- |
| Offenes Format und lokale Laufzeit | Entwickler und Agentenanbieter können Programme erzeugen, prüfen und auf einem anderen Host weiterverwenden. | Spezifikation, Referenzprogramme, Tests und lokale Ausführung offen halten. |
| Verwalteter Betrieb | Betreiber können eigene Dienste, Daten, Freigaben, Verteilung und Nachweise über viele Instanzen verwalten. | Betrieb, garantierte Verfügbarkeit, Migration und Governance als kommerzielles Angebot prüfen. |
| Netzwerk für Fähigkeiten | Hersteller können Implementierungen liefern oder unter eigener Kontrolle betreiben. Nutzer können passende Angebote vergleichen, verbinden und austauschen. | Erst nach Portabilitätsnachweis einen Katalog mit Herkunft, Nutzungsrechten, Kosten und überprüfbaren Zusagen aufbauen. |

Der dauerhafte Vorteil wäre das wachsende Angebot verifizierter, kombinierbarer Funktionen samt Anschluss an reale Systeme. Die Dateiendung kann jeder kopieren. Eine Installation, deren Fähigkeiten sich sofort sinnvoll weiterverwenden lassen, ist wesentlich schwerer nachzubauen.

## Welche Abstraktion tragen muss

Eine Aktion nimmt typisierte Daten und den bisherigen Zustand entgegen. Die Maschine liefert entweder eine offene Leseanforderung, eine begründete Ablehnung oder einen Vorschlag mit Rückgabe, Folgezustand und geordneten Außenwirkungen. Ein Dienst kann fehlende Beobachtungen liefern. Eine andere App kann die offene Funktion direkt übernehmen. Die Operation bleibt für ihren Aufrufer gleich, sofern ihr beobachtbares Verhalten erhalten bleibt.

| Ebene | Was gehört hinein? | Wer entscheidet? |
| --- | --- | --- |
| Programm | Datentypen, Anfangszustand, Aktionen, Abhängigkeiten, benannte Ressourcen | Autor oder Agent mit Versionsbezug |
| Bindung | Zugelassene Einstiegspunkte, benötigte Datenrechte, Dienstversionen und Instanzbezug | Betreiber |
| Ausführung | Konkrete Eingaben, Beobachtungen, vorgeschlagene Änderungen und Außenwirkungen | Deterministische Maschine |
| Instanz | Bestätigter Zustand, Versionsfolge, ausstehende Zustellungen, Belege | Vertrauenswürdiger Host |
| Darstellung | Aufruf aus einem Werkzeug, einem Formular oder einer späteren grafischen Ansicht | Client innerhalb der freigegebenen Verträge |

**Eine Anwendung darf unvollständig sein und trotzdem nutzbar bleiben.** Fehlende Fähigkeiten erscheinen als explizite Verträge. Unabhängige Aktionen bleiben verfügbar. Für jede Abhängigkeit kann der Host später zwischen drei Formen wählen.

1. Vollständig lokales Verhalten liegt als ausführbarer Graph vor.
2. Ein zugelassenes Modul implementiert den Vertrag in einer isolierten Laufzeit. Dazu brauchen wir eine versionierte Schnittstelle, Ressourcenlimits und einen engen Zugriff auf Hostfunktionen.
3. Der Originalanbieter führt die Funktion hinter einer stabilen Schnittstelle aus. Geheimnisse, interne Daten und geschützte Logik verbleiben dort.

Der aktuelle Kern kann lokale Graphen verbinden und offene Leseanforderungen oder geplante Zustellungen an den Betreiber übergeben. Modulbetrieb und produktive Anbieteranbindung sind weitere Arbeit. Ist kein zulässiger Weg verfügbar, wird die Abhängigkeit sichtbar blockiert. Ein unbekanntes externes System lässt sich aus endlich vielen Beobachtungen nicht vollständig rekonstruieren. Jede Aussage über Portabilität muss deshalb ihren Geltungsbereich nennen.

## Wie ein Agent im Moment des Bedarfs Software baut

1. **Ziel klären.** Der Auftrag beschreibt das gewünschte Ergebnis, verfügbare Daten, erlaubte Folgen und mindestens eine überprüfbare Erwartung. Die Erwartung bleibt unabhängig vom erzeugten Programm.
2. **Vorhandenes finden.** Der Agent erhält zunächst einen Katalog und die offenen Verträge. Gezielt lädt er nur die für eine Aktion relevanten Abhängigkeiten. Bei mehreren Kandidaten vergleicht er das tatsächliche Verhalten. Typgleichheit allein bedeutet keine Austauschbarkeit.
3. **Fehlendes erzeugen.** Der Agent schlägt eine neue Struktur oder eine Änderung relativ zu einer bekannten Version vor. Der Compiler berechnet Abhängigkeiten, betroffene Aufrufer und benötigte Rechte. Fehlt Wissen, bleibt ein offener Vertrag.
4. **Prüfen und ausprobieren.** Der Autor darf Entwürfe simulieren. Betreiber prüfen geänderte Rechte und vergleichen Ergebnisse, Zustände und Außenwirkungen auf vorab festgelegten Eingaben. Ein weiterer Host kann den Übergang nachrechnen.
5. **Verwenden.** Für eine vorübergehende Aufgabe reicht eine isolierte Instanz. Für den dauerhaften Betrieb übernimmt der Betreiber eine konkrete Version, bindet seine Dienste und gibt die erlaubten Operationen frei.
6. **Weiterentwickeln.** Eine zweite Person oder ein anderer Agent kann ein Teilprogramm austauschen, die betroffenen Verträge prüfen und eine neue Version bereitstellen. Bereits ausgeführte Außenwirkungen bleiben Teil der Historie. Ein Versionswechsel kann sie nicht rückgängig machen.

Die ersten Schnittstellen sind lokal verfügbar. Freie Zielinterpretation, unabhängige fachliche Akzeptanz, automatische Anbieterauswahl und produktive Aktivierung gehören zu den offenen Entwicklungsschritten. Ein Sprachmodell ist für die Ausführung eines bestehenden Graphen entbehrlich. Falls eine Anwendung selbst ein Modell braucht, wird dessen Antwort als externe Beobachtung behandelt.

## Abgleich mit dem bisherigen Plan

Der frühere Strang [Portable Apps](docs/transcend/README.md) bleibt die Grundlage für die Übernahme bestehender Software. Die neue Sprache hat einen eigenen Entwurfsstand `transcend.app/2`. Der bestehende Compiler und die bestehenden Empfänger für `transcend.app/1` bleiben eigenständig. Die gemeinsame Endung ersetzt keine Konvertierung. Die erste Unterscheidung erfolgt immer über das Feld `schema`.

| Bisheriges Ziel | Übernahme in die neue Architektur | Nachweis und Lücke |
| --- | --- | --- |
| P0, dieselbe Entscheidung in allen Zugängen | Ein Übergang bildet die gemeinsame Grundlage für Maschine, Werkzeuge und Ansichten. | Lokale Vorschau, Terminal und MCP verwenden denselben Kern. Der Bestand braucht eine explizite Brücke. |
| P1, Originaldienst, Zustand und Wiederanlauf | Offene Verträge, wiederholbare Beobachtungen, Instanzjournal und ausstehende Zustellungen | Lokal mit SQLite realisiert. Produktive Anbieter, Zustellung nach Absturz, verteilte Identität und Datenmigration bleiben offen. |
| P2, unabhängige Empfänger und proprietäre Anbieter | Der Vertrag beschreibt das beobachtbare Verhalten. Der Hersteller entscheidet, wo seine Implementierung läuft. | Frühere Empfänger belegen Teile von v1. V2 braucht einen unabhängigen vollständigen Host und eine reale Anbieterintegration. |
| Erweiterungen aus mehreren Systemen | Bestehende Analyse und Laufzeiten werden Importquellen und mögliche Anbieter. | Jede importierte Operation erhält einen ausgewiesenen Ausführungsmodus. Automatische Gleichwertigkeit wird nie vorausgesetzt. |

## Entwicklung mit klarer Reihenfolge

| Etappe | Verantwortliche Rolle | Ergebnis, bevor die nächste Etappe beginnt |
| --- | --- | --- |
| A · Ausführbares Modell | Kernteam | Ohne Fachsoftware kann ein Agent ein Programm erzeugen, zerlegen, neu verbinden, prüfen und nach Neustart weiterverwenden. [Isoliert prüfbar](tests/test_transcend_kernel.py). |
| B · Übertragbares Verhalten | Laufzeit und unabhängige Implementierer | Eine zweite Implementierung kann aus der Spezifikation Pakete prüfen, laden und identische Übergänge und Ablehnungen erzeugen. Gemeinsame Vektoren prüfen Bindung, Beobachtungen, Historie und Wiederanlauf. |
| C · Vollständige Anwendungen | Autorensystem und Hostteam | Ein fremder Agent baut und verändert eine bisher unbekannte, mehrstufige Anwendung mit Sammlungen, Ereignissen, langlebigen Aufgaben, Ansichten und expliziter Zustandsmigration. Ein anderer Agent übernimmt ohne den ursprünglichen Chat. |
| D · Bestehende Software | Compilerteam und externe Anbieter | Der Import erzeugt eine nachvollziehbare Aufteilung in lokale Programme, isolierte Module, Originaldienste und offene Stellen. Ein Anbieter kann eine Implementierung austauschen. Vorher und nachher werden dieselben Beobachtungen unabhängig ausgewertet. |
| E · Erster Einsatz | Shopware und Partner | Shopware wird erster integrierter Host. Existierende Extensions und neu erzeugte Anwendungen nutzen dieselben Verträge. Erst hier werden Produktabläufe und fachliche Abnahmen relevant. |
| F · Offener Standard | Unabhängige Betreiber und Hersteller | Ein zweiter Anwendungsbereich und eine fremde Implementierung bestehen die veröffentlichten Konformitätsprüfungen. Versionierung, Kompatibilität, Erweiterungen, Nutzungsrechte und das Änderungsverfahren sind gemeinsam geregelt. |

### Was als Nächstes über die Richtung entscheidet

**Jetzt hat B Vorrang.** Die Spezifikation muss genügen, um das Verhalten außerhalb der ersten Laufzeit nachzubauen. Zu veröffentlichen sind ein lesbares Format, kanonische Testvektoren, Abbruchregeln, ein Verfahren zur Kompatibilitätsprüfung und ein Importbericht für frühere Versionen. Der [JavaScript Empfänger](tools/kernel-preview.mjs) wertet bereits zugelassene Programme ohne Python aus. Die [zehn eingefrorenen Testvektoren](docs/transcend/v2-vectors.jsonl) stimmen über beide Implementierungen hinweg überein. Das belegt die getesteten Übergänge einschließlich ihrer Belege sowie die Ablehnungskategorien auf dieser Schnittstelle. Eine unabhängige Implementierung muss auch unzulässige Programme und fehlende Rechte selbst erkennen.

Für C braucht es einen dauerhaften Ablauf über mehrere Übergänge. Ereignisse, Timer, menschliche Entscheidungen und Modellantworten kommen als protokollierte Eingaben hinein. Ein wartender Vorgang kann nach einem Neustart weiterlaufen. Ansichten binden an dieselben Aktionen und Datenrechte. Änderungen am Datenmodell verlangen eine eigene, überprüfbare Migration. Große oder spezialisierte Berechnungen bleiben über Verträge auslagerbar. Damit kann die Sprache klein bleiben.

**Woran die Idee scheitern könnte.** Wenn jeder neue Anwendungsbereich neue Kernbefehle braucht, ist die Abstraktion falsch. Wenn ein zweiter Host versteckte Informationen aus dem ersten benötigt, ist das Format unvollständig. Wenn der Agent zur Änderung einer Aktion wieder das ganze Projekt lesen muss, scheitert die Aufteilung. Wenn ein Anbieter nur durch Offenlegung seiner Implementierung teilnehmen kann, fällt ein wesentlicher Teil des Ökosystems weg. Diese Fragen entscheiden über den nächsten Architekturentwurf.

Die wichtigsten Messgrößen sind die Übernahme durch einen fremden Agenten ohne Gesprächshistorie, die Übereinstimmung unabhängiger Ausführungen, der Anteil wiederverwendeter Fähigkeiten und die Zahl der nötigen Kernänderungen je neuem Anwendungsbereich. Die Messung erfolgt an vorher unbekannten Aufgaben. Für einen belastbaren Standard müssen die Ergebnisse samt nicht unterstützten Fällen nachvollziehbar sein.

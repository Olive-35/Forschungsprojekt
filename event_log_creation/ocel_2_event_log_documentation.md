# Erzeugung eines objektzentrischen Event Logs aus MQTT-Daten

## 1. Zweck und Geltungsbereich

Dieses Dokument beschreibt eigenständig den Weg von einer MQTT-Aufzeichnung
der fischertechnik Agile Production Simulation (APS 24V) zu einem
objektzentrischen Event Log im JSON-Austauschformat von OCEL 2.0. Es erläutert
die Eingabedaten, die Ereignisrekonstruktion, die erzeugten Objekt- und
Ereignistypen, ihre Herkunft und Bedeutung sowie die Grenzen der resultierenden
Daten.

Die Umsetzung besteht aus zwei aufeinander aufbauenden Teilen:

1. [`filtered_event_log.py`](./filtered_event_log.py) leitet ausgewählte,
   fachlich interpretierte Modulaktivitäten und rekonstruierte
   FTS-Transportereignisse aus den MQTT-Daten ab.
2. [`ocel_2_event_log.py`](./ocel_2_event_log.py) überführt diese Ereignisse in
   OCEL 2.0, ergänzt Ereignisse aus Steuerungs- und Zustandsmeldungen und
   verknüpft Ereignisse mit den beteiligten Produktionsobjekten.

Das OCEL ersetzt weder das Standard-XES-Log noch das gefilterte XES-Log. Es
stellt eine eigenständige, objektzentrische Sicht auf dieselbe Aufzeichnung
dar. Insbesondere können ein gemeinsames Ereignis und eine physische Fahrt mit
mehreren Werkstücken, einem Auftrag, einer Ressource und Orten verbunden sein,
ohne dafür separate Fallverläufe zu konstruieren.

### 1.1 Drei Ebenen der Interpretation

Für wissenschaftliche Analysen ist die Unterscheidung der folgenden Ebenen
entscheidend:

| Ebene | Beispiel | Aussage |
|---|---|---|
| **Beobachtete Quelldaten** | `driving`, `lastNodeId`, `action.state`, `orderId` | Ein MQTT-Payload enthält den jeweiligen Wert. Das ist zunächst eine Meldung des Steuerungs- bzw. Anlagensystems. |
| **Rekonstruierte Information** | Beginn und Ende einer FTS-Fahrt, Zuordnung einer Anfrage zu einem Auftrag | Eine oder mehrere Nachrichten werden anhand expliziter Regeln zusammengeführt. |
| **Analysemodellierung** | „Drilling started“, Zusammenfassung gemeinsamer Transportübergänge | Eine fachliche Interpretation oder Aggregation wird für das Event Log eingeführt. Sie ist nicht selbst ein unveränderter MQTT-Wert. |

Ein Event im Export ist daher nicht automatisch der direkte Nachweis eines
physisch beobachteten Vorgangs. Es dokumentiert entweder eine ausgewählte
Meldung oder eine nachvollziehbar definierte Interpretation dieser Meldung.
Die Quellzeile, das Topic und – soweit vorhanden – der verwendete Zeitstempel
bleiben als Provenienzmerkmale erhalten.

## 2. Eingabedaten: MQTT-Aufzeichnung

### 2.1 JSONL-Datensätze

Die Eingabe ist eine UTF-8-JSONL-Datei (JSON Lines). Jede nicht-leere Zeile
enthält ein JSON-Objekt mit der aufgezeichneten MQTT-Nachricht. Erwartete
Kernelemente sind:

| Feld | Rolle |
|---|---|
| `timestamp` | Äußerer Zeitstempel der Aufzeichnung durch den Recorder. Er ist nicht zwingend der Zeitpunkt der physischen Aktion. |
| `topic` | Identifiziert die MQTT-Nachrichtenfamilie und damit den Kommunikationskontext. |
| `payload` | Enthält den beobachteten fachlichen oder technischen Nachrichteninhalt. |

Die Quelldatei ist kein unmittelbar verwendbares Prozessprotokoll: Eine
MQTT-Nachricht kann einen Auftrag, eine wiederholte Zustandsmeldung, einen
Snapshot oder einen Aktionsfortschritt beschreiben. Welche davon als Event
gelten, wird durch die nachfolgend dokumentierten Regeln festgelegt.

Beim Einlesen werden leere Zeilen übersprungen und die ursprünglichen,
einsbasierten Zeilennummern gespeichert. Ungültiges JSON oder eine Zeile, die
kein JSON-Objekt enthält, führt zu einem Fehler mit Angabe der Zeilennummer.
Der Zeitstempel wird nach UTC normalisiert; ein Zeitstempel ohne Zeitzone wird
als UTC interpretiert. Ein nicht parsebarer Zeitstempel kann für das jeweilige
Event nicht verwendet werden.

### 2.2 Verwendete Topic-Familien

Die Implementierung nutzt die folgenden Topics. Für eine Event-Erzeugung muss
zusätzlich eine passende Payload-Struktur und ein verwendbarer Zeitstempel
vorliegen.

| Topic oder Muster | Bedeutung in den Quelldaten | Verwendung im OCEL |
|---|---|---|
| `ccu/order/request` | An die CCU gerichtete Auftragsanfrage | Ein `Order requested`-Event je Anfrageobjekt; Anlage eines `OrderRequest`. |
| `ccu/order/response` | Antwort bzw. Auftragsinformationen der CCU | Beobachtung von Auftrags- und Produktionsschrittzuständen; Zuordnung von Aufträgen zu Werkstücken. |
| `ccu/order/active` | Snapshot aktiver Aufträge samt Produktionsschritten | Erkennung von Zustandsänderungen. Ein zusätzlicher Warteschlangen-Snapshot ist optional und standardmäßig deaktiviert. |
| `ccu/order/completed` | Auftragsinformationen einschließlich terminaler Zustände | Erkennung von Auftrags- und Produktionsschrittzustandsänderungen. |
| `ccu/pairing/state` | Pairing-, Verfügbarkeits- und Zuweisungsinformationen | Erkennung geänderter Ressourceninformationen. |
| `ccu/state/stock` | Snapshot des Lagerbestands und der Lagerplätze | Erkennung geänderter Lagerplatzbelegungen. Ein aggregierter Inventar-Snapshot ist optional und standardmäßig deaktiviert. |
| `module/v1/ff/<serial>/order` | Einer Ressource zugewiesener Modulbefehl | Fachlich interpretierte Modul-Order-Ereignisse des gefilterten Logs. |
| `module/v1/ff/<serial>/state` | Modulzustand und Aktionsmeldungen | Ausgewählte fachliche Prozessereignisse sowie Ressourcen- und Aktionszustandsereignisse. |
| `module/v1/ff/<serial>/connection` | Verbindungszustand eines Moduls | Erkennung von Verbindungszustandsänderungen. |
| `fts/v1/ff/<serial>/order` | Navigationsauftrag an ein FTS | Wird nicht allein als physische Fahrt interpretiert; Fahrtrekonstruktion basiert auf FTS-Zuständen. |
| `fts/v1/ff/<serial>/state` | Bewegung, Position, Ladung und Aktionen des FTS | Rekonstruktion von Transportfahrten sowie FTS- und Aktionszustandsereignisse. |
| `fts/v1/ff/<serial>/connection` | Verbindungszustand eines FTS | Erkennung von Verbindungszustandsänderungen. |

Kamera-, Umwelt- und Sensordaten, Factsheets, Konfigurationen und sonstige
nicht aufgeführte Topics sind nicht Teil des aktuellen OCEL-Ereignismodells.
Ihre Abwesenheit im Export bedeutet nicht, dass die Informationen in der
MQTT-Aufzeichnung nicht vorhanden sind.

### 2.3 Payload-Felder und Identifikation

Payloads können verschachtelte Dictionaries oder Listen enthalten. Die
Implementierung sucht die relevanten Skalare rekursiv innerhalb eines
Nachrichtendatensatzes. Sie führt keine Suche über unterschiedliche
MQTT-Datensätze hinweg durch.

| Feld | Typische Quelle | Funktion im Modell |
|---|---|---|
| `orderId` | CCU-, Modul- und FTS-Payloads | Identifikation eines Anlagenauftrags und Verknüpfung von Meldungen. |
| `workpieceId` | Auftrags- oder Modulmetadaten | Identifikation eines Werkstücks. |
| `loadId` | FTS-`load[]` | Werkstückkennung in der FTS-Ladung; dient bei Fahrtmeldungen zur Identifikation transportierter Werkstücke. |
| `type`, `workpiece.type`, `loadType` | CCU-, Modul-, FTS- und Lagerdaten | Werkstücktyp, sofern in der jeweiligen Nachricht enthalten. |
| `orderType` | CCU-Auftragsdaten | Typ der angeforderten bzw. verwalteten Order. |
| `serialNumber` | Modul- und FTS-Payloads | Identifikation der Ressource; ersatzweise wird die Seriennummer aus dem Topic gelesen. |
| `action.command`, `action.state` | Modul- und FTS-Aktionsdaten | Angeforderter Befehl und gemeldeter Aktionszustand. |
| `action.timestamp` | Aktionsobjekt | Zeitstempel der konkreten Aktion, sofern vorhanden. |
| `productionSteps[]` | CCU-Auftragsdaten | Geplante bzw. gemeldete Einzelschritte eines Auftrags. |
| `productionSteps[].state` | CCU-Auftragsdaten | Gemeldeter Zustand eines Produktionsschritts. |
| `productionSteps[].serialNumber` | CCU-Auftragsdaten | Zugewiesene Ressource eines Produktionsschritts. |
| `startedAt`, `stoppedAt`, `receivedAt` | CCU-/Schrittdaten | Fachlich spezifische Zeitangaben, die je Ereignisklasse bevorzugt werden können. |
| `connected`, `available`, `assigned`, `charging` | CCU-Pairing-Daten | Von der CCU veröffentlichte Ressourcenmerkmale. |
| `driving`, `lastNodeId`, `waitingForLoadHandling`, `load[]` | FTS-Status | Beobachtete Bewegungs-, Positions-, Lade- und Handhabungsinformationen. |
| `paused`, `operatingMode`, `errors[]` | Modul-/FTS-Status | Beobachtete Ressourcen- und Fehlermerkmale. |
| `batteryState` | FTS-Status | Ladezustandswerte des FTS. |
| `stockItems[]` | CCU-Lagerstatus | Beobachtete Lagerplätze und ihre Werkstückbelegung. |

Die rekursive Suche nach einem Feldnamen liefert bei einem einzelnen Payload
den ersten passenden Skalar; für Werkstückzuordnungen können mehrere
unterschiedliche `workpieceId`-Werte gesammelt werden. Bei mehrdeutigen
Payloads mit wiederholten gleichnamigen Feldern ist die Extraktion daher von
der konkreten Payload-Struktur abhängig. Eine nicht vorhandene Kennung wird
nicht durch eine beliebige Kennung aus einer anderen Nachricht ersetzt.

### 2.4 Zeitstempel, Sortierung und Provenienz

Alle exportierten Eventzeiten werden als ISO-8601-UTC-Zeitstempel mit `Z`
serialisiert. Die Zeitquelle hängt von der Ereignisklasse ab:

| Ereignisquelle | Zeitstempelpriorität (erster parsebarer Wert) |
|---|---|
| Gefiltertes Modulereignis | Aktionszeit (`action.timestamp`), Payload-`timestamp`, Payload-`ts`, äußerer Aufzeichnungszeitstempel. |
| Gefiltertes FTS-Transportereignis | Payload-`timestamp`, Payload-`ts`, äußerer Aufzeichnungszeitstempel. |
| `Order requested` | Anfrage-`timestamp`, Anfrage-`ts`, äußerer Aufzeichnungszeitstempel. |
| Auftragszustandsänderung | Bei Antworten `receivedAt`, `startedAt`, Aufzeichnungszeit; bei aktiven Aufträgen Aufzeichnungszeit vor Payload-`receivedAt`; bei Abschlüssen `stoppedAt`, Aufzeichnungszeit, Payload-`timestamp`. |
| Produktionsschrittzustandsänderung | Bei terminalen Zuständen `stoppedAt`, bei `IN_PROGRESS` `startedAt`; anschließend abhängig vom Topic Aufzeichnungs- bzw. Auftragszeit. |
| Ressourcen-/Aktionszustand | Je Topic Payload-Zeitstempel, Aktionszeitstempel oder äußerer Aufzeichnungszeitstempel. |
| Lagerplatzänderung | Payload-`ts`, Payload-`timestamp`, äußerer Aufzeichnungszeitstempel. |
| Optionale Queue-/Inventar-Snapshots | Aufzeichnungszeit, ersatzweise der passende Payload-Zeitstempel. |

Die statushaltigen Eingabeströme werden, soweit ein passender Zeitstempel
verfügbar ist, anhand ihrer Ereigniszeit und bei Gleichstand anhand der
Quellzeile geordnet. Die daraus abgeleiteten Events werden anschließend
chronologisch sortiert; die Quellreihenfolge dient als deterministischer
Gleichstandsentscheid. Events ohne verwendbaren Zeitpunkt werden nicht
erzeugt.

Der äußere Aufzeichnungszeitpunkt beschreibt den Zeitpunkt der Erfassung durch
den Recorder. Er ist nicht zwingend der Zeitpunkt, zu dem eine physische
Aktion begonnen oder geendet hat. Zeitdifferenzen sind daher zunächst
Differenzen beobachteter bzw. gemeldeter Zeitpunkte.

Soweit verfügbar enthalten Events außerdem `recording_id`, `source_line`,
`source_sequence`, `source_topic`, `capture_timestamp`,
`event_timestamp_source` und `details`. Bei zusammengeführten
Transportereignissen können Quellzeilen, Topics und Details als mehrere Werte
gespeichert sein. Verschachtelte Werte wie Listen, Routen und Payload-Details
werden im OCEL als JSON-Text in einem String-Attribut abgelegt.

## 3. Verarbeitung: von MQTT-Nachrichten zu OCEL-Ereignissen

### 3.1 Verarbeitungsschritte

Die Transformation erfolgt konzeptionell in dieser Reihenfolge:

1. JSONL-Nachrichten einlesen, Quellzeilen sichern und Zeitstempel parsen.
2. Werkstückkennungen den Aufträgen zuordnen, sofern CCU-Nachrichten diese
   Verbindung belegen.
3. Die Eingaben nach den für die einzelnen Zustandsströme relevanten Zeiten
   sortieren.
4. Modulaktivitäten und FTS-Fahrten mit dem gefilterten Ereignis-Builder
   rekonstruieren.
5. Ergänzende Auftrags-, Schritt-, Ressourcen-, Aktions- und Lagerzustände
   aus den CCU-, Modul- und FTS-Nachrichten ableiten.
6. Ereignisse mit gleicher physischer FTS-Übergangsidentität zusammenfassen.
7. OCEL-Objekte, typisierte Attribute und qualifizierte Beziehungen anlegen.
8. Das erzeugte JSON intern validieren und exportieren.

Die folgenden Abschnitte unterscheiden zwischen übernommenen
Prozessereignissen und zusätzlich erzeugten Steuerungsereignissen. Diese
Ereignisklassen besitzen unterschiedliche semantische Aussagekraft.

### 3.2 Prozessereignisse aus Modulen

#### Modulaufträge

Für unterstützte Produktionsressourcen werden Nachrichten aus
`module/v1/ff/<serial>/order` ausgewertet. Das Kommando stammt üblicherweise
aus `action.command`; der Ereigniszeitpunkt stammt bevorzugt aus
`action.timestamp`.

| Ressource | MQTT-Kommando | Aktivitätsname im Event Log | Interpretation |
|---|---|---|---|
| DRILL | `PICK` | `Order created: Receive the workpiece at the drilling station` | Übernahme des Werkstücks an der Bohrstation wurde angeordnet. |
| DRILL | `DRILL` | `Order created: Drill the workpiece` | Bohrbearbeitung wurde angeordnet. |
| DRILL | `DROP` | `Order created: Return the workpiece from the drilling station to the FTS` | Rückgabe an das FTS wurde angeordnet. |
| MILL | `PICK` | `Order created: Receive the workpiece at the milling station` | Übernahme an der Frässtation wurde angeordnet. |
| MILL | `MILL` | `Order created: Mill the workpiece` | Fräsbearbeitung wurde angeordnet. |
| MILL | `DROP` | `Order created: Return the workpiece from the milling station to the FTS` | Rückgabe an das FTS wurde angeordnet. |
| AIQS | `PICK` | `Order created: Receive the workpiece at the quality inspection station` | Übernahme an der Prüfstation wurde angeordnet. |
| AIQS | `CHECK_QUALITY` | `Order created: Inspect the workpiece quality` | Qualitätsprüfung wurde angeordnet. |
| AIQS | `DROP` | `Order created: Return the workpiece from the quality inspection station to the FTS` | Rückgabe an das FTS wurde angeordnet. |
| HBW | `PICK` | `Order created: Store the workpiece in the HBW` | Einlagerung wurde angeordnet. |
| HBW | `DROP` | `Order created: Retrieve the workpiece from the HBW` | Entnahme wurde angeordnet. |
| DPS | `DROP` | `Order created: Introduce a raw workpiece into the factory at the DPS` | Einführung eines Rohteils wurde angeordnet. |
| DPS | `PICK` | `Order created: Ship the finished workpiece from the DPS` | Versand eines fertigen Werkstücks wurde angeordnet. |
| DPS | `INPUT_RGB` | `Order created: Read the workpiece color` | Farbablesung wurde angeordnet. |
| DPS | `RGB_NFC` | `Order created: Read or write the workpiece NFC data` | NFC-Lese- oder Schreibvorgang wurde angeordnet. |

Die Seriennummern der unterstützten Module sind im Builder hinterlegt. Für
eine bekannte Ressource ohne spezifische Textbeschreibung wird ein generischer
Aktivitätsname gebildet. Unbekannte Modulseriennummern werden vom
Prozessereignis-Builder nicht als Modulaktivitäten übernommen.

Ein Order-Event belegt ausschließlich, dass ein Befehl veröffentlicht wurde.
Es belegt weder dessen Ausführung noch dessen Erfolg.

#### Ausgewählte Modulzustände

Aus `actionState` bzw. `actionStates[]` in Modul-Statusmeldungen werden
Prozessereignisse für die in der Implementierung festgelegten
Modul-/Kommando-Kombinationen erzeugt, wenn der gemeldete Zustand `FINISHED`
ist:

| Ressource | Kommando/Zustand | Aktivität | Interpretation |
|---|---|---|---|
| DRILL | `PICK` / `FINISHED` | `Drilling started` | Übernahme an der Bohrstation ist als abgeschlossen gemeldet; dieser Zeitpunkt operationalisiert den Beginn der Bearbeitungsphase. |
| DRILL | `DRILL` / `FINISHED` | `Drilling completed` | Bohraktion ist als abgeschlossen gemeldet. |
| DRILL | `DROP` / `FINISHED` | `Workpiece picked up by the FTS after drilling` | Übergabe nach dem Bohren ist als abgeschlossen gemeldet. |
| MILL | `PICK` / `FINISHED` | `Milling started` | Übernahme an der Frässtation ist als abgeschlossen gemeldet. |
| MILL | `MILL` / `FINISHED` | `Milling completed` | Fräsaktion ist als abgeschlossen gemeldet. |
| MILL | `DROP` / `FINISHED` | `Workpiece picked up by the FTS after milling` | Übergabe nach dem Fräsen ist als abgeschlossen gemeldet. |
| AIQS | `PICK` / `FINISHED` | `Quality inspection started` | Übernahme an der Prüfstation ist als abgeschlossen gemeldet. |
| AIQS | `CHECK_QUALITY` / `FINISHED` | `Quality inspection completed` | Qualitätsprüfung ist als abgeschlossen gemeldet. |
| AIQS | `DROP` / `FINISHED` | `Workpiece picked up by the FTS after quality inspection` | Übergabe nach der Qualitätsprüfung ist als abgeschlossen gemeldet. |
| HBW | `PICK` / `FINISHED` | `Workpiece stored in the HBW` | Einlagerung ist als abgeschlossen gemeldet. |
| HBW | `DROP` / `FINISHED` | `Workpiece retrieved from the HBW` | Entnahme ist als abgeschlossen gemeldet. |
| DPS | `DROP` / `FINISHED` | `Raw workpiece delivered to the FTS at the DPS` | Bereitstellung des Rohteils für das FTS ist als abgeschlossen gemeldet. |
| DPS | `PICK` / `FINISHED` | `Finished workpiece shipped from the DPS` | Versand des fertigen Werkstücks ist als abgeschlossen gemeldet. |

Die Begriffe „started“ und „completed“ sind fachliche Operationalisierungen:
Bei `PICK` wird nicht der Beginn eines Greifvorgangs, sondern dessen gemeldeter
Abschluss als Startpunkt der folgenden Bearbeitungsphase verwendet. Die
Meldung `DRILL` bzw. `MILL` mit `FINISHED` markiert das gemeldete Ende der
Bearbeitung; das anschließende `DROP` beschreibt die Übergabe an das FTS.
`INPUT_RGB` und `RGB_NFC` werden als Modulaufträge, nicht aber als eigene
Abschlussaktivitäten übernommen.

Diese semantische Normalisierung ist eine Analyseentscheidung. Die Events
basieren auf Aktionsmeldungen des Systems und sind keine unabhängige
physikalische Sensorbestätigung.

### 3.3 Rekonstruktion der FTS-Transporte

Der Event-Log-Builder rekonstruiert Fahrten aus FTS-Statusmeldungen, anstatt
jede Navigation-Order als physische Bewegung zu behandeln. Maßgeblich sind
`driving`, `lastNodeId`, `load[]` und `waitingForLoadHandling`.

1. **Fahrtbeginn:** Ein Wechsel auf `driving = true` eröffnet eine Fahrt,
   sofern nicht bereits eine Fahrt für das FTS aktiv ist. Als Ursprung wird
   der aktuelle `lastNodeId`, ersatzweise der zuletzt bekannte Stillstands-Ort,
   herangezogen. Eine Fahrt wird nur eröffnet, wenn ein Ursprung oder eine
   Ladung identifiziert werden kann.
2. **Ladung:** Werkstücke werden aus den `load[]`-Einträgen über `loadId`
   identifiziert. Der Builder erstellt zunächst je Werkstück eine
   Transportstart-Zeile. Die Ladung wird zu Fahrtbeginn gespeichert.
3. **Route:** Während der Fahrt beobachtete Änderungen von `lastNodeId`
   werden als Routenpunkte aufgenommen; direkt aufeinanderfolgende
   Wiederholungen desselben Orts entfallen.
4. **Ankunft:** Ein beobachteter Stillstand in Verbindung mit
   `waitingForLoadHandling = true` schließt den Fahrtabschnitt. Ein Stillstand
   ohne diesen Handhabungszustand beendet die rekonstruierte Fahrt nicht
   automatisch.
5. **Werkstückankunft:** Ein Ankunftsereignis wird nur für ein Werkstück
   erzeugt, dessen `loadId` auch in der Ladung der Ankunftsmeldung enthalten
   ist.

Die Start- und Ankunftsaktivitäten werden mit Stationsnamen im Aktivitätsnamen
gebildet (zum Beispiel `Transport departed from ... to ...`). Die Fahrt erhält
eine aufzeichnungsbezogene `FTS_Trip_ID`. Sind Ursprung und Ziel gleich und
liegt kein Routenfortschritt vor, wird ein solcher Vorgang nicht als
Transportereignis ausgegeben.

Bei Leerfahrten wird ein Start-/Ankunftspaar ohne Werkstückbeziehung erzeugt,
wenn ein Orts- oder Routenfortschritt erkennbar ist. Eine reine
Handhabungsaktivität ohne Transportfortschritt ist keine Leerfahrt.

Diese Rekonstruktion ist abhängig von der Beobachtbarkeit der Zustandsfolge.
Fehlende Statusmeldungen, wechselnde oder nicht vorhandene Ladungskennungen
und abgeschnittene Aufzeichnungen können zu fehlenden oder unvollständigen
Fahrten führen.

### 3.4 Anpassung der Transportgranularität im OCEL

Der gefilterte Builder erzeugt beladene Start- und Ankunftszeilen je
Werkstück. Der OCEL-Builder fasst Zeilen derselben Fahrt dann zu einem
gemeinsamen Event zusammen, wenn `FTS_Trip_ID`, Aktivität, Zeitstempel,
Ressource, Lifecycle, Ursprung und Ziel übereinstimmen.

So wird eine gemeinsam beobachtete physische Übergangsbewegung im OCEL nur
einmal als Event gezählt. Das Event behält Beziehungen zu allen Werkstücken,
die die zugrunde liegenden Zeilen belegen. Unterschiedliche Ankunftszeitpunkte
werden nicht zusammengeführt. Das zugehörige `TransportTrip`-Objekt verknüpft
die Start- und Ankunftsereignisse derselben rekonstruierten Fahrt.

Die Zusammenfassung ändert die Ereignisgranularität bewusst: Das gefilterte
XES ist zunächst werkstückzeilenorientiert, das OCEL modelliert denselben
gemeinsamen Übergang objektzentrisch. Bei Transportzählungen ist deshalb das
gemeinsame Event bzw. `TransportTrip`-Objekt und nicht die Zahl der
Werkstückbeziehungen maßgeblich.

### 3.5 Zusätzliche Steuerungs- und Zustandsereignisse

Die folgenden Events werden aus CCU-, Ressourcen-, FTS- und Lagerdaten
abgeleitet. Sie beschreiben Meldungen des Steuerungssystems bzw. erkannte
Zustandsänderungen, nicht notwendigerweise eigenständige physische
Prozessaktivitäten.

#### `Order requested`

- **Quelle:** `ccu/order/request`.
- **Auslöser:** Für jedes Anfrageobjekt im Payload wird bei verwendbarem
  Zeitstempel ein Event erzeugt.
- **Identität:** `request_id` setzt sich aus Quellzeile und Index des
  Anfrageobjekts in dieser Nachricht zusammen.
- **Attribute:** Unter anderem `order_type`, `workpiece_type`, `requested_at`,
  `request_id` sowie Provenienzangaben.
- **Beziehungen:** `request` zur `OrderRequest`; `workpiece`, wenn die Anfrage
  bereits eine Werkstückkennung enthält; außerdem `recorded_in`.
- **Bedeutung:** Markiert den veröffentlichten Produktionswunsch. Eine
  nachfolgende Order-Zuordnung oder Ausführung ist damit nicht bestätigt.

#### `Order control state changed`

- **Quelle:** `ccu/order/response`, `ccu/order/active`,
  `ccu/order/completed`.
- **Auslöser:** Ein vorhandener `orderId` weist erstmals einen Zustand auf
  oder der zuletzt beobachtete Zustand ändert sich. Der erste beobachtete
  Auftragszustand wird also als Event ausgegeben, sofern ein verwendbarer
  Ereigniszeitpunkt vorliegt.
- **Attribute:** `control_state`, `previous_control_state`, `order_type`,
  `workpiece_type`, `received_at`, `operation_started_at` und
  `operation_stopped_at`, soweit jeweils vorhanden.
- **Beziehungen:** `order`; belegte `workpiece`-Objekte; `request`, wenn die
  Anfrage eindeutig zugeordnet werden konnte; `recorded_in`.
- **Bedeutung:** Dokumentiert den von der CCU gemeldeten Auftragszustand.
  Anfrage-zu-Auftrags-Dauer oder terminale Zustände können ausgewertet
  werden, sofern die Zeitstempel und Zustandssemantik der Quelle dies tragen.

Die Zuordnung einer Anfrage zu einer Order erfolgt nur, wenn sie eindeutig
ist: entweder über ein übereinstimmendes Werkstück samt Order- und
Werkstücktyp oder über einen exakten Anfragezeitpunkt samt diesen Typen.
Eine nicht eindeutige Anfrage wird nicht willkürlich zugeordnet.

#### `Production step state changed`

- **Quelle:** `productionSteps[]` in CCU-Antworten, aktiven Aufträgen und
  Abschlussmeldungen.
- **Auslöser:** Ein Schritt mit identifizierbarem Zustand wird erstmals
  beobachtet oder sein Zustand ändert sich. Die Schrittidentität ist die
  angegebene ID; falls sie fehlt, wird eine Ersatzkennung aus Listenindex,
  Typ und Kommando gebildet. Zustände werden je Kombination aus Auftrag und
  Schritt verfolgt. Auch hier wird ein Event nur mit verwendbarem
  Ereigniszeitpunkt exportiert.
- **Attribute:** `controller_step_id`, `step_type`, `step_state`,
  `previous_step_state`, `command`, `module_type`, `step_source`,
  `step_target`, `dependent_action_id`, gemeldete Start-/Stoppzeiten und
  Zählwerte für Schrittzustände, sofern verfügbar.
- **Beziehungen:** `order`; dem Auftrag zugeordnete `workpiece`-Objekte;
  `performer`, wenn die Schrittmeldung eine Ressourcennummer enthält;
  gegebenenfalls `request`; außerdem `recorded_in`.
- **Bedeutung:** Zeigt den von der CCU publizierten Fortschritt ihrer
  Produktionsplanung. `ENQUEUED`, `IN_PROGRESS`, `FINISHED`, `FAILED`,
  `CANCELLED` und `ERROR` sind übernommene Zustandswerte, keine unabhängig
  verifizierten physischen Messungen.

Der beobachtete Zustand `WAITIING` wird für den Zustandsvergleich zu
`WAITING` normalisiert. Der ursprüngliche MQTT-Payload bleibt in
`details` erhalten.

#### `Resource state changed`

- **Quellen:** `ccu/pairing/state`, Modul-/FTS-`/connection` sowie
  Modul-`/state`.
- **Auslöser:** Eine für die jeweilige Quelle berücksichtigte Eigenschaft
  verändert sich. Die Kategorie steht im Attribut `state_category`.
- **Kategorien und Attribute:**

| `state_category` | Beobachtete Quelle und Felder |
|---|---|
| `availability` | CCU-Pairing: `connected`, `available_state`, `assigned`, `charging` sowie gegebenenfalls Batterie- und Pairing-Zeiten. |
| `connection` | Connection-Topic: `connection_state`. |
| `module_control` | Modul-Status: `paused`, `operating_mode`, Fehleranzahl und Fehlerdetails; `changed_fields` fasst die erkannten Änderungen zusammen. |

- **Beziehungen:** `performer` zur betroffenen Ressource, gegebenenfalls
  `order` und `recorded_in`.
- **Bedeutung:** Bietet Steuerungskontext für die Analyse von Verfügbarkeit,
  Verbindungszustand, Pausen und Fehlern.

Der erste beobachtete Zustand dieser Quellen wird standardmäßig intern als
Vergleichsbasis gesetzt, aber nicht als Event ausgegeben. Weil Objektattribute
über erzeugte Events aktualisiert werden, wird diese erste Beobachtung in der
Standardkonfiguration auch nicht automatisch als zeitgestütztes
Objektattribut exportiert. Diese Einschränkung betrifft die linke Grenze der
Aufzeichnung besonders.

Die Werte `connected`, `available` und `assigned` beschreiben verschiedene
Eigenschaften der Steuerung. Sie sind nicht ohne zusätzliche Validierung mit
physischer Betriebsbereitschaft, tatsächlicher Auslastung oder freier
Kapazität gleichzusetzen.

#### `Resource action changed`

- **Quellen:** Modul- und FTS-`/state`, insbesondere `actionState` bzw.
  `actionStates[]`.
- **Auslöser:** Eine Aktion weist erstmals einen Zustand auf oder der Zustand
  ändert sich. Die Aktion wird anhand ihrer ID identifiziert; fehlt diese,
  verwendet der Code eine Ersatzkennung aus Auftrags-ID und Kommando.
- **Attribute:** `action_category` (`module` oder `fts`),
  `controller_action`, `controller_action_id`,
  `controller_action_state`, `previous_action_state`, gegebenenfalls
  `action_result` und `order_update_id`.
- **Beziehungen:** `performer`; soweit vorhanden `order`, `workpiece`,
  `transport_trip` und `recorded_in`.
- **Bedeutung:** Bewahrt den technischen Aktionsfortschritt, der nicht bereits
  durch die fachlich normalisierten Modulereignisse dargestellt wird.

Wenn eine Modulaktion mit `FINISHED` bereits als Prozessereignis im
gefilterten Log enthalten ist, wird für dieselbe Quellzeile, Ressource und
Kommando-Kombination kein zusätzliches `Resource action changed`-Event
erzeugt. Damit wird diese Abschlussmeldung nicht doppelt als fachliche und
technische Aktivität gezählt. Andere Zustandsänderungen können weiterhin als
Aktionsereignis erscheinen. Die Ersatzkennung ohne Aktions-ID kann
wiederholte gleichartige Aktionen desselben Auftrags nicht in jedem Fall
eindeutig unterscheiden.

#### `FTS state changed`

- **Quelle:** `fts/v1/ff/<serial>/state`.
- **Auslöser:** Mindestens eine der folgenden Zustandskomponenten weicht von
  der vorigen Beobachtung ab: `driving`, `waitingForLoadHandling`, `paused`,
  `batteryState.charging`, Ladungskennungen, `lastNodeId` oder Fehlerliste.
  Die erste Beobachtung initialisiert nur den Vergleich und erzeugt
  standardmäßig kein Event.
- **Attribute:** `state_category = fts_control`, `changed_fields`,
  `driving`, `waiting_for_load_handling`, `paused`, `charging`, `load_count`,
  `load_ids`, `last_node_id`, Fehlerangaben, Batteriewerte und vorhandene
  Aktions-/Auftragsupdate-Informationen.
- **Beziehungen:** `performer` zum FTS; `workpiece` zu aktuell in der Meldung
  enthaltenen Ladungen; gegebenenfalls `order` und `transport_trip`; außerdem
  `recorded_in`.
- **Bedeutung:** Ergänzt interpretierte Transportgrenzen um beobachtete
  Fahrzeugzustände. Eine Positionsänderung kann daher als FTS-Zustandsänderung
  erscheinen, ohne selbst eine neue rekonstruierte Fahrt zu definieren.

Änderungen an Batterieprozentsatz oder Spannung allein lösen kein
`FTS state changed`-Event aus. Die Werte werden nur dann als Objektattribute
aktualisiert, wenn eine der oben genannten Zustandskomponenten ein Event
auslöst. Ein alleiniger Batterieänderungs-Event ist im aktuellen Modell
deaktiviert.

#### `Storage slot state changed`

- **Quelle:** `ccu/state/stock`, Feld `stockItems[]`.
- **Auslöser:** Ein Lagerplatz unterscheidet sich gegenüber seiner letzten
  Beobachtung hinsichtlich Werkstück-ID, Werkstücktyp oder Inventarzustand.
  Der Lagerplatz wird durch die Kombination aus Lagerkennung (`hbw`) und
  `location` identifiziert.
- **Attribute:** `slot_id`, `warehouse_serial`, `slot_state` (`OCCUPIED` oder
  `EMPTY`), `workpiece_id`, `workpiece_type`, `inventory_state` und
  `previous_workpiece_id`, soweit verfügbar.
- **Beziehungen:** `storage_slot` zur Lagerplatz-`Location`; `workpiece` zum
  aktuell gemeldeten Werkstück; `warehouse` zur Lagerressource; `recorded_in`.
- **Objektattribute:** Die Belegung und die aktuelle
  `Workpiece.inventory_location` bzw. `inventory_state` werden mit der
  Ereigniszeit gespeichert. Wird ein Werkstück entfernt oder ersetzt, wird
  seine aktuelle Lagerzuordnung geleert; frühere Attributwerte bleiben als
  Historie bestehen.
- **Bedeutung:** Dokumentiert beobachtete Änderungen eines Lagerplatzes. Ein
  Snapshot ist nicht automatisch ein separat identifizierter
  Ein-/Auslagerungsauftrag.

Auch hier wird die erste Beobachtung standardmäßig nur zur Initialisierung des
Vergleichs verwendet. Sie erzeugt weder ein Event noch automatisch ein
zeitgestütztes Attribut des `Location`- oder `Workpiece`-Objekts. Somit ist
der Anfangszustand der Lagerplätze im Standardexport nicht vollständig
rekonstruiert.

### 3.6 Optionale Snapshot-Events und ausgeschlossene Beobachtungen

Zwei aggregierte Ereignistypen sind implementiert, aber standardmäßig
deaktiviert:

| Ereignistyp | Quelle | Inhalt bei Aktivierung |
|---|---|---|
| `Control queue snapshot` | `ccu/order/active` | Anzahl aktiver Aufträge und Produktionsschritte, darunter `ENQUEUED`, `IN_PROGRESS`, `FINISHED` und Fehler-/Abbruchzustände sowie beobachtete Auftrags-IDs. |
| `Inventory snapshot observed` | `ccu/state/stock` | Anzahl Lagerplätze, Anzahl belegter Plätze, Belegungsquote und beobachtete Werkstückkennungen. |

Diese Events repräsentieren Momentaufnahmen und nicht zwingend einen
Prozessübergang. Bei Aktivierung entstehen außerdem `ControlQueue`- bzw.
`Inventory`-Objekte und Beziehungen zu den betreffenden Aufträgen,
Lagerplätzen, Werkstücken und Lagerressourcen. Standardmäßig sind diese
Snapshot-Events ausgeschlossen; ihre Objekttypen müssen deshalb im Export
nicht vorkommen.

Weitere Standardbehandlungen:

| Information | Verhalten |
|---|---|
| Wiederholter identischer Ressourcen-, Aktions- oder FTS-Zustand | Kein neues Event, soweit die jeweilige Zustandslogik Wiederholungen vergleicht. |
| Erster Ressourcen-, Modul-, FTS- oder Lagerplatzzustand | Standardmäßig kein Event und dadurch auch kein automatisches Objektattribut. |
| Erste Auftrags- bzw. Produktionsschrittbeobachtung | Wird als Zustandsereignis ausgegeben, sofern ein Zeitstempel vorhanden ist. |
| Änderung nur des Batterieprozentsatzes oder der Spannung | Kein eigenständiges Event; kein Objektattribut-Update ohne anderweitig ausgelöstes FTS-Event. |
| Queue-/Inventar-Gesamtsnapshot | Standardmäßig nicht als Event exportiert. |
| Kamera-, Umwelt-, Konfigurations- und Factsheet-Daten | Nicht Teil des aktuellen Ereignismodells. |

## 4. OCEL-Datenmodell

### 4.1 JSON-Struktur

Der Export enthält die vier Sammlungen des OCEL-2.0-JSON-Austauschformats:

| Sammlung | Inhalt |
|---|---|
| `eventTypes` | Ereignistypen und deren beobachtete, typisierte Attribute. |
| `events` | Einzelereignisse mit ID, Aktivitätstyp, Zeit, Attributen und qualifizierten Objektbeziehungen. |
| `objectTypes` | Objekttypen und deren beobachtete, typisierte Attribute. |
| `objects` | Konkrete Objekte mit ID, Typ, Attributbeobachtungen und qualifizierten Objektbeziehungen. |

Ein Event hat `id`, `type`, `time`, `attributes` und `relationships`. Eine
Ereignis-Objekt-Beziehung enthält `objectId` und `qualifier`. Objektattribute
enthalten zusätzlich `time`, also den Zeitpunkt, zu dem ihr Wert beobachtet
wurde. Ein Event kann mit mehreren Objekten verbunden sein; OCEL benötigt
keine einzelne Case-ID und keine Trace-Sammlung.

Attributtypen werden als `string`, `time`, `integer`, `float` oder
`boolean` deklariert. Der Typ `time` wird für Eventzeiten und für entsprechend
benannte Zeitattribute verwendet. Verschachtelte Listen und Dictionaries
werden als kompakter JSON-Text in einem String-Attribut gespeichert. Wenn
derselbe Attributname innerhalb eines Typs unterschiedliche skalare Typen
aufweist, wird die Deklaration auf `string` vereinheitlicht und der Wert
entsprechend serialisiert.

### 4.2 Erzeugte Objekttypen

Die Implementierung kennt die folgenden Objekttypen. Ein Typ wird im Export
nur aufgeführt, wenn tatsächlich Attribute dieses Typs beobachtet bzw.
Objekte dieses Typs angelegt wurden.

| Objekttyp | Identität und Herkunft | Beispiele beobachteter Attribute / Hinweise |
|---|---|---|
| `Workpiece` | `workpieceId` bzw. `loadId`, aus CCU-, Modul-, FTS- und Lagerdaten | Werkstückkennung und -typ, Lagerort/-zustand sowie `last_transport_destination` bei beobachteter Transportankunft. |
| `Order` | CCU-`orderId` | Auftragskennung, Typ, gemeldeter Steuerungszustand, gemeldete Zeiten und Schrittzähler, soweit entsprechende Events auftreten. |
| `OrderRequest` | Aufzeichnungs-ID plus Quellzeile und Index des Anfrageobjekts | Anfrage-ID, Order-/Werkstücktyp und Anforderungszeit; mögliche eindeutige Beziehung zur Order. |
| `Resource` | Ressourcentyp und Seriennummer | `Module` oder `FTS`, Stationstyp, beobachtete Verbindung, Verfügbarkeit, Zuweisung, Aktions-/FTS-Zustand und Fehler. Attribute werden nur bei erzeugten Events aktualisiert. |
| `TransportTrip` | Aufzeichnungsbezogene `FTS_Trip_ID` | Fahrtkennung, Ursprung, Ziel und Route; Beziehungen zu Werkstücken, FTS und Orten. |
| `Location` | Stationsbezeichnung oder Lagerkennung plus Lagerplatz-ID | Ortslabel; bei Lagerplatzänderungen zeitgestützte Belegung und Werkstückkennung. |
| `Recording` | `recording_id` | Quelldateiname, Anzahl eingelesener nicht-leerer Datensätze sowie Beginn und Ende des äußeren Aufzeichnungszeitraums. |
| `ControlQueue` | `recording_id` | Queue-ID und Schrittzähler, wenn Queue-Snapshots aktiviert sind. |
| `Inventory` | `recording_id` | Kennzeichnung des Aufzeichnungsbereichs, wenn Inventar-Snapshots aktiviert sind. |

Die `Recording`-Attribute beschreiben die Abdeckung der Aufzeichnung, nicht
die Betriebszeit oder Verfügbarkeit einer Ressource. `last_transport_destination`
ist eine aus einem Ankunftsereignis abgeleitete Ortsbeobachtung, keine
kontinuierliche Positionsmessung. Für Ressourcen werden nur Zustandswerte
exportiert, die an ein entsprechendes Event gebunden sind; aus diesem Grund
fehlen standardmäßig die initialen Ressourcenwerte.

### 4.3 Ereignis-Objekt-Beziehungen

Die folgenden Qualifier bezeichnen die Rolle eines Objekts für ein Event.
Nicht jede Aktivität besitzt alle möglichen Beziehungen.

| Qualifier | Zielobjekt | Bedeutung |
|---|---|---|
| `workpiece` | `Workpiece` | Das Event betrifft das angegebene Werkstück bzw. die angegebenen Werkstücke. |
| `order` | `Order` | Das Event ist einem aus der Quellmeldung bekannten Auftrag zugeordnet. |
| `performer` | `Resource` | Die Ressource ist Ausführender oder meldende Einheit gemäß Topic/Payload. |
| `transport_trip` | `TransportTrip` | Das Event gehört zu dieser rekonstruierten Fahrt. |
| `origin`, `destination` | `Location` | Das Event referenziert den beobachteten bzw. rekonstruierten Start- oder Zielort. |
| `request` | `OrderRequest` | Das Event betrifft diese Auftragsanfrage. |
| `queue` | `ControlQueue` | Das Event ist ein aktivierter Warteschlangen-Snapshot. |
| `inventory` | `Inventory` | Das Event ist ein aktivierter Inventar-Snapshot. |
| `storage_slot` | `Location` | Das Event betrifft diesen Lagerplatz. |
| `warehouse` | `Resource` | Das Event bezieht sich auf die Lagerressource. |
| `recorded_in` | `Recording` | Das Event stammt aus dieser Aufzeichnung. |

Die Beziehung `recorded_in` ergänzt die fachlichen Beziehungen. Ein Event
muss zusätzlich mindestens eine semantische Objektbeziehung besitzen; eine
Verknüpfung ausschließlich mit dem `Recording`-Objekt genügt der internen
Validierung nicht.

### 4.4 Objekt-Objekt-Beziehungen

Der Export verwendet gerichtete, qualifizierte Objektbeziehungen:

| Quelle → Ziel | Qualifier | Bedeutung |
|---|---|---|
| `Order` → `Workpiece` | `concerns_workpiece` | Die CCU-Daten ordnen dieses Werkstück dem Auftrag zu. |
| `OrderRequest` → `Order` | `resulted_in` | Anfrage und Auftrag wurden eindeutig miteinander korreliert. |
| `OrderRequest` → `Workpiece` | `requests_workpiece` | Die Anfrage enthält eine Zuordnung zu diesem Werkstück. |
| `TransportTrip` → `Workpiece` | `transports` | Die Fahrtrekonstruktion identifiziert das Werkstück als Ladung. |
| `TransportTrip` → `Resource` | `operated_by` | Die Ressource ist das FTS der rekonstruierten Fahrt. |
| `TransportTrip` → `Location` | `origin`, `destination` | Rekonstruierter Ursprung und/oder Zielort der Fahrt. |

Die `Order`-zu-`Workpiece`-Beziehung wird in dieser Implementierung nicht
zusätzlich als inverse `Workpiece`-zu-`Order`-Kante gespeichert. Eine
Beziehung wird nur angelegt, wenn die Quelldaten oder Rekonstruktionsregeln
eine Verbindung stützen. Sie ist eine abgeleitete fachliche Zuordnung und
kein unabhängig verifizierter Datenbank-Fremdschlüssel.

### 4.5 Identitäten und Zusammenführung mehrerer Aufzeichnungen

Die `recording_id` standardisiert die IDs von Events sowie von
aufzeichnungsbezogenen Objekten wie `Workpiece`, `Order`, `OrderRequest`,
`TransportTrip`, `Recording`, `ControlQueue` und `Inventory`. Resource-IDs
werden nach `Module` bzw. `FTS` getrennt; Locations werden ebenfalls als
wiederverwendbare Anlagenorte identifiziert. Identifikatoren werden für
maschinenlesbare OCEL-IDs URL-kodiert.

Für unabhängige Aufzeichnungen muss beim Zusammenführen eine eindeutige
`recording_id` verwendet werden, damit gleichlautende werkstück- oder
auftragsbezogene Quellkennungen nicht irrtümlich als dasselbe Objekt
behandelt werden. Ressourcen und Ortskennungen sind dagegen für die Anlage
gemeint und können aufzeichnungsübergreifend zusammengeführt werden.

Die fortlaufenden Event-IDs sind bei gleicher Eingabe, `recording_id` und
Implementierung reproduzierbar. Sie sind technische Kennungen; für
inhaltliche Analysen sind Eventtyp, Zeit, Attribute und Beziehungen maßgeblich.

### 4.6 Objektattribute als zeitliche Beobachtungen

Objektattribute werden als zeitgestützte Werte gespeichert. Ein Wert wird
hinzugefügt, wenn er erstmals durch ein Event vorliegt oder sich gegenüber
dem letzten exportierten Wert ändert. Wiederholte identische Werte erzeugen
keinen weiteren Attributdatensatz.

Dies ist eine Historie **der im Export beobachteten Änderungen**, nicht
automatisch eine lückenlose physische Zustandszeitreihe. Beispielsweise
werden erste Ressourcen- und Lagerplatzbeobachtungen im Standardmodus nicht
exportiert; abgeleitete Werte wie der letzte Transportzielort sind ebenfalls
keine kontinuierlichen Zustandsmessungen.

## 5. Herkunft und Bedeutung wichtiger Event-Felder

| OCEL-Feld bzw. Attribut | Herkunft und Verarbeitung |
|---|---|
| `type` | Implementierter Aktivitätsname; bei Zustandsmeldungen beispielsweise `Order control state changed` oder `FTS state changed`, bei Prozessereignissen fachlich normalisierte Modul-/Transportaktivität. |
| `time` | Für die Ereignisklasse ausgewählter Payload-, Aktions- oder Aufzeichnungszeitpunkt, nach UTC normalisiert. |
| `source_topic` | MQTT-Topic der ursprünglichen Nachricht. Bei aggregierten Transportevents können mehrere Topics als JSON-Text vorkommen. |
| `source_line`, `source_sequence` | Ursprüngliche Zeilennummer bzw. Reihenfolge der JSONL-Aufzeichnung. |
| `capture_timestamp` | Äußerer Zeitstempel der Aufnahme, unabhängig vom ausgewählten Eventzeitpunkt. |
| `event_timestamp_source` | Bezeichnet das Feld, das dem Eventzeitpunkt zugrunde liegt, z. B. `action.timestamp`, `payload.ts` oder `capture.timestamp`. |
| `details` | Aktionsobjekt oder Nachrichtpayload als JSON-Text; bei zusammengeführten Events können mehrere Details erhalten bleiben. |
| `recording_id` | Vom Aufrufer gesetzte ID, standardmäßig Dateiname ohne Erweiterung. |
| `source_case_id` | Übernommene XES-Trace-Kennung als gewöhnliches Attribut, nicht als OCEL-Case. Im aktuellen Converter wird sie aus der `recording_id` gespeist. |
| `previous_*` | Voriger beobachteter Steuerungs-/Aktionszustand, sofern er vorhanden und exportiert ist. Ein fehlender Wert kann den ersten Zustandsübergang bezeichnen. |
| `changed_fields` | Eigenschaften, die sich bei der verglichenen Ressourcen- oder FTS-Meldung verändert haben. |

Die konkreten Attribute variieren je Ereignistyp und abhängig davon, welche
Felder in der Quellmeldung tatsächlich enthalten sind. Fehlende Quellwerte
werden nicht systematisch durch erfundene Standardwerte ersetzt. Bei einigen
Lagerattributen wird ein leerer String explizit verwendet, um eine zuvor
beobachtete aktuelle Zuordnung zu löschen.

## 6. Konfiguration, Ausführung und Validierung

### 6.1 Voraussetzungen und Kommandozeile

Benötigt werden Python 3 und `pandas`. Vom Repository-Verzeichnis aus kann
die Konvertierung beispielsweise so ausgeführt werden:

```powershell
py event_log_creation\ocel_2_event_log.py "default_process\Ablauf2.1 08072026.jsonl"
```

Standardmäßig schreibt das Skript neben die Eingabe eine Datei mit dem Suffix
`_ocel2.json`. Mit einer expliziten Ausgabedatei und stabilen
Aufzeichnungs-ID:

```powershell
py event_log_creation\ocel_2_event_log.py "default_process\Ablauf2.1 08072026.jsonl" `
  --output "default_process\Ablauf2.1 08072026_ocel.json" `
  --recording-id "production-run-2026-07-08-a"
```

Folgende Kommandozeilenoptionen ändern die standardmäßige Ereignispopulation:

| Option | Wirkung |
|---|---|
| `--include-queue-snapshots` | Gibt `Control queue snapshot`-Events zusätzlich aus. |
| `--include-inventory-snapshots` | Gibt `Inventory snapshot observed`-Events zusätzlich aus. |
| `--emit-initial-state-events` | Gibt die erste beobachtete Ressourcen-, Modul-, FTS- und Lagerplatz-Zustandsbeobachtung zusätzlich aus. |

Die Optionen ändern die Ereignispopulation und damit auch die Menge der
verknüpften Objektattributbeobachtungen. Die erste Auftrags- und
Produktionsschrittzustandsbeobachtung wird bereits standardmäßig als Event
behandelt.

Im Code enthält `EVENT_POLICY` weitere Einträge, etwa für Prozess- und
Zustandsereignisse. Diese Einträge steuern die Ereigniserzeugung derzeit
nicht. Tatsächlich über die CLI schaltbar sind die drei oben aufgeführten
Optionen. Die Standardereignisse aus Prozess-, Auftrags-, Schritt-,
Ressourcen-, Aktions- und FTS-Zuständen werden nicht über eigene CLI-Flags
ein- oder ausgeschaltet.

### 6.2 Interne Validierung

Vor dem Export prüft der Converter unter anderem:

- eindeutige Event- und Objekt-IDs,
- deklarierte Event- und Objekttypen sowie Attributnamen,
- parsebare Event- und Objektattributzeitpunkte,
- Übereinstimmung von Attributwert und deklariertem OCEL-Datentyp,
- vorhandene Ziele aller Event- und Objektbeziehungen,
- vorhandene Qualifier für Beziehungen,
- mindestens eine semantische Objektbeziehung je Event.

Ein erfolgreicher Validierungslauf bestätigt die strukturelle Konsistenz
gemäß diesen Implementierungsprüfungen. Er bestätigt nicht die physische
Richtigkeit der Controller-Meldungen, die fachliche Gültigkeit jeder
Rekonstruktion oder die Konformität durch ein unabhängiges OCEL-Prüfwerkzeug.

## 7. Grenzen und wissenschaftliche Interpretation

### 7.1 Beobachtungsfenster und Zensierung

Die Aufzeichnung kann zu spät beginnen oder zu früh enden, um einen Vorgang
vollständig zu erfassen. Ein Fahrt- oder Auftragsbeginn kann vor der ersten
Beobachtung liegen; ein Abschluss kann nach der letzten Beobachtung liegen
oder wegen einer fehlenden Nachricht unentdeckt bleiben. Solche Vorgänge sind
an der Grenze der Aufzeichnung links- bzw. rechtszensiert. Fehlende Events
sind kein Beleg dafür, dass ein physischer Vorgang nicht stattgefunden hat.

Das `Recording`-Objekt dokumentiert nur die Zeitspanne äußerer
Aufzeichnungszeitstempel. Sie darf nicht als Ressourcenverfügbarkeits-,
Betriebszeit- oder Produktionszeitintervall interpretiert werden.

### 7.2 Zustand ist nicht gleich physischer Zustand

Werte wie `available`, `assigned`, `connected`, `driving`, `paused` oder
`FINISHED` sind Meldungen der Steuerung bzw. der Ressourcen. Ihre genaue
betriebliche Semantik muss mit dem Anlagenverhalten abgeglichen werden.
Zeitliche Koinzidenz zwischen einem Zustandswechsel und einer Verzögerung
beweist keine Kausalität. Scheduling, gemeinsame Nutzung von Ressourcen und
nicht beobachtete physische Bedingungen können beide beeinflussen.

### 7.3 Ereignis- und Zeitgranularität

Der Converter kombiniert Prozessereignisse, die eine fachliche Aktivität
normalisieren, mit Zustandsänderungen und optionalen Momentaufnahmen.
Wiederholte Zustände werden reduziert; gemeinsame Transportübergänge werden
zusammengefasst. Dadurch ist das OCEL kein vollständiges Abbild sämtlicher
MQTT-Nachrichten. Unterschiede zwischen Capture-, Payload- und Aktionszeit
können außerdem gemessene Prozessdauer beeinflussen.

Bei der Analyse sind mindestens die Eventklasse, das gewählte Zeitfeld, die
Quellabdeckung und die Aggregationsregel zu berücksichtigen. Unterschiedliche
Ereignistypen sollten nicht ohne Prüfung als austauschbare Prozessaktivitäten
behandelt werden.

### 7.4 Anfangszustände

Bei Ressourcen-, Modul-, FTS- und Lagerplatz-Zuständen unterdrückt die
Standardkonfiguration die erste Beobachtung. Sie dient der internen
Initialisierung des Zustandsvergleichs, wird aber nicht automatisch als
Objektattribut ausgegeben. Nur bei `--emit-initial-state-events` wird diese
Beobachtung als Event verarbeitet und dadurch als Objektzustand
repräsentierbar.

Diese Regel verhindert künstliche Übergänge von einem unbekannten Zustand,
verursacht aber fehlende Anfangsinformationen. Analysen von Verfügbarkeit,
Lagerbelegung oder Zustandsdauer müssen dies berücksichtigen; eine Dauer
vor dem ersten exportierten Event darf nicht als bekannte Dauer interpretiert
werden.

### 7.5 Empfehlungen für Predictive Process Monitoring

Die Steuerungsattribute können potenzielle Prädiktoren für Wartezeit,
Restlaufzeit oder Prozessabweichungen liefern. Für belastbare Experimente:

1. Prognosezeitpunkt, Zielvariable, Horizont und Ausschlussregeln vor der
   Merkmalskonstruktion festlegen.
2. Für einen Prognosezeitpunkt nur Daten verwenden, die bis dahin beobachtet
   wurden; zukünftige Abschlusszeiten, finale Zustände und spätere Snapshots
   sind keine zulässigen Prädiktoren.
3. Unvollständige Vorgänge an Aufzeichnungsgrenzen als zensiert behandeln;
   fehlender Abschluss ist nicht automatisch ein negatives Ergebnis.
4. Zusammengehörige Events desselben Auftrags/Werkstücks und möglichst
   derselben Aufzeichnung gemeinsam partitionieren. Eine zufällige Aufteilung
   einzelner Events kann Informationen aus demselben Vorgang in Training und
   Test verteilen.
5. Eventabdeckung, fehlende IDs, Zeitstempelquelle, Stichprobengröße,
   Zensierung und Unsicherheit berichten. Extraktionsvalidierung von einer
   Aussage zur Generalisierbarkeit eines Modells trennen.
6. Ressourcenzustände als beobachtete Steuerungsmerkmale und nicht ohne
   zusätzliche Evidenz als kausale Erklärungen bezeichnen.

Eine einzelne Aufzeichnung kann die Datenpipeline illustrieren und
Extraktionsregeln prüfen; sie begründet für sich allein keine
generalisierbare Vorhersageleistung oder kausale Aussage.

## 8. Verwendung des erzeugten Logs

Das JSON kann beispielsweise mit PM4Py gelesen werden:

```python
import pm4py

ocel = pm4py.read_ocel2("Ablauf2.1 08072026_ocel2.json")
```

Je nach Fragestellung lassen sich danach unterschiedliche Objektperspektiven
betrachten:

- **Werkstück:** Produktions- und Transportereignisse über die
  `workpiece`-Beziehung; Lagerattribut-Historie und Transportankünfte als
  punktuelle Ortsbeobachtungen.
- **Auftrag:** CCU-Auftragszustände und Produktionsschritte zusammen mit den
  dem Auftrag zugeordneten Werkstücken.
- **Ressource:** Modul- oder FTS-Events gruppiert nach Ressourcentyp und
  Seriennummer; Verfügbarkeits-/Aktionsmeldungen bleiben als
  Controller-Beobachtungen zu interpretieren.
- **Transport:** gemeinsame physische Übergänge über `TransportTrip`,
  Ressource, Endpunkte und zugehörige Werkstücke. Für die Zählung von
  Fahrzeugbewegungen darf eine Fahrt nicht pro Werkstück mehrfach gezählt
  werden.
- **Steuerungskontext:** optionale Queue- und Inventar-Snapshots getrennt von
  werkstückbezogenen Ausführungsereignissen analysieren.

Bei Process-Discovery-Verfahren sollten die verwendeten Objekttypen und
Ereignismengen explizit angegeben werden. Zustands- und Snapshot-Events
können für Prognosemerkmale nützlich sein, zugleich aber die Struktur eines
Prozessmodells dominieren, wenn ihre Häufigkeit oder Erhebungsfrequenz hoch
ist.

## 9. Zusammenfassung

Die Verarbeitung überführt ausgewählte MQTT-Beobachtungen in eine
objektzentrische Prozesssicht. Modulaufträge und ausgewählte
Abschlussmeldungen werden fachlich benannt; FTS-Fahrten werden anhand von
Fahr-, Orts- und Ladungszuständen rekonstruiert. Ergänzend werden Änderungen
der Auftrags-, Produktionsschritt-, Ressourcen-, Aktions-, FTS- und
Lagerplatz-Zustände abgebildet. Events werden mit Werkstücken, Aufträgen,
Anfragen, Ressourcen, Transporten, Orten und der Aufzeichnung verknüpft.

Diese Transformation enthält bewusste Auswahl-, Rekonstruktions- und
Aggregationsentscheidungen. Die resultierenden Events und Objektattribute
sind deshalb zusammen mit ihrer MQTT-Herkunft, ihrer Zeitstempelquelle und
den beschriebenen Beobachtungsgrenzen zu interpretieren.

## 10. Referenzen

### Projektdateien

- [`ocel_2_event_log.py`](./ocel_2_event_log.py) – OCEL-Erzeugung,
  Zustandsereignisse, Identitäten und Validierung.
- [`filtered_event_log.py`](./filtered_event_log.py) – Modulereignisse und
  FTS-Fahrtrekonstruktion.
- [`test_ocel_2_event_log.py`](./test_ocel_2_event_log.py) – ausgewählte
  Tests für Zustandsereignisse und Standardrichtlinien.
- [`documentation.md`](./documentation.md) – Dokumentation der
  XES-Event-Logs und ihrer jeweiligen Analyseperspektive.
- [`MQTT_TOPIC_GUIDE.md`](../Notizen/MQTT_TOPIC_GUIDE.md) – projektinterne
  Zusammenstellung beobachteter Topics und Payloads.
- [`05-message-structure.md`](../FT-MQTT-doc/05-message-structure.md) –
  Hintergrund zur MQTT-Nachrichtenstruktur.

### Standard und wissenschaftliche Grundlagen

1. Koren, I., Adams, J. N., Berti, A. und van der Aalst, W. M. P. (2023).
   *OCEL 2.0 Resources – www.ocel-standard.org*. ICPM 2023: ICPM Doctoral
   Consortium and Demo Track. arXiv:2403.01982.
2. OCEL Standard: [Specification overview](https://www.ocel-standard.org/specification/overview/)
   und [JSON exchange format](https://www.ocel-standard.org/specification/formats/json/).
3. Berti, A., van Zelst, S. und Schuster, D. (2023). “PM4Py: A Process Mining
   Library for Python.” *Software Impacts*, 17, 100556.

Die fachliche Interpretation der Ereignisse beruht auf der beschriebenen
Implementierung und der projektspezifischen Auswertung der Anlagenmeldungen.
Sie ist von den unveränderten MQTT-Feldern und von unabhängig validierten
physikalischen Messungen zu unterscheiden.

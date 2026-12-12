# Erzeugung und Bedeutung der MQTT-Event-Logs

## 1. Zweck und Geltungsbereich

Dieses Dokument beschreibt die beiden XES-Event-Logs, die das Notebook
[`mqtt_jsonl_event_log.ipynb`](./mqtt_jsonl_event_log.ipynb) aus einer MQTT-JSONL-Aufzeichnung erzeugt:

1. das **Standard-Event-Log** `*_event_log.xes`;
2. das ergänzende **gefilterte, werkstückbewusste Event-Log** `*_filtered_event_log.xes`.

Zusätzlich erzeugt [`ocel_2_event_log.py`](./ocel_2_event_log.py) ein
eigenständiges OCEL-2.0-JSON-Log. Es übernimmt die fachlichen Events und die
FTS-Rekonstruktion des gefilterten Logs, ergänzt aber Beziehungen zwischen
Aufträgen, Werkstücken, Ressourcen, Transporten und Orten sowie
Steuerungsbeobachtungen aus CCU-, Modul-, FTS- und Lagerzuständen. Die
OCEL-spezifische Datenmodellierung, Erzeugungsregeln, Grenzen und die
Verwendung für Process Mining und Predictive Process Monitoring sind in
[`ocel_2_event_log_documentation.md`](./ocel_2_event_log_documentation.md)
beschrieben. Das OCEL-Log ersetzt keines der beiden XES-Logs.

Die beiden Logs beantworten unterschiedliche Analysefragen. Das Standard-Log erhält den
Auftragslebenszyklus der zentralen Steuerung (CCU), Modulaufträge und einzelne
FTS-Navigationsaktionen. Es eignet sich, um die Steuerung und die Abfolge von
Nachrichtenarten zu untersuchen. Das gefilterte Log lässt CCU-Ereignisse und viele
technische Zwischenschritte weg, benennt Modulaktivitäten fachlich lesbar und rekonstruiert
Transportabschnitte. Bei beladenen Fahrten erzeugt es Start und Ankunft **je Werkstück**.
Es ist daher besser für werkstückbezogene Prozess- und Transportanalysen geeignet.

Das gefilterte Log ist nicht einfach eine Teilmenge des Standard-Logs: Es enthält
rekonstruierte FTS-Transportereignisse, die im Standard-Log nicht in dieser Form
existieren. Es wird zusätzlich exportiert und ersetzt das Standard-Log nicht.

Die Zahlen und Aktivitätszählungen in diesem Dokument beziehen sich auf den im Notebook
konfigurierten und exportierten Ablauf `Ablauf2.1 08072026`. Der Notebook-Lauf weist für
die JSONL-Aufzeichnung 10.012 eingelesene Datensätze aus. Das Standard-Log enthält 608
Events in 19 Traces mit 22 verschiedenen Aktivitätsnamen. Das gefilterte Log enthält 381
Events in einem Ablauf-Trace und 70 verschiedene Aktivitätsnamen. Von den 70
gefilterten Namen sind 38 die richtungsabhängigen Namen für 19 tatsächlich beobachtete
beladene Fahrtstrecken; außerdem gibt es vier konkrete Namen für zwei Leerfahrtstrecken.
Diese 70 Aktivitätstypen entstehen somit teilweise erst durch die Kombination von
Aktivität und Stationsnamen.

## 2. MQTT-Aufzeichnung als Eingabe

### 2.1 Datensatzform und Topics

Die Eingabe ist eine JSONL-Datei: Jede nicht-leere Zeile enthält einen JSON-Datensatz.
In der Aufzeichnung wird die MQTT-Nachricht als äußere Struktur mit Aufnahmezeit,
Topic und Payload abgelegt. Das Topic identifiziert die Nachrichtenfamilie und
Nachrichtenart; die fachlichen Werte stehen im JSON-Payload.

| Topic-Muster | Rolle in der Anlage | Im Event-Log verwendete Information |
|---|---|---|
| `ccu/order/request` | Ein Auftrag wird bei der zentralen Steuerung angefragt. | Gewünschter Typ und, sofern vorhanden, Werkstück-ID; Standard-Log: Anforderungsereignis. |
| `ccu/order/response` | Die CCU beantwortet eine Anfrage und ordnet sie einem Auftrag zu. | `orderId`, Status, Werkstückkennung und -typ; Standard-Log: Annahme bzw. Antwortstatus; außerdem Zuordnung Auftrag zu Werkstück. |
| `ccu/order/completed` | Die CCU veröffentlicht einen terminalen Auftragsstatus. | Auftrag, Werkstück und Status; Standard-Log: Abschluss oder Abbruch; außerdem Zuordnung Auftrag zu Werkstück. |
| `module/v1/ff/<serial>/order` | Die CCU weist einem Produktionsmodul einen Befehl zu. | `serialNumber`, `orderId`, `action.command` und Metadaten wie `workpieceId`, `type`, `duration` oder ein verschachteltes DPS-`workpiece`-Objekt. |
| `module/v1/ff/<serial>/state` | Ein Modul meldet Zustände und Aktionsfortschritt. | `actionState` oder `actionStates[]`, insbesondere `command`, `state`, `timestamp` und optional `result`/`metadata`; gelegentlich auch Werkstückdaten in Payload oder Metadaten. |
| `fts/v1/ff/<serial>/order` | Die CCU weist dem FTS eine Navigation bzw. Route zu. | FTS-Ressource und Auftragsbezug; im Standard-Log wird der Versand des Auftrags vermerkt. |
| `fts/v1/ff/<serial>/state` | Das FTS meldet Navigation, Fahrt, Position und Ladung. | `driving`, `lastNodeId`, `waitingForLoadHandling`, `load[]`, `orderId` und Aktionszustände; Standard-Log verwendet Bewegungswechsel und Aktionen, gefiltertes Log rekonstruiert Fahrten. |

Die hier verwendeten Topic- und Payload-Aussagen sind in der projektinternen
[`MQTT_TOPIC_GUIDE.md`](../Notizen/MQTT_TOPIC_GUIDE.md) anhand der Aufzeichnungen
zusammengefasst. Die Nachrichtenstruktur und Beispiele der Anlage sind außerdem in
[`05-message-structure.md`](../FT-MQTT-doc/05-message-structure.md) dokumentiert. Die
Topics und Payload-Felder haben in dieser Auswertung eine Anwendungsbedeutung; ein
Topicname allein ist kein Nachweis dafür, dass ein fachlicher Prozessschritt erfolgreich
ausgeführt wurde.

### 2.2 Welche Felder als Identität verwendet werden

Die Erzeugung sucht rekursiv nach relevanten Werten in Dictionaries und Listen, weil
Werkstückdaten nicht immer direkt auf oberster Payload-Ebene liegen. Typische Beispiele
sind `metadata.workpiece.workpieceId` bei DPS-Nachrichten und `load[].loadId` bei
FTS-Zuständen.

| Event-Attribut | Bevorzugte Quelle | Zweck und Einschränkung |
|---|---|---|
| `resource` | Payload-`serialNumber`, ersatzweise Seriennummer aus dem Topic | Identifiziert das Modul oder FTS, das den Auftrag erhielt bzw. den Status publizierte. Im Standard-Log ist `CCU` die Ressource der CCU-Ereignisse. |
| `order_id` | Verschachteltes oder direktes `orderId` | Verknüpft Meldungen, die derselben Anlagenauftragskennung zugeordnet sind. Eine Auftrags-ID ist nicht in allen Aufzeichnungen gleichbedeutend mit genau einem Werkstück. |
| `workpiece_id` | `workpieceId` oder `loadId` | Werkstückbezogene Analyse. Das gefilterte Log kann die Kennung zusätzlich aus der vorbereiteten `orderId`-zu-Werkstück-Zuordnung ableiten. Im Standard-Log wird die Zuordnung für die Case-ID verwendet; das Event-Attribut `workpiece_id` stammt dort dagegen direkt aus dem Ereignis-Payload und kann deshalb fehlen. |
| `workpiece_type` | `type` oder `loadType` | Kennzeichnet im verfügbaren Datensatz beispielsweise `BLUE`, `RED` oder `WHITE`. Der Wert kann bei einer Nachricht fehlen, obwohl er an anderer Stelle desselben Auftrags vorhanden ist. |
| `source_topic` | Äußeres JSONL-Feld `topic` | Zeigt, aus welcher MQTT-Nachrichtenart das Event abgeleitet wurde. |
| `source_line` | Zeilennummer beim Einlesen der JSONL-Datei | Erlaubt, ein exportiertes Event zur ursprünglichen Aufzeichnung zurückzuverfolgen. |
| `details` | Aktionsobjekt oder vollständiger Payload | Bewahrt kontextuelle Rohinformation, die nicht als separates Event-Attribut normalisiert wurde. |

### 2.3 Zeitstempel und Sortierung

Für beide Event-Logs gilt die folgende Zeitstempel-Priorität:

1. Zeitstempel am Aktionsobjekt, falls vorhanden;
2. `timestamp` des Payloads;
3. `ts` des Payloads;
4. äußerer Zeitstempel des JSONL-Datensatzes.

Der erste parsebare Wert wird als UTC-Zeit interpretiert. Ein Event ohne verwendbaren
Zeitstempel kann nicht erzeugt werden. Der äußere Zeitstempel bezeichnet den Zeitpunkt,
zu dem der Recorder die MQTT-Nachricht aufgezeichnet hat; er ist nicht zwingend der
exakte Zeitpunkt, zu dem eine Ressource einen Befehl empfangen oder mit ihm begonnen hat.
Das Standard-Notebook sortiert nach dem erzeugten Event-Zeitstempel und bei gleicher
Zeit zusätzlich nach Quellzeile. Der Export des gefilterten Logs sortiert stabil nach
Zeitstempel.

## 3. Standard-Event-Log

### 3.1 Einlesen und Topic-Filter

Das Notebook liest die JSONL-Datei zeilenweise. Es speichert die ursprüngliche
Zeilennummer und berechnet einen UTC-Zeitstempel zur Sortierung. Berücksichtigt werden:

- `ccu/order/request`, `ccu/order/response`, `ccu/order/completed`;
- `module/v1/ff/<serial>/{order,state}` und
  `module/v1/ff/NodeRed/<serial>/{order,state}`;
- `fts/v1/ff/<serial>/{order,state}`.

Andere Topics, darunter `connection`, `factsheet`, `instantAction`, Pairing, Lager- und
Konfigurations-Snapshots sowie die `j1`-Sensorströme, werden nicht in dieses Log
übernommen. Diese Nachrichten können für Verfügbarkeit, Inventar oder Umgebungsanalyse
nützlich sein, belegen aber nicht unmittelbar die Ausführung eines Werkstückschritts.
Die Regeln sind im Abschnitt zur Auswahl und Ereigniserzeugung in
[`mqtt_jsonl_event_log.ipynb`](./mqtt_jsonl_event_log.ipynb) festgelegt.

Listen-Payloads werden elementweise verarbeitet. Das ist insbesondere für CCU-Topics
relevant, deren Payload mehrere Aufträge enthalten kann. Eine passende Topic-Nachricht
wird nur dann zum Event, wenn sich für sie ein Ereignistyp und ein brauchbarer Zeitstempel
ableiten lassen; beim Standard-Log ist außerdem eine Case-ID erforderlich.

### 3.2 Case-Modell und Zuordnung zwischen Auftrag und Werkstück

Vor der Event-Erzeugung baut das Notebook aus `ccu/order/response` und
`ccu/order/completed` eine Zuordnung `orderId -> workpieceId` auf, wenn beide Werte in
derselben Nachricht vorhanden sind. Für jedes Event wird die Case-ID nach folgender
Priorität gebildet:

1. `workpiece:<ID>`, wenn eine Werkstück-ID direkt oder über die Auftragszuordnung
   auflösbar ist;
2. sonst `order:<ID>`, wenn eine Auftrags-ID existiert;
3. sonst keine Case-ID; das Event wird verworfen.

Das erzeugt in der Regel werkstückbezogene Traces, kann aber nicht fehlende Identität
rekonstruieren. Eine generische oder wiederverwendete Auftrags-ID kann mehrere
Nachrichten unter demselben Order-Trace zusammenfassen. Umgekehrt kann eine nur
zeitweise vorhandene Werkstück-ID dazu führen, dass im selben Ablauf manche Events
`workpiece:<ID>` und andere `order:<ID>` als Case haben. Der Standard-Exporter bildet
für jede unterschiedliche Case-ID einen eigenen XES-Trace.

Zusätzlich ist zu beachten, dass der Standard-Event-Erzeuger die rekonstruierte
Werkstück-ID zur Case-Bildung heranzieht, aber das Event-Attribut `workpiece_id` mit dem
direkt im Payload gefundenen Wert befüllt. Das Event kann somit einer Werkstück-Case
zugehören, obwohl sein eigenes `workpiece_id`-Attribut leer ist.

### 3.3 Wie die Standard-Events gebildet werden

Das Standard-Log bewahrt möglichst die Unterscheidung zwischen Steuerungsauftrag und
Ausführungsrückmeldung:

- Ein `/order`-Event sagt aus, dass ein Befehl an eine Ressource geschickt wurde.
- Ein ausgewähltes `/state`-Event sagt aus, dass die Ressource einen bestimmten
  Aktionszustand gemeldet hat.
- Ein CCU-Event beschreibt den globalen Auftragslebenszyklus.
- Ein FTS-Fahr- oder Navigations-Event beschreibt Bewegung bzw. eine
  FTS-Aktionsrückmeldung, nicht eine werkstückbezogen rekonstruierte Fahrt.

Die Standard-Aktivitäten sind überwiegend technische Namen (`MODULE_ORDER_PICK`,
`FTS_DOCK_FINISHED`). Sie sind absichtlich direkt aus Topic-Familie, Kommando und
Status zusammengesetzt: So lässt sich nachvollziehen, welche Nachricht und welcher
Status die Aktivität ausgelöst haben, ohne die fachliche Bedeutung der physischen
Anlage in den Aktivitätsnamen hineinzudeuten.

### 3.4 Vollständige Ereignistabelle des Standard-Logs

Die folgende Tabelle enthält alle **22 Aktivitätstypen, die im exportierten
Standard-Log tatsächlich vorkommen**, sowie ihre Anzahl im untersuchten Ablauf. Die
Häufigkeiten beziehen sich auf das exportierte, deduplizierte Log. Die Spalte
„Auslöser“ beschreibt die konkrete Erzeugungsregel; bei Modul- und FTS-Zuständen
werden nicht beliebige Zustandsmeldungen, sondern nur die konfigurierte Auswahl
übernommen.

#### CCU: Auftragslebenszyklus

| Aktivität | Anzahl | MQTT-Auslöser und Status | Aussage des Events | Warum diese Modellierung / Grenze |
|---|---:|---|---|---|
| `ORDER_REQUESTED` | 9 | Objekt aus `ccu/order/request`; Lifecycle `REQUESTED`. | Ein Auftrag wurde bei der CCU angefragt. | Markiert den Eingang des Produktions- bzw. Speicherwunsches. Eine Anfrage ist noch kein Beleg dafür, dass die CCU sie angenommen oder die Anlage mit der Ausführung begonnen hat. |
| `ORDER_ACCEPTED` | 18 | `ccu/order/response` mit `state` `ACCEPTED` oder `IN_PROGRESS`; Lifecycle ist der gemeldete Status. | Die CCU führt den Auftrag als angenommen bzw. in Bearbeitung. | Annahme und laufende Bearbeitung werden im selben Aktivitätsnamen gebündelt, der genaue Status bleibt im Lifecycle-Attribut erhalten. Dadurch ist der gemeinsame fachliche Schritt auffindbar, der Status aber nicht verloren. |
| `ORDER_COMPLETED` | 18 | `ccu/order/completed`; Status aus Payload, bei Fehlen Standard `COMPLETED`. | Die CCU meldet den Gesamtauftrag als beendet. | Dies ist der CCU-Gesamtstatus und nicht die Summe oder der Ersatz der einzelnen Modulabschlüsse. Wiederholte Completed-Snapshots können zunächst doppelte Kandidaten liefern und werden später dedupliziert. |

#### Module: angeordnete Aktionen

Die Module verwenden jeweils `module/v1/ff/<serial>/order`. Das Kommando kommt aus
`action.command`; der Lifecycle wird als `ORDERED` gesetzt. Diese Events zeigen eine
Anweisung, nicht deren erfolgreiche Ausführung. Die Ressource stammt grundsätzlich aus
`serialNumber` bzw. dem Topic. Bei NodeRed-Nachrichten kann sich die Ressourcenangabe
vom direkten Modultopic unterscheiden.

| Aktivität | Ressource im Lauf | Anzahl | Auslöser | Aussage und Grund der Trennung |
|---|---|---:|---|---|
| `MODULE_ORDER_PICK` | DRILL, MILL, AIQS, HBW, DPS | 32 | Modul-Order `action.command = PICK`. | Ein Modul soll ein Werkstück übernehmen. Die Bedeutung ist modulabhängig: Bei DRILL/MILL/AIQS meist Übernahme vom FTS, beim HBW Einlagerung und bei der DPS Versand. Daher wird die Aktivität nicht bereits im Standard-Log mit einem einheitlichen fachlichen Text versehen. |
| `MODULE_ORDER_DROP` | DRILL, MILL, AIQS, HBW, DPS | 32 | Modul-Order `action.command = DROP`. | Der Befehl wurde angeordnet. Wie bei `PICK` hängt die fachliche Richtung vom Modul ab; insbesondere bedeutet `DROP` an der DPS Eingang eines Rohteils und beim HBW Entnahme. |
| `MODULE_ORDER_DRILL` | DRILL | 6 | Modul-Order `action.command = DRILL`. | Bohrbearbeitung wurde beauftragt. Das Event belegt nicht, dass die Bohrung bereits ausgeführt wurde. |
| `MODULE_ORDER_MILL` | MILL | 6 | Modul-Order `action.command = MILL`. | Fräsbearbeitung wurde beauftragt. Dauer-/Typinformationen können in `action.metadata` enthalten sein. |
| `MODULE_ORDER_CHECK_QUALITY` | AIQS | 18 | Modul-Order `action.command = CHECK_QUALITY`. | Qualitätsprüfung wurde angeordnet; das Prüfergebnis kommt, falls gemeldet, aus einer späteren Zustandsaktion. |
| `MODULE_ORDER_RGB_NFC` | `NodeRed/SVR4H92774` | 9 | DPS/NodeRed-Order `action.command = RGB_NFC`. | Lesen bzw. Schreiben der NFC-Information wurde beauftragt. Die NodeRed-Variante bleibt im Standard-Log als eigene Ressourcenbezeichnung sichtbar, auch wenn sie funktional dieselbe DPS-Station betrifft. |

#### Module: ausgewählte abgeschlossene Aktionen

Diese Events entstehen aus `actionState` oder `actionStates[]` eines Modul-`/state`-
Payloads. Für die beobachteten Einträge ist `state = FINISHED` erforderlich und das
Kommando muss in der konfigurierten Erlaubnisliste für die jeweilige Seriennummer
stehen. Andere Zwischenzustände, etwa `RUNNING`, werden nicht als Modul-Event ausgegeben.

| Aktivität | Ressource im Lauf | Anzahl | MQTT-Auslöser | Aussage und Grund der Auswahl |
|---|---|---:|---|---|
| `MODULE_PICK_FINISHED` | DRILL, MILL, AIQS, HBW, DPS | 32 | Modul-`state`, Aktion `PICK`, `FINISHED`. | Das Modul meldet den Abschluss der Übernahmeaktion. Der Standardname bewahrt Kommando und Endstatus; die fachliche Wirkung unterscheidet sich nach Modul. |
| `MODULE_DROP_FINISHED` | DRILL, MILL, AIQS, HBW, DPS | 32 | Modul-`state`, Aktion `DROP`, `FINISHED`. | Das Modul meldet den Abschluss des `DROP`-Befehls. Bei Produktionsmodulen geht dem typischerweise eine Rückgabe an das FTS voraus; bei HBW/DPS hat der Befehl eine andere Lager- bzw. Ein-/Ausgangsbedeutung. |
| `MODULE_DRILL_FINISHED` | DRILL | 6 | DRILL-`state`, Aktion `DRILL`, `FINISHED`. | Der ausgewählte Bearbeitungsschritt wurde als beendet gemeldet. |
| `MODULE_MILL_FINISHED` | MILL | 6 | MILL-`state`, Aktion `MILL`, `FINISHED`. | Der ausgewählte Bearbeitungsschritt wurde als beendet gemeldet. |
| `MODULE_CHECK_QUALITY_FINISHED` | AIQS | 18 | AIQS-`state`, Aktion `CHECK_QUALITY`, `FINISHED`. | Die Prüfung wurde als beendet gemeldet. Das Ergebnis, etwa `PASSED` oder `FAILED`, kann in Aktionsdetails stehen; es ist kein eigener Activity-Typ. |
| `MODULE_INPUT_RGB_FINISHED` | DPS | 9 | DPS-`state`, Aktion `INPUT_RGB`, `FINISHED`. | Die Zustandsmeldung wird übernommen, obwohl es in der Standard-Order-Auswahlliste keinen entsprechenden `MODULE_ORDER_INPUT_RGB`-Typ gibt. Das Log bildet diesen beobachteten Abschluss daher ohne gleichnamiges Auftragsereignis ab. |
| `MODULE_RGB_NFC_FINISHED` | DPS | 9 | DPS-`state`, Aktion `RGB_NFC`, `FINISHED`. | Abschluss der NFC-Aktion. Durch dieselbe Activity-Bezeichnung können Order- und State-Ereignis später anhand ihres Status/Lifecycles unterschieden werden. |

#### FTS: Auftrag, Fahrtzustandswechsel und Navigation

| Aktivität | Anzahl | MQTT-Auslöser | Aussage des Events | Warum diese Modellierung / Grenze |
|---|---:|---|---|---|
| `FTS_ORDER_SENT` | 62 | Jedes ausgewählte `fts/.../order`-Payload; Lifecycle `PLANNED`. | Ein Navigationsauftrag wurde an das FTS gesendet. | Ein Order-Payload beschreibt die geplante Route, nicht deren erfolgreiche Abarbeitung. Der Standard-Log bewahrt ihn als Planungsereignis. |
| `FTS_DRIVING_START` | 62 | `fts/.../state`: `driving` wechselt von `false` zu `true`; Lifecycle `STARTED`. | Das FTS meldet, dass es zu fahren begonnen hat. | Ein boolescher Zustandswechsel ist aus den Statusmeldungen vergleichsweise direkt ableitbar. Das Event enthält aber nicht selbst eine Werkstück-spezifische Fahrt-ID oder ein gesichertes Ziel. |
| `FTS_DRIVING_STOP` | 62 | `driving` wechselt von `true` zu `false`; Lifecycle `STOPPED`. | Das FTS meldet das Ende einer Fahrphase. | Ein Stillstand kann auch ein Zwischenstopp sein und bedeutet nicht notwendigerweise, dass eine Transportaufgabe beendet ist. Deshalb ist dieses Event allein keine sichere Ankunft am Ziel. |
| `FTS_DOCK_FINISHED` | 62 | `actionStates[]`/`actionState`: `command = DOCK`, `state = FINISHED`. | Eine Dock-Aktion wurde abgeschlossen gemeldet. | Der Aktionsabschluss liefert präzisere Navigationsinformation als ein bloßes `driving`-Flag, benennt jedoch weder Werkstückzuordnung noch zusammenhängenden Transport. |
| `FTS_PASS_FINISHED` | 34 | Aktion `PASS`, `FINISHED`. | Das FTS meldet eine abgeschlossene Vorbeifahrt an einem Knoten. | Die Aktion ist für Navigationsanalysen relevant, stellt aber keinen eigenständigen Prozessschritt am Werkstück dar. |
| `FTS_TURN_FINISHED` | 66 | Aktion `TURN`, `FINISHED`. | Das FTS meldet einen abgeschlossenen Richtungswechsel. | Erfasst ein Navigationstelegramm, nicht den Beginn oder Abschluss der Werkstückbearbeitung. |

#### Im Standard-Log mögliche, im untersuchten Lauf nicht beobachtete Varianten

Die Erzeugungsregeln erlauben außerdem Activity-Namen, die nicht zu den 22 tatsächlich
beobachteten Typen dieses Exports gehören:

| Mögliche Variante | Regel | Warum sie hier nicht in der beobachteten Tabelle gezählt wird |
|---|---|---|
| `ORDER_RESPONSE_<STATUS>` | CCU-Response mit Status außerhalb `ACCEPTED` und `IN_PROGRESS`. | Im exportierten Ablauf wurde kein entsprechender anderer Response-Status als eigener Typ ausgewiesen. |
| `ORDER_CANCELLED` | Status in `ccu/order/completed` enthält `CANCEL`. | Der exportierte Lauf weist als CCU-Aktivität `ORDER_COMPLETED` aus. |
| `MODULE_ORDER_FIRE` | Modul-Order mit Kommando `FIRE`; `FIRE` ist in der Modul-Order-Allowlist. | Im beobachteten Lauf gibt es keinen OVEN-Ressourcen-/Order-Typ. |
| `MODULE_SETSTATUSLED_FINISHED` | DPS-`state` mit `SETSTATUSLED` und `FINISHED`; die Kombination ist in der Modul-State-Allowlist enthalten. | Im untersuchten Export wurde dieser Typ nicht beobachtet. Andere Modulstatus wie `FAILED` werden von der aktuellen State-Allowlist nicht aufgenommen; dafür müsste die Filterkonfiguration erweitert werden. |
| `FTS_<DOCK|PASS|TURN>_<FAILED|CANCELLED>` | FTS-Aktionsstatus für `DOCK`, `PASS` oder `TURN` mit `FAILED` oder `CANCELLED`. | Im untersuchten Export wurden die entsprechenden Statuskombinationen nicht gezählt. |

Diese Abgrenzung verhindert, dass die Beschreibung der Regeln mit den im konkreten
Log tatsächlich vorhandenen Aktivitätstypen verwechselt wird. Das Log ist vom
aufgezeichneten Zeitraum und der Topic-Auswahl abhängig; ein nicht beobachteter
Aktivitätstyp ist nicht gleichbedeutend mit einer technisch unmöglichen Aktion.

### 3.5 Dublettenbehandlung und XES-Export

Das Notebook fasst Kandidaten mit gleicher Aktivität, Zeit und Ressource zusammen.
Abweichende Werte werden als Listen erhalten; neben Quelltopic und Quellzeile betrifft
das je nach Gruppe auch Auftrag, Werkstück, Details oder Case-ID. Bei mehreren
Case-IDs bleibt eine repräsentative `case_id` erhalten und die übrigen werden in
`case_ids` mitgeführt. Die Regel ist bewusst provenance-erhaltend: Sie soll
Mehrfachpublikationen wie parallele direkte/NodeRed-Topics nicht als zusätzliche
Prozessschritte zählen und gleichzeitig die ursprünglichen Quellen nicht verlieren.
Sie ist eine Heuristik und keine allgemeine Garantie, dass alle Ereignisse mit gleicher
Aktivität, Zeit und Ressource fachlich identisch sind.

Der XES-Export legt für jede Case-ID einen Trace an und verwendet unter anderem
`concept:name`, `time:timestamp` und `org:resource`. Listen werden als JSON-Text in
Attributen abgelegt. Die protokollierte Notebook-Ausführung meldet 608 Events, 19
Traces, 22 Aktivitätstypen, 8 Ressourcen und Zeitstempel für alle 608 Events.

## 4. Gefiltertes, werkstückbewusstes Event-Log

### 4.1 Eingabe, ausgewählte Ressourcen und Case-Modell

Das gefilterte Log wird im selben Notebook zusätzlich aus den sortierten JSONL-
Datensätzen erzeugt. Die Implementierung liegt in
[`filtered_event_log.py`](./filtered_event_log.py). In dieser Implementierung werden
Modul- und FTS-Topics ausgewertet; `ccu/order/request`, `response` und `completed`
werden nicht als Events ausgegeben.

Die Modulregeln sind für fünf bekannte Seriennummern hinterlegt:

| Seriennummer | Fachliche Ressource | Aktivitätsnamen im Log |
|---|---|---|
| `SVR3QL1089` | DRILL | `Drilling`, `drilling station` |
| `SVR4H88474` | MILL | `Milling`, `milling station` |
| `SVR4H77011` | AIQS | `Quality inspection`, `AIQS` |
| `SVR4H73901` | HBW | `HBW` |
| `SVR4H92774` | DPS | `DPS` |

Nicht aufgeführte Module, darunter OVEN und CGW, erzeugen in dieser Implementierung
keine normalisierten Modulereignisse. `NodeRed` wird nicht als eigene Station
modelliert: Die Seriennummer identifiziert die DPS, und beide Nachrichtenzweige
können in derselben fachlichen Ressource landen.

Anders als beim Standard-Log lautet die Case-ID des gefilterten Exports der Name der
gesamten Eingabedatei (`Ablauf2.1 08072026`). Der Exporter schreibt genau einen Trace.
Werkstückkennungen bleiben Attribute und werden nicht zum Trace-Schlüssel. „Pro
Werkstück getrennte Transportereignisse“ bedeutet hier, dass jedes Werkstück eigene
Transport-Start-/Ankunfts-Events erhält. Es bedeutet **nicht**, dass XES für jedes
Werkstück einen separaten Trace enthält. Für werkstückweise Varianten- oder
Durchlaufzeitanalysen ist daher eine Gruppierung nach `workpiece_id` nötig.

### 4.2 Modul-Order und Modulabschluss

#### Order-Ereignis

Für jede Order-Nachricht eines erkannten Moduls wird das Kommando aus
`action.command` gelesen. Der Name wird durch eine Tabelle fachlicher Beschreibungen
ersetzt, zum Beispiel `PICK` am HBW durch „Einlagerung“ oder `DROP` an der DPS durch
„Rohteil einführen“. Metadaten wie Werkstücktyp, Werkstück-ID, Dauer und NFC-Historie
bleiben, soweit vorhanden, im `details`-Attribut.

Die Entscheidung, Order und Abschluss nicht zu einem einzigen Event zu verschmelzen,
ist fachlich wichtig: Eine veröffentlichte Order zeigt, dass eine Aktion angefordert
wurde; die nachfolgende Zustandsmeldung liefert den Ausführungsnachweis. Ein
abgebrochener oder nie beendeter Auftrag soll nicht fälschlich wie ein erfolgreicher
Prozessschritt aussehen.

#### Abschlussereignis

Bei `/state` werden `actionState` und `actionStates[]` berücksichtigt. Ein Event entsteht
nur für `state = FINISHED` und eine definierte Modul-/Kommando-Kombination. Die
Aktivität ist fachlich umbenannt:

- Bei DRILL, MILL und AIQS wird `PICK`-Abschluss als „started“ interpretiert. Das
  Werkstück wurde an der Bearbeitungsstation übernommen; dieser Zeitpunkt ist ein
  sinnvoller, aus dem Modulstatus ableitbarer Prozessbeginn.
- Der Bearbeitungsbefehl (`DRILL`, `MILL`, `CHECK_QUALITY`) wird bei `FINISHED` zum
  fachlichen Bearbeitungsabschluss.
- `DROP`-Abschluss an DRILL, MILL und AIQS wird als Abholung durch das FTS benannt,
  nicht als Bearbeitungsende. Der FTS-`DROP`-Auftrag wird typischerweise erst erteilt,
  wenn das Werkstück zur Übergabe bereitsteht. Würde `DROP_FINISHED` als
  Bearbeitungsende verwendet, würde die gemessene Prozessdauer unnötig bis zur
  Abholung verlängert.
- HBW- und DPS-Kommandos erhalten eigene fachliche Bedeutungen, weil `PICK` und
  `DROP` dort eine andere Richtung als bei einer gewöhnlichen Bearbeitungsstation
  haben.
- `INPUT_RGB` und `RGB_NFC` können als DPS-Orders auftauchen. Die aktuelle
  Abschlussfunktion des gefilterten Skripts bildet aber nur DPS-`PICK` und
  `DROP` als Modulabschluss ab. Für diese beiden Lese-/Schreibbefehle gibt es daher
  im gefilterten Log Order-Events, aber keine separaten Abschluss-Events.

Diese Abbildung ist eine Analyseentscheidung, keine universelle Interpretation des
VDA5050-/MQTT-Aktionsstatus. Für die physischen Kommandoabläufe siehe die
Moduldokumentation für [`DRILL`](../FT-MQTT-doc/06-modules/drill.md),
[`MILL`](../FT-MQTT-doc/06-modules/mill.md),
[`AIQS`](../FT-MQTT-doc/06-modules/aiqs.md),
[`HBW`](../FT-MQTT-doc/06-modules/hbw.md) und
[`DPS`](../FT-MQTT-doc/06-modules/dps.md).

### 4.3 FTS-Fahrtrekonstruktion

Das Standard-Log protokolliert FTS-Orders, Fahrzustandswechsel und ausgewählte
Navigationsergebnisse separat. Das gefilterte Log rekonstruiert dagegen eine Fahrt,
indem es Meldungen desselben FTS über den Zustand `driving` und das Ziel verfolgt.

#### Start, Strecke und Ende

1. **Start erkennen:** Ein Wechsel in `driving = true` eröffnet eine Fahrt, sofern
   nicht bereits eine aktive Fahrt dieses FTS verfolgt wird. Als Ursprung wird
   `lastNodeId` oder ersatzweise der letzte im Stillstand bekannte Ort verwendet.
2. **Ladung zuordnen:** `load[]` wird auf Einträge mit `loadId` eingeschränkt. Für
   jede solche Ladung wird ein eigenes Start-Event erzeugt, einschließlich
   `workpiece_id` und, wenn vorhanden, `workpiece_type`.
3. **Zwischenknoten verfolgen:** Änderungen an `lastNodeId` werden in die Route
   aufgenommen. Wiederholte identische Knoten werden nicht erneut angehängt.
4. **Ankunft erkennen:** Ein Stillstand mit `waitingForLoadHandling = true` schließt
   die beobachtete Fahrt am gemeldeten Ziel. Ein bloßer Zwischenstopp beendet sie
   nicht; fährt dasselbe FTS später weiter, bleibt die aktive Fahrt erhalten.
5. **Werkstück am Ziel bestätigen:** Ein beladenes Ankunfts-Event wird nur für
   Ladungen erzeugt, deren `loadId` auch im Ankunfts-Payload vorkommt. Damit werden
   nicht versehentlich alle am Start beobachteten Werkstücke einer Zielankunft
   zugeordnet, wenn die Ladungsdaten sich geändert haben.

Start- und Ankunfts-Events eines Fahrtabschnitts teilen `FTS_Trip_ID` im Format
`<FTS-Seriennummer>:<laufende Nummer>`. Bei mehreren Werkstücken im selben FTS
entstehen mehrere Paare mit derselben Trip-ID und jeweils eigener Werkstück-ID. Genau
diese Entflechtung ermöglicht, die Transportabschnitte der Werkstücke auch dann
getrennt zu betrachten, wenn sie physisch gemeinsam transportiert wurden.

`origin` und `destination` enthalten lesbare Stationsbezeichnungen. Die
`route`-Angabe umfasst Zwischenknoten; der Zielknoten wird daraus entfernt. Knoten,
die nicht in der Zuordnung zu Stationsnamen vorkommen, bleiben als ursprüngliche
Kennung erhalten. Die `FTS_Trip_ID` gruppiert somit physische Fahrten, während
`workpiece_id` die pro Werkstück erzeugten Ereignispaare unterscheidet.

#### Leerfahrten und Sonderfälle

Ist zum Start keine Ladung mit `loadId` vorhanden, kann das Skript die Fahrt als
Leertransport führen. Es wird ein Start-/Ankunftspaar nur bei erkennbarem
Orts-/Routenfortschritt ausgegeben. Leerfahrt-Events haben keine
`workpiece_id` oder `workpiece_type`, behalten aber Ressource, Zeit, Trip-ID und
Route. Im untersuchten Export gibt es drei Leerfahrten: eine Strecke DPS nach AIQS
und zwei Strecken HBW nach DRILL.

Ein Docking-/Handhabungszyklus am selben Ort ohne Routenfortschritt wird nicht als
Transport gewertet. Startet die Aufzeichnung mitten in einer Fahrt, fehlt unter
Umständen der tatsächliche Abfahrtszustand. Endet sie vor der Ankunft, kann ein
Start-Event ohne zugehöriges Ankunfts-Event verbleiben. Ist das Werkstück am Ziel im
`load[]`-Payload nicht mehr mit einer ID enthalten, kann das Ankunfts-Event für
dieses Werkstück fehlen. Diese Fälle sind Grenzen der Rekonstruktion aus
Statusmeldungen, keine Aussagen über den physischen Anlagenablauf.

Das FTS veröffentlicht Zustandsfelder wie `lastNodeId`, `driving`,
`waitingForLoadHandling`, `load[]` und Navigationsaktionen. Die Handhabung und
Fahrzeugfunktion ist in [`agv.md`](../FT-MQTT-doc/06-modules/agv.md) beschrieben;
die Rekonstruktionsregeln selbst stehen in [`filtered_event_log.py`](./filtered_event_log.py).

### 4.4 Deduplizierung, Sortierung und XES-Felder

Die gefilterte Verarbeitung führt zunächst pro Quelldatensatz Event-Kandidaten auf
und dedupliziert danach mit dem Identitätsschlüssel:

`case_id`, `activity`, `timestamp`, `resource`, `workpiece_id`, `FTS_Trip_ID`.

Dieser Schlüssel ist strenger als der Schlüssel des Standard-Logs: Zwei gleichzeitig
gemeldete gleichartige Ereignisse für verschiedene Werkstücke oder verschiedene FTS-
Fahrten bleiben getrennt. Abweichende Attribute werden beim Zusammenführen als
unterschiedliche Werte erhalten; `source_line` und `source_topic` bewahren insbesondere
die Provenienz der zusammengeführten Datensätze.

Der XES-Exporter speichert den gesamten Ablauf in einem Trace. `activity`,
`timestamp`, `resource` und `lifecycle` werden auf XES-übliche Schlüssel abgebildet;
weitere Spalten werden als zusätzliche Attribute ausgegeben. Die Ablauf-ID erscheint
als `concept:name` des Traces. Die konkrete Exportdatei ist
[`Ablauf2.1 08072026_filtered_event_log.xes`](../default_process/Ablauf2.1%2008072026_filtered_event_log.xes).

## 5. Vollständige Ereignistabelle des gefilterten Logs

Die folgenden Tabellen enthalten alle im untersuchten gefilterten XES tatsächlich
vorkommenden Aktivitätsnamen. Die Häufigkeiten wurden aus dem exportierten
[`filtered_event_log.xes`](../default_process/Ablauf2.1%2008072026_filtered_event_log.xes)
ausgelesen. Bei FTS-Namen sind Herkunft und Ziel Teil des Aktivitätsnamens, daher
werden die dynamisch entstandenen Varianten einzeln aufgeführt. Pro Fahrtstrecke
stehen Start und Ankunft in derselben Tabellenzeile, mit separater Anzahl; das
beschreibt die zwei unterschiedlichen Events, nicht einen zusammengezogenen
Transport-Datensatz.

### 5.1 Modul-Order-Ereignisse

Bei jeder Zeile dieser Tabelle stammt das Event aus einer Modul-`/order`-Nachricht.
`lifecycle = ORDERED`; die Zeit wird aus Aktions-/Payload-Zeit ermittelt. Es beschreibt
die angeforderte Aktion, nicht einen Abschluss. „Aussage und Begründung“ erläutert,
warum die Aktivität so benannt wurde und welche Information für Analysen daraus
abzuleiten ist.

| Aktivität im gefilterten Log | Anzahl | Modul / MQTT-Befehl | Aussage und Begründung |
|---|---:|---|---|
| `Order created: Drill the workpiece` | 6 | DRILL / `DRILL` | Bohrbearbeitung wurde angeordnet. Der separate Event `Drilling completed` ermöglicht, Auftrag und tatsächliche Abschlussmeldung auseinanderzuhalten. |
| `Order created: Inspect the workpiece quality` | 18 | AIQS / `CHECK_QUALITY` | Qualitätsprüfung wurde beauftragt. Das spätere `Quality inspection completed` zeigt die als `FINISHED` gemeldete Prüfung; ein mögliches Ergebnis steht in Aktionsdetails. |
| `Order created: Introduce a raw workpiece into the factory at the DPS` | 9 | DPS / `DROP` | `DROP` an der DPS bedeutet den Eingang eines Rohteils in die Anlage, nicht das übliche Zurückgeben eines bearbeiteten Werkstücks. Die Beschreibung macht diese modulabhängige Richtung explizit. |
| `Order created: Mill the workpiece` | 6 | MILL / `MILL` | Fräsbearbeitung wurde angeordnet; der separate Abschluss dient zur Messung des Bearbeitungsintervalls. |
| `Order created: Read or write the workpiece NFC data` | 9 | DPS / `RGB_NFC` | NFC-Lese-/Schreibaktion wurde angefordert. Das Event kann Werkstücktyp aus Aktionsmetadaten tragen; in der aktuellen gefilterten Implementierung wird kein eigenes `RGB_NFC`-Abschlussereignis erzeugt. |
| `Order created: Read the workpiece color` | 8 | DPS / `INPUT_RGB` | Farbablesung wurde angefordert. Acht Events sind im exportierten Ablauf vorhanden; auch für dieses Kommando erzeugt die aktuelle Abschlussabbildung kein eigenes State-Event. |
| `Order created: Receive the workpiece at the drilling station` | 6 | DRILL / `PICK` | Übernahme eines Werkstücks an DRILL angeordnet. Der spätere `PICK`-Abschluss wird als `Drilling started` interpretiert, um Beginn der Bearbeitungsphase abzubilden. |
| `Order created: Receive the workpiece at the milling station` | 6 | MILL / `PICK` | Übernahme an MILL angeordnet; anschließend kann `Milling started` als Beginn der Bearbeitungsphase dienen. |
| `Order created: Receive the workpiece at the quality inspection station` | 9 | AIQS / `PICK` | Übernahme an der Prüfstation angeordnet; `Quality inspection started` wird erst mit der gemeldeten abgeschlossenen Übernahme erzeugt. |
| `Order created: Retrieve the workpiece from the HBW` | 9 | HBW / `DROP` | Am HBW bedeutet `DROP` Entnahme aus dem Lager zur Übergabe an das FTS. Der fachliche Name vermeidet die missverständliche Interpretation „Werkstück wird abgelegt“. |
| `Order created: Return the workpiece from the drilling station to the FTS` | 6 | DRILL / `DROP` | Rückgabe an das FTS angeordnet. Der spätere State-Abschluss wird als Abholung bezeichnet, nicht als Ende der Bohrbearbeitung. |
| `Order created: Return the workpiece from the milling station to the FTS` | 6 | MILL / `DROP` | Rückgabe an das FTS angeordnet. Der Bearbeitungsschritt kann bereits mit `Milling completed` separat gemessen werden. |
| `Order created: Return the workpiece from the quality inspection station to the FTS` | 2 | AIQS / `DROP` | Rückgabe nach der Qualitätsprüfung angeordnet. Nur zwei solche Order-Ereignisse finden sich im konkreten Export; die Prozessregeln erlauben den Typ allgemein. |
| `Order created: Ship the finished workpiece from the DPS` | 2 | DPS / `PICK` | `PICK` an der DPS bedeutet Ausgang/Versand eines fertigen Werkstücks. Das ist gegenüber der Bedeutung von `PICK` an den üblichen Produktionsstationen invertiert. |
| `Order created: Store the workpiece in the HBW` | 9 | HBW / `PICK` | `PICK` am HBW bedeutet Einlagerung: Das Lager nimmt das Werkstück vom FTS entgegen. Der sprachliche Name verhindert, dass eine bloße Übersetzung des Befehls als „picken“ die Speicheroperation falsch darstellt. |

### 5.2 Modul-Abschluss- und Bearbeitungsereignisse

Diese Events stammen aus Modul-`/state`-Nachrichten mit einem passenden
Aktionskommando und `state = FINISHED`. Der Text beschreibt die beabsichtigte
fachliche Interpretation des Status, nicht zwingend eine unabhängig gemessene
physische Sensorbestätigung.

| Aktivität im gefilterten Log | Anzahl | Modul / MQTT-Auslöser | Aussage und Begründung |
|---|---:|---|---|
| `Drilling completed` | 6 | DRILL / `DRILL`, `FINISHED` | Bohrbefehl wurde als beendet gemeldet. Dies ist der im Log verwendete Endpunkt der Bohrbearbeitungszeit. |
| `Drilling started` | 6 | DRILL / `PICK`, `FINISHED` | Übernahme an der Bohrstation ist abgeschlossen. Sie dient als sinnvoller Bearbeitungsbeginn; ein `PICK`-Order allein würde nur die Anforderung belegen. |
| `Finished workpiece shipped from the DPS` | 2 | DPS / `PICK`, `FINISHED` | Ausgang/Versand des fertigen Werkstücks ist abgeschlossen gemeldet. Die Kennung beachtet die inverse DPS-Kommandobedeutung. |
| `Milling completed` | 6 | MILL / `MILL`, `FINISHED` | Fräsbefehl wurde als beendet gemeldet und bildet den fachlichen Endpunkt der Fräsbearbeitung. |
| `Milling started` | 6 | MILL / `PICK`, `FINISHED` | Übernahme an der Frässtation ist abgeschlossen; ab diesem Punkt wird der Bearbeitungsprozess als gestartet gewertet. |
| `Quality inspection completed` | 18 | AIQS / `CHECK_QUALITY`, `FINISHED` | Qualitätsprüfung wurde als abgeschlossen gemeldet. Ergebniswerte wie `PASSED`/`FAILED` sind nicht Teil des Activity-Namens, können aber in `details` stehen. |
| `Quality inspection started` | 9 | AIQS / `PICK`, `FINISHED` | Übernahme an AIQS ist abgeschlossen und wird als Beginn der Prüfung interpretiert. |
| `Raw workpiece delivered to the FTS at the DPS` | 9 | DPS / `DROP`, `FINISHED` | Rohteil-Eingang ist abgeschlossen; die DPS hat das Werkstück zur Übernahme bereitgestellt. Die Aktivität markiert eine Übergabe, während das folgende FTS-Start-Event die Abfahrt mit Ladung abbildet. |
| `Workpiece picked up by the FTS after drilling` | 6 | DRILL / `DROP`, `FINISHED` | Modul meldet den Abschluss des Rückgabe-/Übergabevorgangs nach dem Bohren. Bewusst nicht als „Drilling completed“ bezeichnet, weil das Bearbeitungsende schon beim `DRILL`-Status gemeldet wurde. |
| `Workpiece picked up by the FTS after milling` | 6 | MILL / `DROP`, `FINISHED` | Modul meldet Abschluss der FTS-Übergabe nach dem Fräsen. Bearbeitungsende bleibt das separate `Milling completed`. |
| `Workpiece picked up by the FTS after quality inspection` | 2 | AIQS / `DROP`, `FINISHED` | Modul meldet Abschluss der Übergabe nach der Qualitätsprüfung. Der konkrete Ablauf enthält zwei solcher Vorgänge. |
| `Workpiece retrieved from the HBW` | 9 | HBW / `DROP`, `FINISHED` | Entnahme aus dem Lager ist abgeschlossen. Der Status beschreibt die Moduloperation, nicht allein die nachfolgende FTS-Fahrt. |
| `Workpiece stored in the HBW` | 9 | HBW / `PICK`, `FINISHED` | Einlagerung ist abgeschlossen gemeldet. Die Activity unterscheidet das tatsächliche Resultat von der vorangehenden Order. |

### 5.3 Beladene FTS-Fahrten: alle beobachteten Strecken

Jede Zeile enthält zwei Aktivitätstypen: den Start
`Transport departed from <Ursprung> to <Ziel>` und die Ankunft
`Transport arrived at <Ziel> from <Ursprung>`. Die Start- und Ankunftszahlen sind hier
jeweils gleich. Innerhalb einer Zeile stehen sie als `n / n` für Start / Ankunft.
Die Ereignisse werden pro erkanntem Werkstück erzeugt. Ein Trip kann daher mehrere
solche Paare enthalten, wenn das FTS mehrere Werkstücke gemeinsam transportiert.

| Startaktivität / Anzahl | Ankunftsaktivität / Anzahl | Aus den FTS-Zuständen abgeleitete Bedeutung |
|---|---|---|
| `Transport departed from AIQS to DPS` — 2 | `Transport arrived at DPS from AIQS` — 2 | Zwei Werkstücktransporte verlassen AIQS in Richtung DPS; Start bei Fahrtbeginn mit Ladung, Ankunft bei Zielstillstand und Handhabungsbereitschaft. |
| `Transport departed from AIQS to Drill` — 1 | `Transport arrived at Drill from AIQS` — 1 | Ein Werkstücktransport von AIQS zur Bohrstation. |
| `Transport departed from AIQS to HBW` — 6 | `Transport arrived at HBW from AIQS` — 6 | Sechs Werkstücktransportereignisse zwischen Qualitätsprüfung und Lager. |
| `Transport departed from AIQS to Mill` — 2 | `Transport arrived at Mill from AIQS` — 2 | Zwei Werkstücktransporte von AIQS zur Frässtation. |
| `Transport departed from DPS to Drill` — 11 | `Transport arrived at Drill from DPS` — 11 | Häufigste hier ausgewiesene DPS-Ausgangsstrecke; jedes transportierte Werkstück erhält ein eigenes Paar. |
| `Transport departed from DPS to HBW` — 5 | `Transport arrived at HBW from DPS` — 5 | Werkstücktransporte vom Eingangspunkt direkt zum Hochregallager. |
| `Transport departed from DPS to Mill` — 5 | `Transport arrived at Mill from DPS` — 5 | Werkstücktransporte vom Eingangspunkt zur Frässtation. |
| `Transport departed from Drill to AIQS` — 6 | `Transport arrived at AIQS from Drill` — 6 | Werkstücke werden nach der Bohrstation zur Qualitätsprüfung transportiert. |
| `Transport departed from Drill to DPS` — 4 | `Transport arrived at DPS from Drill` — 4 | Werkstücktransporte von DRILL zur DPS. Der Logname sagt die Richtung aus, nicht ob die DPS den Auftrag danach tatsächlich abschließt. |
| `Transport departed from Drill to HBW` — 5 | `Transport arrived at HBW from Drill` — 5 | Werkstücke werden von DRILL zum Lager transportiert. |
| `Transport departed from Drill to Mill` — 1 | `Transport arrived at Mill from Drill` — 1 | Ein Werkstücktransport von der Bohr- zur Frässtation. |
| `Transport departed from HBW to AIQS` — 8 | `Transport arrived at AIQS from HBW` — 8 | Werkstücke verlassen das Lager in Richtung Qualitätsprüfung. |
| `Transport departed from HBW to DPS` — 4 | `Transport arrived at DPS from HBW` — 4 | Werkstücktransporte vom Lager zur DPS. |
| `Transport departed from HBW to Drill` — 3 | `Transport arrived at Drill from HBW` — 3 | Werkstücktransporte vom Lager zur Bohrstation. |
| `Transport departed from HBW to Mill` — 7 | `Transport arrived at Mill from HBW` — 7 | Werkstücktransporte vom Lager zur Frässtation. |
| `Transport departed from Mill to AIQS` — 4 | `Transport arrived at AIQS from Mill` — 4 | Werkstücke werden von der Frässtation zur Qualitätsprüfung transportiert. |
| `Transport departed from Mill to DPS` — 4 | `Transport arrived at DPS from Mill` — 4 | Werkstücktransporte von MILL zur DPS. |
| `Transport departed from Mill to Drill` — 1 | `Transport arrived at Drill from Mill` — 1 | Ein Werkstücktransport von der Fräs- zur Bohrstation. |
| `Transport departed from Mill to HBW` — 6 | `Transport arrived at HBW from Mill` — 6 | Werkstücke werden von der Frässtation ins Lager transportiert. |

In Summe entsprechen die hier aufgeführten 85 Werkstück-Start-Events und 85
Werkstück-Ankunfts-Events 85 beobachteten Werkstück-Transportpaaren. Diese Zahl ist
nicht die Zahl unterschiedlicher FTS-Fahrten: Mehrere Werkstücke können dieselbe
`FTS_Trip_ID` teilen. Die zusätzliche Zuordnung `workpiece_id` ermöglicht, die
jeweiligen Werkstückverläufe auseinanderzuhalten; `FTS_Trip_ID` ermöglicht parallel
dazu, die gemeinsame Fahrzeugfahrt wiederzufinden.

### 5.4 Leerfahrten

Leerfahrten haben keine Werkstück-ID. Die folgenden Start-/Ankunftsaktivitäten werden
aus FTS-Zuständen und dem erkannten Orts-/Routenfortschritt rekonstruiert. Die Anzahl
steht wieder als Start / Ankunft.

| Startaktivität / Anzahl | Ankunftsaktivität / Anzahl | Bedeutung |
|---|---|---|
| `Empty transport departed from DPS to AIQS` — 1 | `Empty transport arrived at AIQS from DPS` — 1 | Eine Leerfahrt von der DPS zu AIQS; die Start- und End-Events teilen sich eine Trip-ID. |
| `Empty transport departed from HBW to Drill` — 2 | `Empty transport arrived at Drill from HBW` — 2 | Zwei Leerfahrten vom HBW zur Bohrstation; ohne Werkstückattribut, aber mit FTS-Ressource, Weg und Trip-ID. |

### 5.5 Vollständigkeitsprüfung der gefilterten Aktivitätstabelle

Die Aktivitätsnamen setzen sich in diesem Export aus folgenden Kategorien zusammen:

| Kategorie | Verschiedene Aktivitätsnamen | Events im exportierten Ablauf |
|---|---:|---:|
| Modul-Orders | 15 | 111 |
| Modul-Abschlüsse/Bearbeitung | 13 | 94 |
| Beladene FTS-Transporte (19 Strecken × Start und Ankunft) | 38 | 170 |
| Leerfahrten (2 Strecken × Start und Ankunft) | 4 | 6 |
| **Gesamt** | **70** | **381** |

Die Summen erläutern auch, weshalb ein gefiltertes XES mit 381 Events deutlich mehr
als die Zahl der Werkstücke oder Trip-IDs enthalten kann: Eine einzelne
Werkstückbearbeitung besteht aus mehreren Modul-Order-/Abschlussereignissen und
mehreren werkstückbezogenen Transportpaaren.

## 6. Unterschiede der Logs und geeignete Analysen

| Fragestellung | Geeigneteres Log | Begründung und Einschränkung |
|---|---|---|
| Wurde ein Auftrag angefragt, angenommen und abgeschlossen? | Standard-Event-Log | Enthält CCU-Request, Response und Completed. Das gefilterte Log lässt diese Ereignisse bewusst weg. |
| Welche Aktion wurde einer Ressource beauftragt und welcher ausgewählte Status folgte? | Standard-Event-Log | Technische `MODULE_ORDER_*`- und `MODULE_*_FINISHED`-Namen erhalten die Unterscheidung zwischen Anweisung und Zustandsmeldung. |
| Welche Modulschritte hat ein Werkstück durchlaufen? | Gefiltertes Event-Log, nach `workpiece_id` ausgewertet | Lesbare Modulnamen und separate Werkstückattribute. Die Trace-ID des gefilterten Logs ist aber der ganze Ablauf, nicht das Werkstück. |
| Wie lange dauerte ein einzelner beobachteter Transportabschnitt eines Werkstücks? | Gefiltertes Event-Log | Start-/Ankunftspaar mit gleicher Werkstück-ID; Zeitdifferenz kann je Werkstück berechnet werden. Bei gemeinsamem Transport teilen Werkstücke eine Trip-ID. |
| Welche Navigationsaufträge und einzelnen `DOCK`/`PASS`/`TURN`-Status wurden gemeldet? | Standard-Event-Log | Enthält FTS-Order und Aktionsstatus einzeln; das gefilterte Log ersetzt diese Details durch Orts-/Transportabschnitte. |
| Welche Bearbeitungsdauer zeigt das Log? | Gefiltertes Event-Log, mit fachlicher Vorsicht | Beispielsweise Zeit von `Drilling started` bis `Drilling completed`. Das ist eine aus Übernahme-/Aktionsstatus abgeleitete Dauer, nicht zwingend eine unabhängige physische Messung. |
| Welche Ressourcen-/Nachrichtenquelle erzeugte ein Event? | Beide Logs | `resource`, `source_topic`, `source_line` und `details` unterstützen die Rückverfolgung. Im deduplizierten Standard-Log können Quellen als Listen erscheinen. |

Zeitdifferenzen sind immer nur so belastbar wie Zeitstempel, Topic-Abdeckung und
Case-Zuordnung. Die Aufzeichnung kann am Anfang oder Ende eines Vorgangs unvollständig
sein. Ein Start-/Ankunftspaar kann fehlen oder eine Aktivität kann nicht im selben
Trace wie die übrigen Werkstückereignisse landen. Die im Notebook ausgegebenen
Fallzeiten sind deshalb beobachtete Event-Spannen, nicht automatisch vollständige
physische Durchlaufzeiten.

## 7. XES- und Spaltenreferenz

### 7.1 Standard-Log

| Spalte / XES-Attribut | Bedeutung |
|---|---|
| `case_id` / Trace-`concept:name` | `workpiece:<ID>` wenn verfügbar, sonst `order:<ID>`. |
| `activity` / Event-`concept:name` | Technischer Event-Typ, z. B. `MODULE_ORDER_DRILL`. |
| `timestamp` / `time:timestamp` | UTC-Zeit gemäß Prioritätsregel. |
| `resource` / `org:resource` | Ressource, die den Auftrag erhielt oder den Status publizierte; bei CCU-Events `CCU`. |
| `lifecycle` | Lebenszyklus-/Statuswert, z. B. `ORDERED`, `FINISHED`, `REQUESTED`, `PLANNED`. |
| `order_id` | Im Payload gefundene Auftrags-ID. |
| `workpiece_id`, `workpiece_type` | Direkt im Ereignis-Payload gefundene Werkstückkennung/-typ; Case-Auflösung kann zusätzlich eine Order-Zuordnung verwenden. |
| `source_topic`, `source_line` | Ursprung in MQTT-Aufzeichnung; nach Zusammenführung gegebenenfalls mehrere Werte. |
| `details` | JSON-Text aus Aktion oder Payload. |
| `case_ids` | Nach Deduplizierung zusätzliche Liste aller zusammengeführten Case-Zuordnungen. |

### 7.2 Gefiltertes Log

Das gefilterte Log besitzt dieselben grundlegenden Prozess-/Quellattribute und
zusätzlich:

| Spalte / XES-Attribut | Bedeutung |
|---|---|
| `FTS_Trip_ID` | Identifiziert eine rekonstruierte Fahrzeugfahrt; bei gemeinsam transportierten Werkstücken identisch. |
| `origin`, `destination` | Lesbare Stationsbezeichnungen für den Transportanfang bzw. das Ziel. |
| `route` | Beobachtete Zwischenknoten; soweit möglich normalisiert, nicht als vollständiger Fahrweg im geometrischen Sinn zu verstehen. |
| `workpiece_id` | Werkstück-ID aus Modulmetadaten oder FTS-Ladung; wichtigster Schlüssel für Werkstückauswertungen im Ein-Trace-Modell. |
| `lifecycle` | `ORDERED`, `START` oder `COMPLETE` gemäß fachlicher Abbildung der jeweiligen Modul-/Transportaktion. |

XES ist hier das Austauschformat für Event-Logs. Die Erzeugung schreibt Aktivität,
Zeit, Ressource und Lifecycle als XES-Attribute und erhält weitere technische
Provenienz als zusätzliche Attribute. JSON-Listen werden beim Export als JSON-Text
serialisiert; sie sind in einer XES-Ansicht nicht notwendigerweise als typisierte
Listen zu interpretieren.

## 8. Quellen und Referenzen

### Projektcode und erzeugte Dateien

- [Standard- und gefilterte Verarbeitung samt Zählerständen](./mqtt_jsonl_event_log.ipynb)
- [Implementierung der gefilterten Modul- und FTS-Regeln](./filtered_event_log.py)
- [Tests für Modulereignisse sowie FTS-Start-/Ankunftspaare](./test_filtered_event_log.py)
- [MQTT-JSONL-Eingabe des dokumentierten Laufs](../default_process/Ablauf2.1%2008072026.jsonl)
- [Erzeugtes Standard-Event-Log](../default_process/Ablauf2.1%2008072026_event_log.xes)
- [Erzeugtes gefiltertes Event-Log](../default_process/Ablauf2.1%2008072026_filtered_event_log.xes)

### MQTT- und Modulbeschreibung

- [Beobachtete Topics und Payloads im Projekt](../Notizen/MQTT_TOPIC_GUIDE.md)
- [Nachrichtenstruktur und Action-State-Beschreibung](../FT-MQTT-doc/05-message-structure.md)
- [Überblick über Module und allgemeine Topic-Struktur](../FT-MQTT-doc/06-modules.md)
- [FTS/AGV-Navigation und Ladehandhabung](../FT-MQTT-doc/06-modules/agv.md)
- [DPS-Ein-/Ausgang und NFC](../FT-MQTT-doc/06-modules/dps.md)
- [HBW-Einlagerung und Entnahme](../FT-MQTT-doc/06-modules/hbw.md)
- [AIQS-Qualitätsprüfung](../FT-MQTT-doc/06-modules/aiqs.md)
- [Fräsmodul MILL](../FT-MQTT-doc/06-modules/mill.md)
- [Bohrmodul DRILL](../FT-MQTT-doc/06-modules/drill.md)

Die Beschreibung verwendet keine zusätzliche externe MQTT-Quelle. Die fachliche
Interpretation der Events stammt aus den Regeln des Projektcodes und den genannten
projektspezifischen MQTT-/Modulbeschreibungen. Insbesondere die Interpretation von
`PICK`, `DROP`, `FINISHED` und den rekonstruierten FTS-Transporten ist eine
Auswertungsentscheidung des Projekts und nicht allein durch den allgemeinen
MQTT-Transportstandard festgelegt.
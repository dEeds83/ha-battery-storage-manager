# Battery Storage Manager

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Version](https://img.shields.io/badge/version-2.56.2-blue.svg)](https://github.com/dEeds83/ha-battery-storage-manager)

Eine Home Assistant Custom Integration zur intelligenten Steuerung von AC-gekoppelten Batteriespeichern basierend auf dynamischen Strompreisen (Tibber), Solarprognosen und lernender Verbrauchsoptimierung.

## Features

### Optimierung
- **Szenario-DP Optimierung** – Dynamic Programming über 3 Szenarien (erwartet/pessimistisch/optimistisch). v2.49.0: Symmetrisches Vote — sowohl Laden als auch Entladen folgen dem Expected-Szenario; nur ein aktives Charge-Votum aus dem pessimistischen Szenario verhindert Discharge (echtes Veto). Vorher: Discharge brauchte 2/3-Mehrheit, was bei Solar-Unsicherheit Vor-Solar-Entladungen blockierte
- **Kalman-Filter Solar-Korrektur** – Kombiniert Forecast mit Ist-Messung: reagiert schnell auf Wetteränderungen ohne Überschwingen
- **Exponentielle Verbrauchsprognose** – Gewichteter Durchschnitt (α=0,85) bevorzugt aktuelle Tage, erkennt Trends
- **Vorausschau mit Prognosepreisen** – Mit aktivem EPEX Predictor plant der Optimierer die 48 Stunden nach dem letzten Tibber-Preis mit (3 ct/kWh Sicherheitsabschlag). Die Lademenge richtet sich danach, was in teuren Stunden wirklich entladen werden kann
- **Ladeziel wählbar** – Auswahl „Ladeziel“: „Automatik“ folgt dem Plan, 30–100 % laden beim nächsten Mal gezielt mehr oder weniger. Nach 24 Stunden gilt wieder „Automatik“
- **Batterie-Zykluskosten** – Konfigurierbarer Degradationskostenparameter (ct/kWh) verhindert unprofitable Mini-Arbitrage
- **Roundtrip-Effizienz** – Konfigurierbar (Standard 85%), wird automatisch aus Smartshunt V×I-Messdaten kalibriert wenn verfügbar (nach kWh gewichtet, unplausible Tage unter 50 % werden ignoriert)
- **Ladestörungs-Warnung** – Läuft Netzladen 5 Minuten, ohne dass Leistung am Akku ankommt (Smartshunt V×I < 20 W), erscheint eine HA-Benachrichtigung; `charge_fault` am Betriebsmodus-Sensor bleibt gesetzt, bis beim Netzladen wieder Leistung am Akku ankommt (oder die Integration neu geladen wird)
- **15-Minuten-Preisauflösung** – Volle Granularität dynamischer Tibber-Tarife (15/30/60 Min, auto-erkannt)
- **Tibber-Tomorrow-Fallback** – Liefert die Tibber-Action nur Heute (15-Min) und keine Tomorrow-Preise, werden Morgen-Stundenpreise direkt aus dem pyTibber-Cache (`hass.data["tibber"]`) ergänzt. Wenn auch dort keine Daten: optionaler GraphQL-Direkt-Fallback gegen `api.tibber.com` mit User-API-Token (30-Min-Cache). Plan-Horizont bleibt >24h auch wenn die HA-Tibber-Integration Tomorrow zurückhält
- **Voller Netzpreis für Lade-Entscheidung** – DP bewertet Laden zum vollen Netzpreis, nicht zum effektiven Preis. Solar-Überschuss wird in hold/idle automatisch opportunistisch geladen — kostenlos und ohne Netz-Risiko. So werden nur wirklich günstige Slots für Netz-Laden verwendet
- **Dynamischer Solar-Headroom (v2.49.0)** – Netz-Laden wird auf `grid_max_soc` begrenzt, damit Platz für erwarteten Solarüberschuss bleibt. Der Headroom-Floor (Mindest-Reservierung als Anteil der Solar-Tagessumme) wird zur Laufzeit nach unten korrigiert wenn (a) der aktuelle SOC schon hoch ist und das Akku-Volumen nicht reicht oder (b) der Curtailment-Tracker zeigt, dass in den letzten 24h bei vollem Akku Solar verschenkt wurde. Headroom wird nur bis zum nächsten Sonnenuntergang berechnet, damit morgige Prognosen günstiges Netz-Laden heute nicht blockieren
- **Aktive Pre-Solar-Discharge (v2.49.0)** – Nach DP + Smoothing wird die SOC-Projektion gegen die physische Obergrenze (100 %) geprüft — Solar lädt auch über `max_soc` hinaus (v2.54.1); droht der Akku vor Sonnenende voll zu werden, werden die teuersten `idle`/`hold`-Slots vor dem ersten Overflow-Slot zu Discharge promoted. So wird verschenkter Solar-Strom zusätzlich verhindert, selbst wenn DP und Smoothing zu konservativ planen
- **Discharge in Solar-Slots (v2.50.0)** – Der Per-Slot-Discharge-Cap (Inverter-Leistung minus Solar) hat einen Soft-Floor von 20 % der WR-Nennleistung: Slots, in denen Solar leicht über dem Hausverbrauch liegt, sind nicht mehr zwangsläufig `hold`. Zusätzlich entscheidet der DP-Solver Discharge anhand der **Netto-Energie-Abgabe** statt nach SOC-Indexsenkung — profitable Slots werden auch dann als Discharge gewählt, wenn paralleler Solar-Surplus den SOC im selben Slot wieder hochzieht (das passt zur Realität: zero-export-Regelung im Coordinator schaltet bei Solar-Überschuss automatisch um)
- **Roundtrip-Verlust-Cleanup (v2.52.0)** – Ist der Per-Slot-Discharge-Cap klein (geringer Hausverbrauch), kann der Abend-Peak nicht die ganze Akku-Energie aufnehmen; der DP entlädt dann morgens Überschuss-Energie, die `smooth_plan` Pass 6 mittags wieder auflädt — ein _sell-high/buy-low_-Intraday-Zyklus, der round-trip Geld verliert (sichtbar als „netto −X ct"-Slots an bewölkten Tagen). Ein abschließender Pass demotet jeden Discharge vor einem späteren Charge, dessen Roundtrip (`Preis × η − günstigster späterer Ladepreis − Zykluskosten`) nicht positiv ist. Bewusst per `force_pre_solar` erzwungene Slots bleiben geschützt
- **Solar-Curtailment-Tracker (v2.49.0)** – Misst die Zeit, in der SOC≥99% UND Solar≥200 W gleichzeitig vorlagen (Indikator für verschenkte Energie). Hybrid: Der **24h-Wert** kommt aus der internen Action-History (schnell, 10-Min-Snapshots). Zusätzlich liest der Tracker einmal pro Stunde aus dem HA-Statistics-Modul (`statistics_during_period`) den **7-Tage-Durchschnitt** der stündlichen Mittelwerte vom konfigurierten SOC- und Solar-Power-Sensor. Beide Werte füttern die Headroom-Floor-Adaption (24h wirkt stark/kurzfristig, 7d wirkt schwächer/strukturell) und sind als Diagnose-Sensor sichtbar. **v2.52.0:** Liefern die gewählten SOC/Solar-Entities keine Long-Term-Statistics (kein `state_class`), bleibt der 7d-Wert 0 — das wird jetzt als `avg_hours_per_day_7d_available: false` ausgewiesen und einmalig als Warnung geloggt, statt still als „kein Curtailment" gewertet zu werden (der 24h-Tracker läuft unabhängig weiter)
- **6-Pass Smoothing Pipeline:**
  - Pass 1: Enclave-Entfernung (einzelne Aktions-Slots ohne Nachbarn entfernen, Proximity-Check ±2 Slots)
  - Pass 2: Alternations-Dämpfung (Lade↔Entlade-Paare unter Break-Even-Spread → idle)
  - Pass 3: Entlade-Slot-Swap (günstigste Entlade-Slots mit teureren Idle-Slots tauschen)
  - Pass 4: Lade-Block-Zusammenführung (Satelliten-Blöcke in Hauptblock mergen, Inseln entfernen)
  - Pass 5: Spät-Verschiebung (Lade-Blöcke an späteste Position im gleichen Preisband)
  - Pass 6: Zielbasierte Rückwärts-Auffüllung (Idle→Charge vor Entlade-Blöcken, nur wenn profitabel: Ladepreis ≤ Ø Entladepreis × Effizienz − Zykluskosten)
- **Terminal-Value mit Unsicherheitsabschlag** – Basis-Wert aus Tibber-Median (70% Konfidenz), EPEX-Wert überschreibt wenn höher
- **Temperaturbasierte Verbrauchsprognose** – Außentemperatur-Sensor korrigiert Verbrauch (±2%/°C außerhalb 15-25°C Komfortzone)
- **Smartshunt-Integration** – Victron Smartshunt liefert V×A = echte Batterieleistung, automatische Effizienz-Kalibrierung (Lade-/Entlade-/Roundtrip-Effizienz als Sensor)
- **Optimierungs-Log** – Alle Entscheidungen (Szenarien, Kalman, Swaps) als Sensor im UI einsehbar

### Steuerung
- **Dynamische Ladegeräte-Anzahl** – Beliebig viele Ladegeräte mit individueller Leistung konfigurierbar
- **Intelligentes Solar-Laden** – Grid-Export wird automatisch erkannt und durch Zuschalten von Ladegeräten absorbiert (AC-gekoppelt)
- **PID-geregelte Nulleinspeisung** – Wechselrichter-Leistung wird sanft und schwingungsfrei geregelt (P/I/D)
- **Hysterese-Schaltung** – Mindest-Ein-/Ausschaltzeiten verhindern Ladegeräte-Flackern (120s/60s)
- **Geräte-Synchronisierung** – Interner Status wird bei jedem Zyklus mit echten Switch-Zuständen abgeglichen
- **PV-Abschaltung bei negativen Preisen** – Konfigurierbare Multi-Select PV-Switches werden bei negativem Strompreis automatisch ausgeschaltet (kein Einspeise-Verlust, Netz-Ladung wird nicht durch Eigen-PV verdünnt) und bei Preis ≥ 0 ct/kWh wieder eingeschaltet. Solar-Forecast für Negativpreis-Slots wird im Speicherplan auf 0 gesetzt, damit DP-Optimizer den entgangenen PV-Beitrag korrekt berücksichtigt

### Weitere Features
- **Flexible Netz-Messung (v2.53.0)** – Wahlweise getrennte Sensoren für Bezug und Einspeisung, **oder** ein einzelner saldierter Netz-Sensor (vorzeichenbehaftet: positiv = Bezug, negativ = Einspeisung). Passt zu Smart-Metern/Shelly-EM/DTSU666, die bereits einen Netto-Wert liefern. Der saldierte Sensor hat Vorrang, wenn gesetzt. Liefert er keinen Wert, wird automatisch auf Bezug/Einspeisung zurückgefallen (v2.53.1). Eigene Sensoren der Integration (z.B. „Netzleistung“) werden als Quelle ignoriert und im Setup nicht angeboten
- **Solarprognose-Integration** – Forecast.Solar, Solcast, mehrere Anlagen summierbar
- **Eigenverbrauchsoptimierung** – Batterieentladung zur Deckung des Hausverbrauchs
- **Manueller Modus** – Volle manuelle Kontrolle über Laden und Entladen
- **Runtime-Toggles** – Netzladen, Entladen, Solarprognose und Hybrid-Modus (statische Lader fuers Netzladen mitnutzen ja/nein) jederzeit ein-/ausschaltbar
- **Eingebaute Lovelace Cards** – Plan- und Status-Visualisierung ohne zusätzliche Frontend-Plugins
- **Live-Konfiguration** – Alle Einstellungen nachträglich änderbar, ohne Neustart

## Voraussetzungen

- Home Assistant 2024.1.0 oder neuer
- [Tibber Integration](https://www.home-assistant.io/integrations/tibber/) mit Pulse für Echtzeit-Verbrauchsdaten
- Schaltbare Ladegeräte und Wechselrichter (über Home Assistant Switches steuerbar)
- Optional: [Forecast.Solar](https://www.home-assistant.io/integrations/forecast_solar/) oder [Solcast](https://github.com/BJReplay/ha-solcast-solar) für Solarprognosen

## Installation

### HACS (empfohlen)

> Ab Home Assistant 2026.12 kann der eingebaute **Marketplace** HACS ersetzen. Updates darüber funktionieren ab v2.56.2.

1. Öffne HACS in Home Assistant
2. Klicke auf **Integrationen** > **Drei-Punkte-Menü** > **Benutzerdefinierte Repositories**
3. Repository-URL hinzufügen: `https://github.com/dEeds83/ha-battery-storage-manager`
4. Kategorie: **Integration**
5. Klicke auf **Herunterladen**
6. Home Assistant neu starten

### Manuelle Installation

1. Kopiere den Ordner `custom_components/battery_storage_manager` in dein Home Assistant `custom_components` Verzeichnis
2. Home Assistant neu starten

## Konfiguration

Die Einrichtung erfolgt über die Home Assistant UI in drei Schritten:

**Einstellungen** > **Geräte & Dienste** > **Integration hinzufügen** > **Battery Storage Manager**

### Schritt 1: Tibber & Solar

| Parameter | Beschreibung | Pflicht |
|-----------|-------------|---------|
| Tibber Preis-Sensor | Aktueller Strompreis (z.B. `sensor.electricity_price`) | Ja |
| Tibber Preisprognose | Sensor mit today/tomorrow Preisattributen | Nein |
| Netzbezug-Sensor | Aktueller Netzbezug in Watt (leer lassen bei saldiertem Netz-Sensor) | Ja¹ |
| Einspeisung-Sensor | Aktuelle Netzeinspeisung in Watt (leer lassen bei saldiertem Netz-Sensor) | Ja¹ |
| Saldierter Netz-Sensor | **Alternative** zu Bezug+Einspeisung: ein Sensor mit vorzeichenbehafteter Netzleistung (positiv = Bezug, negativ = Einspeisung) | Ja¹ |
| Solar-Forecast-Sensor | Einzelner Solarsensor (Forecast.Solar oder Solcast) | Nein |
| Weitere Solar-Sensoren | Mehrfachauswahl für zusätzliche Solaranlagen | Nein |
| Solar-Leistung Sensor | Aktuelle PV-Produktion in Watt (für exakte Verbrauchsberechnung) | Nein |
| Solar-Energie heute Sensor | Tägliche PV-Produktion in kWh (für Prognose-Kalibrierung) | Nein |
| Außentemperatur-Sensor | Verbessert Verbrauchsprognose (Heizung/Kühlung) | Nein |
| EPEX Predictor aktivieren | Erweitert Preisprognose über Tibber-Fenster hinaus mit EPEX-Spotmarkt-Vorhersagen | Nein |
| EPEX Predictor Region | Gebotszone (DE, AT, BE, NL, SE1-4, DK1-2) | DE |

> ¹ **Netz-Messung:** Entweder getrennte Sensoren für Bezug **und** Einspeisung, **oder** ein einzelner saldierter Netz-Sensor. Ist der saldierte Sensor gesetzt, hat er Vorrang; liefert er gerade keinen Wert (unknown/unavailable), werden die Einzel-Sensoren als Fallback genutzt. Die eigene Entität „Battery Storage Manager Netzleistung“ darf **nicht** als Quelle gewählt werden (Zirkelbezug) — sie wird ignoriert und im Auswahlfeld ausgeblendet. Optionale Felder lassen sich in der Konfiguration leeren (v2.53.1). Vorzeichenkonvention des saldierten Sensors: **positiv = Bezug aus dem Netz, negativ = Einspeisung**. Mindestens eine der drei Quellen muss konfiguriert sein.

### Schritt 2: Geräte

Bei der Konfiguration wird zunächst der **Ladegerät-Typ** gewählt:

- `switch` — mehrere statische On/Off-Ladegeräte (klassisch). Solarüberschuss wird in groben Stufen verteilt; ein dimmbarer Wechselrichter (WR) kompensiert kleine Defizite per PID.
- `dimmer` — ein dimmbares Ladegerät (kontinuierlich 0..N Watt). Solarüberschuss wird exakt absorbiert, kein Charger-Toggling, keine WR-Round-Trip-Verluste.

**Switch-Modus:**

| Parameter | Beschreibung | Standard |
|-----------|-------------|----------|
| Ladegeräte Schalter | Multi-Select aller Ladegerät-Switches | – |
| Standard-Leistung pro Ladegerät | Nennleistung in Watt (gilt für alle neuen Ladegeräte) | 800 W |
| Leistungssensoren | Optionale Power-Sensoren je Ladegerät (gleiche Reihenfolge) | – |

**Dimmer-Modus:**

| Parameter | Beschreibung | Standard |
|-----------|-------------|----------|
| Sollwert-Entity | Number/Input-Number für die Sollleistung (Pflicht) | – |
| Optionaler Enable-Switch | Switch zum Ein-/Ausschalten zusätzlich zum Sollwert. Bleibt im Leerlauf und nach Zwangsladen an (Sollwert 0 W). Aus geht er beim Ausschalten von Automatik-Modus, Solarladen oder Zwangsentladen, über den Stopp-Service sowie als Notabschaltung, wenn der Lader trotz Sollwert 0 W 90 s lang mindestens 50 W zieht (im Automatikbetrieb, beim Zwangsentladen und direkt nach Zwangsladen, braucht Ist-Leistungssensor) | – |
| Maximalleistung | Obergrenze in Watt | 1000 W |
| Minimalleistung | Untergrenze; darunter wird auf 0 gesetzt | 0 W |
| AC-Eingangsleistung Sensor | Optionaler Sensor mit gemessener AC-Leistung (Eingang, **nicht** DC-Ausgang). Wird für Effizienz-Tracking verwendet. | – |

**Wechselrichter (beide Modi, für Discharge):**

| Parameter | Beschreibung | Standard |
|-----------|-------------|----------|
| Einspeise-Wechselrichter Switch | Schalter für Feed-Inverter (optional) | – |
| Einspeise-Wechselrichter Power-Entity | Number/Input-Number-Entity für Leistungsregelung (optional) | – |
| Einspeise-Wechselrichter Leistung | Maximale Nennleistung in Watt | 800 W |
| Einspeise-Wechselrichter Ist-Leistung | Sensor mit aktueller Wechselrichter-Ausgangsleistung (optional) | – |
| PV-Schalter | Multi-Select Switch-Entitäten der PV-Anlage(n) (optional). Werden bei negativem Strompreis automatisch ausgeschaltet und sobald der Preis wieder ≥ 0 ct/kWh ist wieder eingeschaltet. | – |

> **Hinweis:** Im Switch-Modus können beliebig viele Ladegeräte hinzugefügt werden; im Dimmer-Modus genau eines. Im **Hybrid-Modus** wird der Dimmer für stufenlose Solar-Absorption genutzt und zusätzlich konfigurierte Switch-Lader **ausschließlich** beim Netz-Laden (Plan-Charge / `force_charge`) parallel zugeschaltet — bei Solar und Discharge bleiben sie aus. Der Wechselrichter wird im Dimmer-Modus nur für das Entladen genutzt (PID-Zero-Feed); Solarabsorption läuft direkt über den Dimmer.

### Schritt 3: Batterie

| Parameter | Beschreibung | Standard |
|-----------|-------------|----------|
| SOC-Sensor | Ladezustand der Batterie (%) | – |
| Kapazität | Batteriekapazität in kWh | 5.0 kWh |
| Min SOC | Minimaler Ladezustand | 10% |
| Max SOC | Maximaler Ladezustand | 95% |
| Preisschwelle niedrig | Laden unter diesem Preis (Fallback ohne Prognose) | 15 ct/kWh |
| Preisschwelle hoch | Entladen über diesem Preis (Fallback ohne Prognose) | 30 ct/kWh |
| Hausverbrauch | Durchschnittlicher Verbrauch in Watt (Startwert, wird durch Lernfunktion ersetzt) | 500 W |
| Zykluskosten | Degradationskosten pro Lade-/Entladezyklus in ct/kWh | 10 ct/kWh |
| Roundtrip-Effizienz | Gesamteffizienz eines Lade-/Entladezyklus in Prozent | 90% |
| Batterie-Spannungs-Sensor | Victron Smartshunt Spannung (optional) | – |
| Batterie-Strom-Sensor | Victron Smartshunt Strom (optional) | – |

### Nachträgliche Anpassung

Alle Einstellungen können jederzeit nachträglich geändert werden:

**Einstellungen** > **Geräte & Dienste** > **Battery Storage Manager** > **Konfigurieren**

Änderungen werden **sofort übernommen**, kein Neustart nötig.

### Migration

Bestehende Installationen mit der alten Konfiguration (Ladegerät 1/2) werden beim Update **automatisch migriert**. Die Config-Entry-Version wird von 1 auf 2 angehoben.

## Mehrere Solaranlagen

Die Integration unterstützt beliebig viele Solarprognose-Sensoren. Alle Prognosen werden **pro Stunde aufsummiert** und bei 15-Min-Slots gleichmäßig aufgeteilt.

| Anbieter | Format | Erkannt über |
|----------|--------|-------------|
| Forecast.Solar | `watt_hours_period` Attribut | `{datetime: Wh}` Dict |
| Forecast.Solar (kumulativ) | `watt_hours` Attribut | Kumulatives `{datetime: Wh}` Dict |
| Forecast.Solar (Energy Platform) | `runtime_data.wh_period` | Config Entry Runtime Data |
| Solcast | `forecast` Attribut | `[{period_start, pv_estimate}]` Liste |

## Entitäten

### Sensoren

| Sensor | Beschreibung |
|--------|-------------|
| Betriebsmodus | Aktueller Modus (Laden Netz / Laden Solar / Entladen / Leerlauf) mit erweiterten Statusattributen |
| Strategie | Aktive Strategie (Preisoptimiert / Eigenverbrauch / Manuell) |
| Aktueller Strompreis | Strompreis in EUR/kWh mit günstigen/teuren Stunden als Attribute |
| Speicher Ladestand | Ladezustand in Prozent mit dynamischem Batterie-Icon |
| Netzleistung | Aktueller Netzbezug/-einspeisung in Watt mit Richtungsanzeige |
| Ladegerät N Status | Switch-Modus: Aktiv/Inaktiv pro Charger. Dimmer-Modus: aktueller Sollwert in W (target_power, actual_power, min/max als Attribute). Dynamisch erzeugt. |
| Wechselrichter Status | Aktiv / Inaktiv |
| Wechselrichter Leistung | Aktuelle Ist-Leistung des Einspeise-Wechselrichters in Watt |
| Wechselrichter Soll-Leistung | Vom Plugin gesetzter Zielwert für den Wechselrichter in Watt |
| Nächstes günstiges Fenster | Zeitpunkt der nächsten günstigen Preisperiode |
| Nächstes teures Fenster | Zeitpunkt der nächsten teuren Preisperiode |
| Speicherplan | Tagesplan-Zusammenfassung mit vollständigem Plan als Attribut; ohne Lade-/Entlade-Slots mit Begründung (z. B. „Kein lohnender Slot (Preise 27,7–35,6 ct, Wirkungsgrad 84 %)") |
| Geplante Aktion | Aktuelle Aktion dieses Zeitslots (Laden/Entladen/Solar/Halten/Inaktiv) |
| Erwartete Solarproduktion | Verbleibende erwartete Solarproduktion heute in kWh |
| Verbrauchsprognose | Vorhergesagter Hausverbrauch der aktuellen Stunde (W), 24h-Forecast als Attribut |
| Preisprognose | Nächste 12h Strompreise als CSV + Attribute (min/max/avg, slot_minutes, actions_csv mit D/C/H/I pro Stunde) |
| Solar Korrekturfaktor | Kalibrierungsfaktor für Solarprognosen (1.0 = exakt, <1 = Forecast überschätzt, >1 = unterschätzt) mit Intraday-Faktor als Attribut |
| Optimierungs-Log | Letzte Optimierungsentscheidung als State, vollständiges Log (max 50 Einträge) als Attribut |
| Aktionshistorie | Tatsächlich ausgeführte Aktionen (48h, 10-Min-Intervalle, persistent) |
| Gemessene Effizienz | Roundtrip-Effizienz aus Smartshunt V×I vs. Charger/Inverter-Leistung (Lade-/Entlade-/Roundtrip als Attribute) |
| Speicher Durchschnittspreis | Volumengewichteter Durchschnittspreis (ct/kWh) der aktuell im Speicher liegenden Energie. Solar = 0 ct, Netzladen = aktueller Tibber-Preis. Persistent über Restart. Attribute: stored_kwh, stored_cost_eur |
| Solar-Curtailment 24h (Diagnose) | Stunden in den letzten 24h mit SOC≥99% und Solar≥200 W (verschenkter Solarstrom). Attribute: lost_kwh_24h, avg_hours_per_day_7d (HA-Statistics, 7-Tage-Schnitt), avg_hours_per_day_7d_available (false wenn Entities keine Long-Term-Statistics führen), headroom_floor_base/effective, pre_solar_forced_slots |

### Schalter

| Schalter | Beschreibung |
|----------|-------------|
| Automatik-Modus | Umschalten zwischen Automatik und Manuell |
| Zwangsladen | Manuelles Laden erzwingen |
| Zwangsentladen | Manuelles Entladen erzwingen |
| Netzladen erlauben | Laden aus dem Stromnetz erlauben/verbieten |
| Entladen erlauben | Batterieentladung erlauben/verbieten |
| Solarladen erlauben | Solar-Überschuss-Absorption (Master-Schalter, OFF = Zero-Export, alles wird eingespeist) |
| Solarprognose nutzen | Solarbasierte Planung ein-/ausschalten |
| PV-Abschaltung bei Negativpreis | Auto-Off der PV-Schalter bei `< 0 ct/kWh` ein-/ausschalten (Default: an). OFF schaltet pausierte PV einmalig wieder ein. |
| Solaranlagen aus (manuell) | Manueller Override: alle konfigurierten PV-Switches dauerhaft aus, unabhängig vom Preis. Speicherplan rechnet während Override mit Solar=0. Hinweis: Der Sammelschalter im Kopf einer Entities-Karte schaltet diesen Override mit ein, deshalb dort `show_header_toggle: false` setzen. |

### Zahlenwerte (Slider)

| Slider | Bereich | Schrittweite |
|--------|---------|-------------|
| Min SOC | 0–50% | 5% |
| Max SOC | 50–100% | 5% |
| Preisschwelle niedrig | 0–50 ct/kWh | 1 ct |
| Preisschwelle hoch | 0–100 ct/kWh | 1 ct |
| Wechselrichter Settle-Zeit | 0–60 s | 1 s |
| Batterie-Zykluskosten | 0–30 ct/kWh | 0,5 ct |
| Solar-Headroom-Floor | 0,0–1,0 | 0,05 |

> **Solar-Headroom-Floor:** Mindestanteil der prognostizierten Solar-Tagessumme, der als Akku-Reserve eingeplant wird. 0 = nur reiner Forecast-Surplus, 1 = volle Solar-Erwartung als Reserve. Höher schützt vor Solar-Export bei Hausverbrauchs-Überschätzung, niedriger erlaubt aggressiveres Netz-Laden. Seit v2.49.0 wird der Wert zur Laufzeit nach SOC und Curtailment-Tracker zusätzlich nach unten korrigiert (nie nach oben — der Nutzer-Wert ist Obergrenze).

### Auswahl

| Auswahl | Optionen | Wirkung |
|---------|----------|---------|
| Ladeziel | Automatik, 30–100 % (10er-Schritte) | „Automatik“ folgt dem Plan. Ein Prozentwert legt fest, bis zu welchem Ladestand beim nächsten Mal aus dem Netz geladen wird, auch wenn der Plan mehr oder weniger vorsieht |

> **Ladeziel:** Geladen wird in den günstigsten Zeiten vor der nächsten Entladung. Reicht die Zeit nicht, wird so viel wie möglich geladen. Sobald diese Entladung beginnt, wirkt das Ziel nur noch als Obergrenze. Fehlen noch die Preise für den nächsten Tag, wartet das Plugin darauf. Nach 24 Stunden gilt wieder „Automatik“. „Max SOC“ und „Netzladen erlauben“ haben Vorrang, Solarüberschuss wird weiter bis 100 % geladen.

## Eingebaute Dashboard-Cards

Die Integration liefert zwei Custom Lovelace Cards mit, die **automatisch geladen** werden. Die Cards erscheinen im Card-Picker und unterstützen den visuellen Editor.

### Battery Plan Card

Visualisiert den Speicherplan als farbcodiertes Balkendiagramm mit 15-Minuten-Auflösung:

```yaml
type: custom:battery-plan-card
entity: sensor.battery_storage_manager_speicherplan
title: Speicherplan
show_legend: true    # optional, Standard: true
show_solar: true     # optional, Standard: true
price_entity: sensor.battery_storage_manager_preisprognose  # optional, für EPEX-Markierung
```

**Funktionen:**
- Farbige Balken pro Zeitslot (Grün = Laden, Orange = Entladen, Blau = Halten, Grau = Idle)
- Preisachse links in ct/kWh
- Solarproduktion als goldene SVG-Linie (responsive, skaliert korrekt bei jeder Breite)
- Aktueller Zeitslot hervorgehoben mit blauem Jetzt-Marker
- Legende mit Dauer pro Aktionstyp (z.B. "Laden (2h15)")
- Aufklappbare Detailtabelle mit Preis, Solar, erwartetem SOC, Aktion und Begründung
- EPEX-Prognose-Slots optional einblendbar (Button "Prognose anzeigen", gestreiftes Muster)

### Battery Status Card

Kompakte Statusübersicht mit SOC-Ring und Live-Daten:

```yaml
type: custom:battery-status-card
entity: sensor.battery_storage_manager_betriebsmodus
title: Batteriespeicher
```

**Funktionen:**
- SOC als animierter Ringindikator (Grün > 60%, Orange > 30%, Rot darunter)
- Aktueller Strompreis in ct/kWh
- Betriebsmodus mit farbigem Icon
- Netzbezug/-einspeisung mit Richtung und Wattzahl
- Wechselrichter-Leistung (wenn aktiv)
- Strategie-Badge
- Integrierte Toggle-Switches

## Services

| Service | Beschreibung |
|---------|-------------|
| `battery_storage_manager.set_strategy` | Strategie wechseln (`price_optimized` / `self_consumption` / `manual`) |
| `battery_storage_manager.force_charge` | Laden erzwingen (wechselt zu Manuell) |
| `battery_storage_manager.force_discharge` | Entladen erzwingen (wechselt zu Manuell) |
| `battery_storage_manager.stop` | Alle Lade-/Entladevorgänge stoppen |

## Funktionsweise

### Planungszyklus (alle 15 Sekunden)

1. **Sensoren lesen** – SOC, Netzleistung, Strompreis, Switch-Zustände
2. **Geräte synchronisieren** – Interne Flags mit echten Switch-Zuständen abgleichen
3. **Verbrauch erfassen** – Aktuellen Hausverbrauch für rollende Statistik aufzeichnen
4. **Preise laden** – 15-Min-Preise via `tibber.get_prices` Action (oder Fallback auf Attribute)
5. **Solarprognose lesen** – Alle konfigurierten Solar-Sensoren aufsummieren
6. **Intraday Solar-Korrektur** – Restprognose anhand bisheriger Ist/Forecast-Ratio anpassen (Kalman-Filter)
7. **Batterieplan erstellen (DP):**
   - Ladekosten pro Slot (voller Netzpreis — Solar-Surplus wird opportunistisch in hold/idle geladen)
   - Dynamic Programming über alle Tibber-Slots: SOC diskretisiert in 0,5%-Stufen (~150 Levels)
   - 3 Szenarien (erwartet/optimistisch/pessimistisch) mit asymmetrischem Vote
   - Zykluskosten (½ auf Laden, ½ auf Entladen) und Roundtrip-Effizienz
   - Terminal-Value am Planende (Basis + EPEX) mit Unsicherheitsabschlag
   - 6-Pass Smoothing (Enclave → Alternation → Swap → Merge → Late-Shift → Profitables Backward-Fill)
   - Optimaler SOC-Pfad mit maximalem Profit extrahiert
8. **Aktion ausführen** – Ladegeräte/Wechselrichter entsprechend schalten

### Dynamic Programming Optimierung

> Mit aktivem EPEX Predictor oder gesetztem Ladeziel plant die [Vorausschau](#epex-predictor-optional) nach demselben Prinzip, aber ohne die Szenarien und Smoothing-Schritte unten.

Statt einfachem greedy Pairing nutzt der Algorithmus **Dynamic Programming** (Bellman-Rückwärtsinduktion) über diskretisierte SOC-Stufen (0,5%-Schritte):

```
dp[t][soc] = maximaler Profit erreichbar ab Zeitpunkt t mit Ladezustand soc
```

Für jeden Slot werden drei Optionen bewertet:
- **Idle**: Nichts tun (kein Gewinn/Verlust)
- **Laden** (≥ bei Gleichstand): Strom kaufen (Kosten = voller Netzpreis × kWh + ½ Zykluskosten). Solar-Überschuss wird separat in hold/idle durch opportunistisches Laden eingefangen — kostenlos und ohne Prognoserisiko
- **Entladen** (> strikt): Strom zurückspeisen (Erlös = Preis × kWh × Effizienz − ½ Zykluskosten). Seit v2.50.0 entscheidet der Solver anhand der **Netto-Energie-Abgabe** (delta − gleichzeitig absorbierter Solar) statt nach SOC-Indexsenkung — verhindert, dass profitable Discharges in Solar-Slots fälschlich verworfen werden

**Szenario-DP:** Das DP wird 3× ausgeführt (Solar ×0.6/×1.0/×1.2, Verbrauch ×1.2/×1.0/×0.8). Seit v2.49.0 symmetrischer Vote: Expected-Szenario bestimmt sowohl **Laden** als auch **Entladen**. Discharge wird nur dann nicht ausgeführt, wenn das pessimistische Szenario aktiv `charge` will (echtes Veto). Vorher: Discharge brauchte 2/3-Mehrheit, was vor allem an Sonnentagen Vor-Solar-Entladungen blockiert hat.

**Terminal-Value:** Am Planende hat gespeicherte Energie einen Wert:
```
Basis-TV = Median(Tibber-Preise) × Effizienz × 0.7 − ½ Zykluskosten
EPEX-TV  = Median(EPEX-Prognose) × Effizienz × 0.7 − ½ Zykluskosten
TV = max(Basis, EPEX)  →  DP bevorzugt hohen End-SOC wenn morgen teuer
```

**Post-Smoothing Passes:**
- **SOC-Cleanup:** Infeasible Discharge-Slots (SOC ≤ min_soc) werden zu idle konvertiert
- **Final Pass 3:** Re-run nach SOC-Cleanup, verschiebt günstige Entladungen in teure freigewordene Slots
- **SOC-aware Reorder:** Benachbarte Discharge→Idle-Paare werden getauscht wenn der Idle-Slot teurer ist und SOC > min_soc
- **Charge Gap Fill:** Idle-Lücken innerhalb von Lade-Blöcken werden geschlossen wenn Preis ≤ Nachbar-Preis
- **Pre-Solar-Discharge (v2.49.0):** Nach dem gesamten Smoothing wird die SOC-Projektion gegen die physische Obergrenze (100 %) geprüft (v2.54.1, vorher `max_soc`). Würde der Akku vor Sonnenende voll laufen und danach noch Solar-Surplus kommen, werden die teuersten `idle`/`hold`-Slots vor dem Overflow zu Discharge promoted (nur Slots ohne eigenes Solar). Verhindert verschenkten Solar-Strom auch wenn DP konservativ plant
- **Post-Force Enclave-Cleanup (v2.50.1):** Da der Pre-Solar-Pass nach dem regulären Pass 1 läuft, könnte der DP-Solver bei flacher Preiskurve einen einzelnen Discharge-Slot zwischen lauter Hold/Idle erzeugen (Diskretisierungs-Artefakt). Dieser Cleanup-Pass demotet solche isolierten Discharge-Slots wieder zu Idle — ohne die vom Pre-Solar-Pass absichtlich erzeugten Single-Slot-Promotions zu zerstören (diese werden als „Platz für Solar schaffen" markiert und sind vor dem Cleanup geschützt)
- **Roundtrip-Verlust-Cleanup (v2.52.0):** Demotet jeden Discharge-Slot vor einem späteren Charge-Slot, dessen Roundtrip gegen den günstigsten späteren Ladepreis nicht profitabel ist (`Preis × η − günstigster späterer Ladepreis − Zykluskosten ≤ 0`). Entfernt die _sell-high/buy-low_-Intraday-Zyklen, die bei kleinem Discharge-Cap entstehen. `force_pre_solar`-Slots sind geschützt
- **Reason-Markierung „Platz für Solar schaffen" (v2.52.0):** Ein Pre-Solar-Discharge erhält dieses Label nur noch, wenn der **kumulierte** spätere Solar-Surplus relevant ist (≥ 0,1 kWh) — nicht mehr bei jedem Discharge vor trivialem Surplus (z. B. 0,07 kWh an bewölkten Tagen). Erzwungene `force_pre_solar`-Slots bleiben immer markiert

Zusätzlich wird bei idle/hold zur Laufzeit **Grid-Export automatisch durch Charger-Zuschalten absorbiert**.

**Vorteile gegenüber greedy:**
- Findet das **globale Optimum** über alle Zeitslots
- Berücksichtigt **SOC-Limits** in der Bewertung (statt nachträglicher Korrektur)
- Integriert **Effizienz und Zykluskosten** direkt in die Bewertung
- Optimiert automatisch über **48h+** wenn morgen-Preise verfügbar sind
- EPEX-Vorausschau erweitert den Horizont, ohne Aktionen für unsichere Zeiträume zu erzeugen
- Bei 96 Slots (24h × 15min) × 150 SOC-Stufen × 3 Szenarien ≈ ~45.000 Zustände (< 15ms Rechenzeit)

### EPEX Predictor (optional)

Wenn aktiviert, plant der Optimierer über den letzten Tibber-Preis hinaus. Lade- und Entlade-Aktionen entstehen weiterhin **nur** für Zeiträume mit festen Preisen:

- **Datenquelle:** [EpexPredictor](https://github.com/b3nn0/EpexPredictor) – statistisches Modell basierend auf Wetter- und Lastdaten
- **Lineare Regression:** Berechnet `Tibber ≈ a + b × EPEX` aus bereits veröffentlichten Börsenpreisen (Fixkosten + MwSt)
- **Vorausschau:** Die 48 Stunden nach dem letzten Tibber-Preis werden stundenweise mitgerechnet, inklusive Verbrauchs- und Solarprognose
  - Teure Folgetage → es wird mehr geladen und Energie aufgehoben
  - Günstige Folgenacht → es wird nicht auf Vorrat geladen
- **Sicherheitsabschlag:** Prognosepreise gehen mit 3 ct/kWh weniger ein, weil vorhergesagte Preisspitzen oft niedriger ausfallen
- **Kein pauschales Auffüllen:** Szenario-DP und Post-Smoothing (siehe oben) werden nur noch ohne Prognose verwendet. Das gilt auch für Pre-Solar-Discharge, denn überlaufende Solarenergie bewertet die Vorausschau selbst
- **Visualisierung:** EPEX-Preise optional in der Plan-Card einblendbar (Button "Prognose anzeigen")
- **Caching:** Alle 2 Stunden aktualisiert
- **Regionen:** DE (Standard), AT, BE, NL, SE1-4, DK1-2

### Solar-Laden (AC-gekoppelt)

Das System ist auf AC-gekoppelte Speicher ausgelegt: Solarüberschuss fließt durchs Hausnetz und braucht die Ladegeräte, um in die Batterie zu kommen.

#### Switch-Modus (mehrere statische Ladegeräte)

Greedy-Auswahl pro Slot, Schwellen pro Charger:

| Bedingung | Aktion |
|---|---|
| Export ≥ 80% Charger-Power | Charger direkt einschalten |
| Export ≥ Net-Gain-Schwelle (~13%) UND WR kann Defizit decken | Charger mit WR-Hilfe einschalten (Round-Trip mit Netto-Gewinn) |
| WR-Sollwert > letzter Charger + 50W | Letzten Charger aus (Round-Trip-Verlust) |
| Grid-Import > 100W UND WR-Ist > 50W | Letzten Charger aus (WR pumpt Batterie ins Netz) |
| Grid-Import > WR-Max + 200W | Letzten Charger aus (PID gesättigt) |

Solar in Stufen → PID-WR füllt Lücke zwischen den Stufen, Hysterese verhindert Charger-Toggling.

#### Dimmer-Modus (ein dimmbares Ladegerät)

Single Continuous Load — Dimmer absorbiert exakt den Überschuss:

| Bedingung | Aktion |
|---|---|
| Solar > Haus-Verbrauch | Dimmer regelt mit Hysterese (−40…+15 W ohne Änderung, Ziel −10 W): hoch erst nach 10 s Settle (Gain 0.5, max +150 W/Schritt), runter schon nach ⅓ Settle (Gain 0.8, bis −400 W/Schritt) — kein Überschwingen durch Zähler-Delay (v2.54.0) |
| Plan = Charge | Dimmer auf Maximalleistung |
| Plan = Discharge, WR aktiv | Dimmer auf 0, WR liefert via PID |
| Plan = Discharge, WR auf 0 trotz Export | Dimmer absorbiert Rest (kein Export-Verlust) |
| Plan = Discharge, Export bei WR > 50 W | nur WR regelt runter (Überschwingen/Lastabfall), Dimmer bleibt aus — kein Aufschaukeln (v2.53.2) |

WR ist im Solar-Charging-Modus **garantiert aus** — Dimmer regelt direkt, kein Round-Trip. Optionaler Enable-Switch bleibt eingeschaltet und Sollwert geht auf 0 (kein ständiges Toggling).

**Opportunistisches Solar-Laden:** Auch bei Plan-Aktionen "Halten" und "Idle" wird Solarüberschuss automatisch mitgenommen. Kostenlose Solarenergie wird nie verschenkt — der Plan kontrolliert nur Netz-Laden und Entlade-Zeitpunkte.

**Solar über max_soc:** Auch wenn der SOC das konfigurierte Maximum erreicht hat, wird Solarüberschuss weiterhin geladen (kostenlose Energie). SOC-Limit gilt nur für Netzladen (DP-Plan via grid_max_soc). WR-Hilfe ist auch oberhalb max_soc erlaubt — Round-Trip ist netto positiv solange Solar ausreicht. **Seit v2.54.1** bildet auch der Speicherplan das ab: Optimizer und Plan-SOC rechnen Solarüberschuss bis 100 % ein, nur Netzladen bleibt auf `max_soc` begrenzt. Vorher klebte der Plan am `max_soc` fest und ein realer SOC darüber wurde auf `max_soc` abgeschnitten.

| SOC | Solar (direkt) | Solar + WR-Defizit | Netz-Laden |
|---|---|---|---|
| < max_soc | ✅ | ✅ | ✅ |
| ≥ max_soc | ✅ | ✅ | ❌ |

**Master-Schalter:** `Solarladen erlauben` deaktiviert die gesamte Solar-Absorption. Im Off-Zustand wird Überschuss komplett ins Netz exportiert (z.B. negative Strompreise).

**Betriebsmodus:** Der Sensor zeigt `solar_charging` (gold) wenn von Solar geladen wird, `charging` (grün) bei Netz-Laden — so ist im Dashboard sofort erkennbar, woher die Energie kommt.

### PID-geregelte Nulleinspeisung

Statt einfacher additiver Anpassung nutzt der Wechselrichter einen PID-Regler (nur im Switch-Modus + Discharge):
- **P** (proportional, Kp=0.6): Sofortige Reaktion auf Abweichung
- **I** (integral, Ki=0.15): Gleicht dauerhafte Offsets aus
- **D** (derivative, Kd=0.1): Dämpft schnelle Schwankungen
- **Anti-Windup**: Begrenzt den Integralterm
- **Asymmetrische Regelung**: Export sofort korrigieren, 0-50W Import tolerieren
- **Setpoint**: 25W Netzbezug (Mitte der 0-50W Toleranzzone)
- **min_target = 0**: Kein Mindest-Export erzwungen (Einspeisung ohne Vergütung wäre Verlust). Bei vollem Solar geht WR auf 0.
- **Target-Self-Correct (v2.50.2)**: Übernimmt der WR den Setpoint nicht (z. B. Soyosource ignoriert temporär), bleibt das interne Target hoch und der PID startet jede Reduktion vom Max-Wert — wirkt wie „hängengeblieben". Liegt die gemessene Ist-Leistung nach Ablauf der Settle-Zeit deutlich (>150 W) unter dem Target, wird das Target auf Ist + 50 W geklemmt und das PID-Integral zurückgesetzt. Setzt einen konfigurierten Ist-Leistungs-Sensor voraus.
- **Staleness-Watchdog (v2.52.0)**: Der Self-Correct (und die Charger-Abschalt-Heuristik) vertrauen dem Ist-Leistungs-Sensor nur, wenn er frisch ist (`last_changed` ≤ 120 s) — ein eingefrorener/alter Low-Wert kann das Target nicht mehr fälschlich kappen und einen nötigen Discharge drosseln.

Im **Dimmer-Modus** kommt kein PID zum Einsatz — der Dimmer ist eine kontinuierliche Last und wird einstufig mit Hysterese-Band und asymmetrischer Settle-Zeit geregelt. Er nutzt den **ungeglätteten** Netzwert, da die EMA (für den WR ausgelegt) Bezug nur träge durchreicht und so Überschwingen begünstigt.

### Lernende Verbrauchsprognose

Der konfigurierte Hausverbrauch (z.B. 500W) dient nur als Startwert. Die Integration lernt den tatsächlichen Verbrauch:

- **Erfassung** alle 30 Sekunden, Durchschnitt beim Stundenwechsel gespeichert
- **14-Tage rollender Durchschnitt** pro Tagesstunde (0-23)
- **Wochentag/Wochenende getrennt** – Mo-Fr und Sa-So haben eigene Profile
- **48h-fähig** – Morgen-Slots nutzen das passende Profil (z.B. Samstag-Daten für Samstag-Plan)
- **Persistent** (überlebt Neustarts, automatische Migration von v1-Format)
- **Charger/Inverter herausgerechnet** → reiner Hausverbrauch
- Beispiel: Wochentags 200W nachts, 400W morgens, 800W abends; Wochenende gleichmäßiger

### Solar-Prognose-Kalibrierung

Wenn der "Solar-Energie heute" Sensor konfiguriert ist, lernt die Integration auf zwei Ebenen:

**Tägliche Kalibrierung (um 20:00):**
- Vergleich Ist-Produktion vs. Forecast → Ratio (z.B. 8kWh / 10kWh = 0.8)
- 14-Tage rollender Durchschnitt der Ratios = Korrekturfaktor
- Vergleich erfolgt mit dem **Roh-Forecast** (Kalibrierungs- und Intraday-Faktor werden herausgerechnet um Zirkelschlüsse zu vermeiden)
- Bereich: 0.3–3.0, persistent gespeichert

**Intraday-Korrektur (ab 08:00, laufend):**
- Vergleicht die bisherige Ist-Produktion mit dem bisherigen Forecast
- Wenn um 11:00 erst 30% statt 50% des Forecasts produziert → Restprognose × 0.6
- Reagiert sofort auf Wetterumschwünge (z.B. plötzliche Bewölkung)
- Sensor-Attribut `intraday_factor` zeigt den aktuellen Tagesfaktor

Beispiel: Forecast sagt 10 kWh, um 12:00 erst 2 kWh statt 4 kWh → Restprognose wird halbiert → Nachmittags-Planung realistischer.

### Strategien

| Strategie | Verhalten |
|-----------|-----------|
| **Preisoptimiert** | Folgt dem Arbitrage-optimierten Speicherplan |
| **Eigenverbrauch** | Entlädt bei Netzbezug, lädt bei Überschuss – unabhängig vom Preis |
| **Manuell** | Keine automatische Steuerung, nur manuelle Aktionen über Schalter/Services |

### Runtime-Toggles

| Toggle | Wenn AUS |
|--------|----------|
| Netzladen erlauben | Plan-Aktionen "charge" werden übersprungen (idle stattdessen) |
| Entladen erlauben | Plan-Aktionen "discharge" werden übersprungen |
| Solarladen erlauben | Keine Solar-Absorption — Überschuss wird vollständig exportiert (Master-Schalter, Zero-Export-Toggle) |
| Solarprognose nutzen | Solarprognosen werden nicht gelesen, Plan basiert nur auf Preisen |

## ePaper Dashboard (optional)

Im Ordner `esphome/` liegt eine fertige ESPHome-Konfiguration für ePaper-Displays. Unterstützte Boards:

| Board | Datei |
|---|---|
| Seeed XIAO ESP32-C3 | `boards/xiao_c3.yaml` |
| TRMNL 7.5" OG DIY Kit (ESP32-S3) | `boards/trmnl_diy_s3.yaml` (inkl. Batterie-Anzeige) |

Gemeinsames Dashboard-Layout in `dashboard-common.yaml`:
- **Header:** Titel, Uhrzeit, Datum, Geräte-Akku (S3)
- **Row 1:** SOC + Modus, Strompreis, Netzleistung, Verbrauchsprognose, Aktion
- **Row 2:** Planzusammenfassung
- **Row 3:** Solar-Leistung, Außentemperatur, Solar-Prognose, Solar heute, Netzbezug, Tageskosten
- **Chart:** 12h Preisverlauf mit Entlade-Schraffur (Punktmuster) und Lade-Markierung (horizontale Linien)
- Deep-Sleep alle 15 Minuten (Wake um :01, :16, :31, :46)
- Nachtmodus 01:00-06:00
- Deutsches Zahlenformat (Komma statt Punkt)

Neues Display einrichten: `battery-epaper.yaml` kopieren, `device_name` + `board: !include` anpassen, Secrets ergänzen.

## Lizenz

MIT License – siehe [LICENSE](LICENSE) für Details.

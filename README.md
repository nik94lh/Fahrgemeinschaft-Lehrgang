# Lehrgangs- und Fahrgemeinschaftsmanagement

LFM verwaltet Lehrgänge und Buchungen für die Feuerwehren eines Landkreises. Die Anwendung enthält eine Buchungsübersicht, einen Kalender, eine EML-Vorschau und einen optionalen lesenden IMAP-Import. Aus bestätigten Buchungen ermittelt sie Fahrgemeinschaftsvorschläge für gemeinsame Hin- und Rückfahrten. Das Teilnahmeportal nimmt Antworten entgegen und zeigt nach Einwilligung die freigegebenen Kontaktdaten. [Versand einrichten](docs/MAILIMPORT.md#teilnahme-e-mails-per-smtp)

Der BMS-Arbeitsbereich verwendet persönliche Konten. Die Kopfleiste verlinkt direkt auf Übersicht, Buchungen, Kalender, Fahrgemeinschaften, Klärung, Mail-Eingang und Statistik. Weitere Seiten stehen in den Dropdowns **Stammdaten**, **Fahrten**, **E-Mail** und **Verwaltung**. Unter **Verwaltung → Benutzer** legen Administratoren Konten an und vergeben Bereichsrechte. Unter **Mein Konto** kannst du dein Passwort ändern. Impressum und Datenschutzhinweise stehen für Administratoren unter **Verwaltung → Rechtstexte**. [Erstes Administratorkonto einrichten](docs/ARCHITEKTUR.md#persönliche-konten)

## Benutzer und Rechte

Öffne **Verwaltung → Benutzer → Bearbeiten**. Die Vorlage **Betrachter** umfasst Übersicht, Kalender, Fahrgemeinschaften samt Verlauf und Statistik. **Sachbearbeiter** können zusätzlich Buchungen und Klärungsfälle bearbeiten, Fahrgemeinschaften verwalten sowie Personen, Feuerwehren, Mail-Eingang und Vorschau ansehen. Änderungen an einer Vorlage gelten nur für das ausgewählte Konto.

Unter **Zusatzrechte** vergibst du Löschrechte für Buchungen und Fahrgemeinschaften einzeln. Wer eine echte Teilnehmerabfrage startet, braucht auch das Versandrecht. Mit dem Versandrecht allein darf die Person bei einer laufenden Abfrage Mails erneut senden, sofern sie Fahrgemeinschaften bearbeiten darf. Das Versandkonto selbst bleibt Administratoren vorbehalten.

**Administrator** gewährt Vollzugriff erst nach Bestätigung auf der Folgeseite. Beim Entzug gelten die bisherigen Bereichsrechte wieder. Neu angelegte Administratoren haben bis zur Bestätigung keine Bereichsrechte.

## Seiten und Teilnehmeransicht

Im Kopfbereich öffnet **Seiten** das Teilnahmeportal **Mitfahren** und bei der Standarddomain auch die öffentliche Startseite. Veröffentlichte Rechtstexte sind im selben Menü erreichbar. Jede Seite öffnet sich in einem eigenen Tab. Auf kleinen Bildschirmen erkennst du das Menü am Globus.

Unter **Fahrgemeinschaften → Einsicht** wählst du auf einer aktuellen Kachel eine Person aus. Die Ansicht zeigt die Rückmeldung und die Fahrtwoche. Bei gegenseitiger Zustimmung siehst du die Namen und Kontaktwege der anderen Personen. **Nur Admins** sehen dazu die für die ausgewählte Person freigegebenen E-Mail-Adressen, Telefonnummern und Feuerwehrangaben. Um die Gegenrichtung zu prüfen, wähle den anderen Namen aus. Die Einsicht bleibt schreibgeschützt und löst keine Nachricht aus.

Als Admin siehst du unter dem Namen, ob für diese Buchung und Fahrtwoche ein Zugangscode eingelöst wurde. Bei mehreren Codes zählt die letzte erfolgreiche Einlösung. Ein späterer Versand ohne Einlösung ändert den Zeitpunkt nicht. Die Uhrzeit gilt für Deutschland. Auch bei einer offenen Antwort kann bereits ein Code eingelöst sein.

Vor der ersten Einladung steht dort der Stand der Abfrage. Du kannst die Einsicht auch über **Teilnehmeransicht einsehen** in den Details öffnen. Die Rückkehr zur Liste behält deine Filter bei.

Administratoren können die Einsicht direkt nutzen. Andere Konten benötigen für **Fahrgemeinschaften** mindestens **Ansehen** und das Zusatzrecht **Teilnehmeransicht einsehen**. Das Zusatzrecht ist in keiner Benutzer-Vorlage enthalten. Die Einsicht erfolgt im internen HTTPS-Portal und verbraucht keinen Zugangscode.

## Handlungsbedarf

Auf der **Übersicht** erscheinen nur offene Aufgaben, die du mit deinen Rechten einsehen darfst. Die Zähler führen direkt zu Klärungsfällen, ungeprüften Eingängen, Postfach- und Versandproblemen, ausstehenden Antworten oder fehlenden Fahrtergebnissen. **Antworten offen** zählt Personen mit einer versandten Einladung und gültiger Teilnahme. Der Filter zeigt die zugehörigen Fahrgemeinschaften. Eine Fahrt kann mehrere offene Antworten haben.

## Suche und Systemstatus

Mit **Strg + K** oder **⌘ + K** springst du in die Portalsuche. Gib einen Namen, eine E-Mail-Adresse, einen Lehrgang, eine Schule oder eine Nummer ein. `Buchungs-ID 13` und `Fahrt 13` grenzen eine Nummer auf den gewünschten Bereich ein. Die Vorschau zeigt bis zu vier Treffer pro Bereich. Mit den Pfeiltasten wechselst du zwischen den Treffern. Drücke die Eingabetaste im Suchfeld für bis zu 20 Treffer je Bereich. Die Suche verwendet die bestehenden Rechte für Buchungen, Personen, Kalender und Fahrgemeinschaften. Der Suchtext wird per POST übertragen.

Mit dem Zusatzrecht **Systemstatus ansehen** öffnest du über den Statuspunkt die letzte Rückmeldung des Hintergrunddienstes und die BMS-Version. Mit den jeweiligen Rechten siehst du auch den letzten vollständigen Fahrgemeinschaftsabgleich und über HTTPS den letzten erfolgreichen Abruf je eingerichtetem Postfach. Administratoren sehen über HTTPS zusätzlich den Versandmodus und die Anzahl offener, unklarer und fehlgeschlagener Zustellungen. Die Anzeige liest die Konfiguration und den Stand der Warteschlange. Für einen SMTP-Verbindungstest öffnest du das Versandkonto.

BMS lädt den Status in einem sichtbaren Tab jede Minute und beim Öffnen neu. In der skriptfreien E-Mail-Vorschau öffnen sich die Suche und der Systemstatus als eigene Seiten. Fehlende Messwerte bleiben bis zum ersten Lauf offen. Nach drei Abrufintervallen, frühestens nach fünf Minuten, zeigt BMS überfällige Läufe an. Beim Update auf 0.41.0 die Migration `mailimport.0018_worker_status` ausführen und Webanwendung und `mailbox-worker` auf denselben Stand bringen.

## Lokaler Start mit Docker Compose

Voraussetzungen sind Docker und Docker Compose v2. Lege beim ersten Start eine lokale Konfiguration aus der Vorlage an:

```bash
test -e .env || cp .env.example .env
docker compose -f compose.yaml -f compose.dev.yaml up -d --wait db
docker compose -f compose.yaml -f compose.dev.yaml run --no-deps --rm --build web python manage.py migrate
docker compose -f compose.yaml -f compose.dev.yaml up -d --wait web
curl --fail http://127.0.0.1:8000/health/
```

Beim ersten Start legst du ein persönliches Administratorkonto an. Django fragt das Passwort im Terminal ab.

```bash
docker compose -f compose.yaml -f compose.dev.yaml exec web python manage.py createsuperuser
```

Die Weboberfläche erreichst du unter http://127.0.0.1:8000/. Über `/health/` kannst du den Start technisch prüfen. Der Entwicklungsport ist nur lokal gebunden. PostgreSQL bleibt im Docker-Netz des Projekts.

Führe die Tests und die Prüfung auf fehlende Migrationen aus:

```bash
docker compose -f compose.yaml -f compose.dev.yaml exec web python manage.py test
docker compose -f compose.yaml -f compose.dev.yaml exec web python manage.py makemigrations --check --dry-run
```

## Lokale EML-Vorschau

Öffne die EML-Vorschau in der Weboberfläche, wähle eine synthetische oder ausreichend anonymisierte `.eml`-Datei bis 1 MiB und klicke auf **Prüfen**. BMS zeigt erkannte Felder und Hinweise an, ohne die Datei oder Buchungsdaten zu speichern. Wenn du die synthetische Testmail tatsächlich übernehmen möchtest, wähle **Testmail importieren**. BMS speichert dann das Ereignis und verarbeitet eindeutige Buchungen. Prüfe das Ergebnis unter **Buchungen** und **Klärung**. Für einen schnellen Einstieg kannst du unter **E-Mail-Vorschau** eine synthetische Testmail herunterladen. Alternativ liest dieser Befehl die Datei vom lokalen Rechner ein:

```bash
docker compose -f compose.yaml -f compose.dev.yaml exec -T web python manage.py preview_eml - < beispiel.eml
```

In einer Python-Umgebung mit den Projektabhängigkeiten funktioniert auch `python manage.py preview_eml beispiel.eml`. Die Vorschau verarbeitet die übergebenen Bytes lokal. Der automatische IMAP-Abruf bleibt standardmäßig deaktiviert. Die lokale Vorschau braucht keinen Mailzugang.

## Automatischer Postfachimport

Unter **E-Mail → Postfach** lassen sich auf dem geschützten HTTPS-Host bis zu vier IMAP-Eingänge getrennt einrichten und aktivieren. Verwende freigegebene Postfächer mit Kopien der Lehrgangskommunikation. Jeder Eingang hat einen eigenen Abrufstatus. Die Passwörter werden verschlüsselt gespeichert. [Mailimport](docs/MAILIMPORT.md)

Der Postfachdienst verarbeitet standardmäßig bis zu 25 Nachrichten pro aktivem Eingang und wartet danach 120 Sekunden bis zum nächsten Durchlauf. Sichtbare BMS-Ansichten prüfen den Datenbankstand alle 15 Sekunden im Hintergrund. Der Abgleich verwendet die aktuellen Filter und wartet in bearbeiteten Bereichen auf das Ende der Eingabe.

Unter **Mail-Eingang** findest du den letzten Abruf und jede ab diesem Stand erfasste IMAP-Nachricht. Suche nach Teilnehmer, Lehrgang, Referenz oder IMAP-Nummer und öffne **Mail ansehen**. Dort stehen Verarbeitungsergebnis, erkannte Felder, Gründe für eine ausgebliebene Adressübernahme und der Link zur Buchung oder Klärung. Frühere Buchungsereignisse ohne protokollierten Postfachabruf stehen unter **Frühere Importe**.

## Buchungen, Teilnehmer und Klärung

- Eine **Lehrgangsbuchung** ist die Belegung eines Platzes bei einem konkreten Termin. Sie hat einen eigenen Buchungsstatus.
- Ein **Teilnehmerprofil** enthält die Angaben zur Person. Dem Profil können mehrere Buchungen zugeordnet sein.
- Ein **Klärungsfall** ist eine importierte Nachricht, deren Angaben oder Auswirkungen du prüfen musst.

Öffne den Teilnehmernamen in der Buchungsliste, um die Buchungen des Profils zu sehen. Eine mögliche Doppelbuchung liegt vor, wenn Lehrgangsname, Schule, Beginn und Ende übereinstimmen. Eine Überschneidung liegt vor, wenn zwei unterschiedliche Lehrgangstermine gemeinsame Zeit haben. Beide Hinweise dienen der Prüfung und verändern keine Buchungen.

Öffne einen Fall unter **Klärung**, um die erkannten Angaben neben der betroffenen Buchung zu vergleichen. BMS nennt fehlende Felder und, bei einem erkennbaren Konflikt mit einer Buchung, die Felder, die vom aktuellen Stand abweichen. Über **Mail-Eingang ansehen** findest du den Auszug und die Angaben zum Auffinden der Originalnachricht im Importpostfach. **E-Mail zuordnen** verbindet das Ereignis mit der Buchung. Der Buchungsstatus bleibt dabei gleich. **Fall verwerfen** schließt das Ereignis mit dem gewählten Grund ab. Bei einer Ummeldung wechselt **Ummeldung in BMS übernehmen** die Person auf dem ausgewählten Platz und dokumentiert die Änderung in der Buchungshistorie.

**Speichern und nächster Fall** öffnet den nächsten offenen Fall in derselben Liste mit demselben Grundfilter. Am Ende der Liste geht es mit den verbleibenden Fällen am Anfang weiter. **Entscheidung speichern** führt zur Liste zurück. Beide Aktionen erfordern wie bisher eine ausdrückliche Bestätigung und die Bearbeitungsrechte für Klärung und Buchungen.

Über **Für später zurückstellen** verschiebst du einen Fall für alle Bearbeitenden nach **Später**. Die Buchung bleibt von der Vermittlung ausgeschlossen, solange eine relevante Klärung offen ist. Du kannst einen Fall direkt unter **Später** bearbeiten oder zurück in den Eingang legen. Der Fortschritt im gewählten Filter zählt die heute abgeschlossenen Fälle im Team. Die Gesamtzahl umfasst zusätzlich die offenen Fälle in Eingang und Später. Der Tag wechselt um Mitternacht in Berlin.

## Teilnehmerprofile und E-Mail-Adressen

Bei erkannten Genehmigungen und Teilnahmebestätigungen prüft BMS das ursprüngliche An-Feld. Eine Adresse mit passendem Anzeigenamen oder eindeutigem Bezug zum vollständigen Namen kann der Buchung hinzugefügt werden. Hinterlege die auszuschließenden Adressen unter **Postfach → Funktionsadressen**. Wiederkehrende Teilnehmer mit derselben normalisierten Adresse und übereinstimmendem Namen verwenden dasselbe Profil. [Regeln für die Adresszuordnung](docs/MAILIMPORT.md#teilnehmeradresse-aus-dem-ursprünglichen-an-feld)

Unter **Postfach → Einmaliger Adressabgleich** kannst du den Fortschritt sehen oder unter **Adressabgleich starten** einen Auftrag auslösen. Für das bestehende aktive FFP-Importpostfach wird mit 0.7.1 einmalig der angeforderte Auftrag vorgemerkt. BMS prüft bereits importierte Nachrichten bis zum aktuellen Stand des regulären Abrufs. Fehlende Adressen werden nur bei eindeutiger Zuordnung ergänzt. Bestehende Adressen und Buchungen bleiben erhalten.

Fehlt bei einer Buchung die E-Mail-Adresse, wähle unter **Buchungen** den Teilnehmernamen aus. Prüfe die Originalnachricht, ergänze die Adresse unter **Teilnehmer zur Buchung** und wähle **Adresse speichern**. Bereits hinterlegte Adressen bleiben erhalten. Konflikte aus dem Import bleiben unter **Klärung** offen. Das Ergänzen einer Adresse löst keinen Versand aus. [Regeln für die Zuordnung](docs/MAILIMPORT.md#teilnehmeradresse-aus-dem-ursprünglichen-an-feld)

Unter **Personen** kannst du nach Profilen suchen. Das Ansichtsrecht für Personen gibt den Reiter frei. Buchungsdaten und Links erfordern zusätzlich das Ansichtsrecht für Buchungen.

## Termine, Buchungen und mögliche Fahrten

Die **Übersicht** zeigt anstehende Lehrgänge mit Beginn und Ende pro Termin. Unter **Buchungen** stehen die beiden Zeitpunkte in der Spalte **Zeitraum**. Die Anzeige verwendet die Zeitzone `Europe/Berlin`.

Unter **Buchungen** hat jede Lehrgangsteilnahme eine interne Buchungs-ID. Suche nach `Buchungs-ID 13`, um genau diesen Eintrag zu finden. Ein Klick auf die ID zeigt den Lehrgang, die zugeordneten Meldungen und die Statusänderungen dieses Platzes. Das Teilnehmerprofil öffnest du separat. Wer Buchungen bearbeiten darf, kann einen einzelnen Platz aus den Details löschen. Die Bestätigung nennt die betroffene Buchung und verlangt die Eingabe ihrer ID. Gelöscht werden dieser Platz und sein Verlauf. Eindeutig zugeordnete offene Klärungsfälle werden abgeschlossen. Je Platz zeigen drei Kacheln **Angemeldet**, **Genehmigt** und **Storniert**. **Offen** bedeutet, dass für diesen Schritt ein eindeutiger Nachweis fehlt. Die Liste zeigt auch, welche Angaben zur Vollständigkeit der Buchung fehlen.

Wer auch Fahrgemeinschaften ansehen darf, findet unter der **Buchungs-ID** den Vermittlungsstand. Bei mehrwöchigen Präsenzlehrgängen zeigt BMS die Fahrtwochen getrennt. Der Kalender behält den zusammenhängenden Lehrgang. Fehlen Angaben, eine Bestätigung oder eine zweite passende Buchung, zeigt die Ansicht den Grund. **Abgleich ausstehend** heißt, dass die Buchungen bereits zusammenpassen und der nächste Abgleich den Vorschlag noch aktualisieren muss. Der Aufruf der Seite löst weder einen Abgleich noch einen Versand aus.

**Statistik** zeigt Lehrgänge und Fahrgemeinschaften nach Zeitraum und Schulungsort. Lehrgänge zählen nach ihrem Beginn, Fahrgemeinschaften nach dem Tag der Hinfahrt. Eine Fahrt zählt als zustande gekommen, sobald ihre Durchführung bestätigt ist. Im Monatsverlauf führt jeder Monat zu seiner Auswertung. Buchungsstatus, Lehrgangsarten und weitere Kennzahlen stehen in aufklappbaren Bereichen. Mit den jeweiligen Rechten sind dort auch offene Klärungsfälle und Mail-Eingänge sichtbar.

Im **Kalender** kannst du zwischen Tag, Woche, Monat und Jahr wechseln und nach Schule filtern. Die Tagesansicht zeigt die Lehrgänge eines Tags mit Uhrzeiten und Schulgruppen. In der Wochenansicht öffnet ein Klick auf einen Wochentag dessen Tagesansicht. In der Jahresansicht zeigen die Monatskacheln, an wie vielen verschiedenen Tagen mindestens ein Lehrgang zum gewählten Schulfilter stattfindet. Die Kacheln sind bei 0 Tagen neutral, bei 1 Tag blau, bei 2–5 Tagen indigoblau, bei 6–10 Tagen violett, bei 11–20 Tagen dunkelrosa und bei 21–31 Tagen dunkelrot. Die genaue Anzahl steht auf der Kachel. Wähle einen Monat, um den Ersten links in der durchgehenden Tagesreihe zu sehen. Scroll seitlich über Monats- und Jahreswechsel. Unter der Tagesreihe stehen die Lehrgänge nach Schule gruppiert. Farbige Balken zeigen ihre Dauer und bleiben über Wochen- und Monatsgrenzen zusammenhängend. Die Zeitleiste bleibt auch ohne Termine sichtbar. Die genauen Zeiten stehen in der Terminliste und in den Details. Wähle einen Balken, um die zugehörigen Buchungen zu sehen.

Ein **Fahrgemeinschaftsvorschlag** verbindet Hin- und Rückfahrt. BMS sucht unter allen erfassten künftigen Abfahrten nach mindestens zwei unterschiedlichen Teilnehmern mit vollständigen, bestätigten Buchungen vor Ort an derselben Schule. Eine vollständige Buchung hat einen Namen, eine persönliche E-Mail-Adresse, einen Lehrgang, einen Schulungsort und einen Zeitraum. Offene Klärungsfälle und mögliche Doppelbuchungen sperren die betroffenen Plätze. Online-Lehrgänge bleiben in Buchungen und Kalender sichtbar. Hin- und Rückfahrttag müssen für alle Mitfahrenden am selben Schulstandort übereinstimmen. Die Kalendertage richten sich nach `Europe/Berlin`.

BMS behandelt dazwischenliegende vollständige Wochenenden bei Präsenzlehrgängen als unterrichtsfrei. Das gilt auch bei einem kurzen Lehrgang von Freitag bis Montag. Ein typischer Zweiwochenlehrgang ergibt zwei Fahrabschnitte, die jeweils zu einem einwöchigen Lehrgang an derselben Schule passen können. Unbekannte Zwischenzeiten erscheinen als **Uhrzeit abstimmen**. In Buchungen und Kalender bleibt der gesamte Lehrgangszeitraum sichtbar.

Der Hintergrunddienst gleicht die Buchungen standardmäßig alle zwei Minuten ab. Mit **Abgleich starten** kannst du die Prüfung manuell auslösen. Die Übersicht **Fahrgemeinschaften** zeigt bevorstehende Vorschläge mit mindestens zwei passenden Personen. Sinkt die Zahl vor Beginn unter zwei, verschwindet der Vorschlag beim Abgleich. Ist der Abschnitt später wieder passend, erscheint dieselbe Vorschlags-ID. Laufende Vorschläge erscheinen bis zum Ende der hinterlegten Rückfahrtzeit oben und danach unter **Vergangene Fahrgemeinschaften**. Die Auswertung zählt bestätigte Fahrten und Rückmeldungen. Das mögliche Einsparpotenzial basiert auf den Kontaktfreigaben und der Annahme eines Autos je Gruppe. In den Details kannst du einen Vorschlag manuell entfernen und ihn unter **Verlauf → Entfernte** wiederherstellen. Wochenabschnitte erhalten eigene Vorschläge und Bearbeitungsstände. Frühere Vorschläge für einen Gesamtzeitraum behalten ihren gespeicherten Stand.

Unter **Verlauf** stehen vergangene und abgeschlossene Vorschläge. Der Verlauf zählt Personen mit dokumentierter Kontaktfreigabe und ausdrücklich bestätigte Fahrten. Entfernte Vorschläge sind unter **Entfernte** getrennt abrufbar.

Nach der Rückfahrt beantwortest du unter **Vergangene Fahrgemeinschaften** die Frage **Fahrt zustande gekommen?** direkt auf der Kachel mit **Ja** oder **Nein**. Mit **Zurücksetzen** kannst du die Auswahl korrigieren. Beides geht auch in den **Details** unter **Fahrtergebnis**. Als offen zählt eine vergangene Fahrt mit Kontaktfreigabe, solange kein Ergebnis erfasst ist. Ausgefallene Fahrten werden separat gezählt und aus dem geschätzten Einsparpotenzial herausgerechnet. Das Ergebnis lässt den Bearbeitungsstand und die Rückmeldungen unverändert.

Jeder Vorschlag erscheint als Kachel mit Schule, Anzahl der Personen und den Daten für Hin- und Rückfahrt. **Standby** zeigt das Datum, ab dem der Vorschlag **Bereit zur Vermittlung** ist. Wer das Bearbeitungsrecht für **Vermittlung** hat, kann unter **Verwaltung → Vermittlung** den Vorlauf festlegen. BMS zählt standardmäßig 14 Kalendertage ab dem Tag der Hinfahrt zurück. Nach dem Abfragestart zeigen Farbe und Text den Stand der Rückmeldungen. Grün kennzeichnet mindestens zwei gültige Kontaktfreigaben.

Im **Kalender** zeigt ein kleiner grüner Punkt eine gefundene Fahrgemeinschaft, eine gelbe Raute eine laufende Abfrage und ein rotes Zeichen eine erfolglose Vermittlung. Ein erfasstes Fahrtergebnis hat Vorrang. Pro Fahrtwoche erscheint höchstens ein Symbol auf dem Lehrgangsbalken. Ohne Abfrage oder passende Berechtigung bleibt der Balken neutral.

Unter **Fahrgemeinschaften → Details → Aktivitätsverlauf** stehen bis zu 100 aktuelle Ereignisse, die neuesten zuerst. Gleichartige aufeinanderfolgende Ereignisse derselben Minute fasst BMS zusammen. Je nach Berechtigung sind neben Vorschlag und Ergebnis auch Einladungen, Erinnerungen, Antwortwechsel und Kontaktfreigaben sichtbar. Für ältere Fahrten ergänzt BMS keine geschätzten Zeitpunkte.

### Einladungen prüfen

Bei ausgeschalteter **Automatik** öffnet **Abfrage prüfen** auf der Kachel oder in den Details die Versandvorschau. Die erste Liste zeigt neue Einladungen. Die zweite erklärt, wer keine neue Einladung erhält. Für E-Mail-Adressen und nicht zugeordnete Buchungen brauchst du zusätzlich das Leserecht für Buchungen. Erst **Einladungen vormerken** erstellt die Aufträge. Die Vorschau gilt 15 Minuten. Ändert sich die Auswahl, musst du sie erneut prüfen.

Bei Rückstand in einem aktiven Postfach, Abruffehlern oder wartenden Sammelfreigaben pausiert der Postfachdienst automatische Abfragen und hält auch bereits vorgemerkte Einladungen, erneute Einladungen und Erinnerungen zurück. Vor dem Versand müssen der eigene Platz und mindestens ein weiterer passender Platz noch verfügbar sein. Angeforderte Zugangscodes und Hinweise zu Kontaktfreigaben oder Widerrufen laufen unabhängig davon weiter.

### Nach einer Stornierung

Eine Stornierung beendet die bisherige Teilnahme für die betroffene Buchung. BMS sperrt Zugangscodes und Sitzungen und entfernt die bisherigen freigegebenen Kontaktdaten aus der Teilnahme. Nach erneuter Bestätigung derselben Buchung greift der reguläre Abgleich. Bei aktiver Automatik und Versandfreigabe kann BMS die Person neu einladen. Im manuellen Betrieb erscheint **Neue Einladung nach Stornierung** in der Vorschau. Die alte Zusage gilt nicht für die neue Abfrage.

Bei einer weitergeleiteten E-Mail belegt das Eingangsdatum keine neue Buchungsbestätigung. Prüfe bei einem Klärungsfall die Reihenfolge der Originalnachrichten. Sind die Buchungsdaten eindeutig und ist die Bestätigung tatsächlich neuer, wähle **Buchung erneut bestätigen**. Bei unvollständigen oder zwischenzeitlich geänderten Daten prüfe die Buchung einzeln.

### Kalenderdatei für Teilnehmende

Unter **Mitfahren → Fahrtübersicht → Kalender** lädt eine angemeldete Person eine private `.ics`-Datei für die aktuelle Fahrtwoche herunter. Sie enthält Lehrgang, Schule und Zeitraum mit den bekannten Zeiten. Sind einzelne Zeiten unbekannt, steht der Abschnitt ganztägig im Kalender. Bei einem anderen Fahrtabschnitt ist ein eigener Download erforderlich. Eine bereits heruntergeladene Datei aktualisiert sich nicht automatisch.

### Einmalige Erinnerung

Administratoren können unter **Verwaltung → Vermittlung** über HTTPS den Schalter **Erinnerungen aktivieren** setzen und die Frist speichern. Sie beträgt zunächst drei Tage und lässt sich zwischen einem und 365 Tagen einstellen. Die Vorlage **Erinnerung** ist unter **Teilnahmetexte** bearbeitbar. Bei der Installation bleibt der Schalter aus.

Die Frist beginnt mit dem letzten vom Mailserver bestätigten Einladungsversand, auch für schon verschickte Einladungen. Ein manueller Neuversand der Einladung startet die Wartezeit neu. Wer schon eine Erinnerung bekommen hat, erhält für dieselbe Teilnahme keine zweite. Bei ausgeschalteter Automatik, im Pilotversand oder ohne Freigabe für automatische Teilnahmeabfragen pausieren Erinnerungen.

Nur der Hintergrunddienst `sync_mailbox --watch` verschickt Erinnerungen. Bei Abruffehlern, Rückstand im automatischen Import oder noch wartenden Sammelfreigaben wartet er auf einen erfolgreichen Durchlauf. Vor dem Versand prüft er die Buchung und Antwort erneut. Die Hinfahrt muss noch bevorstehen und mindestens eine weitere eingeladene Person muss für die Vermittlung infrage kommen. Bei unklarem Versandstatus gibt es keinen automatischen Wiederholungsversuch.

Lokal steht für die Entwicklung eine Simulation mit fiktiven Personen und lokalen Mailvorschauen zur Verfügung. [Teilnehmerabfrage lokal testen](docs/TEILNAHME-TEST.md)

## Dokumentation

- Fachliche Anforderungen und offene Fragen [Pflichtenheft](docs/PFLICHTENHEFT.md)
- Komponenten, Datenmodell und Bereitstellung über Caddy [Architektur](docs/ARCHITEKTUR.md)
- Vorgaben zur Datenverarbeitung und Freigabe [Datenschutz](docs/DATENSCHUTZ.md)
- Vorschau, Parsergrenzen und Postfachanbindung [Mailimport](docs/MAILIMPORT.md)
- Entwicklungsphasen und Prüfkriterien [Roadmap](docs/ROADMAP.md)
- Verbindliche Entwicklungs- und Sicherheitsregeln [AGENTS.md](AGENTS.md)

## Versionen und Bereitstellung

Entwicklungsänderungen gehen per Pull Request nach `main`. Der BMS-Server verfolgt `feat/bms-foundation`. Für eine Bereitstellung wird dieser Branch per Fast-Forward auf den geprüften Commit von `main` gesetzt. Der systemd-Timer plant den nächsten Deployment-Lauf zwei Minuten nach Ende des letzten Laufs ein. Findet ein Lauf einen neuen Stand, holt der Server die Änderungen, baut das Image, migriert die Datenbank und startet Webdienst und Postfachdienst. Build, Migration und Neustart dauern zusätzlich zur Wartezeit.

Die öffentliche Startseite lässt sich [einmalig an den Deployment-Dienst anbinden](docs/ARCHITEKTUR.md#öffentliche-infoseite-aktualisieren). Ab BMS 0.47.0 enthält das Web-Image die Vorlage. Nach der Einrichtung werden Änderungen daran bei regulären Updates ohne weiteren Konsolenbefehl übernommen.

Für eine sofortige Bereitstellung den eingerichteten Dienst auf dem FFP-Server manuell starten. Anschließend den installierten Commit im Protokoll mit dem erwarteten Commit vergleichen und die BMS-Seite neu öffnen.

```bash
sudo systemctl start bms-deploy.service
sudo journalctl -u bms-deploy.service --grep='BMS erfolgreich installiert:' -n 1 --no-pager
```

Die Meldung muss den erwarteten vollständigen Commit enthalten. Ist der Commit älter oder fehlt die Meldung, zeigt `sudo journalctl -u bms-deploy.service -n 60 --no-pager` den letzten Lauf. Ein erfolgreicher Push oder ein aktiver Timer allein bestätigt die Installation noch nicht.

Ein annotierter Tag `vMAJOR.MINOR.PATCH` bezeichnet einen geprüften Stand. GitHub Actions wiederholt die PostgreSQL-Tests und veröffentlicht bei Erfolg eine Vorabversion mit dem passenden Abschnitt aus dem [Changelog](CHANGELOG.md) des getaggten Commits. Fehlt der Abschnitt oder ist er leer, verwendet GitHub Actions die Notiz des Tags.

BMS zeigt die Version aus `config/version.py` im Systemstatus, unter **Mein Konto** und auf der Anmeldeseite an. Aktualisiere `BMS_VERSION` im Release-Commit und verwende dieselbe Nummer für den Changelog-Eintrag und den Git-Tag mit vorangestelltem `v`.

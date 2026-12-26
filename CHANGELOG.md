# Änderungen

## 0.47.2

- Unter **Fahrgemeinschaften → Einsicht** sehen Admins die letzte erfolgreiche Einlösung eines Zugangscodes für die ausgewählte Buchung und Fahrtwoche. Die Anzeige aktualisiert sich auch bei offener Rückmeldung.

## 0.47.1

- In **Fahrgemeinschaften → Einsicht** sehen Admins die für die ausgewählte Person freigegebenen Kontakte mit Feuerwehr, E-Mail oder Telefonnummer. Die übrigen berechtigten Konten sehen weiterhin nur Namen und Kontaktwege.
- Bei einem Widerruf oder dem Entzug des Adminrechts entfernt die nächste Aktualisierung die betroffenen Kontaktdaten auch bei markiertem Text. Ein Hinweis im Teilnahmeformular erklärt den Zugriff zur Fehlersuche.

## 0.47.0

- Nach einmaliger Einrichtung übernimmt Caddy die öffentliche Startseite beim BMS-Update automatisch. Bei einer fehlerhaften Vorlage bleibt die bisherige Datei erhalten.
- „Neuen Code anfordern“ lässt pro E-Mail-Adresse maximal drei Versandvorgänge in einer Stunde und sechs in 24 Stunden zu. Zwischen zwei Vorgängen liegen mindestens fünf Minuten. Codes für mehrere passende Fahrten aus einer Anfrage zählen zusammen.
- Das Teilnahmeportal begrenzt Anfragen bereits vor der Formularverarbeitung. Für Rückmeldungen ist eigene Kapazität reserviert.

## 0.46.2

- Startseite und Mitfahren-Anmeldung passen sich der sichtbaren Browserfläche an. Im Querformat steht die gesamte Höhe für das Formular zur Verfügung. Beim Vergrößern bleiben alle Inhalte erreichbar.
- Die statische Startseite wird separat mit `ops/install_info_page.py` aktualisiert. Nach der Anmeldung bleibt das Scrollverhalten unverändert.

## 0.46.1

- Die öffentliche Startseite passt Text und Illustration an die verfügbare Breite und Höhe an. Das Logo bleibt ohne Link. Die statische Seite benötigt ein separates Update mit `ops/install_info_page.py`.
- Auf „Mitfahren“ bleiben Codeeingabe und Rückmeldung auf Handy und PC im Blick. Im Querformat stehen Überschrift und Zugang nebeneinander. Bei großer Schrift oder vielen Kontakten lässt sich die Seite weiter nach unten scrollen.

## 0.46.0

- Einladungen und Erinnerungen warten bei Abruffehlern, Importstau und offenen Sammelfreigaben. Der Postfachdienst prüft vor dem Versand erneut, wer noch für eine gemeinsame Fahrt infrage kommt.
- Über **Abfrage prüfen** auf der Kachel und in den Fahrtdetails siehst du die Empfänger und die Gründe für Ausschlüsse. Erst deine Bestätigung merkt Einladungen vor.
- Eine Stornierung beendet den alten Zugang. Bei einer erneuten Buchungsbestätigung kann BMS dieselbe Person neu einladen. Die Kontaktdaten werden erst nach erneuter Zustimmung geteilt. Bei unklarer Reihenfolge hilft **Klärung → Buchung erneut bestätigen**.
- Im Teilnahmeportal lädt **Kalender** den eigenen Lehrgang für die aktuelle Fahrtwoche als private Kalenderdatei herunter.
- Die Migration `bookings.0029_fresh_ride_participation` trennt frühere von aktuellen Teilnahmen. Sie sperrt alte Zugänge für laufende und künftige Fahrten auch bei bereits dokumentierten Stornierungen. Webanwendung und Postfachdienst zusammen aktualisieren.

## 0.45.0

- Die Übersicht bündelt offene Aufgaben unter **Handlungsbedarf**. Ein Klick führt zur passenden Liste oder Fahrt. Wenn alles erledigt ist, verschwindet das Feld.
- Unter **Verwaltung → Vermittlung** können Administratoren eine einmalige Erinnerung an Personen ohne Antwort einschalten und die Frist ändern. Die Voreinstellung ist **Aus** mit drei Tagen Wartezeit. Die Vorlage lässt sich in den Teilnahmetexten bearbeiten.
- Die Fahrtdetails enthalten einen aufklappbaren **Aktivitätsverlauf** mit Einladungen, Rückmeldungen, Kontaktfreigaben und Fahrtergebnis. Frühere Fahrten zeigen nur belegte Zeitpunkte.
- Kleine Symbole markieren die Vermittlung in der Monats- und Wochenansicht des Kalenders. Bei mehrwöchigen Lehrgängen bleibt der Balken durchgehend.
- Die Migration `bookings.0028_ride_reminders_and_history` ergänzt die Einstellungen, Antwortwechsel und Erstellungszeiten neuer Vorschläge. Webanwendung und Hintergrunddienst gemeinsam aktualisieren.

## 0.44.1

- Das BMS-Logo führt auch in der Fahrgemeinschaftseinsicht, bei Mitfahren und auf den Rechtstextseiten zur jeweiligen Startseite. Im Verwaltungsportal bleibt die erste freigegebene Seite das Ziel. Bei Mitfahren bleibt eine aktive Teilnahme geöffnet.
- Die separat über Caddy ausgelieferte Infoseite enthält in der aktualisierten Vorlage einen Logo-Link zur eigenen Startseite.

## 0.44.0

- Das Menü **Seiten** im Kopfbereich öffnet Mitfahren, die öffentliche BMS-Startseite und veröffentlichte Rechtstexte in eigenen Tabs.
- Mit **Einsicht** auf der Kachel oder in den Details einer aktuellen Fahrgemeinschaft siehst du die Fahrt aus Sicht einer ausgewählten Person. Du erkennst, welche Kontakte sichtbar sind und welche Kontaktwege sie freigegeben haben. Die persönlichen Kontaktdaten bleiben verborgen.
- Die Einsicht verbraucht keinen Zugangscode und löst weder Antworten noch E-Mails aus. Sie steht Administratoren und ausdrücklich berechtigten Konten zur Verfügung. Die Migration `accounts.0011_ride_inspection_permission` ergänzt das neue Zusatzrecht.

## 0.43.0

- Unter **Buchungen → Buchungs-ID** siehst du je Fahrtwoche den Vermittlungsstand, mögliche Hindernisse und den Link zum passenden Vorschlag. Bei einer offenen Klärung oder einem noch ausstehenden Abgleich erkennst du, worauf die Vermittlung wartet.
- **Klärung** stellt die Daten der Buchung und der eingegangenen E-Mail direkt gegenüber. Unterschiede sind farblich und mit Text markiert.
- Mit **Speichern und nächster Fall** bleibst du im gewählten Filter. Über **Für später zurückstellen** verschiebst du einen Fall in die gemeinsame Liste **Später**. Er bleibt ungeklärt und zählt weiterhin als offen.
- Der Tagesfortschritt berücksichtigt die heute abgeschlossenen und alle noch offenen Fälle im aktuellen Filter. Beim Update ergänzt die Migration `bookings.0027_review_deferral` den Zeitpunkt der Zurückstellung.

## 0.42.0

- Unter **Verwaltung → Benutzer** sind die Rechte wie im Portal sortiert. Wähle eine Vorlage oder stelle die Rechte einzeln zusammen. Die Vergabe von Admin-Rechten erfordert eine zweite Bestätigung.
- Buchungen löschen, Fahrgemeinschaften entfernen, Abfragen starten, Teilnehmermails versenden und Systemstatus ansehen lassen sich separat freigeben. Das Formular zeigt automatisch ergänzte oder entfallende Rechte an.
- Übersicht und Kalender bieten nur Lesezugriff. Auch für die Vorschau genügt im Livebetrieb das Leserecht.
- Die Umstellung übernimmt die bisherigen Befugnisse. Bei neuen Konten sind die Zusatzrechte zunächst ausgeschaltet.

## 0.41.0

- Mit **Strg + K** oder **⌘ + K** findest du Buchungen, Personen, Lehrgänge und Fahrgemeinschaften aus allen für dich freigegebenen Bereichen. Namen und E-Mail-Adressen aus der Portalsuche bleiben aus der URL heraus.
- Der Systemstatus zeigt den letzten Lauf des Hintergrunddienstes, den Fahrgemeinschaftsabgleich und den Abruf je Postfach. Administratoren können auch den Versandmodus und offene oder fehlgeschlagene Zustellungen prüfen.
- Das Verwaltungsportal übernimmt die Farben und das Landschaftsmotiv der Teilnehmerseite. Die Darstellung folgt dem Hell- oder Dunkelmodus deines Geräts. Hauptseiten bleiben direkt erreichbar, weitere Seiten stehen in thematischen Menüs.

## 0.40.0

- Die Teilnehmerseite übernimmt das Design der Infoseite. Eine kleine Landschaft mit Dorf, Auto und Feuerwehrschule nutzt den freien Platz unten rechts.
- Beim Einstieg passen sich Codefeld, Schaltfläche und Illustration der Bildschirmhöhe an. Nach der Anmeldung stehen Kontakte und Rückmeldung im Vordergrund. Auf dem Handy stehen Hin- und Rückfahrt nebeneinander.
- Das neue BMS-Zeichen erscheint als Favicon im Portal, bei der Teilnahme, im Impressum und in den Datenschutzhinweisen. Die öffentliche Infoseite erhält es beim separaten Caddy-Update.

## 0.39.0

- Übersicht, Buchungen, Kalender, Fahrgemeinschaften, Statistik und Verwaltung haben eine gemeinsame Navigation und größere Bedienelemente. Neue Buchungen und Feuerwehren lassen sich direkt neben den Filtern anlegen.
- Die Statistik bietet Monatszahlen auch als Tabelle. Monat, Jahr und Gesamt lassen sich bei den Fahrgemeinschaften direkt umschalten.
- Die vier Postfächer zeigen den Abrufstatus auf einen Blick. Beim Bearbeiten öffnet sich die Karte mit einem Eingabefehler automatisch.
- Auf dem Handy stehen freigegebene Kontakte oben. Am Rechner steht die Fahrtübersicht daneben. Wer Anrufe erlaubt hat, ist über die angezeigte Nummer direkt erreichbar.
- Die öffentliche Infoseite „Gemeinsam zum Lehrgang“ wird getrennt vom Portal mit dem dokumentierten Caddy-Befehl aktualisiert.

## 0.38.4

- Unter **Vergangene Fahrgemeinschaften** kannst du die Frage **Fahrt zustande gekommen?** direkt auf der Kachel mit **Ja** oder **Nein** beantworten. Auch das Zurücksetzen geht dort. Die Auswertung wird aktualisiert, Filter und Seiten bleiben erhalten.

## 0.38.3

- Unter **Fahrgemeinschaften → Vergangene Fahrgemeinschaften → Details** kannst du eine Fahrt als **Nicht zustande gekommen** markieren und das Ergebnis bei Bedarf zurücksetzen.
- Die Auswertung zählt solche Fahrten als **Ausgefallen**. Sie entfallen bei den offenen Fahrtergebnissen und beim geschätzten Einsparpotenzial. Rückmeldungen und Kontaktfreigaben bleiben erhalten.

## 0.38.2

- Die kompakte Auswertung unter **Fahrgemeinschaften** lässt sich zwischen aktuellem Monat, aktuellem Jahr und Gesamt umschalten. Maßgeblich ist das Hinfahrtdatum in der Berliner Zeitzone.
- Der Rücklauf wertet offene Antworten aus, sobald die Einladung verschickt wurde oder ihr Versandstatus unklar ist. Die Fahrgemeinschaftsübersicht lädt die Funktionsadressen einmal pro Seitenaufruf.

## 0.38.1

- Die Auswertung unter **Fahrgemeinschaften** zeigt Vorschläge, Kontaktfreigaben, Rückmeldungen und offene Ergebnisse in einer kompakten Übersicht. Neu ist der Rücklauf der vergangenen Teilnahmeabfragen.

## 0.38.0

- Neu versendete Einladungslinks sind bis zu sieben Tage und längstens bis zum Ende des Teilnahmezugangs gültig. Die E-Mail nennt die genaue Frist.
- Über **Neuen Code anfordern** können Teilnehmende einen frischen Einmalcode für ihre aktiven Teilnahmen an die hinterlegte Adresse erhalten. Der Text der Zugangs-E-Mail ist unter **Verwaltung → Teilnahmetexte** bearbeitbar.
- Code-Eingabe, Anforderung und Bestätigung haben je eine eigene Ansicht. Die erste Teilnahmefrage erscheint direkt. Kontaktfelder folgen bei einer Zusage.
- Das Teilnahmeportal zeigt die Kontakte der anderen in einer gemeinsamen Liste. Eigene Angaben stehen im Rückmeldeformular. Größere Auswahlflächen, sichtbarer Tastaturfokus und der Hell- und Dunkelmodus erleichtern die Bedienung.
- Fahrgemeinschaften bleiben bis zum Ende ihres Zeitraums in der aktuellen Übersicht. Danach erscheinen sie als Kacheln im Verlauf darunter. Die Kopfzeile zeigt bestätigte Fahrten, Rückmeldungen, offene Antworten und eine Schätzung möglicher eingesparter Einzelstrecken.

## 0.37.0

- **Buchungen** lassen sich nach Name, Lehrgang und Zeitraum über alle Ergebnisseiten sortieren. Ein dritter Klick stellt die ursprüngliche Reihenfolge wieder her.
- Unter **Verwaltung → Teilnahmetexte** können Administratoren die Betreffzeilen und Nachrichtentexte für Einladung, Kontaktfreigabe, weitere Zusage und zurückgezogene Zusage sowie ausgewählte Hinweise im Teilnahmeportal bearbeiten. Die Vorschau verwendet Beispieldaten.

## 0.36.2

- Zugeordnete Buchungen eines Fahrgemeinschaftsvorschlags lassen sich nach Name, Lehrgang und Zeitraum sortieren. Ein weiterer Klick kehrt die Reihenfolge um. Der dritte Klick stellt die ursprüngliche Reihenfolge wieder her.

## 0.36.1

- Das Teilnahmeportal hebt jede geteilte Person als eigenen Kontakt hervor. Die Liste zeigt nur die freigegebenen Kontaktwege und die freiwillige Feuerwehrangabe.
- Die Fahrtübersicht zeigt Lehrgang, Schulungsort und Fahrtdaten kompakt. Nach dem Speichern ist das Formular unter **Rückmeldung ändern** erreichbar.

## 0.36.0

- Das Teilnahmeportal zeigt freigegebene Kontakte direkt unter der Überschrift. Am PC stehen Kontakte und Rückmeldung neben der Fahrtübersicht. Auf dem Handy folgen die Abschnitte untereinander.
- Ein neuer Teilnahmelink erklärt, dass der Zugangscode bereits eingetragen ist. Beim Aufruf ohne neuen Link erscheint eine beendete Sitzung als Hinweis am Formular.

## 0.35.0

- Das Teilnahmeportal zeigt freigegebene Kontakte direkt unter den Fahrtdaten. Im sichtbaren Tab aktualisiert sich der Stand ungefähr alle 15 Sekunden, ohne die Eingaben im Rückmeldeformular zu verändern.
- Nach einem Widerruf blendet das Portal die betroffenen Kontakte mit der nächsten Aktualisierung aus. Bei abgelaufenem Zugang zeigt es einen Link zur Anmeldung mit einem neuen Code.

## 0.34.0

- Die Statistik stellt Lehrgänge und Fahrgemeinschaften gleichwertig an den Anfang. Die Übersicht zeigt Vorschläge, aktuell passende Fahrgemeinschaften und bestätigte Fahrten. Ergänzende Zahlen sind aufklappbar.
- Der kompakte Monatsverlauf verlinkt auf die Auswertung des jeweiligen Monats. Mit der Schulauswertung daneben lassen sich Buchungen nach Zeit und Ort vergleichen.

## 0.33.1

- Übersicht, Buchungen, Kalender, Fahrgemeinschaften, Klärung, Mail-Eingang und Statistik sind direkt erreichbar. Die übrigen Seiten stehen in den Dropdowns **Stammdaten**, **Fahrten**, **E-Mail** und **Verwaltung**.
- Postfach und Mail-Eingang zeigen bei Abruffehlern eine Meldung zum fehlgeschlagenen Schritt, etwa zur Verbindung, Anmeldung oder zum Öffnen des IMAP-Ordners.

## 0.33.0

- Das Hauptmenü bündelt die direkt erreichbaren Seiten unter **Lehrgänge**, **Fahrten**, **E-Mail** und **Verwaltung**. Verlauf, Versandkonto, Sicherheit und Rechtstexte sind eigene Ziele.
- Die Benutzerverwaltung gruppiert Bereichsrechte wie im Menü. Der Vermittlungsvorlauf hat eigene Lese- und Bearbeitungsrechte. Bestehende Fahrgemeinschaftsbearbeiter erhalten beim Upgrade ihren bisherigen Zugriff auf den Vorlauf.
- Das Postfach unterstützt die Eingänge A bis D. Auf breiten Bildschirmen stehen die vier Karten gleich breit nebeneinander. Eingang D lässt sich auch im Mail-Eingang und als Zugang für das Versandkonto auswählen.

## 0.32.0

- **Postfach** unterstützt den optionalen IMAP-Eingang C mit eigenem Lesebereich, Abrufstatus und eigener Freigabe. Der Mail-Eingang lässt sich danach filtern. C steht auch als Zugang für das Versandkonto zur Auswahl.
- Bei der Ordnerfreigabe nennt BMS das Passwort für die Portal-Anmeldung und das angemeldete Konto.
- Unter **Fahrgemeinschaften** stehen Filter, **Abgleich starten** und die Anzahl aktuell passender Vorschläge in einer Leiste.

## 0.31.0

- Für jeden IMAP-Eingang lässt sich der gesamte Posteingang oder ein bestimmter Ordner auswählen. Die Oberfläche zeigt den Abrufumfang und die Freigabe zur automatischen Übernahme getrennt an.
- Im Mail-Eingang lassen sich ausgewählte Nachrichten mit dem Status **Herkunft ungeprüft** nach der Herkunftsprüfung gesammelt zur Übernahme vormerken. BMS liest die Originale schreibgeschützt nach und verwendet die reguläre Buchungszuordnung.

## 0.30.0

- Administratoren können die automatische Übernahme für jeden bestätigten IMAP-Importordner unter **Postfach** freigeben und widerrufen. Die Freigabe gilt für die exakt eingerichtete Quelle.
- Die MFA-Pflicht für Administratorkonten lässt sich unter **Einstellungen → Sicherheit** verwalten. Eine verbindliche Vorgabe des Servers gilt weiterhin.

## 0.29.0

- Anmeldeversuche werden pro Client-Adresse und Konto begrenzt. Administratoren können eine Authenticator-App als zweiten Faktor einrichten.
- Anfragen und EML-Verarbeitung haben zusätzliche Größen- und Strukturgrenzen. Der Produktivimport ändert Buchungen nur aus serverseitig bestätigten Postfachquellen. Unbestätigte Eingänge sind im Mail-Eingang zur Prüfung sichtbar.
- Teilnahmelinks sind einzeln einlösbar. Beim erneuten Versand erhalten Teilnehmende einen neuen Link an die hinterlegte Adresse.
- Die Serverdokumentation enthält Einstellungen für einen vertrauenswürdigen Caddy-Zugang und getrennte PostgreSQL-Rollen für Migration und Betrieb.

## 0.28.2

- Tabellen passen sich an den verfügbaren Platz im jeweiligen Bereich an. Tabellenname und Zellrollen bleiben auch in der kompakten Darstellung verfügbar.
- Formulare für Buchungen, Versand und Rechtstexte führen bei Fehlern zu einer Übersicht mit Links auf die betroffenen Felder.
- Hinweise der automatischen Aktualisierung können von Screenreadern als Statusmeldungen erkannt werden.

## 0.28.1

- Die SMTP-Verbindungsprüfung zeigt, ob der Hostname, die Netzwerkverbindung, der TLS-Aufbau oder die Anmeldung fehlgeschlagen ist.

## 0.28.0

- Administratoren richten das Versandkonto und die Versandfreigabe unter **Einstellungen → Postfach → Versandkonto einrichten** ein. Der Pilotversand beschränkt die Empfänger auf die dort hinterlegten Adressen und startet Abfragen nur manuell.
- Neue Versandkonten starten mit ausgeschaltetem Versand. Die Verbindungsprüfung ist bereits nach dem Speichern des Kontos verfügbar.

## 0.27.0

- Die Serverkonfiguration startet im Produktivmodus. Simulationen, Testaktionen und markierte Testdaten erscheinen nur in der Entwicklungsumgebung. Die Kopfleiste zeigt die Versionsnummer ohne Betriebskennzeichnung.
- Administratoren bearbeiten Impressum und Datenschutzhinweise direkt in den Einstellungen. Entwürfe bleiben intern. Die öffentliche Fassung wird mit einer eigenen Schaltfläche aktualisiert.
- Häufige Aktionen wie Buchungen bearbeiten, Klärungsfälle öffnen und Filter zurücksetzen sind als Schaltflächen erkennbar.

## 0.26.0

- Im Produktivmodus sind Simulation, Testbuchungen, Testabfragen und der speichernde Testmail-Import aus der Oberfläche und den entsprechenden Zugriffen entfernt. Markierte Testdaten bleiben getrennt erhalten.
- Impressum und Datenschutzhinweise lassen sich mit Texten des Betreibers auf dem Verwaltungs- und Teilnahmeportal veröffentlichen. Unter **Einstellungen → Impressum-Entwurf** sind die noch auszufüllenden Angaben für Administratoren blau markiert.
- Der Teilnahmezugang begrenzt Codeversuche. Für den Pilotversand kann der Betreiber genau die erlaubten Empfängeradressen hinterlegen.

## 0.25.2

- Administratoren können unter **Postfach → Versandkonto einrichten** die SMTP-Verbindung und Anmeldung schon vor der Versandfreigabe prüfen. Die Seite zeigt, wie viele reguläre Fahrgemeinschaftsmails bereits vorgemerkt sind.

## 0.25.1

- Auf Fahrgemeinschaftskacheln bleibt der manuelle Abfragestart bei ausgeschalteter Automatik sichtbar. Falls der E-Mail-Versand gesperrt ist oder das Teilnahmeportal fehlt, zeigt die Kachel den Grund direkt an der Schaltfläche.

## 0.25.0

- Der Fahrgemeinschaftsabgleich teilt Präsenzlehrgänge an dazwischenliegenden vollen Wochenenden in einzelne Fahrabschnitte auf. Jeder Abschnitt kann zu anderen bestätigten Buchungen derselben Schule passen.
- Buchungen und Kalender zeigen den durchgehenden Lehrgangstermin. Bei Fahrgemeinschaften bleiben die Uhrzeiten an den inneren Abschnittsgrenzen zur Abstimmung offen.

## 0.24.0

- Zwei lesende IMAP-Eingänge lassen sich einzeln aktivieren. Jeder Eingang hat einen eigenen Abrufstatus. Die vorhandene Konfiguration bleibt als erster Eingang erhalten.
- Administratoren können ein SMTP-Versandkonto separat einrichten oder den Zugang eines der beiden Eingänge verwenden. Versand und automatische Abfragen für reguläre Buchungen brauchen eigene Freigaben.
- Bei ausgeschalteter Automatik lässt sich die Teilnahmeabfrage auf der Kachel starten. Im Vorschlag stehen der Versandstatus pro Nachricht und „Erneut senden“ für gültige Einladungen und aktuelle Benachrichtigungen.

## 0.23.1

- Fahrgemeinschaftskacheln zeigen Einladungen, offene Antworten, Zusagen und Absagen als beschriftete Zähler. Der Link zum Verlauf steht unter der Kachelübersicht.
- Breite Verwaltungsansichten stehen auf großen Bildschirmen zentriert und sind rund zehn Prozent schmaler.

## 0.23.0

- Die Fahrgemeinschaftsübersicht zeigt aktuell passende, noch nicht begonnene Vorschläge. Unter zwei passenden Personen verschwindet ein Vorschlag. Bei erneutem Abgleich mit mindestens zwei passenden Personen kommt dieselbe Vorschlags-ID zurück.
- Bearbeitungsberechtigte können Vorschläge nach Bestätigung manuell entfernen und aus dem Verlauf wiederherstellen.
- In einer bereits begonnenen Testabfrage lassen sich neu passende Personen ergänzen. Ihr Zugang richtet sich nach der zugeordneten Buchung.
- Der Verlauf trennt reguläre, Test- und entfernte Vorschläge. Er zählt die Vorschläge, Personen mit Kontaktfreigabe und ausdrücklich als zustande gekommen bestätigte Fahrten.

## 0.22.0

- Die Fahrgemeinschaftskachel zeigt eine laufende Abfrage in Blau, freigegebene Kontakte in Grün und eine abgeschlossene Abfrage ohne gültige Kontaktfreigabe in Rot. Vor dem Start bleibt die Kachel neutral.
- Der Vermittlungsvorlauf steht im globalen Reiter **Einstellungen**. Der direkte Link **Mail-Eingang ansehen** entfällt auf der Übersicht.
- Das Teilnahmeportal zeigt einen aktuellen Hinweis zur Kontaktfreigabe direkt bei der Rückmeldung. Die Nachrichtenchronik am Seitenende entfällt.

## 0.21.0

- Nutzende sehen im Teilnahmeportal den Termin, ihre aktuelle Antwort und die freigegebenen Kontakte auf einen Blick. Ja, Nein und die Kontaktwege sind auf Mobilgeräten leichter auszuwählen.
- Die Fahrgemeinschaftskachel zeigt offene Rückmeldungen, Zusagen, Absagen und die aktuelle Kontaktfreigabe.
- Der Kopf des Teilnahmeportals zeigt die Zahl der möglichen Mitfahrenden und der geteilten Kontakte. Kommt eine weitere Zusage hinzu, erhalten bereits verbundene Personen eine eigene Benachrichtigungsvorschau.
- Einladungen und Benachrichtigungen zur Kontaktfreigabe haben eigene Mailvorschauen mit Termin und persönlichem Link. Zugangscodes haben vier Gruppen mit je vier Zeichen. Bereits ausgegebene Links und Codes bleiben bis zum Ablauf gültig.

## 0.20.0

- Berechtigte können die Daten einer einzelnen Buchungs-ID bearbeiten. BMS protokolliert die geänderten Felder im Buchungsverlauf und behandelt mehrdeutige Folgemails zu früheren Angaben als Klärungsfälle.
- Der Kalender zeigt Lehrgänge mit mindestens einer zugeordneten, nicht stornierten Person. Nach der letzten Stornierung oder Löschung verschwindet der Termin aus der Übersicht.
- Die Benutzerverwaltung zeigt den letzten erfolgreichen Login in Berliner Ortszeit. Bei Konten ohne Anmeldung steht „Noch nie“.

## 0.19.0

- Unter Buchungen können Berechtigte Buchungen manuell anlegen. Testbuchungen haben eigene Adressen und werden für Fahrgemeinschaften getrennt abgeglichen.
- Die Teilnahmeabfrage lässt sich mit persönlichen, wiederverwendbaren Codes und Direktlinks testen. Ab zwei Zusagen mit Freigabe zeigt das Teilnahmeportal die gewählten Kontaktdaten. Nach einem Widerruf aktualisiert es die Liste und weist die übrigen Zusagenden darauf hin.
- Der Admin-Schalter steuert, ob Testabfragen manuell auf der Fahrgemeinschaftskachel oder automatisch im festgelegten Vorlauf starten. Einladungen und Benachrichtigungen erscheinen als Mailvorschauen.

## 0.18.1

- Die Monatsansicht zeigt alle Tage des gewählten Monats in einer festen Zeile. Schraffierte Balkenkanten markieren Lehrgänge, die vor dem Monat beginnen oder darüber hinauslaufen.
- In der Buchungsliste bleiben Datum und Uhrzeit eines Termins zusammen. Statuskacheln können als ganze Kachel umbrechen.

## 0.18.0

- Administratoren können aktiven Konten in der Benutzerverwaltung das Admin-Recht geben und es anderen Konten wieder entziehen. Änderungen erfordern eine Bestätigung und eine neue Anmeldung des betroffenen Kontos. Die individuellen Tab-Rechte bleiben gespeichert.
- Die Reiteransichten nutzen die verfügbare Breite mit etwas größerer Grundschrift. Der Reitername steht in der Navigation, und Detailseiten behalten ihre Überschrift.

## 0.17.0

- Bearbeitungsberechtigte können eine einzelne Lehrgangsbuchung aus ihrem Verlauf löschen. Die Bestätigung verlangt die konkrete Buchungs-ID. Eindeutig zugeordnete offene Klärungsfälle werden abgeschlossen.
- Der Reiter Statistik hat ein eigenes Ansichtsrecht und zeigt Auswertungen nach Jahr, Monat und Schule. Buchungsstatus, Monatsverlauf, Lehrgänge, Teilnehmende, Feuerwehren, Fahrgemeinschaften sowie berechtigte Mail- und Klärungszahlen sind getrennt ausgewiesen.
- Der Archivlink für frühere Einzelstrecken entfällt in der Kachelansicht der Fahrgemeinschaften.

## 0.16.0

- Die Tagesansicht zeigt Lehrgänge mit Uhrzeiten und Schulgruppen. Ein Wochentag öffnet direkt die passende Tagesansicht.
- Beim Öffnen einer Buchung oder eines Teilnehmerprofils bleiben die Filter und die Seite der Buchungsliste erhalten. Offene Klärungsfälle sind aus dem Buchungsverlauf erreichbar.
- Eine undatierte Stornierung einer bestätigten Buchung geht zur Klärung. Berechtigte können sie nach Prüfung der Originalmail für die zugeordnete Buchung übernehmen.
- Fahrgemeinschaften erklären den leeren Abgleich und zeigen verstrichene Terminbeginne an. Offene Testlinks lassen sich erneuern, während vorhandene Antworten erhalten bleiben.
- Das Importpostfach zeigt seinen Status auch bei Einrichtung über die Serverumgebung. Mail-Ereignisse und Postfachnavigation werden nur im dafür vorgesehenen HTTPS-Bereich angezeigt.
- Die Navigation lässt sich mit Escape schließen und verdeckt beim Weitergehen per Tab keine Bedienelemente. Bei einer Anmeldesperre bleibt das Formular mit der verbleibenden Wartezeit sichtbar. Eine Seite ohne Zugriff führt zurück zum verfügbaren Arbeitsbereich. Nach der Reaktivierung eines Kontos ist eine neue Anmeldung erforderlich.
- Feuerwehren lassen sich nach Anschrift und Status filtern. Beim Bearbeiten bleiben die Listenfilter erhalten. Koordinaten akzeptieren ein Dezimalkomma.

## 0.15.2

- In der Wochen- und Monatsansicht zeigt ein Lehrgangsbalken ab zwei zugeordneten Personen die Anzahl vor dem Lehrgangsnamen, zum Beispiel „2x Gruppenführer“.

## 0.15.1

- Der Monatskalender zeigt alle Tage in einer scrollbaren Zeitleiste. Bei der Monatswahl steht der Erste links. Schulgruppen und Lehrgangsbalken reichen über Monats- und Jahreswechsel.
- Die interne Buchungs-ID steht in der Buchung und den verknüpften Ansichten. Unter Buchungen lässt sich ein Platz gezielt über diese ID finden. Die Detailseite zeigt die eingegangenen Meldungen und Statusänderungen dieses einzelnen Platzes. Das Teilnehmerprofil ist separat erreichbar.
- Neue Adressen für ein leeres Profil mit mehreren Buchungen gehen zur Klärung. Eine ausdrücklich für einen Platz gespeicherte neue Adresse wird nur diesem Platz zugeordnet.

## 0.15.0

- Bei unterstützten persönlichen Genehmigungen und Teilnahmebestätigungen kann BMS eine einzelne Originaladresse ohne Namensbestandteile übernehmen. Die Anrede muss eindeutig zur teilnehmenden Person passen.
- Die Klärung zeigt offene Fälle als Kacheln mit Grund, erkannten Buchungsangaben und direktem Zugang zur Prüfung. Fälle lassen sich nach Grund filtern.
- Bei einem Adresskonflikt zeigt die Klärung die vorhandenen und erkannten Adressangaben entsprechend den Zugriffsrechten. Bei eindeutiger Buchungszuordnung lässt sich die gespeicherte Adresse ausdrücklich beibehalten und der Fall damit abschließen.
- Das Dashboard führt von den Kennzahlen direkt zu den passenden gefilterten Listen. Navigation, Buchungen, Personen und Mail-Eingang sind auf kleinen Bildschirmen kompakter. Beim Wechsel in Details bleiben Auswahl und Filter erhalten.
- Die Live-Aktualisierung läuft nach einer zurückgenommenen Formulareingabe wieder weiter. Auswertungen unterscheiden weiterhin Vorschläge, Klärungsfälle und Simulationsergebnisse.

## 0.14.1

- Der Monatskalender verbindet das vollständige Wochenraster mit beschrifteten Schulblöcken und farbigen Balken für Lehrgänge. Mehrtägige Termine bleiben innerhalb einer Woche zusammenhängend. Pfeile markieren Fortsetzungen über Wochen- oder Monatsgrenzen.

## 0.14.0

- Die Teilnehmerabfrage lässt sich mit drei fiktiven Personen, Einmallinks und einer Kachel für die Rückmeldungen im angemeldeten Bereich testen. Die Simulation versendet keine E-Mails.
- Die Monatsansicht zeigt auch ohne Lehrgänge ein vollständiges Kalenderraster. Die Monats-, Wochen- und Jahresnavigation ist deutlicher gestaltet.
- Der Reiter **Personen** bietet eine durchsuchbare Profilübersicht mit eigenem Ansichtsrecht. Die Startseite zeigt den Stand der passenden Fahrgemeinschaftsvorschläge. BMS hat ein eigenes Tab-Symbol.
- Ein einzelner passender Adressvorschlag ist auch beim direkten Öffnen des Teilnehmerprofils sichtbar. Bei den unterstützten Mailvorlagen kann BMS eine alleinige Originaladresse in der Schreibweise `nachname-vorname` zum vollständigen Teilnehmernamen zuordnen.

## 0.13.0

- Fahrgemeinschaftsvorschläge erscheinen als Kacheln mit Schulungsort, Personenzahl, Hin- und Rückfahrt, Vermittlungsstatus und Detailansicht.
- Vorschläge zeigen bis zum eingestellten Vorlauf **Standby** mit Datum und danach **Bereit zur Vermittlung**. Unter **Fahrgemeinschaften → Einstellungen** lässt sich der Vorlauf ändern. Voreingestellt sind 14 Kalendertage.

## 0.12.0

- Der Import kann gleichnamige Buchungen im selben eindeutigen Lehrgangstermin anhand einer eindeutig erkannten und bereits hinterlegten Teilnehmeradresse unterscheiden.
- Die Buchungsübersicht zeigt Angemeldet, Genehmigt und Storniert als einzelne Statuskacheln. Sie weist auf fehlende Buchungsdaten hin.
- Fahrgemeinschaftsvorschläge berücksichtigen vollständige bestätigte Präsenzbuchungen mit persönlicher E-Mail-Adresse. Offene Klärungsfälle und mögliche Doppelbuchungen sperren die betroffenen Plätze.

## 0.11.0

- BMS schützt den Arbeitsbereich mit persönlichen Benutzerkonten. Administratoren können Konten anlegen, deaktivieren und für jeden Reiter die Rechte Ansehen oder Bearbeiten vergeben.
- Rechte gelten auch für direkte Aufrufe, Formulare und Live-Aktualisierungen. Der Kalender zeigt personenbezogene Buchungsdetails mit dem Recht für Buchungen an.

## 0.10.4

- BMS findet den ursprünglichen Buchungsblock auch über bis zu zwölf zusammenhängende Weiterleitungsstufen aus Klartext, HTML und EML-Anhängen. Geänderte Zwischenbetreffe und umgebrochene Empfängerzeilen bleiben auswertbar.
- Wiederholt eine Weiterleitung dieselbe Adresse als `mailto:`-Zusatz im Originalkopf, erkennt BMS die Adresse. Widersprüchliche oder unabhängige Buchungsblöcke werden als mehrdeutig gemeldet.

## 0.10.3

- Bei weitergeleiteten Lehrgangsmails kann BMS einen im Klartext fehlenden Empfängernamen aus der HTML-Fassung ergänzen, wenn beide Fassungen dieselbe Nachricht und Buchung beschreiben. So lassen sich weitere Teilnehmeradressen eindeutig zuordnen.
- Widersprüchliche Empfängernamen, Adressen oder Buchungsdaten kommen in die Klärung.
- GitHub-Vorabversionen übernehmen die Release-Notes aus dem Changelog der jeweiligen Version.

## 0.10.2

- Im Mail-Eingang lässt sich die Originalnachricht zu einer Buchung mit fehlender Adresse einzeln erneut prüfen. BMS zeigt den aktuellen Adressvorschlag oder den Grund für die fehlende Zuordnung.
- Geschützte Leerzeichen in verschachtelten HTML-Weiterleitungen werden als Teil der Kopfzeilenformatierung erkannt.

## 0.10.1

- BMS zeigt eine einzelne Originaladresse ohne Namensbezug im Mail-Eingang zur Bestätigung. Bei einer passenden Buchung lässt sich die Adresse im Teilnehmerprofil speichern.
- Ein bestehendes Profil kann für weitere Mails mit derselben Originaladresse und demselben Teilnehmernamen wiederverwendet werden.
- Wiederholte Infotexte in den Betriebsansichten sind gekürzt.

## 0.10.0

- BMS aktualisiert die geöffnete Ansicht im Hintergrund. Filter und Seitennummer gelten auch für den Live-Abgleich. Bereiche mit laufenden Eingaben warten mit der Aktualisierung.
- Im Postfach aktualisieren sich der Abrufstatus und der Fortschritt des Adressabgleichs separat von den Einstellungen.
- Bei einer eindeutigen Originaladresse berücksichtigt BMS zusätzliche Vornamen zwischen dem ersten Vornamen und dem Nachnamen im Adressteil vor dem `@`.

## 0.9.5

- Der Adressabgleich verwendet den protokollierten Maileingang, um eine erneut gelesene Mail ihrer bestehenden Buchung zuzuordnen. BMS prüft die erkannten Buchungsdaten vor dem Nachtrag erneut.
- Eine unlesbare oder fehlende Mail erscheint mit ihrem Grund im Mail-Eingang. Der Auftrag setzt den Abgleich mit den übrigen Mails fort.

## 0.9.4

- Bei mehrfach weitergeleiteten Lehrgangsmails verwendet BMS den Betreff, die Buchungsdaten und das An-Feld der ursprünglichen Nachricht. Das gilt für eingebetteten Klartext, HTML und Weiterleitungen als EML-Anhang.
- Bei einer einzelnen Adresse der Form `mail@…` kann BMS den vollständigen Teilnehmernamen in der Domain als Nachweis für die Zuordnung verwenden.

## 0.9.3

- Bei erkannten Genehmigungen und Teilnahmebestätigungen prüft BMS das ursprüngliche An-Feld auch bei abweichendem Betreff.
- BMS gleicht bei Genehmigungen und persönlichen Teilnahmebestätigungen den vollständigen Namen mit einer einzelnen Adresse in Punktschreibweise ab. Umlaute dürfen im Adressteil als `ae`, `oe` oder `ue` geschrieben sein.

## 0.9.2

- Der Import erkennt „Ihr Lehrgangstermin wurde bestätigt“ und „Bestätigung Ihrer Lehrgangsanmeldung“ als Teilnahmebestätigungen und kann den Teilnehmer aus der Anrede ermitteln.
- Bei bytegleicher Neuzustellung einer jetzt erkennbaren Bestätigung wertet BMS den offenen Klärungsfall erneut aus und verwendet die bestehende Buchungszuordnung, wenn sie eindeutig ist.

## 0.9.1

- Die Maildetails zeigen die beim Abruf erkannten Angaben und den aktuellen Adressstand der verknüpften Buchung getrennt.

## 0.9.0

- **Mail-Eingang** zeigt die abgerufenen Nachrichten, erkannte Buchungsdaten, Importergebnisse und Gründe für fehlende Teilnehmeradressen.
- **Klärung** stellt erkannte Angaben und Felder der Buchung gegenüber und verweist auf den zugehörigen Mail-Eingang.
- Die gemeinsame Kopfzeile zeigt die installierte BMS-Version neben dem Hinweis auf den Testbetrieb.
- Der Import erkennt weitergeleitete Genehmigungen mit „Datum“ und wiederholten Empfängeradressen. Eindeutige Folgemails ergänzen die bestehende Buchung.
- Die Adresserkennung prüft Klartext und HTML derselben Weiterleitung auf Widersprüche. E-Mail-Vorschau und Adressabgleich erklären ausgebliebene Zuordnungen.
- Online-Lehrgänge erscheinen in Buchungen und Kalender und bleiben bei der Fahrgemeinschaftssuche außen vor.

## 0.8.0

- BMS bildet einen gemeinsamen **Fahrgemeinschaftsvorschlag** für Hin- und Rückfahrt. Mindestens zwei verschiedene Teilnehmer müssen bestätigte, eindeutige Buchungen an derselben Schule mit übereinstimmendem Start- und Endtag haben. Maßgeblich sind die Kalendertage in `Europe/Berlin`, unabhängig von der Uhrzeit.
- Die Monatskacheln der Kalender-Jahresansicht zeigen die genaue Anzahl belegter Tage und färben sich je nach Anzahl und Schulfilter.
- Frühere Fälle für einzelne Fahrtrichtungen bleiben im Archiv. Ein kombinierter Vorschlag erhält einen eigenen Bearbeitungsstand.
- Die Planung umfasst alle künftigen Abfahrten zu erfassten Lehrgängen. Der Versand und die Kontaktfreigabe bleiben deaktiviert.

## 0.7.2

- BMS ermittelt mögliche Fahrgemeinschaften für alle bereits erfassten künftigen Hin- und Rückfahrten. Passende Fälle für Lehrgänge im nächsten Jahr können dadurch schon jetzt zur Planung erscheinen.

## 0.7.1

- Mögliche Rückfahrten werden wie Hinfahrten nach Schule und Kalendertag ermittelt. Hin- und Rückrichtung bleiben getrennt.
- Im **Postfach** lässt sich einmalig ein Adressnachtrag für bereits verarbeitete Nachrichten starten. Der lesende Abgleich ergänzt ausschließlich fehlende Teilnehmeradressen bei eindeutiger Zuordnung und zeigt den Fortschritt an.

## 0.7.0

- Mögliche Hinfahrten werden bei bestätigten Lehrgängen an derselben Schule und mit Beginn am selben Kalendertag auch bei unterschiedlichen Startzeiten angezeigt. Für Rückfahrten dürfen die Endzeiten am selben Tag höchstens 60 Minuten auseinanderliegen.
- BMS speichert passende Fahrgemeinschaften als Fälle. Unter **Fahrgemeinschaften** lassen sich offene Fälle prüfen und abschließen. Der Hintergrunddienst gleicht die Fälle standardmäßig im Abstand von zwei Minuten ab. Der Abgleich kann auch manuell gestartet werden.
- Bestätigungsmails können eine Teilnehmeradresse liefern, wenn der Anzeigename im ursprünglichen An-Feld eindeutig mit dem Teilnehmer übereinstimmt. Frühere Importe werden dadurch nicht erneut verarbeitet. Der Versand bleibt deaktiviert.

## 0.6.0

- Die Jahresansicht verlinkt jeden Monat direkt mit der Monatsansicht. Im Monatsplan stehen Wochentage neben den Datumsangaben. Die Navigation benennt die verfügbaren Ansichten und Zeiträume.
- Klärungsfälle zeigen die beim Import erkannten Angaben und erklären die Folgen der jeweiligen Entscheidung. Bei älteren Fällen ist die Anzeige auf die damals gespeicherten Angaben beschränkt.
- Die Buchungen eines Teilnehmerprofils unterscheiden Hinweise auf mögliche Doppelbuchungen von zeitlichen Überschneidungen. Die Hinweise lösen keine automatische Zusammenführung aus.

## 0.5.0

- Der Import kann die Teilnehmeradresse aus dem ursprünglichen An-Feld einer Lehrgangsmail übernehmen. CC und hinterlegte Funktionsadressen bleiben dabei unberücksichtigt.
- Weitere Buchungen mit derselben normalisierten E-Mail-Adresse und übereinstimmendem Namen verwenden dasselbe Teilnehmerprofil. Konflikte erscheinen unter **Klärung**.
- Unter **Buchungen** lässt sich die Teilnehmeradresse nach Prüfung manuell ergänzen. Frühere Importe werden nicht pauschal erneut verarbeitet. Der Versand bleibt deaktiviert.

## 0.4.0

- Der Kalender bietet eine Jahresansicht mit Lehrgangsterminen nach Monaten.
- Die Übersicht zeigt anstehende Lehrgänge mit Beginn und Ende.
- Unter **Buchungen** zeigt die Spalte **Zeitraum** den Beginn und das Ende des Lehrgangs.

## 0.3.0

- Neue Klärungsfälle zeigen den konkreten Grund, etwa fehlende Buchungsdaten, eine mehrdeutige Zuordnung oder einen Widerspruch zu einer bestehenden Buchung. Bei älteren Fällen bleibt der Grund als nicht erfasst gekennzeichnet.
- Der Kalender zeigt Lehrgangszeiträume nach Schule in einer Wochen- und Monatsansicht. Ein Klick auf einen Termin öffnet die Details mit Beginn, Ende und zugehörigen Buchungen.
- Der Schulfilter gilt für die gewählte Ansicht. Dieselben Termine sind zusätzlich als zugängliche Liste verfügbar.

## 0.2.0

- Geschützte BMS-Übersicht mit filterbaren Buchungen, Lehrgangskalender und Klärungsliste.
- Synthetische Beispiel-EML mit Vorschau und bewusst ausgelöstem Testimport.
- Lokale Feuerwehr-Stammdaten mit optionalen Koordinaten.
- Zeitlich passende Hin- und Rückfahrten als anonymisierte Hinweise.
- Lesender IMAP-Import mit TLS, Wiederanlauf und Duplikaterkennung. Zugang kann im Browser hinterlegt und verschlüsselt gespeichert werden.
- Genehmigungen und Bestätigungen können dieselbe eindeutige Buchung aktualisieren. Mehrdeutige Ereignisse bleiben zur Klärung offen.
- GitHub-Prüfungen mit PostgreSQL und GitHub-Vorabversionen für geprüfte Versions-Tags.

Der Versand bleibt deaktiviert. Teilnehmerportal, Fahrgemeinschaftsvermittlung und Freigabe von Kontaktdaten folgen in späteren Versionen.

## 0.1.0

- Django- und PostgreSQL-Grundstruktur mit Docker Compose und Caddy-Anbindung.
- Isolierte Vorschau für synthetische EML-Dateien in Browser und Konsole.

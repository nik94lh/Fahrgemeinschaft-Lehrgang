# Datenschutz und Sicherheit

## Erster Testbetrieb

In Entwicklung und Serverdemo dürfen nur synthetische oder ausreichend anonymisierte Daten verwendet werden. Keine echten Postfächer, Originalnachrichten, Bestätigungslinks oder Originaldaten in die Testumgebung übernehmen. Zugangsdaten gehören in die lokale bzw. serverseitige Konfiguration außerhalb der Versionsverwaltung.

Die Vorschau verarbeitet eine Datei lokal. Sie ist für eine autorisierte Bedienperson gedacht und kann die fachlich erkannten Teilnehmerangaben anzeigen. Der Server-Testhost und seine Buchungsübersicht erfordern Zugriffsschutz. Ausgabe und Fehlermeldungen mit personenbezogenen Daten gehören weder in Tickets noch in gemeinsame Protokolle. Testbuchungen und Simulationen verwenden fiktive Teilnehmende und lokale Mailvorschauen.

## Freigabe des lesenden Postfachimports

Lesender IMAP-Import kann auf dem zugriffsgeschützten Server für bis zu vier Eingänge aus freigegebenen Kopienpostfächern aktiviert werden. Der Betreiber prüft vor Nutzung echter Lehrgangsdaten den zulässigen Zweck, die Zugriffsberechtigungen und die Aufbewahrung. Postfachpasswörter können auf dem geschützten HTTPS-Host eingegeben werden. BMS speichert sie verschlüsselt und zeigt sie nach dem Speichern nicht mehr an. Serveradministratoren können alternativ eine geschützte Umgebungskonfiguration verwenden. Der Schlüssel für die Verschlüsselung gehört getrennt von der Datenbanksicherung aufbewahrt. Rohmails, Bestätigungslinks und Mailpasswörter werden weder in der Weboberfläche noch in Protokollen ausgegeben. Der Import speichert fachliche Felder und Zuordnungsinformationen, die für den Zweck erforderlich sind.

Echte Fahrgemeinschaftsmails sind standardmäßig deaktiviert. Administratoren erteilen die Versandfreigabe im geschützten HTTPS-Bereich. Für den Pilotversand können sie die Empfänger auf bestimmte Adressen begrenzen. Einladungen enthalten Zugang und Termin. Kontaktdaten anderer Personen werden nur im Teilnahmeportal angezeigt, solange die Freigaben gültig sind.

Die optionale Erinnerung gehört zur jeweiligen Teilnahmeabfrage und ist zunächst ausgeschaltet. Vor dem Aktivieren die Information der Eingeladenen und die Rechtsgrundlage auch für die Erinnerung prüfen. Der Versand setzt eine ausstehende Antwort und einen bestätigten Einladungsversand voraus.

Bei einer Stornierung entzieht BMS den Teilnahmezugang für laufende und bevorstehende Fahrten. BMS beendet die Freigabe und entfernt die Telefonnummer, die Feuerwehrangabe und die Kontaktwege der bisherigen Teilnahme. Frühere Antworten und die Zustellhistorie bleiben der ursprünglichen Teilnahme zugeordnet. Eine neue Einladung führt zu einer neuen Entscheidung.

Der Kalenderexport ist an die aktuelle Teilnahmesitzung gebunden. Er enthält weder Zugangsdaten noch Kontaktdaten anderer Beteiligter. Die heruntergeladene Datei bleibt auch nach einer Stornierung auf dem Gerät oder im persönlichen Kalender. BMS kann diese Kopie weder ändern noch zurückrufen.

Für den Aktivitätsverlauf speichert BMS bei einem Antwortwechsel die vorherige Antwort und deren Zeitpunkt mit Bezug zur Teilnahme. Das Löschen des Teilnahme-Datensatzes löscht diese Antwortwechsel mit. Der Verlauf zeigt keine Namen, Kontaktdaten oder Zugangscodes. Auch zusammengefasste Zeitpunkte können in kleinen Gruppen Rückschlüsse auf einzelne Personen zulassen. Beziehe die Antwortwechsel in das Löschkonzept ein.

Der Mail-Eingang erfasst je IMAP-Zustellung den Abrufzeitpunkt, die IMAP-Nummer, das Ergebnis und bei lesbaren Nachrichten die erkannten fachlichen Felder einschließlich einer eindeutig erkannten Teilnehmeradresse. Die Ansicht ist für den zugriffsgeschützten HTTPS-Betrieb vorgesehen. Das angezeigte Versanddatum stammt aus dem Mailkopf. Mailtext, Anhänge und Bestätigungslinks verbleiben im Originalpostfach. Wird ein zugehöriges Buchungsereignis gelöscht, werden dessen Mail-Einträge mitgelöscht. Berücksichtige das Journal bei den betrieblichen Aufbewahrungs- und Löschfristen.

Die interne **Einsicht** ist für die Betreuung aktueller Fahrgemeinschaften vorgesehen. Sie zeigt berechtigten Personen Namen und Buchungs-IDs der Beteiligten, Lehrgang, Fahrtzeitraum, Antwortstand und bei gegenseitiger Zustimmung die Namen sowie die gewählten Kontaktwege der jeweils sichtbaren Kontakte.

Zur Fehlersuche sehen ausschließlich aktive BMS-Administratoren zusätzlich die Kontaktdaten, die der ausgewählten Person in dieser Fahrtwoche angezeigt werden. Das umfasst die freiwillige Feuerwehrangabe, die E-Mail-Adresse bei Freigabe für E-Mail und die Telefonnummer bei Freigabe für WhatsApp oder Anrufe. Nach einem Widerruf entfällt die Anzeige beim nächsten Abruf. Die Einsicht erzeugt keine Teilnehmersitzung und zeigt keine Zugangscodes. Das Zusatzrecht **Teilnehmeransicht einsehen** allein schaltet die Kontaktdaten nicht frei. Beschränke die Berechtigungen auf zuständige Personen und berücksichtige den administrativen Zugriff und seinen Zweck in den Datenschutzhinweisen des Betreibers.

Bei einer aktiven Teilnahme sehen nur BMS-Administratoren in der Einsicht, ob und wann zuletzt ein Zugangscode erfolgreich eingelöst wurde. Dafür verwendet BMS den bereits für die Einmalverwendung gespeicherten Zeitpunkt. Er bezieht sich auf die ausgewählte Teilnahme und Fahrtwoche. Daraus geht weder hervor, wer den Code eingegeben hat, noch ob eine E-Mail gelesen wurde. Das Öffnen der Einsicht erfasst keine zusätzlichen Nutzungsdaten. Berücksichtige den Zugriff zur Fehlersuche und die Aufbewahrung der Einlösezeiten in den Datenschutzhinweisen und im Löschkonzept.

## Vor dem Produktivbetrieb

Der Betreiber bestimmt vor der ersten Kontaktaufnahme die Rechtsgrundlage für Import, Abgleich und Einladung. Die spätere Einwilligung im Portal betrifft die Freigabe der Kontakte. Datenschutzhinweise müssen den tatsächlichen Verantwortlichen, gegebenenfalls den Datenschutzbeauftragten, Zwecke und Rechtsgrundlagen, Empfänger, Speicherfristen oder Kriterien, Betroffenenrechte und Beschwerdemöglichkeiten benennen. Für Daten, die BMS über Dritte erhält, ist die Information nach Art. 14 DSGVO zu prüfen. [DSGVO, Art. 6 und 12–14](https://eur-lex.europa.eu/legal-content/DE/TXT/PDF/?uri=CELEX%3A32016R0679)

Die Bereitstellung sieht ein öffentliches Impressum mit Name und Anschrift des Betreibers und gegebenenfalls der vertretungsberechtigten Person vor. Weitere Pflichtangaben richten sich nach Betreiber und Angebot. [§ 18 MStV](https://www.gesetze-bayern.de/Content/Document/MStV-18) · [§ 5 DDG](https://www.gesetze-im-internet.de/ddg/__5.html)

Die Kontaktdatenfreigabe setzt ausdrückliche gegenseitige Zustimmung zur konkreten Fahrt voraus. Bei Gruppen sind die Zustimmungen entsprechend den Personen und Datenempfängern zu prüfen. Ein Widerruf stoppt künftige Freigaben und ist mit Zeitpunkt und Zweck nachvollziehbar zu dokumentieren. Die dauerhafte Speicherung der Heimatfeuerwehr erfordert eine gesonderte Zustimmung.

Für Buchungen, Mailbelege, Versandstatus und Kontaktdaten gelten getrennt festzulegende Aufbewahrungsfristen. Ein abgelaufener Portalzugang entzieht den Zugriff, seine gespeicherten Daten haben eigene Löschfristen. Das Reiterrecht **Mail-Eingang** erlaubt die Einsicht in erkannte Namen und Adressen. Beschränke es auf die zuständigen Personen. Prüfe die Protokollierung beim Proxy und vermeide Querystrings von Suchen mit Namen oder Buchungsreferenzen in Zugriffsprotokollen.

Im Produktivmodus darf der automatische Import nur aus einem freigegebenen Kopienordner mit kontrollierter Zustellung beim Mailanbieter Buchungs- und Kontaktdaten verändern. Der Betreiber prüft die Herkunft beim Anbieter und beschränkt den Schreibzugriff auf den Ordner. Die Freigabe erteilt ein BMS-Administrator unter **Postfach**. Nachrichten aus anderen Eingängen erscheinen zur manuellen Prüfung mit den erforderlichen Buchungsangaben im Mail-Eingang. [Freigabe eines Importordners](MAILIMPORT.md#automatische-übernahme-im-produktivmodus-freigeben)

## Technische Schutzmaßnahmen

- Rollen und Berechtigungen für Administration, Importprüfung, Vermittlung, Versand und Datenschutz verbindlich festlegen. Zugriffe auf personenbezogene Daten auf die notwendige Rolle begrenzen.
- Persönliche Links mit zufälligen, ausreichend langen Token ausgeben. Serverseitig nur Hashes speichern, eine Gültigkeitsdauer erzwingen und Widerruf unterstützen. Token auch aus URLs in Protokollen und Referer-Informationen fernhalten.
- Bei Webaktionen CSRF-Schutz und serverseitige Berechtigungsprüfungen erzwingen. Datenbankzugriffe parametrisieren, E-Mail-HTML in Text umwandeln und Formulareingaben sicher ausgeben. Anmeldung und Teilnehmerlinks gegen zu viele Anfragen absichern.
- E-Mails, Protokolle und Fehlerdaten auf notwendige Angaben beschränken. Beim IMAP-Import nur den dafür eingerichteten Ordner lesend öffnen und Nachrichten abrufen, ohne den Lesestatus zu ändern.
- Feuerwehrkoordinaten lokal auswerten. Keine Teilnehmerdaten an Geocoding-, Tracking-, Analyse- oder Werbedienste senden.
- Konfigurierbare Löschung und Anonymisierung nach Datenkategorie vorsehen. Zwei Monate im Dashboard sind ein Anzeigezeitraum. Die Löschfristen sind gesondert festzulegen.
- Für den Betrieb verschlüsselte, zugriffsbeschränkte Backups, getrennte Schlüsselverwaltung, Löschfristen und erprobte Wiederherstellung festlegen. Die Erwartungen an Wiederherstellungszeit und tolerierbaren Datenverlust muss der Betreiber definieren.

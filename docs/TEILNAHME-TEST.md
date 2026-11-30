# Teilnehmerabfrage testen

Die Testabfrage verwendet fiktive Buchungen und bereitet Einladungen und Benachrichtigungen als Mailvorschauen vor. Das Teilnahmeportal ist über einen separaten HTTPS-Host erreichbar. Testbuchungen verwenden E-Mail-Adressen mit der Endung `.invalid` und fiktive Telefonnummern wie `000 000 001`.

## Getrennte Entwicklungsumgebung verwenden

Das Server-Overlay aktiviert den Produktivmodus. Für die Simulation genügt der lokale Start mit `compose.dev.yaml`. Unter **Fahrgemeinschaften → Teilnehmerabfrage testen** lässt sich der Ablauf ohne angeschlossenes Postfach im Arbeitsbereich durchspielen.

Für die folgenden Schritte mit getrenntem Teilnahmeportal brauchst du eine isolierte HTTPS-Entwicklungsinstanz mit eigener Datenbank und eigenen Hostnamen. Setze `BMS_HTTPS=1` und `BMS_PRODUCTION=0` und verwende einen separaten `BMS_RIDE_PORTAL_HOST`. Verwende im Caddy-Hostblock die Entwicklungs-Hostnamen und die Adresse des isolierten Webdienstes, wie sie aus dem Proxy erreichbar ist. [Server- und Proxy-Konfiguration](ARCHITEKTUR.md#bereitstellung-auf-dem-server)

## Rückmeldungen und Widerruf durchspielen

1. Unter **Buchungen → Buchung anlegen** drei fiktive Personen als bestätigte Testbuchungen für denselben zukünftigen Präsenztermin erfassen. Verwende je Person eine eigene Adresse, etwa `person-eins@example.invalid`.
2. Auf der Testkachel unter **Fahrgemeinschaften** die Testabfrage starten. Administratoren können mit **Automatik** im Kopfbereich den Start innerhalb des Vorlaufs einschalten. Den Vorlauf legst du unter **Einstellungen** fest.
3. Die Links aus den Einladungsvorschauen in getrennten Browserprofilen öffnen und dort jeweils **Öffnen** wählen. Der persönliche Code mit vier Gruppen zu je vier Zeichen kann auch eingegeben werden. Die Vorschau-Codes sind einmal verwendbar. Zum Wechseln zwischen Personen von Beginn an getrennte Browserprofile verwenden.
4. Eine Zusage mit Freigabe der E-Mail-Adresse und eine Zusage mit einem telefonischen Kontaktweg erfassen. Die beiden Personen können die freigegebenen Angaben der jeweils anderen abrufen. Die dritte Person sieht die Kontakte erst nach eigener Zusage und Freigabe.
5. Auf der Fahrgemeinschaftskachel die offenen Antworten, Zusagen, Absagen und den Status der Kontaktfreigabe prüfen. Blau zeigt offene Rückmeldungen an. Bei mindestens zwei gültigen Freigaben ist die Kachel grün und BMS erstellt für beide eine Mailvorschau. Endet die Abfrage ohne aktuelle Freigabe, ist die Kachel rot.
6. Eine Zusage über denselben Zugang zurückziehen. Bei den übrigen Zusagenden erscheint ein Hinweis zum Widerruf. Wenn nur noch eine Zusage vorliegt, blendet das Portal die Kontaktliste aus.

Der Kopf des Teilnahmeportals zeigt die Zahl der möglichen Mitfahrenden und die Zahl der aktuell geteilten Kontakte. Gibt eine weitere eingeladene Person ihre Kontakte frei, erhalten die bereits verbundenen Personen eine eigene Update-Vorschau.

Eine neue Sitzung gilt höchstens 24 Stunden. Der Zugriff endet spätestens 24 Stunden nach dem Buchungsende. Das Teilnahmeportal prüft bei jedem Zugriff die Zuordnung zur ursprünglichen Buchung. Bei Stornierung oder Wechsel des Kontakts erlischt der Zugriff.

Für reguläre Buchungen erstellt BMS einen einmal verwendbaren Code mit 24 Stunden Laufzeit je versendeter E-Mail. Wenn ein neuer Zugang nötig ist, kann eine berechtigte Person die Nachricht im Arbeitsbereich erneut an die hinterlegte Adresse senden. Bereits vor der Umstellung verschickte Codes bleiben bis zu ihrem bisherigen Ablauf einmal verwendbar.

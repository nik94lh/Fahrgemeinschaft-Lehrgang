# Architektur

## Komponenten

Django stellt die Übersicht unter `/`, die Buchungsliste unter `/buchungen/`, die Klärungsfälle unter `/klaerung/`, den Monatskalender unter `/kalender/`, mögliche Fahrten unter `/fahrgemeinschaften/` und die EML-Vorschau unter `/vorschau/` und den Statusendpunkt unter `/health/` bereit. Unter `/postfach/` lässt sich der IMAP-Abruf im HTTPS-Betrieb einrichten. Gunicorn betreibt den Webdienst. PostgreSQL hält die relationalen Daten. Compose startet den Webdienst `web` und die Datenbank `db`. Die Konfiguration kommt aus Umgebungsvariablen. Die Anwendung verwendet Deutsch und `Europe/Berlin`. Außerhalb von Compose nutzt Django ohne gesetzten `DB_HOST` eine lokale SQLite-Datenbank. Die isolierte EML-Vorschau nutzt die Python-Standardbibliothek und benötigt weder Datenbank noch Netzwerk.

Der Dienst `mailbox-worker` ruft bis zu vier aktivierte IMAP-Eingänge per TLS und lesend ab. Die Eingänge haben eigene Abrufpositionen. Der Dienst verarbeitet außerdem vorgemerkte Fahrgemeinschaftsmails gemäß der Versandfreigabe in BMS. Der Webprozess stellt die Konfiguration bereit und legt Versandaufträge in der Datenbank ab. Die Datenbank speichert Postfachpasswörter mit Fernet verschlüsselt. Der dafür abgeleitete Schlüssel hängt am serverseitigen `BMS_SECRET_KEY`.

## Domänenmodell

| Entität | Zweck |
| --- | --- |
| `Course` | Lehrgangsart |
| `CourseSession` | Konkreter Termin mit Schulstandort und Beginn und Ende als zeitzonenbewusste Zeitpunkte |
| `CourseSeat` | Platz am Termin mit aktuellem Status, aktuellem Teilnehmer und optionaler eindeutiger Buchungsreferenz |
| `Participant` | Teilnehmer als eigenständige Entität, die an mehreren Terminen vorkommen kann |
| `FireBrigade` | Feuerwehr-Stammdaten für spätere Zuordnung und lokale Distanzberechnung |
| `EmailEvent` | Erkanntes Mailereignis einschließlich SHA-256-Fingerabdruck und optionalem Bezug zum Platz |
| `BookingHistory` | Änderung an einem Platz mit vorherigem und neuem Teilnehmer und Status sowie optionalem Bezug zum Ereignis |
| `RideCase` | Gespeicherter Fahrgemeinschaftsvorschlag mit Schulstandort, Hin- und Rückfahrt, Buchungen und Bearbeitungsstand. Frühere Einzelfahrten bleiben als Altfälle erhalten. |
| `Carpool` und `CarpoolMember` | Modell für eine spätere tatsächlich vermittelte Fahrt in einer Richtung und ihre Mitglieder |
| `Consent` | Zweckgebundener Einwilligungsnachweis einschließlich Erteilung, Gültigkeitskontext und Widerruf |

Eine vorhandene externe Platzreferenz wird innerhalb der ausgewerteten Quelle als eindeutig angenommen. Gleichartige Termine dürfen vorkommen. Die spätere Zuordnung muss Mehrdeutigkeit erkennen. Ein Platz kann im Laufe der Zeit verschiedene Teilnehmer haben. Mehrere Ereignisse können denselben Platz betreffen. Die EML-Vorschau analysiert die Datei zunächst ohne Speicherung. Die separate Aktion **Testmail importieren** übernimmt fachliche Felder aus synthetischen Testdateien. Diese Funktion und der IMAP-Import nutzen dieselbe konservative Buchungszuordnung. Die Datenbank erzwingt eindeutige SHA-256-Fingerabdrücke für gespeicherte E-Mail-Ereignisse. Der manuell beauftragte Adressnachtrag liest historische Nachrichten bis zur beim Start festgehaltenen UID-Grenze des regulären Abrufs. Er ergänzt eine fehlende Adresse nur, wenn der Fingerabdruck einem bereits angewendeten Ereignis entspricht und die Nachricht dasselbe Teilnehmerprofil eindeutig belegt. Die Buchungszuordnung, Buchungsstatus und vorhandene Adressen werden durch den Nachtrag nicht verändert. Mehrdeutige Nachrichten erscheinen unter **Klärung**. Dort können Bedienpersonen Fälle zuordnen, begründet verwerfen oder nach Prüfung von Platz und Beteiligten eine Ummeldung erfassen. Die Freigabe von Fahrgemeinschaften folgt in späteren Phasen.

Die Ermittlung kombiniert Hin- und Rückfahrt zu einem Fahrgemeinschaftsvorschlag. Der Schlüssel enthält Schule, Hin- und Rückfahrttag des Fahrabschnitts sowie die Unterscheidung zwischen Test- und regulären Buchungen. BMS leitet die Abschnitte in `Europe/Berlin` aus der bestätigten Buchung ab. Volle Wochenenden zwischen Lehrgangstagen trennen die Fahrabschnitte unabhängig von der Lehrgangsdauer. Beginn und Ende des Kalendertermins bleiben erhalten. Die inneren Fahrtzeiten stehen zur Abstimmung offen und gehen nur als Tagesgrenzen in die technische Fristberechnung ein.

Ein Vorschlag erfordert mindestens zwei verschiedene Teilnehmerprofile. Buchungen mit offenen Klärungsfällen bleiben ausgeschlossen. Ein Hintergrunddienst gleicht bevorstehende Abschnitte standardmäßig im Abstand von zwei Minuten ab. Die Verwaltungsoberfläche zeigt aktuelle Eignung und manuellen Bearbeitungsstand. Der Bearbeitungsstand bleibt bei einem vorübergehend entfallenen Treffer gespeichert. Einladungen, Antworten und Kontaktfreigabe beziehen sich auf den jeweiligen Vorschlag und damit auf einen Fahrabschnitt.

## Bereitstellung auf dem Server

Die Verwaltung läuft unter `portal.bms-ab.de` mit `bms.planspielplatte.de` als Ersatzzugang. Das Teilnahmeportal läuft unter `mitfahren.bms-ab.de`. Caddy läuft im Container `proxy-caddy-1` und ist auf dem Server mit dem Docker-Netz `fpp-web` verbunden. Das Server-Overlay aktiviert HTTPS und den Produktivmodus für Webdienst und Postfachdienst.

1. Lege bei einer Neuinstallation eine eigene Konfiguration auf Basis von `.env.example` an. Erzeuge einen eigenen zufälligen `BMS_SECRET_KEY` mit mindestens 50 Zeichen und ein eigenes Datenbankpasswort. Bewahre den Schlüssel geschützt und getrennt von Datenbanksicherungen auf. Nach einem Schlüsselwechsel muss das Postfachpasswort erneut eingetragen werden. Setze `BMS_ALLOWED_HOSTS=portal.bms-ab.de,bms.planspielplatte.de`, `BMS_CSRF_TRUSTED_ORIGINS=https://portal.bms-ab.de,https://bms.planspielplatte.de`, `BMS_RIDE_PORTAL_HOST=mitfahren.bms-ab.de` und `BMS_DEBUG=0`.
2. Starte die Datenbank, führe die Migrationen aus und starte die App mit dem Server-Overlay. Der Webdienst ist im bestehenden externen Netz `fpp-web` unter `bms-web:8000` erreichbar. Compose veröffentlicht keinen BMS-Port am Server.
3. Richte in `/srv/fpp/proxy/conf/Caddyfile` die öffentlichen HTTPS-Hosts ein. Die Verwaltung verwendet persönliche BMS-Konten. Auf dem Teilnahmehost begrenzt Caddy den Zugriff auf die Routen für Teilnahme und Rechtstexte. Übernimm die Größenbegrenzung und die Weiterleitungsheader nur in den BMS-Blöcken.
4. Prüfe den Statusendpunkt `/health/` per HTTPS und öffne die Weboberfläche mit den eingerichteten Zugangsdaten. Halte den IMAP-Abruf bis zur ausdrücklichen Freigabe deaktiviert. Für Prüfung aus Codex benötigt die Umgebung eine Netzwerkfreigabe für den Hostnamen.

```bash
docker compose -f compose.yaml -f compose.server.yaml up -d --wait db
docker compose -f compose.yaml -f compose.server.yaml run --no-deps --rm --build web python manage.py migrate
docker compose -f compose.yaml -f compose.server.yaml up -d
```

```caddyfile
portal.bms-ab.de, bms.planspielplatte.de {
    request_body {
        max_size 2097152
    }
    reverse_proxy bms-web:8000 {
        header_up -Authorization
        header_up X-Forwarded-For {http.request.remote.host}
        header_up X-Forwarded-Proto {http.request.scheme}
    }
}

mitfahren.bms-ab.de {
    redir / /teilnahme/ 302
    @teilnahme path /teilnahme/ /teilnahme/antwort/ /teilnahme/code.js /impressum/ /datenschutz/
    handle @teilnahme {
        request_body {
            max_size 16384
        }
        reverse_proxy bms-web:8000 {
            header_up -Authorization
            header_up X-Forwarded-For {http.request.remote.host}
            header_up X-Forwarded-Proto {http.request.scheme}
        }
    }
    handle {
        respond 404
    }
}
```

```bash
sudo docker exec proxy-caddy-1 caddy validate --config /etc/caddy/Caddyfile &&
sudo docker exec proxy-caddy-1 caddy reload --config /etc/caddy/Caddyfile

curl --fail https://portal.bms-ab.de/health/
```

Caddy beschafft das Zertifikat, wenn DNS und öffentliche Erreichbarkeit für die Zertifikatsprüfung stimmen. Das Beispiel setzt Caddy ab 2.10 als direkt erreichbaren HTTPS-Proxy voraus. Für die Verwaltung gelten 2 MiB pro Anfrage und 1 MiB pro EML-Datei. Der Teilnahmehost akzeptiert bis zu 16 KiB pro Anfrage.

Binde an `fpp-web` ausschließlich vertrauenswürdige Dienste. Begrenze den direkten Zugang zu Gunicorn auf Caddy. Setze `BMS_TRUSTED_PROXY_NETWORKS` auf Caddys tatsächliche Quell-IP am Webcontainer oder auf das ausschließlich für die Proxy-Verbindung reservierte private Netz. Die Variable akzeptiert IPv4- oder IPv6-Adressen und CIDR-Netze als kommaseparierte Liste. Plane bei einer festen Adresse auch die Wiederherstellung des Containers mit dieser Adresse ein. Prüfe nach einer Änderung Anmeldung und Healthcheck und passe die Freigabe bei einem Netzwechsel zusammen mit Caddy an. Bei einem vorgeschalteten CDN muss Caddy dessen Quellen ausdrücklich vertrauen und nur die daraus ermittelte Client-IP weitergeben.

### Schutz der Teilnahmeseite

Auf dem Teilnahmehost begrenzt BMS die Last pro Webprozess und Quelladresse bereits vor dem Laden der Sitzung und dem Auswerten von Formularen. Seitenaufrufe, Anmeldeformulare und Rückmeldungen haben getrennte Kontingente. Bei Überlastung antwortet BMS mit HTTP 429 und einer Wartezeit. Für Formulare ist eine bekannte Länge bis 16 KiB erforderlich. Das Größenlimit im Caddy-Beispiel muss auf bestehenden Servern separat übernommen werden.

Für **Neuen Code anfordern** gelten zusätzlich pro Kalenderminute über alle Webprozesse hinweg höchstens zehn Versuche pro IPv4-Adresse bzw. IPv6-/64-Netz, zehn pro E-Mail-Adresse und 60 insgesamt. Bei einer gültig formatierten Adresse erscheint nach dieser Prüfung dieselbe Bestätigung, auch wenn keine passende Fahrt existiert oder kein Versand vorgemerkt wurde.

Je Zieladresse dürfen höchstens drei Anforderungen in den letzten 60 Minuten und sechs in den letzten 24 Stunden einen Versand auslösen. Zwischen zwei Versandvorgängen liegen mindestens fünf Minuten. Mehrere gleichzeitig vorgemerkte Codes für unterschiedliche Fahrten zählen zusammen. Die Grenzen gelten für die Selbstbedienung. Einladungen und manuelle Nachsendungen aus der Verwaltung bleiben möglich.

Bei großen verteilten Angriffen können bereits Netzwerk oder Proxy ausgelastet sein. Dafür ist zusätzlicher Schutz beim Netzbetreiber oder an einem vorgeschalteten Proxy erforderlich.

### Öffentliche Infoseite aktualisieren

Caddy liefert `bms-ab.de` unabhängig von Django aus. Die Vorlage `ops/info_page.html` bleibt eine statische Seite ohne Anmeldung, Links oder externe Ressourcen. Der Webcontainer erhält keinen Zugriff auf die Proxy-Konfiguration oder den Docker-Socket.

#### Einmalige Einrichtung ab BMS 0.47.0

Zuerst die Installation der neuen Version im laufenden Webdienst bestätigen. Verwende dann im geprüften Checkout dieses Stands auf dem Server einmalig folgenden Befehl.

```bash
sudo python3 -I ops/install_info_page.py --automatic
```

Voraussetzungen sind ein als root laufender `bms-deploy.service` mit `Type=oneshot`, genau ein aktiver Compose-Webdienst mit Alias `bms-web` im Netz `fpp-web` und das in `proxy-caddy-1` unter `/etc/caddy` eingehängte Verzeichnis `/srv/fpp/proxy/conf`. Der bestehende Block für `bms-ab.de` muss die bekannte Vorlage mit `respond @info <<HTML`, die Standard-CSP und die Einschränkung auf GET und HEAD für `/` enthalten. Abweichende Inhalte zuerst prüfen.

Das Skript prüft, ob die Datei im Caddy-Container sichtbar ist. Es ersetzt nur die eingebettete Infoseite durch eine statische Dateiauslieferung, ergänzt bei Bedarf die Freigabe für das eingebettete Favicon und prüft das Caddyfile. Vor dem Austausch entsteht eine Sicherung unter `/root/Caddyfile-*.bak`. Bei einem fehlgeschlagenen Neuladen stellt das Skript die vorherige Konfiguration wieder her. Prüfe danach `https://bms-ab.de/` und die getrennten Hosts für Verwaltung und Teilnahme.

#### Betrieb und Rückkehr zur eingebetteten Seite

Der Dienst lädt den einmalig installierten Helfer `bms-info.py` über `70-bms-info.conf` in `/etc/systemd/system/bms-deploy.service.d/`. Nach erfolgreichen Dienstläufen liest der Helfer die Datei `/opt/bms-info-page.html` aus dem laufenden Webcontainer als Benutzer `bms`. Nur bei Änderungen ersetzt er `/srv/fpp/proxy/conf/bms-info/index.html` atomar. Caddy braucht dafür keinen Neustart. Fehlende, unplausible oder über 256 KiB große Vorlagen werden abgewiesen. Die bisherige Datei bleibt verfügbar, auch wenn eine ältere BMS-Version ohne Vorlage gestartet wird. Fehler erscheinen in `sudo journalctl -u bms-deploy.service -n 60 --no-pager` und verhindern keine Portalupdates.

Für die Rückkehr zur eingebetteten Seite nur den Block für `bms-ab.de` aus der Sicherung wiederherstellen, Caddy validieren und neu laden. Erst nach der Prüfung die beiden oben genannten Dateien aus dem Dienstverzeichnis entfernen und `sudo systemctl daemon-reload` ausführen. Für die manuelle Aktualisierung der eingebetteten Variante bleibt `sudo python3 -I ops/install_info_page.py` verfügbar.

### PostgreSQL-Rollen getrennt betreiben

Das optionale Overlay [compose.db-roles.yaml](../compose.db-roles.yaml) trennt die Datenbankkonten. `DB_USER` und `DB_PASSWORD` bleiben beim Bootstrap-Administrator des PostgreSQL-Containers. `web` und `mailbox-worker` nutzen `bms_runtime` mit Leserechten und DML im BMS-Schema. Nur der einmalige Dienst `migrate` verwendet `bms_migrator` mit DDL-Rechten im BMS-Schema. Beide Anwendungsrollen kommen ohne Superuser-, Rollenverwaltungs- und Datenbankerstellungsrechte aus. Die Rollennamen und Skripte setzen eine eigene BMS-Datenbank auf einem BMS-PostgreSQL-Container voraus.

Bei bestehender Installation verwende für das Bootstrap-Konto die Zugangsdaten, mit denen das vorhandene PostgreSQL-Volume initialisiert wurde. Plane ein Wartungsfenster, lege eine zugriffsgeschützte Datenbanksicherung an und prüfe die Wiederherstellung. Halte den Deployment-Timer an und warte auf das Ende eines laufenden Deployment-Dienstes. Bei einer Neuinstallation starte zuerst nur `db`.

Ergänze `.env` mit zwei getrennten zufälligen Werten für `BMS_DB_MIGRATOR_PASSWORD` und `BMS_DB_RUNTIME_PASSWORD`. Halte `.env` für das Bedienkonto lesbar und die Werte aus Shell-Historie, Git und Protokollen heraus. Führe die folgenden Befehle im BMS-Verzeichnis mit den üblichen Docker-Rechten aus.

```bash
bms_compose=(docker compose -f compose.yaml -f compose.server.yaml -f compose.db-roles.yaml)
"${bms_compose[@]}" up -d --wait db
"${bms_compose[@]}" build web
"${bms_compose[@]}" stop web mailbox-worker
"${bms_compose[@]}" exec -T db sh -ec 'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < ops/provision-db-roles.sql
"${bms_compose[@]}" exec db sh -ec 'exec psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

Gib in der geöffneten `psql`-Sitzung die Passwörter aus `.env` über die verdeckten Abfragen ein.

```text
\password bms_migrator
\password bms_runtime
\q
```

```bash
"${bms_compose[@]}" run --no-deps --rm migrate
"${bms_compose[@]}" up -d --no-build web mailbox-worker
```

Prüfe Dienstprotokolle, Healthcheck und Anmeldung. Das Provisionierungsskript überträgt bei einer bestehenden Installation die Tabellen und Sequenzen des Schemas `public` an die Migrationsrolle. Die Datenbank bleibt im Besitz ihres Bootstrap-Kontos. Neue Tabellen und Sequenzen aus Django-Migrationen erhalten die Laufzeitrechte automatisch.

Passe vor dem erneuten Start des Deployment-Timers den eingerichteten Deploy-Befehl an. Er muss für den Start das zusätzliche Overlay verwenden und Migrationen mit `run --no-deps --rm migrate` ausführen. Die bestehende Standardkonfiguration bleibt ohne Overlay verwendbar. Für die Rückkehr zum bisherigen Betrieb stoppe `web` und `mailbox-worker` und starte sie mit `docker compose -f compose.yaml -f compose.server.yaml up -d web mailbox-worker`. Daten und Rollen bleiben dabei erhalten. Ein Rollback der Anwendung und ihrer Datenbankmigrationen richtet sich nach dem jeweiligen Versionswechsel.

### Persönliche Konten

Lege bei einer Neuinstallation nach den Migrationen im BMS-Compose-Verzeichnis das erste persönliche Administratorkonto an. Der Befehl fragt Benutzername und Passwort interaktiv ab.

```bash
sudo docker compose -f compose.yaml -f compose.server.yaml exec web python manage.py createsuperuser
```

Administratoren verwalten unter **Benutzer** die Konten und Reiterrechte. **Bearbeiten** umfasst **Ansehen**. Funktionen, die Buchungen verändern, brauchen zusätzlich das Bearbeitungsrecht für Buchungen. Prüfe in einem privaten Browserfenster die Anmeldung und den direkten Aufruf eines geschützten Buchungslinks.

Rollenvorlagen setzen direkte Berechtigungen. Die Benutzerliste ermittelt die passende Bezeichnung aus den gespeicherten Rechten. Eine reine Gruppenzuordnung vergibt keine BMS-Rechte. Nur ein aktiver Administrator kann über die eigene Bestätigungsseite ein anderes Konto zum Administrator machen. Die Vergabe einer Vorlage im Kontenformular allein genügt dafür nicht.

Die Middleware prüft die Aktionsrechte auch bei direkten Aufrufen. Löschen erfordert zusätzlich das Bearbeitungsrecht des jeweiligen Bereichs. Eine echte Abfrage erfordert neben dem Bearbeiten von Fahrgemeinschaften beide Freigaben für Start und Versand. Der erneute Versand erfordert Bearbeiten und Versand. Der Systemstatus hat ein eigenes Leserecht. Details zu Abgleich und Postfächern folgen den jeweiligen Bereichsrechten, der SMTP-Status bleibt Administratoren vorbehalten.

Beim Update auf 0.42.0 überträgt die Migration `accounts.0010_workspace_action_permissions` die bisherigen direkten Bearbeitungsrechte auf die jeweiligen Zusatzrechte. Bestehende Konten behalten Zugang zum gefilterten Systemstatus. Kontrolliere nach dem Update insbesondere die Lösch- und Versandrechte. Beim Zurückrollen reduziert die Migration unvollständige Kombinationen aus Bearbeitungs- und Aktionsrechten auf Ansehen, damit entzogene Aktionen gesperrt bleiben. Ältere Versionen zeigen den gefilterten Systemstatus wieder allen angemeldeten Konten.

Die Anmeldung begrenzt Formularversuche pro Adresse und pro Kontoname in der gemeinsamen Datenbank. Im HTTPS-Betrieb ermittelt BMS die Adresse aus dem letzten von Caddy weitergegebenen Eintrag, sofern die Anfrage aus einer konfigurierten Proxy-Quelle stammt. BMS speichert für die Begrenzung einen zeitgebundenen Hash und räumt abgelaufene Einträge bei weiteren Anmeldungen auf.

Administratoren können die zusätzliche Anmeldung mit einem Authenticator-Code im eigenen Konto einrichten. Aktiviere die globale Pflicht danach unter **Verwaltung → Sicherheit**. [Einführung und Wiederherstellung](ADMIN-MFA.md)

### BMS-Einstellungen im Portal

Unter **E-Mail → Postfach** verwalten Administratoren die Eingänge und die Freigabe für den automatischen Import. Unter **E-Mail → Versandkonto** richten sie SMTP ein. Die Zustellregeln für den freizugebenden Ordner richtest du beim Mailanbieter ein. Einstellungen für die Domain, den HTTPS-Proxy und PostgreSQL gehören zur Serverbereitstellung. [Mailimport und Versand](MAILIMPORT.md)

## Pilot im Produktivmodus

1. Sichere vor dem Wechsel die Datenbank und die Serverkonfiguration. Prüfe, dass Caddy der einzige öffentliche Zugang zum Webdienst ist und die Anmeldung des Verwaltungsportals sowie das Teilnahmeportal über HTTPS erreichbar sind.
2. Ergänze unter **Verwaltung → Rechtstexte** das Impressum und die Datenschutzhinweise. Speichere Zwischenstände mit **Entwurf speichern**. Wähle **Veröffentlichen**, sobald beide Texte vollständig sind. Prüfe `/impressum/` und `/datenschutz/` auf dem Verwaltungs- und dem Teilnahmehost ohne Anmeldung. Eine bisherige Veröffentlichung aus `BMS_LEGAL_NOTICE_JSON` gilt bis zur ersten Veröffentlichung aus dem Portal.
3. Im Serverbetrieb erscheinen reguläre Buchungen und Vorschläge. Markierte frühere Testeinträge bleiben gespeichert und ausschließlich in der Entwicklungsumgebung sichtbar. Prüfe ältere Einträge aus Testmail-Importen ohne Kennzeichnung einzeln.
4. Speichere das SMTP-Konto mit der Versandfreigabe **Aus** und wähle **Verbindung prüfen**. Trage für den ersten Versuch unter **Pilotadressen** ausschließlich deine beiden erreichbaren E-Mail-Adressen ein. Die Adressen dürfen auf dasselbe Postfach weiterleiten. Der Abgleich behandelt zwei Buchungen mit derselben normalisierten E-Mail-Adresse als dieselbe Person.
5. Prüfe die vorgemerkten Nachrichten und speichere die Versandfreigabe **Pilotversand**. Kontrolliere die Zahl freigegebener Pilotadressen auf der Seite. Halte **Automatik** während des Pilots aus. Lege zwei reguläre Buchungen mit deinen Adressen für denselben künftigen Termin und dieselbe Schule an. Starte die Abfrage auf genau dieser Kachel.
6. Prüfe beide Zustellungen und öffne die Zugänge in getrennten Browsersitzungen. Nach der ersten Zusage ist die Kontaktliste leer. Nach einer zweiten Zusage erscheinen nur die freigegebenen Kontaktwege. Ein Widerruf muss die betroffenen Kontakte aus der Liste nehmen. Für den Übergang zu weiteren Empfängern brauchen die Versandfreigaben und die Reichweite des Pilotfilters eine ausdrückliche Entscheidung.

Mit hinterlegten Pilotadressen sind nur manuelle SMTP-Abfragen möglich. Zum Pausieren schalte den SMTP-Versand im Versandkonto aus. Vorgemerkte Aufträge werden bei erneuter Freigabe wieder verarbeitet, sofern sie zur dann eingestellten Empfängerliste passen.

Bei einem Rollback auf eine Version vor 0.27 erscheinen die zuletzt in BMS veröffentlichten Rechtstexte nur, wenn sie zuvor als öffentliche Fassung in `BMS_LEGAL_NOTICE_JSON` übernommen wurden. Die Einstellung umfasst beide Texte als JSON-Objekt mit den Schlüsseln `impressum` und `datenschutz`.

# Zwei-Faktor-Anmeldung für Administratorkonten

In **Mein Konto → Zwei-Faktor-Anmeldung** bestätigt ein Administrator sein aktuelles Passwort, fügt den angezeigten Schlüssel manuell in einer Authenticator-App hinzu und bestätigt die Einrichtung mit dem aktuellen sechsstelligen Code. Die App muss einen zeitbasierten Code verwenden. BMS speichert den Schlüssel verschlüsselt und beendet bei der Aktivierung die übrigen Sitzungen dieses Kontos.

Die Anmeldung verlangt für eingerichtete Konten immer Passwort und Authenticator-Code. Anmelde- und Einrichtungsschritte laufen nach fünf Minuten ab. BMS akzeptiert jeden Code-Zeitschritt nur einmal.

## Pflicht im Portal aktivieren

1. Richte deinen zweiten Faktor ein und prüfe die Anmeldung in einem privaten Browserfenster. Informiere die übrigen Administratoren über die Umstellung. Halte den autorisierten Serverzugang für die Wiederherstellung bereit.
2. Öffne **Einstellungen → Sicherheit** über HTTPS. Wähle **Verpflichtend**, bestätige dein aktuelles Passwort und speichere die Einstellung.
3. Administratorkonten ohne eingerichteten Faktor gelangen nach dem Passwort in den eigenen Kontobereich und zur Einrichtung. Nach der Einrichtung steht der Arbeitsbereich zur Verfügung.

Die Einstellung **Freiwillige Einrichtung** erlaubt die Nutzung durch Administratorkonten ohne eingerichteten Faktor. Jedes eingerichtete Konto verwendet weiterhin seinen Faktor zur Anmeldung.

Betreiber können die Pflicht mit `BMS_ADMIN_MFA_REQUIRED=1` in der Serverkonfiguration dauerhaft vorgeben. Bei dieser Vorgabe zeigt das Portal die Einstellung zur Information an.

Wenn die MFA-Pflicht bei einem Rückwechsel auf 0.29.0 gelten soll, setze davor `BMS_ADMIN_MFA_REQUIRED=1` in der Serverkonfiguration. Eingerichtete Konten verwenden auch in 0.29.0 ihren Faktor.

## Wiederherstellung

Ein autorisierter Serverbetreiber kann den Faktor nach Prüfung der Identität des Administrators zurücksetzen. Führe den Befehl im BMS-Projektverzeichnis mit dem Compose-Stack der bestehenden Installation aus und ersetze `BENUTZERNAME` durch das betroffene Konto.

```bash
docker compose -f compose.yaml -f compose.server.yaml exec web \
    python manage.py reset_admin_mfa BENUTZERNAME --confirm
```

Der Befehl widerruft die bestehenden Sitzungen und verlangt bei der nächsten Anmeldung eine neue Einrichtung. Das gilt auch bei ausgeschalteter globaler Pflicht. Prüfe bei möglicher Kontoübernahme zusätzlich das Passwort und die vergebenen Rechte.

## Wechsel des Betriebsschlüssels

Der BMS-Betriebsschlüssel schützt die verschlüsselt gespeicherten Authenticator-Schlüssel. Plane einen Wechsel von `BMS_SECRET_KEY` in einem Wartungsfenster und halte den Serverzugang bereit. Nach dem Wechsel müssen die eingerichteten Zweitfaktoren über den Wiederherstellungsbefehl zurückgesetzt und neu eingerichtet werden. Die gespeicherten Postfachpasswörter müssen ebenfalls neu eingetragen werden. Bewahre Betriebsschlüssel und Datenbanksicherungen getrennt auf.

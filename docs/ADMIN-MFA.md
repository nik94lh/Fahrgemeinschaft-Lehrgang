# Zwei-Faktor-Anmeldung für Administratorkonten

In **Mein Konto → Zwei-Faktor-Anmeldung** bestätigt ein Administrator sein aktuelles Passwort, fügt den angezeigten Schlüssel manuell in einer Authenticator-App hinzu und bestätigt die Einrichtung mit dem aktuellen sechsstelligen Code. Die App muss einen zeitbasierten Code verwenden. BMS speichert den Schlüssel verschlüsselt und beendet bei der Aktivierung die übrigen Sitzungen dieses Kontos.

Die Anmeldung verlangt für eingerichtete Konten immer Passwort und Authenticator-Code. Anmelde- und Einrichtungsschritte laufen nach fünf Minuten ab. BMS akzeptiert jeden Code-Zeitschritt nur einmal.

## Einführung auf dem Server

1. Stelle das Update mit der normalen Migration bereit. `BMS_ADMIN_MFA_REQUIRED` ist bei einer bestehenden Installation standardmäßig aus.
2. Richte den zweiten Faktor für die vorhandenen Administratorkonten ein und prüfe die Anmeldung in einem privaten Browserfenster. Halte dabei den autorisierten Serverzugang für die Wiederherstellung bereit.
3. Setze `BMS_ADMIN_MFA_REQUIRED=1` in der Server-Konfiguration und starte den Dienst mit der neuen Einstellung. Ein Administratorkonto ohne eingerichteten Faktor gelangt nach dem Passwort nur in den eigenen Kontobereich und zur Einrichtung. Sobald die Einrichtung abgeschlossen ist, werden die Arbeitsbereiche freigeschaltet.

## Wiederherstellung

Ein autorisierter Serverbetreiber kann den Faktor nach Prüfung der Identität des Administrators zurücksetzen. Führe den Befehl im BMS-Projektverzeichnis mit dem Compose-Stack der bestehenden Installation aus und ersetze `BENUTZERNAME` durch das betroffene Konto.

```bash
docker compose -f compose.yaml -f compose.server.yaml exec web \
    python manage.py reset_admin_mfa BENUTZERNAME --confirm
```

Der Befehl widerruft die bestehenden Sitzungen und verlangt bei der nächsten Anmeldung eine neue Einrichtung. Das gilt auch bei ausgeschalteter globaler Pflicht. Prüfe bei möglicher Kontoübernahme zusätzlich das Passwort und die vergebenen Rechte.

## Wechsel des Betriebsschlüssels

Der BMS-Betriebsschlüssel schützt die verschlüsselt gespeicherten Authenticator-Schlüssel. Plane einen Wechsel von `BMS_SECRET_KEY` in einem Wartungsfenster und halte den Serverzugang bereit. Nach dem Wechsel müssen die eingerichteten Zweitfaktoren über den Wiederherstellungsbefehl zurückgesetzt und neu eingerichtet werden. Die gespeicherten Postfachpasswörter müssen ebenfalls neu eingetragen werden. Bewahre Betriebsschlüssel und Datenbanksicherungen getrennt auf.

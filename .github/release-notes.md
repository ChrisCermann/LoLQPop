## Installation

1. **`LoLQPop-Setup.exe`** unten bei „Assets“ herunterladen und starten. Erscheint „Der Computer wurde durch Windows geschützt“: **Weitere Informationen → Trotzdem ausführen** (die Datei ist nicht signiert).
2. Installationsordner wählen (Vorschlag ohne Admin-Rechte: `%LOCALAPPDATA%\Programs\LoLQPop`) und am Ende „LoLQPop jetzt starten“. Einstellungen, Log und Zertifikate liegen im Datenordner `%APPDATA%\LoLQPop` (Tray-Menü → „Datenordner öffnen“).
3. Fragt die Windows-Firewall nach: **nur „Private Netzwerke“** erlauben.
4. Im Browser öffnet sich „Handy verbinden“: QR-Code mit dem Handy scannen (selbes WLAN) und auf Wunsch „Mit Windows starten“ einschalten. LoLQPop läuft danach unsichtbar als Symbol neben der Uhr; per Doppelklick darauf erscheint der QR-Code erneut.

**Umstieg von 1.5 oder älter (ab 1.6.0):** Die Dateien, die bisher neben der `LoLQPop.exe` lagen (`config.toml`, Ordner `https`), kopiert LoLQPop beim ersten Start einmal in `%APPDATA%\LoLQPop`, auch wenn du direkt das Setup nutzt. Handy-Anmeldung, Zertifikat und Push bleiben gültig, der Autostart wird auf die installierte Version umgestellt. Danach kannst du die alte `LoLQPop.exe` samt ihren Dateien löschen. Beende die alte LoLQPop vor dem Setup über das Tray-Symbol (das Setup weist darauf hin).

**Browser-Push (ab 1.5.0):** Benachrichtigungen ohne Extra-App laufen über eine zweite, verschlüsselte Adresse auf Port **8767**. Einrichtung in der App unter „🔔 Benachrichtigungen“. Hast du die Firewall-Regel von Hand nur für Port 8765 angelegt, ergänze 8767 (siehe README, Firewall-Freigabe).

**Update aus Version 1.3.0 oder 1.3.1:** Nach der Installation über das Tray-Menü startet LoLQPop nicht von selbst neu (Fehler „No module named 'unicodedata'“). Das Update ist trotzdem installiert: einfach `LoLQPop.exe` noch einmal starten. Ab 1.3.2 klappt der Neustart.

**Update von einer älteren Version:** `LoLQPop.exe` im bisherigen Ordner ersetzen (LoLQPop vorher über das Tray-Symbol beenden). Ab 1.3.0 meldet LoLQPop neue Versionen selbst und installiert sie nach Rückfrage. Die Datei `LoLQPop.exe.sha256` braucht die Update-Funktion, herunterladen musst du sie nicht.

Ausführliche Anleitung (ntfy-Push, Favoriten, Auto-Accept, Zugriff von unterwegs): siehe [README](https://github.com/ChrisCermann/LoLQPop#readme).

# LoLQPop – League of Legends vom Handy steuern

LoLQPop läuft auf deinem Windows-PC neben dem League-Client und stellt eine Web-App fürs Handy bereit. Damit kannst du:

- **die Lobby sehen und die Suche starten**: wer drin ist, mit Positionen, Push-Nachricht, wenn jemand beitritt,
- **Matches annehmen oder ablehnen**, mit Push-Nachricht aufs Handy (über [ntfy](https://ntfy.sh)) und Countdown,
- **die Champion-Auswahl bedienen**: Teams, Banns, Timer und wer dran ist; Champion suchen, hovern, Lock-in (für Pick und Bann), Beschwörerzauber, Runen und Skins wählen; in ARAM von der Bank tauschen und neu würfeln,
- optional **automatisch annehmen**, ganz ohne Handy.

Alles aktualisiert sich live, Neuladen ist nicht nötig. Die Versionsnummer steht oben rechts in der App, im Tray-Menü und auf der Seite „Handy verbinden“. Die App lässt sich wie eine normale App auf den Homescreen legen (PWA).

> Die App nutzt die lokale Schnittstelle des League-Clients (LCU-API). Riot unterstützt sie nicht offiziell, duldet Tools wie Auto-Accept aber seit Jahren. Mit einem Patch können sich Endpunkte ändern.

Jeder nutzt LoLQPop auf seinem **eigenen PC** mit seinem eigenen League-Client und Handy. Jede Installation hat einen eigenen Zugangs-Token und ein eigenes ntfy-Topic.

---

## Schnellstart (ohne Python)

1. Unter **[Releases](https://github.com/ChrisCermann/LoLQPop/releases/latest)** die Datei **`LoLQPop-Setup.exe`** herunterladen.
2. **Doppelklicken** und dem Setup folgen.
   - Erscheint „Der Computer wurde durch Windows geschützt“: **Weitere Informationen → Trotzdem ausführen**. Die Datei ist nicht signiert, deshalb warnt Windows.
   - Den **Installationsordner** kannst du wählen. Vorgeschlagen ist `%LOCALAPPDATA%\Programs\LoLQPop`, dafür braucht es keine Admin-Rechte. Ordner unter „Programme“ gehen nicht, weil LoLQPop sich dort nicht selbst aktualisieren könnte.
   - Es gibt einen Startmenü-Eintrag (optional ein Desktop-Symbol) und einen Eintrag unter Einstellungen → Apps zum Deinstallieren.
3. Am Ende **„LoLQPop jetzt starten“**.
   - Fragt die Windows-Firewall nach: **nur „Private Netzwerke“** erlauben.
   - Manche Virenscanner melden mit PyInstaller gebaute Programme fälschlich. Wer sichergehen will, nutzt die Python-Variante unten. Der Quellcode liegt komplett hier im Repo, und die `.exe` wird automatisch von GitHub Actions aus genau diesem Code gebaut.
4. Weiter mit [Handy verbinden](#handy-verbinden).

**Wo LoLQPop seine Dateien ablegt:** Einstellungen (`config.toml`), Log, Zertifikate (Ordner `https`) und Debug-Dateien liegen im Datenordner **`%APPDATA%\LoLQPop`**, getrennt vom Programm. Im Tray-Menü öffnet **„Datenordner öffnen“** ihn. Beim Deinstallieren fragt das Setup, ob er mit gelöscht werden soll.

**Von Version 1.5 oder älter umsteigen:** Früher lagen diese Dateien neben der `LoLQPop.exe`. Beim ersten Start kopiert LoLQPop sie einmal in den Datenordner. Es sucht neben der exe, beim alten Autostart-Eintrag und im Downloads-Ordner. Token, Handy-Anmeldung, Zertifikat und Push bleiben dadurch gültig, und zeigte „Mit Windows starten“ auf die alte exe, wird der Eintrag umgestellt. Die alten Dateien bleiben liegen und können danach gelöscht werden, ebenso die alte `LoLQPop.exe`. Die einzelne `LoLQPop.exe` ohne Setup funktioniert weiter, sie nutzt denselben Datenordner.

**Updates:** Ab Version 1.3.0 sucht LoLQPop selbst nach neuen Versionen (beim Start und alle 6 Stunden). Seit 1.10.0 installiert LoLQPop neue Versionen **automatisch** – aber nie während Suche, Ready-Check, Champion-Auswahl oder Spiel, sondern erst danach; anschließend meldet eine Windows-Benachrichtigung „Aktualisiert auf Version …“. Abschalten lässt sich das im Tray-Menü (**„Updates automatisch installieren“**) oder in der Handy-App auf dem Startbildschirm. Ist es aus, erscheint nur eine Benachrichtigung, und installiert wird nach Rechtsklick aufs Tray-Symbol → **„Update auf Version … installieren“**. Die neue `.exe` wird gegen ihre Prüfsumme (`LoLQPop.exe.sha256` im Release) geprüft, ersetzt die alte im Installationsordner und startet neu – nie während eines Matches. `config.toml` und die Anmeldung auf dem Handy bleiben erhalten, die Handy-App lädt sich von selbst neu. Wer noch eine ältere Version hat, lädt die `.exe` einmal von Hand herunter und ersetzt die alte. Über **„Nach Updates suchen“** im Tray-Menü lässt sich jederzeit prüfen.

## Installation mit Python (Alternative)

1. **Python 3.11 oder neuer** installieren: <https://www.python.org/downloads/>. Im Installer den Haken bei **„Add python.exe to PATH“** setzen.
2. Repo herunterladen (grüner Button **Code → Download ZIP**, entpacken) oder `git clone https://github.com/ChrisCermann/LoLQPop.git`.
3. **`start.bat` doppelklicken.** Beim ersten Start wird eine virtuelle Umgebung (`.venv`) angelegt, und die Pakete werden installiert. Das dauert etwa eine Minute.

Beim ersten Start entsteht die Datei `config.toml` mit einem zufälligen Token und ntfy-Topic. Außerdem öffnet sich im Browser am PC die Seite **„Handy verbinden“** mit QR-Code, ntfy-Topic und dem Schalter für den Autostart.

## Läuft im Hintergrund

LoLQPop hat kein Fenster. Es sitzt als **Symbol unten rechts neben der Uhr** (ggf. unter dem Pfeil **^**):

- **grau**: wartet auf League of Legends
- **gelb**: verbindet sich gerade
- **grün**: verbunden
- **rot**: Match gefunden

Ein **Doppelklick** auf das Symbol zeigt den QR-Code erneut an. Per **Rechtsklick** erreichst du:

- **Handy verbinden (QR-Code anzeigen)**, z. B. für ein neues Handy
- **Mit Windows starten**: an/aus, dazu unten mehr
- **Einstellungen öffnen** (`config.toml`), **Logdatei öffnen**
- **Neu starten**, nötig nach Änderungen an den Einstellungen
- **Beenden**

Startest du LoLQPop ein zweites Mal, öffnet sich statt einer zweiten Instanz der QR-Code der laufenden.

### Automatisch starten

Mit **„Mit Windows starten“** (Tray-Menü oder QR-Seite) startet LoLQPop bei jeder Anmeldung unsichtbar im Hintergrund. Es wartet dann, bis du League öffnest, und verbindet sich automatisch, auch nach jedem Neustart des Clients. Im Leerlauf prüft es nur alle paar Sekunden, ob League läuft, und braucht praktisch keine Leistung.

Technisch ist das ein Eintrag unter `HKEY_CURRENT_USER\...\CurrentVersion\Run` und braucht keine Adminrechte. Verschiebst du die `LoLQPop.exe`, schalte den Autostart einmal aus und wieder ein.

Zur Fehlersuche gibt es den Konsolenmodus: `LoLQPop.exe --console` bzw. `start.bat --console`.

## Handy verbinden

1. Handy ins **selbe WLAN** wie den PC bringen.
2. **QR-Code scannen.** Er erscheint beim ersten Start automatisch, danach jederzeit per Doppelklick auf das Tray-Symbol. Der Link enthält den Token einmalig. Danach merkt sich der Browser die Anmeldung als Cookie, und der Token verschwindet aus der Adresszeile. Pro Gerät ist das nur einmal nötig.
3. **Als App installieren**:
   - Android/Chrome: Menü ⋮ → „App installieren“ bzw. „Zum Startbildschirm hinzufügen“
   - iPhone/Safari: Teilen-Symbol → „Zum Home-Bildschirm“

Falls der QR-Code nicht klappt: Adresse ohne Token öffnen und den Token aus der `config.toml` (`[server] token`) ins Anmeldefeld eingeben.

### Firewall-Freigabe (falls das Handy den PC nicht erreicht)

Beim ersten Start fragt Windows eventuell, ob LoLQPop (bzw. Python) im Netzwerk erreichbar sein darf. Dort **nur „Private Netzwerke“** erlauben.

Kommt keine Abfrage und das Handy erreicht den PC trotzdem nicht, kannst du die Regel selbst anlegen. Dazu **PowerShell als Administrator** öffnen. Die Regel gilt nur für dein lokales Netz und nur für private Netzwerkprofile:

```powershell
New-NetFirewallRule -DisplayName "LoLQPop" -Direction Inbound -Protocol TCP -LocalPort 8765,8767 -Action Allow -Profile Private -RemoteAddress LocalSubnet
```

Port 8767 ist die HTTPS-Adresse für Browser-Push. Hast du die Regel schon früher nur für 8765 angelegt, ergänze den Port so:

```powershell
Set-NetFirewallRule -DisplayName "LoLQPop" -LocalPort 8765,8767
```

Wieder entfernen:

```powershell
Remove-NetFirewallRule -DisplayName "LoLQPop"
```

**Zeigt das Handy eine fremde Seite** (z. B. „Error response … 404“) statt LoLQPop, lauscht ein anderes Programm auf demselben Port. LoLQPop erkennt das beim Start, weicht auf einen freien Port aus und meldet es. Dann das Handy über den neuen QR-Code neu verbinden. Hast du die Firewall-Regel von Hand angelegt, trage dort den neuen Port ein (er steht in der `config.toml`).

Wichtig: Dein WLAN muss in Windows als **privates Netzwerk** eingestuft sein (Einstellungen → Netzwerk und Internet → WLAN → Netzwerkprofil).

## Push-Nachrichten ohne Extra-App (Browser-Push, iPhone)

Die Handy-App selbst kann Benachrichtigungen schicken: bei Queue-Pop, wenn jemand deiner Lobby beitritt, bei Einladungen und mit dem Ergebnis. Browser erlauben das nur über **HTTPS**. Dafür erzeugt LoLQPop beim Start ein eigenes Zertifikat und stellt die App zusätzlich unter `https://<PC-IP>:8767` bereit.

Einrichtung in der App unter **🔔 Benachrichtigungen** (Startbildschirm oder Lobby). Einmal pro Handy, in **Safari**:

1. **Zertifikat herunterladen** und „Zulassen“ tippen.
2. Einstellungen → Allgemein → **VPN und Geräteverwaltung** → „LoLQPop CA …“ → Installieren.
3. Einstellungen → Allgemein → Info → **Zertifikatsvertrauenseinstellungen** → „LoLQPop CA …“ einschalten.
4. **Sichere App öffnen**, dann Teilen → **Zum Home-Bildschirm**. Ab jetzt LoLQPop über dieses Symbol öffnen.
5. In dieser App unter 🔔 **Benachrichtigungen aktivieren** und erlauben. Mit **Test senden** prüfen.

Voraussetzungen: iOS 16.4 oder neuer, LoLQPop vom Home-Bildschirm geöffnet (nicht in Safari), der PC braucht Internet (die Nachricht geht über Apples Push-Dienst).

Zur Sicherheit:

- Das Zertifikat gilt **nur für Adressen im Heimnetz** (private IP-Bereiche, `localhost`, `*.local`). Für echte Webseiten kann es nichts ausstellen, das erzwingen die Namensbeschränkungen im Zertifikat selbst.
- Der private Schlüssel bleibt im Ordner `https` im Datenordner `%APPDATA%\LoLQPop`. Teile diesen Ordner nicht.
- Entfernen: Auf dem iPhone unter VPN und Geräteverwaltung das Profil löschen. Am PC den Ordner `https` im Datenordner löschen, dann erzeugt LoLQPop ein neues Zertifikat.
- Ausschalten: In der `config.toml` unter `[push]` `https_port = 0` setzen.

Wechselt die IP-Adresse des PCs, erneuert LoLQPop das Server-Zertifikat beim nächsten Start selbst. Das installierte Zertifikat auf dem Handy bleibt gültig.

## Push-Nachrichten mit ntfy einrichten

[ntfy](https://ntfy.sh) ist ein kostenloser Push-Dienst ohne Konto.

1. App **ntfy** installieren ([Android/Play Store](https://play.google.com/store/apps/details?id=io.heckel.ntfy), [F-Droid](https://f-droid.org/packages/io.heckel.ntfy/), [iOS/App Store](https://apps.apple.com/app/ntfy/id1625396347)).
2. In der App auf **„+“ / „Thema abonnieren“** tippen und das **Topic von der Seite „Handy verbinden“** eintragen (z. B. `lolqpop-3f9a1c2b7d4e6f80`). Server: `ntfy.sh`.
3. Fertig. Bei jedem gefundenen Match kommt eine Nachricht mit hoher Priorität. Ein Tipp darauf öffnet die Web-App.

Hinweise:

- **Wer das Topic kennt, kann die Nachrichten mitlesen.** Darum wird ein zufälliges Topic erzeugt. Die Nachricht enthält bewusst **keinen** Zugangs-Token.
- Unter Android in den ntfy-Einstellungen des Topics ggf. „Dringende Nachrichten“ / Ton aktivieren und die Akku-Optimierung für ntfy ausschalten, damit die Nachricht sofort kommt.
- Eigener ntfy-Server? In der `config.toml` unter `[ntfy] server` eintragen.

## Konfiguration (`config.toml`)

| Abschnitt | Schlüssel | Bedeutung |
|---|---|---|
| `[server]` | `port` | Port der Web-App (Standard `8765`). Ist er von einem anderen Programm belegt, nimmt LoLQPop den nächsten freien, trägt ihn hier ein und meldet es per Windows-Benachrichtigung. |
| | `token` | Geheimer Zugangs-Token. Auf `""` setzen, dann wird beim Start ein neuer erzeugt (alle Handys müssen sich neu anmelden). |
| | `public_url` | Adresse für den Link in der Push-Nachricht, z. B. Tailscale-Adresse. Leer = WLAN-IP des PCs. |
| `[push]` | `enabled` | Browser-Push an die eingerichteten Handys senden (`true`/`false`) |
| | `https_port` | Port der HTTPS-Adresse für Browser-Push (Standard `8767`, `0` = aus). Weicht bei Belegung genauso aus. |
| `[ntfy]` | `enabled`, `server`, `topic` | Push-Nachrichten an/aus, Server, Topic |
| `[ready_check]` | `auto_accept` | `true` = Matches automatisch annehmen |
| | `auto_accept_delay` | Sekunden bis zum automatischen Annehmen |
| `[champ_select]` | `favorites` | Champions, die oben im Raster stehen, z. B. `["Ahri", "Miss Fortune", "Kai'Sa"]`. Bequemer in der App: **★ Favoriten** auf dem Startbildschirm oder in der Lobby |
| `[lobby]` | `notify_join` | `true` = Push-Nachricht, wenn jemand deiner Lobby beitritt |
| | `notify_invite` | `true` = Push-Nachricht, wenn dich jemand in eine Lobby einlädt |
| `[end_of_game]` | `notify_result` | `true` = Push-Nachricht mit dem Ergebnis nach dem Spiel |
| `[update]` | `check` | `true` = nach neuen Versionen suchen (nur `.exe`) |
| `[update]` | `auto_install` | `true` = neue Versionen automatisch installieren (nie während eines Matches), `false` = nur Hinweis |
| `[lcu]` | `lockfile` | Pfad zur `lockfile` des Clients. Wird sie nicht gefunden, liest LoLQPop die Zugangsdaten aus dem laufenden `LeagueClientUx.exe`. |

Die Datei liegt im Datenordner `%APPDATA%\LoLQPop` (Tray-Menü → „Einstellungen öffnen“), bei der Python-Variante im Projektordner. Nach Änderungen im Tray-Menü **„Neu starten“** wählen.

## Bedienung

- **Lobby:** Modus, alle Mitglieder mit Icon, Riot-ID und gewünschten Positionen (👑 = Leiter), freie Plätze und offene Einladungen. Als Leiter startest du mit **„Suche starten“** die Warteschlange; während der Suche gibt es **„Suche abbrechen“**. Darunter steht der **Lobby-Chat**: Nachrichten der Gruppe lesen und schreiben, auch während der Suche.
  - **Als Leiter:** **⋯** neben einem Mitspieler öffnet ein Menü: **Zum Leiter machen**, **Einladen erlauben/nicht mehr erlauben** und **Aus der Lobby entfernen** (beides mit Rückfrage, wo nötig; was erlaubt ist, entscheidet der Client). Der Knopf **🔓 Offen / 🔒 Privat** schaltet um, ob Freunde frei beitreten dürfen oder nur mit Einladung.
- **★ Favoriten** (Startbildschirm und Lobby): Champions antippen, um sie zu Favoriten zu machen oder wieder zu entfernen. Favoriten stehen in der Champion-Auswahl ganz oben; gespeichert wird in der `config.toml`.
  - **Lobby erstellen** (Startbildschirm) bzw. **Modus ändern** (als Leiter): Liste der Modi, die der Client gerade anbietet, gruppiert wie im Client.
  - **Benutzerdefiniert** (unten in derselben Liste): Übungstool allein oder ein eigenes Spiel (Kluft, ARAM, Blind/Draft/Turnier) mit Name und optionalem Passwort. Die Lobby zeigt beide Teams samt Bots und freien Plätzen; der Leiter startet mit **„Spiel starten“** direkt die Champion-Auswahl.
  - **Positionen:** erste und zweite Position wählen (bei „Fill“ entfällt die zweite).
  - **Freunde einladen:** Freundesliste mit Status; online sichtbare Freunde lassen sich einladen. Auch ein Tipp auf einen **„Freien Platz“** öffnet die Liste.
  - **Lobby verlassen** ganz unten.
  - **Einladungen an dich** erscheinen als Karte mit „Annehmen“/„Ablehnen“ und als Push-Nachricht (abschaltbar mit `[lobby] notify_invite`).
- **Auto-Accept:** Schalter auf dem Startbildschirm und in der Lobby der App, außerdem im Tray-Menü. Ist er an, nimmt LoLQPop Matches nach `auto_accept_delay` Sekunden selbst an. Die Einstellung wird in der `config.toml` gespeichert. Wird er während eines Ready-Checks eingeschaltet, wird dieser auch gleich angenommen.
- **Ready-Check:** großer grüner Button „Annehmen“, darunter „Ablehnen“. Der Ring zeigt die verbleibende Zeit.
- **Champion-Auswahl:**
  - Oben stehen Phase, wer gerade dran ist, und der Timer. Im Reiter „Auswahl“ bleibt darunter eine kompakte Team-Leiste immer sichtbar: dein Team und die Gegner als kleine Icons (du blau umrandet, wer gerade wählt, golden) mit den Banns daneben.
  - **Antippen = hovern**, also auswählen, ohne festzulegen. Bevor du dran bist (auch in der Planungsphase direkt nach dem Laden), setzt das deine Pick-Absicht. Bannen geht erst, wenn die Bann-Phase beginnt.
  - **„Lock-in“** bzw. **„Bannen“** unten rechts legt fest.
  - **✕ unten links** verlässt die Champion-Auswahl (nach Rückfrage). In Warteschlangen ist das ein Dodge mit Queue-Sperre und in Ranked LP-Verlust.
  - Die zwei Symbole unten links sind deine **Beschwörerzauber**. Antippen und Zauber wählen; wählst du den Zauber aus dem anderen Slot, werden beide getauscht.
  - Gebannte und schon gewählte Champions bleiben sichtbar, ausgegraut mit „Gebannt“ bzw. „Gewählt“. **„✓ verfügbar“** blendet Champions aus, die du nicht besitzt. Mit **Alle, Top, Jungle, Mid, Bot, Support** filterst du nach Rolle (Positionen laut Client, manche Champions stehen in mehreren). Eine Suche findet immer alle.
  - Oben gibt es vier Reiter: **Auswahl**, **Teams**, **Runen** und **Chat**. Jede neue Champion-Auswahl startet auf „Auswahl“. Bist du dran, während ein anderer Reiter offen ist, erscheint unter den Reitern ein Hinweis, der zurück zur Auswahl führt; in den letzten 10 Sekunden wird er rot und das Handy vibriert.
  - **Chat:** Nachrichten deines Teams lesen und schreiben (höchstens 200 Zeichen). Eine rote Zahl am Reiter zeigt ungelesene Nachrichten. In Ranked, wo Namen verborgen sind, steht der Champion statt des Namens.
  - **ARAM** (auch ARAM: Mayhem): Bei ARAM: Mayhem wählst du zuerst einen der **vorgeschlagenen Champions**: Sie erscheinen als große Karten (antippen, dann „Lock-in“). Danach zeigt die App deinen Champion, **„Neu würfeln“** mit den verbleibenden Würfen und die **Bank** – antippen tauscht. Damit neue Modi geprüft werden können, speichert LoLQPop pro ARAM-Spiel den Anfang und den Stand nach der Zuweisung in `champselect-aram.json` im Datenordner (bleibt auf deinem PC, ohne Chat-Zugangsdaten).
  - **Skins:** Nach deinem Lock-in verschwindet die Champion-Liste; stattdessen stehen unter deinem Champion deine freigeschalteten Skins. In ARAM bleiben Bank und Würfeln bis zum Schluss, die Skins stehen darunter. Antippen wählt den Skin; hat er Chromas (bunter Punkt), stehen sie oben zur Auswahl.
- **Teams:** beide Teams groß mit Champion, Position, Spielername und Beschwörerzaubern deines Teams, dazu Status („Gelockt“, „Wählt gerade …“) und alle Banns. Gegnerische Champions erscheinen erst nach deren Lock-in; ihre Hovers zeigt League auch im Client nicht.
  - **Tauschen:** Auf „Auswahl“ einen Mitspieler in der Team-Leiste antippen: Dann stehen **Champion**, **Rolle** und **Pick-Reihenfolge** zur Wahl, mit dem, was der Tausch für dich bedeutet. Ein ⇄ markiert Mitspieler, mit denen gerade etwas geht (Rollen und Pick-Reihenfolge vor den Picks, Champions sobald beide gelockt haben). Dieselben Knöpfe stehen auch im Reiter „Teams“. In ARAM und ARAM: Mayhem gibt es nur den Champion-Tausch.
  - **Banns** stehen über dem Spieler, der sie gesetzt hat.
  - **Anfragen an dich** erscheinen auf jedem Reiter oben mit **Annehmen/Ablehnen**, dazu Vibration und Push-Nachricht. Eigene Anfragen lassen sich **zurückziehen**.
- **Runen** (in der Champion-Auswahl oder über „Runen bearbeiten“ auf dem Startbildschirm der App):
  - **Seite antippen** macht sie zur aktiven Seite, **✎ daneben** öffnet sie im Editor.
  - **Empfohlen für …:** Riots Runen-Empfehlungen für deinen Champion und deine Position. **„Übernehmen“** speichert sie in eine Seite namens „LoLQPop“ und aktiviert sie; **„Anpassen“** öffnet sie vorher im Editor.
  - Gibt es noch keine Seite „LoLQPop“ und sind alle Seiten belegt, fragt die App, ob die aktive Seite überschrieben werden soll.
  - **Editor:** Haupt- und Nebenpfad, Schlüsselrune, Runen pro Reihe (im Nebenpfad zwei aus verschiedenen Reihen) und die drei Werte. Ungültige Kombinationen werden vor dem Speichern erkannt. Solange der Editor offen ist, ist die Lock-in-Leiste ausgeblendet, damit „Speichern“ nicht mit „Lock-in“ verwechselt wird.
- **Nach dem Spiel:** Sieg oder Niederlage, dein Champion mit KDA, CS, Schaden und Gold, beide Teams mit KDA und der Chat nach dem Spiel. **„Erneut spielen“** bringt dich mit derselben Gruppe zurück in die Lobby, „Schließen“ zum Startbildschirm. Das Ergebnis kommt auch als Push-Nachricht (abschaltbar mit `[end_of_game] notify_result`). Das erste Ergebnis wird zur Kontrolle in `endofgame-last.json` im Datenordner gespeichert (bleibt auf deinem PC).
- Fehler (z. B. „Du bist gerade nicht an der Reihe“, Client nicht gestartet, Verbindung zum PC weg) erscheinen als rote Meldung. Die Verbindung wird automatisch wiederhergestellt, auch nach einem Neustart des League-Clients.
- **🐞 Problem melden** (Startbildschirm, Lobby, Warte-Bildschirm; am PC im Tray-Menü): Beschreib kurz, was passiert ist. LoLQPop erstellt eine Textdatei mit Version, Einstellungen und den letzten 400 Log-Zeilen – **ohne** Token, ntfy-Topic, Passwörter, Push-Adressen, Spielernamen, Windows-Benutzernamen und vollständige IP-Adressen. **„Teilen“** schickt sie z. B. per WhatsApp, Discord oder Mail, **„Als GitHub-Issue öffnen“** füllt ein Issue vor (die Datei dort anhängen). LoLQPop sendet nichts selbst. Eine Kopie (die letzten 10) liegt im Datenordner unter `reports`.

## Zugriff von unterwegs (optional)

Die Web-App ist absichtlich nur im eigenen Netz erreichbar. **Gib den Port nicht im Router frei.** Für den Zugriff von unterwegs eignet sich ein privates VPN:

### Tailscale

1. [Tailscale](https://tailscale.com/download) auf PC und Handy installieren und mit demselben Konto anmelden.
2. Die Tailscale-IP des PCs ablesen (Tailscale-Symbol in der Taskleiste, beginnt mit `100.`).
3. In der `config.toml` setzen: `public_url = "http://100.x.y.z:8765"`. Dann führt der Link in der Push-Nachricht über Tailscale.
4. Firewall-Regel um das Tailscale-Netz erweitern (PowerShell als Administrator):

   ```powershell
   Set-NetFirewallRule -DisplayName "LoLQPop" -RemoteAddress LocalSubnet,100.64.0.0/10
   ```

5. Auf dem Handy einmal `http://100.x.y.z:8765/?token=<dein Token>` öffnen. Die Anmeldung gilt pro Adresse, also für Tailscale-IP und WLAN-IP jeweils einmal.

ZeroTier funktioniert genauso: die ZeroTier-IP des PCs bei `public_url` eintragen und das ZeroTier-Netz in der Firewall-Regel ergänzen.

## Demo ohne echtes Match

Zum Ausprobieren der Oberfläche:

```powershell
.\.venv\Scripts\python.exe tools\demo.py
.\.venv\Scripts\python.exe tools\demo.py --aram
```

Die Demo simuliert eine Lobby (nach ein paar Sekunden tritt „Buddy“ bei), die Suche, einen Ready-Check und eine Ranked-Draft-Auswahl mit Bots, mit `--aram` eine ARAM-Auswahl mit Bank. Skins kommen aus den Spieldaten des Clients, alle als freigeschaltet. Läuft der League-Client, kommen Champion-Namen und Icons von dort. Sie läuft nur auf `127.0.0.1:8766`, ist also nur am PC selbst erreichbar und stört eine laufende LoLQPop-Instanz nicht.

## Entwicklung

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```

Die Tests laufen mit nachgebauten API-Antworten, ohne laufenden Client.

### `.exe` bauen und veröffentlichen

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe tools\build_exe.py
.\.venv\Scripts\python.exe tools\build_installer.py
```

Das Ergebnis liegt in `dist\LoLQPop.exe`, daneben die Prüfsumme `LoLQPop.exe.sha256` für die Update-Funktion. `build_installer.py` baut daraus mit [Inno Setup](https://jrsoftware.org/isinfo.php) (`winget install JRSoftware.InnoSetup --scope user`) das Setup `dist\LoLQPop-Setup.exe`; das Script liegt in `installer\lolqpop.iss`. GitHub Actions testet und baut bei jedem Push automatisch. Ein Release mit Setup und `.exe` entsteht, sobald ein Tag `v*` gepusht wird. Vorher die Version in `lolqpop/__init__.py` anpassen, dann:

```powershell
git tag v1.0.1
git push origin v1.0.1
```

### Aufbau

```
lolqpop/
  __main__.py        Start: Hintergrundmodus oder --console
  tray.py            Tray-Symbol mit Menü und Status
  runtime.py         Logdatei, Einzelinstanz, Server-Thread
  autostart.py       Eintrag „Mit Windows starten“
  updater.py         Updates aus den GitHub-Releases
  report.py          Problembericht (Log ohne Geheimnisse, GitHub-Issue-Link)
  config.py          config.toml laden und prüfen
  controller.py      verbindet LCU, Events und Features
  game_data.py       Champion- und Zauberdaten
  lcu/
    discovery.py     lockfile / Prozess-Kommandozeile auslesen
    connection.py    REST + WebSocket zum Client, Reconnect
    events.py        WAMP-Events und Event-Bus
  features/
    base.py          Basisklasse Feature
    gameflow.py      Client-Phase, Warteschlange
    lobby.py         Lobby, Suche starten/abbrechen, Beitritts-Push
    ready_check.py   Ready-Check, Push, Auto-Accept
    champ_select.py  Champion-Auswahl, Skins, ARAM-Bank, Dodge
    chat.py          Chat in der Champion-Auswahl und nach dem Spiel
    end_of_game.py   Ergebnis, Statistik, Erneut spielen
    runes.py         Runenseiten, Empfehlungen, Editor
  notify/ntfy.py     Push-Nachrichten
  web/
    app.py           FastAPI: Seiten, API, Icon-Proxy, WebSocket
    auth.py          Token/Cookie-Schutz
    hub.py           Live-Status an alle Browser
    pair.py          Seite „Handy verbinden“ (nur am PC)
    static/          Frontend (HTML/CSS/JS, PWA), runes.js = Runen-Oberfläche
tests/               pytest mit Fake-LCU
tools/               demo.py, make_icons.py, build_exe.py, build_installer.py
```

### Eine neue Funktion ergänzen

Jede Funktion ist ein `Feature` in `lolqpop/features/`:

1. Klasse von `Feature` ableiten, `name` und `subscriptions` (LCU-URIs) setzen.
2. `on_connect`, `on_event` und `state()` implementieren. Aktionen aus der Web-App sind Methoden `action_<name>(payload)`.
3. Die Klasse in `FEATURES` in `lolqpop/features/__init__.py` eintragen.

Der Status erscheint automatisch unter `features.<name>` im WebSocket. Aktionen sendet das Frontend mit `send("<name>", "<aktion>", {...})`.

Geplante Erweiterungen, die so dazukommen: automatische Vorauswahl je Position („wenn Mid: banne X, hovere Y“, als Feature, das auf die Champ-Select-Session reagiert), Skin-Auswahl, Lobby-Chat.

---

## Rechtliches

MIT-Lizenz, siehe [LICENSE](LICENSE).

LoLQPop isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.

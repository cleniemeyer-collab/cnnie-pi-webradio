# Lokales TV auf SPI + HDMI

TV ist ausschließlich Teil der lokalen PyQt-Oberfläche, nicht der Weboberfläche.

- Bedienung: Xorg auf `/dev/fb1`, SPI-Display 480 × 320.
- Bild: vorhandenes VLC mit SAT>IP-Zugriff und `fb`-Ausgabe auf `/dev/fb0`.
- Ton: `pulsesink`/VLC Pulse-Ausgabe über PipeWire auf den vorhandenen USB-DAC.
- HDMI ist auf 720p50 eingestellt; X- und SPI-Konfiguration bleiben getrennt.

## Bedienung

`TV` zeigt die Sender aus `/home/pi/tv.m3u`. Erst das Antippen einer Senderkarte
startet die Wiedergabe. Karussell und untere Bedienleiste bleiben auf SPI sichtbar.
Erneutes Antippen von `TV` oder `Quelle: Radio` beendet TV und startet Radio.
`Dunkel` verdunkelt nur die SPI-Bedienoberfläche, nicht das Fernsehbild.
Die Diashow ist im TV-Modus deaktiviert. `Stationen` bleibt dort lokal.

Reihenfolge: Das Erste, ZDF, SWR RP, arte, RTL, SAT.1, regionale Programme,
danach übrige Sender. Der Zusatz ` HD` wird für die Anzeige entfernt, auch bei WDR HD Köln.
Nur bekannte öffentlich-rechtliche Sender werden in HD verwendet. Bei diesen
entfällt eine gleichnamige SD-Version, sofern HD vorhanden ist; sonst bleibt SD.
Bei privaten oder unbekannten Sendern werden alle als HD bezeichneten Einträge
ausgeblendet und die SD-Einträge (auch ohne SD-Zusatz) beibehalten. Gibt es nur
privates HD, entfällt der Sender. Dies ist eine Namensregel, keine technische
Erkennung von Verschlüsselung. Unterschiedliche Regionalvarianten und die vier
Punktnamen bleiben erhalten. Die Playlist wird nie geändert.

## Dateien

- `tv_stations.py`: read-only M3U-Parser, Reihenfolge, Logo-Zuordnung, VLC-Argumente.
- `tv_player.py`: asynchrone QProcess-Steuerung, Senderwechsel, Stop mit Kill-Timeout,
  abschließendes HDMI-Schwarzbild.
- `logos/tv/`: lokale Logos; Herkunft in `SOURCES.md`. Fehlende Logos erhalten Textkacheln.
- `webradio.py`: TV-Button, getrennte Listen/Zustände und Rückkehr zur Radioausgabe.

VLC bekommt `satip://` statt `rtsp://`, um das SAT>IP-Modul zu benutzen. Beim
untersuchten AVM-Gerät lieferte normales RTSP-DESCRIBE hunderte Medienabschnitte;
GStreamer versuchte diese einzeln einzurichten und erreichte das Dateilimit.
Es werden keine neuen Ports oder Dienste eingerichtet und keine Pakete benötigt.

## Halbbild-Entflechtung auf diesem Pi

RTL liefert hier H.264-SD (720 × 576, interlaced). VLC stürzte mit automatischer
Entflechtung nach dem ersten Bild ab (SIGSEGV). Mit `--deinterlace=0` blieb derselbe
Stream im Vergleichstest stabil; Software-H.264 mit Entflechtung ebenfalls.
Für die in `tv_stream_probe.json` gemessenen H.264-SD-Streams (720 × 576,
Top-Field-First, 25 Vollbilder/s) wird das bestätigte Profil verwendet:
Software-H.264, vier Decoder-Threads, Blend-Entflechtung und schnelle bilineare
Skalierung. Bild und Ton wurden auf RTL, SAT.1 und ProSieben vom Nutzer bestätigt.
Die Messung vom 03.10.2026 umfasst 58 Einträge ohne HD-Namenszusatz: 56 passende
SD-Streams, ein 1080i-Punkt-Eintrag und Channel21 ohne erkanntes Videoformat.
Die 56 passenden Einträge erhalten das Profil, die beiden Ausnahmen nicht.

Die Zuordnung ist an die aus der vollständigen Stream-URL gebildete Sender-ID
gebunden. Geänderte URLs, fehlende/defekte Messdaten und andere Formate erhalten
nicht automatisch den H.264-Softwaredecoder. Keine Netzwerkanalyse beim Umschalten.
Wenn der Anbieter das Format bei gleicher URL ändert, muss die Messung erneuert werden.
Radio und TV verwenden Verstärkung 1,0; der USB-DAC wurde auf 0 dB eingestellt.
Das ist keine Lautheitsnormalisierung zwischen unterschiedlich ausgesteuerten Sendern.
Alle anderen Sender behalten den bisherigen Hardwarepfad ohne automatische
Entflechtung. Bei deren interlaced übertragenen Bildern sind Kammartefakte möglich.
Progressive HD-Sender benötigen keine Entflechtung.

## Offene Validierung

HDMI-Testbild und USB-Testton sowie ein VLC-TV-Test waren erfolgreich.
Eine leichte Tonverzögerung wurde berichtet; es ist bewusst kein fester Versatz gesetzt.
Die Integration muss am Gerät auf Touch-Bedienbarkeit während TV, Senderwechsel,
Radio-Rückkehr und längere HD-Wiedergabe geprüft werden. Nicht jeder Sender wurde getestet.

Bei einer anderen USB-Soundkarte muss `USB_SINK` in `tv_player.py` angepasst werden.
Bei laufender TV-Wiedergabe wird VLC beim regulären App-Ende beendet; systemd
beendet beim Dienststopp zusätzlich alle Prozesse der Dienstgruppe.

Tests: `python3 -m unittest discover -s tests -v`

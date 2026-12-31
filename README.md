# cnnie-pi-webradio

PyQt5-Webradio für einen Raspberry Pi mit GStreamer-Audio, ICY-Metadaten,
Web-Senderverwaltung und Immich-Diashow.

## Funktionen

- Radiowiedergabe und Metadaten über GStreamer
- Senderkarussell mit lokalen Logos
- Webverwaltung auf Port 8088, mit Passwort (`python3 admin_password.py` legt es
  fest oder ändert es); am Touchscreen selbst und für den Diashow-Schalter ohne
- Radio-Browser- und radio.de-Suche
- Umschaltung zwischen Webradio, MPD, LMS/Squeezelite, Spotify und Bluetooth
- QR-Knopf in der Quelle LMS: führt Gäste zur Lyrion-Weboberfläche (`lms_qr.png`)
- Spotify Connect über Spotify Soloist (`/usr/local/bin/soloist`). Dienstdatei
  `deploy/soloist.service` nach `~/.config/systemd/user/` kopieren, einmalig
  `soloist setup-api-key` ausführen, den Dienst nicht aktivieren: die App startet
  und stoppt ihn. Eine Soloist-Version läuft 90 Tage nach dem Build ab.
  Titel und Albumcover kommen über `soloist ctl trace` (`spotify_status.py`);
  dafür muss der Dienst mit `--ws 127.0.0.1:0` laufen (nur lokal erreichbar).
- LMS-Wiedergabe über den lokalen USB-DAC, gesteuert per Handy-App
- Dunkelmodus
- Immich-Diashow aus dem Album `WEB Radio`
- automatischer Diashow-Start nach zwei Minuten Inaktivität
- Diashow auf dem Fernseher (HDMI, `/dev/fb0`) mit laufendem Titel: Knopf
  „Diashow“ → „Fernseher“ oder am Handy `http://<Pi>:8088/tv`
  (dort auch Bild weiter/zurück und Auswahl der Immich-Alben, zufällig oder chronologisch); Musik und Touchscreen laufen weiter (`hdmi_slideshow.py`)
- geschützter Web-Player mit Gastanmeldung (`GAST` / initial `gast`)
- lokale Verwaltung des Gastzugangs über die Admin-Oberfläche

## Installation

Benötigte Systempakete:

```bash
sudo apt update
sudo apt install python3-pyqt5 python3-gi python3-musicpd \
  gir1.2-gstreamer-1.0 gstreamer1.0-tools \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad gstreamer1.0-libav squeezelite
```

Für den LMS-Modus muss `squeezelite.service` auf den verwendeten USB-DAC und
Lyrion Music Server konfiguriert sein. Beim Wechsel der Quelle startet und
stoppt die Oberfläche diesen Dienst automatisch.

Immich-Konfiguration anlegen:

```bash
cp immich_config.example.json immich_config.json
chmod 600 immich_config.json
```

Danach in `immich_config.json` die eigene Immich-Adresse und den API-Schlüssel
eintragen. Diese Datei wird von Git ignoriert.

## Prüfung und Start

```bash
python3 -m py_compile webradio.py station_store.py radio_browser.py web_admin.py \
  web_player_server.py web_player.py web_auth.py
DISPLAY=:0 python3 webradio.py
```

Beim ersten Start wird `web_auth_config.json` mit dem Gastzugang `GAST` und dem
initialen Passwort `gast` erzeugt. Das Passwort sollte anschließend in der nur
lokal erreichbaren Admin-Oberfläche auf Port `8088` geändert werden. Die Datei
wird von Git ignoriert.

Der aktuelle Stand steht in [`STATUS.md`](STATUS.md); die ausführliche technische
Übergabe befindet sich in [`PROJEKTSTAND.md`](PROJEKTSTAND.md).


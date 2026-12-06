# Druck-Werkzeug – Kurzanleitung für Einsteiger

## Wofür ist das Programm?
Das Druck-Werkzeug hilft, wenn der Drucker unter Linux nicht oder nicht richtig druckt. Es läuft auf **Arch-, Debian-,
Fedora- und openSUSE-Systemen und deren Ablegern** (z. B. Manjaro, Ubuntu, Linux Mint, Rocky, Nobara, Tumbleweed). Es kann
Drucker **finden und einrichten**, **Probleme suchen und beheben**, **Aufträge und Einstellungen verwalten** und
zeigt mit einer **Ampel** auf einen Blick, ob alles in Ordnung ist. Alle Erklärungen stehen als Tooltipps direkt
an den Knöpfen: einfach den Mauszeiger kurz darüber halten.

![Druck-Werkzeug: Hauptfenster mit Ampel, Druckerliste und Menü](screenshots/druck-de.webp)

## Installation
**Arch / Manjaro (AUR):** `yay -S druck-werkzeug` (oder ein anderer AUR-Helfer). Danach erscheint „Druck-Werkzeug“ im
Anwendungsmenü (Kategorie System/Einstellungen); in der Konsole startet `druck-werkzeug` die Oberfläche.

**Ohne Installation (alle Distributionen):** Ordner herunterladen und `python3 druck-start.py` ausführen.

## Sprache
Unter ⚙ Einstellungen → „Sprache“ stehen Deutsch, English, Français, Italiano, Español und Português (Brasil) zur Verfügung.
Die Umschaltung gilt sofort, ohne Neustart (Protokoll, Reiter und Auswahl bleiben erhalten; bereits ausgegebene Texte bleiben in ihrer Sprache).
Ohne Auswahl wird die Systemsprache verwendet; für einen einzelnen Start geht auch `druck-werkzeug --lang fr`.
Übersetzt sind Oberfläche, Tooltips sowie die Ausgaben im Protokoll und auf der Konsole. Die Übersetzungen liegen in `druck/translations/`
(Schlüssel = deutscher Originaltext; fehlt ein Eintrag, erscheint der deutsche Text).

<details>
<summary>Dasselbe Fenster in den anderen Sprachen (Screenshots)</summary>

**English**

![Druck-Werkzeug auf Englisch](screenshots/druck-en.webp)

**Français**

![Druck-Werkzeug auf Französisch](screenshots/druck-fr.webp)

**Italiano**

![Druck-Werkzeug auf Italienisch](screenshots/druck-it.webp)

**Español**

![Druck-Werkzeug auf Spanisch](screenshots/druck-es.webp)

**Português (Brasil)**

![Druck-Werkzeug auf Portugiesisch (Brasilien)](screenshots/druck-br.webp)

</details>

## Starten
```
python3 druck-start.py
```
Voraussetzung ist nur Python 3 und eine der unterstützten Distributionen. Das Programm erkennt Ihre Distribution selbst
(`/etc/os-release`) und nutzt deren Paketmanager (**pacman, apt, dnf, zypper**). **Fehlende Programme installiert es auf
Wunsch selbst** – siehe „Fehlende Programme“ weiter unten.

## Das Fenster auf einen Blick
- **Links, Menüs von oben nach unten**
  - **Start**: der *Assistent* („Was möchten Sie tun?“). Hier anfangen, wenn Sie unsicher sind.
  - **Einrichten**: Drucker erkennen & einrichten · Queue neu aufbauen · Sicherungen
  - **Prüfen**: *Trockenlauf* (Haken) · Schnellcheck · Filtertest · Vollständige Diagnose · Matrix-Test
  - **Pakete**: Paket festhalten / freigeben · Downgrade (ältere Version) · Abhängigkeiten prüfen …
  - *Prüfen* enthält unter Arch/Manjaro zusätzlich den **Matrix-Test** (er braucht Arch-Paketcache und -Archiv).
- **Oben**: Auswahl der Drucker-Queue, ↻ (neu laden) und ⚙ Einstellungen (Netzwerksuche).
- **Mitte, Reiter**
  - **Drucker**: Liste mit Status, Anschluss und Füllstand, darüber die Ampel, darunter Details und Knöpfe
    (Hinzufügen, Umbenennen, Als Standard, Pausieren/Fortsetzen, Testseite, Optionen, Löschen).
  - **Aufträge**: offene Druckaufträge (abbrechen, anhalten, fortsetzen).
  - **Protokoll**: was das Programm gerade tut. **Befunde**: die wichtigsten Ergebnisse der Prüfungen.
- **Unten**: Leeren · Protokoll speichern · Hilfe-Bericht · Abbrechen.

## Trockenlauf: erst ausprobieren, dann ändern
Der Haken **Trockenlauf** steht ganz oben im Menü „Prüfen“, gilt aber für **alle** Aktionen des Programms. Ist er gesetzt,
zeigt das Programm nur an, was es tun würde (z. B. im Protokoll) und ändert nichts am System. Als Einsteiger lohnt es
sich, neue Aktionen zuerst so auszuprobieren. Rein lesende Prüfungen laufen immer normal.

## Die Ampel verstehen (Reiter „Drucker“)
- **Grün** – alles in Ordnung.
- **Gelb** – Hinweise, z. B. Drucker pausiert, Aufträge angehalten, Tinte fast leer, CUPS startet nicht automatisch mit dem Computer.
- **Rot** – Problem, z. B. Druckdienst läuft nicht oder der Drucker meldet einen Fehler (Papierstau).
Zu jedem Hinweis steht, was zu tun ist. Bei Bedarf erscheinen die Knöpfe **CUPS neu starten** und **Beim Start aktivieren**.

## Häufige Aufgaben
**Ich habe einen neuen Drucker**
1. *Start → Assistent* oder *Einrichten → Drucker erkennen & einrichten* (USB und Netzwerk werden gesucht).
2. Wird er nicht gefunden: Reiter *Drucker → Hinzufügen …* und die IP-Adresse oder den Netzwerknamen eingeben.
3. Zum Schluss *Testseite* drucken.

**Mein Drucker druckt nicht oder falsch**
1. *Prüfen → Schnellcheck*. Das Programm schlägt je nach Ergebnis den nächsten Schritt vor.
2. Hilft das nicht: *Einrichten → Queue neu aufbauen* (vorher wird automatisch eine Sicherung angelegt).

**Ein Auftrag hängt und blockiert alles**
Reiter *Aufträge*, Auftrag markieren, *Auswahl abbrechen* (oder *Alle abbrechen …*). Steht dort „Wartet (Drucker pausiert)“:
Reiter *Drucker*, Drucker markieren, *Fortsetzen*.

**Tinte oder Papier prüfen**
Reiter *Drucker*, Drucker markieren: unter der Liste stehen Füllstände als Balken und Hinweise des Druckers.
Meldet der Drucker keine Füllstände, zeigt das Programm „–“; das ist kein Fehler des Programms.

**Einstellungen ändern (Papierformat, beidseitig, Farbe …)**
Reiter *Drucker → Optionen …*. Wahlweise nur für Ihr Konto oder für alle Benutzer.

**Vor einer Änderung absichern / zurückgehen**
*Einrichten → Sicherungen …*: neue Sicherung anlegen oder eine frühere zurückspielen. Gesichert wird in Ihrem Home-Ordner
(`druck-backup-…`).

**Hilfe in einem Forum holen**
*Hilfe-Bericht …* (unten) erstellt einen Textbericht ohne Dokumentnamen, Benutzername und Home-Pfad sind unkenntlich
gemacht. Druckernamen und IP-Adressen stehen darin – vor dem Weitergeben kurz lesen.

## Fehlende Programme (Abhängigkeiten)
Beim Start prüft das Programm, ob alles da ist, was es braucht, und bietet an, Fehlendes mit dem **Paketmanager Ihrer
Distribution** zu installieren – immer erst nach einer Rückfrage, nie ungefragt. Die Paketnamen unterscheiden sich je
Distribution; das Programm übersetzt sie und installiert nur, was in Ihren Paketquellen existiert:

| wofür | Pflicht? | Arch / Manjaro | Debian / Ubuntu / Mint | Fedora / RHEL-Familie | openSUSE |
|---|---|---|---|---|---|
| grafische Oberfläche (tkinter) | ja | `tk` | `python3-tk` | `python3-tkinter` | `python3-tk` |
| Druckdienst und -befehle, `ipptool` | ja | `cups` | `cups` `cups-client` `cups-ipp-utils` | `cups` `cups-client` `cups-ipptool` | `cups` `cups-client` |
| Filtertest (`cupsfilter`) | nein | `cups-filters` | `cups-filters` | `cups-filters` | `cups-filters` |
| Filtertest-Auswertung (`pdftoppm`) | nein | `poppler` | `poppler-utils` | `poppler-utils` | `poppler-tools` |
| Netzwerksuche (`avahi-browse`) | nein | `avahi` | `avahi-daemon` `avahi-utils` | `avahi` `avahi-tools` | `avahi` `avahi-utils` |
| Namen wie `drucker.local` | nein | `nss-mdns` | `libnss-mdns` | `nss-mdns` | `nss-mdns` |
| USB-Drucker treiberlos | nein | `ipp-usb` | `ipp-usb` | `ipp-usb` | `ipp-usb` |
| USB-Drucker erkennen (`lsusb`) | nein | `usbutils` | `usbutils` | `usbutils` | `usbutils` |

- **Pflichtpakete** werden bei jedem Start erneut angeboten. **Optionale** Pakete fragt das Programm nach einem „Nein“
  nicht noch einmal (gemerkt in `~/.config/druck/config.json`, Schlüssel `deps_declined`).
- Jederzeit nachholen: *Pakete → Abhängigkeiten prüfen …* oder `python3 druck-start.py deps` (zeigt Ihre Distribution, für
  jedes Paket ✓ oder „FEHLT“ und bietet die Installation an).
- Ohne `tkinter` kann kein Fenster öffnen. Deshalb fragt `python3 druck-start.py` in diesem Fall schon **vor** dem Fenster
  in der Konsole, ob das Paket installiert werden soll (danach ggf. das Programm einmal neu starten).
- **Arch:** bewusst kein `pacman -Sy` (Teil-Update); bei „Paket nicht gefunden“ zuerst `sudo pacman -Syu`.
  **Debian/Ubuntu:** schlägt die Installation fehl, wird einmal `apt-get update` ausgeführt und es erneut versucht.
- **Unveränderliche Systeme** (Fedora Silverblue/Kinoite, openSUSE MicroOS/Aeon): Dort installiert das Programm nichts
  selbst, sondern meldet Fehlendes (Installation mit `rpm-ostree`, `transactional-update` oder im Container).
- **sudo:** Das Programm braucht `sudo`. Fehlt es (z. B. minimales Debian), als root nachinstallieren und den Benutzer in
  die Gruppe `sudo`/`wheel` aufnehmen. Unter **openSUSE** fragt sudo standardmäßig nach dem **root-Passwort**.
- Der Trockenlauf-Haken gilt auch hier. `--no-startup` schaltet die Startprüfung ab. Unbekannte Distributionen: nur Meldung.

## Was geht auf welcher Distribution?
| Funktion | Arch / Manjaro | Debian · Fedora · openSUSE |
|---|---|---|
| Drucker erkennen, einrichten, hinzufügen, umbenennen | ja | ja |
| Reiter Drucker / Aufträge, Füllstände, Ampel, Sicherungen, Hilfe-Bericht | ja | ja |
| Schnellcheck, Filtertest, Diagnose | ja | ja (Datei-Prüfung der Pakete über `dpkg --verify` bzw. `rpm -V`) |
| Paket festhalten / freigeben | `IgnorePkg` in `pacman.conf` | `apt-mark hold` · `dnf versionlock` (Plugin nötig) · `zypper addlock` |
| Downgrade | aus dem Arch Linux Archive | ältere Version aus den Paketquellen (viele Distributionen bewahren nur die aktuelle auf) |
| Matrix-Test, Test älterer Pakete aus dem Cache | ja | nein (nur Arch) |
| Treiber-Hinweise | Repo + AUR-Hinweis | Repo-Pakete; Hersteller-Treiber nur als Hinweis |

## Kleines Wörterbuch
- **CUPS** – das Druckprogramm von Linux im Hintergrund; es verwaltet alle Drucker und Aufträge.
- **Queue (Warteschlange)** – ein eingerichteter Drucker in CUPS samt seinen wartenden Aufträgen.
- **Treiberlos (everywhere / IPP)** – der Drucker meldet selbst, was er kann; keine Treibersoftware nötig.
- **Filterkette** – kleine Hilfsprogramme, die ein Dokument in etwas umwandeln, das der Drucker versteht.
- **PPD** – Beschreibungsdatei mit den Fähigkeiten eines Druckers (Papierformate, Optionen).
- **avahi / mDNS** – Hintergrunddienst, mit dem Geräte im Heimnetz (z. B. Drucker) einander finden.
- **sudo** – Administratorrechte; das Programm fragt bei Bedarf nach Ihrem Passwort.

## Für Fortgeschrittene
- Konsole: `python3 druck-start.py --help` zeigt alle Befehle (z. B. `filtertest`, `diagnose`, `--dry-run`, `-p QUEUE`).
- Die Vollständige Diagnose speichert zusätzlich `~/druck-diagnose-….txt`.
- Aufbau: `druck/gui.py` (Oberfläche, alle Tooltipp-Texte im Wörterbuch `TIPS`), `druck/manager.py` (Drucker, Aufträge,
  Füllstände, Ampel, Bericht – ohne Oberfläche), `druck/distro.py` (Distributionserkennung, Paketmanager-Backends, Paketnamen-Tabelle `PKGMAP`), `druck/deps.py`
  (Abhängigkeiten: Tabelle `DEPS`), `druck/commands/`
  (Prüfungen, Einrichten, Sicherungen, Pakete).
- Tests: `python3 -m unittest discover -s tests` (GUI-Tests laufen mit Tk-Attrappen, auch ohne Bildschirm).

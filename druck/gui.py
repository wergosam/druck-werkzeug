"""Grafische Oberfläche (tkinter, nur Standardbibliothek).

Die GUI startet dieselben Commands wie die Konsole. Rückfragen, Auswahllisten und das
sudo-Passwort erscheinen als Dialoge; Ausgabe landet im Protokoll.
"""
from __future__ import annotations

if __name__ == "__main__" and not __package__:      # `python druck/gui.py` statt `python -m druck gui`
    import sys
    from pathlib import Path
    sys.path[0] = str(Path(__file__).resolve().parent.parent)
    from druck.cli import main as _main
    raise SystemExit(_main(["gui", *sys.argv[1:]]))

import os
import re
import sys
import threading
import time
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, ttk
from tkinter import font as tkfont

from . import __version__, cupsutil, deps, distro, i18n, manager, settings, startup, ui
from .commands import auto, backup, detect, diagnose, downgrade, filtertest, hold, matrix, repair
from .commands.filtertest import FilterResult
from .context import Context
from .findings import Findings
from .i18n import tr
from .guicore import Bridge, QueueWriter, last_line, parse_ansi, run_pty
from .sh import Shell

TITLE = "Druck-Werkzeug"
# Helles, ruhiges Blau-Farbschema für die gesamte Oberfläche.
BG, FG = "#edf5fc", "#183653"
PANEL, PANEL_ALT = "#e3effa", "#f7fbff"
BLUE, BLUE_HOVER, BLUE_ACTIVE = "#c7e1f7", "#d8ebfa", "#9fc9eb"
BORDER, MUTED = "#c3d9ec", "#52718d"
COLORS = {"red": "#b83232", "green": "#26734d", "yellow": "#936b12", "blue": "#246da8"}


# Tooltip-Texte (einsteigerfreundlich). {ok} wird durch die Beschriftung des Bestätigen-Buttons ersetzt.
TIPS = {
    "schnellcheck": (
        "Der Schnellcheck ist der beste Startpunkt, wenn Ihr Drucker nicht richtig druckt (z. B. falsche Anzahl Kopien oder gedrehte Seiten).\n"
        "\n"
        "Das Programm prüft dabei automatisch, ob die „Filterkette“ von CUPS richtig arbeitet. CUPS ist das Druckprogramm Ihres Linux-Systems. Die Filterkette ist eine Reihe kleiner Hilfsprogramme, die Ihr Dokument Schritt für Schritt in etwas umwandeln, das der Drucker versteht.\n"
        "\n"
        "Je nach Ergebnis macht Ihnen das Programm einen Vorschlag:\n"
        "• Alles in Ordnung → Es bietet die ausführliche „Vollständige Diagnose“ an.\n"
        "• Fehler gefunden → Es bietet den „Matrix-Test“ an, um die Ursache einzugrenzen.\n"
        "\n"
        "Es wird dabei kein Papier verbraucht und nichts am System verändert."
    ),
    "filtertest": (
        "Dieser Test prüft, ob Ihr Druckauftrag unterwegs „verfälscht“ wird – ganz ohne Papier.\n"
        "\n"
        "Getestet wird, ob die gewünschte Anzahl der Kopien erhalten bleibt und ob Querformat-Seiten richtig gedreht werden. Dazu schickt das Programm eine Testdatei durch die Filterkette von CUPS (mit dem Befehl „cupsfilter“). Die „Filterkette“ ist eine Reihe kleiner Hilfsprogramme, die Ihr Dokument für den Drucker umwandeln. Eines davon heißt „pdftopdf“ und kümmert sich unter anderem um Kopien und Drehung.\n"
        "\n"
        "Im nächsten Fenster können Sie ein Häkchen setzen: Dann werden bei Fehlern ältere Programmversionen aus dem Zwischenspeicher (Cache) von „pacman“ angeboten, die Sie testweise installieren können. Pacman ist die Software-Verwaltung von Arch Linux. Ohne Häkchen wird nichts installiert. Diese Möglichkeit gibt es nur unter Arch und Manjaro; auf anderen Distributionen nutzen Sie dafür „Downgrade“ im Menü „Pakete“."
    ),
    "diagnose": (
        "Die Diagnose sammelt alle wichtigen Informationen rund um Ihren Drucker an einer Stelle und fasst sie in einem Bericht zusammen. So lassen sich Probleme finden, und andere können Ihnen später leichter helfen.\n"
        "\n"
        "Untersucht werden:\n"
        "• Ihr System,\n"
        "• die Druckerwarteschlange („Queue“ – so nennt CUPS den eingerichteten Drucker),\n"
        "• die Treiberbeschreibung des Druckers (die sogenannte PPD-Datei),\n"
        "• was der Drucker über das Druckprotokoll „IPP“ (Internet Printing Protocol) über sich meldet,\n"
        "• die Protokolle (Logs) von CUPS.\n"
        "\n"
        "Der Bericht wird zusätzlich als Textdatei in Ihrem Home-Ordner gespeichert (~/druck-diagnose-….txt).\n"
        "\n"
        "Optional im nächsten Fenster: bis zu 4 Testseiten (A4) drucken und ein ausführliches CUPS-Protokoll mitschreiben lassen (dafür wird Ihr Administrator-Passwort, „sudo“, gebraucht). Die Diagnose selbst ändert nichts am System."
    ),
    "matrix": (
        "Nur unter Arch und Manjaro verfügbar (der Knopf erscheint auf anderen Distributionen nicht).\n"
        "\n"
        "Der Matrix-Test hilft herauszufinden, ob ein Druckfehler von einer neueren Programmversion verursacht wird.\n"
        "\n"
        "Dazu wird eine ältere Version des Pakets „libcupsfilters“ (eine Programmbibliothek, die CUPS zum Umwandeln von Druckdaten nutzt) nur vorübergehend entpackt – sie wird nicht im System installiert. Mit ihr wird das Hilfsprogramm „pdftopdf“ in verschiedenen Kombinationen ausprobiert. So sehen Sie, ob mit der älteren Version Kopien und Drehung wieder stimmen.\n"
        "\n"
        "Lassen Sie das Feld im nächsten Fenster leer, wird das Paket automatisch aus dem „Arch Linux Archive“ geladen. Das ist ein Online-Archiv, das alte Paketversionen aufbewahrt; dafür brauchen Sie eine Internetverbindung.\n"
        "\n"
        "Ihr System bleibt dabei unverändert."
    ),
    "detect": (
        "Sucht Ihren Drucker und richtet ihn auf Wunsch gleich ein – ideal, wenn der Drucker neu ist oder in der Liste fehlt.\n"
        "\n"
        "Gesucht wird an zwei Stellen: an den USB-Anschlüssen und – wenn Sie das Häkchen lassen – im Netzwerk (WLAN/LAN). Die Netzwerksuche nutzt „avahi“, einen Hintergrunddienst, mit dem sich Geräte im Heimnetz automatisch finden (Fachbegriff: mDNS). Die Funde werden zusammengeführt, sodass jeder Drucker nur einmal erscheint.\n"
        "\n"
        "Danach können Sie einen passenden Treiber auswählen (das ist die Software, mit der Ihr Computer mit dem Drucker „spricht“). Das Programm legt dann die „Queue“ an – so nennt CUPS den eingerichteten Drucker.\n"
        "\n"
        "Wollen Sie nur sehen, was gefunden wird, setzen Sie im nächsten Fenster das Häkchen „Nur auflisten, nichts einrichten“."
    ),
    "repair": (
        "Baut die Druckerwarteschlange („Queue“ = der eingerichtete Drucker in CUPS) komplett neu auf. Das hilft, wenn der Drucker nach Updates oder Änderungen nicht mehr zuverlässig druckt.\n"
        "\n"
        "Ablauf: Zuerst wird eine Sicherungskopie der CUPS-Einstellungen angelegt (Ordner /etc/cups). Danach werden alte HP-Druckerwarteschlangen gelöscht und eine neue wird erstellt.\n"
        "\n"
        "Im nächsten Fenster wählen Sie die Methode:\n"
        "• ippusb (voreingestellt): „treiberlos“ – der Drucker meldet selbst, was er kann, ein spezieller Treiber ist nicht nötig.\n"
        "• hplip: nutzt den HP-Treiber „HPLIP“ (für HP-Drucker).\n"
        "\n"
        "Danach können 3 Testseiten gedruckt werden.\n"
        "\n"
        "Tipp: Mit dem Haken „Trockenlauf“ links im Menü „Prüfen“ werden die Befehle nur angezeigt und noch nicht ausgeführt. So können Sie vorab prüfen, was passieren würde."
    ),
    "hold": (
        "Hält ein Programmpaket auf seiner jetzigen Version fest oder gibt es wieder frei.\n"
        "\n"
        "Normalerweise aktualisiert Ihre Distribution bei jedem System-Update alle Programme. Wenn aber eine bestimmte Version bei Ihnen gut funktioniert (z. B. die Druck-Bibliothek „libcupsfilters“), können Sie hier verhindern, dass ein Update sie wieder ersetzt. Technisch nutzt das Programm dafür den Paketmanager: unter Arch/Manjaro den Eintrag „IgnorePkg“ in /etc/pacman.conf, unter Debian/Ubuntu „apt-mark hold“, unter Fedora „dnf versionlock“ (dafür ist ein Plugin nötig) und unter openSUSE „zypper addlock“.\n"
        "\n"
        "Wichtig: Ein festgehaltenes Paket bekommt keine Updates mehr – auch keine Sicherheitsupdates. Geben Sie es wieder frei, sobald es nicht mehr nötig ist.\n"
        "\n"
        "Im nächsten Fenster geben Sie den Paketnamen ein (voreingestellt „libcupsfilters“; der Name wird für Ihre Distribution passend übersetzt)."
    ),
    "downgrade": (
        "Installiert eine ältere Version eines Programms. „Downgrade“ bedeutet „Rückschritt auf eine frühere Version“ und ist sinnvoll, wenn nach einem Update etwas nicht mehr funktioniert, z. B. der Drucker.\n"
        "\n"
        "Unter Arch/Manjaro lädt das Programm die Liste aus dem „Arch Linux Archive“ (ein Online-Archiv aller früheren Paketversionen; Internet nötig). Unter Debian/Ubuntu, Fedora und openSUSE werden die in Ihren Paketquellen noch vorhandenen Versionen angeboten – viele Distributionen bewahren allerdings nur die aktuelle Version auf; dann meldet das Programm, dass es keine andere gibt. Sie wählen eine Version aus, und sie wird installiert (Administrator-Passwort „sudo“ nötig).\n"
        "\n"
        "Tipp: Schützen Sie das Paket danach mit „Paket festhalten / freigeben“ vor Updates, sonst wird die alte Version beim nächsten System-Update wieder ersetzt."
    ),
    "refresh": (
        "Aktualisiert die Liste der Drucker oben links sowie die Reiter „Drucker“ und „Aufträge“.\n"
        "\n"
        "Nutzen Sie das, wenn Sie einen Drucker neu eingerichtet, gelöscht oder umbenannt haben und er noch fehlt oder noch falsch aufgeführt wird.\n"
        "\n"
        "Im Hintergrund wird CUPS (das Druckprogramm von Linux) gefragt, welche Drucker („Queues“) es gerade kennt. Dabei wird nichts verändert."
    ),
    "settings": (
        "Hier stellen Sie ein, wie das Programm mit „avahi“ umgehen soll. avahi ist ein kleiner Hintergrunddienst, der für die Suche nach Netzwerkdruckern (WLAN/LAN) gebraucht wird. Ohne ihn findet das Programm Drucker im Netzwerk nicht.\n"
        "\n"
        "Sie können wählen:\n"
        "• Für die Sitzung starten: avahi läuft bis zum Beenden bzw. Neustart.\n"
        "• Dauerhaft aktivieren: avahi startet bei jedem Systemstart von selbst (dafür wird Ihr Administrator-Passwort, „sudo“, gebraucht).\n"
        "• Beim Beenden stoppen: avahi wird wieder ausgeschaltet, wenn Sie dieses Programm schließen (nur wenn das Programm es selbst gestartet hat).\n"
        "\n"
        "Außerdem wählen Sie hier die Sprache des Programms.\n"
        "\n"
        "Während eine Aktion läuft, ist dieser Button gesperrt."
    ),
    "dry": (
        "Der „Trockenlauf“ ist ein Probelauf ohne Risiko. Ist der Haken gesetzt, zeigt das Programm nur an, was es tun würde. Der Haken gilt für alle Aktionen des Programms – auch für „Einrichten“, „Pakete“ und die Knöpfe in den Reitern „Drucker“ und „Aufträge“. Befehle, die Ihr System verändern (z. B. Programme installieren oder entfernen, Druckerwarteschlangen löschen oder Systemdateien ändern), werden dann nicht ausgeführt.\n"
        "\n"
        "So können Sie in Ruhe im Protokoll nachlesen, was passieren würde. Reine Prüfungen, die nichts verändern (z. B. die Diagnose), laufen ganz normal.\n"
        "\n"
        "Tipp: Als Einsteiger probieren Sie eine Aktion am besten zuerst mit Haken aus und sehen sich das Ergebnis im Protokoll an."
    ),
    "tab_log": (
        "Das Protokoll ist das „Tagebuch“ des Programms: Hier erscheint die laufende Ausgabe jeder Aktion – welche Befehle ausgeführt werden sowie Meldungen, Warnungen und Fehler.\n"
        "\n"
        "Die Farben helfen beim Lesen: Grün steht meist für „in Ordnung“, Rot für Fehler, Gelb für Warnungen."
    ),
    "tab_findings": (
        "„Befunde“ sind die wichtigsten Ergebnisse auf einen Blick. Das Programm fasst hier zusammen, was es bei seinen Prüfungen gefunden hat (z. B. Auffälligkeiten oder Fehler), damit Sie nicht das ganze Protokoll durchlesen müssen.\n"
        "\n"
        "Der Reiter füllt sich, nachdem eine Prüfung gelaufen ist."
    ),
    "cancel": (
        "Bricht die gerade laufende Aktion ab. Das geht nur, solange etwas läuft – sonst ist der Button grau.\n"
        "\n"
        "Bitte etwas Geduld: Der Abbruch wirkt erst, wenn der aktuelle Teilschritt fertig ist (in der Statuszeile steht dann „Abbruch angefordert“). Schritte, die schon erledigt wurden, werden nicht automatisch rückgängig gemacht."
    ),
    "save_log": (
        "Speichert alles, was derzeit im Protokoll steht, als Textdatei (.txt), ohne Farbcodes. Ein Fenster fragt Sie, wo die Datei abgelegt werden soll; vorgeschlagen wird der Name „druck-protokoll.txt“.\n"
        "\n"
        "Praktisch, wenn Sie in einem Forum um Hilfe bitten oder jemandem das Ergebnis zeigen möchten: Die Datei können Sie dann einfach anhängen."
    ),
    "clear": (
        "Löscht die Anzeige im Protokoll, damit die nächste Aktion auf einer leeren Fläche beginnt und Sie nicht durch alte Meldungen blättern müssen.\n"
        "\n"
        "Dateien, die Sie schon gespeichert haben, und Berichte bleiben unberührt. Wollen Sie den Text behalten, speichern Sie ihn vorher mit „Protokoll speichern …“."
    ),
    "dlg_cancel": (
        "Schließt dieses Fenster, ohne etwas zu starten oder zu verändern. Es passiert nichts weiter."
    ),
    "dlg_ok": (
        "„{ok}“: Übernimmt Ihre Eingaben aus diesem Fenster und führt die Aktion damit aus."
    ),
    "choose_cancel": (
        "Schließt die Liste, ohne einen Eintrag auszuwählen. Die laufende Aktion wird dann übersprungen oder abgebrochen."
    ),
    "choose_ok": (
        "Übernimmt den Eintrag, der in der Liste markiert ist (einmal anklicken, bis er hervorgehoben ist). Ein Doppelklick auf einen Eintrag macht dasselbe."
    ),
    "no": (
        "Antwortet mit „Nein“: Der vorgeschlagene Schritt wird nicht ausgeführt."
    ),
    "yes": (
        "Antwortet mit „Ja“: Der vorgeschlagene Schritt wird ausgeführt. Lesen Sie die Frage bitte sorgfältig, besonders wenn etwas installiert oder gelöscht werden soll."
    ),
    "msg_ok": (
        "Bestätigt diesen Hinweis. Das Fenster schließt sich, und die laufende Aktion macht weiter."
    ),
    "tab_printers": (
        "„Drucker“ zeigt auf einen Blick alle eingerichteten Drucker. Jeder Drucker hat eine „Warteschlange“ (englisch „Queue“). So nennt CUPS, das Druckprogramm von Linux, einen eingerichteten Drucker samt seinen wartenden Druckaufträgen.\n"
        "\n"
        "Die Spalten:\n"
        "• Der Stern ★ markiert Ihren Standarddrucker – den Drucker, der automatisch benutzt wird, wenn Sie nichts anderes wählen.\n"
        "• „Status“ zeigt, ob der Drucker bereit ist, gerade druckt oder pausiert wurde.\n"
        "• „Anschluss“ sagt, wie der Drucker verbunden ist (USB oder Netzwerk).\n"
        "• „Füllstand“ zeigt den niedrigsten Stand von Tinte oder Toner (z. B. „12 % Magenta“). „–“ bedeutet: Der Drucker meldet keine Füllstände.\n"
        "\n"
        "Ganz oben zeigt eine „Ampel“ den Gesamtzustand: grün = alles in Ordnung, gelb = Hinweise, rot = Problem – jeweils mit einem Tipp, was zu tun ist.\n"
        "\n"
        "Die Liste aktualisiert sich alle paar Sekunden von selbst. Markieren Sie einen Drucker und nutzen Sie die Knöpfe darunter.\n"
        "\n"
        "Unter der Liste sehen Sie die Details des markierten Druckers: Füllstände von Tinte oder Toner als Balken und Hinweise des Druckers (zum Beispiel „Papier ist leer“)."
    ),
    "tab_jobs": (
        "„Aufträge“ zeigt alle Druckaufträge, die noch nicht fertig gedruckt sind (die „Druckwarteschlange“). Ein einzelner hängender Auftrag kann alle folgenden blockieren – dann hilft es, ihn hier abzubrechen.\n"
        "\n"
        "Steht bei einem Auftrag „Wartet (Drucker pausiert)“, wurde der Drucker angehalten. Wechseln Sie dann zum Reiter „Drucker“ und klicken Sie auf „Fortsetzen“.\n"
        "\n"
        "Dokumentnamen anderer Benutzer sind aus Datenschutzgründen oft nicht sichtbar. Die Liste aktualisiert sich alle paar Sekunden von selbst."
    ),
    "pr_default": (
        "Macht den markierten Drucker zu Ihrem Standarddrucker. Das ist der Drucker, der in Programmen automatisch vorgewählt ist, wenn Sie drucken.\n"
        "\n"
        "Die Einstellung gilt für Ihr Benutzerkonto (sie wird in Ihrem Home-Ordner gespeichert), nicht für andere Benutzer des Computers. Ein Administrator-Passwort wird dafür nicht gebraucht."
    ),
    "pr_levels": (
        "Blendet Tinten- und Papierstand für den markierten Drucker aus (oder wieder ein).\n"
        "\n"
        "Nützlich, wenn ein Drucker diese Werte nicht zuverlässig meldet (z. B. immer gleiche Tintenstände oder „Papier leer“ trotz eingelegtem Papier). Das Programm zeigt dann keine Füllstände und keine Papierhinweise mehr für diesen Drucker an und warnt auch nicht davor. Papierstau, offene Klappen und andere Fehler werden weiterhin gemeldet.\n"
        "\n"
        "Die Einstellung wird in Ihrem Home-Ordner gespeichert (~/.config/druck/config.json); ein Administrator-Passwort wird nicht gebraucht."
    ),
    "pr_pause": (
        "Hält den markierten Drucker an („pausieren“) oder setzt ihn fort. Der Knopf zeigt automatisch, was gerade möglich ist: Ist der Drucker bereit, heißt er „Pausieren“; ist der Drucker pausiert, heißt er „Fortsetzen“.\n"
        "\n"
        "Pausieren: Neue Aufträge werden weiterhin angenommen, aber nicht gedruckt – sie warten in der Schlange. Praktisch, wenn Sie Papier nachlegen oder die Patrone wechseln wollen oder verhindern möchten, dass gerade etwas Ungewolltes ausgedruckt wird.\n"
        "\n"
        "Fortsetzen: Der Drucker druckt die wartenden Aufträge sofort nacheinander. Das hilft auch, wenn CUPS den Drucker nach einem Fehler (z. B. Papierstau oder ausgeschaltet) von selbst angehalten hat. Beheben Sie bitte zuerst die Ursache.\n"
        "\n"
        "Unter Umständen wird Ihr Administrator-Passwort („sudo“) abgefragt."
    ),
    "pr_test": (
        "Druckt eine Testseite (DIN A4, hochkant, mit Rahmen) auf dem markierten Drucker. So sehen Sie, ob der Drucker erreichbar ist und ob die Seite vollständig und richtig platziert gedruckt wird.\n"
        "\n"
        "Es wird ein Blatt Papier verbraucht; vorher werden Sie noch einmal gefragt."
    ),
    "pr_delete": (
        "Entfernt den markierten Drucker samt seiner Warteschlange aus dem System. Das Gerät selbst bleibt natürlich unverändert, und Sie können es später mit „Drucker erkennen & einrichten“ wieder einrichten.\n"
        "\n"
        "Vor dem Löschen werden Sie noch einmal gefragt. Wartende Aufträge dieses Druckers gehen verloren. Meist wird dafür Ihr Administrator-Passwort („sudo“) gebraucht."
    ),
    "job_cancel": (
        "Bricht den markierten Auftrag ab und entfernt ihn aus der Warteschlange – er wird nicht gedruckt. Das hilft, wenn ein Auftrag hängt und alle weiteren blockiert, oder wenn Sie versehentlich etwas gesendet haben.\n"
        "\n"
        "Mehrere Aufträge markieren Sie mit gedrückter Strg-Taste. Aufträge anderer Benutzer abzubrechen erfordert Ihr Administrator-Passwort („sudo“)."
    ),
    "job_cancel_all": (
        "Bricht ALLE angezeigten Aufträge auf einmal ab, bei allen Druckern. Nützlich, wenn die Warteschlange „verstopft“ ist und Sie von vorn beginnen möchten.\n"
        "\n"
        "Vorher werden Sie gefragt; dabei sehen Sie, wie viele Aufträge betroffen sind."
    ),
    "job_hold": (
        "Hält den markierten Auftrag an: Er bleibt in der Warteschlange, wird aber erst gedruckt, wenn Sie ihn mit „Fortsetzen“ freigeben. So können Sie einen Auftrag zurückstellen, ohne ihn zu verlieren – zum Beispiel, wenn zuerst etwas anderes gedruckt werden soll."
    ),
    "job_resume": (
        "Gibt einen angehaltenen Auftrag wieder frei. Er reiht sich in die Warteschlange ein und wird gedruckt, sobald er an der Reihe ist."
    ),
    "pr_options": (
        "Öffnet die Voreinstellungen des markierten Druckers: zum Beispiel das Papierformat (meist A4), ob beidseitig gedruckt wird, Farbe oder Graustufen und die Druckqualität. Es werden nur die Einstellungen angeboten, die der Drucker tatsächlich unterstützt.\n"
        "\n"
        "Sie wählen, ob die Änderung nur für Ihr Benutzerkonto gelten soll (ohne Administrator-Passwort) oder für alle Benutzer des Computers (dafür wird Ihr Administrator-Passwort, „sudo“, gebraucht).\n"
        "\n"
        "Hinweis: Einstellungen, die Sie früher nur für Ihr Konto gespeichert haben, haben Vorrang vor den Einstellungen für alle."
    ),
    "detail": (
        "Hier stehen die Details des markierten Druckers.\n"
        "\n"
        "• Füllstände: Wie voll Tintenpatronen oder Toner noch sind. Ein Balken zeigt den Stand in Prozent. Bei einem Auffangbehälter für Resttinte bedeutet ein hoher Wert, dass er bald voll ist.\n"
        "• Hinweise: Meldungen des Druckers im Klartext, zum Beispiel „Papier ist leer“ oder „Abdeckung ist offen“.\n"
        "\n"
        "Nicht jeder Drucker meldet Füllstände an den Computer – das hängt vom Gerät und vom Anschluss ab. Fehlen sie, ist das kein Fehler des Programms."
    ),
    "pr_add": (
        "Richtet einen Netzwerkdrucker über seine Adresse ein – praktisch, wenn die automatische Suche („Drucker erkennen & einrichten“) ihn nicht findet.\n"
        "\n"
        "Sie geben einen Namen für den Drucker ein (nur Buchstaben, Ziffern, „-“ und „_“) und seine Adresse. Das kann die IP-Adresse sein (z. B. 192.168.1.50, steht oft im Menü oder auf dem Konfigurationsblatt des Druckers) oder sein Netzwerkname (z. B. drucker.local).\n"
        "\n"
        "Das Programm prüft zuerst, ob dort wirklich ein Drucker antwortet, und richtet ihn dann „treiberlos“ ein: Der Drucker meldet selbst, was er kann, sodass keine Treibersoftware nötig ist. Das Papierformat wird auf A4 gestellt. Dafür wird Ihr Administrator-Passwort („sudo“) gebraucht."
    ),
    "cups_restart": (
        "Startet den Druckdienst „CUPS“ neu. CUPS ist das Programm im Hintergrund, das alle Druckaufträge verwaltet und an die Drucker weitergibt.\n"
        "\n"
        "Ein Neustart hilft oft, wenn etwas hängt: zum Beispiel wenn ein Drucker als „nicht erreichbar“ angezeigt wird, Aufträge nicht verschwinden oder nach einem Update nichts mehr gedruckt wird. Meist dauert er nur wenige Sekunden.\n"
        "\n"
        "Vorher werden Sie gefragt, denn ein gerade laufender Druckauftrag kann dabei abbrechen. Wartende Aufträge bleiben normalerweise erhalten. Dafür wird Ihr Administrator-Passwort („sudo“) gebraucht."
    ),
    "backup": (
        "Hier verwalten Sie Sicherungen Ihrer Druckeinstellungen. Eine Sicherung enthält alle eingerichteten Drucker samt ihren Einstellungen (den Systemordner /etc/cups) und – falls vorhanden – Ihre eigenen Voreinstellungen. Sie liegt als Ordner „druck-backup-…“ in Ihrem Home-Ordner.\n"
        "\n"
        "Im nächsten Fenster können Sie:\n"
        "• eine neue Sicherung anlegen – ratsam, bevor Sie etwas ändern, oder\n"
        "• eine vorhandene Sicherung zurückspielen – wenn nach einer Änderung nichts mehr funktioniert.\n"
        "\n"
        "Beim Zurückspielen sichert das Programm zuerst den aktuellen Zustand (so können Sie das Zurückspielen selbst wieder rückgängig machen), hält den Druckdienst kurz an, spielt die Dateien zurück und startet den Dienst wieder. Dafür wird Ihr Administrator-Passwort („sudo“) gebraucht.\n"
        "\n"
        "Hinweis: „Queue neu aufbauen“ legt automatisch vorher eine Sicherung an."
    ),
    "pr_rename": (
        "Gibt dem markierten Drucker einen neuen Namen. Der Name erscheint in Druckdialogen und in dieser Liste (erlaubt sind Buchstaben, Ziffern, „-“ und „_“, keine Leerzeichen).\n"
        "\n"
        "CUPS, das Druckprogramm von Linux, kann Drucker nicht direkt umbenennen. Das Programm legt deshalb einen neuen Drucker mit derselben Adresse und demselben Treiber an, übernimmt wartende Aufträge und die Rolle als Standarddrucker und entfernt dann den alten.\n"
        "\n"
        "Danach müssen Programme, die sich den alten Namen gemerkt hatten, den Drucker neu auswählen. Einzelne Voreinstellungen (z. B. beidseitig drucken) bitte unter „Optionen …“ prüfen. Dafür wird Ihr Administrator-Passwort („sudo“) gebraucht."
    ),
    "assistant": (
        "Der Assistent ist der einfachste Einstieg, wenn Sie nicht wissen, welcher Knopf der richtige ist. Sie beantworten eine Frage in Alltagssprache („Was möchten Sie tun?“), und das Programm führt Sie zum passenden Ablauf:\n"
        "\n"
        "• neuen Drucker automatisch suchen und einrichten,\n"
        "• einen Netzwerkdrucker über seine Adresse einrichten,\n"
        "• prüfen, warum der Drucker nicht richtig druckt,\n"
        "• die Druckerwarteschlange neu aufbauen,\n"
        "• Aufträge ansehen oder abbrechen,\n"
        "• Drucker umbenennen, pausieren oder löschen.\n"
        "\n"
        "Es wird nichts verändert, bevor Sie im jeweiligen Ablauf noch einmal bestätigen."
    ),
    "autostart": (
        "Schaltet den Druckdienst „CUPS“ so, dass er beim Einschalten des Computers automatisch mitstartet. Dieser Knopf erscheint nur, wenn das bisher nicht der Fall ist.\n"
        "\n"
        "Ohne Autostart funktioniert Drucken, solange der Dienst gerade läuft – nach einem Neustart des Computers aber nicht mehr, bis jemand den Dienst von Hand startet. Mit dem Knopf wird das dauerhaft behoben. Dafür wird Ihr Administrator-Passwort („sudo“) gebraucht."
    ),
    "about": (
        "Zeigt die Programmversion, die Lizenz und die Internetseite des Programms (GitHub), wo Sie Neuigkeiten und Fehlermeldungen finden.\n"
        "\n"
        "Die Versionsnummer brauchen Sie, wenn Sie in einem Forum oder bei GitHub um Hilfe bitten."
    ),
    "report": (
        "Erstellt einen Textbericht über Ihre Drucker, den Sie in einem Forum oder bei einer Hilfe-Anfrage weitergeben können. Das spart viele Rückfragen, denn Helfende sehen sofort, was bei Ihnen los ist.\n"
        "\n"
        "Im Bericht stehen: Ihr System, der Gesamtzustand („Ampel“), die Drucker mit Status, Anschluss und Füllständen, die offenen Aufträge (ohne Dokumentnamen), die Versionen wichtiger Druckprogramme und die letzten Warnungen und Fehler von CUPS.\n"
        "\n"
        "Der Benutzername und Ihr Home-Ordner werden unkenntlich gemacht. Druckernamen und Geräteadressen (z. B. IP-Adressen im Heimnetz) stehen aber drin: Bitte lesen Sie den Bericht vor dem Weitergeben kurz durch. Gespeichert wird als Textdatei – wo, bestimmen Sie."
    ),
    "deps": (
        "Prüft, ob alle Programme vorhanden sind, die dieses Werkzeug für seine Funktionen braucht, und zeigt für jedes, wofür es gebraucht wird: zum Beispiel „cups“ (der Druckdienst selbst), „avahi“ (Netzwerksuche nach Druckern) oder „ipp-usb“ (USB-Drucker ohne Treiber).\n"
        "\n"
        "Fehlt etwas, bietet das Programm an, es zu installieren (mit dem Paketmanager Ihrer Distribution: pacman, apt, dnf oder zypper). Vorher werden Sie gefragt, und für die Installation wird Ihr Administrator-Passwort („sudo“) gebraucht.\n"
        "\n"
        "Diese Prüfung läuft auch automatisch beim Start des Programms. Haben Sie dort eine Installation abgelehnt, fragt das Programm bei optionalen Paketen nicht jedes Mal neu – hier können Sie es jederzeit nachholen."
    ),
}

class Tooltip:
    """Ausführlicher Tooltip im hellblauen Theme (Verzögerung, mehrzeilig, bleibt im Bildschirm).

    Bindet sich an das Widget und alle seine Kinder (z. B. beim CheckBox-Frame).
    """
    DELAY_MS = 450
    WRAP = 480

    def __init__(self, widget, text: str):
        self.widget = widget
        self.text = tr(text)
        self._tip: tk.Toplevel | None = None
        self._after = None
        self._bind_tree(widget)

    def _bind_tree(self, w) -> None:
        w.bind("<Enter>", self._schedule, add="+")
        w.bind("<Leave>", self._hide, add="+")
        w.bind("<ButtonPress-1>", self._hide, add="+")
        w.bind("<Destroy>", self._hide, add="+")
        children = w.winfo_children()
        if isinstance(children, (list, tuple)):     # robust gegen Attrappen in den Tests
            for child in children:
                self._bind_tree(child)

    def _schedule(self, event=None) -> None:
        self._cancel()
        x = event.x_root if event is not None else self.widget.winfo_rootx()
        y = event.y_root if event is not None else self.widget.winfo_rooty()
        self._after = self.widget.after(self.DELAY_MS, lambda: self._show(x, y))

    def _cancel(self) -> None:
        if self._after is not None:
            try:
                self.widget.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    def _show(self, x: int, y: int) -> None:
        self._after = None
        if self._tip is not None or not self.text:
            return
        try:
            tip = tk.Toplevel(self.widget)
            tip.wm_overrideredirect(True)
            tip.attributes("-topmost", True)
            frame = tk.Frame(tip, bg=BORDER, padx=1, pady=1)
            frame.pack()
            tk.Label(frame, text=self.text, justify="left", wraplength=self.WRAP,
                     bg=PANEL_ALT, fg=FG, padx=10, pady=7,
                     font=("TkDefaultFont", 10)).pack()
            tip.update_idletasks()
            w, h = tip.winfo_reqwidth(), tip.winfo_reqheight()
            sw, sh = tip.winfo_screenwidth(), tip.winfo_screenheight()
            px = min(x + 14, sw - w - 4)
            py = y + 20
            if py + h > sh - 4:            # unten kein Platz: oberhalb des Mauszeigers
                py = max(4, y - h - 10)
            tip.wm_geometry(f"+{max(4, px)}+{py}")
            self._tip = tip
        except tk.TclError:
            self._tip = None

    def _hide(self, _event=None) -> None:
        self._cancel()
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None


class RoundedButton(tk.Canvas):
    """Klarer, leicht erhöhter Button mit dezent gerundeten Ecken."""
    def __init__(self, master, text="", command=None, width=None, state="normal", style=None,
                 tooltip=None, **kwargs):
        kwargs.pop("default", None)
        text = tr(text)
        self.label = text
        self.command = command
        self.enabled = state != "disabled"
        self.base = "#b8d9f3" if style != "Side.TButton" else "#d2e7f8"
        self.hover = "#a5cfee"
        self.active = "#8fbfe8"
        px_width = (width * 7 + 30) if width else max(104, len(str(text)) * 8 + 34)
        super().__init__(master, width=px_width, height=42, bg=BG,
                         highlightthickness=0, bd=0, relief="flat")
        self._shadow = self.create_polygon(*self._rounded_points(px_width - 2, 34, 8, 2, 1),
            fill="#c5d9e9", outline="#c5d9e9")
        self._shape = self.create_polygon(*self._rounded_points(px_width - 2, 34, 8, 0, 1),
            fill=self.base, outline=self.base)
        self._text = self.create_text(px_width // 2, 17, text=text, fill=FG,
            font=("TkDefaultFont", 10), anchor="center")
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Configure>", self._resize)
        self._redraw()
        if tooltip:
            Tooltip(self, tooltip)

    @staticmethod
    def _rounded_points(w, h, r, y_offset=0, x_offset=0):
        # Polygon points sampled along quarter circles; no spline overshoot,
        # so short buttons remain rounded rectangles rather than pill shapes.
        import math
        pts = []
        corners = ((w-r, r, -90), (w-r, h-r, 0),
                   (r, h-r, 90), (r, r, 180))
        for cx, cy, start in corners:
            for i in range(7):
                angle = math.radians(start + i * 90 / 6)
                pts.extend((cx + r * math.cos(angle) + x_offset, cy + r * math.sin(angle) + y_offset))
        return tuple(pts)

    def _redraw(self, fill=None):
        color = fill or (self.base if self.enabled else PANEL_ALT)
        self.itemconfigure(self._shape, fill=color, outline=color)
        self.itemconfigure(self._text, fill=FG if self.enabled else MUTED)
        self.itemconfigure(self._shadow, state="normal" if self.enabled else "hidden")

    def _enter(self, _event=None):
        if self.enabled: self._redraw(self.hover)
    def _leave(self, _event=None): self._redraw()
    def _press(self, _event=None):
        if self.enabled: self._redraw(self.active)
    def _release(self, event=None):
        if self.enabled:
            self._redraw(self.hover)
            if self.command and event and 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
                self.command()
    def _resize(self, event):
        w, h = max(50, event.width), max(38, event.height)
        self.coords(self._shadow, *self._rounded_points(w-2, h-8, 8, 3, 1))
        self.coords(self._shape, *self._rounded_points(w-2, h-6, 8, 0, 1))
        self.coords(self._text, w // 2, (h-6) // 2)
    def configure(self, cnf=None, **kwargs):
        state = kwargs.pop("state", None)
        if state is not None:
            self.enabled = state != "disabled"
            self._redraw()
        if kwargs or cnf:
            return super().configure(cnf, **kwargs)
    config = configure

    def set_text(self, text: str) -> None:
        """Beschriftung ändern (z. B. „Pausieren“ ⇄ „Fortsetzen“)."""
        text = tr(text)
        self.label = text
        self.itemconfigure(self._text, text=text)


class CheckBox(tk.Frame):
    """Kontrollkästchen im hellblauen Theme mit blauem Rahmen und dunkelblauem Häkchen."""

    BOX_SIZE = 16

    def __init__(self, master, text="", variable: tk.BooleanVar | None = None, command=None, **kwargs):
        text = tr(text)
        bg = kwargs.pop("bg", kwargs.pop("background", BG))
        super().__init__(master, bg=bg, highlightthickness=0, bd=0)
        self._bg = bg
        self.variable = variable if variable is not None else tk.BooleanVar(value=False)
        self.command = command
        self._hover = False
        self._focused = False

        self.box = tk.Canvas(
            self,
            width=self.BOX_SIZE + 2,
            height=self.BOX_SIZE + 2,
            bg=self._bg,
            highlightthickness=0,
            bd=0,
            relief="flat",
            cursor="hand2",
        )
        self.box.pack(side="left", pady=1)

        s = self.BOX_SIZE
        self._rect = self.box.create_rectangle(
            1, 1, s, s,
            fill="#ffffff",
            outline=BORDER,
            width=1.5,
        )
        # Kräftiges dunkelblaues Häkchen innerhalb des 16x16-Kästchens
        self._tick = self.box.create_line(
            4.2, 8.5, 7.2, 11.8, 12.6, 5.0,
            fill="#123653",
            width=2.1,
            capstyle="round",
            joinstyle="round",
        )

        self.label = tk.Label(
            self,
            text=text,
            bg=self._bg,
            fg=FG,
            font=("TkDefaultFont", 10),
            cursor="hand2",
            justify="left",
        )
        self.label.pack(side="left", padx=(6, 0))

        for w in (self, self.box, self.label):
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)
            w.bind("<ButtonPress-1>", self._on_click)
        self.label.bind("<FocusIn>", self._on_focus_in)
        self.label.bind("<FocusOut>", self._on_focus_out)
        self.label.bind("<space>", self._on_space)

        self._trace_id = None
        try:
            self._trace_id = self.variable.trace_add("write", lambda *_: self._redraw())
        except Exception:
            pass
        self._redraw()

    def _on_enter(self, _e=None):
        self._hover = True
        self._redraw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._redraw()

    def _on_focus_in(self, _e=None):
        self._focused = True
        self._redraw()

    def _on_focus_out(self, _e=None):
        self._focused = False
        self._redraw()

    def _on_space(self, _e=None):
        self._toggle()
        return "break"

    def _on_click(self, _e=None):
        self._toggle()

    def _toggle(self):
        try:
            cur = bool(self.variable.get())
        except Exception:
            cur = False
        try:
            self.variable.set(not cur)
        except Exception:
            pass
        self._redraw()
        if callable(self.command):
            self.command()

    def _redraw(self):
        try:
            selected = bool(self.variable.get())
        except Exception:
            selected = False

        border_col = "#6da9d8" if (self._hover or self._focused) else BORDER
        if selected:
            fill_col = "#85b9e2" if self._hover else BLUE_ACTIVE
            tick_state = "normal"
        else:
            fill_col = BLUE_HOVER if self._hover else "#ffffff"
            tick_state = "hidden"

        self.box.itemconfigure(self._rect, fill=fill_col, outline=border_col, width=1.5)
        self.box.itemconfigure(self._tick, fill="#123653", state=tick_state)

    def destroy(self):
        if self._trace_id is not None:
            try:
                self.variable.trace_remove("write", self._trace_id)
            except Exception:
                pass
            self._trace_id = None
        super().destroy()

# ===================================================================================
# Dialoge
# ===================================================================================
class ParamDialog(tk.Toplevel):
    """Kleines Formular: fields = [{name,label,kind:'entry'|'combo'|'check',default,values}]."""

    def __init__(self, parent, title: str, fields: list[dict], intro: str = "", ok_text: str = "Start"):
        super().__init__(parent)
        title, intro, ok_text = tr(title), tr(intro), tr(ok_text)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.configure(background=BG)
        self.result: dict | None = None
        self._back: dict[str, dict[str, str]] = {}      # angezeigter Wert -> Originalwert (Auswahlfelder)
        body = ttk.Frame(self, padding=14)
        body.grid(sticky="nsew")
        row = 0
        if intro:
            ttk.Label(body, text=intro, wraplength=420, justify="left").grid(
                row=row, column=0, columnspan=2, sticky="w", pady=(0, 10))
            row += 1
        self.vars: dict[str, tk.Variable] = {}
        first = None
        for f in fields:
            kind = f.get("kind", "entry")
            if kind == "check":
                var: tk.Variable = tk.BooleanVar(value=f.get("default", False))
                CheckBox(body, text=f["label"], variable=var).grid(
                    row=row, column=0, columnspan=2, sticky="w", pady=2)
            else:
                default = str(f.get("default", ""))
                if kind == "combo":
                    shown = [tr(v) for v in f["values"]]
                    self._back[f["name"]] = dict(zip(shown, f["values"]))
                    default = tr(default)
                var = tk.StringVar(value=default)
                ttk.Label(body, text=tr(f["label"])).grid(row=row, column=0, sticky="w", padx=(0, 10), pady=3)
                if kind == "combo":
                    w = ttk.Combobox(body, textvariable=var, values=shown, state="readonly", width=32)
                else:
                    w = ttk.Entry(body, textvariable=var, width=34)
                w.grid(row=row, column=1, sticky="ew", pady=3)
                first = first or w
            self.vars[f["name"]] = var
            row += 1
        btns = ttk.Frame(body)
        btns.grid(row=row, column=0, columnspan=2, sticky="e", pady=(12, 0))
        RoundedButton(btns, text="Abbrechen", command=self.destroy,
                      tooltip=TIPS["dlg_cancel"]
                      ).pack(side="right", padx=(6, 0))
        RoundedButton(btns, text=ok_text, command=self._ok, default="active",
                      tooltip=tr(TIPS["dlg_ok"], ok=ok_text)
                      ).pack(side="right")
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        self.geometry(f"+{parent.winfo_rootx() + 80}+{parent.winfo_rooty() + 80}")
        self.grab_set()
        (first or self).focus_set()
        if first is not None and isinstance(first, ttk.Combobox):
            first.selection_clear()                 # sonst erscheint der Wert „markiert“ und kaum lesbar

    def _ok(self) -> None:
        self.result = {k: self._back.get(k, {}).get(v.get(), v.get()) for k, v in self.vars.items()}
        self.destroy()

    @classmethod
    def ask(cls, parent, title: str, fields: list[dict], intro: str = "", ok_text: str = "Start") -> dict | None:
        d = cls(parent, title, fields, intro, ok_text)
        parent.wait_window(d)
        return d.result


class ChooseDialog(tk.Toplevel):
    def __init__(self, parent, title: str, prompt: str, options: list[str]):
        super().__init__(parent)
        title, prompt = tr(title), tr(prompt)
        self.title(title)
        self.transient(parent)
        self.configure(background=BG)
        self.result: int | None = None
        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text=prompt, wraplength=560, justify="left").pack(anchor="w", pady=(0, 8))
        box = ttk.Frame(frm)
        box.pack(fill="both", expand=True)
        self.lb = tk.Listbox(box, width=78, height=min(max(len(options), 4), 16), activestyle="dotbox",
                             exportselection=False, bg="#f7fbff", fg="#183653",
                             selectbackground="#9fc9eb", selectforeground="#123653",
                             highlightbackground="#c3d9ec", highlightcolor="#6da9d8", relief="flat")
        sb = ttk.Scrollbar(box, command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        self.lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        for o in options:
            self.lb.insert("end", tr(o))
        if options:
            self.lb.selection_set(0)
        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(10, 0))
        RoundedButton(btns, text="Abbrechen", command=self.destroy,
                      tooltip=TIPS["choose_cancel"]
                      ).pack(side="right", padx=(6, 0))
        RoundedButton(btns, text="Auswählen", command=self._ok, default="active",
                      tooltip=TIPS["choose_ok"]
                      ).pack(side="right")
        self.lb.bind("<Double-Button-1>", lambda e: self._ok())
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        self.geometry(f"+{parent.winfo_rootx() + 60}+{parent.winfo_rooty() + 60}")
        self.grab_set()
        self.lb.focus_set()

    def _ok(self) -> None:
        sel = self.lb.curselection()
        self.result = int(sel[0]) if sel else None
        self.destroy()

    @classmethod
    def ask(cls, parent, title: str, prompt: str, options: list[str]) -> int | None:
        d = cls(parent, title, prompt, options)
        parent.wait_window(d)
        return d.result


class TextPromptDialog(tk.Toplevel):
    """Eigener Eingabedialog im blauen Farbschema (ersetzt simpledialog.askstring)."""

    def __init__(self, parent, title: str, prompt: str, show: str | None = None, ok_text: str = "OK"):
        super().__init__(parent)
        title, prompt = tr(title), tr(prompt)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.configure(background=BG)
        self.result: str | None = None

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)

        ttk.Label(body, text=prompt, wraplength=400, justify="left").pack(anchor="w", pady=(0, 8))

        self.var = tk.StringVar()
        entry_kwargs: dict = {"textvariable": self.var, "width": 34}
        if show:
            entry_kwargs["show"] = show
        entry = ttk.Entry(body, **entry_kwargs)
        entry.pack(fill="x", pady=(0, 12))

        btns = ttk.Frame(body)
        btns.pack(fill="x")
        RoundedButton(btns, text="Abbrechen", command=self.destroy,
                      tooltip=TIPS["dlg_cancel"]
                      ).pack(side="right", padx=(6, 0))
        RoundedButton(btns, text=ok_text, command=self._ok, default="active",
                      tooltip=tr(TIPS["dlg_ok"], ok=ok_text)
                      ).pack(side="right")

        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        self.geometry(f"+{parent.winfo_rootx() + 90}+{parent.winfo_rooty() + 90}")
        self.grab_set()
        entry.focus_set()

    def _ok(self) -> None:
        self.result = self.var.get()
        self.destroy()

    @classmethod
    def ask(cls, parent, title: str, prompt: str, show: str | None = None, ok_text: str = "OK") -> str | None:
        d = cls(parent, title, prompt, show=show, ok_text=ok_text)
        parent.wait_window(d)
        return d.result


class MessageDialog(tk.Toplevel):
    """Eigener Hinweis-/Rückfragedialog im blauen Farbschema (ersetzt messagebox)."""

    def __init__(self, parent, title: str, message: str, yesno: bool = False, default_yes: bool = True):
        super().__init__(parent)
        title, message = tr(title), tr(message)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.configure(background=BG)
        self.result = False

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)

        ttk.Label(body, text=message, wraplength=440, justify="left").pack(anchor="w", pady=(0, 14))

        btns = ttk.Frame(body)
        btns.pack(fill="x")
        if yesno:
            RoundedButton(btns, text="Nein", command=self._no,
                          tooltip=TIPS["no"]
                          ).pack(side="right", padx=(6, 0))
            RoundedButton(btns, text="Ja", command=self._yes, default="active",
                          tooltip=TIPS["yes"]
                          ).pack(side="right")
            self.bind("<Return>", lambda e: self._yes() if default_yes else self._no())
            self.bind("<Escape>", lambda e: self._no())
        else:
            RoundedButton(btns, text="OK", command=self._yes, default="active",
                          tooltip=TIPS["msg_ok"]
                          ).pack(side="right")
            self.bind("<Return>", lambda e: self._yes())
            self.bind("<Escape>", lambda e: self._yes())

        self.geometry(f"+{parent.winfo_rootx() + 90}+{parent.winfo_rooty() + 90}")
        self.grab_set()
        self.focus_set()

    def _yes(self) -> None:
        self.result = True
        self.destroy()

    def _no(self) -> None:
        self.result = False
        self.destroy()

    @classmethod
    def askyesno(cls, parent, title: str, message: str, default_yes: bool = True) -> bool:
        d = cls(parent, title, message, yesno=True, default_yes=default_yes)
        parent.wait_window(d)
        return bool(d.result)

    @classmethod
    def showinfo(cls, parent, title: str, message: str) -> None:
        d = cls(parent, title, message, yesno=False)
        parent.wait_window(d)


# ===================================================================================
# Protokoll-Widget
# ===================================================================================
class LogView(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.text = tk.Text(self, wrap="word", bg="#ffffff", fg="#102a43", insertbackground="#102a43",
                            selectbackground="#c7e1f7", selectforeground="#102a43",
                            highlightthickness=0,
                            relief="flat", font=("TkFixedFont", 10), padx=8, pady=6,
                            state="disabled", undo=False)
        sb = ttk.Scrollbar(self, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        self.text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.text.tag_configure("default", foreground="#102a43")
        for name, col in COLORS.items():
            self.text.tag_configure(name, foreground=col)
        self._bold = tkfont.nametofont("TkFixedFont").copy()      # Referenz halten!
        self._bold.configure(weight="bold")
        self.text.tag_configure("bold", font=self._bold)
        self.text.tag_configure("head", foreground="#c586c0", font=self._bold)
        self.ansi_state: set[str] = set()

    def snapshot_content(self) -> list:
        """Text samt Farben/Markierungen sichern (für den Neuaufbau der Oberfläche)."""
        return self.text.dump("1.0", "end-1c", text=True, tag=True)

    def restore_content(self, items: list) -> None:
        t = self.text
        t.configure(state="normal")
        active: set[str] = set()
        for kind, val, _pos in items:
            if kind == "tagon":
                active.add(val)
            elif kind == "tagoff":
                active.discard(val)
            elif kind == "text":
                t.insert("end", val, tuple(x for x in active if x != "sel"))
        t.configure(state="disabled")
        t.see("end")

    def write(self, chunk: str, extra_tags: tuple[str, ...] = ()) -> None:
        t = self.text
        at_end = t.yview()[1] >= 0.999
        t.configure(state="normal")
        for piece in re.split(r"(\r\n|\r|\n)", chunk):
            if piece in ("\n", "\r\n"):
                t.insert("end", "\n")
            elif piece == "\r":                     # Fortschrittsbalken: Zeile überschreiben
                t.delete("end-1c linestart", "end-1c")
            elif piece:
                for text, tags in parse_ansi(piece, self.ansi_state):
                    t.insert("end", text, tags + extra_tags)
        t.configure(state="disabled")
        if at_end:
            t.see("end")

    def clear(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        self.ansi_state.clear()

    def content(self) -> str:
        return self.text.get("1.0", "end-1c")


# ===================================================================================
# Hauptfenster
# ===================================================================================
class TablePage(tk.Frame):
    """Tabelle mit Meldezeile und Knopfleiste – Grundlage der Reiter „Drucker“ und „Aufträge“."""

    def __init__(self, parent, columns: list[tuple[str, str, int, str]], multi: bool = False,
                 on_select=None, rows: int = 10):
        super().__init__(parent, bg=BG, highlightthickness=0, bd=0)
        self.info_text = ""
        self.detail_state: tuple = ("", [], [], "")
        self.columns = [c[0] for c in columns]
        self.info_row = tk.Frame(self, bg=BG, highlightthickness=0, bd=0)
        self.info_row.pack(fill="x")
        self.info_box = tk.Frame(self.info_row, bg=BG, highlightthickness=0, bd=0)
        self.info_btns = tk.Frame(self.info_row, bg=BG, highlightthickness=0, bd=0)   # Knöpfe rechts, untereinander
        self.info_btns.pack(side="right", anchor="n", padx=(0, 8), pady=4)
        self.info_box.pack(side="left", fill="x", expand=True)
        self.info_head = tk.Label(self.info_box, text="", anchor="w", bg=BG, fg=MUTED,
                                  font=("TkDefaultFont", 11, "bold"), padx=10, pady=2)
        self.info = tk.Label(self.info_box, text="", anchor="w", justify="left", bg=BG, fg=MUTED,
                             font=("TkDefaultFont", 10), padx=10, pady=6, wraplength=680)
        self.info.pack(fill="x")
        body = tk.Frame(self, bg=BG, highlightthickness=0, bd=0)
        body.pack(fill="both", expand=True, padx=(8, 0))
        self.tree = ttk.Treeview(body, columns=self.columns, show="headings", height=rows,
                                 selectmode="extended" if multi else "browse")
        for i, (cid, head, width, anchor) in enumerate(columns):
            self.tree.heading(cid, text=tr(head), anchor="w" if anchor == "w" else "center")
            self.tree.column(cid, width=width, minwidth=36, anchor=anchor,
                             stretch=(i == len(columns) - 1))
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        for tag, color in (("ok", COLORS["green"]), ("warn", COLORS["yellow"]), ("err", COLORS["red"])):
            try:
                self.tree.tag_configure(tag, foreground=color)
            except tk.TclError:
                pass
        if on_select is not None:
            self.tree.bind("<<TreeviewSelect>>", lambda _e: on_select(self.selected()))
        # Detailbereich (nur beim Reiter „Drucker“ gefüllt): Füllstände und Hinweise
        self.detail = tk.Frame(self, bg=BG, highlightthickness=0, bd=0)
        self.detail.pack(fill="x", padx=10, pady=(8, 0))
        self.detail_title = tk.Label(self.detail, text="", anchor="w", bg=BG, fg=FG,
                                     font=("TkDefaultFont", 10, "bold"))
        self.detail_title.pack(fill="x")
        self.detail_body = tk.Frame(self.detail, bg=BG, highlightthickness=0, bd=0)
        self.detail_body.pack(fill="x")
        self.bar = tk.Frame(self, bg=BG, highlightthickness=0, bd=0)
        self.bar.pack(fill="x", padx=6, pady=(6, 2))

    def set_detail(self, title: str, reasons: list[tuple[str, str]],
                   markers: list[tuple[str, int, str, str, str]], message: str = "") -> None:
        """Details anzeigen. reasons: (info|warn|err, Text); markers: (Name, %, Farbe, Text, Zusatz)."""
        title, message = tr(title), tr(message)
        reasons = [(lv, tr(tx)) for lv, tx in reasons]
        self.detail_state = (title, list(reasons), list(markers), message)
        self.detail_title.configure(text=title)
        body = self.detail_body
        children = body.winfo_children()
        if isinstance(children, (list, tuple)):
            for c in children:
                c.destroy()
        palette = {"info": MUTED, "warn": COLORS["yellow"], "err": COLORS["red"]}
        for sev, text in reasons:
            tk.Label(body, text=("⚠ " if sev != "info" else "ℹ ") + text, anchor="w", justify="left",
                     bg=BG, fg=palette.get(sev, MUTED), font=("TkDefaultFont", 10)).pack(fill="x")
        for name, level, color, text, note in markers:
            row = tk.Frame(body, bg=BG, highlightthickness=0, bd=0)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=name, anchor="w", width=24, bg=BG, fg=FG,
                     font=("TkDefaultFont", 10)).pack(side="left")
            bar = tk.Canvas(row, width=240, height=14, bg=BG, highlightthickness=0, bd=0)
            bar.pack(side="left", padx=(0, 8))
            bar.create_rectangle(0, 0, 239, 13, outline=BORDER, fill=PANEL_ALT)
            if level >= 0:
                bar.create_rectangle(1, 1, max(1, int(238 * min(level, 100) / 100)), 13,
                                     fill=color or BLUE_ACTIVE, width=0)
            tk.Label(row, text=text + (f"   ({note})" if note else ""), anchor="w", bg=BG, fg=MUTED,
                     font=("TkDefaultFont", 10)).pack(side="left")
        if message:
            tk.Label(body, text=message, anchor="w", justify="left", wraplength=860, bg=BG, fg=MUTED,
                     font=("TkDefaultFont", 10)).pack(fill="x")

    def add_button(self, text: str, command, tooltip: str) -> "RoundedButton":
        b = RoundedButton(self.bar, text=text, command=command, tooltip=tooltip)
        b.pack(side="left", padx=(0, 6))
        return b

    def add_info_button(self, text: str, command, tooltip: str) -> "RoundedButton":
        b = RoundedButton(self.info_btns, text=text, command=command, tooltip=tooltip)
        b.pack(side="top", anchor="e", pady=(0, 4))
        return b

    @staticmethod
    def show_button(btn, visible: bool) -> None:
        """Knopf der Infozeile ein- oder ausblenden (bleibt links vom zuerst gepackten Knopf)."""
        btn._shown = visible
        if visible:
            btn.pack(side="top", anchor="e", pady=(0, 4))
        else:
            btn.pack_forget()

    def set_info(self, text: str, error: bool = False, level: str = "", head: str = "") -> None:
        """Meldezeile; mit head/level als „Ampel“: farbige Überschrift (ok|warn|err) über dem Text."""
        text, head = tr(text), tr(head)
        self.info_text = (head + "\n" if head else "") + text
        color = {"ok": COLORS["green"], "warn": COLORS["yellow"], "err": COLORS["red"]}.get(level, MUTED)
        if head:
            self.info_head.configure(text="● " + head, fg=color)
            self.info_head.pack(fill="x", before=self.info)
        else:
            self.info_head.pack_forget()
        self.info.configure(text=text, fg=COLORS["red"] if error else MUTED)

    def selected(self) -> list[str]:
        return list(self.tree.selection())

    def set_rows(self, rows: list[tuple[str, tuple, tuple]]) -> None:
        """Zeilen abgleichen statt neu aufbauen: Markierung und Scrollstand bleiben erhalten."""
        tree = self.tree
        wanted = {r[0] for r in rows}
        for iid in list(tree.get_children()):
            if iid not in wanted:
                tree.delete(iid)
        have = set(tree.get_children())
        for index, (iid, values, tags) in enumerate(rows):
            if iid in have:
                tree.item(iid, values=values, tags=tags)
                tree.move(iid, "", index)
            else:
                tree.insert("", index, iid=iid, values=values, tags=tags)


class App:
    def __init__(self, root: tk.Tk, ctx: Context):
        self.root, self.ctx = root, ctx
        self.bridge = Bridge()
        self.running = False
        self._ready = False                         # erst nach dem Aufbau Listen automatisch laden
        self._snap = manager.Snapshot()
        self._snap_busy = False
        self._det_busy = False
        self.btn_pause = None
        self.btn_levels = None
        self.btn_autostart = None
        self._fill: dict[str, str] = {}
        self._det_tried: set[str] = set()
        self._det_all_busy = False
        self._poll_n = 0
        self._details: dict[str, manager.Details] = {}
        self._det_name = ""
        self.thread: threading.Thread | None = None
        root.title(TITLE)
        # Bildschirmgerecht gross starten: so bleibt die linke Aktionsleiste
        # auf üblichen Displays möglichst vollständig sichtbar.
        try:
            screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()
            win_w = min(1400, max(860, screen_w - 80))
            win_h = min(940, max(620, screen_h - 80))
            x, y = max(0, (screen_w - win_w) // 2), max(0, (screen_h - win_h) // 2)
            root.geometry(f"{win_w}x{win_h}+{x}+{y}")
            root.minsize(min(860, screen_w), min(520, screen_h))
        except (AttributeError, TypeError, tk.TclError):
            root.geometry("1200x850")
            root.minsize(860, 520)
        # Eigenes Programmsymbol (PNG wird von Tk unter Linux unterstützt).
        try:
            icon_path = Path(__file__).with_name("druck-icon.png")
            self._app_icon = tk.PhotoImage(file=str(icon_path))
            root.iconphoto(True, self._app_icon)
        except (OSError, tk.TclError, AttributeError):
            self._app_icon = None
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._build()
        if os.environ.get("DRUCK_CUSTOM_TITLEBAR", "").strip().lower() in ("1", "true", "yes", "ja"):
            _enable_custom_titlebar(self, root)
        self._install_hooks()
        self._ready = True
        self.refresh_queues()                       # lädt auch die Reiter „Drucker“/„Aufträge“
        root.after(40, self._pump)
        root.after(300, self._startup)
        root.after(5000, self._poll)

    # ---- Aufbau --------------------------------------------------------------
    def _build(self) -> None:
        style = ttk.Style()
        # Das clam-Theme erlaubt eine konsistente, plattformübergreifende Farbgestaltung.
        if "clam" in style.theme_names():
            style.theme_use("clam")
            try:
                style.element_create(
                    "FlatTab.border", "from", "clam", "Notebook.tab", rename=True
                )
                style.layout(
                    "TNotebook.Tab",
                    [
                        (
                            "FlatTab.border",
                            {
                                "sticky": "nswe",
                                "children": [
                                    (
                                        "Notebook.padding",
                                        {
                                            "side": "top",
                                            "sticky": "nswe",
                                            "children": [
                                                (
                                                    "Notebook.focus",
                                                    {
                                                        "side": "top",
                                                        "sticky": "nswe",
                                                        "children": [
                                                            (
                                                                "Notebook.label",
                                                                {"side": "left", "sticky": ""},
                                                            )
                                                        ],
                                                    },
                                                )
                                            ],
                                        },
                                    )
                                ],
                            },
                        )
                    ],
                )
            except tk.TclError:
                pass
        self.root.configure(background=BG)
        style.configure(".", background=BG, foreground=FG, font=("TkDefaultFont", 10))
        style.configure("TFrame", background=BG)
        style.configure("TLabelframe", background=BG, bordercolor=BORDER)
        style.configure("TLabelframe.Label", background=BG, foreground=FG)
        style.configure("TLabel", background=BG, foreground=FG)
        style.configure("Hint.TLabel", background=BG, foreground=MUTED)
        # Ruhige, flache Schaltflächen mit grosszügigem Innenabstand. Das clam-Theme
        # zeichnet ttk-Buttons weiterhin systembedingt kantig; der flache Rand lässt
        # sie optisch leichter und weniger technisch wirken.
        style.configure("TButton", background=BLUE, foreground=FG, bordercolor=BLUE,
                        borderwidth=0, relief="flat", padding=(12, 8), focuscolor=BLUE_ACTIVE)
        style.map("TButton", background=[("active", BLUE_HOVER), ("pressed", BLUE_ACTIVE),
                                         ("disabled", PANEL_ALT)],
                  foreground=[("disabled", MUTED)])
        style.configure("Side.TButton", padding=(6, 5), anchor="w", background=PANEL,
                        borderwidth=0, relief="flat")
        style.map("Side.TButton", background=[("active", BLUE_HOVER), ("pressed", BLUE_ACTIVE)],
                  foreground=[("disabled", MUTED)])
        style.configure("TEntry", fieldbackground="#ffffff", foreground=FG,
                        bordercolor=BORDER, insertcolor=FG, padding=(7, 6))
        style.configure("TCombobox", fieldbackground="#ffffff", background=PANEL,
                        foreground=FG, bordercolor=BORDER, darkcolor=BORDER, lightcolor=BORDER,
                        arrowcolor=FG, padding=(7, 6))
        style.map("TCombobox", fieldbackground=[("readonly", "#ffffff")],
                  foreground=[("readonly", "focus", FG), ("readonly", FG)],     # sonst weiß auf weiß
                  selectbackground=[("readonly", "focus", "#ffffff"), ("readonly", BLUE_ACTIVE)],
                  selectforeground=[("readonly", "focus", FG), ("readonly", FG)])
        style.configure("TCheckbutton", background=BG, foreground=FG,
                        bordercolor=BORDER, darkcolor=BORDER, lightcolor=BORDER,
                        indicatorbackground="#ffffff", indicatorrelief="flat")
        style.map("TCheckbutton",
                  background=[("active", BG)],
                  bordercolor=[("focus", "#6da9d8"), ("active", "#6da9d8"), ("!disabled", BORDER)],
                  darkcolor=[("focus", "#6da9d8"), ("active", "#6da9d8"), ("!disabled", BORDER)],
                  lightcolor=[("focus", "#6da9d8"), ("active", "#6da9d8"), ("!disabled", BORDER)],
                  indicatorbackground=[("selected", BLUE_ACTIVE), ("active", BLUE_HOVER), ("!disabled", "#ffffff")])
        style.configure("TNotebook", background=BG, bordercolor=BORDER, darkcolor=BORDER, lightcolor=BG,
                        borderwidth=1, tabmargins=(0, 0, 0, 0))
        style.configure("TNotebook.Tab", background="#ffffff", foreground=FG, padding=(8, 5), width=12,
                        borderwidth=1, bordercolor=BORDER, darkcolor=BORDER, lightcolor="#ffffff",
                        focuscolor="#ffffff")
        style.map("TNotebook.Tab", background=[("selected", BLUE_ACTIVE), ("active", BLUE_HOVER)],
                  foreground=[("selected", FG)],
                  bordercolor=[("selected", BLUE_ACTIVE), ("!selected", BORDER)],
                  darkcolor=[("selected", BLUE_ACTIVE), ("!selected", BORDER)],
                  lightcolor=[("selected", BLUE_ACTIVE), ("!selected", "#ffffff")],
                  focuscolor=[("selected", BLUE_ACTIVE), ("!selected", "#ffffff")])
        style.configure("Horizontal.TProgressbar", troughcolor=PANEL, background="#6da9d8",
                        bordercolor=BORDER, lightcolor="#6da9d8", darkcolor="#6da9d8")
        # Scrollleisten explizit im hellen Blau-Farbschema halten (auch im aktiven Zustand).
        for orient in ("Vertical", "Horizontal"):
            sb_style = f"{orient}.TScrollbar"
            style.configure(sb_style, background="#b4d6f2", troughcolor="#edf5fc",
                            bordercolor="#c3d9ec", arrowcolor="#183653",
                            darkcolor="#98c5ea", lightcolor="#dceefa", relief="flat",
                            gripcount=0, width=14)
            style.map(sb_style, background=[("pressed", "#9fc9eb"),
                                             ("active", "#c7e1f7"), ("!disabled", "#b4d6f2")],
                      troughcolor=[("!disabled", "#edf5fc")],
                      arrowcolor=[("!disabled", "#183653")])

        # Tabellen (Reiter „Drucker“ und „Aufträge“) im hellblauen Farbschema.
        style.configure("Treeview", background=PANEL_ALT, fieldbackground=PANEL_ALT, foreground=FG,
                        bordercolor=BORDER, lightcolor=PANEL_ALT, darkcolor=PANEL_ALT,
                        rowheight=30, relief="flat", font=("TkDefaultFont", 10))
        style.configure("Treeview.Heading", background=BLUE, foreground=FG, relief="flat",
                        padding=(8, 6), font=("TkDefaultFont", 10, "bold"))
        style.map("Treeview", background=[("selected", BLUE_ACTIVE)], foreground=[("selected", FG)])
        style.map("Treeview.Heading", background=[("active", BLUE_HOVER)])

        top = ttk.Frame(self.root, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text=tr("Drucker-Queue:")).pack(side="left")
        self.queue_var = tk.StringVar()
        self.queue_box = ttk.Combobox(top, textvariable=self.queue_var, width=30)
        self.queue_box.pack(side="left", padx=(6, 4))
        RoundedButton(top, text="↻", width=3, command=self.refresh_queues,
                      tooltip=TIPS["refresh"]
                      ).pack(side="left")
        self.dry_var = tk.BooleanVar(value=self.ctx.dry_run)
        self.verdict = ttk.Label(top, text="")
        self.verdict.pack(side="right")
        RoundedButton(top, text="Über …", command=self.act_about,
                      tooltip=TIPS["about"]
                      ).pack(side="right", padx=(0, 12))
        RoundedButton(top, text="⚙ Einstellungen", command=self.act_settings,
                      tooltip=TIPS["settings"]
                      ).pack(side="right", padx=(0, 6))

        main = ttk.PanedWindow(self.root, orient="horizontal")
        main.pack(fill="both", expand=True, padx=10)
        side = ttk.Frame(main, padding=(0, 0, 3, 0), width=240)
        main.add(side, weight=0)
        self.buttons: list[ttk.Button] = []
        for group, items in self._actions():
            ttk.Label(side, text=tr(group), font=("TkDefaultFont", 10, "bold")).pack(anchor="w", pady=(10, 2))
            if group == "Prüfen":                       # Trockenlauf steht am Anfang des Menüs „Prüfen“
                dry_box = CheckBox(side, text="Trockenlauf (nichts ändern)", variable=self.dry_var)
                dry_box.pack(anchor="w", pady=(0, 4))
                Tooltip(dry_box, TIPS["dry"])
            for label, hint, fn in items:
                b = RoundedButton(side, text=label, style="Side.TButton", command=fn, tooltip=hint)
                b.pack(fill="x", padx=(0, 1), pady=(0, 2))
                self.buttons.append(b)

        right_wrap = ttk.Frame(main)
        main.add(right_wrap, weight=1)

        tab_bar = tk.Frame(right_wrap, bg=BG, highlightthickness=0, bd=0)
        tab_bar.pack(fill="x", anchor="w")

        self._tab_buttons: dict[str, tk.Button] = {}
        self._tab_pages: dict[str, tk.Frame] = {}

        page_frame = tk.Frame(right_wrap, bg=BORDER, padx=1, pady=1, highlightthickness=0, bd=0)
        page_frame.pack(fill="both", expand=True)

        self.log = LogView(page_frame)
        self.findings_view = LogView(page_frame)
        self._tab_pages["log"] = self.log
        self._tab_pages["findings"] = self.findings_view

        self.printer_page = TablePage(page_frame, [
            ("def", "★", 36, "center"), ("name", "Name", 130, "w"), ("status", "Status", 200, "w"),
            ("conn", "Anschluss", 100, "w"), ("fill", "Füllstand", 125, "w"), ("jobs", "Aufträge", 88, "center"),
            ("info", "Beschreibung / Standort", 216, "w")], on_select=self._printer_selected, rows=3)
        Tooltip(self.printer_page.detail, TIPS["detail"])
        self.job_page = TablePage(page_frame, [
            ("nr", "Nr.", 46, "center"), ("printer", "Drucker", 120, "w"),
            ("title", "Dokument", 210, "w"), ("user", "Benutzer", 80, "w"),
            ("size", "Größe", 70, "e"), ("when", "Eingereicht", 100, "w"),
            ("status", "Status", 210, "w")], multi=True)
        for label, fn, tip in (
                ("Hinzufügen …", self.act_printer_add, "pr_add"),
                ("Umbenennen …", self.act_printer_rename, "pr_rename"),
                ("Als Standard", self.act_printer_default, "pr_default"),
                ("Pausieren", self.act_printer_pause_toggle, "pr_pause"),
                ("Füllstand ausblenden", self.act_printer_levels_toggle, "pr_levels"),
                ("Testseite", self.act_printer_test, "pr_test"),
                ("Optionen …", self.act_printer_options, "pr_options"),
                ("Löschen …", self.act_printer_delete, "pr_delete")):
            btn = self.printer_page.add_button(label, fn, TIPS[tip])
            self.buttons.append(btn)
            if tip == "pr_pause":
                self.btn_pause = btn
            elif tip == "pr_levels":
                self.btn_levels = btn
        for label, fn, tip in (
                ("Auswahl abbrechen", self.act_job_cancel, "job_cancel"),
                ("Alle abbrechen …", self.act_job_cancel_all, "job_cancel_all"),
                ("Anhalten", self.act_job_hold, "job_hold"),
                ("Fortsetzen", self.act_job_resume, "job_resume")):
            self.buttons.append(self.job_page.add_button(label, fn, TIPS[tip]))
        self.buttons.append(self.printer_page.add_info_button(
            "CUPS neu starten", self.act_cups_restart, TIPS["cups_restart"]))
        self.btn_autostart = self.printer_page.add_info_button(
            "Beim Start aktivieren", self.act_autostart, TIPS["autostart"])
        self.buttons.append(self.btn_autostart)
        TablePage.show_button(self.btn_autostart, False)                 # nur sichtbar, wenn nötig
        self._tab_pages["printers"] = self.printer_page
        self._tab_pages["jobs"] = self.job_page

        tab_tips = {"log": TIPS["tab_log"], "findings": TIPS["tab_findings"],
                    "printers": TIPS["tab_printers"], "jobs": TIPS["tab_jobs"]}

        def make_tab_btn(key: str, text: str) -> tk.Button:
            btn = tk.Button(
                tab_bar,
                text=tr(text),
                font=("TkDefaultFont", 10),
                relief="flat",
                bd=0,
                highlightthickness=1,
                highlightbackground=BORDER,
                highlightcolor=BORDER,
                padx=14,
                pady=6,
                cursor="hand2",
                command=lambda k=key: self.select_tab(k),
            )
            btn.pack(side="left", padx=(0, 2))
            self._tab_buttons[key] = btn
            Tooltip(btn, tab_tips.get(key, ""))
            return btn

        make_tab_btn("printers", "Drucker")
        make_tab_btn("jobs", "Aufträge")
        make_tab_btn("log", "Protokoll")
        make_tab_btn("findings", "Befunde")
        self._active_tab = "printers"
        self.select_tab("printers")

        bottom = ttk.Frame(self.root, padding=(10, 8))
        bottom.pack(fill="x")
        self.status = ttk.Label(bottom, text=tr("Bereit."))
        self.status.pack(side="left")
        self.progress = ttk.Progressbar(bottom, mode="indeterminate", length=140)
        self.progress.pack(side="left", padx=12)
        self.cancel_btn = RoundedButton(bottom, text="Abbrechen", command=self.cancel, state="disabled",
                                        tooltip=TIPS["cancel"])
        self.cancel_btn.pack(side="right")
        RoundedButton(bottom, text="Hilfe-Bericht …", command=self.act_report,
                      tooltip=TIPS["report"]).pack(side="right", padx=(0, 6))
        RoundedButton(bottom, text="Protokoll speichern …", command=self.save_log,
                      tooltip=TIPS["save_log"]
                      ).pack(side="right", padx=6)
        RoundedButton(bottom, text="Leeren", command=self.log.clear,
                      tooltip=TIPS["clear"]
                      ).pack(side="right")

    def _actions(self):
        arch = distro.get_pm(self.ctx).family == distro.ARCH
        groups = self._all_actions()
        if not arch:                                  # Matrix-Test braucht Arch-Cache und Arch-Archiv
            groups = [(g, [it for it in items if it[2] != self.act_matrix]) for g, items in groups]
        return groups

    def _all_actions(self):
        return [
            ("Start", [
                ("Assistent: Was tun?", TIPS["assistant"], self.act_assistant),
            ]),
            ("Einrichten", [
                ("Drucker erkennen & einrichten", TIPS["detect"], self.act_detect),
                ("Queue neu aufbauen", TIPS["repair"], self.act_repair),
                ("Sicherungen …", TIPS["backup"], self.act_backups),
            ]),
            ("Prüfen", [
                ("Schnellcheck", TIPS["schnellcheck"], self.act_auto),
                ("Filtertest (ohne Papier)", TIPS["filtertest"], self.act_filtertest),
                ("Vollständige Diagnose", TIPS["diagnose"], self.act_diagnose),
                ("Matrix-Test", TIPS["matrix"], self.act_matrix),
            ]),
            ("Pakete", [
                ("Paket festhalten / freigeben", TIPS["hold"], self.act_hold),
                ("Downgrade (ältere Version)", TIPS["downgrade"], self.act_downgrade),
                ("Abhängigkeiten prüfen …", TIPS["deps"], self.act_deps),
            ]),
        ]

    # ---- Haken: Konsolen-Interaktion durch Dialoge ersetzen --------------------
    def _install_hooks(self) -> None:
        ui.enable_color(True)
        ui.hooks.ask = lambda p: self.bridge.call(self._d_ask, p)
        ui.hooks.confirm = lambda q, d: self.bridge.call(self._d_confirm, q, d)
        ui.hooks.choose = lambda p, o, s: self.bridge.call(self._d_choose, p, o, s)
        self.ctx.sh.password_provider = lambda retry: self.bridge.call(self._d_password, retry)
        self.ctx.sh.live_hook = self._live

    def _d_ask(self, prompt: str) -> str:
        p = prompt.strip()
        if re.search(r"\[(j/n|j/N|J/n)\]\s*:?$", p):
            text = re.sub(r"\s*\[(j/n|j/N|J/n)\]\s*:?$", "", p)
            return "j" if MessageDialog.askyesno(self.root, TITLE, text) else "n"
        if re.search(r"Enter dr", p):
            MessageDialog.showinfo(self.root, TITLE, re.sub(r"Enter dr.*$", "Dann OK klicken.", p))
            return ""
        return TextPromptDialog.ask(self.root, TITLE, p) or ""

    def _d_confirm(self, question: str, default: bool) -> bool:
        return MessageDialog.askyesno(self.root, TITLE, question, default_yes=default)

    def _d_choose(self, prompt: str, options: list[str], allow_skip: bool) -> int | None:
        return ChooseDialog.ask(self.root, TITLE, prompt, options)

    def _d_password(self, retry: bool) -> str | None:
        suse = distro.get_pm(self.ctx).family == distro.SUSE
        hint = "\n(Bei openSUSE ist das meist das Passwort des Administrators „root“.)" if suse else ""
        msg = ("Falsches Passwort – bitte erneut eingeben." if retry else
               "Administratorrechte nötig.\nBitte Ihr sudo-Passwort eingeben:" + hint)
        return TextPromptDialog.ask(self.root, TITLE, msg, show="*")

    def _live(self, cmd: list[str]) -> int:
        """pacman, apt, dnf, zypper & Co.: erst ausdrückliche Bestätigung, dann Ausführung im Pseudo-Terminal."""
        import shlex
        shown = shlex.join(cmd)
        if not self.bridge.call(self._d_confirm, tr("Dieser Befehl wird ausgeführt:\n\n{shown}\n\nFortfahren?", shown=shown), True):
            print(f" {ui.Y}[WARN]{ui.N} Abgebrochen: {shown}")
            return 1
        print(f" {ui.B}[INFO]{ui.N} $ {shown}")

        def on_prompt(kind: str, text: str) -> str | None:
            if kind == "password":
                return self.bridge.call(self._d_password, False)
            return "y" if self.bridge.call(self._d_confirm, text, True) else "n"

        return run_pty(cmd, Shell._env(), lambda t: sys.stdout.write(t), on_prompt)

    # ---- Pumpe: Thread-Ausgabe und -Aufrufe im GUI-Thread --------------------
    def _pump(self) -> None:
        try:
            chunk = self.bridge.drain_output()
            if chunk:
                self.log.write(chunk)
            self.bridge.pump()
        finally:                                    # Schleife darf nie abreißen
            self.root.after(40, self._pump)

    def _startup(self) -> None:
        """Startprüfung (avahi-Dienst) im Hintergrund; Rückfragen erscheinen als Dialog."""
        if self.ctx.startup:
            self.start("Startprüfung", startup.run, quiet=True)

    # ---- Zustand --------------------------------------------------------------
    def refresh_queues(self) -> None:
        def work():
            r = self.ctx.sh.run(["lpstat", "-p"], timeout=8)
            qs = re.findall(r"^printer (\S+)", r.out, re.M)
            d = self.ctx.sh.run(["lpstat", "-d"], timeout=8).out
            m = re.search(r"system default destination:\s*(\S+)", d)
            self.bridge.post(self._set_queues, qs, m[1] if m else "")
        threading.Thread(target=work, daemon=True).start()
        self.refresh_panels()

    def _set_queues(self, qs: list[str], default: str) -> None:
        self.queue_box.configure(values=["(Standarddrucker)"] + qs)
        if not self.queue_var.get():
            self.queue_var.set(default or "(Standarddrucker)")

    def refresh_panels(self) -> None:
        """Drucker und Aufträge im Hintergrund einlesen und in den Reitern anzeigen."""
        if self._snap_busy:
            return
        self._snap_busy = True

        def work():
            try:
                snap = manager.snapshot(self.ctx)
                if not snap.error:
                    snap.autostart = manager.autostart_state(self.ctx)
            except Exception as e:                  # darf die Oberfläche nie stören
                snap = manager.Snapshot(error=tr("Unerwarteter Fehler beim Einlesen: {e}", e=e),
                                        stamp=time.time())
            self.bridge.post(self._apply_snapshot, snap)
        threading.Thread(target=work, daemon=True).start()

    def _printer_selected(self, sel: list[str]) -> None:
        self._update_pause_button()
        self._update_levels_button()
        if sel:
            self.load_details(sel[0])

    def _selected_printer(self) -> "manager.Printer | None":
        sel = self.printer_page.selected()
        return next((p for p in self._snap.printers if sel and p.name == sel[0]), None)

    def _update_pause_button(self) -> None:
        """Beschriftung des Knopfes passend zum Zustand des markierten Druckers (Pausieren/Fortsetzen)."""
        if self.btn_pause is None:
            return
        p = self._selected_printer()
        self.btn_pause.set_text("Fortsetzen" if p is not None and p.state == "paused" else "Pausieren")

    def _update_levels_button(self) -> None:
        """Beschriftung passend zum markierten Drucker (Füllstand ausblenden/anzeigen)."""
        if self.btn_levels is None:
            return
        p = self._selected_printer()
        hidden = p is not None and manager.levels_hidden(self.ctx, p.name)
        self.btn_levels.set_text("Füllstand anzeigen" if hidden else "Füllstand ausblenden")

    def load_details(self, name: str) -> None:
        """Füllstände und Hinweise des Druckers im Hintergrund lesen (ein Aufruf zur Zeit)."""
        if self._det_busy or not name:
            return
        self._det_busy = True

        def work():
            try:
                d = manager.fetch_details(self.ctx, name)
            except Exception as e:
                d = manager.Details(error=tr("Unerwarteter Fehler: {e}", e=e))
            self.bridge.post(self._apply_details, name, d)
        threading.Thread(target=work, daemon=True).start()

    def _printer_rows(self, snap: "manager.Snapshot") -> list[tuple[str, tuple, tuple]]:
        rows = []
        for p in snap.printers:
            tag = "err" if p.state == "unknown" else "warn" if (p.state == "paused" or not p.accepting) else "ok"
            rows.append((p.name, ("★" if p.is_default else "", p.name, manager.printer_status_text(p),
                                  manager.connection_text(p.uri), self._fill.get(p.name, "…"), str(p.jobs),
                                  manager.printer_info_text(p)), (tag,)))
        return rows

    def load_all_details(self) -> None:
        """Füllstände aller Drucker nacheinander im Hintergrund lesen (für die Spalte „Füllstand“)."""
        names = [p.name for p in self._snap.printers]
        if self._det_all_busy or not names:
            return
        self._det_all_busy = True

        def work():
            res = {}
            for n in names:
                try:
                    res[n] = manager.fetch_details(self.ctx, n)
                except Exception as e:
                    res[n] = manager.Details(error=str(e))
            self.bridge.post(self._apply_all_details, res)
        threading.Thread(target=work, daemon=True).start()

    def _apply_all_details(self, res: dict) -> None:
        self._det_all_busy = False
        for name, d in res.items():
            self._det_tried.add(name)
            self._fill[name] = "–" if d.error else manager.fill_text(d)
            if not d.error:
                self._details[name] = d
        if not self._snap.error:
            self.printer_page.set_rows(self._printer_rows(self._snap))
        self._render_summary()

    def _render_summary(self) -> None:
        """Ampel oben im Reiter „Drucker“ aus Zustand und Details zusammensetzen."""
        snap = self._snap
        a = manager.assess(snap, self._details)
        stamp = time.strftime("%H:%M:%S", time.localtime(snap.stamp)) if snap.stamp else ""
        shown = a.items[:4]
        if a.level == "ok":
            body = shown[0] if shown else ""
        else:
            body = "\n".join("• " + t for t in shown)
            if len(a.items) > 4:
                body += tr("\n… und {n} weitere Hinweise", n=len(a.items) - 4)
        if snap.printers and not snap.error:
            body += ("\n" if body else "") + tr("Standarddrucker: {name} · aktualisiert {stamp}",
                                                     name=snap.default or tr("keiner festgelegt"), stamp=stamp)
        self.printer_page.set_info(body, level=a.level, head=a.headline)

    def _apply_details(self, name: str, d: "manager.Details") -> None:
        self._det_busy = False
        if not d.error:
            self._details[name] = d
            self._fill[name] = manager.fill_text(d)
            if not self._snap.error:
                self.printer_page.set_rows(self._printer_rows(self._snap))
            self._render_summary()
        sel = self.printer_page.selected()
        if sel and sel[0] != name:                  # Auswahl hat sich inzwischen geändert
            self.load_details(sel[0])
            return
        if not sel:
            self.printer_page.set_detail("", [], [])
            return
        markers = [(mk.name, mk.level, mk.color, manager.marker_text(mk), manager.marker_note(mk))
                   for mk in d.markers]
        msg = d.error
        if not msg and d.levels_hidden:
            msg = ("Tinten- und Papierstand sind für diesen Drucker ausgeblendet "
                   "(Knopf „Füllstand anzeigen“ schaltet sie wieder ein).")
        elif not msg and not d.markers:
            msg = ("Dieser Drucker meldet keine Füllstände an den Computer "
                   "(das hängt vom Gerät und vom Anschluss ab).")
        title = tr("Details: {name}", name=name) + (f" – {d.model}" if d.model else "")
        self.printer_page.set_detail(title, d.reasons, markers, msg)

    def _poll(self) -> None:
        """Alle paar Sekunden aktualisieren – nur wenn einer der beiden Reiter sichtbar ist."""
        try:
            if self._active_tab in ("printers", "jobs"):
                self.refresh_panels()
                self._poll_n += 1
                if self._poll_n % 6 == 0:                 # alle 30 s: Füllstände aller Drucker
                    self.load_all_details()
        finally:
            self.root.after(5000, self._poll)

    def _apply_snapshot(self, snap: "manager.Snapshot") -> None:
        self._snap_busy = False
        self._snap = snap
        stamp = time.strftime("%H:%M:%S", time.localtime(snap.stamp)) if snap.stamp else ""
        pp, jp = self.printer_page, self.job_page
        if snap.error:
            hint = "\nTipp: Der Dienst lässt sich meist mit „sudo systemctl start cups“ starten." \
                if "CUPS" in snap.error else ""
            pp.set_rows([])
            jp.set_rows([])
            pp.set_detail("", [], [])
            self._render_summary()
            jp.set_info(snap.error + hint, error=True)
            return
        names = {p.name for p in snap.printers}
        self._fill = {k: v for k, v in self._fill.items() if k in names}
        self._det_tried &= names
        pp.set_rows(self._printer_rows(snap))
        TablePage.show_button(self.btn_autostart, snap.autostart == "disabled")
        if any(p.name not in self._det_tried for p in snap.printers):
            self.load_all_details()
        if snap.printers:
            if not pp.selected():                   # nichts markiert: Standarddrucker vorwählen
                first = snap.default if snap.default in {p.name for p in snap.printers} else snap.printers[0].name
                pp.tree.selection_set(first)
            self.load_details(pp.selected()[0] if pp.selected() else "")
        else:
            pp.set_detail("", [], [])
        self._details = {k: v for k, v in self._details.items() if k in {p.name for p in snap.printers}}
        self._update_pause_button()
        self._update_levels_button()
        self._render_summary()
        jobs = []
        for j in snap.jobs:
            tag = "warn" if j.state in ("held", "stopped") or "pausiert" in manager.job_status_text(j, snap.printers) else "ok"
            jobs.append((j.ref, (str(j.number), j.printer, j.title or tr("(nicht sichtbar)"), j.user,
                                 manager.format_size(j.size), manager.format_when(j.when),
                                 manager.job_status_text(j, snap.printers)), (tag,)))
        jp.set_rows(jobs)
        if snap.jobs:
            jp.set_info(tr("{n} offene Aufträge · aktualisiert {stamp}", n=len(snap.jobs), stamp=stamp))
        else:
            jp.set_info(tr("Keine offenen Aufträge – die Warteschlange ist leer. · aktualisiert {stamp}", stamp=stamp))

    def sync_ctx(self) -> None:
        q = self.queue_var.get().strip()
        self.ctx.queue = None if q in ("", "(Standarddrucker)") else q
        self.ctx.dry_run = self.ctx.sh.dry_run = self.dry_var.get()

    def set_busy(self, busy: bool, text: str) -> None:
        self.running = busy
        for b in self.buttons:
            b.configure(state="disabled" if busy else "normal")
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        self.status.configure(text=text)
        (self.progress.start(12) if busy else self.progress.stop())

    # ---- Job-Steuerung ---------------------------------------------------------
    def start(self, title: str, job, quiet: bool = False, stay: bool = False) -> None:
        if self.running:
            return
        self.sync_ctx()
        self.set_busy(True, tr("Läuft: {title} …", title=tr(title)))
        if not quiet:
            self._verdict = None
            self.verdict.configure(text="")
            if not stay:
                self.select_tab("log")
            self.log.write(f"\n▶ {tr(title)}" + ("   " + tr("(Trockenlauf)") if self.ctx.dry_run else "") + "\n", ("head",))

        def work():
            real = sys.stdout
            sys.stdout = QueueWriter(self.bridge.out)
            result = None
            try:
                result = job(self.ctx)
            except KeyboardInterrupt:
                print("\nAbgebrochen.")
            except Exception:
                ui.err("Unerwarteter Fehler:")
                traceback.print_exc(file=sys.stdout)
            finally:
                sys.stdout = real
                self.bridge.post(self._finished, title, result, quiet, stay)

        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()

    def _finished(self, title: str, result, quiet: bool = False, stay: bool = False) -> None:
        chunk = self.bridge.drain_output(10_000)
        if chunk:
            self.log.write(chunk)
        if result is False and not quiet:            # Aktion der Reiter schlug fehl: Details zeigen
            self.set_busy(False, tr("Fehlgeschlagen: {title} – Details im Protokoll", title=tr(title)))
            self.select_tab("log")
        else:
            self.set_busy(False, tr("Bereit.") if quiet else tr("Fertig: {title}", title=tr(title)))
        if isinstance(result, Findings):
            self.show_findings(result)
        elif isinstance(result, FilterResult):
            txt, col = {"gut": ("Filterkette: in Ordnung", "#2e7d32"),
                        "schlecht": ("Filterkette: FEHLER", "#c62828"),
                        "unbekannt": ("Filterkette: unklar", "#8a6d00")}[result.verdict]
            self._verdict = (txt, col)
            self.verdict.configure(text=tr(txt), foreground=col)
        self.refresh_queues()

    def cancel(self) -> None:
        if not (self.running and self.thread and self.thread.is_alive()):
            return
        import ctypes
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(self.thread.ident),
                                                   ctypes.py_object(KeyboardInterrupt))
        self.status.configure(text=tr("Abbruch angefordert – wirkt nach dem laufenden Teilschritt …"))

    def select_tab(self, tab_key: str) -> None:
        if tab_key not in self._tab_pages:
            return
        self._active_tab = tab_key
        for key, page in self._tab_pages.items():
            if key == tab_key:
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()
        for key, btn in self._tab_buttons.items():
            is_sel = key == tab_key
            btn.configure(
                bg=BLUE_ACTIVE if is_sel else "#ffffff",
                activebackground=BLUE_ACTIVE if is_sel else BLUE_HOVER,
                fg=FG,
                activeforeground=FG,
            )
        if self._ready and tab_key in ("printers", "jobs"):
            self.refresh_panels()

    def show_findings(self, f: Findings) -> None:
        v = self.findings_view
        v.clear()
        def sect(title, items, tag):
            if items:
                v.write(f"\x1b[1m{title} ({len(items)})\x1b[0m\n")
                for x in items:
                    v.write(f"  \x1b[{tag}m●\x1b[0m {x}\n")
                v.write("\n")
        sect(tr("Fehler"), f.bad, 31)
        sect(tr("Warnungen"), f.warns, 33)
        v.write(f"\x1b[1m{tr('Empfehlungen (nach Priorität)')}\x1b[0m\n")
        for i, s in enumerate(diagnose.recommendations(f), 1):
            v.write(f"  {i}) {s}\n")
        if f.hints:
            v.write(f"\n\x1b[1m{tr('Weitere Hinweise')}\x1b[0m\n")
            for h in f.hints:
                v.write(f"  • {h}\n")
        self.select_tab("findings")

    def save_log(self) -> None:
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".txt",
                                            initialfile="druck-protokoll.txt",
                                            filetypes=[("Textdatei", "*.txt")])
        if path:
            Path(path).write_text(re.sub(r"\x1b\[[0-9;]*m", "", self.log.content()), encoding="utf-8")
            self.status.configure(text=tr("Protokoll gespeichert: {path}", path=path))

    def on_close(self) -> None:
        if self.running and not MessageDialog.askyesno(
                self.root, TITLE, "Es läuft noch ein Vorgang. Trotzdem beenden?"):
            return
        self.root.destroy()

    # ---- Aktionen --------------------------------------------------------------
    def _ask(self, title: str, fields: list[dict], intro: str = "", ok_text: str = "Start") -> dict | None:
        return ParamDialog.ask(self.root, title, fields, intro, ok_text)

    def act_auto(self) -> None:
        self.start("Schnellcheck", lambda ctx: auto.run(ctx))

    def act_filtertest(self) -> None:
        p = self._ask("Filtertest", [
            {"name": "swap", "kind": "check", "default": False,
             "label": "Bei Fehlern ältere Paketversionen aus dem Cache anbieten"}])
        if p is not None:
            self.start("Filtertest", lambda ctx: filtertest.run(ctx, swap=p["swap"]))

    def act_diagnose(self) -> None:
        p = self._ask("Diagnose", [
            {"name": "tests", "kind": "combo", "label": "Testdrucke (4 Blatt A4):",
             "values": ["Nein", "Nachfragen", "Ja"], "default": "Nein"},
            {"name": "debug", "kind": "check", "label": "CUPS-Debug-Log während der Testdrucke (braucht sudo)"}],
            "Die Diagnose ändert nichts am System. Der Bericht wird zusätzlich nach ~/druck-diagnose-*.txt geschrieben.")
        if p is not None:
            mode = {"Nein": "no", "Ja": "yes"}.get(p["tests"], "ask")
            self.start("Diagnose", lambda ctx: diagnose.run(ctx, tests=mode, debug=p["debug"]))

    def act_matrix(self) -> None:
        p = self._ask("Matrix-Test", [
            {"name": "lib", "label": "libcupsfilters-Paket (leer = aus dem Archiv laden):"}],
            "Entpackt ältere Pakete nur temporär und startet pdftopdf mit verschiedenen Kombinationen.")
        if p is not None:
            lib = Path(p["lib"]).expanduser() if p["lib"].strip() else None
            self.start("Matrix-Test", lambda ctx: matrix.run(ctx, lib))

    def act_detect(self) -> None:
        p = self._ask("Drucker erkennen", [
            {"name": "net", "kind": "check", "default": True,
             "label": "Auch Netzwerkdrucker suchen (avahi / mDNS)"},
            {"name": "only", "kind": "check", "label": "Nur auflisten, nichts einrichten"}])
        if p is not None:
            self.start("Drucker erkennen",
                       lambda ctx: detect.run(ctx, list_only=p["only"], network=p["net"]))

    def act_repair(self) -> None:
        p = self._ask("Queue neu aufbauen", [
            {"name": "mode", "kind": "combo", "label": "Modus:", "values": ["ippusb", "hplip"],
             "default": "ippusb"},
            {"name": "qname", "label": "Name der neuen Queue:", "default": "Envy7640"},
            {"name": "model", "label": "Modell (Regex, für HPLIP):", "default": repair.MODEL_RE},
            {"name": "test", "kind": "check", "default": True, "label": "Danach Testdrucke anbieten (3 Blatt)"}],
            "Legt zuerst eine Sicherung von /etc/cups an und löscht danach alte HP-Queues. "
            "Mit „Trockenlauf“ (links im Menü „Prüfen“) werden die Befehle nur angezeigt.")
        if p is not None:
            self.start("Queue neu aufbauen", lambda ctx: repair.run(
                ctx, p["mode"], p["qname"].strip() or "Envy7640", p["model"] or repair.MODEL_RE, p["test"]))

    # ---- Aktionen der Reiter „Drucker“ und „Aufträge“ ---------------------------
    def _pick(self, page: "TablePage", what: str) -> list[str]:
        sel = page.selected()
        if not sel:
            MessageDialog.showinfo(self.root, TITLE, tr("Bitte markieren Sie zuerst {what} in der Liste.", what=tr(what)))
        return sel

    def run_action(self, title: str, fn) -> None:
        """Kurze Verwaltungsaktion im Hintergrund; der aktuelle Reiter bleibt sichtbar."""
        self.start(title, fn, stay=True)

    def act_autostart(self) -> None:
        if MessageDialog.askyesno(self.root, TITLE, "Soll der Druckdienst CUPS künftig automatisch mit dem "
                                  "Computer starten?\n\nDafür wird Ihr Administrator-Passwort gebraucht."):
            self.run_action("Autostart aktivieren", lambda ctx: manager.enable_autostart(ctx))

    def act_about(self) -> None:
        """Version, Lizenz und Projektseite anzeigen."""
        MessageDialog.showinfo(
            self.root, TITLE,
            tr("{title} {version}\n\n"
               "Druckprobleme unter Linux (CUPS) finden und beheben.\n\n"
               "Lizenz: GPL-3.0-or-later\n"
               "Internet: https://github.com/wergosam/druck-werkzeug", title=TITLE, version=__version__))

    def act_report(self) -> None:
        """Bericht für Hilfe-Anfragen erstellen und als Textdatei speichern."""
        self.status.configure(text=tr("Erstelle Bericht …"))
        snap, details = self._snap, dict(self._details)

        def work():
            try:
                text = manager.build_report(self.ctx, snap, details)
            except Exception as e:
                text = ""
                self.bridge.post(MessageDialog.showinfo, self.root, TITLE, tr("Der Bericht konnte nicht erstellt werden: {e}", e=e))
            if text:
                self.bridge.post(self._save_report, text)
        threading.Thread(target=work, daemon=True).start()

    def _save_report(self, text: str) -> None:
        self.status.configure(text=tr("Bereit."))
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".txt",
                                            initialfile=f"druck-bericht-{time.strftime('%Y%m%d')}.txt",
                                            filetypes=[("Textdatei", "*.txt")])
        if not path:
            return
        try:
            Path(path).write_text(text, encoding="utf-8")
        except OSError as e:
            MessageDialog.showinfo(self.root, TITLE, tr("Speichern fehlgeschlagen: {e}", e=e))
            return
        self.status.configure(text=tr("Bericht gespeichert: {path}", path=path))
        MessageDialog.showinfo(self.root, TITLE, tr("Der Bericht wurde gespeichert:\n{path}\n\nBitte lesen Sie ihn "
                                  "vor dem Weitergeben kurz durch: Druckernamen und Geräteadressen stehen darin.", path=path))

    def act_cups_restart(self) -> None:
        if MessageDialog.askyesno(self.root, TITLE, "Den Druckdienst CUPS jetzt neu starten?\n\n"
                                  "Ein gerade laufender Druckauftrag kann dabei abbrechen. Wartende Aufträge "
                                  "bleiben normalerweise erhalten. Der Neustart dauert meist nur wenige Sekunden."):
            self.run_action("Druckdienst neu starten", lambda ctx: manager.restart_cups(ctx))

    def act_printer_add(self) -> None:
        names = {p.name for p in self._snap.printers}
        proposal, n = "Netzwerkdrucker", 1
        while proposal in names:
            n += 1
            proposal = f"Netzwerkdrucker-{n}"
        res = ParamDialog.ask(
            self.root, "Drucker hinzufügen",
            [{"name": "name", "label": "Name des Druckers", "kind": "entry", "default": proposal},
             {"name": "addr", "label": "IP-Adresse oder Netzwerkname", "kind": "entry", "default": ""},
             {"name": "default", "label": "Als Standarddrucker festlegen", "kind": "check", "default": False}],
            intro="Richtet einen Netzwerkdrucker über seine Adresse ein, z. B. 192.168.1.50 oder "
                  "drucker.local. Der Drucker muss eingeschaltet und im selben Netzwerk sein.",
            ok_text="Hinzufügen")
        if res is None:
            return
        name, addr = res["name"].strip(), res["addr"].strip()
        if not name or not addr:
            MessageDialog.showinfo(self.root, TITLE, "Bitte geben Sie einen Namen und eine Adresse ein.")
            return
        self.run_action("Drucker hinzufügen", lambda ctx: manager.add_network_printer(
            ctx, name, addr, make_default=bool(res.get("default"))))

    def act_printer_default(self) -> None:
        if sel := self._pick(self.printer_page, "einen Drucker"):
            self.run_action("Standarddrucker festlegen", lambda ctx, n=sel[0]: manager.set_default(ctx, n))

    def act_printer_levels_toggle(self) -> None:
        """Tinten-/Papierstand für den markierten Drucker aus- oder einblenden."""
        if not (sel := self._pick(self.printer_page, "einen Drucker")):
            return
        name = sel[0]
        manager.toggle_levels_hidden(self.ctx, name)
        self._details.pop(name, None)
        self._fill.pop(name, None)
        self._update_levels_button()
        self.load_all_details()
        self.load_details(name)

    def act_printer_pause_toggle(self) -> None:
        """Ein Knopf für beides: pausierten Drucker fortsetzen, sonst pausieren."""
        p = self._selected_printer()
        if p is not None and p.state == "paused":
            self.act_printer_resume()
        else:
            self.act_printer_pause()

    def act_printer_rename(self) -> None:
        if not (sel := self._pick(self.printer_page, "einen Drucker")):
            return
        old = sel[0]
        res = ParamDialog.ask(
            self.root, tr("Drucker umbenennen – {old}", old=old),
            [{"name": "name", "label": "Neuer Name", "kind": "entry", "default": old}],
            intro="Erlaubt sind Buchstaben, Ziffern, „-“ und „_“ (keine Leerzeichen). Wartende Aufträge und "
                  "die Rolle als Standarddrucker werden übernommen.", ok_text="Umbenennen")
        if res is None:
            return
        new = res["name"].strip()
        if not new or new == old:
            MessageDialog.showinfo(self.root, TITLE, "Bitte geben Sie einen neuen, anderen Namen ein.")
            return
        if MessageDialog.askyesno(self.root, TITLE, tr("„{old}“ in „{new}“ umbenennen?\n\n"
                                     "Dazu wird ein neuer Drucker angelegt und der alte entfernt. Programme, die sich den "
                                     "alten Namen gemerkt haben, müssen den Drucker danach neu auswählen.", old=old, new=new)):
            self.run_action("Drucker umbenennen", lambda ctx: manager.rename_printer(ctx, old, new))

    def act_printer_pause(self) -> None:
        if sel := self._pick(self.printer_page, "einen Drucker"):
            self.run_action("Drucker pausieren", lambda ctx, n=sel[0]: manager.set_enabled(ctx, n, False))

    def act_printer_resume(self) -> None:
        if sel := self._pick(self.printer_page, "einen Drucker"):
            self.run_action("Drucker fortsetzen", lambda ctx, n=sel[0]: manager.set_enabled(ctx, n, True))

    def act_printer_test(self) -> None:
        if not (sel := self._pick(self.printer_page, "einen Drucker")):
            return
        n = sel[0]
        if MessageDialog.askyesno(self.root, TITLE, tr("Eine Testseite an „{n}“ senden?\n\n"
                                     "Es wird ein Blatt Papier verbraucht.", n=n)):
            self.run_action("Testseite drucken", lambda ctx: manager.print_testpage(ctx, n))

    def act_printer_options(self) -> None:
        if not (sel := self._pick(self.printer_page, "einen Drucker")):
            return
        name = sel[0]
        self.status.configure(text=tr("Lese Voreinstellungen von „{name}“ …", name=name))

        def work():
            try:
                opts = manager.get_options(self.ctx, name)
            except Exception:
                opts = []
            self.bridge.post(self._show_options, name, opts)
        threading.Thread(target=work, daemon=True).start()

    def _show_options(self, name: str, opts: list["manager.Option"]) -> None:
        self.status.configure(text=tr("Bereit."))
        if not opts:
            MessageDialog.showinfo(self.root, TITLE, tr("Für „{name}“ konnten keine einstellbaren Optionen "
                                      "gelesen werden.\n\nMöglicherweise ist der Druckdienst nicht erreichbar, "
                                      "oder der Drucker meldet keine Optionen (z. B. reine Rohdaten-Queue).", name=name))
            return
        fields = []
        for o in opts:
            cur = next((lbl for val, lbl in o.choices if val == o.current), o.choices[0][1])
            fields.append({"name": o.key, "label": o.label, "kind": "combo",
                           "default": cur, "values": [lbl for _, lbl in o.choices]})
        fields.append({"name": "_all", "label": "Für alle Benutzer speichern (Administrator-Passwort nötig)",
                       "kind": "check", "default": False})
        res = ParamDialog.ask(self.root, tr("Voreinstellungen – {name}", name=name), fields,
                              intro="Wählen Sie die gewünschten Standardwerte. Nur geänderte Einstellungen "
                                    "werden gespeichert.", ok_text="Übernehmen")
        if res is None:
            return
        changes = {}
        for o in opts:
            chosen = res.get(o.key)
            val = next((v for v, lbl in o.choices if lbl == chosen), None)
            if val is not None and val != o.current:
                changes[o.key] = val
        if not changes:
            MessageDialog.showinfo(self.root, TITLE, "Es wurde nichts geändert.")
            return
        allu = bool(res.get("_all"))
        self.run_action("Voreinstellungen speichern",
                        lambda ctx: manager.set_options(ctx, name, changes, system_wide=allu))

    def act_printer_delete(self) -> None:
        if not (sel := self._pick(self.printer_page, "einen Drucker")):
            return
        n = sel[0]
        if MessageDialog.askyesno(self.root, TITLE,
                                  tr("Drucker „{n}“ wirklich löschen?\n\nWartende Aufträge dieses Druckers "
                                     "gehen verloren. Das Gerät selbst bleibt unverändert; Sie können es "
                                     "später wieder einrichten.", n=n), default_yes=False):
            self.run_action("Drucker löschen", lambda ctx: manager.delete_printer(ctx, n))

    def act_job_cancel(self) -> None:
        if not (sel := self._pick(self.job_page, "mindestens einen Auftrag")):
            return
        if len(sel) > 1 and not MessageDialog.askyesno(
                self.root, TITLE, tr("{n} Aufträge abbrechen? Sie werden nicht gedruckt.", n=len(sel)), default_yes=False):
            return
        self.run_action("Aufträge abbrechen", lambda ctx: all([manager.cancel_job(ctx, r) for r in sel]))

    def act_job_cancel_all(self) -> None:
        jobs = self._snap.jobs
        if not jobs:
            MessageDialog.showinfo(self.root, TITLE, "Es gibt keine offenen Aufträge.")
            return
        printers = sorted({j.printer for j in jobs})
        if MessageDialog.askyesno(self.root, TITLE,
                                  tr("Wirklich ALLE {n} offenen Aufträge abbrechen "
                                     "(Drucker: {printers})?\n\nSie werden nicht gedruckt.",
                                     n=len(jobs), printers=", ".join(printers)),
                                  default_yes=False):
            self.run_action("Alle Aufträge abbrechen", lambda ctx: manager.cancel_all(ctx, printers))

    def act_job_hold(self) -> None:
        if sel := self._pick(self.job_page, "mindestens einen Auftrag"):
            self.run_action("Aufträge anhalten", lambda ctx: all([manager.hold_job(ctx, r, True) for r in sel]))

    def act_job_resume(self) -> None:
        if sel := self._pick(self.job_page, "mindestens einen Auftrag"):
            self.run_action("Aufträge fortsetzen", lambda ctx: all([manager.hold_job(ctx, r, False) for r in sel]))

    def apply_language_live(self) -> None:
        """Baut das Fenster in der gerade eingestellten Sprache neu auf, ohne das Programm neu zu starten.

        Erhalten bleiben: Protokoll und Befunde (bisheriger Text bleibt in der Sprache, in der er entstand),
        aktiver Reiter, gewählte Queue, Trockenlauf und das Ampel-Urteil der Filterkette."""
        saved = {
            "queue": self.queue_var.get(), "dry": self.dry_var.get(), "tab": self._active_tab,
            "log": self.log.snapshot_content(), "findings": self.findings_view.snapshot_content(),
            "verdict": getattr(self, "_verdict", None),
        }
        for child in list(self.root.winfo_children()):
            try:
                child.destroy()
            except tk.TclError:
                pass
        self.btn_pause = self.btn_levels = self.btn_autostart = None
        self._verdict = None
        self._build()
        self.log.restore_content(saved["log"])
        self.findings_view.restore_content(saved["findings"])
        self.queue_var.set(saved["queue"])
        self.dry_var.set(saved["dry"])
        if saved["verdict"]:
            self._verdict = saved["verdict"]
            self.verdict.configure(text=tr(saved["verdict"][0]), foreground=saved["verdict"][1])
        self._apply_snapshot(self._snap)
        self.select_tab(saved["tab"])
        self.refresh_queues()

    def act_settings(self) -> None:
        if self.running:
            return
        cur = settings.current(self.ctx)
        old_lang = i18n.current()
        p = self._ask("Einstellungen", [
            {"name": "lang", "kind": "combo", "label": "Sprache:",
             "values": list(i18n.LANGUAGES.values()), "default": i18n.LANGUAGES[old_lang]},
            {"name": "session", "kind": "check", "default": cur.avahi_session,
             "label": "avahi beim Start des Tools für die Sitzung starten"},
            {"name": "perm", "kind": "check", "default": cur.avahi_permanent,
             "label": "avahi dauerhaft aktivieren (beim Systemstart)"},
            {"name": "stop", "kind": "check", "default": cur.avahi_stop_on_exit,
             "label": "avahi beim Beenden stoppen, wenn dieses Programm es gestartet hat"}],
            "avahi wird für die Netzwerksuche nach Druckern gebraucht. „Für die Sitzung“ startet den Dienst nur "
            "bis zum Beenden bzw. Neustart; „dauerhaft“ aktiviert ihn zusätzlich beim Systemstart (braucht sudo) "
            "und verhindert das Stoppen beim Beenden."
            + ("" if cur.avahi_available else "\n\nHinweis: avahi ist nicht installiert oder maskiert."),
            ok_text="Übernehmen")
        if p is not None:
            new_lang = next((c for c, n in i18n.LANGUAGES.items() if n == p.get("lang")), old_lang)
            if new_lang != old_lang:
                settings.set_value(self.ctx, "language", new_lang)
                i18n.set_language(new_lang)             # Hinweis erscheint schon in der neuen Sprache
                try:
                    self.apply_language_live()
                except Exception:                       # Notlösung: Neustart nötig
                    MessageDialog.showinfo(self.root, TITLE, "Die neue Sprache gilt vollständig nach dem nächsten Start des Programms.")
            self.start("Einstellungen", lambda ctx: settings.apply(ctx, p["session"], p["perm"], p["stop"]))

    def _assistant_choices(self) -> list[tuple[str, object]]:
        """(Text in Alltagssprache, Aktion) – Reihenfolge = Anzeige im Assistenten."""
        return [
            ("Ich habe einen neuen Drucker und möchte ihn einrichten (Drucker automatisch suchen)", self.act_detect),
            ("Mein Netzwerkdrucker wird nicht gefunden – ich kenne seine Adresse (IP-Adresse oder Name)",
             self.act_printer_add),
            ("Mein Drucker druckt nicht oder falsch – bitte prüfen, woran es liegt", self.act_auto),
            ("Mein Drucker ist eingerichtet, druckt aber trotzdem nicht richtig – Drucker neu aufbauen",
             self.act_repair),
            ("Ein Druckauftrag hängt oder ich möchte Aufträge abbrechen",
             lambda: self.select_tab("jobs")),
            ("Ich möchte einen Drucker umbenennen, pausieren, löschen oder einstellen",
             lambda: self.select_tab("printers")),
            ("Ich möchte meine Druckeinstellungen sichern oder eine Sicherung zurückspielen", self.act_backups),
        ]

    def act_deps(self) -> None:
        self.start("Abhängigkeiten prüfen", lambda ctx: deps.manual_check(ctx))

    def act_assistant(self) -> None:
        choices = self._assistant_choices()
        idx = ChooseDialog.ask(self.root, TITLE, "Was möchten Sie tun? Wählen Sie die Beschreibung, die am "
                               "besten passt – das Programm führt Sie dann Schritt für Schritt weiter.",
                               [text for text, _ in choices])
        if idx is not None:
            choices[idx][1]()

    def act_backups(self) -> None:
        found = backup.list_backups(self.ctx)
        options = ["➕  Jetzt eine neue Sicherung anlegen"] + [backup.label(b) for b in found]
        prompt = tr("Sicherungen Ihrer Druckeinstellungen liegen in Ihrem Home-Ordner "
                    "({n} gefunden). Wählen Sie eine neue Sicherung oder eine zum Zurückspielen:", n=len(found))
        idx = ChooseDialog.ask(self.root, TITLE, prompt, options)
        if idx is None:
            return
        if idx == 0:
            self.start("Sicherung anlegen", lambda ctx: backup.create(ctx))
            return
        chosen = found[idx - 1]
        if not chosen.has_tar:
            MessageDialog.showinfo(self.root, TITLE, "Diese Sicherung ist unvollständig (es fehlen die "
                                   "Druckeinstellungen) und kann nicht zurückgespielt werden.")
            return
        if MessageDialog.askyesno(
                self.root, TITLE,
                tr("Sicherung vom {when} jetzt zurückspielen?\n\n"
                   "Zuerst wird der aktuelle Zustand gesichert, dann wird der Druckdienst kurz angehalten, "
                   "die Einstellungen werden zurückgespielt und der Dienst wird wieder gestartet. "
                   "Ein gerade laufender Druckauftrag kann dabei abbrechen.", when=chosen.when), default_yes=False):
            self.start("Sicherung zurückspielen", lambda ctx: backup.restore(ctx, chosen.path))

    def act_hold(self) -> None:
        p = self._ask("Paket festhalten / freigeben", [
            {"name": "pkg", "label": "Paketname:", "default": "libcupsfilters"}])
        if p is not None:
            self.start("Paket festhalten", lambda ctx: hold.run(ctx, p["pkg"].strip() or "libcupsfilters"))

    def act_downgrade(self) -> None:
        p = self._ask("Downgrade", [
            {"name": "pkg", "label": "Paketname:", "default": "libcupsfilters"}],
            "Lädt die Versionsliste aus dem Arch Linux Archive (Internet nötig)." if distro.get_pm(self.ctx).family == distro.ARCH
            else "Zeigt die Versionen, die Ihre Paketquellen noch anbieten (viele Distributionen bewahren nur die aktuelle auf).")
        if p is not None:
            self.start("Downgrade", lambda ctx: downgrade.run(ctx, p["pkg"].strip() or "libcupsfilters"))




def _enable_custom_titlebar(app: "App", root: tk.Tk) -> None:
    """Ersetzt die System-Titelleiste durch eine Leiste im hellblauen Theme."""
    try:
        root.overrideredirect(True)
    except tk.TclError:
        return

    bar = tk.Frame(
        root,
        bg=BLUE,
        highlightbackground=BORDER,
        highlightthickness=1,
        bd=0,
        height=34,
    )
    bar.pack(side="top", fill="x", before=root.winfo_children()[0] if root.winfo_children() else None)
    bar.pack_propagate(False)

    if getattr(app, "_app_icon", None) is not None:
        icon_lbl = tk.Label(bar, image=app._app_icon, bg=BLUE, bd=0, highlightthickness=0)
        icon_lbl.pack(side="left", padx=(8, 6))

    title_lbl = tk.Label(
        bar,
        text=TITLE,
        bg=BLUE,
        fg=FG,
        font=("TkDefaultFont", 10, "bold"),
        anchor="w",
    )
    title_lbl.pack(side="left", fill="x", expand=True)

    drag = {"x": 0, "y": 0, "maxed": False, "prev_geo": None}

    def start_move(event):
        drag["x"] = event.x_root - root.winfo_x()
        drag["y"] = event.y_root - root.winfo_y()

    def do_move(event):
        if not drag["maxed"]:
            root.geometry(f"+{event.x_root - drag['x']}+{event.y_root - drag['y']}")

    def toggle_max(_event=None):
        if not drag["maxed"]:
            drag["prev_geo"] = root.geometry()
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            root.geometry(f"{sw}x{sh - 36}+0+0")
            drag["maxed"] = True
        else:
            if drag["prev_geo"]:
                root.geometry(drag["prev_geo"])
            drag["maxed"] = False

    def minimize_win():
        root.overrideredirect(False)
        root.iconify()
        root.after(200, lambda: root.overrideredirect(True))

    for w in (bar, title_lbl):
        w.bind("<ButtonPress-1>", start_move)
        w.bind("<B1-Motion>", do_move)
        w.bind("<Double-Button-1>", toggle_max)

    def make_cap_btn(symbol: str, cmd, is_close: bool = False):
        hover_bg = "#e5989b" if is_close else BLUE_HOVER
        btn = tk.Label(
            bar,
            text=symbol,
            bg=BLUE,
            fg=FG,
            font=("TkDefaultFont", 10, "bold"),
            width=4,
            cursor="hand2",
        )
        btn.pack(side="right", fill="y")
        btn.bind("<Enter>", lambda _e: btn.configure(bg=hover_bg))
        btn.bind("<Leave>", lambda _e: btn.configure(bg=BLUE))
        btn.bind("<ButtonPress-1>", lambda _e: btn.configure(bg=BLUE_ACTIVE))
        btn.bind("<ButtonRelease-1>", lambda e: (btn.configure(bg=hover_bg), cmd()))
        return btn

    make_cap_btn("✕", app.on_close, is_close=True)
    make_cap_btn("□", toggle_max)
    make_cap_btn("—", minimize_win)

# ===================================================================================
def run(ctx: Context) -> int:
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        print(tr("Keine grafische Sitzung gefunden (DISPLAY/WAYLAND_DISPLAY nicht gesetzt)."))
        return 1
    try:
        root = tk.Tk()
    except tk.TclError as e:
        print(tr("Fenster konnte nicht geöffnet werden: {e}", e=e))
        return 1
    App(root, ctx)
    root.mainloop()
    return 0

# ============================================================
# GALAXIA (VITTASCIENCE) - PILOTAGE DE 30 LED WS2812B
# Portage du programme ESP32 (main_esp32.py + pages HTML)
#
# Fichiers sur la carte :
#   main.py, vitta_server.py, classe.py
#   student.html (/), teacher.html (/prof), wifi.html (/wifi)
#
# Wi-Fi : fichier wifi.json, sinon point d'acces
# "GALAXIA-Config" (reseau ouvert) avec page de configuration /wifi.
# API JSON : /api/claim, /api/state, /api/set, /api/leave,
# /api/eleve/<action>, /api/teacher (code professeur 2468).
# ============================================================

from thingz import *
import sys
import machine
import network
import utime
import ujson
import os
import gc
from vitta_server import SERVER
from classe import *

DEBUG = False

reseau_wifi_vu = None

motif_redemarrage = ""
try:
    os.stat("redemarrage_oom.txt")
    motif_redemarrage = "RAM saturee"
    os.remove("redemarrage_oom.txt")
except OSError:
    pass
try:
    if not motif_redemarrage:
        motif = machine.reset_reason()
        if motif == machine.WDT_RESET:
            motif_redemarrage = "Gel (watchdog)"
        elif hasattr(machine, "BROWNOUT_RESET") and motif == machine.BROWNOUT_RESET:
            motif_redemarrage = "Chute tension (alim)"
except Exception:
    pass


def log(*args):
    if DEBUG:
        print(*args)

try:
    import esp
    esp.osdebug(None)
except Exception:
    pass

gc.collect()

SSID_AP = "GALAXIA-Config"
PASSWORD_AP = "12345678"
PORT = 80
FICHIER_WIFI = "wifi.json"
FICHIER_HTML_ELEVE = "student.html"
FICHIER_HTML_PROF = "teacher.html"
FICHIER_HTML_WIFI = "wifi.html"
DELAI_CONNEXION_WIFI = 15

wifi_config = None
ap = None
sta = None
adresse_ip = "192.168.4.1"
mode_reseau = "AP"

demarrage = utime.ticks_ms()


def compter_demarrage():
    try:
        with open("compteur_boot.txt", "r") as fichier:
            n = int(fichier.read() or "0") + 1
    except Exception:
        n = 1
    try:
        with open("compteur_boot.txt", "w") as fichier:
            fichier.write(str(n))
    except Exception:
        pass
    return n


nombre_demarrages = compter_demarrage()

server = SERVER()


def charger_configuration_wifi():
    global wifi_config
    wifi_config = None
    try:
        with open(FICHIER_WIFI, "r") as fichier:
            donnees = ujson.load(fichier)
            ssid = donnees.get("ssid", "")
            password = donnees.get("password", "")
            if ssid:
                wifi_config = {"ssid": ssid, "password": password}
    except Exception:
        pass


def enregistrer_configuration_wifi(ssid, password):
    try:
        with open(FICHIER_WIFI, "w") as fichier:
            ujson.dump({"ssid": ssid, "password": password}, fichier)
        return True
    except Exception as e:
        log("Enregistrement Wi-Fi impossible :", e)
        return False


def connecter_wifi(ssid=None, password=None):
    global sta, adresse_ip, mode_reseau
    if ssid is None:
        if wifi_config is None:
            return False
        ssid = wifi_config["ssid"]
        password = wifi_config["password"]
    log("Connexion au Wi-Fi :", ssid)
    try:
        if ap is not None:
            ap.active(False)
    except Exception:
        pass
    try:
        sta = network.WLAN(network.STA_IF)
        sta.active(True)
        global reseau_wifi_vu
        try:
            for reseau in sta.scan():
                nom = reseau[0]
                if isinstance(nom, bytes):
                    nom = nom.decode()
                if nom == ssid:
                    reseau_wifi_vu = "canal " + str(reseau[2])
                    break
        except Exception:
            reseau_wifi_vu = None
        if sta.isconnected():
            try:
                sta.disconnect()
                utime.sleep_ms(500)
            except Exception:
                pass
        sta.connect(ssid, password)
        debut = utime.ticks_ms()
        while not sta.isconnected():
            if utime.ticks_diff(utime.ticks_ms(), debut) > DELAI_CONNEXION_WIFI * 1000:
                break
            utime.sleep_ms(300)
        if sta.isconnected():
            adresse_ip = sta.ifconfig()[0]
            mode_reseau = "STA"
            log("WiFi connecte. Adresse IP :", adresse_ip)
            return True
        log("Connexion Wi-Fi impossible.")
        try:
            sta.active(False)
        except Exception:
            pass
    except Exception as e:
        log("Erreur Wi-Fi :", e)
    return False


def demarrer_point_acces():
    global ap, adresse_ip, mode_reseau
    log("Activation du point d'acces de configuration.")
    try:
        if sta is not None:
            sta.active(False)
    except Exception:
        pass
    try:
        ap = network.WLAN(network.AP_IF)
        ap.active(True)
        utime.sleep_ms(200)
        configure = False
        securite = getattr(network, "AUTH_WPA2_PSK", 3)
        for reglages in (
            {"essid": SSID_AP, "password": PASSWORD_AP, "authmode": securite},
            {"essid": SSID_AP, "password": PASSWORD_AP, "security": securite},
            {"essid": SSID_AP, "password": PASSWORD_AP},
            {"essid": SSID_AP},
        ):
            try:
                ap.config(**reglages)
                configure = True
                break
            except Exception:
                pass
        utime.sleep_ms(1000)
        try:
            adresse_ip = ap.ifconfig()[0]
        except Exception:
            adresse_ip = "192.168.4.1"
    except Exception as e:
        log("Erreur point d'acces :", e)
        adresse_ip = "192.168.4.1"
    mode_reseau = "AP"
    log("POINT D'ACCES ACTIF :", SSID_AP, "a", adresse_ip)


def initialiser_reseau():
    charger_configuration_wifi()
    if wifi_config is not None:
        if connecter_wifi():
            return
        log("Connexion impossible, retour au mode configuration.")
    demarrer_point_acces()


prochaine_reconnexion = 0


def surveiller_wifi():
    global prochaine_reconnexion
    if mode_reseau != "STA":
        return
    try:
        if sta is not None and sta.isconnected():
            return
    except Exception:
        pass
    if utime.ticks_diff(utime.ticks_ms(), prochaine_reconnexion) < 10000:
        return
    prochaine_reconnexion = utime.ticks_ms()
    log("Wi-Fi deconnecte, reconnexion...")
    if connecter_wifi():
        server.start(sta=sta, ip="0.0.0.0", port=PORT)
    else:
        utime.sleep_ms(1000)


def afficher_erreur(e):
    if DEBUG:
        try:
            sys.print_exception(e)
        except Exception:
            log("Erreur :", e)


def redemarrer():
    utime.sleep_ms(500)
    try:
        machine.reset()
    except Exception:
        pass


dernier_titre = None
dernieres_lignes = None


def reinitialiser_affichage():
    global dernier_titre, dernieres_lignes
    dernier_titre = None
    dernieres_lignes = None


def afficher_ecran(titre, lignes):
    global dernier_titre, dernieres_lignes
    if titre == dernier_titre and lignes == dernieres_lignes:
        return
    dernier_titre = titre
    dernieres_lignes = lignes[:]
    display.raw.show()
    display.raw.print(0, 0, titre)
    for i, ligne in enumerate(lignes):
        display.raw.print(0, 25 + i * 18, ligne)


def afficher_etat():
    if mode_reseau == "STA":
        lignes = ["Eleve / - Prof /prof", "IP : " + adresse_ip]
        if motif_redemarrage:
            lignes.append(motif_redemarrage)
        afficher_ecran("GALAXIA", lignes)
    else:
        if reseau_wifi_vu is None:
            lignes = ["NON VU : " + str(wifi_config and wifi_config["ssid"])]
        else:
            lignes = ["Vu : " + wifi_config["ssid"] + " " + reseau_wifi_vu]
        lignes.append(adresse_ip)
        try:
            essid_reel = ap.config("essid")
        except Exception:
            essid_reel = None
        lignes.append("AP : " + str(essid_reel or SSID_AP))
        if wifi_config is None:
            lignes.append("wifi.json ILLISIBLE")
        afficher_ecran("MODE AP", lignes[:4])


def traiter_requete():
    chemin = server.path

    if chemin == "/" or chemin == "/index.html":
        server.envoyer_page(FICHIER_HTML_ELEVE, PAGE_ELEVE_SECOURS)

    elif chemin == "/prof":
        server.envoyer_page(FICHIER_HTML_PROF, PAGE_PROF_SECOURS)

    elif chemin == "/wifi":
        if server.method == "POST":
            ssid = server.params.get("ssid", "").strip()
            password = server.params.get("password", "")
            if ssid:
                enregistrer_configuration_wifi(ssid, password)
                server.send_html(PAGE_CONFIRMATION_WIFI)
                redemarrer()
            else:
                server.send_text("SSID obligatoire", "400 Bad Request")
        else:
            server.envoyer_page(FICHIER_HTML_WIFI, PAGE_WIFI_SECOURS)

    elif chemin.startswith("/api/eleve/"):
        payload, code = traiter_api_eleve(chemin[len("/api/eleve/"):], server.params)
        server.send_json(payload, code)

    elif chemin == "/api/claim":
        payload, code = traiter_api_eleve("claim", server.params)
        server.send_json(payload, code)

    elif chemin == "/api/state":
        payload, code = traiter_api_eleve("state", server.params)
        server.send_json(payload, code)

    elif chemin == "/api/set":
        payload, code = traiter_api_eleve("set", server.params)
        server.send_json(payload, code)

    elif chemin == "/api/leave":
        payload, code = traiter_api_eleve("leave", server.params)
        server.send_json(payload, code)

    elif chemin == "/api/teacher":
        payload, code = traiter_api_professeur(server.params)
        server.send_json(payload, code)

    else:
        server.send_text("Page non trouvee", "404 Not Found")


PAGE_CONFIRMATION_WIFI = "<h2>Configuration enregistree</h2><p>Redemarrage en cours...</p>"

PAGE_ELEVE_SECOURS = "<h1>Fichier student.html introuvable</h1><p>Placez student.html a la racine de la carte.</p>"

PAGE_PROF_SECOURS = "<h1>Fichier teacher.html introuvable</h1><p>Placez teacher.html a la racine de la carte.</p>"

PAGE_WIFI_SECOURS = (
    "<h2>Configuration Wi-Fi</h2>"
    "<form method='POST' action='/wifi'>"
    "<label>SSID</label><input name='ssid' required><br>"
    "<label>Mot de passe</label><input name='password' type='password'><br>"
    "<button type='submit'>Enregistrer et redemarrer</button>"
    "</form>"
)


actualiser_bandeau()
initialiser_reseau()
server.start(sta=sta, ip="0.0.0.0", port=PORT)
reinitialiser_affichage()
log("Serveur Web pret : http://" + adresse_ip)

try:
    led.set_colors(255, 153, 255)
except Exception:
    pass

derniere_maj_ecran = utime.ticks_ms()
dernier_nettoyage = utime.ticks_ms()
dernier_diagnostic = utime.ticks_ms()

while True:
    try:
        if server.receive_request():
            log("R", server.path[:40])
            traiter_requete()
            log("T")
            server.attendre_fermeture()
            gc.collect()

        if utime.ticks_diff(utime.ticks_ms(), dernier_diagnostic) > 30000:
            log(
                "ETAT BOOT:" + str(nombre_demarrages)
                + " T:" + str(utime.ticks_diff(utime.ticks_ms(), demarrage) // 1000)
                + "s RAM:" + str(gc.mem_free())
            )
            dernier_diagnostic = utime.ticks_ms()
            try:
                if gc.mem_free() < 4000:
                    log("RAM critique, redemarrage de securite")
                    try:
                        open("redemarrage_oom.txt", "w").write("1")
                    except Exception:
                        pass
                    utime.sleep_ms(300)
                    machine.reset()
            except Exception:
                pass

        surveiller_wifi()

        if utime.ticks_diff(utime.ticks_ms(), derniere_maj_ecran) > 1000:
            afficher_etat()
            derniere_maj_ecran = utime.ticks_ms()

        if utime.ticks_diff(utime.ticks_ms(), dernier_nettoyage) > 4000:
            gc.collect()
            dernier_nettoyage = utime.ticks_ms()

        utime.sleep_ms(5)

    except Exception as e:
        afficher_erreur(e)
        try:
            afficher_ecran(
                "ERREUR",
                [repr(e)[:26], str(e)[:26], server.path[:24]]
            )
        except Exception:
            pass
        server.closeClient(True)
        gc.collect()
        utime.sleep_ms(2000)
        reinitialiser_affichage()

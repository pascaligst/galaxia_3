# ============================================================
# GALAXIA (VITTASCIENCE) - PILOTAGE DE 30 LED WS2812B
# Portage du programme ESP32 (main_esp32.py + pages HTML)
#
#   - / ou /index.html -> page eleve (student.html)
#   - /prof            -> page professeur (teacher.html)
#   - /wifi            -> configuration Wi-Fi (wifi.html)
#   - /api/claim, /api/state, /api/set, /api/leave, /api/teacher
#   - 30 postes, 2 LED max par poste, code professeur 2468
#
# Wi-Fi : fichier wifi.json, sinon point d'acces
# "GALAXIA-Classe" (12345678) avec page /wifi.
# Les pages HTML sont streamees depuis la carte (economie RAM) ;
# des pages de secours minimales sont servies a defaut.
# ============================================================

from machine import *
from thingz import *
import machine
import network
import neopixel
import utime
import ujson
import gc
from vitta_server import SERVER

try:
    import esp
    esp.osdebug(None)
except Exception:
    pass

gc.collect()


NB_LED = 30
NB_POSTES = 30
MAX_LEDS_PAR_POSTE = 2
MAX_COULEURS_ARC_EN_CIEL = 30
PIN_LED = 2
SSID_AP = "GALAXIA-Classe"
PASSWORD_AP = "12345678"
CODE_PROF = "2468"
PORT = 80
FICHIER_WIFI = "wifi.json"
FICHIER_HTML_ELEVE = "student.html"
FICHIER_HTML_PROF = "teacher.html"
FICHIER_HTML_WIFI = "wifi.html"
DELAI_CONNEXION_WIFI = 15

COULEURS_DEFAUT = (
    (255, 0, 0), (255, 51, 0), (255, 102, 0), (255, 153, 0),
    (255, 204, 0), (255, 255, 0), (204, 255, 0), (153, 255, 0),
    (102, 255, 0), (51, 255, 0), (0, 255, 0), (0, 255, 51),
    (0, 255, 102), (0, 255, 153), (0, 255, 204), (0, 255, 255),
    (0, 204, 255), (0, 153, 255), (0, 102, 255), (0, 51, 255),
    (0, 0, 255), (51, 0, 255), (102, 0, 255), (153, 0, 255),
    (204, 0, 255), (255, 0, 255), (255, 0, 204), (255, 0, 153),
    (255, 0, 102), (255, 0, 51),
)


bandeau = neopixel.NeoPixel(Pin(PIN_LED, Pin.OUT), NB_LED)

clients = {}
led_lock_owner = [None] * NB_LED
led_r = bytearray(NB_LED)
led_g = bytearray(NB_LED)
led_b = bytearray(NB_LED)
led_on = bytearray(NB_LED)

global_enabled = True
students_locked = False
rainbow_mode = False
rainbow_colors = None

wifi_config = None
ap = None
sta = None
adresse_ip = "192.168.4.1"
mode_reseau = "AP"

server = SERVER()


def entier(valeur, minimum, maximum, defaut=0):
    try:
        res = int(valeur)
        if res < minimum:
            return minimum
        if res > maximum:
            return maximum
        return res
    except Exception:
        return defaut


def identifiant_valide(identifiant):
    if not identifiant or len(identifiant) > 40:
        return False
    autorises = (
        "abcdefghijklmnopqrstuvwxyz"
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        "0123456789_-"
    )
    for c in identifiant:
        if c not in autorises:
            return False
    return True


def nettoyer_nom_couleur(nom, defaut):
    if not nom:
        return defaut
    texte = nom.strip()[:24]
    return texte if texte else defaut


def couleurs_par_defaut():
    return [
        {"nom": "LED " + str(i + 1), "r": c[0], "g": c[1], "b": c[2]}
        for i, c in enumerate(COULEURS_DEFAUT)
    ]


def obtenir_couleurs():
    global rainbow_colors
    if rainbow_colors is None:
        rainbow_colors = couleurs_par_defaut()
    return rainbow_colors


def actualiser_bandeau():
    if rainbow_mode and global_enabled:
        couleurs = obtenir_couleurs()
        n = len(couleurs)
        for i in range(NB_LED):
            c = couleurs[i % n]
            bandeau[i] = (c["r"], c["g"], c["b"])
        bandeau.write()
        return
    for i in range(NB_LED):
        if global_enabled and led_on[i]:
            bandeau[i] = (led_r[i], led_g[i], led_b[i])
        else:
            bandeau[i] = (0, 0, 0)
    bandeau.write()


def nombre_leds_poste(poste):
    poste = str(poste)
    compteur = 0
    for owner in led_lock_owner:
        if owner == poste:
            compteur += 1
    return compteur


def leds_du_poste(poste):
    poste = str(poste)
    resultat = []
    for i in range(NB_LED):
        if led_lock_owner[i] == poste:
            resultat.append({
                "index": i + 1,
                "r": led_r[i],
                "g": led_g[i],
                "b": led_b[i],
                "on": led_on[i] == 1
            })
    return resultat


def etat_leds_json(seulement_reservees=False):
    resultat = []
    for i in range(NB_LED):
        if seulement_reservees and led_lock_owner[i] is None:
            continue
        resultat.append({
            "index": i + 1,
            "owner": led_lock_owner[i],
            "r": led_r[i],
            "g": led_g[i],
            "b": led_b[i],
            "on": led_on[i] == 1
        })
    return resultat


def total_leds_reservees():
    total = 0
    for owner in led_lock_owner:
        if owner is not None:
            total += 1
    return total


def liberer_led(index):
    if index < 0 or index >= NB_LED:
        return
    led_lock_owner[index] = None
    led_r[index] = 0
    led_g[index] = 0
    led_b[index] = 0
    led_on[index] = 0


def liberer_poste(poste):
    poste = str(poste)
    for i in range(NB_LED):
        if led_lock_owner[i] == poste:
            liberer_led(i)
    if poste in clients:
        del clients[poste]
    actualiser_bandeau()


def reinitialiser_classe():
    global students_locked, global_enabled, rainbow_mode
    for i in range(NB_LED):
        liberer_led(i)
    clients.clear()
    students_locked = False
    global_enabled = True
    rainbow_mode = False
    actualiser_bandeau()


def reserver_poste(poste, identifiant):
    poste = str(poste)
    if not poste.isdigit():
        return False, "Numero de poste invalide"
    numero = int(poste)
    if numero < 1 or numero > NB_POSTES:
        return False, "Numero de poste invalide"
    if not identifiant_valide(identifiant):
        return False, "Identifiant invalide"
    if poste in clients:
        if clients[poste]["id"] == identifiant:
            return True, "Poste deja reserve"
        return False, "Ce poste est deja utilise"
    for ancien_poste in list(clients.keys()):
        if clients[ancien_poste]["id"] == identifiant:
            if nombre_leds_poste(ancien_poste) > 0:
                return False, (
                    "Tu es deja connecte au poste "
                    + str(ancien_poste)
                    + ". Libere d'abord toutes tes LED."
                )
            del clients[ancien_poste]
            break
    clients[poste] = {"id": identifiant}
    return True, "Connexion au poste " + poste + " reussie"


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
        print("Enregistrement Wi-Fi impossible :", e)
        return False


def connecter_wifi(ssid=None, password=None):
    global sta, adresse_ip, mode_reseau
    if ssid is None:
        if wifi_config is None:
            return False
        ssid = wifi_config["ssid"]
        password = wifi_config["password"]
    print("Connexion au Wi-Fi :", ssid)
    try:
        if ap is not None:
            ap.active(False)
    except Exception:
        pass
    try:
        sta = network.WLAN(network.STA_IF)
        sta.active(True)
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
            print("WiFi connecte. Adresse IP :", adresse_ip)
            return True
        print("Connexion Wi-Fi impossible.")
        try:
            sta.active(False)
        except Exception:
            pass
    except Exception as e:
        print("Erreur Wi-Fi :", e)
    return False


def demarrer_point_acces():
    global ap, adresse_ip, mode_reseau
    print("Activation du point d'acces de configuration.")
    try:
        if sta is not None:
            sta.active(False)
    except Exception:
        pass
    try:
        ap = network.WLAN(network.AP_IF)
        ap.active(True)
        try:
            ap.config(
                essid=SSID_AP,
                password=PASSWORD_AP,
                authmode=network.AUTH_WPA_WPA2_PSK
            )
        except Exception:
            ap.config(essid=SSID_AP, password=PASSWORD_AP)
        utime.sleep_ms(1000)
        try:
            adresse_ip = ap.ifconfig()[0]
        except Exception:
            adresse_ip = "192.168.4.1"
    except Exception as e:
        print("Erreur point d'acces :", e)
        adresse_ip = "192.168.4.1"
    mode_reseau = "AP"
    print("POINT D'ACCES ACTIF :", SSID_AP, "a", adresse_ip)


def initialiser_reseau():
    charger_configuration_wifi()
    if wifi_config is not None:
        if connecter_wifi():
            return
        print("Connexion impossible, retour au mode configuration.")
    demarrer_point_acces()


def surveiller_wifi():
    if mode_reseau != "STA":
        return
    try:
        if sta is not None and sta.isconnected():
            return
    except Exception:
        pass
    print("Wi-Fi deconnecte, reconnexion...")
    if connecter_wifi():
        server.start(sta=sta, ip="0.0.0.0", port=PORT)
    else:
        utime.sleep_ms(1000)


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
        afficher_ecran(
            "GALAXIA",
            ["Eleve : /", "Prof : /prof", "IP : " + adresse_ip]
        )
    else:
        afficher_ecran(
            "MODE AP",
            [
                "SSID : " + SSID_AP,
                "Pass : " + PASSWORD_AP,
                adresse_ip,
                "Config : /wifi"
            ]
        )


def traiter_api_eleve(action, params):
    poste = str(params.get("station", ""))
    identifiant = params.get("id", "")

    if action == "claim":
        ok, message = reserver_poste(poste, identifiant)
        return {"ok": ok, "message": message}, "200 OK"

    if action == "leave":
        if poste in clients and clients[poste]["id"] == identifiant:
            liberer_poste(poste)
        return {"ok": True, "message": "Poste libere"}, "200 OK"

    if poste not in clients:
        return {"ok": False, "message": "Poste non reserve"}, "200 OK"

    if clients[poste]["id"] != identifiant:
        return {"ok": False, "message": "Identifiant incorrect"}, "200 OK"

    if action == "state":
        return {
            "ok": True,
            "leds": etat_leds_json(),
            "owned_count": nombre_leds_poste(poste),
            "locked": students_locked,
            "global_enabled": global_enabled,
            "rainbow": rainbow_mode
        }, "200 OK"

    if action == "set":
        if students_locked:
            return {
                "ok": False,
                "message": "Le professeur a bloque les modifications."
            }, "200 OK"

        index_led = entier(params.get("led", 0), 1, NB_LED, 0) - 1
        if index_led < 0 or index_led >= NB_LED:
            return {"ok": False, "message": "Numero de LED invalide"}, "200 OK"

        champ = params.get("field", "")
        valeur = params.get("value", "")
        proprietaire = led_lock_owner[index_led]

        if champ == "on":
            if valeur == "1":
                if proprietaire is not None and proprietaire != poste:
                    return {
                        "ok": False,
                        "message": "LED " + str(index_led + 1) + " bloquee par le poste " + str(proprietaire)
                    }, "200 OK"
                if proprietaire is None:
                    if nombre_leds_poste(poste) >= MAX_LEDS_PAR_POSTE:
                        return {
                            "ok": False,
                            "message": "Tu as deja reserve deux LED."
                        }, "200 OK"
                    led_lock_owner[index_led] = poste
                led_on[index_led] = 1
                actualiser_bandeau()
                return {"ok": True}, "200 OK"
            else:
                if proprietaire == poste:
                    liberer_led(index_led)
                    actualiser_bandeau()
                return {"ok": True}, "200 OK"

        if champ in ("r", "g", "b"):
            if proprietaire != poste:
                return {
                    "ok": False,
                    "message": "Reserve d'abord cette LED."
                }, "200 OK"
            val_rgb = entier(valeur, 0, 255, 0)
            if champ == "r":
                led_r[index_led] = val_rgb
            elif champ == "g":
                led_g[index_led] = val_rgb
            else:
                led_b[index_led] = val_rgb
            if led_on[index_led]:
                actualiser_bandeau()
            return {"ok": True}, "200 OK"

        return {"ok": False, "message": "Champ inconnu"}, "200 OK"

    return {"ok": False, "message": "Action inconnue"}, "200 OK"


def mettre_a_jour_arc_en_ciel(raw_colors):
    global rainbow_colors
    if not raw_colors:
        return False, "Tableau vide"
    try:
        donnees = ujson.loads(raw_colors)
    except Exception:
        return False, "Format JSON invalide"
    if not isinstance(donnees, list) or len(donnees) < 1 or len(donnees) > MAX_COULEURS_ARC_EN_CIEL:
        return False, "Nombre de couleurs invalide (1 a 30)"
    nouvelle_liste = []
    for idx, item in enumerate(donnees):
        if not isinstance(item, dict):
            return False, "Element de couleur invalide"
        nom = nettoyer_nom_couleur(item.get("nom", ""), "LED " + str(idx + 1))
        nouvelle_liste.append({
            "nom": nom,
            "r": entier(item.get("r", 0), 0, 255, 0),
            "g": entier(item.get("g", 0), 0, 255, 0),
            "b": entier(item.get("b", 0), 0, 255, 0)
        })
    rainbow_colors = nouvelle_liste
    if rainbow_mode:
        actualiser_bandeau()
    return True, "Tableau mis a jour"


def traiter_api_professeur(params):
    global global_enabled, students_locked, rainbow_mode, rainbow_colors

    code = params.get("code", "")
    action = params.get("action", "state")

    if code != CODE_PROF:
        return {"ok": False, "message": "Code incorrect"}, "403 Forbidden"

    if action == "global":
        global_enabled = not global_enabled
        actualiser_bandeau()
    elif action == "lock":
        students_locked = not students_locked
    elif action == "rainbow":
        rainbow_mode = not rainbow_mode
        actualiser_bandeau()
    elif action == "set_rainbow":
        ok, msg = mettre_a_jour_arc_en_ciel(params.get("colors", ""))
        if not ok:
            return {"ok": False, "message": msg}, "200 OK"
    elif action == "reset_rainbow":
        rainbow_colors = couleurs_par_defaut()
        if rainbow_mode:
            actualiser_bandeau()
    elif action == "reset":
        reinitialiser_classe()
    elif action != "state":
        return {"ok": False, "message": "Action inconnue"}, "200 OK"

    return {
        "ok": True,
        "global_enabled": global_enabled,
        "locked": students_locked,
        "rainbow": rainbow_mode,
        "rainbow_colors": obtenir_couleurs(),
        "nb_clients": len(clients),
        "nb_leds": total_leds_reservees(),
        "leds": etat_leds_json(True)
    }, "200 OK"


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


PAGE_CONFIRMATION_WIFI = """<!DOCTYPE html>
<html lang='fr'>
<head>
<meta charset='UTF-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<title>Configuration enregistree</title>
</head>
<body>
<h2>Configuration enregistree</h2>
<p>La Galaxia redemarre et tente de rejoindre le reseau.</p>
</body>
</html>"""

PAGE_ELEVE_SECOURS = (
    "<!DOCTYPE html><html lang='fr'><head><meta charset='UTF-8'>"
    "<title>Pilotage des LED</title></head><body>"
    "<h1>Fichier student.html introuvable</h1>"
    "<p>Placez student.html a la racine de la carte.</p>"
    "</body></html>"
)

PAGE_PROF_SECOURS = (
    "<!DOCTYPE html><html lang='fr'><head><meta charset='UTF-8'>"
    "<title>Administration professeur</title></head><body>"
    "<h1>Fichier teacher.html introuvable</h1>"
    "<p>Placez teacher.html a la racine de la carte.</p>"
    "</body></html>"
)

PAGE_WIFI_SECOURS = (
    "<!DOCTYPE html><html lang='fr'><head><meta charset='UTF-8'>"
    "<title>Configuration Wi-Fi</title></head><body>"
    "<h2>Configuration Wi-Fi</h2>"
    "<form method='POST' action='/wifi'>"
    "<label>SSID</label><input name='ssid' required><br>"
    "<label>Mot de passe</label><input name='password' type='password'><br>"
    "<button type='submit'>Enregistrer et redemarrer</button>"
    "</form></body></html>"
)


actualiser_bandeau()
initialiser_reseau()
server.start(sta=sta, ip="0.0.0.0", port=PORT)
reinitialiser_affichage()
print("Serveur Web pret : http://" + adresse_ip)

try:
    led.set_colors(255, 153, 255)
except Exception:
    pass


derniere_maj_ecran = utime.ticks_ms()
dernier_nettoyage = utime.ticks_ms()

while True:
    try:
        if server.receive_request():
            traiter_requete()
            server.closeClient(True)
            gc.collect()

        surveiller_wifi()

        if utime.ticks_diff(utime.ticks_ms(), derniere_maj_ecran) > 500:
            afficher_etat()
            derniere_maj_ecran = utime.ticks_ms()

        if utime.ticks_diff(utime.ticks_ms(), dernier_nettoyage) > 4000:
            gc.collect()
            dernier_nettoyage = utime.ticks_ms()

        utime.sleep_ms(5)

    except Exception as e:
        print("Erreur serveur :", e)
        server.closeClient(True)
        gc.collect()
        utime.sleep_ms(200)

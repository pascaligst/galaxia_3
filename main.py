# ============================================================
# GALAXIA (VITTASCIENCE) - PILOTAGE DE 30 LED WS2812B
# Portage du programme ESP32 (main_esp32.py + pages HTML)
#
# Fonctionnement identique a la version ESP32 :
#   - / ou /index.html -> page eleve (student.html)
#   - /prof            -> page professeur (teacher.html)
#   - /wifi            -> configuration Wi-Fi (wifi.html)
#   - /api/claim, /api/state, /api/set, /api/leave, /api/teacher
#   - 30 postes, 2 LED maximum par poste, code professeur 2468
#   - verrouillage des eleves, marche/arret global,
#     arc-en-ciel parametrable, reinitialisation de la classe
#
# Sans configuration Wi-Fi enregistree, la carte ouvre un point
# d'acces "GALAXIA-Classe" (mot de passe 12345678) et sert la
# page /wifi. Le bouton A permet aussi une configuration Wi-Fi
# manuelle avec l'ecran et les touches de la Galaxia.
#
# Les pages HTML sont cherchées d'abord sur la carte
# (student.html / teacher.html / wifi.html) ; a defaut, les
# versions integrees ci-dessous sont servies.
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


# --------------------------------
# CONFIGURATION
# --------------------------------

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

TAILLE_REQUETE_MAX = 8192

COULEURS_ARC_EN_CIEL_DEFAUT = [
    {"nom": "LED 1", "r": 255, "g": 0, "b": 0},
    {"nom": "LED 2", "r": 255, "g": 51, "b": 0},
    {"nom": "LED 3", "r": 255, "g": 102, "b": 0},
    {"nom": "LED 4", "r": 255, "g": 153, "b": 0},
    {"nom": "LED 5", "r": 255, "g": 204, "b": 0},
    {"nom": "LED 6", "r": 255, "g": 255, "b": 0},
    {"nom": "LED 7", "r": 204, "g": 255, "b": 0},
    {"nom": "LED 8", "r": 153, "g": 255, "b": 0},
    {"nom": "LED 9", "r": 102, "g": 255, "b": 0},
    {"nom": "LED 10", "r": 51, "g": 255, "b": 0},
    {"nom": "LED 11", "r": 0, "g": 255, "b": 0},
    {"nom": "LED 12", "r": 0, "g": 255, "b": 51},
    {"nom": "LED 13", "r": 0, "g": 255, "b": 102},
    {"nom": "LED 14", "r": 0, "g": 255, "b": 153},
    {"nom": "LED 15", "r": 0, "g": 255, "b": 204},
    {"nom": "LED 16", "r": 0, "g": 255, "b": 255},
    {"nom": "LED 17", "r": 0, "g": 204, "b": 255},
    {"nom": "LED 18", "r": 0, "g": 153, "b": 255},
    {"nom": "LED 19", "r": 0, "g": 102, "b": 255},
    {"nom": "LED 20", "r": 0, "g": 51, "b": 255},
    {"nom": "LED 21", "r": 0, "g": 0, "b": 255},
    {"nom": "LED 22", "r": 51, "g": 0, "b": 255},
    {"nom": "LED 23", "r": 102, "g": 0, "b": 255},
    {"nom": "LED 24", "r": 153, "g": 0, "b": 255},
    {"nom": "LED 25", "r": 204, "g": 0, "b": 255},
    {"nom": "LED 26", "r": 255, "g": 0, "b": 255},
    {"nom": "LED 27", "r": 255, "g": 0, "b": 204},
    {"nom": "LED 28", "r": 255, "g": 0, "b": 153},
    {"nom": "LED 29", "r": 255, "g": 0, "b": 102},
    {"nom": "LED 30", "r": 255, "g": 0, "b": 51},
]


# --------------------------------
# INITIALISATION DU BANDEAU
# --------------------------------

bandeau = neopixel.NeoPixel(
    Pin(PIN_LED, Pin.OUT),
    NB_LED
)


# --------------------------------
# VARIABLES GLOBALES
# --------------------------------

# clients[numero_poste_str] = {"id": identifiant_str}
clients = {}

# led_lock_owner[index_0_a_29] = None ou numero_poste_str
led_lock_owner = [None] * NB_LED

# Etat de chaque LED
led_states = [
    {"r": 0, "g": 0, "b": 0, "on": False}
    for _ in range(NB_LED)
]

# Commandes professeur
global_enabled = True
students_locked = False
rainbow_mode = False

rainbow_colors = [
    {"nom": c["nom"], "r": c["r"], "g": c["g"], "b": c["b"]}
    for c in COULEURS_ARC_EN_CIEL_DEFAUT
]

# Configuration Wi-Fi
wifi_config = None

# Interfaces reseau
ap = None
sta = None
station = None

adresse_ip = "192.168.4.1"
mode_reseau = "AP"

# Cache des pages HTML chargees depuis la carte
_cache_html = {}

server = SERVER()


# --------------------------------
# FONCTIONS UTILITAIRES
# --------------------------------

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


# --------------------------------
# CHARGEMENT DES PAGES HTML
# --------------------------------

def charger_page_html(nom_fichier):

    if nom_fichier in _cache_html:
        return _cache_html[nom_fichier]

    contenu = ""

    try:
        with open(nom_fichier, "r") as fichier:
            contenu = fichier.read()

    except Exception:
        contenu = ""

    if not contenu:
        contenu = PAGES_SECOURS.get(
            nom_fichier,
            "<h1>Page indisponible</h1>"
        )

    _cache_html[nom_fichier] = contenu

    return contenu


# --------------------------------
# GESTION DU BANDEAU ET RESERVATIONS
# --------------------------------

def actualiser_bandeau():

    if not global_enabled:

        for i in range(NB_LED):
            bandeau[i] = (0, 0, 0)

        bandeau.write()
        return

    if rainbow_mode:

        nb_couleurs = len(rainbow_colors)

        if nb_couleurs > 0:

            for i in range(NB_LED):

                c = rainbow_colors[i % nb_couleurs]

                bandeau[i] = (c["r"], c["g"], c["b"])

            bandeau.write()
            return

    for i in range(NB_LED):

        etat = led_states[i]

        if etat["on"]:
            bandeau[i] = (etat["r"], etat["g"], etat["b"])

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

            etat = led_states[i]

            resultat.append({
                "index": i + 1,
                "r": etat["r"],
                "g": etat["g"],
                "b": etat["b"],
                "on": etat["on"]
            })

    return resultat


def donnees_leds_eleve():

    resultat = []

    for i in range(NB_LED):

        etat = led_states[i]

        resultat.append({
            "index": i + 1,
            "owner": led_lock_owner[i],
            "r": etat["r"],
            "g": etat["g"],
            "b": etat["b"],
            "on": etat["on"]
        })

    return resultat


def donnees_reservations_prof():

    return donnees_leds_eleve()


def liberer_led(index):

    if index < 0 or index >= NB_LED:
        return

    led_lock_owner[index] = None
    led_states[index]["r"] = 0
    led_states[index]["g"] = 0
    led_states[index]["b"] = 0
    led_states[index]["on"] = False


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


# --------------------------------
# GESTION WIFI
# --------------------------------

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
                print("Configuration Wi-Fi trouvee.")

            else:
                print("SSID absent du fichier.")

    except Exception:
        print("Aucune configuration Wi-Fi enregistree.")


def enregistrer_configuration_wifi(ssid, password):

    try:
        with open(FICHIER_WIFI, "w") as fichier:
            ujson.dump({"ssid": ssid, "password": password}, fichier)

        return True

    except Exception as e:
        print("Enregistrement Wi-Fi impossible :", e)
        return False


def connecter_wifi(ssid=None, password=None):

    global sta, station, adresse_ip, mode_reseau

    if ssid is None:

        if wifi_config is None:
            return False

        ssid = wifi_config["ssid"]
        password = wifi_config["password"]

    print("-----------------------------------")
    print("Connexion au Wi-Fi")
    print("SSID :", ssid)
    print("-----------------------------------")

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

            if utime.ticks_diff(
                utime.ticks_ms(),
                debut
            ) > DELAI_CONNEXION_WIFI * 1000:
                break

            utime.sleep_ms(300)

        if sta.isconnected():

            station = sta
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

    print("-----------------------------------")
    print("POINT D'ACCES ACTIF")
    print("SSID :", SSID_AP)
    print("Mot de passe :", PASSWORD_AP)
    print("Adresse :", adresse_ip)
    print("Configuration : http://" + adresse_ip + "/wifi")
    print("-----------------------------------")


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

    reinitialiser_affichage()

    afficher_ecran(
        "WIFI",
        ["Reconnexion..."]
    )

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


# --------------------------------
# AFFICHAGE GALAXIA SANS CLIGNOTEMENT
# --------------------------------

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
            [
                "Eleve : page /",
                "Prof : page /prof",
                "IP : " + adresse_ip
            ]
        )

    else:

        afficher_ecran(
            "MODE AP",
            [
                "SSID : " + SSID_AP,
                "Pass : " + PASSWORD_AP,
                adresse_ip,
                "A : config manuelle",
                "Ou /wifi sur un PC"
            ]
        )


# --------------------------------
# CONFIGURATION WIFI MANUELLE (ECRAN)
# --------------------------------

CARACTERES_WIFI = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "abcdefghijklmnopqrstuvwxyz"
    "0123456789"
    "!@#$%&*()-_=+[]{};:,.?/ "
)


def rechercher_wifi():

    wifi = network.WLAN(network.STA_IF)
    wifi.active(True)

    reinitialiser_affichage()

    afficher_ecran(
        "RECHERCHE WIFI",
        ["Patientez..."]
    )

    utime.sleep_ms(500)

    try:
        resultats = wifi.scan()

    except Exception as e:

        print("Erreur scan WiFi :", e)
        return []

    reseaux = []

    for resultat in resultats:

        try:
            nom = resultat[0].decode('utf-8')

        except:
            nom = str(resultat[0])

        if nom and nom not in reseaux:
            reseaux.append(nom)

    reseaux.sort()

    print("Reseaux detectes :", reseaux)

    return reseaux


def choisir_reseau(reseaux):

    reinitialiser_affichage()

    if not reseaux:

        afficher_ecran(
            "WIFI",
            [
                "Aucun reseau",
                "disponible",
                "B : rescanner"
            ]
        )

        while True:

            if button_b.was_pressed():
                return None

            utime.sleep_ms(50)

    selection = 0

    while True:

        debut = max(
            0,
            min(selection - 2, len(reseaux) - 5)
        )

        lignes = []

        for i in range(
            debut,
            min(debut + 5, len(reseaux))
        ):

            prefixe = "> " if i == selection else "  "

            lignes.append(
                prefixe + reseaux[i]
            )

        lignes += [
            "N/S : naviguer",
            "A : valider"
        ]

        afficher_ecran(
            "CHOISIR WIFI",
            lignes
        )

        if touch_n.was_touched():
            selection = max(0, selection - 1)

        if touch_s.was_touched():
            selection = min(len(reseaux) - 1, selection + 1)

        if button_a.was_pressed():
            return reseaux[selection]

        if button_b.was_pressed():
            return None

        utime.sleep_ms(50)


def saisir_mot_de_passe(ssid):

    mot_de_passe = ""
    index_caractere = 0

    reinitialiser_affichage()

    while True:

        caractere = CARACTERES_WIFI[index_caractere]

        masque = "*" * min(len(mot_de_passe), 16)

        afficher_ecran(
            "MOT DE PASSE",
            [
                ssid[:20],
                masque,
                "Caractere : " + caractere,
                "N/S : choisir",
                "E : ajouter",
                "W : effacer",
                "A : connecter",
                "B : retour"
            ]
        )

        if touch_n.was_touched():
            index_caractere = (
                index_caractere + 1
            ) % len(CARACTERES_WIFI)

        if touch_s.was_touched():
            index_caractere = (
                index_caractere - 1
            ) % len(CARACTERES_WIFI)

        if touch_e.was_touched():

            if len(mot_de_passe) < 63:
                mot_de_passe += caractere

        if touch_w.was_touched():
            mot_de_passe = mot_de_passe[:-1]

        if button_a.was_pressed():
            return mot_de_passe

        if button_b.was_pressed():
            return None

        utime.sleep_ms(50)


def configuration_manuelle():

    global wifi_config

    while True:

        reseaux = rechercher_wifi()

        ssid = choisir_reseau(reseaux)

        if ssid is None:
            return

        password = saisir_mot_de_passe(ssid)

        if password is None:
            continue

        enregistrer_configuration_wifi(ssid, password)

        wifi_config = {"ssid": ssid, "password": password}

        reinitialiser_affichage()

        afficher_ecran(
            "CONNEXION WIFI",
            [
                ssid,
                "Patientez..."
            ]
        )

        if connecter_wifi(ssid, password):

            reinitialiser_affichage()

            afficher_ecran(
                "WIFI CONNECTE",
                [
                    ssid,
                    adresse_ip,
                    "Serveur Web..."
                ]
            )

            utime.sleep_ms(1500)

            server.start(sta=sta, ip="0.0.0.0", port=PORT)

            return

        afficher_ecran(
            "ECHEC WIFI",
            [
                ssid,
                "Verifier le",
                "mot de passe",
                "Nouvel essai"
            ]
        )

        utime.sleep_ms(2000)


# --------------------------------
# LOGIQUE API ELEVE
# --------------------------------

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
            "leds": donnees_leds_eleve(),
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

                led_states[index_led]["on"] = True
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
            led_states[index_led][champ] = val_rgb

            if led_states[index_led]["on"]:
                actualiser_bandeau()

            return {"ok": True}, "200 OK"

        return {"ok": False, "message": "Champ inconnu"}, "200 OK"

    return {"ok": False, "message": "Action inconnue"}, "200 OK"


# --------------------------------
# LOGIQUE API PROFESSEUR
# --------------------------------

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
        r = entier(item.get("r", 0), 0, 255, 0)
        g = entier(item.get("g", 0), 0, 255, 0)
        b = entier(item.get("b", 0), 0, 255, 0)

        nouvelle_liste.append({"nom": nom, "r": r, "g": g, "b": b})

    rainbow_colors = nouvelle_liste

    if rainbow_mode:
        actualiser_bandeau()

    return True, "Tableau mis a jour"


def traiter_api_professeur(params):

    code = params.get("code", "")
    action = params.get("action", "state")

    if code != CODE_PROF:
        return {"ok": False, "message": "Code incorrect"}, "403 Forbidden"

    global global_enabled, students_locked, rainbow_mode, rainbow_colors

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

        rainbow_colors = [
            {"nom": c["nom"], "r": c["r"], "g": c["g"], "b": c["b"]}
            for c in COULEURS_ARC_EN_CIEL_DEFAUT
        ]

        if rainbow_mode:
            actualiser_bandeau()

    elif action == "reset":
        reinitialiser_classe()

    elif action != "state":
        return {"ok": False, "message": "Action inconnue"}, "200 OK"

    liste_clients = []
    total_leds = 0

    for poste in sorted(
        clients.keys(),
        key=lambda x: int(x) if x.isdigit() else 999
    ):

        leds = leds_du_poste(poste)
        total_leds += len(leds)

        liste_clients.append({
            "station": poste,
            "leds": leds
        })

    return {
        "ok": True,
        "global_enabled": global_enabled,
        "locked": students_locked,
        "rainbow": rainbow_mode,
        "rainbow_colors": rainbow_colors,
        "nb_clients": len(clients),
        "nb_leds": total_leds,
        "leds": donnees_reservations_prof(),
        "clients": liste_clients
    }, "200 OK"


# --------------------------------
# ROUTAGE DES REQUETES HTTP
# --------------------------------

def traiter_requete():

    chemin = server.path

    if chemin == "/" or chemin == "/index.html":

        server.send_html(charger_page_html(FICHIER_HTML_ELEVE))

    elif chemin == "/prof":

        server.send_html(charger_page_html(FICHIER_HTML_PROF))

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
            server.send_html(charger_page_html(FICHIER_HTML_WIFI))

    elif chemin.startswith("/api/eleve/"):

        action = chemin[len("/api/eleve/"):]
        payload, code = traiter_api_eleve(action, server.params)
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


# --------------------------------
# PAGES HTML INTEGREES (repli)
# Les fichiers student.html / teacher.html / wifi.html poses
# sur la carte sont prioritaires s'ils existent ; a defaut,
# les versions integrees ci-dessous sont servies.
# --------------------------------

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


PAGE_ELEVE_INTEGREE = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pilotage des LED</title>
<style>
body {
    font-family: Arial, sans-serif;
    background: #edf2f7;
    margin: 0;
    padding: 15px;
}
h1, h2 {
    text-align: center;
    color: #183153;
}
h2 {
    text-align: left;
}
.panel {
    background: white;
    padding: 15px;
    margin: 12px auto;
    border-radius: 12px;
    max-width: 850px;
    box-shadow: 0 2px 6px #0002;
}
input, button {
    font-size: 16px;
    padding: 9px;
    margin: 5px;
}
button {
    border: 0;
    border-radius: 6px;
    background: #1769aa;
    color: white;
    cursor: pointer;
}
#leds {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
    gap: 10px;
}
.led {
    background: #f5f7fa;
    border: 1px solid #ccd5df;
    border-radius: 9px;
    padding: 12px;
}
.led.reservee {
    border: 2px solid #159447;
}
.led.bloquee {
    border: 2px solid #d33;
    background: #fff0f0;
}
.entete-led {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 6px;
}
.entete-led h3 {
    margin: 0;
}
.voyant-couleur {
    width: 28px;
    height: 28px;
    border-radius: 50%;
    border: 2px solid #334155;
    background: rgb(0, 0, 0);
    box-shadow: inset 0 0 4px #0006;
    flex-shrink: 0;
}
.statut {
    font-size: 13px;
    margin-top: 7px;
    min-height: 18px;
}
.canal-ligne {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin: 8px 0 2px 0;
    font-size: 14px;
}
.valeur-rgb {
    font-weight: bold;
    font-variant-numeric: tabular-nums;
    min-width: 34px;
    text-align: right;
}
.couleur {
    width: 95%;
}
.message {
    font-weight: bold;
    margin-top: 10px;
}
</style>
</head>
<body>

<h1>Pilotage du bandeau LED</h1>

<div class="panel">
<h2>Identification du poste</h2>
<label>Numero du poste :</label>
<input type="number" id="poste" min="1" max="30" value="1">
<button onclick="connexion()">Se connecter</button>
<div id="etat" class="message">Choisis ton numero de poste.</div>
</div>

<div class="panel" id="commandes" style="display:none">
<h2>Mes LED</h2>
<p>Tu peux reserver au maximum deux LED. Coche une case pour reserver une LED.</p>
<p id="compteur"></p>
<div id="messageGlobal" class="message"></div>
</div>

<div class="panel" id="zoneLeds" style="display:none">
<h2>Les 30 LED disponibles</h2>
<div id="leds"></div>
</div>

<script>
let station = "";
let identifiant = "";
let connecte = false;
let verrouProf = false;
let pollEnCours = false;
let timersCouleur = {};

function creerIdentifiant() {
    let id = localStorage.getItem("esp32_identifiant");
    if (!id) {
        id = Math.random().toString(36).substring(2, 12);
        localStorage.setItem("esp32_identifiant", id);
    }
    return id;
}

identifiant = creerIdentifiant();

async function requete(url) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 3500);
    try {
        const reponse = await fetch(url, { cache: "no-store", signal: ctrl.signal });
        return await reponse.json();
    } finally {
        clearTimeout(timer);
    }
}

function afficherMessage(message) {
    document.getElementById("etat").textContent = message;
}

async function connexion() {
    station = document.getElementById("poste").value;
    if (!station || Number(station) < 1 || Number(station) > 30) {
        afficherMessage("Choisis un poste entre 1 et 30.");
        return;
    }
    afficherMessage("Connexion en cours...");
    try {
        const data = await requete("/api/claim?station=" + encodeURIComponent(station) + "&id=" + encodeURIComponent(identifiant));
        if (!data.ok) {
            afficherMessage(data.message);
            return;
        }
        connecte = true;
        afficherMessage("Connecte au poste " + station);
        document.getElementById("commandes").style.display = "block";
        document.getElementById("zoneLeds").style.display = "block";
        await actualiser();
    } catch (e) {
        afficherMessage("Erreur de communication avec l'ESP32.");
    }
}

function mettreAJourVoyant(index) {
    const voyant = document.getElementById("voyant" + index);
    const r = document.getElementById("r" + index).value;
    const g = document.getElementById("g" + index).value;
    const b = document.getElementById("b" + index).value;
    if (voyant) {
        voyant.style.backgroundColor = "rgb(" + r + ", " + g + ", " + b + ")";
    }
}

function creerInterfaceLeds() {
    const zone = document.getElementById("leds");
    zone.innerHTML = "";
    for (let i = 1; i <= 30; i++) {
        const div = document.createElement("div");
        div.className = "led";
        div.id = "led" + i;
        div.innerHTML = `
            <div class="entete-led">
                <h3>LED ${i}</h3>
                <div class="voyant-couleur" id="voyant${i}" title="Apercu RGB"></div>
            </div>
            <label>
                <input type="checkbox" id="check${i}" onchange="changerAutorisation(${i}, this.checked)">
                Autoriser l'allumage
            </label>
            <div class="statut" id="statut${i}">Disponible</div>
            <div class="canal-ligne"><span>Rouge</span><span class="valeur-rgb" id="val_r${i}">0</span></div>
            <input class="couleur" type="range" min="0" max="255" value="0" id="r${i}" oninput="modifierCouleur(${i}, 'r', this.value)">
            <div class="canal-ligne"><span>Vert</span><span class="valeur-rgb" id="val_g${i}">0</span></div>
            <input class="couleur" type="range" min="0" max="255" value="0" id="g${i}" oninput="modifierCouleur(${i}, 'g', this.value)">
            <div class="canal-ligne"><span>Bleu</span><span class="valeur-rgb" id="val_b${i}">0</span></div>
            <input class="couleur" type="range" min="0" max="255" value="0" id="b${i}" oninput="modifierCouleur(${i}, 'b', this.value)">
        `;
        zone.appendChild(div);
    }
}

creerInterfaceLeds();

async function changerAutorisation(index, autoriser) {
    if (!connecte) return;
    const valeur = autoriser ? 1 : 0;
    try {
        const data = await requete(
            "/api/set?station=" + encodeURIComponent(station) +
            "&id=" + encodeURIComponent(identifiant) +
            "&led=" + index + "&field=on&value=" + valeur
        );
        if (!data.ok) {
            alert(data.message);
        }
        await actualiser();
    } catch (e) {
        alert("Erreur de communication avec l'ESP32.");
        await actualiser();
    }
}

function modifierCouleur(index, prop, valeur) {
    const affichage = document.getElementById("val_" + prop + index);
    if (affichage) {
        affichage.textContent = valeur;
    }
    mettreAJourVoyant(index);
    if (!connecte) return;
    const cle = index + "_" + prop;
    if (timersCouleur[cle]) {
        clearTimeout(timersCouleur[cle]);
    }
    timersCouleur[cle] = setTimeout(async function() {
        try {
            await requete(
                "/api/set?station=" + encodeURIComponent(station) +
                "&id=" + encodeURIComponent(identifiant) +
                "&led=" + index + "&field=" + prop + "&value=" + valeur
            );
        } catch (e) {}
    }, 120);
}

async function actualiser() {
    if (!connecte || pollEnCours) return;
    pollEnCours = true;
    try {
        const data = await requete(
            "/api/state?station=" + encodeURIComponent(station) +
            "&id=" + encodeURIComponent(identifiant)
        );
        if (!data.ok) {
            connecte = false;
            afficherMessage(data.message);
            return;
        }
        verrouProf = data.locked;
        document.getElementById("compteur").textContent = "LED reservees : " + data.owned_count + " / 2";
        if (data.locked) {
            document.getElementById("messageGlobal").textContent = "Le professeur a bloque les modifications.";
        } else if (!data.global_enabled) {
            document.getElementById("messageGlobal").textContent = "Le bandeau est eteint par le professeur.";
        } else if (data.rainbow) {
            document.getElementById("messageGlobal").textContent = "Mode arc-en-ciel temporaire actif (affichage des eleves en pause).";
        } else {
            document.getElementById("messageGlobal").textContent = "";
        }

        for (let i = 0; i < data.leds.length; i++) {
            const led = data.leds[i];
            const index = led.index;
            const div = document.getElementById("led" + index);
            const check = document.getElementById("check" + index);
            const statut = document.getElementById("statut" + index);
            const r = document.getElementById("r" + index);
            const g = document.getElementById("g" + index);
            const b = document.getElementById("b" + index);
            const valR = document.getElementById("val_r" + index);
            const valG = document.getElementById("val_g" + index);
            const valB = document.getElementById("val_b" + index);

            const proprietaire = led.owner;
            const moi = proprietaire === station;
            const libre = proprietaire === null;

            div.className = "led";
            if (moi) {
                div.classList.add("reservee");
                statut.textContent = "Reservee par ton poste";
            } else if (libre) {
                statut.textContent = "Disponible";
            } else {
                div.classList.add("bloquee");
                statut.textContent = "Bloquee par le poste " + proprietaire;
            }

            check.checked = moi;
            check.disabled = verrouProf || (!moi && !libre);
            r.disabled = !moi || verrouProf;
            g.disabled = !moi || verrouProf;
            b.disabled = !moi || verrouProf;

            if (moi) {
                r.value = led.r;
                g.value = led.g;
                b.value = led.b;
                valR.textContent = led.r;
                valG.textContent = led.g;
                valB.textContent = led.b;
            } else {
                r.value = 0;
                g.value = 0;
                b.value = 0;
                valR.textContent = 0;
                valG.textContent = 0;
                valB.textContent = 0;
            }
            mettreAJourVoyant(index);
        }
    } catch (e) {
    } finally {
        pollEnCours = false;
    }
}

window.addEventListener("pagehide", function(event) {
    if (connecte && !event.persisted) {
        const donnees = new URLSearchParams();
        donnees.append("station", station);
        donnees.append("id", identifiant);
        navigator.sendBeacon("/api/leave", donnees);
    }
});

setInterval(function() {
    if (connecte) actualiser();
}, 6000);
</script>
</body>
</html>
"""

PAGE_PROF_INTEGREE = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Administration professeur</title>
<style>
body {
    font-family: Arial, sans-serif;
    background: #edf2f7;
    padding: 15px;
}
h1 {
    text-align: center;
    color: #183153;
}
.panel {
    background: white;
    padding: 15px;
    margin: 12px auto;
    border-radius: 10px;
    max-width: 1450px;
    box-shadow: 0 2px 6px #0001;
}
.comparaison-grid {
    display: grid;
    grid-template-columns: 1.4fr 1fr;
    gap: 16px;
    max-width: 1450px;
    margin: 12px auto;
    align-items: start;
}
.comparaison-grid .panel {
    margin: 0;
    max-width: none;
    overflow-x: auto;
}
@media (max-width: 1100px) {
    .comparaison-grid {
        grid-template-columns: 1fr;
    }
}
button {
    padding: 10px 15px;
    margin: 5px;
    border: 0;
    border-radius: 5px;
    color: white;
    background: #1769aa;
    cursor: pointer;
}
button.actif {
    background: #159447;
}
.danger {
    background: #c62828;
}
.comparaison-table {
    width: 100%;
    border-collapse: collapse;
    margin-top: 8px;
}
.comparaison-table td, .comparaison-table th {
    padding: 4px 6px;
    border: 1px solid #ccc;
    text-align: center;
    height: 44px;
    box-sizing: border-box;
    vertical-align: middle;
}
.comparaison-table th {
    background: #dce6f1;
}
.comparaison-table button.danger {
    padding: 6px 10px;
    margin: 0;
}
.voyant-couleur {
    width: 22px;
    height: 22px;
    border-radius: 50%;
    border: 2px solid #334155;
    display: inline-block;
    box-shadow: inset 0 0 3px #0005;
    flex-shrink: 0;
    vertical-align: middle;
}
.voyant-vide {
    border-color: #94a3b8;
    background: #e2e8f0;
    box-shadow: none;
}
input[type="number"] {
    width: 60px;
    padding: 4px;
    box-sizing: border-box;
}
input[type="text"] {
    width: 96px;
    padding: 4px;
    box-sizing: border-box;
}
.actions-arc {
    margin-top: 10px;
}
.entete-sous-titre {
    min-height: 36px;
    margin: 0 0 8px 0;
    display: flex;
    align-items: center;
}
.ligne-reservee td:first-child {
    font-weight: bold;
    background: #e8f5e9;
    color: #156f36;
}
.rgb-val {
    font-variant-numeric: tabular-nums;
    font-weight: bold;
}
</style>
</head>
<body>

<h1>Interface professeur</h1>

<div class="panel">
<h2>Connexion professeur</h2>
<input type="password" id="code" placeholder="Code professeur">
<button onclick="connexion()">Connexion</button>
<div id="message"></div>
</div>

<div id="administration" style="display:none">
<div class="panel">
<h2>Commandes generales</h2>
<button onclick="action('global')">Allumer / eteindre le bandeau</button>
<button onclick="action('lock')">Bloquer / debloquer les eleves</button>
<button id="btnRainbow" onclick="action('rainbow')">Arc-en-ciel temporaire : OFF</button>
<button class="danger" onclick="reinitialiser()">Reinitialiser la classe</button>
<p id="etatGlobal"></p>
<p id="etatVerrou"></p>
<p id="etatArcEnCiel"></p>
</div>

<div class="comparaison-grid">
<div class="panel">
<h2>Tableau des couleurs de l'arc-en-ciel (parametrable)</h2>
<p class="entete-sous-titre">Modifie les valeurs R, G, B ou le nom des 30 LED, puis clique sur Enregistrer le tableau.</p>
<table class="comparaison-table">
<thead>
<tr>
<th>#</th>
<th>Nom</th>
<th>Voyant</th>
<th>R</th>
<th>G</th>
<th>B</th>
<th>Action</th>
</tr>
</thead>
<tbody id="tableauArcEnCiel"></tbody>
</table>
<div class="actions-arc">
<button onclick="ajouterCouleurArcEnCiel()">Ajouter une couleur</button>
<button onclick="enregistrerArcEnCiel()">Enregistrer le tableau</button>
<button onclick="reinitialiserArcEnCiel()">Valeurs par defaut</button>
<span id="messageArcEnCiel"></span>
</div>
</div>

<div class="panel">
<h2>Reservations des postes</h2>
<p id="resume" class="entete-sous-titre"></p>
<table class="comparaison-table">
<thead>
<tr>
<th>Poste</th>
<th>LED</th>
<th>Voyant</th>
<th>R</th>
<th>G</th>
<th>B</th>
</tr>
</thead>
<tbody id="tableau"></tbody>
</table>
</div>
</div>
</div>

<script>
let codeProf = "";
let connecte = false;
let pollEnCours = false;
let editionArcEnCiel = false;
let couleursArcEnCiel = [];

async function appel(url) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 3500);
    try {
        const reponse = await fetch(url, { cache: "no-store", signal: ctrl.signal });
        return await reponse.json();
    } finally {
        clearTimeout(timer);
    }
}

async function connexion() {
    codeProf = document.getElementById("code").value;
    try {
        const data = await appel("/api/teacher?action=state&code=" + encodeURIComponent(codeProf));
        if (!data.ok) {
            document.getElementById("message").textContent = "Code incorrect.";
            return;
        }
        connecte = true;
        document.getElementById("administration").style.display = "block";
        document.getElementById("message").textContent = "Connexion professeur reussie.";
        couleursArcEnCiel = Array.isArray(data.rainbow_colors) ? data.rainbow_colors : [];
        afficher(data, true);
    } catch (e) {
        document.getElementById("message").textContent = "Erreur de communication.";
    }
}

async function action(nom, extraQuery = "") {
    if (!connecte) return;
    try {
        const data = await appel(
            "/api/teacher?action=" + encodeURIComponent(nom) +
            "&code=" + encodeURIComponent(codeProf) + extraQuery
        );
        if (!data.ok) {
            alert(data.message);
            return;
        }
        if (Array.isArray(data.rainbow_colors)) {
            couleursArcEnCiel = data.rainbow_colors;
            editionArcEnCiel = false;
        }
        afficher(data, true);
    } catch (e) {
        alert("Erreur de communication.");
    }
}

async function reinitialiser() {
    if (!confirm("Toutes les reservations vont etre liberees. Continuer ?")) return;
    await action("reset");
}

function bornerRgb(val) {
    const n = parseInt(val, 10);
    if (isNaN(n)) return 0;
    if (n < 0) return 0;
    if (n > 255) return 255;
    return n;
}

function mettreAJourApercuLigne(idx) {
    const r = bornerRgb(document.getElementById("arc_r_" + idx).value);
    const g = bornerRgb(document.getElementById("arc_g_" + idx).value);
    const b = bornerRgb(document.getElementById("arc_b_" + idx).value);
    const voyant = document.getElementById("arc_voyant_" + idx);
    if (voyant) {
        voyant.style.backgroundColor = "rgb(" + r + ", " + g + ", " + b + ")";
    }
}

function lireTableauDepuisDom() {
    const res = [];
    const lignes = document.querySelectorAll("#tableauArcEnCiel tr");
    for (let i = 0; i < lignes.length; i++) {
        const nomEl = document.getElementById("arc_nom_" + i);
        const rEl = document.getElementById("arc_r_" + i);
        const gEl = document.getElementById("arc_g_" + i);
        const bEl = document.getElementById("arc_b_" + i);
        if (nomEl && rEl && gEl && bEl) {
            res.push({
                nom: (nomEl.value || ("LED " + (i + 1))).trim().substring(0, 24),
                r: bornerRgb(rEl.value),
                g: bornerRgb(gEl.value),
                b: bornerRgb(bEl.value)
            });
        }
    }
    return res;
}

function afficherTableauArcEnCiel(liste) {
    const corps = document.getElementById("tableauArcEnCiel");
    let html = "";
    for (let i = 0; i < liste.length; i++) {
        const c = liste[i];
        const r = bornerRgb(c.r);
        const g = bornerRgb(c.g);
        const b = bornerRgb(c.b);
        const nom = (c.nom || ("LED " + (i + 1))).replace(/"/g, "&quot;");
        html += "<tr>";
        html += "<td>" + (i + 1) + "</td>";
        html += '<td><input type="text" id="arc_nom_' + i + '" value="' + nom + '" oninput="editionArcEnCiel=true"></td>';
        html += '<td><span class="voyant-couleur" id="arc_voyant_' + i + '" style="background:rgb(' + r + ',' + g + ',' + b + ')"></span></td>';
        html += '<td><input type="number" min="0" max="255" id="arc_r_' + i + '" value="' + r + '" oninput="editionArcEnCiel=true;mettreAJourApercuLigne(' + i + ')"></td>';
        html += '<td><input type="number" min="0" max="255" id="arc_g_' + i + '" value="' + g + '" oninput="editionArcEnCiel=true;mettreAJourApercuLigne(' + i + ')"></td>';
        html += '<td><input type="number" min="0" max="255" id="arc_b_' + i + '" value="' + b + '" oninput="editionArcEnCiel=true;mettreAJourApercuLigne(' + i + ')"></td>';
        html += '<td><button class="danger" onclick="supprimerCouleurArcEnCiel(' + i + ')">Supprimer</button></td>';
        html += "</tr>";
    }
    corps.innerHTML = html;
}

function ajouterCouleurArcEnCiel() {
    const courantes = lireTableauDepuisDom();
    if (courantes.length >= 30) {
        alert("Maximum 30 LED dans le tableau.");
        return;
    }
    courantes.push({ nom: "LED " + (courantes.length + 1), r: 128, g: 128, b: 128 });
    couleursArcEnCiel = courantes;
    editionArcEnCiel = true;
    afficherTableauArcEnCiel(couleursArcEnCiel);
}

function supprimerCouleurArcEnCiel(index) {
    const courantes = lireTableauDepuisDom();
    if (courantes.length <= 1) {
        alert("Il faut au moins une couleur dans l'arc-en-ciel.");
        return;
    }
    courantes.splice(index, 1);
    couleursArcEnCiel = courantes;
    editionArcEnCiel = true;
    afficherTableauArcEnCiel(couleursArcEnCiel);
}

async function enregistrerArcEnCiel() {
    const courantes = lireTableauDepuisDom();
    if (courantes.length === 0) return;
    const payloadJson = encodeURIComponent(JSON.stringify(courantes));
    await action("set_rainbow", "&colors=" + payloadJson);
    document.getElementById("messageArcEnCiel").textContent = "Tableau enregistre.";
}

async function reinitialiserArcEnCiel() {
    await action("reset_rainbow");
    document.getElementById("messageArcEnCiel").textContent = "Valeurs par defaut restaurees.";
}

function afficher(data, forcerTableau = false) {
    if (!data.ok) return;
    document.getElementById("etatGlobal").textContent =
        "Bandeau : " + (data.global_enabled ? "ALLUME" : "ETEINT");
    document.getElementById("etatVerrou").textContent =
        "Modifications eleves : " + (data.locked ? "BLOQUEES" : "AUTORISEES");
    document.getElementById("etatArcEnCiel").textContent =
        "Arc-en-ciel temporaire : " + (data.rainbow ? "ACTIF (couleurs eleves en attente)" : "INACTIF (couleurs eleves actives)");

    const btnRainbow = document.getElementById("btnRainbow");
    btnRainbow.textContent = "Arc-en-ciel temporaire : " + (data.rainbow ? "ON" : "OFF");
    if (data.rainbow) {
        btnRainbow.classList.add("actif");
    } else {
        btnRainbow.classList.remove("actif");
    }

    if (Array.isArray(data.rainbow_colors)) {
        couleursArcEnCiel = data.rainbow_colors;
        if (forcerTableau || !editionArcEnCiel) {
            afficherTableauArcEnCiel(couleursArcEnCiel);
        }
    }

    document.getElementById("resume").textContent =
        data.nb_clients + " poste(s) connecte(s) - " + data.nb_leds + " LED reservee(s) sur 30.";

    const etatParLed = {};
    if (Array.isArray(data.leds)) {
        for (const item of data.leds) {
            etatParLed[item.index] = item;
        }
    } else if (Array.isArray(data.clients)) {
        for (const p of data.clients) {
            for (const led of p.leds) {
                etatParLed[led.index] = {
                    index: led.index,
                    owner: p.station,
                    r: led.r,
                    g: led.g,
                    b: led.b
                };
            }
        }
    }

    let html = "";
    for (let numLed = 1; numLed <= 30; numLed++) {
        const info = etatParLed[numLed] || null;
        const owner = info ? info.owner : null;
        if (owner) {
            const r = bornerRgb(info.r);
            const g = bornerRgb(info.g);
            const b = bornerRgb(info.b);
            html += '<tr class="ligne-reservee">';
            html += "<td>Poste " + owner + "</td>";
            html += "<td>LED " + numLed + "</td>";
            html += '<td><span class="voyant-couleur" style="background:rgb(' + r + ',' + g + ',' + b + ')"></span></td>';
            html += '<td class="rgb-val">' + r + "</td>";
            html += '<td class="rgb-val">' + g + "</td>";
            html += '<td class="rgb-val">' + b + "</td>";
            html += "</tr>";
        } else {
            html += "<tr>";
            html += "<td>&nbsp;</td>";
            html += "<td>LED " + numLed + "</td>";
            html += '<td><span class="voyant-couleur voyant-vide"></span></td>';
            html += "<td>&nbsp;</td>";
            html += "<td>&nbsp;</td>";
            html += "<td>&nbsp;</td>";
            html += "</tr>";
        }
    }
    document.getElementById("tableau").innerHTML = html;
}

setInterval(async function() {
    if (!connecte || pollEnCours) return;
    pollEnCours = true;
    try {
        const data = await appel("/api/teacher?action=state&code=" + encodeURIComponent(codeProf));
        afficher(data, false);
    } catch (e) {
    } finally {
        pollEnCours = false;
    }
}, 5000);
</script>
</body>
</html>
"""

PAGE_WIFI_INTEGREE = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Configuration Wi-Fi ESP32</title>
<style>
body {
    font-family: Arial, sans-serif;
    background: #edf2f7;
    padding: 20px;
}
.panel {
    background: white;
    padding: 20px;
    border-radius: 10px;
    max-width: 500px;
    margin: auto;
}
input {
    width: 95%;
    padding: 10px;
    margin: 8px 0;
    box-sizing: border-box;
}
button {
    padding: 12px;
    background: #1769aa;
    color: white;
    border: 0;
    border-radius: 5px;
}
</style>
</head>
<body>
<div class="panel">
<h2>Configuration Wi-Fi de l'ESP32</h2>
<p>Saisis les identifiants du Wi-Fi du college.</p>
<form method="POST" action="/wifi">
<label>Nom du reseau Wi-Fi (SSID)</label>
<input name="ssid" required>
<label>Mot de passe Wi-Fi</label>
<input name="password" type="password">
<button type="submit">Enregistrer et redemarrer</button>
</form>
<p>Apres enregistrement, l'ESP32 redemarre et tente de rejoindre le reseau.</p>
</div>
</body>
</html>
"""

PAGES_SECOURS = {
    FICHIER_HTML_ELEVE: PAGE_ELEVE_INTEGREE,
    FICHIER_HTML_PROF: PAGE_PROF_INTEGREE,
    FICHIER_HTML_WIFI: PAGE_WIFI_INTEGREE,
}



# --------------------------------
# DEMARRAGE
# --------------------------------

actualiser_bandeau()

initialiser_reseau()

server.start(sta=sta, ip="0.0.0.0", port=PORT)

reinitialiser_affichage()

print("Serveur Web pret :")
print("http://" + adresse_ip)
print("Page eleve : /")
print("Page professeur : /prof")

try:
    led.set_colors(255, 153, 255)

except Exception:
    pass


# --------------------------------
# BOUCLE PRINCIPALE
# --------------------------------

derniere_maj_ecran = utime.ticks_ms()
dernier_nettoyage = utime.ticks_ms()

while True:

    try:

        if server.receive_request():

            traiter_requete()

            server.closeClient(True)

        # SURVEILLANCE WIFI

        surveiller_wifi()

        # CONFIGURATION MANUELLE EN MODE AP (BOUTON A)

        if mode_reseau == "AP" and button_a.was_pressed():

            configuration_manuelle()

            reinitialiser_affichage()

        # ACTUALISATION DE L'ECRAN

        if utime.ticks_diff(
            utime.ticks_ms(),
            derniere_maj_ecran
        ) > 500:

            afficher_etat()

            derniere_maj_ecran = utime.ticks_ms()

        # NETTOYAGE MEMOIRE

        if utime.ticks_diff(
            utime.ticks_ms(),
            dernier_nettoyage
        ) > 4000:

            gc.collect()

            dernier_nettoyage = utime.ticks_ms()

        utime.sleep_ms(5)

    except Exception as e:

        print("Erreur serveur :", e)

        server.closeClient(True)

        gc.collect()

        utime.sleep_ms(200)

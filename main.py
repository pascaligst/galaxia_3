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
# Les pages HTML (student.html / teacher.html / wifi.html) sont
# servies depuis la carte, streamees vers le navigateur pour
# economiser la RAM ; a defaut, des pages de secours minimales
# sont envoyees.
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
# PAGES DE SECOURS (envoyees si les fichiers HTML
# student.html / teacher.html / wifi.html sont absents de la
# carte ; les fichiers sont streames vers le navigateur et ne
# restent jamais charges entierement en memoire)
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

            gc.collect()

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

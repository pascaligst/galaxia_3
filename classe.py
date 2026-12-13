# Logique du systeme de classe : bandeau LED, reservations,
# API eleve et professeur (portage de main_esp32.py).

from machine import Pin
import neopixel
import ujson

NB_LED = 30
NB_POSTES = 30
MAX_LEDS_PAR_POSTE = 2
MAX_COULEURS_ARC_EN_CIEL = 30
CODE_PROF = "2468"

# Mettre False pour tester le serveur sans piloter le bandeau
BANDEAU_ACTIF = True

# Messages console : DOIT rester False en usage autonome.
# Sur ESP32-S2, un print() sans console attachee bloque tout le programme.
DEBUG = False

if BANDEAU_ACTIF:
    bandeau = neopixel.NeoPixel(Pin(2, Pin.OUT), NB_LED)
else:
    bandeau = None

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

_etat_leds_cache = None
_etat_leds_reservees_cache = None
_prof_cache = None


def marquer_etat_modifie():
    global _etat_leds_cache, _etat_leds_reservees_cache, _prof_cache
    _etat_leds_cache = None
    _etat_leds_reservees_cache = None
    _prof_cache = None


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
    resultat = []
    for i in range(NB_POSTES):
        h = i * 12
        zone = h // 60
        reste = (h % 60) * 255 // 60
        inv = 255 - reste
        if zone == 0:
            r, g, b = 255, reste, 0
        elif zone == 1:
            r, g, b = inv, 255, 0
        elif zone == 2:
            r, g, b = 0, 255, reste
        elif zone == 3:
            r, g, b = 0, inv, 255
        elif zone == 4:
            r, g, b = reste, 0, 255
        else:
            r, g, b = 255, 0, inv
        resultat.append({"nom": "LED " + str(i + 1), "r": r, "g": g, "b": b})
    return resultat


def obtenir_couleurs():
    global rainbow_colors
    if rainbow_colors is None:
        rainbow_colors = couleurs_par_defaut()
    return rainbow_colors


def actualiser_bandeau():
    if not BANDEAU_ACTIF:
        return
    if rainbow_mode and global_enabled:
        couleurs = obtenir_couleurs()
        n = len(couleurs)
        for i in range(NB_LED):
            c = couleurs[i % n]
            bandeau[i] = (c["r"], c["g"], c["b"])
    else:
        for i in range(NB_LED):
            if global_enabled and led_on[i]:
                bandeau[i] = (led_r[i], led_g[i], led_b[i])
            else:
                bandeau[i] = (0, 0, 0)
    if DEBUG:
        print("B+")
    try:
        bandeau.write()
    except Exception as e:
        if DEBUG:
            print("Erreur bandeau :", e)
    if DEBUG:
        print("B-")


def nombre_leds_poste(poste):
    poste = str(poste)
    compteur = 0
    for owner in led_lock_owner:
        if owner == poste:
            compteur += 1
    return compteur


def json_booleen(valeur):
    return "true" if valeur else "false"


def json_chaine(texte):
    return '"' + texte.replace("\\", "\\\\").replace('"', '\\"') + '"'


def etat_leds_json_str(seulement_reservees=False):
    global _etat_leds_cache, _etat_leds_reservees_cache
    if seulement_reservees:
        if _etat_leds_reservees_cache is not None:
            return _etat_leds_reservees_cache
    elif _etat_leds_cache is not None:
        return _etat_leds_cache
    parties = []
    for i in range(NB_LED):
        if seulement_reservees and led_lock_owner[i] is None:
            continue
        owner = led_lock_owner[i]
        parties.append(
            '{"index":' + str(i + 1) +
            ',"owner":' + ("null" if owner is None else json_chaine(str(owner))) +
            ',"r":' + str(led_r[i]) +
            ',"g":' + str(led_g[i]) +
            ',"b":' + str(led_b[i]) +
            ',"on":' + json_booleen(led_on[i] == 1) + '}'
        )
    resultat = "[" + ",".join(parties) + "]"
    if seulement_reservees:
        _etat_leds_reservees_cache = resultat
    else:
        _etat_leds_cache = resultat
    return resultat


def reponse_state_eleve(poste):
    return (
        '{"ok":true,"leds":' + etat_leds_json_str() +
        ',"owned_count":' + str(nombre_leds_poste(poste)) +
        ',"locked":' + json_booleen(students_locked) +
        ',"global_enabled":' + json_booleen(global_enabled) +
        ',"rainbow":' + json_booleen(rainbow_mode) + '}'
    )


def reponse_state_prof():
    global _prof_cache
    if _prof_cache is not None:
        return _prof_cache
    couleurs = obtenir_couleurs()
    parties = []
    for c in couleurs:
        parties.append(
            '{"nom":' + json_chaine(c["nom"]) +
            ',"r":' + str(c["r"]) +
            ',"g":' + str(c["g"]) +
            ',"b":' + str(c["b"]) + '}'
        )
    texte = (
        '{"ok":true,"global_enabled":' + json_booleen(global_enabled) +
        ',"locked":' + json_booleen(students_locked) +
        ',"rainbow":' + json_booleen(rainbow_mode) +
        ',"rainbow_colors":[' + ",".join(parties) + ']' +
        ',"nb_clients":' + str(len(clients)) +
        ',"nb_leds":' + str(total_leds_reservees()) +
        ',"leds":' + etat_leds_json_str(True) + '}'
    )
    _prof_cache = texte.encode("utf-8")
    return _prof_cache


def total_leds_reservees():
    total = 0
    for owner in led_lock_owner:
        if owner is not None:
            total += 1
    return total


def liberer_led(index):
    if index < 0 or index >= NB_LED:
        return
    marquer_etat_modifie()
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
    marquer_etat_modifie()
    return True, "Connexion au poste " + poste + " reussie"


def traiter_api_eleve(action, params):
    poste = str(params.get("station", ""))
    identifiant = params.get("id", "")
    if action != "state":
        marquer_etat_modifie()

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
        return reponse_state_eleve(poste), "200 OK"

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

    if action != "state":
        marquer_etat_modifie()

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

    return reponse_state_prof(), "200 OK"

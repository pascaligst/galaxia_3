from machine import *
from thingz import *
import network
import utime
from vitta_server import SERVER
import gc
import esp
import neopixel


# --------------------------------
# CONFIGURATION
# --------------------------------

SERVER_PORT = 80

SSID_WIFI = ''
PASSWORD_WIFI = ''

NP_LED_COUNT_2 = 30

esp.osdebug(None)
gc.collect()

station = None
server = SERVER()

# NeoPixel sur P2
p2 = Pin(2, Pin.OUT)
np_2 = neopixel.NeoPixel(p2, NP_LED_COUNT_2)

# Valeurs des curseurs
Num_LED = 14
Val_Rouge = 0
Val_Vert = 0
Val_Bleu = 0

# Etat du verrouillage
Autorisation = 0
ancienne_autorisation = 0
led_autorisee = -1

derniere_couleur_web = None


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



# --------------------------------
# AFFICHAGE PERMANENT DE L'IP
# --------------------------------

derniere_ip_affichee = None


def afficher_ip_permanent():

    global derniere_ip_affichee

    if station is None or not station.isconnected():
        return

    try:
        ip = station.ifconfig()[0]

    except Exception:
        return

    if ip == derniere_ip_affichee:
        return

    derniere_ip_affichee = ip

    reinitialiser_affichage()

    afficher_ecran(
        "GALAXIA",
        [
            "Adresse IP :",
            ip,
            "Web : port 80"
        ]
    )



# --------------------------------
# CONFIGURATION WIFI GALAXIA
# --------------------------------

CARACTERES_WIFI = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "abcdefghijklmnopqrstuvwxyz"
    "0123456789"
    "!@#$%&*()-_=+[]{};:,.?/ "
)


# --------------------------------
# RECHERCHE DES RESEAUX WIFI
# --------------------------------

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


# --------------------------------
# SELECTION DU RESEAU WIFI
# --------------------------------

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

        # Reseau precedent
        if touch_n.was_touched():

            selection = max(
                0,
                selection - 1
            )

        # Reseau suivant
        if touch_s.was_touched():

            selection = min(
                len(reseaux) - 1,
                selection + 1
            )

        # Validation
        if button_a.was_pressed():

            return reseaux[selection]

        # Annulation
        if button_b.was_pressed():

            return None

        utime.sleep_ms(50)


# --------------------------------
# SAISIE DU MOT DE PASSE
# --------------------------------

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

        # Caractere suivant
        if touch_n.was_touched():

            index_caractere = (
                index_caractere + 1
            ) % len(CARACTERES_WIFI)

        # Caractere precedent
        if touch_s.was_touched():

            index_caractere = (
                index_caractere - 1
            ) % len(CARACTERES_WIFI)

        # Ajouter le caractere
        if touch_e.was_touched():

            if len(mot_de_passe) < 63:

                mot_de_passe += caractere

        # Effacer le dernier caractere
        if touch_w.was_touched():

            mot_de_passe = mot_de_passe[:-1]

        # Valider
        if button_a.was_pressed():

            return mot_de_passe

        # Retour
        if button_b.was_pressed():

            return None

        utime.sleep_ms(50)


# --------------------------------
# PROCEDURE COMPLETE WIFI
# --------------------------------

def configuration_wifi():

    global SSID_WIFI
    global PASSWORD_WIFI

    while True:

        reseaux = rechercher_wifi()

        ssid = choisir_reseau(reseaux)

        if ssid is None:
            continue

        # Verification si le reseau est ouvert
        wifi = network.WLAN(network.STA_IF)

        ouvert = False

        for resultat in wifi.scan():

            try:
                nom = resultat[0].decode('utf-8')

            except:
                nom = str(resultat[0])

            if nom == ssid:

                ouvert = (resultat[4] == 0)
                break

        if ouvert:

            password = ""

        else:

            password = saisir_mot_de_passe(ssid)

            if password is None:
                continue

        reinitialiser_affichage()

        afficher_ecran(
            "CONNEXION WIFI",
            [
                ssid,
                "Patientez..."
            ]
        )

        if connect_station(
            ssid=ssid,
            password=password
        ):

            SSID_WIFI = ssid
            PASSWORD_WIFI = password

            reinitialiser_affichage()

            afficher_ecran(
                "WIFI CONNECTE",
                [
                    ssid,
                    station.ifconfig()[0],
                    "Serveur Web..."
                ]
            )

            utime.sleep_ms(1500)

            return True

        else:

            reinitialiser_affichage()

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
# CONNEXION WIFI
# --------------------------------

def connect_station(ssid='', password='', ip='',
                    mask='', gateway='', dhcp_hostname=''):

    global station

    station = network.WLAN(network.STA_IF)

    wanted_mask = mask if mask else '255.255.255.0'
    wanted_gateway = gateway

    if ip and not wanted_gateway:

        parts = ip.split('.')

        wanted_gateway = (
            parts[0] + '.' +
            parts[1] + '.' +
            parts[2] + '.1'
        )

    station.active(True)

    if station.isconnected():

        current_ip = station.ifconfig()[0]

        if station.config('essid') == ssid and current_ip == ip:

            print("Already connected")
            return True

        station.disconnect()
        utime.sleep_ms(500)

    if dhcp_hostname:

        station.config(dhcp_hostname=dhcp_hostname)

    if ip:

        station.ifconfig((
            ip,
            wanted_mask,
            wanted_gateway,
            wanted_gateway
        ))

    print("Connecting to WiFi...")

    try:

        station.connect(ssid, password)

        start = utime.ticks_ms()

        while not station.isconnected():

            if utime.ticks_diff(
                utime.ticks_ms(), start
            ) > 15000:

                print("WiFi connection timeout")

                station.disconnect()

                return False

            utime.sleep_ms(100)

        print("Station connected!")
        print(station.ifconfig())

        return True

    except Exception as e:

        print("WiFi error:", e)

        return False


# --------------------------------
# NEOPIXEL
# --------------------------------

def neopixel_showAllLed(neoPx, ledCount, R, G, B):

    for i in range(ledCount):

        neoPx[i] = (R, G, B)

    neoPx.write()


# --------------------------------
# TOUCHES
# --------------------------------

def appliquer_couleur_tactile(R, G, B):

    if Autorisation == 1 and led_autorisee >= 0:

        np_2[led_autorisee] = (R, G, B)
        np_2.write()

    else:

        neopixel_showAllLed(
            np_2,
            NP_LED_COUNT_2,
            R, G, B
        )

    led.set_colors(R, G, B)


def on_touch_n(button):

    appliquer_couleur_tactile(0, 0, 0)


def on_touch_s(button):

    appliquer_couleur_tactile(204, 0, 0)


def on_touch_e(button):

    appliquer_couleur_tactile(51, 204, 0)


def on_touch_w(button):

    appliquer_couleur_tactile(51, 102, 255)


# --------------------------------
# CREATION DE LA PAGE HTML
# --------------------------------

def create_html_page():

    global server

    server.html_page = """
<!DOCTYPE html>
<html>
<head>

<meta charset="UTF-8">

<meta name="viewport"
      content="width=device-width, initial-scale=1">

<title>Commande NeoPixel</title>

<style>

body {
    font-family: Arial, sans-serif;
    margin: 20px;
    background-color: #f5f5f5;
}

h1 {
    color: #33aacc;
}

.zone {
    background-color: white;
    padding: 15px;
    margin-bottom: 15px;
    border-radius: 10px;
}

input[type=range] {
    width: 90%;
}

.valeur {
    font-size: 20px;
    font-weight: bold;
    margin-left: 10px;
}

.switch-label {
    display: flex;
    align-items: center;
    gap: 12px;
    font-size: 18px;
}

.switch-label input {
    width: 25px;
    height: 25px;
}

</style>

</head>

<body>

<h1>Commande NeoPixel ESP32</h1>

<hr>

<div class="zone">

<p style="color:#cc66cc;font-size:18px;">
Numero de LED entre 0 et 29
</p>

0

<input type="range"
       min="0"
       max="29"
       value="14"
       id="Num_LED">

29

<span class="valeur" id="5dd04849">14</span>

</div>


<div class="zone">

<p style="color:#cc0000;">
Couleur rouge entre 0 et 255
</p>

0

<input type="range"
       min="0"
       max="255"
       value="0"
       id="Rouge">

255

<span class="valeur" id="val_Rouge">0</span>

</div>


<div class="zone">

<p style="color:#33aa33;">
Couleur verte entre 0 et 255
</p>

0

<input type="range"
       min="0"
       max="255"
       value="0"
       id="Vert">

255

<span class="valeur" id="val_Vert">0</span>

</div>


<div class="zone">

<p style="color:#3366ff;">
Couleur bleue entre 0 et 255
</p>

0

<input type="range"
       min="0"
       max="255"
       value="0"
       id="Bleu">

255

<span class="valeur" id="val_Bleu">0</span>

</div>


<div class="zone">

<h3>Autorisation d'allumage</h3>

<label class="switch-label">

    <input type="checkbox" id="Autorisation">

    Autoriser l'allumage de la LED selectionnee

</label>

<p id="etat_switch" style="color:red;">
    OFF - Allumage interdit
</p>

</div>


<script>

var fileRequetes = Promise.resolve();

function envoyerValeur(id, valeur) {

    fileRequetes = fileRequetes.then(function() {

        return fetch('/' + id + '=' + valeur);

    }).catch(function(error) {

        console.log("Erreur envoi :", error);

    });

}


var curseurs = [
    "Num_LED",
    "Rouge",
    "Vert",
    "Bleu"
];

curseurs.forEach(function(id) {

    var curseur = document.getElementById(id);

    curseur.addEventListener("input", function() {

        envoyerValeur(id, curseur.value);

        var affichage = document.getElementById(
            id === "Num_LED" ? "5dd04849" : "val_" + id
        );

        if (affichage) {
            affichage.textContent = curseur.value;
        }

    });

});


var interrupteur = document.getElementById("Autorisation");
var etat = document.getElementById("etat_switch");

function actualiserEtatSwitch(valeur) {

    if (valeur === 1) {

        etat.textContent = "ON - Allumage autorise";
        etat.style.color = "green";

    } else {

        etat.textContent = "OFF - Allumage interdit";
        etat.style.color = "red";

    }

}

interrupteur.addEventListener("change", function() {

    var valeur = interrupteur.checked ? 1 : 0;

    actualiserEtatSwitch(valeur);
    envoyerValeur("Autorisation", valeur);

});

interrupteur.checked = false;
actualiserEtatSwitch(0);
envoyerValeur("Autorisation", 0);


function demanderVariables() {

    fetch('/requestVariables')

        .then(function(response) {
            return response.json();
        })

        .then(function(data) {

            if (data.spans) {

                for (var id in data.spans) {

                    var element = document.getElementById(id);

                    if (element) {
                        element.textContent = data.spans[id];
                    }

                }

            }

        })

        .catch(function(error) {});

}

setInterval(demanderVariables, 1000);

</script>

</body>
</html>
    """


# --------------------------------
# DEMARRAGE
# --------------------------------

neopixel_showAllLed(
    np_2,
    NP_LED_COUNT_2,
    0, 0, 0
)

if configuration_wifi():

    if server.start(
        sta=station,
        ip='0.0.0.0',
        port=SERVER_PORT
    ):

        create_html_page()

        led.set_colors(255, 153, 255)

        print("Serveur Web pret :")
        print("http://" + station.ifconfig()[0])

    else:

        print("Impossible de demarrer le serveur")

else:

    print("Impossible de se connecter au WiFi")

# --------------------------------
# ACTIVATION touches tactiles pour commande neopixel
# --------------------------------

touch_n.on_touch_touched(on_touch_n)
touch_s.on_touch_touched(on_touch_s)
touch_e.on_touch_touched(on_touch_e)
touch_w.on_touch_touched(on_touch_w)


# --------------------------------
# INITIALISATION DU VERROUILLAGE
# --------------------------------

led_autorisee = -1
ancienne_autorisation = 0
derniere_couleur_web = None


# --------------------------------
# BOUCLE PRINCIPALE
# --------------------------------

dernier_nettoyage = utime.ticks_ms()
derniere_maj_ip = utime.ticks_ms()

while True:

    try:

        # AFFICHAGE PERMANENT DE L'IP (toutes les 500 ms)

        if utime.ticks_diff(
            utime.ticks_ms(),
            derniere_maj_ip
        ) > 500:

            afficher_ip_permanent()

            derniere_maj_ip = utime.ticks_ms()


        # VERIFICATION WIFI

        if station is None or not station.isconnected():

            print("WiFi disconnected")

            if connect_station(
                ssid=SSID_WIFI,
                password=PASSWORD_WIFI
            ):
                if server.start(
                    sta=station,
                    ip='0.0.0.0',
                    port=SERVER_PORT
                ):

                    create_html_page()

                    for client_ip in server.web_data_DB:

                        server.web_data_DB[client_ip]["Autorisation"] = 0

                    server.current_values["Autorisation"] = 0

                    Autorisation = 0
                    ancienne_autorisation = 0
                    led_autorisee = -1
                    derniere_couleur_web = None

                else:

                    print("Impossible de redemarrer le serveur")

                    utime.sleep_ms(500)
                    continue

            else:

                utime.sleep_ms(500)
                continue


        # TRAITEMENT REQUETE HTTP

        server.sendHtmlPage(True)


        # BOUTON A : LED BLANCHES

        if button_a.was_pressed():

            neopixel_showAllLed(
                np_2,
                NP_LED_COUNT_2,
                255, 255, 255
            )

            print("Toutes les LED allumees en blanc")


        # BOUTON B : LED ETEINTES

        if button_b.was_pressed():

            neopixel_showAllLed(
                np_2,
                NP_LED_COUNT_2,
                0, 0, 0
            )

            print("Toutes les LED eteintes")


        # LECTURE DES VALEURS

        Num_LED = int(server.getValueById("Num_LED"))

        Val_Rouge = int(server.getValueById("Rouge"))
        Val_Vert = int(server.getValueById("Vert"))
        Val_Bleu = int(server.getValueById("Bleu"))

        Autorisation = int(
            server.getValueById("Autorisation")
        )


        # SECURISATION

        Num_LED = max(0, min(29, Num_LED))

        Val_Rouge = max(0, min(255, Val_Rouge))
        Val_Vert = max(0, min(255, Val_Vert))
        Val_Bleu = max(0, min(255, Val_Bleu))

        Autorisation = max(0, min(1, Autorisation))


        # PASSAGE OFF -> ON

        if Autorisation == 1 and ancienne_autorisation == 0:

            led_autorisee = Num_LED

            derniere_couleur_web = None

            print("LED verrouillee :", led_autorisee)


        # PASSAGE ON -> OFF

        if Autorisation == 0:

            led_autorisee = -1

            derniere_couleur_web = None


        # COMMANDE LED AUTORISEE

        if Autorisation == 1 and led_autorisee >= 0:

            couleur_web = (
                Val_Rouge,
                Val_Vert,
                Val_Bleu
            )

            if couleur_web != derniere_couleur_web:

                np_2[led_autorisee] = couleur_web
                np_2.write()

                derniere_couleur_web = couleur_web


        # MEMORISATION SWITCH

        ancienne_autorisation = Autorisation


        # ACTUALISATION NAVIGATEUR

        html_variables = {
            'spans': {
                '5dd04849': Num_LED
            }
        }

        server.sendVariables(html_variables)


        # FERMETURE CLIENT

        server.closeClient(True)


        # NETTOYAGE MEMOIRE

        if utime.ticks_diff(
            utime.ticks_ms(),
            dernier_nettoyage
        ) > 10000:

            gc.collect()

            dernier_nettoyage = utime.ticks_ms()

        utime.sleep_ms(20)


    except Exception as e:

        print("Erreur serveur :", e)

        server.closeClient(True)

        gc.collect()

        utime.sleep_ms(200)
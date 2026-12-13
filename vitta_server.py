# Serveur HTTP synchrone pour Galaxia (Vittascience).
# GET/POST, parametres d'URL decodes, reponses HTML/JSON/texte,
# streaming des fichiers HTML depuis la carte (economie RAM).

import socket
import select
import ujson
import os
import gc
import utime


# Messages console : DOIT rester False en usage autonome.
# Sur ESP32-S2, un print() sans console attachee bloque tout le programme.
DEBUG = False


class SERVER:

    TAILLE_REQUETE_MAX = 4096
    DELAI_RECEPTION_MS = 700

    def __init__(self):
        self.sta = None
        self.socketServer = None
        self.client = None
        self.client_ip = None
        self.client_reset = True

        self.method = "GET"
        self.path = "/"
        self.params = {}
        self.body = ""

    def _safe_close(self, sock):
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    def closeClient(self, force=True):
        self._safe_close(self.client)
        self.client = None
        self.client_ip = None
        self.client_reset = True
        self.method = "GET"
        self.path = "/"
        self.params = {}
        self.body = ""

    def fermer_par_rst(self):
        if self.client is None:
            return
        try:
            import struct
            self.client.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_LINGER,
                struct.pack("ii", 1, 0)
            )
        except Exception:
            pass
        self.closeClient(True)

    def attendre_fermeture(self, delai_ms=400):
        if self.client is None:
            return
        try:
            poll = select.poll()
            poll.register(self.client, select.POLLIN)
            if poll.poll(delai_ms):
                self.client.recv(16)
        except Exception:
            pass
        self.closeClient(True)

    def cleanup(self):
        self.closeClient(True)
        self._safe_close(self.socketServer)
        self.socketServer = None

    def start(self, sta=None, ip="0.0.0.0", port=80, backlog=8):
        self.cleanup()
        self.sta = sta
        try:
            self.socketServer = socket.socket(
                socket.AF_INET,
                socket.SOCK_STREAM
            )
            try:
                self.socketServer.setsockopt(
                    socket.SOL_SOCKET,
                    socket.SO_REUSEADDR,
                    1
                )
            except Exception:
                pass
            self.socketServer.bind((ip, port))
            self.socketServer.listen(backlog)
            self.socketServer.setblocking(False)
            self.poll_serveur = select.poll()
            self.poll_serveur.register(self.socketServer, select.POLLIN)
            print("Serveur HTTP demarre sur", ip, port)
            return True
        except Exception as e:
            if DEBUG:
                print("Erreur demarrage serveur :", e)
            self.cleanup()
            return False

    @staticmethod
    def decoder_url(texte):
        resultat = []
        i = 0
        n = len(texte)
        while i < n:
            c = texte[i]
            if c == "+":
                resultat.append(" ")
            elif c == "%" and i + 2 < n:
                try:
                    resultat.append(chr(int(texte[i + 1:i + 3], 16)))
                    i += 2
                except Exception:
                    resultat.append("%")
            else:
                resultat.append(c)
            i += 1
        return "".join(resultat)

    def lire_parametres(self, texte):
        parametres = {}
        if not texte:
            return parametres
        for element in texte.split("&"):
            if "=" in element:
                cle, valeur = element.split("=", 1)
                parametres[self.decoder_url(cle)] = self.decoder_url(valeur)
            elif element:
                parametres[self.decoder_url(element)] = ""
        return parametres

    def receive_request(self):
        if self.socketServer is None:
            return False
        if self.client is not None:
            return True

        try:
            evenements = self.poll_serveur.poll(0)
        except Exception:
            return False

        if not evenements:
            return False

        try:
            client, address = self.socketServer.accept()
        except Exception as e:
            if DEBUG:
                print("Erreur accept :", e)
            return False

        self.client = client
        self.client_ip = address[0]

        poll_client = select.poll()
        poll_client.register(client, select.POLLIN)
        debut = utime.ticks_ms()

        try:

            client.setblocking(False)

            data = bytearray()

            while b"\r\n\r\n" not in data:

                reste = self.DELAI_RECEPTION_MS - utime.ticks_diff(
                    utime.ticks_ms(),
                    debut
                )

                if reste <= 0:
                    break

                attente = reste if reste < 50 else 50

                if not poll_client.poll(attente):
                    continue

                try:
                    part = client.recv(512)
                except OSError:
                    break

                if not part:
                    break

                data.extend(part)

                if len(data) >= self.TAILLE_REQUETE_MAX:
                    break

            if not data or b"\r\n\r\n" not in data:
                self.closeClient(True)
                return False

            entete, corps = data.split(b"\r\n\r\n", 1)

            lignes = entete.decode().split("\r\n")
            demande = lignes[0].split(" ")

            self.method = demande[0].upper() if demande else "GET"
            cible = demande[1] if len(demande) > 1 else "/"

            longueur = 0
            for ligne in lignes[1:]:
                if ligne[:15].lower() == "content-length:":
                    try:
                        longueur = int(ligne[15:].strip())
                    except Exception:
                        longueur = 0

            if longueur > self.TAILLE_REQUETE_MAX:
                longueur = self.TAILLE_REQUETE_MAX

            while len(corps) < longueur:

                reste = self.DELAI_RECEPTION_MS - utime.ticks_diff(
                    utime.ticks_ms(),
                    debut
                )

                if reste <= 0:
                    break

                attente = reste if reste < 50 else 50

                if not poll_client.poll(attente):
                    continue

                try:
                    part = client.recv(512)
                except OSError:
                    break

                if not part:
                    break

                corps += part

            if longueur:
                corps = corps[:longueur]

            try:
                self.body = corps.decode()
            except Exception:
                self.body = ""

            if "?" in cible:
                chemin, query = cible.split("?", 1)
            else:
                chemin, query = cible, ""

            self.path = chemin
            self.params = self.lire_parametres(query)

            if self.method == "POST" and self.body:
                self.params.update(self.lire_parametres(self.body))

            return True

        except Exception as e:
            if DEBUG:
                print("Erreur reception client :", e)
            self.fermer_par_rst()
            return False

    def send_response(self, contenu, type_contenu="text/html; charset=utf-8",
                      status="200 OK"):
        if self.client is None:
            return False
        try:
            if isinstance(contenu, str):
                body = contenu.encode("utf-8")
            else:
                body = contenu

            entete = (
                "HTTP/1.1 " + status + "\r\n"
                "Content-Type: " + type_contenu + "\r\n"
                "Content-Length: " + str(len(body)) + "\r\n"
                "Connection: close\r\n"
                "Cache-Control: no-store\r\n"
                "\r\n"
            ).encode("utf-8")

            echeance = utime.ticks_ms() + 3000
            ok = self._envoyer_tout(entete, echeance)
            if ok and body:
                ok = self._envoyer_tout(body, echeance)
            if not ok:
                if DEBUG:
                    print("Erreur envoi HTTP : timeout")
            return ok
        except Exception as e:
            if DEBUG:
                print("Erreur envoi HTTP :", e)
            return False

    def _envoyer_tout(self, donnees, echeance):
        poll = select.poll()
        poll.register(self.client, select.POLLOUT)
        vue = memoryview(donnees)
        total = len(donnees)
        envoye = 0
        while envoye < total:
            reste = utime.ticks_diff(echeance, utime.ticks_ms())
            if reste <= 0:
                return False
            attente = reste if reste < 100 else 100
            if not poll.poll(attente):
                continue
            try:
                octets = self.client.send(vue[envoye:envoye + 512])
                if octets:
                    envoye += octets
            except OSError as e:
                if e.args and e.args[0] == 11:
                    continue
                return False
        return True

    def send_json(self, donnees, status="200 OK"):
        try:
            if isinstance(donnees, (str, bytes)):
                return self.send_response(
                    donnees,
                    "application/json; charset=utf-8",
                    status
                )
            return self.send_response(
                ujson.dumps(donnees),
                "application/json; charset=utf-8",
                status
            )
        except Exception as e:
            if DEBUG:
                print("Erreur envoi JSON :", e)
            return False

    def send_html(self, page, status="200 OK"):
        return self.send_response(page, "text/html; charset=utf-8", status)

    def send_text(self, texte, status="200 OK"):
        return self.send_response(texte, "text/plain; charset=utf-8", status)

    def send_file(self, chemin, type_contenu="text/html; charset=utf-8",
                  status="200 OK"):
        if self.client is None:
            return False
        try:
            taille = os.stat(chemin)[6]
        except Exception:
            return False

        try:
            entete = (
                "HTTP/1.1 " + status + "\r\n"
                "Content-Type: " + type_contenu + "\r\n"
                "Content-Length: " + str(taille) + "\r\n"
                "Connection: close\r\n"
                "Cache-Control: no-store\r\n"
                "\r\n"
            ).encode("utf-8")
            echeance = utime.ticks_ms() + 4000
            if not self._envoyer_tout(entete, echeance):
                if DEBUG:
                    print("Erreur envoi fichier : timeout")
                return False
        except Exception as e:
            if DEBUG:
                print("Erreur envoi fichier :", e)
            return False

        try:
            with open(chemin, "rb") as fichier:
                while True:
                    morceau = fichier.read(512)
                    if not morceau:
                        break
                    if not self._envoyer_tout(morceau, echeance):
                        if DEBUG:
                            print("Erreur envoi fichier : timeout")
                        return False
        except Exception as e:
            if DEBUG:
                print("Erreur envoi fichier :", e)

        return True

    def envoyer_page(self, nom_fichier,
                     secours="<h1>Page indisponible</h1>"):
        if self.send_file(nom_fichier):
            return True
        return self.send_html(secours)


import socket
import ujson
import gc


class SERVER:

    def __init__(self):

        self.sta = None
        self.socketServer = None
        self.client = None
        self.client_ip = None
        self.client_data = ""
        self.client_reset = True

        self.html_page = ""
        self.web_data_DB = {}

        self.pending_variables = False
        self.locked = False

        # Valeurs par defaut
        self.default_values = {
            "Num_LED": 14,
            "Rouge": 0,
            "Vert": 0,
            "Bleu": 0,
            "Autorisation": 0
        }

        # Dernieres valeurs recues.
        # Elles restent disponibles entre les requetes HTTP.
        self.current_values = dict(self.default_values)


    # ---------------------------------------------
    # FERMETURE DES CONNEXIONS
    # ---------------------------------------------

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
        self.client_data = ""
        self.client_reset = True
        self.pending_variables = False
        self.locked = False


    def cleanup(self):

        self.closeClient(True)

        self._safe_close(self.socketServer)

        self.socketServer = None


    # ---------------------------------------------
    # DEMARRAGE DU SERVEUR
    # ---------------------------------------------

    def start(self, sta=None, ip="0.0.0.0", port=80):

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
            self.socketServer.listen(2)
            self.socketServer.settimeout(0.05)

            print("Serveur HTTP demarre sur", ip, port)

            return True

        except Exception as e:

            print("Erreur demarrage serveur :", e)

            self.cleanup()

            return False


    # ---------------------------------------------
    # RECEPTION D'UNE REQUETE HTTP
    # ---------------------------------------------

    def waitingClient(self):

        if self.socketServer is None:
            return False

        if self.client is not None:
            return True

        try:

            client, address = self.socketServer.accept()

            self.client = client
            self.client_ip = address[0]
            self.client_data = ""
            self.client_reset = False

            self.client.settimeout(1.0)

            data = b""

            while b"\r\n\r\n" not in data:

                try:
                    part = client.recv(512)

                except OSError:
                    break

                if not part:
                    break

                data += part

                if len(data) >= 4096:
                    break

            try:
                self.client_data = data.decode()

            except Exception:
                self.client_data = ""

            return True

        except OSError:

            # Aucun navigateur connecte
            return False

        except Exception as e:

            print("Erreur reception client :", e)

            self.closeClient(True)

            return False


    # ---------------------------------------------
    # ENVOI HTTP
    # ---------------------------------------------

    def sendHTTPSocket(self, data, type="html", status="200 OK"):

        if self.client is None:
            return False

        try:

            if isinstance(data, str):
                body = data.encode()

            else:
                body = data

            if type == "json":

                content_type = "application/json; charset=utf-8"

            elif type == "html":

                content_type = "text/html; charset=utf-8"

            else:

                content_type = "text/plain; charset=utf-8"


            header = (
                "HTTP/1.1 " + status + "\r\n"
                "Content-Type: " + content_type + "\r\n"
                "Content-Length: " + str(len(body)) + "\r\n"
                "Connection: close\r\n"
                "Cache-Control: no-store\r\n"
                "\r\n"
            ).encode()

            self.client.sendall(header)

            if body:
                self.client.sendall(body)

            return True

        except Exception as e:

            print("Erreur envoi HTTP :", e)

            return False


    # ---------------------------------------------
    # EXTRACTION DE LA LIGNE DE REQUETE
    # ---------------------------------------------

    def _get_request_path(self):

        if not self.client_data:
            return ""

        try:

            first_line = self.client_data.split("\r\n")[0]
            elements = first_line.split(" ")

            if len(elements) >= 2:
                return elements[1]

        except Exception:
            pass

        return ""


    # ---------------------------------------------
    # MISE A JOUR DES VALEURS
    # DEPUIS LE NAVIGATEUR
    # ---------------------------------------------

    def updateDataWithRequest(self):

        path = self._get_request_path()

        if not path:
            return

        if path.startswith("/"):
            path = path[1:]

        path = path.split("?")[0]

        if "=" not in path:
            return

        try:

            key, value = path.split("=", 1)

            if key not in self.default_values:
                return

            value = int(float(value))

            if key == "Num_LED":

                value = max(0, min(29, value))

            elif key == "Autorisation":

                value = max(0, min(1, value))

            else:

                value = max(0, min(255, value))


            # Mise a jour des valeurs du navigateur
            if self.client_ip not in self.web_data_DB:

                self.web_data_DB[self.client_ip] = dict(
                    self.default_values
                )

            self.web_data_DB[self.client_ip][key] = value

            # Memorisation globale de la derniere valeur recue
            self.current_values[key] = value

        except Exception as e:

            print("Erreur mise a jour curseur :", e)


    # ---------------------------------------------
    # MISE A JOUR DU SWITCH
    # ---------------------------------------------

    def updateSwitchState(self, element_id, value):

        if self.client_ip is not None:

            if self.client_ip not in self.web_data_DB:

                self.web_data_DB[self.client_ip] = dict(
                    self.default_values
                )

            self.web_data_DB[self.client_ip][element_id] = value

        self.current_values[element_id] = value


    # ---------------------------------------------
    # LECTURE D'UNE VALEUR
    # ---------------------------------------------

    def getValueById(self, element_id):

        if element_id not in self.default_values:
            return 0

        # Retourne toujours la derniere valeur memorisee,
        # meme lorsqu'aucun client HTTP n'est connecte.
        return self.current_values.get(
            element_id,
            self.default_values[element_id]
        )


    # ---------------------------------------------
    # TRAITEMENT DES REQUETES
    # ---------------------------------------------

    def manageSocket(self, cmd=None, variables=None):

        if self.client is None:
            return False

        path = self._get_request_path()


        # Demande de variables du navigateur
        if path.startswith("/requestVariables"):

            self.pending_variables = True

            return True


        # Modification d'un curseur ou du switch
        if "=" in path:

            self.updateDataWithRequest()

            self.sendHTTPSocket(
                "",
                "text",
                "204 No Content"
            )

            return True


        # Demande de la page principale
        if path == "/" or path.startswith("/?"):

            if self.html_page:

                self.sendHTTPSocket(
                    self.html_page,
                    "html",
                    "200 OK"
                )

            else:

                self.sendHTTPSocket(
                    "Page HTML non configuree",
                    "text",
                    "500 Internal Server Error"
                )

            return True


        # Favicon
        if path.startswith("/favicon.ico"):

            self.sendHTTPSocket(
                "",
                "text",
                "204 No Content"
            )

            return True


        # Requete inconnue
        self.sendHTTPSocket(
            "Not Found",
            "text",
            "404 Not Found"
        )

        return True


    # ---------------------------------------------
    # FONCTIONS UTILISEES PAR MAIN.PY
    # ---------------------------------------------

    def sendHtmlPage(self, wait=True):

        if self.client is not None:
            return

        if not self.waitingClient():
            return

        self.manageSocket()


    def sendVariables(self, variables):

        if self.client is None:
            return

        if not self.pending_variables:
            return

        try:

            payload = ujson.dumps(variables)

            self.sendHTTPSocket(
                payload,
                "json",
                "200 OK"
            )

        except Exception as e:

            print("Erreur envoi variables :", e)


    def getClientData(self, close=False):

        data = self.client_data

        if close:
            self.closeClient(True)

        return data


    def getClientIp(self):

        return self.client_ip


    def sendDataToClient(self, data):

        return self.sendHTTPSocket(data, "text")


    def addCodeIntoHtml(self, code, position=None):

        if code:

            self.html_page += str(code)

"""
Optifiny - launcher de juegos que optimiza la PC al jugar.
Interfaz: ui.html (pywebview). Actualizaciones: GitHub Releases.
"""

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

import psutil
import webview

# ====================================================================
VERSION = "1.1.0"
# Tu repositorio de GitHub ("usuario/repositorio"). Ver la guia.
GITHUB_REPO = "casaisignacio19-ops/Optifiny"
# ====================================================================

CONGELADO = getattr(sys, "frozen", False)          # True si es el .exe
if CONGELADO:
    CARPETA_DATOS = os.path.dirname(sys.executable)
    CARPETA_RECURSOS = getattr(sys, "_MEIPASS", CARPETA_DATOS)
else:
    CARPETA_DATOS = CARPETA_RECURSOS = os.path.dirname(os.path.abspath(__file__))

CONFIG = os.path.join(CARPETA_DATOS, "optifiny_config.json")
CARPETA_ICONOS = os.path.join(CARPETA_DATOS, "iconos")
UI = os.path.join(CARPETA_RECURSOS, "ui.html")
LOGO = os.path.join(CARPETA_RECURSOS, "logo.svg")

CONFIG_DEFECTO = {
    "juegos": [],
    "cerrar_apps": True,
    "apps_a_cerrar": [
        "Discord.exe", "WhatsApp.exe", "WhatsApp.Root.exe", "Photoshop.exe",
        "Creative Cloud.exe", "CCXProcess.exe", "Adobe Desktop Service.exe",
        "NVIDIA Overlay.exe", "EpicGamesLauncher.exe",
    ],
    "alto_rendimiento": True,
    "prioridad_alta": True,
    "reabrir_apps": True,
}
ALTO_RENDIMIENTO = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ------------------------------------------------------------ config
def cargar_config():
    if os.path.exists(CONFIG):
        try:
            with open(CONFIG, encoding="utf-8") as f:
                return {**CONFIG_DEFECTO, **json.load(f)}
        except (OSError, json.JSONDecodeError):
            pass
    return json.loads(json.dumps(CONFIG_DEFECTO))


def guardar_config(cfg):
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


# ------------------------------------------------------------ iconos de juegos
def _icono_png(ruta_exe):
    """Saca el icono mas grande del .exe y lo devuelve como PNG (bytes)."""
    # 1) icoextract: lee el icono original en alta resolucion
    try:
        from icoextract import IconExtractor
        from PIL import Image
        ico = Image.open(IconExtractor(ruta_exe).get_icon())
        tamanios = sorted(ico.info.get("sizes", [ico.size]), key=lambda s: s[0] * s[1])
        ico.size = tamanios[-1]
        img = ico.convert("RGBA")
        if img.width < 128:
            img = img.resize((128, 128), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()
    except Exception:
        pass
    # 2) Plan B: PowerShell (icono chico, pero funciona casi siempre)
    try:
        salida = os.path.join(tempfile.gettempdir(), "optifiny_icono.png")
        cmd = ("Add-Type -AssemblyName System.Drawing;"
               f"$i=[System.Drawing.Icon]::ExtractAssociatedIcon('{ruta_exe}');"
               f"$i.ToBitmap().Save('{salida}',[System.Drawing.Imaging.ImageFormat]::Png)")
        subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                       creationflags=SIN_VENTANA, timeout=15)
        with open(salida, "rb") as f:
            return f.read()
    except Exception:
        return None


def icono_de(ruta_exe):
    os.makedirs(CARPETA_ICONOS, exist_ok=True)
    clave = hashlib.md5(ruta_exe.lower().encode()).hexdigest()
    cache = os.path.join(CARPETA_ICONOS, clave + ".png")
    if not os.path.exists(cache):
        datos = _icono_png(ruta_exe) if os.path.exists(ruta_exe) else None
        if not datos:
            return None
        with open(cache, "wb") as f:
            f.write(datos)
    with open(cache, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


# ------------------------------------------------------------ actualizaciones
def _pedir(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "Optifiny/" + VERSION})
    return urllib.request.urlopen(req, timeout=timeout)


def hay_internet():
    for url in ("https://api.github.com", "https://www.google.com"):
        try:
            _pedir(url, timeout=4).close()
            return True
        except Exception:
            continue
    return False


def version_a_tupla(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


# ------------------------------------------------------------ optimizaciones
def plan_energia_actual():
    try:
        out = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True,
                             text=True, creationflags=SIN_VENTANA).stdout
        m = re.search(r"([0-9a-fA-F-]{36})", out)
        return m.group(1) if m else None
    except OSError:
        return None


def poner_plan_energia(guid):
    if guid:
        subprocess.run(["powercfg", "/setactive", guid], creationflags=SIN_VENTANA)


def cerrar_apps(nombres, log):
    nombres_min = {n.lower() for n in nombres}
    cerradas = {}
    for p in psutil.process_iter(["name", "exe"]):
        try:
            if p.info["name"] and p.info["name"].lower() in nombres_min:
                if p.info["exe"]:
                    cerradas[p.info["name"].lower()] = p.info["exe"]
                p.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    time.sleep(2)
    for n in cerradas:
        log(f"Cerrado: {n}", "warn")
    if not cerradas:
        log("No habia programas de fondo para cerrar.")
    return list(cerradas.values())


def reabrir_apps(rutas, log):
    for r in rutas:
        try:
            subprocess.Popen([r], cwd=os.path.dirname(r))
            log(f"Reabierto: {os.path.basename(r)}")
        except OSError:
            log(f"No pude reabrir: {os.path.basename(r)}", "error")


def buscar_proceso(nombre_exe, espera=30):
    limite = time.time() + espera
    while time.time() < limite:
        for p in psutil.process_iter(["name"]):
            if p.info["name"] and p.info["name"].lower() == nombre_exe.lower():
                return p
        time.sleep(1)
    return None


# ------------------------------------------------------------ API para la interfaz
class Api:
    def __init__(self):
        self._cfg = cargar_config()
        self._jugando = False
        self._ventana = None
        self._release = None

    def _js(self, funcion, *args):
        if self._ventana:
            datos = ", ".join(json.dumps(a, ensure_ascii=False) for a in args)
            self._ventana.evaluate_js(f"{funcion}({datos})")

    def _log(self, texto, tipo="info"):
        self._js("addLog", time.strftime("%H:%M:%S"), texto, tipo)

    # --- general
    def get_config(self):
        return self._cfg

    def get_info(self):
        logo = ""
        if os.path.exists(LOGO):
            with open(LOGO, "rb") as f:
                logo = "data:image/svg+xml;base64," + base64.b64encode(f.read()).decode()
        return {"version": VERSION, "logo": logo}

    def get_icon(self, ruta):
        try:
            return icono_de(ruta)
        except Exception:
            return None

    def stats(self):
        mem = psutil.virtual_memory()
        return {"cpu": psutil.cpu_percent(), "ram": mem.percent,
                "ram_usada": round(mem.used / 1024 ** 3, 1), "ram_total": round(mem.total / 1024 ** 3, 1)}

    # --- juegos
    def pick_exe(self):
        tipo = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        res = self._ventana.create_file_dialog(tipo, file_types=("Programas (*.exe)", "Todos (*.*)"))
        if not res:
            return None
        ruta = res[0] if isinstance(res, (list, tuple)) else res
        return {"ruta": ruta, "nombre": os.path.splitext(os.path.basename(ruta))[0]}

    def add_game(self, nombre, ruta):
        self._cfg["juegos"].append({"nombre": nombre, "ruta": ruta})
        guardar_config(self._cfg)
        self._log(f"Agregado: {nombre}", "ok")
        return self._cfg

    def remove_game(self, i):
        j = self._cfg["juegos"].pop(i)
        guardar_config(self._cfg)
        self._log(f"Quitado: {j['nombre']}")
        return self._cfg

    def set_option(self, clave, valor):
        if clave in ("cerrar_apps", "alto_rendimiento", "prioridad_alta", "reabrir_apps"):
            self._cfg[clave] = bool(valor)
            guardar_config(self._cfg)

    def set_apps(self, texto):
        self._cfg["apps_a_cerrar"] = [l.strip() for l in texto.splitlines() if l.strip()]
        guardar_config(self._cfg)
        self._log("Lista de programas a cerrar actualizada.", "ok")

    # --- actualizaciones
    def check_update(self):
        """Devuelve {online, nueva, version, notas}. Necesita internet."""
        if not hay_internet():
            return {"online": False, "nueva": False}
        if "TU_USUARIO" in GITHUB_REPO:
            return {"online": True, "nueva": False, "sin_repo": True}
        try:
            with _pedir(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest") as r:
                rel = json.load(r)
        except Exception:
            return {"online": True, "nueva": False, "error": True}
        version = rel.get("tag_name", "0")
        if version_a_tupla(version) > version_a_tupla(VERSION):
            self._release = rel
            return {"online": True, "nueva": True, "version": version,
                    "notas": (rel.get("body") or "").strip()[:600]}
        return {"online": True, "nueva": False}

    def do_update(self):
        if not self._release:
            return False
        threading.Thread(target=self._actualizar, daemon=True).start()
        return True

    def _descargar(self, url, destino, desde, hasta):
        with _pedir(url, timeout=30) as r, open(destino, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            hecho = 0
            while True:
                bloque = r.read(64 * 1024)
                if not bloque:
                    break
                f.write(bloque)
                hecho += len(bloque)
                if total:
                    self._js("setUpdateProgress", desde + (hasta - desde) * hecho / total)

    def _actualizar(self):
        rel = self._release
        tag = rel["tag_name"]
        try:
            if CONGELADO:
                # Version .exe: bajamos el Optifiny.exe nuevo del release
                asset = next((a for a in rel.get("assets", []) if a["name"].lower().endswith(".exe")), None)
                if not asset:
                    raise RuntimeError("El release no tiene un .exe")
                exe_actual = sys.executable
                nuevo = exe_actual + ".nuevo"
                self._descargar(asset["browser_download_url"], nuevo, 0, 100)
                bat = os.path.join(tempfile.gettempdir(), "optifiny_actualizar.bat")
                with open(bat, "w", encoding="utf-8") as f:
                    f.write(f'@echo off\r\ntimeout /t 2 /nobreak >nul\r\n'
                            f'move /y "{nuevo}" "{exe_actual}" >nul\r\n'
                            f'start "" "{exe_actual}"\r\ndel "%~f0"\r\n')
                subprocess.Popen(["cmd", "/c", bat], creationflags=SIN_VENTANA)
            else:
                # Version .py: bajamos los archivos del repositorio en esa version
                archivos = ["Optifiny.py", "ui.html", "logo.svg"]
                for n, nombre in enumerate(archivos):
                    url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{tag}/{nombre}"
                    destino = os.path.join(CARPETA_DATOS, nombre)
                    self._descargar(url, destino + ".nuevo",
                                    100 * n / len(archivos), 100 * (n + 1) / len(archivos))
                for nombre in archivos:
                    destino = os.path.join(CARPETA_DATOS, nombre)
                    os.replace(destino + ".nuevo", destino)
                subprocess.Popen([sys.executable, os.path.join(CARPETA_DATOS, "Optifiny.py")],
                                 cwd=CARPETA_DATOS)
            self._js("setUpdateProgress", 100)
            time.sleep(0.8)
            self._ventana.destroy()
        except Exception as e:
            self._js("updateError", str(e))

    # --- ventana
    def minimize(self):
        self._ventana.minimize()

    def close(self):
        self._ventana.destroy()

    # --- jugar
    def play(self, i):
        if self._jugando:
            return False
        juego = self._cfg["juegos"][i]
        if not os.path.exists(juego["ruta"]):
            self._log(f"No encuentro el juego: {juego['ruta']}", "error")
            return False
        self._jugando = True
        threading.Thread(target=self._sesion, args=(juego,), daemon=True).start()
        return True

    def _sesion(self, juego):
        plan_anterior = None
        cerradas = []
        try:
            self._log(f"Preparando {juego['nombre']}...", "accent")
            if self._cfg["cerrar_apps"]:
                cerradas = cerrar_apps(self._cfg["apps_a_cerrar"], self._log)
            if self._cfg["alto_rendimiento"]:
                plan_anterior = plan_energia_actual()
                poner_plan_energia(ALTO_RENDIMIENTO)
                self._log("Energia: alto rendimiento.", "ok")

            ruta = juego["ruta"]
            subprocess.Popen([ruta], cwd=os.path.dirname(ruta))
            self._log("Abriendo el juego...")

            proc = buscar_proceso(os.path.basename(ruta))
            if proc is None:
                self._log("No pude seguir al juego (quizas lo abrio Steam/Epic).", "warn")
                return
            if self._cfg["prioridad_alta"]:
                try:
                    proc.nice(psutil.HIGH_PRIORITY_CLASS)
                    self._log("Prioridad alta aplicada.", "ok")
                except (psutil.AccessDenied, psutil.NoSuchProcess):
                    self._log("No pude subir la prioridad (abrilo como administrador).", "warn")

            self._js("setPlaying", True, juego["nombre"])
            self._log("¡A jugar! Cuando cierres el juego, restauro todo.", "accent")
            proc.wait()
            self._log("Juego cerrado.")
        finally:
            if plan_anterior:
                poner_plan_energia(plan_anterior)
                self._log("Plan de energia restaurado.", "ok")
            if cerradas and self._cfg["reabrir_apps"]:
                reabrir_apps(cerradas, self._log)
            self._jugando = False
            self._js("setPlaying", False, "")


if __name__ == "__main__":
    api = Api()
    with open(UI, encoding="utf-8") as f:
        html = f.read()
    api._ventana = webview.create_window(
        "Optifiny", html=html, js_api=api, width=1080, height=680, min_size=(900, 580),
        frameless=True, easy_drag=False, background_color="#060a17")
    webview.start()

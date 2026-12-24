"""
Optifiny - launcher de juegos que optimiza la PC al jugar.
Interfaz: ui.html (pywebview). Actualizaciones: GitHub Releases.
"""

import base64
import ctypes
from ctypes import wintypes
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
import urllib.request

import psutil
import webview

try:
    import winreg
except ImportError:          # (solo para probar fuera de Windows)
    winreg = None

# ====================================================================
VERSION = "1.5.0"
GITHUB_REPO = "opf-opt/Optifiny"
# ====================================================================

CONGELADO = getattr(sys, "frozen", False)
if CONGELADO:
    CARPETA_DATOS = os.path.dirname(sys.executable)
    CARPETA_RECURSOS = getattr(sys, "_MEIPASS", CARPETA_DATOS)
else:
    CARPETA_DATOS = CARPETA_RECURSOS = os.path.dirname(os.path.abspath(__file__))

CONFIG = os.path.join(CARPETA_DATOS, "optifiny_config.json")
CARPETA_ICONOS = os.path.join(CARPETA_DATOS, "iconos")
UI = os.path.join(CARPETA_RECURSOS, "ui.html")
LOGO = os.path.join(CARPETA_RECURSOS, "logo.svg")
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ALTO_RENDIMIENTO = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"

def entorno_limpio():
    """Variables de entorno SIN las internas de PyInstaller.
    Si un programa que abrimos las hereda (por ejemplo el Optifiny nuevo al actualizar),
    busca sus archivos en la carpeta temporal de este proceso, que se borra al cerrar,
    y falla con 'Failed to load Python DLL'."""
    env = {k: v for k, v in os.environ.items()
           if not (k.startswith("_PYI") or k.startswith("_MEI") or k == "_MEIPASS2")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    if CONGELADO and getattr(sys, "_MEIPASS", None):
        # sacar la carpeta temporal del PATH
        env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                      if os.path.normcase(sys._MEIPASS) not in os.path.normcase(p))
    return env


CONFIG_DEFECTO = {
    "juegos": [],
    "apps_a_cerrar": ["Discord.exe", "WhatsApp.exe", "WhatsApp.Root.exe", "Photoshop.exe",
                      "Creative Cloud.exe", "CCXProcess.exe", "Adobe Desktop Service.exe",
                      "NVIDIA Overlay.exe"],
    "cierre_inteligente": True,     # cerrar apps solo si falta RAM
    "limite_ram": 70,               # % de RAM a partir del cual cierra
    "alto_rendimiento": True,
    "prioridad": True,              # prioridad "por encima de lo normal" (NO alta)
    "gpu_dedicada": True,
    "reabrir_apps": True,
    "orden": "mas_jugados",
    # 1.4.0
    "idioma": "",                   # "" = todavia no detectado
    "tema": "azul",
    "efectos": True,                # fondo animado y vidrio
    "animaciones": True,
    "modo_suave": True,             # bajar prioridad de apps de fondo en vez de cerrarlas
    "proteger_llamadas": True,      # nunca tocar apps que estan usando el microfono
    "minimizar_al_jugar": True,
    "auto_update": True,
    # 1.5.0
    "acelerar_al_jugar": True,      # liberar RAM (como PC Manager) antes de abrir el juego
    "esperar_mando": True,          # si el juego usa mando y no hay ninguno, esperar a que lo conectes
    "reiniciar_con_mando": "preguntar",   # "preguntar" | "auto" | "no"
    "mando_principal": "",
}
OPCIONES_BOOL = {"cierre_inteligente", "alto_rendimiento", "prioridad", "gpu_dedicada", "reabrir_apps",
                 "efectos", "animaciones", "modo_suave", "proteger_llamadas", "minimizar_al_jugar",
                 "auto_update", "acelerar_al_jugar", "esperar_mando"}
OPCIONES_TEXTO = {"orden": ("mas_jugados", "recientes", "az"), "idioma": ("es", "en"),
                  "tema": ("azul", "violeta", "esmeralda", "carmesi", "grafito"),
                  "reiniciar_con_mando": ("preguntar", "auto", "no")}

# Launchers que los juegos necesitan: nunca se cierran
LAUNCHERS = {"epicgameslauncher.exe", "epicwebhelper.exe", "steam.exe", "steamwebhelper.exe",
             "steamservice.exe", "eadesktop.exe", "ubisoftconnect.exe", "battle.net.exe",
             "riotclientservices.exe"}
# Procesos de Windows y de Optifiny que nunca se tocan ni se sugieren
PROTEGIDOS = LAUNCHERS | {
    "system", "system idle process", "registry", "memory compression", "smss.exe", "csrss.exe",
    "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "svchost.exe", "dwm.exe",
    "explorer.exe", "fontdrvhost.exe", "sihost.exe", "ctfmon.exe", "runtimebroker.exe",
    "searchhost.exe", "searchindexer.exe", "startmenuexperiencehost.exe",
    "shellexperiencehost.exe", "textinputhost.exe", "conhost.exe", "audiodg.exe",
    "msmpeng.exe", "nissrv.exe", "securityhealthservice.exe", "securityhealthsystray.exe",
    "taskmgr.exe", "dllhost.exe", "wmiprvse.exe", "spoolsv.exe", "lockapp.exe",
    "applicationframehost.exe", "systemsettings.exe", "nvcontainer.exe", "nvdisplay.container.exe",
    "python.exe", "pythonw.exe", "optifiny.exe", "msedgewebview2.exe", "cmd.exe", "powershell.exe",
}


# ------------------------------------------------------------ config
def cargar_config():
    cfg = json.loads(json.dumps(CONFIG_DEFECTO))
    if os.path.exists(CONFIG):
        try:
            with open(CONFIG, encoding="utf-8") as f:
                cfg.update(json.load(f))
        except (OSError, json.JSONDecodeError):
            pass
    cfg["apps_a_cerrar"] = [a for a in cfg["apps_a_cerrar"] if a.lower() not in LAUNCHERS]
    vistos, limpios = set(), []
    for j in cfg["juegos"]:
        c = os.path.normcase(os.path.normpath(j["ruta"]))
        if c in vistos:
            continue
        vistos.add(c)
        limpios.append(j)
    cfg["juegos"] = limpios
    for j in cfg["juegos"]:
        j.setdefault("segundos", 0)
        j.setdefault("veces", 0)
        j.setdefault("ultima", 0)
        j.setdefault("usa_mando", usa_mando_por_defecto(j["nombre"], j["ruta"]))
    return cfg


def usa_mando_por_defecto(nombre, ruta):
    t = (nombre + " " + ruta).lower()
    return any(k in t for k in ("rocket", "fifa", "fc 2", "fc2", "efootball", "forza", "nba 2k", "mortal kombat",
                                "street fighter", "tekken", "need for speed", "crash", "sonic", "cuphead"))


def guardar_config(cfg):
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


# ------------------------------------------------------------ iconos
def _icono_png(ruta_exe):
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
    try:
        salida = os.path.join(tempfile.gettempdir(), "optifiny_icono.png")
        cmd = ("Add-Type -AssemblyName System.Drawing;"
               f"$i=[System.Drawing.Icon]::ExtractAssociatedIcon('{ruta_exe}');"
               f"$i.ToBitmap().Save('{salida}',[System.Drawing.Imaging.ImageFormat]::Png)")
        subprocess.run(["powershell", "-NoProfile", "-Command", cmd], creationflags=SIN_VENTANA, timeout=15)
        with open(salida, "rb") as f:
            return f.read()
    except Exception:
        return None


def icono_de(ruta_exe):
    os.makedirs(CARPETA_ICONOS, exist_ok=True)
    cache = os.path.join(CARPETA_ICONOS, hashlib.md5(ruta_exe.lower().encode()).hexdigest() + ".png")
    if not os.path.exists(cache):
        datos = _icono_png(ruta_exe) if os.path.exists(ruta_exe) else None
        if not datos:
            return None
        with open(cache, "wb") as f:
            f.write(datos)
    with open(cache, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


# ------------------------------------------------------------ Epic / Steam
def _dentro(ruta, carpeta):
    try:
        a, b = os.path.normcase(os.path.abspath(ruta)), os.path.normcase(os.path.abspath(carpeta))
        return os.path.commonpath([a, b]) == b
    except ValueError:
        return False


def manifiestos_epic():
    base = os.environ.get("PROGRAMDATA") or r"C:\ProgramData"
    carpeta = os.path.join(base, "Epic", "EpicGamesLauncher", "Data", "Manifests")
    res = []
    # Fuente 2: LauncherInstalled.dat (Epic lo usa aunque falten los .item)
    dat = os.path.join(base, "Epic", "UnrealEngineLauncher", "LauncherInstalled.dat")
    if os.path.exists(dat):
        try:
            with open(dat, encoding="utf-8-sig") as f:
                for e in json.load(f).get("InstallationList", []):
                    if e.get("InstallLocation") and e.get("AppName"):
                        res.append({"InstallLocation": e["InstallLocation"], "AppName": e["AppName"]})
        except (OSError, ValueError):
            pass
    if os.path.isdir(carpeta):
        for archivo in os.listdir(carpeta):
            if archivo.endswith(".item"):
                try:
                    with open(os.path.join(carpeta, archivo), encoding="utf-8-sig") as f:
                        res.append(json.load(f))
                except (OSError, ValueError):
                    pass
    return res


_cache_egstore = None


def juegos_egstore():
    """Fuente 3: cada juego de Epic tiene una carpeta oculta '.egstore' con un .mancpn (AppName).
    Se buscan en la raiz de cada disco y en las carpetas tipicas de Epic."""
    global _cache_egstore
    if _cache_egstore is not None:
        return _cache_egstore
    candidatos = []
    for letra in "CDEFGHIJ":
        raiz = f"{letra}:\\"
        if not os.path.isdir(raiz):
            continue
        bases = [raiz, os.path.join(raiz, "Epic Games"), os.path.join(raiz, "Games"),
                 os.path.join(raiz, "Juegos"), os.path.join(raiz, "Program Files", "Epic Games"),
                 os.path.join(raiz, "Program Files (x86)", "Epic Games")]
        for base in bases:
            try:
                for nombre in os.listdir(base):
                    carpeta = os.path.join(base, nombre)
                    if os.path.isdir(os.path.join(carpeta, ".egstore")):
                        candidatos.append(carpeta)
            except OSError:
                continue
    res = []
    for carpeta in dict.fromkeys(candidatos):
        app = None
        try:
            for a in os.listdir(os.path.join(carpeta, ".egstore")):
                if a.lower().endswith(".mancpn"):
                    with open(os.path.join(carpeta, ".egstore", a), encoding="utf-8-sig") as f:
                        app = json.load(f).get("AppName")
                    break
        except (OSError, ValueError):
            pass
        if app:
            res.append({"InstallLocation": carpeta, "AppName": app})
    _cache_egstore = res
    return res


def url_epic(ruta_exe):
    for m in manifiestos_epic() + juegos_egstore():
        if m.get("InstallLocation") and _dentro(ruta_exe, m["InstallLocation"]):
            return f"com.epicgames.launcher://apps/{m['AppName']}?action=launch&silent=true"
    return None


def bibliotecas_steam():
    rutas = []
    if winreg:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                base = winreg.QueryValueEx(k, "SteamPath")[0].replace("/", "\\")
                rutas.append(os.path.join(base, "steamapps"))
                vdf = os.path.join(base, "steamapps", "libraryfolders.vdf")
                if os.path.exists(vdf):
                    with open(vdf, encoding="utf-8", errors="ignore") as f:
                        for p in re.findall(r'"path"\s+"([^"]+)"', f.read()):
                            rutas.append(os.path.join(p.replace("\\\\", "\\"), "steamapps"))
        except OSError:
            pass
    unicas = {}
    for r in rutas:
        if os.path.isdir(r):
            unicas.setdefault(os.path.normcase(os.path.normpath(r)), os.path.normpath(r))
    return list(unicas.values())


def url_steam(ruta_exe):
    partes = os.path.normcase(ruta_exe).split(os.sep)
    if "steamapps" not in partes or "common" not in partes:
        return None
    i = partes.index("steamapps")
    trozos = ruta_exe.split(os.sep)
    steamapps, carpeta_juego = os.sep.join(trozos[: i + 1]), (trozos[i + 2] if len(trozos) > i + 2 else "")
    try:
        for archivo in os.listdir(steamapps):
            if archivo.startswith("appmanifest_") and archivo.endswith(".acf"):
                with open(os.path.join(steamapps, archivo), encoding="utf-8", errors="ignore") as f:
                    texto = f.read()
                m = re.search(r'"installdir"\s+"([^"]+)"', texto)
                if m and m.group(1).lower() == carpeta_juego.lower():
                    return "steam://rungameid/" + re.search(r'"appid"\s+"(\d+)"', texto).group(1)
    except (OSError, AttributeError):
        pass
    return None


def exe_principal(carpeta):
    """Adivina el .exe del juego: el mas grande (sin instaladores ni crash reporters)."""
    malos = ("unins", "setup", "crash", "report", "redist", "vc_", "dxsetup", "launcherhelper", "ue4prereq")
    mejor, tam = None, 0
    for raiz, _, archivos in os.walk(carpeta):
        if raiz.count(os.sep) - carpeta.count(os.sep) > 3:
            continue
        for a in archivos:
            if a.lower().endswith(".exe") and not any(m in a.lower() for m in malos):
                try:
                    t = os.path.getsize(os.path.join(raiz, a))
                except OSError:
                    continue
                if t > tam:
                    mejor, tam = os.path.join(raiz, a), t
    return mejor


def nombre_lindo(exe):
    """RocketLeague.exe -> Rocket League"""
    base = os.path.splitext(os.path.basename(exe))[0]
    base = re.sub(r"[-_]?(Win64|Shipping|x64|Win32)", "", base, flags=re.I)
    base = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base).replace("_", " ").strip()
    return base or os.path.basename(exe)


def detectar_juegos():
    encontrados = []
    global _cache_egstore
    _cache_egstore = None
    for m in manifiestos_epic() + juegos_egstore():
        loc = m.get("InstallLocation")
        if not loc or not os.path.isdir(loc):
            continue
        exe = os.path.normpath(os.path.join(loc, m.get("LaunchExecutable") or ""))
        if not (os.path.isfile(exe) and exe.lower().endswith(".exe")):
            exe = exe_principal(loc)
        if exe and not any(os.path.normcase(e["ruta"]) == os.path.normcase(exe) for e in encontrados):
            nombre = m.get("DisplayName") or nombre_lindo(exe)
            encontrados.append({"nombre": nombre, "ruta": exe, "tienda": "Epic"})
    for steamapps in bibliotecas_steam():
        for archivo in os.listdir(steamapps):
            if not (archivo.startswith("appmanifest_") and archivo.endswith(".acf")):
                continue
            try:
                with open(os.path.join(steamapps, archivo), encoding="utf-8", errors="ignore") as f:
                    texto = f.read()
                nombre = re.search(r'"name"\s+"([^"]+)"', texto).group(1)
                carpeta = os.path.join(steamapps, "common", re.search(r'"installdir"\s+"([^"]+)"', texto).group(1))
            except (OSError, AttributeError):
                continue
            if "steamworks" in nombre.lower() or "redistributable" in nombre.lower():
                continue
            exe = exe_principal(carpeta) if os.path.isdir(carpeta) else None
            if exe:
                encontrados.append({"nombre": nombre, "ruta": exe, "tienda": "Steam"})
    return encontrados


# ------------------------------------------------------------ analisis de la PC
def analizar_apps():
    """Agrupa los procesos por nombre y devuelve cuanta RAM usa cada programa."""
    grupos = {}
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            nombre = p.info["name"] or ""
            if nombre.lower() in PROTEGIDOS or p.pid == os.getpid() or not p.info["memory_info"]:
                continue
            g = grupos.setdefault(nombre.lower(), {"nombre": nombre, "mb": 0, "procesos": 0})
            g["mb"] += p.info["memory_info"].rss / 1024 ** 2
            g["procesos"] += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    lista = sorted(grupos.values(), key=lambda g: g["mb"], reverse=True)
    for g in lista:
        g["mb"] = round(g["mb"])
        g["sugerida"] = g["mb"] >= 150
    return [g for g in lista if g["mb"] >= 40][:25]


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


def preferir_gpu_dedicada(ruta_exe):
    """Le dice a Windows que use la placa de video potente para este juego (como en Configuracion > Graficos)."""
    if not winreg:
        return False
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\DirectX\UserGpuPreferences") as k:
            winreg.SetValueEx(k, ruta_exe, 0, winreg.REG_SZ, "GpuPreference=2;")
        return True
    except OSError:
        return False


def apps_en_llamada():
    """Programas que estan usando el microfono AHORA (llamadas de Discord, WhatsApp, etc.).
    Windows lo anota en el registro: si 'LastUsedTimeStop' es 0, el micro esta en uso."""
    en_uso = set()
    if not winreg:
        return en_uso
    raiz = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"

    def revisar(ruta_clave, nombre):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ruta_clave) as k:
                if winreg.QueryValueEx(k, "LastUsedTimeStop")[0] == 0:
                    en_uso.add(nombre.lower())
        except OSError:
            pass

    for sub in ("", "NonPackaged"):
        ruta = raiz + ("\\" + sub if sub else "")
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ruta) as k:
                i = 0
                while True:
                    try:
                        nombre = winreg.EnumKey(k, i)
                    except OSError:
                        break
                    i += 1
                    if nombre == "NonPackaged":
                        continue
                    # NonPackaged: C:#Program Files#Discord#Discord.exe  -> discord.exe
                    # Packaged:    5319275A.WhatsAppDesktop_cv1g1g...   -> se compara con la ruta del proceso
                    revisar(ruta + "\\" + nombre, nombre.replace("#", "\\") if sub else nombre)
        except OSError:
            pass
    return en_uso


def _en_llamada(proc_exe, en_uso):
    if not proc_exe or not en_uso:
        return False
    exe = proc_exe.lower()
    nombre = os.path.basename(exe)
    carpeta = os.path.dirname(exe)
    for u in en_uso:
        if u == exe or os.path.basename(u) == nombre or u in exe:
            return True
        # Discord abre varios procesos en la misma carpeta: si uno usa el micro, se protegen todos
        if "\\" in u and os.path.dirname(u) == carpeta:
            return True
    return False


def _procesos_de(nombres):
    nombres_min = {n.lower() for n in nombres}
    for p in psutil.process_iter(["name", "exe"]):
        nombre = (p.info["name"] or "").lower()
        if nombre in nombres_min and nombre not in PROTEGIDOS:
            yield p, nombre


def cerrar_apps(nombres, log, proteger):
    """Cierra de a uno y despacio (para no trabar el disco). Nunca cierra una llamada."""
    en_uso = apps_en_llamada() if proteger else set()
    cerradas, salvadas = {}, set()
    for p, nombre in _procesos_de(nombres):
        try:
            if _en_llamada(p.info["exe"], en_uso):
                salvadas.add(nombre)
                continue
            if p.info["exe"] and nombre not in cerradas:
                cerradas[nombre] = p.info["exe"]
            p.terminate()
            time.sleep(0.15)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    for n in salvadas:
        log(f"{n} esta en una llamada: no lo toco.", f"{n} is in a call: leaving it alone.", "ok")
    for n in cerradas:
        log(f"Cerrado: {n}", f"Closed: {n}", "warn")
    if cerradas:
        time.sleep(1.5)
    return list(cerradas.values())


def bajar_prioridad(nombres, log, proteger):
    """Modo suave: no cierra nada, solo hace que las apps de fondo le cedan el procesador al juego."""
    en_uso = apps_en_llamada() if proteger else set()
    cambiados, tocados = [], set()
    for p, nombre in _procesos_de(nombres):
        try:
            if _en_llamada(p.info["exe"], en_uso):
                continue
            anterior = p.nice()
            if anterior == psutil.NORMAL_PRIORITY_CLASS:
                p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                cambiados.append((p, anterior))
                tocados.add(nombre)
        except (psutil.NoSuchProcess, psutil.AccessDenied, AttributeError):
            pass
    if tocados:
        log(f"Modo suave: {', '.join(sorted(tocados))} ceden el procesador al juego.",
            f"Soft mode: {', '.join(sorted(tocados))} now yield the CPU to the game.", "ok")
    return cambiados


def restaurar_prioridad(cambiados):
    for p, anterior in cambiados:
        try:
            p.nice(anterior)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass


def reabrir_apps(rutas, log):
    for r in rutas:
        try:
            subprocess.Popen([r], cwd=os.path.dirname(r), env=entorno_limpio())
            log(f"Reabierto: {os.path.basename(r)}", f"Reopened: {os.path.basename(r)}")
            time.sleep(0.5)
        except OSError:
            log(f"No pude reabrir: {os.path.basename(r)}", f"Could not reopen: {os.path.basename(r)}", "error")


def buscar_proceso(nombre_exe, espera):
    limite = time.time() + espera
    while time.time() < limite:
        for p in psutil.process_iter(["name"]):
            if p.info["name"] and p.info["name"].lower() == nombre_exe.lower():
                return p
        time.sleep(1)
    return None


# ------------------------------------------------------------ actualizaciones
def _pedir(url, timeout=8):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Optifiny/" + VERSION}),
                                  timeout=timeout)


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


# ------------------------------------------------------------ ACELERAR (liberar RAM como PC Manager)
def _es_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def liberar_ram(excluir_pids=(), proteger_llamadas=True):
    """Le pide a cada programa que devuelva la memoria que no esta usando (EmptyWorkingSet),
    lo mismo que hace el boton de 'impulso' de Microsoft PC Manager. No cierra nada.
    Lo que un programa necesite de nuevo, Windows se lo devuelve solo."""
    antes = psutil.virtual_memory()
    if os.name != "nt":
        return {"antes": antes.percent, "despues": antes.percent, "liberado_mb": 0, "procesos": 0}
    k32 = ctypes.windll.kernel32
    try:
        vaciar = ctypes.windll.psapi.EmptyWorkingSet
    except AttributeError:
        vaciar = k32.K32EmptyWorkingSet
    k32.OpenProcess.restype = wintypes.HANDLE
    en_llamada = apps_en_llamada() if proteger_llamadas else set()
    excluir = set(excluir_pids)
    n = 0
    for p in psutil.process_iter(["pid", "name", "exe"]):
        try:
            if p.info["pid"] in excluir or p.info["pid"] <= 4:
                continue
            nombre = (p.info["name"] or "").lower()
            if nombre in ("system", "registry", "memory compression", "audiodg.exe", "dwm.exe", "csrss.exe"):
                continue   # tocar estos puede dar micro-cortes de audio o video
            if en_llamada and _en_llamada(p.info["exe"] or "", en_llamada):
                continue   # nunca molestar a Discord/WhatsApp si estan en llamada
            h = k32.OpenProcess(0x1000 | 0x0100, False, p.info["pid"])   # QUERY_LIMITED | SET_QUOTA
            if not h:
                continue
            if vaciar(h):
                n += 1
            k32.CloseHandle(h)
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
    time.sleep(1.2)   # darle tiempo a Windows a acomodar
    despues = psutil.virtual_memory()
    liberado = max(0, (antes.total - antes.available) - (despues.total - despues.available))
    return {"antes": antes.percent, "despues": despues.percent,
            "liberado_mb": int(liberado / 1024 ** 2), "procesos": n}


def limpiar_temporales():
    """Borra archivos temporales de mas de 1 dia (los que estan en uso se saltean solos)."""
    carpetas = {tempfile.gettempdir()}
    if os.name == "nt":
        carpetas.add(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Temp"))
    limite, borrado = time.time() - 86400, 0
    for base in carpetas:
        for raiz, dirs, archivos in os.walk(base, topdown=False):
            for a in archivos:
                ruta = os.path.join(raiz, a)
                try:
                    st = os.stat(ruta)
                    if st.st_mtime < limite:
                        os.remove(ruta)
                        borrado += st.st_size
                except OSError:
                    pass
            for d in dirs:
                try:
                    os.rmdir(os.path.join(raiz, d))   # solo si quedo vacia
                except OSError:
                    pass
    return int(borrado / 1024 ** 2)


# ------------------------------------------------------------ MANDOS
class _XInputState(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wintypes.DWORD), ("wButtons", wintypes.WORD), ("bLeftTrigger", ctypes.c_ubyte),
                ("bRightTrigger", ctypes.c_ubyte), ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short),
                ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short)]


class _XInputBattery(ctypes.Structure):
    _fields_ = [("BatteryType", ctypes.c_ubyte), ("BatteryLevel", ctypes.c_ubyte)]


class _JoyCaps(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("szPname", ctypes.c_wchar * 32)] + \
               [(n, wintypes.UINT) for n in ("wXmin", "wXmax", "wYmin", "wYmax", "wZmin", "wZmax", "wNumButtons",
                                             "wPeriodMin", "wPeriodMax", "wRmin", "wRmax", "wUmin", "wUmax",
                                             "wVmin", "wVmax", "wCaps", "wMaxAxes", "wNumAxes", "wMaxButtons")] + \
               [("szRegKey", ctypes.c_wchar * 32), ("szOEMVxD", ctypes.c_wchar * 260)]


class _JoyInfoEx(ctypes.Structure):
    _fields_ = [(n, wintypes.DWORD) for n in ("dwSize", "dwFlags", "dwXpos", "dwYpos", "dwZpos", "dwRpos", "dwUpos",
                                              "dwVpos", "dwButtons", "dwButtonNumber", "dwPOV", "dwReserved1",
                                              "dwReserved2")]


_xinput = None


def _xi():
    global _xinput
    if _xinput is None:
        _xinput = False
        for dll in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
            try:
                _xinput = getattr(ctypes.windll, dll)
                break
            except (OSError, AttributeError):
                continue
    return _xinput


def _nombre_mando(n):
    b = n.lower()
    if "wireless controller" in b or "dualsense" in b or "dualshock" in b:
        return "Mando de PlayStation"
    if "pro controller" in b:
        return "Mando Pro de Nintendo"
    if "xbox" in b or "xinput" in b:
        return "Mando de Xbox"
    return n.strip() or "Mando"


def listar_mandos():
    """Mandos conectados ahora: los de tipo Xbox (XInput) y los demas (PlayStation, Nintendo, genericos)."""
    mandos = []
    if os.name != "nt":
        return mandos
    xi = _xi()
    if xi:
        for i in range(4):
            st = _XInputState()
            if xi.XInputGetState(i, ctypes.byref(st)) == 0:
                bat = None
                try:
                    b = _XInputBattery()
                    if xi.XInputGetBatteryInformation(i, 0, ctypes.byref(b)) == 0 and b.BatteryType not in (0, 1):
                        bat = int(b.BatteryLevel) * 33 + 1    # 0..3 -> 1..100
                except AttributeError:
                    pass
                mandos.append({"id": f"xbox{i + 1}", "nombre": f"Mando de Xbox {i + 1}", "tipo": "XInput",
                               "bateria": bat, "cable": bat is None})
    try:
        mm = ctypes.windll.winmm
        mm.joyConfigChanged(0)          # que Windows vuelva a mirar los mandos (si no, recuerda los viejos)
        for j in range(16):
            caps = _JoyCaps()
            if mm.joyGetDevCapsW(j, ctypes.byref(caps), ctypes.sizeof(caps)) != 0:
                continue
            info = _JoyInfoEx(); info.dwSize = ctypes.sizeof(info); info.dwFlags = 0xFF
            if mm.joyGetPosEx(j, ctypes.byref(info)) != 0:
                continue                # no esta enchufado
            nombre = caps.szPname
            if xi and ("xbox" in nombre.lower() or "xinput" in nombre.lower()):
                continue                # ya lo contamos arriba
            mandos.append({"id": f"{nombre}#{j}", "nombre": _nombre_mando(nombre), "tipo": nombre.strip(),
                           "bateria": None, "cable": None})
    except (OSError, AttributeError):
        pass
    return mandos


def abrir_panel_mandos():
    subprocess.Popen(["control", "joy.cpl"], env=entorno_limpio())


# ------------------------------------------------------------ API para la interfaz
class Api:
    def __init__(self):
        self._cfg = cargar_config()
        self._jugando = False
        self._ventana = None
        self._release = None
        self._decision = None
        self._hay_decision = threading.Event()

    def _js(self, funcion, *args):
        if self._ventana:
            self._ventana.evaluate_js(f"{funcion}({', '.join(json.dumps(a, ensure_ascii=False) for a in args)})")

    def _log(self, es, en=None, tipo="info"):
        if en in ("info", "ok", "warn", "error", "accent"):   # llamada vieja: _log(texto, tipo)
            en, tipo = None, en
        texto = en if (en and self._cfg.get("idioma") == "en") else es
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

    def analizar(self):
        mem = psutil.virtual_memory()
        return {"ram": mem.percent, "libre": round(mem.available / 1024 ** 3, 1),
                "total": round(mem.total / 1024 ** 3, 1), "apps": analizar_apps(),
                "lista": self._cfg["apps_a_cerrar"]}

    # --- acelerar (PC Manager)
    def acelerar(self):
        excluir = {psutil.Process().pid}
        r = liberar_ram(excluir, self._cfg["proteger_llamadas"])
        r["temporales_mb"] = limpiar_temporales()
        self._log(f"Acelerado: liberé {r['liberado_mb']} MB de RAM ({r['antes']:.0f}% → {r['despues']:.0f}%) "
                  f"y {r['temporales_mb']} MB de archivos temporales.",
                  f"Boosted: freed {r['liberado_mb']} MB of RAM ({r['antes']:.0f}% → {r['despues']:.0f}%) "
                  f"and {r['temporales_mb']} MB of temp files.", "ok")
        return r

    # --- mandos
    def mandos(self):
        return {"mandos": listar_mandos(), "principal": self._cfg.get("mando_principal", ""),
                "juegos": [{"i": i, "nombre": j["nombre"], "usa_mando": j.get("usa_mando", False)}
                           for i, j in enumerate(self._cfg["juegos"])],
                "reiniciar": self._cfg.get("reiniciar_con_mando", "preguntar"),
                "esperar": self._cfg.get("esperar_mando", True)}

    def set_principal(self, nombre):
        self._cfg["mando_principal"] = nombre or ""
        guardar_config(self._cfg)
        if nombre:
            self._log(f"Mando principal: {nombre}", f"Main controller: {nombre}", "ok")

    def set_usa_mando(self, i, valor):
        self._cfg["juegos"][i]["usa_mando"] = bool(valor)
        guardar_config(self._cfg)

    def panel_mandos(self):
        abrir_panel_mandos()

    def decidir(self, valor):
        self._decision = valor
        self._hay_decision.set()

    def _preguntar(self, tipo, nombre, espera=None, chequeo=None):
        """Muestra un cartel en la interfaz y espera la respuesta (o que 'chequeo' sea verdadero)."""
        self._decision = None
        self._hay_decision.clear()
        try:
            self._ventana.restore()
            self._ventana.on_top = True
        except Exception:
            pass
        self._js("preguntarMando", tipo, nombre)
        limite = time.time() + (espera or 10 ** 9)
        while time.time() < limite:
            if self._hay_decision.wait(1.0):
                break
            if chequeo and chequeo():
                self._decision = "listo"
                break
        self._js("cerrarPregunta")
        try:
            self._ventana.on_top = False
        except Exception:
            pass
        return self._decision

    def _hay_mando(self):
        lista = listar_mandos()
        principal = self._cfg.get("mando_principal")
        if principal:   # si elegiste uno, espera ESE (por ejemplo, para no contar un mando virtual)
            return any(m["nombre"] == principal for m in lista)
        return bool(lista)

    # --- juegos
    def pick_exe(self):
        tipo = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        res = self._ventana.create_file_dialog(tipo, file_types=("Programas (*.exe)", "Todos (*.*)"))
        if not res:
            return None
        ruta = res[0] if isinstance(res, (list, tuple)) else res
        return {"ruta": ruta, "nombre": os.path.splitext(os.path.basename(ruta))[0]}

    def add_game(self, nombre, ruta):
        self._cfg["juegos"].append({"nombre": nombre, "ruta": ruta, "segundos": 0, "veces": 0, "ultima": 0,
                                    "usa_mando": usa_mando_por_defecto(nombre, ruta)})
        guardar_config(self._cfg)
        self._log(f"Agregado: {nombre}", f"Added: {nombre}", "ok")
        return self._cfg

    def detect_games(self):
        if getattr(self, "_detectando", False):
            return self._cfg
        self._detectando = True
        try:
            return self._detectar()
        finally:
            self._detectando = False

    def _detectar(self):
        clave = lambda r: os.path.normcase(os.path.normpath(r))
        ya = {clave(j["ruta"]) for j in self._cfg["juegos"]}
        nuevos = []
        for j in detectar_juegos():
            if clave(j["ruta"]) not in ya:
                ya.add(clave(j["ruta"]))
                nuevos.append(j)
        ne, ns = len({os.path.normcase(m["InstallLocation"]) for m in manifiestos_epic() + juegos_egstore()
                      if m.get("InstallLocation")}), len(bibliotecas_steam())
        self._log(f"Epic: {ne} juegos instalados · Steam: {ns} bibliotecas", f"Epic: {ne} installed games · Steam: {ns} libraries")
        for j in nuevos:
            self._cfg["juegos"].append({"nombre": j["nombre"], "ruta": j["ruta"],
                                        "segundos": 0, "veces": 0, "ultima": 0,
                                        "usa_mando": usa_mando_por_defecto(j["nombre"], j["ruta"])})
            self._log(f"Encontrado en {j['tienda']}: {j['nombre']}", f"Found on {j['tienda']}: {j['nombre']}", "ok")
        if nuevos:
            guardar_config(self._cfg)
        else:
            self._log("No encontre juegos nuevos de Epic o Steam.", "No new Epic or Steam games found.")
        return self._cfg

    def remove_game(self, i):
        j = self._cfg["juegos"].pop(i)
        guardar_config(self._cfg)
        self._log(f"Quitado: {j['nombre']}", f"Removed: {j['nombre']}")
        return self._cfg

    def set_option(self, clave, valor):
        if clave in OPCIONES_BOOL:
            self._cfg[clave] = bool(valor)
        elif clave in OPCIONES_TEXTO and valor in OPCIONES_TEXTO[clave]:
            self._cfg[clave] = valor
        elif clave == "limite_ram":
            self._cfg[clave] = max(40, min(95, int(valor)))
        else:
            return
        guardar_config(self._cfg)

    def set_apps_list(self, lista):
        self._cfg["apps_a_cerrar"] = [a for a in lista if a.lower() not in PROTEGIDOS]
        guardar_config(self._cfg)
        n = len(self._cfg['apps_a_cerrar'])
        self._log(f"Lista de apps actualizada ({n} programas).", f"App list updated ({n} programs).", "ok")

    # --- actualizaciones
    def check_update(self):
        if not hay_internet():
            return {"online": False, "nueva": False}
        try:
            with _pedir(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest") as r:
                rel = json.load(r)
        except Exception:
            return {"online": True, "nueva": False, "error": True}
        version = rel.get("tag_name", "0")
        if version_a_tupla(version) > version_a_tupla(VERSION):
            self._release = rel
            return {"online": True, "nueva": True, "version": version, "notas": (rel.get("body") or "").strip()[:600]}
        return {"online": True, "nueva": False}

    def do_update(self):
        if not self._release:
            return False
        threading.Thread(target=self._actualizar, daemon=True).start()
        return True

    def _descargar(self, url, destino, desde, hasta):
        with _pedir(url, timeout=30) as r, open(destino, "wb") as f:
            total, hecho = int(r.headers.get("Content-Length") or 0), 0
            while True:
                bloque = r.read(64 * 1024)
                if not bloque:
                    break
                f.write(bloque)
                hecho += len(bloque)
                if total:
                    self._js("setUpdateProgress", desde + (hasta - desde) * hecho / total)

    def _actualizar(self):
        rel, tag = self._release, self._release["tag_name"]
        try:
            if CONGELADO:
                asset = next((a for a in rel.get("assets", []) if a["name"].lower().endswith(".exe")), None)
                if not asset:
                    raise RuntimeError("El release no tiene un .exe")
                exe_actual = sys.executable
                nuevo = exe_actual + ".nuevo"
                self._descargar(asset["browser_download_url"], nuevo, 0, 100)
                bat = os.path.join(tempfile.gettempdir(), "optifiny_actualizar.bat")
                with open(bat, "w", encoding="utf-8") as f:
                    f.write(f'@echo off\r\nset PYINSTALLER_RESET_ENVIRONMENT=1\r\nset _MEIPASS2=\r\n'
                            f':esperar\r\ntimeout /t 2 /nobreak >nul\r\n'
                            f'move /y "{nuevo}" "{exe_actual}" >nul 2>&1 || goto esperar\r\n'
                            f'start "" "{exe_actual}"\r\ndel "%~f0"\r\n')
                subprocess.Popen(["cmd", "/c", bat], creationflags=SIN_VENTANA, env=entorno_limpio())
            else:
                archivos = ["Optifiny.py", "ui.html", "logo.svg"]
                for n, nombre in enumerate(archivos):
                    destino = os.path.join(CARPETA_DATOS, nombre)
                    self._descargar(f"https://raw.githubusercontent.com/{GITHUB_REPO}/{tag}/{nombre}",
                                    destino + ".nuevo", 100 * n / 3, 100 * (n + 1) / 3)
                for nombre in archivos:
                    destino = os.path.join(CARPETA_DATOS, nombre)
                    os.replace(destino + ".nuevo", destino)
                subprocess.Popen([sys.executable, os.path.join(CARPETA_DATOS, "Optifiny.py")], cwd=CARPETA_DATOS, env=entorno_limpio())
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
            self._log(f"No encuentro el juego: {juego['ruta']}", f"Game not found: {juego['ruta']}", "error")
            return False
        self._jugando = True
        threading.Thread(target=self._sesion, args=(juego,), daemon=True).start()
        return True

    def _lanzar(self, ruta):
        url = url_epic(ruta) or url_steam(ruta)
        if url:
            tienda = "Epic Games" if "epicgames" in url else "Steam"
            self._log(f"Abriendo a traves de {tienda}...", f"Launching through {tienda}...")
            subprocess.Popen(["explorer.exe", url], env=entorno_limpio())
        else:
            subprocess.Popen([ruta], cwd=os.path.dirname(ruta), env=entorno_limpio())
            self._log("Abriendo el juego...", "Launching the game...")
        return buscar_proceso(os.path.basename(ruta), 120 if url else 45)

    def _reiniciar(self, proc, ruta):
        self._log("Reiniciando el juego para que tome el mando...", "Restarting the game so it picks up the controller...", "accent")
        try:
            proc.terminate()
            proc.wait(timeout=15)
        except psutil.TimeoutExpired:
            proc.kill()
        except psutil.NoSuchProcess:
            pass
        time.sleep(2)
        return self._lanzar(ruta)

    def _sesion(self, juego):
        L = self._log
        plan_anterior, cerradas, prioridades, inicio_juego = None, [], [], None
        yo = psutil.Process()
        try:
            L(f"Preparando {juego['nombre']}...", f"Getting {juego['nombre']} ready...", "accent")
            ruta = juego["ruta"]
            nombre_exe = os.path.basename(ruta)
            proteger = self._cfg["proteger_llamadas"]

            # 1) Apps de fondo: cerrar solo si falta RAM; si no, modo suave
            ram = psutil.virtual_memory().percent
            if self._cfg["cierre_inteligente"] and ram >= self._cfg["limite_ram"]:
                L(f"RAM al {ram:.0f}%: libero memoria.", f"RAM at {ram:.0f}%: freeing memory.", "warn")
                cerradas = cerrar_apps(self._cfg["apps_a_cerrar"], L, proteger)
                ram2 = psutil.virtual_memory().percent
                L(f"RAM ahora: {ram2:.0f}%", f"RAM now: {ram2:.0f}%", "ok")
            else:
                L(f"RAM al {ram:.0f}%: no hace falta cerrar nada.", f"RAM at {ram:.0f}%: no need to close anything.", "ok")
            if self._cfg["modo_suave"]:
                prioridades = bajar_prioridad(self._cfg["apps_a_cerrar"], L, proteger)

            # 2) Placa de video dedicada
            if self._cfg["gpu_dedicada"] and preferir_gpu_dedicada(ruta):
                L("Placa de video dedicada asignada.", "Dedicated graphics card assigned.", "ok")

            # 3) Energia
            if self._cfg["alto_rendimiento"]:
                plan_anterior = plan_energia_actual()
                if plan_anterior and plan_anterior.lower() != ALTO_RENDIMIENTO:
                    poner_plan_energia(ALTO_RENDIMIENTO)
                    L("Energia: alto rendimiento.", "Power: high performance.", "ok")
                else:
                    plan_anterior = None

            # 4) Acelerar: liberar RAM como Microsoft PC Manager (sin cerrar nada)
            if self._cfg.get("acelerar_al_jugar", True):
                r = liberar_ram({yo.pid}, proteger)
                L(f"Acelerado: {r['liberado_mb']} MB de RAM liberados.", f"Boosted: {r['liberado_mb']} MB of RAM freed.", "ok")

            # 5) Mando: si el juego lo usa y no hay ninguno conectado, esperar (asi el juego lo detecta)
            usa_mando = juego.get("usa_mando", False)
            if usa_mando and self._cfg.get("esperar_mando", True) and not self._hay_mando():
                L("No hay mando conectado: conectalo y abro el juego.", "No controller connected: plug it in and I'll launch the game.", "warn")
                d = self._preguntar("esperar", juego["nombre"], espera=120, chequeo=self._hay_mando)
                if d == "cancelar":
                    L("Cancelado.", "Cancelled.")
                    return
                if d == "listo":
                    L("¡Mando detectado!", "Controller detected!", "ok")
                    time.sleep(1.5)   # que Windows termine de instalarlo

            proc = self._lanzar(ruta)
            if proc is None:
                L("El juego no se abrio. Fijate que su launcher (Epic/Steam) funcione.",
                  "The game didn't start. Check that its launcher (Epic/Steam) works.", "error")
                return
            inicio_juego = time.time()
            self._js("setPlaying", True, juego["nombre"])
            L("¡A jugar! Cuando cierres el juego, restauro todo.", "Game on! I'll restore everything when you quit.", "accent")

            # 6) Optifiny se hace chiquito para no robarle nada al juego
            try:
                yo.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
            except (psutil.AccessDenied, AttributeError):
                pass
            if self._cfg["minimizar_al_jugar"]:
                time.sleep(1.5)
                self._ventana.minimize()

            # 7) Prioridad del juego (despues de que carga, nunca "alta") y vigilar el mando
            prioridad_puesta = False
            sin_mando_al_abrir = usa_mando and not self._hay_mando()
            while True:
                try:
                    proc.wait(timeout=2)
                except psutil.TimeoutExpired:
                    if self._cfg["prioridad"] and not prioridad_puesta and time.time() - inicio_juego > 25:
                        try:
                            proc.nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS)
                            L("Prioridad del juego: por encima de lo normal.", "Game priority: above normal.", "ok")
                        except (psutil.AccessDenied, psutil.NoSuchProcess):
                            pass
                        prioridad_puesta = True
                    modo = self._cfg.get("reiniciar_con_mando", "preguntar")
                    if sin_mando_al_abrir and modo != "no" and self._hay_mando():
                        sin_mando_al_abrir = False
                        L("Conectaste un mando con el juego abierto.", "You plugged in a controller with the game open.", "accent")
                        if modo == "auto" or self._preguntar("reiniciar", juego["nombre"], espera=60) == "reiniciar":
                            nuevo = self._reiniciar(proc, ruta)
                            if nuevo:
                                proc = nuevo
                                L("Juego reiniciado: ya detecta el mando.", "Game restarted: it now detects the controller.", "ok")
                            if self._cfg["minimizar_al_jugar"]:
                                self._ventana.minimize()
                    continue
                otro = buscar_proceso(nombre_exe, 10)   # Epic a veces lo cierra y lo reabre
                if otro is None:
                    break
                proc = otro
            L("Juego cerrado.", "Game closed.")
        finally:
            try:
                yo.nice(psutil.NORMAL_PRIORITY_CLASS)
            except (psutil.AccessDenied, AttributeError):
                pass
            if inicio_juego:
                juego["segundos"] = juego.get("segundos", 0) + int(time.time() - inicio_juego)
                juego["veces"] = juego.get("veces", 0) + 1
                juego["ultima"] = int(time.time())
                guardar_config(self._cfg)
                self._js("refrescarJuegos", self._cfg)
            restaurar_prioridad(prioridades)
            if plan_anterior:
                poner_plan_energia(plan_anterior)
                L("Plan de energia restaurado.", "Power plan restored.", "ok")
            if cerradas and self._cfg["reabrir_apps"]:
                reabrir_apps(cerradas, L)
            self._jugando = False
            self._js("setPlaying", False, "")
            if inicio_juego and self._cfg["minimizar_al_jugar"]:
                try:
                    self._ventana.restore()
                except Exception:
                    pass


if __name__ == "__main__":
    api = Api()
    with open(UI, encoding="utf-8") as f:
        html = f.read()
    api._ventana = webview.create_window(
        "Optifiny", html=html, js_api=api, width=1100, height=700, min_size=(940, 600),
        frameless=True, easy_drag=False, background_color="#060a17")
    webview.start()

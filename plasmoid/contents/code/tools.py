#!/usr/bin/env python3
"""
Plasma Bonsai Assistant - CLI Tools Runner
Ejecutado bajo demanda por el Plasmoid para herramientas del sistema (D-Bus, audio, capturas).
Usa exclusivamente la biblioteca estándar de Python y comandos nativos de KDE/Linux.
"""

import sys
import os
import json
import base64
import subprocess
import glob
import re
import shutil

BONSAI_LANG = os.environ.get("BONSAI_LANG", "").lower().strip()
if "--lang" in sys.argv:
    try:
        idx = sys.argv.index("--lang")
        if idx + 1 < len(sys.argv):
            BONSAI_LANG = sys.argv[idx + 1].lower().strip()
            sys.argv.pop(idx + 1)
            sys.argv.pop(idx)
    except Exception:
        pass

if not BONSAI_LANG or BONSAI_LANG == "auto":
    sys_env = os.environ.get("LANGUAGE", "") or os.environ.get("LC_ALL", "") or os.environ.get("LANG", "")
    BONSAI_LANG = "es" if "es" in sys_env.lower() else "en"

def tr(en_text, es_text):
    return en_text if BONSAI_LANG == "en" else es_text

def get_bin(candidates):
    for c in candidates:
        if os.path.isabs(c):
            if os.path.isfile(c) and os.access(c, os.X_OK):
                return c
        else:
            p = shutil.which(c)
            if p:
                return p
    return None

def get_qdbus_bin():
    for cmd in ["qdbus6", "qdbus", "qdbus-qt6"]:
        if subprocess.call(["which", cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0:
            return cmd
    return "qdbus"

QDBUS = get_qdbus_bin()

def get_brightness():
    try:
        out = subprocess.check_output([
            QDBUS, "org.kde.Solid.PowerManagement",
            "/org/kde/Solid/PowerManagement/Actions/BrightnessControl",
            "org.kde.Solid.PowerManagement.Actions.BrightnessControl.brightness"
        ], text=True).strip()
        cur = int(out)
        out_max = subprocess.check_output([
            QDBUS, "org.kde.Solid.PowerManagement",
            "/org/kde/Solid/PowerManagement/Actions/BrightnessControl",
            "org.kde.Solid.PowerManagement.Actions.BrightnessControl.brightnessMax"
        ], text=True).strip()
        max_b = int(out_max)
        pct = int(round((cur / max_b) * 100)) if max_b > 0 else 0
        return {"success": True, "brightness_percent": pct, "current": cur, "max": max_b}
    except Exception as e:
        return {"success": False, "error": str(e)}

def set_brightness(percent):
    try:
        percent = max(0, min(100, int(percent)))
        out_max = subprocess.check_output([
            QDBUS, "org.kde.Solid.PowerManagement",
            "/org/kde/Solid/PowerManagement/Actions/BrightnessControl",
            "org.kde.Solid.PowerManagement.Actions.BrightnessControl.brightnessMax"
        ], text=True).strip()
        max_b = int(out_max)
        val = int(round((percent / 100.0) * max_b))
        subprocess.check_call([
            QDBUS, "org.kde.Solid.PowerManagement",
            "/org/kde/Solid/PowerManagement/Actions/BrightnessControl",
            "org.kde.Solid.PowerManagement.Actions.BrightnessControl.setBrightness",
            str(val)
        ])
        return {"success": True, "message": tr(f"Brightness set to {percent}%", f"Brillo ajustado al {percent}%")}
    except Exception as e:
        return {"success": False, "error": str(e)}

def get_volume():
    try:
        out = subprocess.check_output(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], text=True)
        matches = re.findall(r"(\d+)%", out)
        vol = int(matches[0]) if matches else 50
        mute_out = subprocess.check_output(["pactl", "get-sink-mute", "@DEFAULT_SINK@"], text=True)
        muted = "yes" in mute_out.lower()
        return {"success": True, "volume_percent": vol, "muted": muted}
    except Exception as e:
        return {"success": False, "error": str(e)}

def set_volume(percent):
    try:
        pct = max(0, min(150, int(percent)))
        subprocess.check_call(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{pct}%"])
        return {"success": True, "message": tr(f"Volume set to {pct}%", f"Volumen fijado al {pct}%")}
    except Exception as e:
        return {"success": False, "error": str(e)}

def toggle_mute():
    try:
        subprocess.check_call(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"])
        return {"success": True, "message": tr("Mute toggled", "Estado de silencio alternado")}
    except Exception as e:
        return {"success": False, "error": str(e)}

def send_notification(title, message):
    try:
        subprocess.check_call(["notify-send", "-a", "Bonsai AI", str(title), str(message)])
        return {"success": True, "message": tr("Notification sent", "Notificación enviada")}
    except Exception as e:
        return {"success": False, "error": str(e)}

def lock_screen():
    try:
        subprocess.check_call([QDBUS, "org.freedesktop.ScreenSaver", "/ScreenSaver", "Lock"])
        return {"success": True, "message": tr("Screen locked", "Pantalla bloqueada")}
    except Exception as e:
        return {"success": False, "error": str(e)}

def optimize_image_to_base64(path, max_dim=1920, quality=85):
    """
    Optimiza y comprime una imagen local antes de enviarla al modelo de visión (Ollama).
    - Aplica downscale manteniendo la relación de aspecto para no exceder max_dim px.
    - Convierte a JPEG con compresión óptima (85%), reduciendo el uso de VRAM y tiempo de inferencia.
    - Soporta Pillow con fallback a ffmpeg y fallback final a codificación directa.
    """
    try:
        # 1. Probar Pillow (PIL)
        try:
            import io
            from PIL import Image
            with Image.open(path) as img:
                if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
                    bg = Image.new('RGB', img.size, (255, 255, 255))
                    if img.mode != 'RGBA':
                        img = img.convert('RGBA')
                    bg.paste(img, mask=img.split()[3])
                    img = bg
                elif img.mode != 'RGB':
                    img = img.convert('RGB')

                resampling = getattr(Image, 'Resampling', Image).LANCZOS
                img.thumbnail((max_dim, max_dim), resampling)

                buf = io.BytesIO()
                img.save(buf, format='JPEG', quality=quality, optimize=True)
                return base64.b64encode(buf.getvalue()).decode('utf-8')
        except Exception:
            pass

        # 2. Fallback con ffmpeg
        ffmpeg = get_bin(["ffmpeg"])
        if ffmpeg:
            try:
                tmp_out = "/tmp/bonsai_opt.jpg"
                if os.path.exists(tmp_out):
                    try:
                        os.remove(tmp_out)
                    except Exception:
                        pass
                cmd = [
                    ffmpeg, "-y", "-i", path,
                    "-vf", f"scale='min({max_dim},iw)':-1",
                    "-q:v", "3",
                    tmp_out
                ]
                subprocess.check_call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if os.path.exists(tmp_out):
                    with open(tmp_out, "rb") as f:
                        return base64.b64encode(f.read()).decode("utf-8")
            except Exception:
                pass

        # 3. Fallback directo
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    except Exception:
        return ""

def take_screenshot(mode="fullscreen"):
    out_path = "/tmp/bonsai_screenshot.png"
    try:
        if os.path.exists(out_path):
            os.remove(out_path)

        flag = "-f" if mode == "fullscreen" else "-a"
        subprocess.check_call(["spectacle", "-b", "-n", flag, "-o", out_path], stderr=subprocess.DEVNULL)

        if not os.path.exists(out_path):
            return {"success": False, "error": "No se pudo generar la captura"}

        b64 = optimize_image_to_base64(out_path, max_dim=1920, quality=85)
        if not b64:
            return {"success": False, "error": "No se pudo procesar la imagen optimizada"}

        return {
            "success": True,
            "path": out_path,
            "base64_image": b64,
            "message": tr(f"Screenshot taken ({mode})", f"Captura realizada con éxito ({mode})")
        }
    except Exception as e:
        return {"success": False, "error": str(e)}

def change_wallpaper(query_or_path):
    try:
        img_path = None
        if os.path.isabs(query_or_path) and os.path.exists(query_or_path):
            img_path = query_or_path
        else:
            query = (query_or_path or "").lower().strip()
            mapping = {
                'oscuro': 'DarkestHour', 'negro': 'DarkestHour',
                'noche': 'MilkyWay', 'espacio': 'MilkyWay', 'estrellas': 'MilkyWay',
                'otoño': 'Autumn', 'frio': 'IceCold', 'hielo': 'IceCold',
                'montaña': 'Altai', 'naturaleza': 'PastelHills',
                'defecto': 'Next', 'plasma': 'Next',
                'azul': 'Flow', 'agua': 'BytheWater',
            }
            target = mapping.get(query, query)
            for wp in glob.glob('/usr/share/wallpapers/*'):
                base = os.path.basename(wp).lower()
                if target in base:
                    imgs = glob.glob(f'{wp}/contents/images/*1920x1080*') or glob.glob(f'{wp}/contents/images/*')
                    if imgs:
                        img_path = imgs[0]
                        break

        if not img_path:
            return {"success": False, "error": f"No se encontró fondo de pantalla para '{query_or_path}'"}

        file_url = f"file://{img_path}"
        script = f"""
var allDesktops = desktops();
for (var i = 0; i < allDesktops.length; i++) {{
    var d = allDesktops[i];
    d.wallpaperPlugin = "org.kde.image";
    d.currentConfigGroup = Array("Wallpaper", "org.kde.image", "General");
    d.writeConfig("Image", "{file_url}");
}}
"""
        subprocess.check_call([QDBUS, "org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell.evaluateScript", script])
        theme_name = os.path.basename(img_path)
        return {"success": True, "message": tr(f"Wallpaper changed to '{theme_name}'", f"Fondo de pantalla cambiado a '{theme_name}'")}
    except Exception as e:
        return {"success": False, "error": str(e)}

def launch_application(app_name, target=None):
    app_map = {
        'terminal': 'org.kde.konsole.desktop',
        'konsole': 'org.kde.konsole.desktop',
        'navegador': 'firefox.desktop',
        'firefox': 'firefox.desktop',
        'chrome': 'google-chrome.desktop',
        'editor': 'org.kde.kate.desktop',
        'kate': 'org.kde.kate.desktop',
        'archivos': 'org.kde.dolphin.desktop',
        'dolphin': 'org.kde.dolphin.desktop',
        'ajustes': 'systemsettings.desktop',
        'configuracion': 'systemsettings.desktop',
        'calculadora': 'org.kde.kcalc.desktop',
        'kcalc': 'org.kde.kcalc.desktop'
    }
    key = app_name.lower().strip()
    desktop_file = app_map.get(key, f"{key}.desktop")

    try:
        cmd = ["gtk-launch", desktop_file]
        if target:
            cmd.append(target)
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"success": True, "message": tr(f"Application '{app_name}' launched", f"Aplicación '{app_name}' iniciada")}
    except Exception:
        try:
            cmd = ["kstart6", "--", app_name] if subprocess.call(["which", "kstart6"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0 else ["kstart5", "--", app_name]
            if target:
                cmd.append(target)
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"success": True, "message": tr(f"Application '{app_name}' launched", f"Aplicación '{app_name}' iniciada")}
        except Exception as e2:
            return {"success": False, "error": f"Error al abrir la app: {e2}"}

def tile_all_windows():
    """Organiza todas las ventanas abiertas en pantalla en un mosaico real usando KWin Scripting"""
    try:
        script = """
var W = workspace.workspaceWidth;
var H = workspace.workspaceHeight - 48; // Margen para el panel de Plasma
var list = workspace.windowList();
var wins = [];
for (var i = 0; i < list.length; i++) {
    var w = list[i];
    if (w.normalWindow && !w.minimized) {
        wins.push(w);
    }
}
var N = wins.length;
if (N === 1) {
    wins[0].frameGeometry = { x: 0, y: 0, width: W, height: H };
} else if (N === 2) {
    var halfW = Math.floor(W / 2);
    wins[0].frameGeometry = { x: 0, y: 0, width: halfW, height: H };
    wins[1].frameGeometry = { x: halfW, y: 0, width: halfW, height: H };
} else if (N === 3) {
    var halfW = Math.floor(W / 2);
    var halfH = Math.floor(H / 2);
    wins[0].frameGeometry = { x: 0, y: 0, width: halfW, height: H };
    wins[1].frameGeometry = { x: halfW, y: 0, width: halfW, height: halfH };
    wins[2].frameGeometry = { x: halfW, y: halfH, width: halfW, height: halfH };
} else if (N >= 4) {
    var cols = Math.ceil(Math.sqrt(N));
    var rows = Math.ceil(N / cols);
    var cellW = Math.floor(W / cols);
    var cellH = Math.floor(H / rows);
    for (var k = 0; k < N; k++) {
        var r = Math.floor(k / cols);
        var c = k % cols;
        wins[k].frameGeometry = { x: c * cellW, y: r * cellH, width: cellW, height: cellH };
    }
}
"""
        script_file = "/tmp/bonsai_tile.js"
        with open(script_file, "w") as f:
            f.write(script)

        subprocess.check_call([QDBUS, "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting.loadScript", script_file, "bonsai_tile"])
        subprocess.check_call([QDBUS, "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting.start"])
        import time
        time.sleep(0.3)
        subprocess.check_call([QDBUS, "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting.unloadScript", "bonsai_tile"])
        if os.path.exists(script_file):
            os.remove(script_file)
        return {"success": True, "message": tr("Windows arranged in tile", "Ventanas organizadas en mosaico")}
    except Exception as e:
        return {"success": False, "error": str(e)}

def manage_windows(action):
    try:
        act = action.lower().strip()
        if act == "show_desktop":
            subprocess.check_call([QDBUS, "org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component.invokeShortcut", "Show Desktop"])
            return {"success": True, "message": tr("Showing desktop", "Mostrando escritorio")}
        elif act in ["overview"]:
            subprocess.check_call([QDBUS, "org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component.invokeShortcut", "Overview"])
            return {"success": True, "message": tr("Overview activated", "Vista general de ventanas activada")}
        elif act in ["grid_view", "grid"]:
            subprocess.check_call([QDBUS, "org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component.invokeShortcut", "Grid View"])
            return {"success": True, "message": tr("Grid view activated", "Efecto cuadrícula de ventanas activado")}
        elif act in ["tile_mosaic", "tile_split", "tile", "mosaico"]:
            return tile_all_windows()
        else:
            return {"success": False, "error": f"Acción '{action}' no reconocida"}
    except Exception as e:
        return {"success": False, "error": str(e)}

# -------------------------------------------------------------
# Gestión de Temporizadores y Alarmas
# -------------------------------------------------------------
TIMERS_FILE = "/tmp/bonsai_timers.json"

def _load_timers():
    try:
        if os.path.exists(TIMERS_FILE):
            with open(TIMERS_FILE, "r", encoding="utf-8") as f:
                import time
                timers = json.load(f)
                now = time.time()
                active = []
                for t in timers:
                    if t.get("ends_at", 0) > now:
                        active.append(t)
                return active
    except Exception:
        pass
    return []

def _save_timers(timers):
    try:
        with open(TIMERS_FILE, "w", encoding="utf-8") as f:
            json.dump(timers, f, indent=2)
    except Exception:
        pass

def set_timer(minutes, label=None):
    import time
    try:
        mins = float(minutes)
        if mins <= 0:
            return {"success": False, "error": "La duración debe ser mayor a 0"}
        secs = int(round(mins * 60))
        tag = label.strip() if label else "Temporizador"
        ends_at = time.time() + secs

        script_path = os.path.abspath(__file__)
        cmd = [sys.executable, script_path, "_run_timer", str(secs), tag]
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

        timers = _load_timers()
        timer_info = {
            "id": len(timers) + 1,
            "label": tag,
            "minutes": mins,
            "ends_at": ends_at,
            "pid": p.pid
        }
        timers.append(timer_info)
        _save_timers(timers)

        time_str = f"{int(mins)} min" if mins.is_integer() else f"{mins} min"
        return {
            "success": True,
            "message": tr(f"Timer set for {time_str} ('{tag}'). You will get an alarm and notification.", f"Temporizador de {time_str} activado ('{tag}'). Te avisaré con sonido y notificación cuando termine.")
        }
    except Exception as e:
        return {"success": False, "error": str(e)}

def list_timers():
    import time
    timers = _load_timers()
    if not timers:
        return {"success": True, "message": tr("No active timers", "No hay temporizadores activos")}
    now = time.time()
    lines = []
    for t in timers:
        remaining = int(max(0, t.get("ends_at", 0) - now))
        mins_rem = remaining // 60
        secs_rem = remaining % 60
        rem_str = f"{mins_rem}m {secs_rem}s remaining" if BONSAI_LANG == "en" else f"quedan {mins_rem}m {secs_rem}s"
        lines.append(f"• {t.get('label')}: {rem_str}")
    header = tr("Active timers:\n", "Temporizadores activos:\n")
    return {"success": True, "message": header + "\n".join(lines)}

def cancel_timers(label=None):
    import signal
    timers = _load_timers()
    if not timers:
        return {"success": True, "message": tr("No active timers to cancel", "No hay temporizadores activos para cancelar")}
    canceled = 0
    remaining_timers = []
    for t in timers:
        if not label or label.lower() in t.get("label", "").lower():
            pid = t.get("pid")
            try:
                os.kill(pid, signal.SIGTERM)
            except Exception:
                pass
            canceled += 1
        else:
            remaining_timers.append(t)
    _save_timers(remaining_timers)
    return {"success": True, "message": tr(f"{canceled} timer(s) canceled", f"{canceled} temporizador(es) cancelado(s)")}

def _timer_worker(secs, label):
    import time
    time.sleep(secs)

    # 1. Reproducir sonido de alarma nativo
    sound_files = [
        "/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga",
        "/usr/share/sounds/freedesktop/stereo/complete.oga",
        "/usr/share/sounds/freedesktop/stereo/bell.oga"
    ]
    sound = next((s for s in sound_files if os.path.exists(s)), None)
    if sound:
        for player in ["pw-play", "paplay"]:
            if subprocess.call(["which", player], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0:
                subprocess.Popen([player, sound], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                break

    # 2. Notificación nativa persistente de KDE
    mins = secs / 60.0
    time_str = f"{int(mins)} min" if mins.is_integer() else f"{mins:.1f} min"
    msg = f"¡Han pasado {time_str} para '{label}'!" if label else f"¡Han pasado {time_str}!"
    subprocess.call([
        "notify-send", "-u", "critical", "-a", "Bonsai AI",
        "-i", "alarm-clock", "⏰ Temporizador finalizado", msg
    ])

# -------------------------------------------------------------
# Gestión de Archivos y Carpetas
# -------------------------------------------------------------
def create_folder(path):
    """Crea una carpeta o directorio en el sistema de archivos del usuario de forma segura."""
    try:
        if not path or not isinstance(path, str):
            return {"success": False, "error": "Ruta de carpeta no válida o vacía"}

        p = path.strip()
        p = os.path.expanduser(os.path.expandvars(p))

        if not os.path.isabs(p):
            p = os.path.join(os.path.expanduser("~"), p)

        norm_path = os.path.abspath(p)
        home_path = os.path.abspath(os.path.expanduser("~"))

        if not (norm_path.startswith(home_path) or norm_path.startswith("/tmp")):
            return {
                "success": False,
                "error": f"Por seguridad, solo se pueden crear carpetas dentro de tu directorio personal ({home_path})"
            }

        os.makedirs(norm_path, exist_ok=True)
        return {
            "success": True,
            "path": norm_path,
            "message": tr(f"Folder created at: {norm_path}", f"Carpeta creada correctamente en: {norm_path}")
        }
    except Exception as e:
        return {"success": False, "error": f"Error al crear carpeta: {str(e)}"}

def open_file(path):
    """Abre cualquier archivo o documento con su aplicación nativa predeterminada en KDE."""
    try:
        if not path or not isinstance(path, str):
            return {"success": False, "error": "Ruta no válida o vacía"}

        p = os.path.expanduser(os.path.expandvars(path.strip()))
        if not os.path.isabs(p):
            cwd_path = os.path.abspath(p)
            if os.path.exists(cwd_path):
                norm_path = cwd_path
            else:
                norm_path = os.path.abspath(os.path.join(os.path.expanduser("~"), p))
        else:
            norm_path = os.path.abspath(p)

        if not os.path.exists(norm_path):
            return {"success": False, "error": f"El archivo no existe: {norm_path}"}

        opener = get_bin(["kde-open", "kde-open5", "xdg-open"]) or "xdg-open"
        subprocess.Popen([opener, norm_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {
            "success": True,
            "path": norm_path,
            "message": tr(f"Opening file: {os.path.basename(norm_path)}", f"Abriendo archivo: {os.path.basename(norm_path)}")
        }
    except Exception as e:
        return {"success": False, "error": f"Error al abrir archivo: {str(e)}"}

def read_file_content(path, max_chars=15000):
    """Lee el contenido textual de un archivo local (PDF, texto, código, markdown, json, logs) o devuelve base64 si es imagen."""
    try:
        if not path or not isinstance(path, str):
            return {"success": False, "error": "Ruta no válida o vacía"}

        p = os.path.expanduser(os.path.expandvars(path.strip()))
        if not os.path.isabs(p):
            cwd_path = os.path.abspath(p)
            if os.path.exists(cwd_path):
                norm_path = cwd_path
            else:
                norm_path = os.path.abspath(os.path.join(os.path.expanduser("~"), p))
        else:
            norm_path = os.path.abspath(p)

        if not os.path.exists(norm_path):
            return {"success": False, "error": f"El archivo no existe: {norm_path}"}
        if os.path.isdir(norm_path):
            return {"success": False, "error": f"La ruta especificada es un directorio, no un archivo: {norm_path}"}

        filename = os.path.basename(norm_path)
        size = os.path.getsize(norm_path)
        ext = os.path.splitext(norm_path)[1].lower()

        # Imágenes (multimodal)
        if ext in [".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"]:
            b64 = optimize_image_to_base64(norm_path, max_dim=1920, quality=85)
            if not b64:
                with open(norm_path, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode("utf-8")
            return {
                "success": True,
                "type": "image",
                "filename": filename,
                "path": norm_path,
                "size": size,
                "base64_image": b64,
                "message": tr(f"Image '{filename}' ready for analysis", f"Imagen '{filename}' lista para análisis multimodal")
            }

        # Documentos PDF
        if ext == ".pdf":
            pdftotext = get_bin(["pdftotext"])
            if pdftotext:
                try:
                    txt = subprocess.check_output([pdftotext, "-layout", norm_path, "-"], text=True, stderr=subprocess.DEVNULL)
                except Exception:
                    txt = subprocess.check_output([pdftotext, norm_path, "-"], text=True, stderr=subprocess.DEVNULL)
            else:
                return {
                    "success": False,
                    "error": "Para leer documentos PDF se requiere 'poppler-utils' (pdftotext)."
                }

            txt = txt.strip()
            truncated = len(txt) > max_chars
            text_slice = txt[:max_chars]
            preview = text_slice[:1000] + ("..." if len(text_slice) > 1000 else "")
            return {
                "success": True,
                "type": "document",
                "filename": filename,
                "path": norm_path,
                "size": size,
                "text": text_slice,
                "truncated": truncated,
                "total_chars": len(txt),
                "message": tr(
                    f"PDF document '{filename}' read ({len(txt)} chars):\n```\n{preview}\n```",
                    f"Documento PDF '{filename}' leído ({len(txt)} caracteres):\n```\n{preview}\n```"
                )
            }

        # Archivos de texto plano / código fuente / logs / JSON / YAML / Markdown
        try:
            with open(norm_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read(max_chars + 1)
        except Exception as e:
            return {"success": False, "error": f"No se pudo leer el archivo: {str(e)}"}

        truncated = len(content) > max_chars
        text_slice = content[:max_chars]
        preview = text_slice[:1000] + ("..." if len(text_slice) > 1000 else "")
        return {
            "success": True,
            "type": "document",
            "filename": filename,
            "path": norm_path,
            "size": size,
            "text": text_slice,
            "truncated": truncated,
            "total_chars": len(content),
            "message": tr(
                f"File '{filename}' read ({len(text_slice)} chars):\n```\n{preview}\n```",
                f"Archivo '{filename}' leído ({len(text_slice)} caracteres):\n```\n{preview}\n```"
            )
        }
    except Exception as e:
        return {"success": False, "error": f"Error al procesar archivo: {str(e)}"}

def pick_file():
    """Abre el diálogo nativo de KDE Plasma para seleccionar un archivo y devuelve su contenido."""
    try:
        kdialog = get_bin(["kdialog"])
        if not kdialog:
            return {"success": False, "error": "kdialog no está disponible"}
        filters = "Documentos e imágenes (*.pdf *.txt *.md *.py *.js *.ts *.json *.csv *.html *.png *.jpg *.jpeg *.webp *.log *.sh *.yml *.yaml);;Todos los archivos (*)"
        out = subprocess.check_output([
            kdialog, "--getopenfilename", os.path.expanduser("~"), filters
        ], text=True, stderr=subprocess.DEVNULL).strip()
        if not out:
            return {"success": False, "cancelled": True}
        return read_file_content(out)
    except subprocess.CalledProcessError:
        return {"success": False, "cancelled": True}
    except Exception as e:
        return {"success": False, "error": str(e)}

def search_files(query, directory=None, open_first=False, limit=5):
    """Busca archivos o documentos usando Baloo (indexador nativo de KDE) y búsqueda por nombre."""
    try:
        if not query or not isinstance(query, str):
            return {"success": False, "error": "Término de búsqueda no válido"}

        q = query.strip()
        results = []

        base_dir = os.path.expanduser("~")
        if directory:
            d = os.path.abspath(os.path.expanduser(directory.strip()))
            if os.path.isdir(d):
                base_dir = d

        # 1. Búsqueda por nombre en el sistema de archivos (rápida y exacta)
        try:
            find_cmd = [
                "find", base_dir,
                "-maxdepth", "5",
                "-not", "-path", "*/.*",
                "-not", "-path", "*/node_modules/*",
                "-not", "-path", "*/.cache/*",
                "-not", "-path", "*/venv/*",
                "-type", "f",
                "-iname", f"*{q}*"
            ]
            out = subprocess.check_output(find_cmd, text=True, stderr=subprocess.DEVNULL, timeout=4)
            for line in out.splitlines():
                f = line.strip()
                if f and os.path.exists(f) and f not in results:
                    results.append(f)
                if len(results) >= limit:
                    break
        except Exception:
            pass

        # 2. Búsqueda semántica/contenido por Baloo (si faltan resultados)
        if len(results) < limit:
            baloo_bin = get_bin(["baloosearch6", "baloosearch"])
            if baloo_bin:
                try:
                    cmd = [baloo_bin, "-l", str(max(10, limit)), q]
                    if directory and os.path.isdir(base_dir):
                        cmd.extend(["-d", base_dir])
                    out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=4)
                    for line in out.splitlines():
                        f = line.strip()
                        if f.startswith("/") and os.path.exists(f) and not os.path.isdir(f):
                            if f not in results:
                                results.append(f)
                        if len(results) >= limit:
                            break
                except Exception:
                    pass

        if not results:
            return {
                "success": False,
                "found": 0,
                "message": tr(f"No documents found matching '{q}'.", f"No se encontró ningún documento que coincida con '{q}'.")
            }

        first_opened = None
        if open_first and results:
            first_file = results[0]
            open_res = open_file(first_file)
            if open_res.get("success"):
                first_opened = os.path.basename(first_file)

        return {
            "success": True,
            "found": len(results),
            "files": results,
            "opened": first_opened,
            "message": tr(f"Opened: '{first_opened}'", f"Abierto documento: '{first_opened}'") if first_opened else tr(f"Found {len(results)} files: ", f"Se encontraron {len(results)} archivos: ") + ", ".join([os.path.basename(f) for f in results[:3]])
        }
    except Exception as e:
        return {"success": False, "error": f"Error en la búsqueda: {str(e)}"}

# -------------------------------------------------------------
# Gestión del Portapapeles y Selección (KDE Klipper)
# -------------------------------------------------------------
def get_clipboard():
    """Obtiene el texto actual copiado en el portapapeles de KDE Plasma (Klipper)."""
    try:
        text = ""
        # 1. Intentar primero vía Klipper D-Bus nativo
        try:
            out = subprocess.check_output([
                QDBUS, "org.kde.klipper", "/klipper",
                "org.kde.klipper.klipper.getClipboardContents"
            ], text=True, stderr=subprocess.DEVNULL)
            text = out.strip()
        except Exception:
            text = ""

        # 2. Fallback a wl-paste o xclip si fuera necesario
        if not text:
            wl_paste = get_bin(["wl-paste"])
            if wl_paste:
                try:
                    out = subprocess.check_output([wl_paste, "--no-newline"], text=True, stderr=subprocess.DEVNULL)
                    text = out.strip()
                except Exception:
                    pass

        if not text:
            xclip = get_bin(["xclip", "xsel"])
            if xclip:
                try:
                    cmd = [xclip, "-selection", "clipboard", "-o"] if "xclip" in xclip else [xclip, "-b"]
                    out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL)
                    text = out.strip()
                except Exception:
                    pass

        if not text:
            return {
                "success": True,
                "text": "",
                "message": tr("The clipboard is currently empty.", "El portapapeles está actualmente vacío.")
            }

        preview = text[:1500] + ("\n... [truncado]" if len(text) > 1500 else "")
        header = tr(f"📋 Clipboard content ({len(text)} characters):", f"📋 Contenido del portapapeles ({len(text)} caracteres):")
        return {
            "success": True,
            "text": text,
            "preview": preview,
            "length": len(text),
            "source": "clipboard",
            "message": f"{header}\n\n```\n{preview}\n```"
        }
    except Exception as e:
        return {"success": False, "error": f"Error al leer portapapeles: {str(e)}"}

def get_selection():
    """Obtiene el texto actualmente seleccionado/resaltado en pantalla (selección primaria)."""
    try:
        # En Wayland: wl-paste --primary
        wl_paste = get_bin(["wl-paste"])
        if wl_paste:
            try:
                out = subprocess.check_output([wl_paste, "--primary", "--no-newline"], text=True, stderr=subprocess.DEVNULL)
                text = out.strip()
                if text:
                    preview = text[:1500] + ("\n... [truncado]" if len(text) > 1500 else "")
                    header = tr(f"📋 Selected text on screen ({len(text)} characters):", f"📋 Texto seleccionado en pantalla ({len(text)} caracteres):")
                    return {
                        "success": True,
                        "text": text,
                        "preview": preview,
                        "length": len(text),
                        "source": "primary_selection",
                        "message": f"{header}\n\n```\n{preview}\n```"
                    }
            except Exception:
                pass

        # En X11 / XWayland: xclip -selection primary -o o xsel -p
        xclip = get_bin(["xclip", "xsel"])
        if xclip:
            try:
                cmd = [xclip, "-selection", "primary", "-o"] if "xclip" in xclip else [xclip, "-p"]
                out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL)
                text = out.strip()
                if text:
                    preview = text[:1500] + ("\n... [truncado]" if len(text) > 1500 else "")
                    header = tr(f"📋 Selected text on screen ({len(text)} characters):", f"📋 Texto seleccionado en pantalla ({len(text)} caracteres):")
                    return {
                        "success": True,
                        "text": text,
                        "preview": preview,
                        "length": len(text),
                        "source": "primary_selection",
                        "message": f"{header}\n\n```\n{preview}\n```"
                    }
            except Exception:
                pass

        # Si no hay selección primaria disponible o no están instalados wl-clipboard / xclip, recurrir al portapapeles
        cb = get_clipboard()
        if cb.get("success") and cb.get("text"):
            cb["source"] = "clipboard_fallback"
            note = tr(
                "\n\n*(Note: Showing clipboard contents. For instant mouse selection without copying under Wayland, install 'wl-clipboard')*",
                "\n\n*(Nota: Mostrando contenido del portapapeles. Para capturar selección con el ratón sin pulsar copiar en Wayland, se recomienda 'wl-clipboard')*"
            )
            cb["message"] += note
        return cb
    except Exception as e:
        return {"success": False, "error": f"Error al leer selección: {str(e)}"}

def set_clipboard(text):
    """Copia un texto nuevo al portapapeles del sistema (KDE Klipper)."""
    try:
        s = str(text or "")
        subprocess.check_call([
            QDBUS, "org.kde.klipper", "/klipper",
            "org.kde.klipper.klipper.setClipboardContents", s
        ], stderr=subprocess.DEVNULL)
        preview = s[:60].replace("\n", " ") + ("..." if len(s) > 60 else "")
        return {
            "success": True,
            "message": tr(f"✅ Copied to clipboard: '{preview}'", f"✅ Copiado al portapapeles: '{preview}'")
        }
    except Exception as e:
        return {"success": False, "error": f"Error al copiar al portapapeles: {str(e)}"}

def clear_clipboard():
    """Limpia el contenido del portapapeles."""
    try:
        subprocess.check_call([
            QDBUS, "org.kde.klipper", "/klipper",
            "org.kde.klipper.klipper.clearClipboardContents"
        ], stderr=subprocess.DEVNULL)
        return {
            "success": True,
            "message": tr("🗑️ Clipboard cleared successfully.", "🗑️ Portapapeles vaciado correctamente.")
        }
    except Exception as e:
        return {"success": False, "error": f"Error al vaciar portapapeles: {str(e)}"}

def get_clipboard_history(limit=5):
    """Consulta los últimos elementos del historial de Klipper."""
    try:
        limit = max(1, min(20, int(limit)))
        out = subprocess.check_output([
            QDBUS, "org.kde.klipper", "/klipper",
            "org.kde.klipper.klipper.getClipboardHistoryMenu"
        ], text=True, stderr=subprocess.DEVNULL)
        raw_items = [line.strip() for line in out.splitlines() if line.strip()]
        seen = set()
        items = []
        for it in raw_items:
            if it not in seen:
                seen.add(it)
                items.append(it)
            if len(items) >= limit:
                break

        if not items:
            return {
                "success": True,
                "history": [],
                "message": tr("Clipboard history is empty.", "El historial del portapapeles está vacío.")
            }

        formatted = []
        for i, it in enumerate(items):
            preview = it[:60].replace("\n", " ") + ("..." if len(it) > 60 else "")
            formatted.append(f"{i+1}. `{preview}`")

        msg = tr("📋 Recent clipboard history:\n", "📋 Historial reciente del portapapeles:\n") + "\n".join(formatted)
        return {
            "success": True,
            "count": len(items),
            "history": items,
            "message": msg
        }
    except Exception as e:
        return {"success": False, "error": f"Error al consultar historial: {str(e)}"}

# -------------------------------------------------------------
# Gestión de Ollama y Servicios
# -------------------------------------------------------------
def start_ollama():
    """Arranca el servicio de Ollama si está instalado pero detenido"""
    try:
        subprocess.Popen(
            "systemctl start ollama 2>/dev/null || systemctl --user start ollama 2>/dev/null || nohup ollama serve >/dev/null 2>&1 &",
            shell=True
        )
        return {"success": True, "message": "Iniciando servicio de Ollama..."}
    except Exception as e:
        return {"success": False, "error": str(e)}


def check_ollama_installed():
    """Comprueba si el binario de Ollama está instalado en el sistema"""
    ollama_path = shutil.which("ollama")
    return {
        "installed": bool(ollama_path),
        "path": ollama_path or ""
    }


def install_ollama():
    """Abre un terminal interactivo para instalar Ollama mediante el script oficial"""
    install_cmd = (
        "echo '=== Installing Ollama ==='; "
        "curl -fsSL https://ollama.com/install.sh | sh; "
        "echo ''; "
        "echo 'Done. You can close this window.'; "
        "read -r -p 'Press Enter to close...' _"
    )
    terminals = [
        ("konsole", ["konsole", "-e", "bash", "-c", install_cmd]),
        ("x-terminal-emulator", ["x-terminal-emulator", "-e", "bash", "-c", install_cmd]),
        ("kitty", ["kitty", "bash", "-c", install_cmd]),
        ("alacritty", ["alacritty", "-e", "bash", "-c", install_cmd]),
        ("gnome-terminal", ["gnome-terminal", "--", "bash", "-c", install_cmd]),
        ("xterm", ["xterm", "-e", "bash", "-c", install_cmd]),
    ]
    for name, argv in terminals:
        if shutil.which(name):
            try:
                subprocess.Popen(argv, start_new_session=True)
                return {"success": True, "terminal": name}
            except Exception as e:
                return {"success": False, "error": str(e)}
    return {
        "success": False,
        "error": "No terminal emulator found. Run: curl -fsSL https://ollama.com/install.sh | sh"
    }

# -------------------------------------------------------------
# Entrada y Salida por Voz (STT y TTS)
# -------------------------------------------------------------
REC_PID_FILE = "/tmp/bonsai_rec.pid"
REC_WAV_FILE = "/tmp/bonsai_mic.wav"

def record_audio(action="toggle"):
    import signal
    is_recording = False
    old_pid = None
    if os.path.exists(REC_PID_FILE):
        try:
            with open(REC_PID_FILE, "r") as f:
                old_pid = int(f.read().strip())
            os.kill(old_pid, 0)
            is_recording = True
        except Exception:
            is_recording = False

    if action == "status":
        return {"success": True, "is_recording": is_recording}

    if (action == "stop" or (action == "toggle" and is_recording)) and is_recording:
        try:
            os.kill(old_pid, signal.SIGINT)
        except Exception:
            pass
        if os.path.exists(REC_PID_FILE):
            try: os.remove(REC_PID_FILE)
            except Exception: pass
        import time
        time.sleep(0.3)
        size = os.path.getsize(REC_WAV_FILE) if os.path.exists(REC_WAV_FILE) else 0
        return {"success": True, "is_recording": False, "file": REC_WAV_FILE, "size_bytes": size}

    elif action in ["start", "toggle"] and not is_recording:
        if os.path.exists(REC_WAV_FILE):
            try: os.remove(REC_WAV_FILE)
            except Exception: pass

        rec_bin = get_bin(["pw-record", "arecord"])
        if not rec_bin:
            return {"success": False, "error": "No se encontró pw-record ni arecord para capturar audio"}

        if "pw-record" in rec_bin:
            cmd = [rec_bin, "--channels", "1", "--rate", "16000", REC_WAV_FILE]
        else:
            cmd = [rec_bin, "-D", "default", "-f", "S16_LE", "-r", "16000", "-c", "1", REC_WAV_FILE]

        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with open(REC_PID_FILE, "w") as f:
            f.write(str(p.pid))
        return {"success": True, "is_recording": True, "pid": p.pid}

    return {"success": True, "is_recording": is_recording}

def read_recorded_audio():
    """Lee el archivo WAV recién grabado y lo devuelve en base64 para modelos con audio nativo."""
    if not os.path.exists(REC_WAV_FILE) or os.path.getsize(REC_WAV_FILE) < 100:
        return {"success": False, "error": "No hay audio grabado o el archivo está vacío"}
    try:
        with open(REC_WAV_FILE, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        return {"success": True, "format": "wav", "base64_audio": b64}
    except Exception as e:
        return {"success": False, "error": str(e)}


def transcribe_audio():
    if not os.path.exists(REC_WAV_FILE) or os.path.getsize(REC_WAV_FILE) < 100:
        return {"success": False, "error": "No hay audio grabado o el archivo está vacío"}

    whisper_bin = get_bin([
        os.path.expanduser("~/.local/share/plasma-bonsai/bin/whisper-cli"),
        "/home/linuxbrew/.linuxbrew/bin/whisper-cli",
        "whisper-cli",
        os.path.expanduser("~/.local/share/plasma-bonsai/bin/whisper"),
        "/home/linuxbrew/.linuxbrew/bin/whisper",
        "whisper"
    ])

    if not whisper_bin:
        return {
            "success": False,
            "not_installed": True,
            "error": "Motor Whisper no encontrado"
        }

    try:
        if "whisper-cli" in whisper_bin:
            model_path = os.path.expanduser("~/.local/share/plasma-bonsai/models/ggml-base.bin")
            if not os.path.exists(model_path):
                model_path = os.path.expanduser("~/.local/share/plasma-bonsai/models/ggml-tiny.bin")
            if not os.path.exists(model_path):
                return {"success": False, "error": "Modelo de voz (ggml-tiny.bin) no encontrado"}

            out_base = "/tmp/bonsai_transcription"
            out_txt = out_base + ".txt"
            cmd = [
                whisper_bin,
                "-m", model_path,
                "-f", REC_WAV_FILE,
                "-l", "es",
                "-nt",
                "-np",
                "-nf",
                "-bs", "1",
                "-bo", "1",
                "--output-txt",
                "-of", out_base
            ]
            subprocess.check_call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            text = ""
            if os.path.exists(out_txt):
                with open(out_txt, "r", encoding="utf-8") as f:
                    text = f.read().strip()
                os.remove(out_txt)
            return {"success": True, "text": text}
        else:
            # Python whisper (e.g. Linuxbrew o pip)
            cmd = [whisper_bin, REC_WAV_FILE, "--model", "tiny", "--language", "es", "--output_format", "txt", "--output_dir", "/tmp"]
            subprocess.check_call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            out_txt = "/tmp/bonsai_mic.txt"
            text = ""
            if os.path.exists(out_txt):
                with open(out_txt, "r", encoding="utf-8") as f:
                    text = f.read().strip()
                os.remove(out_txt)
            return {"success": True, "text": text}
    except Exception as e:
        return {"success": False, "error": f"Error en la transcripción: {e}"}

def speak_text(text):
    if not text:
        return {"success": False, "error": "Texto vacío"}

    # Limpiar formato Markdown para locución limpia
    clean = re.sub(r'[*_`#~]', '', text)
    clean = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', clean).strip()
    # Tomar un resumen si es muy largo
    if len(clean) > 400:
        clean = clean[:400] + "..."

    # 1. Probar Piper si está instalado
    piper_bin = get_bin([
        os.path.expanduser("~/.local/share/plasma-bonsai/bin/piper"),
        "piper"
    ])
    piper_model = os.path.expanduser("~/.local/share/plasma-bonsai/models/es_ES-davefx-medium.onnx")

    if piper_bin and os.path.exists(piper_model):
        try:
            wav_out = "/tmp/bonsai_tts.wav"
            cmd = f"echo {clean!r} | {piper_bin} --model {piper_model} --output_file {wav_out} && (pw-play {wav_out} || paplay {wav_out}) && rm -f {wav_out}"
            subprocess.Popen(cmd, shell=True)
            return {"success": True, "engine": "piper"}
        except Exception:
            pass

    # 2. Fallback a spd-say (nativo de Linux)
    spd_bin = get_bin(["spd-say"])
    if spd_bin:
        try:
            subprocess.Popen([spd_bin, "-l", "es", "-t", "female2", clean])
            return {"success": True, "engine": "spd-say"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # 3. Fallback a espeak
    espeak_bin = get_bin(["espeak-ng", "espeak"])
    if espeak_bin:
        try:
            subprocess.Popen([espeak_bin, "-v", "es", clean])
            return {"success": True, "engine": "espeak"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    return {"success": False, "error": "No hay sintetizador de voz disponible"}

def get_voice_status():
    whisper_bin = get_bin([
        os.path.expanduser("~/.local/share/plasma-bonsai/bin/whisper-cli"),
        "/home/linuxbrew/.linuxbrew/bin/whisper-cli",
        "whisper-cli",
        os.path.expanduser("~/.local/share/plasma-bonsai/bin/whisper"),
        "/home/linuxbrew/.linuxbrew/bin/whisper",
        "whisper"
    ])
    mic_bin = get_bin(["pw-record", "arecord"])
    piper_bin = get_bin([
        os.path.expanduser("~/.local/share/plasma-bonsai/bin/piper"),
        "piper"
    ])
    tts_bin = piper_bin or get_bin(["spd-say", "espeak-ng", "espeak"])

    return {
        "success": True,
        "mic": mic_bin is not None,
        "stt": whisper_bin is not None,
        "stt_engine": os.path.basename(whisper_bin) if whisper_bin else None,
        "tts": tts_bin is not None,
        "tts_engine": os.path.basename(tts_bin) if tts_bin else None
    }

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
MPRIS_PATH = "/org/mpris/MediaPlayer2"
MPRIS_PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"

def _busctl(*args):
    """Ejecuta busctl en el bus de sesión y devuelve stdout (lanza excepción si falla)."""
    return subprocess.check_output(
        ["busctl", "--user", *args], text=True, stderr=subprocess.PIPE, timeout=5
    )

def _mpris_get(service, iface, prop):
    out = _busctl("--json=short", "get-property", service, MPRIS_PATH, iface, prop)
    return json.loads(out).get("data")

def _mpris_list_services():
    out = _busctl("--json=short", "list", "--no-pager", "--acquired")
    names = [e.get("name", "") for e in json.loads(out)]
    return sorted(n for n in names if n.startswith(MPRIS_PREFIX))

def _mpris_variant(meta, key, default=None):
    v = meta.get(key)
    return v.get("data") if isinstance(v, dict) else default

def _mpris_snapshot(service):
    """Devuelve estado y metadatos de un reproductor MPRIS."""
    try:
        status = _mpris_get(service, MPRIS_PLAYER_IFACE, "PlaybackStatus")
    except Exception:
        status = "Unknown"
    try:
        meta = _mpris_get(service, MPRIS_PLAYER_IFACE, "Metadata") or {}
    except Exception:
        meta = {}
    try:
        identity = _mpris_get(service, "org.mpris.MediaPlayer2", "Identity")
    except Exception:
        identity = service[len(MPRIS_PREFIX):]
    artists = _mpris_variant(meta, "xesam:artist", []) or []
    if isinstance(artists, str):
        artists = [artists]
    length_us = _mpris_variant(meta, "mpris:length", 0) or 0
    return {
        "service": service,
        "player": identity,
        "status": status,
        "title": _mpris_variant(meta, "xesam:title", ""),
        "artist": ", ".join(artists),
        "album": _mpris_variant(meta, "xesam:album", ""),
        "length_seconds": int(length_us // 1_000_000),
    }

def _mpris_pick(players, player=None):
    """Elige reproductor: coincidencia por nombre, si no el que suena, si no el primero."""
    if player:
        q = player.lower().strip()
        for p in players:
            if q in p["service"].lower() or q in str(p["player"]).lower():
                return p
        return None
    for p in players:
        if p["status"] == "Playing":
            return p
    for p in players:
        if p["status"] == "Paused":
            return p
    return players[0] if players else None

MPRIS_ACTIONS = {
    "play": "Play", "pause": "Pause", "play_pause": "PlayPause",
    "stop": "Stop", "next": "Next", "previous": "Previous",
}

def control_media(action="status", player=None):
    """Consulta o controla cualquier reproductor multimedia vía MPRIS2 (D-Bus)."""
    action = (action or "status").lower().strip()
    try:
        services = _mpris_list_services()
    except Exception as e:
        return {"success": False, "error": str(e)}
    if not services:
        return {"success": False, "error": tr("No media player is running.", "No hay ningún reproductor multimedia activo.")}
    players = [_mpris_snapshot(s) for s in services]

    if action == "list":
        return {"success": True, "players": players}

    chosen = _mpris_pick(players, player)
    if chosen is None:
        return {"success": False, "error": tr(f"Player '{player}' not found.", f"No se encontró el reproductor '{player}'.")}
    if action in ("status", "now_playing", "get"):
        return {"success": True, **chosen}
    if action not in MPRIS_ACTIONS:
        return {"success": False, "error": tr(f"Unknown media action '{action}'.", f"Acción multimedia '{action}' no reconocida.")}
    try:
        _busctl("call", chosen["service"], MPRIS_PATH, MPRIS_PLAYER_IFACE, MPRIS_ACTIONS[action])
    except Exception as e:
        return {"success": False, "error": str(e)}
    return {"success": True, "action": action, **_mpris_snapshot(chosen["service"])}

# -------------------------------------------------------------
# Búsqueda y Reproducción de Vídeos en YouTube (Navegador)
# -------------------------------------------------------------
YOUTUBE_URL_RE = re.compile(
    r"^https?://(?:www\.|m\.|music\.)?(?:youtube\.com/(?:watch\?[^\s]*v=|shorts/|live/|embed/|playlist\?[^\s]*list=)|youtu\.be/)[^\s]+$",
    re.IGNORECASE,
)

def _is_youtube_url(text):
    s = (text or "").strip()
    if YOUTUBE_URL_RE.match(s):
        return s
    return None

def _open_url(url):
    opener = get_bin(["kde-open", "kde-open5", "xdg-open"]) or "xdg-open"
    subprocess.Popen([opener, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return opener

def _format_duration(seconds):
    if seconds is None:
        return ""
    try:
        total = int(round(float(seconds)))
    except Exception:
        return ""
    if total <= 0:
        return ""
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

def _search_youtube_ytdlp(query, limit=5):
    ytdlp = get_bin(["yt-dlp"])
    if not ytdlp:
        return None
    try:
        out = subprocess.check_output(
            [ytdlp, "--flat-playlist", "--dump-json", "--no-warnings", f"ytsearch{limit}:{query}"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        results = []
        seen = set()
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except Exception:
                continue
            vid = item.get("id")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            url = item.get("webpage_url") or item.get("url") or f"https://www.youtube.com/watch?v={vid}"
            if not url.startswith("http"):
                url = f"https://www.youtube.com/watch?v={vid}"
            duration = item.get("duration_string") or _format_duration(item.get("duration"))
            results.append({
                "id": vid,
                "title": item.get("title") or vid,
                "channel": item.get("channel") or item.get("uploader") or "",
                "duration": duration,
                "url": url,
            })
            if len(results) >= limit:
                break
        return results
    except Exception:
        return None

def _extract_yt_text(obj):
    if not isinstance(obj, dict):
        return ""
    if "simpleText" in obj:
        return str(obj["simpleText"])
    runs = obj.get("runs")
    if isinstance(runs, list):
        return "".join(str(r.get("text", "")) for r in runs if isinstance(r, dict))
    return ""

def _parse_yt_initial_data(html, limit=5):
    results = []
    seen = set()

    # 1. Extraer y recorrer el JSON embebido ytInitialData
    markers = ("var ytInitialData =", "window[\"ytInitialData\"] =", "ytInitialData =")
    data = None
    for marker in markers:
        idx = html.find(marker)
        if idx == -1:
            continue
        brace = html.find("{", idx + len(marker))
        if brace == -1:
            continue
        try:
            data, _ = json.JSONDecoder().raw_decode(html, brace)
            break
        except Exception:
            continue

    if isinstance(data, dict):
        stack = [data]
        while stack and len(results) < limit:
            node = stack.pop()
            if isinstance(node, dict):
                if "videoRenderer" in node and isinstance(node["videoRenderer"], dict):
                    vr = node["videoRenderer"]
                    vid = vr.get("videoId")
                    if isinstance(vid, str) and len(vid) == 11 and vid not in seen:
                        seen.add(vid)
                        title = _extract_yt_text(vr.get("title")) or vid
                        channel = _extract_yt_text(vr.get("ownerText")) or _extract_yt_text(vr.get("longBylineText"))
                        duration = _extract_yt_text(vr.get("lengthText"))
                        results.append({
                            "id": vid,
                            "title": title,
                            "channel": channel,
                            "duration": duration,
                            "url": f"https://www.youtube.com/watch?v={vid}",
                        })
                    continue
                for v in reversed(list(node.values())):
                    if isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(node, list):
                for item in reversed(node):
                    if isinstance(item, (dict, list)):
                        stack.append(item)

    # 2. Fallback ligero por regex si YouTube cambia la envoltura JSON
    if not results:
        for vid in re.findall(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', html):
            if vid not in seen:
                seen.add(vid)
                results.append({
                    "id": vid,
                    "title": f"YouTube ({vid})",
                    "channel": "",
                    "duration": "",
                    "url": f"https://www.youtube.com/watch?v={vid}",
                })
            if len(results) >= limit:
                break

    return results

def _search_youtube_http(query, limit=5):
    import urllib.parse
    import urllib.request

    search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
    accept_lang = "en-US,en;q=0.9" if BONSAI_LANG == "en" else "es-ES,es;q=0.9,en;q=0.8"
    req = urllib.request.Request(
        search_url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
            "Accept-Language": accept_lang,
            "Cookie": "SOCS=CAESHAgBEhJnd3NfMjAyMzA4MTAtMF9SQzIaAmVzIAEaBgiA_LyaBg; CONSENT=PENDING+987",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            html = resp.read().decode("utf-8", errors="replace")
        return _parse_yt_initial_data(html, limit=limit)
    except Exception:
        return []

def search_youtube(query, limit=5):
    results = _search_youtube_ytdlp(query, limit=limit)
    if results:
        return results
    return _search_youtube_http(query, limit=limit)

def play_youtube(query, action="play", limit=5):
    """Busca o abre directamente un vídeo de YouTube en el navegador predeterminado."""
    import urllib.parse

    if not query or not isinstance(query, str) or not query.strip():
        return {"success": False, "error": tr("Please provide a video query or YouTube URL.", "Indica qué vídeo buscar o una URL de YouTube.")}

    q = query.strip()
    act_raw = (action or "play").lower().strip()
    act = "search" if act_raw in ("search", "buscar", "list", "listar", "find") else "play"
    try:
        lim = max(1, min(10, int(limit)))
    except Exception:
        lim = 5

    direct_url = _is_youtube_url(q)
    if direct_url:
        if act == "play":
            try:
                _open_url(direct_url)
                return {
                    "success": True,
                    "action": "play",
                    "url": direct_url,
                    "message": tr(f"Opening YouTube video: {direct_url}", f"Abriendo vídeo de YouTube: {direct_url}"),
                }
            except Exception as e:
                return {"success": False, "error": str(e)}
        return {
            "success": True,
            "action": "search",
            "found": 1,
            "results": [{"id": "", "title": direct_url, "channel": "", "duration": "", "url": direct_url}],
            "message": f"1. [{direct_url}]({direct_url})",
        }

    search_limit = 1 if act == "play" else lim
    results = search_youtube(q, limit=search_limit)

    if act == "play":
        if results:
            top = results[0]
            try:
                _open_url(top["url"])
            except Exception as e:
                return {"success": False, "error": str(e)}
            meta_parts = [p for p in (top.get("channel"), top.get("duration")) if p]
            suffix = f" ({' · '.join(meta_parts)})" if meta_parts else ""
            return {
                "success": True,
                "action": "play",
                "video": top,
                "url": top["url"],
                "title": top["title"],
                "channel": top.get("channel", ""),
                "message": tr(
                    f"▶️ Playing on YouTube: {top['title']}{suffix}",
                    f"▶️ Reproduciendo en YouTube: {top['title']}{suffix}",
                ),
            }

        fallback_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q)
        try:
            _open_url(fallback_url)
        except Exception as e:
            return {"success": False, "error": str(e)}
        return {
            "success": True,
            "action": "play",
            "fallback": True,
            "url": fallback_url,
            "message": tr(
                f"Opened YouTube search for '{q}'",
                f"Abierta búsqueda de YouTube para '{q}'",
            ),
        }

    if not results:
        return {
            "success": False,
            "found": 0,
            "message": tr(
                f"No YouTube videos found for '{q}'.",
                f"No se encontraron vídeos en YouTube para '{q}'.",
            ),
        }

    lines = []
    for idx, r in enumerate(results, 1):
        meta = [p for p in (r.get("channel"), r.get("duration")) if p]
        meta_str = f" — {' · '.join(meta)}" if meta else ""
        lines.append(f"{idx}. [{r['title']}]({r['url']}){meta_str}")
    header = tr(f"YouTube results for '{q}':\n", f"Resultados de YouTube para '{q}':\n")
    return {
        "success": True,
        "action": "search",
        "found": len(results),
        "results": results,
        "message": header + "\n".join(lines),
    }

def get_tool_definitions(lang=None):
    use_lang = lang if lang else BONSAI_LANG
    is_en = (use_lang == "en")

    return [
        {
            "type": "function",
            "function": {
                "name": "control_brightness",
                "description": "Get or set screen brightness for KDE Plasma desktop." if is_en else "Consulta o ajusta el brillo de pantalla del escritorio KDE Plasma.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["get", "set"], "description": "Action: get or set" if is_en else "Acción: get o set"},
                        "percent": {"type": "integer", "description": "Brightness percentage from 0 to 100 if action is set" if is_en else "Porcentaje de 0 a 100 si la acción es set"}
                    },
                    "required": ["action"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "control_volume",
                "description": "Get or set system audio volume or toggle mute." if is_en else "Consulta o ajusta el volumen de audio del sistema o silencia.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["get", "set", "toggle_mute"]},
                        "percent": {"type": "integer", "description": "Volume percentage from 0 to 100 if action is set" if is_en else "Porcentaje de 0 a 100 si la acción es set"}
                    },
                    "required": ["action"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "send_desktop_notification",
                "description": "Send a native desktop notification on KDE Plasma." if is_en else "Envía una notificación emergente nativa al escritorio KDE Plasma.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Notification title" if is_en else "Título de la notificación"},
                        "message": {"type": "string", "description": "Notification message body" if is_en else "Contenido del aviso"}
                    },
                    "required": ["title", "message"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "lock_screen",
                "description": "Instantly lock the current desktop session securely." if is_en else "Bloquea inmediatamente la sesión del escritorio de forma segura.",
                "parameters": {"type": "object", "properties": {}}
            }
        },
        {
            "type": "function",
            "function": {
                "name": "change_wallpaper",
                "description": "Change KDE Plasma desktop wallpaper by theme or image file." if is_en else "Cambia el fondo de pantalla de KDE Plasma según temática o archivo.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query_or_path": {"type": "string", "description": "Theme (e.g. dark, night, mountain, blue) or absolute image path" if is_en else "Tema (ej: oscuro, noche, montaña, azul) o ruta absoluta de imagen"}
                    },
                    "required": ["query_or_path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "launch_application",
                "description": "Launch an installed desktop application (e.g. terminal, kate, firefox, dolphin)." if is_en else "Abre una aplicación instalada en el sistema (ej: terminal, kate, firefox, dolphin).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "app_name": {"type": "string", "description": "App name (terminal, konsole, kate, firefox, dolphin, etc.)" if is_en else "Nombre de la app (terminal, konsole, kate, firefox, dolphin, etc.)"},
                        "target": {"type": "string", "description": "Optional file path or URL to open" if is_en else "Ruta de archivo o URL opcional a abrir"}
                    },
                    "required": ["app_name"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "manage_windows",
                "description": "Manage open desktop windows (tile windows automatically, interactive overview, grid view, show desktop)." if is_en else "Organiza o gestiona las ventanas abiertas en pantalla (mosaico automático de todas las ventanas, vista general interactiva, cuadrícula o mostrar escritorio).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["tile_mosaic", "overview", "grid_view", "show_desktop"],
                            "description": "Action: 'tile_mosaic', 'overview', 'grid_view', 'show_desktop'"
                        }
                    },
                    "required": ["action"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "manage_timer",
                "description": "Create, list, or cancel timers with alarm sound and native notification." if is_en else "Crea, consulta o cancela temporizadores y alarmas con aviso sonoro y notificación nativa.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["set", "list", "cancel"],
                            "description": "Action: 'set', 'list', 'cancel'"
                        },
                        "minutes": {
                            "type": "number",
                            "description": "Duration in minutes (e.g., 5, 10, 0.5 for 30s). Required if action='set'" if is_en else "Duración en minutos (ej: 5, 10, 0.5 para 30 segundos, 0.1 para 6 segundos). Requerido si action='set'"
                        },
                        "label": {
                            "type": "string",
                            "description": "Timer label or purpose (e.g., 'Pizza', 'Coffee', 'Pomodoro', 'Break')" if is_en else "Motivo o etiqueta del temporizador (ej: 'Pizza', 'Café', 'Pomodoro', 'Descanso')"
                        }
                    },
                    "required": ["action"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "create_folder",
                "description": "Create a new folder or directory in user file system (e.g. in Documents, Downloads, Desktop, or personal home)." if is_en else "Crea una nueva carpeta o directorio en el sistema de archivos del usuario (por ejemplo en Documentos, Descargas, Escritorio o en su carpeta personal).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Path or folder name to create (e.g., 'Projects', 'Documents/Workspace', '~/Downloads/Photos')." if is_en else "Ruta o nombre de la carpeta a crear (ej: 'Fotos', 'Documentos/Proyectos', '~/Descargas/Prueba')."
                        }
                    },
                    "required": ["path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "search_files",
                "description": "Search documents or files on the computer by name or content (KDE Baloo). If open_first=true, opens the found document in its default app (Okular, Kate, LibreOffice, etc.)." if is_en else "Busca documentos o archivos en el equipo por nombre o contenido en KDE Plasma. Si open_first=true, abre automáticamente el primer archivo encontrado con su programa predeterminado (ej: Okular para PDF, Kate, LibreOffice).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Filename, extension, or keywords to search (e.g., 'specification', 'invoice.pdf', 'project')." if is_en else "Nombre del archivo, extensión o términos de búsqueda (ej: 'especificacion', 'factura.pdf', 'proyecto', 'presupuesto')."
                        },
                        "open_first": {
                            "type": "boolean",
                            "description": "If true, automatically opens the first found document with default app." if is_en else "Si es true, abre automáticamente el archivo encontrado en su programa predeterminado."
                        },
                        "directory": {
                            "type": "string",
                            "description": "Optional directory to search in (e.g., '~/Documents', '~/Downloads')." if is_en else "Directorio opcional donde acotar la búsqueda (ej: '~/Documentos', '~/Descargas')."
                        }
                    },
                    "required": ["query"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "open_file",
                "description": "Open any existing file or document with default desktop application (Okular for PDF, Kate, LibreOffice, Gwenview, etc.)." if is_en else "Abre cualquier archivo o documento con su aplicación predeterminada de KDE/Linux (Okular para PDF, Kate para texto/código, LibreOffice, Gwenview, etc.).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Path of the file to open." if is_en else "Ruta del archivo a abrir."
                        }
                    },
                    "required": ["path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "read_file_content",
                "description": "Read the text or content of a local file or document (PDF, Python, JavaScript, Markdown, JSON, text, CSV, logs) for analysis or summary." if is_en else "Lee el texto o contenido de un archivo o documento local (PDF, Python, Markdown, JSON, texto, CSV, logs) para resumirlo o analizarlo.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Absolute or relative path to the file to read (e.g. '~/Documents/report.pdf', 'main.py')" if is_en else "Ruta absoluta o relativa del archivo a leer (ej: '~/Documentos/factura.pdf', 'main.py')"
                        }
                    },
                    "required": ["path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "control_media",
                "description": "Control or query media players (Spotify, VLC, browsers, Elisa...) via MPRIS: what is playing, play, pause, next, previous, stop." if is_en else "Controla o consulta reproductores multimedia (Spotify, VLC, navegadores, Elisa...) vía MPRIS: qué suena, reproducir, pausar, siguiente, anterior, parar.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["status", "list", "play", "pause", "play_pause", "next", "previous", "stop"], "description": "Action to perform; 'status' returns the current track" if is_en else "Acción; 'status' devuelve la pista actual"},
                        "player": {"type": "string", "description": "Optional player name (e.g. 'spotify', 'vlc'). Defaults to the one playing" if is_en else "Nombre opcional del reproductor (ej: 'spotify', 'vlc'). Por defecto el que esté sonando"}
                    },
                    "required": ["action"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "play_youtube",
                "description": "Search or play a YouTube video directly in the default web browser. Use action='play' (default) to immediately open the top matching video, or action='search' to list results." if is_en else "Busca o reproduce un vídeo de YouTube directamente en el navegador predeterminado. Usa action='play' (por defecto) para abrir al instante el primer vídeo que coincida, o action='search' para listar opciones.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Search terms or direct YouTube URL (e.g. 'lofi hip hop radio', 'https://youtu.be/...')" if is_en else "Términos de búsqueda o URL directa de YouTube (ej: 'música lo-fi para estudiar', 'https://youtu.be/...')"
                        },
                        "action": {
                            "type": "string",
                            "enum": ["play", "search"],
                            "description": "Action: 'play' (open top video directly, default) or 'search' (return a list of videos)" if is_en else "Acción: 'play' (abrir el primer vídeo directamente, por defecto) o 'search' (devolver lista de vídeos)"
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Maximum number of results when action is 'search' (default 5, max 10)" if is_en else "Número máximo de resultados si action es 'search' (por defecto 5, máx 10)"
                        }
                    },
                    "required": ["query"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "manage_clipboard",
                "description": "Read, check history, copy new text, or clear the system clipboard (KDE Klipper) and mouse selection." if is_en else "Lee el contenido, consulta el historial, copia nuevo texto o limpia el portapapeles de KDE Plasma (Klipper) y la selección de texto en pantalla.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["get", "get_selection", "history", "set", "clear"],
                            "description": "Action: 'get' (read clipboard), 'get_selection' (read mouse selection), 'history' (view recent items), 'set' (copy new text), 'clear' (empty clipboard)" if is_en else "Acción: 'get' (leer portapapeles), 'get_selection' (leer selección de ratón), 'history' (ver historial copiado), 'set' (copiar texto), 'clear' (vaciar portapapeles)"
                        },
                        "text": {
                            "type": "string",
                            "description": "Text to copy to the clipboard when action is 'set'" if is_en else "Texto que se copiará al portapapeles cuando la acción sea 'set'"
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Number of history items to return (default 5, max 20) when action is 'history'" if is_en else "Número de elementos del historial a devolver (por defecto 5, máx 20) si la acción es 'history'"
                        }
                    },
                    "required": ["action"]
                }
            }
        }
    ]

TOOL_DEFINITIONS = get_tool_definitions()

def execute_tool(name, args):
    if name in ["manage_clipboard", "clipboard", "portapapeles", "get_clipboard", "clipboard_history"]:
        act = args.get("action", "get").lower() if isinstance(args.get("action"), str) else "get"
        if name == "get_clipboard":
            act = "get"
        elif name == "clipboard_history":
            act = "history"

        if act in ["get", "read", "leer", "get_clipboard"]:
            return get_clipboard()
        elif act in ["get_selection", "selection", "primary", "seleccion", "selected"]:
            return get_selection()
        elif act in ["history", "historial", "list"]:
            return get_clipboard_history(args.get("limit", 5))
        elif act in ["set", "copy", "copiar", "write"]:
            return set_clipboard(args.get("text") or args.get("content") or "")
        elif act in ["clear", "empty", "vaciar", "limpiar"]:
            return clear_clipboard()
        return {"success": False, "error": f"Acción de portapapeles '{act}' no reconocida"}
    elif name in ["search_files", "find_files", "search_documents"]:
        q = args.get("query") or args.get("name") or args.get("file_name") or args.get("pattern") or ""
        open_first = args.get("open_first", False)
        if "open" in args and args["open"]:
            open_first = True
        return search_files(q, directory=args.get("directory"), open_first=open_first)
    elif name in ["open_file", "open_document", "xdg_open"]:
        p = args.get("path") or args.get("file") or args.get("file_path") or ""
        return open_file(p)
    elif name in ["read_file_content", "read_file", "inspect_file", "leer_archivo"]:
        p = args.get("path") or args.get("file") or args.get("file_path") or ""
        return read_file_content(p)
    elif name in ["create_folder", "create_directory", "mkdir"]:
        path = args.get("path") or args.get("folder_name") or args.get("name") or args.get("directory") or ""
        return create_folder(path)
    elif name in ["control_media", "media_control", "mpris"]:
        return control_media(args.get("action", "status"), args.get("player"))
    elif name in ["play_youtube", "youtube", "search_youtube", "open_youtube", "watch_youtube"]:
        q = args.get("query") or args.get("url") or args.get("video") or args.get("search") or args.get("q") or ""
        default_act = "search" if name == "search_youtube" else "play"
        act = args.get("action") or default_act
        return play_youtube(q, action=act, limit=args.get("limit", 5))
    elif name == "control_brightness":
        act = args.get("action")
        if act == "get":
            return get_brightness()
        return set_brightness(args.get("percent", 50))
    elif name == "control_volume":
        act = args.get("action")
        if act == "get":
            return get_volume()
        elif act == "toggle_mute":
            return toggle_mute()
        return set_volume(args.get("percent", 50))
    elif name == "send_desktop_notification":
        return send_notification(args.get("title", "Bonsai"), args.get("message", ""))
    elif name == "lock_screen":
        return lock_screen()
    elif name == "change_wallpaper":
        return change_wallpaper(args.get("query_or_path", ""))
    elif name == "launch_application":
        return launch_application(args.get("app_name", ""), args.get("target"))
    elif name == "manage_windows":
        return manage_windows(args.get("action", ""))
    elif name == "manage_timer":
        act = args.get("action", "set")
        if act == "set":
            return set_timer(args.get("minutes", 1), args.get("label"))
        elif act == "list":
            return list_timers()
        elif act == "cancel":
            return cancel_timers(args.get("label"))
        return {"success": False, "error": f"Acción '{act}' no reconocida"}
    return {"success": False, "error": f"Herramienta desconocida: {name}"}

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(json.dumps({"error": "No command provided"}))
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "schema":
        print(json.dumps(get_tool_definitions(BONSAI_LANG)))
    elif cmd == "create_folder":
        folder_path = sys.argv[2] if len(sys.argv) >= 3 else ""
        print(json.dumps(create_folder(folder_path)))
    elif cmd == "search_files":
        query = sys.argv[2] if len(sys.argv) >= 3 else ""
        open_first = (sys.argv[3].lower() == "true") if len(sys.argv) >= 4 else False
        print(json.dumps(search_files(query, open_first=open_first)))
    elif cmd == "open_file":
        path = sys.argv[2] if len(sys.argv) >= 3 else ""
        print(json.dumps(open_file(path)))
    elif cmd == "youtube":
        query = sys.argv[2] if len(sys.argv) >= 3 else ""
        action = sys.argv[3] if len(sys.argv) >= 4 else "play"
        print(json.dumps(play_youtube(query, action=action)))
    elif cmd == "read_file":
        path = sys.argv[2] if len(sys.argv) >= 3 else ""
        print(json.dumps(read_file_content(path)))
    elif cmd == "pick_file":
        print(json.dumps(pick_file()))
    elif cmd == "start_ollama":
        print(json.dumps(start_ollama()))
    elif cmd == "check_ollama":
        print(json.dumps(check_ollama_installed()))
    elif cmd == "install_ollama":
        print(json.dumps(install_ollama()))
    elif cmd == "record":
        action = sys.argv[2] if len(sys.argv) >= 3 else "toggle"
        print(json.dumps(record_audio(action)))
    elif cmd == "transcribe":
        print(json.dumps(transcribe_audio()))
    elif cmd == "read_audio":
        print(json.dumps(read_recorded_audio()))
    elif cmd == "speak":
        text = sys.argv[2] if len(sys.argv) >= 3 else ""
        print(json.dumps(speak_text(text)))
    elif cmd == "voice_status":
        print(json.dumps(get_voice_status()))
    elif cmd == "_run_timer":
        if len(sys.argv) >= 3:
            secs = int(float(sys.argv[2]))
            label = sys.argv[3] if len(sys.argv) >= 4 else ""
            _timer_worker(secs, label)
            sys.exit(0)
    elif cmd == "screenshot":
        res = take_screenshot()
        # Print only the base64 string on stdout if successful
        if res.get("success"):
            print(res.get("base64_image", ""))
        else:
            print("")
    elif cmd == "clipboard":
        subcmd = sys.argv[2] if len(sys.argv) >= 3 else "get"
        is_raw = "--raw" in sys.argv
        if is_raw:
            sys.argv.remove("--raw")

        if subcmd == "get":
            res = get_clipboard()
            if is_raw:
                print(res.get("text", ""))
            else:
                print(json.dumps(res))
        elif subcmd in ["selection", "get_selection"]:
            res = get_selection()
            if is_raw:
                print(res.get("text", ""))
            else:
                print(json.dumps(res))
        elif subcmd == "set":
            text = sys.argv[3] if len(sys.argv) >= 4 else ""
            print(json.dumps(set_clipboard(text)))
        elif subcmd == "history":
            lim = int(sys.argv[3]) if len(sys.argv) >= 4 else 5
            print(json.dumps(get_clipboard_history(lim)))
        elif subcmd in ["clear", "empty"]:
            print(json.dumps(clear_clipboard()))
        else:
            print(json.dumps({"error": f"Subcomando de portapapeles desconocido: {subcmd}"}))
    elif cmd == "call":
        if len(sys.argv) < 3:
            print(json.dumps({"error": "No tool name"}))
            sys.exit(1)
        name = sys.argv[2]
        args = {}
        if len(sys.argv) >= 4:
            try:
                args = json.loads(sys.argv[3])
            except Exception:
                pass
        result = execute_tool(name, args)
        print(json.dumps(result))
    else:
        print(json.dumps({"error": f"Unknown command: {cmd}"}))

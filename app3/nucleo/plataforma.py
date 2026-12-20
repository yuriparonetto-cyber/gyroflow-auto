"""
Gyroflow Auto — by Paroneto
Camada de plataforma: tudo que muda entre Mac e Windows fica aqui.
"""
import os, re, shutil, subprocess, sys, json, time
from pathlib import Path

IS_WIN = sys.platform.startswith("win")
NOME_APP = "FlowFPV"   # o nome que a pessoa vê (pastas de dados e de saída guardam o nome antigo de propósito)
IS_MAC = sys.platform == "darwin"
HOME = Path.home()

# ---------------------------------------------------------------- pastas
if IS_WIN:
    APP_DIR = Path(os.environ.get("LOCALAPPDATA", HOME / "AppData/Local")) / "GyroflowAuto"
    LOG_FILE = APP_DIR / "GyroflowAuto.log"
    CACHE_ROOT = APP_DIR / "cache"
    GYRO_DATA = Path(os.environ.get("APPDATA", HOME / "AppData/Roaming")) / "Gyroflow"
    EXE = ".exe"
else:
    APP_DIR = HOME / "Library/Application Support/GyroflowAuto"
    LOG_FILE = HOME / "Library/Logs/GyroflowAuto.log"
    # O Gyroflow da App Store é sandbox: esta é a única pasta fora do container
    # que ele pode ler/escrever (funciona também com o Gyroflow do GitHub).
    CACHE_ROOT = HOME / "Library/Application Support/Gyroflow/GyroflowAuto_cache"
    GYRO_DATA = HOME / "Library/Application Support/Gyroflow"
    EXE = ""

# a cópia de teste ("FlowFPV Teste") tem atalhos próprios, para não desviar os do app normal (ver build/lancador.c)
BIN_DIR = APP_DIR / ("bin_teste" if ((Path(__file__).resolve().parent.parent / "TESTE").exists()
                                     or os.environ.get("GFA3_TESTE")) else "bin")
LUT_DIR = APP_DIR / "luts"

# no Windows, nenhum subprocesso abre janela preta de console
if IS_WIN:
    _NOWIN = 0x08000000  # CREATE_NO_WINDOW
    _orig_popen_init = subprocess.Popen.__init__

    _GRUPO = [None]   # None = ainda não criado; False = não deu para criar; senão (kernel32, handle)

    def _grupo():
        """Grupo do Windows (job) que encerra os programas auxiliares (ffmpeg, Gyroflow) junto com o app, mesmo
        se o app for fechado à força. Sem isso, fechar o app no meio do vídeo leve deixava um ffmpeg órfão
        usando 100% do processador por minutos e escrevendo no mesmo arquivo que o app reaberto."""
        if _GRUPO[0] is None:
            _GRUPO[0] = False
            try:
                import ctypes
                from ctypes import wintypes
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.CreateJobObjectW.restype = wintypes.HANDLE
                k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
                k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
                k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]

                class _Basico(ctypes.Structure):
                    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                                ("SchedulingClass", wintypes.DWORD)]

                class _Io(ctypes.Structure):
                    _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rt", "wt", "ot")]

                class _Estendido(ctypes.Structure):
                    _fields_ = [("Basico", _Basico), ("Io", _Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                                ("PeakJobMemoryUsed", ctypes.c_size_t)]

                h = k32.CreateJobObjectW(None, None)
                info = _Estendido()
                info.Basico.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                if h and k32.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):
                    _GRUPO[0] = (k32, h)          # o handle fica aberto enquanto o app viver
            except Exception:
                pass
        return _GRUPO[0]

    def _popen_init(self, *a, **k):
        k.setdefault("creationflags", _NOWIN)
        _orig_popen_init(self, *a, **k)
        try:
            g = _grupo()
            if g:
                g[0].AssignProcessToJobObject(g[1], int(self._handle))
        except Exception:
            pass

    subprocess.Popen.__init__ = _popen_init


def escondido():
    """Para chamar o Gyroflow no Windows: ele abre um console próprio quando quem chama não tem console (o app
    roda em pythonw), mesmo com CREATE_NO_WINDOW. Com este STARTUPINFO o console nasce oculto.
    Uso: subprocess.Popen(cmd, ..., **P.escondido())"""
    if not IS_WIN:
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0   # SW_HIDE
    return {"startupinfo": si}


def tool(name):
    """ffmpeg / ffprobe / mp4_merge: primeiro o que veio no pacote, depois o sistema."""
    if IS_MAC:      # dentro do próprio .app: os atalhos em BIN_DIR são de quem abriu por último (um app aberto de
        p = Path(__file__).resolve().parents[2] / "bin" / name   # dentro do .dmg os deixava apontando para o nada)
        if p.exists():
            return str(p)
    p = BIN_DIR / (name + EXE)
    if p.exists():
        return str(p)
    w = shutil.which(name)
    if w:
        return w
    for d in ("/opt/homebrew/bin", "/usr/local/bin"):
        if Path(d, name).exists():
            return str(Path(d, name))
    return name


def desktop_dir():
    if IS_WIN:
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)  # CSIDL_DESKTOPDIRECTORY
            if buf.value:
                return Path(buf.value)
        except Exception:
            pass
    return HOME / "Desktop"


def saida_dir():
    """Pasta padrão dos vídeos estabilizados: Filmes/Gyroflow Auto (Mac) ou Vídeos/Gyroflow Auto (Windows).
    Fica fora da Mesa/Documentos, que o iCloud (e o OneDrive) sincronizam: vídeo de vários GB não deve subir para a nuvem."""
    if IS_WIN:
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            ctypes.windll.shell32.SHGetFolderPathW(None, 0x0E, None, 0, buf)  # CSIDL_MYVIDEO
            if buf.value:
                return Path(buf.value) / "Gyroflow Auto"
        except Exception:
            pass
        return HOME / "Videos" / "Gyroflow Auto"
    return HOME / "Movies" / "Gyroflow Auto"


def gyroflow_candidates():
    """Todos os lugares onde o Gyroflow costuma estar: App Store, download do site/GitHub (.dmg ou .zip),
    instalador do Windows, versão portátil e Microsoft Store."""
    c = []
    if IS_MAC:
        for base in (Path("/Applications"), HOME / "Applications", HOME / "Downloads", HOME / "Desktop"):
            c.append(base / "Gyroflow.app")
            try:
                c += sorted(base.glob("Gyroflow*.app"), reverse=True)  # ex.: "Gyroflow 1.6.0.app"
                c += sorted(base.glob("Gyroflow*/Gyroflow*.app"), reverse=True)  # .zip descompactado
            except Exception:
                pass
        try:  # Spotlight: acha o app em qualquer pasta (App Store ou baixado)
            r = subprocess.run(["mdfind", "kMDItemCFBundleIdentifier == 'xyz.gyroflow*'"],
                               capture_output=True, text=True, timeout=10)
            c += [Path(x) for x in r.stdout.splitlines() if x.endswith(".app")]
        except Exception:
            pass
        return [a / "Contents/MacOS/gyroflow" for a in c]
    if IS_WIN:
        bases = [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"), str(HOME / "Downloads"), str(HOME / "Desktop"),
                 "C:\\"]
        for base in bases:
            c += [Path(base, "Gyroflow", "Gyroflow.exe"), Path(base, "Gyroflow", "gyroflow.exe")]
            try:
                c += sorted(Path(base).glob("[Gg]yroflow*/[Gg]yroflow.exe"), reverse=True)
                c += sorted(Path(base).glob("[Gg]yroflow*/[Gg]yroflow*/[Gg]yroflow.exe"), reverse=True)
            except Exception:
                pass
        # instalado pelo instalador: o Windows guarda onde foi instalado
        try:
            import winreg
            for raiz in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for sub in (r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
                            r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
                    try:
                        k = winreg.OpenKey(raiz, sub)
                    except OSError:
                        continue
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            sk = winreg.OpenKey(k, winreg.EnumKey(k, i))
                            nome = str(winreg.QueryValueEx(sk, "DisplayName")[0])
                            if "gyroflow" in nome.lower():
                                loc = winreg.QueryValueEx(sk, "InstallLocation")[0]
                                if loc:
                                    c.append(Path(loc, "Gyroflow.exe"))
                        except OSError:
                            pass
        except Exception:
            pass
        # Microsoft Store: atalho de execução em WindowsApps (nem todo pacote cria)…
        wa = Path(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps")
        c += [wa / "gyroflow.exe", wa / "Gyroflow.exe"]
        try:
            c += sorted(wa.glob("*[Gg]yroflow*/[Gg]yroflow.exe"))
        except Exception:
            pass
        # …e a pasta do pacote da loja (C:\Program Files\WindowsApps\<pacote>), que o Windows guarda no registro.
        # Essa pasta não dá para listar nem escolher pelo seletor de arquivos, mas o Gyroflow.exe roda direto dela.
        c += _gyroflow_da_loja()
        return c
    return []


def _gyroflow_da_loja():
    """Gyroflow instalado pela Microsoft Store (mais novo primeiro). [] se não houver."""
    achados = []
    try:
        import winreg
        base = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, base)
        for i in range(winreg.QueryInfoKey(k)[0]):
            try:
                nome = winreg.EnumKey(k, i)
                if "gyroflow" not in nome.lower():
                    continue
                raiz = winreg.QueryValueEx(winreg.OpenKey(k, nome), "PackageRootFolder")[0]
                if raiz:
                    achados.append(Path(raiz, "Gyroflow.exe"))
            except OSError:
                pass
    except Exception:
        pass
    return sorted(achados, key=lambda x: _versao_no_nome(x.parent.name), reverse=True)


def _versao_no_nome(nome):
    """'29160AdrianRoss.Gyroflow_1.71.2961.0_arm64__q81…' -> (1, 71, 2961, 0)"""
    m = re.search(r"_(\d+(?:\.\d+)+)_", nome)
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def find_gyroflow(cfg):
    p = cfg.get("gyroflow_path")
    if p and Path(p).exists():
        return p
    for c in gyroflow_candidates():
        try:
            if c.exists() and (IS_WIN or os.access(c, os.X_OK)):
                return str(c)
        except OSError:
            pass
    return shutil.which("gyroflow") or shutil.which("Gyroflow")


def gyroflow_versao(exe):
    """Versão do Gyroflow (só para o log); None se não der para saber."""
    try:
        if IS_MAC:
            import plistlib
            info = Path(exe).parents[1] / "Info.plist"
            return plistlib.loads(info.read_bytes()).get("CFBundleShortVersionString")
        return None  # no Windows rodar o .exe sem vídeo pode abrir a janela do Gyroflow
    except Exception:
        return None


_LOJA = {}


def gyroflow_da_loja(exe):
    """O Gyroflow da App Store roda isolado e só abre arquivo dentro da pasta dele; o do site (gyroflow.xyz)
    lê de qualquer lugar. Na dúvida vale o isolado: o app copia para a pasta dele e funciona nos dois."""
    if not IS_MAC:
        return False
    if not exe:
        return True
    try:
        st = Path(exe).stat()
        chave = (str(exe), st.st_mtime, st.st_ino)   # trocaram o app no mesmo lugar: confere de novo
    except OSError:
        return True
    if chave not in _LOJA:
        _LOJA.clear()
        _LOJA[chave] = _isolado(Path(exe))
    return _LOJA[chave]


def _isolado(exe: Path):
    app = next((x for x in exe.parents if x.suffix == ".app"), None)
    if not app:
        return False          # binário solto (compilado, Homebrew): não tem a trava da loja
    if (app / "Contents" / "_MASReceipt").exists():
        return True
    try:
        r = subprocess.run(["/usr/bin/codesign", "-d", "--entitlements", "-", "--xml", str(app)],
                           capture_output=True, timeout=20)
        if r.returncode != 0:
            return True
        txt = r.stdout.decode("utf-8", "ignore")
        return bool(re.search(r"com\.apple\.security\.app-sandbox</key>\s*<true\s*/>", txt))
    except Exception:
        return True


def gyro_default_preset():
    for p in (GYRO_DATA / "lens_profiles" / "default.gyroflow",):
        if p.exists():
            return p
    return None


def output_folder_url(folder: Path):
    if IS_WIN:
        return "file:///" + str(folder).replace("\\", "/").rstrip("/") + "/"
    return "file://" + str(folder) + "/"


# ---------------------------------------------------------------- cartões
_MAC_IGNORE = {"Macintosh HD", "Recovery", "Preboot", "VM", "Data"}


def mounted_volumes():
    """{chave: Path} dos volumes montados (Mac: /Volumes/*, Windows: D:\\ ... Z:\\)."""
    vols = {}
    if IS_WIN:
        import string, ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i, letter in enumerate(string.ascii_uppercase):
            if mask & (1 << i) and letter not in ("A", "B", "C"):
                vols[letter] = Path(f"{letter}:\\")
    else:
        try:
            for p in Path("/Volumes").iterdir():
                if p.is_dir() and p.name not in _MAC_IGNORE:
                    vols[p.name] = p
        except Exception:
            pass
    return vols


def volume_label(vol: Path):
    if IS_WIN:
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(261)
            ctypes.windll.kernel32.GetVolumeInformationW(str(vol), buf, 261, None, None, None, None, 0)
            return f"{buf.value or 'Cartão'} ({str(vol)[:2]})"
        except Exception:
            return str(vol)
    return vol.name


# o que as câmeras deixam na raiz do cartão; um HD de trabalho sempre tem outras pastas
_SO_DE_CAMERA = {"dcim", "misc", "private", "lost.dir", "mp_root", "avf_info", "android", "system volume information",
                 "$recycle.bin", "autorun.inf"}
# arquivos soltos na raiz: atalhos e índices da câmera, e vídeos dela estabilizados (o app copia para lá)
_SOLTO_DE_CAMERA = re.compile(r".+\.(url|db|log|bk)|(g[a-z0-9]{3}\d{4}|dji_\d).*\.(mp4|mov)(\.part)?", re.I)


def _midia_removivel(vol: Path):
    if IS_WIN:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(str(vol)) == 2   # DRIVE_REMOVABLE
    import plistlib
    r = subprocess.run(["diskutil", "info", "-plist", str(vol)], capture_output=True, timeout=20)
    d = plistlib.loads(r.stdout)
    return bool(d.get("RemovableMedia")) or d.get("BusProtocol") == "Secure Digital"


def e_cartao(vol: Path):
    """É cartão (ou câmera) de verdade, e não um HD/SSD que por acaso tem uma pasta DCIM? Na dúvida, não é."""
    try:
        if _midia_removivel(vol):
            return True
    except Exception:
        pass
    try:      # leitores que se apresentam como disco fixo: vale se só houver coisas de câmera na raiz
        itens = [p for p in Path(vol).iterdir() if not p.name.startswith(".")]
        return bool(itens) and all(p.name.lower() in _SO_DE_CAMERA
                                   or (p.is_file() and _SOLTO_DE_CAMERA.fullmatch(p.name)) for p in itens)
    except OSError:
        return False


def e_fat32(vol: Path):
    """Cartão em FAT (até 32 GB): não aceita arquivo de 4 GB ou mais. Na dúvida, deixa tentar."""
    try:
        if IS_WIN:
            import ctypes
            nome = ctypes.create_unicode_buffer(32)
            ctypes.windll.kernel32.GetVolumeInformationW(str(vol)[:2] + "\\", None, 0, None, None, None, nome, 32)
            return nome.value.upper().startswith("FAT")
        import plistlib
        r = subprocess.run(["diskutil", "info", "-plist", str(vol)], capture_output=True, timeout=20)
        return plistlib.loads(r.stdout).get("FilesystemType") == "msdos"
    except Exception:
        return False


def ejetar(vol: Path):
    """Ejeta o cartão como o Finder/Explorer faz, nunca à força: com algum programa usando, não ejeta.
    Devolve (deu certo, motivo)."""
    try:
        return _ejetar_windows(vol) if IS_WIN else _ejetar_mac(vol)
    except Exception as e:
        return False, str(e)


def _ejetar_mac(vol: Path):
    if not os.path.ismount(vol):
        return False, "o cartão não está mais conectado"
    r = subprocess.run(["diskutil", "eject", str(vol)], capture_output=True, text=True, errors="replace", timeout=60)
    if r.returncode == 0 or not os.path.ismount(vol):   # desmontado já é seguro tirar (há leitor que não "ejeta")
        return True, ""
    txt = (r.stderr or "") + (r.stdout or "")
    m = re.search(r"dissented by PID \d+ \((.+?)\)", txt)
    if m:
        dono = re.search(r"/([^/]+)\.app/", m.group(1))
        return False, f"em uso por {dono.group(1) if dono else Path(m.group(1)).name}"
    return False, "em uso por outro programa" if "unmount" in txt.lower() else txt.strip()[:200]


def _ejetar_windows(vol: Path):
    """Trava, desmonta e ejeta o volume. A trava só é dada com todos os arquivos fechados: nada se perde."""
    import ctypes
    from ctypes import wintypes as W
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = W.HANDLE
    k.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p, W.DWORD, W.DWORD, W.HANDLE]
    k.DeviceIoControl.argtypes = [W.HANDLE, W.DWORD, ctypes.c_void_p, W.DWORD, ctypes.c_void_p, W.DWORD,
                                  ctypes.POINTER(W.DWORD), ctypes.c_void_p]
    k.CloseHandle.argtypes = [W.HANDLE]
    h = k.CreateFileW("\\\\.\\" + str(vol)[:2], 0x80000000 | 0x40000000, 1 | 2, None, 3, 0, None)
    if not h or h == ctypes.c_void_p(-1).value:
        return False, f"o Windows não deixou abrir o cartão (código {ctypes.get_last_error()})"
    n = W.DWORD()

    def manda(codigo, dados=None):
        return bool(k.DeviceIoControl(h, codigo, dados, len(dados) if dados else 0, None, 0, ctypes.byref(n), None))
    try:
        for _ in range(6):
            if manda(0x00090018):            # FSCTL_LOCK_VOLUME
                break
            time.sleep(0.5)
        else:
            return False, "em uso por outro programa"
        if not manda(0x00090020):            # FSCTL_DISMOUNT_VOLUME
            return False, f"o Windows não desmontou o cartão (código {ctypes.get_last_error()})"
        manda(0x002D4804, b"\0")            # IOCTL_STORAGE_MEDIA_REMOVAL: libera a retirada
        if not manda(0x002D4808):            # IOCTL_STORAGE_EJECT_MEDIA
            return False, f"o leitor não aceitou ejetar (código {ctypes.get_last_error()})"
        return True, ""
    finally:
        k.CloseHandle(h)


# ---------------------------------------------------------------- avisos e janelas
def _esc_as(s):
    return s.replace("\\", "\\\\").replace('"', '\\"')


def para_lixo(p):
    """Manda um arquivo para o Lixo do sistema (o do próprio disco). Se não der, levanta erro: nunca apaga de vez."""
    p = Path(p)
    if IS_MAC:
        from Foundation import NSURL, NSFileManager
        ok, _, erro = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
            NSURL.fileURLWithPath_(str(p)), None, None)
        if not ok:
            raise OSError(str(erro.localizedDescription()) if erro else "o macOS recusou")
    elif IS_WIN:
        import ctypes
        from ctypes import wintypes as W

        class Op(ctypes.Structure):
            _fields_ = [("hwnd", W.HWND), ("wFunc", W.UINT), ("pFrom", W.LPCWSTR), ("pTo", W.LPCWSTR),
                        ("fFlags", W.WORD), ("fAnyOperationsAborted", W.BOOL), ("hNameMappings", W.LPVOID),
                        ("lpszProgressTitle", W.LPCWSTR)]
        # FO_DELETE com ALLOWUNDO | NOCONFIRMATION | NOERRORUI | WANTNUKEWARNING (disco sem Lixeira: o Windows pergunta)
        op = Op(None, 3, str(p) + "\0", None, 0x40 | 0x10 | 0x400 | 0x4000, False, None, None)
        r = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if r or op.fAnyOperationsAborted or p.exists():
            raise OSError(f"o Windows recusou (código {r})")
    else:
        raise OSError("sem Lixo neste sistema")


def notify(title, msg, sound=None):
    try:
        if IS_MAC:
            s = f'display notification "{_esc_as(msg)}" with title "{NOME_APP}" subtitle "{_esc_as(title)}"'
            if sound:
                s += f' sound name "{sound}"'
            subprocess.run(["osascript", "-e", s], capture_output=True, timeout=10)
        elif IS_WIN:
            t = (title or "").replace("'", "''")
            m = (msg or "").replace("'", "''")
            ps = ("Add-Type -AssemblyName System.Windows.Forms;Add-Type -AssemblyName System.Drawing;"
                  "$n=New-Object System.Windows.Forms.NotifyIcon;$n.Icon=[System.Drawing.SystemIcons]::Information;"
                  f"$n.Visible=$true;$n.ShowBalloonTip(6000,'{NOME_APP} — {t}','{m}','Info');Start-Sleep 7;$n.Dispose()")
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps])
    except Exception:
        pass


def ask_event_name(default, card_desc):
    """Janela de EVENTO NOVO. Se ninguém responder em 90 s, usa o nome padrão. None = ignorar."""
    if IS_MAC:
        script = (
            f'display dialog "Cartão detectado: {_esc_as(card_desc)}\\n\\nEVENTO NOVO — nome da pasta na Área de Trabalho:\\n'
            f'(se não responder em 90 s, usa o nome abaixo)" default answer "{_esc_as(default)}" with title "{NOME_APP}" '
            f'buttons {{"Ignorar este cartão", "Estabilizar"}} default button "Estabilizar" giving up after 90'
        )
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if r.returncode != 0:
            return None
        out = r.stdout.strip()
        m = re.search(r"button returned:([^,]*)", out)
        if m and m.group(1) == "Ignorar este cartão":
            return None
        m = re.search(r"text returned:(.*?)(, gave up:.*)?$", out)
        name = (m.group(1) if m else default).strip()
    else:
        py = sys.executable
        if IS_WIN and py.lower().endswith("python.exe") and Path(py[:-10] + "pythonw.exe").exists():
            py = py[:-10] + "pythonw.exe"
        r = subprocess.run([py, str(Path(__file__).with_name("dialogo.py")), default, card_desc],
                           capture_output=True, text=True, encoding="utf-8")
        out = (r.stdout or "").strip()
        if not out or out == "__IGNORAR__":
            return None
        name = out
    name = re.sub(r'[/:\\*?"<>|]', "-", name).strip()
    return name or default or None


def set_file_dates(path: Path, birth: float, mtime: float):
    os.utime(path, (mtime, mtime))
    if IS_MAC:
        from datetime import datetime
        try:
            subprocess.run(["SetFile", "-d", datetime.fromtimestamp(birth).strftime("%m/%d/%Y %H:%M:%S"), str(path)],
                           capture_output=True)
        except Exception:
            pass


def kill_tree(proc):
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            import signal
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        proc.kill()


def encerrar_filhos():
    """Ao sair do app: mata tudo que ele abriu e ainda está rodando (Gyroflow, ffmpeg, corgpu), inclusive o que
    estava pausado. No Windows o grupo (job) já faz isso. Devolve quantos processos encerrou."""
    if IS_WIN:
        return 0
    import signal
    try:
        saida = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return 0
    filhos = {}
    for linha in saida.split("\n"):
        try:
            pid, pai = (int(x) for x in linha.split())
        except ValueError:
            continue
        filhos.setdefault(pai, []).append(pid)
    alvos, pilha = [], [os.getpid()]
    while pilha:
        for f in filhos.get(pilha.pop(), []):
            alvos.append(f)
            pilha.append(f)
    n = 0
    for pid in alvos:
        try:
            os.kill(pid, signal.SIGKILL)
            n += 1
        except OSError:
            pass
    return n


def suspend(proc, pausar=True):
    """Congela (pausar=True) ou continua o processo do render, sem perder o progresso."""
    try:
        if IS_WIN:
            import ctypes
            k32, nt = ctypes.windll.kernel32, ctypes.windll.ntdll
            k32.OpenProcess.restype = ctypes.c_void_p
            k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            nt.NtSuspendProcess.argtypes = [ctypes.c_void_p]
            nt.NtResumeProcess.argtypes = [ctypes.c_void_p]
            h = k32.OpenProcess(0x0800, False, proc.pid)  # PROCESS_SUSPEND_RESUME
            if h:
                (nt.NtSuspendProcess if pausar else nt.NtResumeProcess)(h)
                k32.CloseHandle(h)
        else:
            import signal
            os.killpg(proc.pid, signal.SIGSTOP if pausar else signal.SIGCONT)
        return True
    except Exception:
        return False


def manter_acordado(segundos=90):
    """Impede o computador de dormir pelos próximos ~segundos (chame de novo enquanto houver trabalho).
    A tela também fica acesa: com ela apagada o sistema bloqueia a sessão, e com a sessão bloqueada a placa de
    vídeo pode parar o Gyroflow no meio (o vídeo recomeçava do zero).
    Mac: caffeinate. Windows: zera o contador de inatividade (SetThreadExecutionState)."""
    try:
        if IS_MAC:
            subprocess.Popen(["caffeinate", "-d", "-i", "-m", "-s", "-t", str(int(segundos))],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif IS_WIN:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x00000001 | 0x00000002)  # SYSTEM + DISPLAY_REQUIRED
    except Exception:
        pass


def popen_group_kwargs():
    return {} if IS_WIN else {"start_new_session": True}


def prioridade_baixa():
    """Para trabalho de fundo (vídeo leve da prévia): no Windows roda abaixo da prioridade normal, para não
    travar a máquina nem disputar com a estabilização. Uso: subprocess.Popen(cmd, ..., **P.prioridade_baixa())"""
    return {"creationflags": 0x08000000 | 0x00004000} if IS_WIN else {}   # CREATE_NO_WINDOW | BELOW_NORMAL


class SingleInstance:
    """Trava exclusiva do sistema: impossível rodar dois motores."""

    def __init__(self, path: Path):
        self.fh = open(path, "a+")
        try:
            if IS_WIN:
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.ok = True
        except OSError:
            self.ok = False


def pid_alive(pid):
    """Processo ainda existe? (no Windows, os.kill mataria o processo — por isso o ctypes)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if IS_WIN:
        import ctypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def open_path(p):
    """Abre pasta/arquivo no Finder / Explorer."""
    if IS_WIN:
        os.startfile(str(p))
    else:
        subprocess.Popen(["open", str(p)])


def write_status(estado, detalhe="", **extra):
    """status.json lido pelo painel. extra: pct, eta, fila, evento…"""
    try:
        d = {"estado": estado, "detalhe": detalhe, "pid": os.getpid(), "t": time.time()}
        d.update(extra)
        import threading
        tmp = APP_DIR / f"status.{os.getpid()}.{threading.get_ident()}.tmp"
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, APP_DIR / "status.json")
    except Exception:
        pass


# ---------------------------------------------------------------- monitor onde a janela está
def tela_em(x, y):
    """Tamanho (largura, altura) do monitor que contém o ponto (x, y) da tela, em pontos. None se não souber."""
    try:
        if IS_MAC:
            return _tela_mac(x, y)
        if IS_WIN:
            import ctypes
            from ctypes import wintypes

            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
            u32 = ctypes.windll.user32
            u32.MonitorFromPoint.restype = ctypes.c_void_p
            u32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            u32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]
            h = u32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if h and u32.GetMonitorInfoW(h, ctypes.byref(mi)):
                r = mi.rcMonitor
                return (r.right - r.left, r.bottom - r.top)
    except Exception:
        pass
    return None


_OBJC = {}


def _tela_mac(x, y):
    import ctypes
    import ctypes.util
    import platform as _pf
    if not _OBJC:
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        _OBJC.update(objc=objc)

    class CGRect(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("w", ctypes.c_double), ("h", ctypes.c_double)]
    objc = _OBJC["objc"]
    sel = objc.sel_registerName

    def manda(obj, nome, restype=ctypes.c_void_p, argtypes=(), *args):
        f = ctypes.cast(objc.objc_msgSend, ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes))
        return f(obj, sel(nome), *args)

    def moldura(scr):
        if _pf.machine() == "x86_64":   # struct grande volta por ponteiro escondido no Intel
            f = ctypes.cast(objc.objc_msgSend_stret, ctypes.CFUNCTYPE(CGRect, ctypes.c_void_p, ctypes.c_void_p))
            return f(scr, sel(b"frame"))
        return manda(scr, b"frame", CGRect)
    telas = manda(objc.objc_getClass(b"NSScreen"), b"screens")
    n = manda(telas, b"count", ctypes.c_ulong)
    if not n:
        return None
    rs = [moldura(manda(telas, b"objectAtIndex:", ctypes.c_void_p, (ctypes.c_ulong,), i)) for i in range(n)]
    h0 = rs[0].h   # a tela principal define a origem (Cocoa conta de baixo para cima)
    cy = h0 - y
    for r in rs:
        if r.x <= x < r.x + r.w and r.y <= cy < r.y + r.h:
            return (int(r.w), int(r.h))
    return None

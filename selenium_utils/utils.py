import os
import subprocess
from typing import TypeVar

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait as WDWait

lazy from .driver import SeleniumDriver
lazy from .element import SeleniumElement

# Drivers alternativos em https://sites.google.com/chromium.org/driver/
# Instalados com snap install chromium no ubuntu (chromium é só via snap agora)
DEFAULT_BIN_PATH = "/usr/bin/chromium"
SNAP_BIN_PATH = "/snap/bin/chromium"

T = TypeVar("T")


def remove_tags(text: str):
    while True:
        index_tag_start = text.find("<")
        index_tag_end = text.find(">", index_tag_start)
        if index_tag_start == -1 or index_tag_end == -1:
            break
        text = text[:index_tag_start] + text[(index_tag_end + 1):]
    return text


def wait_for(parent: SeleniumElement | SeleniumDriver,
             selector: str, by: str = By.CSS_SELECTOR, timeout: int = 10) -> list[SeleniumElement]:

    # parent can be either a SeleniumDriver or a SeleniumElement
    selenium_driver = parent.driver if isinstance(parent, SeleniumElement) else parent

    try:
        def search():
            found_elems = parent.webelement.find_elements(by, selector) if isinstance(parent, SeleniumElement) \
                else selenium_driver.raw().find_elements(by, selector)
            selenium_driver.logfunc(f"Found {len(found_elems)} elements searching for {selector}")
            return [SeleniumElement(e, selenium_driver) for e in found_elems]

        wait = WDWait(selenium_driver.raw(), poll_frequency=1, timeout=timeout)
        return wait.until(lambda _: search())
    except TimeoutException:
        selenium_driver.logfunc("Timeout reached while searching for " + selector)
        return []


def extract_diagnostics(profile_dir: str):
    diagnostics: dict[str, str] = {}

    # 1. Memória do CONTAINER
    # cgroup v2 (padrão atual)
    if os.path.exists("/sys/fs/cgroup/memory.current"):
        var_usage = int(subprocess.check_output("cat /sys/fs/cgroup/memory.current", shell=True, text=True).strip())
        limit_str = subprocess.check_output("cat /sys/fs/cgroup/memory.max", shell=True, text=True).strip()
        var_limit = int(limit_str) if limit_str != "max" else -1

        if var_limit != -1:
            var_available = var_limit - var_usage
            diagnostics["memory_container"] = (
                f"Uso: {var_usage // 1024 // 1024} MB | "
                f"Limite: {var_limit // 1024 // 1024} MB | "
                f"Disponível: {var_available // 1024 // 1024} MB"
            )
        else:
            diagnostics["memory_container"] = f"Uso: {var_usage // 1024 // 1024} MB | Limite: ilimitado"
    # fallback cgroup v1 (imagens antigas)
    elif os.path.exists("/sys/fs/cgroup/memory/memory.usage_in_bytes"):
        var_usage = int(subprocess.check_output("cat /sys/fs/cgroup/memory/memory.usage_in_bytes",
                                                shell=True, text=True).strip())
        var_limit = int(subprocess.check_output("cat /sys/fs/cgroup/memory/memory.limit_in_bytes",
                                                shell=True, text=True).strip())
        var_available = var_limit - var_usage
        diagnostics["memory_container"] = (
            f"Uso: {var_usage // 1024 // 1024} MB | "
            f"Limite: {var_limit // 1024 // 1024} MB | "
            f"Disponível: {var_available // 1024 // 1024} MB"
        )
    else:
        diagnostics["memory_container"] = "Cgroup não encontrado"

    # 2. /dev/shm (mesmo com --disable-dev-shm-usage, vale conferir)
    diagnostics["shm"] = subprocess.check_output("df -h /dev/shm", shell=True, text=True)

    # 3. Quantidade de PIDs atuais + limite do container (cgroup v1 e v2)
    current_pids = subprocess.check_output("ps -eo pid --no-headers | wc -l", shell=True, text=True).strip()
    diagnostics["pids_current"] = current_pids

    # cgroup v1 e v2 (funciona na maioria das imagens selenium)
    for cgroup in ["v1", "v2"]:
        if cgroup == "v1":
            var_limit_cmd = "cat /sys/fs/cgroup/pids/pids.max 2>/dev/null || echo 'N/A'"
            var_usage_cmd = "cat /sys/fs/cgroup/memory/memory.usage_in_bytes 2>/dev/null " \
                            "&& cat /sys/fs/cgroup/memory/memory.limit_in_bytes 2>/dev/null || echo 'N/A'"
        else:
            var_limit_cmd = "cat /sys/fs/cgroup/pids.max 2>/dev/null || echo 'N/A'"
            var_usage_cmd = "cat /sys/fs/cgroup/memory.current 2>/dev/null " \
                            "&& cat /sys/fs/cgroup/memory.max 2>/dev/null || echo 'N/A'"

        pids_limit = subprocess.check_output(var_limit_cmd, shell=True, text=True).strip()  # nosec: B602
        mem_limit = subprocess.check_output(var_usage_cmd, shell=True, text=True).strip()  # nosec: B602
        diagnostics[f"pids_limit_{cgroup}"] = pids_limit
        diagnostics[f"memory_cgroup_{cgroup}"] = mem_limit

    # 4. /tmp (não pode ser pequeno!)
    diagnostics["tmp_mount"] = subprocess.check_output("findmnt -T /tmp -o SOURCE,TARGET,FSTYPE,OPTIONS",
                                                       shell=True, text=True).strip()
    diagnostics["tmp_df"] = subprocess.check_output("df -h /tmp", shell=True, text=True).strip()
    diagnostics["tmp_ls"] = subprocess.check_output("ls -ld /tmp", shell=True, text=True).strip()

    # 5. Últimas linhas do log do Chrome (se habilitado)
    with open(os.path.join(profile_dir, "chrome_debug.log"), "r", encoding="utf-8", errors="ignore") as f:
        diagnostics["chrome_log"] = "".join(f.readlines()[-30:])

    # Exibe tudo de forma organizada
    var_diagtext = "\n" + "=" * 60 + "DIAGNÓSTICO DO CRASH\n" + "=" * 60
    for key, value in diagnostics.items():
        var_diagtext += f"\n🔹 {key.upper()}: {value.strip()}"
    var_diagtext += "\n" + "=" * 60

    return var_diagtext

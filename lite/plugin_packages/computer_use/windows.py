"""Bounded Windows actions. Model output is data, never a command line or a click."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

_READ_WINDOW = r"""
$ErrorActionPreference = 'Stop'
$inputReader = [IO.StreamReader]::new([Console]::OpenStandardInput(), [Text.Encoding]::UTF8)
$request = ConvertFrom-Json -InputObject $inputReader.ReadToEnd()
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]([long]$request.handle))
if ($root.Current.ProcessId -ne $request.pid) { throw 'The target window changed.' }
$windowsRoot = $env:SystemRoot.TrimEnd('\')
$packages = [IO.Path]::Combine($env:ProgramFiles, 'WindowsApps')
$calculatorPath = Join-Path $packages 'Microsoft.WindowsCalculator_*\CalculatorApp.exe'
$notepadPath = Join-Path $packages 'Microsoft.WindowsNotepad_*\Notepad\Notepad.exe'
$processPaths = @{}
$draft = $request.draft -and $root.Current.Name -match ('^\*?' + [regex]::Escape([string]$request.draft) + '(?:\.txt)? - ')
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$queue = [Collections.Generic.Queue[object]]::new()
$queue.Enqueue($root)
$rows = [Collections.Generic.List[object]]::new()
for ($i = 0; $i -lt 100 -and $queue.Count -gt 0; $i++) {
    $node = $queue.Dequeue()
    try {
        $p = $node.Current
        if ($p.IsPassword -or $p.IsOffscreen) { continue }
        $name = [string]$p.Name
        $type = $p.ControlType.ProgrammaticName
        $control = $node.GetRuntimeId() -join ':'
        $click = $false
        $typeText = $false
        $invoke = $null
        $value = $null
        if (-not $processPaths.ContainsKey($p.ProcessId)) {
            $processPaths[$p.ProcessId] = ''
            try { $processPaths[$p.ProcessId] = [Diagnostics.Process]::GetProcessById($p.ProcessId).MainModule.FileName } catch { }
        }
        $path = $processPaths[$p.ProcessId]
        $safeButton = ($path -like $calculatorPath -and $p.AutomationId -match '^(num[0-9]|plus|minus|multiply|divide|equal|clear|decimalSeparator)Button$') -or
            ($path -eq "$windowsRoot\explorer.exe" -and $p.AutomationId -in @('BackButton','ForwardButton','UpButton'))
        if ($safeButton -and $type -eq 'ControlType.Button' -and $p.IsEnabled) {
            $click = $node.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern,[ref]$invoke)
        }
        $notepad = $path -eq "$windowsRoot\System32\notepad.exe" -or $path -like $notepadPath
        if ($draft -and $notepad -and $p.ProcessId -eq $request.pid -and $type -in @('ControlType.Edit','ControlType.Document') -and $p.IsEnabled) {
            $typeText = $node.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,[ref]$value) -and -not $value.Current.IsReadOnly
        }
        if ($request.operation -ne 'inspect' -and $request.control -eq $control) {
            if ($request.operation -eq 'click' -and $click) { $invoke.Invoke() }
            elseif ($request.operation -eq 'type' -and $typeText) {
                $newText = $value.Current.Value + [string]$request.text
                if ($newText.Length -gt 30000) { throw 'Draft size limit.' }
                $value.SetValue($newText)
            } else { throw 'This control does not allow that action.' }
            [Console]::Write('{"complete":true}')
            exit
        }
        if ($request.operation -eq 'inspect' -and ($name -or $click -or $typeText)) {
            $rows.Add([ordered]@{type=$type; label=$name.Substring(0,[Math]::Min(240,$name.Length)); control=$control; click=$click; type_text=$typeText})
        }
        $pattern = $null
        if ($type -eq 'ControlType.Document' -and $node.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern,[ref]$pattern)) {
            $rows.Add([ordered]@{type='document excerpt'; label=$pattern.DocumentRange.GetText(2000)})
        }
        $child = $walker.GetFirstChild($node)
        for ($j = 0; $child -and $j -lt 22; $j++) {
            $queue.Enqueue($child)
            $child = $walker.GetNextSibling($child)
        }
    } catch [System.Windows.Automation.ElementNotAvailableException] { }
}
if ($request.operation -ne 'inspect') { throw 'The control is no longer available.' }
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::Write((ConvertTo-Json -InputObject @($rows.ToArray()) -Depth 3 -Compress))
"""


def _user32():
    native = ctypes.WinDLL("user32", use_last_error=True)
    for name in ("IsWindowVisible", "IsIconic", "SetForegroundWindow"):
        getattr(native, name).argtypes = [wintypes.HWND]
    native.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    native.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    native.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    native.GetForegroundWindow.restype = wintypes.HWND
    return native


def windows() -> dict[int, tuple[int, str]]:
    native = _user32()
    found = {}
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def visit(handle, _):
        title = ctypes.create_unicode_buffer(241)
        if native.IsWindowVisible(handle) and native.GetWindowTextW(handle, title, len(title)):
            pid = wintypes.DWORD()
            native.GetWindowThreadProcessId(handle, ctypes.byref(pid))
            if not title.value.startswith("Jarvis Lite"):
                found[handle] = (pid.value, title.value)
        return len(found) < 40

    native.EnumWindows(visit, 0)
    return found


def _control_request(handle: int, pid: int, draft: str | None = None, operation: str = "inspect",
                     control: str | None = None, text: str | None = None):
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _READ_WINDOW],
        input=json.dumps({"handle": handle, "pid": pid, "draft": draft, "operation": operation,
                          "control": control, "text": text}).encode(),
        capture_output=True, timeout=10,
        creationflags=subprocess.CREATE_NO_WINDOW, check=True,
    )
    return json.loads(result.stdout.decode("utf-8"))


def inspect(handle: int, pid: int, draft: str | None = None) -> list[dict]:
    return _control_request(handle, pid, draft)


def interact(handle: int, pid: int, draft: str | None, operation: str, control: str, text: str | None = None):
    return _control_request(handle, pid, draft, operation, control, text)


def focus(handle: int) -> bool:
    native = _user32()
    if native.IsIconic(handle):
        native.ShowWindowAsync(handle, 9)
    native.SetForegroundWindow(handle)
    return native.GetForegroundWindow() == handle


def _excel_path() -> Path:
    import winreg

    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\excel.exe"
    install_roots = [
        Path(folder).resolve() for name in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")
        if (folder := os.environ.get(name))
    ]
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_READ | view) as handle:
                value, kind = winreg.QueryValueEx(handle, "")
                if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                    continue
                path = Path(os.path.expandvars(value).strip('"'))
                if path.is_absolute() and path.name.lower() == "excel.exe":
                    actual = path.resolve(strict=True)
                    if actual.is_file() and any(actual.is_relative_to(root) for root in install_roots):
                        return actual
        except OSError:
            continue
    raise ValueError("Jarvis couldn't find an installed copy of Microsoft Excel.")


def open_app(app: str, draft: Path | None = None) -> None:
    root = Path(os.environ["SystemRoot"])
    path = _excel_path() if app == "excel" else {
        "explorer": root / "explorer.exe",
        "notepad": root / "System32/notepad.exe",
        "calculator": root / "System32/calc.exe",
    }[app]
    subprocess.Popen([str(path), *([str(draft)] if draft else [])], cwd=path.parent)


def open_draft(home: Path, content: str) -> str:
    folder = home / "computer-drafts"
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="Jarvis-", suffix=".txt",
                                     dir=folder, delete=False) as file:
        file.write(content)
    open_app("notepad", Path(file.name))
    return file.name


def user_file(path: str, profile: Path, app_home: Path) -> tuple[Path, tuple]:
    candidate = Path(path)
    if not candidate.is_absolute() or candidate.drive.startswith("\\") or ":" in path[len(candidate.drive):]:
        raise ValueError("Choose an absolute local file path.")
    resolved = candidate.resolve(strict=True)
    if resolved != candidate or not resolved.is_relative_to(profile.resolve()) or resolved.is_relative_to(app_home.resolve()):
        raise ValueError("Choose a regular file in your user folder, outside Jarvis app storage.")
    attributes = resolved.lstat()
    if not stat.S_ISREG(attributes.st_mode) or getattr(attributes, "st_file_attributes", 0) & 0x400:
        raise ValueError("Choose a regular file. Links and folders are unsupported.")
    return resolved, (attributes.st_dev, attributes.st_ino, attributes.st_mtime_ns, attributes.st_size)


def recoverable_remove(path: Path, stamp: tuple, profile: Path, app_home: Path) -> str:
    checked, current = user_file(str(path), profile, app_home)
    if current != stamp:
        raise ValueError("The file changed after preview. Start a new task to review it again.")
    recovery = app_home / "computer-recovery"
    recovery.mkdir(parents=True, exist_ok=True)
    destination = Path(tempfile.mkdtemp(dir=recovery)) / checked.name
    # Same-volume rename only. No overwrite, copy, or permanent deletion fallback.
    checked.rename(destination)
    return str(destination)


def app_theme(mode: str) -> None:
    import winreg

    key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as handle:
        winreg.SetValueEx(handle, "AppsUseLightTheme", 0, winreg.REG_DWORD, int(mode == "light"))
    notify = _user32().SendMessageTimeoutW
    notify.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR,
                       wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
    notify(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 2, 100, None)

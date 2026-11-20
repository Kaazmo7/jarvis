"""Keep Lite's NVIDIA key in the operating system's credential store."""
import hashlib
import os
import sys
from pathlib import Path

import keyring
from keyring.errors import NoKeyringError


def _system_keyring():
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring

        backend = WinVaultKeyring()
        backend.persist = "local machine"
        return backend
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring

        return Keyring()

    backend = keyring.get_keyring()
    if type(backend).__module__ in {
        "keyring.backends.SecretService", "keyring.backends.libsecret", "keyring.backends.kwallet",
    }:
        return backend
    raise NoKeyringError("No supported system credential store is available.")


class NvidiaKeyVault:
    def __init__(self, home: Path):
        # A separate target per Lite data directory keeps profiles isolated.
        profile = hashlib.sha256(os.fsencode(os.path.normcase(home.resolve()))).hexdigest()
        self.service = f"jarvis-lite/{profile}"

    def read(self) -> str | None:
        return _system_keyring().get_password(self.service, "NVIDIA_API_KEY")

    def write(self, key: str) -> None:
        _system_keyring().set_password(self.service, "NVIDIA_API_KEY", key)

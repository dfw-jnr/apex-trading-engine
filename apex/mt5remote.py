"""A second (third, ...) MetaTrader 5 terminal, each logged into its own account, all at once.

The MetaTrader5 Python package talks to one terminal per process, and logging the laptop's main
terminal into another account broke its price history (2026-12-16). So every extra account gets its
own portable copy of MetaTrader (data/terminals/<login>/, made from the installed one) and its own
helper process that talks only to that copy. `RemoteMT5` looks like the MetaTrader5 module: calling
one of its functions runs it in the helper process and returns the result.
"""

from __future__ import annotations

import contextlib
import logging
import multiprocessing as mp
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

log = logging.getLogger("apex.mt5remote")
INSTALLED = Path(r"C:\Program Files\MetaTrader 5")
COPY = ("terminal64.exe", "Config/servers.dat", "Config/terminal.lic", "Profiles", "Sounds")


def init_main(mt5) -> bool:
    """Connect this process to the laptop's own (installed) MetaTrader, by its path.

    Without a path the package attaches to whichever terminal it finds, so a second MetaTrader running
    on the laptop (a prop-challenge account) could take over APEX's charts and bot (2026-12-16). Test
    doubles get the plain call."""
    exe = INSTALLED / "terminal64.exe"
    if getattr(mt5, "__name__", "") == "MetaTrader5" and exe.exists():
        return mt5.initialize(path=str(exe))
    return mt5.initialize()


def make_terminal(folder: Path, source: Path = INSTALLED) -> Path:
    """A portable MetaTrader in `folder` (copied once); returns its terminal64.exe."""
    exe = folder / "terminal64.exe"
    if exe.exists():
        return exe
    if not (source / "terminal64.exe").exists():
        raise RuntimeError(f"MetaTrader 5 is not installed at {source}")
    folder.mkdir(parents=True, exist_ok=True)
    for part in COPY:  # not the main terminal's saved logins (Config/accounts.dat) or its price history
        src, dst = source / part, folder / part
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        elif src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    return exe


class Rec(SimpleNamespace):
    """One MetaTrader record (account, position, deal, tick, order result) as plain data.

    MetaTrader's own records are classes made inside its package that can't be pickled, so sending one
    from the helper process failed ("Can't pickle <class 'AccountInfo'>", 2026-12-30) and the challenge
    account could not be linked. This keeps the attribute access and _asdict() the callers use."""

    def _asdict(self) -> dict:
        return dict(vars(self))


REC = "__mt5_record__"


def plain(value: Any) -> Any:
    """MetaTrader results as built-in data only (dicts, tuples, numbers, text), so they cross the process
    boundary whatever version of this file each side loaded. A record becomes {REC: {...}}."""
    if hasattr(value, "_asdict"):
        return {REC: {k: plain(v) for k, v in value._asdict().items()}}
    if isinstance(value, (tuple, list)):
        return tuple(plain(v) for v in value)
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    return value  # numbers, text, None and numpy arrays (price history) pickle as they are


def wrap(value: Any) -> Any:
    """The other half of plain(), in APEX's own process: records come back as Rec."""
    if isinstance(value, dict):
        if set(value) == {REC}:
            return Rec(**{k: wrap(v) for k, v in value[REC].items()})
        return {k: wrap(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return tuple(wrap(v) for v in value)
    return value


def _worker(conn, exe: str, login: int, password: str, server: str) -> None:
    import MetaTrader5 as mt5  # type: ignore[import-not-found]

    if login:
        ok = mt5.initialize(path=exe, login=login, password=password, server=server, timeout=300_000)
    else:  # attach to whatever account the owner signed in to in that terminal himself
        ok = mt5.initialize(path=exe, timeout=300_000)
    conn.send(("ready", ok, None if ok else str(mt5.last_error())))
    while True:
        try:
            msg = conn.recv()
        except EOFError:
            break
        if msg is None:
            break
        name, args, kwargs = msg
        try:
            call = getattr(mt5, name)
            # MetaTrader's functions refuse a positional argument whenever a keyword dict comes with it, even an
            # empty one ("Unnamed arguments not allowed", 2026-12-30): every order_send failed, so the challenge
            # demo's trades couldn't be closed. Only pass keywords when there are some.
            conn.send(("ok", plain(call(*args, **kwargs) if kwargs else call(*args)), None))
        except Exception as e:  # noqa: BLE001
            conn.send(("err", None, repr(e)))
    mt5.shutdown()


class RemoteMT5:
    """The MetaTrader5 module, for one account in its own terminal."""

    def __init__(self, exe: Path, login: int, password: str, server: str):
        import MetaTrader5 as local  # type: ignore[import-not-found] - constants (ORDER_TYPE_BUY, ...) only

        self._local = local
        self._lock = threading.Lock()
        self._lost = False  # an answer never came: whatever arrives now belongs to an older question
        ctx = mp.get_context("spawn")
        self._conn, child = ctx.Pipe()
        self._proc = ctx.Process(
            target=_worker, args=(child, str(exe), int(login), password, server), daemon=True
        )
        self._proc.start()
        if not self._conn.poll(360):
            self.close()
            raise RuntimeError("MetaTrader took too long to start")
        _, ok, err = self._conn.recv()
        if not ok:
            self.close()
            raise RuntimeError(f"MetaTrader could not log in: {err}")

    @property
    def alive(self) -> bool:
        return not self._lost and self._proc.is_alive()

    def _call(self, name: str, *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            if not self.alive:
                raise RuntimeError("its MetaTrader stopped")
            self._conn.send((name, args, kwargs))
            if not self._conn.poll(60):
                # Its late answer would be read as the next question's: an order's result taken for a list of
                # trades. So this helper is done for; the next use starts a fresh one (MetaTrader stays open).
                self._lost = True
                self._proc.terminate()
                raise RuntimeError(f"MetaTrader did not answer {name}")
            kind, value, err = self._conn.recv()
        if kind == "err":
            raise RuntimeError(err)
        return wrap(value)

    def initialize(self, *_: Any, **__: Any) -> bool:
        return self.alive  # already started and logged in

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._local, name)
        if not callable(attr):
            return attr
        return lambda *a, **k: self._call(name, *a, **k)

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._conn.send(None)
        self._proc.join(10)
        if self._proc.is_alive():
            self._proc.terminate()

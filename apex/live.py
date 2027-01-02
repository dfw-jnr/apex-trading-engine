"""The owner's broker accounts: the auto-bot's trades copied onto every MetaTrader 5 account added.

Each account (broker, server, login, password) is typed into the Account tab. The account the laptop's
main MetaTrader is logged into is traded through it. Every other account gets its own portable copy of
MetaTrader, logged into that account and running alongside (apex/mt5remote.py), so several accounts,
a friend's too, take the bot's trades at the same time without the main terminal ever switching. The password is
encrypted with Windows' own protection for this user on this laptop (DPAPI) and kept in a small file
of this laptop's own (%LOCALAPPDATA%\\apex\\secrets.json, or APEX_SECRETS_FILE), not in the data folder,
so the data folder can be shared between laptops. It is never sent back to any browser, and an account
the laptop's MetaTrader is already logged into needs no saved password at all. Copying is off until it is switched on, and a
real-money account needs a second, separate switch on top of that.

Each copied trade is sized from the broker account's own balance: the loss at the stop is the chosen
percentage of the balance, using the broker's own contract and tick values.
"""

from __future__ import annotations

import base64
import contextlib
import ctypes
import json
import logging
import os
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

log = logging.getLogger("apex.live")
from apex.providers import MT5_LOCK as LOCK  # noqa: E402 - one MetaTrader connection, one caller at a time

MAGIC = 270_027
# "Top-tier only": the markets where APEX's signals held up over 2.5 years of tests (see apex/profiles.py
# and the 2026-12-15 research), and only strong signals there.
TOP_MARKETS = {"XAUUSD", "NAS100"}
TOP_CONFIDENCE = 0.6
# Crypto can be copied as well, per account, from its own signal strength (in %). Off unless switched on.
CRYPTO_MIN_PCT = 60.0
KINDS = {0: "demo", 1: "contest", 2: "real"}
FRESH_SECONDS = 300
# Daily loss limit: no new trades for the rest of the day (GMT) once the account is this % down today.
DAILY_LOSS_PCT = 3.0
from apex.checks import MAX_SPREAD_SHARE  # noqa: E402
from apex.files import put_in_place, read_json, save_text  # noqa: E402
from apex.hours import is_crypto  # noqa: E402
from apex.overview import results  # noqa: E402
from apex.providers import practice_only  # noqa: E402
from apex.smart_money import NAME as CHECKLIST  # noqa: E402


def _epoch(when: Any) -> float:
    try:
        import pandas as pd

        return pd.Timestamp(when).timestamp()
    except Exception:  # noqa: BLE001
        return 0.0


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    crypt = ctypes.windll.crypt32
    src = _Blob(
        len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char))
    )
    out = _Blob()
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):  # 0x1: no prompt
        raise OSError("Windows could not " + ("protect" if protect else "read") + " the password")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def seal(password: str) -> str:
    return base64.b64encode(_dpapi(password.encode(), True)).decode()


def unseal(token: str) -> str:
    return _dpapi(base64.b64decode(token), False).decode()


def held(m: Any, **kw: Any) -> list:
    """The account's open trades. MetaTrader answers None when it couldn't look (busy, reconnecting): that is an
    error, not "no trades". Taking it for none made APEX forget trades it had copied, and never close them."""
    got = m.positions_get(**kw)
    if got is None:
        raise RuntimeError("MetaTrader can't show the open trades right now")
    return list(got)


def secrets_path() -> Path:
    """This laptop's own password file: outside the (possibly shared) data folder."""
    if os.getenv("APEX_SECRETS_FILE"):
        return Path(os.environ["APEX_SECRETS_FILE"])
    base = os.getenv("LOCALAPPDATA") or str(Path.home() / ".apex")
    return Path(base) / "apex" / "secrets.json"


class LiveAccount:
    def __init__(self, path: Path, mt5: Any = None, terminal: Any = None, start: bool = False,
                 secrets: Path | None = None):  # fmt: skip
        self.path = path
        self.secrets = secrets or secrets_path()
        self._mt5 = mt5
        self._terminal = terminal  # (account) -> MetaTrader-like handle; default: its own portable terminal
        self.terms: dict[str, Any] = {}
        self.locks: dict[str, threading.Lock] = {}
        self.active = None  # () -> bool: False while another laptop is the active one (apex.active)
        self._trade_locks: dict[
            str, threading.Lock
        ] = {}  # bot trade -> its open, moves and close, one at a time
        self._ended: list[str] = []  # bot trades already closed: an open arriving late must not enter
        self.prop_guard = (
            None  # (account, mt5) -> (ok, max risk %, why): the prop challenge's rules (apex.propwatch)
        )
        self.state = self._load()
        self._move_passwords()
        if start:  # bring up the terminals of the accounts already copying, in the background
            threading.Thread(target=self._start_all, daemon=True).start()

    @property
    def mt5(self) -> Any:
        if self._mt5 is None:
            import MetaTrader5 as mt5  # type: ignore[import-not-found]

            self._mt5 = mt5
        return self._mt5

    def _load(self) -> dict:
        s = read_json(self.path, {})
        s = s if isinstance(s, dict) else {}
        if "login" in s and "accounts" not in s:  # the first version kept a single account
            one = {k: s.pop(k) for k in ("broker", "server", "login", "password", "kind", "copy", "allow_real",
                                         "risk_pct", "tickets") if k in s}  # fmt: skip
            s["accounts"] = {str(one["login"]): one}
            s["home"] = str(one["login"])
        s.setdefault("accounts", {})
        s.setdefault("home", None)
        s.setdefault("log", [])
        for a in s["accounts"].values():
            a.setdefault("copy", False)
            a.setdefault("allow_real", False)
            a.setdefault("risk_pct", 1.0)
            a.setdefault("tickets", {})
        return s

    def _save(self) -> None:
        save_text(self.path, json.dumps(self.state, indent=1))

    def reload(self) -> None:
        """Read the account file again (another laptop may have changed it while this one stood by)."""
        terms, self.state = self.terms, self._load()
        self.terms = terms
        self._move_passwords()

    # ------------------------------------------------------------------ this laptop's passwords

    def _read_secrets(self) -> dict:
        try:
            return json.loads(self.secrets.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write_secrets(self, secrets: dict) -> None:
        self.secrets.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.secrets.with_suffix(".tmp")
        tmp.write_text(json.dumps(secrets), encoding="utf-8")
        put_in_place(tmp, self.secrets)

    def _secret(self, a: dict) -> str | None:
        """The account's sealed password saved on this laptop, if any."""
        return self._read_secrets().get(str(a["login"])) or None

    def _set_secret(self, login: str, sealed: str | None) -> None:
        secrets = self._read_secrets()
        if sealed:
            secrets[str(login)] = sealed
        else:
            secrets.pop(str(login), None)
        self._write_secrets(secrets)

    def _password(self, a: dict) -> str | None:
        """The account's password in plain text for MetaTrader, or None if this laptop has none it can read."""
        sealed = self._secret(a)
        if not sealed:
            return None
        try:
            return unseal(sealed)
        except Exception:  # noqa: BLE001 - e.g. saved by another Windows user: treat as not saved
            return None

    def _move_passwords(self) -> None:
        """Older versions kept the sealed password in the account file. Move it to this laptop's own
        file if this laptop can read it; drop it if it can't (it was saved on another laptop)."""
        moved = False
        for login, a in self.state["accounts"].items():
            sealed = a.pop("password", None)
            if not sealed:
                continue
            moved = True
            try:
                unseal(sealed)
            except Exception:  # noqa: BLE001
                self._log(
                    f"{login}: a password saved on another laptop was left out (type it here if needed)."
                )
                continue
            if not self._secret(a):
                self._set_secret(login, sealed)
        if moved:
            self._save()

    def _log(self, msg: str) -> None:
        self.state["log"] = [{"at": int(time.time()), "msg": msg}, *self.state["log"]][:60]
        log.info(msg)

    # ------------------------------------------------------------------ switching accounts

    def _on(self) -> Any:
        from apex.mt5remote import init_main

        mt5 = self.mt5
        if not init_main(mt5):
            raise RuntimeError(f"MetaTrader 5 did not start: {mt5.last_error()}")
        return mt5.account_info()

    def _login(self, a: dict, password: str | None = None) -> Any:
        """Put the terminal on account `a` (logging in if needed); returns its account_info."""
        info = self._on()
        if info is None or int(info.login) != int(a["login"]) or info.server != a["server"]:
            password = password or self._password(a)
            if not password:
                raise RuntimeError(
                    f"MetaTrader is on another account; save the password for {a['login']} so APEX can switch to it"
                )
            if not self.mt5.login(int(a["login"]), password=password, server=a["server"]):
                raise RuntimeError(f"the broker refused the login for {a['login']}: {self.mt5.last_error()}")
            info = self.mt5.account_info()
        a["kind"] = KINDS.get(int(info.trade_mode), "real")
        a["seen"] = {"company": info.company, "currency": info.currency, "balance": float(info.balance),
                     "equity": float(info.equity), "at": int(time.time())}  # fmt: skip
        return info

    def _go_home(self) -> None:
        home = self.state["accounts"].get(self.state.get("home") or "")
        if home:
            try:
                self._login(home)
            except Exception as e:  # noqa: BLE001
                self._log(f"Could not switch MetaTrader back to {home['login']}: {e}")

    # ------------------------------------------------------------------ one terminal per account

    def _main_on(self, a: dict, info: Any) -> bool:
        return info is not None and str(info.login) == str(a["login"]) and info.server == a["server"]

    def _own(self, a: dict) -> Any:
        """The account's own MetaTrader (started and logged in on first use)."""
        k = str(a["login"])
        lock = self.locks.setdefault(k, threading.Lock())
        with lock:
            m = self.terms.get(k)
            if m is not None and getattr(m, "alive", True):
                return m
            if not self._secret(a) and not a.get("attach"):
                raise RuntimeError("save this account's password so APEX can open its own MetaTrader")
            if a.get("attach"):  # a prop-challenge demo: the owner signed in to its MetaTrader himself
                m = self._terminal(a) if self._terminal is not None else self._attach()
                self.terms[k] = m
                return m
            if self._terminal is not None:
                m = self._terminal({**a, "password": self._secret(a)})
            elif os.getenv("APEX_EXTRA_TERMINALS") != "1":
                # A second MetaTrader on this laptop takes over the Python connection APEX's charts and
                # bot use (2026-12-16: APEX timed out until it was closed), so this stays off.
                raise RuntimeError("MetaTrader on the laptop is logged into another account")
            else:
                from apex.mt5remote import RemoteMT5, make_terminal

                exe = make_terminal(self.path.parent / "terminals" / k)
                password = self._password(a)
                if not password:
                    raise RuntimeError(
                        "this laptop can't read the saved password: type it again in the Account tab"
                    )
                m = RemoteMT5(exe, int(a["login"]), password, a["server"])
            self.terms[k] = m
            self._log(f"{k}: its own MetaTrader is running and logged in.")
            return m

    @staticmethod
    def _attach() -> Any:
        from apex.mt5remote import RemoteMT5
        from apex.propwatch import terminal_dir

        exe = terminal_dir() / "terminal64.exe"
        if not exe.exists():
            raise RuntimeError("the prop account's MetaTrader isn't set up: open it from Me → Challenge")
        return RemoteMT5(exe, 0, "", "")

    def add_prop(self, info: Any, handle: Any) -> dict:
        """The prop-challenge demo the owner signed in to, as an account the bot can copy onto (off at first)."""
        k = str(info.login)
        old = self.state["accounts"].get(k) or {}
        a = {"copy": False, "tickets": {}, **old, "broker": "Prop challenge", "server": info.server, "login": k,
             "prop": True, "attach": True, "allow_real": False, "risk_pct": old.get("risk_pct", 0.5),
             "max_risk_pct": 1.0, "top_only": False, "daily_loss_pct": 0}  # fmt: skip
        self.state["accounts"][k] = a
        self.terms[k] = handle
        self._refresh(a, handle)
        self._log(
            f"{k}: linked as the prop-challenge account ({a['kind']}). Copying is off until you switch it on."
        )
        self._save()
        return a

    def prop_account(self) -> dict | None:
        return next((a for a in self.state["accounts"].values() if a.get("prop")), None)

    def drop_prop(self) -> None:
        a = self.prop_account()
        if a:
            self.state["accounts"].pop(str(a["login"]), None)
            m = self.terms.pop(str(a["login"]), None)
            if m is not None and hasattr(m, "close"):
                with contextlib.suppress(Exception):
                    m.close()
            self._log(f"{a['login']}: prop-challenge account unlinked.")
            self._save()

    def _handle(self, a: dict, info: Any) -> tuple[Any, Any]:
        """(MetaTrader to use for account a, lock to hold): the main terminal if it is on a, else a's own."""
        if self._main_on(a, info):
            return self.mt5, LOCK
        m = self._own(a)
        return m, self.locks.setdefault(str(a["login"]), threading.Lock())

    def _refresh(self, a: dict, m: Any) -> Any:
        info = m.account_info()
        if info is None:
            raise RuntimeError("MetaTrader is not logged into this account")
        a["kind"] = KINDS.get(int(info.trade_mode), "real")
        a["seen"] = {"company": info.company, "currency": info.currency, "balance": float(info.balance),
                     "equity": float(info.equity), "at": int(time.time())}  # fmt: skip
        return info

    def _main_info(self) -> Any:
        with LOCK:
            try:
                return self._on()
            except Exception:  # noqa: BLE001
                return None

    def _start_all(self) -> None:
        info = self._main_info()
        for a in list(self.state["accounts"].values()):
            if a.get("copy") and self._secret(a) and not self._main_on(a, info):
                try:
                    self._refresh(a, self._own(a))
                except Exception as e:  # noqa: BLE001
                    self._log(f"{a['login']}: its own MetaTrader did not start: {e}")
        self._save()

    def _start_one(self, a: dict) -> None:
        try:
            self._refresh(a, self._own(a))
            self._log(
                f"{a['login']}: connected ({a['kind']}, balance {a['seen']['balance']:,.2f} {a['seen']['currency']})."
            )
        except Exception as e:  # noqa: BLE001
            self._log(f"{a['login']}: could not connect: {e}")
        self._save()

    # ------------------------------------------------------------------ adding and removing

    def connect(self, broker: str, server: str, login: str, password: str | None) -> dict:
        login, server = str(login).strip(), server.strip()
        if not login.isdigit():
            raise ValueError("The account number should be digits only.")
        if not server:
            raise ValueError("Type the server name exactly as MetaTrader shows it, e.g. Exness-MT5Real8.")
        accts = self.state["accounts"]
        old = accts.get(login)
        a = {**(old or {"copy": False, "allow_real": False, "risk_pct": 1.0, "tickets": {}}),
             "broker": broker.strip(), "server": server, "login": int(login)}  # fmt: skip
        a.pop("password", None)
        sealed = seal(password) if password else None
        with LOCK:
            info = self._on()
            here = info is not None and str(info.login) == login and info.server == server
            if not sealed and not self._secret(a) and not here:
                raise ValueError("Type the account's password.")
            if here:
                self._login(a)
            elif accts:
                # The main terminal never switches (that broke its price history on 2026-12-16): this
                # account gets its own MetaTrader, started in the background (it takes up to a minute).
                a.setdefault("kind", None)
                a.setdefault(
                    "seen",
                    {
                        "company": a["broker"],
                        "currency": "",
                        "balance": None,
                        "equity": None,
                        "at": int(time.time()),
                    },
                )
            else:
                self._login(a, password)
        if sealed:
            self._set_secret(login, sealed)
        if password and str(login) in self.terms:  # a new password: log its terminal in again
            old_term = self.terms.pop(str(login))
            getattr(old_term, "close", lambda: None)()
        accts[login] = a
        self.state["home"] = self.state.get("home") or login
        own = not (info is not None and str(info.login) == login and info.server == server) and len(accts) > 1
        self._log(f"Saved {a['seen']['company']} account {login}" + (f" ({a['kind']})." if a.get("kind") else
                  ": opening its own MetaTrader..."))  # fmt: skip
        self._save()
        if own:
            if self._terminal is not None:
                self._start_one(a)
            else:
                threading.Thread(target=self._start_one, args=(a,), daemon=True).start()
        return self.status()

    def configure(self, login: str | None = None, copy: bool | None = None, allow_real: bool | None = None,
                  risk_pct: float | None = None, top_only: bool | None = None, smart: bool | None = None,
                  max_risk_pct: float | None = None, daily_loss_pct: float | None = None,
                  crypto_copy: bool | None = None, crypto_min: float | None = None) -> dict:  # fmt: skip
        a = (
            self.state["accounts"].get(str(login))
            if login
            else next(iter(self.state["accounts"].values()), None)
        )
        if a is None:
            raise ValueError("Connect a broker account first.")
        if risk_pct is not None:
            a["risk_pct"] = min(max(float(risk_pct), 0.1), 5.0)
        if allow_real is not None:
            a["allow_real"] = bool(allow_real)
        if top_only is not None:
            a["top_only"] = bool(top_only)
        if crypto_copy is not None:
            a["crypto_copy"] = bool(crypto_copy)
        if crypto_min is not None:
            a["crypto_min"] = min(max(float(crypto_min), 40.0), 95.0)
        if smart is not None:
            a["smart"] = bool(smart)
        if max_risk_pct is not None:
            a["max_risk_pct"] = min(max(float(max_risk_pct), 0.5), 10.0)
        if daily_loss_pct is not None:
            a["daily_loss_pct"] = min(max(float(daily_loss_pct), 0.0), 20.0)  # 0 switches it off
        if copy is not None:
            a["copy"] = bool(copy)
            self._log(f"{a['login']}: copying the bot's trades " + ("on." if copy else "off."))
            if (
                copy
                and str(a["login"]) not in self.terms
                and self._secret(a)
                and self._terminal is None
                and not self._main_on(a, self._main_info())
            ):
                threading.Thread(target=self._start_one, args=(a,), daemon=True).start()
        self._save()
        return self.status()

    def forget(self, login: str | None = None) -> dict:
        login = str(login or self.state.get("home") or "")
        a = self.state["accounts"].pop(login, None)
        if a:
            term = self.terms.pop(login, None)
            if term is not None:
                getattr(term, "close", lambda: None)()
            self._set_secret(login, None)
            if self.state.get("home") == login:
                self.state["home"] = next(iter(self.state["accounts"]), None)
            self._log(f"Account {login} removed from APEX (its open trades stay open).")
            self._save()
        return self.status()

    def status(self) -> dict:
        try:
            with LOCK:
                info = self._on()
        except Exception:  # noqa: BLE001
            info = None
        out = []
        for k, a in self.state["accounts"].items():
            row = {
                f: a.get(f) for f in ("broker", "server", "login", "kind", "copy", "allow_real", "risk_pct")
            }
            row["top_only"] = a.get("top_only", a.get("kind") == "real")
            row["crypto_copy"] = a.get("crypto_copy", False)
            row["crypto_min"] = a.get("crypto_min", CRYPTO_MIN_PCT)
            row["smart"] = a.get("smart", True)
            row["max_risk_pct"] = a.get("max_risk_pct", 3.0)
            row["daily_loss_pct"] = a.get("daily_loss_pct", DAILY_LOSS_PCT)
            row.update(
                home=k == self.state.get("home"),
                copying=len(a["tickets"]),
                has_password=bool(self._secret(a)),
            )
            own = self.terms.get(k)
            if own is not None and not self._main_on(a, info) and getattr(own, "alive", True):
                try:
                    with self.locks.setdefault(k, threading.Lock()):
                        oi = self._refresh(a, own)
                        live_now = {int(p.ticket) for p in held(own)}
                    gone = [i for i, ref in a["tickets"].items() if int(ref["ticket"]) not in live_now]
                    for i in gone:
                        a["tickets"].pop(i)
                    if gone:
                        self._log(f"{k}: {len(gone)} copied trade(s) already closed in MetaTrader.")
                        self._save()
                    row.update(connected=True, own_terminal=True, company=oi.company, currency=oi.currency,
                               balance=float(oi.balance), equity=float(oi.equity), copying=len(a["tickets"]),
                               kind=a["kind"])  # fmt: skip
                    out.append(row)
                    continue
                except Exception:  # noqa: BLE001 - shown from the last snapshot below
                    pass
            if info is not None and str(info.login) == k and info.server == a["server"] and a["tickets"]:
                # Trades closed on the broker's side (their own stop or target, or by hand) stop counting.
                try:
                    with LOCK:
                        live_now = {int(p.ticket) for p in held(self.mt5)}
                except Exception:  # noqa: BLE001 - can't be read right now: nothing is known to have closed
                    live_now = {int(ref["ticket"]) for ref in a["tickets"].values()}
                gone = [i for i, ref in a["tickets"].items() if int(ref["ticket"]) not in live_now]
                for i in gone:
                    a["tickets"].pop(i)
                if gone:
                    self._log(f"{k}: {len(gone)} copied trade(s) already closed in MetaTrader.")
                    self._save()
                row["copying"] = len(a["tickets"])
            if info is not None and str(info.login) == k and info.server == a["server"]:
                row.update(connected=True, company=info.company, currency=info.currency,
                           balance=float(info.balance), equity=float(info.equity))  # fmt: skip
                try:
                    with LOCK:
                        row["today_loss_pct"] = round(self.today_loss_pct(), 2)
                except Exception:  # noqa: BLE001
                    pass
            else:
                row.update(connected=False, **{f: v for f, v in (a.get("seen") or {}).items() if f != "at"},
                           seen_at=(a.get("seen") or {}).get("at"))  # fmt: skip
            out.append(row)
        return {"accounts": out, "log": self.state["log"][:12]}

    def history(self, since: float) -> list[dict]:
        """Each connected account's deals since `since` (epoch seconds), read from MetaTrader. Looks only, like
        overview(): it never starts a terminal or logs in. [(login, deals, open positions)]."""
        out = []
        info = self._main_info()
        for k, a in list(self.state["accounts"].items()):
            main = self._main_on(a, info)
            m = self.mt5 if main else self.terms.get(k)
            if m is None:
                continue
            try:
                with LOCK if main else self.locks.setdefault(k, threading.Lock()):
                    deals = list(m.history_deals_get(since, time.time() + 86400) or [])
                    mine = list(m.positions_get() or [])
            except Exception:  # noqa: BLE001 - an account that can't be read right now is left out
                continue
            out.append({"login": int(a["login"]), "kind": a.get("kind"), "deals": deals, "positions": mine})
        return out

    def overview(self) -> list[dict]:
        """Each account with its open trades and results, for the Home screen. Looks only: it never starts a
        terminal or logs in anywhere. Kept for a few seconds, so several open pages cost one look."""
        hit = getattr(self, "_overview", None)
        if hit and time.monotonic() - hit[0] < 5:
            return hit[1]
        rows = self.status()["accounts"]
        info = self._main_info()
        now = time.time()
        for row in rows:
            k = str(row["login"])
            a = self.state["accounts"].get(k)
            main = a is not None and self._main_on(a, info)
            m = self.mt5 if main else self.terms.get(k)
            row.update(positions=[], results=None, today=None)
            if not a or m is None or not row.get("connected"):
                continue
            try:
                with LOCK if main else self.locks.setdefault(k, threading.Lock()):
                    deals = m.history_deals_get(0, now + 86400) or []
                    mine = m.positions_get() or []
                res = results(list(deals), MAGIC, now - now % 86400)
                open_pnl = sum(float(p.profit) + float(p.swap) for p in mine)
                row.update(
                    results=res, open_pnl=round(open_pnl, 2), today=round(res["today_closed"] + open_pnl, 2),
                    positions=[{
                        "symbol": p.symbol, "side": "BUY" if int(p.type) == 0 else "SELL", "lots": float(p.volume),
                        "entry": float(p.price_open), "price": float(p.price_current), "sl": float(p.sl) or None,
                        "tp": float(p.tp) or None, "pnl": round(float(p.profit) + float(p.swap), 2),
                        "apex": int(p.magic) == MAGIC,
                    } for p in mine],
                )  # fmt: skip
            except Exception:  # noqa: BLE001 - the balance is still shown
                log.warning("could not read the account's trades", exc_info=True)
        self._overview = (time.monotonic(), rows)
        return rows

    # ------------------------------------------------------------------ copying the bot

    @staticmethod
    def allowed(a: dict) -> bool:
        if a.get("prop"):  # a prop challenge is copied only while it is a demo account, never real money
            return bool(a.get("copy") and a.get("kind") == "demo")
        return bool(a.get("copy") and (a.get("kind") != "real" or a.get("allow_real")))

    @staticmethod
    def top_tier(t: dict) -> bool:
        return t.get("symbol") in TOP_MARKETS and abs(t.get("score") or 0) >= TOP_CONFIDENCE

    @staticmethod
    def braked(a: dict, t: dict) -> bool:
        """Real money sits out a strategy that has been losing on this market (apex.brake)."""
        return bool(t.get("paused_until")) and a.get("kind") == "real"

    def wants(self, a: dict, t: dict) -> bool:
        if self.braked(a, t) or practice_only(t.get("symbol") or ""):
            return False
        top = a.get("top_only", a.get("kind") == "real")  # real accounts default to top-tier trades only
        return self.allowed(a) and (not top or self.top_tier(t) or self.crypto(a, t))

    @staticmethod
    def crypto(a: dict, t: dict) -> bool:
        """A crypto trade strong enough for this account, when it has crypto switched on."""
        strong = abs(t.get("score") or 0) * 100 >= float(a.get("crypto_min", CRYPTO_MIN_PCT))
        return bool(a.get("crypto_copy")) and is_crypto(t.get("symbol") or "") and strong

    def _symbol(self, symbol: str, m: Any = None) -> str:
        from apex.providers import resolve_mt5_symbol

        names = [x.name for x in (m or self.mt5).symbols_get() or []]
        return resolve_mt5_symbol(symbol, names) or symbol

    def on_bot(self, event: str, t: dict, **_: Any) -> None:
        """Called with each bot open/close; copies it onto every account switched on for it."""
        # Each event comes in its own thread: a close waits for its trade's open to finish, or it would find
        # nothing to close and leave the copy running.
        with self._trade_locks.setdefault(t["id"], threading.Lock()):
            if event == "close":
                self._ended = [*self._ended, t["id"]][-300:]
            elif t["id"] in self._ended:
                return
            self._on_bot(event, t)

    def _on_bot(self, event: str, t: dict) -> None:
        if self.active and not self.active():
            return  # another laptop copies the trades
        if event == "open" and time.time() - _epoch(t.get("time")) > FRESH_SECONDS:
            return  # only trades the bot has just opened: an old one would enter late, at a worse price
        on = self._main_info()
        todo = list(self.state["accounts"].values())
        skipped: list = []
        if event == "open":
            for a in todo:
                if self.allowed(a) and self.braked(a, t) and t["id"] not in a["tickets"]:
                    self._log(f"{a['login']} {t.get('symbol')}: not copied, {t.get('strategy')} has been losing here. "
                              f"Real money sits it out until {str(t['paused_until'])[:10]}.")  # fmt: skip
                elif self.allowed(a) and not self.wants(a, t) and t["id"] not in a["tickets"]:
                    crypto = (
                        f", or crypto at {a.get('crypto_min', CRYPTO_MIN_PCT):g}%+"
                        if a.get("crypto_copy")
                        else ""
                    )
                    self._log(f"{a['login']} {t.get('symbol')}: not copied, top-tier only "
                              f"(needs gold or NAS100 at 60%+{crypto}, this was {abs(t.get('score') or 0) * 100:.0f}%).")  # fmt: skip
        if event == "close":
            for a in todo:  # opened without an answer and not found yet: close it as soon as it is
                if t["id"] in a.get("unsure", {}):
                    a["unsure"][t["id"]]["close"] = True
        todo = [a for a in todo
                if (event == "open" and self.wants(a, t) and t["id"] not in a["tickets"])
                or (event in ("close", "modify") and t["id"] in a["tickets"])]  # fmt: skip
        if not todo:
            return
        for a in todo:  # each through the main terminal if it is on that account, else the account's own
            try:
                m, lock = self._handle(a, on)
                with lock:
                    self._refresh(a, m)
                    if event == "open":
                        self._open(a, t, m)
                    elif event == "modify":
                        self._modify(a, t, m)
                    else:
                        self._close(a, t, m)
            except Exception as e:  # noqa: BLE001 - the bot carries on whatever the broker says
                self._log(f"{a['login']} {t.get('symbol')}: {event} failed: {e}"
                          + (". APEX keeps trying." if event == "close" else ""))  # fmt: skip
                if event == "close" and t["id"] in a["tickets"]:
                    a.setdefault("closing", {})[t["id"]] = {"symbol": t.get("symbol"), "tries": 1,
                                                            "next": time.time() + 30}  # fmt: skip
                elif event == "open" and t["id"] not in a["tickets"]:
                    # No answer can still mean it went through: look for it for a while (see retry).
                    a.setdefault("unsure", {})[t["id"]] = {"symbol": t.get("symbol"), "side": t.get("side"),
                                                           "entry": t.get("entry"), "at": time.time()}  # fmt: skip
        if todo or skipped:
            self._save()

    def retry(self, now: float | None = None) -> None:
        """Closes the broker refused or MetaTrader didn't answer are tried again until the trade is gone: every
        30 seconds at first, then up to every 15 minutes. And opens without an answer are looked for."""
        if self.active and not self.active():
            return
        now = now or time.time()
        for a in list(self.state["accounts"].values()):
            closing, unsure = a.get("closing") or {}, a.get("unsure") or {}
            due = [i for i, c in closing.items() if c["next"] <= now]
            if not due and not unsure:
                continue
            on = self._main_info()
            for i in list(unsure):
                u = unsure[i]
                with self._trade_locks.setdefault(i, threading.Lock()):
                    try:
                        if i not in a["tickets"]:
                            m, lock = self._handle(a, on)
                            with lock:
                                self._refresh(a, m)
                                self._adopt(a, {"id": i, **u}, self._symbol(u["symbol"], m), m)
                    except Exception:  # noqa: BLE001 - look again next time
                        log.debug("looking for %s failed", i, exc_info=True)
                    if i in a["tickets"] and u.get("close"):
                        closing[i] = {"symbol": u["symbol"], "tries": 0, "next": now}
                        a["closing"] = closing
                        due.append(i)
                    if i in a["tickets"] or now - u["at"] > 900:
                        unsure.pop(i, None)
            for i in due:
                c = closing[i]
                with self._trade_locks.setdefault(i, threading.Lock()):
                    try:
                        if i in a["tickets"]:
                            m, lock = self._handle(a, on)
                            with lock:
                                self._refresh(a, m)
                                self._close(a, {"id": i, "symbol": c["symbol"]}, m)
                        closing.pop(i, None)
                    except Exception as e:  # noqa: BLE001
                        c["tries"] += 1
                        c["next"] = now + min(30 * 2 ** min(c["tries"], 6), 900)
                        if c["tries"] in (3, 10):  # said twice, not every time
                            self._log(f"{a['login']} {c['symbol']}: still not closed ({e}). APEX keeps trying; "
                                      "you can also close it in MetaTrader.")  # fmt: skip
            self._save()

    def start(self, every: float = 15.0) -> None:
        def run():
            while True:
                time.sleep(every)
                try:
                    self.retry()
                except Exception:  # noqa: BLE001 - one bad round must not end the retries
                    log.exception("broker retries failed")

        threading.Thread(target=run, name="apex-live-retry", daemon=True).start()

    def copy_open(self, login: str, trades: list[dict]) -> dict:
        """The bot's open trades, copied now at today's prices (the person pressed the button)."""
        a = self.state["accounts"].get(str(login))
        if a is None:
            raise ValueError("Unknown account.")
        if self.active and not self.active():
            raise RuntimeError("Another laptop is the active one: take over first.")
        m, lock = self._handle(a, self._main_info())
        with lock:
            self._refresh(a, m)
            for t in trades:
                if t["id"] in a["tickets"] or not self.wants(a, t):
                    continue
                try:
                    self._open(a, t, m)
                except Exception as e:  # noqa: BLE001
                    self._log(f"{a['login']} {t.get('symbol')}: open failed: {e}")
        self._save()
        return self.status()

    def _filling(self, sym: str, m: Any = None) -> int:
        m = m or self.mt5
        mode = int(getattr(m.symbol_info(sym), "filling_mode", 0) or 0)
        if mode & 2:
            return m.ORDER_FILLING_IOC
        if mode & 1:
            return m.ORDER_FILLING_FOK
        return m.ORDER_FILLING_RETURN

    def _open(self, a: dict, t: dict, m: Any = None) -> None:
        mt5 = m or self.mt5
        if not self.allowed(a):  # it turned out to be a real account without the real-money switch
            return
        if practice_only(t["symbol"]):
            raise ValueError("this market is for practice only")
        sym = self._symbol(t["symbol"], mt5)
        if not mt5.symbol_select(sym, True):
            raise RuntimeError(f"{sym} is not offered by this broker")
        limit = float(a.get("daily_loss_pct", DAILY_LOSS_PCT) or 0)
        if limit > 0:
            down = self.today_loss_pct(mt5)
            if down >= limit:
                self._log(f"{a['login']} {t['symbol']}: skipped, daily loss limit: down {down:.1f}% today "
                          f"(limit {limit:g}%). Trading starts again at 00:00 GMT.")  # fmt: skip
                return
        if self._adopt(a, t, sym, mt5):
            return  # this trade is already open at the broker (an earlier answer got lost): never send it twice
        si, tick = mt5.symbol_info(sym), mt5.symbol_info_tick(sym)
        if si is None or tick is None or not tick.bid or not tick.ask:
            raise RuntimeError(f"no price for {sym} from the broker right now")
        buy = t["dir"] > 0
        price = float(tick.ask if buy else tick.bid)
        spread = float(tick.ask) - float(tick.bid)
        if spread >= MAX_SPREAD_SHARE * abs(t["entry"] - t["stop"]):
            self._log(f"{a['login']} {t['symbol']}: skipped, the broker's spread ({spread:g}) is more than half "
                      "the stop distance.")  # fmt: skip
            return
        # Same stop and target distances as the bot's trade, measured from this broker's own price.
        stop = price - t["dir"] * abs(t["entry"] - t["stop"])
        target = price + t["dir"] * abs(t["target"] - t["entry"])
        kind = mt5.ORDER_TYPE_BUY if buy else mt5.ORDER_TYPE_SELL
        loss = abs(mt5.order_calc_profit(kind, sym, 1.0, price, stop) or 0)
        if loss <= 0:
            raise RuntimeError("the broker could not price the stop")
        balance = float((a.get("seen") or {}).get("balance") or 0)
        if balance <= 0:
            self._log(f"{a['login']} {t['symbol']}: skipped, there is no money in this account (balance 0).")
            return
        pct, why = self.risk_for(a, t, mt5)
        hard = float(a.get("max_risk_pct", 3.0))
        if a.get("prop") and self.prop_guard is not None:
            ok, cap, reason = self.prop_guard(a, mt5)
            if not ok:
                self._log(f"{a['login']} {t['symbol']}: skipped, {reason}.")
                return
            hard = min(hard, cap)
            if cap < pct:
                pct, why = cap, why + f", capped by the challenge rules ({reason})"
        lots = balance * pct / 100 / loss
        step = si.volume_step or 0.01
        lots = min(int(lots / step) * step, si.volume_max)
        if lots < si.volume_min:
            # The smallest size is allowed when it stays inside the account's hard cap.
            floor_pct = si.volume_min * loss / balance * 100
            if floor_pct <= hard:
                lots, pct, why = si.volume_min, floor_pct, why + f", smallest size {si.volume_min} lot"
            else:
                self._log(f"{a['login']} {t['symbol']}: skipped, the smallest size ({si.volume_min} lot) risks "
                          f"{floor_pct:.1f}%, above your {hard:g}% cap.")  # fmt: skip
                return
        r = mt5.order_send({
            "action": mt5.TRADE_ACTION_DEAL, "symbol": sym, "volume": round(lots, 2), "type": kind,
            "price": price, "sl": round(stop, si.digits), "tp": round(target, si.digits), "deviation": 30,
            "magic": MAGIC, "comment": f"APEX bot {t['id']}", "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._filling(sym, mt5),
        })  # fmt: skip
        if r is None or r.retcode != mt5.TRADE_RETCODE_DONE:
            # No answer can still mean the order went through: look before calling it failed.
            if self._adopt(a, t, sym, mt5):
                return
            raise RuntimeError(f"order rejected ({getattr(r, 'retcode', None)} {getattr(r, 'comment', '')})")
        a["tickets"][t["id"]] = {
            "ticket": int(r.order),
            "symbol": sym,
            "offset": float(r.price) - float(t["entry"]),
        }
        self._log(f"{a['login']} {t['symbol']}: opened {t['side']} {lots:.2f} lots @ {r.price:g}, "
                  f"risking {pct:.2f}% ({why}).")  # fmt: skip

    def _adopt(self, a: dict, t: dict, sym: str, mt5: Any) -> bool:
        """Link a position APEX already opened for this bot trade (same magic number and comment) instead
        of opening another. True when one was found."""
        try:
            found = [p for p in (mt5.positions_get(symbol=sym) or [])
                     if getattr(p, "magic", None) == MAGIC and str(getattr(p, "comment", "")) == f"APEX bot {t['id']}"]  # fmt: skip
        except Exception:  # noqa: BLE001 - can't look: let the caller go on as before
            return False
        if not found:
            return False
        p = found[0]
        a["tickets"][t["id"]] = {
            "ticket": int(p.ticket),
            "symbol": sym,
            "offset": float(p.price_open) - float(t["entry"]),
        }
        self._log(f"{a['login']} {t['symbol']}: already open at the broker (ticket {p.ticket}), linked it "
                  "instead of opening it again.")  # fmt: skip
        return True

    def today_loss_pct(self, m: Any = None) -> float:
        """How far the account is down today (since 00:00 GMT), in % of its balance at the start of the day.
        Closed trades of the day and the open ones' current profit both count; deposits and withdrawals don't."""
        mt5 = m or self.mt5
        info = mt5.account_info()
        if info is None:
            return 0.0
        now = time.time()
        day0 = now - now % 86400
        try:
            deals = mt5.history_deals_get(day0, now + 86400) or []
        except Exception:  # noqa: BLE001
            deals = []
        closed = sum(float(d.profit) + float(d.commission) + float(d.swap) + float(getattr(d, "fee", 0) or 0)
                     for d in deals if int(d.type) in (0, 1))  # fmt: skip
        floating = float(info.equity) - float(info.balance)
        start = float(info.balance) - closed
        if start <= 0:
            return 0.0
        return max(0.0, -(closed + floating) / start * 100)

    def _streak(self, m: Any = None) -> tuple[int, float]:
        """(losses in a row, P/L of the last 10) for APEX's own trades on the account `m` is on."""
        try:
            deals = (m or self.mt5).history_deals_get(time.time() - 30 * 86400, time.time() + 86400) or []
        except Exception:  # noqa: BLE001
            return 0, 0.0
        mine = [d for d in deals if int(d.magic) == MAGIC and int(d.entry) == 1]
        mine.sort(key=lambda d: d.time)
        losses = 0
        for d in reversed(mine):
            if d.profit + d.commission + d.swap >= 0:
                break
            losses += 1
        return losses, sum(d.profit for d in mine[-10:])

    def risk_for(self, a: dict, t: dict, m: Any = None) -> tuple[float, str]:
        """Smart risk: the account's risk %, scaled for this trade, never above its cap.

        - Confidence: 50% signal x0.75, 60% x1, 70% x1.25, 80%+ x1.5. The smart-money checklist is always
          x1: its 100% means four ticks, not a tested confidence.
        - Market: gold and NAS100 (the markets that held up in 2.5 years of tests) x1, others x0.5.
        - Form: 2 losses in a row x0.5, 3+ x0.25 (recovers after a win).
        """
        base = float(a.get("risk_pct", 1.0))
        if not a.get("smart", True):
            return base, "fixed risk"
        conf = abs(t.get("score") or 0.5)
        c = 0.75 if conf < 0.6 else 1.0 if conf < 0.7 else 1.25 if conf < 0.8 else 1.5
        checklist = t.get("strategy") == CHECKLIST
        if checklist:
            c = 1.0
        mk = 1.0 if t.get("symbol") in TOP_MARKETS else 0.5
        losses, _ = self._streak(m)
        f = 1.0 if losses < 2 else 0.5 if losses == 2 else 0.25
        pct = min(base * c * mk * f, float(a.get("max_risk_pct", 3.0)))
        parts = [
            "checklist signal x1" if checklist else f"{conf * 100:.0f}% signal x{c:g}",
            "top market" if mk == 1 else "other market x0.5",
        ]
        if f < 1:
            parts.append(f"{losses} losses in a row x{f:g}")
        return pct, ", ".join(parts)

    def _modify(self, a: dict, t: dict, m: Any = None) -> None:
        """Move the copy's stop with the bot's (profit protection), shifted by the copy's own entry."""
        mt5 = m or self.mt5
        ref = a["tickets"][t["id"]]
        pos = next(iter(held(mt5, ticket=ref["ticket"])), None)
        if pos is None:
            return
        si = mt5.symbol_info(pos.symbol)
        digits = si.digits
        buy = pos.type == mt5.POSITION_TYPE_BUY
        tick = mt5.symbol_info_tick(pos.symbol)
        # The broker refuses a stop on the wrong side of the price, or closer than its minimum distance.
        gap = float(getattr(si, "trade_stops_level", 0) or 0) * float(getattr(si, "point", 0) or 0)
        limit = (float(tick.bid) - gap) if buy else (float(tick.ask) + gap)

        def ok(x: float) -> bool:
            valid = x < limit if buy else x > limit
            tighter = not pos.sl or (x > pos.sl if buy else x < pos.sl)  # only ever tighten
            return valid and tighter

        # The bot's stop shifted by the copy's own entry. A copy opened later at another price (the "copy now"
        # button) can be shifted past the price (2026-12-18: NAS100 "Invalid stops"); then the bot's own stop
        # is used, and when neither is valid the stop stays where it is.
        shifted = round(float(t["stop"]) + float(ref.get("offset", 0.0)), digits)
        plain = round(float(t["stop"]), digits)
        sl = next((x for x in (shifted, plain) if ok(x)), None)
        if sl is None:
            return
        r = mt5.order_send({"action": mt5.TRADE_ACTION_SLTP, "symbol": pos.symbol, "position": pos.ticket,
                            "sl": sl, "tp": pos.tp, "magic": MAGIC})  # fmt: skip
        if r is None or r.retcode != mt5.TRADE_RETCODE_DONE:
            raise RuntimeError(
                f"stop move rejected ({getattr(r, 'retcode', None)} {getattr(r, 'comment', '')})"
            )
        self._log(f"{a['login']} {t['symbol']}: stop moved to {sl:g} to protect the trade.")

    def _close(self, a: dict, t: dict, m: Any = None) -> None:
        mt5 = m or self.mt5
        ref = a["tickets"][t["id"]]  # forgotten only once it is really closed
        pos = next(iter(held(mt5, ticket=ref["ticket"])), None)
        if pos is None:
            a["tickets"].pop(t["id"])
            self._log(f"{a['login']} {t['symbol']}: already closed (its own stop or target).")
            return
        sell = pos.type == mt5.POSITION_TYPE_BUY
        tick = mt5.symbol_info_tick(pos.symbol)
        r = mt5.order_send({
            "action": mt5.TRADE_ACTION_DEAL, "symbol": pos.symbol, "volume": pos.volume, "position": pos.ticket,
            "type": mt5.ORDER_TYPE_SELL if sell else mt5.ORDER_TYPE_BUY, "price": tick.bid if sell else tick.ask,
            "deviation": 30, "magic": MAGIC, "comment": "APEX bot close", "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._filling(pos.symbol, mt5),
        })  # fmt: skip
        if r is None or r.retcode != mt5.TRADE_RETCODE_DONE:
            raise RuntimeError(f"close rejected ({getattr(r, 'retcode', None)})")
        a["tickets"].pop(t["id"])
        self._log(f"{a['login']} {t['symbol']}: closed @ {r.price:g} ({pos.profit:+.2f}).")

"""StrictBlocker's adult-site filter, forced on for every desktop profile.

Firefox won't load an unsigned extension, so this isn't one. Each profile gets a small rule script
(a "PAC" script) that Firefox asks before every connection. Blocked sites are sent to a dead end on
this computer. Everything else uses the profile's proxy, or connects directly if it has none.
It is written again at every launch, works in private windows, and can't be removed as an add-on.
"""
from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote

from . import profiles

# The same lists as the Android app's strictblocker/background.js. A test keeps them equal.
ADULT_HOSTS = """
pornhub.com xvideos.com xnxx.com xhamster.com redtube.com youporn.com tube8.com spankbang.com eporner.com
txxx.com hqporner.com porntrex.com tnaflix.com drtuber.com nuvid.com sunporno.com porn.com porndig.com
beeg.com porn300.com porngo.com 4tube.com pornhd.com sexu.com brazzers.com bangbros.com realitykings.com
naughtyamerica.com digitalplayground.com onlyfans.com fansly.com manyvids.com chaturbate.com bongacams.com
stripchat.com cam4.com camsoda.com myfreecams.com livejasmin.com flirt4free.com nhentai.net hentaihaven.xxx
hanime.tv rule34.xxx e621.net gelbooru.com fapello.com coomer.su kemono.su motherless.com spankwire.com
keezmovies.com empflix.com ashemaletube.com pornpics.com xxxbunker.com javhd.com javbus.com thumbzilla.com
pornone.com hotmovs.com vxxx.com fuq.com xmoviesforyou.com
""".split()
ADULT_HINTS = """
porn xvideos xnxx xhamster redtube youporn hentai brazzers bangbros chaturbate onlyfans rule34 camgirl camsoda
spankbang eporner tnaflix hqporner fapello nhentai milf xxx escort
""".split()
SEX_SAFE = "sussex essex middlesex wessex sexton sexagesima".split()

_STRICTBLOCKER = "http://127.0.0.1:47113"
_DOMAIN = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")
_SCRIPT = """
var HOSTS = %s, HINTS = %s, SAFE = %s, EXTRA = %s, ALLOWED = %s;
function under(host, list) {
  for (var i = 0; i < list.length; i++) {
    if (host === list[i] || host.slice(-list[i].length - 1) === "." + list[i]) return true;
  }
  return false;
}
function has(text, list) {
  for (var i = 0; i < list.length; i++) { if (text.indexOf(list[i]) !== -1) return true; }
  return false;
}
function blocked(host) {
  host = host.toLowerCase().replace(/\\.+$/, "");
  if (under(host, HOSTS) || under(host, EXTRA)) return true;
  var labels = host.split(".");
  for (var i = 0; i < labels.length; i++) {
    if (has(labels[i], HINTS) || (labels[i].indexOf("sex") !== -1 && !has(labels[i], SAFE))) return true;
  }
  return ALLOWED !== null && host !== "localhost" && host !== "127.0.0.1" && !under(host, ALLOWED);
}
function FindProxyForURL(url, host) { return blocked(host) ? "PROXY 127.0.0.1:9" : %s; }
"""


class Rules(NamedTuple):
    blocked: list[str] = []
    allowed: list[str] | None = None   # a list means "only these sites may open"

    def stricter_than(self, other: "Rules") -> bool:
        """Whether these rules block anything that the other ones let through."""
        if set(self.blocked) - set(other.blocked):
            return True
        return self.allowed is not None and (other.allowed is None or bool(set(other.allowed) - set(self.allowed)))


def _ask(path: str) -> bytes:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(_STRICTBLOCKER + path, timeout=1) as response:
        return response.read()


def your_rules() -> Rules:
    """The rules in the StrictBlocker app now. If it isn't running, the last ones it gave are used."""
    saved = profiles.PROFILE_ROOT.parent / "strictblocker-sites.json"
    try:
        found = json.loads(_ask("/config").decode("utf-8"))
        rules = Rules(_sites(found.get("blockDomains")), _sites(found.get("allowedSites")) if found.get("webFilterEnabled") else None)
    except (OSError, ValueError, AttributeError):
        try:
            last = json.loads(saved.read_text(encoding="utf-8"))
            if isinstance(last, list):   # written by older versions
                last = {"blocked": last}
            return Rules(_sites(last.get("blocked")), None if last.get("allowed") is None else _sites(last["allowed"]))
        except (OSError, ValueError, TypeError, AttributeError):
            return Rules()
    try:
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(rules._asdict()), encoding="utf-8")
    except OSError:
        pass
    return rules


def tell_strictblocker(data_dir: Path) -> None:
    """Says that the filter is on in this open profile. Without this, StrictBlocker closes its Firefox window."""
    try:
        _ask("/heartbeat?b=trickster3&dir=" + quote(str(data_dir), safe=""))
    except (OSError, ValueError):
        pass   # StrictBlocker isn't running


def _sites(found: Any) -> list[str]:
    return sorted({_clean(site) for site in found or []} - {""})


def _clean(site: Any) -> str:
    text = re.sub(r"^[a-z]+://", "", str(site).strip().lower()).split("/")[0].split(":")[0].removeprefix("www.")
    return text if _DOMAIN.fullmatch(text) else ""


def route(proxy: dict[str, Any] | None) -> str:
    """The proxy in the script's own words. Only one choice is given, so there is never a direct fallback."""
    if not proxy:
        return "DIRECT"
    kind = {"http": "PROXY", "https": "PROXY", "ssl": "PROXY", "socks4": "SOCKS4", "socks5": "SOCKS5"}[str(proxy.get("type", "http")).lower()]
    host = str(proxy["host"]).strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]+|\[?[0-9A-Fa-f:.]+\]?", host):
        raise ValueError("The proxy host is invalid. Firefox will not start with a broken proxy.")
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{kind} {host}:{int(proxy['port'])}"


def script(proxy: dict[str, Any] | None, rules: Rules = Rules()) -> str:
    return _SCRIPT % tuple(json.dumps(x) for x in (ADULT_HOSTS, ADULT_HINTS, SEX_SAFE, rules.blocked, rules.allowed, route(proxy)))


def preferences(proxy: dict[str, Any] | None, rules: Rules) -> dict[str, Any]:
    return {
        "network.proxy.type": 2,
        "network.proxy.autoconfig_url": "data:application/x-ns-proxy-autoconfig," + quote(script(proxy, rules)),
        "network.proxy.failover_direct": False,
        "network.proxy.allow_bypass": False,
    }

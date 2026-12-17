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
from typing import Any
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

_STRICTBLOCKER_CONFIG = "http://127.0.0.1:47113/config"
_DOMAIN = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")
_SCRIPT = """
var HOSTS = %s, HINTS = %s, SAFE = %s, EXTRA = %s;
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
  return false;
}
function FindProxyForURL(url, host) { return blocked(host) ? "PROXY 127.0.0.1:9" : %s; }
"""


def your_blocked_sites() -> list[str]:
    """Sites you block in the StrictBlocker app. If it isn't running, the last list it gave is used."""
    saved = profiles.PROFILE_ROOT.parent / "strictblocker-sites.json"
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(_STRICTBLOCKER_CONFIG, timeout=1) as response:
            found = json.loads(response.read().decode("utf-8")).get("blockDomains") or []
        sites = sorted({_clean(site) for site in found} - {""})
    except (OSError, ValueError, AttributeError):
        try:
            sites = [site for site in json.loads(saved.read_text(encoding="utf-8")) if _clean(site) == site and site]
        except (OSError, ValueError, TypeError):
            sites = []
        return sites
    try:
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(sites), encoding="utf-8")
    except OSError:
        pass
    return sites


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


def script(proxy: dict[str, Any] | None, extra: list[str] | None = None) -> str:
    return _SCRIPT % tuple(json.dumps(x) for x in (ADULT_HOSTS, ADULT_HINTS, SEX_SAFE, extra or [], route(proxy)))


def preferences(proxy: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "network.proxy.type": 2,
        "network.proxy.autoconfig_url": "data:application/x-ns-proxy-autoconfig," + quote(script(proxy, your_blocked_sites())),
        "network.proxy.failover_direct": False,
        "network.proxy.allow_bypass": False,
    }

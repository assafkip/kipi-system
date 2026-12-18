"""The one Reddit source list every Arctic Shift consumer reads.

Founder-directed 2026-12-11: "One Reddit source for everything." Before this
module there were at least three lists: threat_signals.py had its own tuple,
Amber's lanes read config/social-sources.json, and the podcast had its own
list in gtm/scripts/podcast/sources.json. A room added to one was invisible to
the others, which is how r/threatintel and r/OSINT reached Amber but not the
threat-signal feed.

So the list lives here, beside the transport, in the plugin every instance
vendors. A consumer asks for a lane, never for its own tuple:

    from reddit_arctic import sources
    rooms = sources.for_lane("threat_signals")

`SOURCES` is the flat union, which is what "one list" means. `LANES` is a set
of named views over that same list, so the podcast can keep reading AI-tool
rooms while the threat feed reads scam rooms without either owning a second
list. Adding a room means adding it here once.

The podcast's rooms were found in gtm/scripts/podcast/sources.json, under the
`reddit-tools` source, after Sana's review looked for them in q-consult/pipeline
and did not find them.
"""
from __future__ import annotations

PODCAST_SUBREDDITS = (
    "ClaudeCode",
    "mcp",
    "ClaudeAI",
    "LocalLLaMA",
)

AMBER_SUBREDDITS = (
    "AI_Agents",
    "payments",
    "threatintel",
    "dfir",
    "OSINT",
    "computerforensics",
    "privateinvestigator",
    "CTI",
    "fraudprevention",
    "TrustAndSafety",
    "Scams",
    "scambait",
    "scambaiting",
    "ScamNumbers",
    "CryptoScams",
    "pigbutchering",
    "IdentityTheft",
    "cybersecurity_help",
    "Malware",
    "MalwareAnalysis",
    "ReverseEngineering",
    "netsec",
    "blueteamsec",
    "AskNetsec",
    "AMLCompliance",
    "cybercrime",
)

# The scam rooms the threat feed must never lose again. r/Scams, r/phishing
# and r/antivirus went dark through the PullPush fallback on 2026-12-09 and
# the feed read that as a quiet day. The collector reports a zero in plain
# words instead.
SCAM_SUBREDDITS = (
    "Scams",
    "phishing",
    "antivirus",
    "computerviruses",
    "scambait",
    "scambaiting",
    "ScamNumbers",
    "CryptoScams",
    "pigbutchering",
    "IdentityTheft",
    "fraudprevention",
)

THREAT_SIGNAL_SUBREDDITS = (
    "security",
    "Malware",
    "Scams",
    "cybersecurity_help",
    "techsupport",
    "cybersecurity",
    "antivirus",
    "computerviruses",
    "phishing",
    "netsec",
    "sysadmin",
    "privacy",
    "threatintel",
    "OSINT",
) + tuple(s for s in SCAM_SUBREDDITS if s.lower() not in {
    "scams", "phishing", "antivirus", "computerviruses"})

HOURLY_SUBREDDITS = AMBER_SUBREDDITS
INVESTIGATIONS_SUBREDDITS = AMBER_SUBREDDITS


def _unique(names) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for name in names:
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
    return tuple(out)


SOURCES = _unique(
    THREAT_SIGNAL_SUBREDDITS + AMBER_SUBREDDITS + PODCAST_SUBREDDITS
)

LANES = {
    "all": SOURCES,
    "threat_signals": THREAT_SIGNAL_SUBREDDITS,
    "investigations": INVESTIGATIONS_SUBREDDITS,
    "amber": AMBER_SUBREDDITS,
    "hourly": HOURLY_SUBREDDITS,
    "podcast": PODCAST_SUBREDDITS,
}

# Config source names that map to a lane. Keeping the mapping here is what lets
# a consumer drop its local subreddit list while the JSON keeps its caps and
# provenance notes.
SOURCE_LANES = {
    "reddit-prof-services": "amber",
    "reddit-tools": "podcast",
    "reddit-ai-builds": "podcast",
    "threat-signals": "threat_signals",
}


def for_lane(name: str) -> tuple[str, ...]:
    """The rooms for one consumer lane. Raises rather than returning empty."""
    try:
        return LANES[name]
    except KeyError:
        raise KeyError("unknown Reddit source lane %r; known: %s"
                       % (name, ", ".join(sorted(LANES)))) from None


def for_source(name: str, fallback=()) -> tuple[str, ...]:
    """The shared rooms for a configured source name.

    `fallback` is for a source that is not one of the fleet's named consumers,
    such as a test fixture. A known consumer never uses its config's local
    subreddit list, which is the point of the shared list.
    """
    lane = SOURCE_LANES.get(name)
    if lane:
        return for_lane(lane)
    return _unique(tuple(fallback or ()))


__all__ = [
    "AMBER_SUBREDDITS",
    "HOURLY_SUBREDDITS",
    "INVESTIGATIONS_SUBREDDITS",
    "LANES",
    "PODCAST_SUBREDDITS",
    "SCAM_SUBREDDITS",
    "SOURCES",
    "SOURCE_LANES",
    "THREAT_SIGNAL_SUBREDDITS",
    "for_lane",
    "for_source",
]
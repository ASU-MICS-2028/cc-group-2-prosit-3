"""Shared rules: thresholds, status colours, sensor health, and alert wording.

The backend decides the status of every reading, so every screen shows the
same colour for the same value (data contract §6.3, §7). These numbers match
``frontend/src/lib/status.ts``; change both together.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

THRESHOLDS = {
    "drain": {"watch": 60.0, "danger": 80.0, "unit": "percent"},
    "bin": {"watch": 70.0, "danger": 90.0, "unit": "percent"},
    "air": {"watch": 15.0, "danger": 35.0, "unit": "ug/m3"},
    "rain": {"watch": 10.0, "danger": 30.0, "unit": "mm/h"},
    "flood": {"watch": 40.0, "danger": 70.0, "unit": ""},
}
OFFLINE_AFTER = timedelta(minutes=45)
LOW_BATTERY = 20
# An unreviewed flood "act now" suggestion goes to NADMO after 10 minutes. A sped-up demo
# (60 platform minutes per real minute) can stretch this with SCA_ESCALATE_MINUTES.
ESCALATE_AFTER = timedelta(minutes=float(os.environ.get("SCA_ESCALATE_MINUTES", "10")))
LOCK_TIMEOUT = timedelta(minutes=5)  # an officer's review lock expires if they walk away


def status_for(kind: str, value: float | None) -> str:
    if value is None:
        return "offline"
    t = THRESHOLDS[kind]
    if value >= t["danger"]:
        return "danger"
    if value >= t["watch"]:
        return "watch"
    return "safe"


def health_for(battery: int | None, last_seen_at: datetime | None, in_maintenance: bool, now: datetime) -> str:
    if in_maintenance:
        return "maintenance"
    if last_seen_at is None or now - last_seen_at > OFFLINE_AFTER:
        return "offline"
    if battery is not None and battery < LOW_BATTERY:
        return "low-battery"
    return "ok"


# ------------------------------------------------------------------ alert wording
# From docs/alert-templates.md (Twi and Ga are drafts awaiting native-speaker review).
TEMPLATES: dict[str, dict[str, str]] = {
    "flood-danger": {
        "en": "AMA FLOOD ALERT: High flood risk in {zone} now. Drains are nearly full. Avoid low roads and drains. Move goods off the ground.",
        "tw": "AMA NSUYIRI KOKOBƆ: Nsuyiri asiane kɛse wɔ {zone} seesei. Nsukwan no aka kakra ma. Mfa akwan a ɛda fam ne nsukwan ho. Yi w'adeɛ fi fam.",
        "ga": "AMA NU AFƆ HE GBƆMƆ: Nu afɔ he oshara ni yɔɔ {zone} bianɛ. Shwɛ fioo ni nu tsɔji lɛ ayi obɔ. Tsi ohe kɛjɛ gbɛjegbɛi ni yɔɔ shishigbɛ kɛ nu homɔi ahe. Tsi nibii kɛjɛ shikpɔŋ lɛ nɔ.",
    },
    "flood-watch": {
        "en": "AMA FLOOD WATCH: Drains in {zone} are rising after heavy rain. Avoid walking near drains. We will update you.",
        "tw": "AMA NSUYIRI HWƐ YIE: Nsu rekɔ soro wɔ {zone} nsukwan mu esiane osu kɛse. Nnantew mmɛn nsukwan. Yɛbɛka nsɛm foforɔ akyerɛ wo.",
        "ga": "AMA NU AFƆ KWƐMƆ: Nu ni hoɔ yɛ {zone} lɛ miiya hiɛ yɛ nugbɔ ni nɛ waa sɛɛ. Tsi ohe kɛjɛ nyiɛmɔ he ni bɛŋkɛ nu tsɔji. Wɔbaahã bo saji heei.",
    },
    "air": {
        "en": "AMA AIR ADVISORY: Air in {zone} is unhealthy (PM2.5 {value}). Limit time outdoors, do not burn waste, wear a mask if you can.",
        "tw": "AMA MFRAMA HO KOKOBƆ: Mframa a ɛwɔ {zone} nye mma apɔmuden (PM2.5 {value}). Ntena abɔnten nkyɛ, nhyew nwura, fa mask hyɛ sɛ wobetumi a.",
        "ga": "AMA KƆƆYƆƆ HE GBƆMƆ: Kɔɔyɔɔ ni yɔɔ {zone} lɛ nɔ lɛ ehiii (PM2.5 {value}). Tsɔɔmɔ be ni okɛbaatsu nii yɛ kpo nɔ lɛ, kaashã jwɛi, wo mask kɛji obaanyɛ.",
    },
    "waste": {
        "en": "AMA TASK: {evidence} in {zone}. Please collect before {time}. Route is in the app.",
        "tw": "AMA ADWUMA: {evidence} wɔ {zone}. Yɛsrɛ wo, yi nwura no ansa na {time} adu. Kwan no wɔ app no mu.",
        "ga": "AMA NITSUMƆ: {evidence} yɛ {zone} nɔ. Ofainɛ jiemɔ jwɛi lɛ dani {time}. Gbɛ lɛ yɛ app lɛ mli.",
    },
}


def draft_messages(kind: str, severity: str, **values: object) -> dict[str, str]:
    key = f"flood-{severity}" if kind == "flood" else kind
    return {lang: text.format(**values) for lang, text in TEMPLATES[key].items()}


def sms_parts(text: str) -> int:
    """GSM-7 SMS: 160 characters in one message, 153 per part when split.
    Twi/Ga letters (ɛ, ɔ) force UCS-2: 70 characters, 67 per part."""
    if not text:
        return 0
    unicode = any(ord(c) > 0x7F for c in text)
    single, multi = (70, 67) if unicode else (160, 153)
    return 1 if len(text) <= single else -(-len(text) // multi)

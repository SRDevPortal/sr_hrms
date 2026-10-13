"""Deterministic synthetic attendance events; no Frappe or device dependency."""

from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from zoneinfo import ZoneInfo


SCENARIOS = {
    "present": (("09:00", "IN", 0), ("18:00", "OUT", 0)),
    "half_day": (("09:00", "IN", 0), ("13:00", "OUT", 0)),
    "missing_out": (("09:00", "IN", 0),),
    "overnight": (("22:00", "IN", 0), ("06:00", "OUT", 1)),
}


def build_batch(device, biometric_user_id, attendance_date, scenario="present", time_zone="UTC"):
    """Build repeatable events; changing only the batch reference preserves event IDs.

    The device name must identify a simulated device. Enrolment IDs remain strings
    so leading zeroes survive. Native F22 status codes are deliberately not guessed.
    """
    if not isinstance(device, str) or not device.startswith("DEV-SIM-F22-"):
        raise ValueError("Use a DEV-SIM-F22- simulated device.")
    if not isinstance(biometric_user_id, str) or not biometric_user_id.strip():
        raise ValueError("A non-empty string biometric user ID is required.")
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown scenario: {scenario}")
    day = date.fromisoformat(str(attendance_date))
    zone = timezone.utc if time_zone == "UTC" else ZoneInfo(time_zone)
    punches = []
    for clock, direction, offset in SCENARIOS[scenario]:
        stamp = datetime.combine(day + timedelta(days=offset), time.fromisoformat(clock), zone)
        identity = f"{device}|{biometric_user_id}|{stamp.isoformat()}|{direction}"
        punches.append({
            "transaction_id": "SIM-" + sha256(identity.encode()).hexdigest(),
            "biometric_user_id": biometric_user_id,
            "timestamp": stamp.isoformat(),
            "log_type": direction,
        })
    batch_identity = "|".join(punch["transaction_id"] for punch in punches)
    return {
        "device": device,
        "sync_reference": "SIM-BATCH-" + sha256(batch_identity.encode()).hexdigest(),
        "punches": punches,
    }

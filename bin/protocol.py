"""Decoder for Motor Town native telemetry (MTTM) v1.0 / v1.1 / v1.2.

Layout follows MotorTownTelemetryProtocol.md (doc revision 3). Little-endian,
no padding. Offsets in comments are from byte 0 of the datagram.
"""
import math
import struct

MAGIC = b"MTTM"
HEADER = struct.Struct("<4sBBH")  # 0..7

# 8..152: v1.0 payload (145 bytes)
V10 = struct.Struct("<qIqI 3f 4f 3f 3f 3f 3f ff ii f ffff B I f")
V10_NAMES = (
    "timestamp_us", "frame_number", "vehicle_id", "vehicle_class_hash",
    "position_cm", "rotation_xyzw", "velocity_world_cm_s", "velocity_local_cm_s",
    "angular_velocity_local_rad_s", "acceleration_local_cm_s2",
    "engine_rpm", "engine_max_rpm", "current_gear", "max_forward_gear",
    "speed_kmh", "throttle", "brake", "clutch", "steering",
    "handbrake", "flags", "fuel_ratio",
)
V10_GROUPS = (1, 1, 1, 1, 3, 4, 3, 3, 3, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1)
assert len(V10_GROUPS) == len(V10_NAMES) and sum(V10_GROUPS) == 35
assert V10.size == 145, V10.size

# 153..292: v1.1 scalar block, then wheel_count at 292
V11A = struct.Struct("<I 9B 14f d 8f HHBB hh 3f q B")
V11A_NAMES = (
    "flags2", "autopilot_mode", "turn_signal", "transmission_type", "fuel_type",
    "mission_type", "weather", "destination_kind", "race_source", "num_reverse_gears",
    "coolant_temp_c", "engine_torque_nm", "engine_power_kw", "boost_bar",
    "engine_damage", "current_gear_ratio", "cruise_target_kmh",
    "speed_limiter_target_kmh", "autopilot_max_speed_kmh", "fuel_amount",
    "fuel_capacity", "fuel_rate_lph", "fuel_economy_kpl", "ev_power_ratio",
    "odometer_km", "road_speed_limit_kmh", "destination_distance_m",
    "gross_weight_kg", "cargo_weight_kg", "race_elapsed_s", "lap_time_s",
    "last_lap_s", "best_lap_s", "lap_number", "total_laps", "race_position",
    "num_racers", "section_index", "section_count", "time_of_day_h", "air_temp_c",
    "rain_strength", "money", "wheel_count",
)
assert V11A.size == 140, V11A.size

WHEEL = struct.Struct("<11f BB")  # 46 bytes
WHEEL_NAMES = (
    "angular_velocity_rad_s", "slip_ratio", "slip_angle_deg", "suspension_travel_m",
    "suspension_ratio", "tire_temp_c", "brake_temp_c", "vertical_load_n",
    "tire_damage", "local_forward_m", "local_right_m", "surface", "contact",
)
assert WHEEL.size == 46
WHEEL_SLOTS = 10
V11_TAIL = struct.Struct("<64s32s")  # 753 name, 817 key
V12 = struct.Struct("<ffB")  # 849..857

MIN_PAYLOAD = 145


class DecodeError(ValueError):
    pass


def _text(b: bytes) -> str:
    return b.split(b"\0", 1)[0].decode("utf-8", "replace")


def decode(data: bytes) -> dict:
    if len(data) < HEADER.size:
        raise DecodeError("datagram shorter than header")
    magic, major, minor, payload_size = HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise DecodeError("bad magic (Forza-compatible output selected?)")
    if major != 1:
        raise DecodeError(f"unsupported major version {major}")
    if payload_size < MIN_PAYLOAD or len(data) != 8 + payload_size:
        raise DecodeError(f"length mismatch: payload_size={payload_size} len={len(data)}")

    out = {"version": (major, minor)}
    vals = V10.unpack_from(data, 8)
    i = 0
    for name, n in zip(V10_NAMES, V10_GROUPS):
        if n == 1:
            out[name] = vals[i]
        else:
            out[name] = vals[i:i + n]
        i += n
    for v in vals:
        if isinstance(v, float) and not math.isfinite(v):
            raise DecodeError("non-finite float in core block")

    if payload_size >= 841:
        v = V11A.unpack_from(data, 153)
        out.update(zip(V11A_NAMES, v))
        wheels = []
        count = min(out["wheel_count"], WHEEL_SLOTS)
        for n in range(count):
            w = WHEEL.unpack_from(data, 293 + 46 * n)
            wheels.append(dict(zip(WHEEL_NAMES, w)))
        out["wheels"] = wheels
        name, key = V11_TAIL.unpack_from(data, 753)
        out["vehicle_name_en"] = _text(name)
        out["vehicle_key"] = _text(key)
    if payload_size >= 850:
        a, b, c = V12.unpack_from(data, 849)
        out["combination_gross_weight_kg"] = a
        out["trailers_cargo_weight_kg"] = b
        out["trailer_count"] = c
    return out


# ---- encoder, used only by tests / the simulator --------------------------------

def encode_v12(p: dict) -> bytes:
    """Build a v1.2 datagram from a dict shaped like decode() output."""
    core = []
    for name, n in zip(V10_NAMES, V10_GROUPS):
        v = p[name]
        core.extend(v if n > 1 else [v])
    body = V10.pack(*core)
    body += V11A.pack(*[p[n] for n in V11A_NAMES])
    wb = b""
    for n in range(WHEEL_SLOTS):
        if n < len(p["wheels"]):
            wb += WHEEL.pack(*[p["wheels"][n][k] for k in WHEEL_NAMES])
        else:
            wb += b"\0" * 46
    body += wb
    body += V11_TAIL.pack(p["vehicle_name_en"].encode(), p["vehicle_key"].encode())
    body += V12.pack(p["combination_gross_weight_kg"], p["trailers_cargo_weight_kg"],
                     p["trailer_count"])
    return HEADER.pack(MAGIC, 1, 2, len(body)) + body


# ---- human-readable names for enums and flag bits (doc tables) --------------------

FLAGS = {0x01: "paused", 0x02: "vehicle_present", 0x04: "reverse", 0x08: "headlights",
         0x10: "abs_active", 0x20: "tc_active", 0x40: "cruise_active"}
FLAGS2 = {
    0x00001: "autopilot_selected", 0x00002: "ai_driving", 0x00004: "engine_overheated",
    0x00008: "ignition_on", 0x00010: "rev_limiter", 0x00020: "shifting",
    0x00040: "auto_shift", 0x00080: "high_beam", 0x00100: "brake_lights", 0x00200: "horn",
    0x00400: "parking_brake", 0x00800: "wrong_way", 0x01000: "speed_limiter",
    0x02000: "trailer_attached", 0x04000: "in_event_race", 0x08000: "race_finished",
    0x10000: "disqualified", 0x20000: "is_police", 0x40000: "is_suspect",
}
ENUMS = {
    "autopilot_mode": ["off", "cruise control", "autopilot"],
    "turn_signal": ["off", "left", "right", "hazard"],
    "transmission_type": ["standard", "Eaton Fuller 18-speed", "Eaton Fuller 13-speed", "CVT"],
    "fuel_type": ["none", "gasoline", "diesel", "electric", "water"],
    "mission_type": ["none", "time attack", "autocross", "delivery", "race", "police"],
    "weather": ["sunny", "rain", "fog"],
    "destination_kind": ["none", "quest", "cargo", "mail", "passenger", "bus stop", "towing",
                         "police/getaway", "fire", "escort", "event", "custom marker"],
    "race_source": ["none", "event race", "time attack", "autocross"],
}
SURFACES = ["default", "grass", "dirt", "vehicle", "metal", "asphalt", "wood", "snow",
            "rubber", "plastic", "sand", "mud", "water"]


def enum_name(field, v):
    names = SURFACES if field == "surface" else ENUMS.get(field, [])
    return names[v] if 0 <= v < len(names) else ("unknown" if v == 255 else f"new value {v}")


def flag_names(value, table):
    return [n for m, n in table.items() if value & m]

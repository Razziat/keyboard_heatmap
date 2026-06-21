from __future__ import annotations

import hashlib
import math
import random
import string
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Iterable

from .learning import RidgeModel, fit_weighted_ridge


MIN_CHARACTER_EVENTS = 5000
MIN_TIMING_EVENTS = 1000
MIN_CORRECTIONS = 300


@dataclass(frozen=True)
class Position:
    code: str
    row: int
    column: int
    x: float
    y: float
    finger: int
    hand: str
    effort: float


CHARACTER_ROWS = (
    ("41", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13"),
    ("16", "17", "18", "19", "20", "21", "22", "23", "24", "25", "26", "27", "43"),
    ("30", "31", "32", "33", "34", "35", "36", "37", "38", "39", "40"),
    ("44", "45", "46", "47", "48", "49", "50", "51", "52", "53"),
)
ROW_OFFSETS = (0.0, 0.45, 0.72, 1.15)
ROW_BASE_COST = (2.05, 1.34, 1.0, 1.56)
FINGERS_BY_ROW = (
    (0, 0, 1, 2, 3, 3, 4, 4, 5, 6, 7, 7, 7),
    (0, 0, 1, 2, 3, 3, 4, 4, 5, 6, 7, 7, 7),
    (0, 1, 2, 3, 3, 4, 4, 5, 6, 7, 7),
    (0, 1, 2, 3, 3, 4, 4, 5, 6, 7),
)
HAND_BY_FINGER = ("left", "left", "left", "left", "right", "right", "right", "right")
FINGER_PENALTY = (0.42, 0.17, 0.05, 0.0, 0.0, 0.05, 0.17, 0.42)

POSITIONS = tuple(
    Position(
        code=code,
        row=row_index,
        column=column_index,
        x=column_index + ROW_OFFSETS[row_index],
        y=float(row_index),
        finger=FINGERS_BY_ROW[row_index][column_index],
        hand=HAND_BY_FINGER[FINGERS_BY_ROW[row_index][column_index]],
        effort=ROW_BASE_COST[row_index]
        + FINGER_PENALTY[FINGERS_BY_ROW[row_index][column_index]]
        + (0.18 if column_index >= 11 else 0.0),
    )
    for row_index, row in enumerate(CHARACTER_ROWS)
    for column_index, code in enumerate(row)
)
POSITION_BY_CODE = {position.code: index for index, position in enumerate(POSITIONS)}
ROW_LENGTHS = tuple(len(row) for row in CHARACTER_ROWS)


KNOWN_LAYOUTS = (
    {
        "id": "qwerty-us",
        "name": "QWERTY US",
        "description": "Disposition actuellement detectee, tres compatible avec les raccourcis et outils de developpement.",
        "rows": ("`1234567890-=", "qwertyuiop[]\\", "asdfghjkl;'", "zxcvbnm,./"),
        "shift_rows": ("~!@#$%^&*()_+", "QWERTYUIOP{}|", 'ASDFGHJKL:"', "ZXCVBNM<>?"),
    },
    {
        "id": "colemak",
        "name": "Colemak",
        "description": "Disposition existante qui rapproche les lettres frequentes de la rangee de repos.",
        "rows": ("`1234567890-=", "qwfpgjluy;[]\\", "arstdhneio'", "zxcvbkm,./"),
        "shift_rows": ("~!@#$%^&*()_+", "QWFPGJLUY:{}|", 'ARSTDHNEIO"', "ZXCVBKM<>?"),
    },
    {
        "id": "dvorak",
        "name": "Dvorak",
        "description": "Disposition existante optimisee pour l'alternance des mains et la frappe en anglais.",
        "rows": ("`1234567890[]", "',.pyfgcrl/=\\", "aoeuidhtns-", ";qjkxbmwvz"),
        "shift_rows": ("~!@#$%^&*(){}", '"<>PYFGCRL?+|', "AOEUIDHTNS_", ":QJKXBMWVZ"),
    },
    {
        "id": "azerty-fr",
        "name": "AZERTY francais",
        "description": "Disposition francaise classique, adaptee aux accents et au texte francais.",
        "rows": ("²&é\"'(-è_çà)=", "azertyuiop^$*", "qsdfghjklmù", "<wxcvbn,;:"),
        "shift_rows": ("~1234567890°+", "AZERTYUIOP¨£µ", "QSDFGHJKLM%", ">WXCVBN?. /".replace(" ", "")),
    },
)

DEFAULT_SYMBOLS = list(string.digits + string.punctuation)


@dataclass(frozen=True)
class LearnedModels:
    latency: RidgeModel | None
    error: RidgeModel | None
    timing_events: int
    correction_events: int


def normalize_token(value: Any) -> str:
    text = str(value or "")
    if len(text) != 1 or text.isspace():
        return ""
    return text.lower() if text.isalpha() else text


def modifier_count(value: Any) -> int:
    return len([part for part in str(value or "").split("+") if part])


def build_dataset(
    character_rows: Iterable[dict[str, Any]],
    transition_rows: Iterable[dict[str, Any]],
    timing_rows: Iterable[dict[str, Any]],
    correction_rows: Iterable[dict[str, Any]],
    key_usage_rows: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    frequencies: dict[str, int] = defaultdict(int)
    modifier_totals: dict[str, int] = defaultdict(int)
    token_by_code_weights: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in character_rows:
        token = normalize_token(row.get("char"))
        if not token:
            continue
        total = max(0, int(row.get("total", 0)))
        frequencies[token] += total
        modifier_totals[token] += total * modifier_count(row.get("modifiers"))
        token_by_code_weights[str(row.get("physical_code", ""))][token] += total

    token_by_code = {
        code: max(weights, key=weights.get)
        for code, weights in token_by_code_weights.items()
        if weights
    }
    transitions: dict[tuple[str, str], int] = defaultdict(int)
    raw_transition_events = 0
    for row in transition_rows:
        total = max(0, int(row.get("total", 0)))
        raw_transition_events += total
        source = token_by_code.get(str(row.get("from_physical_code", "")), "")
        target = token_by_code.get(str(row.get("to_physical_code", "")), "")
        if source and target:
            transitions[(source, target)] += total

    return {
        "frequencies": dict(frequencies),
        "modifier_totals": dict(modifier_totals),
        "transitions": dict(transitions),
        "character_events": sum(frequencies.values()),
        "transition_events": raw_transition_events,
        "timing_rows": [dict(row) for row in timing_rows],
        "correction_rows": [dict(row) for row in correction_rows],
        "key_usage": {
            str(row.get("physical_code", "")): max(0, int(row.get("total", 0)))
            for row in key_usage_rows
        },
    }


def transition_features(source: Position, target: Position) -> list[float]:
    distance = math.hypot(source.x - target.x, source.y - target.y)
    return [
        distance,
        1.0 if source.finger == target.finger else 0.0,
        1.0 if source.hand == target.hand else 0.0,
        abs(source.row - target.row),
        source.effort,
        target.effort,
        1.0 if source.code == target.code else 0.0,
    ]


def position_error_features(position: Position) -> list[float]:
    return [
        position.effort,
        float(position.row),
        1.0 if position.finger in {0, 7} else 0.0,
        abs(position.column - (len(CHARACTER_ROWS[position.row]) - 1) / 2),
    ]


def train_models(dataset: dict[str, Any]) -> LearnedModels:
    latency_samples = []
    timing_events = 0
    for row in dataset["timing_rows"]:
        source_index = POSITION_BY_CODE.get(str(row.get("from_physical_code", "")))
        target_index = POSITION_BY_CODE.get(str(row.get("to_physical_code", "")))
        count = max(0, int(row.get("count", 0)))
        if source_index is None or target_index is None or count <= 0:
            continue
        timing_events += count
        average_ms = float(row.get("total_interval_ms", 0.0)) / count
        average_ms = max(35.0, min(1500.0, average_ms))
        latency_samples.append(
            (transition_features(POSITIONS[source_index], POSITIONS[target_index]), average_ms, count)
        )
    latency_model = None
    if timing_events >= 300 and len(latency_samples) >= 10:
        latency_model = fit_weighted_ridge(latency_samples, regularization=0.45)

    corrections_by_code: dict[str, int] = defaultdict(int)
    correction_events = 0
    for row in dataset["correction_rows"]:
        count = max(0, int(row.get("count", 0)))
        correction_events += count
        corrections_by_code[str(row.get("wrong_physical_code", ""))] += count

    error_samples = []
    for code, usage in dataset["key_usage"].items():
        position_index = POSITION_BY_CODE.get(code)
        if position_index is None or usage < 5:
            continue
        corrections = corrections_by_code.get(code, 0)
        smoothed_rate = (corrections + 1.0) / (usage + 40.0)
        error_samples.append(
            (position_error_features(POSITIONS[position_index]), min(0.45, smoothed_rate), usage)
        )
    error_model = None
    if correction_events >= 30 and len(error_samples) >= 8:
        error_model = fit_weighted_ridge(error_samples, regularization=1.4)

    return LearnedModels(
        latency=latency_model,
        error=error_model,
        timing_events=timing_events,
        correction_events=correction_events,
    )


def split_rows(values: Iterable[str]) -> list[list[str]]:
    items = ["" if value.startswith("__empty_") else value for value in values]
    rows = []
    offset = 0
    for length in ROW_LENGTHS:
        rows.append(items[offset:offset + length])
        offset += length
    return rows


def layout_access(layout: dict[str, Any]) -> dict[str, tuple[int, int]]:
    access: dict[str, tuple[int, int]] = {}
    direct = "".join(layout["rows"])
    shifted = "".join(layout["shift_rows"])
    for index, token in enumerate(direct):
        normalized = normalize_token(token)
        if normalized:
            access.setdefault(normalized, (index, 0))
    for index, token in enumerate(shifted):
        normalized = normalize_token(token)
        if normalized and normalized not in access:
            access[normalized] = (index, 1)
    return access


def predicted_latency(source: Position, target: Position, models: LearnedModels) -> float:
    if models.latency:
        return max(45.0, min(1200.0, models.latency.predict(transition_features(source, target))))
    distance = math.hypot(source.x - target.x, source.y - target.y)
    return (
        145.0
        + distance * 33.0
        + (78.0 if source.finger == target.finger else 0.0)
        + (14.0 if source.hand == target.hand else 0.0)
        + target.effort * 15.0
        - (32.0 if source.code == target.code else 0.0)
    )


def predicted_error_rate(position: Position, models: LearnedModels) -> float:
    if models.error:
        return max(0.002, min(0.35, models.error.predict(position_error_features(position))))
    return min(
        0.16,
        0.009 + position.effort * 0.007 + (0.012 if position.finger in {0, 7} else 0.0),
    )


def score_access(
    access: dict[str, tuple[int, int]],
    dataset: dict[str, Any],
    models: LearnedModels,
) -> dict[str, float]:
    frequencies: dict[str, int] = dataset["frequencies"]
    transitions: dict[tuple[str, str], int] = dataset["transitions"]
    total_frequency = sum(frequencies.values()) or 1
    total_transitions = sum(transitions.values()) or 1
    frequency_latency = 0.0
    error_events = 0.0
    mapped_events = 0

    for token, total in frequencies.items():
        target_access = access.get(token)
        if target_access is None:
            frequency_latency += total * 620.0
            error_events += total * 0.18
            continue
        position = POSITIONS[target_access[0]]
        layer = target_access[1]
        frequency_latency += total * (125.0 + position.effort * 22.0 + layer * 72.0)
        error_events += total * min(0.5, predicted_error_rate(position, models) + layer * 0.012)
        mapped_events += total

    transition_latency = 0.0
    modeled_transitions = 0
    for (source_token, target_token), total in transitions.items():
        source_access = access.get(source_token)
        target_access = access.get(target_token)
        if source_access is None or target_access is None:
            transition_latency += total * 620.0
            continue
        source = POSITIONS[source_access[0]]
        target = POSITIONS[target_access[0]]
        layer_penalty = (source_access[1] + target_access[1]) * 55.0
        transition_latency += total * (predicted_latency(source, target, models) + layer_penalty)
        modeled_transitions += total

    average_frequency_ms = frequency_latency / total_frequency
    average_transition_ms = transition_latency / total_transitions
    error_rate = error_events / total_frequency
    estimated_ms = average_frequency_ms * 0.28 + average_transition_ms * 0.72 + error_rate * 520.0
    return {
        "score": round(estimated_ms, 5),
        "estimated_ms_per_key": round(estimated_ms, 2),
        "estimated_wpm": round(60000.0 / max(estimated_ms * 5.0, 1.0), 1),
        "estimated_error_rate": round(error_rate, 5),
        "coverage": round(mapped_events / total_frequency, 4),
        "transition_coverage": round(modeled_transitions / total_transitions, 4),
    }


def symbol_universe(dataset: dict[str, Any]) -> list[str]:
    frequencies: dict[str, int] = dataset["frequencies"]
    observed = sorted(frequencies, key=lambda token: (-frequencies[token], token))
    result = list(string.ascii_lowercase)
    for token in [*observed, *DEFAULT_SYMBOLS]:
        normalized = normalize_token(token)
        if normalized and normalized not in result:
            result.append(normalized)
    return result


def layer_symbols(dataset: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    frequencies: dict[str, int] = dataset["frequencies"]
    universe = symbol_universe(dataset)
    non_letters = [token for token in universe if token not in string.ascii_lowercase]
    non_letters.sort(key=lambda token: (-frequencies.get(token, 0), token))
    direct = list(string.ascii_lowercase) + non_letters[:len(POSITIONS) - 26]
    remaining = [token for token in universe if token not in direct]
    shift = remaining[:len(POSITIONS)]
    altgr = remaining[len(POSITIONS):len(POSITIONS) * 2]
    return (
        _fill_layer(direct),
        _fill_layer(shift),
        _fill_layer(altgr),
    )


def _fill_layer(layer: list[str]) -> list[str]:
    result = list(dict.fromkeys(layer))
    placeholder = 1
    while len(result) < len(POSITIONS):
        token = f"__empty_{placeholder}__"
        if token not in result:
            result.append(token)
        placeholder += 1
    return result[:len(POSITIONS)]


def access_from_layers(layers: list[list[str]]) -> dict[str, tuple[int, int]]:
    access: dict[str, tuple[int, int]] = {}
    for layer_index, values in enumerate(layers):
        for position_index, token in enumerate(values):
            if token.startswith("__empty_"):
                continue
            access.setdefault(token, (position_index, layer_index))
    return access


def initial_assignment(tokens: list[str], frequencies: dict[str, int]) -> list[str]:
    token_order = sorted(tokens, key=lambda token: (-frequencies.get(token, 0), token))
    position_order = sorted(range(len(POSITIONS)), key=lambda index: POSITIONS[index].effort)
    assignment = [""] * len(POSITIONS)
    for token, position_index in zip(token_order, position_order, strict=True):
        assignment[position_index] = token
    return assignment


def evolve_layer(
    layers: list[list[str]],
    layer_index: int,
    dataset: dict[str, Any],
    models: LearnedModels,
    generator: random.Random,
    generations: int,
    population_size: int,
) -> list[str]:
    frequencies = dataset["frequencies"]
    seed_assignment = initial_assignment(layers[layer_index], frequencies)
    population = [seed_assignment]
    for _ in range(population_size - 1):
        candidate = seed_assignment[:]
        for _swap in range(generator.randint(4, 14)):
            left, right = generator.sample(range(len(candidate)), 2)
            candidate[left], candidate[right] = candidate[right], candidate[left]
        population.append(candidate)

    cache: dict[tuple[str, ...], float] = {}

    def candidate_score(candidate: list[str]) -> float:
        key = tuple(candidate)
        if key not in cache:
            candidate_layers = [layer[:] for layer in layers]
            candidate_layers[layer_index] = candidate
            cache[key] = score_access(access_from_layers(candidate_layers), dataset, models)["score"]
        return cache[key]

    elite_count = max(4, population_size // 6)
    for _generation in range(generations):
        population.sort(key=candidate_score)
        next_population = [candidate[:] for candidate in population[:elite_count]]
        while len(next_population) < population_size:
            first = min(generator.sample(population[: max(elite_count * 3, 8)], 3), key=candidate_score)
            second = min(generator.sample(population[: max(elite_count * 3, 8)], 3), key=candidate_score)
            child = ordered_crossover(first, second, generator)
            mutation_count = 1 if generator.random() < 0.78 else 2
            for _mutation in range(mutation_count):
                left, right = generator.sample(range(len(child)), 2)
                child[left], child[right] = child[right], child[left]
            next_population.append(child)
        population = next_population
    population.sort(key=candidate_score)
    return population[0]


def ordered_crossover(first: list[str], second: list[str], generator: random.Random) -> list[str]:
    left, right = sorted(generator.sample(range(len(first)), 2))
    child: list[str | None] = [None] * len(first)
    child[left:right] = first[left:right]
    remaining = [token for token in second if token not in child]
    remaining_iterator = iter(remaining)
    return [token if token is not None else next(remaining_iterator) for token in child]


def refine_layer(
    layers: list[list[str]],
    layer_index: int,
    dataset: dict[str, Any],
    models: LearnedModels,
) -> list[str]:
    best = layers[layer_index][:]
    best_score = score_access(access_from_layers(layers), dataset, models)["score"]
    for left in range(len(best)):
        for right in range(left + 1, len(best)):
            candidate = best[:]
            candidate[left], candidate[right] = candidate[right], candidate[left]
            candidate_layers = [layer[:] for layer in layers]
            candidate_layers[layer_index] = candidate
            score = score_access(access_from_layers(candidate_layers), dataset, models)["score"]
            if score < best_score:
                best = candidate
                best_score = score
    return best


def optimize_custom(
    dataset: dict[str, Any],
    models: LearnedModels,
) -> tuple[list[list[str]], dict[str, float]]:
    layers = [list(layer) for layer in layer_symbols(dataset)]
    seed_material = "|".join(
        f"{token}:{dataset['frequencies'][token]}"
        for token in sorted(dataset["frequencies"])
    )
    generator = random.Random(int(hashlib.sha256(seed_material.encode("utf-8")).hexdigest()[:16], 16))
    layers[0] = evolve_layer(layers, 0, dataset, models, generator, generations=58, population_size=42)
    layers[1] = evolve_layer(layers, 1, dataset, models, generator, generations=24, population_size=24)
    layers[2] = evolve_layer(layers, 2, dataset, models, generator, generations=12, population_size=18)
    layers[0] = refine_layer(layers, 0, dataset, models)
    return layers, score_access(access_from_layers(layers), dataset, models)


def percent_speed_gain(milliseconds: float, baseline_milliseconds: float) -> float:
    if milliseconds <= 0 or baseline_milliseconds <= 0:
        return 0.0
    return round((baseline_milliseconds / milliseconds - 1.0) * 100.0, 1)


def percent_error_reduction(error_rate: float, baseline_error_rate: float) -> float:
    if baseline_error_rate <= 0:
        return 0.0
    return round((baseline_error_rate - error_rate) / baseline_error_rate * 100.0, 1)


def layout_result(
    layout: dict[str, Any],
    details: dict[str, float],
    baseline: dict[str, float],
) -> dict[str, Any]:
    return {
        "id": layout["id"],
        "name": layout["name"],
        "description": layout["description"],
        "rows": [list(row) for row in layout["rows"]],
        "shift_rows": [list(row) for row in layout["shift_rows"]],
        "score": details["score"],
        "improvement_percent": percent_speed_gain(details["estimated_ms_per_key"], baseline["estimated_ms_per_key"]),
        "speed_gain_percent": percent_speed_gain(details["estimated_ms_per_key"], baseline["estimated_ms_per_key"]),
        "error_reduction_percent": percent_error_reduction(details["estimated_error_rate"], baseline["estimated_error_rate"]),
        "coverage_percent": round(details["coverage"] * 100, 1),
        "estimated_wpm": details["estimated_wpm"],
        "estimated_error_percent": round(details["estimated_error_rate"] * 100, 2),
        "components": details,
    }


def recommend_layouts(
    character_rows: Iterable[dict[str, Any]],
    transition_rows: Iterable[dict[str, Any]],
    timing_rows: Iterable[dict[str, Any]],
    correction_rows: Iterable[dict[str, Any]],
    key_usage_rows: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    dataset = build_dataset(
        character_rows,
        transition_rows,
        timing_rows,
        correction_rows,
        key_usage_rows,
    )
    models = train_models(dataset)
    known_scores = [
        (layout, score_access(layout_access(layout), dataset, models))
        for layout in KNOWN_LAYOUTS
    ]
    baseline_details = known_scores[0][1]
    best_layout, best_known_details = min(known_scores, key=lambda item: item[1]["score"])
    custom_layers, custom_details = optimize_custom(dataset, models)

    status = "ready"
    if (
        dataset["character_events"] < MIN_CHARACTER_EVENTS
        or models.timing_events < MIN_TIMING_EVENTS
        or models.correction_events < MIN_CORRECTIONS
    ):
        status = "collecting"

    return {
        "status": status,
        "sample": {
            "character_events": dataset["character_events"],
            "transition_events": dataset["transition_events"],
            "timing_events": models.timing_events,
            "correction_events": models.correction_events,
            "minimum_character_events": MIN_CHARACTER_EVENTS,
            "minimum_timing_events": MIN_TIMING_EVENTS,
            "minimum_corrections": MIN_CORRECTIONS,
        },
        "baseline": {
            "id": "qwerty-us",
            "name": "QWERTY US",
            **baseline_details,
        },
        "existing": layout_result(best_layout, best_known_details, baseline_details),
        "custom": {
            "id": "custom-personalized",
            "name": "Disposition personnalisee optimale",
            "description": "Disposition principale recherchee sur trois couches a partir de ta vitesse, de tes erreurs et de tes transitions.",
            "rows": split_rows(custom_layers[0]),
            "shift_rows": split_rows(custom_layers[1]),
            "altgr_rows": split_rows(custom_layers[2]),
            "score": custom_details["score"],
            "improvement_percent": percent_speed_gain(custom_details["estimated_ms_per_key"], baseline_details["estimated_ms_per_key"]),
            "speed_gain_percent": percent_speed_gain(custom_details["estimated_ms_per_key"], baseline_details["estimated_ms_per_key"]),
            "error_reduction_percent": percent_error_reduction(custom_details["estimated_error_rate"], baseline_details["estimated_error_rate"]),
            "coverage_percent": round(custom_details["coverage"] * 100, 1),
            "estimated_wpm": custom_details["estimated_wpm"],
            "estimated_error_percent": round(custom_details["estimated_error_rate"] * 100, 2),
            "direct_symbols": [token for token in custom_layers[0] if not token.isalpha()],
            "altgr_symbols": [token for token in custom_layers[2] if not token.startswith("__empty_")],
            "components": custom_details,
        },
        "method": {
            "name": "Regression locale + algorithme genetique multicouche",
            "deterministic": True,
            "latency_model": "trained" if models.latency else "heuristic",
            "error_model": "trained" if models.error else "heuristic",
            "latency_training_error_ms": models.latency.training_error if models.latency else None,
            "error_training_error": models.error.training_error if models.error else None,
            "known_candidates": [layout["name"] for layout in KNOWN_LAYOUTS],
            "caveat": "Les gains sont des estimations personnalisees. Une phase d'apprentissage reste necessaire avant d'atteindre la vitesse predite.",
        },
    }

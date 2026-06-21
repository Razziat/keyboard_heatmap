from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class RidgeModel:
    coefficients: tuple[float, ...]
    means: tuple[float, ...]
    scales: tuple[float, ...]
    observations: int
    sample_weight: int
    training_error: float

    def predict(self, features: Iterable[float]) -> float:
        normalized = [
            (float(value) - mean) / scale
            for value, mean, scale in zip(features, self.means, self.scales, strict=True)
        ]
        return self.coefficients[0] + sum(
            coefficient * value
            for coefficient, value in zip(self.coefficients[1:], normalized, strict=True)
        )


def fit_weighted_ridge(
    samples: list[tuple[list[float], float, int]],
    regularization: float = 0.8,
) -> RidgeModel | None:
    if not samples:
        return None
    feature_count = len(samples[0][0])
    if feature_count == 0 or any(len(features) != feature_count for features, _target, _weight in samples):
        return None

    weights = [max(1, min(500, int(weight))) for _features, _target, weight in samples]
    total_weight = sum(weights)
    means = []
    scales = []
    for index in range(feature_count):
        mean = sum(
            features[index] * weight
            for (features, _target, _sample_weight), weight in zip(samples, weights, strict=True)
        ) / total_weight
        variance = sum(
            weight * (features[index] - mean) ** 2
            for (features, _target, _sample_weight), weight in zip(samples, weights, strict=True)
        ) / total_weight
        means.append(mean)
        scales.append(max(1e-6, math.sqrt(variance)))

    dimension = feature_count + 1
    matrix = [[0.0] * dimension for _ in range(dimension)]
    vector = [0.0] * dimension
    for (features, target, _sample_weight), weight in zip(samples, weights, strict=True):
        values = [1.0] + [
            (features[index] - means[index]) / scales[index]
            for index in range(feature_count)
        ]
        for row in range(dimension):
            vector[row] += weight * values[row] * target
            for column in range(dimension):
                matrix[row][column] += weight * values[row] * values[column]

    for index in range(1, dimension):
        matrix[index][index] += regularization * total_weight

    coefficients = _solve_linear_system(matrix, vector)
    if coefficients is None:
        return None

    model = RidgeModel(
        coefficients=tuple(coefficients),
        means=tuple(means),
        scales=tuple(scales),
        observations=len(samples),
        sample_weight=total_weight,
        training_error=0.0,
    )
    absolute_error = sum(
        weight * abs(model.predict(features) - target)
        for (features, target, _sample_weight), weight in zip(samples, weights, strict=True)
    ) / total_weight
    return RidgeModel(
        coefficients=model.coefficients,
        means=model.means,
        scales=model.scales,
        observations=model.observations,
        sample_weight=model.sample_weight,
        training_error=round(absolute_error, 4),
    )


def _solve_linear_system(matrix: list[list[float]], vector: list[float]) -> list[float] | None:
    size = len(vector)
    augmented = [row[:] + [vector[index]] for index, row in enumerate(matrix)]
    for pivot_index in range(size):
        pivot_row = max(range(pivot_index, size), key=lambda row: abs(augmented[row][pivot_index]))
        if abs(augmented[pivot_row][pivot_index]) < 1e-10:
            return None
        augmented[pivot_index], augmented[pivot_row] = augmented[pivot_row], augmented[pivot_index]
        pivot = augmented[pivot_index][pivot_index]
        augmented[pivot_index] = [value / pivot for value in augmented[pivot_index]]
        for row_index in range(size):
            if row_index == pivot_index:
                continue
            factor = augmented[row_index][pivot_index]
            if factor == 0:
                continue
            augmented[row_index] = [
                value - factor * pivot_value
                for value, pivot_value in zip(
                    augmented[row_index],
                    augmented[pivot_index],
                    strict=True,
                )
            ]
    return [augmented[index][-1] for index in range(size)]

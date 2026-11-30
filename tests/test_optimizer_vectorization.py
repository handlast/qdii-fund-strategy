from __future__ import annotations

import numpy as np
import pytest

from scripts import factor_optimize
from scripts import optimize_weights


def _factor_fixture() -> tuple[list[np.ndarray], list[np.ndarray]]:
    rng = np.random.default_rng(20260803)
    X_list = [rng.normal(size=(14, 5)) for _ in range(4)]
    Y_list = [rng.normal(size=14) for _ in range(4)]
    return X_list, Y_list


def _weight_windows() -> list[optimize_weights.PrecomputedWindow]:
    rng = np.random.default_rng(20260803)
    windows: list[optimize_weights.PrecomputedWindow] = []
    for index in range(3):
        matrix = rng.normal(size=(12, len(optimize_weights.SCREEN_FACTORS)))
        returns = rng.normal(size=12)
        windows.append(
            optimize_weights.PrecomputedWindow(
                date=np.datetime64(f"2024-0{index + 1}-28"),
                codes=[f"F{fund:03d}" for fund in range(12)],
                factor_matrix=matrix,
                forward_returns=returns,
            )
        )
    return windows


def test_factor_batch_icir_matches_scalar_definition() -> None:
    X_list, Y_list = _factor_fixture()
    candidates = np.array(
        [
            [0.2, -0.1, 0.3, 0.4, -0.2],
            [-0.4, 0.5, 0.1, -0.2, 0.3],
        ],
        dtype=float,
    )

    batch_icir, batch_ics = factor_optimize._compute_icir_batch(
        X_list,
        Y_list,
        candidates,
    )

    for index, weights in enumerate(candidates):
        scalar_icir, scalar_ics = factor_optimize.compute_icir(X_list, Y_list, weights)
        assert batch_icir[index] == pytest.approx(scalar_icir, abs=1e-12)
        assert batch_ics[index] == pytest.approx(scalar_ics, abs=1e-12)


def test_numerical_gradient_batch_matches_reference_central_difference() -> None:
    X_list, Y_list = _factor_fixture()
    weights = np.array([0.2, -0.1, 0.3, 0.4, -0.2], dtype=float)
    eps = 1e-4
    l2_lambda = 0.017

    expected = np.empty_like(weights)
    for index in range(len(weights)):
        plus = weights.copy()
        minus = weights.copy()
        plus[index] += eps
        minus[index] -= eps
        expected[index] = (
            factor_optimize.compute_objective(X_list, Y_list, plus, l2_lambda)
            - factor_optimize.compute_objective(X_list, Y_list, minus, l2_lambda)
        ) / (2 * eps)

    actual = factor_optimize.numerical_gradient(
        X_list,
        Y_list,
        weights,
        eps=eps,
        l2_lambda=l2_lambda,
        batch_size=2,
    )
    np.testing.assert_allclose(actual, expected, rtol=1e-10, atol=1e-10)


def test_weight_vector_batch_matches_scalar_evaluation() -> None:
    windows = _weight_windows()
    weights = {factor: (index + 1) / 100 for index, factor in enumerate(optimize_weights.SCREEN_FACTORS)}
    scalar_mean, scalar_ics, scalar_n = optimize_weights.evaluate_weights_fast(
        windows,
        weights,
        optimize_weights.SCREEN_FACTORS,
    )
    vectors = np.array(
        [
            [weights[factor] for factor in optimize_weights.SCREEN_FACTORS],
            [weights[factor] * -1 for factor in optimize_weights.SCREEN_FACTORS],
        ]
    )
    batch_means, batch_ics, batch_n = optimize_weights._evaluate_weight_vectors_fast(
        windows,
        vectors,
        optimize_weights.SCREEN_FACTORS,
    )

    assert batch_n == scalar_n
    assert batch_means[0] == pytest.approx(scalar_mean, abs=1e-12)
    assert batch_ics[0] == pytest.approx(scalar_ics, abs=1e-12)


def test_batched_ic_preserves_ties_and_constant_columns() -> None:
    returns = np.array([0.4, -0.2, 0.1, 0.7, -0.5, 0.3])
    scores = np.array(
        [
            [1.0, 2.0, 0.0],
            [1.0, 1.0, 0.0],
            [2.0, 3.0, 0.0],
            [3.0, 3.0, 0.0],
            [3.0, 4.0, 0.0],
            [4.0, 5.0, 0.0],
        ]
    )
    expected = np.array([
        optimize_weights.compute_ic(scores[:, index], returns)
        for index in range(scores.shape[1])
    ])
    actual = optimize_weights._compute_ic_columns(scores, returns)
    np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12)


def test_random_baseline_batching_preserves_seeded_samples() -> None:
    windows = _weight_windows()
    np.random.seed(23)
    actual = optimize_weights.compute_random_baseline_fast(
        windows,
        n_trials=7,
        batch_size=3,
    )

    np.random.seed(23)
    expected_ics = []
    for _ in range(7):
        weights = optimize_weights.generate_random_weights(optimize_weights.SCREEN_FACTORS)
        mean_ic, _, _ = optimize_weights.evaluate_weights_fast(
            windows,
            weights,
            optimize_weights.SCREEN_FACTORS,
        )
        expected_ics.append(mean_ic)
    expected_array = np.array(expected_ics)
    expected = {
        "mean": float(expected_array.mean()),
        "std": float(expected_array.std()),
        "p5": float(np.percentile(expected_array, 5)),
        "p25": float(np.percentile(expected_array, 25)),
        "p50": float(np.percentile(expected_array, 50)),
        "p75": float(np.percentile(expected_array, 75)),
        "p95": float(np.percentile(expected_array, 95)),
    }
    assert actual == pytest.approx(expected, abs=1e-12)


def test_random_search_returns_consistent_weight_sets_for_small_batches() -> None:
    windows = _weight_windows()
    np.random.seed(17)
    results = optimize_weights.run_optimization_fast(windows, iterations=7, batch_size=3)

    assert len(results) == 7
    for result in results:
        mean_ic, ic_values, n_windows = optimize_weights.evaluate_weights_fast(
            windows,
            result.weights,
            optimize_weights.SCREEN_FACTORS,
        )
        assert result.mean_ic == pytest.approx(mean_ic, abs=1e-12)
        assert result.ic_values == pytest.approx(ic_values, abs=1e-12)
        assert result.n_windows == n_windows


def test_momentum_moves_towards_maximizing_gradient() -> None:
    optimizer = factor_optimize.Momentum(lr=0.1, momentum=0.0)
    updated = optimizer.step(np.array([0.0]), np.array([1.0]))
    assert updated[0] == pytest.approx(0.1)


def test_best_factor_optimizer_result_matches_its_best_weights() -> None:
    X_list, Y_list = _factor_fixture()
    feature_names = [f"f{index}" for index in range(5)]
    result = factor_optimize.run_optimization(
        X_list,
        Y_list,
        feature_names,
        optimizer_name="momentum",
        epochs=3,
        lr=0.01,
        seed=7,
    )

    best_icir, _ = factor_optimize.compute_icir(X_list, Y_list, result["best_w"])
    assert result["best_icir"] == pytest.approx(best_icir, abs=1e-6)

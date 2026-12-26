"""CatalystActivity, model "power_order": the initial activity a0.

The class integrates da/dt = -k_d * a^n. Separating the variables,

    a^(1-n) = a0^(1-n) + (n - 1) k_d t                      (n != 1)

so, taking a0^(1-n) out,

    a = a0 * [1 + (n - 1) k_d t * a0^(n-1)]^(-1/(n-1))

The class had "/ a0^(n-1)" in the bracket where the integral has
"* a0^(n-1)". The two agree only for a0 = 1 (the default), so every other
initial activity gave a wrong number.

For n = 2 and a0 = 1 the integral is a = 1 / (1 + k_d t), which is Eq. (7-114)
of Perry's Chemical Engineers' Handbook, 8th ed., p. 7-23 (the integral of
Eq. (7-113), d(alpha)/dt = -k_d alpha^2).
"""

import math

import pytest

from processpi.calculations.reaction_engineering import CatalystActivity


def _activity(**kwargs):
    return CatalystActivity(model="power_order", **kwargs).calculate()["a"]


def _rk4(n, k_d, t, a0, steps=20000):
    """Integrate da/dt = -k_d a^n with the classical Runge-Kutta scheme."""
    f = lambda a: -k_d * a ** n
    h = t / steps
    a = a0
    for _ in range(steps):
        k1 = f(a)
        k2 = f(a + 0.5 * h * k1)
        k3 = f(a + 0.5 * h * k2)
        k4 = f(a + h * k3)
        a += h * (k1 + 2 * k2 + 2 * k3 + k4) / 6.0
    return a


# ---------------------------------------------------------------------------
# Hand calculations, one per order
# ---------------------------------------------------------------------------

def test_second_order_from_a_partly_deactivated_catalyst():
    # n = 2: 1/a = 1/a0 + k_d t = 1/0.5 + 0.1 * 10 = 2 + 1 = 3, a = 1/3.
    # Before the fix the class returned 0.5 / (1 + 1/0.5) = 1/6.
    assert _activity(n=2, k_d=0.1, t=10, a0=0.5) == pytest.approx(1.0 / 3.0, rel=1e-12)


def test_zero_order_is_a_straight_line():
    # n = 0: da/dt = -k_d, a = a0 - k_d t = 0.5 - 0.01 * 10 = 0.4.
    # Before the fix the class returned a0 - k_d t a0^2 = 0.475.
    assert _activity(n=0, k_d=0.01, t=10, a0=0.5) == pytest.approx(0.4, rel=1e-12)


def test_third_order():
    # n = 3: 1/a^2 = 1/a0^2 + 2 k_d t = 1/0.64 + 2 * 0.05 * 20 = 1.5625 + 2
    #        = 3.5625, a = 3.5625^-0.5 = 0.529813.
    assert _activity(n=3, k_d=0.05, t=20, a0=0.8) == pytest.approx(3.5625 ** -0.5, rel=1e-12)
    assert _activity(n=3, k_d=0.05, t=20, a0=0.8) == pytest.approx(0.529813, abs=1e-6)


def test_half_order():
    # n = 0.5: sqrt(a) = sqrt(a0) - k_d t / 2 = 0.8 - 0.02 * 10 / 2 = 0.7,
    # a = 0.49.
    assert _activity(n=0.5, k_d=0.02, t=10, a0=0.64) == pytest.approx(0.49, rel=1e-12)


def test_perry_second_order_integral_for_fresh_catalyst():
    # Perry 8th ed., Eq. (7-114), p. 7-23: alpha = 1 / (1 + k_d t).
    # k_d t = 0.1 * 10 = 1, alpha = 0.5. (a0 = 1: unchanged by the fix.)
    assert _activity(n=2, k_d=0.1, t=10) == pytest.approx(0.5, rel=1e-12)


def test_initial_activity_above_one_as_a_scale():
    # The docstring allows any positive a0 as a scale. n = 2, a0 = 2:
    # 1/a = 1/2 + 0.1 * 10 = 1.5, a = 2/3.
    assert _activity(n=2, k_d=0.1, t=10, a0=2.0) == pytest.approx(2.0 / 3.0, rel=1e-12)


# ---------------------------------------------------------------------------
# The differential equation itself
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "n,k_d,t,a0",
    [
        (2.0, 0.1, 10.0, 0.5),
        (2.0, 0.3, 25.0, 0.9),
        (3.0, 0.05, 20.0, 0.8),
        (1.5, 0.2, 8.0, 0.6),
        (0.5, 0.02, 10.0, 0.64),
        (0.0, 0.01, 10.0, 0.5),
        (2.5, 0.1, 30.0, 2.0),
    ],
)
def test_matches_a_numerical_integration_of_the_rate_law(n, k_d, t, a0):
    assert _activity(n=n, k_d=k_d, t=t, a0=a0) == pytest.approx(_rk4(n, k_d, t, a0), rel=1e-9)


@pytest.mark.parametrize("n", [0.5, 1.5, 2.0, 3.0])
def test_two_periods_in_a_row_equal_one_long_period(n):
    # The rate law has no memory: 6 time units from a0, then 9 more from the
    # activity reached, is the same as 15 time units from a0.
    a0, k_d = 0.9, 0.04
    after_first = _activity(n=n, k_d=k_d, t=6.0, a0=a0)
    in_two_steps = _activity(n=n, k_d=k_d, t=9.0, a0=after_first)
    in_one_step = _activity(n=n, k_d=k_d, t=15.0, a0=a0)
    assert in_two_steps == pytest.approx(in_one_step, rel=1e-12)


def test_order_close_to_one_approaches_the_first_order_result():
    # As n -> 1 the power-law integral tends to a0 exp(-k_d t).
    a0, k_d, t = 0.5, 0.1, 10.0
    first_order = a0 * math.exp(-k_d * t)
    assert _activity(n=1.0 + 1e-7, k_d=k_d, t=t, a0=a0) == pytest.approx(first_order, rel=1e-6)
    assert _activity(n=1.0 - 1e-7, k_d=k_d, t=t, a0=a0) == pytest.approx(first_order, rel=1e-6)


def test_no_time_on_stream_returns_the_initial_activity():
    assert _activity(n=2, k_d=0.1, t=0.0, a0=0.37) == pytest.approx(0.37, rel=1e-12)


def test_deactivation_constant_from_arrhenius_parameters():
    # k_d = A_d exp(-Ea_d / (R T)) = 1e6 * exp(-80000 / (8.314 * 700))
    #     = 1e6 * exp(-13.746177) = 1.071794, then n = 2, a0 = 0.5, t = 2:
    # 1/a = 2 + 1.071794 * 2 = 4.143588, a = 0.241337.
    k_d = 1.0e6 * math.exp(-80000.0 / (8.314 * 700.0))
    assert k_d == pytest.approx(1.071794, rel=1e-6)
    a = _activity(n=2, A_d=1.0e6, Ea_d=80000.0, T=700.0, t=2.0, a0=0.5)
    assert a == pytest.approx(1.0 / (2.0 + 2.0 * k_d), rel=1e-12)
    assert a == pytest.approx(0.241337, abs=1e-6)


# ---------------------------------------------------------------------------
# What must not change
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "n,expected",
    [
        # a0 = 1, k_d t = 1: a = [1 + (n - 1)]^(-1/(n-1)) = n^(-1/(n-1))
        (2.0, 0.5),                 # 2^-1
        (3.0, 3.0 ** -0.5),         # 0.577350
        (0.5, 0.25),                # 0.5^2
    ],
)
def test_fresh_catalyst_results_are_unchanged(n, expected):
    assert _activity(n=n, k_d=0.1, t=10) == pytest.approx(expected, rel=1e-12)


def test_order_one_is_the_exponential():
    # n = 1 takes the exponential branch: 0.5 exp(-1) = 0.183940.
    assert _activity(n=1, k_d=0.1, t=10, a0=0.5) == pytest.approx(0.5 * math.exp(-1.0), rel=1e-12)


def test_first_order_model_is_unchanged():
    a = CatalystActivity(model="first_order", k_d=0.1, t=10, a0=0.5).calculate()["a"]
    assert a == pytest.approx(0.5 * math.exp(-1.0), rel=1e-12)

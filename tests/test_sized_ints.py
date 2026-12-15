"""Sized and unsigned integers: i8 ... i32, u8 ... u64 (`char` and `byte` are
u8), and the rule for mixing them (docs/design/type-system.md, task 3).

Every type keeps its own range: arithmetic stays in the operands' type and
traps on overflow, whatever C's integer promotions would do. The run_trapping
tests build with UBSan, so a check that comes after undefined behaviour in C
fails the test.
"""
import pytest

from apik26 import types

SIGNED = ["i8", "i16", "i32", "i64"]
UNSIGNED = ["u8", "u16", "u32", "u64"]
ALL = SIGNED + UNSIGNED


def codes(compiler, source):
    return [d.code.code for d in compiler.compile(source).diagnostics]


def limits(name):
    t = types.by_name(name)
    return t.min, t.max


# -- declarations, limits, printing ---------------------------------------------

@pytest.mark.parametrize("name", ALL)
def test_limits_print_exactly(run_apik, name):
    low, high = limits(name)
    program = f"{name}: lo = {low}, hi = {high}, z\nprint lo\nprint hi\nprint z\n"
    assert run_apik(program) == f"{low}\n{high}\n0\n"


@pytest.mark.parametrize("name", ALL)
def test_constants_out_of_range_are_errors(compiler, name):
    low, high = limits(name)
    assert codes(compiler, f"{name}: x = {high + 1}\n") == ["E0401"]
    assert codes(compiler, f"{name}: x = {low} - 1\n") == ["E0503"]


def test_variables_have_their_declared_types(compiler):
    source = "".join(f"{n}: v_{n}\n" for n in ALL) + "char: c\nbyte: b\n"
    symbols = compiler.compile(source).semantic_model.root.symbols
    assert [symbols[f"v_{n}"].type.name for n in ALL] == ALL
    assert symbols["c"].type == types.U8 and symbols["b"].type == types.U8


def test_a_literal_takes_the_variables_type(run_apik):
    assert run_apik("u8: c = 250\nc = c + 5\nprint c\ni8: d = -100\nd = d - 28\nprint d\n") == "255\n-128\n"


def test_a_literal_must_fit_the_type_it_meets(compiler):
    assert codes(compiler, "u8: c = 1\nprint c + 300\n") == ["E0401"]
    assert codes(compiler, "u8: c = 1\nprint c + -1\n") == ["E0401"]


# -- checked arithmetic ---------------------------------------------------------

def _overflowing(name):
    """Programs that overflow `name`, each with the column of the failing operator."""
    low, high = limits(name)
    cases = [
        (f"{name}: a = {high}, b = 1\nprint a + b\n", 9),
        (f"{name}: a = {low}, b = 1\nprint a - b\n", 9),
        (f"{name}: a = {high}, b = 2\nprint a * b\n", 9),
        (f"{name}: a = 2, b = {high.bit_length()}\nprint a ** b\n", 9),
    ]
    if name in SIGNED:
        cases += [
            (f"{name}: a = {low}, b = -1\nprint a // b\n", 9),
            (f"{name}: a = {low}\nprint -a\n", 7),
            (f"{name}: a = {low}, b = 2\nprint a * b\n", 9),
        ]
    return cases


@pytest.mark.parametrize("program, column", [case for n in ALL for case in _overflowing(n)])
def test_overflow_traps(run_trapping, program, column):
    assert run_trapping(program) == f"t.apik:2:{column}: runtime error: integer overflow\n"


@pytest.mark.parametrize("name", ALL)
@pytest.mark.parametrize("op", ["//", "%"])
def test_division_by_zero_traps(run_trapping, name, op):
    program = f"{name}: a = 7, b = 0\nprint a {op} b\n"
    assert run_trapping(program) == "t.apik:2:9: runtime error: division by zero\n"


def test_c_promotions_do_not_leak(run_trapping, run_apik):
    # In C, u16 * u16 is computed in int and 65535 * 65535 overflows it.
    assert run_trapping("u16: a = 65535\nprint a * a\n") == "t.apik:2:9: runtime error: integer overflow\n"
    # u8 - u8 below zero is an int in C, not a wrap to 255.
    assert run_trapping("u8: a = 0, b = 1\nprint a - b\n") == "t.apik:2:9: runtime error: integer overflow\n"
    assert run_apik("u16: a = 255\nprint a * a\nu32: b = 65535\nprint b * b\n") == "65025\n4294836225\n"


@pytest.mark.parametrize("name", SIGNED)
def test_signed_division_rounds_down(run_apik, name):
    assert run_apik(f"{name}: a = -7, b = 2\nprint a // b\nprint a % b\nprint -a\n") == "-4\n1\n7\n"


@pytest.mark.parametrize("name", UNSIGNED)
def test_unsigned_division_and_power(run_apik, name):
    assert run_apik(f"{name}: a = 7, b = 2\nprint a // b\nprint a % b\nprint b ** 7\n") == "3\n1\n128\n"


def test_u64_above_i64(run_apik):
    program = "u64: a = 18446744073709551615, b = 9223372036854775808\nprint a - b\nprint b - 1 + b\nprint a // 3\n"
    assert run_apik(program) == "9223372036854775807\n18446744073709551615\n6148914691236517205\n"


def test_negating_an_unsigned_variable_is_an_error(compiler):
    assert codes(compiler, "u32: n = 5\nprint -n\n") == ["E0513"]
    assert codes(compiler, "u8: n = 5\nprint -(n + 1)\n") == ["E0513"]
    assert codes(compiler, "u8: n = -0\ni8: m = -5\n") == []


def test_a_signed_power_with_a_negative_exponent_traps(run_trapping):
    assert run_trapping("i8: a = 2, b = -1\nprint a ** b\n") == "t.apik:2:9: runtime error: negative exponent\n"


# -- mixing ---------------------------------------------------------------------

@pytest.mark.parametrize("a, b, expected", [
    ("i8", "u8", "i16"), ("u8", "u16", "u16"), ("i32", "u32", "i64"),
    ("i16", "i32", "i32"), ("u32", "i64", "i64"), ("u8", "i64", "i64"),
    ("i32", "f32", "f64"), ("u16", "f32", "f32"), ("u32", "f64", "f64"),
])
def test_mixed_operands_work_in_the_smallest_type_holding_both(compiler, a, b, expected):
    model = compiler.compile(f"{a}: x\n{b}: y\nz = x + y\n").semantic_model
    assert model.root.symbols["z"].type.name == expected


@pytest.mark.parametrize("a, b", [("i64", "u64"), ("i8", "u64"), ("u64", "f64"), ("i64", "f64"), ("u64", "f32")])
def test_no_common_type(compiler, a, b):
    assert codes(compiler, f"{a}: x\n{b}: y\nz = x + y\n") == ["E0502"]
    assert codes(compiler, f"{a}: x\n{b}: y\nprint x < y\n") == ["E0502"]


def test_mixed_arithmetic_does_not_overflow_the_narrow_operand(run_apik):
    # i8 + u8 works in i16: 127 + 255 = 382.
    assert run_apik("i8: a = 127\nu8: b = 255\nprint a + b\nprint a - b\n") == "382\n-128\n"
    assert run_apik("i32: a = -1\nu32: b = 4294967295\nprint a < b\nprint a + b\n") == "true\n4294967294\n"


def test_comparisons_of_mixed_signedness_are_exact(run_apik):
    program = "i8: a = -1\nu8: b = 255\nprint a < b\nprint a == b\nprint b > a > -2\n"
    assert run_apik(program) == "true\nfalse\ntrue\n"


def test_assignment_converts_only_losslessly(compiler):
    assert codes(compiler, "u8: a\nu16: b = a\ni16: c = a\ni64: d = b\nf32: f = b\n") == []
    assert codes(compiler, "u16: a\nu8: b = a\n") == ["E0501"]
    assert codes(compiler, "i8: a\nu8: b = a\n") == ["E0501"]
    assert codes(compiler, "u64: a\ni64: b = a\n") == ["E0501"]
    assert codes(compiler, "i32: a\nf32: b = a\n") == ["E0501"]
    assert codes(compiler, "n = 5\ni32: m = n\n") == ["E0501"]


def test_truth_tests_on_any_integer(run_apik):
    program = "u8: a = 0\ni16: b = -3\nif a { print 1 } else { print 2 }\nprint b and not a\nprint bool(b)\n"
    assert run_apik(program) == "2\ntrue\ntrue\n"


def test_slash_on_any_integer_variable_is_an_error(compiler):
    assert codes(compiler, "u8: a = 7\nprint a / 2\n") == ["E0511"]


# -- casts ----------------------------------------------------------------------

@pytest.mark.parametrize("program, expected", [
    ("i64: n = 200\nprint u8(n)\n", "200\n"),
    ("i64: n = -128\nprint i8(n)\n", "-128\n"),
    ("u64: n = 18446744073709551615\nprint u64(i8(-1) + 1) + n\n", "18446744073709551615\n"),
    ("i8: n = -1\nprint i64(n)\nprint u16(u8(255))\n", "-1\n255\n"),
    ("u64: n = 9223372036854775807\nprint i64(n)\n", "9223372036854775807\n"),
    ("u8: n = 255\nprint f32(n)\nprint f64(u64(18446744073709551615))\n", "255.00\n18446744073709551616.00\n"),
    ("x = 255.9\nprint u8(x)\nprint i8(-128.9)\n", "255\n-128\n"),
    ("x = 18446744073709549568.0\nprint u64(x)\n", "18446744073709549568\n"),
    ("print char(65)\nprint byte(66)\n", "65\n66\n"),
])
def test_casts(run_apik, program, expected):
    assert run_apik(program) == expected


@pytest.mark.parametrize("program, column, target", [
    ("i64: n = 256\nprint u8(n)\n", 7, "u8"),
    ("i64: n = -1\nprint u64(n)\n", 7, "u64"),
    ("u64: n = 9223372036854775808\nprint i64(n)\n", 7, "i64"),
    ("i16: n = -129\nprint i8(n)\n", 7, "i8"),
    ("u32: n = 2147483648\nprint i32(n)\n", 7, "i32"),
    ("x = -1.0\nprint u8(x)\n", 7, "u8"),
    ("x = 256.0\nprint u8(x)\n", 7, "u8"),
    ("x = 18446744073709551616.0\nprint u64(x)\n", 7, "u64"),
    ("x = 0.0\nprint i8(x / x)\n", 7, "i8"),
])
def test_casts_out_of_range_trap(run_trapping, program, column, target):
    assert run_trapping(program) == f"t.apik:2:{column}: runtime error: value out of range for {target}\n"


def test_cast_of_a_constant_is_checked_at_compile_time(compiler):
    assert codes(compiler, "print u8(256)\n") == ["E0401"]
    assert codes(compiler, "print u64(-1)\n") == ["E0401"]
    assert codes(compiler, "print u8(255 + 1)\n") == ["E0503"]
    assert codes(compiler, "print i8(127)\n") == []


# -- input ----------------------------------------------------------------------

@pytest.mark.parametrize("name, stdin, expected", [
    ("u8", "255", "255"), ("u8", "256", "0"), ("u8", "-1", "0"), ("u8", "-0", "0"),
    ("u8", "abc", "0"), ("u8", "1.5", "0"), ("i8", "-128", "-128"), ("i8", "128", "0"),
    ("u64", "18446744073709551615", "18446744073709551615"), ("u64", "18446744073709551616", "0"),
    ("u64", "-1", "0"), ("u32", "  +7", "7"), ("i32", "-2147483649", "0"),
])
def test_input(run_apik, name, stdin, expected):
    assert run_apik(f"{name}: x = 9\ninput x\nprint x\n", stdin + "\n") == expected + "\n"


# -- randomized -----------------------------------------------------------------

@pytest.mark.parametrize("name", ALL)
def test_random_expressions_match_python(build_apik, name):
    """Random `+ - * // % **` on values near zero and near the limits,
    built with -Werror and UBSan; a case that leaves the type or divides by
    zero must stop the program at its last line."""
    import random

    from conftest import random_count, random_seed, require_ubsan

    rng = random.Random(random_seed(20261214) + ALL.index(name))
    low, high = limits(name)
    values = sorted(v for v in {low, low + 1, low // 2, -7, -2, -1, 0, 1, 2, 3, 7, high // 3, high - 1, high}
                    if low <= v <= high)
    ops = ["+", "-", "*", "//", "%", "**"]

    def checked(op, x, y):
        if op in ("//", "%") and y == 0 or op == "**" and (y < 0 or y > 64):
            raise ArithmeticError
        z = {"+": x + y, "-": x - y, "*": x * y, "//": x // y if y else 0, "%": x % y if y else 0,
             "**": x ** y if 0 <= y <= 64 else 0}[op]
        if not low <= z <= high:
            raise ArithmeticError
        return z

    lines, expected = [f"{name}: a, b, c"], []
    while len(expected) < random_count(200):
        a, b, c = (rng.choice(values) for _ in range(3))
        op1, op2 = rng.choice(ops), rng.choice(ops)
        try:
            value = checked(op2, checked(op1, a, b), c)
        except ArithmeticError:
            continue
        lines.append(f"a, b, c = {a}, {b}, {c}")
        lines.append(f"print (a {op1} b) {op2} c")
        expected.append(str(value))
    proc = build_apik("\n".join(lines) + "\n", [*require_ubsan(), "-Werror"])("")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.split() == expected


def test_a_syntax_error_after_an_operator_still_says_expected_an_expression(compiler):
    # The new type names can start an expression (a cast); they are grouped,
    # not listed one by one.
    result = compiler.compile("u8: m = 1\nw = m +% 1\n")
    assert result.diagnostics[0].message == "unexpected '%'; expected an expression"

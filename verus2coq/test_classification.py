#!/usr/bin/env python3


import sys
sys.path.append('.')

from classify_and_extract_verus import VerusRecursionAnalyzer, RecursionType


test_cases = [
    {
        "name": "No Recursion",
        "code": """
verus! {
fn simple_add(a: u32, b: u32) -> u32 {
    a + b
}
}
""",
        "expected": RecursionType.NO_RECURSION
    },
    {
        "name": "Structural Recursion - Simple",
        "code": """
verus! {
fn factorial(n: u64) -> u64
    decreases n
{
    if n <= 1 { 1 } else { n * factorial(n - 1) }
}
}
""",
        "expected": RecursionType.STRUCTURAL
    },
    {
        "name": "Structural Recursion - Loop",
        "code": """
verus! {
fn func(n: usize) -> i32
    requires 1 <= n <= 100000
{
    let mut i = 0;
    while i < n
        invariant 0 <= i <= n
        decreases n - i
    {
        i += 1;
    }
    return i as i32;
}
}
""",
        "expected": RecursionType.STRUCTURAL
    },
    {
        "name": "Well-Founded Recursion - Lexicographic",
        "code": """
verus! {
fn ackermann(m: nat, n: nat) -> nat
    decreases (m, n)
{
    if m == 0 { n + 1 }
    else if n == 0 { ackermann(m - 1, 1) }
    else { ackermann(m - 1, ackermann(m, n - 1)) }
}
}
""",
        "expected": RecursionType.WELL_FOUNDED
    },
    {
        "name": "Well-Founded Recursion - Custom Measure",
        "code": """
verus! {
fn tree_size(tree: Tree) -> nat
    decreases size(tree)
{
    match tree {
        Leaf => 0,
        Node(l, r) => 1 + tree_size(l) + tree_size(r)
    }
}
}
""",
        "expected": RecursionType.WELL_FOUNDED
    },
    {
        "name": "Mutual Recursion",
        "code": """
verus! {
fn is_even(n: nat) -> bool
    decreases n
{
    if n == 0 { true } else { is_odd(n - 1) }
}

fn is_odd(n: nat) -> bool
    decreases n
{
    if n == 0 { false } else { is_even(n - 1) }
}
}
""",
        "expected": RecursionType.MUTUAL
    }
]

def run_tests():

    analyzer = VerusRecursionAnalyzer()

    print("=" * 70)
    print("VERUS RECURSION CLASSIFICATION TESTS")
    print("=" * 70)

    passed = 0
    failed = 0

    for i, test in enumerate(test_cases, 1):
        print(f"\nTest {i}: {test['name']}")
        print("-" * 70)

        try:
            result = analyzer.classify_recursion(test['code'])
            expected = test['expected']

            if result == expected:
                print(f"✓ PASSED - Classified as: {result.value}")
                passed += 1
            else:
                print(f"✗ FAILED - Expected: {expected.value}, Got: {result.value}")
                failed += 1

        except Exception as e:
            print(f"✗ ERROR - {e}")
            failed += 1

    print("\n" + "=" * 70)
    print(f"RESULTS: {passed} passed, {failed} failed out of {len(test_cases)} tests")
    print("=" * 70)

    return failed == 0

if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)

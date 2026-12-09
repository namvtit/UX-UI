"""Standalone Capture Diagnostic Utility.

Run this tool to verify screen capture works on the current system
before integrating with the AI pipeline.

Usage:
    python -m black_assistant.capture.diagnostic
    python -m black_assistant.capture.diagnostic --backend mss
    python -m black_assistant.capture.diagnostic --monitor 1
    python -m black_assistant.capture.diagnostic --save-test-capture
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time

# Add src to path for standalone execution
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from black_assistant.capture.interface import CaptureBackendType, CaptureEngine
from black_assistant.capture.manager import CaptureManager


def setup_logging(verbose: bool = False) -> None:
    """Configure logging for diagnostic output."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def print_header(text: str) -> None:
    """Print a formatted section header."""
    print(f"\n{'=' * 60}")
    print(f"  {text}")
    print(f"{'=' * 60}")


def print_result(label: str, value: str, status: str = "") -> None:
    """Print a formatted result line."""
    status_icon = {
        "pass": "[PASS]",
        "fail": "[FAIL]",
        "warn": "[WARN]",
        "info": "[INFO]",
    }.get(status, "      ")
    print(f"  {status_icon} {label}: {value}")


def run_diagnostic(args: argparse.Namespace) -> int:
    """Run the capture diagnostic.

    Returns:
        Exit code (0 for success, 1 for failure).
    """
    setup_logging(args.verbose)

    print_header("Black Assistant - Capture Diagnostic")
    print(f"  Time: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Python: {sys.version}")
    print(f"  Platform: {sys.platform}")

    if sys.platform == "win32":
        ver = sys.getwindowsversion()
        print(f"  Windows Build: {ver.build}")

    # Select backend
    backend_type = CaptureBackendType.AUTO
    if args.backend:
        try:
            backend_type = CaptureBackendType(args.backend.lower())
        except ValueError:
            print(f"\n  ✗ Unknown backend: {args.backend}")
            print(f"    Available: {[b.value for b in CaptureBackendType]}")
            return 1

    print(f"  Backend preference: {backend_type.value}")

    # Initialize capture manager
    print_header("Initializing Capture System")
    manager = CaptureManager(preferred_backend=backend_type)

    if not manager.initialize():
        print_result("Initialization", "FAILED", "fail")
        print("  No capture backends are available.")
        print("  Please install required dependencies:")
        print("    pip install mss Pillow")
        return 1

    print_result("Initialization", "OK", "pass")
    print_result("Active backend", manager.engine.active_backend_name, "info")
    print_result(
        "Available backends",
        ", ".join(manager.engine.available_backends) or "none",
        "info",
    )

    # Monitor detection
    print_header("Monitor Detection")
    monitors = manager.get_monitors()

    if not monitors:
        print_result("Monitors", "None detected", "fail")
        return 1

    print_result("Monitor count", str(len(monitors)), "pass")
    for mon in monitors:
        primary = " (PRIMARY)" if mon.is_primary else ""
        print(
            f"    [{mon.index}] {mon.name}: {mon.resolution} "
            f"at ({mon.x},{mon.y}) scale={mon.scale_factor:.1f}{primary}"
        )

    # Capture tests
    print_header("Capture Tests")

    target_monitors = [args.monitor] if args.monitor is not None else range(len(monitors))

    all_passed = True
    for mon_idx in target_monitors:
        if mon_idx >= len(monitors):
            print_result(
                f"Monitor {mon_idx}",
                f"Not found (have {len(monitors)})",
                "fail",
            )
            all_passed = False
            continue

        print(f"\n  --- Monitor {mon_idx} ---")

        # Test capture
        result = manager.capture_monitor(mon_idx)

        if result.success:
            print_result("Capture", "OK", "pass")
            print_result("Size", f"{result.width}x{result.height}", "info")
            print_result("Backend", result.backend_used, "info")
            print_result(
                "Duration", f"{result.capture_duration_ms:.1f}ms", "info"
            )

            # Validate
            result.validate()
            if result.success:
                print_result("Validation", "Passed", "pass")
            else:
                print_result(
                    "Validation",
                    f"Failed: {result.error_code.value}",
                    "warn",
                )

            # Save test capture if requested
            if args.save_test_capture and result.image is not None:
                save_path = os.path.join(
                    os.getcwd(),
                    f"capture_test_monitor{mon_idx}.png",
                )
                result.image.save(save_path)
                print_result("Saved", save_path, "info")
        else:
            print_result("Capture", "FAILED", "fail")
            print_result("Error", result.error_code.value, "fail")
            print_result("Message", result.error_message, "info")
            all_passed = False

    # Performance benchmark
    if args.benchmark and monitors:
        print_header("Performance Benchmark")
        mon_idx = args.monitor if args.monitor is not None else 0
        iterations = args.benchmark_iterations

        print(f"  Capturing monitor {mon_idx} x{iterations}...")

        times: list[float] = []
        errors = 0

        for i in range(iterations):
            result = manager.capture_monitor(mon_idx)
            if result.success:
                times.append(result.capture_duration_ms)
            else:
                errors += 1

        if times:
            avg = sum(times) / len(times)
            min_t = min(times)
            max_t = max(times)
            print_result("Iterations", f"{iterations}", "info")
            print_result("Successes", f"{len(times)}", "pass")
            print_result("Errors", f"{errors}", "fail" if errors else "pass")
            print_result("Avg latency", f"{avg:.1f}ms", "info")
            print_result("Min latency", f"{min_t:.1f}ms", "info")
            print_result("Max latency", f"{max_t:.1f}ms", "info")
        else:
            print_result("Benchmark", "All captures failed", "fail")

    # Full diagnostics
    if args.full_diagnostics:
        print_header("Full Diagnostic Report")
        report = manager.run_diagnostics()
        print(json.dumps(report, indent=2, default=str))

    # Statistics
    print_header("Statistics")
    stats = manager.get_statistics()
    print_result("Total captures", str(stats["total_captures"]), "info")
    print_result("Errors", str(stats["error_count"]), "info")
    print_result(
        "Error rate", f"{stats['error_rate']:.1%}", "info"
    )
    print_result(
        "Avg capture time", f"{stats['average_capture_ms']:.1f}ms", "info"
    )

    # Cleanup
    manager.shutdown()

    # Summary
    print_header("Summary")
    if all_passed:
        print("  [PASS] All capture tests PASSED")
        print("  The capture engine is working correctly on this system.")
        return 0
    else:
        print("  [FAIL] Some capture tests FAILED")
        print("  Review the errors above for details.")
        return 1


def main() -> None:
    """Entry point for the diagnostic utility."""
    parser = argparse.ArgumentParser(
        description="Black Assistant - Capture Diagnostic Utility",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--backend",
        choices=["auto", "wgc", "mss", "gdi"],
        default="auto",
        help="Preferred capture backend (default: auto)",
    )
    parser.add_argument(
        "--monitor",
        type=int,
        default=None,
        help="Specific monitor index to test (default: all)",
    )
    parser.add_argument(
        "--save-test-capture",
        action="store_true",
        help="Save captured frames as PNG files",
    )
    parser.add_argument(
        "--benchmark",
        action="store_true",
        help="Run capture performance benchmark",
    )
    parser.add_argument(
        "--benchmark-iterations",
        type=int,
        default=10,
        help="Number of benchmark iterations (default: 10)",
    )
    parser.add_argument(
        "--full-diagnostics",
        action="store_true",
        help="Print full diagnostic JSON report",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose debug logging",
    )

    args = parser.parse_args()
    sys.exit(run_diagnostic(args))


if __name__ == "__main__":
    main()

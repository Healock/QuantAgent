from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN_MARKERS = (
    "quant" + "claw",
    "q" + "c-",
    "q" + "c_",
    "q" + "c:",
)


def source_paths() -> list[Path]:
    output = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
    )
    return [ROOT / item.decode("utf-8") for item in output.split(b"\0") if item]


def test_active_repository_contains_no_legacy_brand_markers():
    violations: list[str] = []

    for path in source_paths():
        if not path.exists():
            continue

        relative = path.relative_to(ROOT).as_posix()
        normalized_path = relative.lower()
        for marker in FORBIDDEN_MARKERS:
            if marker in normalized_path:
                violations.append(f"path:{relative}")
                break

        if not path.is_file():
            continue

        try:
            text = path.read_text(encoding="utf-8").lower()
        except UnicodeDecodeError:
            continue

        for marker in FORBIDDEN_MARKERS:
            if marker in text:
                violations.append(f"content:{relative}:{marker}")
                break

    assert not violations, "\n".join(sorted(set(violations)))

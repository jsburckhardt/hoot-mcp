Status: done

# Verify — #5

`just verify` green on the exact branch head from the main clone devcontainer: format, ruff, mypy --strict, pytest (104 tests incl. 5000-case randomized property test with independent oracle), uv lock --check, build.

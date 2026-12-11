# ACROSS Lambdas

This is the source code for ACROSS Lambdas

## Local development

Python code lives in a single [uv](https://docs.astral.sh/uv/) workspace at the
repository root. Lambda functions are under `lambda/functions/<name>` and shared
code is under `lambda/common/<name>`. Both are imported as the `across_lambdas`
namespace (for example `across_lambdas.ingest.kafka`).

Requirements: Python 3.13 and `uv`. Install `uv` with `make install_uv` if needed.

### Setup

```sh
make init          # creates .venv, syncs dependencies, installs pre-commit hooks
```

Dependencies are installed with `uv sync`, so the workspace packages are
installed in editable mode and no `PYTHONPATH` setup is needed.

### Tests

```sh
make test          # runs pytest over lambda/**/tests with coverage for across_lambdas
```

To run a single test file, or tests matching a name:

```sh
uv run pytest lambda/functions/ingest/kafka/tests/handler_test.py
uv run pytest lambda/functions/ingest/kafka/tests -k "<expression>"
```

### Type checks

```sh
make types         # runs mypy over the lambda packages and tests
```

### Lint

```sh
make lint          # runs pre-commit on all files (ruff and other hooks)
```

### Build a Lambda package

```sh
make build_deploy FUNCTION=ingest-kafka   # writes dist/lambda/ingest-kafka.zip
```

### Adding a new function or shared module

Add a directory with its own `pyproject.toml`, a `src/across_lambdas/...`
package, and a `tests/` directory beside it. The root `pyproject.toml` workspace globs (`lambda/common/*/*` and
`lambda/functions/*/*`) pick it up automatically. Then run `uv lock` and
`make install`.

## Notice

NASA Docket No. GSC-19,469-1, and identified as "Astrophysics Cross-Observatory
Science Support (ACROSS) System

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at
<http://www.apache.org/licenses/LICENSE-2.0>

Unless required by applicable law or agreed to in writing, software distributed
under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR
CONDITIONS OF ANY KIND, either express or implied. See the License for the
specific language governing permissions and limitations under the License.“

Copyright © 2025 United States Government as represented by the Administrator
of the National Aeronautics and Space Administration and The Penn State
Research Foundation.  All rights reserved. This software is licensed under the
Apache 2.0 License.

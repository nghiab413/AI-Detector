"""AST architecture contract tests enforcing 4-layer rules & AI-only scope (v2 Phase 1)."""

import ast
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2] / "app"

_SQL_QUERY_NAMES = frozenset({"select", "insert", "update", "delete"})
_ROUTES_FORBIDDEN_ROOTS = frozenset(
    {
        "sqlalchemy",
        "aioboto3",
        "boto3",
        "httpx",
        "app.repositories",
        "app.services",
        "app.forensics",
        "app.similarity",
        "app.workers",
    }
)
_SERVICES_FORBIDDEN_ROOTS = frozenset({"fastapi", "app.routes", "app.controllers"})
_CONTROLLERS_FORBIDDEN_ROOTS = frozenset(
    {"app.routes", "app.repositories", "app.forensics", "app.similarity", "app.workers", "httpx"}
)
_REPOSITORIES_FORBIDDEN_ROOTS = frozenset(
    {"fastapi", "app.routes", "app.controllers", "app.services"}
)


def _iter_py_files(subdir: str) -> list[Path]:
    target = APP_ROOT / subdir
    if not target.is_dir():
        return []
    return sorted(p for p in target.rglob("*.py") if "__pycache__" not in p.parts)


def collect_imported_modules(source: str) -> set[str]:
    """Parse Python source with AST and return all imported module & symbol paths."""
    tree = ast.parse(source)
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
            for alias in node.names:
                imports.add(f"{node.module}.{alias.name}")
    return imports


def find_forbidden_imports(source: str, forbidden_roots: frozenset[str]) -> list[str]:
    """Return sorted forbidden import paths found in `source`."""
    imported = collect_imported_modules(source)
    violations: list[str] = []
    for mod in sorted(imported):
        for root in forbidden_roots:
            if mod == root or mod.startswith(f"{root}."):
                violations.append(mod)
                break
    return violations


def find_direct_sql_imports(source: str) -> list[str]:
    """Detect imports of `sqlalchemy.select/insert/update/delete` inside `source`."""
    tree = ast.parse(source)
    hits: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith("sqlalchemy")
        ):
            for alias in node.names:
                if alias.name in _SQL_QUERY_NAMES:
                    hits.append(f"{node.module}.{alias.name}")
    return hits


def find_repository_commits(source: str) -> list[int]:
    """Return line numbers where `.commit()` is invoked inside a repository module."""
    tree = ast.parse(source)
    lines: list[int] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "commit"
        ):
            lines.append(node.lineno)
    return lines


def find_route_controller_call_violations(source: str) -> list[str]:
    """Verify every FastAPI route handler invokes exactly one `controller.<method>(...)` call."""
    tree = ast.parse(source)
    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
            continue
        is_route = any(
            isinstance(dec, ast.Call)
            and isinstance(dec.func, ast.Attribute)
            and dec.func.attr in {"get", "post", "put", "patch", "delete"}
            for dec in node.decorator_list
        )
        if not is_route:
            continue
        ctrl_calls = [
            call
            for call in ast.walk(node)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == "controller"
        ]
        if len(ctrl_calls) != 1:
            violations.append(
                f"{node.name}: expected exactly 1 controller call, found {len(ctrl_calls)}"
            )
    return violations


def test_routes_have_no_forbidden_imports_and_call_one_controller() -> None:
    """Layer 1 (`app/routes/`) must stay thin and call exactly one controller method per route."""
    files = _iter_py_files("routes")
    assert files, "Expected route modules under app/routes/"
    for path in files:
        src = path.read_text(encoding="utf-8")
        assert not find_forbidden_imports(src, _ROUTES_FORBIDDEN_ROOTS), (
            f"Forbidden import in {path.relative_to(APP_ROOT)}"
        )
        assert not find_route_controller_call_violations(src), (
            f"Route controller-call violation in {path.relative_to(APP_ROOT)}"
        )


def test_controllers_have_no_forbidden_imports_or_sql() -> None:
    """Layer 2 (`app/controllers/`) must not write SQL or import repositories/forensics/workers."""
    files = _iter_py_files("controllers")
    assert files, "Expected controller modules under app/controllers/"
    for path in files:
        src = path.read_text(encoding="utf-8")
        assert not find_forbidden_imports(src, _CONTROLLERS_FORBIDDEN_ROOTS), (
            f"Forbidden import in {path.relative_to(APP_ROOT)}"
        )
        assert not find_direct_sql_imports(src), (
            f"Direct SQL query import in controller {path.relative_to(APP_ROOT)}"
        )


def test_services_are_http_agnostic_and_have_no_direct_sql() -> None:
    """Layer 3 (`app/services/`) must never import FastAPI or SQL query builders."""
    files = _iter_py_files("services")
    assert files, "Expected service modules under app/services/"
    for path in files:
        src = path.read_text(encoding="utf-8")
        assert not find_forbidden_imports(src, _SERVICES_FORBIDDEN_ROOTS), (
            f"Forbidden import in service {path.relative_to(APP_ROOT)}"
        )
        assert not find_direct_sql_imports(src), (
            f"Direct SQL query import in service {path.relative_to(APP_ROOT)}"
        )


def test_repositories_never_commit_or_import_upper_layers() -> None:
    """Layer 4 (`app/repositories/`) must not commit transactions or import services/routes."""
    files = _iter_py_files("repositories")
    assert files, "Expected repository modules under app/repositories/"
    for path in files:
        src = path.read_text(encoding="utf-8")
        assert not find_forbidden_imports(src, _REPOSITORIES_FORBIDDEN_ROOTS), (
            f"Forbidden import in repository {path.relative_to(APP_ROOT)}"
        )
        assert not find_repository_commits(src), (
            f"Repository {path.relative_to(APP_ROOT)} must not call session.commit()"
        )


def test_only_repositories_import_sqlalchemy_query_builders() -> None:
    """Only `app/repositories/` may import `sqlalchemy.select/insert/update/delete`."""
    for path in sorted(APP_ROOT.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(APP_ROOT)
        if rel.parts[0] == "repositories":
            continue
        src = path.read_text(encoding="utf-8")
        hits = find_direct_sql_imports(src)
        assert not hits, f"Direct SQL query builders {hits} found outside repositories in {rel}"


def test_no_manipulation_forensics_modules_remain() -> None:
    """v2 Phase 1 contract: removed manipulation forensics files must not exist."""
    forensics_dir = APP_ROOT / "forensics"
    for banned in ("copy_move.py", "double_jpeg.py", "noise.py"):
        assert not (forensics_dir / banned).exists(), f"Banned v1 module still exists: {banned}"


def test_architecture_guard_catches_intentional_violations() -> None:
    """Negative contract test: intentional layer violations MUST be detected by AST guards."""
    bad_route = "from sqlalchemy import select\nimport httpx\n"
    assert find_forbidden_imports(bad_route, _ROUTES_FORBIDDEN_ROOTS) == [
        "httpx",
        "sqlalchemy",
        "sqlalchemy.select",
    ]
    bad_service = "from fastapi import HTTPException\nfrom sqlalchemy import select\n"
    assert find_forbidden_imports(bad_service, _SERVICES_FORBIDDEN_ROOTS)
    assert find_direct_sql_imports(bad_service) == ["sqlalchemy.select"]
    bad_repo = "async def save(session):\n    await session.commit()\n"
    assert find_repository_commits(bad_repo) == [2]


def _iter_api_routes(fastapi_app: object) -> list[object]:
    """Flatten all FastAPI APIRoutes including FastAPI 0.135+ `_IncludedRouter` wrappers."""
    from fastapi.routing import APIRoute

    resolved: list[object] = []
    for route in getattr(fastapi_app, "routes", []):
        if hasattr(route, "effective_route_contexts"):
            for ctx in route.effective_route_contexts():
                if isinstance(getattr(ctx, "original_route", None), APIRoute):
                    resolved.append(ctx)
        elif isinstance(route, APIRoute):
            resolved.append(route)
    return resolved


def find_unprotected_routes(fastapi_app: object) -> list[str]:
    """Return any FastAPI APIRoute missing both `require(Permission.X)` and `@public_endpoint`."""
    from app.core.policy import is_public_endpoint

    missing: list[str] = []
    for route in _iter_api_routes(fastapi_app):
        endpoint = getattr(route, "endpoint", None)
        if is_public_endpoint(endpoint):
            continue
        dependant = getattr(route, "dependant", None)
        deps = getattr(dependant, "dependencies", []) if dependant is not None else []
        has_perm = any(getattr(dep.call, "_required_permission", None) is not None for dep in deps)
        if not has_perm:
            methods = ",".join(sorted(getattr(route, "methods", set()) or set()))
            path = str(getattr(route, "path", ""))
            missing.append(f"{methods} {path}")
    return missing


def test_every_api_route_declares_permission_or_public_endpoint() -> None:
    """RBAC Deny-by-Default scanner: 100% of API endpoints must declare permission or public."""
    from fastapi import APIRouter, FastAPI

    from app.main import app as prod_app

    scanned = _iter_api_routes(prod_app)
    assert len(scanned) >= 20, f"Expected >= 20 API routes scanned, got {len(scanned)}"

    unprotected = find_unprotected_routes(prod_app)
    assert not unprotected, (
        f"Routes missing require(Permission.X) or @public_endpoint: {unprotected}"
    )

    # Negative check: an unannotated route MUST be caught by the scanner
    dummy = FastAPI()
    rogue = APIRouter()

    @rogue.get("/rogue-unprotected")
    async def _rogue() -> dict[str, bool]:
        return {"ok": True}

    dummy.include_router(rogue)
    assert find_unprotected_routes(dummy) == ["GET /rogue-unprotected"]

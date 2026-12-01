"""
Synapse CLI & AST Endpoint Discovery Scanner.
Scans FastAPI service source files to detect HTTP routes, docstrings, and parameters,
and supports live `synapse build --discover` workflow demonstration.
"""
import ast
from pathlib import Path
from typing import Dict, List


HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def scan_fastapi_file(file_path: Path, service_name: str) -> List[Dict]:
    """Parse a FastAPI Python module via AST and extract all HTTP route definitions."""
    source = file_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(file_path))
    endpoints: List[Dict] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                    method = dec.func.attr.lower()
                    if method in HTTP_METHODS and dec.args:
                        route_arg = dec.args[0]
                        if isinstance(route_arg, ast.Constant) and isinstance(route_arg.value, str):
                            doc = ast.get_docstring(node) or f"{method.upper()} {route_arg.value}"
                            params = [
                                arg.arg
                                for arg in node.args.args
                                if arg.arg not in {"self", "payload"}
                            ]
                            endpoints.append(
                                {
                                    "service": service_name,
                                    "method": method.upper(),
                                    "path": route_arg.value,
                                    "handler": node.name,
                                    "docstring": doc.strip().splitlines()[0],
                                    "params": params,
                                    "line": node.lineno,
                                }
                            )
    return endpoints


def discover_all_services(project_root: Path) -> Dict:
    """Scan both legacy FastAPI services and return the discovered route manifest."""
    orders_file = project_root / "services" / "orders_erp" / "main.py"
    support_file = project_root / "services" / "support_desk" / "main.py"

    orders_routes = scan_fastapi_file(orders_file, "nexus-orders-erp")
    support_routes = scan_fastapi_file(support_file, "pulse-support-desk")

    return {
        "orders_erp": orders_routes,
        "support_desk": support_routes,
        "total_endpoints": len(orders_routes) + len(support_routes),
    }

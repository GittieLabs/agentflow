"""Stop a release whose package is missing the browser page, or needs mcp for everyone.

Git ignores the built page, so nothing else would notice that it wasn't built.
"""
import re
import sys
import zipfile

PAGE = "agentflow/server/static/"


def missing(wheel: str) -> list[str]:
    with zipfile.ZipFile(wheel) as package:
        names = set(package.namelist())
        needed = {"index.html", "THIRD_PARTY_LICENSES.md"}
        if PAGE + "index.html" in names:
            home = package.read(PAGE + "index.html").decode()
            needed |= {path.lstrip("/") for path in re.findall(r'(?:src|href)="([^"]+)"', home)}
    return sorted(name for name in needed if PAGE + name not in names)


def needs_mcp(wheel: str) -> bool:
    """Whether it is installed for people who don't ask for it."""
    with zipfile.ZipFile(wheel) as package:
        about = next(name for name in package.namelist() if name.endswith(".dist-info/METADATA"))
        lines = package.read(about).decode().splitlines()
    found = [line for line in lines if re.match(r"Requires-Dist: mcp\b", line)]
    return not found or not all("extra ==" in line for line in found)


if __name__ == "__main__":
    if absent := missing(sys.argv[1]):
        sys.exit(f"The package is missing parts of the browser page: {', '.join(absent)}")
    if needs_mcp(sys.argv[1]):
        sys.exit("The package should only need mcp for its extra of that name")
    print("The package includes the browser page")

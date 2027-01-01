"""Stop a release whose package is missing the browser page.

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


if __name__ == "__main__":
    if absent := missing(sys.argv[1]):
        sys.exit(f"The package is missing parts of the browser page: {', '.join(absent)}")
    print("The package includes the browser page")

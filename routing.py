"""Local task preferences. Only the dispatcher can assign an active endpoint."""
import re

PREFERENCES = {
    "code": "gpu",
    "math": "gpu",
    "planning": "gpu",
    "data": "npu",
    "classification": "npu",
    "documentation": "npu",
}

# Check mixed requests for code or arithmetic before matching output formats.
_HEAVY = re.compile(
    r"\b(python|javascript|typescript|html|css|bash|sql|code|código|debug|"
    r"refactor|refatorar|plan|planeia|planeamento|architecture|arquitetura|calculate|calcula\w*|"
    r"multiply|times|plus|sum|soma\w*|produto|vezes|arithmetic)\b|\d\s*[-+*/×]\s*\d",
    re.IGNORECASE,
)
_LIGHT = re.compile(
    r"\b(json|csv|classify|classifica\w*|extract|extrai\w*|extrair|readme|"
    r"documentation|documentação|summari[sz]e|resum\w*)\b", re.IGNORECASE,
)


def preference(prompt, task_type=None, worker=None):
    if task_type is not None and (not isinstance(task_type, str) or task_type not in PREFERENCES):
        raise ValueError(f"Unknown task_type. Choose from {', '.join(PREFERENCES)}")
    if worker:
        return worker
    if task_type is not None:
        return PREFERENCES[task_type]
    if _HEAVY.search(prompt):
        return PREFERENCES["code"]
    if _LIGHT.search(prompt):
        return PREFERENCES["data"]
    return None

"""Local engineering knowledge used by W.A.L.T.E.R."""

from knowledge.anti_patterns import (
    AntiPatternCatalogError,
    load_antipattern_catalog,
    match_design_antipatterns,
)
from knowledge.index import (
    EngineeringKnowledgeError,
    EngineeringKnowledgeIndex,
    load_manufacturing_profiles,
    record_engineering_lesson,
    search_engineering_knowledge,
)

__all__ = [
    "AntiPatternCatalogError",
    "EngineeringKnowledgeError",
    "EngineeringKnowledgeIndex",
    "load_antipattern_catalog",
    "load_manufacturing_profiles",
    "match_design_antipatterns",
    "record_engineering_lesson",
    "search_engineering_knowledge",
]

"""
Workflow Catalog Loader: Loads declarative YAML playbooks from disk.
Clean-room independent implementation.
"""

from hashlib import sha256
import logging
from pathlib import Path
from typing import Dict, List, Optional
import yaml

from app.workflows.engine import STEP_TYPES, WorkflowDefinition, WorkflowStep

logger = logging.getLogger(__name__)


class WorkflowCatalogLoader:
    """Discovers and parses legal workflow playbooks."""

    def __init__(self, catalog_dir: Optional[Path] = None):
        self.catalog_dir = catalog_dir or Path(__file__).parent / "catalog"
        self.catalog_dir.mkdir(parents=True, exist_ok=True)

    def list_workflows(self) -> List[WorkflowDefinition]:
        workflows: List[WorkflowDefinition] = []
        for yaml_file in sorted(self.catalog_dir.glob("*.yaml")):
            try:
                raw = yaml_file.read_bytes()
                data = yaml.safe_load(raw)
                if data and "id" in data:
                    steps = [
                        WorkflowStep(
                            id=s["id"],
                            type=s["type"],
                            title=s.get("title"),
                            query=s.get("query"),
                            prompt=s.get("prompt"),
                            template=s.get("template"),
                            k=s.get("k", 5),
                            document_input=s.get("document_input"),
                        )
                        for s in data.get("steps", [])
                    ]
                    wf = WorkflowDefinition(
                        id=data["id"],
                        title=data.get("title", data["id"]),
                        description=data.get("description", ""),
                        category=data.get("category", "general"),
                        inputs=data.get("inputs", []),
                        steps=steps,
                        digest=sha256(raw).hexdigest(),
                    )
                    fields = {item["name"] for item in wf.inputs}
                    if (not steps or len({step.id for step in steps}) != len(steps)
                            or any(step.type not in STEP_TYPES or not 1 <= step.k <= 20 for step in steps)
                            or any(step.document_input and step.document_input not in fields for step in steps)):
                        raise ValueError("invalid workflow step")
                    workflows.append(wf)
            except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError):
                logger.warning("Skipping invalid workflow package %s", yaml_file.name)
        return workflows

    def get_workflow(self, workflow_id: str) -> Optional[WorkflowDefinition]:
        for wf in self.list_workflows():
            if wf.id == workflow_id:
                return wf
        return None


_catalog_loader: Optional[WorkflowCatalogLoader] = None


def get_catalog_loader() -> WorkflowCatalogLoader:
    global _catalog_loader
    if _catalog_loader is None:
        _catalog_loader = WorkflowCatalogLoader()
    return _catalog_loader

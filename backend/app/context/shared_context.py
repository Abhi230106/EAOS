from typing import Dict, Any, Optional, List

class SharedContext:
    def __init__(self):
        # workflow_id -> { "task_outputs": {}, "user_dataset": "", "metadata": {}, "active_tasks": {} }
        self._store: Dict[str, Dict[str, Any]] = {}
        # task_id -> workflow_id mapping for fast lookup during execution
        self._task_workflow_map: Dict[str, str] = {}

    def init_workflow(self, workflow_id: str, user_dataset: Optional[str] = None) -> None:
        self._store[workflow_id] = {
            "task_outputs": {},
            "user_dataset": user_dataset or "",
            "metadata": {},
            "task_status": {}
        }

    def register_task_workflow(self, task_id: str, workflow_id: str) -> None:
        self._task_workflow_map[task_id] = workflow_id

    def get_active_workflow_id(self, task_id: str) -> str:
        return self._task_workflow_map.get(task_id, "default_workflow")

    def set_user_dataset(self, workflow_id: str, dataset_csv: str) -> None:
        if workflow_id in self._store:
            self._store[workflow_id]["user_dataset"] = dataset_csv

    def get_user_dataset(self, workflow_id: str) -> Optional[str]:
        return self._store.get(workflow_id, {}).get("user_dataset")

    def set_task_output(self, workflow_id: str, task_id: str, output: Any) -> None:
        if workflow_id not in self._store:
            self.init_workflow(workflow_id)
        self._store[workflow_id]["task_outputs"][task_id] = output

    def get_task_output(self, workflow_id: str, task_id: str) -> Optional[Any]:
        return self._store.get(workflow_id, {}).get("task_outputs", {}).get(task_id)

    def get_task_outputs(self, workflow_id: str, task_ids: List[str]) -> Dict[str, Any]:
        outputs = {}
        wf_store = self._store.get(workflow_id, {}).get("task_outputs", {})
        for t_id in task_ids:
            outputs[t_id] = wf_store.get(t_id)
        return outputs

    def set_task_metadata(self, workflow_id: str, task_id: str, key: str, value: Any) -> None:
        if workflow_id not in self._store:
            self.init_workflow(workflow_id)
        if "metadata" not in self._store[workflow_id]:
            self._store[workflow_id]["metadata"] = {}
        if task_id not in self._store[workflow_id]["metadata"]:
            self._store[workflow_id]["metadata"][task_id] = {}
        self._store[workflow_id]["metadata"][task_id][key] = value

    def get_workflow_state(self, workflow_id: str) -> Dict[str, Any]:
        return self._store.get(workflow_id, {})

# Global SharedContext instance
shared_context = SharedContext()

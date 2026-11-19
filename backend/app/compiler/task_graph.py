from typing import Dict, List, Set
from collections import deque
from app.contracts.workflow import Task

class TaskGraph:
    def __init__(self):
        # task_id -> Task
        self.tasks: Dict[str, Task] = {}
        # task_id -> Set of dependent task_ids (children)
        self.adjacency: Dict[str, Set[str]] = {}
        # task_id -> Set of prerequisite task_ids (parents)
        self.prerequisites: Dict[str, Set[str]] = {}

    def add_task(self, task: Task) -> None:
        self.tasks[task.id] = task
        if task.id not in self.adjacency:
            self.adjacency[task.id] = set()
        if task.id not in self.prerequisites:
            self.prerequisites[task.id] = set()

        for dep_id in task.dependencies:
            self.add_dependency(task.id, dep_id)

    def add_dependency(self, task_id: str, depends_on_task_id: str) -> None:
        if task_id not in self.prerequisites:
            self.prerequisites[task_id] = set()
        self.prerequisites[task_id].add(depends_on_task_id)

        if depends_on_task_id not in self.adjacency:
            self.adjacency[depends_on_task_id] = set()
        self.adjacency[depends_on_task_id].add(task_id)

    def get_dependencies(self, task_id: str) -> List[str]:
        return list(self.prerequisites.get(task_id, set()))

    def get_dependents(self, task_id: str) -> List[str]:
        return list(self.adjacency.get(task_id, set()))

    def cycle_detection(self) -> bool:
        """
        Detects cycles using Kahn's algorithm for topological sorting.
        Returns True if a cycle exists, False if the DAG is valid.
        """
        in_degree: Dict[str, int] = {t_id: len(self.prerequisites.get(t_id, set())) for t_id in self.tasks}
        queue = deque([t_id for t_id, deg in in_degree.items() if deg == 0])
        processed_count = 0

        while queue:
            node = queue.popleft()
            processed_count += 1
            for child in self.adjacency.get(node, set()):
                in_degree[child] -= 1
                if in_degree[child] == 0:
                    queue.append(child)

        # If processed count != total nodes, there is a cycle
        return processed_count != len(self.tasks)

    def validate_dag(self) -> bool:
        """
        Validates DAG integrity: checks missing dependencies and cycle detection.
        Raises ValueError if invalid.
        """
        for task_id, deps in self.prerequisites.items():
            for dep in deps:
                if dep not in self.tasks:
                    raise ValueError(f"Task '{task_id}' references non-existent dependency '{dep}'.")
        
        if self.cycle_detection():
            raise ValueError("Cyclic dependency detected in Task Graph! Workflow rejected.")
            
        return True

    def get_ready_tasks(self) -> List[Task]:
        """
        Returns all tasks with status PENDING whose dependencies are all COMPLETED.
        """
        ready: List[Task] = []
        for task in self.tasks.values():
            if task.status == "PENDING":
                deps = self.prerequisites.get(task.id, set())
                all_deps_completed = all(
                    self.tasks[dep_id].status == "COMPLETED"
                    for dep_id in deps
                    if dep_id in self.tasks
                )
                if all_deps_completed:
                    ready.append(task)
        return ready

    def mark_completed(self, task_id: str, output: Dict) -> None:
        if task_id in self.tasks:
            self.tasks[task_id].status = "COMPLETED"
            self.tasks[task_id].output = output

    def mark_failed(self, task_id: str, error_msg: str) -> None:
        if task_id in self.tasks:
            self.tasks[task_id].status = "FAILED"
            self.tasks[task_id].error = error_msg

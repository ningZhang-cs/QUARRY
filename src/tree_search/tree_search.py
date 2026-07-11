from abc import ABC, abstractmethod
from dataclasses import dataclass
import typing as t
import heapq
import traceback

from tqdm import tqdm

from src.tree_search.node import Node
from src.utils import get_logger, Tqdm, TqdmFunc

LOGGER = get_logger("tree_search")

V = t.TypeVar("V", bound=t.Hashable)


@dataclass
class TreeSearchConfig:
    max_nodes_to_expand: int


Uuid = str


class TreeSearch(ABC, t.Generic[V]):


    config: TreeSearchConfig

    nodes: t.Dict[Uuid, Node[V]]
    nodes_to_expand: t.List[t.Tuple[float, int, Uuid]]

    costs_so_far: t.Dict[Uuid, float]
    costs_to_go: t.Dict[Uuid, float]
    no_more_children: t.Dict[Uuid, bool]

    node_added_idx: t.Dict[Uuid, int]
    next_node_idx: int

    remaining_nodes_to_expand: int

    root: Uuid

    def __init__(self, root: Node[V], config: TreeSearchConfig):
        self.root = root.uuid
        self.nodes = {}
        self._register_node(root)

        self.config = config
        self.__reset()

    @property
    def done_nodes(self):
        return [node for node in self.nodes.values() if node.is_goal()]

    def __reset(self):
        self.nodes = {
            node.uuid: node for node in self.nodes.values() if node.uuid == self.root
        }
        self.costs_so_far = {}
        self.costs_to_go = {}
        self.no_more_children = {}

        self.next_node_idx = 0
        self.node_added_idx = {}

        self.nodes_to_expand = []
        heapq.heapify(self.nodes_to_expand)

        self.remaining_nodes_to_expand = self.config.max_nodes_to_expand

    def _register_node(self, node: Node[V]):
        self.nodes[node.uuid] = node

    def _get_node(self, uuid: Uuid) -> Node[V]:
        return self.nodes[uuid]

    def __add_node(self, node: Node[V]):
        self._register_node(node)

        if node.uuid not in self.node_added_idx:
            self.node_added_idx[node.uuid] = self.next_node_idx
            self.next_node_idx += 1

        heapq.heappush(
            self.nodes_to_expand,
            (
                self.cost(node),
                id(node),
                node.uuid,
            ),
        )

    def __next_node(self):
        heap_value = heapq.heappop(self.nodes_to_expand)
        return (
            heap_value[0],
            heap_value[1],
            self._get_node(heap_value[2]),
        )

    def _write_state(self):

        pass

    @abstractmethod
    def cost_so_far(self, node: Node[V]) -> float:

        pass

    @abstractmethod
    def cost_to_go(self, node: Node[V]) -> float:

        pass

    def cost(self, node: Node[V]) -> float:

        self.costs_so_far[node.uuid] = self.cost_so_far(node)
        self.costs_to_go[node.uuid] = self.cost_to_go(node)

        return self.costs_so_far[node.uuid] + self.costs_to_go[node.uuid]

    def prune(self, node: Node[V]) -> bool:

        return self.no_more_children.get(node.uuid, False)

    def should_discard_children(self, node: Node[V]) -> bool:

        return False

    def search(
        self,
        global_tqdm: Tqdm,
        tqdm_func: TqdmFunc,
        progress_bar_desc: t.Optional[str] = None,
    ) -> t.Generator[Node[V], t.Any, Node[V] | None]:

        if len(self.nodes_to_expand) == 0:
            self.__add_node(self._get_node(self.root))

        if progress_bar_desc is None:
            progress_bar_desc = (
                f"tree_search({self.nodes_to_expand[0][2].__class__.__name__})"
            )
        bar_context = tqdm_func(
            total=self.remaining_nodes_to_expand,
            dynamic_ncols=True,
            desc=progress_bar_desc,
        )
        bar = bar_context.__enter__()
        try:
            self._write_state()

            while len(self.nodes_to_expand) > 0 and self.remaining_nodes_to_expand > 0:
                current_score, _, current_node = self.__next_node()

                if self.prune(current_node):
                    continue


                if (
                    self.should_discard_children(current_node)
                    and current_node.is_goal() is not None
                ):
                    continue

                LOGGER.info(
                    "expanding node",
                    extra={
                        "node": current_node.label,
                        "cost": self.cost(
                            current_node,
                        ),
                        "remaining_nodes_to_expand": self.remaining_nodes_to_expand,
                        "tree": self.visualize(),
                    },
                )

                new_nodes = current_node.generate_new_children(
                    self.should_discard_children(current_node)
                )

                if new_nodes is not None:
                    for new_node in new_nodes:
                        if new_node in self.costs_so_far:
                            continue

                        self.__add_node(new_node)
                    for new_node in new_nodes:
                        if new_node.is_goal():
                            LOGGER.info(
                                "found a goal node",
                                extra={
                                    "tree": self.visualize(),
                                },
                            )
                            self._write_state()
                            yield new_node
                            continue

                if new_nodes is not None and len(new_nodes) == 0:
                    self.no_more_children[current_node.uuid] = True


                self.__add_node(current_node)

                self.remaining_nodes_to_expand -= 1

                self._write_state()
                bar.update()
                global_tqdm.update()

            LOGGER.info(
                "search finished",
                extra={
                    "tree": self.visualize(),
                },
            )
            self._write_state()
            return None
        finally:
            try:
                bar_context.__exit__(None, None, None)
            except Exception:
                LOGGER.warning(
                    "failed to teardown progress bar cleanly",
                    extra={
                        "stacktrace": traceback.format_exc(),
                    },
                )

    def visualize(self, include_idx=False) -> str:
        def get_node_attrs(node: Node[V]):


            attrs = {
                "done": node.is_goal(),
                "cost": self.cost(node),
                "n_fail": node.num_failed_attempts_to_generate_children,
            }
            if include_idx:
                attrs["idx"] = self.node_added_idx[node.uuid]
            return "; ".join([f"{k}:{v}" for k, v in attrs.items() if v is not None])

        def get_node_children(node: Node[V]):
            return node.children_to_visualize

        def get_node_label(node: Node[V]):
            ans = node.label
            if self.prune(node):
                ans += " (pruned)"
            return ans

        return "\n" + visualize_helper(
            self._get_node(self.root),
            get_node_children,
            get_node_attrs,
            get_node_label,
        )


def visualize_helper(
    node: Node[V],
    get_node_children: t.Callable[[Node[V]], t.List[t.Union[Node[V], str]]],
    get_node_attrs: t.Callable[[Node[V]], str],
    get_node_label: t.Callable[[Node[V]], str],
    indent: int = 0,
) -> str:
    indent_str = " " * indent
    label = get_node_label(node)
    attrs = get_node_attrs(node)

    node_str = f"{indent_str}* {label} ({attrs})"
    children_str = "\n".join(
        (
            visualize_helper(
                child,
                get_node_children,
                get_node_attrs,
                get_node_label,
                indent=indent + 2,
            )
            if isinstance(child, Node)
            else f"{indent_str}  {child}"
        )
        for child in get_node_children(node)
    )
    return f"{node_str}\n{children_str}"


@dataclass
class DfsConfig(TreeSearchConfig):
    max_depth: int


class Dfs(TreeSearch[V]):
    config: DfsConfig

    def __init__(self, root: Node[V], config: DfsConfig):
        super().__init__(root, config)
        self.config = config

    def cost_so_far(self, node: Node[V]) -> float:
        return -self.node_added_idx[node.uuid]

    def cost_to_go(self, node: Node[V]) -> float:
        return 0

    def should_discard_children(self, node: Node[V]) -> bool:
        return node.depth >= self.config.max_depth - 1


@dataclass
class BfsConfig(TreeSearchConfig):
    max_num_children_per_node: int


class Bfs(TreeSearch[V]):
    config: BfsConfig

    def __init__(self, root: Node[V], config: BfsConfig):
        super().__init__(root, config)
        self.config = config

    def cost_so_far(self, node: Node[V]) -> float:
        return self.node_added_idx[node.uuid]

    def cost_to_go(self, node: Node[V]) -> float:
        return 0

    def should_discard_children(self, node: Node[V]) -> bool:
        return node.num_children >= self.config.max_num_children_per_node

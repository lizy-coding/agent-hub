from agent_hub.graphs.dispatch import build_dispatch_graph
from agent_hub.graphs.registered import _load_config

graph = build_dispatch_graph(_load_config())

NODE_NAME = "Node2"  # Change to "Node2" on Worker

# IPs or URLs of nodes
LEADER_NODE = "http://127.0.0.1:5000"  # Leader Node
WORKER_NODES = [
    "http://127.0.0.1:5001",  # Worker Node
]
ALL_NODES = [LEADER_NODE] + WORKER_NODES



 
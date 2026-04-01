# config.py

NODE_NAME = "Node1"  # Change to "Node2" on Worker

# IPs or URLs of nodes
LEADER_NODE = "http://127.0.0.1:5000"  # Leader Node
WORKER_NODES = [
    "http://127.0.0.1:5001",
]
ALL_NODES = [LEADER_NODE] + WORKER_NODES
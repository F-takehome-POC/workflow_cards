import os

# Tests never post to a real team log, even on a machine with a GitHub token set up.
os.environ["WORKFLOW_CARDS_USAGE"] = "local"
